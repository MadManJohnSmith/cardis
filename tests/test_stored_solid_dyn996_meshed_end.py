"""A corner whose stored ends disagree goes to the end the stored facets have."""

from __future__ import annotations

import math
import types

import pytest

from catpart.brep import stored_solid as ss

MESH = (1.0, 2.0, 3.0)


def _edge(end, *stated):
    return types.SimpleNamespace(ends=(end, end), stated=tuple((p, p) for p in stated))


def _mesh():
    return ss._Near([MESH], ss.SAME_POINT_MM)


def test_the_corner_goes_to_the_one_stored_end_that_the_mesh_has() -> None:
    middle = (1.0014, 2.0, 3.0)
    ends = [(_edge(MESH), 0), (_edge((1.0021, 2.0, 3.0)), 1)]
    assert ss._meshed_end(middle, ends, _mesh()) == MESH


def test_an_end_on_another_form_of_an_edge_counts() -> None:
    middle = (1.0014, 2.0, 3.0)
    ends = [(_edge((1.0021, 2.0, 3.0), MESH), 0)]
    assert ss._meshed_end(middle, ends, _mesh()) == MESH


def test_a_point_that_the_mesh_has_stays() -> None:
    point = (1.00005, 2.0, 3.0)
    assert ss._meshed_end(point, [(_edge(MESH), 0)], _mesh()) == point


def test_a_point_within_rule_3_of_the_mesh_end_stays() -> None:
    point = (1.0009, 2.0, 3.0)
    assert ss._meshed_end(point, [(_edge(MESH), 0)], _mesh()) == point


def test_with_no_stored_end_on_the_mesh_nothing_moves() -> None:
    point = (1.0014, 2.0, 3.0)
    assert ss._meshed_end(point, [(_edge((1.002, 2.0, 3.0)), 0)], _mesh()) == point


def _between(record_id, point, kind, surface):
    """An edge from vertex 1 to vertex 2 on the curve ``point``, t from 0 to 1."""
    return types.SimpleNamespace(
        record_id=record_id,
        start=1,
        end=2,
        t_start=0.0,
        t_end=1.0,
        point=point,
        ends=(point(0.0), point(1.0)),
        stated=(),
        form=types.SimpleNamespace(kind=kind),
        surface=types.SimpleNamespace(kind=surface),
    )


@pytest.mark.parametrize(("bulge", "moves"), [(2e-6, False), (5e-3, True)])
def test_a_corner_stays_when_the_move_would_put_two_edges_in_one_place(bulge, moves) -> None:
    far = (1.033, 2.0, 3.0)
    off = (1.0, 2.0028, 3.0)
    line = _between(
        10,
        lambda t: tuple(a + t * (b - a) for a, b in zip(off, far)),
        ss.LINE_FORM,
        ss.PLANE,
    )
    curve = _between(
        11,
        lambda t: (1.0 + 0.033 * t, 2.0 + bulge * math.sin(math.pi * t), 3.0),
        ss.SPLINE_FORM,
        ss.NURBS,
    )
    edges = {10: line, 11: curve}
    writer = ss._Writer(types.SimpleNamespace(edge=edges.__getitem__), "t")
    writer.place_vertices(set(edges), [], _mesh())
    assert (writer.points[1, 0] == MESH) is moves
