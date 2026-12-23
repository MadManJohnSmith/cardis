"""The proof that no quadric and no torus fits a face (#872)."""

from __future__ import annotations

import math
import random

import pytest

from catpart.brep import surface_fit as sf


def _unit(rng):
    return sf._unit(tuple(rng.gauss(0.0, 1.0) for _ in range(3)))


def _patch(rng, entity, size, noise, count=60):
    """Points at up to ``noise`` from a random patch of ``entity``."""

    axis = _unit(rng)
    e1, e2 = sf._perp_basis(axis)
    offset = [rng.uniform(-3.0, 3.0) * size for _ in range(3)]
    turn, wide = rng.uniform(0.05, 6.0), rng.uniform(0.05, 1.0)
    minor, slope = rng.uniform(0.1, 1.5) * size, rng.uniform(0.02, 1.4)
    points = []
    for _ in range(count):
        a, t = rng.uniform(0.0, turn), rng.uniform(-wide, wide)
        if entity == "torus":
            rho, h = size + minor * math.cos(3.0 * t), minor * math.sin(3.0 * t)
        elif entity == "sphere":
            rho, h = size * math.cos(t), size * math.sin(t)
        elif entity == "cone":
            rho, h = size * (1.2 + t) * math.sin(slope), size * t * math.cos(slope)
        else:
            rho, h = size, size * t
        push = _unit(rng)
        r = noise * rng.random()
        points.append(
            tuple(
                offset[k]
                + rho * (math.cos(a) * e1[k] + math.sin(a) * e2[k])
                + h * axis[k]
                + r * push[k]
                for k in range(3)
            )
        )
    return points


@pytest.mark.parametrize("entity", ["cylinder", "cone", "sphere", "torus"])
def test_a_surface_inside_the_tolerance_is_never_excluded(entity):
    rng = random.Random(entity)
    for _ in range(300):
        size = 10.0 ** rng.uniform(-0.5, 4.0)
        points = _patch(rng, entity, size, 1e-3)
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
