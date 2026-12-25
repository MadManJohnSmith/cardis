"""The proof that no quadric and no torus fits a face (#872)."""

from __future__ import annotations

import math
import random

import pytest

from catpart.brep import surface_fit as sf


def _patch(rng, entity, size, offset, count=60):
    """Points at ``offset`` along the normal, up or down, from a random patch."""

    axis = sf._unit(tuple(rng.gauss(0.0, 1.0) for _ in range(3)))
    e1, e2 = sf._perp_basis(axis)
    move = [rng.uniform(-3.0, 3.0) * size for _ in range(3)]
    turn, wide = rng.uniform(0.05, 6.0), rng.uniform(0.05, 1.0)
    minor, slope = rng.uniform(0.1, 1.5) * size, rng.uniform(0.02, 1.4)
    points = []
    for _ in range(count):
        a, t = rng.uniform(0.0, turn), rng.uniform(-wide, wide)
        # (rho, h) is the point in the half plane of the axis, (nr, nh) its normal.
        if entity == "torus":
            nr, nh = math.cos(3.0 * t), math.sin(3.0 * t)
            rho, h = size + minor * nr, minor * nh
        elif entity == "sphere":
            nr, nh = math.cos(t), math.sin(t)
            rho, h = size * nr, size * nh
        elif entity == "cone":
            nr, nh = math.cos(slope), -math.sin(slope)
            rho, h = size * (1.2 + t) * math.sin(slope), size * t * math.cos(slope)
        else:
            nr, nh, rho, h = 1.0, 0.0, size, size * t
        side = offset * rng.choice((-1.0, 1.0))
        rho, h = rho + side * nr, h + side * nh
        points.append(
            tuple(
                move[k]
                + rho * (math.cos(a) * e1[k] + math.sin(a) * e2[k])
                + h * axis[k]
                for k in range(3)
            )
        )
    return points


@pytest.mark.parametrize("entity", ["cylinder", "cone", "sphere", "torus"])
def test_a_surface_inside_the_tolerance_is_never_excluded(entity):
    # Every point stands as far as the tolerance lets it, which is the worst case.
    rng = random.Random(entity)
    for _ in range(300):
        size = 10.0 ** rng.uniform(-0.5, 4.0)
        points = _patch(rng, entity, size, 0.999e-3)
        assert not sf._excludes_implicit(points, 1e-3, torus=entity == "torus")


def test_a_freeform_face_is_excluded():
    points = [
        (float(x), float(y), 0.02 * x * x * x - 0.3 * math.sin(y) + 0.1 * x * y)
        for x in range(-5, 6)
        for y in range(-5, 6)
    ]
    assert sf._excludes_implicit(points, 1e-3)
    assert sf._excludes_implicit(points, 1e-3, torus=True)
    # Nothing is said about a face that is as small as the tolerance.
    assert not sf._excludes_implicit([tuple(c * 1e-3 for c in p) for p in points], 1e-3)
