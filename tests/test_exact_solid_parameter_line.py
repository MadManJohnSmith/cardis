"""The edge between two smooth B-spline patches is read from a parameter line."""

import math

import pytest

from catpart.brep import exact_solid as es
from catpart.brep.exact_types import FaceSurface
from catpart.brep.spline_geometry import surface_evaluate

ROOT_HALF = math.sqrt(0.5)
STATIONS = [(0.0, 0.0), (40.0, 6.0), (80.0, -9.0), (120.0, 14.0), (160.0, 0.0), (200.0, 5.0)]
RADIUS = 2.5


def _half_tube(side):
    """Half of a bent tube: a rational half circle swept along STATIONS."""
    ring = [(0.0, RADIUS), (side * RADIUS, RADIUS), (side * RADIUS, 0.0)]
    ring += [(side * RADIUS, -RADIUS), (0.0, -RADIUS)]
    return FaceSurface(
        entity="B_SPLINE_SURFACE_WITH_KNOTS",
        params={
            "u_degree": 2,
            "v_degree": 3,
            "control_points": tuple(
                tuple((x, bend + y, z) for x, bend in STATIONS) for y, z in ring
            ),
            "weights": tuple(
                (weight,) * len(STATIONS)
                for weight in (1.0, ROOT_HALF, 1.0, ROOT_HALF, 1.0)
            ),
            "u_knots": (0.0, 0.5, 1.0),
            "u_multiplicities": (3, 2, 3),
            "v_knots": (0.0, 1.0, 2.0, 3.0),
            "v_multiplicities": (4, 1, 1, 4),
        },
        same_sense=True,
        rms_mm=0.0,
        max_mm=0.0,
        provenance="decoded",
    )


def _line(point=(0.0, 0.0, RADIUS)):
    return next(es._parameter_lines(_half_tube(1.0).params, point))


def _seam(parameters):
    border = _line()
    return [
        es._evaluate_spline(border["control_points"], 3, border["knots"], value)
        for value in parameters
    ]


def _edge(points, left=None, right=None):
    return es._parameter_line_edge(
        left or _half_tube(1.0), right or _half_tube(-1.0), points, points[0], points[-1]
    )


@pytest.mark.parametrize(
    "parameters",
    [
        (0.0, 0.4, 1.0, 1.7, 2.6, 3.0),
        (0.3, 0.9, 1.0, 2.2),
        (2.7, 2.0, 1.1, 0.2),
        (3.0, 1.5, 0.0),
    ],
    ids=["whole", "inside", "backwards", "whole-backwards"],
)
def test_the_seam_of_two_half_tubes_is_their_border(parameters):
    points = _seam(parameters)
    curve = _edge(points)
    assert curve is not None and (curve.kind, curve.degree) == ("B_SPLINE", 3)
    assert (curve.start, curve.end) == (points[0], points[-1])
    assert (curve.control_points[0], curve.control_points[-1]) == (points[0], points[-1])
    assert sum(curve.multiplicities) == len(curve.control_points) + curve.degree + 1
    assert curve.max_deviation_mm <= 1e-6
    knots = es.expand_knots(curve.knots, curve.multiplicities)
    middle = es._evaluate_spline(
        curve.control_points, 3, knots, 0.5 * (knots[0] + knots[-1])
    )
    assert es._line_parameter(_line(), middle)[1] <= 1e-9


def test_the_edge_builder_uses_the_line_when_the_intersection_refuses(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise es.ExactSolidError("edge-spline-exceeded", "planted")

    monkeypatch.setattr(es, "_build_edge_curve_ladder", refuse)
    points = _seam((0.0, 1.0, 2.0, 3.0))
    left, right = _half_tube(1.0), _half_tube(-1.0)
    curve = es._build_edge_curve(left, right, points, points[0], points[-1])
    assert curve.kind == "B_SPLINE"
    off = [points[0], (points[1][0], points[1][1] + 0.01, points[1][2]), *points[2:]]
    with pytest.raises(es.ExactSolidError, match="planted"):
        es._build_edge_curve(left, right, off, points[0], points[-1])


def test_a_border_that_leaves_the_other_surface_is_refused():
    points = _seam((0.0, 1.0, 2.0, 3.0))
    moved = _half_tube(-1.0)
    grid = [list(row) for row in moved.params["control_points"]]
    # Only between the chain vertices: the ends of the seam stay in place.
    grid[0][2] = (grid[0][2][0], grid[0][2][1], grid[0][2][2] + 0.05)
    other = es.dataclasses.replace(
        moved, params={**moved.params, "control_points": tuple(map(tuple, grid))}
    )
    assert _edge([points[0], points[-1]], right=other) is None


def test_a_chain_that_goes_back_on_itself_is_refused():
    assert _edge(_seam((0.0, 2.0, 1.0, 3.0))) is None


def test_two_faces_cut_from_one_patch_meet_on_an_inner_line():
    angle = 0.6
    start = (0.0, RADIUS * math.sin(angle), RADIUS * math.cos(angle))
    line = _line(start)
    points = [
        es._evaluate_spline(line["control_points"], 3, line["knots"], value)
        for value in (0.0, 0.8, 1.9, 3.0)
    ]
    for (x, bend), point in zip((STATIONS[0], STATIONS[-1]), (points[0], points[-1])):
        assert point == pytest.approx((x, bend + start[1], start[2]), abs=1e-6)
    curve = _edge(points, right=_half_tube(1.0))
    assert curve is not None and curve.max_deviation_mm <= 1e-6


def _section(angles):
    """Points of the half circle that ends the tube, in the plane x = 0."""
    return [(0.0, RADIUS * math.sin(a), RADIUS * math.cos(a)) for a in angles]


def _end_plane():
    return FaceSurface(
        entity="PLANE",
        params={"origin": (0.0, 0.0, 0.0), "normal": (-1.0, 0.0, 0.0)},
        same_sense=True,
        rms_mm=0.0,
        max_mm=0.0,
        provenance="fitted",
    )


def test_a_rational_line_across_the_tube_is_its_circle():
    points = _section((0.3, 1.0, 1.7, 2.4))
    curve = es._build_edge_curve(_half_tube(1.0), _end_plane(), points, points[0], points[-1])
    assert curve.kind == "CIRCLE"
    assert curve.semi_axis_1 == pytest.approx(RADIUS, abs=1e-9)
    assert curve.center == pytest.approx((0.0, 0.0, 0.0), abs=1e-9)


def test_a_rational_line_that_is_no_arc_is_not_used():
    tube = _half_tube(1.0)
    # Heavier middle weights: the line across is an ellipse arc now.
    flat = tuple((w,) * len(STATIONS) for w in (1.0, 0.9, 1.0, 0.9, 1.0))
    params = {**tube.params, "weights": flat}
    lines = [line for line in es._parameter_lines(params, _section((1.0,))[0]) if line["weights"]]
    assert lines and all(es._line_circle(line) is None for line in lines)


def _wavy_tube():
    """Half of a tube with 40 spans: too long for the coarse scan."""
    tube = _half_tube(1.0)
    stations = [(10.0 * i, 12.0 * math.sin(1.1 * i)) for i in range(43)]
    spans = len(stations) - 3
    ring = [(0.0, RADIUS), (RADIUS, RADIUS), (RADIUS, 0.0)]
    ring += [(RADIUS, -RADIUS), (0.0, -RADIUS)]
    return es.dataclasses.replace(
        tube,
        params={
            **tube.params,
            "control_points": tuple(
                tuple((x, bend + y, z) for x, bend in stations) for y, z in ring
            ),
            "weights": tuple(
                (row[0],) * len(stations) for row in tube.params["weights"]
            ),
            "v_knots": tuple(float(index) for index in range(spans + 1)),
            "v_multiplicities": (4, *(1,) * (spans - 1), 4),
        },
    )


def test_a_refused_corner_on_a_long_tube_is_measured_again(monkeypatch):
    # The coarse scan is the case under test; the seeds hide it (#1233).
    monkeypatch.setattr(es, "BSPLINE_NEAREST_SPAN_SEEDS", False)
    tube = _wavy_tube()
    border = next(es._parameter_lines(tube.params, (0.0, 0.0, RADIUS)))
    points = [
        es._evaluate_spline(border["control_points"], 3, border["knots"], 0.25 * step)
        for step in range(161)
    ]
    limit = 1e-4
    missed = [p for p in points if es._surface_distance(p, tube) > limit]
    assert missed, "the coarse scan no longer misses: the test proves nothing"
    assert all(es._seed_on_surfaces((tube,), point, limit) for point in missed)
    x, y, z = missed[0]
    assert not es._seed_on_surfaces((tube,), (x, y, z + 0.01), limit)


def test_a_corner_on_a_long_tube_does_not_widen_its_edges():
    """A coarse reading of an end, 5 mm on this tube, would become the limit."""
    tube = _wavy_tube()
    border = next(es._parameter_lines(tube.params, (0.0, 0.0, RADIUS)))
    for step in range(161):
        point = es._evaluate_spline(
            border["control_points"], 3, border["knots"], 0.25 * step
        )
        assert (
            es._spline_surface_tolerance(tube, tube, (point, point))
            == es.SPLINE_SURFACE_TOLERANCE_MM
        )


def _round_tube(side):
    """A whole tube of radius 5 whose border at x = 0 closes on its seam."""
    k = 4.0 / 3.0 * math.tan(math.pi / 8.0)
    ring = [(1.0, 0.0)]
    for quarter in range(4):
        c, s = round(math.cos(quarter * math.pi / 2)), round(math.sin(quarter * math.pi / 2))
        ring += [(c * x - s * y, s * x + c * y) for x, y in ((1.0, k), (k, 1.0), (0.0, 1.0))]
    return FaceSurface(
        entity="B_SPLINE_SURFACE_WITH_KNOTS",
        params={
            "u_degree": 3,
            "v_degree": 1,
            "control_points": tuple(
                ((0.0, 5.0 * y, 5.0 * z), (side * 10.0, 5.0 * y, 5.0 * z)) for y, z in ring
            ),
            "u_knots": (0.0, 1.0, 2.0, 3.0, 4.0),
            "u_multiplicities": (4, 3, 3, 3, 4),
            "v_knots": (0.0, 1.0),
            "v_multiplicities": (2, 2),
        },
        same_sense=True,
        rms_mm=0.0,
        max_mm=0.0,
        provenance="decoded",
    )


@pytest.mark.parametrize(
    ("angles", "expected"),
    [
        ((300.0, 360.0), 60.0),
        ((360.0, 300.0), 60.0),
        ((0.0, 60.0), 60.0),
        ((270.0, 300.0, 360.0), 90.0),
        ((300.0, 330.0, 0.0), 60.0),
        ((40.0, 100.0), 60.0),
        ((330.0, 30.0), None),
    ],
)
def test_an_edge_that_ends_on_the_seam_takes_the_short_way(angles, expected):
    points = [
        surface_evaluate(_round_tube(1.0).params, angle / 90.0, 0.0) for angle in angles
    ]
    curve = _edge(points, _round_tube(1.0), _round_tube(-1.0))
    if expected is None:
        assert curve is None  # it crosses the seam: one trimmed line cannot be it
        return
    knots = es.expand_knots(curve.knots, curve.multiplicities)
    samples = [
        es._evaluate_spline(
            curve.control_points, 3, knots, knots[0] + (knots[-1] - knots[0]) * step / 64
        )
        for step in range(65)
    ]
    length = sum(map(math.dist, samples, samples[1:]))
    assert length == pytest.approx(5.0 * math.radians(expected), rel=0.02)
