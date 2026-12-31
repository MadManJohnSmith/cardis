"""Unit tests for ``catpart.export.properties.compute_mass_properties_from_flags``.

Covers single-component solids, multi-component opposite-winding solids,
nested cavities (both same-wound and inward-wound), overlapping/coincident
ambiguous shells, and invalid topological flags.
"""

from __future__ import annotations

import math

from catpart.export.properties import compute_mass_properties_from_flags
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


def test_boundary_probe_fallback_classifies_containment() -> None:
    from catpart.export.properties import _classify_point_in_component

    outer = _box_mesh(0.0, 0.0, 0.0, 10.0, 0.1, 10.0)
    z0 = 2e-11
    inner = _box_mesh(4.0, 0.02, z0, 6.0, 0.06, 5.0)
    v, t = _combine([outer, inner])

    a, b, c = t[12]
    p0 = (
        (v[a][0] + v[b][0] + v[c][0]) / 3.0,
        (v[a][1] + v[b][1] + v[c][1]) / 3.0,
        (v[a][2] + v[b][2] + v[c][2]) / 3.0,
    )
    assert (
        _classify_point_in_component(
            p0, v, t, list(range(12)), [0.0, 0.0, 0.0], [10.0, 0.1, 10.0]
        )
        == "boundary"
    )

    props = _compute(v, t)
    assert props["volume_valid"] is True
    assert props["volume_invalid_reason"] is None
    expected_vol = 10.0 - 2.0 * 0.04 * (5.0 - z0)
    assert math.isclose(props["volume"], expected_vol, abs_tol=1e-9)
