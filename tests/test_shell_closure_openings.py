"""Planar caps that keep the ends of the holes open (#1204).

When the planar faces with a hole in them are missing, the mesh has the walls
of the hole as a component of its own, wound inwards. Before, each component
got its own caps, and the hole became a second solid inside the first one.
"""

from __future__ import annotations

import pytest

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
