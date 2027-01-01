"""Boundary-ruling strip chart for the free-form B-spline fitter (dyn-64).

Every fixture is a synthetic tessellation fine enough that the triangle
chord sag ``k h^2 / 8`` stays below the fail-closed derived gate, so a
passing fit is evidence about the chart, not about the mesh:

* a 140-degree variable-radius rolled fillet (a blend past 90 degrees);
* a curved-spine strip whose ruling direction twists along the spine;
* a doubly curved blend patch.

The negatives pin the fail-closed contract: sharp creases, non-manifold
edges, noisy patches whose best smooth fit misses the derived samples,
closed tubes and multi-loop (annulus) boundaries never get a strip chart
or a claimed surface.  Closed fixtures share their seam vertices, so the
boundary is really closed instead of a cut rectangle.
"""

from __future__ import annotations

import math
import time

import pytest

from catpart.brep.exact_types import FaceGroup
from catpart.brep.freeform_fit import (
    TARGET_RATIO,
    TOL_MM,
    _bbox_diagonal,
    _centroid,
    _control_ladders,
    _fit_chart,
    _group_triangles,
    _sub,
    _unique_points,
    analyze_freeform_group,
    ruling_strip_chart,
)
from catpart.brep.spline_geometry import surface_derivatives

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]


def _group(triangles: list[Triangle], face_id: int = 0) -> FaceGroup:
    return FaceGroup(
        face_id=face_id,
        component_id=0,
        triangles=tuple(triangles),
        provenance="record",
    )


def _grid_mesh(
    parameterisation, nu: int, nv: int
) -> tuple[list[Point], list[Triangle]]:
    vertices: list[Point] = []
    for j in range(nv + 1):
        for i in range(nu + 1):
            vertices.append(parameterisation(i / nu, j / nv))
    triangles: list[Triangle] = []
    for j in range(nv):
        for i in range(nu):
            a = j * (nu + 1) + i
            b = a + 1
            c = a + nu + 2
            d = a + nu + 1
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


def _wrapped_grid_mesh(
    parameterisation, nu: int, nv: int
) -> tuple[list[Point], list[Triangle]]:
    """Grid with a shared seam (``v`` is periodic, ``u`` is not)."""

    vertices: list[Point] = []
    for j in range(nv):
        for i in range(nu + 1):
            vertices.append(parameterisation(i / nu, j / nv))
    triangles: list[Triangle] = []
    for j in range(nv):
        for i in range(nu):
            a = j * (nu + 1) + i
            b = a + 1
            c = ((j + 1) % nv) * (nu + 1) + i + 1
            d = ((j + 1) % nv) * (nu + 1) + i
            triangles.append((a, b, c))
            triangles.append((a, c, d))
    return vertices, triangles


def _local_frame(vertices: list[Point], triangles: list[Triangle]):
    """The group's (origin, points, local points, local triangles)."""

    coordinate_triangles = _group_triangles(vertices, _group(triangles))
    points = _unique_points(coordinate_triangles)
    origin = _centroid(points)
    local_points = [_sub(point, origin) for point in points]
    local_triangles = [
        tuple(_sub(point, origin) for point in triangle)
        for triangle in coordinate_triangles
    ]
    return origin, points, local_points, local_triangles


def _fit_strip(vertices: list[Point], triangles: list[Triangle]):
    """Run only the strip chart through the full fail-closed gate stack."""

    origin, _points, local_points, local_triangles = _local_frame(
        vertices, triangles
    )
    chart = ruling_strip_chart(local_points, local_triangles)
    assert chart is not None
    assert _control_ladders(chart.parameters, len(local_points))
    attempt, _maximum, _rms = _fit_chart(
        chart,
        local_points,
        local_triangles,
        origin,
        TOL_MM * TARGET_RATIO,
        _bbox_diagonal(local_points),
        time.monotonic() + 60.0,
    )
    return chart, attempt


def _canal(u: float, v: float) -> Point:
    """140-degree rolled fillet with a nearly developable radius variation."""

    angle = math.radians(-10.0 + 140.0 * v)
    radius = 5.0 + 0.8 * u + 0.05 * u * u
    return (
        100.0 + 12.0 * u,
        200.0 + radius * math.cos(angle),
        -50.0 + radius * math.sin(angle),
    )


def _twisted_strip(u: float, v: float) -> Point:
    """Gently curved spine + ruling direction twisting along it."""

    angle = math.radians(-4.0 + 8.0 * u)
    spine = (
        200.0 * math.cos(angle),
        200.0 * math.sin(angle),
        6.0 * u,
    )
    twist = math.radians(10.0 * u)
    radial = (math.cos(angle), math.sin(angle), 0.0)
    across = (
        math.cos(twist) * radial[0],
        math.cos(twist) * radial[1],
        math.sin(twist),
    )
    width = 5.0 + 0.5 * math.sin(math.pi * u)
    offset = (v - 0.5) * width
    return (
        spine[0] + offset * across[0],
        spine[1] + offset * across[1],
        spine[2] + offset * across[2],
    )


def _double_curved_blend(u: float, v: float) -> Point:
    x = -4.0 + 8.0 * u
    y = -4.0 + 8.0 * v
    return (x, y, 0.02 * x * x - 0.005 * y * y + 0.001 * x * y)


def _l_bracket() -> tuple[list[Point], list[Triangle]]:
    vertices: list[Point] = []
    triangles: list[Triangle] = []
    count = 5
    for side in (0, 1):
        base = len(vertices)
        for j in range(count + 1):
            for i in range(count + 1):
                if side == 0:
                    vertices.append((10.0 * i / count, 10.0 * j / count, 0.0))
                else:
                    vertices.append((10.0, 10.0 * i / count, 10.0 * j / count))
        for j in range(count):
            for i in range(count):
                a = base + j * (count + 1) + i
                b = a + 1
                c = a + count + 2
                d = a + count + 1
                if side == 0:
                    triangles.append((a, b, c))
                    triangles.append((a, c, d))
                else:
                    triangles.append((a, c, b))
                    triangles.append((a, d, c))
    return vertices, triangles


@pytest.fixture(scope="module")
def fillet_fixture():
    vertices, triangles = _grid_mesh(_canal, 12, 190)
    return vertices, triangles, _fit_strip(vertices, triangles)


@pytest.fixture(scope="module")
def twisted_fixture():
    vertices, triangles = _grid_mesh(_twisted_strip, 170, 12)
    return vertices, triangles, _fit_strip(vertices, triangles)


@pytest.fixture(scope="module")
def blend_fixture():
    vertices, triangles = _grid_mesh(_double_curved_blend, 45, 45)
    return vertices, triangles, _fit_strip(vertices, triangles)


def _assert_good_fit(fixture):
    _chart, attempt = fixture[2]
    assert attempt.surface is not None, attempt.refusal
    assert attempt.max_mm <= TOL_MM * TARGET_RATIO
    assert attempt.rms_mm <= TOL_MM * TARGET_RATIO


def test_variable_radius_rolled_fillet_over_90_degrees_fits(fillet_fixture):
    _assert_good_fit(fillet_fixture)


def test_curved_spine_twisted_ruled_strip_fits(twisted_fixture):
    _assert_good_fit(twisted_fixture)


def test_double_curved_blend_fits(blend_fixture):
    _assert_good_fit(blend_fixture)


def test_analyze_freeform_group_accepts_a_blend_band():
    """End-to-end: the strip chart participates in the public entry point."""

    vertices, triangles = _grid_mesh(_canal, 12, 190)
    # Not a speed check: the default wall-clock budget can run out under load.
    attempt = analyze_freeform_group(
        vertices, _group(triangles), time_budget_s=600.0
    )
    assert attempt.surface is not None, attempt.refusal
    assert attempt.max_mm <= TOL_MM * TARGET_RATIO


def test_strip_chart_is_fold_free_on_a_blend(fillet_fixture):
    """The boundary frame must be injective: every triangle keeps one sign."""

    vertices, triangles, (chart, _attempt) = fillet_fixture
    _origin, _points, local_points, local_triangles = _local_frame(
        vertices, triangles
    )
    index = {point: position for position, point in enumerate(local_points)}
    signed = []
    for first, second, third in local_triangles:
        a = chart.parameters[index[first]]
        b = chart.parameters[index[second]]
        c = chart.parameters[index[third]]
        signed.append(
            (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
        )
    positive = sum(1 for value in signed if value > 0.0)
    negative = sum(1 for value in signed if value < 0.0)
    assert positive + negative == len(signed)
    assert min(positive, negative) == 0


def test_fitted_patch_has_a_non_degenerate_jacobian(fillet_fixture):
    _chart, attempt = fillet_fixture[2]
    assert attempt.surface is not None
    params = attempt.surface.params
    cross_norms = []
    for i in range(9):
        for j in range(9):
            derivative_u, derivative_v = surface_derivatives(
                params, i / 8.0, j / 8.0
            )
            cross = (
                derivative_u[1] * derivative_v[2]
                - derivative_u[2] * derivative_v[1],
                derivative_u[2] * derivative_v[0]
                - derivative_u[0] * derivative_v[2],
                derivative_u[0] * derivative_v[1]
                - derivative_u[1] * derivative_v[0],
            )
            cross_norms.append(math.sqrt(sum(value * value for value in cross)))
    assert min(cross_norms) > 0.0
    assert all(math.isfinite(value) for value in cross_norms)


def test_mapper_projects_points_off_the_mesh(fillet_fixture):
    """An arbitrary point gets a finite parameter via the closest triangle."""

    vertices, triangles, (chart, _attempt) = fillet_fixture
    _origin, _points, local_points, _local = _local_frame(vertices, triangles)
    center = local_points[len(local_points) // 2]
    probe = (center[0] + 1e-4, center[1] - 1e-4, center[2] + 1e-4)
    u, v = chart.parameter(probe)
    assert math.isfinite(u) and math.isfinite(v)
    assert 0.0 <= u <= 1.0 and 0.0 <= v <= 1.0


def test_sharp_crease_is_refused_fail_closed():
    vertices, triangles = _l_bracket()
    attempt = analyze_freeform_group(vertices, _group(triangles))
    assert attempt.surface is None
    assert attempt.refusal == "sharp-crease"


def test_nonmanifold_edge_is_refused_fail_closed():
    vertices, triangles = _grid_mesh(_double_curved_blend, 5, 5)
    # Attach a third triangle to an interior edge of the grid.
    a = 2 * 6 + 2
    b = a + 1
    vertices.append((0.0, 0.0, 3.0))
    triangles.append((a, b, len(vertices) - 1))
    attempt = analyze_freeform_group(vertices, _group(triangles))
    assert attempt.surface is None
    assert attempt.refusal == "nonmanifold"


def test_noisy_out_of_tolerance_patch_is_refused_fail_closed():
    def noisy(u: float, v: float) -> Point:
        base = _double_curved_blend(u, v)
        bump = 0.05 * math.sin(9.0 * math.pi * u) * math.sin(7.0 * math.pi * v)
        return (base[0], base[1], base[2] + bump)

    vertices, triangles = _grid_mesh(noisy, 45, 45)
    # This checks why the patch is refused, not how fast: under load the
    # default wall-clock budget ran out first ("over-budget", #1660).
    attempt = analyze_freeform_group(
        vertices, _group(triangles), time_budget_s=600.0
    )
    assert attempt.surface is None
    assert attempt.refusal in {"residual", "fold", "sharp-crease"}


def test_closed_tube_has_no_strip_chart():
    def tube(u: float, v: float) -> Point:
        angle = 2.0 * math.pi * v
        return (-5.0 + 10.0 * u, 7.0 * math.cos(angle), 7.0 * math.sin(angle))

    vertices, triangles = _wrapped_grid_mesh(tube, 8, 60)
    _origin, _points, local_points, local_triangles = _local_frame(
        vertices, triangles
    )
    assert ruling_strip_chart(local_points, local_triangles) is None
    attempt = analyze_freeform_group(vertices, _group(triangles))
    assert attempt.surface is None


def test_annulus_with_two_boundary_loops_has_no_strip_chart():
    def annulus(u: float, v: float) -> Point:
        angle = 2.0 * math.pi * v
        radius = 4.0 + 6.0 * u
        return (radius * math.cos(angle), radius * math.sin(angle), 0.0)

    vertices, triangles = _wrapped_grid_mesh(annulus, 8, 60)
    _origin, _points, local_points, local_triangles = _local_frame(
        vertices, triangles
    )
    assert ruling_strip_chart(local_points, local_triangles) is None


def test_degenerate_inputs_return_none():
    assert ruling_strip_chart([], []) is None
    assert ruling_strip_chart([(0.0, 0.0, 0.0)] * 4, []) is None
    triangle = (
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
    )
    assert (
        ruling_strip_chart(
            [triangle[0], triangle[1], triangle[2]], [triangle]
        )
        is None
    )
