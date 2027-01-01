#!/usr/bin/env python3
"""Post-surface-fit topology/edge/corner/OCCT refusal forensics (dyn-52).

Selects every ``dev`` part whose exact-STEP failure happens *after* the
surface fit -- ``edge-spline-exceeded``, ``corner-refit-*``,
``shell-non-manifold``, ``cone-apex-degenerate``,
``sphere-pole-degenerate``, ``face-degenerate-triangle``, OCCT
``BRepCheck_*`` / ``rule2`` / ``rule3`` / ``worker`` -- from the
committed wave-5 dev census and the cp-08c revolution/B-spline
before/after table, reproduces each part on the current tree, and
records the exact sub-mechanism plus a set of in-process unblock
experiments.

Per part the script records:

* the fresh emitter status/refusal and the exact ``ExactSolidError``
  detail (the first and the last raise are both kept);
* the emitted surface mix and the failing surface pair/triple;
* edge-curve failures: surface pair, chain length, spline tolerance and
  worst deviation, whether ``quadric_intersections`` can produce an
  analytic curve for the same chain;
* corner failures: incident surface entities, Jacobian rank and
  condition, minimum tangent angle, candidate shift/residual and the
  acceptance limits;
* OCCT facts for every emitted STEP (the cp-00 metric) and a deep
  kernel census (face surface types, seam/degenerate/free edges, wire
  order/self-intersection, shell orientation, worst-vertex face) run in
  the dedicated OCCT venv;
* four unblock experiments, each re-validated when it emits: more
  spline data points, a 1e-3 mm spline bound, full-rank corner solve,
  and a 50x corner shift/residual budget, plus an analytic-edge
  experiment for the exact failing pair.

Usage::

    diag_topology_refusals.py --select-csv /tmp/dyn52-selection.csv
    diag_topology_refusals.py --run --selection /tmp/dyn52-selection.csv \
        --out-jsonl ~/.local/state/.../dyn-52/rows.jsonl
    diag_topology_refusals.py --build-csvs --jsonl ROWS.jsonl \
        --parts-csv docs/evidence/data/topology-refusals-parts.csv \
        --summary-csv docs/evidence/data/topology-refusals-summary.csv
    diag_topology_refusals.py --summary \
        --parts-csv docs/evidence/data/topology-refusals-parts.csv
    diag_topology_refusals.py --selftest
    diag_topology_refusals.py --worker   # OCCT deep census, spawned only

Import discipline: module level is stdlib-only so the ``--worker``
branch runs under the dedicated OCCT venv where ``catpart`` is absent.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import subprocess
import sys
import tempfile
import traceback
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
WAVE5_PARTS = DATA / "exact-step-wave5-dev-parts.csv"
REVOLUTION_BA = DATA / "revolution-bspline-before-after.csv"
DEFAULT_CORPUS = Path("/home/alan/dev/catpart-corpus")
DEFAULT_OCC_PYTHON = Path.home() / ".local" / "share" / "catpart-occ" / "bin" / "python"
DEFAULT_RUN_DIR = (
    Path.home()
    / ".local"
    / "state"
    / "catpart-parser"
    / "coding-plan"
    / "runs"
    / "dyn-52"
)
TRIAGE_DIR = Path(__file__).resolve().parent

#: Failure labels that happen after a surface was fitted per face.
POST_SURFACE_PREFIXES = (
    "edge-spline-exceeded",
    "corner-refit-",
    "shell-non-manifold",
    "cone-apex-degenerate",
    "sphere-pole-degenerate",
    "face-degenerate-triangle",
    "rule2",
    "rule3",
    "worker",
    "BRepCheck_",
)

#: One row per selected part; the committed forensic sheet.
PART_COLUMNS = [
    "sha256",
    "local_path",
    "source",
    "family",
    "wave5_status",
    "wave5_cause",
    "status",
    "refusal_class",
    "refusal_detail",
    "stage",
    "sub_mechanism",
    "surface_mix",
    "n_faces",
    "n_planes",
    "n_cylinders",
    "n_cones",
    "n_spheres",
    "n_tori",
    "n_revolutions",
    "n_bsplines",
    "n_other_surfaces",
    "failing_surface_pair",
    "failing_surface_triple",
    "n_edge_curve_failures",
    "n_projection_failures",
    "n_corner_solves",
    "n_corner_failures",
    "jacobian_rank",
    "jacobian_condition",
    "tangent_angle_deg",
    "corner_shift_mm",
    "corner_residual_mm",
    "shift_limit_mm",
    "residual_limit_mm",
    "spline_worst_mm",
    "spline_tolerance_mm",
    "spline_control_points",
    "occt_statuses",
    "is_valid",
    "free_edges",
    "n_solids",
    "volume_mm3",
    "mesh_volume_mm3",
    "rel_volume_err",
    "max_vertex_dist_mm",
    "rule2_ok",
    "rule3_ok",
    "deep_face_surfaces",
    "deep_seam_edges",
    "deep_degenerate_edges",
    "deep_free_edges",
    "deep_nonmanifold_edges",
    "deep_bad_wires",
    "deep_bad_shells",
    "deep_worst_face",
    "experiment_spline_points",
    "experiment_spline_tolerance",
    "experiment_corner_rank",
    "experiment_corner_shift",
    "experiment_corner_generic",
    "experiment_analytic_edge",
    "recovered_by",
    "fix_class",
    "recovery_upper_bound",
    "root_cause",
    "note",
]

EXPERIMENT_COLUMNS = [
    "experiment_spline_points",
    "experiment_spline_tolerance",
    "experiment_corner_rank",
    "experiment_corner_shift",
    "experiment_corner_generic",
    "experiment_analytic_edge",
]

SUMMARY_COLUMNS = [
    "fix_class",
    "rank",
    "parts",
    "share_pct",
    "exact_recoveries",
    "emits_invalid",
    "recovered_by_experiment",
    "surface_pairs",
    "root_causes",
    "notes",
]

#: ``recovery_upper_bound`` vocabulary.
RECOVERY_VALUES = {"exact", "emits-invalid", "none"}

#: ``source`` vocabulary.
SOURCE_VALUES = {"wave5", "revolution-bspline", "wave5+revolution-bspline"}

HEX64 = re.compile(r"^[0-9a-f]{64}$")
_NUMBER = re.compile(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?")


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------


def is_post_surface_cause(cause: str | None) -> bool:
    """True for the failure labels this ticket owns."""
    text = (cause or "").strip()
    if not text:
        return False
    return any(text.startswith(prefix) for prefix in POST_SURFACE_PREFIXES)


def select_parts(
    wave5_path: Path = WAVE5_PARTS,
    revolution_path: Path = REVOLUTION_BA,
) -> list[dict[str, str]]:
    """Union of wave-5 post-surface failures and cp-08c newly exposed ones.

    ``dev`` split hygiene is structural: the wave-5 CSV is by
    construction the manifest ``dev`` slice, and the revolution table is
    the cp-08c ``dev`` evidence; a ``heldout`` path is never accepted.
    """
    selected: dict[str, dict[str, str]] = {}

    def add(sha: str, local_path: str, source: str, family: str,
            wave5_status: str, wave5_cause: str) -> None:
        if not sha or not HEX64.match(sha):
            raise ValueError(f"selection: bad part id {sha!r}")
        lowered = local_path.lower()
        if "heldout" in lowered:
            raise ValueError(f"selection: refusing held-out path {local_path!r}")
        row = selected.get(sha)
        if row is None:
            selected[sha] = {
                "sha256": sha,
                "local_path": local_path,
                "source": source,
                "family": family,
                "wave5_status": wave5_status,
                "wave5_cause": wave5_cause,
            }
        else:
            sources = set(row["source"].split("+")) | {source}
            row["source"] = (
                "wave5+revolution-bspline"
                if {"wave5", "revolution-bspline"} <= sources
                else next(iter(sources))
            )

    with wave5_path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            cause = row.get("primary_cause") or ""
            statuses = row.get("occt_statuses") or ""
            if not (is_post_surface_cause(cause) or is_post_surface_cause(statuses)):
                continue
            add(
                row["sha256"],
                row["local_path"],
                "wave5",
                row.get("ceiling_class") or "",
                row.get("status") or "",
                cause,
            )
    with revolution_path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if not is_post_surface_cause(row.get("failure_class")):
                continue
            add(
                row["part_id"],
                row["local_path"],
                "revolution-bspline",
                row.get("family") or "",
                row.get("wave5_status") or "",
                row.get("failure_class") or "",
            )
    return sorted(selected.values(), key=lambda item: item["sha256"])


# ---------------------------------------------------------------------------
# Small linear algebra (stdlib only: the worker has no numpy either)
# ---------------------------------------------------------------------------


def _symmetric_eigenvalues3(matrix: Sequence[Sequence[float]]) -> list[float]:
    """Eigenvalues of a real symmetric 3x3 matrix by cyclic Jacobi."""
    a = [[float(matrix[i][j]) for j in range(3)] for i in range(3)]
    for _sweep in range(50):
        off = abs(a[0][1]) + abs(a[0][2]) + abs(a[1][2])
        if off <= 1e-300:
            break
        for p, q in ((0, 1), (0, 2), (1, 2)):
            if abs(a[p][q]) <= 1e-300:
                continue
            theta = (a[q][q] - a[p][p]) / (2.0 * a[p][q])
            t = math.copysign(1.0, theta) / (abs(theta) + math.sqrt(theta * theta + 1.0))
            c = 1.0 / math.sqrt(t * t + 1.0)
            s = t * c
            for k in range(3):
                akp, akq = a[k][p], a[k][q]
                a[k][p] = c * akp - s * akq
                a[k][q] = s * akp + c * akq
            for k in range(3):
                apk, aqk = a[p][k], a[q][k]
                a[p][k] = c * apk - s * aqk
                a[q][k] = s * apk + c * aqk
    return sorted((a[i][i] for i in range(3)), reverse=True)


def _pair_angle_deg(gradients: Sequence[Sequence[float]]) -> float | None:
    """Smallest angle between any two gradient directions, in degrees."""
    best: float | None = None
    for i in range(len(gradients)):
        for j in range(i + 1, len(gradients)):
            dot = sum(gradients[i][k] * gradients[j][k] for k in range(3))
            dot = max(-1.0, min(1.0, dot))
            angle = math.degrees(math.acos(abs(dot)))
            best = angle if best is None else min(best, angle)
    return best


def _jacobian_condition(gradients: Sequence[Sequence[float]]) -> float | None:
    """sqrt(lambda_max/lambda_min) of the normal equations, or None."""
    if len(gradients) < 2:
        return None
    matrix = [[0.0] * 3 for _ in range(3)]
    for row in gradients:
        for i in range(3):
            for j in range(3):
                matrix[i][j] += row[i] * row[j]
    eigenvalues = _symmetric_eigenvalues3(matrix)
    largest = max(eigenvalues[0], 0.0)
    if largest <= 0.0:
        return None
    # Only the constrained modes condition the solve: the null direction of
    # a two-surface Jacobian is discarded by the minimum-norm correction.
    constrained = [
        value for value in eigenvalues if value > largest * 1e-12
    ]
    if not constrained:
        return None
    smallest = max(constrained[-1], 0.0)
    if smallest <= 0.0:
        return math.inf
    return math.sqrt(largest / smallest)


# ---------------------------------------------------------------------------
# In-process instrumentation
# ---------------------------------------------------------------------------


class Trace:
    """Everything one emit attempt measured, reset per attempt."""

    def __init__(self) -> None:
        self.errors: list[dict[str, Any]] = []
        self.edge_failure_count = 0
        self.edge_failures: list[dict[str, Any]] = []
        self.edge_ok: Counter[tuple[str, str]] = Counter()
        self.projection_failures: list[dict[str, Any]] = []
        self.projection_pairs: Counter[str] = Counter()
        self.corner_solves = 0
        self.corner_failure_count = 0
        self.corner_failures: list[dict[str, Any]] = []
        self.corner_worst_condition: float | None = None
        self.corner_min_angle: float | None = None
        self.fitted_entities: Counter[str] = Counter()
        self.fitted_max_mm: list[float] = []
        self.spline_controls: list[int] = []
        self.spline_worst: list[float] = []

    def reset(self) -> None:
        self.__init__()


def _install_instrumentation(trace: Trace, *, capture_edges: bool = True) -> list[Any]:
    """Monkeypatch the pipeline seams; returns the restore callbacks."""
    from catpart.brep import exact_solid as es

    restores: list[Any] = []

    # 1. Every raised ExactSolidError, with the raising frame.
    error_cls = es.ExactSolidError
    original_init = error_cls.__init__

    def traced_init(self, refusal, detail=""):  # noqa: ANN001 - class seam
        frames = [
            frame
            for frame in traceback.extract_stack()[:-1]
            if frame.filename.endswith(("exact_solid.py", "surface_fit.py"))
        ]
        where = frames[-1].name if frames else ""
        trace.errors.append(
            {
                "refusal": str(refusal),
                "detail": str(detail),
                "where": where,
            }
        )
        original_init(self, refusal, detail)

    error_cls.__init__ = traced_init
    restores.append(lambda: setattr(error_cls, "__init__", original_init))

    # 2. Edge-curve construction: pair, chain shape, failure.
    original_build = es._build_edge_curve

    def traced_build(surface_a, surface_b, chain_points, v_start, v_end):  # noqa: ANN001
        pair = tuple(sorted((surface_a.entity, surface_b.entity)))
        try:
            geometry = original_build(
                surface_a, surface_b, chain_points, v_start, v_end
            )
        except Exception as exc:  # noqa: BLE001 - re-raised after recording
            trace.edge_failure_count += 1
            entry = {
                "surface_a": surface_a.entity,
                "surface_b": surface_b.entity,
                "pair": "/".join(pair),
                "surface_keys": sorted(
                    (_surface_key(surface_a), _surface_key(surface_b))
                ),
                "n_points": len(chain_points),
                "closed": _is_closed(v_start, v_end),
                "error": f"{type(exc).__name__}: {exc}",
                "detail": getattr(exc, "detail", str(exc)),
                "analytic": None,
            }
            if len(trace.edge_failures) < 8:
                entry["analytic"] = _analytic_probe(
                    surface_a, surface_b, chain_points
                )
            trace.edge_failures.append(entry)
            raise
        trace.edge_ok[pair] += 1
        if geometry.kind == "B_SPLINE":
            trace.spline_controls.append(len(geometry.control_points))
            trace.spline_worst.append(float(geometry.max_deviation_mm or 0.0))
        return geometry

    if capture_edges:
        es._build_edge_curve = traced_build
        restores.append(lambda: setattr(es, "_build_edge_curve", original_build))

    # 3. Newton projection across a surface pair.
    original_project = es._project_to_intersection

    def traced_project(point, surface_a, surface_b):  # noqa: ANN001
        try:
            return original_project(point, surface_a, surface_b)
        except Exception as exc:  # noqa: BLE001
            pair = "/".join(sorted((surface_a.entity, surface_b.entity)))
            trace.projection_pairs[pair] += 1
            trace.projection_failures.append(
                {
                    "pair": pair,
                    "detail": getattr(exc, "detail", str(exc)),
                }
            )
            raise

    es._project_to_intersection = traced_project
    restores.append(
        lambda: setattr(es, "_project_to_intersection", original_project)
    )

    # 4. Corner solves: rank, condition, tangent angle, shift/residual.
    original_solve = es._solve_corner

    def traced_solve(surfaces, seed):  # noqa: ANN001
        solved = original_solve(surfaces, seed)
        trace.corner_solves += 1
        try:
            gradients = [
                es._signed_distance_gradient(surface, seed)[1]
                for surface in surfaces
            ]
        except Exception:  # noqa: BLE001 - diagnostics only
            gradients = []
        condition = _jacobian_condition(gradients) if gradients else None
        angle = _pair_angle_deg(gradients) if gradients else None
        if condition is not None:
            if trace.corner_worst_condition is None or (
                math.isfinite(condition)
                and condition > trace.corner_worst_condition
            ):
                trace.corner_worst_condition = condition
        if angle is not None:
            if trace.corner_min_angle is None or angle < trace.corner_min_angle:
                trace.corner_min_angle = angle
        residual_limit = es._corner_residual_limit(surfaces, seed)
        shift_limit = es._corner_shift_limit()
        failed = (
            solved.failure is not None
            or solved.residual_mm > residual_limit
            or solved.shift_mm > shift_limit
        )
        if failed:
            trace.corner_failure_count += 1
        if failed and len(trace.corner_failures) < 12:
            trace.corner_failures.append(
                {
                    "entities": "/".join(surface.entity for surface in surfaces),
                    "rank": solved.rank,
                    "n_surfaces": len(surfaces),
                    "condition": condition,
                    "tangent_angle_deg": angle,
                    "shift_mm": solved.shift_mm,
                    "residual_mm": solved.residual_mm,
                    "seed_residual_mm": solved.seed_residual_mm,
                    "shift_limit_mm": shift_limit,
                    "residual_limit_mm": residual_limit,
                    "failure": solved.failure,
                }
            )
        return solved

    es._solve_corner = traced_solve
    restores.append(lambda: setattr(es, "_solve_corner", original_solve))

    # 5. The fitted surface mix of this attempt.
    import exact_step_emitter as emitter_module

    original_refine = emitter_module.refine_face_groups

    def traced_refine(vertices, groups, **kwargs):  # noqa: ANN001
        refined, fitted = original_refine(vertices, groups, **kwargs)
        _record_fit(trace, refined, fitted)
        return refined, fitted

    emitter_module.refine_face_groups = traced_refine
    restores.append(
        lambda: setattr(emitter_module, "refine_face_groups", original_refine)
    )
    return restores


def _is_closed(start: Sequence[float], end: Sequence[float]) -> bool:
    return math.dist(tuple(start), tuple(end)) <= 1e-9


def _canonical(value: Any) -> Any:
    """Content key for nested surface params: floats rounded to 9 digits."""
    if isinstance(value, float):
        if not math.isfinite(value):
            return str(value)
        return float(f"{value:.9g}")
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _canonical(item) for key, item in sorted(value.items())}
    return value


def _surface_key(surface) -> str:  # noqa: ANN001
    """Stable identity of a fitted surface across repeated emit attempts."""
    payload = {
        "entity": surface.entity,
        "params": _canonical(dict(surface.params)),
        "same_sense": bool(surface.same_sense),
        "max_mm": _canonical(float(surface.max_mm or 0.0)),
    }
    return json.dumps(payload, sort_keys=True)


def _analytic_probe(surface_a, surface_b, points):  # noqa: ANN001
    """Can quadric_intersections produce an analytic curve for this chain?"""
    try:
        from catpart.brep import quadric_intersections as qi

        curve = qi.intersect_analytic_pair(
            surface_a, surface_b, points, tol_mm=1e-3, bspline_tol_mm=5e-5
        )
    except Exception as exc:  # noqa: BLE001 - a probe, never fatal
        return {"error": f"{type(exc).__name__}: {exc}"}
    if curve is None:
        return {"entity": None}
    return {
        "entity": curve.entity,
        "residual_a_mm": curve.max_residual_a_mm,
        "residual_b_mm": curve.max_residual_b_mm,
        "tangent": curve.is_tangent,
        "params": {
            key: value
            for key, value in curve.params.items()
            if isinstance(value, (int, float, str))
        },
    }


def _record_fit(trace: Trace, refined, fitted) -> None:  # noqa: ANN001
    for surface in fitted.values():
        if surface is None:
            continue
        trace.fitted_entities[surface.entity] += 1
        trace.fitted_max_mm.append(float(surface.max_mm or 0.0))


# ---------------------------------------------------------------------------
# One emit attempt
# ---------------------------------------------------------------------------


def _emit_once(
    vertices: Sequence[Sequence[float]],
    triangles: Sequence[Sequence[int]],
    groups: Sequence[Any],
    *,
    overrides: dict[str, Any] | None = None,
    analytic_pairs: set[tuple[str, str]] | None = None,
    solve_fallback: bool = False,
    capture_edges: bool = True,
) -> tuple[Any, list[Any], Trace]:
    """Run ``_emit_from_groups`` under instrumentation and overrides."""
    from catpart.brep import exact_solid as es

    if str(TRIAGE_DIR) not in sys.path:
        sys.path.insert(0, str(TRIAGE_DIR))
    from exact_step_emitter import _emit_from_groups

    trace = Trace()
    restores = _install_instrumentation(trace, capture_edges=capture_edges)
    saved: dict[str, Any] = {}
    original_build = es._build_edge_curve
    try:
        for name, value in (overrides or {}).items():
            if not hasattr(es, name):
                raise AttributeError(f"exact_solid has no constant {name}")
            saved[name] = getattr(es, name)
            setattr(es, name, value)
        if solve_fallback:
            traced_solve = es._solve_corner

            def fallback_solve(surfaces, seed):  # noqa: ANN001
                solved = traced_solve(surfaces, seed)
                if solved.failure is None and solved.rank > 0:
                    return solved
                generic = _generic_corner_solve(surfaces, seed)
                return generic if generic is not None else solved

            es._solve_corner = fallback_solve
        if analytic_pairs:
            def analytic_build(surface_a, surface_b, chain_points, v_start, v_end):  # noqa: ANN001
                key = tuple(
                    sorted((_surface_key(surface_a), _surface_key(surface_b)))
                )
                if key in analytic_pairs:
                    geometry = _edge_from_analytic(
                        surface_a, surface_b, chain_points, v_start, v_end
                    )
                    if geometry is not None:
                        analytic_pairs.discard(key)
                        return geometry
                return original_build(
                    surface_a, surface_b, chain_points, v_start, v_end
                )

            es._build_edge_curve = analytic_build
        export, final_triangles = _emit_from_groups(
            vertices, triangles, groups
        )
    finally:
        for restore in reversed(restores):
            restore()
        for name, value in saved.items():
            setattr(es, name, value)
    return export, final_triangles, trace


def _generic_corner_solve(surfaces, seed):  # noqa: ANN001
    """Truncated-SVD Gauss-Newton over exact_solid's full surface distance.

    The production solver is ``quadric_intersections.solve_corner_svd``,
    which refuses SURFACE_OF_REVOLUTION and B_SPLINE_SURFACE_WITH_KNOTS
    (``_check_entity``).  ``exact_solid._signed_distance_gradient`` does
    support them, so this experiment answers whether the entity gap is
    the only blocker.  Acceptance stays the production policy: the
    caller grades the returned candidate with ``_accept_corner_refit``.
    """
    from catpart.brep import exact_solid as es
    from catpart.brep.quadric_intersections import _jacobi_eigh

    point = tuple(float(component) for component in seed)
    for _iteration in range(60):
        try:
            values = []
            gradients = []
            for surface in surfaces:
                value, gradient = es._signed_distance_gradient(surface, point)
                values.append(value)
                gradients.append(gradient)
        except Exception:  # noqa: BLE001 - experiment, never fatal
            return None
        merit = max((abs(value) for value in values), default=0.0)
        if merit <= 1e-12:
            break
        matrix = [
            [
                sum(gradient[i] * gradient[j] for gradient in gradients)
                for j in range(3)
            ]
            for i in range(3)
        ]
        eigenvalues, directions = _jacobi_eigh(matrix)
        largest = max(eigenvalues[0], 0.0)
        if largest <= 0.0:
            break
        cutoff = es.CORNER_REFIT_RANK_TOL**2 * largest
        right = [
            -sum(gradient[i] * value for gradient, value in zip(gradients, values))
            for i in range(3)
        ]
        step = [0.0, 0.0, 0.0]
        for eigenvalue, direction in zip(eigenvalues, directions):
            if eigenvalue <= cutoff:
                continue
            projection = sum(direction[i] * right[i] for i in range(3))
            factor = projection / (eigenvalue + 1e-12 * largest)
            for i in range(3):
                step[i] += factor * direction[i]
        for _backtrack in range(12):
            candidate = tuple(point[i] + step[i] for i in range(3))
            try:
                trial = max(
                    (
                        abs(es._signed_distance_gradient(surface, candidate)[0])
                        for surface in surfaces
                    ),
                    default=0.0,
                )
            except Exception:  # noqa: BLE001
                trial = math.inf
            if trial < merit:
                point = candidate
                break
            step = [value * 0.5 for value in step]
        else:
            break
    try:
        values = [
            es._signed_distance_gradient(surface, point)[0]
            for surface in surfaces
        ]
        seed_values = [
            es._signed_distance_gradient(surface, seed)[0]
            for surface in surfaces
        ]
    except Exception:  # noqa: BLE001
        return None
    return es._CornerSolve(
        point=point,
        residual_mm=max((abs(value) for value in values), default=0.0),
        seed_residual_mm=max((abs(value) for value in seed_values), default=0.0),
        shift_mm=math.dist(point, tuple(seed)),
        rank=3,
    )


def _edge_from_analytic(surface_a, surface_b, points, v_start, v_end):  # noqa: ANN001
    """Convert a quadric-intersection record into EdgeCurveGeometry."""
    from catpart.brep import exact_solid as es
    from catpart.brep import quadric_intersections as qi

    try:
        curve = qi.intersect_analytic_pair(
            surface_a, surface_b, points, tol_mm=1e-3, bspline_tol_mm=5e-5
        )
    except Exception:  # noqa: BLE001 - experiment, not a contract
        return None
    if curve is None:
        return None
    closed = _is_closed(v_start, v_end)
    params = curve.params
    if curve.entity == "LINE":
        direction = es._unit(tuple(float(v) for v in params["direction"]))
        if direction is None:
            return None
        return es.EdgeCurveGeometry(
            kind="LINE",
            start=tuple(v_start),
            end=tuple(v_end),
            closed=closed,
            direction=direction,
        )
    if curve.entity == "CIRCLE":
        axis = es._unit(tuple(float(v) for v in params["axis"]))
        if axis is None:
            return None
        return es.EdgeCurveGeometry(
            kind="CIRCLE",
            start=tuple(v_start),
            end=tuple(v_end),
            closed=closed,
            center=tuple(float(v) for v in params["center"]),
            axis=axis,
            reference=es._ref_direction(axis),
            radius=float(params["radius"]),
        )
    if curve.entity == "ELLIPSE":
        axis = es._unit(tuple(float(v) for v in params["axis"]))
        reference = es._unit(tuple(float(v) for v in params["major_dir"]))
        if axis is None or reference is None:
            return None
        return es.EdgeCurveGeometry(
            kind="ELLIPSE",
            start=tuple(v_start),
            end=tuple(v_end),
            closed=closed,
            center=tuple(float(v) for v in params["center"]),
            axis=axis,
            reference=reference,
            semi_axis_1=float(params["major_radius"]),
            semi_axis_2=float(params["minor_radius"]),
        )
    return None


# ---------------------------------------------------------------------------
# OCCT metric + deep census
# ---------------------------------------------------------------------------


def _validate_export(
    step_text: str,
    vertices: Sequence[Sequence[float]],
    triangles: Sequence[Sequence[int]],
    validator: Any,
    validate_module: Any,
) -> dict[str, Any]:
    """cp-00 metric on one emitted STEP; never raises."""
    try:
        with tempfile.TemporaryDirectory(prefix="dyn52-step-") as directory:
            step_path = Path(directory) / "part.stp"
            step_path.write_text(step_text, encoding="utf-8")
            result = validate_module.validate_exact_step(
                validator,
                step_path,
                vertices=[list(vertex) for vertex in vertices],
                triangles=[list(triangle) for triangle in triangles],
            )
        return result.to_dict()
    except Exception as exc:  # noqa: BLE001 - reported, never fatal
        return {"ok": False, "refusal": f"validation-failed:{type(exc).__name__}: {exc}"}


def _deep_census(
    step_text: str,
    occ_python: Path,
    *,
    vertices: Sequence[Sequence[float]] | None,
    timeout_s: float = 120.0,
) -> dict[str, Any]:
    """Run the OCCT deep census worker on one STEP text."""
    if not occ_python.is_file():
        return {"error": f"OCCT python not found: {occ_python}"}
    with tempfile.TemporaryDirectory(prefix="dyn52-deep-") as directory:
        step_path = Path(directory) / "part.stp"
        step_path.write_text(step_text, encoding="utf-8")
        request = {
            "step": str(step_path),
            # Worst-vertex attribution is one BRepExtrema per vertex: only
            # affordable on small meshes, and only then is it evidence.
            "vertices": (
                [list(vertex) for vertex in vertices]
                if vertices is not None and len(vertices) <= 20_000
                else None
            ),
            "vertex_count": len(vertices) if vertices is not None else 0,
        }
        try:
            proc = subprocess.run(
                [str(occ_python), "-u", str(Path(__file__).resolve()), "--worker"],
                input=json.dumps(request) + "\n",
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
        except subprocess.TimeoutExpired:
            return {"error": f"deep census timeout after {timeout_s:g}s"}
        if proc.returncode != 0:
            return {
                "error": f"worker exit {proc.returncode}",
                "stderr_tail": proc.stderr[-800:],
            }
        lines = [line for line in proc.stdout.splitlines() if line.strip()]
        if not lines:
            return {"error": "worker produced no output", "stderr_tail": proc.stderr[-800:]}
        try:
            return json.loads(lines[-1])
        except json.JSONDecodeError as exc:
            return {"error": f"worker output not JSON: {exc}"}


def run_worker() -> int:
    """JSON-lines OCCT deep census: one request in, one response out."""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            response = _occt_deep_facts(request)
        except Exception as exc:  # noqa: BLE001 - never die mid-batch
            response = {"error": f"{type(exc).__name__}: {exc}"}
        sys.stdout.write(json.dumps(response) + "\n")
        sys.stdout.flush()
    return 0


def _occt_deep_facts(request: dict[str, Any]) -> dict[str, Any]:
    """Kernel census of one emitted STEP (runs under the OCCT venv)."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds, ShapeAnalysis_Shell, ShapeAnalysis_Wire
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID, TopAbs_VERTEX, TopAbs_WIRE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS, TopoDS_Compound
    from OCP.BRep import BRep_Builder
    from OCP.gp import gp_Pnt

    reader = STEPControl_Reader()
    if reader.ReadFile(request["step"]) != IFSelect_RetDone:
        return {"error": "STEPControl_Reader.ReadFile failed"}
    if reader.TransferRoots() <= 0:
        return {"error": "TransferRoots transferred no roots"}
    shape = reader.OneShape()

    def count(kind) -> int:  # noqa: ANN001
        total = 0
        explorer = TopExp_Explorer(shape, kind)
        while explorer.More():
            total += 1
            explorer.Next()
        return total

    surface_names = [
        "Plane", "Cylinder", "Cone", "Sphere", "Torus",
        "BezierSurface", "BSplineSurface", "SurfaceOfRevolution",
        "SurfaceOfExtrusion", "OtherSurface",
    ]
    facts: dict[str, Any] = {
        "n_faces": count(TopAbs_FACE),
        "n_edges": count(TopAbs_EDGE),
        "n_vertices": count(TopAbs_VERTEX),
        "n_wires": count(TopAbs_WIRE),
        "n_shells": count(TopAbs_SHELL),
        "n_solids": count(TopAbs_SOLID),
    }
    analyzer = BRepCheck_Analyzer(shape)
    facts["is_valid"] = bool(analyzer.IsValid())

    # Per-face census, aggregated by surface type.
    face_surfaces: Counter[str] = Counter()
    face_rows: list[dict[str, Any]] = []
    bad_wires: list[dict[str, Any]] = []
    seam_edges = 0
    degenerate_edges = 0
    face_exp = TopExp_Explorer(shape, TopAbs_FACE)
    face_index = 0
    while face_exp.More():
        face = TopoDS.Face(face_exp.Current())
        adaptor = BRepAdaptor_Surface(face)
        surface_type = int(adaptor.GetType())
        name = (
            surface_names[surface_type]
            if 0 <= surface_type < len(surface_names)
            else f"Type{surface_type}"
        )
        face_surfaces[name] += 1
        props = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face, props)
        area = props.Mass()
        n_face_edges = 0
        n_wires = 0
        edge_exp = TopExp_Explorer(face, TopAbs_EDGE)
        while edge_exp.More():
            edge = TopoDS.Edge(edge_exp.Current())
            n_face_edges += 1
            if BRep_Tool.Degenerated_s(edge):
                degenerate_edges += 1
            if BRep_Tool.IsClosed_s(edge):
                seam_edges += 1
            edge_exp.Next()
        wire_exp = TopExp_Explorer(face, TopAbs_WIRE)
        while wire_exp.More():
            n_wires += 1
            wire = TopoDS.Wire(wire_exp.Current())
            try:
                checker = ShapeAnalysis_Wire(wire, face, 1e-6)
                ordered = bool(checker.CheckOrder(True, True))
                self_cut = bool(checker.CheckSelfIntersection())
                small = bool(checker.CheckSmall(1e-6))
            except Exception:  # noqa: BLE001 - binding variability
                continue
            if ordered or self_cut or small:
                bad_wires.append(
                    {
                        "face": face_index,
                        "surface": name,
                        "wire_edges": _wire_edges(wire),
                        "order_bad": ordered,
                        "self_intersection": self_cut,
                        "small": small,
                    }
                )
            wire_exp.Next()
        if area <= 1e-12 or n_face_edges == 0:
            face_rows.append(
                {"face": face_index, "surface": name, "area": area,
                 "edges": n_face_edges}
            )
        face_index += 1
        face_exp.Next()

    facts["face_surfaces"] = dict(sorted(face_surfaces.items()))
    facts["empty_or_zero_area_faces"] = face_rows[:20]
    facts["bad_wires"] = bad_wires[:30]
    facts["seam_edges"] = seam_edges
    facts["degenerate_edges"] = degenerate_edges

    # Edge use census: 1 = free boundary, 2 = manifold, >2 = non-manifold.
    edge_faces: dict[Any, int] = {}
    face_exp = TopExp_Explorer(shape, TopAbs_FACE)
    while face_exp.More():
        face = face_exp.Current()
        edge_exp = TopExp_Explorer(face, TopAbs_EDGE)
        while edge_exp.More():
            edge = edge_exp.Current()
            key = edge.TShape()
            edge_faces[key] = edge_faces.get(key, 0) + 1
            edge_exp.Next()
        face_exp.Next()
    use_counts = Counter(edge_faces.values())
    facts["edge_use_census"] = {str(k): v for k, v in sorted(use_counts.items())}
    facts["free_edges"] = use_counts.get(1, 0)
    facts["nonmanifold_edges"] = sum(
        v for k, v in use_counts.items() if k > 2
    )

    # Shell closure and orientation.
    bad_shells: list[dict[str, Any]] = []
    shell_exp = TopExp_Explorer(shape, TopAbs_SHELL)
    shell_index = 0
    while shell_exp.More():
        shell = TopoDS.Shell(shell_exp.Current())
        closed = bool(BRep_Tool.IsClosed_s(shell))
        sa = ShapeAnalysis_Shell()
        sa.CheckOrientedShells(shell, False, False)
        if not closed or sa.HasBadEdges():
            bad_shells.append(
                {"shell": shell_index, "closed": closed,
                 "bad_edges": bool(sa.HasBadEdges())}
            )
        shell_index += 1
        shell_exp.Next()
    facts["bad_shells"] = bad_shells[:20]

    # Free bounds are the authoritative open-boundary census.
    fb = ShapeAnalysis_FreeBounds(shape, False, False, False)
    facts["free_bound_edges"] = sum(
        _wire_edges(wire)
        for compound in (fb.GetOpenWires(), fb.GetClosedWires())
        for wire in _wires(compound)
    )

    # Per-solid volumes.
    solid_volumes: list[float] = []
    solid_exp = TopExp_Explorer(shape, TopAbs_SOLID)
    while solid_exp.More():
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(solid_exp.Current(), props)
        solid_volumes.append(props.Mass())
        solid_exp.Next()
    facts["solid_volumes"] = [round(value, 6) for value in solid_volumes]

    # Worst-vertex attribution (bounded vertex list from the caller).
    vertices = request.get("vertices")
    if vertices:
        faces = TopoDS_Compound()
        builder = BRep_Builder()
        builder.MakeCompound(faces)
        face_list = []
        face_exp = TopExp_Explorer(shape, TopAbs_FACE)
        while face_exp.More():
            face = face_exp.Current()
            builder.Add(faces, face)
            face_list.append(face)
            face_exp.Next()
        import time as _time

        worst = 0.0
        worst_index = -1
        deadline = _time.monotonic() + 60.0
        scanned = 0
        for index, xyz in enumerate(vertices):
            if _time.monotonic() > deadline:
                break
            vertex = BRepBuilderAPI_MakeVertex(
                gp_Pnt(float(xyz[0]), float(xyz[1]), float(xyz[2]))
            ).Vertex()
            dist = BRepExtrema_DistShapeShape(vertex, faces)
            scanned += 1
            if dist.IsDone() and dist.Value() > worst:
                worst = float(dist.Value())
                worst_index = index
        facts["worst_vertex_scanned"] = scanned
        facts["worst_vertex_distance_mm"] = worst
        if worst_index >= 0:
            vertex = BRepBuilderAPI_MakeVertex(
                gp_Pnt(*(float(c) for c in vertices[worst_index]))
            ).Vertex()
            dist = BRepExtrema_DistShapeShape(vertex, faces)
            nearest = None
            if dist.IsDone():
                for solution in range(1, dist.NbSolution() + 1):
                    support = dist.SupportOnShape2(solution)
                    for position, face in enumerate(face_list):
                        if support.IsSame(face):
                            adaptor = BRepAdaptor_Surface(TopoDS.Face(face))
                            nearest = {
                                "face": position,
                                "surface": surface_names[int(adaptor.GetType())],
                            }
                            break
                    if nearest:
                        break
            facts["worst_vertex"] = {
                "index": worst_index,
                "distance_mm": worst,
                "nearest": nearest,
            }
        facts["vertex_sample"] = len(vertices)
    facts["requested_vertex_count"] = request.get("vertex_count", 0)
    return facts


def _wire_edges(wire) -> int:  # noqa: ANN001
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer

    total = 0
    explorer = TopExp_Explorer(wire, TopAbs_EDGE)
    while explorer.More():
        total += 1
        explorer.Next()
    return total


def _wires(compound) -> Iterable[Any]:  # noqa: ANN001
    from OCP.TopAbs import TopAbs_WIRE
    from OCP.TopExp import TopExp_Explorer

    explorer = TopExp_Explorer(compound, TopAbs_WIRE)
    while explorer.More():
        yield explorer.Current()
        explorer.Next()


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------


def _surface_counts(trace: Trace) -> dict[str, int]:
    return dict(sorted(trace.fitted_entities.items()))


def _surface_mix_text(counts: dict[str, int]) -> str:
    return ";".join(f"{name}:{count}" for name, count in counts.items())


def _first_error_matching(trace: Trace, prefixes: Sequence[str]) -> dict[str, Any] | None:
    for error in trace.errors:
        if any(error["refusal"].startswith(prefix) for prefix in prefixes):
            return error
    return None


def _last_error(trace: Trace) -> dict[str, Any] | None:
    return trace.errors[-1] if trace.errors else None


def _num(pattern: str, text: str) -> float | None:
    match = re.search(pattern, text or "")
    if match is None:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def classify(
    row: dict[str, Any],
    trace: Trace,
    validation: dict[str, Any] | None,
) -> dict[str, Any]:
    """Derive stage, sub-mechanism, fix class and recovery bound."""
    refusal = row.get("refusal_class") or ""
    detail = row.get("refusal_detail") or ""
    status = row.get("status") or ""
    out: dict[str, Any] = {
        "stage": "",
        "sub_mechanism": "",
        "fix_class": "",
        "recovery_upper_bound": "none",
        "root_cause": "",
        "note": "",
    }
    if status == "exact_ok":
        out.update(stage="exact", sub_mechanism="exact_ok", fix_class="none",
                   recovery_upper_bound="exact", root_cause="exact")
        return out
    if status == "error":
        out.update(stage="worker", sub_mechanism="worker-error",
                   fix_class="worker-resource", root_cause="worker")
        out["note"] = "no STEP was produced; resource/timeout class"
        return out
    if refusal.startswith("edge-spline"):
        out["stage"] = "edge-curve"
        if "Newton projection" in detail and "stalled" in detail:
            out["sub_mechanism"] = "edge-newton-stall"
        elif "Newton projection" in detail:
            out["sub_mechanism"] = "edge-newton-diverged"
        elif "cannot reach" in detail:
            out["sub_mechanism"] = "edge-spline-accuracy"
        elif "stagnated" in detail:
            out["sub_mechanism"] = "edge-spline-stagnated"
        elif "did not converge" in detail:
            out["sub_mechanism"] = "edge-spline-nonconvergent"
        elif "singular" in detail:
            out["sub_mechanism"] = "edge-spline-singular"
        elif "fewer than" in detail or "zero or non-finite" in detail:
            out["sub_mechanism"] = "edge-chain-degenerate"
        else:
            out["sub_mechanism"] = "edge-other"
    elif refusal.startswith("corner-refit"):
        out["stage"] = "corner-refit"
        out["sub_mechanism"] = refusal
    elif refusal == "shell-non-manifold":
        out["stage"] = "topology"
        out["sub_mechanism"] = "shell-non-manifold"
    elif refusal == "cone-apex-degenerate":
        out["stage"] = "surface-topology"
        out["sub_mechanism"] = "cone-apex"
    elif refusal == "sphere-pole-degenerate":
        out["stage"] = "surface-topology"
        out["sub_mechanism"] = "sphere-pole"
    elif refusal == "face-degenerate-triangle":
        out["stage"] = "topology"
        out["sub_mechanism"] = "face-degenerate-triangle"
    elif refusal.startswith("BRepCheck") or refusal in {"rule2", "worker"}:
        out["stage"] = "occt"
        out["sub_mechanism"] = {
            "BRepCheck_CheckFail": "occt-checkfail",
            "BRepCheck_UnorientableShape": "occt-unorientable",
            "rule2": "occt-rule2",
            "worker": "occt-worker",
        }.get(refusal, "occt-other")
    elif refusal == "rule3":
        out["stage"] = "fidelity"
        rel = _json_number(row.get("rel_volume_err"))
        dist = _json_number(row.get("max_vertex_dist_mm"))
        if dist is not None and dist > 1e-3 and (rel is None or rel <= 1e-4):
            out["sub_mechanism"] = "rule3-distance"
        elif rel is not None and rel > 1e-4:
            out["sub_mechanism"] = "rule3-volume"
        else:
            out["sub_mechanism"] = "rule3-other"
    else:
        out["stage"] = "other"
        out["sub_mechanism"] = "other"

    recovered = [name for name, value in row.items()
                 if name.startswith("experiment_") and value == "exact"]
    invalid = [name for name, value in row.items()
               if name.startswith("experiment_") and value == "emits-invalid"]
    if recovered:
        out["recovery_upper_bound"] = "exact"
        out["root_cause"] = "solver-budget"
        out["fix_class"] = _fix_class_for(recovered[0], row, trace)
    elif invalid:
        out["recovery_upper_bound"] = "emits-invalid"
        out["root_cause"] = "geometry-accuracy"
        out["fix_class"] = "honest-negative"
    else:
        mechanism = out["sub_mechanism"]
        out["root_cause"] = _root_cause(mechanism, row, trace, validation)
        out["fix_class"] = _fix_class_no_recovery(
            mechanism, row, trace, validation
        )
    out["note"] = _note(row, trace, validation, recovered, invalid)
    return out


def _fix_class_for(experiment: str, row: dict[str, Any], trace: Trace) -> str:
    mapping = {
        "experiment_spline_points": "spline-knot-increase",
        "experiment_spline_tolerance": "spline-tolerance-fit-aware",
        "experiment_corner_rank": "corner-full-rank-solve",
        "experiment_corner_shift": "corner-budget-fit-aware",
        "experiment_corner_generic": "corner-generic-distance-solve",
        "experiment_analytic_edge": "analytic-pair-intersection",
    }
    return mapping.get(experiment, "other")


def _fix_class_no_recovery(
    mechanism: str,
    row: dict[str, Any],
    trace: Trace,
    validation: dict[str, Any] | None,
) -> str:
    del row, trace, validation
    if mechanism.startswith("edge-"):
        return "edge-spline-deepening"
    if mechanism.startswith("corner-"):
        return "corner-solver-deepening"
    if mechanism == "shell-non-manifold":
        return "shell-topology-repair"
    if mechanism == "cone-apex":
        return "cone-apex-special-case"
    if mechanism == "sphere-pole":
        return "sphere-pole-special-case"
    if mechanism == "face-degenerate-triangle":
        return "degenerate-face-repair"
    if mechanism == "occt-unorientable":
        return "occt-wire-orientation"
    if mechanism == "occt-checkfail":
        return "occt-checkfail"
    if mechanism == "occt-rule2":
        return "occt-rule2"
    if mechanism == "occt-worker":
        return "worker-resource"
    if mechanism.startswith("rule3"):
        return "fidelity-honest-negative"
    return "other"


def _root_cause(
    mechanism: str,
    row: dict[str, Any],
    trace: Trace,
    validation: dict[str, Any] | None,
) -> str:
    del trace, validation
    if mechanism in {"edge-newton-stall", "edge-newton-diverged"}:
        pair = row.get("failing_surface_pair") or ""
        if "CYLINDRICAL_SURFACE/CYLINDRICAL_SURFACE" in pair:
            return "parallel-tangent-cylinder-projection"
        return "pair-projection-stall"
    if mechanism == "edge-spline-accuracy":
        return "spline-cannot-reach-fit-envelope"
    if mechanism.startswith("edge-spline"):
        return "spline-refinement"
    if mechanism.startswith("corner-"):
        triple = row.get("failing_surface_triple") or ""
        rank = _json_number(row.get("jacobian_rank"))
        condition = _json_number(row.get("jacobian_condition"))
        shift = _json_number(row.get("corner_shift_mm"))
        shift_limit = _json_number(row.get("shift_limit_mm"))
        residual = _json_number(row.get("corner_residual_mm"))
        residual_limit = _json_number(row.get("residual_limit_mm"))
        if rank == 0.0:
            if "SURFACE_OF_REVOLUTION" in triple or "B_SPLINE" in triple:
                return "non-quadric-corner-solver"
            return "degenerate-corner"
        if condition is not None and condition > 1e4:
            return "ill-conditioned-tangent-corner"
        if (
            shift is not None
            and shift_limit
            and shift > shift_limit
        ):
            return "corner-shift-budget"
        if (
            residual is not None
            and residual_limit
            and residual > residual_limit
        ):
            return "corner-residual-budget"
        return "corner-acceptance-budget"
    if mechanism == "shell-non-manifold":
        return "non-manifold-edge-use"
    if mechanism in {"cone-apex", "sphere-pole", "face-degenerate-triangle"}:
        return "degenerate-surface-parameterization"
    if mechanism == "occt-unorientable":
        return "wire-orientation"
    if mechanism == "occt-checkfail":
        return "occt-kernel-invalid"
    if mechanism == "occt-rule2":
        return "occt-kernel-invalid"
    if mechanism == "occt-worker":
        return "worker-resource"
    if mechanism.startswith("rule3"):
        return mechanism
    return "other"


def _note(
    row: dict[str, Any],
    trace: Trace,
    validation: dict[str, Any] | None,
    recovered: list[str],
    invalid: list[str],
) -> str:
    pieces: list[str] = []
    if recovered:
        pieces.append("unblocked by " + ",".join(recovered))
    if invalid:
        pieces.append("emits but fails the metric with " + ",".join(invalid))
    errors = trace.errors
    if errors:
        last = errors[-1]
        pieces.append(
            f"last raise {last['refusal']} in {last['where'] or '?'}: "
            f"{last['detail'][:220]}"
        )
        if len(errors) > 1:
            first = errors[0]
            pieces.append(
                f"first raise {first['refusal']}: {first['detail'][:160]}"
            )
    analytic = [
        entry["analytic"]
        for entry in trace.edge_failures
        if (entry.get("analytic") or {}).get("entity")
    ]
    if analytic:
        first = analytic[0]
        pieces.append(
            f"analytic candidate {first['entity']} "
            f"(residuals {first.get('residual_a_mm'):.3g}/"
            f"{first.get('residual_b_mm'):.3g} mm)"
        )
    if validation and validation.get("refusal"):
        pieces.append(f"metric {validation['refusal'][:220]}")
    if not pieces:
        pieces.append("no measured mechanism")
    return " | ".join(pieces)


# ---------------------------------------------------------------------------
# One part
# ---------------------------------------------------------------------------


def diagnose_part(
    item: dict[str, str],
    *,
    corpus_root: Path,
    occ_python: Path,
    validator: Any,
    validate_module: Any,
    experiments: bool = True,
    deep: bool = True,
) -> dict[str, Any]:
    """Reproduce one selected part and return its forensic row."""
    from catpart.geometry.export import export_mesh_with_faces

    row: dict[str, Any] = {
        "sha256": item["sha256"],
        "local_path": item["local_path"],
        "source": item["source"],
        "family": item.get("family") or "",
        "wave5_status": item.get("wave5_status") or "",
        "wave5_cause": item.get("wave5_cause") or "",
        "status": "error",
        "refusal_class": "",
        "refusal_detail": "",
        "surface_mix": "",
        "n_faces": "",
        "n_planes": "",
        "n_cylinders": "",
        "n_cones": "",
        "n_spheres": "",
        "n_tori": "",
        "n_revolutions": "",
        "n_bsplines": "",
        "n_other_surfaces": "",
        "failing_surface_pair": "",
        "failing_surface_triple": "",
        "n_edge_curve_failures": 0,
        "n_projection_failures": 0,
        "n_corner_solves": 0,
        "n_corner_failures": 0,
        "jacobian_rank": "",
        "jacobian_condition": "",
        "tangent_angle_deg": "",
        "corner_shift_mm": "",
        "corner_residual_mm": "",
        "shift_limit_mm": "",
        "residual_limit_mm": "",
        "spline_worst_mm": "",
        "spline_tolerance_mm": "",
        "spline_control_points": "",
        "occt_statuses": "",
        "is_valid": "",
        "free_edges": "",
        "n_solids": "",
        "volume_mm3": "",
        "mesh_volume_mm3": "",
        "rel_volume_err": "",
        "max_vertex_dist_mm": "",
        "rule2_ok": "",
        "rule3_ok": "",
        "deep_face_surfaces": "",
        "deep_seam_edges": "",
        "deep_degenerate_edges": "",
        "deep_free_edges": "",
        "deep_nonmanifold_edges": "",
        "deep_bad_wires": "",
        "deep_bad_shells": "",
        "deep_worst_face": "",
        "experiment_spline_points": "",
        "experiment_spline_tolerance": "",
        "experiment_corner_rank": "",
        "experiment_corner_shift": "",
        "experiment_corner_generic": "",
        "experiment_analytic_edge": "",
    }
    part_path = corpus_root / item["local_path"]
    if not part_path.is_file():
        row["refusal_class"] = "missing-corpus-file"
        row["note"] = f"corpus file absent: {part_path}"
        row.update(classify(row, Trace(), None))
        return row
    try:
        data = part_path.read_bytes()
        _summary, vertices, triangles, groups = export_mesh_with_faces(data)
    except Exception as exc:  # noqa: BLE001 - per-part isolation
        row["refusal_class"] = f"decode-failed:{type(exc).__name__}"
        row["refusal_detail"] = str(exc)
        row["note"] = "decode failed before any fit"
        row.update(classify(row, Trace(), None))
        return row

    try:
        export, final_triangles, trace = _emit_once(
            vertices, triangles, groups
        )
    except Exception as exc:  # noqa: BLE001 - per-part isolation
        row["refusal_class"] = f"emit-crashed:{type(exc).__name__}"
        row["refusal_detail"] = str(exc)
        row.update(classify(row, Trace(), None))
        return row

    row["surface_mix"] = _surface_mix_text(_surface_counts(trace))
    _fill_surface_columns(row, trace)
    row["n_edge_curve_failures"] = trace.edge_failure_count
    row["n_projection_failures"] = len(trace.projection_failures)
    row["n_corner_solves"] = trace.corner_solves
    row["n_corner_failures"] = trace.corner_failure_count
    _fill_corner_columns(row, trace)
    _fill_edge_columns(row, trace)

    validation: dict[str, Any] | None = None
    if export.refusal is not None:
        row["status"] = "emitter_refused"
        row["refusal_class"] = str(export.refusal)
        last = _last_error(trace)
        row["refusal_detail"] = last["detail"] if last else ""
    else:
        row["refusal_class"] = ""
        row["refusal_detail"] = ""
        validation = _validate_export(
            export.step_text, vertices, final_triangles, validator, validate_module
        )
        row["status"] = "exact_ok" if validation.get("ok") else "validation_failed"
        _fill_validation_columns(row, validation)
        if not validation.get("ok"):
            statuses = validation.get("occt_statuses") or []
            refusal = validation.get("refusal") or ""
            if statuses:
                row["refusal_class"] = str(statuses[0])
            elif refusal.startswith("rule2"):
                row["refusal_class"] = "rule2"
            elif refusal.startswith("rule3"):
                row["refusal_class"] = "rule3"
            elif refusal.startswith("worker"):
                row["refusal_class"] = "worker"
            else:
                row["refusal_class"] = "validation_failed"
            row["refusal_detail"] = refusal

    if experiments:
        _run_experiments(
            row, item, vertices, triangles, groups, trace,
            validator=validator, validate_module=validate_module,
        )
    row["recovered_by"] = ";".join(
        column.removeprefix("experiment_")
        for column in EXPERIMENT_COLUMNS
        if row.get(column) == "exact"
    )
    row.update(classify(row, trace, validation))

    if deep and export.refusal is None and row["status"] != "exact_ok":
        census = _deep_census(
            export.step_text, occ_python, vertices=vertices
        )
        _fill_deep_columns(row, census)
    return row


def _fill_surface_columns(row: dict[str, Any], trace: Trace) -> None:
    counts = _surface_counts(trace)
    row["n_faces"] = sum(counts.values())
    row["n_planes"] = counts.get("PLANE", 0)
    row["n_cylinders"] = counts.get("CYLINDRICAL_SURFACE", 0)
    row["n_cones"] = counts.get("CONICAL_SURFACE", 0)
    row["n_spheres"] = counts.get("SPHERICAL_SURFACE", 0)
    row["n_tori"] = counts.get("TOROIDAL_SURFACE", 0)
    row["n_revolutions"] = counts.get("SURFACE_OF_REVOLUTION", 0)
    row["n_bsplines"] = counts.get("B_SPLINE_SURFACE_WITH_KNOTS", 0)
    known = {
        "PLANE", "CYLINDRICAL_SURFACE", "CONICAL_SURFACE",
        "SPHERICAL_SURFACE", "TOROIDAL_SURFACE",
        "SURFACE_OF_REVOLUTION", "B_SPLINE_SURFACE_WITH_KNOTS",
    }
    row["n_other_surfaces"] = sum(
        count for name, count in counts.items() if name not in known
    )


def _fill_corner_columns(row: dict[str, Any], trace: Trace) -> None:
    if trace.corner_failures:
        first = trace.corner_failures[0]
        row["failing_surface_triple"] = first["entities"]
        row["jacobian_rank"] = first["rank"]
        row["jacobian_condition"] = _fmt(first["condition"])
        row["tangent_angle_deg"] = _fmt(first["tangent_angle_deg"])
        row["corner_shift_mm"] = _fmt(first["shift_mm"])
        row["corner_residual_mm"] = _fmt(first["residual_mm"])
        row["shift_limit_mm"] = _fmt(first["shift_limit_mm"])
        row["residual_limit_mm"] = _fmt(first["residual_limit_mm"])
    else:
        row["jacobian_condition"] = _fmt(trace.corner_worst_condition)
        row["tangent_angle_deg"] = _fmt(trace.corner_min_angle)


def _fill_edge_columns(row: dict[str, Any], trace: Trace) -> None:
    if trace.edge_failures:
        first = trace.edge_failures[0]
        row["failing_surface_pair"] = first["pair"]
        detail = first.get("detail") or ""
        worst = _num(r"worst ([-+0-9.eE]+) mm", detail)
        tolerance = _num(r"reach ([-+0-9.eE]+) mm", detail)
        row["spline_worst_mm"] = _fmt(worst)
        row["spline_tolerance_mm"] = _fmt(tolerance)
    elif trace.projection_pairs:
        row["failing_surface_pair"] = trace.projection_pairs.most_common(1)[0][0]
    if trace.spline_controls:
        row["spline_control_points"] = max(trace.spline_controls)


def _fill_validation_columns(row: dict[str, Any], validation: dict[str, Any]) -> None:
    statuses = validation.get("occt_statuses") or []
    row["occt_statuses"] = ";".join(str(status) for status in statuses)
    row["is_valid"] = _fmt(validation.get("is_valid"))
    row["free_edges"] = validation.get("free_edges")
    row["n_solids"] = validation.get("n_solids")
    row["volume_mm3"] = _fmt(validation.get("volume_mm3"))
    row["mesh_volume_mm3"] = _fmt(validation.get("mesh_volume_mm3"))
    row["rel_volume_err"] = _fmt(validation.get("rel_volume_err"))
    row["max_vertex_dist_mm"] = _fmt(validation.get("max_vertex_dist_mm"))
    row["rule2_ok"] = _fmt(validation.get("rule2_ok"))
    row["rule3_ok"] = _fmt(validation.get("rule3_ok"))


def _fill_deep_columns(row: dict[str, Any], census: dict[str, Any]) -> None:
    if census.get("error"):
        return
    row["deep_face_surfaces"] = ";".join(
        f"{name}:{count}"
        for name, count in (census.get("face_surfaces") or {}).items()
    )
    row["deep_seam_edges"] = census.get("seam_edges")
    row["deep_degenerate_edges"] = census.get("degenerate_edges")
    row["deep_free_edges"] = census.get("free_bound_edges", census.get("free_edges"))
    row["deep_nonmanifold_edges"] = census.get("nonmanifold_edges")
    row["deep_bad_wires"] = len(census.get("bad_wires") or [])
    row["deep_bad_shells"] = len(census.get("bad_shells") or [])
    worst = census.get("worst_vertex") or {}
    nearest = worst.get("nearest") or {}
    if nearest:
        row["deep_worst_face"] = (
            f"face{nearest.get('face')}:{nearest.get('surface')}"
            f"@{worst.get('distance_mm'):.6g}mm"
        )


def _fmt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        if not math.isfinite(value):
            return "inf" if value > 0 else "-inf"
        return f"{value:.10g}"
    return str(value)


def _json_number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


# ---------------------------------------------------------------------------
# Experiments
# ---------------------------------------------------------------------------


def _experiment_outcome(
    export: Any,
    final_triangles: Sequence[Sequence[int]],
    vertices: Sequence[Sequence[float]],
    validator: Any,
    validate_module: Any,
) -> str:
    if export.refusal is not None:
        return "refused"
    validation = _validate_export(
        export.step_text, vertices, final_triangles, validator, validate_module
    )
    return "exact" if validation.get("ok") else "emits-invalid"


def _run_experiments(
    row: dict[str, Any],
    item: dict[str, str],
    vertices: Sequence[Sequence[float]],
    triangles: Sequence[Sequence[int]],
    groups: Sequence[Any],
    baseline_trace: Trace,
    *,
    validator: Any,
    validate_module: Any,
) -> None:
    """Try the applicable unblock knobs; record exact/emits-invalid/refused."""
    from catpart.brep import exact_solid as es

    del item
    has_edge = any(
        error["refusal"].startswith("edge-spline")
        for error in baseline_trace.errors
    )
    has_corner = any(
        error["refusal"].startswith("corner-refit")
        for error in baseline_trace.errors
    )
    if not has_edge and not has_corner:
        return

    def attempt(
        column: str,
        overrides: dict[str, Any],
        analytic_pairs: set[tuple[str, str]] | None = None,
        solve_fallback: bool = False,
    ) -> None:
        try:
            export, final_triangles, _trace = _emit_once(
                vertices,
                triangles,
                groups,
                overrides=overrides,
                analytic_pairs=analytic_pairs,
                solve_fallback=solve_fallback,
            )
            outcome = _experiment_outcome(
                export, final_triangles, vertices, validator, validate_module
            )
        except Exception as exc:  # noqa: BLE001 - experiment isolation
            outcome = f"crashed:{type(exc).__name__}"
        row[column] = outcome

    if has_edge:
        attempt(
            "experiment_spline_points",
            {"_SPLINE_MAX_DATA_POINTS": es._SPLINE_MAX_DATA_POINTS * 4},
        )
        attempt(
            "experiment_spline_tolerance",
            {"SPLINE_SURFACE_TOLERANCE_MM": 1e-3},
        )
        pairs: set[tuple[str, str]] = set()
        for entry in baseline_trace.edge_failures:
            if (entry.get("analytic") or {}).get("entity") not in {
                "LINE",
                "CIRCLE",
                "ELLIPSE",
            }:
                continue
            keys = entry.get("surface_keys") or []
            if len(keys) == 2:
                pairs.add(tuple(sorted(keys)))
        if pairs:
            attempt("experiment_analytic_edge", {}, analytic_pairs=pairs)
    if has_corner:
        attempt("experiment_corner_rank", {"CORNER_REFIT_RANK_TOL": 1e-6})
        attempt(
            "experiment_corner_shift",
            {
                "CORNER_REFIT_TOLERANCE_MM": 0.05,
                "CORNER_REFIT_RESIDUAL_FLOOR_MM": 1e-6,
            },
        )
        attempt("experiment_corner_generic", {}, solve_fallback=True)


# ---------------------------------------------------------------------------
# CSV assembly and summaries
# ---------------------------------------------------------------------------


def build_parts_csv(rows: Sequence[dict[str, Any]], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=PART_COLUMNS, lineterminator="\n"
        )
        writer.writeheader()
        for row in sorted(rows, key=lambda item: item["sha256"]):
            flat = {name: row.get(name, "") for name in PART_COLUMNS}
            if not flat["recovered_by"]:
                # Derive from the experiment cells so a resumed/older JSONL
                # without the convenience column still joins correctly.
                flat["recovered_by"] = ";".join(
                    column.removeprefix("experiment_")
                    for column in EXPERIMENT_COLUMNS
                    if flat.get(column) == "exact"
                )
            writer.writerow(flat)


def summarize_parts(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate the parts CSV by fix class, ranked by upper-bound recovery."""
    by_class: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_class[row.get("fix_class") or "other"].append(row)
    total = len(rows)
    summaries: list[dict[str, Any]] = []
    for fix_class, items in by_class.items():
        exact = sum(1 for item in items if item.get("recovery_upper_bound") == "exact")
        invalid = sum(
            1 for item in items if item.get("recovery_upper_bound") == "emits-invalid"
        )
        recovered = sorted(
            {
                name.removeprefix("experiment_")
                for item in items
                for name, value in item.items()
                if name.startswith("experiment_") and value == "exact"
            }
        )
        pairs = Counter(
            item.get("failing_surface_pair")
            or item.get("failing_surface_triple")
            or "n/a"
            for item in items
        )
        roots = Counter(item.get("root_cause") or "other" for item in items)
        summaries.append(
            {
                "fix_class": fix_class,
                "parts": len(items),
                "share_pct": len(items) / total * 100.0 if total else 0.0,
                "recovered_by_experiment": ";".join(recovered),
                "exact_recoveries": exact,
                "emits_invalid": invalid,
                "surface_pairs": ";".join(
                    f"{pair}:{count}" for pair, count in pairs.most_common(6)
                ),
                "root_causes": ";".join(
                    f"{root}:{count}" for root, count in roots.most_common(6)
                ),
            }
        )
    summaries.sort(
        key=lambda item: (
            -int(item["exact_recoveries"]),
            -int(item["parts"]),
            item["fix_class"],
        )
    )
    for rank, summary in enumerate(summaries, start=1):
        summary["rank"] = rank
        notes = []
        if int(summary["exact_recoveries"]):
            notes.append(
                f"{summary['exact_recoveries']} part(s) convert exactly "
                f"with {summary['recovered_by_experiment'] or 'an experiment'}"
            )
        if int(summary["emits_invalid"]):
            notes.append(
                f"{summary['emits_invalid']} part(s) emit but stay outside the metric"
            )
        summary["notes"] = "; ".join(notes) or "no experiment recovered a part"
    return summaries


def build_summary_csv(
    rows: Sequence[dict[str, Any]], out_path: Path
) -> None:
    summaries = summarize_parts(rows)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=SUMMARY_COLUMNS, lineterminator="\n"
        )
        writer.writeheader()
        for summary in summaries:
            writer.writerow({name: summary.get(name, "") for name in SUMMARY_COLUMNS})


def read_parts_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def print_summary(parts_path: Path) -> int:
    rows = read_parts_csv(parts_path)
    summaries = summarize_parts(rows)
    statuses = Counter(row.get("status") or "" for row in rows)
    print(f"parts: {len(rows)}")
    print("status: " + " ".join(f"{k}={v}" for k, v in sorted(statuses.items())))
    for summary in summaries:
        print(
            f"{summary['rank']:>2} {summary['fix_class']:<32} "
            f"parts={summary['parts']:<4} exact={summary['exact_recoveries']:<3} "
            f"invalid={summary['emits_invalid']:<3} "
            f"{summary['recovered_by_experiment']}"
        )
    return 0


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------


def _selftest() -> int:
    failures: list[str] = []

    def check(condition: bool, message: str) -> None:
        if not condition:
            failures.append(message)

    check(is_post_surface_cause("edge-spline-exceeded"), "edge cause")
    check(is_post_surface_cause("corner-refit-shift-exceeded"), "corner cause")
    check(is_post_surface_cause("BRepCheck_CheckFail"), "brepcheck cause")
    check(is_post_surface_cause("rule3"), "rule3 cause")
    check(not is_post_surface_cause("unfitted-faces"), "unfitted not owned")
    check(not is_post_surface_cause("no-closed-shell"), "no shell not owned")

    eigenvalues = _symmetric_eigenvalues3(
        [[2.0, 0.0, 0.0], [0.0, 3.0, 0.0], [0.0, 0.0, 5.0]]
    )
    check(
        all(abs(a - b) < 1e-12 for a, b in zip(eigenvalues, [5.0, 3.0, 2.0])),
        f"eigenvalues {eigenvalues}",
    )
    condition = _jacobian_condition(
        [[1.0, 0.0, 0.0], [0.0, 2.0, 0.0]]
    )
    check(
        condition is not None and abs(condition - 2.0) < 1e-12,
        f"condition {condition}",
    )
    angle = _pair_angle_deg([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    check(angle is not None and abs(angle - 90.0) < 1e-9, f"angle {angle}")

    # Row-level classification on a synthetic edge failure.
    trace = Trace()
    trace.errors = [
        {
            "refusal": "edge-spline-exceeded",
            "detail": "projected B-spline cannot reach 5e-05 mm (worst 0.001 mm)",
            "where": "_interpolating_curve",
        }
    ]
    row = {
        "status": "emitter_refused",
        "refusal_class": "edge-spline-exceeded",
        "refusal_detail": trace.errors[0]["detail"],
    }
    result = classify(row, trace, None)
    check(result["stage"] == "edge-curve", f"stage {result['stage']}")
    check(
        result["sub_mechanism"] == "edge-spline-accuracy",
        f"mechanism {result['sub_mechanism']}",
    )
    row["experiment_spline_points"] = "exact"
    result = classify(row, trace, None)
    check(result["fix_class"] == "spline-knot-increase", f"fix {result['fix_class']}")
    check(result["recovery_upper_bound"] == "exact", "recovery exact")

    # Rule-3 honest negative.
    trace = Trace()
    row = {
        "status": "validation_failed",
        "refusal_class": "rule3",
        "refusal_detail": "rule3: max_vertex_dist_mm=0.3 rel_volume_err=0.01",
        "max_vertex_dist_mm": "0.3",
        "rel_volume_err": "0.01",
    }
    result = classify(row, trace, None)
    check(result["stage"] == "fidelity", f"rule3 stage {result['stage']}")
    check(
        result["fix_class"] == "fidelity-honest-negative",
        f"rule3 fix {result['fix_class']}",
    )

    # Summary arithmetic.
    rows = [
        {
            "sha256": "a" * 64,
            "fix_class": "spline-knot-increase",
            "recovery_upper_bound": "exact",
            "experiment_spline_points": "exact",
            "failing_surface_pair": "PLANE/CYLINDRICAL_SURFACE",
            "root_cause": "spline-refinement",
        },
        {
            "sha256": "b" * 64,
            "fix_class": "spline-knot-increase",
            "recovery_upper_bound": "none",
            "failing_surface_pair": "PLANE/CYLINDRICAL_SURFACE",
            "root_cause": "spline-refinement",
        },
        {
            "sha256": "c" * 64,
            "fix_class": "fidelity-honest-negative",
            "recovery_upper_bound": "none",
            "root_cause": "rule3-volume",
        },
    ]
    summaries = summarize_parts(rows)
    check(summaries[0]["fix_class"] == "spline-knot-increase", "summary rank 1")
    check(summaries[0]["exact_recoveries"] == 1, "summary exact count")
    check(summaries[0]["parts"] == 2, "summary parts")
    check(summaries[1]["fix_class"] == "fidelity-honest-negative", "summary rank 2")

    if failures:
        for failure in failures:
            print(f"selftest FAIL: {failure}", file=sys.stderr)
        return 1
    print("selftest ok: selection predicate, 3x3 eigen, corner metrics, "
          "classification, summary ranking")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _write_selection(path: Path) -> int:
    rows = select_parts()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "sha256", "local_path", "source", "family",
                "wave5_status", "wave5_cause",
            ],
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(rows)
    print(f"selection: {len(rows)} dev parts -> {path}")
    return 0


def _run_selection(args: argparse.Namespace) -> int:
    if str(TRIAGE_DIR) not in sys.path:
        sys.path.insert(0, str(TRIAGE_DIR))
    import exact_step_validate as validate_module
    from exact_step_validate import PersistentOCCTValidator

    with args.selection.open(newline="", encoding="utf-8") as handle:
        items = list(csv.DictReader(handle))
    if args.limit:
        items = items[: args.limit]
    if args.shards > 1:
        items = [
            item for index, item in enumerate(items) if index % args.shards == args.shard
        ]
    args.out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    done: set[str] = set()
    if args.resume and args.out_jsonl.is_file():
        with args.out_jsonl.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    done.add(json.loads(line)["sha256"])
                except (json.JSONDecodeError, KeyError):
                    continue
    pending = [item for item in items if item["sha256"] not in done]
    validator = PersistentOCCTValidator(occ_python=str(args.occ_python))
    try:
        with args.out_jsonl.open("a", encoding="utf-8") as out:
            for index, item in enumerate(pending, start=1):
                print(
                    f"[{index}/{len(pending)}] start {item['sha256'][:12]}",
                    file=sys.stderr,
                    flush=True,
                )
                row = diagnose_part(
                    item,
                    corpus_root=args.corpus_root,
                    occ_python=args.occ_python,
                    validator=validator,
                    validate_module=validate_module,
                    experiments=not args.no_experiments,
                    deep=not args.no_deep,
                )
                out.write(json.dumps(row) + "\n")
                out.flush()
                print(
                    f"[{index}/{len(pending)}] {item['sha256'][:12]} "
                    f"{row['status']} {row['sub_mechanism']} "
                    f"{row['fix_class']}",
                    file=sys.stderr,
                )
    finally:
        validator.close()
    return 0


def _build_csvs(args: argparse.Namespace) -> int:
    rows: list[dict[str, Any]] = []
    with args.jsonl.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    unique = {row["sha256"]: row for row in rows}
    build_parts_csv(list(unique.values()), args.parts_csv)
    build_summary_csv(list(unique.values()), args.summary_csv)
    print(f"parts: {len(unique)} -> {args.parts_csv}")
    print(f"summary: {len(summarize_parts(list(unique.values())))} -> {args.summary_csv}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Post-surface-fit topology/edge/corner/OCCT refusal "
        "forensics (dyn-52)."
    )
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--select-csv", type=Path)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--selection", type=Path)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--occ-python", type=Path, default=DEFAULT_OCC_PYTHON)
    parser.add_argument("--out-jsonl", type=Path)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--shard", type=int, default=0)
    parser.add_argument("--shards", type=int, default=1)
    parser.add_argument("--no-experiments", action="store_true")
    parser.add_argument("--no-deep", action="store_true")
    parser.add_argument("--build-csvs", action="store_true")
    parser.add_argument("--jsonl", type=Path)
    parser.add_argument("--parts-csv", type=Path,
                        default=DATA / "topology-refusals-parts.csv")
    parser.add_argument("--summary-csv", type=Path,
                        default=DATA / "topology-refusals-summary.csv")
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.worker:
        return run_worker()
    if args.selftest:
        return _selftest()
    if args.select_csv:
        return _write_selection(args.select_csv)
    if args.run:
        if args.selection is None or args.out_jsonl is None:
            parser.error("--run needs --selection and --out-jsonl")
        if args.shards < 1 or not 0 <= args.shard < args.shards:
            parser.error("--shard must be in [0, --shards)")
        return _run_selection(args)
    if args.build_csvs:
        if args.jsonl is None:
            parser.error("--build-csvs needs --jsonl")
        return _build_csvs(args)
    if args.summary:
        return print_summary(args.parts_csv)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
