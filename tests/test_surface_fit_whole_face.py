"""N-443 (#860): the refiner must not put a surface on a face that is not in the model."""

from __future__ import annotations

import math

import pytest

from catpart.brep import surface_fit
from catpart.brep.surface_fit import FaceGroup, refine_face_groups


def _grid_group(rows, face_id=0):
    """One face group from a grid of points, with its vertex list."""
    width = len(rows[0])
    vertices = [point for row in rows for point in row]
    triangles = []
    for i in range(len(rows) - 1):
        for j in range(width - 1):
            a, b = i * width + j, i * width + j + 1
            triangles += [(a, b, b + width), (a, b + width, a + width)]
    return vertices, FaceGroup(
        face_id=face_id, component_id=0, triangles=tuple(triangles), provenance="record"
    )


def _coarse_bend():
    """A 90 degree tube bend, 30 degrees per facet in both directions."""
    major, minor = 50.8, 12.7
    rows = []
    for i in range(4):
        u = math.radians(30.0 * i)
        row = []
        for j in range(13):
            v = math.radians(30.0 * j)
            radius = major + minor * math.cos(v)
            row.append((radius * math.cos(u), radius * math.sin(u), minor * math.sin(v)))
        rows.append(row)
    return _grid_group(rows)


def _two_rows_of_an_arc():
    """The eight vertices of a corpus face: radius 8 about y, 3 mm tall.

    In float32 at x = 5,591 a cylinder of radius 1.57 about a transverse axis
    also passes within 1e-5 mm of all eight.
    """
    arc = [
        (5591.0, -115.09494018554688),
        (5590.513671875, -112.34761810302734),
        (5589.11328125, -109.9344711303711),
        (5586.96923828125, -108.14899444580078),
    ]
    return _grid_group([[(x, y, z) for x, z in arc] for y in (-718.5, -715.5)])


def _end_cap(first, face_id):
    ring = range(first, first + 12)
    return FaceGroup(
        face_id=face_id,
        component_id=0,
        triangles=tuple((first, a, a + 1) for a in list(ring)[1:-1]),
        provenance="record",
    )


def test_coarse_torus_is_one_face_not_strips_of_cones():
    vertices, bend = _coarse_bend()
    # The planes at both ends of the bend give the fitter its axis.
    faces = [bend, _end_cap(0, 1), _end_cap(3 * 13, 2)]
    groups, fitted = refine_face_groups(vertices, faces, rule1_only=True)
    assert len(groups) == 3
    surface = fitted[(0, 0)]
    assert surface.entity == "TOROIDAL_SURFACE"
    assert surface.params["major_radius"] == pytest.approx(50.8, abs=1e-6)
    assert surface.params["minor_radius"] == pytest.approx(12.7, abs=1e-6)


def test_split_still_runs_when_no_single_surface_fits():
    # Three planes of a step with uneven sides, in one record.
    profile = [(0.0, 5.0), (0.0, 0.0), (7.0, 0.0), (7.0, -11.0)]
    vertices, group = _grid_group([[(x, y, z) for y in (0.0, 9.0)] for x, z in profile])
    groups, fitted = refine_face_groups(vertices, [group], rule1_only=True)
    assert [surface.entity for surface in fitted.values()] == ["PLANE"] * 3
    assert {part.provenance for part in groups} == {"record-subsplit"}


def test_ambiguous_cylinder_takes_the_one_that_follows_the_facets(monkeypatch):
    vertices, group = _two_rows_of_an_arc()

    def fit():
        return surface_fit.fit_cylinder_group(vertices, group, neighbor_axes=((0.0, 1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)))

    surface = fit()
    assert abs(surface.params["axis"][1]) == pytest.approx(1.0, abs=1e-4)
    assert surface.params["radius"] == pytest.approx(8.0, abs=1e-2)
    # The residuals alone choose the other one, so this face shows the case.
    monkeypatch.setattr(surface_fit, "CYL_RESOLVE_AMBIGUOUS", False)
    assert fit().params["radius"] == pytest.approx(1.5747, abs=1e-2)
