#!/usr/bin/env python3
"""Cap rule-3 and crack-weld diagnosis for the dyn-28 closure families (dyn-39).

Two measured questions, both answered on the decoded triangle soup only
(no surface fitting, no OCCT in this script):

* **Planar caps that fail rule 3.**  The 78 ``planar-cap-hole`` parts whose
  capped re-run failed the cp-00 metric (73 TR-1700, 5 ``dev``) are
  re-decoded and every cap is measured: cap area and share of the capped
  component, cap-induced volume, effective cap thickness, planarity
  residual of the boundary loop, cap vertices that cut through existing
  geometry, and how many components are still open after capping.  The
  measured OCCT solid volume / mesh volume / relative volume error are
  joined from the corpus-runner JSONL (the fresh ``before`` arm by
  default), never recomputed here.  Six cap parts that are exact are
  carried as the reference rows, so a class can be compared with a
  passing cap.

* **Weldable cracks that ``weld_open_boundaries`` cannot close.**  The 56
  ``weldable-crack`` parts with ``closable=0`` are re-decoded and the weld
  is measured: merged/reverted vertices, boundary reduction, the residual
  nearest-neighbour gap distribution (the additional weld distance a
  seam would need), forced-merge non-manifold edges and pinched
  vertices (why a bit-exact merge set can still be refused), T-junction
  probe distances, coordinate magnitude and the float32 ULP at that
  magnitude, and a resolution-derived safety cap.

Raw per-part payloads are runtime JSONL under
``~/.local/state/catpart-parser/coding-plan/runs/dyn-39/``; the committed
CSVs are rebuilt from them deterministically:

    # selection manifests (caps / cracks / regression)
    python scripts/triage/diag_cap_rule3.py --select
    # diagnosis (chunked through the corpus runner; see the evidence note)
    python scripts/triage/diag_cap_rule3.py --kind caps  --offset 0 --limit 40 --resume
    python scripts/triage/diag_cap_rule3.py --kind cracks --offset 0 --limit 40 --resume
    # committed CSVs
    python scripts/triage/diag_cap_rule3.py --build-csvs
    python scripts/triage/diag_cap_rule3.py --build-before-after
    python scripts/triage/diag_cap_rule3.py --selftest

Held-out v1/v2 are never opened: the only populations are the committed
dyn-28 CSVs (``dev`` + the local TR-1700 snapshot).
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import math
import mmap
import sys
from collections import Counter, defaultdict
from pathlib import Path
from types import ModuleType
from typing import Any, Iterable, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
_TR_SNAPSHOT = (
    Path.home()
    / ".local/state/catpart-parser/w9-sub/"
    "submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20/"
    "Submarine-Tr-1700-S42-Catia"
)
_RUNTIME = Path.home() / ".local/state/catpart-parser/coding-plan/runs/dyn-39"
_DYN28 = Path.home() / ".local/state/catpart-parser/coding-plan/runs/dyn-28"

_CAP_BA = _REPO_ROOT / "docs/evidence/data/no-closed-shell-before-after.csv"
_DIAG = _REPO_ROOT / "docs/evidence/data/no-closed-shell-diag.csv"
_WAVE4 = _REPO_ROOT / "docs/evidence/data/exact-step-wave4-dev-parts.csv"

_CAP_CSV = _REPO_ROOT / "docs/evidence/data/cap-rule3-diag.csv"
_CAP_CLASSES = _REPO_ROOT / "docs/evidence/data/cap-rule3-classes.csv"
_CRACK_CSV = _REPO_ROOT / "docs/evidence/data/crack-weld-diag.csv"
_BEFORE_AFTER = _REPO_ROOT / "docs/evidence/data/cap-crack-before-after.csv"

_DEFAULT_JSONL = {
    "caps": _RUNTIME / "diag-caps.jsonl",
    "cracks": _RUNTIME / "diag-cracks.jsonl",
}
_OCCT_JSONL = _RUNTIME / "before-caps.jsonl"
_FALLBACK_OCCT_JSONL = _DYN28 / "after.jsonl"

#: Default weld tolerance of ``close_shells`` / ``weld_open_boundaries``.
WELD_DEFAULT_MM = 1e-4
#: Hard safety cap for any weld-distance experiment: 10 um absolute, and
#: never more than 5% of the local boundary edge length.  A weld moves a
#: vertex by up to this distance, so it must stay far below the mesh
#: resolution; the measured median boundary edge of the crack population
#: is >= 0.2 mm, so the absolute cap is the binding one.
WELD_SAFETY_CAP_MM = 1e-2
WELD_SAFETY_EDGE_FRACTION = 0.05
#: Planarity residual allowed for a cap loop, relative to the component
#: diagonal.  Four float32 ULPs: a genuinely planar loop stored at
#: float32 precision cannot be more planar than this, while the old
#: ``1e-5 * diagonal`` admitted loops deviating by 45% of their size.
PLANARITY_REL_TOL = 4.0 * 2.0**-23
#: A cap must enclose a volume that is not a sheet: ``|V| / A**1.5``
#: (dimensionless) at least this.  The measured exact caps are >= 6.2;
#: a zero-thickness capped sheet is ~1e-8.
MIN_CAP_VOLUME_RATIO = 1e-6

CAP_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "outcome",
    "n_vertices",
    "n_triangles",
    "n_groups",
    "n_components",
    "open_components_before",
    "open_components_after",
    "n_caps",
    "candidate_loops",
    "candidate_cap_area_mm2",
    "candidate_component_area_mm2",
    "cap_loop_vertices",
    "cap_triangles",
    "cap_area_mm2",
    "capped_component_area_mm2",
    "cap_area_share",
    "capped_volume_before_mm3",
    "capped_volume_after_mm3",
    "cap_induced_volume_mm3",
    "cap_thickness_mm",
    "cap_volume_ratio",
    "max_planarity_residual_mm",
    "max_planarity_residual_rel",
    "cap_through_vertices",
    "mesh_volume_mm3",
    "occt_volume_mm3",
    "rel_volume_err",
    "max_vertex_dist_mm",
    "n_faces",
    "by_surface",
    "gate_all_closed",
    "gate_planar",
    "gate_volume",
    "gate_through",
    "gate_admitted",
    "root_cause_class",
)

CAP_CLASS_COLUMNS = (
    "root_cause_class",
    "count",
    "dev_count",
    "tr1700_count",
    "fraction_of_population",
    "outcome_exact_ok",
    "outcome_validation_failed",
    "outcome_emitter_refused",
    "gate_admitted",
    "gate_admitted_fraction",
)

CRACK_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "n_vertices",
    "n_triangles",
    "n_groups",
    "n_components",
    "boundary_edges",
    "boundary_length_mm",
    "boundary_loops",
    "planar_loops",
    "nonplanar_loops",
    "duplicate_boundary_vertices_exact",
    "duplicate_boundary_vertices_tol",
    "t_junctions_tol1e4",
    "max_abs_coordinate_mm",
    "float32_ulp_mm",
    "weld_merged_exact",
    "weld_merged_tol",
    "weld_boundary_before",
    "weld_boundary_after",
    "weld_rescued_components",
    "weld_reverted_components",
    "residual_boundary_edges",
    "residual_gap_min_mm",
    "residual_gap_median_mm",
    "residual_gap_max_mm",
    "t_junction_probe_min_mm",
    "t_junction_within_1e4",
    "t_junction_within_1e3",
    "t_junction_within_1e2",
    "forced_nonmanifold_edges",
    "forced_pinch_vertices",
    "safety_cap_mm",
    "minimal_weld_needed_mm",
    "weld_retry_tol_mm",
    "weld_retry_closed",
    "root_cause_class",
)

BEFORE_AFTER_COLUMNS = (
    "cohort",
    "arm",
    "source",
    "part_id",
    "rel_path",
    "before_status",
    "before_refusal",
    "after_status",
    "after_refusal",
    "rel_volume_err_before",
    "rel_volume_err_after",
    "max_vertex_dist_mm_before",
    "max_vertex_dist_mm_after",
    "changed",
    "gained",
    "regressed",
)

CAP_CLASSES = (
    "exact",
    "unfitted-faces",
    "no-cap-applied",
    "cap-opens-remain",
    "cap-nonplanar",
    "cap-thin-sheet",
    "cap-through-geometry",
    "near-miss-volume",
    "wrong-volume",
    "distance-mismatch",
)

CRACK_CLASSES = (
    "closed-by-default",
    "no-boundary-pair",
    "gap-within-safety-cap",
    "gap-beyond-safety-cap",
    "exact-duplicates-remain",
    "weld-noop-manifold",
    "weld-noop-pinch",
)

STATUSES = frozenset({"exact_ok", "emitter_refused", "validation_failed", "error"})


# ---------------------------------------------------------------------------
# Small geometry helpers
# ---------------------------------------------------------------------------


def _edge(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a <= b else (b, a)


def _point_in_polygon(
    point: tuple[float, float], polygon: Sequence[tuple[float, float]]
) -> bool:
    """Ray-casting point-in-polygon (works for convex and concave caps)."""
    inside = False
    count = len(polygon)
    x, y = point
    for index in range(count):
        x1, y1 = polygon[index]
        x2, y2 = polygon[(index + 1) % count]
        if (y1 > y) != (y2 > y):
            cross = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if cross > x:
                inside = not inside
    return inside


def _median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    return ordered[len(ordered) // 2]


def _nearest_gaps(
    vertices: Sequence[tuple[float, float, float]],
    boundary_edges: Sequence[tuple[int, int]],
) -> list[float]:
    """Nearest other boundary vertex per boundary vertex (not edge-adjacent).

    A uniform grid keyed on the median boundary edge length keeps this
    linear-ish: rings are expanded until the best distance is provably
    smaller than the next ring.
    """
    if not boundary_edges:
        return []
    adjacency: dict[int, set[int]] = defaultdict(set)
    for a, b in boundary_edges:
        adjacency[a].add(b)
        adjacency[b].add(a)
    boundary_vertices = sorted({v for edge in boundary_edges for v in edge})
    lengths = [math.dist(vertices[a], vertices[b]) for a, b in boundary_edges]
    cell = max(_median(lengths), 1e-9)
    grid: dict[tuple[int, int, int], list[int]] = defaultdict(list)

    def key(point: tuple[float, float, float]) -> tuple[int, int, int]:
        return (
            math.floor(point[0] / cell),
            math.floor(point[1] / cell),
            math.floor(point[2] / cell),
        )

    for index in boundary_vertices:
        grid[key(vertices[index])].append(index)
    gaps: list[float] = []
    max_ring = 64
    for vertex in boundary_vertices:
        point = vertices[vertex]
        centre = key(point)
        best: float | None = None
        for ring in range(max_ring + 1):
            if best is not None and ring > 0 and (ring - 1) * cell > best:
                break
            for dx in range(-ring, ring + 1):
                for dy in range(-ring, ring + 1):
                    for dz in range(-ring, ring + 1):
                        if max(abs(dx), abs(dy), abs(dz)) != ring:
                            continue
                        for other in grid.get(
                            (centre[0] + dx, centre[1] + dy, centre[2] + dz), ()
                        ):
                            if other == vertex or other in adjacency[vertex]:
                                continue
                            distance = math.dist(point, vertices[other])
                            if best is None or distance < best:
                                best = distance
            if ring == 0 and best is not None:
                break
        if best is not None:
            gaps.append(best)
    return gaps


def _t_junction_probe(
    vertices: Sequence[tuple[float, float, float]],
    boundary_edges: Sequence[tuple[int, int]],
    *,
    max_probe_mm: float = 1.0,
) -> list[float]:
    """Distance from each boundary vertex to the closest non-incident boundary edge.

    Mirrors the T-junction predicate of ``_resolve_t_junctions`` (a vertex
    strictly inside another boundary edge) but reports the distance, so a
    tolerance can be chosen from the distribution instead of guessed.
    """
    if not boundary_edges:
        return []
    lengths = [math.dist(vertices[a], vertices[b]) for a, b in boundary_edges]
    cell = max(_median(lengths), 1e-9)
    grid: dict[tuple[int, int, int], list[tuple[int, int]]] = defaultdict(list)

    def key(point: Sequence[float]) -> tuple[int, int, int]:
        return (
            math.floor(point[0] / cell),
            math.floor(point[1] / cell),
            math.floor(point[2] / cell),
        )

    for a, b in boundary_edges:
        start, end = vertices[a], vertices[b]
        length = math.dist(start, end)
        steps = max(1, int(math.ceil(length / cell)))
        for step in range(steps + 1):
            fraction = step / steps
            sample = (
                start[0] + (end[0] - start[0]) * fraction,
                start[1] + (end[1] - start[1]) * fraction,
                start[2] + (end[2] - start[2]) * fraction,
            )
            grid[key(sample)].append((a, b))
    boundary_vertices = sorted({v for edge in boundary_edges for v in edge})
    distances: list[float] = []
    max_ring = max(1, min(64, int(math.ceil(max_probe_mm / cell))))
    for vertex in boundary_vertices:
        point = vertices[vertex]
        centre = key(point)
        best: float | None = None
        seen: set[tuple[int, int]] = set()
        for ring in range(max_ring + 1):
            if best is not None and ring > 0 and (ring - 1) * cell > best:
                break
            for dx in range(-ring, ring + 1):
                for dy in range(-ring, ring + 1):
                    for dz in range(-ring, ring + 1):
                        if max(abs(dx), abs(dy), abs(dz)) != ring:
                            continue
                        for a, b in grid.get(
                            (centre[0] + dx, centre[1] + dy, centre[2] + dz), ()
                        ):
                            if (a, b) in seen or vertex in (a, b):
                                continue
                            seen.add((a, b))
                            distance, parameter = _point_segment(
                                point, vertices[a], vertices[b]
                            )
                            length = math.dist(vertices[a], vertices[b])
                            if length <= 1e-12:
                                continue
                            margin = WELD_DEFAULT_MM / length
                            if not (margin < parameter < 1.0 - margin):
                                continue
                            if best is None or distance < best:
                                best = distance
        if best is not None:
            distances.append(best)
    return distances


def _point_segment(
    point: tuple[float, float, float],
    start: tuple[float, float, float],
    end: tuple[float, float, float],
) -> tuple[float, float]:
    direction = (end[0] - start[0], end[1] - start[1], end[2] - start[2])
    length_sq = sum(component * component for component in direction)
    if length_sq <= 1e-24:
        return math.dist(point, start), 0.0
    offset = (point[0] - start[0], point[1] - start[1], point[2] - start[2])
    parameter = (
        sum(offset[i] * direction[i] for i in range(3)) / length_sq
    )
    parameter = min(1.0, max(0.0, parameter))
    closest = tuple(start[i] + direction[i] * parameter for i in range(3))
    return math.dist(point, closest), parameter


# ---------------------------------------------------------------------------
# Script bridge (scripts/triage is not a package)
# ---------------------------------------------------------------------------


def _load_script(name: str) -> ModuleType:
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# Per-part analysis: caps
# ---------------------------------------------------------------------------


def analyse_cap(
    vertices: Sequence[tuple[float, float, float]],
    groups: Sequence[Any],
    *,
    tol_mm: float = WELD_DEFAULT_MM,
) -> dict[str, Any]:
    """Measure every cap candidate and every applied cap, plus the safe gates.

    Candidate metrics (planarity residual, cap area, through-vertices) are
    computed from the input mesh for every open component with exactly one
    boundary loop, so they exist even when the cap step refuses.  Applied-cap
    metrics (cap volume, thickness) come from the real ``close_shells`` call.
    """
    from catpart.brep.shell_closure import (
        _area,
        _component_reports,
        _directed_boundary,
        _flat_triangles,
        _loops_from_directed,
        _plane_fit,
        _polygon_area2,
        _project_polygon,
        close_shells,
    )
    from catpart.geometry.mesh import signed_volume as _signed_volume

    points = tuple((float(x), float(y), float(z)) for x, y, z in vertices)
    groups = tuple(groups)
    original_count = len(groups)
    flat = _flat_triangles(groups)
    reports = _component_reports(points, flat)
    payload: dict[str, Any] = {
        "kind": "cap",
        "n_vertices": len(points),
        "n_triangles": len(flat),
        "n_groups": original_count,
        "n_components": len(reports),
        "open_components_before": sum(1 for report in reports if not report.closed),
        "open_components_after": 0,
        "n_caps": 0,
        "cap_loop_vertices": 0,
        "cap_triangles": 0,
        "cap_area_mm2": 0.0,
        "capped_component_area_mm2": 0.0,
        "cap_area_share": 0.0,
        "capped_volume_before_mm3": 0.0,
        "capped_volume_after_mm3": 0.0,
        "cap_induced_volume_mm3": 0.0,
        "cap_thickness_mm": 0.0,
        "cap_volume_ratio": 0.0,
        "max_planarity_residual_mm": 0.0,
        "max_planarity_residual_rel": 0.0,
        "cap_through_vertices": 0,
        "gate_all_closed": 0,
        "gate_planar": 0,
        "gate_volume": 0,
        "gate_through": 0,
        "gate_admitted": 0,
    }

    # Candidate metrics on the input mesh (independent of cap acceptance).
    candidate_area = 0.0
    candidate_body_area = 0.0
    candidate_residual = 0.0
    candidate_residual_rel = 0.0
    candidate_through = 0
    candidate_count = 0
    for report in reports:
        if report.closed:
            continue
        local = [flat[position] for position in report.positions]
        directed = _directed_boundary(local)
        loops = _loops_from_directed(directed) if directed is not None else None
        if not loops or len(loops) != 1:
            continue
        candidate_count += 1
        loop = loops[0]
        loop_points = [points[index] for index in loop]
        fit = _plane_fit(loop_points)
        if fit is None:
            continue
        normal, offset, deviation = fit
        indices = {corner for _group, triangle in local for corner in triangle}
        xs = [points[index][0] for index in indices]
        ys = [points[index][1] for index in indices]
        zs = [points[index][2] for index in indices]
        diagonal = math.dist((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))
        candidate_residual = max(candidate_residual, deviation)
        if diagonal > 0.0:
            candidate_residual_rel = max(candidate_residual_rel, deviation / diagonal)
        polygon = list(reversed(loop))
        projected = _project_polygon([points[index] for index in polygon], normal)
        if abs(_polygon_area2(projected)) <= 1e-12:
            continue
        candidate_area += abs(_polygon_area2(projected))
        candidate_body_area += _area(points, [triangle for _group, triangle in local])
        basis_u, basis_v = _basis(normal)
        loop_set = set(loop)
        planar_tol = max(tol_mm, PLANARITY_REL_TOL * diagonal)
        for index in indices - loop_set:
            point = points[index]
            if (
                abs(normal[0] * point[0] + normal[1] * point[1] + normal[2] * point[2] - offset)
                > planar_tol
            ):
                continue
            projected_point = (
                point[0] * basis_u[0] + point[1] * basis_u[1] + point[2] * basis_u[2],
                point[0] * basis_v[0] + point[1] * basis_v[1] + point[2] * basis_v[2],
            )
            if _point_in_polygon(projected_point, projected):
                candidate_through += 1

    result = close_shells(points, groups, tol_mm=tol_mm, allow_planar_caps=True)
    final_flat = _flat_triangles(result.face_groups)
    final_reports = _component_reports(points, final_flat)
    payload["open_components_after"] = sum(
        1 for report in final_reports if not report.closed
    )
    payload["n_caps"] = len(result.planar_caps)

    cap_area = 0.0
    before_area = 0.0
    volume_after = 0.0
    volume_before = 0.0
    if result.planar_caps:
        for component in _components_of(final_flat):
            cap_positions = [
                position for position in component if final_flat[position][0] >= original_count
            ]
            if not cap_positions:
                continue
            cap_set = set(cap_positions)
            cap_triangles = [final_flat[position][1] for position in cap_positions]
            body = [
                final_flat[position] for position in component if position not in cap_set
            ]
            cap_area += _area(points, cap_triangles)
            before_area += _area(points, [triangle for _group, triangle in body])
            volume_after += _signed_volume(
                points, [final_flat[position][1] for position in component]
            )
            volume_before += _signed_volume(
                points, [triangle for _group, triangle in body]
            )

    payload.update(
        {
            "candidate_loops": candidate_count,
            "candidate_cap_area_mm2": candidate_area,
            "candidate_component_area_mm2": candidate_body_area,
            "cap_loop_vertices": sum(cap.loop_vertex_count for cap in result.planar_caps),
            "cap_triangles": sum(cap.triangle_count for cap in result.planar_caps),
            "cap_area_mm2": cap_area,
            "capped_component_area_mm2": before_area,
            "cap_area_share": cap_area / (cap_area + before_area)
            if cap_area + before_area > 0.0
            else 0.0,
            "capped_volume_before_mm3": volume_before,
            "capped_volume_after_mm3": volume_after,
            "cap_induced_volume_mm3": volume_after - volume_before,
            "cap_thickness_mm": volume_after / cap_area if cap_area > 0.0 else 0.0,
            "cap_volume_ratio": volume_after / cap_area**1.5
            if cap_area > 0.0
            else 0.0,
            "max_planarity_residual_mm": candidate_residual,
            "max_planarity_residual_rel": candidate_residual_rel,
            "cap_through_vertices": candidate_through,
        }
    )
    payload["gate_all_closed"] = int(
        bool(final_reports)
        and all(report.closed and report.oriented for report in final_reports)
    )
    payload["gate_planar"] = int(
        candidate_count > 0
        and candidate_residual_rel <= PLANARITY_REL_TOL
    )
    payload["gate_volume"] = int(
        bool(result.planar_caps)
        and payload["cap_volume_ratio"] >= MIN_CAP_VOLUME_RATIO
    )
    payload["gate_through"] = int(candidate_count > 0 and candidate_through == 0)
    payload["gate_admitted"] = int(
        bool(result.planar_caps)
        and payload["gate_all_closed"]
        and payload["gate_planar"]
        and payload["gate_volume"]
        and payload["gate_through"]
    )
    return payload


def _basis(
    normal: tuple[float, float, float],
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """The orthonormal (u, v) basis of the cap projection (see _project_polygon)."""
    helper = (0.0, 0.0, 1.0)
    if abs(normal[2]) > 0.9:
        helper = (1.0, 0.0, 0.0)
    u = (
        helper[1] * normal[2] - helper[2] * normal[1],
        helper[2] * normal[0] - helper[0] * normal[2],
        helper[0] * normal[1] - helper[1] * normal[0],
    )
    length = math.sqrt(u[0] ** 2 + u[1] ** 2 + u[2] ** 2)
    u = (u[0] / length, u[1] / length, u[2] / length)
    v = (
        normal[1] * u[2] - normal[2] * u[1],
        normal[2] * u[0] - normal[0] * u[2],
        normal[0] * u[1] - normal[1] * u[0],
    )
    return u, v


def _components_of(flat: Sequence[tuple[int, tuple[int, int, int]]]) -> list[list[int]]:
    """Edge-connected triangle components (positions), local copy."""
    if not flat:
        return []
    parent = list(range(len(flat)))

    def find(item: int) -> int:
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    owner: dict[tuple[int, int], int] = {}
    for position, (_group, (a, b, c)) in enumerate(flat):
        for edge in (_edge(a, b), _edge(b, c), _edge(c, a)):
            first = owner.get(edge)
            if first is None:
                owner[edge] = position
            elif find(first) != find(position):
                parent[find(position)] = find(first)
    members: dict[int, list[int]] = defaultdict(list)
    for position in range(len(flat)):
        members[find(position)].append(position)
    return sorted(members.values(), key=lambda items: items[0])


# ---------------------------------------------------------------------------
# Per-part analysis: cracks
# ---------------------------------------------------------------------------


def analyse_crack(
    vertices: Sequence[tuple[float, float, float]],
    triangles: Sequence[tuple[int, int, int]],
    groups: Sequence[Any],
    *,
    tol_mm: float = WELD_DEFAULT_MM,
) -> dict[str, Any]:
    """Measure why the default weld leaves a weldable-crack part open."""
    from catpart.brep.boundary_weld import (
        _assign_components,
        _component_reports,
        _eligible_boundary_vertices,
        _exact_clusters,
        _flatten,
        _map_corners,
        _remap_from_clusters,
        _vertex_fan_count,
        _vertex_incidence,
        weld_open_boundaries,
    )
    from catpart.brep.shell_closure import _edge_uses

    diag = _load_script("diag_no_closed_shell")
    points = tuple((float(x), float(y), float(z)) for x, y, z in vertices)
    triangles = [tuple(int(i) for i in triangle) for triangle in triangles]
    metrics = diag._boundary_metrics(list(points), triangles)

    weld = weld_open_boundaries(points, groups, tol_mm=tol_mm)
    flat = [triangle for group in weld.face_groups for triangle in group.triangles]
    uses = _edge_uses([(0, triangle) for triangle in flat])
    residual_edges = [edge for edge, signs in uses.items() if len(signs) == 1]
    residual_gaps = _nearest_gaps(points, residual_edges)
    boundary_length = sum(
        math.dist(points[a], points[b]) for a, b in residual_edges
    )
    median_edge = _median(
        [math.dist(points[a], points[b]) for a, b in residual_edges]
    ) if residual_edges else 0.0
    safety_cap = min(
        WELD_SAFETY_CAP_MM,
        WELD_SAFETY_EDGE_FRACTION * median_edge if median_edge > 0.0 else WELD_SAFETY_CAP_MM,
    )

    # Why a bit-exact merge set can still be refused: force it and count
    # the topological damage the validator is protecting against.
    records = _assign_components(_flatten(groups))
    reports = _component_reports(records)
    candidates, _closed = _eligible_boundary_vertices(records, reports)
    clusters = _exact_clusters(points, candidates)
    forced_nonmanifold = 0
    forced_pinch = 0
    if clusters:
        remap = _remap_from_clusters(clusters)
        mapped = []
        for record in records:
            corners = _map_corners(record.corners, remap)
            if len(set(corners)) == 3:
                mapped.append(corners)
        forced_uses: dict[tuple[int, int], int] = defaultdict(int)
        for a, b, c in mapped:
            for start, end in ((a, b), (b, c), (c, a)):
                forced_uses[_edge(start, end)] += 1
        forced_nonmanifold = sum(1 for value in forced_uses.values() if value > 2)
        incidence = _vertex_incidence(mapped)
        for representative in {min(cluster) for cluster in clusters}:
            if _vertex_fan_count(
                representative, mapped, incidence.get(representative, ())
            ) > 1:
                forced_pinch += 1

    probe = _t_junction_probe(points, residual_edges)
    max_abs = max((max(abs(component) for component in point) for point in points), default=0.0)
    payload: dict[str, Any] = {
        "kind": "crack",
        "n_vertices": len(points),
        "n_triangles": len(triangles),
        "n_groups": len(groups),
        "n_components": metrics.get("n_components", 0),
        "boundary_edges": metrics["boundary_edges"],
        "boundary_length_mm": metrics["boundary_length_mm"],
        "boundary_loops": metrics["boundary_loops"],
        "planar_loops": metrics["planar_loops"],
        "nonplanar_loops": metrics["nonplanar_loops"],
        "duplicate_boundary_vertices_exact": metrics[
            "duplicate_boundary_vertices_exact"
        ],
        "duplicate_boundary_vertices_tol": metrics["duplicate_boundary_vertices_tol"],
        "t_junctions_tol1e4": metrics["t_junctions"],
        "max_abs_coordinate_mm": max_abs,
        "float32_ulp_mm": max_abs * 2.0**-23,
        "weld_merged_exact": weld.merged_exact_vertices,
        "weld_merged_tol": weld.merged_tol_vertices,
        "weld_boundary_before": weld.boundary_edges_before,
        "weld_boundary_after": weld.boundary_edges_after,
        "weld_rescued_components": weld.rescued_components,
        "weld_reverted_components": weld.reverted_components,
        "residual_boundary_edges": len(residual_edges),
        "residual_boundary_length_mm": boundary_length,
        "residual_gap_min_mm": min(residual_gaps) if residual_gaps else None,
        "residual_gap_median_mm": _median(residual_gaps) if residual_gaps else None,
        "residual_gap_max_mm": max(residual_gaps) if residual_gaps else None,
        "t_junction_probe_min_mm": min(probe) if probe else None,
        "t_junction_within_1e4": sum(1 for value in probe if value <= 1e-4),
        "t_junction_within_1e3": sum(1 for value in probe if value <= 1e-3),
        "t_junction_within_1e2": sum(1 for value in probe if value <= 1e-2),
        "forced_nonmanifold_edges": forced_nonmanifold,
        "forced_pinch_vertices": forced_pinch,
        "safety_cap_mm": safety_cap,
        "minimal_weld_needed_mm": min(residual_gaps) if residual_gaps else 0.0,
    }
    payload["root_cause_class"] = _crack_class(payload, weld.boundary_edges_after)
    payload["weld_retry_tol_mm"] = None
    payload["weld_retry_closed"] = None
    gap = payload["residual_gap_min_mm"]
    if (
        gap is not None
        and WELD_DEFAULT_MM < gap <= safety_cap
        and payload["root_cause_class"] == "gap-within-safety-cap"
    ):
        retry_tol = min(safety_cap, gap * 1.5)
        retry = weld_open_boundaries(points, groups, tol_mm=retry_tol)
        retry_flat = [
            triangle for group in retry.face_groups for triangle in group.triangles
        ]
        retry_uses = _edge_uses([(0, triangle) for triangle in retry_flat])
        payload["weld_retry_tol_mm"] = retry_tol
        payload["weld_retry_closed"] = int(
            not any(len(signs) == 1 for signs in retry_uses.values())
        )
    return payload


def _crack_class(payload: dict[str, Any], boundary_after: int) -> str:
    if boundary_after == 0:
        return "closed-by-default"
    gap = payload.get("residual_gap_min_mm")
    if gap is None:
        return "no-boundary-pair"
    if gap > payload["safety_cap_mm"]:
        return "gap-beyond-safety-cap"
    if gap > WELD_DEFAULT_MM:
        return "gap-within-safety-cap"
    # gap <= default tolerance: the merge candidates exist but the
    # validator refused them.  Explain which invariant refused.
    if payload["forced_nonmanifold_edges"] > 0:
        return "weld-noop-manifold"
    if payload["forced_pinch_vertices"] > 0:
        return "weld-noop-pinch"
    return "exact-duplicates-remain"


# ---------------------------------------------------------------------------
# Populations
# ---------------------------------------------------------------------------


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def resolve_path(rel_path: str) -> Path:
    """Committed relative path -> local file (held-out v2 is never touched)."""
    if rel_path.startswith("tr1700/"):
        return _TR_SNAPSHOT / rel_path.split("/", 1)[1]
    return _CORPUS_ROOT / rel_path


def cap_population() -> list[dict[str, str]]:
    """The whole measured cap cohort: 6 exact + 78 rule-3 + 15 unfitted."""
    return [
        row
        for row in _read_csv(_CAP_BA)
        if row["cohort"] == "planar-cap-hole"
    ]


def cap_rule3_population() -> list[dict[str, str]]:
    return [
        row
        for row in cap_population()
        if row["after_status"] == "validation_failed"
    ]


def crack_population() -> list[dict[str, str]]:
    return [
        row
        for row in _read_csv(_DIAG)
        if row["root_cause_class"] == "weldable-crack" and row["closable"] == "0"
    ]


def regression_population() -> list[dict[str, str]]:
    return [
        row
        for row in _read_csv(_CAP_BA)
        if row["previously_exact"] == "1"
    ]


def _population(kind: str) -> list[dict[str, str]]:
    if kind == "caps":
        return cap_population()
    if kind == "cracks":
        return crack_population()
    raise ValueError(kind)


# ---------------------------------------------------------------------------
# Selection manifests for the re-run
# ---------------------------------------------------------------------------


def write_manifest(rows: Iterable[tuple[str, str, str, str]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("sha256", "kind", "split", "local_path"))
        for part_id, local_path, _source, _rel in rows:
            writer.writerow((part_id, "part", "dev", local_path))


def select_manifests(directory: Path = _RUNTIME) -> dict[str, int]:
    """Write the caps / cracks / regression re-run manifests."""
    counts: dict[str, int] = {}
    cohorts = (
        ("caps", cap_rule3_population()),
        ("cracks", crack_population()),
        ("regression", regression_population()),
    )
    for name, rows in cohorts:
        ordered = sorted(rows, key=lambda row: (row["source"], row["rel_path"]))
        entries = [
            (row["part_id"], str(resolve_path(row["rel_path"])), row["source"], row["rel_path"])
            for row in ordered
        ]
        write_manifest(entries, directory / f"{name}-manifest.csv")
        counts[name] = len(entries)
    return counts


# ---------------------------------------------------------------------------
# Corpus-run bridge (the heavy decode happens in one bounded process)
# ---------------------------------------------------------------------------


_KIND_BY_PATH: dict[str, str] = {}


def _diag_emitter(path: Path):
    from catpart.brep.exact_types import ExactStepExport
    from catpart.geometry.export import export_mesh_with_faces

    kind = _KIND_BY_PATH.get(str(path.resolve()), "")
    try:
        with open(path, "rb") as handle:
            data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            _summary, vertices, triangles, groups = export_mesh_with_faces(data)
        finally:
            data.close()
        if kind == "cap":
            payload = analyse_cap(vertices, groups)
        elif kind == "crack":
            payload = analyse_crack(vertices, triangles, groups)
        else:
            payload = {"kind": "unknown", "refused": f"unselected path {path}"}
    except Exception as exc:  # noqa: BLE001 - a decode defect is a diagnosis row
        payload = {"kind": kind or "unknown", "refused": f"{type(exc).__name__}: {exc}"}
    export = ExactStepExport(
        step_text="",
        faces=(),
        shell_count=0,
        chord_vol_tol_rel=1e-6,
        refusal="diag:" + json.dumps(payload, sort_keys=True, allow_nan=False),
        metadata={},
    )
    return export, [], []


def run_diagnosis(args: argparse.Namespace) -> int:
    rows = _population(args.kind)
    rows.sort(key=lambda row: (row["source"], row["rel_path"]))
    for row in rows:
        _KIND_BY_PATH[str(resolve_path(row["rel_path"]).resolve())] = (
            "cap" if args.kind == "caps" else "crack"
        )
    manifest = _RUNTIME / f"diag-{args.kind}-manifest.csv"
    write_manifest(
        (
            (row["part_id"], str(resolve_path(row["rel_path"])), row["source"], row["rel_path"])
            for row in rows
        ),
        manifest,
    )
    runner = _load_script("exact_step_corpus_run")
    config = runner.CorpusRunConfig(
        manifest=manifest,
        corpus_root=Path("/"),
        split="dev",
        limit=args.limit,
        offset=args.offset,
        resume=args.resume,
        out_jsonl=args.out_jsonl,
        batch_size=args.batch_size,
        part_timeout_s=args.part_timeout_s,
        emitter=_diag_emitter,
        validator_factory=lambda: None,
        progress=True,
    )
    summary = runner.run_corpus(config)
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


# ---------------------------------------------------------------------------
# CSV build
# ---------------------------------------------------------------------------


def _diag_payloads(kind: str, path: Path) -> list[dict[str, Any]]:
    payloads: list[dict[str, Any]] = []
    if not path.is_file():
        return payloads
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        refusal = str(row.get("refusal") or "")
        if not refusal.startswith("diag:"):
            continue
        payload = json.loads(refusal[len("diag:"):])
        if payload.get("kind") != kind:
            continue
        payload["part_id"] = row["part_id"]
        payload["rel_path"] = row.get("rel_path", "")
        payloads.append(payload)
    payloads.sort(key=lambda item: (item.get("source", ""), item.get("rel_path", "")))
    return payloads


def _runner_rows(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    return {
        row["part_id"]: row
        for row in (
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )
    }


def _source_for(rel_path: str) -> str:
    """Stable source label for a committed or absolute part path."""
    if rel_path.startswith("tr1700/"):
        return "tr1700"
    path = Path(rel_path)
    try:
        path.relative_to(_CORPUS_ROOT)
        return "dev"
    except ValueError:
        return "tr1700" if "tr-1700" in rel_path.lower() or "tr1700" in rel_path.lower() else "dev"


def _stable_rel_path(local_path: str) -> str:
    path = Path(local_path)
    try:
        return str(path.relative_to(_CORPUS_ROOT))
    except ValueError:
        return f"tr1700/{path.name}"


def _fmt(value: Any) -> Any:
    if isinstance(value, float):
        return f"{value:.9g}"
    if value is None:
        return ""
    return value


def _cap_outcome(part_id: str) -> str:
    for row in cap_population():
        if row["part_id"] == part_id:
            return row["after_status"]
    return "missing"


def _cap_class(row: dict[str, Any]) -> str:
    outcome = row.get("outcome", "")
    if outcome == "exact_ok":
        return "exact"
    if outcome == "emitter_refused":
        return "unfitted-faces"
    if not row.get("n_caps"):
        return "no-cap-applied"
    if not row.get("gate_all_closed"):
        return "cap-opens-remain"
    if not row.get("gate_planar"):
        return "cap-nonplanar"
    if not row.get("gate_volume"):
        return "cap-thin-sheet"
    if not row.get("gate_through"):
        return "cap-through-geometry"
    rel = row.get("rel_volume_err")
    if rel is not None and rel <= 1e-4:
        return "near-miss-volume"
    if rel is not None and rel > 1e-4:
        return "wrong-volume"
    return "distance-mismatch"


def build_cap_csvs(
    jsonl: Path = _DEFAULT_JSONL["caps"],
    occt_jsonl: Path = _OCCT_JSONL,
    cap_csv: Path = _CAP_CSV,
    classes_csv: Path = _CAP_CLASSES,
) -> dict[str, Any]:
    if not occt_jsonl.is_file():
        occt_jsonl = _FALLBACK_OCCT_JSONL
    occt = _runner_rows(occt_jsonl)
    payloads = _diag_payloads("cap", jsonl)
    rows: list[dict[str, Any]] = []
    for payload in payloads:
        part_id = payload["part_id"]
        rel_path = _stable_rel_path(payload.get("rel_path", ""))
        runner = occt.get(part_id, {})
        row = {
            "source": _source_for(rel_path),
            "part_id": part_id,
            "rel_path": rel_path,
            "outcome": _cap_outcome(part_id),
            "mesh_volume_mm3": runner.get("mesh_volume_mm3"),
            "occt_volume_mm3": runner.get("volume_mm3"),
            "rel_volume_err": runner.get("rel_volume_err"),
            "max_vertex_dist_mm": runner.get("max_vertex_dist_mm"),
            "n_faces": runner.get("n_faces"),
            "by_surface": ";".join(
                f"{name}:{count}"
                for name, count in sorted((runner.get("by_surface") or {}).items())
            ),
        }
        for column in CAP_COLUMNS:
            if column not in row and column not in (
                "root_cause_class",
            ):
                row[column] = payload.get(column, 0)
        row["root_cause_class"] = _cap_class(row)
        rows.append(row)
    rows.sort(key=lambda item: (item["source"], item["rel_path"]))
    with cap_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(CAP_COLUMNS)
        for row in rows:
            writer.writerow([_fmt(row.get(column)) for column in CAP_COLUMNS])

    counts = Counter(row["root_cause_class"] for row in rows)
    total = len(rows)
    with classes_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(CAP_CLASS_COLUMNS)
        for name in CAP_CLASSES:
            members = [row for row in rows if row["root_cause_class"] == name]
            if not members:
                continue
            count = len(members)
            writer.writerow(
                (
                    name,
                    count,
                    sum(1 for row in members if row["source"] == "dev"),
                    sum(1 for row in members if row["source"] == "tr1700"),
                    f"{count / total:.6f}" if total else "0.000000",
                    sum(1 for row in members if row["outcome"] == "exact_ok"),
                    sum(1 for row in members if row["outcome"] == "validation_failed"),
                    sum(1 for row in members if row["outcome"] == "emitter_refused"),
                    sum(int(row.get("gate_admitted") or 0) for row in members),
                    f"{sum(int(row.get('gate_admitted') or 0) for row in members) / count:.6f}",
                )
            )
    return {
        "rows": total,
        "classes": dict(sorted(counts.items())),
        "gate_admitted": sum(int(row.get("gate_admitted") or 0) for row in rows),
        "exact": sum(1 for row in rows if row["outcome"] == "exact_ok"),
    }


def build_crack_csv(
    jsonl: Path = _DEFAULT_JSONL["cracks"],
    crack_csv: Path = _CRACK_CSV,
) -> dict[str, Any]:
    payloads = _diag_payloads("crack", jsonl)
    rows: list[dict[str, Any]] = []
    for payload in payloads:
        rel_path = _stable_rel_path(payload.get("rel_path", ""))
        row = {
            "source": _source_for(rel_path),
            "part_id": payload["part_id"],
            "rel_path": rel_path,
        }
        for column in CRACK_COLUMNS:
            if column not in row:
                row[column] = payload.get(column)
        rows.append(row)
    rows.sort(key=lambda item: (item["source"], item["rel_path"]))
    with crack_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(CRACK_COLUMNS)
        for row in rows:
            writer.writerow([_fmt(row.get(column)) for column in CRACK_COLUMNS])
    return {
        "rows": len(rows),
        "classes": dict(
            sorted(Counter(row["root_cause_class"] for row in rows).items())
        ),
    }


def _status(row: dict[str, Any] | None) -> str:
    return str((row or {}).get("status", "missing"))


def _refusal(row: dict[str, Any] | None) -> str:
    return str((row or {}).get("refusal") or "")


def _labels() -> dict[str, tuple[str, str]]:
    """part_id -> (source, committed rel_path) over the re-run populations."""
    labels: dict[str, tuple[str, str]] = {}
    for rows in (cap_rule3_population(), crack_population(), regression_population()):
        for row in rows:
            labels[row["part_id"]] = (row["source"], row["rel_path"])
    return labels


def build_before_after(
    arms: Sequence[tuple[str, str, Path, Path]],
    output: Path = _BEFORE_AFTER,
) -> dict[str, Any]:
    """Join ``(cohort, arm, before_jsonl, after_jsonl)`` into the re-run CSV."""
    labels = _labels()
    rows: list[dict[str, Any]] = []
    for cohort, arm, before_path, after_path in arms:
        before = _runner_rows(before_path)
        after = _runner_rows(after_path)
        for part_id, old in before.items():
            new = after.get(part_id)
            old_status, new_status = _status(old), _status(new)
            source, rel_path = labels.get(
                part_id, (_source_for(old.get("rel_path", "")), old.get("rel_path", ""))
            )
            rows.append(
                {
                    "cohort": cohort,
                    "arm": arm,
                    "source": source,
                    "part_id": part_id,
                    "rel_path": rel_path,
                    "before_status": old_status,
                    "before_refusal": _refusal(old),
                    "after_status": new_status,
                    "after_refusal": _refusal(new),
                    "rel_volume_err_before": old.get("rel_volume_err"),
                    "rel_volume_err_after": (new or {}).get("rel_volume_err"),
                    "max_vertex_dist_mm_before": old.get("max_vertex_dist_mm"),
                    "max_vertex_dist_mm_after": (new or {}).get("max_vertex_dist_mm"),
                    "changed": int(old_status != new_status),
                    "gained": int(old_status != "exact_ok" and new_status == "exact_ok"),
                    "regressed": int(old_status == "exact_ok" and new_status != "exact_ok"),
                }
            )
    rows.sort(key=lambda item: (item["cohort"], item["source"], item["rel_path"]))
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(BEFORE_AFTER_COLUMNS)
        for row in rows:
            writer.writerow([_fmt(row.get(column)) for column in BEFORE_AFTER_COLUMNS])
    return {
        "rows": len(rows),
        "before": dict(sorted(Counter(row["before_status"] for row in rows).items())),
        "after": dict(sorted(Counter(row["after_status"] for row in rows).items())),
        "gained": sum(row["gained"] for row in rows),
        "regressed": sum(row["regressed"] for row in rows),
    }


# ---------------------------------------------------------------------------
# Selftest: synthetic meshes, no corpus, no OCCT
# ---------------------------------------------------------------------------


def _group(triangles: Sequence[tuple[int, int, int]], face_id: int = 0):
    from catpart.brep.exact_types import FaceGroup

    return FaceGroup(
        face_id=face_id,
        component_id=0,
        triangles=tuple(triangles),
        provenance="record",
    )


def _unit_cube() -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    vertices = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (1.0, 1.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
        (1.0, 0.0, 1.0),
        (1.0, 1.0, 1.0),
        (0.0, 1.0, 1.0),
    ]
    triangles = [
        (0, 2, 1), (0, 3, 2),
        (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4),
        (3, 7, 6), (3, 6, 2),
        (0, 4, 7), (0, 7, 3),
        (1, 2, 6), (1, 6, 5),
    ]
    return vertices, triangles


def _selftest() -> int:
    vertices, triangles = _unit_cube()
    top = ((4, 5, 6), (4, 6, 7))
    open_triangles = [triangle for triangle in triangles if triangle not in top]

    # 1. A clean single-component hole is admitted.
    payload = analyse_cap(vertices, [_group(open_triangles)])
    assert payload["n_caps"] == 1, payload
    assert payload["gate_all_closed"] == 1
    assert payload["gate_admitted"] == 1, payload

    # 2. A non-planar rim is rejected: lift one loop vertex by 1 mm.
    lifted = list(vertices)
    lifted[6] = (1.0, 1.0, 2.0)
    payload = analyse_cap(lifted, [_group(open_triangles)])
    assert payload["gate_planar"] == 0, payload
    assert payload["gate_admitted"] == 0

    # 3. A second open sheet keeps the mesh open: the cap is refused.
    extra = [(0.0, 0.0, 5.0), (1.0, 0.0, 5.0), (1.0, 1.0, 5.0)]
    with_sheet = list(vertices) + extra
    base = len(vertices)
    groups = [
        _group(open_triangles),
        _group([(base, base + 1, base + 2)], face_id=1),
    ]
    payload = analyse_cap(with_sheet, groups)
    assert payload["gate_all_closed"] == 0, payload
    assert payload["gate_admitted"] == 0

    # 4. A cap that would cut through an existing vertex is caught: an
    #    open cone whose boundary is the unit square at z=1 and whose apex
    #    sits 0.00005 mm below the cap plane, inside the polygon.
    cone_vertices = [
        (0.0, 0.0, 1.0),
        (1.0, 0.0, 1.0),
        (1.0, 1.0, 1.0),
        (0.0, 1.0, 1.0),
        (0.5, 0.5, 0.99995),
    ]
    cone_triangles = [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)]
    payload = analyse_cap(cone_vertices, [_group(cone_triangles)])
    assert payload["gate_planar"] == 1, payload
    assert payload["gate_through"] == 0, payload
    assert payload["gate_admitted"] == 0

    # 5. A flat sheet caps to ~zero volume: rejected.
    sheet = [(0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (2.0, 1.0, 0.0), (0.0, 1.0, 0.0)]
    payload = analyse_cap(sheet, [_group([(0, 1, 2), (0, 2, 3)])])
    assert payload["gate_volume"] == 0 or payload["n_caps"] == 0, payload

    # 6. Crack classes: exact duplicate seam closes; a 0.5 mm gap does not.
    cube_vertices, cube_triangles = _unit_cube()
    body = [triangle for triangle in cube_triangles if triangle not in top]
    lid = [4, 5, 6, 7]
    base = list(cube_vertices)
    base.extend(cube_vertices[index] for index in lid)
    new_lid = list(range(len(cube_vertices), len(cube_vertices) + 4))
    cracked = body + [
        (new_lid[0], new_lid[1], new_lid[2]),
        (new_lid[0], new_lid[2], new_lid[3]),
    ]
    payload = analyse_crack(base, cracked, [_group(cracked)])
    assert payload["root_cause_class"] == "closed-by-default", payload

    shifted = list(cube_vertices)
    shifted[4] = (0.0, 0.0, 1.5)
    shifted[5] = (1.0, 0.0, 1.5)
    shifted[6] = (1.0, 1.0, 1.5)
    shifted[7] = (0.0, 1.0, 1.5)
    base = list(cube_vertices)
    base.extend(shifted[index] for index in lid)
    gapped = body + [
        (new_lid[0], new_lid[1], new_lid[2]),
        (new_lid[0], new_lid[2], new_lid[3]),
    ]
    payload = analyse_crack(base, gapped, [_group(gapped)])
    assert payload["root_cause_class"] != "closed-by-default", payload
    print("selftest ok")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--kind", choices=("caps", "cracks"), default="caps")
    parser.add_argument("--out-jsonl", type=Path)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--batch-size", type=int, default=5)
    parser.add_argument("--part-timeout-s", type=float, default=300.0)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--select", action="store_true")
    parser.add_argument("--manifest-dir", type=Path, default=_RUNTIME)
    parser.add_argument("--build-csvs", action="store_true")
    parser.add_argument("--build-before-after", action="store_true")
    parser.add_argument("--cap-jsonl", type=Path, default=_DEFAULT_JSONL["caps"])
    parser.add_argument("--crack-jsonl", type=Path, default=_DEFAULT_JSONL["cracks"])
    parser.add_argument("--occt-jsonl", type=Path, default=_OCCT_JSONL)
    parser.add_argument("--run-dir", type=Path, default=_RUNTIME)
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.selftest:
        return _selftest()
    if args.select:
        counts = select_manifests(args.manifest_dir)
        print(json.dumps(counts, sort_keys=True))
        return 0
    if args.build_csvs:
        cap = build_cap_csvs(
            args.cap_jsonl, args.occt_jsonl, _CAP_CSV, _CAP_CLASSES
        )
        crack = build_crack_csv(args.crack_jsonl, _CRACK_CSV)
        print(json.dumps({"cap": cap, "crack": crack}, indent=2, sort_keys=True))
        return 0
    if args.build_before_after:
        run = args.run_dir
        arms = (
            ("planar-cap-hole", "cap-arm", run / "before-caps.jsonl", run / "after-caps.jsonl"),
            ("weldable-crack", "production", run / "before-cracks.jsonl", run / "after-cracks.jsonl"),
            ("previously-exact", "production", run / "before-regression.jsonl", run / "after-regression.jsonl"),
        )
        print(json.dumps(build_before_after(arms, _BEFORE_AFTER), indent=2, sort_keys=True))
        return 0
    args.out_jsonl = args.out_jsonl or _DEFAULT_JSONL[args.kind]
    return run_diagnosis(args)


if __name__ == "__main__":
    sys.exit(main())
