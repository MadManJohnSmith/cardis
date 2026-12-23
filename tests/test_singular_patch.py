"""A B-spline patch with a side that is one point has a normal there (#1231)."""

from __future__ import annotations

import math

import pytest

from catpart.brep.exact_solid import (
    ExactSolidError,
    _bspline_signed_distance_gradient,
)


def _patch(first, second) -> dict:
    """The ruled patch between two sides of the same number of poles."""
    count = len(first)
    return {
        "u_degree": 1,
        "v_degree": count - 1,
        "control_points": (tuple(first), tuple(second)),
        "weights": None,
        "u_knots": (0.0, 1.0),
        "u_multiplicities": (2, 2),
        "v_knots": (0.0, 1.0),
        "v_multiplicities": (count, count),
    }


CORNER = (1.0, 2.0, 3.0)


@pytest.mark.parametrize("point_first", [True, False])
def test_the_corner_of_a_flat_triangle_has_the_normal_of_the_triangle(point_first) -> None:
    side = [(4.0, 2.0, 3.0), (1.0, 7.0, 3.0)]
    sides = [[CORNER, CORNER], side]
    patch = _patch(*(sides if point_first else reversed(sides)))
    distance, normal = _bspline_signed_distance_gradient(patch, (1.0, 2.0, 3.25))
    assert abs(distance) == pytest.approx(0.25)
    assert normal == pytest.approx(
        (0.0, 0.0, math.copysign(1.0, normal[2])), abs=1e-6
    )
    # The same side as in the middle of the patch.
    beside = _bspline_signed_distance_gradient(patch, (2.0, 4.0, 3.25))
    assert distance == pytest.approx(beside[0])


def test_the_corner_of_a_curved_patch_is_not_rounding_noise() -> None:
    """The side of three equal poles moves by 1e-16 mm, which has a direction too."""
    side = [(4.0, 2.0, 3.0), (4.0, 6.0, 4.0), (1.0, 7.0, 3.0)]
    _distance, normal = _bspline_signed_distance_gradient(
        _patch([CORNER] * 3, side), CORNER
    )
    # The projection gives the start of the side: the edges there are +x and
    # the first leg of the other side.
    length = math.hypot(1.0, 4.0)
    assert normal == pytest.approx((0.0, -1.0 / length, 4.0 / length), abs=2e-3)


def test_a_patch_that_is_one_line_is_still_refused() -> None:
    line = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0)]
    with pytest.raises(ExactSolidError) as error:
        _bspline_signed_distance_gradient(_patch(line, line), (0.5, 1.0, 0.0))
    assert error.value.refusal == "bspline-degenerate"
