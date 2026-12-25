"""What `_claim_strips` keeps gives the same answers as before (dyn-924)."""

from __future__ import annotations

from types import SimpleNamespace

from catpart.brep import surface_fit as sf


def _sheet(points):
    knots = (0.0, 1.0)
    return SimpleNamespace(
        u_degree=1,
        v_degree=1,
        control_points=points,
        weights=None,
        u_multiplicities=(2, 2),
        v_multiplicities=(2, 2),
        u_knots=knots,
        v_knots=knots,
    )


def test_a_triangle_edge_has_one_name_from_both_sides():
    refs = [(0, 10), (0, 9), (1, 2)]
    want = {tuple(sorted(pair, key=repr)) for pair in zip(refs, refs[1:] + refs[:1])}
    assert set(sf._triangle_edges(tuple(refs))) == want
    assert set(sf._triangle_edges(tuple(reversed(refs)))) == want


def test_a_stored_patch_keeps_its_fields_and_a_caller_cannot_change_them():
    points = (((0.0, 0.0, 0.0), (0.0, 1.0, 0.0)), ((1.0, 0.0, 0.0), (1.0, 1.0, 0.0)))
    patch = _sheet(points)
    first, second = sf._bspline_params(patch), sf._bspline_params(patch)
    assert all(first[name] is second[name] for name in first)
    first["u_degree"] = 7
    assert sf._bspline_params(patch)["u_degree"] == 1


def test_a_patch_made_of_lists_is_read_again():
    points = [[(0.0, 0.0, 0.0), (0.0, 1.0, 0.0)], [(1.0, 0.0, 0.0), (1.0, 1.0, 0.0)]]
    patch = _sheet(points)
    assert sf._bspline_params(patch)["control_points"][1][1] == (1.0, 1.0, 0.0)
    points[1][1] = (1.0, 1.0, 5.0)
    assert sf._bspline_params(patch)["control_points"][1][1] == (1.0, 1.0, 5.0)
