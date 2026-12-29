"""Analytic quadric intersections and truncated-SVD corner refit (dyn-10).

The fixtures live near ``X = -4682 mm``: every tolerance here is absolute
millimetres at that offset, so the suite pins the float64 cancellation
behaviour the exact emitter needs, not just local geometry.  Everything
is synthetic and CI-safe (no OCCT, no corpus, no files).
"""

from __future__ import annotations

import math

import pytest

from catpart.brep.exact_types import FaceSurface
from catpart.brep.quadric_intersections import (
    CornerRefitResult,
    IntersectionCurve,
    SignedDistanceEval,
    evaluate_bspline_curve,
    intersect_analytic_pair,
    sample_bspline_curve,
    signed_distance,
    solve_corner_svd,
    unit_gradient,
)

X = -4682.0
Y = 731.0
Z = 17.0
G1 = 1e-9


# ---------------------------------------------------------------------------
# Surface / curve helpers
# ---------------------------------------------------------------------------


def _surface(entity: str, params: dict) -> FaceSurface:
    return FaceSurface(
        entity=entity,
        params=params,
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=0.0,
    )


def _plane(origin: tuple[float, float, float], normal: tuple[float, float, float]) -> FaceSurface:
    return _surface("PLANE", {"origin": origin, "normal": normal})


def _cylinder(
    origin: tuple[float, float, float],
    axis: tuple[float, float, float],
    radius: float,
) -> FaceSurface:
    return _surface(
        "CYLINDRICAL_SURFACE", {"origin": origin, "axis": axis, "radius": radius}
    )


def _cone(
    origin: tuple[float, float, float],
    axis: tuple[float, float, float],
    radius: float,
    semi_angle: float,
) -> FaceSurface:
    return _surface(
        "CONICAL_SURFACE",
        {"origin": origin, "axis": axis, "radius": radius, "semi_angle": semi_angle},
    )


def _sphere(
    center: tuple[float, float, float], radius: float
) -> FaceSurface:
    return _surface("SPHERICAL_SURFACE", {"center": center, "radius": radius})


def _torus(
    origin: tuple[float, float, float],
    axis: tuple[float, float, float],
    major: float,
    minor: float,
) -> FaceSurface:
    return _surface(
        "TOROIDAL_SURFACE",
        {
            "origin": origin,
            "axis": axis,
            "major_radius": major,
            "minor_radius": minor,
        },
    )


def _norm(point: tuple[float, float, float]) -> float:
    return math.sqrt(sum(component * component for component in point))


def _sub(
    first: tuple[float, float, float], second: tuple[float, float, float]
) -> tuple[float, float, float]:
    return (
        first[0] - second[0],
        first[1] - second[1],
        first[2] - second[2],
    )


def _distance(
    first: tuple[float, float, float], second: tuple[float, float, float]
) -> float:
    return _norm(_sub(first, second))


def _curve_points(
    curve: IntersectionCurve, count: int = 32
) -> list[tuple[float, float, float]]:
    """Independent dense sampling of an analytic or B-spline intersection."""
    if curve.entity == "LINE":
        origin = curve.params["origin"]
        direction = curve.params["direction"]
        return [
            origin,
            tuple(origin[i] + 5.0 * direction[i] for i in range(3)),
        ]
    if curve.entity == "CIRCLE":
        center = curve.params["center"]
        axis = curve.params["axis"]
        radius = curve.params["radius"]
        first = _perpendicular(axis)
        second = _cross(axis, first)
        return [
            tuple(
                center[i]
                + radius
                * (
                    math.cos(2.0 * math.pi * index / count) * first[i]
                    + math.sin(2.0 * math.pi * index / count) * second[i]
                )
                for i in range(3)
            )
            for index in range(count)
        ]
    if curve.entity == "ELLIPSE":
        center = curve.params["center"]
        axis = curve.params["axis"]
        major_dir = curve.params["major_dir"]
        major = curve.params["major_radius"]
        minor = curve.params["minor_radius"]
        second = _cross(axis, major_dir)
        return [
            tuple(
                center[i]
                + major * math.cos(2.0 * math.pi * index / count) * major_dir[i]
                + minor * math.sin(2.0 * math.pi * index / count) * second[i]
                for i in range(3)
            )
            for index in range(count)
        ]
    return sample_bspline_curve(curve.params, samples_per_span=8)


def _cross(
    first: tuple[float, float, float], second: tuple[float, float, float]
) -> tuple[float, float, float]:
    return (
        first[1] * second[2] - first[2] * second[1],
        first[2] * second[0] - first[0] * second[2],
        first[0] * second[1] - first[1] * second[0],
    )


def _perpendicular(
    axis: tuple[float, float, float]
) -> tuple[float, float, float]:
    unit = tuple(component / _norm(axis) for component in axis)
    base = min(
        ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
        key=lambda candidate: abs(sum(candidate[i] * unit[i] for i in range(3))),
    )
    product = _cross(unit, base)
    length = _norm(product)
    return tuple(component / length for component in product)  # type: ignore[return-value]


def _assert_curve_residuals(
    curve: IntersectionCurve,
    surface_a: FaceSurface,
    surface_b: FaceSurface,
    tolerance: float,
) -> None:
    points = _curve_points(curve)
    residual_a = max(abs(signed_distance(surface_a, point)) for point in points)
    residual_b = max(abs(signed_distance(surface_b, point)) for point in points)
    assert residual_a <= tolerance, f"residual A {residual_a:.3e} > {tolerance:.3e}"
    assert residual_b <= tolerance, f"residual B {residual_b:.3e} > {tolerance:.3e}"
    assert curve.max_residual_a_mm <= tolerance
    assert curve.max_residual_b_mm <= tolerance


def _check_gradient(
    surface: FaceSurface, point: tuple[float, float, float]
) -> None:
    gradient = unit_gradient(surface, point)
    assert _norm(gradient) == pytest.approx(1.0, abs=1e-12)
    epsilon = 1e-6
    forward = tuple(point[i] + epsilon * gradient[i] for i in range(3))
    backward = tuple(point[i] - epsilon * gradient[i] for i in range(3))
    derivative = (
        signed_distance(surface, forward) - signed_distance(surface, backward)
    ) / (2.0 * epsilon)
    assert derivative == pytest.approx(1.0, abs=1e-5)


# ---------------------------------------------------------------------------
# Signed distance and gradient
# ---------------------------------------------------------------------------


def test_signed_distance_and_gradient_plane() -> None:
    surface = _plane((X, Y, Z), (1.0, 0.0, 0.0))
    point = (X + 2.5, Y + 3.0, Z - 7.0)
    assert signed_distance(surface, point) == pytest.approx(2.5, abs=G1)
    assert unit_gradient(surface, point) == (1.0, 0.0, 0.0)
    _check_gradient(surface, point)


def test_signed_distance_and_gradient_cylinder() -> None:
    surface = _cylinder((X, Y, Z), (0.0, 0.0, 1.0), 10.0)
    assert signed_distance(surface, (X + 6.0, Y + 8.0, Z + 4.0)) == pytest.approx(
        0.0, abs=G1
    )
    assert signed_distance(surface, (X + 3.0, Y + 4.0, Z + 1.0)) == pytest.approx(
        -5.0, abs=G1
    )
    gradient = unit_gradient(surface, (X + 6.0, Y + 8.0, Z + 4.0))
    assert gradient == pytest.approx((0.6, 0.8, 0.0), abs=1e-12)
    _check_gradient(surface, (X + 6.0, Y + 8.0, Z + 4.0))


def test_signed_distance_and_gradient_cone() -> None:
    alpha = math.radians(30.0)
    surface = _cone((X, Y, Z), (0.0, 0.0, 1.0), 0.0, alpha)
    on_generatrix = (X + 5.0, Y, Z + 5.0 / math.tan(alpha))
    assert signed_distance(surface, on_generatrix) == pytest.approx(0.0, abs=G1)
    _check_gradient(surface, on_generatrix)
    assert signed_distance(surface, (X, Y, Z + 10.0)) == pytest.approx(-5.0, abs=G1)
    assert signed_distance(surface, (X, Y, Z - 10.0)) == pytest.approx(10.0, abs=G1)


def test_signed_distance_and_gradient_cone_with_radius_at_origin() -> None:
    alpha = math.radians(20.0)
    surface = _cone((X, Y, Z), (0.0, 0.0, 1.0), 5.0, alpha)
    height = 8.0
    radius = 5.0 + height * math.tan(alpha)
    point = (X + radius * math.cos(0.7), Y + radius * math.sin(0.7), Z + height)
    assert signed_distance(surface, point) == pytest.approx(0.0, abs=G1)
    _check_gradient(surface, point)


def test_signed_distance_and_gradient_sphere() -> None:
    surface = _sphere((X, Y, Z), 10.0)
    assert signed_distance(surface, (X + 6.0, Y + 8.0, Z)) == pytest.approx(0.0, abs=G1)
    assert signed_distance(surface, (X + 3.0, Y + 4.0, Z)) == pytest.approx(-5.0, abs=G1)
    assert signed_distance(surface, (X, Y, Z)) == pytest.approx(-10.0, abs=G1)
    _check_gradient(surface, (X + 3.0, Y + 4.0, Z))


def test_signed_distance_and_gradient_torus() -> None:
    surface = _torus((X, Y, Z), (0.0, 0.0, 1.0), 20.0, 5.0)
    assert signed_distance(surface, (X + 20.0, Y, Z + 5.0)) == pytest.approx(0.0, abs=G1)
    assert signed_distance(surface, (X + 25.0, Y, Z)) == pytest.approx(0.0, abs=G1)
    assert signed_distance(surface, (X + 15.0, Y, Z)) == pytest.approx(0.0, abs=G1)
    assert signed_distance(surface, (X, Y, Z)) == pytest.approx(15.0, abs=G1)
    _check_gradient(surface, (X + 20.0, Y, Z + 5.0))


def test_distance_evaluator_namespace() -> None:
    surface = _cylinder((X, Y, Z), (0.0, 0.0, 1.0), 10.0)
    point = (X + 12.0, Y, Z)
    assert SignedDistanceEval.signed_distance(surface, point) == pytest.approx(2.0)
    assert SignedDistanceEval.unit_gradient(surface, point) == (1.0, 0.0, 0.0)


# ---------------------------------------------------------------------------
# Corner refit
# ---------------------------------------------------------------------------


def test_corner_three_planes_rank3() -> None:
    corner = (X, Y, Z)
    surfaces = [
        _plane((X, Y, Z), (1.0, 0.0, 0.0)),
        _plane((X, Y, Z), (0.0, 1.0, 0.0)),
        _plane((X, Y, Z), (0.0, 0.0, 1.0)),
    ]
    result = solve_corner_svd(surfaces, (X + 1e-4, Y - 2e-4, Z + 3e-4))
    assert isinstance(result, CornerRefitResult)
    assert result.refusal is None
    assert result.converged
    assert result.rank == 3
    assert result.shift_mm == pytest.approx(math.sqrt(14e-8), abs=1e-12)
    assert _distance(result.point, corner) <= 1e-9
    assert result.max_surface_residual_mm <= 1e-9


def test_corner_two_face_edge_rank2() -> None:
    surfaces = [
        _plane((X, Y, Z), (1.0, 0.0, 0.0)),
        _plane((X, Y, Z), (0.0, 0.0, 1.0)),
    ]
    result = solve_corner_svd(surfaces, (X + 4e-4, Y + 2.0, Z - 5e-4))
    assert result.refusal is None
    assert result.rank == 2
    assert result.point[0] == pytest.approx(X, abs=1e-9)
    assert result.point[2] == pytest.approx(Z, abs=1e-9)
    assert result.point[1] == pytest.approx(Y + 2.0, abs=1e-12)
    assert result.max_surface_residual_mm <= 1e-9


def test_corner_nearly_parallel_planes_rank2() -> None:
    angle = math.radians(0.0004)
    surfaces = [
        _plane((X, Y, Z), (0.0, 0.0, 1.0)),
        _plane((X, Y, Z), (0.0, math.sin(angle), math.cos(angle))),
        _plane((X, Y, Z), (1.0, 0.0, 0.0)),
    ]
    result = solve_corner_svd(surfaces, (X + 1e-4, Y + 2e-4, Z + 3e-4))
    assert result.refusal is None
    assert result.rank == 2
    assert result.max_surface_residual_mm <= 1e-8


def test_corner_antiparallel_normals_rank3() -> None:
    surfaces = [
        _plane((X, Y, Z), (0.0, 0.0, 1.0)),
        _plane((X, Y, Z), (0.0, 0.0, -1.0)),
        _plane((X, Y, Z), (0.0, 1.0, 0.0)),
        _plane((X, Y, Z), (1.0, 0.0, 0.0)),
    ]
    result = solve_corner_svd(surfaces, (X + 2e-4, Y - 3e-4, Z + 1e-4))
    assert result.refusal is None
    assert result.rank == 3
    assert _distance(result.point, (X, Y, Z)) <= 1e-9
    assert result.max_surface_residual_mm <= 1e-9


def test_corner_g1_tangent_cap_side_fillet_rank2() -> None:
    radius = 5.0
    cap = _plane((X, Y, Z), (0.0, 0.0, 1.0))
    side = _plane((X, Y, Z), (0.0, 1.0, 0.0))
    fillet = _cylinder((X, Y, Z + radius), (0.0, 1.0, 0.0), radius)
    result = solve_corner_svd(
        [cap, side, fillet], (X, Y + 1e-4, Z + 2e-4)
    )
    assert result.refusal is None
    assert result.converged
    assert result.rank == 2
    assert result.shift_mm <= 5e-4
    assert _distance(result.point, (X, Y, Z)) <= 1e-10
    assert result.max_surface_residual_mm <= 1e-10


def test_corner_rejects_shift_above_limit() -> None:
    surfaces = [
        _plane((X, Y, Z), (1.0, 0.0, 0.0)),
        _plane((X, Y, Z), (0.0, 1.0, 0.0)),
        _plane((X, Y, Z), (0.0, 0.0, 1.0)),
    ]
    result = solve_corner_svd(
        surfaces, (X + 0.01, Y, Z), max_shift_mm=2e-3
    )
    assert result.refusal is not None
    assert "shift" in result.refusal
    assert not result.converged
    assert result.shift_mm > 2e-3


def test_corner_rejects_inconsistent_surfaces() -> None:
    surfaces = [
        _plane((X, Y, Z), (1.0, 0.0, 0.0)),
        _plane((X + 1.0, Y, Z), (1.0, 0.0, 0.0)),
        _plane((X, Y, Z), (0.0, 1.0, 0.0)),
    ]
    result = solve_corner_svd(surfaces, (X, Y + 1e-4, Z))
    assert result.refusal is not None
    assert "residual" in result.refusal
    assert not result.converged
    assert result.max_surface_residual_mm > 1e-3


# ---------------------------------------------------------------------------
# Plane / plane
# ---------------------------------------------------------------------------


def test_plane_plane_line() -> None:
    first = _plane((X, Y, Z), (1.0, 0.0, 0.0))
    second = _plane((X, Y, Z), (0.0, 0.0, 1.0))
    samples = [(X, Y + 0.5, Z), (X, Y + 1.5, Z), (X, Y + 2.5, Z)]
    curve = intersect_analytic_pair(first, second, samples)
    assert curve is not None
    assert curve.entity == "LINE"
    assert curve.params["direction"] == pytest.approx((0.0, 1.0, 0.0), abs=1e-12)
    assert curve.params["origin"][0] == pytest.approx(X, abs=1e-9)
    assert curve.params["origin"][2] == pytest.approx(Z, abs=1e-9)
    _assert_curve_residuals(curve, first, second, 1e-9)


# ---------------------------------------------------------------------------
# Plane / cylinder
# ---------------------------------------------------------------------------


def test_plane_cylinder_circle() -> None:
    cylinder = _cylinder((X, Y, Z), (0.0, 0.0, 1.0), 10.0)
    plane = _plane((X, Y, Z + 5.0), (0.0, 0.0, 1.0))
    samples = [
        (X + 10.0 * math.cos(angle), Y + 10.0 * math.sin(angle), Z + 5.0)
        for angle in (0.0, 0.7, 1.4)
    ]
    curve = intersect_analytic_pair(plane, cylinder, samples)
    assert curve is not None
    assert curve.entity == "CIRCLE"
    assert curve.params["center"] == pytest.approx((X, Y, Z + 5.0), abs=1e-9)
    assert curve.params["radius"] == pytest.approx(10.0, abs=1e-12)
    assert not curve.is_tangent
    _assert_curve_residuals(curve, plane, cylinder, 1e-9)


def test_plane_cylinder_ellipse() -> None:
    cylinder = _cylinder((X, Y, Z), (0.0, 0.0, 1.0), 10.0)
    normal = (math.sqrt(0.5), 0.0, math.sqrt(0.5))
    plane = _plane((X, Y, Z), normal)
    samples = [
        (X + 10.0 * math.cos(angle), Y + 10.0 * math.sin(angle), Z)
        for angle in (0.0, 0.7, 1.4)
    ]
    curve = intersect_analytic_pair(plane, cylinder, samples)
    assert curve is not None
    assert curve.entity == "ELLIPSE"
    assert curve.params["major_radius"] == pytest.approx(10.0 / math.sqrt(0.5), abs=1e-9)
    assert curve.params["minor_radius"] == pytest.approx(10.0, abs=1e-9)
    _assert_curve_residuals(curve, plane, cylinder, 1e-9)


def test_plane_cylinder_g1_tangent_line() -> None:
    radius = 10.0
    cylinder = _cylinder((X, Y, Z), (0.0, 0.0, 1.0), radius)
    plane = _plane((X + radius, Y, Z), (1.0, 0.0, 0.0))
    curve = intersect_analytic_pair(plane, cylinder, [(X + radius, Y, Z + 3.0)])
    assert curve is not None
    assert curve.entity == "LINE"
    assert curve.is_tangent
    assert abs(curve.params["direction"][2]) == pytest.approx(1.0, abs=1e-12)
    assert curve.params["origin"][0] == pytest.approx(X + radius, abs=1e-9)
    _assert_curve_residuals(curve, plane, cylinder, 1e-9)


def test_plane_cylinder_secant_line_branch_selection() -> None:
    radius = 10.0
    cylinder = _cylinder((X, Y, Z), (0.0, 0.0, 1.0), radius)
    plane = _plane((X + radius / 2.0, Y, Z), (1.0, 0.0, 0.0))
    offset = math.sqrt(radius * radius - (radius / 2.0) ** 2)
    positive = intersect_analytic_pair(
        plane, cylinder, [(X + radius / 2.0, Y + offset, Z)]
    )
    negative = intersect_analytic_pair(
        plane, cylinder, [(X + radius / 2.0, Y - offset, Z)]
    )
    assert positive is not None and negative is not None
    assert positive.entity == "LINE" and negative.entity == "LINE"
    assert positive.params["origin"][1] == pytest.approx(Y + offset, abs=1e-9)
    assert negative.params["origin"][1] == pytest.approx(Y - offset, abs=1e-9)
    assert not positive.is_tangent
    _assert_curve_residuals(positive, plane, cylinder, 1e-9)
    _assert_curve_residuals(negative, plane, cylinder, 1e-9)


# ---------------------------------------------------------------------------
# Plane / cone
# ---------------------------------------------------------------------------


def test_plane_cone_circle() -> None:
    alpha = math.radians(30.0)
    cone = _cone((X, Y, Z), (0.0, 0.0, 1.0), 5.0, alpha)
    plane = _plane((X, Y, Z + 20.0), (0.0, 0.0, 1.0))
    expected_radius = 5.0 + 20.0 * math.tan(alpha)
    curve = intersect_analytic_pair(plane, cone, [(X + expected_radius, Y, Z + 20.0)])
    assert curve is not None
    assert curve.entity == "CIRCLE"
    assert curve.params["center"] == pytest.approx((X, Y, Z + 20.0), abs=1e-9)
    assert curve.params["radius"] == pytest.approx(expected_radius, abs=1e-9)
    _assert_curve_residuals(curve, plane, cone, 1e-9)


def test_plane_cone_ellipse() -> None:
    alpha = math.radians(30.0)
    cone = _cone((X, Y, Z), (0.0, 0.0, 1.0), 0.0, alpha)
    normal = (math.sqrt(0.5), 0.0, math.sqrt(0.5))
    plane = _plane((X, Y, Z + 10.0), normal)
    curve = intersect_analytic_pair(plane, cone, [(X - 5.0, Y, Z + 15.0)])
    assert curve is not None
    assert curve.entity == "ELLIPSE"
    assert curve.params["center"] == pytest.approx((X - 5.0, Y, Z + 15.0), abs=1e-9)
    assert curve.params["major_radius"] == pytest.approx(12.24744871391589, abs=1e-9)
    assert curve.params["minor_radius"] == pytest.approx(7.0710678118654755, abs=1e-9)
    _assert_curve_residuals(curve, plane, cone, 1e-9)


def test_plane_cone_tangent_generatrix() -> None:
    alpha = math.radians(30.0)
    cone = _cone((X, Y, Z), (0.0, 0.0, 1.0), 0.0, alpha)
    normal = (math.cos(alpha), 0.0, -math.sin(alpha))
    plane = _plane((X, Y, Z), normal)
    sample = (X + 2.0, Y, Z + 2.0 / math.tan(alpha))
    curve = intersect_analytic_pair(plane, cone, [sample])
    assert curve is not None
    assert curve.entity == "LINE"
    assert curve.is_tangent
    expected = (math.sin(alpha), 0.0, math.cos(alpha))
    assert abs(sum(curve.params["direction"][i] * expected[i] for i in range(3))) == pytest.approx(
        1.0, abs=1e-12
    )
    _assert_curve_residuals(curve, plane, cone, 1e-9)


def test_plane_cone_hyperbola_bspline() -> None:
    alpha = math.radians(30.0)
    cone = _cone((X, Y, Z), (0.0, 0.0, 1.0), 0.0, alpha)
    plane = _plane((X + 5.0, Y, Z), (1.0, 0.0, 0.0))
    samples = [
        (
            X + 5.0,
            Y + offset,
            Z + math.sqrt(25.0 + offset * offset) * math.tan(alpha),
        )
        for offset in (-10.0, -7.5, -5.0, -2.5, 0.0, 2.5, 5.0, 7.5, 10.0)
    ]
    curve = intersect_analytic_pair(plane, cone, samples)
    assert curve is not None
    assert curve.entity == "B_SPLINE_CURVE_WITH_KNOTS"
    _check_bspline_params(curve.params)
    assert curve.max_residual_a_mm <= 5e-5
    assert curve.max_residual_b_mm <= 5e-5
    _assert_curve_residuals(curve, plane, cone, 5e-5)


def test_plane_cone_apex_secant_generatrix() -> None:
    alpha = math.radians(30.0)
    cone = _cone((X, Y, Z), (0.0, 0.0, 1.0), 0.0, alpha)
    plane = _plane((X, Y, Z), (1.0, 0.0, 0.0))
    curve = intersect_analytic_pair(plane, cone, [(X, Y, Z + 5.0)])
    assert curve is not None
    assert curve.entity == "LINE"
    assert not curve.is_tangent
    _assert_curve_residuals(curve, plane, cone, 1e-9)


# ---------------------------------------------------------------------------
# Plane / sphere and plane / torus
# ---------------------------------------------------------------------------


def test_plane_sphere_circle() -> None:
    sphere = _sphere((X, Y, Z), 10.0)
    plane = _plane((X, Y, Z + 4.0), (0.0, 0.0, 1.0))
    curve = intersect_analytic_pair(plane, sphere, [(X + 8.0, Y, Z + 4.0)])
    assert curve is not None
    assert curve.entity == "CIRCLE"
    assert curve.params["center"] == pytest.approx((X, Y, Z + 4.0), abs=1e-9)
    assert curve.params["radius"] == pytest.approx(math.sqrt(84.0), abs=1e-9)
    _assert_curve_residuals(curve, plane, sphere, 1e-9)


def test_plane_torus_parallel_circles() -> None:
    torus = _torus((X, Y, Z), (0.0, 0.0, 1.0), 20.0, 5.0)
    plane = _plane((X, Y, Z + 3.0), (0.0, 0.0, 1.0))
    tube = 4.0
    outer = intersect_analytic_pair(plane, torus, [(X + 24.0, Y, Z + 3.0)])
    inner = intersect_analytic_pair(plane, torus, [(X + 16.0, Y, Z + 3.0)])
    assert outer is not None and inner is not None
    assert outer.entity == "CIRCLE" and inner.entity == "CIRCLE"
    assert outer.params["radius"] == pytest.approx(20.0 + tube, abs=1e-9)
    assert inner.params["radius"] == pytest.approx(20.0 - tube, abs=1e-9)
    _assert_curve_residuals(outer, plane, torus, 1e-9)
    _assert_curve_residuals(inner, plane, torus, 1e-9)


def test_plane_torus_meridian_circle() -> None:
    torus = _torus((X, Y, Z), (0.0, 0.0, 1.0), 20.0, 5.0)
    plane = _plane((X, Y, Z), (0.0, 1.0, 0.0))
    curve = intersect_analytic_pair(plane, torus, [(X + 20.0, Y, Z)])
    assert curve is not None
    assert curve.entity == "CIRCLE"
    assert curve.params["center"] == pytest.approx((X + 20.0, Y, Z), abs=1e-9)
    assert curve.params["radius"] == pytest.approx(5.0, abs=1e-12)
    assert abs(curve.params["axis"][1]) == pytest.approx(1.0, abs=1e-12)
    _assert_curve_residuals(curve, plane, torus, 1e-9)


# ---------------------------------------------------------------------------
# Coaxial quadrics
# ---------------------------------------------------------------------------


def test_coaxial_cylinder_cone_circle() -> None:
    alpha = math.radians(30.0)
    cylinder = _cylinder((X, Y, Z), (0.0, 0.0, 1.0), 10.0)
    cone = _cone((X, Y, Z), (0.0, 0.0, 1.0), 5.0, alpha)
    height = 5.0 / math.tan(alpha)
    curve = intersect_analytic_pair(cylinder, cone, [(X + 10.0, Y, Z + height)])
    assert curve is not None
    assert curve.entity == "CIRCLE"
    assert curve.params["center"] == pytest.approx((X, Y, Z + height), abs=1e-9)
    assert curve.params["radius"] == pytest.approx(10.0, abs=1e-9)
    _assert_curve_residuals(curve, cylinder, cone, 1e-9)


def test_coaxial_cylinder_sphere_circle_selects_nearest() -> None:
    cylinder = _cylinder((X, Y, Z), (0.0, 0.0, 1.0), 10.0)
    sphere = _sphere((X, Y, Z), 15.0)
    height = math.sqrt(15.0**2 - 10.0**2)
    upper = intersect_analytic_pair(
        cylinder, sphere, [(X + 10.0, Y, Z + height)]
    )
    lower = intersect_analytic_pair(
        cylinder, sphere, [(X + 10.0, Y, Z - height)]
    )
    assert upper is not None and lower is not None
    assert upper.entity == "CIRCLE" and lower.entity == "CIRCLE"
    assert upper.params["center"][2] == pytest.approx(Z + height, abs=1e-9)
    assert lower.params["center"][2] == pytest.approx(Z - height, abs=1e-9)
    _assert_curve_residuals(upper, cylinder, sphere, 1e-9)
    _assert_curve_residuals(lower, cylinder, sphere, 1e-9)


def test_coaxial_cylinder_torus_circle() -> None:
    cylinder = _cylinder((X, Y, Z), (0.0, 0.0, 1.0), 10.0)
    torus = _torus((X, Y, Z), (0.0, 0.0, 1.0), 8.0, 5.0)
    height = math.sqrt(5.0**2 - (10.0 - 8.0) ** 2)
    curve = intersect_analytic_pair(cylinder, torus, [(X + 10.0, Y, Z + height)])
    assert curve is not None
    assert curve.entity == "CIRCLE"
    assert curve.params["center"] == pytest.approx((X, Y, Z + height), abs=1e-9)
    assert curve.params["radius"] == pytest.approx(10.0, abs=1e-9)
    _assert_curve_residuals(curve, cylinder, torus, 1e-9)


# ---------------------------------------------------------------------------
# General B-spline fallback
# ---------------------------------------------------------------------------


def _check_bspline_params(params: dict) -> None:
    assert params["degree"] == 3
    control_points = params["control_points"]
    knots = params["knots"]
    multiplicities = params["multiplicities"]
    assert len(control_points) >= 4
    assert len(knots) == len(multiplicities)
    assert all(right > left for left, right in zip(knots, knots[1:]))
    assert sum(multiplicities) == len(control_points) + params["degree"] + 1
    assert multiplicities[0] == 4 and multiplicities[-1] == 4
    for parameter in (knots[0], 0.5 * (knots[0] + knots[-1]), knots[-1]):
        point = evaluate_bspline_curve(params, parameter)
        assert all(math.isfinite(component) for component in point)


def test_general_cylinder_cylinder_t_bspline() -> None:
    first = _cylinder((X, Y, Z), (0.0, 0.0, 1.0), 10.0)
    second = _cylinder((X, Y, Z), (1.0, 0.0, 0.0), 6.0)
    samples = [
        (
            X + math.sqrt(100.0 - offset * offset),
            Y + offset,
            Z + math.sqrt(36.0 - offset * offset),
        )
        for offset in (-5.5, -4.0, -2.5, -1.0, 0.5, 2.0, 3.5, 5.0, 5.5)
    ]
    curve = intersect_analytic_pair(first, second, samples)
    assert curve is not None
    assert curve.entity == "B_SPLINE_CURVE_WITH_KNOTS"
    _check_bspline_params(curve.params)
    assert curve.max_residual_a_mm <= 5e-5
    assert curve.max_residual_b_mm <= 5e-5
    _assert_curve_residuals(curve, first, second, 5e-5)


def test_general_cylinder_cone_oblique_bspline() -> None:
    cylinder = _cylinder((X, Y, Z), (1.0, 0.0, 0.0), 5.0)
    cone = _cone((X, Y, Z), (0.0, 0.0, 1.0), 0.0, math.radians(45.0))
    samples = [
        (
            X + math.sqrt(25.0 - 2.0 * offset * offset),
            Y + offset,
            Z + math.sqrt(25.0 - offset * offset),
        )
        for offset in (-3.0, -2.25, -1.5, -0.75, 0.0, 0.75, 1.5, 2.25, 3.0)
    ]
    curve = intersect_analytic_pair(cylinder, cone, samples)
    assert curve is not None
    assert curve.entity == "B_SPLINE_CURVE_WITH_KNOTS"
    _check_bspline_params(curve.params)
    assert curve.max_residual_a_mm <= 5e-5
    assert curve.max_residual_b_mm <= 5e-5
    _assert_curve_residuals(curve, cylinder, cone, 5e-5)


def test_evaluate_bspline_curve_endpoint_clamping() -> None:
    params = {
        "degree": 3,
        "control_points": [
            (1.0, 2.0, 3.0),
            (2.0, 4.0, 3.5),
            (4.0, 4.5, 4.5),
            (6.0, 2.5, 5.0),
            (8.0, 1.0, 6.0),
        ],
        "knots": [2.0, 3.5, 5.0],
        "multiplicities": [4, 1, 4],
    }
    first_pole = params["control_points"][0]
    last_pole = params["control_points"][-1]

    # Exact endpoints match first and last control points.
    assert evaluate_bspline_curve(params, 2.0) == pytest.approx(first_pole, abs=1e-12)
    assert evaluate_bspline_curve(params, 5.0) == pytest.approx(last_pole, abs=1e-12)

    # Parameters outside [knots[0], knots[-1]] clamp to endpoints.
    assert evaluate_bspline_curve(params, -10.0) == pytest.approx(first_pole, abs=1e-12)
    assert evaluate_bspline_curve(params, 1.9999) == pytest.approx(first_pole, abs=1e-12)
    assert evaluate_bspline_curve(params, 5.0001) == pytest.approx(last_pole, abs=1e-12)
    assert evaluate_bspline_curve(params, 42.0) == pytest.approx(last_pole, abs=1e-12)

    # Interior evaluation produces finite coordinates strictly between endpoint x bounds.
    mid = evaluate_bspline_curve(params, 3.5)
    assert all(math.isfinite(coord) for coord in mid)
    assert first_pole[0] < mid[0] < last_pole[0]


# ---------------------------------------------------------------------------
# Disjoint pairs
# ---------------------------------------------------------------------------


def test_disjoint_pairs_return_none() -> None:
    parallel_planes = intersect_analytic_pair(
        _plane((X, Y, Z), (1.0, 0.0, 0.0)),
        _plane((X + 5.0, Y, Z), (1.0, 0.0, 0.0)),
        [(X, Y, Z)],
    )
    assert parallel_planes is None

    sphere_miss = intersect_analytic_pair(
        _plane((X, Y, Z + 20.0), (0.0, 0.0, 1.0)),
        _sphere((X, Y, Z), 10.0),
        [(X, Y, Z + 20.0)],
    )
    assert sphere_miss is None

    torus_miss = intersect_analytic_pair(
        _plane((X, Y, Z + 10.0), (0.0, 0.0, 1.0)),
        _torus((X, Y, Z), (0.0, 0.0, 1.0), 20.0, 5.0),
        [(X, Y, Z + 10.0)],
    )
    assert torus_miss is None

    coaxial_cylinders = intersect_analytic_pair(
        _cylinder((X, Y, Z), (0.0, 0.0, 1.0), 10.0),
        _cylinder((X, Y, Z), (0.0, 0.0, 1.0), 12.0),
        [(X + 10.0, Y, Z)],
    )
    assert coaxial_cylinders is None

    separated_spheres = intersect_analytic_pair(
        _sphere((X, Y, Z), 5.0),
        _sphere((X, Y, Z + 20.0), 5.0),
        [(X, Y, Z + 10.0)],
    )
    assert separated_spheres is None
