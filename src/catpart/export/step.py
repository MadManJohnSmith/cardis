"""Pure-Python stdlib exact STEP B-Rep export orchestration.

Promotes the reusable exact STEP emission pipeline from
``scripts/triage/exact_step_emitter.py`` into the installable ``catpart``
package so ``cardis export --format step`` and Python callers can export
AP214 STEP solids without external CAD kernels or optional dependencies.

Design guarantees:

* **Fail-closed unit handling (ADR-0009):** CATIA V5 files do not decode
  a reliable model length unit (U2 0/108). :func:`export_step` requires an
  explicit caller-supplied ``length_unit`` (currently ``"mm"``,
  case-insensitive) and refuses ``None`` or unsupported units with
  ``unit-undetermined`` before touching the filesystem.
* **No silent faceted fallback (ADR-0006):** When exact B-Rep emission
  refuses (e.g. ``no-closed-shell``, ``unfitted-faces``,
  ``unsupported-surface:*``, ``fit-budget-exceeded``), :func:`export_step`
  raises :class:`catpart.geometry.errors.ExportError` with the exact
  refusal class and writes no output file.
* **Atomic output:** STEP UTF-8 text is written via a temporary file in
  the destination directory and moved into place with :func:`os.replace`.
"""

from __future__ import annotations

import collections
import dataclasses
import functools
import inspect
import mmap
import os
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from catpart.brep import exact_solid
from catpart.brep.curve_index import extract_store_curves
from catpart.brep.exact_solid import ExactSolidError, keep_tangent_edges
from catpart.brep.exact_types import (
    ALLOWED_ENTITIES,
    ExactStepExport,
    FaceGroup,
    FaceSurface,
)
from catpart.brep.facet_repair import join_facets, read_e5_surfaces, stored_pieces
from catpart.brep.framed_solid import framed_solid_step
from catpart.brep.framed_sweeps import stored_sweep_surfaces
from catpart.brep.shell_closure import close_shells
from catpart.brep.sliver_absorb import absorb_slivers, sliver_reasons
from catpart.brep.store_face_fallback import fit_unfitted_from_store
from catpart.brep.stored_extrusions import read_stored_extrusions
from catpart.brep.stored_revolutions import read_stored_revolutions
from catpart.brep.stored_solid import stored_solid_step
from catpart.brep.stored_spindles import read_stored_spindles
from catpart.brep.stored_surfaces import (
    StoredSurface,
    TwoPatches,
    read_stored_surfaces,
    refine_with_stored_surfaces,
)
from catpart.brep.stored_topology import read_records
from catpart.brep.surface_fit import refine_face_groups
from catpart.brep.wall_fit import refit_walls
from catpart.geometry.errors import ExportError
from catpart.geometry.export import export_mesh_with_faces
from catpart.geometry.surface import decode_exact_surfaces
from catpart.stream_pieces import in_one_piece

__all__ = [
    "ABSORB_SLIVERS_ENV",
    "ANALYTIC_FIT_ENTITIES",
    "DEFAULT_HEADER_NAME",
    "FIT_BUDGET_TRIANGLES",
    "RETRY_BUDGET_TRIANGLES",
    "STORED_SURFACE_RETRY",
    "SUPPORTED_STEP_UNITS",
    "WALL_REFUSALS",
    "emit_exact_step",
    "emit_stored_solid_fallback",
    "export_step",
    "validate_step_length_unit",
]

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]

DEFAULT_HEADER_NAME = "catpart_exact_solid"
SUPPORTED_STEP_UNITS: tuple[str, ...] = ("mm",)

#: Opt-in sliver absorption (dyn-45): CLI ``--absorb-slivers`` or this env
#: variable set to ``1``.  Off by default.
ABSORB_SLIVERS_ENV = "CATPART_ABSORB_SLIVERS"

#: Deterministic cap on the fit work one part may request, in decoded
#: triangles (matches ``scripts/triage/exact_step_emitter.py``).
FIT_BUDGET_TRIANGLES = 475_000

#: Deterministic cumulative retry work cap across passes in ``emit_exact_step``,
#: in decoded triangles.
RETRY_BUDGET_TRIANGLES = FIT_BUDGET_TRIANGLES

#: Analytic surface entities whose unchanged per-group Pass 1 fits are cached
#: and reused across retry passes.
ANALYTIC_FIT_ENTITIES = frozenset(
    {
        "PLANE",
        "CYLINDRICAL_SURFACE",
        "CONICAL_SURFACE",
        "SPHERICAL_SURFACE",
        "TOROIDAL_SURFACE",
    }
)

#: Refusals that a face with the wrong surface, or with none, can cause.
STORED_SURFACE_RETRY = frozenset({"unfitted-faces", "edge-spline-exceeded"})

#: Refusals that a wall of raised text can cause (#1191).
WALL_REFUSALS = ("edge-spline-exceeded", "unfitted-faces")


# ---------------------------------------------------------------------------
# Unit validation & refusal / metadata helpers
# ---------------------------------------------------------------------------


def validate_step_length_unit(
    length_unit: str | None,
) -> tuple[str | None, str | None]:
    """Validate caller-supplied STEP length unit (fail-closed, ADR-0009).

    Returns ``("MM", None)`` when ``length_unit`` is ``"mm"``
    (case-insensitive), or ``(None, detail)`` when omitted or unsupported.
    """
    if length_unit is None:
        return (
            None,
            "no model length unit is decoded (U2 0/108); pass --unit mm "
            "(or length_unit='mm') explicitly",
        )
    if not isinstance(length_unit, str) or length_unit.strip().upper() != "MM":
        return (
            None,
            f"unit {length_unit!r} is not supported for STEP export; pass "
            "'mm' (no unit conversion is decoded)",
        )
    return "MM", None


def _refusal(reason: str, metadata: dict[str, Any] | None = None) -> ExactStepExport:
    """A fail-closed export: empty STEP text, a named refusal, no faces."""
    return ExactStepExport(
        step_text="",
        faces=(),
        shell_count=0,
        chord_vol_tol_rel=1e-6,
        refusal=reason,
        metadata=dict(metadata or {}),
    )


def _env_absorb_slivers() -> bool:
    """Whether ``CATPART_ABSORB_SLIVERS=1`` opts into sliver absorption."""
    return os.environ.get(ABSORB_SLIVERS_ENV, "") == "1"


def _with_metadata(export: ExactStepExport, extra: dict[str, Any]) -> ExactStepExport:
    merged = dict(export.metadata)
    merged.update(extra)
    return dataclasses.replace(export, metadata=merged)


# ---------------------------------------------------------------------------
# Face-key re-indexing (dyn-scout-01)
# ---------------------------------------------------------------------------


def _lookup_fitted(
    fitted: dict[Any, FaceSurface | None], key: tuple[Any, Any]
) -> FaceSurface | None:
    """Fetch a fitted surface for ``(face_id, component_id)``."""
    if key in fitted:
        return fitted[key]
    return fitted.get(key[0])


def _reindex_face_keys(
    groups: Sequence[FaceGroup],
    fitted: dict[Any, FaceSurface | None],
) -> tuple[tuple[FaceGroup, ...], dict[int, FaceSurface | None], dict[str, Any]]:
    """Give every distinct ``(face_id, component_id)`` pair a unique int id."""
    ordered: list[tuple[Any, Any]] = []
    seen: set[tuple[Any, Any]] = set()
    components_by_face: dict[Any, set[Any]] = {}
    for group in groups:
        key = (group.face_id, group.component_id)
        if key not in seen:
            seen.add(key)
            ordered.append(key)
        components_by_face.setdefault(group.face_id, set()).add(group.component_id)

    colliding = {
        face_id
        for face_id, components in components_by_face.items()
        if len(components) > 1
    }
    integer_ids = [
        group.face_id for group in groups if isinstance(group.face_id, int)
    ]
    next_id = max(integer_ids, default=-1) + 1

    unique_for: dict[tuple[Any, Any], Any] = {}
    for key in ordered:
        if key[0] in colliding:
            unique_for[key] = next_id
            next_id += 1
        else:
            unique_for[key] = key[0]

    rewritten = tuple(
        dataclasses.replace(
            group, face_id=unique_for[(group.face_id, group.component_id)]
        )
        for group in groups
    )
    surfaces: dict[int, FaceSurface | None] = {}
    for key in ordered:
        surfaces[unique_for[key]] = _lookup_fitted(fitted, key)

    reindexed = sum(1 for key in ordered if unique_for[key] != key[0])
    stats = {
        "face_id_collisions": len(colliding),
        "reindexed_faces": reindexed,
        "face_key_mode": "unique-int",
        "surface_count": len(surfaces),
    }
    return rewritten, surfaces, stats


# ---------------------------------------------------------------------------
# Surface support pre-check
# ---------------------------------------------------------------------------


def _supported_entities() -> frozenset[str]:
    """Entities the installed ``render_exact_solid_step`` can emit."""
    return frozenset(
        getattr(exact_solid, "_SUPPORTED_ENTITIES", frozenset({"PLANE"}))
    )


def _surface_refusal(surface: FaceSurface | None) -> str | None:
    """The refusal class for one face surface, or ``None`` when emittable."""
    if surface is None:
        return "unfitted-faces"
    if (
        surface.entity not in ALLOWED_ENTITIES
        or surface.entity not in _supported_entities()
    ):
        return f"unsupported-surface:{surface.entity}"
    return None


def _is_sliver_face(
    vertices: Sequence[Sequence[float]],
    groups: Sequence[FaceGroup],
    face_id: int,
) -> bool:
    """Whether the re-indexed face is a dyn-31 sliver group."""
    for group in groups:
        if group.face_id == face_id:
            return bool(sliver_reasons(vertices, group))
    return False


# ---------------------------------------------------------------------------
# Core pipeline
# ---------------------------------------------------------------------------


def _apply_shell_closure(
    vertices: Sequence[Sequence[float]],
    triangles: Sequence[Sequence[int]],
    groups: Sequence[FaceGroup],
    *,
    enabled: bool,
    planar_caps: bool,
) -> tuple[
    list[Point],
    list[Triangle],
    tuple[FaceGroup, ...],
    dict[str, Any],
]:
    """Run :func:`close_shells` before fitting; never raises."""
    points = [tuple(float(component) for component in vertex) for vertex in vertices]
    flat = [tuple(int(index) for index in triangle) for triangle in triangles]
    if not enabled:
        return points, flat, tuple(groups), {"shell_closure": False}
    try:
        result = close_shells(
            points,
            groups,
            allow_planar_caps=planar_caps,
        )
    except Exception as exc:  # noqa: BLE001 - closure is advisory
        return (
            points,
            flat,
            tuple(groups),
            {
                "shell_closure": True,
                "shell_closure_refused": f"{type(exc).__name__}: {exc}",
            },
        )
    info: dict[str, Any] = {
        "shell_closure": True,
        "shell_closure_steps": list(result.steps),
        "shell_closure_boundary_before": result.boundary_edges_before,
        "shell_closure_boundary_after": result.boundary_edges_after,
        "shell_closure_closed_before": result.closed_components_before,
        "shell_closure_closed_after": result.closed_components_after,
        "shell_closure_orientation_flips": result.orientation_flips,
        "shell_closure_welded_vertices": result.welded_vertices,
        "shell_closure_t_junction_splits": result.t_junction_splits,
        "shell_closure_planar_caps": len(result.planar_caps),
    }
    if result.refused is not None:
        info["shell_closure_refused"] = result.refused
        return points, flat, tuple(groups), info
    if result.face_groups == tuple(groups) and result.vertices == tuple(points):
        return points, flat, tuple(groups), info
    repaired_vertices = [tuple(vertex) for vertex in result.vertices]
    repaired_triangles = [
        tuple(triangle) for group in result.face_groups for triangle in group.triangles
    ]
    return repaired_vertices, repaired_triangles, result.face_groups, info


def _emit_with_walls(
    vertices: Sequence[Point],
    refined: Sequence[FaceGroup],
    fitted: dict[Any, FaceSurface | None],
    refusal: str,
    base: dict[str, Any],
    tol_mm: float,
    header_name: str | None,
    store_circles: Any,
    *,
    length_unit: str | None = "MM",
) -> ExactStepExport | None:
    """One more try for a refused part, with its thin walls refitted."""
    if refusal not in WALL_REFUSALS:
        return None
    try:
        groups, surfaces_by_key, stats = refit_walls(
            vertices, refined, fitted, tol_mm=tol_mm, all_walls=True
        )
        if not stats["walls"]:
            return None
        rewritten, surfaces, renumbered = _reindex_face_keys(groups, surfaces_by_key)
        extraction = exact_solid.extract_closed_components(vertices, rewritten)
        faces = [
            face
            for solid in extraction.solids
            for shell in (solid.outer, *solid.voids)
            for face in shell.faces
        ]
        if not faces or any(
            _surface_refusal(surfaces.get(int(face.face_id))) is not None
            for face in faces
        ):
            return None
        export = exact_solid.render_exact_solid_step(
            vertices,
            rewritten,
            surfaces,
            length_unit=length_unit,
            part_name=header_name or DEFAULT_HEADER_NAME,
            store_circles=store_circles,
        )
    except TimeoutError:
        raise
    except Exception:  # noqa: BLE001 - the extra try is fail-closed
        return None
    if export.refusal is not None or not export.step_text:
        return None
    return _with_metadata(
        export,
        {**base, **renumbered, "wall_refit": {**stats, "refusal_before": refusal}},
    )


def _emit_from_groups(
    vertices: Sequence[Sequence[float]],
    triangles: Sequence[Sequence[int]],
    groups: Sequence[FaceGroup],
    *,
    length_unit: str | None = "MM",
    merge_cosurface: bool = True,
    tol_mm: float = 1e-3,
    header_name: str | None = None,
    shell_closure: bool = True,
    planar_caps: bool = False,
    absorb_slivers_enabled: bool = False,
    fit_budget_triangles: int | None = None,
    require_identity_face_ids: bool = False,
    rescue_no_closed_shell: bool = True,
    decoded_surfaces: Sequence[object] = (),
    decoded_error: str | None = None,
    store_circles: Sequence[tuple[Sequence[float], float]] = (),
    store_circle_index: Sequence[object] = (),
    stored_surfaces: Sequence[StoredSurface] | None = None,
    e5_surfaces: tuple[Sequence[StoredSurface], Sequence[object]] = ((), ()),
    repair_facets: bool = False,
    patches_first: bool = False,
    closure_cache: dict[
        tuple[bool, bool],
        tuple[list[Point], list[Triangle], tuple[FaceGroup, ...], dict[str, Any]],
    ]
    | None = None,
    fit_cache: dict[
        tuple[bool, bool], dict[tuple[Any, Any], tuple[tuple[Any, ...], FaceSurface]]
    ]
    | None = None,
    refine_cache: dict[
        tuple[tuple[bool, bool], bool, bool],
        tuple[tuple[FaceGroup, ...], dict[Any, FaceSurface | None], int],
    ]
    | None = None,
) -> tuple[ExactStepExport, list[Triangle]]:
    """Fit, re-index and render already-exported mesh geometry."""
    normalized_unit, unit_error = validate_step_length_unit(length_unit)
    if normalized_unit is None:
        return (
            _refusal("unit-undetermined", {"detail": unit_error}),
            [tuple(int(index) for index in triangle) for triangle in triangles],
        )

    decoded = tuple(decoded_surfaces)
    budget = (
        FIT_BUDGET_TRIANGLES
        if fit_budget_triangles is None
        else int(fit_budget_triangles)
    )
    fit_triangles = sum(len(group.triangles) for group in groups)
    if budget > 0 and fit_triangles > budget:
        return (
            _refusal(
                "fit-budget-exceeded",
                {
                    "vertex_count": len(vertices),
                    "triangle_count": len(triangles),
                    "group_count": len(groups),
                    "fit_triangles": fit_triangles,
                    "fit_budget_triangles": budget,
                    "shell_closure_skipped": "fit-budget-exceeded",
                },
            ),
            [tuple(int(index) for index in triangle) for triangle in triangles],
        )

    cap_attempts: list[bool] = [bool(planar_caps)]
    if shell_closure and not planar_caps and rescue_no_closed_shell:
        cap_attempts.append(True)

    def _cached_shell_closure(
        cur_vertices: Sequence[Sequence[float]],
        cur_triangles: Sequence[Sequence[int]],
        cur_groups: Sequence[FaceGroup],
        *,
        enabled: bool,
        planar_caps_flag: bool,
    ) -> tuple[
        list[Point],
        list[Triangle],
        tuple[FaceGroup, ...],
        dict[str, Any],
    ]:
        key = (bool(enabled), bool(planar_caps_flag))
        if closure_cache is not None and key in closure_cache:
            c_verts, c_tris, c_grps, c_info = closure_cache[key]
            return c_verts, c_tris, c_grps, dict(c_info)
        result = _apply_shell_closure(
            cur_vertices,
            cur_triangles,
            cur_groups,
            enabled=enabled,
            planar_caps=planar_caps_flag,
        )
        if closure_cache is not None:
            closure_cache[key] = (result[0], result[1], result[2], dict(result[3]))
        return result

    first_detail = ""
    first_triangles: list[Triangle] | None = None
    for attempt_index, attempt_planar_caps in enumerate(cap_attempts):
        closure_key = (bool(shell_closure), bool(attempt_planar_caps))
        vertices, triangles, groups, closure = _cached_shell_closure(
            vertices,
            triangles,
            groups,
            enabled=shell_closure,
            planar_caps_flag=attempt_planar_caps,
        )
        base: dict[str, Any] = {
            "vertex_count": len(vertices),
            "triangle_count": len(triangles),
            "group_count": len(groups),
            "merge_cosurface": merge_cosurface,
            "tol_mm": tol_mm,
            "decoded_surface_count": len(decoded),
            "surface_fit_path": (
                "refine_face_groups+decoded" if decoded else "refine_face_groups"
            ),
            **closure,
        }
        if decoded_error is not None:
            base["decoded_surfaces_error"] = decoded_error
        if attempt_index:
            base["rescue_no_closed_shell"] = True
            base["rescue_initial_refusal"] = "no-closed-shell"
            base["rescue_initial_detail"] = first_detail
            base["rescue_initial_triangle_count"] = len(first_triangles or ())
            caps_added = int(closure.get("shell_closure_planar_caps", 0) or 0)
            if caps_added == 0:
                return (
                    _refusal(
                        "no-closed-shell",
                        {
                            **base,
                            "detail": first_detail or "no closed manifold component",
                        },
                    ),
                    first_triangles or [],
                )
        final_triangles = [
            tuple(int(index) for index in triangle) for triangle in triangles
        ]
        refine_key = (closure_key, stored_surfaces is not None, bool(patches_first))
        try:
            if refine_cache is not None and refine_key in refine_cache:
                cached_refined, cached_fitted, stored_count = refine_cache[refine_key]
                refined, fitted = cached_refined, dict(cached_fitted)
            else:
                cached_fits = (
                    fit_cache.get(closure_key)
                    if fit_cache is not None and stored_surfaces is not None
                    else None
                )
                refine_kwargs: dict[str, Any] = {
                    "decoded_surfaces": decoded,
                    "tol_mm": tol_mm,
                    "patches_first": patches_first,
                    "merge_cosurface": merge_cosurface,
                    "rule1_only": True,
                }
                if cached_fits:
                    refine_kwargs["cached_fits"] = cached_fits
                refined, fitted, stored_count = refine_with_stored_surfaces(
                    vertices,
                    groups,
                    stored_surfaces,
                    refine_face_groups,
                    **refine_kwargs,
                )
                if refine_cache is not None:
                    refine_cache[refine_key] = (refined, dict(fitted), stored_count)
                if fit_cache is not None and stored_surfaces is None:
                    input_by_key = {
                        (group.face_id, group.component_id): group.triangles
                        for group in groups
                    }
                    analytic_fits: dict[
                        tuple[Any, Any], tuple[tuple[Any, ...], FaceSurface]
                    ] = {}
                    for group in refined:
                        key = (group.face_id, group.component_id)
                        surface = fitted.get(key)
                        if (
                            surface is not None
                            and surface.entity in ANALYTIC_FIT_ENTITIES
                            and input_by_key.get(key) == group.triangles
                        ):
                            analytic_fits[key] = (group.triangles, surface)
                    fit_cache[closure_key] = analytic_fits
        except TimeoutError:
            raise
        except TwoPatches as exc:
            return _refusal("unfitted-faces", {**base, "detail": str(exc)}), final_triangles
        except Exception as exc:  # noqa: BLE001 - a fit defect is a refusal, not a crash
            return (
                _refusal(f"fit-failed:{type(exc).__name__}: {exc}", base),
                final_triangles,
            )
        base["refined_group_count"] = len(refined)
        if stored_surfaces is not None:
            base["stored_surface_groups"] = stored_count

        if absorb_slivers_enabled:
            try:
                absorption = absorb_slivers(vertices, refined, fitted, tol_mm=tol_mm)
            except Exception as exc:  # noqa: BLE001 - absorption is fail-closed
                return _refusal(
                    f"sliver-absorb-failed:{type(exc).__name__}: {exc}", base
                ), final_triangles
            refined = absorption.groups
            fitted = absorption.fitted
            base["sliver_absorb"] = absorption.stats
            base["sliver_absorbed_group_count"] = len(refined)

        if store_circle_index:
            try:
                fitted, store_stats = fit_unfitted_from_store(
                    vertices, refined, fitted, store_circle_index, tol_mm=tol_mm
                )
            except TimeoutError:
                raise
            except Exception as exc:  # noqa: BLE001 - the fallback is fail-closed
                store_stats = {"error": f"{type(exc).__name__}: {exc}"}
            base["store_face_fallback"] = store_stats

        if e5_surfaces[0]:
            try:
                pieces, flat, owner = stored_pieces(
                    vertices, refined, fitted, *e5_surfaces, tol_mm=tol_mm
                )
                if pieces and repair_facets:
                    refined, fitted = join_facets(
                        vertices, refined, fitted, pieces, flat, owner
                    )
            except TimeoutError:
                raise
            except Exception as exc:  # noqa: BLE001 - facets stay as they are
                pieces = []
                base["facet_error"] = f"{type(exc).__name__}: {exc}"
            if pieces:
                base["facet_pieces"] = len(pieces)

        try:
            refined, fitted, wall_stats = refit_walls(
                vertices, refined, fitted, tol_mm=tol_mm
            )
        except TimeoutError:
            raise
        except Exception as exc:  # noqa: BLE001 - the refit is fail-closed
            wall_stats = {"error": f"{type(exc).__name__}: {exc}"}
        base["wall_fit"] = wall_stats

        rewritten, surfaces, stats = _reindex_face_keys(refined, fitted)
        base.update(stats)
        if require_identity_face_ids and stats["reindexed_faces"]:
            return (
                _refusal(
                    "face-id-renumbered",
                    {**base, "identity_required": True},
                ),
                final_triangles,
            )

        try:
            extraction = exact_solid.extract_closed_components(vertices, rewritten)
        except ExactSolidError as exc:
            return _refusal(exc.refusal, {**base, "detail": exc.detail}), final_triangles
        except TimeoutError:
            raise
        except Exception as exc:  # noqa: BLE001 - topology defects are refusals
            return (
                _refusal(f"topology-failed:{type(exc).__name__}: {exc}", base),
                final_triangles,
            )
        if not extraction.solids:
            details = "; ".join(
                f"component {item.component_id}: {item.reason} ({item.detail})"
                for item in extraction.excluded
            )
            if attempt_index + 1 < len(cap_attempts):
                first_detail = details or "no closed manifold component"
                first_triangles = final_triangles
                continue
            return (
                _refusal(
                    "no-closed-shell",
                    {**base, "detail": details or "no closed manifold component"},
                ),
                final_triangles,
            )

        for solid in extraction.solids:
            for shell in (solid.outer, *solid.voids):
                for face in shell.faces:
                    reason = _surface_refusal(surfaces.get(int(face.face_id)))
                    if reason is not None:
                        if (
                            absorb_slivers_enabled
                            and reason == "unfitted-faces"
                            and _is_sliver_face(vertices, rewritten, int(face.face_id))
                        ):
                            reason = "sliver-unabsorbable"
                        walls = _emit_with_walls(
                            vertices,
                            refined,
                            fitted,
                            reason,
                            base,
                            tol_mm,
                            header_name,
                            store_circles,
                            length_unit=normalized_unit,
                        )
                        if walls is not None:
                            return walls, final_triangles
                        return _refusal(
                            reason, {**base, "face_id": int(face.face_id)}
                        ), final_triangles

        try:
            export = exact_solid.render_exact_solid_step(
                vertices,
                rewritten,
                surfaces,
                length_unit=normalized_unit,
                part_name=header_name or DEFAULT_HEADER_NAME,
                store_circles=store_circles,
            )
        except TimeoutError:
            raise
        except Exception as exc:  # noqa: BLE001 - render defects are refusals
            return (
                _refusal(f"render-failed:{type(exc).__name__}: {exc}", base),
                final_triangles,
            )
        if export.refusal is not None:
            walls = _emit_with_walls(
                vertices,
                refined,
                fitted,
                export.refusal,
                base,
                tol_mm,
                header_name,
                store_circles,
                length_unit=normalized_unit,
            )
            if walls is not None:
                return walls, final_triangles
        if export.refusal is None and not export.step_text:
            return _refusal("render-failed:empty-step-text", base), final_triangles
        if (
            extraction.excluded
            and export.refusal is None
            and attempt_index + 1 < len(cap_attempts)
        ):
            capped_vertices, capped_triangles, capped_groups, closure = (
                _cached_shell_closure(
                    vertices, triangles, groups, enabled=True, planar_caps_flag=True
                )
            )
            if closure.get("shell_closure_planar_caps"):
                capped, capped_triangles = _emit_from_groups(
                    capped_vertices,
                    capped_triangles,
                    capped_groups,
                    length_unit=normalized_unit,
                    merge_cosurface=merge_cosurface,
                    tol_mm=tol_mm,
                    header_name=header_name,
                    shell_closure=False,
                    absorb_slivers_enabled=absorb_slivers_enabled,
                    fit_budget_triangles=fit_budget_triangles,
                    require_identity_face_ids=require_identity_face_ids,
                    decoded_surfaces=decoded,
                    decoded_error=decoded_error,
                    store_circles=store_circles,
                    store_circle_index=store_circle_index,
                    stored_surfaces=stored_surfaces,
                    e5_surfaces=e5_surfaces,
                    repair_facets=repair_facets,
                    patches_first=patches_first,
                )
                if capped.refusal is None:
                    return (
                        _with_metadata(
                            capped, {**closure, "rescue_dropped_components": True}
                        ),
                        capped_triangles,
                    )
        return _with_metadata(export, base), final_triangles
    raise AssertionError("unreachable: every cap attempt returns")


def _call_with_length_unit(
    fn: Any, *args: Any, length_unit: str
) -> ExactStepExport:
    """Invoke ``fn(*args, length_unit=length_unit)`` when ``fn`` accepts ``length_unit``.

    Callers in :mod:`catpart.export.step` validate ``length_unit`` fail-closed
    (only ``"MM"`` is accepted) before calling :func:`stored_solid_step` or
    :func:`framed_solid_step`, which emit ``MM`` by default via
    :class:`StepEntityArena`.
    """
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return fn(*args, length_unit=length_unit)
    if "length_unit" in params or any(
        p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()
    ):
        return fn(*args, length_unit=length_unit)
    return fn(*args)


def emit_exact_step(
    path: Path | str,
    *,
    length_unit: str | None = "MM",
    merge_cosurface: bool = True,
    tol_mm: float = 1e-3,
    header_name: str | None = None,
    shell_closure: bool = True,
    planar_caps: bool = False,
    absorb_slivers: bool | None = None,
    fit_budget_triangles: int | None = None,
    rescue_no_closed_shell: bool = True,
    use_decoded_surfaces: bool = True,
    use_store_circles: bool = True,
    use_store_faces: bool = True,
    use_stored_surfaces: bool = True,
    use_facet_repair: bool = True,
    use_stored_solids: bool = True,
    use_retry_cache: bool = True,
    retry_budget_triangles: int | None = None,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """Emit one CATPart as an exact STEP solid.

    Returns ``(export, vertices, triangles)``.  Expected file defects
    never raise: they come back as an ``ExactStepExport`` with an empty
    ``step_text`` and a named ``refusal``.
    """
    normalized_unit, unit_error = validate_step_length_unit(length_unit)
    if normalized_unit is None:
        return _refusal("unit-undetermined", {"detail": unit_error}), [], []

    if absorb_slivers is None:
        absorb_slivers = _env_absorb_slivers()
    data = None
    decoded: tuple[object, ...] = ()
    decoded_error: str | None = None
    store_circles: tuple[tuple[tuple[float, float, float], float], ...] = ()
    store_circle_index: tuple[object, ...] = ()
    stored_surfaces: tuple[StoredSurface, ...] = ()
    e5_surfaces: tuple[Sequence[StoredSurface], Sequence[object]] = ((), ())
    store_records = None
    framed = b""
    try:
        with open(path, "rb") as handle:
            data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        whole = in_one_piece(data)
        _summary, vertices, triangles, groups = export_mesh_with_faces(whole)
        if use_decoded_surfaces:
            try:
                decoded = decode_exact_surfaces(whole)
            except TimeoutError:
                raise
            except Exception as exc:  # noqa: BLE001 - decoder is fail-closed
                decoded = ()
                decoded_error = f"{type(exc).__name__}: {exc}"
        if use_store_circles:
            try:
                index = extract_store_curves(whole)
                store_circles = tuple(
                    (circle.center, circle.radius) for circle in index.circles
                )
                if use_store_faces:
                    store_circle_index = tuple(index.circles)
            except TimeoutError:
                raise
            except Exception:  # noqa: BLE001 - the index is an optional seed
                store_circles = ()
        if use_stored_surfaces:
            try:
                stored_surfaces = (
                    *read_stored_surfaces(whole),
                    *stored_sweep_surfaces(whole),
                    *read_stored_extrusions(whole),
                    *read_stored_revolutions(whole),
                    *read_stored_spindles(whole),
                )
            except TimeoutError:
                raise
            except Exception:  # noqa: BLE001 - only the second try needs them
                stored_surfaces = ()
        if use_stored_solids:
            framed = bytes(whole)
            try:
                store_records = read_records(whole)
            except TimeoutError:
                raise
            except Exception:  # noqa: BLE001 - only a refused part needs them
                store_records = None
        if use_facet_repair:
            try:
                e5_surfaces = read_e5_surfaces(whole)
            except TimeoutError:
                raise
            except Exception:  # noqa: BLE001 - the first result does not need them
                e5_surfaces = ((), ())
    except TimeoutError:
        raise
    except Exception as exc:  # noqa: BLE001 - unreadable/undecodable part
        return _refusal(f"export-failed:{type(exc).__name__}: {exc}"), [], []
    finally:
        if data is not None:
            data.close()

    closure_cache: (
        dict[
            tuple[bool, bool],
            tuple[list[Point], list[Triangle], tuple[FaceGroup, ...], dict[str, Any]],
        ]
        | None
    ) = {} if use_retry_cache else None
    fit_cache: (
        dict[
            tuple[bool, bool],
            dict[tuple[Any, Any], tuple[tuple[Any, ...], FaceSurface]],
        ]
        | None
    ) = {} if use_retry_cache else None
    refine_cache: (
        dict[
            tuple[tuple[bool, bool], bool, bool],
            tuple[tuple[FaceGroup, ...], dict[Any, FaceSurface | None], int],
        ]
        | None
    ) = {} if use_retry_cache else None

    def emit_once(**options: Any) -> tuple[ExactStepExport, list[Triangle]]:
        with keep_tangent_edges(options.get("patches_first", False)):
            return _emit_from_groups(**options)

    emit = functools.partial(
        emit_once,
        vertices=vertices,
        triangles=triangles,
        groups=groups,
        length_unit=normalized_unit,
        merge_cosurface=merge_cosurface,
        tol_mm=tol_mm,
        header_name=header_name,
        shell_closure=shell_closure,
        planar_caps=planar_caps,
        absorb_slivers_enabled=absorb_slivers,
        fit_budget_triangles=fit_budget_triangles,
        rescue_no_closed_shell=rescue_no_closed_shell,
        decoded_surfaces=decoded,
        decoded_error=decoded_error,
        store_circles=store_circles,
        store_circle_index=store_circle_index,
        e5_surfaces=e5_surfaces,
        closure_cache=closure_cache,
        fit_cache=fit_cache,
        refine_cache=refine_cache,
    )
    retry_budget = (
        RETRY_BUDGET_TRIANGLES
        if retry_budget_triangles is None
        else int(retry_budget_triangles)
    )
    fit_triangles = sum(len(group.triangles) for group in groups)
    has_solid_fallback = bool(store_records or framed)
    work_triangles = fit_triangles

    def _consume_retry_budget() -> bool:
        nonlocal work_triangles
        if retry_budget <= 0 or not has_solid_fallback or export.refusal is None:
            return True
        if work_triangles + fit_triangles > retry_budget:
            return False
        work_triangles += fit_triangles
        return True

    retry: dict[str, Any] = {}
    export, triangle_list = emit()
    arcs = export.refusal is None and any(
        export.metadata.get(key, {}).get("groups_replaced")
        for key in ("wall_fit", "wall_refit")
    )
    exact = use_stored_surfaces and (stored_surfaces or decoded)
    if (arcs and stored_surfaces) or (exact and export.refusal in STORED_SURFACE_RETRY):
        options: dict[str, Any] = {"stored_surfaces": stored_surfaces}
        budget_exhausted = False
        if stored_surfaces:
            if _consume_retry_budget():
                again, again_triangles = emit(**options)
            else:
                again, again_triangles = export, triangle_list
                budget_exhausted = True
        else:
            again, again_triangles = export, triangle_list
        if not budget_exhausted and decoded and not arcs and again.refusal is not None:
            if _consume_retry_budget():
                options["patches_first"] = True
                second = {"second_refusal": again.refusal} if stored_surfaces else {}
                again, again_triangles = emit(**options)
                again = _with_metadata(again, {"patches_first": True, **second})
            else:
                budget_exhausted = True
        if budget_exhausted:
            export = _with_metadata(
                export,
                {
                    "retry_budget_exceeded": True,
                    "retry_work_triangles": work_triangles,
                    "retry_budget_triangles": retry_budget,
                },
            )
        elif again.refusal is None and (
            not arcs or again.metadata.get("stored_surface_groups")
        ):
            retry = options
            export = (
                again
                if arcs
                else _with_metadata(again, {"first_refusal": export.refusal})
            )
            triangle_list = again_triangles
        elif not arcs:
            kept = {
                k: v
                for k, v in again.metadata.items()
                if k in ("patches_first", "second_refusal")
            }
            export = _with_metadata(
                export, {"stored_surface_retry": again.refusal, **kept}
            )
    if export.refusal is None and (export.metadata or {}).get("facet_pieces"):
        again, again_triangles = emit(repair_facets=True, **retry)
        error = (again.metadata or {}).get("facet_error")
        if again.refusal is None and not error:
            export = _with_metadata(again, {"facet_repair": "taken"})
            triangle_list = again_triangles
        else:
            export = _with_metadata(export, {"facet_repair": again.refusal or error})
    if framed and export.refusal is not None:
        name = header_name or DEFAULT_HEADER_NAME
        roads = {
            "framed_solids": lambda: _call_with_length_unit(
                framed_solid_step,
                framed,
                vertices,
                groups,
                name,
                length_unit=normalized_unit,
            )
        }
        if store_records:
            read = functools.partial(
                _call_with_length_unit,
                stored_solid_step,
                None,
                vertices,
                groups,
                name,
                store_records,
                length_unit=normalized_unit,
            )
            roads = {"stored_solids": read, **roads}
        first_refusal = export.refusal
        for road, write in roads.items():
            solid = write()
            if solid.refusal is None:
                export = _with_metadata(
                    solid, {"first_refusal": first_refusal, "road": road}
                )
                triangle_list = [
                    tuple(map(int, triangle[:3])) for triangle in triangles
                ]
                break
            export = _with_metadata(export, {road: solid.refusal})
    vertex_list = [tuple(float(component) for component in vertex) for vertex in vertices]
    return export, vertex_list, triangle_list


def emit_stored_solid_fallback(
    path: Path | str,
    *,
    header_name: str | None = None,
    length_unit: str | None = "MM",
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """Emit stored/framed solids directly against the original file mesh."""
    normalized_unit, unit_error = validate_step_length_unit(length_unit)
    if normalized_unit is None:
        return _refusal("unit-undetermined", {"detail": unit_error}), [], []

    data = None
    store_records = None
    framed = b""
    try:
        with open(path, "rb") as handle:
            data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        whole = in_one_piece(data)
        _summary, vertices, triangles, groups = export_mesh_with_faces(whole)
        framed = bytes(whole)
        try:
            store_records = read_records(whole)
        except TimeoutError:
            raise
        except Exception:  # noqa: BLE001 - framed_solid_step may still succeed
            store_records = None
    except TimeoutError:
        raise
    except Exception as exc:  # noqa: BLE001 - unreadable/undecodable part
        return _refusal(f"export-failed:{type(exc).__name__}: {exc}"), [], []
    finally:
        if data is not None:
            data.close()

    vertex_list = [tuple(float(component) for component in vertex) for vertex in vertices]
    triangle_list = [tuple(map(int, triangle[:3])) for triangle in triangles]
    name = header_name or DEFAULT_HEADER_NAME
    roads: dict[str, Any] = {
        "framed_solids": lambda: _call_with_length_unit(
            framed_solid_step,
            framed,
            vertices,
            groups,
            name,
            length_unit=normalized_unit,
        )
    }
    if store_records:
        read = functools.partial(
            _call_with_length_unit,
            stored_solid_step,
            None,
            vertices,
            groups,
            name,
            store_records,
            length_unit=normalized_unit,
        )
        roads = {"stored_solids": read, **roads}
    refusals: dict[str, Any] = {}
    for road, write in roads.items():
        try:
            solid = write()
        except TimeoutError:
            raise
        except Exception as exc:  # noqa: BLE001 - fail-closed fallback
            refusals[road] = f"{type(exc).__name__}: {exc}"
            continue
        if solid.refusal is None and solid.step_text:
            return (
                _with_metadata(solid, {"road": road, "validation_fallback": True}),
                vertex_list,
                triangle_list,
            )
        refusals[road] = solid.refusal or "empty-step-text"
    return (
        _refusal("stored-solid-fallback-refused", refusals),
        vertex_list,
        triangle_list,
    )


# ---------------------------------------------------------------------------
# Atomic STEP file writing & public API
# ---------------------------------------------------------------------------


def _write_step_atomically(out_path: Path | str, step_text: str) -> None:
    """Write STEP UTF-8 text atomically via a same-directory temp file."""
    target = Path(out_path)
    if target.exists() and not target.is_file():
        with open(target, "w", encoding="utf-8", newline="") as fh:
            fh.write(step_text)
        return
    tmp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_name = fh.name
            fh.write(step_text)
        os.replace(tmp_name, target)
        tmp_name = None
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def _refusal_detail(export: ExactStepExport) -> str:
    """Extract a human-readable detail message from a refused export."""
    detail = export.metadata.get("detail")
    if isinstance(detail, str) and detail:
        return detail
    refusal = export.refusal or "unknown-refusal"
    if refusal == "unfitted-faces" and "face_id" in export.metadata:
        return f"face {export.metadata['face_id']} has no fitted surface"
    if refusal.startswith("unsupported-surface:") and "face_id" in export.metadata:
        entity = refusal.split(":", 1)[1]
        return f"face {export.metadata['face_id']} uses unsupported surface {entity}"
    if refusal == "fit-budget-exceeded" and "fit_triangles" in export.metadata:
        return (
            f"mesh has {export.metadata['fit_triangles']} triangles, exceeding "
            f"fit budget {export.metadata.get('fit_budget_triangles')}"
        )
    return f"exact STEP export refused: {refusal}"


def export_step(
    path: Path | str,
    out_path: Path | str,
    *,
    length_unit: str | None = None,
    header_name: str | None = None,
    absorb_slivers: bool = False,
) -> dict[str, Any]:
    """Export ``path`` as an exact AP214 STEP solid written atomically to ``out_path``.

    Fail-closed: ``length_unit`` must be supplied explicitly (currently
    ``"mm"``, case-insensitive); ``None`` or any other unit raises
    :class:`ExportError` with ``error_class="unit-undetermined"`` and
    writes no output file.  Any refusal from the exact STEP pipeline
    raises :class:`ExportError` with the exact refusal class and writes no
    output file.

    Returns a deterministic summary dict containing ``schema_version``,
    ``format`` (``"step"``), ``length_unit``, ``length_unit_source``
    (``"caller-supplied"``), ``shell_count``, ``face_count``, and
    ``surface_counts``.
    """
    normalized_unit, unit_error = validate_step_length_unit(length_unit)
    if normalized_unit is None:
        raise ExportError("unit-undetermined", unit_error or "unit undetermined")

    export, _vertices, _triangles = emit_exact_step(
        Path(path),
        length_unit=normalized_unit,
        header_name=header_name,
        absorb_slivers=bool(absorb_slivers),
    )
    if export.refusal is not None:
        raise ExportError(export.refusal, _refusal_detail(export))
    if not export.step_text:
        raise ExportError(
            "render-failed:empty-step-text",
            "exact STEP emitter returned empty STEP text",
        )

    try:
        _write_step_atomically(out_path, export.step_text)
    except OSError as exc:
        raise ExportError("io-error", f"cannot write {out_path}: {exc}") from exc

    surface_counts = dict(
        sorted(collections.Counter(face.entity for face in export.faces).items())
    )
    return {
        "schema_version": 1,
        "format": "step",
        "length_unit": normalized_unit.lower(),
        "length_unit_source": "caller-supplied",
        "shell_count": export.shell_count,
        "face_count": len(export.faces),
        "surface_counts": surface_counts,
    }
