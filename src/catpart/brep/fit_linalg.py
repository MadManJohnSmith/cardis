"""Shared dense linear algebra and mesh-fitting helpers for B-Rep fitters.

Stdlib-only internal routines shared by ``surface_fit.py``, ``freeform_fit.py``,
and ``quadric_intersections.py`` so numerical guards and geometry statistics
live in one place without coupling the fitting modules to each other.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

__all__ = [
    "Point3",
    "Triangle3",
    "bbox_diagonal",
    "centroid",
    "jacobi_eigen",
    "max_abs",
    "perp_basis",
    "position",
    "rms",
    "solve_cholesky_multi",
    "solve_gauss_multi",
    "solve_linear",
    "solve_spd_multi",
    "solve_symmetric",
    "triangle_cross",
]

Point3 = tuple[float, float, float]
Triangle3 = tuple[Point3, Point3, Point3]


def _dot(a: Point3, b: Point3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _sub(a: Point3, b: Point3) -> Point3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a: Point3, b: Point3) -> Point3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(a: Point3) -> float:
    return math.sqrt(_dot(a, a))


def _unit(a: Point3, *, eps: float = 0.0) -> Point3 | None:
    length = _norm(a)
    if length <= eps:
        return None
    return (a[0] / length, a[1] / length, a[2] / length)


# ---------------------------------------------------------------------------
# Compact dense linear algebra (stdlib only, float64)
# ---------------------------------------------------------------------------


def jacobi_eigen(matrix: list[list[float]]) -> list[tuple[float, Point3]]:
    """Eigenpairs of a symmetric 3x3 matrix, ascending by eigenvalue.

    Cyclic Jacobi rotations on a copy of the matrix and the identity; the
    returned eigenvectors are the columns of the accumulated rotation.
    """

    a = [list(row) for row in matrix]
    v = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    scale = abs(a[0][0]) + abs(a[1][1]) + abs(a[2][2])
    threshold = 1e-15 * max(scale, 1e-300)
    for _ in range(64):
        off = abs(a[0][1]) + abs(a[0][2]) + abs(a[1][2])
        if off <= threshold:
            break
        for p, q in ((0, 1), (0, 2), (1, 2)):
            apq = a[p][q]
            if abs(apq) <= threshold:
                continue
            theta = (a[q][q] - a[p][p]) / (2.0 * apq)
            sign = 1.0 if theta >= 0.0 else -1.0
            t = sign / (abs(theta) + math.sqrt(theta * theta + 1.0))
            c = 1.0 / math.sqrt(t * t + 1.0)
            s = t * c
            for k in range(3):
                akp, akq = a[k][p], a[k][q]
                a[k][p] = c * akp - s * akq
                a[k][q] = s * akp + c * akq
            for k in range(3):
                apk, aqk = a[p][k], a[q][k]
                a[p][k] = c * apk - s * aqk
                a[q][k] = s * apk + c * aqk
            for k in range(3):
                vkp, vkq = v[k][p], v[k][q]
                v[k][p] = c * vkp - s * vkq
                v[k][q] = s * vkp + c * vkq
    eigenpairs = [(a[i][i], (v[0][i], v[1][i], v[2][i])) for i in range(3)]
    eigenpairs.sort(key=lambda pair: pair[0])
    return eigenpairs


def solve_gauss_multi(
    matrix: list[list[float]], rhs: Sequence[Sequence[float]]
) -> list[list[float]] | None:
    """Gaussian elimination with partial pivoting for one or more RHS columns."""

    n = len(matrix)
    rhs_count = len(rhs)
    if n == 0 or rhs_count == 0 or any(len(col) != n for col in rhs):
        return None
    augmented = [
        list(matrix[i]) + [rhs[col][i] for col in range(rhs_count)]
        for i in range(n)
    ]
    scale = max(
        (abs(augmented[i][j]) for i in range(n) for j in range(n)),
        default=0.0,
    )
    floor = 1e-14 * max(scale, 1e-300)
    total_cols = n + rhs_count
    for column in range(n):
        pivot_row = max(
            range(column, n), key=lambda row: abs(augmented[row][column])
        )
        pivot = augmented[pivot_row][column]
        if abs(pivot) <= floor or not math.isfinite(pivot):
            return None
        if pivot_row != column:
            augmented[column], augmented[pivot_row] = (
                augmented[pivot_row],
                augmented[column],
            )
        inverse = 1.0 / pivot
        for j in range(column, total_cols):
            augmented[column][j] *= inverse
        for row in range(n):
            if row == column:
                continue
            factor = augmented[row][column]
            if factor == 0.0:
                continue
            for j in range(column, total_cols):
                augmented[row][j] -= factor * augmented[column][j]
    return [
        [augmented[i][n + col] for i in range(n)] for col in range(rhs_count)
    ]


def solve_linear(
    matrix: list[list[float]], rhs: Sequence[float]
) -> list[float] | None:
    """Gaussian elimination with partial pivoting for a single RHS vector."""

    solution = solve_gauss_multi(matrix, (rhs,))
    return None if solution is None else solution[0]


def solve_cholesky_multi(
    matrix: list[list[float]], rhs: Sequence[Sequence[float]]
) -> list[list[float]] | None:
    """Solve an SPD system with one or more right-hand sides via Cholesky."""

    n = len(matrix)
    rhs_count = len(rhs)
    if n == 0 or rhs_count == 0 or any(len(col) != n for col in rhs):
        return None
    lower = [[0.0] * n for _ in range(n)]
    for i in range(n):
        row = lower[i]
        for j in range(i + 1):
            other = lower[j]
            acc = matrix[i][j]
            for k in range(j):
                acc -= row[k] * other[k]
            if i == j:
                if acc <= 0.0 or not math.isfinite(acc):
                    return None
                row[i] = math.sqrt(acc)
            else:
                if other[j] == 0.0:
                    return None
                row[j] = acc / other[j]
    solutions: list[list[float]] = []
    for col in range(rhs_count):
        y = [0.0] * n
        for i in range(n):
            row = lower[i]
            acc = rhs[col][i]
            for k in range(i):
                acc -= row[k] * y[k]
            y[i] = acc / row[i]
        x = [0.0] * n
        for i in range(n - 1, -1, -1):
            acc = y[i]
            for k in range(i + 1, n):
                acc -= lower[k][i] * x[k]
            x[i] = acc / lower[i][i]
        solutions.append(x)
    return solutions


def solve_spd_multi(
    matrix: list[list[float]], rhs: Sequence[Sequence[float]]
) -> list[list[float]] | None:
    """Cholesky solve for one or more RHS columns with Gaussian fallback."""

    solution = solve_cholesky_multi(matrix, rhs)
    if solution is not None:
        return solution
    return solve_gauss_multi(matrix, rhs)


def solve_symmetric(
    matrix: list[list[float]], rhs: Sequence[float]
) -> list[float] | None:
    """Cholesky solve for a single-RHS SPD system with Gaussian fallback."""

    solution = solve_spd_multi(matrix, (rhs,))
    return None if solution is None else solution[0]


# ---------------------------------------------------------------------------
# Geometry and mesh-fitting statistics helpers
# ---------------------------------------------------------------------------


def perp_basis(axis: Point3) -> tuple[Point3, Point3] | None:
    """A right-handed orthonormal pair ``(e1, e2)`` with ``e1 x e2 == axis``."""

    a = _unit(axis)
    if a is None:
        return None
    if abs(a[0]) < 0.9:
        reference: Point3 = (1.0, 0.0, 0.0)
    elif abs(a[1]) < 0.9:
        reference = (0.0, 1.0, 0.0)
    else:
        reference = (0.0, 0.0, 1.0)
    e1 = _unit(_cross(a, reference))
    if e1 is None:
        return None
    e2 = _cross(a, e1)
    return e1, e2


def centroid(points: Sequence[Point3]) -> Point3:
    """Arithmetic mean of a non-empty sequence of 3D points."""

    count = float(len(points))
    return (
        sum(point[0] for point in points) / count,
        sum(point[1] for point in points) / count,
        sum(point[2] for point in points) / count,
    )


def bbox_diagonal(points: Sequence[Point3]) -> float:
    """Euclidean diagonal length of the axis-aligned bounding box."""

    lows = [min(point[i] for point in points) for i in range(3)]
    highs = [max(point[i] for point in points) for i in range(3)]
    return _norm(
        (
            highs[0] - lows[0],
            highs[1] - lows[1],
            highs[2] - lows[2],
        )
    )


def max_abs(values: Iterable[float]) -> float:
    """Maximum absolute value in ``values``, or ``0.0`` when empty."""

    return max((abs(value) for value in values), default=0.0)


def rms(values: Sequence[float]) -> float:
    """Root-mean-square of ``values``, or ``0.0`` when empty."""

    if not values:
        return 0.0
    return math.sqrt(sum(value * value for value in values) / len(values))


def position(vertices: object, ref: object) -> Point3:
    """Resolve a vertex index or inline 3-coordinate tuple to ``Point3``."""

    if isinstance(ref, int) and not isinstance(ref, bool):
        point = vertices[ref]  # type: ignore[index]
    else:
        point = ref
    return (float(point[0]), float(point[1]), float(point[2]))  # type: ignore[index]


def triangle_cross(triangle: Triangle3) -> Point3:
    """Unnormalized face normal ``(b - a) x (c - a)`` of a 3D triangle."""

    a, b, c = triangle
    return _cross(_sub(b, a), _sub(c, a))
