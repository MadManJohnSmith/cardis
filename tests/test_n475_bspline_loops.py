"""N-475 (#879): B-spline loops are classified against the face's area vector.

The saddle fixture of ``test_exact_solid_revolution_bspline`` closes a box
with one B-spline top.  Swapping the surface's u and v parameters gives the
same geometry with the opposite surface normal, so the face is written with
``same_sense`` false, as decoded B-splines often are.  Its one loop follows
the outward mesh winding; projected on the (inward) surface normal it has
negative area, and the emitter used to refuse with
``loop-role-undecided``.
"""

from __future__ import annotations

import dataclasses

import pytest

from catpart.brep import exact_solid
from catpart.brep.exact_solid import render_exact_solid_step
from catpart.brep.surface_fit import refine_face_groups
from test_exact_solid_revolution_bspline import _int_keyed, _saddle_solid


def _swap_uv(surface):
    params = surface.params
    frame = params["frame"]
    swapped = {
        "u_degree": params["v_degree"],
        "v_degree": params["u_degree"],
        "control_points": [list(column) for column in zip(*params["control_points"])],
        "u_multiplicities": params["v_multiplicities"],
        "v_multiplicities": params["u_multiplicities"],
        "u_knots": params["v_knots"],
        "v_knots": params["u_knots"],
        "frame": {
            "origin": frame["origin"],
            "normal": tuple(-value for value in frame["normal"]),
            "u_dir": frame["v_dir"],
            "v_dir": frame["u_dir"],
            "u_min": frame["v_min"],
            "v_min": frame["u_min"],
            "u_span": frame["v_span"],
            "v_span": frame["u_span"],
        },
    }
    return dataclasses.replace(surface, params=swapped)


@pytest.fixture
def reversed_saddle():
    vertices, groups = _saddle_solid()
    refined, fitted = refine_face_groups(vertices, groups)
    surfaces = _int_keyed(refined, fitted)
    assert surfaces[0].entity == "B_SPLINE_SURFACE_WITH_KNOTS"
    surfaces[0] = _swap_uv(surfaces[0])
    return vertices, refined, surfaces


def test_reversed_bspline_face_emits(reversed_saddle):
    vertices, refined, surfaces = reversed_saddle
    export = render_exact_solid_step(
        vertices, refined, surfaces, part_name="n475_reversed_saddle"
    )
    assert export.refusal is None, export.metadata
    counts = export.metadata["entity_counts"]
    assert counts["B_SPLINE_SURFACE_WITH_KNOTS"] == 1
    assert counts["ADVANCED_FACE"] == 6


def test_point_normal_classification_refused_it(reversed_saddle, monkeypatch):
    vertices, refined, surfaces = reversed_saddle
    monkeypatch.setattr(exact_solid, "BSPLINE_LOOPS_BY_AREA_VECTOR", False)
    export = render_exact_solid_step(
        vertices, refined, surfaces, part_name="n475_reversed_saddle"
    )
    assert export.refusal == "loop-role-undecided"
