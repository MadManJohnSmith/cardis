"""The closed derivatives of the cylinder, cone and torus fits (#872)."""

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
    assert closed[0] == pytest.approx([3.0, -1.0, 5.0], abs=1e-9)
    assert differences[0] == pytest.approx(closed[0], abs=1e-9)
