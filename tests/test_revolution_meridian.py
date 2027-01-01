"""Direct tests of the meridian geometry in ``catpart.brep.revolution``."""

from __future__ import annotations

import math

import pytest

from catpart.brep import revolution as rev

ORIGIN = (1.0, -2.0, 3.0)
AXIS = (0.0, 0.6, 0.8)

LINE = {"kind": "line", "origin": [2.0, 5.0], "direction": [0.6, 0.8]}
CIRCLE = {"kind": "circle", "center": [1.0, 10.0], "radius": 2.0}
# r(h) on h in [0, 6], with Greville control abscissae.
SPLINE = {
    "kind": "bspline",
    "degree": 3,
    "control_points": [[0.0, 4.0], [2.0, 5.0], [4.0, 5.0], [6.0, 4.0]],
    "knots": [0.0, 1.0],
    "multiplicities": [4, 4],
}


def _params(profile: dict) -> dict:
    return {"origin": ORIGIN, "axis": AXIS, "profile": profile}


def _distance(a, b) -> float:
    return math.dist(a, b)


@pytest.mark.parametrize(
    ("profile", "parameter"), [(LINE, 1.5), (CIRCLE, 0.7), (SPLINE, 0.35)]
)
def test_derivative_matches_finite_difference(profile, parameter) -> None:
    step = 1e-6
    before = rev.profile_evaluate(profile, parameter - step)
    after = rev.profile_evaluate(profile, parameter + step)
    numeric = [(b - a) / (2 * step) for a, b in zip(before, after)]
    assert rev.profile_derivative(profile, parameter) == pytest.approx(numeric, abs=1e-5)


@pytest.mark.parametrize(
    ("profile", "parameter"), [(LINE, 1.5), (CIRCLE, 0.7), (SPLINE, 0.35)]
)
def test_nearest_of_a_point_on_the_profile_is_that_point(profile, parameter) -> None:
    height, radius = rev.profile_evaluate(profile, parameter)
    found, point, tangent, distance = rev.profile_nearest(profile, height, radius)
    assert found == pytest.approx(parameter, abs=1e-6)
    assert point == pytest.approx((height, radius), abs=1e-6)
    assert math.hypot(*tangent) == pytest.approx(1.0)
    assert distance == pytest.approx(0.0, abs=1e-6)


@pytest.mark.parametrize(
    ("profile", "parameter", "angle"),
    [(LINE, 1.5, 0.4), (CIRCLE, 0.7, 2.5), (SPLINE, 0.35, -1.2)],
)
def test_signed_distance_is_the_offset_along_the_gradient(profile, parameter, angle) -> None:
    on_surface = rev.surface_point(profile, ORIGIN, AXIS, angle, parameter)
    value, normal = rev.surface_signed_distance_gradient(_params(profile), on_surface)
    assert value == pytest.approx(0.0, abs=1e-6)
    assert math.hypot(*normal) == pytest.approx(1.0)
    for offset in (1e-3, -1e-3):
        moved = tuple(p + offset * n for p, n in zip(on_surface, normal))
        shifted, _ = rev.surface_signed_distance_gradient(_params(profile), moved)
        assert shifted == pytest.approx(offset, abs=1e-6)


@pytest.mark.parametrize("parameter", [0.0, 1.0])
def test_a_clamped_spline_does_not_extend_along_its_end_tangent(parameter) -> None:
    """A point on the extended tangent is not a zero of the distance."""
    end = rev.profile_evaluate(SPLINE, parameter)
    tangent = rev.profile_derivative(SPLINE, parameter)
    length = math.hypot(*tangent)
    sign = 1.0 if parameter else -1.0
    height = end[0] + sign * 3.0 * tangent[0] / length
    radius = end[1] + sign * 3.0 * tangent[1] / length
    reference = rev.meridian_reference(AXIS)
    point = tuple(
        o + height * a + radius * r for o, a, r in zip(ORIGIN, AXIS, reference)
    )
    value, normal = rev.surface_signed_distance_gradient(_params(SPLINE), point)
    assert value == pytest.approx(3.0)
    nearest = tuple(p - value * n for p, n in zip(point, normal))
    assert _distance(nearest, rev.surface_point(SPLINE, ORIGIN, AXIS, 0.0, parameter)) < 1e-6


def test_meridian_coordinates_on_the_axis_has_no_radial_direction() -> None:
    on_axis = tuple(o + 4.0 * a for o, a in zip(ORIGIN, AXIS))
    height, radius, radial = rev.meridian_coordinates(on_axis, ORIGIN, AXIS)
    assert (height, radius, radial) == (pytest.approx(4.0), 0.0, None)
    # The distance still has a unit gradient there.
    _value, normal = rev.surface_signed_distance_gradient(_params(LINE), on_axis)
    assert math.hypot(*normal) == pytest.approx(1.0)


@pytest.mark.parametrize("axis", [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), AXIS])
def test_meridian_reference_is_a_unit_normal_of_the_axis(axis) -> None:
    reference = rev.meridian_reference(axis)
    assert math.hypot(*reference) == pytest.approx(1.0)
    assert sum(a * b for a, b in zip(axis, reference)) == pytest.approx(0.0, abs=1e-12)


def test_degenerate_profiles_are_infinitely_far() -> None:
    point = {"kind": "line", "origin": [1.0, 2.0], "direction": [0.0, 0.0]}
    assert rev.profile_nearest(point, 0.0, 0.0)[3] == math.inf
    flat = {"kind": "circle", "center": [1.0, 2.0], "radius": 0.0}
    assert rev.profile_nearest(flat, 0.0, 0.0)[3] == math.inf


def test_world_control_points() -> None:
    assert rev.profile_world_control_points(CIRCLE, ORIGIN, AXIS) == []
    reference = rev.meridian_reference(AXIS)
    for profile, local in (
        (LINE, [(2.0, 5.0), (2.6, 5.8)]),
        (SPLINE, SPLINE["control_points"]),
    ):
        found = rev.profile_world_control_points(profile, ORIGIN, AXIS)
        assert len(found) == len(local)
        for point, (height, radius) in zip(found, local):
            expected = [o + height * a + radius * r for o, a, r in zip(ORIGIN, AXIS, reference)]
            assert point == pytest.approx(expected)
