"""A projected spline keeps its bound between the points it is fitted at (#1895).

A chamfer cone that meets a wide cylinder almost tangent at one end of a 0.8 mm
edge: the cubic through the vertices is within 0.001 mm at a quarter, a half and
three quarters of each span, and 0.00115 mm away near the end of one.
"""

from __future__ import annotations

from catpart.brep import exact_solid
from catpart.brep.exact_types import FaceSurface

CONE = FaceSurface(
    "CONICAL_SURFACE",
    {
        "origin": (7.8175777581938295, -20.564183117795785, -49.84107072532703),
        "axis": (1.4650362566286183e-08, 2.7728025105190694e-07, 0.9999999999999616),
        "radius": 3.2589247785596984,
        "semi_angle": 0.7853984467585106,
    },
    False,
    "fitted",
    2.862850791454281e-07,
    6.840897667503842e-07,
)
WALL = FaceSurface(
    "CYLINDRICAL_SURFACE",
    {
        "origin": (-0.0020675133741434593, 0.0042220813450661865, -24.60077486460759),
        "axis": (-0.31117385237601736, 0.6356126244180262, -0.7065178166740721),
        "radius": 35.7116553117731,
    },
    False,
    "fitted",
    0.0002603925180937679,
    0.00047116635663257966,
)
START = (8.88361305167702, -23.36838593444051, -50.100330643362966)
END = (9.061175220722294, -23.8354658330268, -49.59999887873347)


def farthest(curve) -> float:
    """The largest distance to the two surfaces, at 64 points of each span."""
    return max(
        exact_solid._surface_distance(point, surface)
        for point in exact_solid._spline_points(curve, 64)
        for surface in (CONE, WALL)
    )


def test_the_edge_is_within_the_bound_between_the_points_too() -> None:
    curve = exact_solid._build_edge_curve(CONE, WALL, [START, END], START, END)

    assert farthest(curve) <= exact_solid.RELAXED_SPLINE_TOLERANCE_MM


def test_the_first_spline_swings_off() -> None:
    # If this changes, the test above no longer covers the second spline.
    edge = CONE, WALL, [START, END], START, END
    curve = exact_solid._interpolating_curve_impl(
        *edge, tolerance=exact_solid.RELAXED_SPLINE_TOLERANCE_MM
    )

    assert farthest(curve) > exact_solid.RELAXED_SPLINE_TOLERANCE_MM
    assert exact_solid._swings_off(curve, CONE, WALL)
