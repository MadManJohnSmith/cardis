"""Closed-form derivatives, LM convergence guards, and canonical cone origin normalization (#1264)."""

from __future__ import annotations

import math
import random

import pytest

from catpart.brep import surface_fit as sf

BASE = sf._unit((0.3, -0.5, 0.8))
E1, E2 = sf._perp_basis(BASE)


def _points(count: int = 40) -> list[tuple[float, float, float]]:
    rng = random.Random(872)
    return [tuple(rng.uniform(-9.0, 9.0) for _ in range(3)) for _ in range(count)]


def _differences(residuals, params, step=1e-6):
    columns = []
    for index in range(len(params)):
        high, low = list(params), list(params)
        high[index] += step
        low[index] -= step
        columns.append(
            [(a - b) / (2 * step) for a, b in zip(residuals(high), residuals(low))]
        )
    return columns


CASES = {
    "cylinder": (
        lambda points, params: sf._cylinder_residuals(points, BASE, E1, E2, params)[0],
        lambda points, params: sf._cylinder_columns(points, BASE, E1, E2, params),
        [0.2, -0.1, 0.7, -1.3, 4.0],
    ),
    "cone": (
        lambda points, params: sf._cone_residuals(points, BASE, E1, E2, params),
        lambda points, params: sf._cone_columns(points, BASE, E1, E2, params),
        [0.2, -0.1, 0.7, -1.3, 4.0, 0.6],
    ),
    "torus": (
        lambda points, params: sf._torus_residuals(points, BASE, E1, E2, params),
        lambda points, params: sf._torus_columns(points, BASE, E1, E2, params),
        [0.2, -0.1, 0.7, -1.3, 0.9, 6.0, 1.5],
    ),
}


@pytest.mark.parametrize("entity", CASES)
def test_the_derivatives_are_the_ones_of_the_residual(entity):
    residuals, columns, params = CASES[entity]
    points = _points()
    exact = columns(points, params)
    expected = _differences(lambda values: residuals(points, values), params)
    assert len(exact) == len(params)
    for column, reference in zip(exact, expected):
        assert column == pytest.approx(reference, abs=1e-6)


def test_the_derivatives_of_a_circle_are_the_ones_of_its_residual():
    points = [(x, y) for x, y, _z in _points()]
    params = [0.4, -0.3, 2.0]
    expected = _differences(
        lambda v: [math.hypot(x - v[0], y - v[1]) - v[2] for x, y in points], params
    )
    for column, reference in zip(sf._tube_circle_columns(points, *params[:2]), expected):
        assert column == pytest.approx(reference, abs=1e-6)


@pytest.mark.parametrize("entity", CASES)
def test_a_point_on_the_axis_does_not_stop_the_fit(entity):
    # The distance to the axis has a corner there: the slope is taken as zero.
    _residuals, columns, params = CASES[entity]
    centered = [0.0] * 4 + params[4:]
    for column in columns([(0.0, 0.0, 0.0)], centered):
        assert math.isfinite(column[0])


def test_point_on_tube_center_has_finite_derivatives():
    # Torus point directly on the tube-centre circle (rho == major, h == h0):
    # tube == 0.0 must zero the singular direction vector cleanly.
    axis = (0.0, 0.0, 1.0)
    e1 = (1.0, 0.0, 0.0)
    e2 = (0.0, 1.0, 0.0)
    major = 6.0
    h0 = 0.9
    point = (major, 0.0, h0)
    params = [0.0, 0.0, 0.0, 0.0, h0, major, 1.5]
    cols = sf._torus_columns([point], axis, e1, e2, params)
    assert cols is not None
    for index, column in enumerate(cols):
        assert math.isfinite(column[0])
        if index < 6:
            assert column[0] == 0.0
        else:
            assert column[0] == -1.0

    # 2D tube-circle point directly at (x0, y0): distance == 0.0.
    circle_cols = sf._tube_circle_columns([(1.25, -2.5)], 1.25, -2.5)
    assert circle_cols == [[0.0], [0.0], [-1.0]]


def test_both_ways_to_the_derivatives_end_in_the_same_circle():
    rng = random.Random(1)
    points = [
        (3.0 + 5.0 * math.cos(a), -1.0 + 5.0 * math.sin(a))
        for a in (rng.uniform(0.0, 2.0) for _ in range(30))
    ]

    def residuals(v):
        return [math.hypot(x - v[0], y - v[1]) - v[2] for x, y in points]

    start, steps = [2.0, 0.0, 4.0], [1e-7] * 3
    closed = sf._levenberg_marquardt_generic(
        residuals,
        start,
        steps,
        columns_fn=lambda v: sf._tube_circle_columns(points, v[0], v[1]),
    )
    differences = sf._levenberg_marquardt_generic(residuals, start, steps)
    assert closed is not None and differences is not None
    assert closed[0] == pytest.approx([3.0, -1.0, 5.0], abs=1e-9)
    assert differences[0] == pytest.approx(closed[0], abs=1e-9)


def test_lm_generic_exits_on_relative_step_norm_before_trial_eval():
    # Residual r(x) = [1.0, 1e-14 * x] has gradient 1e-14 > 1e-15*cost,
    # while J^T J = 1e-28 so damped step delta ~ -1e-11 / (1e-28 + 1e-18) is
    # controlled by a linear system whose exact step is below 1e-12 * ||x||.
    calls = 0

    def residuals(params: list[float]) -> list[float]:
        nonlocal calls
        calls += 1
        return [1.0, params[0] - 100.0]

    def columns(_params: list[float]) -> list[list[float]]:
        return [[0.0, 1.0]]

    # Start 1e-11 away from 100.0: step ||delta|| = 1e-11 <= 1e-12 * 100 = 1e-10.
    result = sf._levenberg_marquardt_generic(
        residuals, [100.0 + 1e-11], [1e-7], columns_fn=columns
    )
    assert result is not None
    # Only the initial residual evaluation ran; trial evaluation was skipped.
    assert calls == 1


def test_lm_generic_exits_after_consecutive_tiny_cost_improvements():
    # Construct a synthetic objective where each accepted step reduces cost
    # by ~5e-8 relative (above 1e-9, below 1e-7): solver must stop after two
    # consecutive tiny-improvement steps instead of running max_iterations.
    evals = 0

    def residuals(params: list[float]) -> list[float]:
        nonlocal evals
        evals += 1
        x = params[0]
        # At x = 0, r = [1.0, 1e-4]; exact step moves x by ~2e-4 reducing
        # cost by ~5e-8 per step if curvature is artificially steep.
        return [1.0, 1.0 - 2.5e-8 * x]

    def columns(_params: list[float]) -> list[list[float]]:
        # Steep artificial Jacobian so each Gauss-Newton step is ~1.0,
        # giving relative cost reduction ~5e-8 per iteration.
        return [[0.0, -1.0]]

    result = sf._levenberg_marquardt_generic(
        residuals, [0.0], [1e-7], max_iterations=50, columns_fn=columns
    )
    assert result is not None
    # 1 initial eval + at most 2 accepted steps (well below 50 iterations).
    assert evals <= 6


def test_lm_generic_exits_on_damping_oscillation_without_max_reduction():
    # Objective where each iteration rejects the first undamped step (forcing
    # retries > 0), accepts a damped step with tiny cost improvement (~1e-5)
    # that leaves max(|r|) unchanged at 1.0: solver must exit after 3
    # oscillating steps instead of running max_iterations.
    evals = 0

    def residuals(params: list[float]) -> list[float]:
        nonlocal evals
        evals += 1
        x = params[0]
        # Reject large steps (|x| step > 0.2) by returning worse cost, accept
        # small damped steps with ~1e-5 relative cost reduction while r[0] == 1.0
        # keeps max(|r|) pinned at 1.0.
        if x > 0.05:
            return [2.0, 2.0]
        return [1.0, 0.5 - 1e-4 * x]

    def columns(_params: list[float]) -> list[list[float]]:
        # Large gradient/curvature mismatch so attempt 0 overshoots x > 0.05,
        # forcing damping escalation (retries > 0) every iteration.
        return [[0.0, -0.005]]

    result = sf._levenberg_marquardt_generic(
        residuals, [0.0], [1e-7], max_iterations=40, columns_fn=columns
    )
    assert result is not None
    # Exits well before 40 iterations due to damping oscillation guard.
    assert evals < 40


def test_cone_origin_is_canonical_across_tilted_seed_axes():
    """Cone origin normalization pins origin to the centroid's foot on the axis."""
    true_axis = sf._unit((0.0, 0.0, 1.0))
    apex = (2.0, -3.0, -10.0)
    semi_angle = 0.35
    tangent = math.tan(semi_angle)
    # Build a partial cone patch (quarter-turn) so the centroid is off-axis.
    rings = [12.0, 14.0, 16.0, 18.0]
    angles = [0.0, 0.3, 0.6, 0.9, 1.2]
    grid = []
    for h in rings:
        r = h * tangent
        row = [
            (apex[0] + r * math.cos(a), apex[1] + r * math.sin(a), apex[2] + h)
            for a in angles
        ]
        grid.append(row)
    triangles = []
    for i in range(len(rings) - 1):
        for j in range(len(angles) - 1):
            p00, p01 = grid[i][j], grid[i][j + 1]
            p10, p11 = grid[i + 1][j], grid[i + 1][j + 1]
            triangles.append((p00, p01, p11))
            triangles.append((p00, p11, p10))
    points = sf._unique_points(triangles)
    centroid = sf._centroid(points)
    centered = [sf._sub(p, centroid) for p in points]

    seed_a = sf._unit((0.05, -0.04, 1.0))
    seed_b = sf._unit((-0.08, 0.07, 1.0))
    fit_a = sf._cone_candidate(centered, triangles, seed_a, centroid)
    fit_b = sf._cone_candidate(centered, triangles, seed_b, centroid)
    assert fit_a is not None and fit_b is not None
    # Both origins lie at h = 0 (orthogonal projection of centroid onto axis).
    assert abs(sf._dot(fit_a.origin, fit_a.axis)) <= 1e-12
    assert abs(sf._dot(fit_b.origin, fit_b.axis)) <= 1e-12
    # Both seeds converge to the exact same canonical origin and radius.
    assert fit_a.origin == pytest.approx(fit_b.origin, abs=1e-9)
    assert fit_a.radius == pytest.approx(fit_b.radius, abs=1e-9)
    assert fit_a.axis == pytest.approx(true_axis, abs=1e-9)
