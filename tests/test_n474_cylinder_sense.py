"""N-474: a cylinder fit must have an outward side.

A coarse arc tessellated with two chords, extruded along Z, has six vertices
that lie both on the true cylinder about Z and on a small cylinder about X
(in the YZ projection the vertices are the four corners of a rectangle). The
X cylinder interpolates every vertex exactly, but its facet normals are not
radial, so the exact emitter cannot orient the face and refuses the part
with ``face-degenerate-triangle``. The fitter must reject such a candidate
and keep the true one.
"""

from __future__ import annotations


from catpart.brep import surface_fit
from catpart.brep.exact_solid import _face_orientation
from catpart.brep.surface_fit import FaceGroup, fit_cylinder_group

#: The six float32 vertices of the refused face of Dev part 351426c06514:
#: two chords of an arc about Z (radius about 0.913 mm), extruded 0.2 mm.
VERTICES = (
    (4.332050800323486, 24.100000381469727, 1.4500000476837158),
    (4.332050800323486, 24.100000381469727, 1.649999976158142),
    (4.900000095367432, 24.298147201538086, 1.4500000476837158),
    (4.900000095367432, 24.298147201538086, 1.649999976158142),
    (5.467949390411377, 24.100000381469727, 1.4500000476837158),
    (5.467949390411377, 24.100000381469727, 1.649999976158142),
)
TRIANGLES = ((0, 2, 1), (1, 2, 3), (2, 4, 3), (3, 4, 5))
#: The neighbour axes the pipeline offers this group (planes facing -Y and
#: -Z, and a cylinder about X elsewhere in the part).
NEIGHBOR_AXES = ((0.0, -1.0, 0.0), (0.0, 0.0, -1.0), (1.0, 0.0, 0.0))
TRUE_RADIUS = 0.9130314680782884


def _two_chord_arc():
    group = FaceGroup(
        face_id=1,
        component_id=1,
        triangles=TRIANGLES,
        provenance="record",
        stored_normal=None,
    )
    return list(VERTICES), group


def test_two_chord_arc_fits_the_radial_cylinder():
    vertices, group = _two_chord_arc()
    surface = fit_cylinder_group(vertices, group, neighbor_axes=NEIGHBOR_AXES)
    assert surface is not None
    axis = surface.params["axis"]
    assert abs(abs(axis[2]) - 1.0) < 1e-9
    assert abs(surface.params["radius"] - TRUE_RADIUS) < 1e-6
    triangles = [tuple(triangle) for triangle in group.triangles]
    same_sense, _hint = _face_orientation(surface, vertices, triangles)
    assert same_sense in (True, False)


def test_the_cross_axis_cylinder_has_no_sense():
    vertices, group = _two_chord_arc()
    triangles = [tuple(vertices[i] for i in triangle) for triangle in group.triangles]
    points = sorted(set(vertices))
    centroid = tuple(sum(p[i] for p in points) / len(points) for i in range(3))
    centered = [tuple(p[i] - centroid[i] for i in range(3)) for p in points]
    for seed, expect_sense in (((1.0, 0.0, 0.0), False), ((0.0, 0.0, 1.0), True)):
        candidate = surface_fit._cylinder_candidate(centered, triangles, seed, centroid)
        assert candidate is not None
        assert candidate.max_mm < 1e-9
        agreement = surface_fit._sense_agreement(
            triangles, candidate.axis, candidate.origin, centroid
        )
        has_sense = agreement > surface_fit.CYL_MIN_SENSE_AGREEMENT
        assert has_sense is expect_sense
        if expect_sense:
            assert agreement > 0.9
