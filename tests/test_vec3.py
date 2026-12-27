"""Unit tests for the internal ``catpart._vec3`` 3D vector helpers."""

from __future__ import annotations

import math

import pytest

from catpart._vec3 import add, cross, dot, norm, scale, sub, unit, unit_or_zero


def test_arithmetic_primitives() -> None:
    a = (1.0, 2.0, 3.0)
    b = [4.0, -5.0, 6.0]

    assert dot(a, b) == 12.0
    assert dot((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)) == 0.0

    assert cross((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)) == (0.0, 0.0, 1.0)
    assert cross((0.0, 1.0, 0.0), (1.0, 0.0, 0.0)) == (0.0, 0.0, -1.0)
    assert cross(a, b) == (27.0, 6.0, -13.0)
    assert dot(cross(a, b), a) == pytest.approx(0.0)
    assert dot(cross(a, b), b) == pytest.approx(0.0)

    assert sub(a, b) == (-3.0, 7.0, -3.0)
    assert add(a, b) == (5.0, -3.0, 9.0)
    assert scale(a, -2.5) == (-2.5, -5.0, -7.5)
    assert scale(b, 0.0) == (0.0, -0.0, 0.0)

    assert norm((3.0, 4.0, 0.0)) == 5.0
    assert norm((0.0, 0.0, 0.0)) == 0.0
    assert norm([1.0, 2.0, 2.0]) == 3.0


def test_unit_default_policy_eps_zero_check_finite_true() -> None:
    # Matches exact_solid, quadric_intersections, step_entities, wall_fit.
    assert unit((3.0, 4.0, 0.0)) == (0.6, 0.8, 0.0)
    assert unit([0.0, 0.0, 5.0]) == (0.0, 0.0, 1.0)
    assert unit((0.0, 0.0, 0.0)) is None
    assert unit((-0.0, 0.0, -0.0)) is None
    assert unit((1e-20, 0.0, 0.0)) == (1.0, 0.0, 0.0)

    assert unit((float("nan"), 0.0, 0.0)) is None
    assert unit((float("inf"), 0.0, 0.0)) is None
    assert unit((float("-inf"), 1.0, 0.0)) is None
    assert unit((1e200, 1e200, 1e200)) is None


def test_unit_policy_check_finite_false_and_caller_eps() -> None:
    # Matches freeform_fit, surface_fit, step_export.
    assert unit((0.0, 0.0, 0.0), check_finite=False) is None
    assert unit((3.0, 4.0, 0.0), check_finite=False) == (0.6, 0.8, 0.0)

    # Non-finite inputs bypass the finiteness guard when check_finite=False.
    nan_result = unit((float("nan"), 0.0, 0.0), check_finite=False)
    assert nan_result is not None
    assert all(math.isnan(c) for c in nan_result)

    inf_result = unit((float("inf"), 1.0, 0.0), check_finite=False)
    assert inf_result is not None
    assert math.isnan(inf_result[0])
    assert inf_result[1] == 0.0
    assert inf_result[2] == 0.0

    # Caller-supplied eps thresholds used by surface_fit (1e-6 and 1e-12).
    assert unit((1e-6, 0.0, 0.0), eps=1e-6, check_finite=False) is None
    assert unit((5e-7, 0.0, 0.0), eps=1e-6, check_finite=False) is None
    assert unit((2e-6, 0.0, 0.0), eps=1e-6, check_finite=False) == (1.0, 0.0, 0.0)

    assert unit((1e-12, 0.0, 0.0), eps=1e-12, check_finite=False) is None
    assert unit((5e-13, 0.0, 0.0), eps=1e-12, check_finite=False) is None
    assert unit((2e-12, 0.0, 0.0), eps=1e-12, check_finite=False) == (1.0, 0.0, 0.0)


def test_unit_policy_eps_1e15_check_finite_false() -> None:
    # Matches revolution and spline_geometry.
    assert unit((0.0, 0.0, 0.0), eps=1e-15, check_finite=False) is None
    assert unit((1e-16, 0.0, 0.0), eps=1e-15, check_finite=False) is None
    assert unit((1e-15, 0.0, 0.0), eps=1e-15, check_finite=False) is None
    assert unit((2e-15, 0.0, 0.0), eps=1e-15, check_finite=False) == (1.0, 0.0, 0.0)

    nan_result = unit((float("nan"), 0.0, 0.0), eps=1e-15, check_finite=False)
    assert nan_result is not None
    assert all(math.isnan(c) for c in nan_result)


def test_unit_or_zero_policy() -> None:
    # Matches quadrics.py:L157-L159.
    assert unit_or_zero((3.0, 4.0, 0.0)) == (0.6, 0.8, 0.0)
    assert unit_or_zero((0.0, 0.0, 0.0)) == (0.0, 0.0, 0.0)
    assert unit_or_zero((-0.0, 0.0, -0.0)) == (0.0, 0.0, 0.0)
    assert unit_or_zero((float("nan"), 0.0, 0.0)) == (0.0, 0.0, 0.0)
    assert unit_or_zero((1e-20, 0.0, 0.0)) == (1.0, 0.0, 0.0)
