"""A corner whose stored ends disagree goes to the end the stored facets have."""

from __future__ import annotations

import types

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
