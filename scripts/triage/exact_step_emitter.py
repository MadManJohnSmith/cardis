"""Production exact-STEP emitter adapter (dyn-09).

Thin compatibility wrapper around :mod:`catpart.export.step` for the cp-07b
corpus runner, A/B arms, OCCT validation bridge, and ``--selftest`` CLI.

Exposes the corpus-runner contract (``--emitter MODULE:FUNC``)::

    emit_exact_step(path) -> (ExactStepExport, vertices, triangles)

Reusable exact STEP orchestration now lives in :mod:`catpart.export.step`.
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import importlib.util
import json
import sys
import tempfile
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

from catpart.brep import exact_solid
from catpart.brep.curve_index import extract_store_curves  # noqa: F401
from catpart.brep.exact_solid import (  # noqa: F401
    ExactSolidError,
    keep_tangent_edges,
)
from catpart.brep.exact_types import (  # noqa: F401
    ALLOWED_ENTITIES,
    ExactStepExport,
    FaceGroup,
    FaceSurface,
)
from catpart.brep.facet_repair import (  # noqa: F401
    join_facets,
    read_e5_surfaces,
    stored_pieces,
)
from catpart.brep.framed_solid import framed_solid_step  # noqa: F401
from catpart.brep.framed_sweeps import stored_sweep_surfaces  # noqa: F401
from catpart.brep.shell_closure import close_shells  # noqa: F401
from catpart.brep.sliver_absorb import absorb_slivers, sliver_reasons  # noqa: F401
from catpart.brep.store_face_fallback import fit_unfitted_from_store  # noqa: F401
from catpart.brep.stored_extrusions import read_stored_extrusions  # noqa: F401
from catpart.brep.stored_revolutions import read_stored_revolutions  # noqa: F401
from catpart.brep.stored_solid import stored_solid_step  # noqa: F401
from catpart.brep.stored_spindles import read_stored_spindles  # noqa: F401
from catpart.brep.stored_surfaces import (  # noqa: F401
    StoredSurface,
    TwoPatches,
    read_stored_surfaces,
    refine_with_stored_surfaces,
)
from catpart.brep.stored_topology import read_records  # noqa: F401
from catpart.brep.surface_fit import refine_face_groups  # noqa: F401
from catpart.brep.wall_fit import refit_walls  # noqa: F401
from catpart.export import step as _step_mod
from catpart.export.step import (  # noqa: F401
    ABSORB_SLIVERS_ENV,
    ANALYTIC_FIT_ENTITIES,
    DEFAULT_HEADER_NAME,
    STORED_SURFACE_RETRY,
    WALL_REFUSALS,
    Point,
    Triangle,
    _apply_shell_closure,
    _emit_with_walls,
    _env_absorb_slivers,
    _is_sliver_face,
    _lookup_fitted,
    _refusal,
    _reindex_face_keys,
    _supported_entities,
    _surface_refusal,
    _with_metadata,
)
from catpart.geometry.export import export_mesh_with_faces  # noqa: F401
from catpart.geometry.surface import decode_exact_surfaces  # noqa: F401
from catpart.stream_pieces import in_one_piece  # noqa: F401

__all__ = [
    "emit_exact_step",
    "emit_exact_step_no_decoded",
    "emit_exact_step_no_rescue",
    "emit_exact_step_no_retry_cache",
    "emit_stored_solid_fallback",
    "main",
]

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
#: in decoded triangles.
RETRY_BUDGET_TRIANGLES = FIT_BUDGET_TRIANGLES

_ORIG_EMIT_FROM_GROUPS = _step_mod._emit_from_groups
_ORIG_EMIT_EXACT_STEP = _step_mod.emit_exact_step
_ORIG_EMIT_STORED_SOLID_FALLBACK = _step_mod.emit_stored_solid_fallback

# Module attributes that tests or triage diagnostics may monkeypatch on this
# compatibility module before calling ``emit_exact_step`` / ``_emit_from_groups``.
_SYNC_ATTRS: tuple[str, ...] = (
    "FIT_BUDGET_TRIANGLES",
    "RETRY_BUDGET_TRIANGLES",
    "absorb_slivers",
    "close_shells",
    "decode_exact_surfaces",
    "exact_solid",
    "export_mesh_with_faces",
    "extract_store_curves",
    "fit_unfitted_from_store",
    "framed_solid_step",
    "in_one_piece",
    "join_facets",
    "keep_tangent_edges",
    "read_e5_surfaces",
    "read_records",
    "read_stored_extrusions",
    "read_stored_revolutions",
    "read_stored_spindles",
    "read_stored_surfaces",
    "refine_face_groups",
    "refine_with_stored_surfaces",
    "refit_walls",
    "sliver_reasons",
    "stored_pieces",
    "stored_solid_step",
    "stored_sweep_surfaces",
)


@contextlib.contextmanager
def _sync_step_overrides() -> Iterator[None]:
    """Mirror any monkeypatched globals from this module onto ``catpart.export.step``."""
    mod_globals = globals()
    saved: list[tuple[str, Any]] = []
    for name in _SYNC_ATTRS:
        local_val = mod_globals[name]
        target_val = getattr(_step_mod, name)
        if local_val is not target_val:
            saved.append((name, target_val))
            setattr(_step_mod, name, local_val)
    if mod_globals["_emit_from_groups"] is not _WRAPPER_EMIT_FROM_GROUPS:
        saved.append(("_emit_from_groups", _step_mod._emit_from_groups))
        _step_mod._emit_from_groups = mod_globals["_emit_from_groups"]
    try:
        yield
    finally:
        for name, original in reversed(saved):
            setattr(_step_mod, name, original)


@functools.wraps(_ORIG_EMIT_FROM_GROUPS)
def _emit_from_groups(
    *args: Any,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Triangle]]:
    """Thin compatibility wrapper delegating to ``catpart.export.step._emit_from_groups``."""
    with _sync_step_overrides():
        return _ORIG_EMIT_FROM_GROUPS(*args, **kwargs)


_WRAPPER_EMIT_FROM_GROUPS = _emit_from_groups


@functools.wraps(_ORIG_EMIT_EXACT_STEP)
def emit_exact_step(
    *args: Any,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """Emit one CATPart as an exact STEP solid (corpus-runner contract)."""
    with _sync_step_overrides():
        return _ORIG_EMIT_EXACT_STEP(*args, **kwargs)


@functools.wraps(_ORIG_EMIT_STORED_SOLID_FALLBACK)
def emit_stored_solid_fallback(
    *args: Any,
    **kwargs: Any,
) -> tuple[ExactStepExport, list[Point], list[Triangle]]:
    """Emit stored/framed solids directly against the original file mesh."""
    with _sync_step_overrides():
        return _ORIG_EMIT_STORED_SOLID_FALLBACK(*args, **kwargs)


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
        return {
            "ok": False,
            "refusal": f"validation-failed:{type(exc).__name__}: {exc}",
        }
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
