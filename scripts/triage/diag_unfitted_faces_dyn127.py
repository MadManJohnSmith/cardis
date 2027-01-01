#!/usr/bin/env python3
"""dyn-127: why does each ``unfitted-faces`` group of the dyn-125 cohort fail?

The dyn-125 full-Dev exact-STEP run
(:file:`docs/evidence/2026-12-09-dyn-125-current-rule1-dev.md`) measured
530/1,381 exact-valid Dev parts.  Its largest actionable refusal class is
``emitter_refused,unfitted-faces``: 298 parts (21.5786%).  At least one
decoded face group of a closed shell leaves :func:`refine_face_groups`
with no surface after the whole cp-04/cp-05 ladder (plane, cylinder,
cone, sphere, torus, revolution, fitted B-spline).

This diagnostic re-runs the production pipeline for a deterministic
sample of that cohort and measures, per still-unfitted group:

* the group's shape (triangles, unique vertices, bbox diagonal, edge
  components, 15-degree dihedral components);
* the best residual every production family reaches when its acceptance
  gate is instrumented open (:data:`PROBE_TOL_MM`, 1000x the 1e-3 mm
  contract) -- so the number is the family's own optimizer residual, not
  an acceptance decision;
* the residual of an *extended* B-spline graph net up to
  :data:`EXT_BSPLINE_MAX_CONTROLS` controls, which separates "the net cap
  binds" from "no graph patch reaches the tolerance";
* whether the group lies inside a closed solid of the part (the emitter
  only refuses an unfitted face that a solid actually uses).

The measured taxonomy is written as JSONL per part plus deterministic
CSVs (``--build``): per-group, per-part and a class summary.  Every
figure in the dyn-127 evidence note is a cell of those CSVs.

Class vocabulary (one primary class per group, plus independent flags;
each class is documented in the note together with what it does NOT
discriminate):

* ``bh-fits`` -- the production fit already succeeds (cannot happen in
  this cohort; kept as a self-check);
* ``bspline-control-cap`` -- no production family fits, but an extended
  graph net reaches ``<= TOL_MM``;
* ``disjoint-components`` -- the group has two or more edge-disconnected
  triangle components, which ``_split_components`` never splits because
  no sharp dihedral exists between disjoint patches;
* ``near-miss`` -- the best production family residual is within
  :data:`NEAR_MISS_FACTOR` x ``TOL_MM`` (but above it);
* ``far-above-tolerance`` -- the best production family residual is
  worse than that, or no family produced a candidate inside the probe
  gate;
* ``probe-gate-exceeded`` -- no family produced a candidate even at
  :data:`PROBE_TOL_MM` (a lower bound, not a value: ``>=`` the gate).

Import discipline: module level is stdlib-only.  ``catpart`` and the
sibling emitter are imported lazily inside the analysis so ``--selftest``
and ``--build`` run without the corpus.

Runtime contract (the corpus is large and shared):

* Dev split only: the cohort is the already-measured dyn-125 Dev rows and
  any path carrying the held-out v2 markers is refused structurally;
* one JSONL row per part, flushed immediately;
* ``--part-timeout-s`` (SIGALRM) caps one part's analysis;
* ``--resume`` skips already-recorded parts.

Modes::

    # census run (caller holds /tmp/catpart-corpus-run.lock, ulimit -Sv)
    diag_unfitted_faces_dyn127.py --out-jsonl RUN.jsonl --sample 99 \\
        --batch-size 10 --part-timeout-s 240 --resume

    # deterministic CSVs from the runtime JSONL
    diag_unfitted_faces_dyn127.py --build --parts-jsonl RUN.jsonl

    # verify the committed CSV family against the builder rules
    diag_unfitted_faces_dyn127.py --check

    # synthetic self-test (no corpus)
    diag_unfitted_faces_dyn127.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import signal
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DEFAULT_PARTS_CSV = DATA / "dyn-125-dev-parts.csv"
DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
DEFAULT_OUT_DIR = (
    Path.home() / ".local/state/catpart-parser/coding-plan/runs/dyn-127"
)
DEFAULT_OUT_JSONL = DEFAULT_OUT_DIR / "unfitted-census.jsonl"

DEFAULT_GROUP_CSV = DATA / "dyn-127-unfitted-face-census.csv"
DEFAULT_PART_CSV = DATA / "dyn-127-unfitted-parts.csv"
DEFAULT_SUMMARY_CSV = DATA / "dyn-127-unfitted-census-summary.csv"

#: dyn-125 taxonomy cell this census expands.
COHORT_STATUS = "emitter_refused"
COHORT_CAUSE = "unfitted-faces"
#: Deterministic sample size (the ticket floor is 80).
DEFAULT_SAMPLE = 99

#: Instrumented acceptance gate for the per-family probes: 1000x the
#: pre-registered 1e-3 mm contract.  No acceptance decision uses it; it
#: only lets a near family report its own residual instead of ``None``.
PROBE_TOL_MM = 1.0
#: Production acceptance tolerance (plan rule 3 / ``surface_fit.TOL_MM``).
TOL_MM = 1e-3
#: ``best_max <= factor * TOL_MM`` is a near miss, not a far one.
NEAR_MISS_FACTOR = 3.0
#: Control counts of the extended graph-net probe.  Stops when the group
#: has fewer unique vertices than ``count * count`` (same evidence law as
#: :func:`catpart.brep.surface_fit._bspline_graph_fit`).
EXT_BSPLINE_CONTROL_COUNTS = (4, 6, 8, 10, 12, 14, 16, 18, 20)
EXT_BSPLINE_MAX_CONTROLS = 20
#: Production 15-degree dihedral split angle (``refine_face_groups``).
SPLIT_ANGLE_DEG = 15.0
#: Structural guard: the held-out v2 split must never be opened.
HELDOUT_V2_MARKERS = ("heldout-v2", "heldout_v2")

FAMILIES = ("plane", "cylinder", "cone", "sphere", "torus", "revolution", "bspline")
#: Families whose seed search is capped by ``KASA_PREFILTER_TOP``/
#: ``KASA_PREFILTER_TOL_FACTOR``: the deep probe refines every seed.
DEEP_SEED_FAMILIES = ("cylinder", "cone", "torus")
CLASSES = (
    "search-miss",
    "bspline-control-cap",
    "disjoint-components",
    "near-miss",
    "far-above-tolerance",
    "probe-gate-exceeded",
)

#: Per-group CSV columns.  The builder writes exactly this width.
GROUP_COLUMNS = (
    "part_id",
    "census_band",
    "local_path",
    "face_id",
    "component_id",
    "emitted_face_id",
    "provenance",
    "in_solid",
    "n_triangles",
    "n_points",
    "bbox_diag_mm",
    "n_components",
    "n_split_components_15deg",
    "best_family",
    "best_max_mm",
    "best_rms_mm",
    "deep_family",
    "ext_bspline_controls",
    "ext_bspline_max_mm",
    "ext_bspline_rms_mm",
    "cls",
    "flag_search_miss",
    "flag_bspline_cap",
    "flag_disjoint",
    "flag_near_miss",
)
#: ``p_<family>_{max_mm,outcome,gate_mm}`` open-gate probe columns.
GROUP_COLUMNS += tuple(
    f"p_{family}_{suffix}"
    for family in FAMILIES
    for suffix in ("max_mm", "outcome", "gate_mm")
)
#: ``d_<family>_max_mm`` deep-seed probes (unchanged 1e-3 mm gate).
GROUP_COLUMNS += tuple(f"d_{family}_max_mm" for family in DEEP_SEED_FAMILIES)

PART_COLUMNS = (
    "part_id",
    "census_band",
    "local_path",
    "analysis",
    "error",
    "n_input_groups",
    "n_refined_groups",
    "n_unfitted_groups",
    "n_unfitted_in_solids",
    "n_unfitted_outside_solids",
    "n_solids",
    "face_id_collisions",
    "n_class_search_miss",
    "n_class_bspline_control_cap",
    "n_class_disjoint_components",
    "n_class_near_miss",
    "n_class_far_above_tolerance",
    "n_class_probe_gate_exceeded",
    "refine_ms",
    "rss_mb",
)
SUMMARY_COLUMNS = (
    "metric",
    "value",
    "note",
)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _fmt(value: float | None) -> str:
    if value is None or not math.isfinite(value):
        return ""
    return f"{value:.9g}"


def _ratio(numerator: int, denominator: int) -> str:
    if denominator <= 0:
        return "0.0000"
    return f"{100.0 * numerator / denominator:.4f}"


def _sha_sort_key(record: dict[str, str]) -> str:
    return (record.get("sha256") or "").strip()


def _refuse_heldout_v2(paths: Sequence[object]) -> None:
    for path in paths:
        text = str(path).lower()
        for marker in HELDOUT_V2_MARKERS:
            if marker in text:
                raise SystemExit(f"refusing held-out v2 marker {marker!r} in {path}")


def _even_sample(rows: list[dict[str, str]], size: int) -> list[dict[str, str]]:
    """Deterministic even-spaced sample of the sha256-sorted cohort."""

    if size <= 0:
        return []
    ordered = sorted(rows, key=_sha_sort_key)
    if size >= len(ordered):
        return ordered
    if size == 1:
        return [ordered[0]]
    last = len(ordered) - 1
    indices = sorted({round(index * last / (size - 1)) for index in range(size)})
    return [ordered[index] for index in indices]


def _cohort(parts_csv: Path) -> list[dict[str, str]]:
    with parts_csv.open(newline="", encoding="utf-8") as handle:
        rows = [
            record
            for record in csv.DictReader(handle)
            if record.get("status") == COHORT_STATUS
            and record.get("primary_cause") == COHORT_CAUSE
        ]
    for record in rows:
        _refuse_heldout_v2((record.get("local_path") or "", record.get("sha256") or ""))
    return rows


# ---------------------------------------------------------------------------
# Per-part timeout
# ---------------------------------------------------------------------------


class PartTimeout(Exception):
    """SIGALRM cap for one part's analysis."""


@contextmanager
def _part_timeout(seconds: float | None) -> Iterator[None]:
    if not seconds:
        yield
        return
    previous = signal.signal(signal.SIGALRM, _raise_timeout)
    signal.setitimer(signal.ITIMER_REAL, float(seconds))
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0.0)
        signal.signal(signal.SIGALRM, previous)


def _raise_timeout(_signum: int, _frame: object) -> None:
    raise PartTimeout


def _rss_mb() -> float:
    try:
        with open("/proc/self/status", encoding="ascii") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024.0, 1)
    except OSError:
        pass
    return 0.0


# ---------------------------------------------------------------------------
# Probe instruments
# ---------------------------------------------------------------------------


def _call(fn) -> tuple[str, float | None, float | None]:
    """Run one probe; return ``(outcome, max_mm, rms_mm)``."""
    try:
        surface = fn()
    except Exception:  # noqa: BLE001 - a probe defect is data, not a crash
        return ("error", None, None)
    if surface is None:
        return ("refused", None, None)
    return ("fit", float(surface.max_mm), float(surface.rms_mm))


class _plane_guard_open:
    """Disable the cheaper-family guards for the duration of one probe.

    The production fitter refuses a quadric when a plane reproduces the
    group inside ``tol_mm`` (an Occam guard).  For an *unfitted* group
    that guard cannot be the production reason -- a plane inside the
    ``1e-3 mm`` gate would have been accepted by the plane pass -- but at
    the instrumented :data:`PROBE_TOL_MM` gate it would hide the family's
    own residual.  The guard only reads ``_plane_geometry``; neutralizing
    it for the probe changes no acceptance decision.
    """

    def __init__(self, surface_fit) -> None:
        self._module = surface_fit
        self._original = None

    def __enter__(self):
        self._original = self._module._plane_geometry
        self._module._plane_geometry = lambda *_args, **_kwargs: None
        return self

    def __exit__(self, *_exc) -> None:
        self._module._plane_geometry = self._original


def _probe_group(points: object, group: object, axes: object) -> dict[str, Any]:
    """Measure every production family with its acceptance gate opened.

    Seeds and neighbours mirror the production ladder call for the
    family; the acceptance gate is :data:`PROBE_TOL_MM` and the
    cheaper-family guards are neutralized (:class:`_plane_guard_open`)
    so the reported residual is the family's own optimizer residual.
    ``p_*_gate_mm`` records the gate actually used.
    """

    from catpart.brep import surface_fit as sf

    gates = {family: PROBE_TOL_MM for family in FAMILIES}
    probes = {
        "plane": lambda: sf.fit_plane_group(points, group, tol_mm=gates["plane"]),
        "cylinder": lambda: sf.fit_cylinder_group(
            points,
            group,
            neighbor_axes=axes,
            tol_mm=gates["cylinder"],
            expand_neighbor_crosses=False,
        ),
        "cone": lambda: sf.fit_cone_group(
            points,
            group,
            neighbor_axes=axes,
            tol_mm=gates["cone"],
            expand_neighbor_crosses=False,
            _cylinder=None,
        ),
        "sphere": lambda: sf.fit_sphere_group(
            points,
            group,
            tol_mm=gates["sphere"],
            _cylinder=None,
            _cone=None,
        ),
        "torus": lambda: sf.fit_torus_group(
            points,
            group,
            neighbor_axes=axes,
            tol_mm=gates["torus"],
            expand_neighbor_crosses=False,
            _cylinder=None,
            _cone=None,
            _sphere=None,
        ),
        "revolution": lambda: sf.fit_revolution_group(
            points,
            group,
            neighbor_axes=axes,
            tol_mm=gates["revolution"],
            _plane=None,
            _cylinder=None,
            _cone=None,
            _sphere=None,
            _torus=None,
        ),
        "bspline": lambda: sf.fit_bspline_surface_group(
            points,
            group,
            tol_mm=gates["bspline"],
            _plane=None,
            _revolution=None,
        ),
    }
    measured: dict[str, Any] = {}
    for family in FAMILIES:
        if family == "bspline":
            outcome, maximum, rms = _call(probes[family])
        else:
            with _plane_guard_open(sf):
                outcome, maximum, rms = _call(probes[family])
        measured[f"p_{family}_max_mm"] = maximum
        measured[f"p_{family}_rms_mm"] = rms
        measured[f"p_{family}_outcome"] = outcome
        measured[f"p_{family}_gate_mm"] = gates[family]
    for family in DEEP_SEED_FAMILIES:
        measured[f"d_{family}_max_mm"] = _deep_seed_probe(
            sf, points, group, axes, family
        )
    return measured


def _deep_seed_probe(
    surface_fit,
    points: object,
    group: object,
    axes: object,
    family: str,
) -> float | None:
    """Refit one family at the unchanged gate with every seed LM-refined.

    The production search only refines the best ``KASA_PREFILTER_TOP``
    seeds plus those inside ``KASA_PREFILTER_TOL_FACTOR * tol_mm``.  The
    probe lifts both caps for a single call, so a returned surface means
    "this family reaches the ``1e-3 mm`` contract with a wider but still
    deterministic seed search".  Nothing about acceptance changes: the
    call still uses ``TOL_MM``.
    """

    original_top = surface_fit.KASA_PREFILTER_TOP
    original_factor = surface_fit.KASA_PREFILTER_TOL_FACTOR
    surface_fit.KASA_PREFILTER_TOP = surface_fit.MAX_SEEDS
    surface_fit.KASA_PREFILTER_TOL_FACTOR = 1e9
    try:
        if family == "cylinder":
            surface = surface_fit.fit_cylinder_group(
                points,
                group,
                neighbor_axes=axes,
                tol_mm=TOL_MM,
                expand_neighbor_crosses=False,
            )
        elif family == "cone":
            surface = surface_fit.fit_cone_group(
                points,
                group,
                neighbor_axes=axes,
                tol_mm=TOL_MM,
                expand_neighbor_crosses=False,
                _cylinder=None,
            )
        elif family == "torus":
            surface = surface_fit.fit_torus_group(
                points,
                group,
                neighbor_axes=axes,
                tol_mm=TOL_MM,
                expand_neighbor_crosses=False,
                _cylinder=None,
                _cone=None,
                _sphere=None,
            )
        else:  # pragma: no cover - guarded by DEEP_SEED_FAMILIES
            return None
    except Exception:  # noqa: BLE001 - a probe defect is data
        return None
    finally:
        surface_fit.KASA_PREFILTER_TOP = original_top
        surface_fit.KASA_PREFILTER_TOL_FACTOR = original_factor
    return None if surface is None else float(surface.max_mm)


def _extended_bspline_patch(
    points: list[tuple[float, float, float]],
    triangles: list[tuple[tuple[float, float, float], ...]],
    tol_mm: float,
) -> tuple[float, float, int] | None:
    """Best graph-net residual up to :data:`EXT_BSPLINE_MAX_CONTROLS` controls.

    Independent of the production cap: it mirrors
    :func:`catpart.brep.surface_fit._bspline_graph_fit`'s contract (fold
    guard, physical Greville abscissae, same sample stride) but walks a
    longer control ladder.  Only the residual is reported; this function
    never decides acceptance.
    """

    from catpart.brep import surface_fit as sf

    geometry = sf._plane_geometry(points, triangles)
    if geometry is None or len(points) < sf.BSPLINE_SURFACE_MIN_POINTS:
        return None
    origin = geometry[1]
    normals = [geometry[0]]
    folded = sf._projection_fold_count(points, triangles, geometry[0])
    if folded and folded * 4 <= len(triangles):
        normals.extend(
            sf._unfolded_projection_normals(triangles, geometry[0])
        )
    best: tuple[float, float, int] | None = None
    for normal in normals:
        frame = sf._perp_basis(normal)
        if frame is None:
            continue
        u_dir, v_dir = frame
        raw_u = [sf._dot(sf._sub(point, origin), u_dir) for point in points]
        raw_v = [sf._dot(sf._sub(point, origin), v_dir) for point in points]
        raw_z = [sf._dot(sf._sub(point, origin), normal) for point in points]
        folded_triangles = False
        for triangle in triangles:
            a, b, c = triangle
            ua = sf._dot(sf._sub(a, origin), u_dir)
            ub = sf._dot(sf._sub(b, origin), u_dir)
            uc = sf._dot(sf._sub(c, origin), u_dir)
            va = sf._dot(sf._sub(a, origin), v_dir)
            vb = sf._dot(sf._sub(b, origin), v_dir)
            vc = sf._dot(sf._sub(c, origin), v_dir)
            cross = (ub - ua) * (vc - va) - (uc - ua) * (vb - va)
            if cross < -sf.BSPLINE_SURFACE_GRAPH_FLOOR:
                folded_triangles = True
                break
        if folded_triangles:
            continue
        u_min = min(raw_u)
        v_min = min(raw_v)
        u_span = max(raw_u) - u_min
        v_span = max(raw_v) - v_min
        if u_span <= 1e-9 or v_span <= 1e-9:
            continue
        parameters = [
            (
                (raw_u[index] - u_min) / u_span,
                (raw_v[index] - v_min) / v_span,
                raw_z[index],
            )
            for index in range(len(points))
        ]
        sample = parameters
        if len(parameters) > sf.BSPLINE_SURFACE_FIT_SAMPLE:
            stride = math.ceil(len(parameters) / sf.BSPLINE_SURFACE_FIT_SAMPLE)
            sample = parameters[::stride]
        for control_count in EXT_BSPLINE_CONTROL_COUNTS:
            if control_count > EXT_BSPLINE_MAX_CONTROLS:
                break
            if control_count * control_count > len(parameters):
                break
            fitted = sf._fit_bspline_net(
                sample,
                parameters,
                control_count,
                origin,
                u_dir,
                v_dir,
                normal,
                u_min,
                v_min,
                u_span,
                v_span,
            )
            if fitted is None:
                continue
            _params, maximum, rms_mm = fitted
            if best is None or maximum < best[0]:
                best = (maximum, rms_mm, control_count)
            if maximum <= tol_mm:
                return best
    return best


def _classify(
    group_probe: dict[str, Any],
    *,
    n_components: int,
    n_split_components: int,
) -> dict[str, Any]:
    """Assign the documented primary class and the independent flags.

    ``search-miss`` comes from the deep-seed probes (unchanged gate, every
    seed refined); ``bspline-control-cap`` from the extended graph net;
    ``disjoint-components`` from the edge-component count; the residual
    bands from the open-gate probe landscape.
    """

    best_family = None
    best_max: float | None = None
    best_rms: float | None = None
    for family in FAMILIES:
        maximum = group_probe.get(f"p_{family}_max_mm")
        if maximum is None:
            continue
        if best_max is None or maximum < best_max:
            best_family = family
            best_max = maximum
            best_rms = group_probe.get(f"p_{family}_rms_mm")
    deep_family = ""
    for family in DEEP_SEED_FAMILIES:
        maximum = group_probe.get(f"d_{family}_max_mm")
        if maximum is not None and maximum <= TOL_MM:
            deep_family = family
            break
    ext_max = group_probe.get("ext_bspline_max_mm")
    bspline_max = group_probe.get("p_bspline_max_mm")
    flag_search_miss = bool(deep_family)
    flag_bspline_cap = bool(
        ext_max is not None
        and ext_max <= TOL_MM
        and (bspline_max is None or bspline_max > TOL_MM)
        and not flag_search_miss
    )
    flag_disjoint = n_components >= 2 and not flag_search_miss
    flag_near_miss = best_max is not None and best_max <= NEAR_MISS_FACTOR * TOL_MM
    if flag_search_miss:
        primary = "search-miss"
    elif flag_bspline_cap:
        primary = "bspline-control-cap"
    elif flag_disjoint:
        primary = "disjoint-components"
    elif flag_near_miss:
        primary = "near-miss"
    elif best_max is None:
        primary = "probe-gate-exceeded"
    else:
        primary = "far-above-tolerance"
    return {
        "best_family": best_family or "",
        "best_max_mm": best_max,
        "best_rms_mm": best_rms,
        "deep_family": deep_family,
        "cls": primary,
        "flag_search_miss": int(flag_search_miss),
        "flag_bspline_cap": int(flag_bspline_cap),
        "flag_disjoint": int(flag_disjoint),
        "flag_near_miss": int(flag_near_miss),
    }


# ---------------------------------------------------------------------------
# Per-part analysis
# ---------------------------------------------------------------------------


def analyse_part(
    sha256: str,
    local_path: str,
    corpus_root: Path,
) -> dict[str, Any]:
    """Reproduce production fitting and measure every unfitted group."""

    import mmap

    from catpart.brep import exact_solid, surface_fit as sf
    from catpart.geometry.export import export_mesh_with_faces

    import exact_step_emitter as emitter

    path = corpus_root / local_path
    part: dict[str, Any] = {
        "part_id": sha256,
        "local_path": local_path,
        "analysis": "ok",
        "error": "",
        "groups": [],
    }
    started = time.time()
    with path.open("rb") as handle:
        data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            _summary, vertices, triangles, groups = export_mesh_with_faces(data)
        finally:
            data.close()
    points, _flat, closed_groups, _closure = emitter._apply_shell_closure(
        vertices, triangles, groups, enabled=True, planar_caps=False
    )
    part["n_input_groups"] = len(closed_groups)
    refine_started = time.time()
    refined, fitted = sf.refine_face_groups(
        points, closed_groups, tol_mm=TOL_MM, merge_cosurface=True
    )
    part["refine_ms"] = round((time.time() - refine_started) * 1000.0, 3)
    part["n_refined_groups"] = len(refined)

    # The emitter re-indexes colliding face ids before extraction, so the
    # solid faces carry the *rewritten* ids, not the refined group ids.
    rewritten, surfaces, stats = emitter._reindex_face_keys(refined, fitted)
    part["face_id_collisions"] = int(stats.get("face_id_collisions", 0))
    solid_face_ids: set[int] = set()
    n_solids = 0
    try:
        extraction = exact_solid.extract_closed_components(points, rewritten)
    except Exception as exc:  # noqa: BLE001 - topology defect is data
        part["error"] = f"extract:{type(exc).__name__}: {exc}"
        extraction = None
    if extraction is not None:
        n_solids = len(extraction.solids)
        for solid in extraction.solids:
            for shell in (solid.outer, *solid.voids):
                for face in shell.faces:
                    solid_face_ids.add(int(face.face_id))
    part["n_solids"] = n_solids

    # The post-split ladder seeds cone/torus/revolution from the plane
    # normals of adjacent fitted groups; mirror that exact neighbour set.
    adjacency = sf._group_adjacency(list(refined))
    side_surfaces = [
        fitted.get((group.face_id, group.component_id)) for group in refined
    ]
    for index, group in enumerate(refined):
        emitted = rewritten[index]
        emitted_face_id = (
            int(emitted.face_id)
            if isinstance(emitted.face_id, int)
            else None
        )
        surface = (
            surfaces.get(emitted_face_id)
            if emitted_face_id is not None
            else None
        )
        if surface is not None:
            continue
        axes = sf._neighbor_axes(adjacency.get(index, set()), side_surfaces)
        triangles_group, refs = sf._group_triangles(points, group)
        unique = sf._unique_points(triangles_group)
        split = sf._split_components(
            triangles_group, refs, math.radians(SPLIT_ANGLE_DEG)
        )
        row: dict[str, Any] = {
            "face_id": str(group.face_id),
            "component_id": str(group.component_id),
            "emitted_face_id": ""
            if emitted_face_id is None
            else str(emitted_face_id),
            "provenance": group.provenance,
            "n_triangles": len(group.triangles),
            "n_points": len(unique),
            "bbox_diag_mm": sf._bbox_diagonal(unique) if unique else 0.0,
            "n_components": sf._group_component_count(refs),
            "n_split_components_15deg": len(split) if split else 1,
            "in_solid": int(emitted_face_id in solid_face_ids)
            if emitted_face_id is not None
            else 0,
        }
        row.update(_probe_group(points, group, axes))
        extended = _extended_bspline_patch(unique, triangles_group, TOL_MM)
        if extended is None:
            row["ext_bspline_max_mm"] = None
            row["ext_bspline_rms_mm"] = None
            row["ext_bspline_controls"] = ""
        else:
            row["ext_bspline_max_mm"] = extended[0]
            row["ext_bspline_rms_mm"] = extended[1]
            row["ext_bspline_controls"] = extended[2]
        row.update(
            _classify(
                row,
                n_components=row["n_components"],
                n_split_components=row["n_split_components_15deg"],
            )
        )
        part["groups"].append(row)
    part["wall_ms"] = round((time.time() - started) * 1000.0, 3)
    part["rss_mb"] = _rss_mb()
    return part


# ---------------------------------------------------------------------------
# Streaming run
# ---------------------------------------------------------------------------


def _resume_ids(out_jsonl: Path) -> set[str]:
    done: set[str] = set()
    if not out_jsonl.is_file():
        return done
    with out_jsonl.open(encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            try:
                record = json.loads(text)
            except json.JSONDecodeError:
                continue
            part_id = record.get("part_id")
            if part_id:
                done.add(str(part_id))
    return done


def _ensure_import_paths() -> None:
    """The corpus contract supplies ``catpart`` via ``PYTHONPATH``.

    The census is measured against a *pinned* source tree (the caller
    prepends it), so the script must not shadow it with the working
    copy's ``src`` when that path is already importable.
    """

    try:
        import catpart  # noqa: F401
    except ModuleNotFoundError:
        sys.path.insert(0, str(ROOT / "src"))
    sys.path.insert(0, str(Path(__file__).resolve().parent))


def _run(args: argparse.Namespace) -> int:
    _ensure_import_paths()
    _refuse_heldout_v2((args.parts_csv, args.corpus_root, args.out_jsonl))
    rows = _cohort(args.parts_csv)
    sampled = _even_sample(rows, args.sample)
    if args.offset:
        sampled = sampled[args.offset :]
    if args.limit is not None:
        sampled = sampled[: args.limit]
    print(
        f"cohort {len(rows)} parts; sample {len(sampled)} "
        f"(stride-even, sha256 order)",
        file=sys.stderr,
    )
    done = _resume_ids(args.out_jsonl) if args.resume else set()
    args.out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    processed = 0
    with args.out_jsonl.open("a", encoding="utf-8") as sink:
        for index, record in enumerate(sampled, start=1):
            sha256 = record["sha256"]
            if sha256 in done:
                continue
            band = record.get("census_band", "")
            part_started = time.time()
            try:
                with _part_timeout(args.part_timeout_s):
                    part = analyse_part(sha256, record["local_path"], args.corpus_root)
            except PartTimeout:
                part = {
                    "part_id": sha256,
                    "local_path": record["local_path"],
                    "analysis": "timeout",
                    "error": "part-timeout",
                    "groups": [],
                }
            except Exception as exc:  # noqa: BLE001 - one bad part never aborts
                part = {
                    "part_id": sha256,
                    "local_path": record["local_path"],
                    "analysis": "error",
                    "error": f"{type(exc).__name__}: {exc}",
                    "groups": [],
                }
            part["census_band"] = band
            part.setdefault("n_input_groups", 0)
            part.setdefault("n_refined_groups", 0)
            part.setdefault("n_solids", 0)
            part.setdefault("refine_ms", 0.0)
            part.setdefault("rss_mb", _rss_mb())
            part["wall_ms"] = round((time.time() - part_started) * 1000.0, 3)
            sink.write(json.dumps(part, sort_keys=True) + "\n")
            sink.flush()
            processed += 1
            print(
                f"[{index}/{len(sampled)}] {sha256[:12]} {part['analysis']} "
                f"unfitted={len(part['groups'])} "
                f"{part['wall_ms']:.0f} ms",
                file=sys.stderr,
            )
    print(
        f"processed {processed} parts in {time.time() - started:.1f} s -> "
        f"{args.out_jsonl}",
        file=sys.stderr,
    )
    return 0


# ---------------------------------------------------------------------------
# Deterministic CSV build
# ---------------------------------------------------------------------------


def _load_parts(jsonl: Path) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    with jsonl.open(encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if text:
                parts.append(json.loads(text))
    return parts


def _group_rows(part: dict[str, Any]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for group in part.get("groups", ()):
        record = {
            "part_id": part["part_id"],
            "census_band": part.get("census_band", ""),
            "local_path": part.get("local_path", ""),
        }
        for column in GROUP_COLUMNS:
            if column in record:
                continue
            value = group.get(column)
            if isinstance(value, float):
                record[column] = _fmt(value)
            elif value is None:
                record[column] = ""
            else:
                record[column] = str(value)
        rows.append(record)
    return rows


def _part_row(part: dict[str, Any]) -> dict[str, str]:
    counts = {name: 0 for name in CLASSES}
    for group in part.get("groups", ()):
        counts[group.get("cls", "")] = counts.get(group.get("cls", ""), 0) + 1
    in_solids = sum(int(group.get("in_solid") or 0) for group in part.get("groups", ()))
    total = len(part.get("groups", ()))
    return {
        "part_id": part["part_id"],
        "census_band": part.get("census_band", ""),
        "local_path": part.get("local_path", ""),
        "analysis": part.get("analysis", ""),
        "error": part.get("error", ""),
        "n_input_groups": str(part.get("n_input_groups", 0)),
        "n_refined_groups": str(part.get("n_refined_groups", 0)),
        "n_unfitted_groups": str(total),
        "n_unfitted_in_solids": str(in_solids),
        "n_unfitted_outside_solids": str(total - in_solids),
        "n_solids": str(part.get("n_solids", 0)),
        "face_id_collisions": str(part.get("face_id_collisions", 0)),
        "n_class_search_miss": str(counts["search-miss"]),
        "n_class_bspline_control_cap": str(counts["bspline-control-cap"]),
        "n_class_disjoint_components": str(counts["disjoint-components"]),
        "n_class_near_miss": str(counts["near-miss"]),
        "n_class_far_above_tolerance": str(counts["far-above-tolerance"]),
        "n_class_probe_gate_exceeded": str(counts["probe-gate-exceeded"]),
        "refine_ms": _fmt(float(part.get("refine_ms", 0.0) or 0.0)),
        "rss_mb": _fmt(float(part.get("rss_mb", 0.0) or 0.0)),
    }


def _summary_rows(
    parts: list[dict[str, Any]], group_rows: list[dict[str, str]]
) -> list[dict[str, str]]:
    analysed = [part for part in parts if part.get("analysis") == "ok"]
    classes = {name: 0 for name in CLASSES}
    flags = {"search_miss": 0, "bspline_cap": 0, "disjoint": 0, "near_miss": 0}
    in_solid = 0
    outside = 0
    by_family: dict[str, int] = {}
    for row in group_rows:
        classes[row["cls"]] = classes.get(row["cls"], 0) + 1
        flags["search_miss"] += int(row["flag_search_miss"] or 0)
        flags["bspline_cap"] += int(row["flag_bspline_cap"] or 0)
        flags["disjoint"] += int(row["flag_disjoint"] or 0)
        flags["near_miss"] += int(row["flag_near_miss"] or 0)
        if row["in_solid"] == "1":
            in_solid += 1
        else:
            outside += 1
        if row["best_family"]:
            by_family[row["best_family"]] = by_family.get(row["best_family"], 0) + 1
    groups_total = len(group_rows)
    rows: list[dict[str, str]] = [
        {
            "metric": "cohort_parts",
            "value": str(len(parts)),
            "note": "deterministic even-spaced sample of the dyn-125 "
            "emitter_refused,unfitted-faces cohort",
        },
        {
            "metric": "parts_analysed_ok",
            "value": str(len(analysed)),
            "note": "part rows whose analysis completed inside the timeout",
        },
        {
            "metric": "parts_analysis_timeout",
            "value": str(sum(1 for p in parts if p.get("analysis") == "timeout")),
            "note": "SIGALRM cap; contributes no group rows",
        },
        {
            "metric": "parts_analysis_error",
            "value": str(sum(1 for p in parts if p.get("analysis") == "error")),
            "note": "analysis exception; contributes no group rows",
        },
        {
            "metric": "unfitted_groups",
            "value": str(groups_total),
            "note": "refined groups left without a surface under the "
            "unchanged 1e-3 mm production ladder",
        },
        {
            "metric": "unfitted_groups_in_solids",
            "value": str(in_solid),
            "note": "groups whose emitter-reindexed face the emitter's "
            "own refusal gate inspects (inside a closed solid)",
        },
        {
            "metric": "unfitted_groups_outside_solids",
            "value": str(outside),
            "note": "unfitted groups not reached by the emitter refusal; "
            "they do not by themselves block a part",
        },
        {
            "metric": "parts_with_in_solid_unfitted",
            "value": str(
                sum(
                    1
                    for part in analysed
                    if any(int(g.get("in_solid") or 0) for g in part.get("groups", ()))
                )
            ),
            "note": "parts the emitter refuses for unfitted-faces",
        },
        {
            "metric": "probe_tol_mm",
            "value": f"{PROBE_TOL_MM:g}",
            "note": "instrumented gate for family residual probes only; "
            "1000x the pre-registered 1e-3 mm acceptance, never used to accept",
        },
        {
            "metric": "near_miss_factor",
            "value": f"{NEAR_MISS_FACTOR:g}",
            "note": "best_max <= factor * 1e-3 mm is a near miss",
        },
        {
            "metric": "acceptance_tol_mm",
            "value": f"{TOL_MM:g}",
            "note": "unchanged plan-rule-3 vertex-to-surface tolerance",
        },
        {
            "metric": "flag_search_miss",
            "value": str(flags["search_miss"]),
            "note": "groups a production family reproduces at the unchanged "
            "1e-3 mm gate once every seed reaches the LM (KASA prefilter caps lifted)",
        },
        {
            "metric": "deep_seed_families",
            "value": ";".join(DEEP_SEED_FAMILIES),
            "note": "families whose seed prefilter was lifted for the deep probe",
        },
        {
            "metric": "flag_bspline_cap",
            "value": str(flags["bspline_cap"]),
            "note": "groups where an extended graph net (<= 20 controls) "
            "reaches 1e-3 mm while the 14-control production net does not",
        },
        {
            "metric": "flag_disjoint",
            "value": str(flags["disjoint"]),
            "note": "unfitted groups with >= 2 edge-disconnected components",
        },
        {
            "metric": "flag_near_miss",
            "value": str(flags["near_miss"]),
            "note": "best production family within 3x the acceptance tolerance",
        },
    ]
    for name in CLASSES:
        rows.append(
            {
                "metric": f"class_{name.replace('-', '_')}",
                "value": str(classes.get(name, 0)),
                "note": f"{_ratio(classes.get(name, 0), groups_total)}% of "
                "unfitted groups; primary class, see GROUP_COLUMNS docs",
            }
        )
    for family in FAMILIES:
        rows.append(
            {
                "metric": f"best_family_{family}",
                "value": str(by_family.get(family, 0)),
                "note": "unfitted groups whose smallest measured residual "
                f"comes from the {family} family (probe gate)",
            }
        )
    return rows


def _write_csv(path: Path, columns: Sequence[str], rows: Sequence[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in columns})


def _build(args: argparse.Namespace) -> int:
    parts = _load_parts(args.parts_jsonl)
    group_rows: list[dict[str, str]] = []
    for part in sorted(parts, key=lambda item: item["part_id"]):
        group_rows.extend(_group_rows(part))
    part_rows = [_part_row(part) for part in sorted(parts, key=lambda p: p["part_id"])]
    summary_rows = _summary_rows(
        sorted(parts, key=lambda item: item["part_id"]), group_rows
    )
    _write_csv(args.out_group_csv, GROUP_COLUMNS, group_rows)
    _write_csv(args.out_part_csv, PART_COLUMNS, part_rows)
    _write_csv(args.out_summary_csv, SUMMARY_COLUMNS, summary_rows)
    print(
        f"built {len(group_rows)} group rows, {len(part_rows)} part rows, "
        f"{len(summary_rows)} summary rows",
        file=sys.stderr,
    )
    return 0


# ---------------------------------------------------------------------------
# Deterministic CSV checker
# ---------------------------------------------------------------------------


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise SystemExit(f"{path}: missing header")
        return list(reader)


def _check(args: argparse.Namespace) -> int:
    """Validate the committed family against its own summary arithmetic."""

    errors: list[str] = []
    groups = _read_csv(args.out_group_csv)
    parts = _read_csv(args.out_part_csv)
    summary = {row["metric"]: row["value"] for row in _read_csv(args.out_summary_csv)}
    with args.out_group_csv.open(encoding="utf-8") as handle:
        if handle.readline().strip() != ",".join(GROUP_COLUMNS):
            errors.append(f"{args.out_group_csv}: unexpected header width")
    with args.out_part_csv.open(encoding="utf-8") as handle:
        if handle.readline().strip() != ",".join(PART_COLUMNS):
            errors.append(f"{args.out_part_csv}: unexpected header width")
    part_ids = {row["part_id"] for row in parts}
    if summary.get("cohort_parts") != str(len(parts)):
        errors.append(
            f"cohort_parts {summary.get('cohort_parts')} != {len(parts)} part rows"
        )
    if summary.get("unfitted_groups") != str(len(groups)):
        errors.append(
            f"unfitted_groups {summary.get('unfitted_groups')} != {len(groups)}"
        )
    for row in groups:
        if row["part_id"] not in part_ids:
            errors.append(f"group for unknown part {row['part_id'][:12]}")
        if row["cls"] not in CLASSES:
            errors.append(f"unknown class {row['cls']!r}")
        if row["in_solid"] not in ("0", "1"):
            errors.append("in_solid must be 0/1")
    for name in CLASSES:
        expected = sum(1 for row in groups if row["cls"] == name)
        key = f"class_{name.replace('-', '_')}"
        if summary.get(key) != str(expected):
            errors.append(f"{key} summary {summary.get(key)} != {expected}")
    if summary.get("unfitted_groups_in_solids") != str(
        sum(1 for row in groups if row["in_solid"] == "1")
    ):
        errors.append("unfitted_groups_in_solids does not recompute")
    for family in FAMILIES:
        expected = sum(1 for row in groups if row["best_family"] == family)
        if summary.get(f"best_family_{family}") != str(expected):
            errors.append(f"best_family_{family} does not recompute")
    for name, column in (
        ("flag_search_miss", "flag_search_miss"),
        ("flag_bspline_cap", "flag_bspline_cap"),
        ("flag_disjoint", "flag_disjoint"),
        ("flag_near_miss", "flag_near_miss"),
    ):
        expected = sum(1 for row in groups if row[column] == "1")
        if summary.get(name) != str(expected):
            errors.append(f"{name} does not recompute")
    groups_by_part: dict[str, list[dict[str, str]]] = {}
    for row in groups:
        groups_by_part.setdefault(row["part_id"], []).append(row)
    for row in parts:
        if row["analysis"] not in ("ok", "timeout", "error"):
            errors.append(f"unknown analysis {row['analysis']!r}")
        own = groups_by_part.get(row["part_id"], [])
        if len(own) != int(row["n_unfitted_groups"] or 0):
            errors.append(
                f"{row['part_id'][:12]}: {len(own)} group rows != "
                f"n_unfitted_groups {row['n_unfitted_groups']}"
            )
        in_solids = sum(1 for item in own if item["in_solid"] == "1")
        if in_solids != int(row["n_unfitted_in_solids"] or 0):
            errors.append(
                f"{row['part_id'][:12]}: {in_solids} in-solid rows != "
                f"n_unfitted_in_solids {row['n_unfitted_in_solids']}"
            )
    if errors:
        for error in errors:
            print(f"check: FAIL - {error}", file=sys.stderr)
        return 1
    print(
        f"check: OK - {len(parts)} parts, {len(groups)} unfitted groups",
        file=sys.stderr,
    )
    return 0


# ---------------------------------------------------------------------------
# Self-test (no corpus)
# ---------------------------------------------------------------------------


def _synthetic_cylindrical_band(
    *,
    radius: float = 6.0,
    span_deg: float = 120.0,
    along: int = 5,
    around: int = 9,
) -> tuple[list[tuple[float, float, float]], list[tuple[int, ...]]]:
    """One open cylindrical strip as ``(vertices, flat triangles)``."""

    vertices: list[tuple[float, float, float]] = []
    for i in range(along):
        for j in range(around):
            angle = math.radians(span_deg) * (j / (around - 1))
            vertices.append(
                (
                    radius * math.cos(angle),
                    radius * math.sin(angle),
                    float(i),
                )
            )
    triangles: list[tuple[int, ...]] = []
    for i in range(along - 1):
        for j in range(around - 1):
            a = i * around + j
            b = a + 1
            c = a + around
            d = c + 1
            triangles.append((a, b, d))
            triangles.append((a, d, c))
    return vertices, triangles


def _selftest(_args: argparse.Namespace) -> int:
    """Synthetic checks of the sample, class and summary arithmetic."""

    failures: list[str] = []
    rows = [{"sha256": f"{index:064x}", "census_band": "unfit_other"} for index in range(7)]
    for size in (1, 3, 7, 10):
        sampled = _even_sample(rows, size)
        expected = min(size, len(rows))
        if len(sampled) != expected:
            failures.append(f"even_sample({size}) returned {len(sampled)}")
        if len({record["sha256"] for record in sampled}) != len(sampled):
            failures.append(f"even_sample({size}) repeated a part")
    if _even_sample(rows, 3) != _even_sample(list(reversed(rows)), 3):
        failures.append("even_sample is not order independent")

    try:
        _refuse_heldout_v2(("/tmp/heldout-v2/manifest.csv",))
    except SystemExit:
        pass
    else:
        failures.append("heldout v2 guard did not refuse")

    vertices, triangles = _synthetic_cylindrical_band()
    points = [tuple(float(component) for component in vertex) for vertex in vertices]
    from catpart.brep import surface_fit as sf

    fitted = sf.fit_cylinder_group(points, _synthetic_group(vertices, triangles))
    if fitted is None or fitted.entity != "CYLINDRICAL_SURFACE":
        failures.append("synthetic cylindrical band did not fit a cylinder")

    # Class arithmetic: a 0.5 mm residual (500x tol) is a far miss; a
    # 0.002 mm residual is a near miss; an extended net that reaches the
    # tolerance while the production net does not is the control-cap class.
    far = _classify(
        {f"p_{family}_max_mm": None for family in FAMILIES} | {"p_plane_max_mm": 0.5},
        n_components=1,
        n_split_components=1,
    )
    if far["cls"] != "far-above-tolerance":
        failures.append(f"far classification: {far['cls']}")
    near = _classify(
        {f"p_{family}_max_mm": None for family in FAMILIES} | {"p_plane_max_mm": 0.002},
        n_components=1,
        n_split_components=1,
    )
    if near["cls"] != "near-miss" or not near["flag_near_miss"]:
        failures.append(f"near classification: {near['cls']}")
    cap = _classify(
        {f"p_{family}_max_mm": None for family in FAMILIES}
        | {
            "p_bspline_max_mm": 0.02,
            "ext_bspline_max_mm": 0.0005,
            "ext_bspline_controls": 18,
        },
        n_components=1,
        n_split_components=1,
    )
    if cap["cls"] != "bspline-control-cap" or not cap["flag_bspline_cap"]:
        failures.append(f"control-cap classification: {cap['cls']}")
    disjoint = _classify(
        {f"p_{family}_max_mm": None for family in FAMILIES}
        | {"p_plane_max_mm": 0.002},
        n_components=2,
        n_split_components=1,
    )
    if disjoint["cls"] != "disjoint-components" or not (
        disjoint["flag_disjoint"] and disjoint["flag_near_miss"]
    ):
        failures.append(f"disjoint flag: {disjoint['cls']}")
    search_miss = _classify(
        {f"p_{family}_max_mm": None for family in FAMILIES}
        | {"p_cone_max_mm": 0.018, "d_cone_max_mm": 0.0008},
        n_components=1,
        n_split_components=1,
    )
    if search_miss["cls"] != "search-miss" or not search_miss["flag_search_miss"]:
        failures.append(f"search-miss classification: {search_miss['cls']}")
    if search_miss["deep_family"] != "cone":
        failures.append(f"search-miss deep family: {search_miss['deep_family']}")
    exceeded = _classify(
        {f"p_{family}_max_mm": None for family in FAMILIES},
        n_components=1,
        n_split_components=1,
    )
    if exceeded["cls"] != "probe-gate-exceeded":
        failures.append(f"probe-gate classification: {exceeded['cls']}")

    if failures:
        for failure in failures:
            print(f"selftest: FAIL - {failure}", file=sys.stderr)
        return 1
    print("selftest: OK", file=sys.stderr)
    return 0


def _synthetic_group(vertices, triangles):
    from catpart.brep.surface_fit import FaceGroup

    return FaceGroup(
        face_id=0,
        component_id=0,
        triangles=tuple(tuple(int(index) for index in triangle) for triangle in triangles),
        provenance="record",
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="diag_unfitted_faces_dyn127",
        description="dyn-127 per-group census of the dyn-125 unfitted-faces cohort",
    )
    parser.add_argument("--parts-csv", type=Path, default=DEFAULT_PARTS_CSV)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument("--out-jsonl", type=Path, default=DEFAULT_OUT_JSONL)
    parser.add_argument("--sample", type=int, default=DEFAULT_SAMPLE)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--part-timeout-s", type=float, default=240.0)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--parts-jsonl", type=Path, default=DEFAULT_OUT_JSONL)
    parser.add_argument("--out-group-csv", type=Path, default=DEFAULT_GROUP_CSV)
    parser.add_argument("--out-part-csv", type=Path, default=DEFAULT_PART_CSV)
    parser.add_argument("--out-summary-csv", type=Path, default=DEFAULT_SUMMARY_CSV)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.selftest:
        return _selftest(args)
    if args.check:
        return _check(args)
    if args.build:
        return _build(args)
    return _run(args)


if __name__ == "__main__":
    raise SystemExit(main())
