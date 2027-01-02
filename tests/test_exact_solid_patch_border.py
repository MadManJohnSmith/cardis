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
def test_the_edge_follows_the_curved_border_on_the_last_road(patch_first):
    patch, flat = _patch(), _flat()
    pair = (patch, flat) if patch_first else (flat, patch)
    start, end = (0.0, 0.0, 0.0), (2.0, 0.0, 0.0)

    with exact_solid.with_border_lines() as replaced:
        curve = exact_solid._build_edge_curve(*pair, [start, end], start, end)

    assert replaced
    assert _farthest(curve, patch) <= 1e-6


def test_the_first_attempt_keeps_its_curve():
    # The border line makes a first attempt pass that used to fail, and then the
    # decoded stored solids of the part are never tried (PR 1823).
    patch = _patch()
    start, end = (0.0, 0.0, 0.0), (2.0, 0.0, 0.0)

    curve = exact_solid._build_edge_curve(patch, _flat(), [start, end], start, end)

    assert _farthest(curve, patch) > 0.1


def test_an_edge_with_no_line_of_the_patch_is_projected_on_the_patch(monkeypatch):
    """The whole distance brings the curve back to the border (#1895)."""
    patch = _patch()
    start, end = (0.0, 0.0, 0.0), (2.0, 0.0, 0.0)
    monkeypatch.setattr(exact_solid, "_parameter_line_edge", lambda *_a, **_k: None)

    with exact_solid.with_border_lines() as replaced:
        curve = exact_solid._build_edge_curve(patch, _flat(), [start, end], start, end)

    assert replaced == [1]
    assert _farthest(curve, patch) <= exact_solid.RELAXED_SPLINE_TOLERANCE_MM


def test_an_edge_that_cannot_reach_the_patch_is_reported(monkeypatch):
    """The first curve stays, and the list says that it is far from its face."""
    patch = _patch()
    start, end = (0.0, 0.0, 0.0), (2.0, 0.0, 0.0)
    monkeypatch.setattr(exact_solid, "_edge_on_patches", lambda *_args: None)

    with exact_solid.with_border_lines() as replaced:
        curve = exact_solid._build_edge_curve(patch, _flat(), [start, end], start, end)

    assert replaced == [0]
    assert _farthest(curve, patch) > 0.1


def test_the_search_stops_after_some_failures_but_still_counts(monkeypatch):
    patch = _patch()
    start, end = (0.0, 0.0, 0.0), (2.0, 0.0, 0.0)
    searches = []
    monkeypatch.setattr(exact_solid, "_edge_on_patches", lambda *_args: searches.append(1))
    edges = exact_solid._PATCH_FAILURES + 3

    with exact_solid.with_border_lines() as replaced:
        for _edge in range(edges):
            exact_solid._build_edge_curve(patch, _flat(), [start, end], start, end)

    assert replaced == [0] * edges
    assert len(searches) == exact_solid._PATCH_FAILURES


def test_a_spline_that_swings_away_from_its_chord_becomes_the_chord(monkeypatch):
    """Two vertices on a straight border: nothing justifies a detour (#1895)."""
    patch = _patch()
    start, end = (0.0, 1.0, 0.0), (2.0, 1.0, 0.0)
    swing = exact_solid.EdgeCurveGeometry(
        kind="B_SPLINE",
        start=start,
        end=end,
        closed=False,
        control_points=(start, (0.5, 20.0, 0.0), (1.5, 20.0, 0.0), end),
        degree=3,
        knots=(0.0, 1.0),
        multiplicities=(4, 4),
    )
    monkeypatch.setattr(exact_solid, "_build_edge_curve_ladder", lambda *_args: swing)
    monkeypatch.setattr(exact_solid, "_parameter_line_edge", lambda *_a, **_k: None)

    with exact_solid.with_border_lines() as replaced:
        curve = exact_solid._build_edge_curve(patch, _flat(), [start, end], start, end)

    assert replaced == [1]
    assert (curve.kind, curve.start, curve.end) == ("LINE", start, end)


def _farthest(curve, patch):
    knots = exact_solid.expand_knots(curve.knots, curve.multiplicities)
    low, high = knots[curve.degree], knots[-curve.degree - 1]
    return max(
        surface_nearest(
            patch.params,
            exact_solid._evaluate_spline(
                curve.control_points, curve.degree, knots, low + (high - low) * step / 8
            ),
        )[3]
        for step in range(9)
    )
