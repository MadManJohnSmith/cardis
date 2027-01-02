"""The search for places where a written solid touches itself (#1853)."""

from __future__ import annotations

import pytest

from catpart.brep.solid_contacts import count_contacts


def touches_itself(text):
    return count_contacts(text) != (0, 0)


def _step(points, loops, curves=None):
    """A shell with one flat face for each loop of vertex names.

    ``curves`` gives the curve of an edge that is not straight, by its two ends.  A
    point may be the name of another one: the same vertex, for a second edge there.
    """
    lines = []

    def add(entity):
        lines.append(f"#{len(lines) + 1}={entity};")
        return f"#{len(lines)}"

    def real(value):
        return f"{value:.12G}" if "." in f"{value:.12G}" else f"{value:.12G}."

    def triple(kind, p):
        return add(f"{kind}('',({','.join(map(real, p))}))")

    axes = [triple("DIRECTION", p) for p in ((0, 0, 1), (1, 0, 0))]
    corners = {
        k: add(f"VERTEX_POINT('',{triple('CARTESIAN_POINT', p)})")
        for k, p in points.items()
        if not isinstance(p, str)
    }
    corners |= {k: corners[p] for k, p in points.items() if isinstance(p, str)}
    edges = {}

    def edge(a, b):
        if (b, a) in edges:
            return edges[b, a], ".F."
        if (a, b) not in edges:
            curve = (curves or {}).get((a, b))
            if curve is None:
                shape = add("LINE('',$,$)")
            elif curve[0] == "circle":
                place = add(f"AXIS2_PLACEMENT_3D('',{triple('CARTESIAN_POINT', curve[1])},{axes[0]},{axes[1]})")
                shape = add(f"CIRCLE('',{place},{real(curve[2])})")
            else:
                poles = ",".join(triple("CARTESIAN_POINT", p) for p in curve[1])
                shape = add(
                    f"B_SPLINE_CURVE_WITH_KNOTS('',3,({poles}),.UNSPECIFIED.,.F.,.F.,(4,4),(0.,1.),.UNSPECIFIED.)"
                )
            edges[a, b] = add(f"EDGE_CURVE('',{corners[a]},{corners[b]},{shape},.T.)")
        return edges[a, b], ".T."

    faces = []
    for loop in loops:
        sides = []
        for a, b in zip(loop, loop[1:] + loop[:1]):
            if corners[a] == corners[b]:
                continue
            ref, along = edge(a, b)
            sides.append(add(f"ORIENTED_EDGE('',*,*,{ref},{along})"))
        border = add(f"EDGE_LOOP('',({','.join(sides)}))")
        bound = add(f"FACE_OUTER_BOUND('',{border},.T.)")
        faces.append(add(f"ADVANCED_FACE('',({bound}),$,.T.)"))
    add(f"CLOSED_SHELL('',({','.join(faces)}))")
    return "\n".join(lines)


SQUARE = {"a": (0, 0, 0), "b": (10, 0, 0), "c": (10, 10, 0), "d": (0, 10, 0)}


def test_a_box_side_is_clean():
    assert not touches_itself(_step(SQUARE, [list("abcd")]))


@pytest.mark.parametrize(("height", "found"), [(0.0, True), (0.0009, True), (0.002, False)])
def test_a_corner_on_the_middle_of_a_side_makes_a_triangle_with_no_area(height, found):
    points = SQUARE | {"m": (5, height, 0)}
    assert touches_itself(_step(points, [list("abm"), list("amcd")])) is found


@pytest.mark.parametrize(("gap", "found"), [(0.0005, True), (0.05, False)])
def test_two_edges_with_the_same_ends_leave_no_face_between_them(gap, found):
    there = [(0, 0, 0), (3, 1, 0), (7, 1, 0), (10, 0, 0)]
    back = [(x, y + gap if y else 0, z) for x, y, z in reversed(there)]
    points = {"a": (0, 0, 0), "b": (10, 0, 0), "b2": "b", "a2": "a"}
    curves = {("a", "b"): ("spline", there), ("b2", "a2"): ("spline", back)}
    assert touches_itself(_step(points, [["a", "b", "b2", "a2"]], curves)) is found


@pytest.mark.parametrize(("depth", "found"), [(0.01, True), (0.0005, False)])
def test_two_edges_of_one_face_that_cross(depth, found):
    points = {
        "a": (0, 0, 0), "b": (10, 0, 0), "c": (10, 5, 0), "p": (6, 5, 0),
        "q": (5, -depth, 0), "r": (4, 5, 0), "d": (0, 5, 0),
    }  # fmt: skip
    assert touches_itself(_step(points, [list("abcpqrd")])) is found


def test_two_edges_that_cross_on_no_common_face_are_not_a_contact():
    points = {
        "a": (0, 0, 0), "b": (10, 0, 0), "c": (5, 0, 9),
        "p": (5, -5, 0), "q": (5, 5, 0), "r": (5, 0, -9),
    }  # fmt: skip
    assert not touches_itself(_step(points, [list("abc"), list("pqr")]))


def test_a_circle_that_is_tangent_to_a_side_is_not_a_contact():
    """It is 0.001 mm away for 0.2 mm, but that stretch goes with the root of the limit."""
    points = SQUARE | {"p": (10, 0, 0), "t": (20, 10, 0), "s": (20, 20, 0)}
    curve = {("b", "t"): ("circle", (10, 10, 0), 10)}
    assert not touches_itself(_step(points, [["a", "b", "t", "s"]], curve))


def test_a_border_that_goes_twice_through_a_vertex_is_pinched():
    points = SQUARE | {"m": (5, 5, 0)}
    assert touches_itself(_step(points, [["a", "b", "m", "c", "d", "m"]]))
    assert not touches_itself(_step(points, [["a", "b", "m"], ["c", "d", "m"]]))


def test_a_seam_is_not_a_pinch():
    assert not touches_itself(_step(SQUARE, [["a", "b", "c", "b"]]))
