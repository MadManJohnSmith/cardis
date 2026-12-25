"""An edge that turns back where two surfaces are almost tangent (#1238, dyn-921).

A cylinder of radius 0.3 goes almost through the wall of one of radius 1, so the
edge between them comes to the wall, turns and goes back next to itself.  Its
points have a closed form.
"""

import math

import pytest

from catpart.brep import exact_solid as es
from catpart.brep.exact_types import FaceSurface

GAP = 0.0005
REACH = 1.0 - 0.3 - GAP


def _cylinder(origin, axis, radius):
    return FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": origin, "axis": axis, "radius": radius},
        same_sense=True,
        rms_mm=0.0,
        max_mm=0.0,
        provenance="decoded",
    )


WALL = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 1.0)
BORE = _cylinder((REACH, 0.0, 0.0), (0.0, 1.0, 0.0), 0.3)


def _point(z):
    x = REACH + math.sqrt(0.09 - z * z)
    return (x, math.sqrt(1.0 - x * x), z)


@pytest.mark.parametrize(
    "heights", [(0.28, 0.02, -0.01, -0.28), (0.29, -0.01, -0.02, -0.29)]
)
def test_an_edge_that_turns_back_gets_more_points(heights):
    chain = [_point(z) for z in heights]
    with pytest.raises(es.ExactSolidError, match="edge-spline-exceeded"):
        es._chain_curve(WALL, BORE, chain, chain[0], chain[-1])
    curve = es._interpolating_curve(WALL, BORE, chain, chain[0], chain[-1])
    control = curve.control_points
    knots = es.expand_knots(curve.knots, curve.multiplicities)
    assert es._norm(es._sub(control[0], chain[0])) < 1e-9
    assert es._norm(es._sub(control[-1], chain[-1])) < 1e-9
    last = math.inf
    for step in range(201):
        x, y, z = es._evaluate_spline(control, 3, knots, step / 200.0)
        assert z < last + 1e-6
        last = z
        # On the branch with y > 0, and never on the one of the other side.
        assert math.dist((x, y, z), _point(max(min(z, 0.2999), -0.2999))) < 1e-2


def test_a_dense_chain_is_on_the_edge_and_stays_in_its_segments():
    chain = [_point(z) for z in (0.28, 0.02, -0.01, -0.28)]
    dense = es._dense_chain(WALL, BORE, chain)
    assert len(dense) > 8
    assert [point for point in dense if point in chain] == chain
    assert all(point[1] > 0.0 for point in dense)
    assert all(a[2] > b[2] for a, b in zip(dense, dense[1:]))
    for point in dense:
        assert math.dist(point, _point(point[2])) < 1e-6


def test_a_straight_edge_needs_no_point():
    plane = FaceSurface(
        entity="PLANE",
        params={"origin": (0.0, 0.0, 0.0), "normal": (0.0, 1.0, 0.0)},
        same_sense=True,
        rms_mm=0.0,
        max_mm=0.0,
        provenance="fitted",
    )
    chain = [(1.0, 0.0, 0.0), (1.0, 0.0, 1.0), (1.0, 0.0, 3.0)]
    assert es._dense_chain(WALL, plane, chain) is None


def _sheet(tilt):
    """The patch z = 0.1 x^2 + tilt y over 3 x 1 mm."""
    height = {0.0: 0.0, 1.5: 0.0, 3.0: 0.9}  # Bezier heights of 0.1 x^2
    return FaceSurface(
        entity="B_SPLINE_SURFACE_WITH_KNOTS",
        params={
            "u_degree": 2,
            "v_degree": 1,
            "control_points": tuple(
                tuple((x, y, z + tilt * y) for y in (0.0, 1.0))
                for x, z in height.items()
            ),
            "u_knots": (0.0, 1.0),
            "u_multiplicities": (3, 3),
            "v_knots": (0.0, 1.0),
            "v_multiplicities": (2, 2),
        },
        same_sense=True,
        rms_mm=0.0,
        max_mm=0.0,
        provenance="decoded",
    )


@pytest.mark.parametrize("slope", [0.0, 0.1], ids=["a-line-of-the-patch", "across"])
def test_the_edge_of_two_tangent_faces_keeps_its_vertices(slope):
    # The two sheets only cross at y = 0, but they are 1e-6 mm apart at most.
    left, right = _sheet(0.0), _sheet(1e-6)
    chain = [
        (x, 0.2 + slope * x, 0.1 * x * x) for x in (0.1, 0.6, 1.1, 1.7, 2.2, 2.9)
    ]
    _assert_keeps(left, right, chain, chain)


def test_a_short_edge_of_two_tangent_faces_stays_on_its_chord():
    # Two vertices only: 0.01 mm, where the sheet is flat within 1e-5 mm.
    chain = [(1.0, 0.3, 0.1), (1.01, 0.302, 0.1 * 1.01**2)]
    middle = tuple(0.5 * (a + b) for a, b in zip(*chain))
    _assert_keeps(_sheet(0.0), _sheet(1e-6), chain, [*chain, middle])


def _assert_keeps(left, right, chain, points):
    edge = (left, right, chain, chain[0], chain[-1])
    with es.keep_tangent_edges():
        curve = es._interpolating_curve(*edge)
    line = {
        "degree": curve.degree,
        "knots": es.expand_knots(curve.knots, curve.multiplicities),
        "control_points": curve.control_points,
    }
    for point in points:
        assert es._line_parameter(line, point)[1] < 5e-5
    start, *_, end = curve.control_points
    for control in curve.control_points:
        assert math.dist(control, start) + math.dist(control, end) < 2.0 * math.dist(
            start, end
        )
