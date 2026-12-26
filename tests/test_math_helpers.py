"""Unit tests for internal vector math (``catpart._math3d``) and B-Rep math (``catpart.brep._math``)."""

from __future__ import annotations

import ast
import math
import sys
from pathlib import Path

import pytest

from catpart import _math3d
from catpart.brep import _math as brep_math


# ---------------------------------------------------------------------------
# catpart._math3d
# ---------------------------------------------------------------------------


def test_math3d_imports_only_stdlib() -> None:
    path = Path(_math3d.__file__)
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in sys.stdlib_module_names
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0 and node.module is not None
            assert node.module.split(".")[0] in sys.stdlib_module_names


def test_basic_vector_ops() -> None:
    a = (1.0, 2.0, 3.0)
    b = [4.0, -5.0, 6.0]
    assert _math3d.dot(a, b) == pytest.approx(12.0)
    assert _math3d.cross(a, b) == (27.0, 6.0, -13.0)
    assert _math3d.sub(a, b) == (-3.0, 7.0, -3.0)
    assert _math3d.add(a, b) == (5.0, -3.0, 9.0)
    assert _math3d.scale(a, -2.5) == (-2.5, -5.0, -7.5)
    assert _math3d.norm((3.0, 4.0, 12.0)) == pytest.approx(13.0)


def test_unit_normal_and_zero_vectors() -> None:
    u = _math3d.unit((3.0, 4.0, 0.0))
    assert u is not None
    assert u == pytest.approx((0.6, 0.8, 0.0))
    assert _math3d.norm(u) == pytest.approx(1.0)
    assert _math3d.unit((0.0, 0.0, 0.0)) is None


def test_unit_eps_threshold() -> None:
    tiny = (1e-15, 0.0, 0.0)
    assert _math3d.unit(tiny) == pytest.approx((1.0, 0.0, 0.0))
    assert _math3d.unit(tiny, eps=1e-15) is None
    assert _math3d.unit((2e-15, 0.0, 0.0), eps=1e-15) == pytest.approx((1.0, 0.0, 0.0))


def test_unit_non_finite_handling() -> None:
    assert _math3d.unit((math.nan, 0.0, 0.0)) is None
    assert _math3d.unit((math.inf, 0.0, 0.0)) is None
    assert _math3d.unit((-math.inf, 1.0, 0.0)) is None
    assert _math3d.unit((1e308, 1e308, 1e308)) is None  # norm overflows to inf

    # With check_finite=False, non-finite norm bypasses the isfinite guard.
    nan_result = _math3d.unit((math.nan, 0.0, 0.0), check_finite=False)
    assert nan_result is not None
    assert all(math.isnan(c) for c in nan_result)

    inf_result = _math3d.unit((math.inf, 0.0, 0.0), check_finite=False)
    assert inf_result is not None
    assert math.isnan(inf_result[0])


# ---------------------------------------------------------------------------
# catpart.brep._math
# ---------------------------------------------------------------------------


def test_find_span_clamping_and_interior() -> None:
    # Cubic B-spline with 6 control points -> 6 + 3 + 1 = 10 knots.
    knots = (0.0, 0.0, 0.0, 0.0, 0.25, 0.5, 1.0, 1.0, 1.0, 1.0)
    control_count = 6
    degree = 3

    # Lower clamping (below and at domain start)
    assert brep_math.find_span(control_count, degree, -10.0, knots) == 3
    assert brep_math.find_span(control_count, degree, 0.0, knots) == 3

    # Interior spans and exact interior knot boundaries
    assert brep_math.find_span(control_count, degree, 0.1, knots) == 3
    assert brep_math.find_span(control_count, degree, 0.25, knots) == 4
    assert brep_math.find_span(control_count, degree, 0.49, knots) == 4
    assert brep_math.find_span(control_count, degree, 0.5, knots) == 5
    assert brep_math.find_span(control_count, degree, 0.99, knots) == 5

    # Upper clamping (at and above domain end)
    assert brep_math.find_span(control_count, degree, 1.0, knots) == 5
    assert brep_math.find_span(control_count, degree, 5.0, knots) == 5


def test_find_span_repeated_interior_knot() -> None:
    # Degree 2, 5 control points, repeated interior knot at 0.5.
    knots = (0.0, 0.0, 0.0, 0.5, 0.5, 1.0, 1.0, 1.0)
    assert brep_math.find_span(5, 2, 0.25, knots) == 2
    assert brep_math.find_span(5, 2, 0.5, knots) == 4
    assert brep_math.find_span(5, 2, 0.75, knots) == 4


def test_jacobi_eigen_symmetric_matrix() -> None:
    matrix = [
        [4.0, 1.0, -2.0],
        [1.0, 3.0, 0.5],
        [-2.0, 0.5, 2.0],
    ]
    pairs = brep_math.jacobi_eigen(matrix)
    assert len(pairs) == 3
    evals = [val for val, _ in pairs]
    assert evals == sorted(evals)
    # Trace equals sum of eigenvalues
    assert sum(evals) == pytest.approx(9.0, abs=1e-12)

    # Check A * v == lambda * v and orthonormality of eigenvectors
    evecs = [vec for _, vec in pairs]
    for val, vec in pairs:
        assert _math3d.norm(vec) == pytest.approx(1.0, abs=1e-12)
        av = tuple(
            sum(matrix[r][c] * vec[c] for c in range(3)) for r in range(3)
        )
        assert av == pytest.approx(_math3d.scale(vec, val), abs=1e-11)
    assert _math3d.dot(evecs[0], evecs[1]) == pytest.approx(0.0, abs=1e-12)
    assert _math3d.dot(evecs[0], evecs[2]) == pytest.approx(0.0, abs=1e-12)
    assert _math3d.dot(evecs[1], evecs[2]) == pytest.approx(0.0, abs=1e-12)


def test_jacobi_eigen_diagonal_and_zero() -> None:
    diag = [[5.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, 2.0]]
    pairs = brep_math.jacobi_eigen(diag)
    assert [val for val, _ in pairs] == pytest.approx([-1.0, 2.0, 5.0])

    zero = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
    zero_pairs = brep_math.jacobi_eigen(zero)
    assert [val for val, _ in zero_pairs] == [0.0, 0.0, 0.0]


@pytest.mark.parametrize(
    "axis",
    [
        (1.0, 0.0, 0.0),
        (-1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
        (3.0, 4.0, 5.0),
        (-0.95, 0.2, 0.24),
    ],
)
def test_perp_basis_orthonormal_right_handed(axis: tuple[float, float, float]) -> None:
    basis = brep_math.perp_basis(axis)
    assert basis is not None
    e1, e2 = basis
    a = _math3d.unit(axis)
    assert a is not None
    assert _math3d.norm(e1) == pytest.approx(1.0, abs=1e-12)
    assert _math3d.norm(e2) == pytest.approx(1.0, abs=1e-12)
    assert _math3d.dot(e1, a) == pytest.approx(0.0, abs=1e-12)
    assert _math3d.dot(e2, a) == pytest.approx(0.0, abs=1e-12)
    assert _math3d.dot(e1, e2) == pytest.approx(0.0, abs=1e-12)
    assert _math3d.cross(e1, e2) == pytest.approx(a, abs=1e-12)


def test_perp_basis_degenerate() -> None:
    assert brep_math.perp_basis((0.0, 0.0, 0.0)) is None
    assert brep_math.perp_basis((math.nan, 0.0, 0.0)) is None
    assert brep_math.perp_basis((math.inf, 0.0, 0.0)) is None


def test_centroid_max_abs_rms_triangle_cross() -> None:
    assert brep_math.centroid([(0.0, 0.0, 0.0), (2.0, 4.0, 6.0)]) == pytest.approx(
        (1.0, 2.0, 3.0)
    )
    assert brep_math.max_abs([]) == 0.0
    assert brep_math.max_abs(x for x in [-3.5, 2.0, -1.0]) == 3.5
    assert brep_math.rms([]) == 0.0
    assert brep_math.rms([3.0, -4.0]) == pytest.approx(math.sqrt(12.5))
    assert brep_math.triangle_cross(
        ((0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (0.0, 3.0, 0.0))
    ) == (0.0, 0.0, 6.0)
