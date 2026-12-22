"""Strips and lone facets of one decoded patch become one face (#1206)."""

from __future__ import annotations

import dataclasses
import math

import pytest

from catpart.brep import surface_fit as sf
from catpart.brep.exact_types import FaceGroup, FaceSurface
from catpart.brep.spline_geometry import surface_evaluate

HALF = math.sqrt(0.5)


def _half_tube(radius: float = 2.5) -> dict:
    ring = [(0.0, 1.0), (1.0, 1.0), (1.0, 0.0), (1.0, -1.0), (0.0, -1.0)]
    return {
        "u_degree": 2,
        "v_degree": 1,
        "control_points": tuple(
            tuple((x, radius * y, radius * z) for x in (0.0, 10.0)) for y, z in ring
        ),
        "weights": tuple((w, w) for w in (1.0, HALF, 1.0, HALF, 1.0)),
        "u_knots": (0.0, 1.0, 2.0),
        "u_multiplicities": (3, 2, 3),
        "v_knots": (0.0, 1.0),
        "v_multiplicities": (2, 2),
    }


def _surface(params: dict, **changes) -> FaceSurface:
    return dataclasses.replace(
        FaceSurface(
            entity="B_SPLINE_SURFACE_WITH_KNOTS",
            params=params,
            same_sense=True,
            rms_mm=0.0,
            max_mm=0.0,
            provenance="decoded",
        ),
        **changes,
    )


# Five rings of two points: vertex 2 * i is at one end and 2 * i + 1 at the other.
PARAMS = _half_tube()
VERTICES = [
    surface_evaluate(PARAMS, 0.5 * step, v) for step in range(5) for v in (0.0, 1.0)
]


def _strip(step: int) -> tuple:
    a, b, c, d = (2 * step + offset for offset in range(4))
    return ((a, c, b), (b, c, d))


def _group(component: int, triangles: tuple) -> FaceGroup:
    return FaceGroup(
        face_id=0, component_id=component, triangles=triangles, provenance="record"
    )


def _sense(triangles: tuple) -> bool:
    group = _group(0, triangles)
    left, _refs = sf._group_triangles(VERTICES, group)
    a, b, c = left[0]
    along_u, along_v = sf.surface_derivatives(PARAMS, 0.25, 0.5)
    return sf._dot(sf._triangle_cross((a, b, c)), sf._cross(along_u, along_v)) > 0.0


def _merge(surfaces: list) -> tuple:
    groups = [_group(0, _strip(0)), _group(1, _strip(1))]
    return sf._merge_groups(
        VERTICES, groups, surfaces, sf._group_adjacency(groups), (), 1e-3
    )


def test_two_strips_of_one_patch_are_one_face() -> None:
    groups, surfaces, changed = _merge(
        [_surface(PARAMS, max_mm=1e-6), _surface(_half_tube(), max_mm=2e-6)]
    )
    assert changed and len(groups) == 1
    assert len(groups[0].triangles) == 4
    assert surfaces[0].max_mm == 2e-6 and surfaces[0].provenance == "decoded"


@pytest.mark.parametrize(
    "other",
    [
        _surface(_half_tube(2.500001)),
        _surface(PARAMS, same_sense=False),
        _surface(PARAMS, provenance="fitted"),
    ],
    ids=["another-patch", "other-side", "fitted"],
)
def test_other_strips_stay_apart(other: FaceSurface) -> None:
    groups, _surfaces, changed = _merge([_surface(PARAMS), other])
    assert not changed and len(groups) == 2


def _plane() -> FaceSurface:
    return FaceSurface(
        entity="PLANE",
        params={"origin": (0.0, 0.0, 0.0), "normal": (0.0, 0.0, 1.0)},
        same_sense=True,
        rms_mm=0.0,
        max_mm=0.0,
        provenance="fitted",
    )


def _claim(vertices: list, facet: tuple, **changes) -> FaceSurface | None:
    strip = _strip(0)
    patch = _surface(PARAMS, same_sense=_sense(strip))
    surfaces = [dataclasses.replace(patch, **changes), _plane()]
    # The strip keeps its first triangle and the facet is the second one.
    groups = [_group(0, strip[:1]), _group(1, (facet,))]
    sf._claim_strips(vertices, groups, surfaces, 1e-3)
    return surfaces[1]


def test_a_lone_facet_beside_its_patch_takes_the_patch() -> None:
    claimed = _claim(VERTICES, _strip(0)[1])
    assert claimed.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
    assert claimed.params is PARAMS


def test_a_triangle_that_leaves_the_patch_stays_a_plane() -> None:
    moved = list(VERTICES)
    moved[3] = (moved[3][0], moved[3][1], moved[3][2] + 0.01)
    assert _claim(moved, _strip(0)[1]).entity == "PLANE"


def test_a_facet_that_faces_the_other_way_stays_a_plane() -> None:
    b, c, d = _strip(0)[1]
    assert _claim(VERTICES, (c, b, d)).entity == "PLANE"


def test_a_plane_that_meets_the_patch_along_a_ruling_stays_a_plane() -> None:
    """The shared side is a straight line of the tube: it proves nothing."""
    groups = [_group(0, _strip(0)), _group(1, ((2, 6, 3),))]
    surfaces = [_surface(PARAMS, same_sense=_sense(_strip(0))), _plane()]
    sf._claim_strips(VERTICES, groups, surfaces, 1e-3)
    assert surfaces[1].entity == "PLANE"


def test_a_short_strip_fitted_as_a_cylinder_takes_the_patch() -> None:
    strip = _strip(1)
    groups = [_group(0, _strip(0)), _group(1, strip)]
    # The two strips share a ruling, so the end chord of a ring is shared too.
    groups[0] = _group(0, (*_strip(0), (2, 4, 1)))
    cylinder = FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": (0.0, 0.0, 0.0), "axis": (1.0, 0.0, 0.0), "radius": 2.5},
        same_sense=True,
        rms_mm=0.0,
        max_mm=0.0,
        provenance="fitted",
    )
    surfaces = [_surface(PARAMS, same_sense=_sense(strip)), cylinder]
    sf._claim_strips(VERTICES, groups, surfaces, 1e-3)
    assert surfaces[1].params is PARAMS
