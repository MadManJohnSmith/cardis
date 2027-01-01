"""Behaviour of the store mesher's triangulation and shell choice (dyn-949)."""

from __future__ import annotations

import math
from types import SimpleNamespace as NS

import pytest

from catpart.brep import stored_mesh
from catpart.brep import stored_solid as ss

SQUARE = [(0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0)]


def square_plane() -> tuple[stored_mesh._Plane, list[int]]:
    plane = stored_mesh._Plane(SQUARE)
    ids = [plane.insert(p) for p in SQUARE]
    for a, b in zip(ids, ids[1:] + ids[:1]):
        plane.fix(a, b)
    return plane, ids


def area(plane: stored_mesh._Plane) -> float:
    return (
        sum(stored_mesh._side(*(plane.points[i] for i in t)) for t in plane.inside())
        / 2.0
    )


def test_the_side_of_a_line_is_exact_where_floats_are_not() -> None:
    a, b = (0.0, 0.0), (1e16 + 2.0, 1e16 + 2.0)
    assert stored_mesh._side(a, b, (1.0, 1.0)) == 0
    assert stored_mesh._side(a, b, (1.0, math.nextafter(1.0, 2.0))) > 0
    assert stored_mesh._side(a, b, (1.0, math.nextafter(1.0, 0.0))) < 0


def test_a_fourth_point_on_the_circle_is_not_inside_it() -> None:
    a, b, c = (0.0, 0.0), (4.0, 0.0), (4.0, 4.0)
    assert not stored_mesh._in_circle(a, b, c, (0.0, 4.0))
    assert stored_mesh._in_circle(a, b, c, (0.0, math.nextafter(4.0, 0.0)))
    assert not stored_mesh._in_circle(a, b, c, (0.0, math.nextafter(4.0, 5.0)))


def test_a_point_is_not_taken_twice_or_on_a_fixed_side() -> None:
    plane, ids = square_plane()
    assert plane.insert(SQUARE[0]) is None
    assert plane.insert((2.0, 0.0)) is None
    new = plane.insert((2.0, 2.0))
    assert new is not None and new not in ids
    assert area(plane) == pytest.approx(16.0)


def test_a_point_on_a_free_side_cuts_both_its_triangles() -> None:
    plane, _ids = square_plane()
    before = len(plane.inside())
    assert plane.insert((2.0, 2.0)) is not None  # on a diagonal
    assert len(plane.inside()) == before + 2
    assert area(plane) == pytest.approx(16.0)


def test_a_point_far_out_of_the_first_triangle_is_refused() -> None:
    plane, _ids = square_plane()
    with pytest.raises(ss.Unread, match="mesh-point-outside"):
        plane.insert((1e6, 0.0))


def test_a_side_through_a_point_is_refused() -> None:
    points = [(0.0, 0.0), (2.0, 0.0), (4.0, 0.0), (2.0, 3.0)]
    plane = stored_mesh._Plane(points)
    ids = [plane.insert(p) for p in points]
    with pytest.raises(ss.Unread, match="mesh-"):
        plane.fix(ids[0], ids[2])


def test_a_point_seen_nearly_flat_from_a_fixed_side_is_left_out() -> None:
    plane, _ids = square_plane()
    assert plane.beside_a_fixed_side((2.0, 0.1))
    assert not plane.beside_a_fixed_side((2.0, 2.0))


def test_the_distance_to_a_chord_stops_at_its_ends() -> None:
    assert stored_mesh._off((2.0, 3.0, 0.0), (0.0, 0.0, 0.0), (4.0, 0.0, 0.0)) == 3.0
    assert stored_mesh._off((7.0, 4.0, 0.0), (0.0, 0.0, 0.0), (4.0, 0.0, 0.0)) == 5.0
    assert stored_mesh._off((3.0, 4.0, 0.0), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)) == 5.0


def test_the_lowest_place_is_found_from_a_near_guess() -> None:
    found = stored_mesh._lowest(lambda t: abs(t - 0.3), 0.0, 1.0)
    assert found == pytest.approx(0.3, abs=1e-6)


def test_the_first_place_that_is_there_is_found() -> None:
    # A swept surface stays at its border for a parameter past the end, here 2.
    found = stored_mesh._first_there(lambda t: abs(min(t, 2.0) - 2.0), 9.0, 0.0)
    assert found == pytest.approx(2.0, abs=1e-6)


def body(*shells, lumps=1):
    """A body of one lump whose cells hold ``shells``."""
    lump = NS(cells=[NS(shells=list(shells))])
    return NS(lumps=[lump] * lumps, lump_ids=[0] * lumps)


def shell(record_id: int, faces: int):
    return NS(record_id=record_id, faces=[None] * faces)


def largest(*bodies):
    return stored_mesh._largest(NS(bodies=lambda: list(bodies)))


def test_the_shell_with_the_most_faces_is_meshed() -> None:
    small, big = shell(1, 4), shell(2, 6)
    assert largest(body(small), body(big)) is big


def test_two_shells_of_the_same_size_are_not_chosen_between() -> None:
    assert largest(body(shell(1, 6)), body(shell(2, 6))) is None


def test_a_body_with_a_void_gives_no_shell() -> None:
    assert largest(body(shell(1, 6), shell(2, 4))) is None


def test_a_body_with_a_lump_that_did_not_read_is_left_out() -> None:
    broken = NS(lumps=[], lump_ids=[5])
    good = shell(2, 4)
    assert largest(broken, body(good)) is good
    assert largest(broken) is None
