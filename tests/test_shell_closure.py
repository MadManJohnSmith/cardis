"""Shell closure: cracks, T-junctions, winding, caps, sheets and refusals.

Every fixture is synthetic and CI-safe (no corpus, no OCCT).  The tests
pin the module's two promises: a step is applied only when it closes or
strictly improves the shell, and a fail-closed abort returns the input
bit-for-bit.
"""

from __future__ import annotations

import math
import time

from catpart.brep.exact_solid import extract_closed_components
from catpart.brep.exact_types import FaceGroup
from catpart.brep.shell_closure import (
    PlanarCap,
    ShellClosureResult,
    _distance_point_segment,
    _resolve_t_junctions,
    _split_triangle,
    _triangle_area2,
    close_shells,
)

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]


def _group(triangles: list[Triangle], face_id: int = 0) -> FaceGroup:
    return FaceGroup(
        face_id=face_id,
        component_id=0,
        triangles=tuple(triangles),
        provenance="record",
    )


def _cube(origin: Point = (0.0, 0.0, 0.0)) -> tuple[list[Point], list[Triangle]]:
    x0, y0, z0 = origin
    x1, y1, z1 = x0 + 1.0, y0 + 1.0, z0 + 1.0
    vertices: list[Point] = [
        (x0, y0, z0),
        (x1, y0, z0),
        (x1, y1, z0),
        (x0, y1, z0),
        (x0, y0, z1),
        (x1, y0, z1),
        (x1, y1, z1),
        (x0, y1, z1),
    ]
    triangles: list[Triangle] = [
        (0, 2, 1), (0, 3, 2),  # bottom, -z
        (4, 5, 6), (4, 6, 7),  # top, +z
        (0, 1, 5), (0, 5, 4),  # front, -y
        (3, 7, 6), (3, 6, 2),  # back, +y
        (0, 4, 7), (0, 7, 3),  # left, -x
        (1, 2, 6), (1, 6, 5),  # right, +x
    ]
    return vertices, triangles


def _box_groups(triangles: list[Triangle]) -> tuple[FaceGroup, ...]:
    """One group per quad (six groups), matching the decoded side channel."""
    return tuple(
        _group(triangles[start : start + 2], face_id=index)
        for index, start in enumerate(range(0, 12, 2))
    )


def _closed_count(vertices: list[Point], groups: tuple[FaceGroup, ...]) -> int:
    return extract_closed_components(vertices, groups).closed_count


def _all_triangles(groups: tuple[FaceGroup, ...]) -> list[Triangle]:
    return [triangle for group in groups for triangle in group.triangles]


def test_closed_cube_is_noop() -> None:
    vertices, triangles = _cube()
    groups = (_group(triangles),)
    result = close_shells(vertices, groups)
    assert isinstance(result, ShellClosureResult)
    assert result.steps == ()
    assert result.refused is None
    assert result.boundary_edges_before == 0
    assert result.boundary_edges_after == 0
    assert result.closed_components_before == 1
    assert result.closed_components_after == 1
    assert result.face_groups == groups


def test_cracked_cube_welds_exact_duplicate_seam() -> None:
    vertices, triangles = _cube()
    # Replace the top face with a detached, bit-identical lid (new vertices).
    body = [triangle for triangle in triangles if triangle not in ((4, 5, 6), (4, 6, 7))]
    lid = [4, 5, 6, 7]
    base = list(vertices)
    base.extend(vertices[index] for index in lid)
    new_lid = list(range(len(vertices), len(vertices) + 4))
    body.extend(((new_lid[0], new_lid[1], new_lid[2]), (new_lid[0], new_lid[2], new_lid[3])))
    groups = (_group(body),)
    assert _closed_count(base, groups) == 0
    result = close_shells(base, groups)
    assert result.steps == ("weld",)
    assert result.welded_vertices == 4
    assert result.boundary_edges_after < result.boundary_edges_before
    assert _closed_count(list(result.vertices), result.face_groups) == 1
    assert len(result.vertices) == len(base)  # pool never reordered/removed


def test_flipped_triangle_is_reoriented() -> None:
    vertices, triangles = _cube()
    broken = list(triangles)
    broken[4] = (broken[4][0], broken[4][2], broken[4][1])  # flip one face
    groups = (_group(broken),)
    assert _closed_count(vertices, groups) == 0
    result = close_shells(vertices, groups)
    assert result.steps == ("orient",)
    assert result.orientation_flips >= 1
    assert _closed_count(list(result.vertices), result.face_groups) == 1


def test_inward_wound_cube_is_flipped_outward() -> None:
    vertices, triangles = _cube()
    inward = [(a, c, b) for a, b, c in triangles]  # every face reversed
    result = close_shells(vertices, (_group(inward),))
    assert result.steps == ("orient",)
    assert _closed_count(list(result.vertices), result.face_groups) == 1
    extraction = extract_closed_components(result.vertices, result.face_groups)
    assert extraction.solids[0].outer.signed_volume > 0.0


def test_t_junction_is_split_and_closes() -> None:
    # Unit cube whose front face is split at the middle of the shared edge
    # (0,1): the bottom face uses edge (0,1) unsplit, the front face uses
    # (0,8) and (8,1).  A T-junction: vertex 8 lies on edge (0,1).
    vertices, _triangles = _cube()
    vertices = list(vertices) + [(0.5, 0.0, 0.0)]
    t = 8
    triangles: list[Triangle] = [
        (0, 2, 1), (0, 3, 2),  # bottom (edge 0-1 unsplit)
        (4, 5, 6), (4, 6, 7),  # top
        (0, t, 5), (0, 5, 4),  # front left of t
        (t, 1, 5),  # front right of t
        (3, 7, 6), (3, 6, 2),  # back
        (0, 4, 7), (0, 7, 3),  # left
        (1, 2, 6), (1, 6, 5),  # right
    ]
    groups = (_group(triangles),)
    assert _closed_count(vertices, groups) == 0
    result = close_shells(vertices, groups)
    assert result.t_junction_splits >= 1
    assert "t-junction" in result.steps
    assert _closed_count(list(result.vertices), result.face_groups) == 1


def test_thin_sheet_stays_open_even_with_caps() -> None:
    vertices: list[Point] = [
        (0.0, 0.0, 0.0),
        (2.0, 0.0, 0.0),
        (2.0, 1.0, 0.0),
        (0.0, 1.0, 0.0),
    ]
    triangles: list[Triangle] = [(0, 1, 2), (0, 2, 3)]
    groups = (_group(triangles),)
    result = close_shells(vertices, groups, allow_planar_caps=True)
    assert result.planar_caps == ()
    assert result.closed_components_after == 0
    assert _closed_count(list(result.vertices), result.face_groups) == 0
    assert _all_triangles(result.face_groups) == triangles


def test_planar_cap_closes_missing_face() -> None:
    vertices, triangles = _cube()
    open_triangles = [
        triangle for triangle in triangles if triangle not in ((4, 5, 6), (4, 6, 7))
    ]
    groups = (_group(open_triangles),)
    assert _closed_count(vertices, groups) == 0
    result = close_shells(vertices, groups, allow_planar_caps=True)
    assert len(result.planar_caps) == 1
    cap = result.planar_caps[0]
    assert isinstance(cap, PlanarCap)
    assert cap.loop_vertex_count == 4
    assert cap.triangle_count == 2
    assert cap.volume_mm3 > 0.0
    assert "planar-cap" in result.steps
    assert _closed_count(list(result.vertices), result.face_groups) == 1
    assert len(result.vertices) == len(vertices)  # caps use loop vertices only


def test_planar_cap_is_off_by_default() -> None:
    vertices, triangles = _cube()
    open_triangles = [
        triangle for triangle in triangles if triangle not in ((4, 5, 6), (4, 6, 7))
    ]
    groups = (_group(open_triangles),)
    result = close_shells(vertices, groups)
    assert result.planar_caps == ()
    assert result.closed_components_after == 0
    assert _closed_count(list(result.vertices), result.face_groups) == 0


def test_non_manifold_fin_stays_open() -> None:
    vertices, triangles = _cube()
    base = list(vertices)
    fin_tip = (2.0, 2.0, 2.0)
    base.append(fin_tip)
    fin_index = len(base) - 1
    # A fin hanging off edge (1, 6) gives that edge three triangle uses.
    broken = list(triangles) + [(1, 6, fin_index)]
    groups = (_group(broken),)
    result = close_shells(base, groups)
    assert result.closed_components_after == 0
    # The fail-closed contract: a non-improving repair returns the input.
    assert _all_triangles(result.face_groups) == broken
    assert result.steps == ()


def test_non_finite_vertices_fail_closed() -> None:
    vertices, triangles = _cube()
    bad = list(vertices)
    bad[3] = (math.nan, 0.0, 0.0)
    groups = (_group(triangles),)
    result = close_shells(bad, groups)
    assert result.refused == "non-finite-vertex"
    assert result.steps == ()
    assert result.vertices == tuple(bad)
    assert result.face_groups == groups


def test_empty_mesh_is_reported_not_crashing() -> None:
    result = close_shells([], ())
    assert result.refused == "empty-vertex-pool"
    assert result.face_groups == ()


def test_closure_is_idempotent_on_repaired_cube() -> None:
    vertices, triangles = _cube()
    broken = list(triangles)
    broken[4] = (broken[4][0], broken[4][2], broken[4][1])
    first = close_shells(vertices, (_group(broken),))
    second = close_shells(first.vertices, first.face_groups)
    assert second.steps == ()
    assert second.face_groups == first.face_groups


def _reference_resolve_t_junctions(
    vertices: list[Point],
    groups: tuple[FaceGroup, ...],
    tol_mm: float,
    *,
    max_splits: int = 64,
) -> tuple[tuple[FaceGroup, ...], int]:
    """Rebuild-per-split reference formulation for parity verification."""
    import dataclasses
    from collections import defaultdict

    if tol_mm <= 0.0:
        return tuple(groups), 0
    flat: list[tuple[int, Triangle]] = [
        (gi, tri) for gi, group in enumerate(groups) for tri in group.triangles
    ]
    if not flat:
        return tuple(groups), 0
    counts: dict[tuple[int, int], int] = {}
    for _gi, (a, b, c) in flat:
        for s, e in ((a, b), (b, c), (c, a)):
            edge = (s, e) if s <= e else (e, s)
            counts[edge] = counts.get(edge, 0) + 1
    boundary_count = sum(1 for v in counts.values() if v == 1)
    non_manifold_count = sum(1 for v in counts.values() if v > 2)
    splits = 0
    eps = 1e-12
    for _ in range(max_splits):
        boundary_edges = [edge for edge, val in counts.items() if val == 1]
        boundary_vertices = sorted({c for edge in boundary_edges for c in edge})
        if not boundary_edges or len(boundary_vertices) < 3:
            break
        xs = [vertices[i][0] for i in boundary_vertices]
        ys = [vertices[i][1] for i in boundary_vertices]
        zs = [vertices[i][2] for i in boundary_vertices]
        diagonal = math.dist((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))
        cell = max(tol_mm * 4.0, diagonal / 512.0, 1e-9)
        grid: dict[tuple[int, int, int], list[tuple[int, int]]] = defaultdict(list)
        for edge in boundary_edges:
            start, end = vertices[edge[0]], vertices[edge[1]]
            steps = max(1, int(math.ceil(math.dist(start, end) / cell)))
            for step in range(steps + 1):
                frac = step / steps
                sx = start[0] + (end[0] - start[0]) * frac
                sy = start[1] + (end[1] - start[1]) * frac
                sz = start[2] + (end[2] - start[2]) * frac
                grid[
                    (math.floor(sx / cell), math.floor(sy / cell), math.floor(sz / cell))
                ].append(edge)
        offsets = [
            (dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
        ]
        best: tuple[float, int, tuple[int, int]] | None = None
        for vertex in boundary_vertices:
            point = vertices[vertex]
            key = (
                math.floor(point[0] / cell),
                math.floor(point[1] / cell),
                math.floor(point[2] / cell),
            )
            seen: set[tuple[int, int]] = set()
            for dx, dy, dz in offsets:
                for edge in grid.get((key[0] + dx, key[1] + dy, key[2] + dz), ()):
                    if edge in seen or vertex in edge:
                        continue
                    seen.add(edge)
                    start, end = vertices[edge[0]], vertices[edge[1]]
                    dist, param = _distance_point_segment(point, start, end)
                    if dist > tol_mm:
                        continue
                    edge_len = math.dist(start, end)
                    if edge_len <= eps:
                        continue
                    margin = tol_mm / edge_len
                    if param <= margin or param >= 1.0 - margin:
                        continue
                    cand = (dist, vertex, edge)
                    if best is None or cand < best:
                        best = cand
        if best is None:
            break
        _dist, vertex, edge = best
        pending: list[tuple[int, Triangle, Triangle]] = []
        for pos, (_gi, tri) in enumerate(flat):
            if edge[0] not in tri or edge[1] not in tri:
                continue
            split = _split_triangle(tri, edge[0], edge[1], vertex)
            if split is None:
                continue
            first, second = split
            if (
                _triangle_area2(vertices, first) <= eps
                or _triangle_area2(vertices, second) <= eps
            ):
                continue
            pending.append((pos, first, second))
        if not pending:
            break
        delta: dict[tuple[int, int], int] = {}
        for pos, first, second in pending:
            old = flat[pos][1]
            for tri, change in ((old, -1), (first, 1), (second, 1)):
                for s, e in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0])):
                    key = (s, e) if s <= e else (e, s)
                    delta[key] = delta.get(key, 0) + change
        after_b = boundary_count
        after_nm = non_manifold_count
        for key, change in delta.items():
            before = counts.get(key, 0)
            after = before + change
            if before == 1:
                after_b -= 1
            if before > 2:
                after_nm -= 1
            if after == 1:
                after_b += 1
            if after > 2:
                after_nm += 1
        if after_nm > non_manifold_count or after_b > boundary_count:
            break
        for pos, first, second in sorted(pending, key=lambda x: x[0], reverse=True):
            gi = flat[pos][0]
            flat[pos] = (gi, first)
            flat.insert(pos + 1, (gi, second))
        for key, change in delta.items():
            counts[key] = counts.get(key, 0) + change
        boundary_count = after_b
        non_manifold_count = after_nm
        splits += 1
    if not splits:
        return tuple(groups), 0
    grouped: dict[int, list[Triangle]] = defaultdict(list)
    for gi, tri in flat:
        grouped[gi].append(tri)
    output: list[FaceGroup] = []
    for gi, group in enumerate(groups):
        new = grouped.get(gi)
        if new is None:
            output.append(group)
            continue
        tris = tuple(new)
        output.append(
            group if tris == group.triangles else dataclasses.replace(group, triangles=tris)
        )
    return tuple(output), splits


def test_t_junction_chained_splits_preserve_order() -> None:
    # Bottom edge (0, 1) is split twice along the same triangle: first at t1
    # (0.25, 0, 0), creating open edge (t1, 1), then at t2 (0.75, 0, 0).
    vertices, _triangles = _cube()
    vertices = list(vertices) + [(0.25, 0.0, 0.0), (0.75, 0.0, 0.0)]
    t1, t2 = 8, 9
    triangles: list[Triangle] = [
        (0, 2, 1), (0, 3, 2),  # bottom (unsplit 0-1)
        (4, 5, 6), (4, 6, 7),  # top
        (0, t1, 5), (0, 5, 4),  # front left
        (t1, t2, 5),  # front middle
        (t2, 1, 5),  # front right
        (3, 7, 6), (3, 6, 2),  # back
        (0, 4, 7), (0, 7, 3),  # left
        (1, 2, 6), (1, 6, 5),  # right
    ]
    groups = (_group(triangles),)
    repaired, splits = _resolve_t_junctions(vertices, groups, 1e-4)
    ref_repaired, ref_splits = _reference_resolve_t_junctions(vertices, groups, 1e-4)
    assert splits == 2
    assert (repaired, splits) == (ref_repaired, ref_splits)
    # Exact in-place split ordering of (0, 2, 1) -> (1, t1, 2), (t1, 0, 2) etc.
    assert _closed_count(vertices, repaired) == 1


def test_t_junction_equal_distance_tie_breaking() -> None:
    # Two identical T-junction cubes at distance == 0.0; max_splits=1 must
    # deterministically choose the lexicographically smallest (dist, vertex, edge).
    vertices: list[Point] = []
    triangles: list[Triangle] = []
    for offset_x in (0.0, 3.0):
        base = len(vertices)
        cube_v, _ = _cube((offset_x, 0.0, 0.0))
        vertices.extend(cube_v)
        t = len(vertices)
        vertices.append((offset_x + 0.5, 0.0, 0.0))
        triangles.extend(
            [
                (base + 0, base + 2, base + 1),
                (base + 0, base + 3, base + 2),
                (base + 4, base + 5, base + 6),
                (base + 4, base + 6, base + 7),
                (base + 0, t, base + 5),
                (base + 0, base + 5, base + 4),
                (t, base + 1, base + 5),
                (base + 3, base + 7, base + 6),
                (base + 3, base + 6, base + 2),
                (base + 0, base + 4, base + 7),
                (base + 0, base + 7, base + 3),
                (base + 1, base + 2, base + 6),
                (base + 1, base + 6, base + 5),
            ]
        )
    groups = (_group(triangles),)
    one_step = _resolve_t_junctions(vertices, groups, 1e-4, max_splits=1)
    ref_one_step = _reference_resolve_t_junctions(vertices, groups, 1e-4, max_splits=1)
    assert one_step == ref_one_step
    assert one_step[1] == 1

    full = _resolve_t_junctions(vertices, groups, 1e-4, max_splits=64)
    ref_full = _reference_resolve_t_junctions(vertices, groups, 1e-4, max_splits=64)
    assert full == ref_full
    assert full[1] == 2
    assert _closed_count(vertices, full[0]) == 2


def test_t_junction_degenerate_triangle_and_failed_split_stop() -> None:
    # Part 1: A degenerate repeated-edge triangle (a, a, b) alongside a valid
    # T-junction must keep edge counts exact (edge (a, b) has count 2, not 1)
    # while still resolving the valid T-junction identically to the reference.
    vertices, _ = _cube()
    vertices = list(vertices) + [
        (0.5, 0.0, 0.0),  # t = 8
        (5.0, 0.0, 0.0),  # d0 = 9
        (6.0, 0.0, 0.0),  # d1 = 10
        (5.5, 0.0, 0.0),  # d_mid = 11 (lies on repeated edge (9, 10))
        (5.5, 1.0, 0.0),  # d_top = 12
    ]
    t = 8
    triangles: list[Triangle] = [
        (0, 2, 1), (0, 3, 2),
        (4, 5, 6), (4, 6, 7),
        (0, t, 5), (0, 5, 4),
        (t, 1, 5),
        (3, 7, 6), (3, 6, 2),
        (0, 4, 7), (0, 7, 3),
        (1, 2, 6), (1, 6, 5),
        # Degenerate triangle with repeated edge (9, 10) -> count == 2
        (9, 9, 10),
        # Open triangle placing vertex 11 on segment (9, 10)
        (9, 11, 12),
    ]
    groups = (_group(triangles),)
    repaired, splits = _resolve_t_junctions(vertices, groups, 1e-4)
    ref_repaired, ref_splits = _reference_resolve_t_junctions(vertices, groups, 1e-4)
    assert splits == 1
    assert (repaired, splits) == (ref_repaired, ref_splits)

    # Part 2: When the closest popped candidate fails the non-manifold /
    # boundary delta check, the loop must stop immediately rather than skipping
    # to a farther candidate, matching baseline fail-closed semantics.
    # Triangle (0, 1, 2) with boundary vertex 3 strictly on (0, 1) at distance 0
    # would increase boundary_count from 3 to 4 (rejected), while cube 2 has a
    # valid T-junction at distance 5e-5.
    stop_verts: list[Point] = [
        (0.0, 0.0, 0.0),
        (2.0, 0.0, 0.0),
        (1.0, 1.0, 0.0),
        (1.0, 0.0, 0.0),  # lies on (0, 1) at distance 0.0
        (1.0, -1.0, 0.0),
        (0.5, -1.0, 0.0),
    ]
    stop_tris: list[Triangle] = [
        (0, 1, 2),
        (3, 4, 5),
    ]
    base = len(stop_verts)
    cube_v, _ = _cube((5.0, 0.0, 0.0))
    stop_verts.extend(cube_v)
    t2 = len(stop_verts)
    stop_verts.append((5.5, 5e-5, 0.0))
    stop_tris.extend(
        [
            (base + 0, base + 2, base + 1),
            (base + 0, base + 3, base + 2),
            (base + 4, base + 5, base + 6),
            (base + 4, base + 6, base + 7),
            (base + 0, t2, base + 5),
            (base + 0, base + 5, base + 4),
            (t2, base + 1, base + 5),
            (base + 3, base + 7, base + 6),
            (base + 3, base + 6, base + 2),
            (base + 0, base + 4, base + 7),
            (base + 0, base + 7, base + 3),
            (base + 1, base + 2, base + 6),
            (base + 1, base + 6, base + 5),
        ]
    )
    stop_groups = (_group(stop_tris),)
    res_stop = _resolve_t_junctions(stop_verts, stop_groups, 1e-4)
    ref_stop = _reference_resolve_t_junctions(stop_verts, stop_groups, 1e-4)
    assert res_stop == ref_stop
    assert res_stop[1] == 0


def test_t_junction_incremental_parity_and_scaling() -> None:
    # 16 T-junction cubes + 250 open background boxes (~1,048 boundary edges).
    # Verify exact parity with the reference rebuild formulation and confirm
    # incremental indexing avoids per-split rescanning overhead.
    vertices: list[Point] = []
    triangles: list[Triangle] = []
    for k in range(16):
        base = len(vertices)
        x0 = k * 2.0
        cube_v, _ = _cube((x0, 0.0, 0.0))
        vertices.extend(cube_v)
        t = len(vertices)
        vertices.append((x0 + 0.5, 0.0, 0.0))
        triangles.extend(
            [
                (base + 0, base + 2, base + 1),
                (base + 0, base + 3, base + 2),
                (base + 4, base + 5, base + 6),
                (base + 4, base + 6, base + 7),
                (base + 0, t, base + 5),
                (base + 0, base + 5, base + 4),
                (t, base + 1, base + 5),
                (base + 3, base + 7, base + 6),
                (base + 3, base + 6, base + 2),
                (base + 0, base + 4, base + 7),
                (base + 0, base + 7, base + 3),
                (base + 1, base + 2, base + 6),
                (base + 1, base + 6, base + 5),
            ]
        )
    for k in range(250):
        base = len(vertices)
        x0 = 100.0 + k * 2.0
        cube_v, cube_t = _cube((x0, 0.0, 0.0))
        vertices.extend(cube_v)
        # Drop the top face so each box contributes 4 open boundary edges.
        triangles.extend(
            (base + a, base + b, base + c)
            for a, b, c in cube_t
            if (a, b, c) not in ((4, 5, 6), (4, 6, 7))
        )
    groups = (_group(triangles),)

    t0 = time.perf_counter()
    inc_groups, inc_splits = _resolve_t_junctions(vertices, groups, 1e-4, max_splits=64)
    inc_elapsed = time.perf_counter() - t0

    t0 = time.perf_counter()
    ref_groups, ref_splits = _reference_resolve_t_junctions(
        vertices, groups, 1e-4, max_splits=64
    )
    ref_elapsed = time.perf_counter() - t0

    assert inc_splits == 16
    assert (inc_groups, inc_splits) == (ref_groups, ref_splits)
    assert inc_elapsed < ref_elapsed * 0.5


def _scaled_box(
    origin: Point, size: float, *, inward: bool = False
) -> tuple[list[Point], list[Triangle]]:
    x0, y0, z0 = origin
    x1, y1, z1 = x0 + size, y0 + size, z0 + size
    vertices: list[Point] = [
        (x0, y0, z0),
        (x1, y0, z0),
        (x1, y1, z0),
        (x0, y1, z0),
        (x0, y0, z1),
        (x1, y0, z1),
        (x1, y1, z1),
        (x0, y1, z1),
    ]
    triangles: list[Triangle] = [
        (0, 2, 1), (0, 3, 2),
        (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4),
        (3, 7, 6), (3, 6, 2),
        (0, 4, 7), (0, 7, 3),
        (1, 2, 6), (1, 6, 5),
    ]
    if inward:
        triangles = [(a, c, b) for a, b, c in triangles]
    return vertices, triangles


def test_turn_shells_outward_preserves_cavities_and_flips_touching_or_orphans() -> None:
    """Inward cavities stay inward while touching and orphan negative shells flip outward."""
    vertices: list[Point] = []
    groups: list[FaceGroup] = []

    def append_box(origin: Point, size: float, *, inward: bool = False) -> None:
        v, t = _scaled_box(origin, size, inward=inward)
        offset = len(vertices)
        vertices.extend(v)
        groups.append(
            _group(
                [(a + offset, b + offset, c + offset) for a, b, c in t],
                face_id=len(groups),
            )
        )

    # Disjoint solid A with strict inward cavity A_void
    append_box((0.0, 0.0, 0.0), 10.0, inward=False)
    append_box((2.0, 2.0, 2.0), 6.0, inward=True)
    # Disjoint solid B with negative shell touching x=20 plane (must flip outward)
    append_box((20.0, 0.0, 0.0), 10.0, inward=False)
    append_box((20.0, 2.0, 2.0), 6.0, inward=True)
    # Disjoint orphan negative shell C (must flip outward)
    append_box((40.0, 0.0, 0.0), 4.0, inward=True)

    result = close_shells(vertices, tuple(groups))
    assert "orient" in result.steps
    assert result.orientation_flips == 24  # 12 triangles each for touching + orphan shells

    extraction = extract_closed_components(result.vertices, result.face_groups)
    assert len(extraction.solids) == 4
    assert not extraction.excluded
    assert sorted(round(solid.outer.bbox_min[0]) for solid in extraction.solids) == [
        0,
        20,
        20,
        40,
    ]
    solid_a = next(solid for solid in extraction.solids if round(solid.outer.bbox_min[0]) == 0)
    assert len(solid_a.voids) == 1
    assert solid_a.voids[0].signed_volume < 0.0
    other_solids = [solid for solid in extraction.solids if solid is not solid_a]
    assert all(len(solid.voids) == 0 and solid.outer.signed_volume > 0.0 for solid in other_solids)


def test_turn_shells_outward_scales_linearly_with_disjoint_cavities() -> None:
    """Guard against O(N^2 * T) pairwise bbox scans in ``_turn_shells_outward``."""
    import time

    from catpart.brep.shell_closure import _turn_shells_outward

    def subdivided_box(
        origin: Point, size: float, divs: int, *, inward: bool
    ) -> tuple[list[Point], list[Triangle]]:
        x0, y0, z0 = origin
        verts: list[Point] = []
        vmap: dict[tuple[int, int, int], int] = {}

        def vid(ix: int, iy: int, iz: int) -> int:
            key = (ix, iy, iz)
            index = vmap.get(key)
            if index is None:
                index = len(verts)
                vmap[key] = index
                verts.append(
                    (
                        x0 + size * ix / divs,
                        y0 + size * iy / divs,
                        z0 + size * iz / divs,
                    )
                )
            return index

        tris: list[Triangle] = []

        def add_quad(a: int, b: int, c: int, d: int) -> None:
            if inward:
                tris.append((a, c, b))
                tris.append((a, d, c))
            else:
                tris.append((a, b, c))
                tris.append((a, c, d))

        for i in range(divs):
            for j in range(divs):
                add_quad(vid(i, j, 0), vid(i, j + 1, 0), vid(i + 1, j + 1, 0), vid(i + 1, j, 0))
                add_quad(
                    vid(i, j, divs),
                    vid(i + 1, j, divs),
                    vid(i + 1, j + 1, divs),
                    vid(i, j + 1, divs),
                )
                add_quad(vid(i, 0, j), vid(i + 1, 0, j), vid(i + 1, 0, j + 1), vid(i, 0, j + 1))
                add_quad(
                    vid(i, divs, j),
                    vid(i, divs, j + 1),
                    vid(i + 1, divs, j + 1),
                    vid(i + 1, divs, j),
                )
                add_quad(vid(0, i, j), vid(0, i, j + 1), vid(0, i + 1, j + 1), vid(0, i + 1, j))
                add_quad(
                    vid(divs, i, j),
                    vid(divs, i + 1, j),
                    vid(divs, i + 1, j + 1),
                    vid(divs, i, j + 1),
                )
        return verts, tris

    def build_disjoint(count: int, divs: int = 4) -> tuple[list[Point], tuple[FaceGroup, ...]]:
        verts: list[Point] = []
        face_groups: list[FaceGroup] = []
        for idx in range(count):
            ox = idx * 20.0
            for origin, size, inward in (
                ((ox, 0.0, 0.0), 10.0, False),
                ((ox + 2.0, 2.0, 2.0), 6.0, True),
            ):
                v, t = subdivided_box(origin, size, divs, inward=inward)
                off = len(verts)
                verts.extend(v)
                face_groups.append(
                    _group(
                        [(a + off, b + off, c + off) for a, b, c in t],
                        face_id=len(face_groups),
                    )
                )
        return verts, tuple(face_groups)

    warm_v, warm_g = build_disjoint(5)
    _turn_shells_outward(warm_v, warm_g, set())

    small_v, small_g = build_disjoint(20)
    large_v, large_g = build_disjoint(80)

    t0 = time.perf_counter()
    _, small_flips = _turn_shells_outward(small_v, small_g, set())
    t_small = time.perf_counter() - t0

    t0 = time.perf_counter()
    _, large_flips = _turn_shells_outward(large_v, large_g, set())
    t_large = time.perf_counter() - t0

    assert small_flips == 0
    assert large_flips == 0

    ratio = t_large / max(t_small, 1e-6)
    assert ratio < 9.0, (
        f"_turn_shells_outward scaled {ratio:.2f}x from 20+20 to 80+80 shells "
        f"({t_small * 1000:.1f} ms -> {t_large * 1000:.1f} ms); expected near-linear scaling"
    )
