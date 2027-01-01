"""Surface-of-revolution meridian geometry (cp-08c).

A ``SURFACE_OF_REVOLUTION`` is parameterized by an axis placement and a
planar generatrix.  This module owns the meridian-plane half of that
contract: it turns a 2D profile ``(h, r)`` into world points, evaluates a
revolved point, and returns the signed distance/gradient the exact-STEP
emitter needs for face orientation, corner refit and edge projection.

Profiles are stored in the ``FaceSurface`` params as plain JSON-safe
dictionaries in the meridian plane ``(h, r)``, where ``h`` is the axial
coordinate and ``r >= 0`` the radius:

``{"kind": "line", "origin": [h, r], "direction": [dh, dr]}``
``{"kind": "circle", "center": [h, r], "radius": R}``
``{"kind": "bspline", "degree": p, "control_points": [[h, r], ...],
   "knots": [...], "multiplicities": [...]}``

The STEP parameterization used by :func:`surface_point` is
``S(u, v) = origin + h(v) axis + r(v) (cos u ref + sin u second)`` with
``second = axis x ref``.  Its normal is therefore
``(dh, dr) -> (-dr, dh)`` in the meridian plane, which is exactly the
sign convention :func:`surface_signed_distance_gradient` returns.  The
emitter and the fitter share it, so ``ADVANCED_FACE.same_sense`` compares
the mesh winding against OCCT's own parameterization rather than an
arbitrary normal choice.
"""

from __future__ import annotations

import math

from catpart.brep.spline_geometry import (
    curve_derivative_2d,
    curve_evaluate_2d,
    curve_nearest_2d,
)

__all__ = [
    "meridian_coordinates",
    "meridian_reference",
    "profile_curve_params",
    "profile_derivative",
    "profile_evaluate",
    "profile_nearest",
    "profile_world_control_points",
    "surface_point",
    "surface_signed_distance_gradient",
]

Point2 = tuple[float, float]
Point3 = tuple[float, float, float]


def _dot(a: Point3, b: Point3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _sub(a: Point3, b: Point3) -> Point3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a: Point3, b: Point3) -> Point3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _scale(a: Point3, factor: float) -> Point3:
    return (a[0] * factor, a[1] * factor, a[2] * factor)


def _add(a: Point3, b: Point3) -> Point3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _norm(a: Point3) -> float:
    return math.sqrt(_dot(a, a))


def _unit(a: Point3) -> Point3 | None:
    length = _norm(a)
    if length <= 1e-15:
        return None
    return _scale(a, 1.0 / length)


def meridian_reference(axis: Point3) -> Point3:
    """A deterministic unit radial direction perpendicular to ``axis``."""
    axes: tuple[Point3, ...] = (
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
    )
    candidate = min(axes, key=lambda item: (abs(_dot(axis, item)), item))
    reference = _unit(_cross(candidate, axis))
    return reference if reference is not None else (1.0, 0.0, 0.0)


def meridian_coordinates(
    point: Point3, origin: Point3, axis: Point3
) -> tuple[float, float, Point3 | None]:
    """``(h, r, radial_unit)`` of a world point about an axis."""
    delta = _sub(point, origin)
    height = _dot(delta, axis)
    radial = _sub(delta, _scale(axis, height))
    radius = _norm(radial)
    if radius <= 1e-15:
        return height, 0.0, None
    return height, radius, _scale(radial, 1.0 / radius)


def profile_curve_params(profile: dict) -> dict:
    """The B-spline curve params of a ``kind == "bspline"`` profile."""
    return {
        "degree": int(profile["degree"]),
        "control_points": [
            (float(point[0]), float(point[1]))
            for point in profile["control_points"]
        ],
        "knots": [float(value) for value in profile["knots"]],
        "multiplicities": [int(value) for value in profile["multiplicities"]],
    }


def _bspline_evaluate(profile: dict, parameter: float) -> Point2:
    from catpart.brep.spline_geometry import curve_evaluate_2d

    return curve_evaluate_2d(profile_curve_params(profile), parameter)


def _bspline_derivative(profile: dict, parameter: float) -> Point2:
    from catpart.brep.spline_geometry import curve_derivative_2d

    return curve_derivative_2d(profile_curve_params(profile), parameter)


def profile_evaluate(profile: dict, parameter: float) -> Point2:
    """Evaluate a meridian profile at ``parameter``."""
    kind = profile["kind"]
    if kind == "line":
        origin = profile["origin"]
        direction = profile["direction"]
        return (
            float(origin[0]) + float(parameter) * float(direction[0]),
            float(origin[1]) + float(parameter) * float(direction[1]),
        )
    if kind == "circle":
        center = profile["center"]
        radius = float(profile["radius"])
        return (
            float(center[0]) + radius * math.sin(float(parameter)),
            float(center[1]) + radius * math.cos(float(parameter)),
        )
    return _bspline_evaluate(profile, parameter)


def profile_derivative(profile: dict, parameter: float) -> Point2:
    """``d(h, r) / d(parameter)`` of a meridian profile."""
    kind = profile["kind"]
    if kind == "line":
        direction = profile["direction"]
        return (float(direction[0]), float(direction[1]))
    if kind == "circle":
        radius = float(profile["radius"])
        return (
            radius * math.cos(float(parameter)),
            -radius * math.sin(float(parameter)),
        )
    return _bspline_derivative(profile, parameter)


def profile_nearest(
    profile: dict, height: float, radius: float
) -> tuple[float, Point2, Point2, float]:
    """Nearest meridian point and unit tangent to ``(height, radius)``.

    Returns ``(parameter, (h, r), (t_h, t_r), distance)`` with the tangent
    oriented the same way as the emitted curve.
    """
    kind = profile["kind"]
    if kind == "line":
        origin = profile["origin"]
        direction = profile["direction"]
        dh = float(direction[0])
        dr = float(direction[1])
        length = math.hypot(dh, dr)
        if length <= 1e-15:
            return 0.0, (float(origin[0]), float(origin[1])), (1.0, 0.0), math.inf
        unit_h = dh / length
        unit_r = dr / length
        offset_h = height - float(origin[0])
        offset_r = radius - float(origin[1])
        parameter = offset_h * unit_h + offset_r * unit_r
        point = (
            float(origin[0]) + parameter * unit_h,
            float(origin[1]) + parameter * unit_r,
        )
        distance = math.hypot(height - point[0], radius - point[1])
        return parameter, point, (unit_h, unit_r), distance
    if kind == "circle":
        center = profile["center"]
        circle_radius = float(profile["radius"])
        delta_h = height - float(center[0])
        delta_r = radius - float(center[1])
        if circle_radius <= 0.0:
            return 0.0, (float(center[0]), float(center[1])), (0.0, 1.0), math.inf
        angle = math.atan2(delta_h, delta_r)
        point = (
            float(center[0]) + circle_radius * math.sin(angle),
            float(center[1]) + circle_radius * math.cos(angle),
        )
        tangent = (math.cos(angle), -math.sin(angle))
        distance = abs(math.hypot(delta_h, delta_r) - circle_radius)
        return angle, point, tangent, distance
    parameters = profile_curve_params(profile)
    parameter, point, tangent, distance = curve_nearest_2d(
        parameters, (height, radius)
    )
    return parameter, point, tangent, distance


def profile_world_control_points(
    profile: dict,
    origin: Point3,
    axis: Point3,
    reference: Point3 | None = None,
) -> list[Point3]:
    """The profile curve's control points in world coordinates."""
    if reference is None:
        reference = meridian_reference(axis)
    else:
        projected = _sub(reference, _scale(axis, _dot(reference, axis)))
        reference = _unit(projected) or meridian_reference(axis)
    kind = profile["kind"]
    if kind == "line":
        local = [
            (float(profile["origin"][0]), float(profile["origin"][1])),
            (
                float(profile["origin"][0]) + float(profile["direction"][0]),
                float(profile["origin"][1]) + float(profile["direction"][1]),
            ),
        ]
    elif kind == "circle":
        # A full circle has no control points; callers special-case it.
        return []
    else:
        local = [
            (float(point[0]), float(point[1]))
            for point in profile["control_points"]
        ]
    return [
        _add(_add(origin, _scale(axis, h)), _scale(reference, r))
        for h, r in local
    ]


def surface_point(
    profile: dict,
    origin: Point3,
    axis: Point3,
    angle: float,
    parameter: float,
) -> Point3:
    """One point on the revolved surface."""
    reference = meridian_reference(axis)
    second = _cross(axis, reference)
    height, radius = profile_evaluate(profile, parameter)
    radial = _add(
        _scale(reference, radius * math.cos(angle)),
        _scale(second, radius * math.sin(angle)),
    )
    return _add(_add(origin, _scale(axis, height)), radial)


def surface_signed_distance_gradient(
    params: dict, point: Point3
) -> tuple[float, Point3]:
    """Signed distance to the revolved surface and its unit normal.

    The zero set is exact.  Away from it the value is the distance to the
    meridian tangent line at the nearest profile point (second-order
    accurate near the surface), which is what the emitter's Newton
    projections and corner solver need.

    A clamped B-spline profile has a *finite* meridian domain.  Extending
    its end tangent as an infinite line would make every point on that
    extension a zero of the signed-distance field; a Newton projection
    could then slide arbitrarily far along the tangent and evaluate
    coordinates of ``~1e9 mm``.  Outside the axial domain this function
    therefore uses the exact nearest point of the clamped profile and the
    Euclidean distance to it, so the zero set stays the finite generatrix
    and projection cannot escape along the end tangent.
    """
    origin = tuple(float(value) for value in params["origin"])
    axis = tuple(float(value) for value in params["axis"])
    profile = params["profile"]
    height, radius, radial_unit = meridian_coordinates(point, origin, axis)
    parameters: dict | None = None
    if profile.get("kind") == "bspline":
        # Every fitted B-spline profile is a graph r(h) with Greville
        # control abscissae, so the point's own height is the exact curve
        # parameter.  A generic nearest search can settle in a different
        # local basin on a wiggly 20-pole profile and report a far point;
        # the graph evaluation is both exact and deterministic.
        control = profile["control_points"]
        low = float(control[0][0])
        high = float(control[-1][0])
        span = high - low if high > low else 1.0
        raw_parameter = (height - low) / span
        parameter = min(1.0, max(0.0, raw_parameter))
        parameters = profile_curve_params(profile)
        q = curve_evaluate_2d(parameters, parameter)
        derivative = curve_derivative_2d(parameters, parameter)
        length = math.hypot(derivative[0], derivative[1])
        if length <= 1e-15:
            tangent = (1.0, 0.0)
        else:
            tangent = (
                derivative[0] / length,
                derivative[1] / length,
            )
        if raw_parameter < 0.0 or raw_parameter > 1.0:
            return _clamped_bspline_distance(
                axis,
                radial_unit,
                parameters,
                height,
                radius,
            )
    else:
        _parameter, q, tangent, _distance = profile_nearest(
            profile, height, radius
        )
    tangent_h, tangent_r = tangent
    normal_h = -tangent_r
    normal_r = tangent_h
    value = (height - q[0]) * normal_h + (radius - q[1]) * normal_r
    if radial_unit is None:
        radial_unit = meridian_reference(axis)
    gradient = _add(_scale(axis, normal_h), _scale(radial_unit, normal_r))
    unit_gradient = _unit(gradient)
    if unit_gradient is None:
        unit_gradient = axis
    return value, unit_gradient


def _clamped_bspline_distance(
    axis: Point3,
    radial_unit: Point3 | None,
    parameters: dict,
    height: float,
    radius: float,
) -> tuple[float, Point3]:
    """Euclidean signed distance to the clamped finite B-spline profile.

    ``height`` lies outside the profile's axial domain.  The nearest point
    on the finite curve is found in the meridian plane; the sign follows
    the outward normal there, except beyond an end cap where the distance
    is positive by definition (the surface stops at the cap circle).
    """
    parameter, q, tangent, _distance = curve_nearest_2d(
        parameters, (height, radius)
    )
    derivative = curve_derivative_2d(parameters, parameter)
    length = math.hypot(derivative[0], derivative[1])
    if length > 1e-15:
        tangent = (derivative[0] / length, derivative[1] / length)
    tangent_h, tangent_r = tangent
    normal_h = -tangent_r
    normal_r = tangent_h
    delta_h = height - q[0]
    delta_r = radius - q[1]
    distance = math.hypot(delta_h, delta_r)
    if distance <= 1e-15:
        direction_h = normal_h
        direction_r = normal_r
        value = 0.0
    else:
        along = delta_h * tangent_h + delta_r * tangent_r
        beyond_end = (
            parameter <= 1e-9 and along < 0.0
        ) or (
            parameter >= 1.0 - 1e-9 and along > 0.0
        )
        normal_component = delta_h * normal_h + delta_r * normal_r
        sign = 1.0 if beyond_end or normal_component >= 0.0 else -1.0
        value = sign * distance
        direction_h = sign * delta_h / distance
        direction_r = sign * delta_r / distance
    if radial_unit is None:
        radial_unit = meridian_reference(axis)
    gradient = _add(
        _scale(axis, direction_h), _scale(radial_unit, direction_r)
    )
    unit_gradient = _unit(gradient)
    if unit_gradient is None:
        unit_gradient = axis
    return value, unit_gradient
