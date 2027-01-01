"""Fail-closed shell closure for decoded triangle soups (dyn-28).

The Issue #83 / wave-4 evidence (docs/evidence/2026-12-07-no-closed-shell.md)
showed that the largest structural refusal family is ``no-closed-shell``:
the decoded mesh is *almost* a closed solid, but one or more seams keep
``extract_closed_components`` from claiming a shell.  This module
orchestrates the measured closure steps, in order, and reports exactly
which step changed what:

1. **orientation unification** - flip triangles inside each edge-connected
   component so shared edges are traversed in opposite directions; flip a
   closed component with a negative signed volume so it is outward-wound,
   unless it is a cavity: a shell that the file stores inward inside
   another closed shell (ADR-0012).  A flip changes no coordinate.
2. **boundary weld** - the dyn-07 :func:`weld_open_boundaries` (bit-exact
   then tolerance merges, manifold-validated, whole-cluster reverts).
3. **T-junction resolution** - when a boundary vertex lies on the interior
   of another boundary edge (distance ``<= tol_mm``), split that edge at
   the existing vertex (two triangles replace one).  No position is
   invented; the split preserves the surface.
4. **bounded boundary snap** (opt-in, dyn-62) - merge boundary vertices of
   *open* components that lie within ``snap_tol_mm`` (hard ceiling
   ``1e-3 mm``, the exact emitter's rule-3 vertex-distance budget), then
   resolve the T-junctions the merge exposes.  The merge never touches a
   vertex of a closed component, never displaces a vertex by more than
   ``snap_tol_mm`` (no-chaining clusters), and the whole pass is reverted
   unless every component ends closed, manifold, consistently wound and
   outward with a non-zero volume.  It is off by default
   (``snap_tol_mm=0``).  Measured on the 22 dyn-62 dev parts: zero
   exact-STEP gains - 15 of the 19 small-gap parts keep a remaining seam
   above ``1e-3 mm`` after the existing weld, the four tube parts keep two
   open ends, and the three weld-closes parts already close a shell in the
   weld and then refuse in surface fitting - so the pass stays opt-in.
   A second opt-in pass (``bridge_seam_tol_mm``, at most ``2e-3 mm``)
   moves both sides of a crack to their midpoint, each vertex by at most
   ``1e-3 mm``; it is reverted unless every component it touches ends
   closed, manifold, consistently wound and outward.
5. **planar caps** - every boundary loop of an open component is a
   single planar polyline, so a component is closed by adding one
   triangulated cap per loop *using the existing loop vertices only*.
   Capping every loop (not just one-loop components) is what closes the
   measured multi-loop shells: a box missing two opposite faces, or a
   tube missing both end disks, has one component with two planar loops.
   Caps are opt-in and always reported separately because they add
   surface that the decoded bytes did not carry.  A cap set is accepted
   only when the component becomes a closed manifold with non-zero signed
   volume; a flat zero-thickness sheet caps to zero volume and is
   rejected.  The measured rule-3 gate (dyn-39) is stricter: every loop
   must be planar to float32 precision, the capped volume must not be a
   sheet (a flat annulus caps to zero volume), no cap may pass through
   existing geometry, and *every* component of the part must be closed afterwards - the
   cp-00 metric compares the whole mesh volume and every mesh vertex
   against the solid, so a part with an unrelated open component can never
   pass rule 3 even when one component is capped correctly.

   When the ends of hole walls lie inside a boundary loop, in its plane and in
   the opposite direction, they get one cap together that keeps the holes
   open, so the walls and the outline become one solid.  A capped component
   that still ends inside another one is refused (#1204).

All steps are fail-closed: non-finite input, an internal error, a
non-improving result, or an increase in non-manifold edges returns the
input unchanged (``refused`` names the reason).  The vertex pool, group
order and face ids are never renumbered; T-junction splits and caps only
append triangles to the affected :class:`FaceGroup` (caps get fresh ids
above the current maximum).
"""

from __future__ import annotations

import dataclasses
import heapq
import itertools
import math
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence

from catpart.brep.boundary_weld import (
    SNAP_MAX_TOL_MM,
    _vertex_fan_count,
    _vertex_incidence,
    midpoint_bridge_clusters,
    snap_boundary_clusters,
    weld_open_boundaries,
)
from catpart.brep.exact_solid import (
    _bbox,
    _bbox_strictly_contains,
    _point_inside_shell,
    _shell_contains,
)
from catpart.brep.exact_types import FaceGroup
from catpart.geometry.mesh import DisjointSet, edge_key, signed_volume

__all__ = [
    "PlanarCap",
    "ShellClosureResult",
    "close_shells",
    "diagnose_open_components",
]

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]
Edge = tuple[int, int]

_EPS = 1e-12

#: Planarity residual allowed for a cap loop, relative to the component
#: diagonal: four float32 ULPs.  A genuinely planar loop stored at float32
#: precision cannot be more planar than this, while the previous
#: ``1e-5 * diagonal`` admitted loops deviating by 45% of their size
#: (measured on the 78 rule-3 cap shells, dyn-39).
_PLANARITY_REL_TOL = 4.0 * 2.0**-23
#: The planes of a face and of an opening in it are parallel, within 8 degrees.
_PARALLEL_COSINE = 0.99

#: A cap must enclose more than a sheet: ``|V| / A**1.5`` (dimensionless)
#: at least this.  The measured exact caps are >= 0.195; a zero-thickness
#: capped sheet measures ~1.8e-8.
_MIN_CAP_VOLUME_RATIO = 1e-6


# ---------------------------------------------------------------------------
# Small topology helpers
# ---------------------------------------------------------------------------


def _area(vertices: Sequence[Point], triangles: Sequence[Triangle]) -> float:
    total = 0.0
    for a, b, c in triangles:
        pa, pb, pc = vertices[a], vertices[b], vertices[c]
        u = (pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2])
        v = (pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2])
        cross = (
            u[1] * v[2] - u[2] * v[1],
            u[2] * v[0] - u[0] * v[2],
            u[0] * v[1] - u[1] * v[0],
        )
        total += 0.5 * math.sqrt(
            cross[0] * cross[0] + cross[1] * cross[1] + cross[2] * cross[2]
        )
    return total


def _flat_triangles(groups: Sequence[FaceGroup]) -> list[tuple[int, Triangle]]:
    flat: list[tuple[int, Triangle]] = []
    append = flat.append
    for group_index, group in enumerate(groups):
        for triangle in group.triangles:
            a, b, c = triangle
            if (
                type(triangle) is tuple
                and type(a) is int
                and type(b) is int
                and type(c) is int
            ):
                # FaceGroup validates index triples; reuse the immutable
                # tuple instead of allocating an int() copy per triangle.
                append((group_index, triangle))
            else:
                append((group_index, (int(a), int(b), int(c))))
    return flat


def _edge_uses(
    flat: Sequence[tuple[int, Triangle]],
) -> dict[Edge, list[tuple[int, int]]]:
    uses: dict[Edge, list[tuple[int, int]]] = defaultdict(list)
    for index, (_group, (a, b, c)) in enumerate(flat):
        for start, end in ((a, b), (b, c), (c, a)):
            # Same key/sign contract as _edge(): a == b keeps the
            # original -1 (``start < end`` is false), so degenerate
            # triangles count exactly as before.
            if start < end:
                uses[(start, end)].append((index, 1))
            elif start > end:
                uses[(end, start)].append((index, -1))
            else:
                uses[(start, end)].append((index, -1))
    return uses


def _components(
    flat: Sequence[tuple[int, Triangle]],
) -> list[list[int]]:
    """Edge-connected triangle components (triangle positions)."""
    if not flat:
        return []
    disjoint = DisjointSet(len(flat))
    owner: dict[Edge, int] = {}
    for index, (_group, (a, b, c)) in enumerate(flat):
        for edge in (edge_key(a, b), edge_key(b, c), edge_key(c, a)):
            first = owner.get(edge)
            if first is None:
                owner[edge] = index
            else:
                disjoint.union(first, index)
    members: dict[int, list[int]] = defaultdict(list)
    for index in range(len(flat)):
        members[disjoint.find(index)].append(index)
    return sorted(members.values(), key=lambda items: items[0])


@dataclasses.dataclass(frozen=True)
class _ComponentReport:
    positions: tuple[int, ...]
    boundary_edges: int
    non_manifold_edges: int
    oriented: bool
    closed: bool
    signed_volume: float
    area: float


def _component_reports(
    vertices: Sequence[Point],
    flat: Sequence[tuple[int, Triangle]],
    *,
    uses: dict[Edge, list[tuple[int, int]]] | None = None,
    positions: list[list[int]] | None = None,
) -> list[_ComponentReport]:
    if positions is None:
        positions = _components(flat)
    if uses is None:
        uses = _edge_uses(flat)
    # Every use of one edge belongs to one edge-connected component (the
    # union-find joins all sharers), so the per-component edge tallies can
    # be derived from the global use table in one pass instead of
    # rebuilding a sign map per component.
    slot_of = [0] * len(flat)
    for slot, members in enumerate(positions):
        for member in members:
            slot_of[member] = slot
    boundary = [0] * len(positions)
    non_manifold = [0] * len(positions)
    orientation_conflict = [False] * len(positions)
    for signs in uses.values():
        slot = slot_of[signs[0][0]]
        count = len(signs)
        if count == 1:
            boundary[slot] += 1
        elif count == 2:
            if signs[0][1] == signs[1][1]:
                orientation_conflict[slot] = True
        else:
            non_manifold[slot] += 1
    reports: list[_ComponentReport] = []
    for slot, members in enumerate(positions):
        triangles = [flat[position][1] for position in members]
        reports.append(
            _ComponentReport(
                positions=tuple(members),
                boundary_edges=boundary[slot],
                non_manifold_edges=non_manifold[slot],
                oriented=not orientation_conflict[slot],
                closed=boundary[slot] == 0 and non_manifold[slot] == 0,
                signed_volume=signed_volume(vertices, triangles),
                area=_area(vertices, triangles),
            )
        )
    return reports


def _stats(
    vertices: Sequence[Point], flat: Sequence[tuple[int, Triangle]]
) -> tuple[int, int, int, int]:
    """``(boundary_edges, non_manifold_edges, closed_components, oriented)``.

    ``oriented`` is global: every closed component must be consistently
    wound.  Open components are ignored (a sheet's winding is not a
    closure defect).
    """
    uses = _edge_uses(flat)
    boundary = sum(1 for signs in uses.values() if len(signs) == 1)
    non_manifold = sum(1 for signs in uses.values() if len(signs) > 2)
    closed = 0
    oriented = True
    for report in _component_reports(vertices, flat, uses=uses):
        if report.closed:
            oriented = oriented and report.oriented
            # Only an outward-wound closed shell is an emittable solid: a
            # negative-volume shell alone is a void without an outer and
            # ``extract_closed_components`` drops it.
            if report.oriented and report.signed_volume > 0.0:
                closed += 1
    return boundary, non_manifold, closed, oriented


def _groups_from_flat(
    groups: Sequence[FaceGroup],
    flat: Sequence[tuple[int, Triangle]],
) -> tuple[FaceGroup, ...]:
    """Rebuild ``groups`` from a flat ``(group index, triangle)`` list."""
    grouped: dict[int, list[Triangle]] = defaultdict(list)
    for group_index, triangle in flat:
        grouped[group_index].append(triangle)
    output: list[FaceGroup] = []
    for index, group in enumerate(groups):
        triangles = grouped.get(index)
        if triangles is None:
            output.append(group)
            continue
        new = tuple(triangles)
        output.append(
            group if new == group.triangles else dataclasses.replace(group, triangles=new)
        )
    return tuple(output)


# ---------------------------------------------------------------------------
# Step 1: orientation unification
# ---------------------------------------------------------------------------


def _orient_groups(
    groups: Sequence[FaceGroup],
) -> tuple[tuple[FaceGroup, ...], set[int], int, int]:
    """Return ``(groups, flipped groups, flipped triangles, unorientable patches)``.

    Each patch connected through manifold (2-use) edges is oriented by
    parity.  A patch with a parity conflict is left bit-identical.
    """
    flat = _flat_triangles(groups)
    if not flat:
        return tuple(groups), set(), 0, 0
    uses = _edge_uses(flat)

    adjacency: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for signs in uses.values():
        if len(signs) != 2:
            continue
        (left, left_sign), (right, right_sign) = signs
        # Same direction on the shared edge means one of the two must flip.
        need = 1 if left_sign == right_sign else 0
        adjacency[left].append((right, need))
        adjacency[right].append((left, need))

    parity: list[int | None] = [None] * len(flat)
    flips = [0] * len(flat)
    unorientable = 0
    for start in range(len(flat)):
        if parity[start] is not None:
            continue
        parity[start] = 0
        stack = [start]
        patch: list[int] = []
        conflict = False
        while stack:
            current = stack.pop()
            patch.append(current)
            for neighbour, need in adjacency.get(current, ()):
                expected = parity[current] ^ need
                if parity[neighbour] is None:
                    parity[neighbour] = expected
                    stack.append(neighbour)
                elif parity[neighbour] != expected:
                    conflict = True
        if conflict:
            unorientable += 1
            continue
        for position in patch:
            flips[position] = parity[position] or 0

    if not any(flips):
        # No winding changed: rebuilding every FaceGroup (and paying its
        # validation) would produce value-identical objects.
        return tuple(groups), set(), 0, unorientable
    return (
        _groups_from_flat(groups, _flip(flat, {p for p, flip in enumerate(flips) if flip})),
        {flat[position][0] for position, flip in enumerate(flips) if flip},
        sum(flips),
        unorientable,
    )


def _flip(
    flat: Sequence[tuple[int, Triangle]], positions: set[int]
) -> list[tuple[int, Triangle]]:
    return [
        (group_index, (a, c, b) if position in positions else (a, b, c))
        for position, (group_index, (a, b, c)) in enumerate(flat)
    ]


def _turn_shells_outward(
    vertices: Sequence[Point], groups: Sequence[FaceGroup], unified: set[int]
) -> tuple[tuple[FaceGroup, ...], int]:
    """Return ``(groups, flipped_triangles)`` with every closed shell outward.

    A closed component with a negative signed volume is flipped whole (the
    emitter drops negative-volume voids without an outer).  A cavity keeps
    the inward winding of the file (ADR-0012): it lies inside another closed
    component and none of its groups is in ``unified``, the groups that the
    parity step had to flip.
    """
    flat = _flat_triangles(groups)
    closed = [report for report in _component_reports(vertices, flat) if report.closed]
    turned: set[int] = set()
    component_cache: dict[int, tuple[list[Triangle], tuple[Point, Point]]] = {}

    def _component_geometry(index: int) -> tuple[list[Triangle], tuple[Point, Point]]:
        cached = component_cache.get(index)
        if cached is None:
            triangles = [flat[position][1] for position in closed[index].positions]
            bounds = _bbox(
                vertices, [corner for triangle in triangles for corner in triangle]
            )
            cached = (triangles, bounds)
            component_cache[index] = cached
        return cached

    for index, report in enumerate(closed):
        if report.signed_volume >= 0.0:
            continue
        if report.oriented and unified.isdisjoint(
            flat[position][0] for position in report.positions
        ):
            inner_triangles: list[Triangle] | None = None
            inner_bbox: tuple[Point, Point] | None = None
            contained = False
            for other_index, other in enumerate(closed):
                if (
                    other is report
                    or not other.oriented
                    or abs(other.signed_volume) <= 1e-12
                ):
                    continue
                if inner_triangles is None or inner_bbox is None:
                    inner_triangles, inner_bbox = _component_geometry(index)
                other_triangles, other_bbox = _component_geometry(other_index)
                if not _bbox_strictly_contains(
                    other_bbox[0], other_bbox[1], inner_bbox[0], inner_bbox[1]
                ):
                    continue
                if _shell_contains(
                    vertices,
                    other_triangles,
                    inner_triangles,
                    report.signed_volume,
                    outer_bbox=other_bbox,
                    inner_bbox=inner_bbox,
                ):
                    contained = True
                    break
            if contained:
                continue
        turned.update(report.positions)
    if not turned:
        return tuple(groups), 0
    return _groups_from_flat(groups, _flip(flat, turned)), len(turned)


# ---------------------------------------------------------------------------
# Step 3: T-junction resolution
# ---------------------------------------------------------------------------


def _split_triangle(
    triangle: Triangle, a: int, b: int, vertex: int
) -> tuple[Triangle, Triangle] | None:
    """Split ``triangle`` along its directed edge ``(a, b)`` at ``vertex``."""
    x, y, z = triangle
    for start, end, other in ((x, y, z), (y, z, x), (z, x, y)):
        if start == a and end == b:
            return (a, vertex, other), (vertex, b, other)
        if start == b and end == a:
            return (b, vertex, other), (vertex, a, other)
    return None


def _triangle_area2(vertices: Sequence[Point], triangle: Triangle) -> float:
    a, b, c = triangle
    pa, pb, pc = vertices[a], vertices[b], vertices[c]
    u = (pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2])
    v = (pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2])
    cross = (
        u[1] * v[2] - u[2] * v[1],
        u[2] * v[0] - u[0] * v[2],
        u[0] * v[1] - u[1] * v[0],
    )
    return 0.5 * math.sqrt(
        cross[0] * cross[0] + cross[1] * cross[1] + cross[2] * cross[2]
    )


def _distance_point_segment(
    point: Point, start: Point, end: Point
) -> tuple[float, float]:
    """Return ``(distance, parameter)`` of the closest point on the segment."""
    direction = (end[0] - start[0], end[1] - start[1], end[2] - start[2])
    length_sq = (
        direction[0] * direction[0]
        + direction[1] * direction[1]
        + direction[2] * direction[2]
    )
    if length_sq <= _EPS:
        return (
            math.dist(point, start),
            0.0,
        )
    offset = (point[0] - start[0], point[1] - start[1], point[2] - start[2])
    parameter = (
        offset[0] * direction[0]
        + offset[1] * direction[1]
        + offset[2] * direction[2]
    ) / length_sq
    parameter = min(1.0, max(0.0, parameter))
    closest = (
        start[0] + direction[0] * parameter,
        start[1] + direction[1] * parameter,
        start[2] + direction[2] * parameter,
    )
    return math.dist(point, closest), parameter


def _resolve_t_junctions(
    vertices: Sequence[Point],
    groups: Sequence[FaceGroup],
    tol_mm: float,
    *,
    max_splits: int = 64,
) -> tuple[tuple[FaceGroup, ...], int]:
    """Split boundary edges that carry another boundary vertex.

    Only boundary edges are candidates and only existing boundary
    vertices are used, so the repaired surface has exactly the input
    geometry.  A spatial grid keeps the search linear in the boundary
    size instead of quadratic; every split is validated (two
    non-degenerate triangles) and a split that adds a non-manifold edge
    or raises the boundary count is never applied.

    The flat triangle list, per-edge use counts, open-edge set,
    edge-to-triangle index, active boundary vertex grid, and candidate
    min-heap are all maintained incrementally: one split only touches
    the triangles carrying the chosen edge and the edges whose boundary
    status changes, avoiding per-split full-mesh scans and ``list.insert``
    shifts.  The accepted splits and output triangle order are identical
    to the rebuild-based formulation.
    """
    if tol_mm <= 0.0 or max_splits <= 0:
        return tuple(groups), 0
    initial_flat = _flat_triangles(groups)
    if not initial_flat:
        return tuple(groups), 0
    flat: list[tuple[int, Triangle] | None] = list(initial_flat)
    initial_len = len(flat)
    counts: dict[Edge, int] = {}
    edge_triangles: dict[Edge, int] = {}
    for position, (_group, (a, b, c)) in enumerate(initial_flat):
        for start, end in ((a, b), (b, c), (c, a)):
            edge = (start, end) if start <= end else (end, start)
            prev = counts.get(edge, 0)
            if prev == 0:
                counts[edge] = 1
                edge_triangles[edge] = position
            else:
                counts[edge] = prev + 1
                if prev == 1:
                    edge_triangles.pop(edge, None)
    boundary_edges: set[Edge] = set(edge_triangles)
    boundary_count = len(boundary_edges)
    non_manifold_count = sum(1 for value in counts.values() if value > 2)
    vertex_boundary_degree: dict[int, int] = {}
    for u, v in boundary_edges:
        vertex_boundary_degree[u] = vertex_boundary_degree.get(u, 0) + 1
        if v != u:
            vertex_boundary_degree[v] = vertex_boundary_degree.get(v, 0) + 1
    if not boundary_edges or len(vertex_boundary_degree) < 3:
        return tuple(groups), 0

    xs = [vertices[index][0] for index in vertex_boundary_degree]
    ys = [vertices[index][1] for index in vertex_boundary_degree]
    zs = [vertices[index][2] for index in vertex_boundary_degree]
    diagonal = math.dist(
        (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))
    )
    cell = max(tol_mm * 4.0, diagonal / 512.0, 1e-9)
    offsets = tuple(
        (dx, dy, dz)
        for dx in (-1, 0, 1)
        for dy in (-1, 0, 1)
        for dz in (-1, 0, 1)
    )

    def _vertex_cell(vertex: int) -> tuple[int, int, int]:
        point = vertices[vertex]
        return (
            math.floor(point[0] / cell),
            math.floor(point[1] / cell),
            math.floor(point[2] / cell),
        )

    vertex_grid: dict[tuple[int, int, int], set[int]] = defaultdict(set)
    for vertex in vertex_boundary_degree:
        vertex_grid[_vertex_cell(vertex)].add(vertex)

    def _add_boundary_edge_vertices(edge: Edge) -> None:
        u, v = edge
        deg_u = vertex_boundary_degree.get(u, 0)
        if deg_u == 0:
            vertex_grid[_vertex_cell(u)].add(u)
        vertex_boundary_degree[u] = deg_u + 1
        if v != u:
            deg_v = vertex_boundary_degree.get(v, 0)
            if deg_v == 0:
                vertex_grid[_vertex_cell(v)].add(v)
            vertex_boundary_degree[v] = deg_v + 1

    def _remove_boundary_edge_vertices(edge: Edge) -> None:
        u, v = edge
        deg_u = vertex_boundary_degree.get(u, 0)
        if deg_u <= 1:
            vertex_boundary_degree.pop(u, None)
            u_cell = _vertex_cell(u)
            bucket = vertex_grid.get(u_cell)
            if bucket is not None:
                bucket.discard(u)
                if not bucket:
                    del vertex_grid[u_cell]
        else:
            vertex_boundary_degree[u] = deg_u - 1
        if v != u:
            deg_v = vertex_boundary_degree.get(v, 0)
            if deg_v <= 1:
                vertex_boundary_degree.pop(v, None)
                v_cell = _vertex_cell(v)
                bucket = vertex_grid.get(v_cell)
                if bucket is not None:
                    bucket.discard(v)
                    if not bucket:
                        del vertex_grid[v_cell]
            else:
                vertex_boundary_degree[v] = deg_v - 1

    candidates: list[tuple[float, int, Edge]] = []

    def _push_edge_candidates(edge: Edge) -> None:
        start, end = vertices[edge[0]], vertices[edge[1]]
        edge_length = math.dist(start, end)
        if edge_length <= _EPS:
            return
        margin = tol_mm / edge_length
        steps = max(1, int(math.ceil(edge_length / cell)))
        visited_cells: set[tuple[int, int, int]] = set()
        for step in range(steps + 1):
            fraction = step / steps
            sample = (
                start[0] + (end[0] - start[0]) * fraction,
                start[1] + (end[1] - start[1]) * fraction,
                start[2] + (end[2] - start[2]) * fraction,
            )
            base_x = math.floor(sample[0] / cell)
            base_y = math.floor(sample[1] / cell)
            base_z = math.floor(sample[2] / cell)
            for dx, dy, dz in offsets:
                cell_key = (base_x + dx, base_y + dy, base_z + dz)
                if cell_key in visited_cells:
                    continue
                visited_cells.add(cell_key)
                bucket = vertex_grid.get(cell_key)
                if not bucket:
                    continue
                for vertex in bucket:
                    if vertex in edge:
                        continue
                    distance, parameter = _distance_point_segment(
                        vertices[vertex], start, end
                    )
                    if distance > tol_mm:
                        continue
                    if parameter <= margin or parameter >= 1.0 - margin:
                        continue
                    heapq.heappush(candidates, (distance, vertex, edge))

    for edge in boundary_edges:
        _push_edge_candidates(edge)

    split_children: dict[int, tuple[int, int]] = {}
    splits = 0
    for _ in range(max_splits):
        if not boundary_edges or len(vertex_boundary_degree) < 3:
            break
        best: tuple[float, int, Edge] | None = None
        while candidates:
            candidate = heapq.heappop(candidates)
            _cand_distance, cand_vertex, cand_edge = candidate
            if cand_edge not in boundary_edges:
                continue
            if vertex_boundary_degree.get(cand_vertex, 0) <= 0:
                continue
            best = candidate
            break
        if best is None:
            break
        _distance, vertex, edge = best
        pending: list[tuple[int, Triangle, Triangle]] = []
        position = edge_triangles.get(edge)
        if position is not None:
            entry = flat[position]
            if entry is not None:
                _group_index, triangle = entry
                if edge[0] in triangle and edge[1] in triangle:
                    split = _split_triangle(triangle, edge[0], edge[1], vertex)
                    if split is not None:
                        first, second = split
                        if (
                            _triangle_area2(vertices, first) > _EPS
                            and _triangle_area2(vertices, second) > _EPS
                        ):
                            pending.append((position, first, second))
        if not pending:
            break
        # Predicted edge-use deltas of every pending split; the post-check
        # is the same "boundary and non-manifold must not grow" rule.
        delta: dict[Edge, int] = {}
        for position, first, second in pending:
            entry = flat[position]
            assert entry is not None
            old = entry[1]
            for triangle, change in ((old, -1), (first, 1), (second, 1)):
                for start, end in (
                    (triangle[0], triangle[1]),
                    (triangle[1], triangle[2]),
                    (triangle[2], triangle[0]),
                ):
                    key = (start, end) if start <= end else (end, start)
                    delta[key] = delta.get(key, 0) + change
        after_boundary = boundary_count
        after_non_manifold = non_manifold_count
        for key, change in delta.items():
            before_value = counts.get(key, 0)
            after_value = before_value + change
            if before_value == 1:
                after_boundary -= 1
            if before_value > 2:
                after_non_manifold -= 1
            if after_value == 1:
                after_boundary += 1
            if after_value > 2:
                after_non_manifold += 1
        if after_non_manifold > non_manifold_count:
            break
        if after_boundary > boundary_count:
            break
        newly_open_edges: list[Edge] = []
        for key, change in delta.items():
            if change == 0:
                continue
            before_value = counts.get(key, 0)
            after_value = before_value + change
            if after_value == 0:
                counts.pop(key, None)
            else:
                counts[key] = after_value
            if before_value == 1 and after_value != 1:
                boundary_edges.discard(key)
                _remove_boundary_edge_vertices(key)
            elif before_value != 1 and after_value == 1:
                boundary_edges.add(key)
                _add_boundary_edge_vertices(key)
                newly_open_edges.append(key)
        for position, first, second in pending:
            entry = flat[position]
            assert entry is not None
            group_index, old = entry
            flat[position] = None
            for start, end in (
                (old[0], old[1]),
                (old[1], old[2]),
                (old[2], old[0]),
            ):
                key = (start, end) if start <= end else (end, start)
                if edge_triangles.get(key) == position:
                    del edge_triangles[key]
            first_index = len(flat)
            flat.append((group_index, first))
            second_index = len(flat)
            flat.append((group_index, second))
            split_children[position] = (first_index, second_index)
            for tri_index, tri in ((first_index, first), (second_index, second)):
                for start, end in (
                    (tri[0], tri[1]),
                    (tri[1], tri[2]),
                    (tri[2], tri[0]),
                ):
                    key = (start, end) if start <= end else (end, start)
                    if counts.get(key, 0) == 1:
                        edge_triangles[key] = tri_index
                    else:
                        edge_triangles.pop(key, None)
        for new_edge in newly_open_edges:
            _push_edge_candidates(new_edge)
        boundary_count = after_boundary
        non_manifold_count = after_non_manifold
        splits += 1
    if not splits:
        return tuple(groups), 0
    grouped: dict[int, list[Triangle]] = defaultdict(list)
    for root in range(initial_len):
        if root not in split_children:
            entry = flat[root]
            if entry is not None:
                grouped[entry[0]].append(entry[1])
            continue
        stack = [root]
        while stack:
            idx = stack.pop()
            children = split_children.get(idx)
            if children is not None:
                stack.append(children[1])
                stack.append(children[0])
            else:
                entry = flat[idx]
                if entry is not None:
                    grouped[entry[0]].append(entry[1])
    output: list[FaceGroup] = []
    for group_index, group in enumerate(groups):
        new = grouped.get(group_index)
        if new is None:
            output.append(group)
            continue
        triangles = tuple(new)
        if triangles == group.triangles:
            output.append(group)
        else:
            output.append(dataclasses.replace(group, triangles=triangles))
    return tuple(output), splits


# ---------------------------------------------------------------------------
# Step 4: bounded boundary snap (opt-in, dyn-62)
# ---------------------------------------------------------------------------


def _closed_triangle_multiset(
    vertices: Sequence[Point], flat: Sequence[tuple[int, Triangle]]
) -> dict[Triangle, int]:
    """Multiset of triangles that belong to closed components."""
    multiset: dict[Triangle, int] = {}
    for report in _component_reports(vertices, flat):
        if not report.closed:
            continue
        for position in report.positions:
            triangle = flat[position][1]
            multiset[triangle] = multiset.get(triangle, 0) + 1
    return multiset


def _multiset_contains(
    superset: dict[Triangle, int], subset: dict[Triangle, int]
) -> bool:
    """Whether every element of ``subset`` is present in ``superset``."""
    return all(superset.get(triangle, 0) >= count for triangle, count in subset.items())


def _outward_flat(
    vertices: Sequence[Point],
    flat: Sequence[tuple[int, Triangle]],
    protected: dict[Triangle, int],
) -> list[tuple[int, Triangle]]:
    """Flip closed components with a negative signed volume outward.

    Components whose triangles are all in ``protected`` (the ones that
    were already closed before the snap) are never flipped: an
    already-closed component is frozen.
    """
    uses = _edge_uses(flat)
    positions = _components(flat)
    flips: set[int] = set()
    for report in _component_reports(
        vertices, flat, uses=uses, positions=positions
    ):
        if not report.closed or report.signed_volume >= 0.0:
            continue
        component_counts: dict[Triangle, int] = {}
        for position in report.positions:
            triangle = flat[position][1]
            component_counts[triangle] = component_counts.get(triangle, 0) + 1
        if all(
            protected.get(triangle, 0) >= count
            for triangle, count in component_counts.items()
        ):
            continue
        flips.update(report.positions)
    if not flips:
        return list(flat)
    output = list(flat)
    for position in flips:
        group_index, (a, b, c) = output[position]
        output[position] = (group_index, (a, c, b))
    return output


def _snap_accepts(
    vertices: Sequence[Point],
    before_groups: Sequence[FaceGroup],
    closed_before: dict[Triangle, int],
    after_flat: Sequence[tuple[int, Triangle]],
) -> bool:
    """Whether one snap candidate is a clean, complete repair.

    Accept only when no new non-manifold edge appeared, the closed-shell
    count strictly grew, every component of the part is now closed,
    consistently wound and outward with a non-zero volume, and every
    triangle of a previously closed component is still present
    bit-identically (a snap never touches an already-closed component).
    """
    before_flat = _flat_triangles(before_groups)
    before_uses = _edge_uses(before_flat)
    _boundary_before, _non_manifold_before, closed_before_count, _ = _stats(
        vertices, before_flat
    )
    after_uses = _edge_uses(after_flat)
    _boundary_after, _non_manifold_after, closed_after, oriented_after = _stats(
        vertices, after_flat
    )
    non_manifold_before = {
        edge for edge, signs in before_uses.items() if len(signs) > 2
    }
    non_manifold_after = {
        edge for edge, signs in after_uses.items() if len(signs) > 2
    }
    if not non_manifold_after <= non_manifold_before:
        return False
    if closed_after <= closed_before_count or not oriented_after:
        return False
    if not _multiset_contains(
        _closed_triangle_multiset(vertices, after_flat), closed_before
    ):
        return False
    for report in _component_reports(vertices, after_flat):
        if (
            not report.closed
            or not report.oriented
            or report.signed_volume <= 0.0
        ):
            return False
    return True


def _snap_open_components(
    vertices: Sequence[Point],
    groups: Sequence[FaceGroup],
    tol_mm: float,
    *,
    max_splits: int = 64,
) -> tuple[tuple[FaceGroup, ...], int, int]:
    """One strictly bounded snap pass over open boundary seams (dyn-62).

    The pass merges boundary vertices of open components that lie within
    ``tol_mm`` of each other (never a vertex of a closed component, and
    never farther than ``tol_mm`` because clusters are no-chaining), then
    resolves the T-junctions the merge exposes and flips a newly closed
    component outward when needed.  It keeps the result only when the
    whole part becomes closed, manifold, consistently wound and outward
    with a non-zero volume per component; anything else reverts every
    change of this pass.  ``tol_mm`` outside ``(0, SNAP_MAX_TOL_MM]``
    disables it.  Returns ``(groups, merged vertices, T-junction splits)``.
    """
    if not math.isfinite(tol_mm) or not (0.0 < tol_mm <= SNAP_MAX_TOL_MM):
        return tuple(groups), 0, 0
    flat = _flat_triangles(groups)
    if not flat:
        return tuple(groups), 0, 0
    clusters = snap_boundary_clusters(vertices, groups, tol_mm=tol_mm)
    if not clusters:
        return tuple(groups), 0, 0
    remap: dict[int, int] = {}
    for cluster in clusters:
        representative = min(cluster)
        for member in cluster:
            if member != representative:
                remap[member] = representative
    if not remap:
        return tuple(groups), 0, 0
    merged_flat: list[tuple[int, Triangle]] = []
    for group_index, (a, b, c) in flat:
        triangle = (remap.get(a, a), remap.get(b, b), remap.get(c, c))
        if len(set(triangle)) != 3:
            # A collapsed triangle is never a clean repair: revert.
            return tuple(groups), 0, 0
        if _triangle_area2(vertices, triangle) <= _EPS:
            return tuple(groups), 0, 0
        merged_flat.append((group_index, triangle))
    merged_groups = _groups_from_flat(groups, merged_flat)
    snapped, splits = _resolve_t_junctions(
        vertices, merged_groups, tol_mm, max_splits=max_splits
    )
    closed_before = _closed_triangle_multiset(vertices, flat)
    candidate_flat = _outward_flat(
        vertices, _flat_triangles(snapped), closed_before
    )
    if not _snap_accepts(vertices, groups, closed_before, candidate_flat):
        return tuple(groups), 0, 0
    return _groups_from_flat(snapped, candidate_flat), len(remap), splits


def _bridge_accepts(
    vertices: Sequence[Point],
    before_groups: Sequence[FaceGroup],
    closed_before: dict[Triangle, int],
    after_flat: Sequence[tuple[int, Triangle]],
    bridged_reps: set[int],
) -> bool:
    """Whether a midpoint seam-bridge candidate cleanly closes affected components.

    Every previously closed component must survive bit-identically (preserving
    ADR-0012 cavity winding), no new non-manifold edge may appear, and every
    component touched by a bridged vertex must become closed, edge- and
    vertex-manifold, consistently wound, and positively oriented.
    """
    before_flat = _flat_triangles(before_groups)
    before_uses = _edge_uses(before_flat)
    _boundary_before, _non_manifold_before, closed_before_count, _ = _stats(
        vertices, before_flat
    )
    after_uses = _edge_uses(after_flat)
    _boundary_after, _non_manifold_after, closed_after, _oriented_after = _stats(
        vertices, after_flat
    )
    non_manifold_before = {
        edge for edge, signs in before_uses.items() if len(signs) > 2
    }
    non_manifold_after = {
        edge for edge, signs in after_uses.items() if len(signs) > 2
    }
    if not non_manifold_after <= non_manifold_before:
        return False
    if closed_after <= closed_before_count:
        return False
    if not _multiset_contains(
        _closed_triangle_multiset(vertices, after_flat), closed_before
    ):
        return False
    after_corners = [triangle for _group, triangle in after_flat]
    incidence = _vertex_incidence(after_corners)
    affected_seen = False
    for report in _component_reports(vertices, after_flat, uses=after_uses):
        comp_vertices = {
            corner
            for position in report.positions
            for corner in after_flat[position][1]
        }
        touched = comp_vertices & bridged_reps
        if not touched:
            continue
        affected_seen = True
        if (
            not report.closed
            or not report.oriented
            or report.signed_volume <= 0.0
        ):
            return False
        for vertex in touched:
            if _vertex_fan_count(vertex, after_corners, incidence.get(vertex, ())) > 1:
                return False
    return affected_seen


def _bridge_open_seams(
    vertices: Sequence[Point],
    groups: Sequence[FaceGroup],
    tol_mm: float,
    *,
    max_splits: int = 64,
) -> tuple[tuple[Point, ...], tuple[FaceGroup, ...], int, int]:
    """One opt-in midpoint seam-bridging pass for cracks up to ``2 * SNAP_MAX_TOL_MM``.

    Each clustered boundary vertex moves by at most ``SNAP_MAX_TOL_MM``
    (``1e-3 mm``) toward its cluster midpoint.  Reverts the whole pass unless
    every affected component becomes closed, manifold, and positively oriented
    with no collapsed or degenerate triangles.
    """
    if not math.isfinite(tol_mm) or not (0.0 < tol_mm <= 2.0 * SNAP_MAX_TOL_MM):
        return tuple(vertices), tuple(groups), 0, 0
    flat = _flat_triangles(groups)
    if not flat:
        return tuple(vertices), tuple(groups), 0, 0
    clusters = midpoint_bridge_clusters(vertices, groups, max_gap_mm=tol_mm)
    if not clusters:
        return tuple(vertices), tuple(groups), 0, 0
    new_vertices = list(vertices)
    remap: dict[int, int] = {}
    bridged_reps: set[int] = set()
    moved = 0
    for cluster, mid in clusters:
        representative = min(cluster)
        bridged_reps.add(representative)
        new_vertices[representative] = mid
        moved += len(cluster)
        for member in cluster:
            if member != representative:
                remap[member] = representative
    if not remap:
        return tuple(vertices), tuple(groups), 0, 0
    merged_flat: list[tuple[int, Triangle]] = []
    for group_index, (a, b, c) in flat:
        triangle = (remap.get(a, a), remap.get(b, b), remap.get(c, c))
        if len(set(triangle)) != 3:
            return tuple(vertices), tuple(groups), 0, 0
        if _triangle_area2(new_vertices, triangle) <= _EPS:
            return tuple(vertices), tuple(groups), 0, 0
        merged_flat.append((group_index, triangle))
    merged_groups = _groups_from_flat(groups, merged_flat)
    bridged, splits = _resolve_t_junctions(
        new_vertices, merged_groups, min(tol_mm, SNAP_MAX_TOL_MM), max_splits=max_splits
    )
    closed_before = _closed_triangle_multiset(vertices, flat)
    candidate_flat = _outward_flat(
        new_vertices, _flat_triangles(bridged), closed_before
    )
    if not _bridge_accepts(
        new_vertices, groups, closed_before, candidate_flat, bridged_reps
    ):
        return tuple(vertices), tuple(groups), 0, 0
    return (
        tuple(new_vertices),
        _groups_from_flat(bridged, candidate_flat),
        moved,
        splits,
    )


def _is_flat_component(
    vertices: Sequence[Point],
    triangles: Sequence[Triangle],
    tol_mm: float,
) -> bool:
    """True when every vertex of ``triangles`` lies in one plane within tolerance."""
    if not triangles:
        return True
    best = 0.0
    normal: Point | None = None
    origin: Point | None = None
    for a, b, c in triangles:
        pa, pb, pc = vertices[a], vertices[b], vertices[c]
        u = (pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2])
        v = (pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2])
        nx = u[1] * v[2] - u[2] * v[1]
        ny = u[2] * v[0] - u[0] * v[2]
        nz = u[0] * v[1] - u[1] * v[0]
        size = math.sqrt(nx * nx + ny * ny + nz * nz)
        if size > best:
            best = size
            normal = (nx / size, ny / size, nz / size)
            origin = pa
    if normal is None or origin is None:
        return True
    planar_tol = max(tol_mm, _PLANARITY_REL_TOL * _diagonal(vertices, triangles))
    corners = {index for triangle in triangles for index in triangle}
    return all(
        abs(
            normal[0] * (vertices[q][0] - origin[0])
            + normal[1] * (vertices[q][1] - origin[1])
            + normal[2] * (vertices[q][2] - origin[2])
        )
        <= planar_tol
        for q in corners
    )


def _extract_open_loops(triangles: Sequence[Triangle]) -> list[list[int]]:
    """Simple cycles of open boundary edges, splitting at pinch vertices."""
    uses: dict[Edge, int] = defaultdict(int)
    directed: set[tuple[int, int]] = set()
    for a, b, c in triangles:
        for start, end in ((a, b), (b, c), (c, a)):
            uses[edge_key(start, end)] += 1
            directed.add((start, end))
    neighbours: dict[int, list[int]] = defaultdict(list)
    for start, end in sorted(directed):
        if uses[edge_key(start, end)] == 1:
            neighbours[start].append(end)
            neighbours[end].append(start)
    loops: list[list[int]] = []
    for start in list(neighbours):
        while neighbours[start]:
            path = [start]
            position = {start: 0}
            while neighbours[path[-1]]:
                here = path[-1]
                step = neighbours[here].pop()
                neighbours[step].remove(here)
                if step in position:
                    cut = position[step]
                    loops.append(path[cut:])
                    for vertex in path[cut + 1 :]:
                        del position[vertex]
                    del path[cut + 1 :]
                else:
                    position[step] = len(path)
                    path.append(step)
    return loops


def diagnose_open_components(
    vertices: Sequence[tuple[float, float, float]],
    face_groups: Sequence[FaceGroup],
    *,
    tol_mm: float = 1e-4,
) -> dict[str, int]:
    """Structured closure diagnostics for refusal metadata.

    Counts open components, flat (zero-thickness planar) open components,
    closed components, planar boundary loops, and non-planar boundary loops.
    """
    points: tuple[Point, ...] = tuple(
        (float(vertex[0]), float(vertex[1]), float(vertex[2])) for vertex in vertices
    )
    flat = _flat_triangles(face_groups)
    if not flat:
        return {
            "open_components": 0,
            "flat_components": 0,
            "closed_components": 0,
            "planar_loops": 0,
            "non_planar_loops": 0,
        }
    open_components = 0
    flat_components = 0
    closed_components = 0
    planar_loops = 0
    non_planar_loops = 0
    for report in _component_reports(points, flat):
        if report.closed and report.oriented and abs(report.signed_volume) > _EPS:
            closed_components += 1
            continue
        local_flat = [flat[position] for position in report.positions]
        local_tris = [triangle for _group, triangle in local_flat]
        # A volume with no open edge that is still not a solid (non-manifold,
        # mis-wound) counts as open, so it is never mistaken for a sheet.
        if report.boundary_edges == 0 and _is_flat_component(points, local_tris, tol_mm):
            continue
        open_components += 1
        planar_tol = max(tol_mm, _PLANARITY_REL_TOL * _diagonal(points, local_tris))
        if _is_flat_component(points, local_tris, tol_mm):
            flat_components += 1
        directed = _directed_boundary(local_flat)
        loops = _loops_from_directed(directed) if directed is not None else None
        if loops is None:
            loops = _extract_open_loops(local_tris)
        for loop in loops:
            fit = _plane_fit([points[index] for index in loop])
            if fit is not None and fit[2] <= planar_tol:
                planar_loops += 1
            else:
                non_planar_loops += 1
    return {
        "open_components": open_components,
        "flat_components": flat_components,
        "closed_components": closed_components,
        "planar_loops": planar_loops,
        "non_planar_loops": non_planar_loops,
    }


# ---------------------------------------------------------------------------
# Step 5: planar caps
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class PlanarCap:
    """One reported planar cap added by :func:`close_shells`.

    ``loop_vertex_count`` is the polyline size, ``triangle_count`` the
    triangulation size, ``area_mm2`` the cap area and ``volume_mm3`` the
    signed volume of the component *after* capping (the honesty check:
    a zero-thickness sheet caps to ``|volume| ~ 0`` and is rejected).
    """

    loop_vertex_count: int
    triangle_count: int
    area_mm2: float
    volume_mm3: float
    plane_normal: Point
    plane_offset: float
    face_id: int | None = None
    solid_index: int | None = None


def _diagonal(vertices: Sequence[Point], triangles: Sequence[Triangle]) -> float:
    """Diagonal of the bounding box."""
    corners = [vertices[corner] for triangle in triangles for corner in triangle]
    return math.dist(
        [min(point[k] for point in corners) for k in range(3)],
        [max(point[k] for point in corners) for k in range(3)],
    )


def _reach(*boxes: tuple[Point, Point]) -> float:
    """What the float32 step of the boxes grows with.

    The step grows with the coordinate, so a small part far from the origin has
    a larger one than its size says (#1293).
    """
    far = max(abs(value) for box in boxes for corner in box for value in corner)
    return max(far, *(math.dist(*box) for box in boxes))


def _box_within(
    inner: tuple[Point, Point], outer: tuple[Point, Point], tol_mm: float
) -> bool:
    return all(
        inner[0][k] >= outer[0][k] - tol_mm and inner[1][k] <= outer[1][k] + tol_mm
        for k in range(3)
    )


def _directed_boundary(
    flat: Sequence[tuple[int, Triangle]],
) -> list[tuple[int, int]] | None:
    """Directed boundary half-edges, or ``None`` when the boundary is dirty.

    A clean boundary has exactly one outgoing and one incoming half-edge
    per vertex, i.e. it decomposes into simple loops.
    """
    uses = _edge_uses(flat)
    directed: list[tuple[int, int]] = []
    outgoing: dict[int, int] = defaultdict(int)
    incoming: dict[int, int] = defaultdict(int)
    for edge, signs in uses.items():
        if len(signs) != 1:
            continue
        position, _sign = signs[0]
        a, b, c = flat[position][1]
        pairs = {
            edge_key(a, b): (a, b),
            edge_key(b, c): (b, c),
            edge_key(c, a): (c, a),
        }
        start, end = pairs[edge]
        directed.append((start, end))
        outgoing[start] += 1
        incoming[end] += 1
        if outgoing[start] > 1 or incoming[end] > 1:
            return None
    vertices = {corner for edge in directed for corner in edge}
    if any(outgoing[v] != 1 or incoming[v] != 1 for v in vertices):
        return None
    return directed


def _loops_from_directed(directed: Sequence[tuple[int, int]]) -> list[list[int]] | None:
    successor = {start: end for start, end in directed}
    if len(successor) != len(directed):
        return None
    loops: list[list[int]] = []
    seen: set[int] = set()
    for start in successor:
        if start in seen:
            continue
        loop = [start]
        seen.add(start)
        current = successor[start]
        while current != start:
            if current in seen or current not in successor:
                return None
            seen.add(current)
            loop.append(current)
            current = successor[current]
        if len(loop) < 3:
            return None
        loops.append(loop)
    return loops


def _plane_fit(points: Sequence[Point]) -> tuple[Point, float, float] | None:
    """Newell normal, offset and maximum deviation of a polyline."""
    normal = [0.0, 0.0, 0.0]
    count = len(points)
    for index in range(count):
        current = points[index]
        following = points[(index + 1) % count]
        normal[0] += (current[1] - following[1]) * (current[2] + following[2])
        normal[1] += (current[2] - following[2]) * (current[0] + following[0])
        normal[2] += (current[0] - following[0]) * (current[1] + following[1])
    length = math.sqrt(normal[0] ** 2 + normal[1] ** 2 + normal[2] ** 2)
    if length <= _EPS:
        return None
    unit = (normal[0] / length, normal[1] / length, normal[2] / length)
    offset = unit[0] * points[0][0] + unit[1] * points[0][1] + unit[2] * points[0][2]
    deviation = max(
        abs(unit[0] * point[0] + unit[1] * point[1] + unit[2] * point[2] - offset)
        for point in points
    )
    return unit, offset, deviation


def _plane_basis(normal: Point) -> tuple[Point, Point]:
    """Orthonormal in-plane basis ``(u, v)`` for a unit ``normal``."""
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


def _project_polygon(
    points: Sequence[Point], normal: Point
) -> list[tuple[float, float]]:
    u, v = _plane_basis(normal)
    return [
        (
            point[0] * u[0] + point[1] * u[1] + point[2] * u[2],
            point[0] * v[0] + point[1] * v[1] + point[2] * v[2],
        )
        for point in points
    ]


def _cross2(
    a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]
) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _polygon_area2(points: Sequence[tuple[float, float]]) -> float:
    total = 0.0
    for index, current in enumerate(points):
        following = points[(index + 1) % len(points)]
        total += current[0] * following[1] - following[0] * current[1]
    return total / 2.0


def _point_in_triangle(
    point: tuple[float, float],
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
) -> bool:
    d1 = _cross2(a, b, point)
    d2 = _cross2(b, c, point)
    d3 = _cross2(c, a, point)
    return (d1 >= -1e-12 and d2 >= -1e-12 and d3 >= -1e-12) or (
        d1 <= 1e-12 and d2 <= 1e-12 and d3 <= 1e-12
    )


def _point_in_polygon(
    point: tuple[float, float], polygon: Sequence[tuple[float, float]]
) -> bool:
    """Ray-casting point-in-polygon for convex and concave cap outlines."""
    inside = False
    count = len(polygon)
    x, y = point
    for index in range(count):
        x1, y1 = polygon[index]
        x2, y2 = polygon[(index + 1) % count]
        if (y1 > y) != (y2 > y):
            crossing = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if crossing > x:
                inside = not inside
    return inside


def _segments_intersect(
    a: tuple[float, float],
    b: tuple[float, float],
    c: tuple[float, float],
    d: tuple[float, float],
) -> bool:
    def orient(p, q, r):
        value = _cross2(p, q, r)
        if abs(value) <= 1e-12:
            return 0
        return 1 if value > 0 else -1

    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    return o1 != o2 and o3 != o4


def _rings_cross(
    points: Sequence[tuple[float, float]], rings: Iterable[Sequence[int]]
) -> bool:
    """True when two segments of the closed ``rings`` meet, except at a common corner."""
    # In x order, a segment meets only the ones that start before it ends.
    segments = sorted(
        (*sorted((points[a][0], points[b][0])), a, b)
        for ring in rings
        for a, b in zip(ring, (*ring[1:], ring[0]))
    )
    for slot, (_low, high, a, b) in enumerate(segments):
        for low, _high, c, d in itertools.islice(segments, slot + 1, None):
            if low > high + 1e-9:
                break
            if len({a, b, c, d}) == 4 and _segments_intersect(
                points[a], points[b], points[c], points[d]
            ):
                return True
    return False


def _polygon_is_simple(points: Sequence[tuple[float, float]]) -> bool:
    return not _rings_cross(points, [range(len(points))])


def _triangulate_polygon(
    points: Sequence[tuple[float, float]],
    taken: Callable[[int, int], bool] = lambda _a, _b: False,
) -> list[tuple[int, int, int]] | None:
    """Ear-clipping triangulation of a simple polygon (CCW input).

    A diagonal that is ``taken`` is not used: the mesh has that edge already.
    """
    count = len(points)
    if count < 3 or not _polygon_is_simple(points):
        return None
    indices = list(range(count))
    reversed_input = _polygon_area2(points) < 0.0
    if reversed_input:
        indices.reverse()
    triangles: list[tuple[int, int, int]] = []
    guard = 0
    while len(indices) > 3:
        guard += 1
        if guard > 4 * count * count:
            return None
        ear_found = False
        for position in range(len(indices)):
            previous = indices[position - 1]
            current = indices[position]
            following = indices[(position + 1) % len(indices)]
            a, b, c = points[previous], points[current], points[following]
            if _cross2(a, b, c) <= 1e-12 or taken(previous, following):
                continue
            if any(
                _point_in_triangle(points[other], a, b, c)
                for other in indices
                if other not in (previous, current, following)
            ):
                continue
            triangles.append((previous, current, following))
            indices.pop(position)
            ear_found = True
            break
        if not ear_found:
            return None
    triangles.append((indices[0], indices[1], indices[2]))
    if reversed_input:
        # Preserve the caller's winding: the reversed working order was
        # only used to make ear clipping CCW.
        triangles = [(a, c, b) for a, b, c in triangles]
    return triangles


def _bridge_holes(
    points: Sequence[tuple[float, float]], outer: list[int], holes: Sequence[list[int]]
) -> list[int] | None:
    """One outline (CCW ``outer``, CW ``holes``) with a two-way bridge to each hole.

    Every bridge joins two existing corners, so no position is invented.  The
    rightmost corner of the rightmost hole left always sees a corner of the
    outline, so that is the only one to try.
    """
    rings = [outer, *holes]
    segments = [(ring[k - 1], ring[k]) for ring in rings for k in range(len(ring))]
    outline = list(outer)
    for hole in sorted(holes, key=lambda ring: -max(points[i][0] for i in ring)):
        start = max(range(len(hole)), key=lambda k: points[hole[k]])
        b = hole[start]
        for slot in sorted(
            range(len(outline)), key=lambda k: math.dist(points[outline[k]], points[b])
        ):
            a = outline[slot]
            before, after = outline[slot - 1], outline[(slot + 1) % len(outline)]
            # A corner with a bridge is in the outline twice: take the side of the hole.
            left = _cross2(points[before], points[a], points[b]) > 0.0
            right = _cross2(points[a], points[after], points[b]) > 0.0
            convex = _cross2(points[before], points[a], points[after]) > 0.0
            if not (left and right if convex else left or right):
                continue
            if all(
                len({a, b, c, d}) < 4
                or not _segments_intersect(points[a], points[b], points[c], points[d])
                for c, d in segments
            ):
                break
        else:
            return None
        segments.append((a, b))
        outline[slot : slot + 1] = [a, *hole[start:], *hole[: start + 1], a]
    return outline


def _triangulate_with_holes(
    points: Sequence[tuple[float, float]], outer: list[int], holes: Sequence[list[int]]
) -> list[tuple[int, int, int]] | None:
    """Ear clipping of a CCW outline with CW holes; indices into ``points``."""
    outline = _bridge_holes(points, outer, holes)
    if outline is None:
        return None

    def is_convex(slot: int) -> bool:
        i, j, k = outline[slot - 1], outline[slot], outline[(slot + 1) % len(outline)]
        return _cross2(points[i], points[j], points[k]) > 1e-12

    triangles: list[tuple[int, int, int]] = []
    convex = [is_convex(slot) for slot in range(len(outline))]
    slot = 0
    while len(outline) > 3:
        # Only a corner that is not convex can be the first one inside an ear.
        others = {index for index, is_ear in zip(outline, convex) if not is_ear}
        for _turn in outline:
            slot = (slot + 1) % len(outline)
            if not convex[slot]:
                continue
            i, j, k = outline[slot - 1], outline[slot], outline[(slot + 1) % len(outline)]
            if any(
                other not in (i, j, k)
                and _point_in_triangle(points[other], points[i], points[j], points[k])
                for other in others
            ):
                continue
            triangles.append((i, j, k))
            outline.pop(slot)
            convex.pop(slot)
            for near in (slot - 1, slot % len(outline)):
                convex[near] = is_convex(near)
            break
        else:
            return None
    triangles.append((outline[0], outline[1], outline[2]))
    want = sum(_polygon_area2([points[i] for i in ring]) for ring in (outer, *holes))
    got = 0.0
    for triangle in triangles:
        area = _polygon_area2([points[i] for i in triangle])
        if area <= 0.0:
            return None
        got += area
    return triangles if abs(got - want) <= 1e-9 * want else None


def _caps_with_openings(
    vertices: Sequence[Point], flat: Sequence[tuple[int, Triangle]], tol_mm: float
) -> list[tuple[list[Triangle], int, float, Point, float]]:
    """Caps for the planar faces with openings that the mesh does not have.

    When such a face is missing, its outline and the end of each hole wall are
    boundary loops in one plane, in opposite directions: the file winds a hole
    wall inwards. One cap over the outline that leaves the openings free joins
    them. Two caps, one on the other, would turn each hole into a solid (#1204).

    Returns ``(triangles, loop size, area, normal, offset)`` of each cap.
    """
    loops: list[tuple[list[int], Point, float, float]] = []
    sizes: list[float] = []
    for report in _component_reports(vertices, flat):
        if report.closed:
            continue
        directed = _directed_boundary([flat[position] for position in report.positions])
        found = _loops_from_directed(directed) if directed is not None else None
        diagonal = _diagonal(vertices, [flat[position][1] for position in report.positions])
        planar_tol = max(tol_mm, _PLANARITY_REL_TOL * diagonal)
        for loop in found or ():
            fit = _plane_fit([vertices[index] for index in loop])
            if fit is not None and fit[2] <= planar_tol:
                loops.append((loop, fit[0], fit[1], planar_tol))
                polygon = _project_polygon([vertices[index] for index in loop], fit[0])
                sizes.append(abs(_polygon_area2(polygon)))

    boxes = [_bbox(vertices, loop) for loop, *_rest in loops]
    caps: list[tuple[list[Triangle], int, float, Point, float]] = []
    parents: dict[int, int] = {}
    for slot, (loop, normal, offset, planar_tol) in enumerate(loops):
        parent = None
        for other, (around, axis, distance, other_tol) in enumerate(loops):
            limit = max(planar_tol, other_tol)
            # Each outline is larger than its openings, so the walk below ends.
            if sizes[other] <= sizes[slot] or not _box_within(
                boxes[slot], boxes[other], limit
            ):
                continue
            if set(around) & set(loop):
                continue
            if any(
                abs(sum(a * b for a, b in zip(axis, vertices[i])) - distance) > limit
                for i in loop
            ):
                continue
            polygon = _project_polygon([vertices[i] for i in around], axis)
            inside = _project_polygon([vertices[i] for i in loop], axis)
            if (parent is None or sizes[other] < sizes[parent]) and all(
                _point_in_polygon(q, polygon) for q in inside
            ):
                parent = other
        # A small loop can be within the tolerance of a plane that it crosses.
        if (
            parent is not None
            and sum(a * b for a, b in zip(normal, loops[parent][1])) < -_PARALLEL_COSINE
        ):
            parents[slot] = parent
    # Outline, opening, island in the opening, opening in the island, ...
    openings: dict[int, list[int]] = defaultdict(list)
    for slot, parent in parents.items():
        depth, outer = 1, parent
        while outer in parents:
            depth, outer = depth + 1, parents[outer]
        if depth % 2:
            openings[parent].append(slot)
    for parent, inner in openings.items():
        around, axis, distance, _tol = loops[parent]
        # The cap runs against the boundary, so it is CCW about ``-axis``.
        down = (-axis[0], -axis[1], -axis[2])
        rings = [list(reversed(loops[slot][0])) for slot in (parent, *inner)]
        order = [index for ring in rings for index in ring]
        points = _project_polygon([vertices[index] for index in order], down)
        starts = [0]
        for ring in rings:
            starts.append(starts[-1] + len(ring))
        spans = [list(range(a, b)) for a, b in itertools.pairwise(starts)]
        if _rings_cross(points, spans):
            continue
        triangulation = _triangulate_with_holes(points, spans[0], spans[1:])
        if triangulation is None:
            continue
        caps.append(
            (
                [(order[i], order[j], order[k]) for i, j, k in triangulation],
                len(order),
                sum(_polygon_area2([points[i] for i in span]) for span in spans),
                axis,
                distance,
            )
        )
    return caps


def _touches_cap(
    vertices: Sequence[Point],
    triangles: Sequence[Triangle],
    cap: PlanarCap,
    shell: Sequence[Triangle],
    tol_mm: float,
) -> bool:
    """True when another vertex of the shell lies on the cap, outside its openings."""
    own = {corner for triangle in triangles for corner in triangle}
    limit = max(tol_mm, _PLANARITY_REL_TOL * _diagonal(vertices, shell))
    near = [
        index
        for index in {corner for triangle in shell for corner in triangle} - own
        if abs(sum(a * b for a, b in zip(cap.plane_normal, vertices[index])) - cap.plane_offset)
        <= limit
    ]
    return _any_in_cap(vertices, triangles, cap.plane_normal, [vertices[i] for i in near])


def _any_in_cap(
    vertices: Sequence[Point],
    triangles: Sequence[Triangle],
    normal: Point,
    points: Sequence[Point],
) -> bool:
    flat = [_project_polygon([vertices[c] for c in t], normal) for t in triangles if points]
    return any(
        _point_in_polygon(point, triangle)
        for point in _project_polygon(points, normal)
        for triangle in flat
    )


def _point_in_material(
    vertices: Sequence[Point], shell: Sequence[Triangle], volume: float
) -> Point | None:
    """A point just inside the closed shell, also when the solid is thin."""
    a, b, c = max(shell, key=lambda triangle: _triangle_area2(vertices, triangle))
    pa, pb, pc = vertices[a], vertices[b], vertices[c]
    u, v = [q - p for p, q in zip(pa, pb)], [q - p for p, q in zip(pa, pc)]
    normal = (
        u[1] * v[2] - u[2] * v[1],
        u[2] * v[0] - u[0] * v[2],
        u[0] * v[1] - u[1] * v[0],
    )
    length = math.hypot(*normal)
    if length == 0.0:
        return None
    center = [sum(p) / 3.0 for p in zip(pa, pb, pc)]
    for step in (1e-4, 1e-5, 1e-6, 1e-7):
        reach = -math.copysign(step / math.sqrt(length), volume)
        x, y, z = (p + reach * n for p, n in zip(center, normal))
        if _point_inside_shell((x, y, z), vertices, shell):
            return (x, y, z)
    return None


def _pierced_cap(
    vertices: Sequence[Point],
    cap_groups: Sequence[FaceGroup],
    groups: Sequence[FaceGroup],
    caps: Sequence[PlanarCap],
    tol_mm: float,
) -> bool:
    """True when an edge of ``groups`` crosses the inside of one of the caps."""
    edges = {
        edge_key(a, b)
        for _group, triangle in _flat_triangles(groups)
        for a, b in zip(triangle, (*triangle[1:], triangle[0]))
    }
    for group, cap in zip(cap_groups, caps):
        normal, offset = cap.plane_normal, cap.plane_offset
        limit = max(tol_mm, _PLANARITY_REL_TOL * _diagonal(vertices, group.triangles))
        side = [sum(a * b for a, b in zip(normal, point)) - offset for point in vertices]
        crossings = []
        for a, b in edges:
            if min(side[a], side[b]) < -limit and max(side[a], side[b]) > limit:
                part = side[a] / (side[a] - side[b])
                crossings.append(
                    tuple(p + part * (q - p) for p, q in zip(vertices[a], vertices[b]))
                )
        if _any_in_cap(vertices, group.triangles, normal, crossings):
            return True
    return False


def _cap_open_components(
    vertices: Sequence[Point],
    groups: Sequence[FaceGroup],
    tol_mm: float,
    *,
    next_face_id: int,
) -> tuple[tuple[FaceGroup, ...], tuple[PlanarCap, ...]]:
    """Cap every planar boundary loop of every open component.

    A component is capped only when every boundary loop is planar, every
    triangulation succeeds, and the result is a closed, consistently
    oriented component with non-zero signed volume.  A zero-thickness
    sheet caps to ``|volume| ~ 0`` and is rejected.  Multi-loop
    components (boxes missing opposite faces, tubes missing both end
    disks) get one cap per loop; a flat annulus still caps to zero
    volume.  Caps use
    the loop vertices only, so no position is invented.  A loop with the
    ends of hole walls inside it gets one cap with openings first, see
    :func:`_caps_with_openings`.
    """
    flat = _flat_triangles(groups)
    if not flat:
        return tuple(groups), ()
    uses = _edge_uses(flat)
    if not any(len(signs) == 1 for signs in uses.values()):
        return tuple(groups), ()

    original = tuple(groups)
    caps: list[PlanarCap] = []
    opened: list[FaceGroup] = []
    for triangles, loop_count, area, normal, offset in _caps_with_openings(
        vertices, flat, tol_mm
    ):
        opened.append(
            FaceGroup(
                face_id=next_face_id,
                component_id=next_face_id,
                triangles=tuple(triangles),
                provenance="segmented",
            )
        )
        next_face_id += 1
        caps.append(PlanarCap(loop_count, len(triangles), area, 0.0, normal, offset))
    if opened:
        groups = (*groups, *opened)
        flat = _flat_triangles(groups)

    new_flat = [(group_index, triangle) for group_index, triangle in flat]
    cap_groups: list[FaceGroup] = []
    # (loop, normal, offset, component vertices, projected polygon, diagonal)
    cap_checks: list[
        tuple[list[int], Point, float, set[int], list[tuple[float, float]], float]
    ] = []
    for report in _component_reports(vertices, flat):
        if report.closed:
            continue
        local = [(position, flat[position]) for position in report.positions]
        local_flat = [item[1] for item in local]
        directed = _directed_boundary(local_flat)
        if directed is None:
            continue
        loops = _loops_from_directed(directed)
        if not loops:
            continue
        indices = {corner for _group, triangle in local_flat for corner in triangle}
        xs = [vertices[index][0] for index in indices]
        ys = [vertices[index][1] for index in indices]
        zs = [vertices[index][2] for index in indices]
        diagonal = math.dist(
            (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))
        )
        planar_tol = max(tol_mm, _PLANARITY_REL_TOL * diagonal)
        cap_triangles: list[Triangle] = []
        cap_meta: list[tuple[int, int, float, Point, float]] = []
        pending_checks: list[
            tuple[list[int], Point, float, set[int], list[tuple[float, float]], float]
        ] = []
        valid = True
        for loop in loops:
            points = [vertices[index] for index in loop]
            fit = _plane_fit(points)
            if fit is None:
                valid = False
                break
            normal, offset, deviation = fit
            if deviation > planar_tol:
                valid = False
                break
            polygon = list(reversed(loop))
            projected = _project_polygon(
                [vertices[index] for index in polygon], normal
            )
            triangulation = _triangulate_polygon(
                projected,
                lambda i, j: edge_key(polygon[i], polygon[j]) in uses,
            )
            if triangulation is None:
                valid = False
                break
            for i, j, k in triangulation:
                a, b, c = polygon[i], polygon[j], polygon[k]
                if len({a, b, c}) != 3:
                    valid = False
                    break
                cap_triangles.append((a, b, c))
            if not valid:
                break
            cap_meta.append(
                (len(loop), len(triangulation), abs(_polygon_area2(projected)), normal, offset)
            )
            pending_checks.append(
                (loop, normal, offset, indices, projected, diagonal)
            )
        if not valid or not cap_triangles:
            continue

        component_triangles = [triangle for _group, triangle in local_flat]
        capped = component_triangles + cap_triangles
        capped_uses: dict[Edge, list[int]] = defaultdict(list)
        for a, b, c in capped:
            for start, end in ((a, b), (b, c), (c, a)):
                capped_uses[edge_key(start, end)].append(1 if start < end else -1)
        if any(
            len(signs) != 2 or signs[0] == signs[1]
            for signs in capped_uses.values()
        ):
            continue
        volume = signed_volume(vertices, capped)
        volume_eps = 1e-9 * max(1.0, diagonal) ** 3
        if abs(volume) <= volume_eps:
            continue
        # Volume sanity: a cap over a sheet encloses ~zero volume relative
        # to its area; the measured exact caps are far above the ratio.
        cap_area = sum(meta[2] for meta in cap_meta)
        if cap_area > 0.0 and abs(volume) <= _MIN_CAP_VOLUME_RATIO * cap_area**1.5:
            continue
        final = capped
        if volume < 0.0:
            final = [(a, c, b) for a, b, c in capped]
            volume = -volume

        # Write the component triangles back (possibly flipped) and append
        # one fresh group per cap.
        original_count = len(component_triangles)
        for offset_index, (position, _old) in enumerate(local):
            new_flat[position] = (new_flat[position][0], final[offset_index])
        start = original_count
        for meta, loop in zip(cap_meta, loops):
            loop_count, triangle_count = meta[0], meta[1]
            triangles = tuple(final[start : start + triangle_count])
            start += triangle_count
            cap_groups.append(
                FaceGroup(
                    face_id=next_face_id,
                    component_id=next_face_id,
                    triangles=triangles,
                    provenance="segmented",
                )
            )
            next_face_id += 1
            caps.append(
                PlanarCap(
                    loop_vertex_count=loop_count,
                    triangle_count=triangle_count,
                    area_mm2=meta[2],
                    volume_mm3=volume,
                    plane_normal=meta[3],
                    plane_offset=meta[4],
                )
            )
        cap_checks.extend(pending_checks)

    if not caps:
        return original, ()
    grouped: dict[int, list[Triangle]] = defaultdict(list)
    for group_index, triangle in new_flat:
        grouped[group_index].append(triangle)
    output = [
        dataclasses.replace(group, triangles=tuple(grouped.get(index, group.triangles)))
        for index, group in enumerate(groups)
    ]
    output.extend(cap_groups)

    # Gate 1 (measured, dyn-39): every component must be closed and
    # consistently wound after capping.  The cp-00 rule-3 volume and
    # vertex-distance checks are global, so a cap on one component while
    # another component stays open can never validate; 77 of the 78
    # rule-3 cap shells measured exactly that.  Fail closed (no cap at
    # all) instead of emitting a half-closed part.
    final_reports = _component_reports(vertices, _flat_triangles(output))
    if any(not report.closed or not report.oriented for report in final_reports):
        return original, ()

    # Gate 2: no cap may pass through existing geometry (conservative
    # vertex test: a non-loop vertex of the component lying on the cap
    # plane and inside the cap polygon).  Only reached when gate 1 passes,
    # so the quadratic part is paid at most once per part.
    for loop, normal, offset, indices, projected, diagonal in cap_checks:
        basis_u, basis_v = _plane_basis(normal)
        planar_tol = max(tol_mm, _PLANARITY_REL_TOL * diagonal)
        loop_set = set(loop)
        for index in indices - loop_set:
            point = vertices[index]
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
                return original, ()

    output_flat = _flat_triangles(output)
    shells = [
        (
            [output_flat[position][1] for position in report.positions],
            report.signed_volume,
            {output[output_flat[position][0]].face_id for position in report.positions},
        )
        for report in final_reports
    ]
    shell_of = {face: shell for shell in shells for face in shell[2]}
    # The same for a cap with openings, and for an edge that goes through a cap
    # next to one: the wall of a hole that does not end on the face.
    for group, cap in zip(opened, caps):
        if _touches_cap(vertices, group.triangles, cap, shell_of[group.face_id][0], tol_mm):
            return original, ()
    if opened and _pierced_cap(vertices, [*opened, *cap_groups], groups, caps, tol_mm):
        return original, ()

    # Gate 3 (#1204): a capped shell inside another one is the wall of a hole
    # whose face is still missing, and not a solid.  Two solids in the same
    # place pass rule 3, because the mesh gets the same caps.
    # Bodies that only overlap are not that: the wall is inside with both ends.
    capped_ids = {group.face_id for group in (*opened, *cap_groups)}
    boxes = [
        _bbox(vertices, {corner for use in shell for corner in use})
        for shell, _volume, _faces in shells
    ]
    for slot, (inner, volume, faces) in enumerate(shells):
        if not faces & capped_ids:
            continue
        around = [
            outer
            for other, (outer, _volume, _faces) in enumerate(shells)
            if other != slot
            and _box_within(
                boxes[slot],
                boxes[other],
                max(tol_mm, _PLANARITY_REL_TOL * _reach(boxes[slot], boxes[other])),
            )
        ]
        if not around:
            continue
        probe = _point_in_material(vertices, inner, volume)
        if probe is None or any(
            _point_inside_shell(probe, vertices, outer) for outer in around
        ):
            return original, ()
    for slot, group in enumerate(opened):
        shell, volume = shell_of[group.face_id][0], abs(shell_of[group.face_id][1])
        # The same volume sanity as above: a washer with its own cap is a sheet.
        if volume <= max(
            1e-9 * max(1.0, _diagonal(vertices, shell)) ** 3,
            _MIN_CAP_VOLUME_RATIO * caps[slot].area_mm2**1.5,
        ):
            return original, ()
        caps[slot] = dataclasses.replace(caps[slot], volume_mm3=volume)
    slot_of_face = {
        face_id: comp_slot
        for comp_slot, (_shell, _volume, faces) in enumerate(shells)
        for face_id in faces
    }
    for cap_slot, group in enumerate((*opened, *cap_groups)):
        caps[cap_slot] = dataclasses.replace(
            caps[cap_slot],
            face_id=group.face_id if isinstance(group.face_id, int) else None,
            solid_index=slot_of_face.get(group.face_id),
        )
    # The shells of the other caps are outward already, see ``final`` above.
    opened_ids = {group.face_id for group in opened}
    inside_out = {
        position
        for report, (_shell, volume, faces) in zip(final_reports, shells)
        if volume < 0.0 and faces & opened_ids
        for position in report.positions
    }
    if inside_out:
        output = list(_groups_from_flat(output, _flip(output_flat, inside_out)))
    return tuple(output), tuple(caps)


# ---------------------------------------------------------------------------
# Public orchestration
# ---------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class ShellClosureResult:
    """Outcome of one :func:`close_shells` call.

    ``vertices``/``face_groups`` are the repaired (or untouched) data.
    ``steps`` names the steps that changed something, in order.
    ``refused`` is non-``None`` only for a fail-closed abort (the data is
    then the input bit-for-bit).
    """

    vertices: tuple[Point, ...]
    face_groups: tuple[FaceGroup, ...]
    steps: tuple[str, ...]
    boundary_edges_before: int
    boundary_edges_after: int
    closed_components_before: int
    closed_components_after: int
    orientation_flips: int
    welded_vertices: int
    t_junction_splits: int
    planar_caps: tuple[PlanarCap, ...]
    snapped_vertices: int = 0
    snap_t_junction_splits: int = 0
    bridged_vertices: int = 0
    capped_solid_indices: tuple[int, ...] = ()
    refused: str | None = None


def _initial_stats(
    vertices: Sequence[Point], groups: Sequence[FaceGroup]
) -> tuple[int, int, int]:
    flat = _flat_triangles(groups)
    boundary, non_manifold, closed, _oriented = _stats(vertices, flat)
    return boundary, non_manifold, closed


def _initial_probe(
    vertices: Sequence[Point], groups: Sequence[FaceGroup]
) -> tuple[int, int, int, bool]:
    """``(boundary, non-manifold, closed, already_closed)``.

    ``already_closed`` is the exact no-op condition of the pipeline: every
    edge has exactly two opposite uses and every component is outward
    wound.  Orientation then flips nothing, the weld fast path sees a zero
    boundary, T-junctions have no boundary edge and caps are opt-in, so
    the full run would return the input unchanged.
    """
    flat = _flat_triangles(groups)
    uses = _edge_uses(flat)
    boundary = sum(1 for signs in uses.values() if len(signs) == 1)
    non_manifold = sum(1 for signs in uses.values() if len(signs) > 2)
    closed = 0
    oriented = True
    clean = boundary == 0 and non_manifold == 0
    for report in _component_reports(vertices, flat, uses=uses):
        if report.closed:
            oriented = oriented and report.oriented
            if report.oriented and report.signed_volume > 0.0:
                closed += 1
        if not report.oriented or report.signed_volume <= 0.0:
            clean = False
    return boundary, non_manifold, closed, clean


def close_shells(
    vertices: Sequence[tuple[float, float, float]],
    face_groups: Sequence[FaceGroup],
    *,
    tol_mm: float = 1e-4,
    enable_orientation: bool = True,
    enable_weld: bool = True,
    enable_t_junctions: bool = True,
    allow_planar_caps: bool = False,
    snap_tol_mm: float = 0.0,
    bridge_seam_tol_mm: float = 0.0,
    max_passes: int = 3,
) -> ShellClosureResult:
    """Close what can be closed, fail-closed (see module docstring).

    ``allow_planar_caps`` is opt-in: caps add surface the bytes did not
    carry, so the caller must decide.  Every other step only flips
    winding, merges coincident vertices, or splits an edge at an existing
    vertex.  ``snap_tol_mm`` is opt-in as well: it enables the bounded
    boundary snap (dyn-62), hard-capped at ``SNAP_MAX_TOL_MM`` (1e-3 mm)
    and applied only when the whole part ends closed; the default 0
    disables it and keeps the pass out of the production path.
    """
    points: tuple[Point, ...] = tuple(vertices)  # type: ignore[assignment]
    groups = tuple(face_groups)
    if not points:
        return ShellClosureResult(
            vertices=points,
            face_groups=groups,
            steps=(),
            boundary_edges_before=0,
            boundary_edges_after=0,
            closed_components_before=0,
            closed_components_after=0,
            orientation_flips=0,
            welded_vertices=0,
            t_junction_splits=0,
            planar_caps=(),
            refused="empty-vertex-pool",
        )
    for point in points:
        if len(point) != 3 or not all(
            isinstance(component, (int, float)) and math.isfinite(component)
            for component in point
        ):
            return ShellClosureResult(
                vertices=points,
                face_groups=groups,
                steps=(),
                boundary_edges_before=0,
                boundary_edges_after=0,
                closed_components_before=0,
                closed_components_after=0,
                orientation_flips=0,
                welded_vertices=0,
                t_junction_splits=0,
                planar_caps=(),
                refused="non-finite-vertex",
            )
    try:
        return _close_shells_inner(
            points,
            groups,
            tol_mm=tol_mm,
            enable_orientation=enable_orientation,
            enable_weld=enable_weld,
            enable_t_junctions=enable_t_junctions,
            allow_planar_caps=allow_planar_caps,
            snap_tol_mm=snap_tol_mm,
            bridge_seam_tol_mm=bridge_seam_tol_mm,
            max_passes=max_passes,
        )
    except Exception as exc:  # noqa: BLE001 - closure is advisory, never a crash
        boundary, _non_manifold, closed = _initial_stats(points, groups)
        return ShellClosureResult(
            vertices=points,
            face_groups=groups,
            steps=(),
            boundary_edges_before=boundary,
            boundary_edges_after=boundary,
            closed_components_before=closed,
            closed_components_after=closed,
            orientation_flips=0,
            welded_vertices=0,
            t_junction_splits=0,
            planar_caps=(),
            refused=f"internal:{type(exc).__name__}: {exc}",
        )


def _close_shells_inner(
    points: tuple[Point, ...],
    groups: tuple[FaceGroup, ...],
    *,
    tol_mm: float,
    enable_orientation: bool,
    enable_weld: bool,
    enable_t_junctions: bool,
    allow_planar_caps: bool,
    snap_tol_mm: float,
    bridge_seam_tol_mm: float,
    max_passes: int,
) -> ShellClosureResult:
    boundary_before, non_manifold_before, closed_before, already_closed = (
        _initial_probe(points, groups)
    )
    if already_closed:
        # Full-pipeline no-op proven from the probe (see _initial_probe):
        # skip orientation, weld, T-junctions and the final re-stat.
        return ShellClosureResult(
            vertices=points,
            face_groups=groups,
            steps=(),
            boundary_edges_before=boundary_before,
            boundary_edges_after=boundary_before,
            closed_components_before=closed_before,
            closed_components_after=closed_before,
            orientation_flips=0,
            welded_vertices=0,
            t_junction_splits=0,
            planar_caps=(),
        )
    current = groups
    vertices = points
    steps: list[str] = []
    flips = 0
    unified: set[int] = set()
    welded = 0
    splits = 0
    snapped = 0
    snap_splits = 0
    bridged = 0
    caps: list[PlanarCap] = []
    integer_ids = [
        group.face_id for group in groups if isinstance(group.face_id, int)
    ]
    next_face_id = max(integer_ids, default=-1) + 1

    for _pass in range(max_passes):
        changed = False
        if enable_orientation:
            oriented, flipped_groups, flipped, _unorientable = _orient_groups(current)
            if flipped:
                current = oriented
                unified |= flipped_groups
                flips += flipped
                if "orient" not in steps:
                    steps.append("orient")
                changed = True
        if enable_weld:
            weld = weld_open_boundaries(vertices, current, tol_mm=tol_mm)
            if weld.face_groups != current:
                current = weld.face_groups
                welded += weld.merged_exact_vertices + weld.merged_tol_vertices
                if "weld" not in steps:
                    steps.append("weld")
                changed = True
        if enable_t_junctions:
            current, new_splits = _resolve_t_junctions(
                vertices, current, tol_mm
            )
            if new_splits:
                splits += new_splits
                if "t-junction" not in steps:
                    steps.append("t-junction")
                changed = True
        if allow_planar_caps:
            capped, new_caps = _cap_open_components(
                vertices,
                current,
                tol_mm,
                next_face_id=next_face_id,
            )
            if new_caps:
                current = capped
                caps.extend(new_caps)
                next_face_id += len(new_caps)
                if "planar-cap" not in steps:
                    steps.append("planar-cap")
                changed = True
        if not changed:
            break
    if enable_orientation:
        # After the loop: only now is every shell that can close closed, so
        # an inner shell can be told from a shell on its own.
        current, turned = _turn_shells_outward(vertices, current, unified)
        if turned:
            flips += turned
            if "orient" not in steps:
                steps.append("orient")

    # One bounded snap pass after the weld/T-junction fixpoint (dyn-62).
    # It is opt-in, runs at most once per call (so a vertex can never be
    # displaced twice), and reverts itself unless the whole part closes.
    if snap_tol_mm > 0.0:
        snapped_groups, new_snapped, new_snap_splits = _snap_open_components(
            vertices, current, snap_tol_mm
        )
        if snapped_groups != current:
            current = snapped_groups
            snapped = new_snapped
            snap_splits = new_snap_splits
            if "snap" not in steps:
                steps.append("snap")

    # One opt-in midpoint seam-bridging pass for cracks up to 2 * SNAP_MAX_TOL_MM
    # (at most SNAP_MAX_TOL_MM displacement per vertex toward the pair midpoint).
    if bridge_seam_tol_mm > 0.0:
        bridged_vertices, bridged_groups, new_bridged, new_bridge_splits = (
            _bridge_open_seams(vertices, current, bridge_seam_tol_mm)
        )
        if bridged_groups != current or bridged_vertices != vertices:
            vertices = bridged_vertices
            current = bridged_groups
            bridged = new_bridged
            snap_splits += new_bridge_splits
            if "seam-bridge" not in steps:
                steps.append("seam-bridge")

    boundary_after, non_manifold_after, closed_after = _initial_stats(vertices, current)
    improved = (
        non_manifold_after <= non_manifold_before
        and (closed_after > closed_before or boundary_after < boundary_before)
    )
    if not improved:
        return ShellClosureResult(
            vertices=points,
            face_groups=groups,
            steps=(),
            boundary_edges_before=boundary_before,
            boundary_edges_after=boundary_before,
            closed_components_before=closed_before,
            closed_components_after=closed_before,
            orientation_flips=0,
            welded_vertices=0,
            t_junction_splits=0,
            planar_caps=(),
        )
    if caps:
        final_flat = _flat_triangles(current)
        final_components = _components(final_flat)
        final_slot_of_face: dict[object, int] = {}
        for comp_slot, members in enumerate(final_components):
            for position in members:
                final_slot_of_face[current[final_flat[position][0]].face_id] = comp_slot
        caps = [
            dataclasses.replace(
                cap,
                solid_index=final_slot_of_face.get(cap.face_id, cap.solid_index),
            )
            for cap in caps
        ]
        capped_solid_indices = tuple(
            sorted({cap.solid_index for cap in caps if cap.solid_index is not None})
        )
    else:
        capped_solid_indices = ()
    return ShellClosureResult(
        vertices=vertices,
        face_groups=current,
        steps=tuple(steps),
        boundary_edges_before=boundary_before,
        boundary_edges_after=boundary_after,
        closed_components_before=closed_before,
        closed_components_after=closed_after,
        orientation_flips=flips,
        welded_vertices=welded,
        t_junction_splits=splits,
        planar_caps=tuple(caps),
        snapped_vertices=snapped,
        snap_t_junction_splits=snap_splits,
        bridged_vertices=bridged,
        capped_solid_indices=capped_solid_indices,
    )
