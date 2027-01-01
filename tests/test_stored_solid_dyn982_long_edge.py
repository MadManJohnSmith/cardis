"""A long fitted edge of a B-spline surface is written with fewer segments (dyn-982)."""

import itertools
import math

import pytest

from catpart.brep import spline_geometry
from catpart.brep import stored_solid as ss

RADIUS = 3.0
PITCH = 0.5


def _helix(turns: float) -> ss.Edge:
    def point(u: float, v: float):
        return (RADIUS * math.cos(u), RADIUS * math.sin(u), v)

    surface = ss.Surface(ss.CYLINDER, point, ())
    form = ss.Form(
        ss.SPLINE_FORM,
        0,
        lambda t: (t, PITCH * t + 1e-3 * math.sin(3.0 * t)),
        (0.0, turns * math.pi, turns * 2.0 * math.pi),
        (),
    )
    return ss.Edge(1, 1, 2, form, surface, 0.0, turns * 2.0 * math.pi)


def _apart(edge: ss.Edge, curve: dict) -> float:
    """The farthest a point of the edge is from the written curve."""
    last = curve["knots"][-1]
    dense = [spline_geometry.curve_evaluate(curve, last * i / 20000) for i in range(20001)]
    worst = 0.0
    for i in range(1, 50):
        there = edge.point(edge.t_start + (edge.t_end - edge.t_start) * i / 50)
        near = min(range(len(dense)), key=lambda k: math.dist(dense[k], there))
        a, b = last * max(near - 1, 0) / 20000, last * min(near + 1, 20000) / 20000
        for _ in range(60):
            x, y = a + (b - a) / 3.0, b - (b - a) / 3.0
            if math.dist(spline_geometry.curve_evaluate(curve, x), there) < math.dist(
                spline_geometry.curve_evaluate(curve, y), there
            ):
                b = y
            else:
                a = x
        worst = max(worst, math.dist(spline_geometry.curve_evaluate(curve, a), there))
    return worst


@pytest.mark.parametrize("turns", [1.0, -1.0])
def test_long_curve_follows_the_edge_with_far_fewer_segments(turns):
    edge = _helix(turns)
    start, end = edge.ends
    cubic = ss._fitted_curve(edge, start, end)
    long = ss._long_curve(edge, start, end)
    assert _apart(edge, long) <= ss.CURVE_TOL_MM
    assert long["control_points"][0] == start and long["control_points"][-1] == end
    assert all(a < b for a, b in itertools.pairwise(long["knots"]))
    assert sum(long["multiplicities"]) == len(long["control_points"]) + long["degree"] + 1
    assert len(long["knots"]) * 4 < len(cubic["knots"])


def test_long_curve_breaks_where_the_form_has_a_knot():
    edge = _helix(1.0)
    long = ss._long_curve(edge, *edge.ends)
    half = long["knots"][-1] / 2.0
    assert any(abs(knot - half) < 1e-3 * half for knot in long["knots"])
