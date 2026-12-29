"""dyn-128 phase 2: D1 projection robustness and continuation.

The real-surface case at the end is the plane/torus edge from the
committed census that remains a genuine branch-bridge refusal: both
endpoints sit on different connected components of the fitted
``PLANE cap TORUS`` intersection, so no curve on the fitted pair can
connect them inside the 1e-3 mm metric.  The test pins that the
adaptive fallback fails closed instead of accepting an off-surface
bridge.
"""

from __future__ import annotations

import math

import pytest

from catpart.brep import exact_solid
from catpart.brep.exact_solid import (
    FaceSurface,
    ExactSolidError,
    _adaptive_projected_spline,
    _interpolating_curve_impl,
    _project_to_intersection,
    _signed_distance_gradient,
)

Point = tuple[float, float, float]


def _plane(normal: Point, origin: Point, max_mm: float = 0.0) -> FaceSurface:
    return FaceSurface(
        entity="PLANE",
        params={"normal": normal, "origin": origin},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=max_mm,
    )


def _cylinder(
    origin: Point, axis: Point, radius: float, max_mm: float = 0.0
) -> FaceSurface:
    return FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": origin, "axis": axis, "radius": radius},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=max_mm,
    )


def _torus(
    origin: Point,
    axis: Point,
    major_radius: float,
    minor_radius: float,
    max_mm: float,
) -> FaceSurface:
    return FaceSurface(
        entity="TOROIDAL_SURFACE",
        params={
            "origin": origin,
            "axis": axis,
            "major_radius": major_radius,
            "minor_radius": minor_radius,
        },
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=max_mm,
    )


def _residual(point: Point, surface: FaceSurface) -> float:
    value, _ = _signed_distance_gradient(surface, point)
    return abs(value)


def test_backtracking_projection_reaches_both_surfaces() -> None:
    plane = _plane((0.0, 0.0, 1.0), (0.0, 0.0, 3.0))
    cylinder = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    # A 95 mm overshoot: the unbounded min-norm step is long, and the
    # line search has to accept only residual-decreasing halvings.
    projected = _project_to_intersection(
        (0.1, 0.0, 100.0), plane, cylinder, tolerance_mm=5e-5
    )
    assert _residual(projected, plane) <= 1e-9
    assert _residual(projected, cylinder) <= 1e-9
    assert math.isclose(projected[2], 3.0, abs_tol=1e-9)


def test_seeded_continuation_stays_on_the_seed_branch() -> None:
    first = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    second = _cylinder((6.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0)
    # Parallel equal cylinders: x = 3, y = +/-4.  The raw point is on
    # the +y branch; the seed is just off the -y branch.
    raw: Point = (3.05, 4.0, 1.0)
    seed: Point = (3.2, -3.9, 0.5)
    plain = _project_to_intersection(raw, first, second, tolerance_mm=5e-5)
    seeded = _project_to_intersection(
        raw,
        first,
        second,
        tolerance_mm=5e-5,
        seed=seed,
        trust_radius_mm=0.5,
    )
    assert plain[1] > 0.0
    assert seeded[1] < 0.0
    assert _residual(seeded, first) <= 5e-5
    assert _residual(seeded, second) <= 5e-5


# The committed 05091b5d... edge 55: a plane/torus near-tangency whose
# two endpoints lie on two separate intersection loops 0.79 mm apart.
BRANCH_PLANE = _plane(
    (-0.0, -1.0, -0.0),
    (-8.74343729019165, -15.0, -3.2363795042037964),
)
BRANCH_TORUS = _torus(
    (-8.743424648688343, -15.468806346156763, -4.185631897846377),
    (4.647587378345533e-05, 0.3795172213888955, -0.925184671570625),
    1.6565085848400045,
    0.9616402787172835,
    0.0006463187922097768,
)
BRANCH_CHAIN = (
    (-9.138625893958503, -15.000273266668847, -3.671866350072796),
    (-8.348251880047025, -15.0002786789133, -3.6718664228572635),
)


def test_real_branch_bridge_fails_closed() -> None:
    assert _adaptive_projected_spline(
        BRANCH_PLANE, BRANCH_TORUS, BRANCH_CHAIN, 1e-3
    ) is None
    with pytest.raises(ExactSolidError) as caught:
        _interpolating_curve_impl(
            BRANCH_PLANE,
            BRANCH_TORUS,
            BRANCH_CHAIN,
            BRANCH_CHAIN[0],
            BRANCH_CHAIN[-1],
            tolerance=1e-3,
        )
    assert caught.value.refusal == "edge-spline-exceeded"


@pytest.mark.parametrize("gap", [0.0, 2e-6])
def test_a_tangent_pair_ends_when_more_steps_do_not_help(monkeypatch, gap: float) -> None:
    """#1256: a wall and a fillet that touch, each within a few nanometres."""
    wall = _plane((0.0, 0.0, 1.0), (0.0, 0.0, 5.0 + gap))
    fillet = _cylinder((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), 5.0)
    calls = []
    measure = exact_solid._projection_residual

    def counted(*args):
        calls.append(args)
        return measure(*args)

    monkeypatch.setattr(exact_solid, "_projection_residual", counted)
    raw = (3.0, 1e-3, 5.0 + 1e-3)
    point = _project_to_intersection(raw, wall, fillet, tolerance_mm=5e-5)
    assert _residual(point, wall) <= 5e-6
    assert _residual(point, fillet) <= 5e-6
    assert math.dist(point, raw) <= 2e-3
    assert len(calls) <= 60


@pytest.mark.parametrize(
    ("offset", "step", "tolerance"), [(4.9e-6, 1.2e-6, 5e-5), (9.5e-5, 5e-6, 1e-3)]
)
def test_a_slow_search_that_still_gets_nearer_goes_on(
    offset: float, step: float, tolerance: float
) -> None:
    """#1256: two exact parts were lost when this search ended early."""
    wall = _plane((0.0, 0.0, 1.0), (0.0, 0.0, 3.0))
    fillet = _cylinder((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), 5.0)
    point = _project_to_intersection(
        (3.0, 4.0, 3.0 + offset), wall, fillet, tolerance_mm=tolerance, trust_radius_mm=step
    )
    assert _residual(point, wall) <= 1e-12
    assert _residual(point, fillet) <= 1e-12


def test_a_pair_that_does_not_meet_is_still_refused() -> None:
    wall = _plane((0.0, 0.0, 1.0), (0.0, 0.0, 5.0 + 1e-3))
    fillet = _cylinder((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), 5.0)
    with pytest.raises(ExactSolidError):
        _project_to_intersection((3.0, 0.0, 5.0), wall, fillet, tolerance_mm=5e-5)


def _tangent_cone_cylinder(
    gap_mm: float = 0.0, *, axis_shift_mm: float = 0.0
) -> tuple[FaceSurface, FaceSurface]:
    """Cylinder and cone tangent along the generatrix x=5, y=0 (modeled on 9b1c847216a3)."""
    semi_angle = 0.2
    axis_cone = (-math.sin(semi_angle), 0.0, math.cos(semi_angle))
    radial_hat = (math.cos(semi_angle), 0.0, math.sin(semi_angle))
    base_radius = 8.0
    base_origin = (
        5.0 - base_radius * radial_hat[0] + gap_mm,
        0.0,
        -base_radius * radial_hat[2],
    )
    shifted_origin = (
        base_origin[0] + axis_shift_mm * axis_cone[0],
        base_origin[1] + axis_shift_mm * axis_cone[1],
        base_origin[2] + axis_shift_mm * axis_cone[2],
    )
    shifted_radius = base_radius + axis_shift_mm * math.tan(semi_angle)
    cylinder = _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0, max_mm=1e-6)
    cone = FaceSurface(
        entity="CONICAL_SURFACE",
        params={
            "origin": shifted_origin,
            "axis": axis_cone,
            "radius": shifted_radius,
            "semi_angle": semi_angle,
        },
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=1e-6,
    )
    return cylinder, cone


@pytest.mark.parametrize("gap_mm", [0.0, 1e-6, 2e-5, 4e-5, -1e-6])
def test_tangent_cone_cylinder_converges_without_oscillation_stall(
    monkeypatch, gap_mm: float
) -> None:
    """Near-parallel cone-cylinder gradients damp oscillation and converge promptly."""
    cylinder, cone = _tangent_cone_cylinder(gap_mm)
    calls = []
    measure = exact_solid._projection_residual

    def counted(*args):
        calls.append(args)
        return measure(*args)

    monkeypatch.setattr(exact_solid, "_projection_residual", counted)
    raw = (5.0 + 1e-4, 1e-3, 5.0)
    point = _project_to_intersection(raw, cylinder, cone, tolerance_mm=5e-5)
    assert _residual(point, cylinder) <= 5e-5
    assert _residual(point, cone) <= 5e-5
    assert math.dist(point, raw) <= 5e-3
    assert len(calls) <= 120


def test_tangent_cone_cylinder_origin_shift_is_invariant() -> None:
    """Shifting a cone origin along its axis preserves the tangent edge projection."""
    raw = (5.0 + 1e-4, 1e-3, 5.0)
    cyl_a, cone_a = _tangent_cone_cylinder(1e-6, axis_shift_mm=0.0)
    cyl_b, cone_b = _tangent_cone_cylinder(1e-6, axis_shift_mm=12.5)
    point_a = _project_to_intersection(raw, cyl_a, cone_a, tolerance_mm=5e-5)
    point_b = _project_to_intersection(raw, cyl_b, cone_b, tolerance_mm=5e-5)
    assert point_a == pytest.approx(point_b, abs=1e-9)


def test_tangent_cone_cylinder_infeasible_gap_fails_closed_promptly(
    monkeypatch,
) -> None:
    """An infeasible tangent cone-cylinder gap fails closed without burning 80x14 calls."""
    cylinder, cone = _tangent_cone_cylinder(1e-4)
    calls = []
    measure = exact_solid._projection_residual

    def counted(*args):
        calls.append(args)
        return measure(*args)

    monkeypatch.setattr(exact_solid, "_projection_residual", counted)
    with pytest.raises(ExactSolidError) as caught:
        _project_to_intersection(
            (5.0 + 1e-4, 1e-3, 5.0), cylinder, cone, tolerance_mm=5e-5
        )
    assert caught.value.refusal == "edge-spline-exceeded"
    assert len(calls) <= 150
