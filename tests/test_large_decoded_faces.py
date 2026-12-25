"""A large face takes the B-spline that the file stores (#1254, dyn-918)."""

from __future__ import annotations

import math

import pytest

from catpart.brep import surface_fit as sf
from catpart.brep.exact_types import FaceGroup
from catpart.brep.spline_geometry import surface_evaluate
from catpart.geometry.surface import DecodedBSplineSurface

TURNS = 9
ALONG = 8 * TURNS + 1


def _spring(shift: float = 0.0) -> DecodedBSplineSurface:
    """A ribbon that goes around ``TURNS`` times."""
    control = tuple(
        tuple(
            (
                (4.0 + side) * math.cos(0.25 * math.pi * k),
                (4.0 + side) * math.sin(0.25 * math.pi * k),
                0.25 * k + shift,
            )
            for k in range(ALONG)
        )
        for side in (0.0, 0.5, 1.0, 1.5)
    )
    points = [point for row in control for point in row]
    box = [f(p[k] for p in points) for k in range(3) for f in (min, max)]
    inner = ALONG - 4
    return DecodedBSplineSurface(
        u_degree=3,
        v_degree=3,
        control_points=control,
        u_knots=(0.0, 1.0),
        v_knots=tuple(float(k) for k in range(inner + 2)),
        u_multiplicities=(4, 4),
        v_multiplicities=(4, *([1] * inner), 4),
        weights=None,
        bbox=tuple(box),
        source_family="test",
        source_offset=0,
    )


def _face(surface: DecodedBSplineSurface, steps: int) -> tuple[list, FaceGroup]:
    params = sf._bspline_params(surface)
    last = surface.v_knots[-1]
    points = [
        surface_evaluate(params, a / 3.0, last * b / steps)
        for b in range(steps + 1)
        for a in range(4)
    ]
    triangles = tuple(
        triangle
        for corner in (4 * b + a for b in range(steps) for a in range(3))
        for triangle in ((corner, corner + 1, corner + 5), (corner, corner + 5, corner + 4))
    )
    return points, FaceGroup(0, 0, triangles, "record")


@pytest.mark.parametrize("steps", [100, 300])
def test_a_long_ribbon_takes_its_surface(steps: int) -> None:
    surface = _spring()
    points, group = _face(surface, steps)
    assert (len(points) > sf.BSPLINE_DENSE_RETRY_MAX_POINTS) is (steps == 300)
    found = sf.match_decoded_bspline_group(points, group, (surface,), tol_mm=1e-3)
    assert found is not None
    assert found.provenance == "decoded"
    assert found.max_mm <= 1e-3


def test_a_large_face_does_not_take_a_surface_beside_it() -> None:
    points, group = _face(_spring(), 300)
    beside = _spring(shift=0.004)
    assert sf.match_decoded_bspline_group(points, group, (beside,), tol_mm=1e-3) is None
    both = (beside, _spring())
    found = sf.match_decoded_bspline_group(points, group, both, tol_mm=1e-3)
    assert found.params["control_points"] == both[1].control_points


def test_one_vertex_off_the_surface_is_enough_to_refuse_it() -> None:
    surface = _spring()
    points, group = _face(surface, 300)
    points[601] = tuple(c + 0.01 for c in points[601])
    assert sf.match_decoded_bspline_group(points, group, (surface,), tol_mm=1e-3) is None
