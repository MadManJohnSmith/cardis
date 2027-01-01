"""Production exact-STEP emitter adapter (dyn-09).

Connects the decoded mesh pipeline to the exact STEP writer::

    export_mesh_with_faces -> refine_face_groups (decoded pass)
    -> render_exact_solid_step

and exposes it under the cp-07b corpus-runner contract
(``--emitter MODULE:FUNC``)::

    emit_exact_step(path) -> (ExactStepExport, vertices, triangles)

The tuple form lets the runner apply the cp-00 metric (rules 1-3) to the
mesh the export came from.

Two design points this module owns:

* **Never raise for an expected file defect.**  A part that cannot be
  read/exported, has no closed shell, or carries a face without a fitted
  (or supported) surface returns an ``ExactStepExport`` whose
  ``step_text`` is empty and whose ``refusal`` names the reason
  (``export-failed:<err>``, ``no-closed-shell``, ``unfitted-faces``,
  ``unsupported-surface:<entity>``, ``render-failed:<err>``).
* **Face-key collision safety (dyn-scout-01).**  ``refine_face_groups``
  keys its surface map by ``(face_id, component_id)`` while the current
  ``exact_solid`` writer looks surfaces up by ``int`` face id.  When one
  ``face_id`` is split across several connected components the tuples
  collide after an ``int`` cast and the writer can pair a face with
  another component's surface.  This adapter re-indexes every distinct
  ``(face_id, component_id)`` pair to a deterministic unique integer
  (identity when there is no collision), rewrites the groups with
  ``dataclasses.replace`` and reports how many faces were re-indexed in
  the export metadata.

* **Decoded exact B-splines (dyn-134 phase 2).**  While the part bytes
  are still mapped, ``decode_exact_surfaces`` reads the part's exact
  B-spline records once; a non-empty tuple is threaded as
  ``decoded_surfaces`` into ``surface_fit.refine_face_groups``, whose
  final pass asks the shipped matcher only about groups the historical
  ladder left unfitted.  The historical plane/cylinder/split/co-surface
  decisions therefore stay byte-identical and an accepted surface is
  never replaced.  An empty tuple skips the pass (the pre-dyn-134
  pipeline), and any decoder defect is a logged fail-closed empty tuple,
  never an exception.
"""

from __future__ import annotations

import argparse
import dataclasses
import functools
import importlib.util
import json
import math
import mmap
import os
import sys
import tempfile
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, Iterable, Sequence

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
from catpart.brep.quadric_intersections import signed_distance as _surface_signed_distance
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
    join_same_cylinders,
    read_stored_surfaces,
    refine_with_stored_surfaces,
)
from catpart.brep.stored_topology import read_records
from catpart.brep.wall_fit import refit_walls
from catpart.brep.surface_fit import refine_face_groups
from catpart.geometry.export import export_mesh_with_faces
from catpart.geometry.mesh import signed_volume
from catpart.geometry.surface import decode_exact_surfaces
from catpart.stream_pieces import in_one_piece

__all__ = [
    "emit_exact_step",
    "emit_exact_step_no_decoded",
    "emit_exact_step_no_rescue",
    "emit_exact_step_no_retry_cache",
    "emit_stored_solid_fallback",
    "main",
]

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]

DEFAULT_HEADER_NAME = "catpart_exact_solid"

#: Opt-in sliver absorption (dyn-45): CLI ``--absorb-slivers`` or this env
#: variable set to ``1``.  Off by default.
ABSORB_SLIVERS_ENV = "CATPART_ABSORB_SLIVERS"

#: Deterministic cap on the fit work one part may request, in decoded
#: triangles.  It is a fail-closed budget, not a timeout: no clock is read,
#: so the same mesh always refuses at the same point.  Calibration from the
#: committed evidence: the largest completed non-timeout part in the dyn-28
#: census is 465,526 triangles, the slowest exact wave-5 part emits in
#: 2.59 s, and the three new wave-5 emitter timeouts are 484,980, 487,214
#: and 658,972 triangles.  475,000 sits between the completed population
#: and the new timeouts.  ``<= 0`` disables the cap.
FIT_BUDGET_TRIANGLES = 475_000  # metric-constant: ADR-0006

#: Deterministic cumulative retry work cap across passes in ``emit_exact_step``,
#: in decoded triangles.  Pass 1 always runs untouched; when a refused part
#: would exceed this cumulative triangle budget on a subsequent retry pass and
#: has ``store_records`` or ``framed`` bytes available, it proceeds directly to
#: ``stored_solid_step`` / ``framed_solid_step``.  ``<= 0`` disables the cap.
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


# ---------------------------------------------------------------------------
# Refusal / metadata helpers
# ---------------------------------------------------------------------------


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


#: Analytic surface entities whose infinite-surface distance is an O(1) lower bound.
_ANALYTIC_ENTITIES = frozenset(
    {
        "PLANE",
        "CYLINDRICAL_SURFACE",
        "CONICAL_SURFACE",
        "SPHERICAL_SURFACE",
        "TOROIDAL_SURFACE",
    }
)

#: Margin above Rule 3's 1e-3 mm vertex ceiling before refusing an excluded component.
_EXCLUDED_RULE3_LOWER_BOUND_MM = 1.001e-3

#: Internal metadata key carrying a deferred open-component refusal across retries.
_DEFERRED_EXCLUDED_KEY = "_deferred_excluded_refusal"


def _apply_deferred_excluded_refusal(export: ExactStepExport) -> ExactStepExport:
    """Apply and strip any deferred ``open-component-excluded`` refusal after retries."""
    if _DEFERRED_EXCLUDED_KEY not in export.metadata:
        return export
    metadata = dict(export.metadata)
    excluded_meta = metadata.pop(_DEFERRED_EXCLUDED_KEY)
    if export.refusal is None and excluded_meta is not None:
        return _refusal("open-component-excluded", {**metadata, **excluded_meta})
    return dataclasses.replace(export, metadata=metadata)


def _face_lb_for_point(
    point: Point,
    surface: FaceSurface,
    low: Point,
    high: Point,
    pad: float,
    surf_margin: float,
    threshold_mm: float,
) -> float:
    """Fast O(1) lower bound on distance from ``point`` to one emitted face."""
    px, py, pz = point
    limit = pad + threshold_mm
    dx = low[0] - px if px < low[0] else (px - high[0] if px > high[0] else 0.0)
    if dx > limit:
        return dx - pad
    dy = low[1] - py if py < low[1] else (py - high[1] if py > high[1] else 0.0)
    if dy > limit:
        return dy - pad
    dz = low[2] - pz if pz < low[2] else (pz - high[2] if pz > high[2] else 0.0)
    if dz > limit:
        return dz - pad
    box_lb = math.sqrt(dx * dx + dy * dy + dz * dz) - pad
    if box_lb > threshold_mm or surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS":
        return box_lb
    try:
        surf_lb = max(
            0.0,
            abs(_surface_signed_distance(surface, point)) - surf_margin,
        )
    except (TypeError, ValueError, ZeroDivisionError):
        surf_lb = 0.0
    return surf_lb if surf_lb > box_lb else box_lb


def _excluded_vertex_exceeds_rule3(
    vertices: Sequence[Sequence[float]],
    final_triangles: Sequence[Sequence[int]],
    solids: Sequence[Any],
    surfaces: dict[int, FaceSurface],
    threshold_mm: float = _EXCLUDED_RULE3_LOWER_BOUND_MM,
) -> float | None:
    """Return a provable lower-bound vertex distance > ``threshold_mm``, or ``None``.

    Only returns a distance when an excluded component's vertex is mathematically
    guaranteed to violate Rule 3's 1e-3 mm vertex-to-face ceiling against every
    emitted face (analytic infinite-surface distance / face AABB minus max edge
    length, or B-spline positive-weight control-point convex-hull AABB).
    """
    emitted_verts: set[int] = set()
    emitted_faces: list[tuple[Any, FaceSurface]] = []
    for solid in solids:
        for shell in (solid.outer, *solid.voids):
            for face in shell.faces:
                surface = surfaces.get(int(face.face_id))
                if surface is None:
                    return None
                emitted_faces.append((face, surface))
                for tri in face.triangles:
                    emitted_verts.add(int(tri[0]))
                    emitted_verts.add(int(tri[1]))
                    emitted_verts.add(int(tri[2]))

    if not emitted_faces:
        return None
    excluded_verts = sorted(
        {
            int(idx)
            for tri in final_triangles
            for idx in tri[:3]
            if int(idx) not in emitted_verts
        }
    )
    if not excluded_verts:
        return None

    face_bounds: list[tuple[FaceSurface, Point, Point, float, float]] = []
    for face, surface in emitted_faces:
        entity = surface.entity
        if entity == "B_SPLINE_SURFACE_WITH_KNOTS":
            weights = surface.params.get("weights")
            if weights is not None:
                has_w = False
                for row in weights:
                    for w in (row if isinstance(row, (list, tuple)) else (row,)):
                        fw = float(w)
                        if not math.isfinite(fw) or fw <= 0.0:
                            return None
                        has_w = True
                if not has_w:
                    return None
            lx = ly = lz = math.inf
            hx = hy = hz = -math.inf
            has_pole = False
            for row in surface.params.get("control_points", ()):
                for p in row:
                    px, py, pz = float(p[0]), float(p[1]), float(p[2])
                    if px < lx:
                        lx = px
                    if px > hx:
                        hx = px
                    if py < ly:
                        ly = py
                    if py > hy:
                        hy = py
                    if pz < lz:
                        lz = pz
                    if pz > hz:
                        hz = pz
                    has_pole = True
            if not has_pole:
                return None
            face_bounds.append((surface, (lx, ly, lz), (hx, hy, hz), 0.0, 0.0))
        elif entity in _ANALYTIC_ENTITIES:
            f_verts: set[int] = set()
            max_edge_sq = 0.0
            for tri in face.triangles:
                a, b, c = int(tri[0]), int(tri[1]), int(tri[2])
                f_verts.add(a)
                f_verts.add(b)
                f_verts.add(c)
                va, vb, vc = vertices[a], vertices[b], vertices[c]
                dx = va[0] - vb[0]
                dy = va[1] - vb[1]
                dz = va[2] - vb[2]
                d2 = dx * dx + dy * dy + dz * dz
                if d2 > max_edge_sq:
                    max_edge_sq = d2
                dx = vb[0] - vc[0]
                dy = vb[1] - vc[1]
                dz = vb[2] - vc[2]
                d2 = dx * dx + dy * dy + dz * dz
                if d2 > max_edge_sq:
                    max_edge_sq = d2
                dx = vc[0] - va[0]
                dy = vc[1] - va[1]
                dz = vc[2] - va[2]
                d2 = dx * dx + dy * dy + dz * dz
                if d2 > max_edge_sq:
                    max_edge_sq = d2
            if not f_verts:
                return None
            lx = ly = lz = math.inf
            hx = hy = hz = -math.inf
            surf_margin = 0.0
            is_plane = entity == "PLANE"
            max_dev = 0.0
            for vi in f_verts:
                v = vertices[vi]
                px, py, pz = float(v[0]), float(v[1]), float(v[2])
                if px < lx:
                    lx = px
                if px > hx:
                    hx = px
                if py < ly:
                    ly = py
                if py > hy:
                    hy = py
                if pz < lz:
                    lz = pz
                if pz > hz:
                    hz = pz
                if is_plane:
                    # _split_nonplanar_plane_faces can split a fitted plane into
                    # per-triangle planes passing through the face's vertices, so
                    # emitted points can sit up to max_mm (or vertex deviation)
                    # closer than the fitted plane.
                    try:
                        dev = abs(_surface_signed_distance(surface, (px, py, pz)))
                        if dev > max_dev:
                            max_dev = dev
                    except (TypeError, ValueError, ZeroDivisionError):
                        pass
            if is_plane:
                surf_margin = max(0.0, float(surface.max_mm), max_dev)
            pad = math.sqrt(max_edge_sq) + exact_solid.CORNER_REFIT_TOLERANCE_MM
            face_bounds.append((surface, (lx, ly, lz), (hx, hy, hz), pad, surf_margin))
        else:
            return None

    last_hit = 0
    n_faces = len(face_bounds)
    for idx in excluded_verts:
        raw = vertices[idx]
        point: Point = (float(raw[0]), float(raw[1]), float(raw[2]))
        surface, low, high, pad, surf_margin = face_bounds[last_hit]
        min_lb = _face_lb_for_point(
            point, surface, low, high, pad, surf_margin, threshold_mm
        )
        if min_lb <= threshold_mm:
            continue
        for fi in range(n_faces):
            if fi == last_hit:
                continue
            surface, low, high, pad, surf_margin = face_bounds[fi]
            face_lb = _face_lb_for_point(
                point, surface, low, high, pad, surf_margin, threshold_mm
            )
            if face_lb < min_lb:
                min_lb = face_lb
                if min_lb <= threshold_mm:
                    last_hit = fi
                    break
        if min_lb > threshold_mm:
            return min_lb
    return None


def _signed_mesh_volume(
    vertices: Sequence[Sequence[float]],
    triangles: Sequence[Sequence[int]],
) -> float:
    """Signed volume of the triangle soup, matching Rule 3's reference metric."""
    if triangles and len(triangles[0]) != 3:
        triangles = [(int(tri[0]), int(tri[1]), int(tri[2])) for tri in triangles]
    return signed_volume(vertices, triangles)  # type: ignore[arg-type]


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
    """Fetch a fitted surface for ``(face_id, component_id)``.

    The contract key is the tuple; an int-keyed map (an older or future
    ``refine_face_groups`` shape) is accepted as a compatibility fallback.
    """
    if key in fitted:
        return fitted[key]
    return fitted.get(key[0])


def _reindex_face_keys(
    groups: Sequence[FaceGroup],
    fitted: dict[Any, FaceSurface | None],
) -> tuple[tuple[FaceGroup, ...], dict[int, FaceSurface | None], dict[str, Any]]:
    """Give every distinct ``(face_id, component_id)`` pair a unique int id.

    Without a collision the id is the original ``face_id`` (identity).
    With a collision (one face id split across components) the colliding
    pairs get fresh ids above the largest existing face id, in first
    appearance order, so the mapping is deterministic.  The returned
    surface map is keyed by the same unique ids the rewritten groups
    carry, which is exactly what ``exact_solid._surface_lookup`` expects.
    """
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
        dataclasses.replace(group, face_id=unique_for[(group.face_id, group.component_id)])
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
    """Run :func:`close_shells` before fitting; never raises.

    Returns the (possibly repaired) pool, the *flat* triangle list the
    repaired groups describe, the groups, and a metadata dict.  When
    nothing changes the input lists are returned untouched, so the
    closed-mesh fast path keeps the corpus exporter byte-identical.
    """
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
            {"shell_closure": True, "shell_closure_refused": f"{type(exc).__name__}: {exc}"},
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


#: Refusals that a wall of raised text can cause (#1191).
WALL_REFUSALS = ("edge-spline-exceeded", "unfitted-faces")


def _emit_with_walls(
    vertices: Sequence[Point],
    refined: Sequence[FaceGroup],
    fitted: dict[Any, FaceSurface | None],
    refusal: str,
    base: dict[str, Any],
    tol_mm: float,
    header_name: str | None,
    store_circles: Any,
) -> ExactStepExport | None:
    """One more try for a refused part, with its thin walls refitted.

    ``None`` when the part has no such wall or is refused again: the caller
    then returns its own refusal, so this can only turn a refusal into a STEP.
    """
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
            _surface_refusal(surfaces.get(int(face.face_id))) is not None for face in faces
        ):
            return None
        export = exact_solid.render_exact_solid_step(
            vertices,
            rewritten,
            surfaces,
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
        export, {**base, **renumbered, "wall_refit": {**stats, "refusal_before": refusal}}
    )


def _emit_from_groups(
    vertices: Sequence[Sequence[float]],
    triangles: Sequence[Sequence[int]],
    groups: Sequence[FaceGroup],
    *,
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
    join_cylinders: bool = False,
    defer_excluded_refusal: bool = False,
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
    """Fit, re-index and render already-exported mesh geometry.

    This is the in-memory half of :func:`emit_exact_step`; the CLI's
    ``--selftest`` and the tests drive it directly with synthetic solids.
    The second return value is the flat triangle list of the geometry
    actually exported (closure may split or cap triangles), so the
    corpus runner's mesh-volume / rule-3 cross-check sees the same
    surface the STEP writer did.

    ``fit_budget_triangles`` is the deterministic work cap described by
    :data:`FIT_BUDGET_TRIANGLES`; ``None`` uses the module constant and a
    value ``<= 0`` disables it.  A mesh over the cap refuses before shell
    closure or any fit is attempted.
    ``require_identity_face_ids`` refuses if refinement assigns any output
    face a new id instead of preserving its input id.

    ``rescue_no_closed_shell`` (dyn-126) retries one no-solids part with
    the opt-in planar-cap closure step.  The retry only runs after a
    no-cap attempt found zero closed components, and it is accepted only
    when ``close_shells`` itself added at least one cap and every
    component of the part ended closed (its own fail-closed gates).  The
    same step also gets one try when closed components rendered but open
    ones were left out (#866, #868); a refusal there keeps the first
    export.  A part with no open component never takes either path.

    ``decoded_surfaces`` is the exact B-spline tuple decoded from the
    part bytes (dyn-134 phase 2).  When it is non-empty it is forwarded
    to :func:`catpart.brep.surface_fit.refine_face_groups`, which tries
    the records only on groups the historical ladder left unfitted; when
    it is empty the call is the historical one, so a part without
    decodable bytes behaves exactly as before.

    ``stored_surfaces`` (#1202) are the exact cylinders, cones and tori of
    the file.  When given, a curved face that lies on one takes it, and only
    the other faces go to the ladder.

    ``e5_surfaces`` (#1217) are the curved surfaces and the planes of the E5
    records.  The metadata says how many regions of the part are facets on one
    of them (``facet_pieces``), and ``repair_facets`` makes one face of each.
    """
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
    # Attempt 1 keeps the pre-dyn-126 pipeline (no caps).  Only when it
    # finds zero closed components do we retry with the opt-in planar-cap
    # step; that step is accepted by close_shells only when every
    # component of the part becomes closed, manifold, consistently wound
    # and non-zero in volume.  The metric validator remains the final
    # gate, so a rescue that does not validate is not a pass.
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
                # With no accepted cap the retry pool is bit-identical to
                # the first attempt (same closure fixpoint); refuse
                # without paying for a second fit.
                return (
                    _refusal(
                        "no-closed-shell",
                        {**base, "detail": first_detail or "no closed manifold component"},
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
            # The runner's per-part cap (cp-07c) must stay a timeout row, not
            # be folded into the structured refusal taxonomy by this catch.
            raise
        except TwoPatches as exc:
            # Before the steps below, which give a face without a surface a fitted one.
            return _refusal("unfitted-faces", {**base, "detail": str(exc)}), final_triangles
        except Exception as exc:  # noqa: BLE001 - a fit defect is a refusal, not a crash
            return _refusal(f"fit-failed:{type(exc).__name__}: {exc}", base), final_triangles
        base["refined_group_count"] = len(refined)
        if stored_surfaces is not None:
            base["stored_surface_groups"] = stored_count
            joined_groups, joined_fits, joined = join_same_cylinders(refined, fitted)
            if joined:
                base["same_cylinder_faces"] = joined
                if join_cylinders:
                    refined, fitted = joined_groups, joined_fits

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
            # N-428: groups the ladder left unfitted get one more try from
            # coaxial store-circle pairs, at the unchanged ``tol_mm`` gate.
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

        # #1191: a wall with vertical edges cannot be a cone or a leaning cylinder.
        try:
            refined, fitted, wall_stats = refit_walls(vertices, refined, fitted, tol_mm=tol_mm)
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
            return _refusal(f"topology-failed:{type(exc).__name__}: {exc}", base), final_triangles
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
                            vertices, refined, fitted, reason, base, tol_mm, header_name, store_circles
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
                part_name=header_name or DEFAULT_HEADER_NAME,
                store_circles=store_circles,
            )
        except TimeoutError:
            raise
        except Exception as exc:  # noqa: BLE001 - render defects are refusals
            return _refusal(f"render-failed:{type(exc).__name__}: {exc}", base), final_triangles
        if export.refusal is not None:
            walls = _emit_with_walls(
                vertices, refined, fitted, export.refusal, base, tol_mm, header_name, store_circles
            )
            if walls is not None:
                return walls, final_triangles
        if export.refusal is None and not export.step_text:
            return _refusal("render-failed:empty-step-text", base), final_triangles
        if extraction.excluded and export.refusal is None:
            if attempt_index + 1 < len(cap_attempts):
                capped_vertices, capped_triangles, capped_groups, closure = _cached_shell_closure(
                    vertices, triangles, groups, enabled=True, planar_caps_flag=True
                )
                if closure.get("shell_closure_planar_caps"):
                    capped, capped_triangles = _emit_from_groups(
                        capped_vertices,
                        capped_triangles,
                        capped_groups,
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
                        join_cylinders=join_cylinders,
                        defer_excluded_refusal=defer_excluded_refusal,
                    )
                    if capped.refusal is None:
                        return (
                            _with_metadata(
                                capped, {**closure, "rescue_dropped_components": True}
                            ),
                            capped_triangles,
                        )
            exceeded_lb = _excluded_vertex_exceeds_rule3(
                vertices, final_triangles, extraction.solids, surfaces
            )
            if exceeded_lb is not None:
                details = "; ".join(
                    f"component {item.component_id}: {item.reason} ({item.detail})"
                    for item in extraction.excluded
                )
                excluded_meta = {
                    "excluded_component_count": len(extraction.excluded),
                    "excluded_min_dist_lb_mm": exceeded_lb,
                    "detail": details,
                }
                if defer_excluded_refusal:
                    base[_DEFERRED_EXCLUDED_KEY] = excluded_meta
                else:
                    return (
                        _refusal("open-component-excluded", {**base, **excluded_meta}),
                        final_triangles,
                    )
        if export.refusal is None and not defer_excluded_refusal:
            mesh_volume = _signed_mesh_volume(vertices, final_triangles)
            if not math.isfinite(mesh_volume) or mesh_volume <= 0.0:
                return (
                    _refusal(
                        "non-positive-mesh-volume",
                        {**base, "mesh_volume_mm3": mesh_volume},
                    ),
                    final_triangles,
                )
        return _with_metadata(export, base), final_triangles
    raise AssertionError("unreachable: every cap attempt returns")


def emit_exact_step(
    path: Path,
    *,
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
    """Emit one CATPart as an exact STEP solid (corpus-runner contract).

    Returns ``(export, vertices, triangles)``.  Expected file defects
    never raise: they come back as an ``ExactStepExport`` with an empty
    ``step_text`` and a named ``refusal`` (see the module docstring).
    ``absorb_slivers`` defaults to ``CATPART_ABSORB_SLIVERS=1``.
    ``fit_budget_triangles`` is forwarded to :func:`_emit_from_groups`
    (``None`` uses :data:`FIT_BUDGET_TRIANGLES`, ``<= 0`` disables it).
    ``rescue_no_closed_shell`` enables the dyn-126 planar-cap retry for
    parts whose no-cap closure found no closed component.
    ``use_decoded_surfaces`` (default on) reads the part's exact B-spline
    records while the bytes are mapped and routes them into the decoded
    ladder; the A/B arm ``emit_exact_step_no_decoded`` turns it off, which
    is the historical ``refine_face_groups`` pipeline.
    ``use_store_circles`` (default on, N-448) indexes the part's decoded
    store circles while the bytes are mapped and offers them to the
    renderer for edges the intersection ladder refuses with
    ``edge-spline-exceeded``; the A/B arm
    ``emit_exact_step_no_store_curves`` turns it off.
    ``use_store_faces`` (default on, N-428) offers the same index to
    face groups the fit ladder left unfitted (coaxial circle pairs as
    exact cylinders/cones or as extra fit seeds, gate unchanged); it
    needs ``use_store_circles`` and the A/B arm
    ``emit_exact_step_no_store_faces`` turns it off.
    ``use_stored_surfaces`` (default on, #1202) runs a part again with the
    exact surfaces that the file stores when the first run ends in one of
    :data:`STORED_SURFACE_RETRY`, or when a wall got a fitted arc
    (:func:`refit_walls`, #1191).  The second result counts only when it is
    not a refusal, and the metadata says how it ended; the A/B arm ``emit_exact_step_no_stored_surfaces`` turns
    it off.  When it is refused, a last run takes the
    stored B-spline patches before any fit, and keeps the edges between tangent
    faces on their vertices (#1238).
    ``use_facet_repair`` (default on, #1217) runs a part that has facets on a
    stored curved surface once more, with one face for each region of them.
    The first result stays when the writer refuses the second; the A/B arm
    ``emit_exact_step_no_facet_repair`` turns it off.
    ``use_stored_solids`` (default on, #1281) writes the solids that the file
    stores when every road from the mesh ends in a refusal.  The mesh stays as
    the file has it, so Rule 3 compares two readings.  A part of an older
    version has them in framed records (#1283), which are read only then.  The
    A/B arm ``emit_exact_step_no_stored_solids`` turns both off.
    """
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
        # SIGALRM raised by the runner's per-part cap: let it through.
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
        defer_excluded_refusal=True,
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

    def repair_the_facets(
        export: ExactStepExport, triangle_list: list[Triangle], retry: dict[str, Any]
    ) -> tuple[ExactStepExport, list[Triangle]]:
        if export.refusal is not None or not (export.metadata or {}).get("facet_pieces"):
            return export, triangle_list
        again, again_triangles = emit(repair_facets=True, **retry)
        error = (again.metadata or {}).get("facet_error")
        if again.refusal is None and not error:
            return _with_metadata(again, {"facet_repair": "taken"}), again_triangles
        return _with_metadata(export, {"facet_repair": again.refusal or error}), triangle_list

    retry: dict[str, Any] = {}
    join_options: dict[str, Any] = {}
    export, triangle_list = emit()
    # A fitted arc is a surface that nobody stored, so the file goes first (#1191).
    arcs = export.refusal is None and any(
        export.metadata.get(key, {}).get("groups_replaced") for key in ("wall_fit", "wall_refit")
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
            # With no stored surface it is the first try again.
            again, again_triangles = export, triangle_list
        if not budget_exhausted and decoded and not arcs and again.refusal is not None:
            if _consume_retry_budget():
                # Only now: these rules can spoil a part that the second try writes (#1291).
                options["patches_first"] = True
                second = {"second_refusal": again.refusal} if stored_surfaces else {}
                again, again_triangles = emit(**options)
                again = _with_metadata(again, {"patches_first": True, **second})
            else:
                budget_exhausted = True
        if not arcs and again.refusal is not None and again.metadata.get("same_cylinder_faces"):
            join_options = {**options, "join_cylinders": True}
        if budget_exhausted:
            export = _with_metadata(
                export,
                {
                    "retry_budget_exceeded": True,
                    "retry_work_triangles": work_triangles,
                    "retry_budget_triangles": retry_budget,
                },
            )
        elif again.refusal is None and (not arcs or again.metadata.get("stored_surface_groups")):
            retry = options
            export = again if arcs else _with_metadata(again, {"first_refusal": export.refusal})
            triangle_list = again_triangles
        elif not arcs:
            kept = {k: v for k, v in again.metadata.items() if k in ("patches_first", "second_refusal")}
            export = _with_metadata(export, {"stored_surface_retry": again.refusal, **kept})
    export, triangle_list = repair_the_facets(export, triangle_list, retry)
    export = _apply_deferred_excluded_refusal(export)
    if framed and export.refusal is not None:
        name = header_name or "catpart_exact_solid"
        roads = {"framed_solids": lambda: framed_solid_step(framed, vertices, groups, name)}
        if store_records:
            read = functools.partial(stored_solid_step, None, vertices, groups, name, store_records)
            roads = {"stored_solids": read, **roads}
        first_refusal = export.refusal
        for road, write in roads.items():
            solid = write()
            if solid.refusal is None:
                export = _with_metadata(solid, {"first_refusal": first_refusal, "road": road})
                triangle_list = [tuple(map(int, triangle[:3])) for triangle in triangles]
                break
            export = _with_metadata(export, {road: solid.refusal})
    if join_options and export.refusal is not None:
        # Last of all, one face for the faces that touch on one stored cylinder:
        # no part that another road writes changes or waits for this try.
        if _consume_retry_budget():
            joined_try, joined_triangles = emit(**join_options)
            if joined_try.refusal is None:
                joined_try = _with_metadata(joined_try, {"first_refusal": export.refusal})
                export, triangle_list = repair_the_facets(joined_try, joined_triangles, join_options)
                export = _apply_deferred_excluded_refusal(export)
        else:
            export = _with_metadata(
                export,
                {
                    "retry_budget_exceeded": True,
                    "retry_work_triangles": work_triangles,
                    "retry_budget_triangles": retry_budget,
                },
            )
    vertex_list = [tuple(float(component) for component in vertex) for vertex in vertices]
    if export.refusal is None and triangle_list:
        mesh_volume = _signed_mesh_volume(vertex_list, triangle_list)
        if not math.isfinite(mesh_volume) or mesh_volume <= 0.0:
            export = _refusal(
                "non-positive-mesh-volume",
                {**export.metadata, "mesh_volume_mm3": mesh_volume},
            )
    return export, vertex_list, triangle_list


def emit_stored_solid_fallback(
    path: Path,
    *,
    header_name: str | None = None,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """Emit stored/framed solids directly against the original file mesh.

    Used by ``exact_step_corpus_run.py`` when the primary mesh-road STEP fails
    OCCT Rule 2, Rule 3, or triggers a validator worker timeout.  Returns the
    original file mesh so Rule 3 compares the fallback solid against the
    unmodified mesh with unchanged tolerances.
    """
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
        "framed_solids": lambda: framed_solid_step(framed, vertices, groups, name)
    }
    if store_records:
        read = functools.partial(
            stored_solid_step, None, vertices, groups, name, store_records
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
    return _refusal("stored-solid-fallback-refused", refusals), vertex_list, triangle_list


emit_exact_step.stored_solid_fallback = emit_stored_solid_fallback  # type: ignore[attr-defined]


def emit_exact_step_no_retry_cache(
    path: Path,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """A/B 'before' arm: disable retry caching, retry work cap, and validation fallback."""
    kwargs["use_retry_cache"] = False
    kwargs["retry_budget_triangles"] = 0
    return emit_exact_step(path, **kwargs)


def emit_exact_step_no_decoded(
    path: Path,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """A/B 'before' arm for dyn-134: the pre-wiring pipeline (no decoded)."""
    kwargs["use_decoded_surfaces"] = False
    return emit_exact_step(path, **kwargs)


def emit_exact_step_no_store_faces(
    path: Path,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """A/B 'before' arm for N-428: no store-circle face fallback."""
    kwargs["use_store_faces"] = False
    return emit_exact_step(path, **kwargs)


def emit_exact_step_no_stored_surfaces(
    path: Path,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """A/B 'before' arm for #1202: no second try with the stored surfaces."""
    kwargs["use_stored_surfaces"] = False
    return emit_exact_step(path, **kwargs)


def emit_exact_step_no_facet_repair(
    path: Path,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """A/B 'before' arm for #1217: facets stay facets."""
    kwargs["use_facet_repair"] = False
    return emit_exact_step(path, **kwargs)


def emit_exact_step_no_stored_solids(
    path: Path,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """A/B 'before' arm for #1281: only the roads that start from the mesh."""
    kwargs["use_stored_solids"] = False
    return emit_exact_step(path, **kwargs)


def emit_exact_step_sense_blind_cylinders(
    path: Path,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """A/B 'before' arm for N-474: keep cylinder fits with no outward side."""
    from catpart.brep import surface_fit

    previous = surface_fit.CYL_REJECT_UNDECIDED_SENSE
    surface_fit.CYL_REJECT_UNDECIDED_SENSE = False
    try:
        return emit_exact_step(path, **kwargs)
    finally:
        surface_fit.CYL_REJECT_UNDECIDED_SENSE = previous


def emit_exact_step_bspline_loops_by_point_normal(
    path: Path,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """A/B 'before' arm for N-475: B-spline loops against one point normal."""
    from catpart.brep import exact_solid

    previous = exact_solid.BSPLINE_LOOPS_BY_AREA_VECTOR
    exact_solid.BSPLINE_LOOPS_BY_AREA_VECTOR = False
    try:
        return emit_exact_step(path, **kwargs)
    finally:
        exact_solid.BSPLINE_LOOPS_BY_AREA_VECTOR = previous


def emit_exact_step_direction_bound_chain_split(
    path: Path,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """A/B 'before' arm for N-472: closed-chain cuts follow the face's walk."""
    from catpart.brep import exact_solid

    previous = exact_solid.CLOSED_CHAIN_SPLIT_DIRECTION_FREE
    exact_solid.CLOSED_CHAIN_SPLIT_DIRECTION_FREE = False
    try:
        return emit_exact_step(path, **kwargs)
    finally:
        exact_solid.CLOSED_CHAIN_SPLIT_DIRECTION_FREE = previous


def emit_exact_step_refuse_interior_cone_apex(
    path: Path,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """A/B 'before' arm for N-471: refuse a cone apex interior to its wire."""
    from catpart.brep import exact_solid

    previous = exact_solid.CONE_APEX_REFUSE_INTERIOR
    exact_solid.CONE_APEX_REFUSE_INTERIOR = True
    try:
        return emit_exact_step(path, **kwargs)
    finally:
        exact_solid.CONE_APEX_REFUSE_INTERIOR = previous


def emit_exact_step_refuse_closed_sphere(
    path: Path,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """A/B 'before' arm for N-473: refuse a closed sphere face (no seam)."""
    from catpart.brep import exact_solid

    previous = exact_solid.SPHERE_CLOSED_SEAM
    exact_solid.SPHERE_CLOSED_SEAM = False
    try:
        return emit_exact_step(path, **kwargs)
    finally:
        exact_solid.SPHERE_CLOSED_SEAM = previous


def emit_exact_step_fixed_bspline_nearest_scan(
    path: Path,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """A/B 'before' arm for N-476: the fixed 6-step B-spline nearest scan."""
    from catpart.brep import exact_solid

    previous = exact_solid.BSPLINE_NEAREST_SPAN_SEEDS
    exact_solid.BSPLINE_NEAREST_SPAN_SEEDS = False
    try:
        return emit_exact_step(path, **kwargs)
    finally:
        exact_solid.BSPLINE_NEAREST_SPAN_SEEDS = previous


def emit_exact_step_no_store_curves(
    path: Path,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """A/B 'before' arm for N-448: no store-circle edge fallback."""
    kwargs["use_store_circles"] = False
    return emit_exact_step(path, **kwargs)


def emit_exact_step_no_rescue(
    path: Path,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """A/B 'before' arm for dyn-126: the pre-rescue no-cap pipeline."""
    kwargs["rescue_no_closed_shell"] = False
    return emit_exact_step(path, **kwargs)


def emit_exact_step_before(
    path: Path,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """A/B 'before' arm: the pre-dyn-28 pipeline (closure disabled)."""
    kwargs["shell_closure"] = False
    return emit_exact_step(path, **kwargs)


def emit_exact_step_with_closure(
    path: Path,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """'After' arm: closure with the measured planar-cap step enabled."""
    kwargs["shell_closure"] = True
    kwargs.setdefault("planar_caps", True)
    return emit_exact_step(path, **kwargs)


# ---------------------------------------------------------------------------
# Validator bridge (scripts/triage is not a package)
# ---------------------------------------------------------------------------


def _load_validate_module() -> ModuleType:
    path = Path(__file__).with_name("exact_step_validate.py")
    spec = importlib.util.spec_from_file_location("exact_step_validate", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load validator module from {path}")
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolves annotations through sys.modules on 3.14; a
    # module executed without being registered breaks @dataclass.
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


def _validate_export(
    export: ExactStepExport,
    vertices: Sequence[Sequence[float]],
    triangles: Sequence[Sequence[int]],
    occ_python: str | None,
) -> dict[str, Any]:
    """Run the cp-00 metric on an emitted export; never raises."""
    if export.refusal is not None or not export.step_text:
        return {"ok": False, "refusal": export.refusal or "empty-step-text"}
    validate = _load_validate_module()
    try:
        validator = validate.PersistentOCCTValidator(occ_python=occ_python)
    except Exception as exc:  # noqa: BLE001 - missing OCCT is a reported skip
        return {"ok": False, "refusal": f"occt-unavailable: {exc}"}
    try:
        with tempfile.TemporaryDirectory(prefix="exact-step-emitter-") as directory:
            step_path = Path(directory) / "part.stp"
            step_path.write_text(export.step_text, encoding="utf-8")
            with validator:
                result = validate.validate_exact_step(
                    validator,
                    step_path,
                    vertices=[list(vertex) for vertex in vertices],
                    triangles=[list(triangle) for triangle in triangles],
                )
    except Exception as exc:  # noqa: BLE001 - validation defects are reported
        return {"ok": False, "refusal": f"validation-failed:{type(exc).__name__}: {exc}"}
    finally:
        validator.close()
    return result.to_dict()


# ---------------------------------------------------------------------------
# Synthetic selftest solid
# ---------------------------------------------------------------------------


def _cross(a: Point, b: Point) -> Point:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _sub(a: Point, b: Point) -> Point:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a: Point, b: Point) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _quad_triangles(
    quad: Sequence[Point], normal: Point
) -> tuple[Triangle, Triangle]:
    """Triangulate a planar quad with winding aligned to ``normal``."""
    points = list(quad)
    if _dot(_cross(_sub(points[1], points[0]), _sub(points[2], points[0])), normal) < 0:
        points = [points[0], points[3], points[2], points[1]]
    return (
        (points[0], points[1], points[2]),
        (points[0], points[2], points[3]),
    )


def _box_geometry(
    origin: Point = (0.0, 0.0, 0.0),
    size: Point = (10.0, 10.0, 10.0),
    *,
    face_id_offset: int = 0,
    component_id: int = 0,
) -> tuple[list[Point], list[Triangle], list[FaceGroup]]:
    """A planar box as ``(vertices, triangles, groups)``, one group per face."""
    x0, y0, z0 = origin
    x1, y1, z1 = x0 + size[0], y0 + size[1], z0 + size[2]
    faces: list[tuple[list[Point], Point]] = [
        ([(x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)], (0.0, 0.0, -1.0)),
        ([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], (0.0, 0.0, 1.0)),
        ([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], (0.0, -1.0, 0.0)),
        ([(x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0)], (0.0, 1.0, 0.0)),
        ([(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)], (-1.0, 0.0, 0.0)),
        ([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)], (1.0, 0.0, 0.0)),
    ]
    vertices: list[Point] = []
    index: dict[Point, int] = {}

    def vertex(point: Point) -> int:
        if point not in index:
            index[point] = len(vertices)
            vertices.append(point)
        return index[point]

    groups: list[FaceGroup] = []
    for face_index, (quad, normal) in enumerate(faces):
        triangles = tuple(
            (vertex(a), vertex(b), vertex(c))
            for a, b, c in _quad_triangles(quad, normal)
        )
        groups.append(
            FaceGroup(
                face_id=face_id_offset + face_index,
                component_id=component_id,
                triangles=triangles,
                provenance="record",
            )
        )
    flat = [triangle for group in groups for triangle in group.triangles]
    return vertices, flat, groups


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------


def _run_selftest(occ_python: str | None) -> int:
    failures: list[str] = []

    vertices, triangles, groups = _box_geometry()
    export, _final_triangles = _emit_from_groups(
        vertices, triangles, groups, shell_closure=False
    )
    if export.refusal is not None:
        failures.append(f"planar box refused: {export.refusal}")
    elif not export.step_text:
        failures.append("planar box produced empty STEP text")

    try:
        validate = _load_validate_module()
        rule1 = validate.analyze_rule1(export.step_text)
        if not rule1.ok:
            failures.append(f"rule 1 failed: {rule1.refusal}")
        elif rule1.by_surface != {"PLANE": 6}:
            failures.append(f"rule 1 surfaces: got {rule1.by_surface}, want PLANE x6")
    except Exception as exc:  # noqa: BLE001 - selftest reports, never raises
        failures.append(f"validator load failed: {type(exc).__name__}: {exc}")

    # Collision: two boxes sharing the same face_id sequence.
    vertices_a, triangles_a, groups_a = _box_geometry(component_id=0)
    vertices_b, triangles_b, groups_b = _box_geometry(
        origin=(20.0, 0.0, 0.0), component_id=1
    )
    combined_groups = groups_a + groups_b
    fitted: dict[Any, FaceSurface | None] = {}
    for group in combined_groups:
        normal = (0.0, 0.0, 1.0)
        fitted[(group.face_id, group.component_id)] = FaceSurface(
            entity="PLANE",
            params={"origin": (0.0, 0.0, 0.0), "normal": normal},
            same_sense=True,
            provenance="fitted",
            rms_mm=0.0,
            max_mm=0.0,
        )
    _rewritten, surfaces, stats = _reindex_face_keys(combined_groups, fitted)
    if stats["face_id_collisions"] != 6:
        failures.append(f"collision count: got {stats['face_id_collisions']}, want 6")
    if stats["reindexed_faces"] != 12:
        failures.append(f"reindexed faces: got {stats['reindexed_faces']}, want 12")
    if len(surfaces) != 12:
        failures.append(f"unique surfaces: got {len(surfaces)}, want 12")

    # OFFSET_SURFACE is outside the cp-00 contract and has no emitter:
    # this exercises the same refusal branch the old B-spline fixture did
    # before cp-08c made fitted B-spline patches emittable.
    unsupported = SimpleNamespace(entity="OFFSET_SURFACE")
    reason = _surface_refusal(unsupported)
    if reason != "unsupported-surface:OFFSET_SURFACE":
        failures.append(f"unsupported surface not refused: {reason}")
    supported = _supported_entities()
    for entity in (
        "SPHERICAL_SURFACE",
        "TOROIDAL_SURFACE",
        "SURFACE_OF_REVOLUTION",
        "B_SPLINE_SURFACE_WITH_KNOTS",
    ):
        if entity not in supported:
            failures.append(f"support probe omits {entity}")
    if _surface_refusal(None) != "unfitted-faces":
        failures.append("missing surface is not reported as unfitted-faces")

    if occ_python is not None or (
        Path.home() / ".local/share/catpart-occ/bin/python"
    ).is_file():
        validation = _validate_export(export, vertices, triangles, occ_python)
        if not validation.get("ok"):
            failures.append(f"OCCT validation failed: {validation.get('refusal')}")

    if failures:
        for failure in failures:
            print(f"selftest FAIL: {failure}", file=sys.stderr)
        return 1
    suffix = " (+ OCCT rules 2/3)" if occ_python is not None else ""
    print(
        "selftest OK: planar box emission, rule 1, face_id collision "
        f"re-indexing, unsupported-surface refusal{suffix}"
    )
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Exact STEP emitter adapter (dyn-09): decoded mesh -> "
        "fitted surfaces -> exact AP214 solid."
    )
    parser.add_argument("--part", help="CATPart file to emit")
    parser.add_argument("--out-stp", help="write the emitted STEP text here")
    parser.add_argument(
        "--validate", action="store_true", help="run the cp-00 OCCT metric"
    )
    parser.add_argument(
        "--occ-python", help="OCCT venv interpreter (see exact_step_validate.py)"
    )
    parser.add_argument("--json", action="store_true", help="emit JSON")
    parser.add_argument(
        "--absorb-slivers",
        action="store_true",
        help="absorb unfitted sliver face groups into a fitting neighbour (dyn-45)",
    )
    parser.add_argument(
        "--selftest", action="store_true", help="synthetic self-test, no part needed"
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.selftest:
        return _run_selftest(args.occ_python)
    if not args.part:
        parser.print_help()
        return 2

    export, vertices, triangles = emit_exact_step(
        Path(args.part),
        absorb_slivers=args.absorb_slivers or None,
    )
    if export.step_text and args.out_stp:
        Path(args.out_stp).write_text(export.step_text, encoding="utf-8")

    validation = None
    if args.validate:
        validation = _validate_export(export, vertices, triangles, args.occ_python)

    payload = {
        "part": str(args.part),
        "refusal": export.refusal,
        "shell_count": export.shell_count,
        "faces": len(export.faces),
        "metadata": export.metadata,
        "validation": validation,
    }
    if args.json:
        print(json.dumps(payload))
    else:
        print(f"part: {payload['part']}")
        print(f"refusal: {export.refusal}")
        print(f"shells: {export.shell_count}  faces: {len(export.faces)}")
        if export.metadata:
            print(f"metadata: {json.dumps(export.metadata, sort_keys=True)}")
        if validation is not None:
            print(f"validation: {json.dumps(validation, sort_keys=True)}")
    return 0 if export.refusal is None else 1


if __name__ == "__main__":
    sys.exit(main())
