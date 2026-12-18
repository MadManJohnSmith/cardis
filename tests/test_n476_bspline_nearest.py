"""N-476 (#880): a far projection onto a long decoded B-spline is retried.

The fixture is a half tube of radius 8 mm swept along a 400 mm wavy
spine with 30 knot spans, the shape of the harness tubes and bundle
segments refused as ``unsupported-surface``.  Every sample point lies on
the patch, so a correct projection returns a distance of ~0.
"""

from __future__ import annotations

import math

import pytest

from catpart.brep import exact_solid
from catpart.brep.exact_solid import ExactSolidError, ShellFaceGroup
from catpart.brep.exact_types import FaceSurface
from catpart.brep.spline_geometry import (
    expand_knots,
    open_uniform_knots,
    surface_evaluate,
    surface_nearest,
)

ON_SURFACE_MM = 1e-6


def _tube_params() -> dict:
    v_count, u_count, degree = 33, 5, 3
    v_knots, v_mults = open_uniform_knots(v_count, degree)
    u_knots, u_mults = open_uniform_knots(u_count, degree)
    radius = 8.0
    control = []
    for i in range(u_count):
        angle = math.pi * i / (u_count - 1)
        row = []
        for j in range(v_count):
            t = j / (v_count - 1)
            row.append(
                (
                    400.0 * t,
                    20.0 * math.sin(4.0 * math.pi * t) + radius * math.cos(angle),
                    radius * math.sin(angle),
                )
            )
        control.append(row)
    return {
        "control_points": control,
        "u_degree": degree,
        "v_degree": degree,
        "u_knots": u_knots,
        "u_multiplicities": u_mults,
        "v_knots": v_knots,
        "v_multiplicities": v_mults,
    }


def _samples(params: dict) -> list[tuple[float, float, float]]:
    return [
        surface_evaluate(params, a / 10.0, b / 300.0)
        for a in range(11)
        for b in range(0, 301, 3)
    ]


def test_fixed_scan_lands_on_the_wrong_side_of_a_long_tube() -> None:
    params = _tube_params()
    misses = [
        point
        for point in _samples(params)
        if surface_nearest(params, point)[3] > ON_SURFACE_MM
    ]
    assert misses, "the fixture no longer reproduces the fixed-scan defect"


def test_span_seeded_projection_finds_every_on_surface_point() -> None:
    params = _tube_params()
    worst = max(
        surface_nearest(params, point, span_seeds=True)[3] for point in _samples(params)
    )
    assert worst <= ON_SURFACE_MM


def test_span_seeds_never_return_a_farther_point() -> None:
    params = _tube_params()
    for point in _samples(params)[::7]:
        off = (point[0], point[1], point[2] + 3.0)
        fixed = surface_nearest(params, off)[3]
        seeded = surface_nearest(params, off, span_seeds=True)[3]
        assert seeded <= fixed


def test_expand_knots_is_unchanged_by_its_cache() -> None:
    knots, mults = open_uniform_knots(9, 3)
    expected = tuple(
        float(knot) for knot, count in zip(knots, mults) for _ in range(count)
    )
    assert expand_knots(knots, mults) == expected
    assert expand_knots(list(knots), list(mults)) == expected


def _decoded_tube_face() -> tuple[list, ShellFaceGroup, FaceSurface]:
    params = _tube_params()
    rows, columns = 11, 101
    points = [
        surface_evaluate(params, a / (rows - 1), b / (columns - 1))
        for a in range(rows)
        for b in range(columns)
    ]
    triangles = []
    for a in range(rows - 1):
        for b in range(columns - 1):
            p00 = a * columns + b
            p01 = p00 + 1
            p10 = p00 + columns
            p11 = p10 + 1
            triangles.append((p00, p10, p11))
            triangles.append((p00, p11, p01))
    face = ShellFaceGroup(0, 0, "record", tuple(triangles))
    surface = FaceSurface(
        "B_SPLINE_SURFACE_WITH_KNOTS", params, True, "decoded", 0.0, 0.0
    )
    return points, face, surface


def test_containment_check_accepts_the_decoded_tube() -> None:
    points, face, surface = _decoded_tube_face()
    exact_solid._validate_curved_fit(points, face, surface)


def test_containment_check_refuses_with_the_switch_off(monkeypatch) -> None:
    monkeypatch.setattr(exact_solid, "BSPLINE_NEAREST_SPAN_SEEDS", False)
    points, face, surface = _decoded_tube_face()
    with pytest.raises(ExactSolidError) as error:
        exact_solid._validate_curved_fit(points, face, surface)
    assert error.value.refusal == "unsupported-surface"
