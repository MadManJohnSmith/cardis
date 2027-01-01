"""The mesh of a solid from the records of its store (#810, dyn-949)."""

from __future__ import annotations

import math
import random

import pytest

from catpart.brep import framed_solid, stored_mesh
from catpart.brep import stored_solid as ss
from catpart.geometry import e5_planar, framed_brep, mesh
from tests.test_framed_solid import fillet, solid_cube
from tests.test_stored_solid import HEIGHT, RADIUS, HalfBar, doubles, write
from tests.test_stored_topology import refs

#: A quarter of a turn about z and a step: the images of x, y and z, and of the origin.
QUARTER = (0, 1, 0, -1, 0, 0, 0, 0, 1, 7, -3, 2)
#: The same with the image of z on the other side, so it is a mirror.
MIRROR = (0, 1, 0, -1, 0, 0, 0, 0, -1, 7, -3, 2)


def volume(body: e5_planar.PlanarBodyMesh) -> float:
    return mesh.signed_volume(body.vertices, body.triangles, precise=True)


def moved_bar(move=QUARTER) -> HalfBar:
    """The bar, with its round side stored in another place and moved to its own."""
    bar = HalfBar()
    base = bar.add(
        0xC9,
        # The point that QUARTER takes to the origin, and the axes that it takes to x and y.
        b"\x80"
        + doubles(3, 7, -2, 0, -1, 0, 1, 0, 0, RADIUS, 0, 2 * math.pi * RADIUS, -9, 99, 1.0, 1.0),
    )
    bar.records[bar.round] = (ss.MOVED, refs(base) + doubles(*move))
    return bar


def test_a_round_bar_is_closed_and_has_the_volume_of_its_arcs() -> None:
    body = stored_mesh.decode(HalfBar().records)
    stats = mesh.mesh_stats(body.triangles)
    assert stats.closed and stats.manifold and stats.oriented
    assert len(set(body.triangle_face_ids)) == len(body.face_ids) == 4
    exact = math.pi * RADIUS**2 / 2.0 * HEIGHT
    # A chord of 15 degrees or less loses at most this part of a round section.
    step = math.pi / 12.0
    assert exact * math.sin(step) / step <= volume(body) < exact
    for x, y, z in body.vertices:
        assert -1e-9 <= z <= HEIGHT + 1e-9
        assert abs(math.hypot(x, y) - RADIUS) <= 1e-9 or abs(y) <= 1e-9


def test_a_moved_surface_is_at_its_place() -> None:
    usual, moved = (stored_mesh.decode(bar.records) for bar in (HalfBar(), moved_bar()))
    assert volume(moved) == pytest.approx(volume(usual), rel=1e-12)
    surface = ss.Store(moved_bar().records).surface(moved_bar().round)
    assert surface.frame[0] == pytest.approx((0, 0, 0))
    assert surface.frame[3] == pytest.approx((0, 0, 1))
    assert not write(moved_bar()).refusal


@pytest.mark.parametrize(
    "move", [MIRROR, (*QUARTER[:8], 2, *QUARTER[9:]), (*QUARTER[:11], math.inf), QUARTER[:11]]
)
def test_a_move_that_was_not_seen_gives_no_mesh(move) -> None:
    assert stored_mesh.decode(moved_bar(move).records) is None


def test_a_surface_in_another_place_gives_no_mesh() -> None:
    assert stored_mesh.decode(moved_bar((*QUARTER[:9], 7.2, -3, 2)).records) is None


STILL = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)


def _cube_with_a_moved_plane(move=STILL, ones: bytes = b"\x05" * 4) -> bytes:
    """The framed cube with the plane of one face behind a ``0x3d`` record."""
    records, _points, _groups = solid_cube()
    base = records.add(*records.rows[0])
    records.rows[0] = (0x3D, (base,), doubles(-9, -9, 9, 9) + ones + doubles(*move), b"")
    return records.part(True)


def test_the_framed_route_asks_this_module_after_a_refusal() -> None:
    part = _cube_with_a_moved_plane()
    records = framed_solid.read_framed_records(part)
    assert e5_planar._decode_records(framed_brep.adapt_records(records)) is None
    body = framed_brep.decode(part)
    assert (len(body.vertices), len(body.triangles)) == (8, 12)
    assert volume(body) == pytest.approx(1000.0)


@pytest.mark.parametrize(
    "change", [(STILL, b"\x05\x05\x05\x09"), ((*STILL[:9], 0.5, 0.5, 0.5),)]
)
def test_a_framed_move_out_of_its_law_gives_no_mesh(change) -> None:
    assert framed_brep.decode(_cube_with_a_moved_plane(*change)) is None


def test_a_move_is_only_read_in_the_form_with_ids() -> None:
    tail = doubles(-9, -9, 9, 9) + b"\x05" * 4 + doubles(*STILL)
    assert framed_solid._moved_surface(1, tail, True) == doubles(*STILL)
    assert framed_solid._moved_surface(1, tail, False) is None


def test_a_line_in_space_is_a_profile() -> None:
    tail = doubles(1, 2, 3, 0, 0.6, 0.8, 1.0, -5.0, 10.0)
    store = ss.Store({1: (0x82, framed_solid._named(()) + framed_solid._space_line(0, tail, True))})
    point, knots, _curve = store._profile(1)
    assert knots == (-5.0, 10.0)
    for t in (-5.0, 0.0, 2.5, 10.0):
        assert point(t) == pytest.approx((1.0, 2.0 + 0.6 * t, 3.0 + 0.8 * t))


@pytest.mark.parametrize(
    "numbers",
    [
        (1, 2, 3, 0, 0.6, 0.9, 1.0, -5.0, 10.0),
        (1, 2, 3, 0, 0.6, 0.8, 2.0, -5.0, 10.0),
        (1, 2, 3, 0, 0.6, 0.8, 1.0, 10.0, -5.0),
        (1, 2, math.nan, 0, 0.6, 0.8, 1.0, -5.0, 10.0),
    ],
)
def test_a_line_in_space_out_of_its_law_is_not_read(numbers) -> None:
    assert framed_solid._space_line(0, doubles(*numbers), True) is None


def test_an_arc_too_wide_for_a_spline_still_has_points() -> None:
    angle = math.radians(177.0)
    payload = fillet((3.0, 3.0), angle, 3.0)
    assert ss._swept(ss.FILLET, payload) is None
    surface = stored_mesh._wide_fillet(payload)
    for share in (0.0, 0.3, 0.5, 1.0):
        expected = (5.0, 3.0 * math.cos(share * angle), 3.0 * math.sin(share * angle))
        assert surface.point(5.0, 3.0 * share) == pytest.approx(expected, abs=1e-9)
    assert stored_mesh._wide_fillet(fillet((3.0, 3.0), math.radians(179.5), 3.0)) is None


def _cut(*loops) -> tuple[stored_mesh._Plane, float]:
    """The loops cut in triangles, and the area of these."""
    plane = stored_mesh._Plane([p for loop in loops for p in loop])
    for loop in loops:
        ids = [plane.insert(p) for p in loop]
        for a, b in zip(ids, ids[1:] + ids[:1]):
            plane.fix(a, b)
    p = plane.points
    areas = [stored_mesh._side(*(p[i] for i in t)) / 2.0 for t in plane.inside()]
    assert all(area > 0.0 for area in areas)
    return plane, sum(areas)




@pytest.mark.parametrize("seed", range(20))
def test_the_triangles_fill_the_loops_and_not_the_holes(seed: int) -> None:
    rng = random.Random(seed)
    spokes = [2.0 * math.pi * i / 40 for i in range(40)]
    outer = [(r * math.cos(a), r * math.sin(a)) for a in spokes for r in (rng.uniform(3, 9),)]
    hole = [(1.0, 1.0), (1.0, -1.0), (0.0, -1.0), (-1.0, -1.0), (-1.0, 1.0)]
    _plane, area = _cut(outer, hole)
    around = sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(outer, outer[1:] + outer[:1])) / 2.0
    assert area == pytest.approx(around - 4.0)


def test_loops_that_cross_are_refused() -> None:
    square = [(0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0)]
    with pytest.raises(ss.Unread, match="mesh-"):
        _cut(square, [(2.0, 2.0), (6.0, 2.0), (6.0, 3.0)])


def test_damaged_records_never_raise() -> None:
    usual = HalfBar().records
    rng = random.Random(946)
    for _ in range(300):
        records = dict(usual)
        for record_id in rng.sample(sorted(records), 2):
            kind, payload = records[record_id]
            broken = bytearray(payload)
            if broken:
                broken[rng.randrange(len(broken))] = rng.randrange(256)
            records[record_id] = kind, bytes(broken)
        body = stored_mesh.decode(records)
        assert body is None or mesh.mesh_stats(body.triangles).closed


def test_a_search_for_a_place_far_away_stops() -> None:
    """A distance that keeps falling cannot hold the export for ever."""
    calls = []

    def falling(t: float) -> float:
        calls.append(t)
        return 1e12 - t

    stored_mesh._lowest(falling, 0.0, 1.0)
    assert len(calls) <= 1 + 2 * stored_mesh._MAX_MOVES
