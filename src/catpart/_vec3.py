"""Internal 3D vector math helpers shared across ``catpart`` modules.

Pure tuple-based primitives using only the Python standard library.
"""

from __future__ import annotations

from collections.abc import Sequence
import math

Vec3 = tuple[float, float, float]


def dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a: Sequence[float], b: Sequence[float]) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def sub(a: Sequence[float], b: Sequence[float]) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def add(a: Sequence[float], b: Sequence[float]) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def scale(vector: Sequence[float], factor: float) -> Vec3:
    return (vector[0] * factor, vector[1] * factor, vector[2] * factor)


def norm(vector: Sequence[float]) -> float:
    return math.sqrt(dot(vector, vector))


def unit(
    vector: Sequence[float],
    *,
    eps: float = 0.0,
    check_finite: bool = True,
) -> Vec3 | None:
    length = norm(vector)
    if (check_finite and not math.isfinite(length)) or length <= eps:
        return None
    return (vector[0] / length, vector[1] / length, vector[2] / length)


def unit_or_zero(vector: Sequence[float]) -> Vec3:
    length = norm(vector)
    if length > 0.0:
        return (vector[0] / length, vector[1] / length, vector[2] / length)
    return (0.0, 0.0, 0.0)
