"""Shell closure: cracks, T-junctions, winding, caps, sheets and refusals.

Every fixture is synthetic and CI-safe (no corpus, no OCCT).  The tests
pin the module's two promises: a step is applied only when it closes or
strictly improves the shell, and a fail-closed abort returns the input
bit-for-bit.
"""

from __future__ import annotations

import math

from catpart.brep.exact_solid import extract_closed_components
from catpart.brep.exact_types import FaceGroup
from catpart.brep.shell_closure import PlanarCap, ShellClosureResult, close_shells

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
