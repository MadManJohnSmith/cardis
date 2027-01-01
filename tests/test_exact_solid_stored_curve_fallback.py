"""Unit tests for early stall detection and stored-curve fallback in exact_solid.py."""

from __future__ import annotations

import math

import pytest

from catpart.brep import exact_solid as es
from catpart.brep.exact_types import FaceSurface
from catpart.brep.stored_profiles import StoredCurve


def _cylinder_plane_intersection_fixture():
    """Cylinder (R=5 around Z) intersected by tilted plane z = 0.5 * x."""
    cyl = FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={
            "origin": (0.0, 0.0, 0.0),
            "axis": (0.0, 0.0, 1.0),
            "radius": 5.0,
        },
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=0.0,
    )
    norm_len = math.sqrt(0.25 + 1.0)
    plane = FaceSurface(
        entity="PLANE",
        params={
            "origin": (0.0, 0.0, 0.0),
            "normal": (-0.5 / norm_len, 0.0, 1.0 / norm_len),
        },
        same_sense=True,
        provenance="fitted",
        rms_mm=0.0,
        max_mm=0.0,
    )
    # Arc from theta = 0 to pi/2 on the intersection ellipse.
    angles = [0.0, math.pi / 6.0, math.pi / 3.0, math.pi / 2.0]
    chain = [
        (5.0 * math.cos(t), 5.0 * math.sin(t), 2.5 * math.cos(t))
        for t in angles
    ]
    # Build an accurate cubic B-spline StoredCurve along the same intersection arc.
    dense_ts = [0.5 * math.pi * i / 16.0 for i in range(17)]
    dense_pts = [
        (5.0 * math.cos(t), 5.0 * math.sin(t), 2.5 * math.cos(t))
        for t in dense_ts
    ]
    control, full_knots = es._interpolate_spline(dense_pts, 3)
    distinct = []
    mults = []
    for k in full_knots:
        if distinct and abs(k - distinct[-1]) <= 1e-12:
            mults[-1] += 1
        else:
            distinct.append(k)
            mults.append(1)
    stored = StoredCurve(
        degree=3,
        knots=tuple(distinct),
        multiplicities=tuple(mults),
        poles=control,
        used=(distinct[0], distinct[-1]),
    )
    return cyl, plane, chain, stored


def test_stored_curve_fallback_recovers_stalled_projection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When _project_to_intersection stalls, _interpolating_curve_impl recovers from stored_curves."""
    cyl, plane, chain, stored = _cylinder_plane_intersection_fixture()
    v_start, v_end = chain[0], chain[-1]

    def stalled_project(*_args, **_kwargs):
        raise es.ExactSolidError("edge-spline-exceeded", "simulated Newton stall")

    monkeypatch.setattr(es, "_project_to_intersection", stalled_project)

    # Without stored curves, fails closed.
    with pytest.raises(es.ExactSolidError) as exc_info:
        es._interpolating_curve_impl(
            cyl, plane, chain, v_start, v_end, tolerance=1e-4
        )
    assert exc_info.value.refusal == "edge-spline-exceeded"

    # With matching stored curve, recovers a valid B_SPLINE within tolerance.
    recovered = es._interpolating_curve_impl(
        cyl,
        plane,
        chain,
        v_start,
        v_end,
        tolerance=1e-4,
        stored_curves=(stored,),
    )
    assert recovered.kind == "B_SPLINE"
    assert recovered.start == v_start
    assert recovered.end == v_end
    assert recovered.max_deviation_mm <= 1e-4


def test_refinement_stall_exits_before_10_passes_and_uses_stored_curve(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-improving refinement exits early (< 10 passes) and recovers via stored_curves."""
    cyl, plane, chain, stored = _cylinder_plane_intersection_fixture()
    v_start, v_end = chain[0], chain[-1]

    main_loop_calls = 0
    in_adaptive = False
    in_fallback = False
    stored_called = False
    real_interpolate = es._interpolate_spline
    real_surface_distance = es._surface_distance
    real_adaptive = es._adaptive_projected_spline
    real_stored_edge = es._stored_curve_edge

    def counting_interpolate(points, degree):
        nonlocal main_loop_calls
        if not in_adaptive and not in_fallback:
            main_loop_calls += 1
        return real_interpolate(points, degree)

    def stalling_distance(point, surface):
        if not in_fallback:
            return 0.05  # constant > tolerance -> triggers stall after 4 passes
        return real_surface_distance(point, surface)

    def wrapped_adaptive(*args, **kwargs):
        nonlocal in_adaptive
        in_adaptive = True
        try:
            return real_adaptive(*args, **kwargs)
        finally:
            in_adaptive = False

    def wrapped_stored_edge(*args, **kwargs):
        nonlocal in_fallback, stored_called
        stored_called = True
        in_fallback = True
        try:
            return real_stored_edge(*args, **kwargs)
        finally:
            in_fallback = False

    monkeypatch.setattr(es, "_interpolate_spline", counting_interpolate)
    monkeypatch.setattr(es, "_surface_distance", stalling_distance)
    monkeypatch.setattr(es, "_adaptive_projected_spline", wrapped_adaptive)
    monkeypatch.setattr(es, "_stored_curve_edge", wrapped_stored_edge)

    recovered = es._interpolating_curve_impl(
        cyl,
        plane,
        chain,
        v_start,
        v_end,
        tolerance=1e-4,
        stored_curves=(stored,),
    )
    assert recovered.kind == "B_SPLINE"
    assert recovered.max_deviation_mm <= 1e-4
    assert stored_called
    # Must exit well before 10 refinement passes (initial pass + 3 stalled passes = 4).
    assert main_loop_calls < 6


def test_adaptive_projected_spline_runs_before_stored_curve_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When legacy refinement fails, _adaptive_projected_spline is tried before _stored_curve_edge."""
    cyl, plane, chain, stored = _cylinder_plane_intersection_fixture()
    v_start, v_end = chain[0], chain[-1]
    order: list[str] = []

    real_adaptive = es._adaptive_projected_spline
    real_stored = es._stored_curve_edge

    def spy_adaptive(*args, **kwargs):
        order.append("adaptive")
        return real_adaptive(*args, **kwargs)

    def spy_stored(*args, **kwargs):
        order.append("stored")
        return real_stored(*args, **kwargs)

    # Force the main loop to hit the stall guard while adaptive still sees true distances.
    in_adaptive = False
    real_surface_distance = es._surface_distance

    def main_only_stall(point, surface):
        if not in_adaptive:
            return 0.05
        return real_surface_distance(point, surface)

    def wrapped_adaptive(*args, **kwargs):
        nonlocal in_adaptive
        in_adaptive = True
        try:
            return spy_adaptive(*args, **kwargs)
        finally:
            in_adaptive = False

    monkeypatch.setattr(es, "_surface_distance", main_only_stall)
    monkeypatch.setattr(es, "_adaptive_projected_spline", wrapped_adaptive)
    monkeypatch.setattr(es, "_stored_curve_edge", spy_stored)

    recovered = es._interpolating_curve_impl(
        cyl,
        plane,
        chain,
        v_start,
        v_end,
        tolerance=1e-4,
        stored_curves=(stored,),
    )
    assert recovered.kind == "B_SPLINE"
    assert recovered.max_deviation_mm <= 1e-4
    assert order == ["adaptive"]


def test_stored_curve_fallback_fails_closed_on_off_surface_curve(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stored curve that misses the surfaces is rejected fail-closed."""
    cyl, plane, chain, stored = _cylinder_plane_intersection_fixture()
    v_start, v_end = chain[0], chain[-1]
    shifted_poles = tuple((x, y, z + 5.0) for x, y, z in stored.poles)
    bad_curve = StoredCurve(
        degree=stored.degree,
        knots=stored.knots,
        multiplicities=stored.multiplicities,
        poles=shifted_poles,
        used=stored.used,
    )

    def stalled_project(*_args, **_kwargs):
        raise es.ExactSolidError("edge-spline-exceeded", "simulated Newton stall")

    monkeypatch.setattr(es, "_project_to_intersection", stalled_project)

    with pytest.raises(es.ExactSolidError) as exc_info:
        es._interpolating_curve_impl(
            cyl,
            plane,
            chain,
            v_start,
            v_end,
            tolerance=1e-4,
            stored_curves=(bad_curve,),
        )
    assert exc_info.value.refusal == "edge-spline-exceeded"


def test_with_stored_curves_context_manager() -> None:
    cyl, plane, chain, stored = _cylinder_plane_intersection_fixture()
    assert es._STORED_CURVES.get() == ()
    with es.with_stored_curves((stored,)):
        assert es._STORED_CURVES.get() == (stored,)
    assert es._STORED_CURVES.get() == ()


@pytest.mark.parametrize("direction", [1.0, -1.0])
def test_closed_stored_curve_edge_runs_the_way_its_chain_runs(
    direction: float,
) -> None:
    """A closed edge takes its direction from the chain, not from the curve."""
    cyl, plane, _chain, arc = _cylinder_plane_intersection_fixture()

    def on_ellipse(theta: float) -> tuple[float, float, float]:
        return (5.0 * math.cos(theta), 5.0 * math.sin(theta), 2.5 * math.cos(theta))

    # The whole ellipse, parameterised counter-clockwise about +Z.
    control, full_knots = es._interpolate_spline(
        [on_ellipse(2.0 * math.pi * i / 64.0) for i in range(65)], 3
    )
    distinct = sorted(set(full_knots))
    stored = StoredCurve(
        degree=arc.degree,
        knots=tuple(distinct),
        multiplicities=tuple(full_knots.count(k) for k in distinct),
        poles=control,
        used=(distinct[0], distinct[-1]),
    )
    # The chain starts away from the curve's own seam and goes once around.
    chain = [on_ellipse(1.0 + direction * 2.0 * math.pi * i / 8.0) for i in range(9)]
    vertex = chain[0]

    edge = es._stored_curve_edge(
        cyl, plane, chain, vertex, vertex, (stored,), tolerance=1e-2
    )

    assert edge is not None
    assert edge.closed
    assert edge.same_sense
    angles = es._unwrapped_angles([math.atan2(y, x) for x, y, _z in edge.control_points])
    assert angles[-1] - angles[0] == pytest.approx(direction * 2.0 * math.pi)


def test_stored_curve_fallback_lets_the_part_timeout_through() -> None:
    """The runner's per-part cap is not a rejected candidate curve."""
    cyl, plane, chain, stored = _cylinder_plane_intersection_fixture()

    class Expiring:
        used = stored.used
        knots = stored.knots

        def evaluate(self, _t: float) -> tuple[float, float, float]:
            raise TimeoutError("part cap")

    with pytest.raises(TimeoutError):
        es._stored_curve_edge(
            cyl, plane, chain, chain[0], chain[-1], (Expiring(),), tolerance=1e-4
        )
