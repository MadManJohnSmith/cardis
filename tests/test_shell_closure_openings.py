"""Planar caps that keep the ends of the holes open (#1204).

When the planar faces with a hole in them are missing, the mesh has the walls
of the hole as a component of its own, wound inwards. Before, each component
got its own caps, and the hole became a second solid inside the first one.
"""

from __future__ import annotations

import math
import random

import pytest

from catpart.brep import shell_closure
from catpart.brep.exact_solid import extract_closed_components
from catpart.brep.exact_types import FaceGroup
from catpart.brep.shell_closure import close_shells

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]


def _walls(
    vertices: list[Point],
    corners: list[tuple[float, float]],
    low: float,
    high: float,
    *,
    inward: bool = False,
    floor: bool = False,
) -> list[Triangle]:
    """The side walls over a CCW outline, and its bottom face if ``floor``."""
    base, count = len(vertices), len(corners)
    vertices += [(x, y, z) for z in (low, high) for x, y in corners]
    triangles = []
    for i in range(count):
        j = (i + 1) % count
        a, b, c, d = base + i, base + j, base + count + j, base + count + i
        triangles += [(a, b, c), (a, c, d)]
    if floor:
        triangles += [(base, base + i + 1, base + i) for i in range(1, count - 1)]
    return [(a, c, b) for a, b, c in triangles] if inward else triangles


def _square(x: float, y: float, side: float) -> list[tuple[float, float]]:
    return [(x, y), (x + side, y), (x + side, y + side), (x, y + side)]


def _close(vertices: list[Point], parts: list[list[Triangle]]):
    groups = tuple(
        FaceGroup(face_id=k, component_id=k, triangles=tuple(part), provenance="record")
        for k, part in enumerate(parts)
    )
    result = close_shells(vertices, groups, allow_planar_caps=True)
    volumes = [
        solid.outer.signed_volume
        for solid in extract_closed_components(result.vertices, result.face_groups).solids
    ]
    return groups, result, volumes


#: A concave hole outline, area 3.
_L_SHAPE = [(1.0, 1.0), (3.0, 1.0), (3.0, 2.0), (2.0, 2.0), (2.0, 3.0), (1.0, 3.0)]


def test_two_through_holes_stay_open() -> None:
    vertices: list[Point] = []
    parts = [
        _walls(vertices, _square(0, 0, 10), 0.0, 4.0),
        _walls(vertices, _L_SHAPE, 0.0, 4.0, inward=True),
        _walls(vertices, _square(6, 6, 2), 0.0, 4.0, inward=True),
    ]
    _groups, result, volumes = _close(vertices, parts)
    assert volumes == [pytest.approx((100 - 3 - 4) * 4.0)]
    assert [cap.area_mm2 for cap in result.planar_caps] == [pytest.approx(93.0)] * 2
    assert all(cap.volume_mm3 == pytest.approx(372.0) for cap in result.planar_caps)
    # No position is invented.
    assert list(result.vertices) == vertices


def test_blind_pocket_stays_open() -> None:
    vertices: list[Point] = []
    parts = [
        _walls(vertices, _square(0, 0, 10), 0.0, 4.0, floor=True),
        _walls(vertices, _square(2, 2, 3), 1.0, 4.0, inward=True, floor=True),
    ]
    _groups, result, volumes = _close(vertices, parts)
    assert volumes == [pytest.approx(400.0 - 27.0)]
    assert len(result.planar_caps) == 1


def test_pipe_that_misses_one_end_gets_a_ring() -> None:
    """Both loops belong to one component here; it was refused before."""
    vertices: list[Point] = []
    outer = _walls(vertices, _square(0, 0, 10), 0.0, 4.0)
    inner = _walls(vertices, _square(2, 2, 6), 0.0, 4.0, inward=True)
    ring = []
    for i in range(4):
        j = (i + 1) % 4
        ring += [(i, 8 + i, j), (j, 8 + i, 8 + j)]
    _groups, result, volumes = _close(vertices, [outer, inner, ring])
    assert volumes == [pytest.approx((100 - 36) * 4.0)]
    assert len(result.planar_caps) == 1


def test_pocket_that_also_misses_its_floor() -> None:
    vertices: list[Point] = []
    parts = [
        _walls(vertices, _square(0, 0, 10), 0.0, 4.0),
        _walls(vertices, _square(2, 2, 3), 0.0, 3.0, inward=True),
    ]
    _groups, result, volumes = _close(vertices, parts)
    assert volumes == [pytest.approx(400.0 - 27.0)]
    assert len(result.planar_caps) == 3


@pytest.mark.parametrize(
    ("low", "high", "inward"),
    [
        # No end of the hole is in the plane of a cap, so nothing can join it.
        (1.0, 3.0, True),
        # The file winds it as a body: its loops run as the ones of the block.
        (0.0, 4.0, False),
    ],
)
def test_a_shell_inside_a_capped_one_gets_no_cap(low: float, high: float, inward: bool) -> None:
    vertices: list[Point] = []
    parts = [
        _walls(vertices, _square(0, 0, 10), 0.0, 4.0),
        _walls(vertices, _square(2, 2, 3), low, high, inward=inward),
    ]
    groups, result, volumes = _close(vertices, parts)
    assert volumes == []
    assert result.planar_caps == ()
    assert result.face_groups == groups


def test_two_bodies_side_by_side_still_get_their_caps() -> None:
    vertices: list[Point] = []
    parts = [
        _walls(vertices, _square(0, 0, 2), 0.0, 4.0),
        _walls(vertices, _square(5, 0, 2), 0.0, 4.0),
    ]
    _groups, result, volumes = _close(vertices, parts)
    assert volumes == [pytest.approx(16.0)] * 2
    assert len(result.planar_caps) == 4


def test_a_cavity_that_the_file_closes_stays_a_cavity() -> None:
    vertices: list[Point] = []
    cavity = _walls(vertices, _square(2, 2, 3), 1.0, 3.0, inward=True, floor=True)
    cavity += [(4, 7, 6), (4, 6, 5)]
    parts = [cavity, _walls(vertices, _square(0, 0, 10), 0.0, 4.0)]
    _groups, result, volumes = _close(vertices, parts)
    assert volumes == [pytest.approx(400.0)]
    (solid,) = extract_closed_components(result.vertices, result.face_groups).solids
    assert [void.signed_volume for void in solid.voids] == [pytest.approx(-18.0)]


def test_a_hole_in_an_island_in_a_hole() -> None:
    vertices: list[Point] = []
    parts = [
        _walls(vertices, _square(0, 0, 10), 0.0, 4.0),
        _walls(vertices, _square(1, 1, 8), 0.0, 4.0, inward=True),
        _walls(vertices, _square(2, 2, 6), 0.0, 4.0),
        _walls(vertices, _square(3, 3, 2), 0.0, 4.0, inward=True),
    ]
    _groups, _result, volumes = _close(vertices, parts)
    assert sorted(volumes) == pytest.approx([(36 - 4) * 4.0, (100 - 64) * 4.0])


@pytest.mark.parametrize("through", [(0.0, 5.0), (-1.0, 4.0), (-1.0, 5.0)])
def test_a_hole_wall_that_goes_through_a_cap_is_refused(through: tuple[float, float]) -> None:
    """One hole is right. The wall of the other one does not end on the block."""
    vertices: list[Point] = []
    parts = [
        _walls(vertices, _square(0, 0, 10), 0.0, 4.0),
        _walls(vertices, _square(1, 1, 2), 0.0, 4.0, inward=True),
        _walls(vertices, _square(6, 6, 2), *through, inward=True),
    ]
    groups, result, _volumes = _close(vertices, parts)
    assert result.face_groups == groups
    assert not result.planar_caps


def test_two_holes_that_share_a_bridge_corner() -> None:
    """A comb of holes: the second bridge starts at a corner that has one."""
    vertices: list[Point] = []
    outline = [(0.0, 0.0), (30.0, 4.9), (30.0, 5.1), (0.0, 10.0)]
    holes = [_square(x, 4.5, 1) for x in (2.0, 5.0, 8.0, 11.0)]
    parts = [_walls(vertices, outline, 0.0, 1.0)]
    parts += [_walls(vertices, hole, 0.0, 1.0, inward=True) for hole in holes]
    _groups, result, volumes = _close(vertices, parts)
    assert volumes == [pytest.approx((0.5 * (10.0 + 0.2) * 30.0 - 4.0))]
    assert len(result.planar_caps) == 2


def test_a_vertex_on_the_cap_is_refused() -> None:
    """The wall has a corner of its own on the plane of the cap, away from the hole."""
    vertices: list[Point] = []
    block = _walls(vertices, _square(0, 0, 10), 0.0, 4.0, floor=True)
    hole = _walls(vertices, _square(1, 1, 2), 1.0, 4.0, inward=True, floor=True)
    vertices += [(7.0, 7.0, 4.0), (7.0, 8.0, 1.0), (8.0, 7.0, 1.0), (6.0, 6.0, 1.0)]
    a, b, c, d = range(len(vertices) - 4, len(vertices))
    # A spike that joins the floor of the block at one of its triangles.
    i, j, k = block.pop()
    spike = [(i, j, b), (j, k, c), (k, i, d), (i, b, d), (j, c, b), (k, d, c)]
    spike += [(b, a, d), (c, a, b), (d, a, c)]
    groups, result, _volumes = _close(vertices, [block + spike, hole])
    assert result.face_groups == groups
    assert not result.planar_caps


@pytest.mark.parametrize("seed", range(20))
def test_five_holes_anywhere(seed: int) -> None:
    rng = random.Random(seed)
    corners: list[tuple[float, float]] = []
    while len(corners) < 5:
        x, y = rng.uniform(0.2, 8.8), rng.uniform(0.2, 8.8)
        if all(max(abs(x - p), abs(y - q)) > 1.1 for p, q in corners):
            corners.append((x, y))
    vertices: list[Point] = []
    parts = [_walls(vertices, _square(0, 0, 10), 0.0, 4.0)]
    parts += [_walls(vertices, _square(x, y, 1), 0.0, 4.0, inward=True) for x, y in corners]
    _groups, _result, volumes = _close(vertices, parts)
    assert volumes == [pytest.approx(95 * 4.0)]


@pytest.mark.parametrize("low", [0.0, 1.0])
def test_a_mesh_wound_inwards_is_turned(low: float) -> None:
    vertices: list[Point] = []
    parts = [
        _walls(vertices, _square(0, 0, 10), 0.0, 4.0),
        _walls(vertices, _square(1, 1, 2), low, 4.0, inward=True),
    ]
    inwards = [[(a, c, b) for a, b, c in part] for part in parts]
    _groups, _result, volumes = _close(vertices, inwards)
    assert volumes == [pytest.approx(400 - 4 * (4.0 - low))]


def test_a_thin_plate_on_a_closed_block_gets_its_cap() -> None:
    vertices: list[Point] = []
    block = _walls(vertices, _square(-10, -10, 120), 0.0, 50.0, floor=True)
    block += [(4, 5, 6), (4, 6, 7)]
    walls = _walls(vertices, _square(0, 0, 100), 50.0, 50.005)
    # The large face comes first, so a point 0.01 mm under it is in the block.
    plate = [(12, 13, 14), (12, 14, 15), *walls]
    _groups, _result, volumes = _close(vertices, [block, plate])
    assert sorted(volumes) == pytest.approx([50.0, 120 * 120 * 50.0])


def test_a_small_hole_in_float32_on_a_large_part() -> None:
    """One corner of the hole is one float32 step off the plane."""
    vertices: list[Point] = []
    parts = [
        _walls(vertices, _square(0, 0, 1000), 0.0, 1000.0),
        _walls(vertices, _square(500, 500, 1), 0.0, 1000.0, inward=True),
    ]
    x, y, z = vertices[-1]
    vertices[-1] = (x, y, z + 1000.0 * 2.0**-23)
    _groups, _result, volumes = _close(vertices, parts)
    assert volumes == [pytest.approx(1e9 - 1000.0)]


def test_a_hole_across_a_concave_outline_is_refused() -> None:
    """The corners of the hole are inside the outline and its edges are not."""
    vertices: list[Point] = []
    outline = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (5.0, 2.0), (0.0, 10.0)]
    parts = [
        _walls(vertices, outline, 0.0, 4.0),
        _walls(vertices, [(1.0, 1.0), (9.0, 1.0), (9.0, 6.0), (1.0, 6.0)], 0.0, 4.0, inward=True),
    ]
    groups, result, _volumes = _close(vertices, parts)
    assert result.face_groups == groups


def test_a_pin_through_another_body_gets_its_cap() -> None:
    """The two bodies overlap in the file. Neither one is a hole."""
    vertices: list[Point] = []
    block = _walls(vertices, _square(0, 0, 10), 0.0, 4.0, floor=True)
    block += [(4, 5, 6), (4, 6, 7)]
    pin = _walls(vertices, _square(4, 4, 1), -5.0, 9.0, floor=True)
    _groups, _result, volumes = _close(vertices, [block, pin])
    assert sorted(volumes) == pytest.approx([14.0, 400.0])


def _cups(seed: int) -> tuple[list[Point], list[tuple[int, Triangle]]]:
    """Four cones of 1e-4 mm with their open ends at one point, tilted apart."""
    rnd = random.Random(seed)
    vertices: list[Point] = []
    flat: list[tuple[int, Triangle]] = []
    turns = [0.5 * math.pi * k + rnd.uniform(-0.2, 0.2) for k in range(4)]
    for k, turn in enumerate(turns):
        tilt = rnd.uniform(0.9, 1.45)
        normal = (
            math.sin(tilt) * math.cos(turn),
            math.sin(tilt) * math.sin(turn),
            math.cos(tilt) * (1 if k % 2 else -1),
        )
        u, v = shell_closure._plane_basis(normal)
        half = 1e-4 * rnd.uniform(0.5, 1.0), 1e-4 * rnd.uniform(0.5, 1.0)
        base = len(vertices)
        for i in range(8):
            x, y = half[0] * math.cos(i * math.pi / 4), half[1] * math.sin(i * math.pi / 4)
            vertices.append(tuple(x * p + y * q for p, q in zip(u, v)))
        vertices.append(tuple(-3e-3 * n for n in normal))
        ahead = rnd.random() < 0.5
        for i in range(8):
            a, b = base + i, base + (i + 1) % 8
            flat.append((k, (a, b, base + 8) if ahead else (b, a, base + 8)))
    return vertices, flat


def test_small_loops_that_hold_one_another_end() -> None:
    # Each loop is within 1e-3 mm of the plane of the others, and with seed 88
    # each one was inside another one: the walk to the outermost had no end.
    vertices, flat = _cups(88)
    assert shell_closure._caps_with_openings(vertices, flat, 1e-3) == []


def test_a_small_loop_that_crosses_the_plane_is_no_opening() -> None:
    vertices: list[Point] = []
    plate = _walls(vertices, _square(0, 0, 10), 0.0, 4.0)
    base, size, tilt = len(vertices), 4e-4, math.radians(80.0)
    for x, y in [(0, 0), (1, 0), (1, 1), (0, 1)]:
        vertices.append(
            (5 + size * x, 5 + size * y * math.cos(tilt), 4 + size * y * math.sin(tilt))
        )
    vertices.append((5.0, 5.0, 2.0))
    cup = [(base + (i + 1) % 4, base + i, base + 4) for i in range(4)]
    for part in (cup, [(b, a, c) for a, b, c in cup]):
        flat = [*((0, triangle) for triangle in plate), *((1, triangle) for triangle in part)]
        assert shell_closure._caps_with_openings(vertices, flat, 1e-3) == []


def test_a_hole_wall_one_float32_step_out_is_still_inside() -> None:
    """The outline is concave, so no cap joins them, and the wall is no solid."""
    vertices: list[Point] = []
    outline = [(0.0, 0.0), (1000.0, 0.0), (1000.0, 1000.0), (500.0, 200.0), (0.0, 1000.0)]
    hole = [(100.0, 100.0), (900.0, 100.0), (900.0, 600.0), (100.0, 600.0)]
    step = 1000.0 * 2.0**-23
    parts = [
        _walls(vertices, outline, 0.0, 1000.0),
        _walls(vertices, hole, -step, 1000.0 + step, inward=True),
    ]
    groups = tuple(
        FaceGroup(face_id=k, component_id=k, triangles=tuple(part), provenance="record")
        for k, part in enumerate(parts)
    )
    result = close_shells(vertices, groups, allow_planar_caps=True, tol_mm=1e-6)
    assert result.face_groups == groups


@pytest.mark.parametrize("wall_first", [False, True])
@pytest.mark.parametrize("low", [1000.0, 2000.0, -2000.0])
def test_far_from_the_origin_a_hole_wall_is_no_second_solid(low: float, wall_first: bool) -> None:
    """The float32 step grows with the coordinate, and not with the part (#1293)."""
    vertices: list[Point] = []
    step = 2.0 ** (math.floor(math.log2(abs(low))) - 23)
    parts = [
        _walls(vertices, _square(0, 0, 10), low, low + 4.0),
        _walls(vertices, _square(1, 1, 2), low - 2 * step, low + 4.0 + 2 * step, inward=True),
    ]
    groups, result, _volumes = _close(vertices, parts[::-1] if wall_first else parts)
    assert result.face_groups == groups


def test_the_solid_is_outward_without_the_orientation_step() -> None:
    vertices: list[Point] = []
    parts = [
        _walls(vertices, _square(0, 0, 10), 0.0, 4.0),
        _walls(vertices, _square(1, 1, 2), 0.0, 4.0, inward=True),
    ]
    groups = tuple(
        FaceGroup(
            face_id=k,
            component_id=k,
            triangles=tuple((a, c, b) for a, b, c in part),
            provenance="record",
        )
        for k, part in enumerate(parts)
    )
    result = close_shells(vertices, groups, allow_planar_caps=True, enable_orientation=False)
    (solid,) = extract_closed_components(result.vertices, result.face_groups).solids
    assert solid.outer.signed_volume == pytest.approx(384.0)
    assert len(result.planar_caps) == 2
