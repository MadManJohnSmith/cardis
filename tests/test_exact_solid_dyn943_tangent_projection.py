"""A plane that barely cuts a cylinder gets no edge round the ellipse (dyn-943).

The two surfaces meet at a shallow angle and the two vertices miss the
crossing, so no spline can be projected.  The edge then stayed a
plane/cylinder ellipse 82 mm long, and its arc went the long way round.
The numbers are modeled on Dev part 2fb5b092857f.
"""

from __future__ import annotations

from catpart.brep import exact_solid
from catpart.brep.exact_types import FaceSurface

_X = -0.072085902094841
_Y = 0.08697375655174255
_PLANE = FaceSurface(
    entity="PLANE",
    params={"origin": (_X, 0.06658, 0.005), "normal": (1.0, 0.0, 0.0)},
    same_sense=True,
    provenance="decoded",
    rms_mm=0.0,
    max_mm=0.0,
)
_CYLINDER = FaceSurface(
    entity="CYLINDRICAL_SURFACE",
    params={
        "origin": (0.0024570067177292973, 0.09260681989095915, 0.004999974742531776),
        "axis": (0.0009050387870919905, 0.00020670467477424914, -0.9999995690888928),
        "radius": 0.07445503316262185,
    },
    same_sense=False,
    provenance="fitted",
    rms_mm=0.00021725943155294543,
    max_mm=0.0003284699066385399,
)


def test_a_shallow_plane_cylinder_edge_does_not_go_round_the_ellipse() -> None:
    ends = ((_X, _Y, 0.0), (_X, _Y, 0.009999949485063553))

    curve = exact_solid._build_edge_curve(_PLANE, _CYLINDER, ends, *ends)

    assert curve.kind == "LINE"
