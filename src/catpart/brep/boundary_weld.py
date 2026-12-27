"""Idempotent, fail-closed welding of open boundary edges (dyn-07).

Open triangle soups in the corpus are frequently *almost* closed: a seam
was emitted with duplicated vertex indices, or two fragments stop a few
micrometres apart.  This module tries to close such seams without ever
touching a vertex that already belongs to a closed component.

The contract is deliberately narrow and pure:

``weld_open_boundaries``
    Stage 1 merges boundary vertices with bit-identical coordinates
    (distance ``0.0``); stage 2 merges the still-open boundary vertices
    through an integer spatial grid of cell size ``tol_mm`` (27-neighbour
    query, exact Euclidean distance ``<= tol_mm``).  Only vertices
    incident to an open boundary edge of an *open* edge-connected
    component are candidates; vertices of closed components, and
    interior vertices, are frozen.  Across fragments the merge is
    allowed (a seam split into two components must be able to rejoin)
    but every merge set is validated afterwards: the resulting component
    must stay edge-manifold and vertex-manifold, and must improve
    strictly (fewer boundary edges, or closed+oriented with a non-zero
    signed volume).  A merge set that fails is reverted whole, leaving
    its triangles bit-identical to the input.

The fast path is exact: when every undirected edge already has
multiplicity ``>= 2`` the function returns the input untouched.  That is
the guarantee for the corpus parts that are already closed.

The vertex pool is never reordered or removed: triangles are remapped to
a representative index, so callers that index the pool (face groups,
side channels, provenance) keep their indices valid.  ``merged_*``
counters report how many pool entries stopped being referenced.
"""

from __future__ import annotations

import dataclasses
import math
from collections import defaultdict
from typing import Sequence

from catpart.brep.exact_types import FaceGroup

__all__ = [
    "BoundaryWeldResult",
    "SNAP_MAX_TOL_MM",
    "midpoint_bridge_clusters",
    "snap_boundary_clusters",
    "weld_open_boundaries",
]

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]

#: Hard ceiling for one boundary snap pass (dyn-62).  The exact emitter's
#: rule-3 metric requires every tessellation vertex within ``1e-3 mm`` of
#: the emitted solid, so a snap may never displace a vertex farther than
#: that from its original position.
SNAP_MAX_TOL_MM = 1e-3  # metric-constant: ADR-0006


@dataclasses.dataclass(frozen=True)
class BoundaryWeldResult:
    """Outcome of one :func:`weld_open_boundaries` call.

    ``vertices`` is the input pool (normalised to float triples);
    ``face_groups`` the possibly remapped groups.  The counters are the
    measured seam statistics: eliminated pool entries per stage, the
    global boundary-edge count before/after, and how many affected
    components ended closed versus were reverted.
    """

    vertices: tuple[Point, ...]
    face_groups: tuple[FaceGroup, ...]
    merged_exact_vertices: int
    merged_tol_vertices: int
    boundary_edges_before: int
    boundary_edges_after: int
    rescued_components: int
    reverted_components: int


# ---------------------------------------------------------------------------
# Small topology helpers
# ---------------------------------------------------------------------------


def _edge_key(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a <= b else (b, a)


def _edge_uses(corners: Sequence[Triangle]) -> dict[tuple[int, int], int]:
    uses: dict[tuple[int, int], int] = {}
    for a, b, c in corners:
        for key in (_edge_key(a, b), _edge_key(b, c), _edge_key(c, a)):
            uses[key] = uses.get(key, 0) + 1
    return uses


def _boundary_count(corners: Sequence[Triangle]) -> int:
    return sum(1 for value in _edge_uses(corners).values() if value == 1)


def _directed_uses(corners: Sequence[Triangle]) -> dict[tuple[int, int], int]:
    directed: dict[tuple[int, int], int] = {}
    for a, b, c in corners:
        for start, end in ((a, b), (b, c), (c, a)):
            directed[(start, end)] = directed.get((start, end), 0) + 1
    return directed


def _signed_volume(vertices: Sequence[Point], corners: Sequence[Triangle]) -> float:
    total = 0.0
    for a, b, c in corners:
        pa, pb, pc = vertices[a], vertices[b], vertices[c]
        total += (
            pa[0] * (pb[1] * pc[2] - pb[2] * pc[1])
            + pa[1] * (pb[2] * pc[0] - pb[0] * pc[2])
            + pa[2] * (pb[0] * pc[1] - pb[1] * pc[0])
        )
    return total / 6.0


class _DisjointSet:
    def __init__(self, size: int) -> None:
        self._parent = list(range(size))
        self._rank = [0] * size

    def find(self, item: int) -> int:
        parent = self._parent
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    def union(self, left: int, right: int) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root == right_root:
            return
        if self._rank[left_root] < self._rank[right_root]:
            left_root, right_root = right_root, left_root
        self._parent[right_root] = left_root
        if self._rank[left_root] == self._rank[right_root]:
            self._rank[left_root] += 1


# ---------------------------------------------------------------------------
# Records: (group index, corners, base component) kept through remapping
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class _Record:
    group: int
    corners: Triangle
    base_component: int


def _flatten(groups: Sequence[FaceGroup]) -> list[_Record]:
    records: list[_Record] = []
    for group_index, group in enumerate(groups):
        for triangle in group.triangles:
            records.append(
                _Record(
                    group=group_index,
                    corners=(int(triangle[0]), int(triangle[1]), int(triangle[2])),
                    base_component=-1,
                )
            )
    return records


def _assign_components(records: Sequence[_Record]) -> list[_Record]:
    """Edge-connected components over triangle records (shared edges)."""
    if not records:
        return []
    disjoint = _DisjointSet(len(records))
    owner: dict[tuple[int, int], int] = {}
    for position, record in enumerate(records):
        a, b, c = record.corners
        for key in (_edge_key(a, b), _edge_key(b, c), _edge_key(c, a)):
            first = owner.get(key)
            if first is None:
                owner[key] = position
            else:
                disjoint.union(first, position)
    return [
        dataclasses.replace(record, base_component=disjoint.find(position))
        for position, record in enumerate(records)
    ]


def _component_reports(records: Sequence[_Record]) -> dict[int, dict[str, object]]:
    """Boundary count, closure and orientation of every base component."""
    component_corners: dict[int, list[Triangle]] = defaultdict(list)
    component_edges: dict[int, dict[tuple[int, int], list[int]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for record in records:
        a, b, c = record.corners
        component_corners[record.base_component].append(record.corners)
        for start, end in ((a, b), (b, c), (c, a)):
            sign = 1 if start < end else -1
            component_edges[record.base_component][_edge_key(start, end)].append(sign)
    reports: dict[int, dict[str, object]] = {}
    for component, corners in component_corners.items():
        boundary = 0
        manifold = True
        oriented = True
        for signs in component_edges[component].values():
            if len(signs) == 1:
                boundary += 1
            elif len(signs) > 2:
                manifold = False
            elif signs[0] == signs[1]:
                oriented = False
        reports[component] = {
            "boundary": boundary,
            "manifold": manifold,
            "oriented": oriented,
            "closed": boundary == 0 and manifold,
            "corners": corners,
        }
    return reports


# ---------------------------------------------------------------------------
# Candidate clustering (exact, then tolerance grid)
# ---------------------------------------------------------------------------


def _exact_clusters(
    vertices: Sequence[Point], candidates: Sequence[int]
) -> list[frozenset[int]]:
    by_coordinate: dict[Point, list[int]] = {}
    for index in sorted(candidates):
        by_coordinate.setdefault(vertices[index], []).append(index)
    return [
        frozenset(group)
        for group in by_coordinate.values()
        if len(group) > 1
    ]


def _distance_sq(left: Point, right: Point) -> float:
    return (
        (left[0] - right[0]) ** 2
        + (left[1] - right[1]) ** 2
        + (left[2] - right[2]) ** 2
    )


def _grid_clusters(
    vertices: Sequence[Point], candidates: Sequence[int], tol: float
) -> list[frozenset[int]]:
    """Merge distinct boundary vertices within ``tol`` (no chaining).

    Greedy in candidate order: a vertex joins the nearest existing cluster
    only when it lies within ``tol`` of EVERY member of that cluster, so two
    vertices of one cluster are never farther apart than ``tol`` (``A~B``
    and ``B~C`` cannot drag ``A`` and ``C`` together when they are farther
    than ``tol`` apart).  Otherwise the vertex anchors a new cluster.
    Buckets hold the cluster anchors (each cluster's first member), so the
    neighbour search stays 27-cell local; ties break on the anchor index and
    the returned clusters are ordered by anchor.
    """
    if tol <= 0.0:
        return []
    tol_sq = tol * tol
    buckets: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    members: dict[int, list[int]] = {}
    offsets = [
        (dx, dy, dz)
        for dx in (-1, 0, 1)
        for dy in (-1, 0, 1)
        for dz in (-1, 0, 1)
    ]
    for index in sorted(candidates):
        point = vertices[index]
        cell = (
            math.floor(point[0] / tol),
            math.floor(point[1] / tol),
            math.floor(point[2] / tol),
        )
        best: tuple[float, int] | None = None
        seen: set[int] = set()
        for dx, dy, dz in offsets:
            for anchor in buckets.get(
                (cell[0] + dx, cell[1] + dy, cell[2] + dz), ()
            ):
                if anchor in seen:
                    continue
                seen.add(anchor)
                distance_sq = _distance_sq(point, vertices[anchor])
                if distance_sq > tol_sq:
                    continue
                key = (distance_sq, anchor)
                if best is not None and key >= best:
                    continue
                if all(
                    _distance_sq(point, vertices[member]) <= tol_sq
                    for member in members[anchor]
                ):
                    best = key
        if best is None:
            members[index] = [index]
            buckets[cell].append(index)
        else:
            members[best[1]].append(index)
    return [
        frozenset(group)
        for _anchor, group in sorted(members.items())
        if len(group) > 1
    ]


# ---------------------------------------------------------------------------
# Validation of a tentative cluster set
# ---------------------------------------------------------------------------


def _remap_from_clusters(
    clusters: Sequence[frozenset[int]],
) -> dict[int, int]:
    remap: dict[int, int] = {}
    for cluster in clusters:
        representative = min(cluster)
        for member in cluster:
            if member != representative:
                remap[member] = representative
    return remap


def _map_corners(corners: Triangle, remap: dict[int, int]) -> Triangle:
    return (
        remap.get(corners[0], corners[0]),
        remap.get(corners[1], corners[1]),
        remap.get(corners[2], corners[2]),
    )


def _vertex_incidence(
    corners: Sequence[Triangle],
) -> dict[int, list[int]]:
    incidence: dict[int, list[int]] = defaultdict(list)
    for position, (a, b, c) in enumerate(corners):
        incidence[a].append(position)
        incidence[b].append(position)
        incidence[c].append(position)
    return incidence


def _vertex_fan_count(
    vertex: int, corners: Sequence[Triangle], incident: Sequence[int]
) -> int:
    """Connected fans of triangles around ``vertex`` (pinch detection).

    Two incident triangles belong to the same fan when they share an
    edge that contains ``vertex``.  A manifold vertex has exactly one
    fan (a path on the boundary, a cycle in the interior); a pinch has
    more.
    """
    if len(incident) <= 1:
        return len(incident)
    local = _DisjointSet(len(incident))
    edge_owner: dict[tuple[int, int], int] = {}
    for slot, position in enumerate(incident):
        a, b, c = corners[position]
        for start, end in ((a, b), (b, c), (c, a)):
            if vertex not in (start, end):
                continue
            key = _edge_key(start, end)
            first = edge_owner.get(key)
            if first is None:
                edge_owner[key] = slot
            else:
                local.union(first, slot)
    return len({local.find(slot) for slot in range(len(incident))})


def _validate_clusters(
    vertices: Sequence[Point],
    records: Sequence[_Record],
    clusters: Sequence[frozenset[int]],
) -> tuple[list[frozenset[int]], set[int]]:
    """Accept only manifold, strictly improving cluster sets.

    Returns ``(accepted, reverted_base_components)``.  Reverting is
    whole-cluster: a rejected merge never leaves half a seam welded.
    """
    accepted = list(clusters)
    reverted: set[int] = set()
    for _ in range(len(clusters) + 1):
        if not accepted:
            break
        remap = _remap_from_clusters(accepted)
        # (group, remapped corners, base component, original corners)
        mapped: list[tuple[int, Triangle, int, Triangle]] = []
        for record in records:
            corners = _map_corners(record.corners, remap)
            if len(set(corners)) != 3:
                continue
            mapped.append(
                (record.group, corners, record.base_component, record.corners)
            )
        if not mapped:
            reverted.update(record.base_component for record in records)
            accepted = []
            break

        remapped_corners = [item[1] for item in mapped]
        incidence = _vertex_incidence(remapped_corners)
        uses: dict[tuple[int, int], int] = {}
        directed: dict[tuple[int, int], int] = {}
        for a, b, c in remapped_corners:
            for start, end in ((a, b), (b, c), (c, a)):
                key = _edge_key(start, end)
                uses[key] = uses.get(key, 0) + 1
                directed[(start, end)] = directed.get((start, end), 0) + 1

        disjoint = _DisjointSet(len(mapped))
        owner: dict[tuple[int, int], int] = {}
        for position, (a, b, c) in enumerate(remapped_corners):
            for key in (_edge_key(a, b), _edge_key(b, c), _edge_key(c, a)):
                first = owner.get(key)
                if first is None:
                    owner[key] = position
                else:
                    disjoint.union(first, position)
        members: dict[int, list[int]] = defaultdict(list)
        for position in range(len(mapped)):
            members[disjoint.find(position)].append(position)

        clustered: dict[int, list[frozenset[int]]] = defaultdict(list)
        for root, positions in members.items():
            used_vertices = {
                corner for position in positions for corner in remapped_corners[position]
            }
            for cluster in accepted:
                if min(cluster) in used_vertices:
                    clustered[root].append(cluster)

        bad_roots: set[int] = set()
        for root, positions in members.items():
            if not clustered.get(root):
                continue
            component_edges: set[tuple[int, int]] = set()
            for position in positions:
                a, b, c = remapped_corners[position]
                component_edges.update(
                    (_edge_key(a, b), _edge_key(b, c), _edge_key(c, a))
                )
            manifold = all(uses[edge] <= 2 for edge in component_edges)
            if manifold:
                merged_reps = {min(cluster) for cluster in accepted}
                for vertex in {
                    corner for position in positions for corner in remapped_corners[position]
                } & merged_reps:
                    if _vertex_fan_count(
                        vertex, remapped_corners, incidence.get(vertex, ())
                    ) > 1:
                        manifold = False
                        break
            boundary_after = sum(1 for edge in component_edges if uses[edge] == 1)
            original_corners = [mapped[position][3] for position in positions]
            original_uses = _edge_uses(original_corners)
            boundary_before = sum(1 for value in original_uses.values() if value == 1)
            oriented = all(
                directed.get((edge[0], edge[1]), 0)
                == directed.get((edge[1], edge[0]), 0)
                for edge in component_edges
            )
            volume = _signed_volume(
                vertices, [remapped_corners[position] for position in positions]
            )
            improved = boundary_after < boundary_before or (
                boundary_after == 0 and oriented and abs(volume) > 1e-12
            )
            if not manifold or not improved:
                bad_roots.add(root)

        if not bad_roots:
            break

        rejected: set[frozenset[int]] = set()
        for root in bad_roots:
            for cluster in clustered[root]:
                rejected.add(cluster)
            reverted.update(mapped[position][2] for position in members[root])
        accepted = [cluster for cluster in accepted if cluster not in rejected]
        if not accepted:
            break
    return accepted, reverted


# ---------------------------------------------------------------------------
# Final assembly
# ---------------------------------------------------------------------------


def _apply(
    groups: Sequence[FaceGroup], clusters: Sequence[frozenset[int]]
) -> tuple[FaceGroup, ...]:
    if not clusters:
        return tuple(groups)
    remap = _remap_from_clusters(clusters)
    output: list[FaceGroup] = []
    for group in groups:
        triangles = tuple(
            mapped
            for triangle in group.triangles
            if len(
                set(
                    mapped := _map_corners(
                        (int(triangle[0]), int(triangle[1]), int(triangle[2])),
                        remap,
                    )
                )
            )
            == 3
        )
        if triangles == group.triangles:
            output.append(group)
        else:
            output.append(dataclasses.replace(group, triangles=triangles))
    return tuple(output)


def _rescued(
    vertices: Sequence[Point],
    groups: Sequence[FaceGroup],
    merged_vertices: set[int],
) -> int:
    records = _assign_components(_flatten(groups))
    if not records:
        return 0
    reports = _component_reports(records)
    rescued = 0
    for component, report in reports.items():
        if not report["closed"] or not report["oriented"]:
            continue
        corners = report["corners"]
        assert isinstance(corners, list)
        if abs(_signed_volume(vertices, corners)) <= 1e-12:
            continue
        used = {corner for triangle in corners for corner in triangle}
        if used & merged_vertices:
            rescued += 1
    return rescued


def _eligible_boundary_vertices(
    records: Sequence[_Record], reports: dict[int, dict[str, object]]
) -> tuple[list[int], set[int]]:
    """Boundary vertices of open components, minus closed-component ones."""
    closed_vertices: set[int] = set()
    for report in reports.values():
        if report["closed"]:
            corners = report["corners"]
            assert isinstance(corners, list)
            closed_vertices.update(corner for triangle in corners for corner in triangle)
    uses = _edge_uses([record.corners for record in records])
    boundary_vertices: set[int] = set()
    for (start, end), count in uses.items():
        if count == 1:
            boundary_vertices.update((start, end))
    candidates = sorted(boundary_vertices - closed_vertices)
    return candidates, closed_vertices


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------


def snap_boundary_clusters(
    vertices: Sequence[tuple[float, float, float]],
    face_groups: Sequence[FaceGroup],
    *,
    tol_mm: float,
) -> tuple[frozenset[int], ...]:
    """Cluster boundary vertices of open components within ``tol_mm``.

    Proposal helper for the shell-closure snap pass (dyn-62).  It is
    deliberately fail-closed and side-effect free:

    * ``tol_mm`` outside ``(0, SNAP_MAX_TOL_MM]`` (or non-finite) proposes
      nothing - the rule-3 vertex-distance budget of the exact emitter is
      the hard ceiling.
    * only vertices incident to a boundary edge of an *open*
      edge-connected component are candidates; every vertex of a closed
      component is frozen.
    * the greedy no-chaining rule of :func:`_grid_clusters` guarantees
      that every member of one cluster is at most ``tol_mm`` from every
      other member, so remapping a cluster to its representative
      displaces no vertex by more than ``tol_mm``.

    The caller decides whether the proposed remap repairs the mesh; this
    function never changes the input.
    """
    if not math.isfinite(tol_mm) or not (0.0 < tol_mm <= SNAP_MAX_TOL_MM):
        return ()
    points: tuple[Point, ...] = tuple(
        (float(vertex[0]), float(vertex[1]), float(vertex[2])) for vertex in vertices
    )
    records = _flatten(tuple(face_groups))
    if not records:
        return ()
    records = _assign_components(records)
    reports = _component_reports(records)
    candidates, _closed = _eligible_boundary_vertices(records, reports)
    if not candidates:
        return ()
    return tuple(_grid_clusters(points, candidates, tol_mm))


def midpoint_bridge_clusters(
    vertices: Sequence[tuple[float, float, float]],
    face_groups: Sequence[FaceGroup],
    *,
    max_gap_mm: float = 2.0 * SNAP_MAX_TOL_MM,
) -> tuple[tuple[frozenset[int], Point], ...]:
    """Cluster open boundary vertices within ``max_gap_mm`` around their midpoint.

    Each vertex moves at most ``min(0.5 * max_gap_mm, SNAP_MAX_TOL_MM)``
    (never exceeding ``SNAP_MAX_TOL_MM = 1e-3 mm``).  Vertices belonging to
    already-closed components are never eligible.  Clusters where any member
    would move farther than the per-vertex displacement budget are rejected.
    """
    if not math.isfinite(max_gap_mm) or not (0.0 < max_gap_mm <= 2.0 * SNAP_MAX_TOL_MM):
        return ()
    max_disp = min(0.5 * max_gap_mm, SNAP_MAX_TOL_MM)
    max_disp_guard = max_disp * (1.0 + 1e-9)
    points: tuple[Point, ...] = tuple(
        (float(vertex[0]), float(vertex[1]), float(vertex[2])) for vertex in vertices
    )
    records = _flatten(tuple(face_groups))
    if not records:
        return ()
    records = _assign_components(records)
    reports = _component_reports(records)
    candidates, _closed = _eligible_boundary_vertices(records, reports)
    if not candidates:
        return ()
    result: list[tuple[frozenset[int], Point]] = []
    for cluster in _grid_clusters(points, candidates, max_gap_mm * (1.0 + 1e-9)):
        count = float(len(cluster))
        mid: Point = (
            sum(points[index][0] for index in cluster) / count,
            sum(points[index][1] for index in cluster) / count,
            sum(points[index][2] for index in cluster) / count,
        )
        if all(math.dist(points[index], mid) <= max_disp_guard for index in cluster):
            result.append((cluster, mid))
    return tuple(result)


def weld_open_boundaries(
    vertices: Sequence[tuple[float, float, float]],
    face_groups: Sequence[FaceGroup],
    *,
    tol_mm: float = 1e-4,
) -> BoundaryWeldResult:
    """Weld open boundary seams of ``face_groups`` (see module docstring).

    The input is never mutated.  ``tol_mm <= 0`` disables the tolerance
    stage, leaving only bit-exact merges.
    """
    points: tuple[Point, ...] = tuple(
        (float(vertex[0]), float(vertex[1]), float(vertex[2])) for vertex in vertices
    )
    groups = tuple(face_groups)
    records = _flatten(groups)
    if not records:
        return BoundaryWeldResult(points, groups, 0, 0, 0, 0, 0, 0)

    boundary_before = _boundary_count([record.corners for record in records])
    if boundary_before == 0:
        # Fast path: every edge already has multiplicity >= 2.  Nothing is
        # reassigned, nothing is touched.
        return BoundaryWeldResult(points, groups, 0, 0, 0, 0, 0, 0)

    records = _assign_components(records)
    reports = _component_reports(records)

    accepted: list[frozenset[int]] = []
    reverted: set[int] = set()

    # Stage 1: bit-exact coordinate merges.
    candidates, _ = _eligible_boundary_vertices(records, reports)
    exact = _exact_clusters(points, candidates)
    if exact:
        kept, dropped = _validate_clusters(points, records, exact)
        accepted.extend(kept)
        reverted.update(dropped)

    groups = _apply(groups, accepted)
    records = _assign_components(_flatten(groups))
    reports = _component_reports(records)

    # Stage 2: tolerance merges on what is still open.
    if tol_mm > 0.0:
        candidates, _ = _eligible_boundary_vertices(records, reports)
        tolerance = _grid_clusters(points, candidates, tol_mm)
        if tolerance:
            kept, dropped = _validate_clusters(points, records, tolerance)
            accepted.extend(kept)
            reverted.update(dropped)
            groups = _apply(groups, kept) if kept else groups

    merged_exact = 0
    merged_tolerance = 0
    merged_vertices: set[int] = set()
    for cluster in accepted:
        members = sorted(cluster)
        merged_vertices.update(members)
        distinct = len({points[index] for index in members})
        merged_exact += len(members) - distinct
        merged_tolerance += max(0, distinct - 1)

    final_records = _flatten(groups)
    boundary_after = _boundary_count([record.corners for record in final_records])
    rescued = _rescued(points, groups, merged_vertices)

    return BoundaryWeldResult(
        vertices=points,
        face_groups=groups,
        merged_exact_vertices=merged_exact,
        merged_tol_vertices=merged_tolerance,
        boundary_edges_before=boundary_before,
        boundary_edges_after=boundary_after,
        rescued_components=rescued,
        reverted_components=len(reverted),
    )
