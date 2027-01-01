"""Slivers next to a curved face: cylinder, cone, sphere and torus (dyn-45)."""

from __future__ import annotations

import math

import pytest

from catpart.brep.exact_types import FaceGroup, FaceSurface
from catpart.brep.sliver_absorb import LABEL_ABSORBED, LABEL_UNABSORBABLE, absorb_slivers

AXIS = (0.0, 0.0, 1.0)
ORIGIN = (0.0, 0.0, 0.0)
SEMI = math.radians(20.0)


def _turned(radius: float, u: float, z: float):
    return (radius * math.cos(u), radius * math.sin(u), z)


# entity -> (params, point(u, v), outward normal(u, v), (u, v) of the patch)
SURFACES = {
    "CYLINDRICAL_SURFACE": (
        {"origin": ORIGIN, "axis": AXIS, "radius": 5.0},
        lambda u, v: _turned(5.0, u, v),
        lambda u, v: _turned(1.0, u, 0.0),
        (0.7, 2.0),
    ),
    "CONICAL_SURFACE": (
        {"origin": ORIGIN, "axis": AXIS, "radius": 5.0, "semi_angle": SEMI},
        lambda u, v: _turned(5.0 + v * math.tan(SEMI), u, v),
        lambda u, v: _turned(math.cos(SEMI), u, -math.sin(SEMI)),
        (0.7, 2.0),
    ),
    "SPHERICAL_SURFACE": (
        {"center": ORIGIN, "radius": 5.0},
        lambda u, v: _turned(5.0 * math.cos(v), u, 5.0 * math.sin(v)),
        lambda u, v: _turned(math.cos(v), u, math.sin(v)),
        (0.7, 0.4),
    ),
    "TOROIDAL_SURFACE": (
        {"origin": ORIGIN, "axis": AXIS, "major_radius": 8.0, "minor_radius": 2.0},
        lambda u, v: _turned(8.0 + 2.0 * math.cos(v), u, 2.0 * math.sin(v)),
        lambda u, v: _turned(math.cos(v), u, math.sin(v)),
        (0.7, 1.1),
    ),
}


def _case(entity: str, *, lift: float = 0.0, flip: bool = False, params=None):
    """One tiny triangle on the surface and one neighbour that shares its edge."""
    base, point, normal, (u, v) = SURFACES[entity]
    corners = [point(u, v), point(u + 1e-3, v), point(u, v + 1e-3)]
    n = normal(u, v)
    corners = [tuple(c + lift * k for c, k in zip(p, n)) for p in corners]
    a, b, c = corners
    ab = [q - p for p, q in zip(a, b)]
    ac = [q - p for p, q in zip(a, c)]
    face = (
        ab[1] * ac[2] - ab[2] * ac[1],
        ab[2] * ac[0] - ab[0] * ac[2],
        ab[0] * ac[1] - ab[1] * ac[0],
    )
    outward = sum(x * y for x, y in zip(face, n)) > 0.0
    sliver = (0, 1, 2) if outward != flip else (0, 2, 1)
    vertices = [*corners, point(u + 1e-3, v + 1e-3)]
    groups = [
        FaceGroup(face_id=0, component_id=0, triangles=(sliver,), provenance="record"),
        FaceGroup(face_id=1, component_id=0, triangles=((1, 3, 2),), provenance="record"),
    ]
    surface = FaceSurface(
        entity=entity,
        params=base if params is None else params,
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=0.0,
    )
    return absorb_slivers(vertices, groups, {(0, 0): None, (1, 0): surface})


@pytest.mark.parametrize("entity", SURFACES)
def test_a_sliver_on_the_neighbours_surface_is_absorbed(entity):
    result = _case(entity)
    assert [label.label for label in result.labels] == [LABEL_ABSORBED]
    assert result.labels[0].max_residual_mm == pytest.approx(0.0, abs=1e-9)
    assert len(result.groups) == 1
    assert len(result.groups[0].triangles) == 2


@pytest.mark.parametrize("entity", SURFACES)
@pytest.mark.parametrize("fault", [{"lift": 0.01}, {"lift": -0.01}, {"flip": True}])
def test_a_sliver_off_the_surface_or_facing_away_stays(entity, fault):
    result = _case(entity, **fault)
    assert [label.label for label in result.labels] == [LABEL_UNABSORBABLE]
    assert len(result.groups) == 2


def test_a_surface_that_cannot_be_evaluated_takes_nothing(monkeypatch):
    spline = "B_SPLINE_SURFACE_WITH_KNOTS"
    flat = {
        "u_degree": 1,
        "v_degree": 1,
        "control_points": (((0.0, 0.0, 0.0), (0.0, 1.0, 0.0)), ((1.0, 0.0, 0.0), (1.0, 1.0, 0.0))),
        "u_knots": (0.0, 1.0),
        "u_multiplicities": (2, 2),
        "v_knots": (0.0, 1.0),
        "v_multiplicities": (2, 2),
    }
    monkeypatch.setitem(SURFACES, spline, SURFACES["CYLINDRICAL_SURFACE"])
    result = _case(spline, params=flat)
    assert (result.absorbed, result.refused) == (0, 1)
