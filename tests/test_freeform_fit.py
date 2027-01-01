"""Intrinsic-UV free-form B-spline fitting (dyn-53 prototype).

The fixtures are synthetic tessellations only:

* a 220-degree variable-radius rolling-ball blend that folds over every
  PCA plane (the cp-08c graph fit must refuse it while the intrinsic
  spine chart fits it inside ``tol / 2``);
* a doubly curved saddle and a 120-degree spherical lune (both prove a
  non-planar patch that a single-chart graph cannot represent);
* a 90-degree L-bracket (sharp crease), a disconnected two-patch group,
  a smooth noisy dome and a closed tube (all must be refused).

The schema/STEP fixture reuses the fitted blend and pushes it through the
same closed-key validator and ``StepEntityArena`` writer the exact
emitter uses, then projects vertices back onto the fitted surface with
the shared evaluator.
"""

from __future__ import annotations

import math

import pytest

from catpart.brep.exact_types import FaceGroup, validate_surface_params
from catpart.brep.freeform_fit import (
    TARGET_RATIO,
    TOL_MM,
    analyze_freeform_group,
    fit_freeform_group,
    normal_chart,
    ruling_strip_chart,
    spherical_chart,
    spine_chart,
)
from catpart.brep.spline_geometry import (
    surface_evaluate,
    surface_nearest,
)
from catpart.brep.step_entities import StepEntityArena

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
    parameterisation,
    nu: int,
    nv: int,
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


def _canal(u: float, v: float) -> Point:
    """220-degree rolling-ball blend with a smoothly varying radius.

    The 25 axial levels keep the quadratic radius variation inside the
    centroid/midpoint sag budget; the 300 angular levels do the same for
    the 220-degree sweep.
    """

    angle = math.radians(-20.0 + 220.0 * v)
    radius = 5.5 + 1.5 * u + 0.2 * u * u
    return (
        5000.0 - 5.0 + 10.0 * u,
        1200.0 + radius * math.cos(angle),
        -900.0 + radius * math.sin(angle),
    )


def _saddle(u: float, v: float) -> Point:
    x = -10.0 + 20.0 * u
    y = -10.0 + 20.0 * v
    return (x, y, 0.075 * x * x - 0.003 * y * y)


def _dome(t: float, s: float) -> Point:
    theta = math.radians(30.0 + 120.0 * t)
    phi = math.radians(-60.0 + 120.0 * s)
    radius = 1.8
    return (
        100.0 + radius * math.sin(theta) * math.cos(phi),
        -50.0 + radius * math.sin(theta) * math.sin(phi),
        20.0 + radius * math.cos(theta),
    )


def _noisy_dome(t: float, s: float) -> Point:
    theta = math.radians(30.0 + 120.0 * t)
    phi = math.radians(-60.0 + 120.0 * s)
    bump = 0.01 * math.sin(10.0 * math.pi * t) * math.sin(
        8.0 * math.pi * s
    )
    radius = 1.8 + bump
    return (
        100.0 + radius * math.sin(theta) * math.cos(phi),
        -50.0 + radius * math.sin(theta) * math.sin(phi),
        20.0 + radius * math.cos(theta),
    )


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


def _normal_spread_deg(triangles: list[tuple[Point, Point, Point]]) -> float:
    normals: list[Point] = []
    stride = max(1, len(triangles) // 200)
    for triangle in triangles[::stride]:
        a, b, c = triangle
        cross = (
            (b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1]),
            (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2]),
            (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]),
        )
        length = math.sqrt(sum(value * value for value in cross))
        if length > 0.0:
            normals.append(
                (cross[0] / length, cross[1] / length, cross[2] / length)
            )
    spread = 0.0
    for i, first in enumerate(normals):
        for second in normals[i + 1:]:
            cosine = max(
                -1.0, min(1.0, sum(a * b for a, b in zip(first, second)))
            )
            spread = max(spread, math.degrees(math.acos(cosine)))
    return spread


#: These tests check what is fitted or why it is refused, not how fast: on a
#: loaded machine the default wall-clock budget ran out first ("over-budget").
NO_CLOCK_S = 600.0


@pytest.fixture(scope="module")
def fillet_fixture():
    vertices, triangles = _grid_mesh(_canal, 25, 300)
    group = _group(triangles)
    attempt = analyze_freeform_group(vertices, group, time_budget_s=NO_CLOCK_S)
    return vertices, triangles, group, attempt


@pytest.fixture(scope="module")
def saddle_fixture():
    vertices, triangles = _grid_mesh(_saddle, 200, 48)
    group = _group(triangles)
    return vertices, triangles, group, analyze_freeform_group(vertices, group, time_budget_s=NO_CLOCK_S)


@pytest.fixture(scope="module")
def dome_fixture():
    vertices, triangles = _grid_mesh(_dome, 60, 90)
    group = _group(triangles)
    return vertices, triangles, group, analyze_freeform_group(vertices, group, time_budget_s=NO_CLOCK_S)


def test_variable_radius_blend_folds_the_planar_graph(fillet_fixture):
    """cp-08c's graph must refuse it; the intrinsic spine chart must fit."""

    from catpart.brep.surface_fit import fit_bspline_surface_group

    vertices, _triangles, group, attempt = fillet_fixture
    graph = fit_bspline_surface_group(
        vertices, group, _plane=None, _revolution=None
    )
    assert graph is None
    assert attempt.surface is not None
    assert attempt.chart == "spine-cylindrical"
    assert attempt.controls >= 8
    assert attempt.max_mm <= TOL_MM * TARGET_RATIO
    assert attempt.rms_mm <= TOL_MM * TARGET_RATIO


def test_variable_radius_blend_records_declared_residuals(fillet_fixture):
    _vertices, _triangles, _group_, attempt = fillet_fixture
    surface = attempt.surface
    assert surface is not None
    assert surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
    assert surface.provenance == "fitted"
    assert surface.max_mm == pytest.approx(attempt.max_mm)
    assert surface.rms_mm == pytest.approx(attempt.rms_mm)
    assert surface.max_mm <= 5e-4


def test_doubly_curved_saddle_fits(saddle_fixture):
    vertices, triangles, group, attempt = saddle_fixture
    assert _normal_spread_deg(
        [tuple(vertices[index] for index in triangle) for triangle in triangles]
    ) > 110.0
    assert attempt.surface is not None
    assert attempt.chart == "pca-normal"
    assert attempt.max_mm <= TOL_MM * TARGET_RATIO
    assert fit_freeform_group(vertices, group, time_budget_s=NO_CLOCK_S) is not None


def test_spherical_dome_fits(dome_fixture):
    vertices, triangles, group, attempt = dome_fixture
    spread = _normal_spread_deg(
        [tuple(vertices[index] for index in triangle) for triangle in triangles]
    )
    assert spread > 110.0
    assert attempt.surface is not None
    assert attempt.chart == "spherical-polar"
    assert attempt.max_mm <= TOL_MM * TARGET_RATIO
    assert fit_freeform_group(vertices, group, time_budget_s=NO_CLOCK_S) is not None


def test_sharp_crease_is_refused_fail_closed():
    vertices, triangles = _l_bracket()
    attempt = analyze_freeform_group(vertices, _group(triangles))
    assert attempt.surface is None
    assert attempt.refusal == "sharp-crease"


def test_disconnected_patch_is_refused_fail_closed():
    first_vertices, first_triangles = _grid_mesh(_dome, 20, 20)
    offset = len(first_vertices)
    vertices = list(first_vertices) + [
        (point[0] + 20.0, point[1], point[2]) for point in first_vertices
    ]
    triangles = list(first_triangles) + [
        (a + offset, b + offset, c + offset) for a, b, c in first_triangles
    ]
    attempt = analyze_freeform_group(vertices, _group(triangles))
    assert attempt.surface is None
    assert attempt.refusal == "disconnected"


def test_noisy_patch_is_refused_fail_closed():
    vertices, triangles = _grid_mesh(_noisy_dome, 60, 90)
    attempt = analyze_freeform_group(
        vertices, _group(triangles), time_budget_s=NO_CLOCK_S
    )
    assert attempt.surface is None
    assert attempt.refusal in {"residual", "sharp-crease", "fold"}


def test_closed_tube_is_not_claimed():
    def tube(u: float, v: float) -> Point:
        angle = 2.0 * math.pi * v
        return (-5.0 + 10.0 * u, 7.0 * math.cos(angle), 7.0 * math.sin(angle))

    vertices, triangles = _grid_mesh(tube, 8, 120)
    attempt = analyze_freeform_group(vertices, _group(triangles))
    assert attempt.surface is None
    assert attempt.refusal is not None


def test_schema_and_step_writer_accept_the_fitted_patch(fillet_fixture):
    _vertices, _triangles, _group_, attempt = fillet_fixture
    surface = attempt.surface
    assert surface is not None
    params = surface.params
    validate_surface_params("B_SPLINE_SURFACE_WITH_KNOTS", params)
    assert params["u_degree"] == params["v_degree"] == 3
    for axis in ("u", "v"):
        knots = params[f"{axis}_knots"]
        multiplicities = params[f"{axis}_multiplicities"]
        assert len(knots) == len(multiplicities)
        assert multiplicities[0] == 4
        assert multiplicities[-1] == 4
        assert all(value == 1 for value in multiplicities[1:-1])
        assert all(
            right > left for left, right in zip(knots, knots[1:])
        )
    for row in params["control_points"]:
        for point in row:
            assert all(math.isfinite(component) for component in point)
    assert "frame" not in params

    arena = StepEntityArena(part_name="dyn53_freeform")
    identifier = arena.b_spline_surface_with_knots(params)
    body = arena.body(identifier)
    assert "B_SPLINE_SURFACE_WITH_KNOTS" in body

    for i in range(5):
        for j in range(5):
            point = surface_evaluate(params, i / 4.0, j / 4.0)
            assert all(math.isfinite(component) for component in point)

    vertices = fillet_fixture[0]
    stride = max(1, len(vertices) // 20)
    for point in vertices[::stride]:
        distance = surface_nearest(params, point, grid=6)[3]
        assert distance <= TOL_MM


def test_chart_builders_reject_degenerate_input():
    assert normal_chart([(0.0, 0.0, 0.0)]) is None
    assert spine_chart([(0.0, 0.0, 0.0)] * 4) is None
    assert spherical_chart([(1.0, 0.0, 0.0)] * 4) is None
    assert ruling_strip_chart([(0.0, 0.0, 0.0)] * 4, []) is None
