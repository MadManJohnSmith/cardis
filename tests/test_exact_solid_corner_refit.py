"""Corner-refit root causes and the dyn-18 acceptance policy (CI-safe).

The cp-07c pilot measured 185 ``corner-refit-exceeded`` refusals.  The
dyn-18 diagnosis split them into three mechanisms, each pinned here:

* a G1 tangent corner whose fitted cylinder radius is off by a few
  micro-millimetres; the untruncated Gauss-Newton slides the corner by
  ``sqrt(2 R delta)`` (millimetres), so the refit must keep the decoded
  seed when the seed already sits inside the declared fit envelope;
* a large-coordinate corner where the decoded tessellation is float32:
  a two-ULP step at |X| ~ 1e5 mm is ~1.6e-2 mm, above the cp-06 2e-3 mm
  contract, so the displacement allowance grows with the float32 ULP;
* a rank-deficient (duplicate/coplanar) surface set, where the
  truncated-SVD solver must return the minimum-norm point instead of
  dividing by a zero mode.

The negatives keep the policy fail-closed: a corner displaced beyond
the measured budgets still refuses with a specific label.
"""

from __future__ import annotations

import math

import pytest

from catpart.brep.exact_solid import (
    CORNER_REFIT_TOLERANCE_MM,
    ExactSolidError,
    FaceSurface,
    _CornerSolve,
    _accept_corner_refit,
    _corner_residual_limit,
    _corner_shift_limit,
    _refit_corner,
    _solve_corner,
    _solve_tangent_corner,
    build_shell_topology,
    record_balanced_corners,
)

Point = tuple[float, float, float]


def _plane(normal: Point, origin: Point, *, max_mm: float = 0.0) -> FaceSurface:
    return FaceSurface(
        entity="PLANE",
        params={"normal": normal, "origin": origin},
        same_sense=True,
        provenance="decoded",
        rms_mm=0.0,
        max_mm=max_mm,
    )


def _cylinder(
    origin: Point,
    axis: Point,
    radius: float,
    *,
    max_mm: float = 0.0,
) -> FaceSurface:
    return FaceSurface(
        entity="CYLINDRICAL_SURFACE",
        params={"origin": origin, "axis": axis, "radius": radius},
        same_sense=True,
        provenance="fitted",
        rms_mm=max_mm,
        max_mm=max_mm,
    )


def _distance(a: Point, b: Point) -> float:
    return math.dist(a, b)


def test_shift_limit_stays_the_pre_registered_contract() -> None:
    # The pilot measured 2.2-4.2 float32 ULPs at large coordinates, but a
    # scale-aware allowance was A/B-tested and changed zero part
    # outcomes; the acceptance policy keeps fit-consistent seeds instead.
    assert _corner_shift_limit() == CORNER_REFIT_TOLERANCE_MM


def test_large_coordinate_slide_keeps_a_fit_consistent_seed() -> None:
    """A float32-ULP slide at |X| ~ 1e5 does not move a fit-consistent seed.

    The candidate intersection is 0.02 mm away (2.5 ULPs), above the
    fixed 2e-3 mm contract; the seed residual (1e-6 mm) is inside the
    declared fit envelope, so the decoded corner is kept unchanged.
    """
    seed = (100_000.0, 100_000.0, 0.0)
    solved = _CornerSolve(
        point=(100_000.02, 100_000.0, 0.0),
        residual_mm=0.0,
        seed_residual_mm=1e-6,
        shift_mm=0.02,
        rank=3,
    )
    point, refusal, action = _accept_corner_refit(
        solved, seed, _corner_shift_limit(), 2e-6
    )
    assert refusal is None
    assert action == "seed"
    assert point == seed


def test_large_coordinate_seed_outside_fit_still_refuses() -> None:
    seed = (100_000.0, 100_000.0, 0.0)
    solved = _CornerSolve(
        point=(100_000.02, 100_000.0, 0.0),
        residual_mm=0.0,
        seed_residual_mm=1e-3,
        shift_mm=0.02,
        rank=3,
    )
    _point, refusal, action = _accept_corner_refit(
        solved, seed, _corner_shift_limit(), 2e-6
    )
    assert refusal == "corner-refit-shift-exceeded"
    assert action == "refused"


def test_same_absolute_offset_at_small_coordinates_is_refused() -> None:
    surfaces = [
        _plane((1.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
        _plane((0.0, 1.0, 0.0), (0.0, 0.0, 0.0)),
        _cylinder((-10.0, 0.0, 0.0), (0.0, 0.0, 1.0), 10.0),
    ]
    with pytest.raises(Exception) as raised:
        _refit_corner(surfaces, (0.02, 0.0, 0.0), 0)
    assert type(raised.value).__name__ == "ExactSolidError"
    assert raised.value.refusal == "corner-refit-shift-exceeded"  # type: ignore[attr-defined]


def test_rank_deficient_duplicate_plane_corner_is_stable() -> None:
    duplicate = (0.0, 1.0, 0.0)
    surfaces = [
        _plane(duplicate, (0.0, 0.0, 0.0)),
        _plane(duplicate, (0.0, 0.0, 0.0)),
        _plane((0.0, 0.0, 1.0), (0.0, 0.0, 0.0)),
        _cylinder((0.0, 5.0, 0.0), (0.0, 0.0, 1.0), 5.0),
    ]
    seed = (0.0, 0.0, 0.0)
    solved = _solve_corner(surfaces, seed)
    assert solved.failure is None
    assert solved.rank == 2
    assert solved.shift_mm <= 1e-12
    point, refusal, action = _accept_corner_refit(
        solved,
        seed,
        _corner_shift_limit(),
        1e-8,
    )
    assert refusal is None
    assert action == "candidate"
    assert _distance(point, seed) <= 1e-12


def test_float32_residual_floor_covers_sub_ulp_fit_error() -> None:
    """A sub-ULP residual is input precision, not a refit failure."""
    seed = (10_000.0, 0.0, 0.0)
    surfaces = [
        _plane((1.0, 0.0, 0.0), (10_000.0, 0.0, 0.0)),
        _plane((0.0, 1.0, 0.0), (0.0, 0.0, 0.0)),
        _cylinder((10_000.0, -10.0, 0.0), (0.0, 0.0, 1.0), 10.0),
    ]
    limit = _corner_residual_limit(surfaces, seed)
    # One float32 ULP at 1e4 mm is 9.77e-4 mm and dominates the floor.
    assert limit == pytest.approx(2.0**-10)
    solved = _CornerSolve(
        point=(10_000.0, 5e-4, 0.0),
        residual_mm=5e-4,
        seed_residual_mm=5e-4,
        shift_mm=5e-4,
        rank=3,
    )
    point, refusal, action = _accept_corner_refit(
        solved, seed, _corner_shift_limit(), limit
    )
    assert refusal is None
    assert action == "candidate"
    assert point == solved.point

    outside = _CornerSolve(
        point=(10_000.0, 2e-3, 0.0),
        residual_mm=2e-3,
        seed_residual_mm=2e-3,
        shift_mm=2e-3,
        rank=3,
    )
    _point, refusal, action = _accept_corner_refit(
        outside, seed, _corner_shift_limit(), limit
    )
    assert refusal == "corner-refit-residual-exceeded"
    assert action == "refused"


def test_tangent_fit_slide_falls_back_to_the_decoded_seed() -> None:
    """The dominant pilot mechanism: a micro fit error slides a G1 corner.

    The cylinder radius is 1e-5 mm too large, so the exact intersection
    of the three fitted surfaces is ``sqrt(2 R delta) ~ 1e-2 mm`` away
    from the decoded tangent point.  The seed residual (1e-5 mm) is
    inside the declared fit envelope (2e-5 mm), so the seed must win.
    """
    surfaces = [
        _plane((0.0, 1.0, 0.0), (0.0, 0.0, 0.0), max_mm=0.0),
        _plane((0.0, 0.0, 1.0), (0.0, 0.0, 0.0), max_mm=0.0),
        _cylinder(
            (0.0, 5.0, 0.0), (0.0, 0.0, 1.0), 5.0 + 1e-5, max_mm=2e-5
        ),
    ]
    seed = (0.0, 0.0, 0.0)
    solved = _solve_corner(surfaces, seed)
    assert solved.seed_residual_mm == pytest.approx(1e-5, abs=1e-10)
    point, refusal, action = _accept_corner_refit(
        solved,
        seed,
        _corner_shift_limit(),
        2e-5,
    )
    assert refusal is None
    # The truncated solver either keeps the seed outright or corrects a
    # sub-tolerance amount; it must never take the sqrt(2 R delta) slide.
    assert action in {"seed", "candidate"}
    assert _distance(point, seed) <= 2e-3
    assert point == pytest.approx(seed, abs=2e-3)


def test_tangent_slide_is_refused_when_the_seed_is_outside_the_envelope() -> None:
    surfaces = [
        _plane((0.0, 1.0, 0.0), (0.0, 0.0, 0.0)),
        _plane((0.0, 0.0, 1.0), (0.0, 0.0, 0.0)),
        _cylinder((0.0, 5.0, 0.0), (0.0, 0.0, 1.0), 5.0 + 1e-5),
    ]
    seed = (0.0, 0.0, 0.0)
    with pytest.raises(Exception) as raised:
        _refit_corner(surfaces, seed, 0)
    assert raised.value.refusal == "corner-refit-residual-exceeded"  # type: ignore[attr-defined]


def test_full_rank_displaced_corner_still_refuses_the_shift() -> None:
    surfaces = [
        _plane((1.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
        _plane((0.0, 1.0, 0.0), (0.0, 0.0, 0.0)),
        _plane((0.0, 0.0, 1.0), (0.0, 0.0, 0.0)),
    ]
    with pytest.raises(Exception) as raised:
        _refit_corner(surfaces, (0.01, 0.0, 0.0), 0)
    assert raised.value.refusal == "corner-refit-shift-exceeded"  # type: ignore[attr-defined]


def test_seed_fallback_requires_the_fit_envelope() -> None:
    solved = _CornerSolve(
        point=(0.01, 0.0, 0.0),
        residual_mm=0.0,
        seed_residual_mm=1e-5,
        shift_mm=0.01,
        rank=2,
    )
    point, refusal, action = _accept_corner_refit(
        solved, (0.0, 0.0, 0.0), 2e-3, 2e-5
    )
    assert (point, refusal, action) == ((0.0, 0.0, 0.0), None, "seed")

    outside = _CornerSolve(
        point=(0.01, 0.0, 0.0),
        residual_mm=0.0,
        seed_residual_mm=1e-3,
        shift_mm=0.01,
        rank=2,
    )
    point, refusal, action = _accept_corner_refit(
        outside, (0.0, 0.0, 0.0), 2e-3, 2e-5
    )
    assert refusal == "corner-refit-shift-exceeded"
    assert action == "refused"


def test_a_seed_on_its_own_fit_envelope_survives_re_evaluation_rounding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The envelope carries the arithmetic floor too.

    A fitted surface's ``max_mm`` is measured by the fitter; the refit
    re-evaluates the same distance with its own arithmetic and can land a
    few double ulps above it at the very vertex that set the envelope
    (measured on SOIC-8/SOT-23/TSSOP corners: 1.4e-17 mm over).  That
    seed is inside its declared envelope and must be kept.
    """
    from catpart.brep.exact_solid import _signed_distance_gradient

    seed = (-0.20616847276687622, 0.1481713205575943, 0.0485675223171711)
    bare = _cylinder(
        (-0.21963240599472794, 0.0273424345119965, 0.053562319271465944),
        (0.0010826811964501962, 0.001119883653358049, 0.9999987868302792),
        0.12064275896912563,
    )
    distance = abs(_signed_distance_gradient(bare, seed)[0])
    envelope = math.nextafter(math.nextafter(distance, 0.0), 0.0)
    surfaces = [
        _plane((0.0, 1.0, 0.0), (0.0, seed[1], 0.0)),
        _cylinder(
            bare.params["origin"],
            bare.params["axis"],
            bare.params["radius"],
            max_mm=envelope,
        ),
        _plane((0.0, 0.0, -1.0), (0.0, 0.0, seed[2])),
    ]
    limit = _corner_residual_limit(surfaces, seed)
    assert envelope < distance <= limit
    assert limit - envelope <= 1e-14
    solved = _CornerSolve(
        point=(seed[0] + 0.0156, seed[1], seed[2]),
        residual_mm=1e-4,
        seed_residual_mm=distance,
        shift_mm=0.0156,
        rank=2,
    )
    point, refusal, action = _accept_corner_refit(
        solved, seed, _corner_shift_limit(), limit
    )
    assert refusal is None
    assert action == "seed"
    assert point == seed

    # The before arm (bare ``max_mm`` envelope) puts this seed outside.
    from catpart.brep import exact_solid

    monkeypatch.setattr(exact_solid, "CORNER_FIT_ENVELOPE_ROUNDING", False)
    assert _corner_residual_limit(surfaces, seed) == envelope < distance


def test_a_corner_goes_on_the_line_where_a_plane_touches_a_cylinder() -> None:
    # E_MotorE.CATPart: float32 puts the corner 1.4e-5 mm past the line
    # where the side y = 254 touches the cylinder.  The plain solve has
    # nothing to say about that direction and keeps it there.
    center = (1155.7, 0.0, 393.699998565)
    surfaces = [
        _plane((0.0, 1.0, 0.0), (0.0, 254.0, 0.0)),
        _plane((1.0, 0.0, 0.0), (1155.7, 0.0, 0.0)),
        _cylinder(center, (1.0, 0.0, 0.0), 254.0),
    ]
    seed = (1155.7, 254.0, 393.700012207)
    limits = (_corner_shift_limit(), _corner_residual_limit(surfaces, seed))

    usual = _solve_corner(surfaces, seed)
    assert usual.point[2] == pytest.approx(seed[2], abs=1e-9)
    solved = _solve_tangent_corner(usual, surfaces, seed, *limits)
    assert _distance(solved.point, (1155.7, 254.0, center[2])) < 1e-9
    assert _accept_corner_refit(solved, seed, *limits)[2] == "candidate"


@pytest.mark.parametrize(
    ("height", "axis"),
    [
        (253.9, (1.0, 0.0, 0.0)),  # the plane cuts the cylinder
        (254.0, (0.999, 0.0447101778, 0.0)),  # the axis leans over the plane
    ],
)
def test_a_plane_that_does_not_touch_the_cylinder_keeps_the_usual_solve(
    height: float, axis: Point
) -> None:
    surfaces = [
        _plane((0.0, 1.0, 0.0), (0.0, height, 0.0)),
        _plane((1.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
        _cylinder((0.0, 0.0, 0.0), axis, 254.0),
    ]
    seed = (0.0, height, 0.0)
    usual = _solve_corner(surfaces, seed)
    assert _solve_tangent_corner(usual, surfaces, seed, 2e-3, 1e-3) is usual


def test_a_tangent_corner_that_would_move_too_far_keeps_the_usual_solve() -> None:
    surfaces = [
        _plane((0.0, 1.0, 0.0), (0.0, 254.0, 0.0)),
        _plane((1.0, 0.0, 0.0), (0.0, 0.0, 0.0)),
        _cylinder((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), 254.0),
    ]
    seed = (0.0, 254.0, 2.0 * CORNER_REFIT_TOLERANCE_MM)
    usual = _solve_corner(surfaces, seed)
    limit = _corner_shift_limit()
    assert _solve_tangent_corner(usual, surfaces, seed, limit, 1e-3) is usual


def test_the_shell_puts_its_tangent_corners_on_the_line_of_contact() -> None:
    # A bar with one round side.  The mesh has two corners 1.4e-5 mm past the
    # line where the flat side y = 5 touches the round one.
    past, turns = 1.4e-5, 12
    arc = [
        (5.0 * math.cos(angle), 5.0 * math.sin(angle))
        for angle in (math.pi * (0.5 - k / turns) for k in range(turns + 1))
    ]
    section = [(past, 5.0), *arc[1:-1], (0.0, -5.0), (-8.0, -5.0), (-8.0, 5.0)]
    size = len(section)
    points = [(x, y, z) for z in (0.0, 3.0) for x, y in section]

    def side(k: int) -> list[tuple[int, int, int]]:
        after = (k + 1) % size
        return [(k, k + size, after), (after, k + size, after + size)]

    groups = [
        (0, [triangle for k in range(turns) for triangle in side(k)]),
        *((k - turns + 1, side(k)) for k in range(turns, size)),
        (4, [(0, k, k + 1) for k in range(1, size - 1)]),
        (5, [(size, size + k + 1, size + k) for k in range(1, size - 1)]),
    ]
    surfaces = [
        _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0),
        _plane((0.0, -1.0, 0.0), (0.0, -5.0, 0.0)),
        _plane((-1.0, 0.0, 0.0), (-8.0, 0.0, 0.0)),
        _plane((0.0, 1.0, 0.0), (0.0, 5.0, 0.0)),
        _plane((0.0, 0.0, -1.0), (0.0, 0.0, 0.0)),
        _plane((0.0, 0.0, 1.0), (0.0, 0.0, 3.0)),
    ]
    topology = build_shell_topology(points, groups, surfaces)
    assert len(topology.corners) == 8
    for corner in topology.corners:
        x = topology.positions[corner][0]
        assert min(abs(x), abs(x + 8.0)) < 1e-9


def test_a_corner_that_three_surfaces_fix_keeps_the_usual_solve() -> None:
    # The side plane fixes the corner across the line of contact already, so
    # the plane through the axis must not pull it away.
    lean = 1e-2
    surfaces = [
        _plane((0.0, 1.0, 0.0), (0.0, 5.0, 0.0), max_mm=8.9e-4),
        _cylinder((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), 5.0, max_mm=8.9e-4),
        _plane((1.0, 0.0, 0.0), (0.0, 0.0, 0.0), max_mm=8.9e-4),
        _plane(
            (0.0, math.sin(lean), math.cos(lean)),
            (0.0, 5.0, 1.5e-3),
            max_mm=8.9e-4,
        ),
    ]
    seed = (0.0, 5.0, 1.5e-3)
    usual = _solve_corner(surfaces, seed)
    limits = (_corner_shift_limit(), _corner_residual_limit(surfaces, seed))
    assert _solve_tangent_corner(usual, surfaces, seed, *limits) is usual


def _bar_with_a_round_side_past_the_flat_one(
    gap: float, envelope: float
) -> tuple[list[Point], list[tuple[int, list[tuple[int, int, int]]]], list[FaceSurface]]:
    """A bar whose flat side y = 5 - ``gap`` touches its round side of radius 5."""
    turns = 12
    arc = [
        (5.0 * math.cos(angle), 5.0 * math.sin(angle))
        for angle in (math.pi * (0.5 - k / turns) for k in range(turns + 1))
    ]
    section = [*arc, (-8.0, -5.0), (-8.0, 5.0)]
    section.pop(turns)
    section.insert(turns, (0.0, -5.0))
    size = len(section)
    points = [(x, y, z) for z in (0.0, 3.0) for x, y in section]

    def side(k: int) -> list[tuple[int, int, int]]:
        after = (k + 1) % size
        return [(k, k + size, after), (after, k + size, after + size)]

    groups = [
        (0, [triangle for k in range(turns) for triangle in side(k)]),
        *((k - turns + 1, side(k)) for k in range(turns, size)),
        (4, [(0, k, k + 1) for k in range(1, size - 1)]),
        (5, [(size, size + k + 1, size + k) for k in range(1, size - 1)]),
    ]
    surfaces = [
        _cylinder((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 5.0),
        _plane((0.0, -1.0, 0.0), (0.0, -5.0, 0.0)),
        _plane((-1.0, 0.0, 0.0), (-8.0, 0.0, 0.0)),
        _plane((0.0, 1.0, 0.0), (0.0, 5.0 - gap, 0.0), max_mm=envelope),
        _plane((0.0, 0.0, -1.0), (0.0, 0.0, 0.0)),
        _plane((0.0, 0.0, 1.0), (0.0, 0.0, 3.0)),
    ]
    return points, groups, surfaces


def test_a_tangent_corner_goes_between_two_surfaces_that_are_apart() -> None:
    # 28b45358ed37: a torus and a stored patch touch, 5.9e-6 mm apart, under a
    # limit of 4.6e-6 mm.  The corner is on one of them and 2.9e-6 mm from both
    # in the middle.
    gap, envelope = 5.9e-6, 4.6e-6
    points, groups, surfaces = _bar_with_a_round_side_past_the_flat_one(gap, envelope)
    with record_balanced_corners() as balanced:
        topology = build_shell_topology(points, groups, surfaces)
    assert balanced
    on_the_line = [
        position
        for corner in topology.corners
        for position in [topology.positions[corner]]
        if abs(position[0]) < 1e-3 and position[1] > 0.0
    ]
    assert len(on_the_line) == 2
    for _x, y, _z in on_the_line:
        assert abs(y - (5.0 - gap)) <= envelope
        assert abs(y - 5.0) <= envelope


def test_a_tangent_pair_too_far_apart_is_still_refused() -> None:
    points, groups, surfaces = _bar_with_a_round_side_past_the_flat_one(2e-5, 4.6e-6)
    with pytest.raises(ExactSolidError, match="corner-refit-residual-exceeded"):
        build_shell_topology(points, groups, surfaces)
