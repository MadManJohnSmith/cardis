"""The cubic path of ``_Patch.combine`` gives the bits of the general sum (#872)."""

from __future__ import annotations

import random

import pytest

from catpart.brep.spline_geometry import _Patch


def _lane(count: int, degree: int) -> tuple[tuple[float, ...], tuple[int, ...]]:
    spans = count - degree
    knots = tuple(index / spans for index in range(spans + 1))
    return knots, (degree + 1, *[1] * (spans - 1), degree + 1)


def _general_sum(patch: _Patch, u: float, v: float) -> tuple[float, ...]:
    u_start, u_values = patch.u_row(u)
    v_start, v_values = patch.v_row(v)
    total = [0.0, 0.0, 0.0]
    denominator = 0.0
    for i, u_value in enumerate(u_values, u_start):
        for j, v_value in enumerate(v_values, v_start):
            weight = u_value * v_value
            if patch.weights is not None:
                weight *= patch.weights[i][j]
                denominator += weight
            for axis in range(3):
                total[axis] += weight * patch.control[i][j][axis]
    if patch.weights is None:
        return tuple(total)
    return tuple(value / denominator for value in total)


@pytest.mark.parametrize("rational", [False, True])
@pytest.mark.parametrize("degrees", [(3, 3), (5, 3), (2, 3), (3, 2)])
def test_every_degree_gives_the_bits_of_the_plain_sum(
    degrees: tuple[int, int], rational: bool
) -> None:
    source = random.Random(872)
    u_knots, u_multiplicities = _lane(9, degrees[0])
    v_knots, v_multiplicities = _lane(8, degrees[1])
    patch = _Patch(
        {
            "control_points": tuple(
                tuple(
                    tuple(source.uniform(-50.0, 50.0) for _ in range(3))
                    for _ in range(8)
                )
                for _ in range(9)
            ),
            "weights": tuple(
                tuple(source.uniform(0.5, 2.0) for _ in range(8)) for _ in range(9)
            )
            if rational
            else None,
            "u_degree": degrees[0],
            "v_degree": degrees[1],
            "u_knots": u_knots,
            "v_knots": v_knots,
            "u_multiplicities": u_multiplicities,
            "v_multiplicities": v_multiplicities,
        }
    )
    for _ in range(500):
        u = source.choice([0.0, 1.0, u_knots[1], source.random()])
        v = source.choice([0.0, 1.0, v_knots[1], source.random()])
        point = patch.combine(patch.u_row(u), patch.v_row(v))
        assert point == _general_sum(patch, u, v)
