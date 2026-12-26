"""Internal numerical helpers shared across ``catpart.brep`` modules."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence

from catpart._math3d import Vec3, cross, sub, unit

__all__ = [
    "centroid",
    "find_span",
    "jacobi_eigen",
    "max_abs",
    "perp_basis",
    "rms",
    "triangle_cross",
]


def find_span(
    control_count: int,
    degree: int,
    parameter: float,
    knots: Sequence[float],
) -> int:
    """Locate the B-spline knot span index for ``parameter`` with endpoint clamping."""
    last = control_count - 1
    if parameter >= knots[last + 1]:
        return last
    if parameter <= knots[degree]:
        return degree
    low = degree
    high = last + 1
    middle = (low + high) // 2
    while parameter < knots[middle] or parameter >= knots[middle + 1]:
        if parameter < knots[middle]:
            high = middle
        else:
            low = middle
        middle = (low + high) // 2
    return middle


def jacobi_eigen(matrix: Sequence[Sequence[float]]) -> list[tuple[float, Vec3]]:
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
    eigenpairs = [
        (a[i][i], (v[0][i], v[1][i], v[2][i])) for i in range(3)
    ]
    eigenpairs.sort(key=lambda pair: pair[0])
    return eigenpairs


def perp_basis(axis: Sequence[float]) -> tuple[Vec3, Vec3] | None:
    """A right-handed orthonormal pair ``(e1, e2)`` with ``e1 x e2 == unit(axis)``."""
    a = unit(axis)
    if a is None:
        return None
    if abs(a[0]) < 0.9:
        reference: Vec3 = (1.0, 0.0, 0.0)
    elif abs(a[1]) < 0.9:
        reference = (0.0, 1.0, 0.0)
    else:
        reference = (0.0, 0.0, 1.0)
    e1 = unit(cross(a, reference))
    if e1 is None:
        return None
    e2 = cross(a, e1)
    return e1, e2


def centroid(points: Sequence[Sequence[float]]) -> Vec3:
    """Arithmetic mean of a non-empty sequence of 3D points."""
    count = float(len(points))
    return (
        sum(point[0] for point in points) / count,
        sum(point[1] for point in points) / count,
        sum(point[2] for point in points) / count,
    )


def max_abs(values: Iterable[float]) -> float:
    """Maximum absolute value in ``values``, or ``0.0`` if empty."""
    return max((abs(value) for value in values), default=0.0)


def rms(values: Sequence[float]) -> float:
    """Root-mean-square of ``values``, or ``0.0`` if empty."""
    if not values:
        return 0.0
    return math.sqrt(sum(value * value for value in values) / len(values))


def triangle_cross(
    triangle: tuple[Sequence[float], Sequence[float], Sequence[float]],
) -> Vec3:
    """Unnormalized normal ``(b - a) x (c - a)`` of a 3D triangle."""
    a, b, c = triangle
    return cross(sub(b, a), sub(c, a))
