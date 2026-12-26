"""Internal 3D vector primitives shared across ``catpart`` modules.

This leaf module imports only the Python standard library so that any
subpackage (``assembly``, ``brep``, ``geometry``, ``patch``) can use 3D
vector helpers without introducing circular imports.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

__all__ = [
    "Vec3",
    "add",
    "cross",
    "dot",
    "norm",
    "scale",
    "sub",
    "unit",
]

Vec3 = tuple[float, float, float]


def dot(a: Sequence[float], b: Sequence[float]) -> float:
    """Dot product of two 3D vectors."""
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a: Sequence[float], b: Sequence[float]) -> Vec3:
    """Cross product of two 3D vectors."""
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def sub(a: Sequence[float], b: Sequence[float]) -> Vec3:
    """Component-wise difference ``a - b`` of two 3D vectors."""
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def add(a: Sequence[float], b: Sequence[float]) -> Vec3:
    """Component-wise sum ``a + b`` of two 3D vectors."""
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def scale(vector: Sequence[float], factor: float) -> Vec3:
    """Scale a 3D vector by ``factor``."""
    return (vector[0] * factor, vector[1] * factor, vector[2] * factor)


def norm(vector: Sequence[float]) -> float:
    """Euclidean norm of a 3D vector."""
    return math.sqrt(dot(vector, vector))


def unit(
    vector: Sequence[float],
    *,
    eps: float = 0.0,
    check_finite: bool = True,
) -> Vec3 | None:
    """Return ``vector`` normalized to unit length, or ``None`` if degenerate.

    Returns ``None`` when the Euclidean norm is ``<= eps`` or, when
    ``check_finite`` is true, when the norm is not finite.
    """
    length = norm(vector)
    if (check_finite and not math.isfinite(length)) or length <= eps:
        return None
    return (vector[0] / length, vector[1] / length, vector[2] / length)
