"""Unit tests for ``catpart.export.properties.compute_mass_properties_from_flags``.

Covers single-component solids, multi-component opposite-winding solids,
nested cavities (both same-wound and inward-wound), overlapping/coincident
ambiguous shells, and invalid topological flags.
"""

from __future__ import annotations

import math

import pytest

from catpart.export.properties import _build_bvh, compute_mass_properties_from_flags
from catpart.geometry.mesh import mesh_stats

Mesh = tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]


def _box_mesh(
    x0: float, y0: float, z0: float, x1: float, y1: float, z1: float
) -> Mesh:
    vertices = [
        (x0, y0, z0),
        (x1, y0, z0),
        (x1, y1, z0),
        (x0, y1, z0),
        (x0, y0, z1),
        (x1, y0, z1),
        (x1, y1, z1),
        (x0, y1, z1),
    ]
    triangles = [
        (0, 2, 1),
        (0, 3, 2),  # -Z
        (4, 5, 6),
        (4, 6, 7),  # +Z
        (0, 1, 5),
        (0, 5, 4),  # -Y
        (3, 7, 6),
        (3, 6, 2),  # +Y
        (0, 4, 7),
        (0, 7, 3),  # -X
        (1, 2, 6),
        (1, 6, 5),  # +X
    ]
    return vertices, triangles


def _invert(tris: list[tuple[int, int, int]]) -> list[tuple[int, int, int]]:
    return [(a, c, b) for a, b, c in tris]


def _combine(meshes: list[Mesh]) -> Mesh:
    vertices: list[tuple[float, float, float]] = []
    triangles: list[tuple[int, int, int]] = []
    for v, t in meshes:
        offset = len(vertices)
        vertices.extend(v)
        triangles.extend((a + offset, b + offset, c + offset) for a, b, c in t)
    return vertices, triangles


def _compute(vertices: list[tuple[float, float, float]], triangles: list[tuple[int, int, int]]) -> dict:
    stats = mesh_stats(triangles)
    return compute_mass_properties_from_flags(
        vertices,
        triangles,
        manifold=stats.manifold,
        closed=stats.closed,
        oriented=stats.oriented,
    )


def test_unit_cube_and_inward_cube() -> None:
    v, t = _box_mesh(0.0, 0.0, 0.0, 1.0, 1.0, 1.0)
    props = _compute(v, t)
    assert props["volume_valid"] is True
    assert props["volume_invalid_reason"] is None
    assert math.isclose(props["surface_area"], 6.0, abs_tol=1e-12)
    assert math.isclose(props["volume"], 1.0, abs_tol=1e-12)
    assert all(math.isclose(c, 0.5, abs_tol=1e-12) for c in props["centroid"])

    props_inv = _compute(v, _invert(t))
    assert props_inv["volume_valid"] is True
    assert math.isclose(props_inv["volume"], 1.0, abs_tol=1e-12)
    assert all(math.isclose(c, 0.5, abs_tol=1e-12) for c in props_inv["centroid"])


def test_separate_1000_and_500_cubes_opposite_winding() -> None:
    cube1 = _box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    v2, t2 = _box_mesh(20.0, 0.0, 0.0, 30.0, 10.0, 5.0)
    v, t = _combine([cube1, (v2, _invert(t2))])

    props = _compute(v, t)
    assert props["volume_valid"] is True
    assert props["volume_invalid_reason"] is None
    assert math.isclose(props["volume"], 1500.0, abs_tol=1e-9)
    cx, cy, cz = props["centroid"]
    assert math.isclose(cx, (1000.0 * 5.0 + 500.0 * 25.0) / 1500.0, abs_tol=1e-9)
    assert math.isclose(cy, 5.0, abs_tol=1e-9)
    assert math.isclose(cz, (1000.0 * 5.0 + 500.0 * 2.5) / 1500.0, abs_tol=1e-9)


def test_two_1000_cubes_opposite_winding() -> None:
    cube1 = _box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    v2, t2 = _box_mesh(20.0, 0.0, 0.0, 30.0, 10.0, 10.0)
    v, t = _combine([cube1, (v2, _invert(t2))])

    props = _compute(v, t)
    assert props["volume_valid"] is True
    assert props["volume_invalid_reason"] is None
    assert math.isclose(props["volume"], 2000.0, abs_tol=1e-9)
    cx, cy, cz = props["centroid"]
    assert math.isclose(cx, 15.0, abs_tol=1e-9)
    assert math.isclose(cy, 5.0, abs_tol=1e-9)
    assert math.isclose(cz, 5.0, abs_tol=1e-9)


def test_cube_with_cavity_wound_like_outer_shell() -> None:
    outer = _box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    cavity = _box_mesh(1.0, 1.0, 1.0, 5.0, 5.0, 5.0)
    v, t = _combine([outer, cavity])

    props = _compute(v, t)
    assert props["volume_valid"] is True
    assert props["volume_invalid_reason"] is None
    assert math.isclose(props["volume"], 936.0, abs_tol=1e-9)
    expected_c = (1000.0 * 5.0 - 64.0 * 3.0) / 936.0
    assert all(math.isclose(c, expected_c, abs_tol=1e-9) for c in props["centroid"])


def test_cube_with_inward_wound_cavity() -> None:
    outer = _box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    vc, tc = _box_mesh(3.0, 3.0, 3.0, 7.0, 7.0, 7.0)
    v, t = _combine([outer, (vc, _invert(tc))])

    props = _compute(v, t)
    assert props["volume_valid"] is True
    assert math.isclose(props["volume"], 936.0, abs_tol=1e-9)
    assert all(math.isclose(c, 5.0, abs_tol=1e-9) for c in props["centroid"])


def test_overlapping_and_coincident_cubes_mark_invalid() -> None:
    cube1 = _box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    cube2 = _box_mesh(5.0, 0.0, 0.0, 15.0, 10.0, 10.0)
    v, t = _combine([cube1, cube2])
    props = _compute(v, t)
    assert props["volume_valid"] is False
    assert props["volume"] is None
    assert props["centroid"] is None
    assert props["volume_invalid_reason"] == "ambiguous-shells"

    v_dup, t_dup = _combine([cube1, _box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0)])
    props_dup = _compute(v_dup, t_dup)
    assert props_dup["volume_valid"] is False
    assert props_dup["volume_invalid_reason"] == "ambiguous-shells"


def test_crossing_bars_and_pierced_plate_mark_invalid() -> None:
    # 100x10x10 and 10x100x10 bars crossing at origin (real union 19000, sum 20000).
    bar_x = _box_mesh(-50.0, -5.0, -5.0, 50.0, 5.0, 5.0)
    bar_y = _box_mesh(-5.0, -50.0, -5.0, 5.0, 50.0, 5.0)
    v_cross, t_cross = _combine([bar_x, bar_y])
    props_cross = _compute(v_cross, t_cross)
    assert props_cross["volume_valid"] is False
    assert props_cross["volume"] is None
    assert props_cross["centroid"] is None
    assert props_cross["volume_invalid_reason"] == "ambiguous-shells"

    # Non-coplanar crossing bars shifted in Z.
    bar_y_shifted = _box_mesh(-5.0, -50.0, -3.0, 5.0, 50.0, 7.0)
    v_shift, t_shift = _combine([bar_x, bar_y_shifted])
    props_shift = _compute(v_shift, t_shift)
    assert props_shift["volume_valid"] is False
    assert props_shift["volume_invalid_reason"] == "ambiguous-shells"

    # 100x100x2 plate pierced by a 4x4x40 pin (real union 20608, sum 20640).
    plate = _box_mesh(-50.0, -50.0, -1.0, 50.0, 50.0, 1.0)
    pin = _box_mesh(-2.0, -2.0, -20.0, 2.0, 2.0, 20.0)
    v_pin, t_pin = _combine([plate, pin])
    props_pin = _compute(v_pin, t_pin)
    assert props_pin["volume_valid"] is False
    assert props_pin["volume"] is None
    assert props_pin["centroid"] is None
    assert props_pin["volume_invalid_reason"] == "ambiguous-shells"


def test_open_shell_and_empty_mesh() -> None:
    v, t = _box_mesh(0.0, 0.0, 0.0, 1.0, 1.0, 1.0)
    props_open = _compute(v, t[:10])
    assert props_open["volume_valid"] is False
    assert props_open["volume_invalid_reason"] == "open-shell"
    assert math.isclose(props_open["surface_area"], 5.0, abs_tol=1e-12)

    props_empty = _compute([], [])
    assert props_empty["volume_valid"] is False
    assert props_empty["volume_invalid_reason"] == "empty-mesh"
    assert props_empty["surface_area"] == 0.0


def _regular_tetrahedron(scale: float, offset: tuple[float, float, float]) -> Mesh:
    ox, oy, oz = offset
    vertices = [
        (ox + scale, oy + scale, oz + scale),
        (ox + scale, oy - scale, oz - scale),
        (ox - scale, oy + scale, oz - scale),
        (ox - scale, oy - scale, oz + scale),
    ]
    triangles = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]
    return vertices, triangles


def test_three_level_nested_shells_exact_volume_and_centroid() -> None:
    outer = _box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0)
    cavity = _box_mesh(2.0, 2.0, 2.0, 8.0, 8.0, 8.0)
    island = _box_mesh(4.0, 4.0, 4.0, 6.0, 6.0, 6.0)
    v, t = _combine([outer, cavity, island])
    props = _compute(v, t)
    assert props["volume_valid"] is True
    assert props["volume_invalid_reason"] is None
    assert math.isclose(props["volume"], 792.0, abs_tol=1e-9)
    assert all(math.isclose(c, 5.0, abs_tol=1e-9) for c in props["centroid"])


def test_many_disjoint_tetrahedra_exact_properties() -> None:
    count = 1_000
    v, t = _combine([_regular_tetrahedron(1.0, (m * 10.0, 0.0, 0.0)) for m in range(count)])
    props = compute_mass_properties_from_flags(v, t, manifold=True, closed=True, oriented=True)
    assert props["volume_valid"] is True
    assert props["volume_invalid_reason"] is None
    assert math.isclose(props["volume"], count * (8.0 / 3.0), abs_tol=1e-7)
    cx, cy, cz = props["centroid"]
    assert math.isclose(cx, (count - 1) * 5.0, abs_tol=1e-7)
    assert math.isclose(cy, 0.0, abs_tol=1e-9)
    assert math.isclose(cz, 0.0, abs_tol=1e-9)


def test_concentric_shells_exceeding_pair_budget_fail_closed() -> None:
    # 100 concentric tetrahedra produce 4,950 > MAX_OVERLAPPING_SHELL_PAIRS (4,096)
    v, t = _combine(
        [_regular_tetrahedron(1.0 + 0.05 * m, (0.0, 0.0, 0.0)) for m in range(100)]
    )
    props = compute_mass_properties_from_flags(v, t, manifold=True, closed=True, oriented=True)
    assert props["volume_valid"] is False
    assert props["volume"] is None
    assert props["centroid"] is None
    assert props["volume_invalid_reason"] == "shell-complexity-limit"
    assert props["surface_area"] > 0.0


def _uv_sphere_mesh(
    cx: float,
    cy: float,
    cz: float,
    r: float,
    stacks: int,
    slices: int,
) -> Mesh:
    verts: list[tuple[float, float, float]] = [(cx, cy, cz + r)]
    for i in range(1, stacks):
        phi = math.pi * i / stacks
        sp = math.sin(phi)
        cp = math.cos(phi)
        for j in range(slices):
            theta = 2.0 * math.pi * j / slices
            verts.append(
                (
                    cx + r * sp * math.cos(theta),
                    cy + r * sp * math.sin(theta),
                    cz + r * cp,
                )
            )
    verts.append((cx, cy, cz - r))
    south = len(verts) - 1
    tris: list[tuple[int, int, int]] = []
    for j in range(slices):
        jn = (j + 1) % slices
        tris.append((0, 1 + j, 1 + jn))
    for i in range(stacks - 2):
        row0 = 1 + i * slices
        row1 = 1 + (i + 1) * slices
        for j in range(slices):
            jn = (j + 1) % slices
            tris.append((row0 + j, row1 + j, row1 + jn))
            tris.append((row0 + j, row1 + jn, row0 + jn))
    last_row = 1 + (stacks - 2) * slices
    for j in range(slices):
        jn = (j + 1) % slices
        tris.append((last_row + j, south, last_row + jn))
    return verts, tris


def _cylinder_mesh(r: float, z0: float, z1: float, segs: int) -> Mesh:
    verts: list[tuple[float, float, float]] = [(0.0, 0.0, z0), (0.0, 0.0, z1)]
    for j in range(segs):
        ang = 2.0 * math.pi * j / segs
        x = r * math.cos(ang)
        y = r * math.sin(ang)
        verts.append((x, y, z0))
        verts.append((x, y, z1))
    tris: list[tuple[int, int, int]] = []
    for j in range(segs):
        jn = (j + 1) % segs
        b0 = 2 + 2 * j
        t0 = b0 + 1
        b1 = 2 + 2 * jn
        t1 = b1 + 1
        tris.append((0, b1, b0))
        tris.append((1, t0, t1))
        tris.append((b0, b1, t1))
        tris.append((b0, t1, t0))
    return verts, tris


def _u_prism_mesh(z0: float, z1: float) -> Mesh:
    poly = [
        (0.0, 0.0),
        (10.0, 0.0),
        (10.0, 10.0),
        (8.0, 10.0),
        (8.0, 2.0),
        (2.0, 2.0),
        (2.0, 10.0),
        (0.0, 10.0),
    ]
    n = len(poly)
    verts = [(x, y, z0) for x, y in poly] + [(x, y, z1) for x, y in poly]
    cap_tris = [
        (0, 1, 4),
        (0, 4, 5),
        (1, 2, 3),
        (1, 3, 4),
        (0, 5, 6),
        (0, 6, 7),
    ]
    tris: list[tuple[int, int, int]] = []
    for a, b, c in cap_tris:
        tris.append((a, c, b))
    for a, b, c in cap_tris:
        tris.append((a + n, b + n, c + n))
    for i in range(n):
        j = (i + 1) % n
        tris.append((i, j, j + n))
        tris.append((i, j + n, i + n))
    return verts, tris


def test_concentric_nested_shells() -> None:
    s0 = _box_mesh(0.0, 0.0, 0.0, 20.0, 20.0, 20.0)
    v1, t1 = _box_mesh(2.0, 2.0, 2.0, 18.0, 18.0, 18.0)
    s1 = (v1, _invert(t1))
    s2 = _box_mesh(4.0, 4.0, 4.0, 16.0, 16.0, 16.0)
    v3, t3 = _box_mesh(6.0, 6.0, 6.0, 14.0, 14.0, 14.0)
    s3 = (v3, _invert(t3))

    v, t = _combine([s2, s0, s3, s1])
    props = _compute(v, t)
    assert props["volume_valid"] is True
    assert props["volume_invalid_reason"] is None
    assert math.isclose(props["volume"], 5120.0, abs_tol=1e-9)
    assert all(math.isclose(c, 10.0, abs_tol=1e-9) for c in props["centroid"])

    radii = [6.0, 10.0, 2.0, 8.0, 4.0]
    spheres = [_uv_sphere_mesh(0.0, 0.0, 0.0, r, 6, 10) for r in radii]
    expected_vol = 0.0
    for idx, r in enumerate([10.0, 8.0, 6.0, 4.0, 2.0]):
        sv, st = _uv_sphere_mesh(0.0, 0.0, 0.0, r, 6, 10)
        sp = _compute(sv, st)
        expected_vol += (1.0 if idx % 2 == 0 else -1.0) * sp["volume"]
    sv, st = _combine(spheres)
    s_props = _compute(sv, st)
    assert s_props["volume_valid"] is True
    assert math.isclose(s_props["volume"], expected_vol, abs_tol=1e-9)
    assert all(abs(c) < 1e-9 for c in s_props["centroid"])


def test_thin_walled_hollow_cylinder() -> None:
    segs = 64
    outer = _cylinder_mesh(10.0, 0.0, 20.0, segs)
    vi, ti = _cylinder_mesh(9.5, 0.5, 19.5, segs)
    v, t = _combine([outer, (vi, _invert(ti))])

    props = _compute(v, t)
    assert props["volume_valid"] is True
    assert props["volume_invalid_reason"] is None
    poly_factor = 0.5 * segs * math.sin(2.0 * math.pi / segs)
    expected_vol = poly_factor * (10.0 * 10.0 * 20.0 - 9.5 * 9.5 * 19.0)
    assert math.isclose(props["volume"], expected_vol, abs_tol=1e-9)
    cx, cy, cz = props["centroid"]
    assert abs(cx) < 1e-9 and abs(cy) < 1e-9
    assert math.isclose(cz, 10.0, abs_tol=1e-9)


def test_multi_void_solid() -> None:
    outer = _box_mesh(0.0, 0.0, 0.0, 100.0, 100.0, 100.0)
    meshes: list[Mesh] = []
    idx = 0
    for ix in range(3):
        for iy in range(3):
            for iz in range(3):
                x0 = 15.0 + ix * 30.0
                y0 = 15.0 + iy * 30.0
                z0 = 15.0 + iz * 30.0
                bv, bt = _box_mesh(x0, y0, z0, x0 + 10.0, y0 + 10.0, z0 + 10.0)
                meshes.append((bv, _invert(bt)) if idx % 2 == 0 else (bv, bt))
                idx += 1
    meshes.insert(13, outer)
    v, t = _combine(meshes)

    props = _compute(v, t)
    assert props["volume_valid"] is True
    assert props["volume_invalid_reason"] is None
    assert math.isclose(props["volume"], 973_000.0, abs_tol=1e-9)
    assert all(math.isclose(c, 50.0, abs_tol=1e-9) for c in props["centroid"])


def test_concave_non_containing_aabb_overlap() -> None:
    u_shape = _u_prism_mesh(0.0, 4.0)
    cube = _box_mesh(3.0, 3.0, 1.0, 7.0, 7.0, 3.0)

    v1, t1 = _combine([u_shape, cube])
    props1 = _compute(v1, t1)
    assert props1["volume_valid"] is True
    assert math.isclose(props1["volume"], 240.0, abs_tol=1e-9)

    outer = _box_mesh(-2.0, -2.0, -2.0, 12.0, 12.0, 6.0)
    v2, t2 = _combine([outer, u_shape, cube])
    props2 = _compute(v2, t2)
    assert props2["volume_valid"] is True
    assert math.isclose(props2["volume"], 1328.0, abs_tol=1e-9)


def test_near_touching_ambiguous_shells() -> None:
    outer = _box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0)

    v_touch, t_touch = _combine([outer, _box_mesh(0.0, 1.0, 1.0, 5.0, 5.0, 5.0)])
    props_touch = _compute(v_touch, t_touch)
    assert props_touch["volume_valid"] is False
    assert props_touch["volume_invalid_reason"] == "ambiguous-shells"

    v_near, t_near = _combine([outer, _box_mesh(1.0, 1.0, 1e-13, 5.0, 5.0, 5.0)])
    props_near = _compute(v_near, t_near)
    assert props_near["volume_valid"] is False
    assert props_near["volume_invalid_reason"] == "ambiguous-shells"

    v_sep, t_sep = _combine([outer, _box_mesh(1.0, 1.0, 1e-4, 5.0, 5.0, 5.0)])
    props_sep = _compute(v_sep, t_sep)
    assert props_sep["volume_valid"] is True
    expected_vol = 1000.0 - 4.0 * 4.0 * (5.0 - 1e-4)
    assert math.isclose(props_sep["volume"], expected_vol, abs_tol=1e-9)


@pytest.mark.parametrize("inward_void", [True, False])
def test_thin_wall_far_from_origin_is_refused(inward_void: bool) -> None:
    # At this offset the signed-volume sum cancels and the void computes as
    # large as its container, so no nesting can be trusted.
    off, wall = 1.0e6, 0.01
    outer = _box_mesh(off, off, off, off + 1.0, off + 1.0, off + 1.0)
    vi, ti = _box_mesh(*(off + wall,) * 3, *(off + 1.0 - wall,) * 3)
    v, t = _combine([outer, (vi, _invert(ti) if inward_void else ti)])

    props = _compute(v, t)
    assert props["volume_valid"] is False
    assert props["volume_invalid_reason"] == "ambiguous-shells"


def test_bvh_depth_stays_logarithmic_on_graded_coordinates() -> None:
    # Each midpoint split of geometric spacing peels off one triangle.
    vertices: list[tuple[float, float, float]] = []
    triangles: list[tuple[int, int, int]] = []
    for i in range(600):
        x = 4.0 ** (i - 300)
        vertices += [(x, 0.0, 0.0), (x, 1.0, 0.0), (x, 0.0, 1.0)]
        triangles.append((3 * i, 3 * i + 1, 3 * i + 2))

    nodes, _ = _build_bvh(list(range(600)), vertices, triangles)

    def depth(idx: int) -> int:
        _, _, left, right, count = nodes[idx]
        return 1 if count else 1 + max(depth(left), depth(right))

    assert depth(0) <= 8


def test_multi_shell_valid_nested_and_crossing_assembly() -> None:
    outer = _box_mesh(0.0, 0.0, 0.0, 20.0, 10.0, 10.0)
    cav1 = _box_mesh(2.0, 2.0, 2.0, 6.0, 6.0, 6.0)
    cav2 = _box_mesh(12.0, 2.0, 2.0, 16.0, 6.0, 6.0)
    v_ok, t_ok = _combine([outer, cav1, cav2])
    props_ok = _compute(v_ok, t_ok)
    assert props_ok["volume_valid"] is True
    assert math.isclose(props_ok["volume"], 1872.0, abs_tol=1e-9)

    cav3 = _box_mesh(4.0, 4.0, 4.0, 8.0, 8.0, 8.0)
    v_bad, t_bad = _combine([outer, cav1, cav3])
    props_bad = _compute(v_bad, t_bad)
    assert props_bad["volume_valid"] is False
    assert props_bad["volume"] is None
    assert props_bad["centroid"] is None
    assert props_bad["volume_invalid_reason"] == "ambiguous-shells"


def test_multi_cavity_cube_exact_properties() -> None:
    meshes: list[Mesh] = [_box_mesh(0.0, 0.0, 0.0, 100.0, 100.0, 100.0)]
    cavity_vol_sum = 0.0
    cavity_mx_sum = 0.0
    cavity_my_sum = 0.0
    cavity_mz_sum = 0.0
    cavity_area_sum = 0.0
    idx = 0
    for ix in range(3):
        for iy in range(3):
            for iz in range(3):
                x0 = 5.0 + ix * 32.0
                y0 = 5.0 + iy * 32.0
                z0 = 5.0 + iz * 32.0
                side = 8.0 + (idx % 3) * 2.0
                vc, tc = _box_mesh(x0, y0, z0, x0 + side, y0 + side, z0 + side)
                meshes.append((vc, tc if idx % 2 == 0 else _invert(tc)))
                vol = side * side * side
                cavity_vol_sum += vol
                cavity_mx_sum += vol * (x0 + 0.5 * side)
                cavity_my_sum += vol * (y0 + 0.5 * side)
                cavity_mz_sum += vol * (z0 + 0.5 * side)
                cavity_area_sum += 6.0 * side * side
                idx += 1

    v, t = _combine(meshes)
    props = _compute(v, t)
    assert props["volume_valid"] is True
    assert props["volume_invalid_reason"] is None
    expected_vol = 1_000_000.0 - cavity_vol_sum
    expected_area = 60_000.0 + cavity_area_sum
    assert math.isclose(props["volume"], expected_vol, abs_tol=1e-6)
    assert math.isclose(props["surface_area"], expected_area, abs_tol=1e-6)
    cx, cy, cz = props["centroid"]
    assert math.isclose(cx, (1_000_000.0 * 50.0 - cavity_mx_sum) / expected_vol, abs_tol=1e-9)
    assert math.isclose(cy, (1_000_000.0 * 50.0 - cavity_my_sum) / expected_vol, abs_tol=1e-9)
    assert math.isclose(cz, (1_000_000.0 * 50.0 - cavity_mz_sum) / expected_vol, abs_tol=1e-9)


def test_nested_island_depth_two_exact_properties() -> None:
    outer = _box_mesh(0.0, 0.0, 0.0, 20.0, 20.0, 20.0)
    vc, tc = _box_mesh(2.0, 2.0, 2.0, 18.0, 18.0, 18.0)
    island = _box_mesh(5.0, 5.0, 5.0, 13.0, 13.0, 13.0)
    v, t = _combine([outer, (vc, _invert(tc)), island])

    props = _compute(v, t)
    assert props["volume_valid"] is True
    assert props["volume_invalid_reason"] is None
    expected_vol = 8000.0 - 4096.0 + 512.0
    expected_c = (8000.0 * 10.0 - 4096.0 * 10.0 + 512.0 * 9.0) / expected_vol
    assert math.isclose(props["volume"], expected_vol, abs_tol=1e-9)
    assert all(math.isclose(c, expected_c, abs_tol=1e-9) for c in props["centroid"])


def _regular_tetrahedron(scale: float, offset: tuple[float, float, float]) -> Mesh:
    ox, oy, oz = offset
    vertices = [
        (ox + scale, oy + scale, oz + scale),
        (ox + scale, oy - scale, oz - scale),
        (ox - scale, oy + scale, oz - scale),
        (ox - scale, oy - scale, oz + scale),
    ]
    triangles = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]
    return vertices, triangles


def test_many_disjoint_tetrahedra_exact_properties() -> None:
    count = 1_000
    v, t = _combine([_regular_tetrahedron(1.0, (m * 10.0, 0.0, 0.0)) for m in range(count)])
    props = compute_mass_properties_from_flags(v, t, manifold=True, closed=True, oriented=True)
    assert props["volume_valid"] is True
    assert props["volume_invalid_reason"] is None
    assert math.isclose(props["volume"], count * (8.0 / 3.0), abs_tol=1e-7)
    cx, cy, cz = props["centroid"]
    assert math.isclose(cx, (count - 1) * 5.0, abs_tol=1e-7)
    assert math.isclose(cy, 0.0, abs_tol=1e-9)
    assert math.isclose(cz, 0.0, abs_tol=1e-9)


def test_every_probe_point_must_agree_on_a_thin_wall() -> None:
    # The first probe alone calls this void "inside" and would accept 14 times
    # the true wall volume; a later probe lands on the container's boundary.
    x, y, z = 1.0e5, 1.0e5, -1.0e5
    near, far = 1e-6, 1e-9
    outer = _box_mesh(x, y, z, x + 1000.0, y + 1.0, z + 0.2)
    void = _box_mesh(
        x + near, y + near, z + near, x + 1000.0 - near, y + 1.0 - near, z + 0.2 - far
    )
    v, t = _combine([outer, void])
    v = [(px * 0.6 - py * 0.8, px * 0.8 + py * 0.6, pz) for px, py, pz in v]

    props = _compute(v, t)
    assert props["volume_valid"] is False
    assert props["volume"] is None
    assert props["volume_invalid_reason"] == "ambiguous-shells"
