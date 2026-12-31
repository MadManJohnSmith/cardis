"""Unit tests for the shared B-Rep linear algebra and fitting helpers."""

from __future__ import annotations

import ast
import math
from pathlib import Path

import pytest

from catpart.brep import fit_linalg, freeform_fit, quadric_intersections, surface_fit

SRC_BREP = Path(__file__).resolve().parents[1] / "src" / "catpart" / "brep"


def test_jacobi_eigen_symmetric_matrix_ascending() -> None:
    matrix = [
        [4.0, 1.0, 2.0],
        [1.0, 3.0, 0.5],
        [2.0, 0.5, 5.0],
    ]
    pairs = fit_linalg.jacobi_eigen(matrix)
    assert len(pairs) == 3
    eigenvalues = [val for val, _ in pairs]
    assert eigenvalues == sorted(eigenvalues)
    for val, vec in pairs:
        # Check unit length and A v == lambda v
        norm = math.sqrt(vec[0] ** 2 + vec[1] ** 2 + vec[2] ** 2)
        assert norm == pytest.approx(1.0, abs=1e-12)
        for row_idx in range(3):
            av = sum(matrix[row_idx][col] * vec[col] for col in range(3))
            assert av == pytest.approx(val * vec[row_idx], abs=1e-12)
    # Check orthogonality of eigenvectors
    for i in range(3):
        for j in range(i + 1, 3):
            dot = sum(pairs[i][1][k] * pairs[j][1][k] for k in range(3))
            assert dot == pytest.approx(0.0, abs=1e-12)


def test_jacobi_eigen_zero_and_diagonal() -> None:
    zero = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
    pairs = fit_linalg.jacobi_eigen(zero)
    assert [val for val, _ in pairs] == [0.0, 0.0, 0.0]

    diag = [[5.0, 0.0, 0.0], [0.0, -2.0, 0.0], [0.0, 0.0, 3.0]]
    pairs = fit_linalg.jacobi_eigen(diag)
    assert [val for val, _ in pairs] == [-2.0, 3.0, 5.0]


def test_solve_linear_and_gauss_multi() -> None:
    matrix = [
        [2.0, 1.0, -1.0],
        [-3.0, -1.0, 2.0],
        [-2.0, 1.0, 2.0],
    ]
    rhs1 = [8.0, -11.0, -3.0]
    sol1 = fit_linalg.solve_linear(matrix, rhs1)
    assert sol1 is not None
    assert sol1 == pytest.approx([2.0, 3.0, -1.0], abs=1e-12)

    rhs2 = [1.0, 0.0, 0.0]
    rhs3 = [0.0, 1.0, 0.0]
    multi = fit_linalg.solve_gauss_multi(matrix, [rhs1, rhs2, rhs3])
    assert multi is not None
    assert len(multi) == 3
    assert multi[0] == pytest.approx(sol1, abs=1e-12)
    for col_idx, rhs in enumerate((rhs1, rhs2, rhs3)):
        for row_idx in range(3):
            lhs = sum(matrix[row_idx][j] * multi[col_idx][j] for j in range(3))
            assert lhs == pytest.approx(rhs[row_idx], abs=1e-12)


def test_solve_linear_guards_singular_and_nonfinite_pivots() -> None:
    assert fit_linalg.solve_linear([], []) is None
    assert fit_linalg.solve_linear([[1.0, 0.0], [0.0, 1.0]], [1.0]) is None
    assert fit_linalg.solve_gauss_multi([[1.0]], []) is None

    singular = [[1.0, 2.0], [2.0, 4.0]]
    assert fit_linalg.solve_linear(singular, [3.0, 6.0]) is None

    nan_matrix = [[float("nan"), 0.0], [0.0, 1.0]]
    assert fit_linalg.solve_linear(nan_matrix, [1.0, 1.0]) is None

    inf_matrix = [[float("inf"), 0.0], [0.0, 1.0]]
    assert fit_linalg.solve_linear(inf_matrix, [1.0, 1.0]) is None


def test_cholesky_and_spd_solvers_with_fallback() -> None:
    spd = [
        [4.0, 1.0, 1.0],
        [1.0, 3.0, 0.0],
        [1.0, 0.0, 2.0],
    ]
    rhs = [
        [6.0, 4.0, 3.0],
        [1.0, 2.0, 3.0],
        [0.0, -1.0, 2.0],
    ]
    chol = fit_linalg.solve_cholesky_multi(spd, rhs)
    gauss = fit_linalg.solve_gauss_multi(spd, rhs)
    assert chol is not None and gauss is not None
    for col in range(3):
        assert chol[col] == pytest.approx(gauss[col], abs=1e-12)

    sym = fit_linalg.solve_symmetric(spd, rhs[0])
    assert sym is not None
    assert sym == pytest.approx(chol[0], abs=1e-12)

    # Indefinite symmetric matrix: Cholesky returns None, SPD/symmetric fall back to Gauss
    indefinite = [[1.0, 0.0], [0.0, -2.0]]
    assert fit_linalg.solve_cholesky_multi(indefinite, [[3.0, 4.0]]) is None
    fallback_multi = fit_linalg.solve_spd_multi(indefinite, [[3.0, 4.0]])
    assert fallback_multi is not None and len(fallback_multi) == 1
    assert fallback_multi[0] == pytest.approx([3.0, -2.0], abs=1e-12)
    fallback_single = fit_linalg.solve_symmetric(indefinite, [3.0, 4.0])
    assert fallback_single == pytest.approx([3.0, -2.0], abs=1e-12)


@pytest.mark.parametrize(
    "axis",
    [
        (0.0, 0.0, 1.0),  # |a[0]| < 0.9 branch
        (1.0, 0.0, 0.0),  # |a[1]| < 0.9 branch
        (0.95, 0.3122498999199199, 0.0),  # |a[0]| >= 0.9, |a[1]| < 0.9
        (0.0, 1.0, 0.0),  # |a[0]| < 0.9
    ],
)
def test_perp_basis_orthonormal_right_handed(axis: tuple[float, float, float]) -> None:
    basis = fit_linalg.perp_basis(axis)
    assert basis is not None
    e1, e2 = basis
    a_len = math.sqrt(sum(c * c for c in axis))
    a = tuple(c / a_len for c in axis)
    assert sum(c * c for c in e1) == pytest.approx(1.0, abs=1e-12)
    assert sum(c * c for c in e2) == pytest.approx(1.0, abs=1e-12)
    assert sum(e1[i] * e2[i] for i in range(3)) == pytest.approx(0.0, abs=1e-12)
    assert sum(e1[i] * a[i] for i in range(3)) == pytest.approx(0.0, abs=1e-12)
    assert sum(e2[i] * a[i] for i in range(3)) == pytest.approx(0.0, abs=1e-12)
    # Right-handed: e1 x e2 == a
    cross = (
        e1[1] * e2[2] - e1[2] * e2[1],
        e1[2] * e2[0] - e1[0] * e2[2],
        e1[0] * e2[1] - e1[1] * e2[0],
    )
    assert cross == pytest.approx(a, abs=1e-12)


def test_perp_basis_zero_vector_returns_none() -> None:
    assert fit_linalg.perp_basis((0.0, 0.0, 0.0)) is None


def test_geometry_and_statistics_helpers() -> None:
    pts = [(0.0, 0.0, 0.0), (3.0, 4.0, 0.0), (0.0, 0.0, 12.0)]
    assert fit_linalg.centroid(pts) == pytest.approx((1.0, 4.0 / 3.0, 4.0))
    assert fit_linalg.bbox_diagonal(pts) == pytest.approx(13.0)
    assert fit_linalg.max_abs([]) == 0.0
    assert fit_linalg.max_abs([-3.5, 2.0, 1.0]) == 3.5
    assert fit_linalg.rms([]) == 0.0
    assert fit_linalg.rms([3.0, -4.0]) == pytest.approx(math.sqrt(12.5))
    assert fit_linalg.position(pts, 1) == (3.0, 4.0, 0.0)
    assert fit_linalg.position(pts, (5, 6, 7)) == (5.0, 6.0, 7.0)
    assert fit_linalg.triangle_cross(
        ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 2.0, 0.0))
    ) == (0.0, 0.0, 2.0)


def test_module_bindings_and_decoupling() -> None:
    assert surface_fit._jacobi_eigen is fit_linalg.jacobi_eigen
    assert surface_fit._solve_linear is fit_linalg.solve_linear
    assert surface_fit._solve_symmetric is fit_linalg.solve_symmetric
    assert surface_fit._perp_basis is fit_linalg.perp_basis
    assert surface_fit._centroid is fit_linalg.centroid
    assert surface_fit._bbox_diagonal is fit_linalg.bbox_diagonal
    assert surface_fit._max_abs is fit_linalg.max_abs
    assert surface_fit._rms is fit_linalg.rms
    assert surface_fit._position is fit_linalg.position
    assert surface_fit._triangle_cross is fit_linalg.triangle_cross

    assert freeform_fit._jacobi_eigen is fit_linalg.jacobi_eigen
    assert freeform_fit._solve_gauss_single is fit_linalg.solve_linear
    assert freeform_fit._solve_spd is fit_linalg.solve_spd_multi
    assert freeform_fit._perp_basis is fit_linalg.perp_basis
    assert freeform_fit._centroid is fit_linalg.centroid
    assert freeform_fit._bbox_diagonal is fit_linalg.bbox_diagonal
    assert freeform_fit._max_abs is fit_linalg.max_abs
    assert freeform_fit._rms is fit_linalg.rms
    assert freeform_fit._position is fit_linalg.position
    assert freeform_fit._triangle_cross is fit_linalg.triangle_cross

    assert quadric_intersections._max_abs is fit_linalg.max_abs

    # Ensure surface_fit.py and freeform_fit.py do not import each other.
    for filename, forbidden in (
        ("surface_fit.py", "freeform_fit"),
        ("freeform_fit.py", "surface_fit"),
    ):
        tree = ast.parse((SRC_BREP / filename).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert all(forbidden not in alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert forbidden not in node.module
