"""#1222: a thin rounded edge on a long arc keeps its outward side.

The chords of a long arc sag by more than the tube is wide, so the centroid of
a facet can be on the other side of the tube centre. The sizes are the ones of
the outer edge of Dev part 86cb6a3e0a57.
"""

from __future__ import annotations

import math

import pytest

from catpart.brep.exact_solid import _face_orientation
from catpart.brep.exact_types import FaceSurface

MAJOR = 249.8


def _rounded_edge(minor: float, steps: int, *, reverse: bool = False):
    """The upper outer quarter of a torus about Z, over a half turn."""
    points = []
    tube_steps = 3
    for i in range(steps + 1):
        u = math.pi * i / steps
        for j in range(tube_steps + 1):
            v = math.pi / 2 * j / tube_steps
            ring = MAJOR + minor * math.cos(v)
            points.append((ring * math.cos(u), ring * math.sin(u), minor * math.sin(v)))
    triangles = []
    for i in range(steps):
        for j in range(tube_steps):
            a = i * (tube_steps + 1) + j
            b = a + tube_steps + 1
            triangles += [(a, b, a + 1), (a + 1, b, b + 1)]
    if reverse:
        triangles = [(a, c, b) for a, b, c in triangles]
    params = {
        "origin": (0.0, 0.0, 0.0),
        "axis": (0.0, 0.0, 1.0),
        "major_radius": MAJOR,
        "minor_radius": minor,
    }
    return FaceSurface("TOROIDAL_SURFACE", params, True, "decoded", 0.0, 0.0), points, triangles


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(("minor", "steps"), [(0.2, 24), (0.2, 400), (20.0, 24)])
def test_the_facets_give_the_side_of_a_rounded_edge(minor, steps, reverse) -> None:
    surface, points, triangles = _rounded_edge(minor, steps, reverse=reverse)
    same_sense, _hint = _face_orientation(surface, points, triangles)
    assert same_sense is not reverse


def test_the_sag_of_the_thin_edge_is_wider_than_its_tube() -> None:
    """The case above is the one that fails at the centroid."""
    assert MAJOR * (1 - math.cos(math.pi / 24 / 2)) > 0.2
