"""Unit tests for B-spline span search and basis evaluation in spline_geometry."""

from __future__ import annotations

import pytest

from catpart.brep import spline_geometry
from catpart.brep.spline_geometry import (
    basis,
    basis_row,
    expand_knots,
    find_span,
    open_uniform_knots,
)


def test_public_exports_include_find_span_and_basis() -> None:
    assert "find_span" in spline_geometry.__all__
    assert "basis" in spline_geometry.__all__


def test_find_span_interior_boundaries_and_clamping() -> None:
    # 6 control points, degree 3 -> open uniform knots:
    # [0, 0, 0, 0, 1/3, 2/3, 1, 1, 1, 1]
    knots, mults = open_uniform_knots(6, 3)
    expanded = expand_knots(knots, mults)

    # Below / at lower domain boundary clamps to degree.
    assert find_span(6, 3, -1.0, expanded) == 3
    assert find_span(6, 3, 0.0, expanded) == 3

    # Interior spans and exact interior knot boundaries (half-open [u_i, u_{i+1})).
    assert find_span(6, 3, 0.1, expanded) == 3
    assert find_span(6, 3, 1.0 / 3.0, expanded) == 4
    assert find_span(6, 3, 0.5, expanded) == 4
    assert find_span(6, 3, 2.0 / 3.0, expanded) == 5
    assert find_span(6, 3, 0.99, expanded) == 5

    # At / above upper domain boundary clamps to control_count - 1.
    assert find_span(6, 3, 1.0, expanded) == 5
    assert find_span(6, 3, 2.5, expanded) == 5


def test_basis_partition_of_unity_endpoints_and_basis_row_agreement() -> None:
    knots, mults = open_uniform_knots(7, 3)
    expanded = expand_knots(knots, mults)

    # Start endpoint: Kronecker delta on first control point.
    start_span = find_span(7, 3, 0.0, expanded)
    start_idx, start_values = basis(start_span, 0.0, 3, expanded)
    assert start_idx == 0
    assert start_values == pytest.approx([1.0, 0.0, 0.0, 0.0], abs=1e-15)

    # End endpoint: Kronecker delta on last control point.
    end_span = find_span(7, 3, 1.0, expanded)
    end_idx, end_values = basis(end_span, 1.0, 3, expanded)
    assert end_idx == 3
    assert end_values == pytest.approx([0.0, 0.0, 0.0, 1.0], abs=1e-15)

    # Interior points: partition of unity, non-negativity, and exact agreement with basis_row.
    for parameter in (0.05, 0.25, 0.5, 0.75, 0.95):
        span = find_span(7, 3, parameter, expanded)
        idx, values = basis(span, parameter, 3, expanded)
        assert idx == span - 3
        assert len(values) == 4
        assert all(value >= 0.0 for value in values)
        assert sum(values) == pytest.approx(1.0, abs=1e-14)

        row_idx, row_values, clamped = basis_row(knots, mults, 3, parameter)
        assert clamped == pytest.approx(parameter, abs=1e-15)
        assert row_idx == idx
        assert list(row_values) == pytest.approx(values, abs=1e-15)
