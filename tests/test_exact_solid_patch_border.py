"""An edge on the border of a stored patch does not leave the patch (dyn-975).

The patch is read along its normal, so a point that slid sideways past the
border measured as on it, and the edge of two coplanar faces was the straight
chord across a curved border.
"""

from __future__ import annotations

import pytest

from catpart.brep import exact_solid
from catpart.brep.exact_types import FaceSurface
from catpart.brep.spline_geometry import surface_nearest

#: Height of the middle of the border over the chord; the curve rises half of it.
BULGE = 0.4


def _patch():
    """A flat patch over 2 x 1 mm whose low border curves into it."""
    return FaceSurface(
        entity="B_SPLINE_SURFACE_WITH_KNOTS",
        params={
            "u_degree": 2,
            "v_degree": 1,
            "control_points": tuple(
                ((x, y, 0.0), (x, 1.0, 0.0))
                for x, y in ((0.0, 0.0), (1.0, BULGE), (2.0, 0.0))
            ),
            "u_knots": (0.0, 1.0),
            "u_multiplicities": (3, 3),
            "v_knots": (0.0, 1.0),
            "v_multiplicities": (2, 2),
        },
        same_sense=True,
        rms_mm=0.0,
        max_mm=0.0,
        provenance="decoded",
    )


def _flat():
    return FaceSurface(
        entity="PLANE",
        params={"origin": (0.0, 0.0, 0.0), "normal": (0.0, 0.0, 1.0)},
        same_sense=True,
        rms_mm=0.0,
        max_mm=0.0,
        provenance="decoded",
    )


@pytest.mark.parametrize("patch_first", [True, False])
def test_the_edge_follows_the_curved_border(patch_first):
    patch, flat = _patch(), _flat()
    pair = (patch, flat) if patch_first else (flat, patch)
    start, end = (0.0, 0.0, 0.0), (2.0, 0.0, 0.0)

    curve = exact_solid._build_edge_curve(*pair, [start, end], start, end)

    assert curve.control_points
    knots = exact_solid.expand_knots(curve.knots, curve.multiplicities)
    for step in range(9):
        t = knots[curve.degree] + (knots[-curve.degree - 1] - knots[curve.degree]) * step / 8
        point = exact_solid._evaluate_spline(curve.control_points, curve.degree, knots, t)
        assert surface_nearest(patch.params, point)[3] <= 1e-6
