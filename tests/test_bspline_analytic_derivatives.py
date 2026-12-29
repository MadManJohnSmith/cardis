"""Tests for analytic B-spline 1st/2nd derivatives, evaluation counts, and patch cache."""

from __future__ import annotations

import math
import random

import pytest

from catpart.brep import spline_geometry as sg


def _make_patch_params(
    u_degree: int,
    v_degree: int,
    *,
    rational: bool,
    seed: int = 42,
    u_extra_spans: int = 2,
    v_extra_spans: int = 2,
) -> dict:
    rng = random.Random(seed)
    u_count = u_degree + 1 + u_extra_spans
    v_count = v_degree + 1 + v_extra_spans
    u_knots, u_mults = sg.open_uniform_knots(u_count, u_degree)
    v_knots, v_mults = sg.open_uniform_knots(v_count, v_degree)
    # Non-unit domain scale to exercise chain-rule scaling too.
    u_scale = 3.5
    v_scale = 7.0
    u_knots = tuple(k * u_scale for k in u_knots)
    v_knots = tuple(k * v_scale for k in v_knots)
    control = tuple(
        tuple(
            (
                10.0 * i + rng.uniform(-1.5, 1.5),
                10.0 * j + rng.uniform(-1.5, 1.5),
                4.0 * math.sin(0.7 * i + 0.5 * j) + rng.uniform(-0.8, 0.8),
            )
            for j in range(v_count)
        )
        for i in range(u_count)
    )
    weights = (
        tuple(
            tuple(rng.uniform(0.6, 2.4) for _ in range(v_count))
            for _ in range(u_count)
        )
        if rational
        else None
    )
    return {
        "control_points": control,
        "weights": weights,
        "u_degree": u_degree,
        "v_degree": v_degree,
        "u_knots": u_knots,
        "u_multiplicities": u_mults,
        "v_knots": v_knots,
        "v_multiplicities": v_mults,
    }


def _rel_err(analytic: sg.Point3, reference: sg.Point3) -> float:
    num = math.sqrt(sum((a - b) ** 2 for a, b in zip(analytic, reference)))
    den = max(1.0, math.sqrt(sum(b * b for b in reference)))
    return num / den


def _fd_first_u(
    params: dict, u: float, v: float, patch: sg._Patch
) -> sg.Point3:
    h = 1e-6 * (patch.u_high - patch.u_low)
    if u == patch.u_high:
        f0 = sg.surface_evaluate(params, u, v)
        f1 = sg.surface_evaluate(params, u - h, v)
        f2 = sg.surface_evaluate(params, u - 2.0 * h, v)
        return tuple((3.0 * f0[k] - 4.0 * f1[k] + f2[k]) / (2.0 * h) for k in range(3))
    if u == patch.u_low or u in patch.u_knots:
        f0 = sg.surface_evaluate(params, u, v)
        f1 = sg.surface_evaluate(params, u + h, v)
        f2 = sg.surface_evaluate(params, u + 2.0 * h, v)
        return tuple((-3.0 * f0[k] + 4.0 * f1[k] - f2[k]) / (2.0 * h) for k in range(3))
    hi = sg.surface_evaluate(params, u + h, v)
    lo = sg.surface_evaluate(params, u - h, v)
    return tuple((hi[k] - lo[k]) / (2.0 * h) for k in range(3))


def _fd_first_v(
    params: dict, u: float, v: float, patch: sg._Patch
) -> sg.Point3:
    h = 1e-6 * (patch.v_high - patch.v_low)
    if v == patch.v_high:
        f0 = sg.surface_evaluate(params, u, v)
        f1 = sg.surface_evaluate(params, u, v - h)
        f2 = sg.surface_evaluate(params, u, v - 2.0 * h)
        return tuple((3.0 * f0[k] - 4.0 * f1[k] + f2[k]) / (2.0 * h) for k in range(3))
    if v == patch.v_low or v in patch.v_knots:
        f0 = sg.surface_evaluate(params, u, v)
        f1 = sg.surface_evaluate(params, u, v + h)
        f2 = sg.surface_evaluate(params, u, v + 2.0 * h)
        return tuple((-3.0 * f0[k] + 4.0 * f1[k] - f2[k]) / (2.0 * h) for k in range(3))
    hi = sg.surface_evaluate(params, u, v + h)
    lo = sg.surface_evaluate(params, u, v - h)
    return tuple((hi[k] - lo[k]) / (2.0 * h) for k in range(3))


def _fd_second_from_first(
    patch: sg._Patch, u: float, v: float
) -> tuple[sg.Point3, sg.Point3, sg.Point3]:
    """Second partials by differentiating analytic first partials (central / one-sided)."""
    hu = 1e-6 * (patch.u_high - patch.u_low)
    hv = 1e-6 * (patch.v_high - patch.v_low)

    def _d1_u(uu: float, vv: float) -> sg.Point3:
        return patch.jet(uu, vv)[1]

    def _d1_v(uu: float, vv: float) -> sg.Point3:
        return patch.jet(uu, vv)[2]

    # S_uu: at interior knots of degree 1/2, use right-hand difference matching A2.3
    if u == patch.u_high:
        f0, f1, f2 = _d1_u(u, v), _d1_u(u - hu, v), _d1_u(u - 2.0 * hu, v)
        suu = tuple((3.0 * f0[k] - 4.0 * f1[k] + f2[k]) / (2.0 * hu) for k in range(3))
    elif u == patch.u_low or u in patch.u_knots:
        f0, f1, f2 = _d1_u(u, v), _d1_u(u + hu, v), _d1_u(u + 2.0 * hu, v)
        suu = tuple((-3.0 * f0[k] + 4.0 * f1[k] - f2[k]) / (2.0 * hu) for k in range(3))
    else:
        hi, lo = _d1_u(u + hu, v), _d1_u(u - hu, v)
        suu = tuple((hi[k] - lo[k]) / (2.0 * hu) for k in range(3))

    # S_vv
    if v == patch.v_high:
        f0, f1, f2 = _d1_v(u, v), _d1_v(u, v - hv), _d1_v(u, v - 2.0 * hv)
        svv = tuple((3.0 * f0[k] - 4.0 * f1[k] + f2[k]) / (2.0 * hv) for k in range(3))
    elif v == patch.v_low or v in patch.v_knots:
        f0, f1, f2 = _d1_v(u, v), _d1_v(u, v + hv), _d1_v(u, v + 2.0 * hv)
        svv = tuple((-3.0 * f0[k] + 4.0 * f1[k] - f2[k]) / (2.0 * hv) for k in range(3))
    else:
        hi, lo = _d1_v(u, v + hv), _d1_v(u, v - hv)
        svv = tuple((hi[k] - lo[k]) / (2.0 * hv) for k in range(3))

    # S_uv = d(S_u)/dv
    if v == patch.v_high:
        f0, f1, f2 = _d1_u(u, v), _d1_u(u, v - hv), _d1_u(u, v - 2.0 * hv)
        suv = tuple((3.0 * f0[k] - 4.0 * f1[k] + f2[k]) / (2.0 * hv) for k in range(3))
    elif v == patch.v_low or v in patch.v_knots:
        f0, f1, f2 = _d1_u(u, v), _d1_u(u, v + hv), _d1_u(u, v + 2.0 * hv)
        suv = tuple((-3.0 * f0[k] + 4.0 * f1[k] - f2[k]) / (2.0 * hv) for k in range(3))
    else:
        hi, lo = _d1_u(u, v + hv), _d1_u(u, v - hv)
        suv = tuple((hi[k] - lo[k]) / (2.0 * hv) for k in range(3))

    return suu, suv, svv


@pytest.mark.parametrize("rational", [False, True])
@pytest.mark.parametrize(
    "degrees",
    [(1, 1), (2, 2), (3, 3), (4, 3), (3, 5), (5, 5)],
)
def test_analytic_first_and_second_partials_match_finite_differences(
    degrees: tuple[int, int], rational: bool
) -> None:
    u_deg, v_deg = degrees
    params = _make_patch_params(u_deg, v_deg, rational=rational, seed=100 + u_deg * 10 + v_deg)
    patch = sg._Patch(params)

    u_interior_knot = params["u_knots"][1]
    v_interior_knot = params["v_knots"][1]
    u_samples = [
        patch.u_low,
        patch.u_low + 0.17 * (patch.u_high - patch.u_low),
        u_interior_knot,
        patch.u_low + 0.63 * (patch.u_high - patch.u_low),
        patch.u_high,
    ]
    v_samples = [
        patch.v_low,
        patch.v_low + 0.21 * (patch.v_high - patch.v_low),
        v_interior_knot,
        patch.v_low + 0.74 * (patch.v_high - patch.v_low),
        patch.v_high,
    ]

    for u in u_samples:
        for v in v_samples:
            s, su, sv, suu, suv, svv = patch.jet(u, v, second=True)
            s1, su1, sv1 = patch.jet(u, v, second=False)
            assert s == s1 and su == su1 and sv == sv1
            assert sg.surface_derivatives(params, u, v) == (su, sv)
            assert _rel_err(s, sg.surface_evaluate(params, u, v)) < 1e-12

            su_ref = _fd_first_u(params, u, v, patch)
            sv_ref = _fd_first_v(params, u, v, patch)

            assert _rel_err(su, su_ref) < 1e-6
            assert _rel_err(sv, sv_ref) < 1e-6

            suu_ref, suv_ref, svv_ref = _fd_second_from_first(patch, u, v)
            assert _rel_err(suu, suu_ref) < 1e-6
            assert _rel_err(suv, suv_ref) < 1e-6
            assert _rel_err(svv, svv_ref) < 1e-6


def test_surface_nearest_once_uses_one_jet_per_newton_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    params = _make_patch_params(3, 3, rational=True, seed=7)
    patch = sg._Patch(params)
    target = sg.surface_evaluate(params, 1.4, 3.2)
    off = (target[0] + 0.5, target[1] - 0.3, target[2] + 0.4)

    jet_calls = 0
    combine_calls = 0
    orig_jet = sg._Patch.jet
    orig_combine = sg._Patch.combine

    def counting_jet(self, *args, **kwargs):
        nonlocal jet_calls
        jet_calls += 1
        return orig_jet(self, *args, **kwargs)

    def counting_combine(self, *args, **kwargs):
        nonlocal combine_calls
        combine_calls += 1
        return orig_combine(self, *args, **kwargs)

    monkeypatch.setattr(sg._Patch, "jet", counting_jet)
    monkeypatch.setattr(sg._Patch, "combine", counting_combine)

    u, v, dist = sg._surface_nearest_once(patch, off, 0.8, 2.0)
    assert dist < math.dist(orig_combine(patch, patch.u_row(0.8), patch.v_row(2.0)), off)
    # At most 8 Newton iterations + 1 optional local-basin polish step (vs 25 evals/step).
    assert 1 <= jet_calls <= 9
    assert combine_calls == 1
    assert patch.u_low <= u <= patch.u_high
    assert patch.v_low <= v <= patch.v_high


def test_descend_uses_one_analytic_jet_per_accepted_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    params = _make_patch_params(3, 3, rational=False, seed=11)
    patch = sg._Patch(params)
    target = sg.surface_evaluate(params, 2.1, 4.9)
    start_u, start_v = 0.5, 1.0
    start_dist = math.dist(sg.surface_evaluate(params, start_u, start_v), target)

    jet_calls = 0
    combine_calls = 0
    orig_jet = sg._Patch.jet
    orig_combine = sg._Patch.combine

    def counting_jet(self, *args, **kwargs):
        nonlocal jet_calls
        jet_calls += 1
        return orig_jet(self, *args, **kwargs)

    def counting_combine(self, *args, **kwargs):
        nonlocal combine_calls
        combine_calls += 1
        return orig_combine(self, *args, **kwargs)

    monkeypatch.setattr(sg._Patch, "jet", counting_jet)
    monkeypatch.setattr(sg._Patch, "combine", counting_combine)

    dist, u, v = sg._descend(patch, target, (start_dist, start_u, start_v))
    assert dist < 1e-6
    assert 1 <= jet_calls <= 60
    assert 1 <= combine_calls <= 60
    assert patch.u_low <= u <= patch.u_high
    assert patch.v_low <= v <= patch.v_high


def test_patch_cache_retains_64_faces_without_eviction_and_stays_bounded() -> None:
    sg._patches.clear()
    try:
        assert sg._PATCH_CACHE_SIZE >= 64
        faces = [
            _make_patch_params(3, 3, rational=(idx % 2 == 1), seed=200 + idx)
            for idx in range(64)
        ]
        first_patches = []
        queries = []
        for idx, params in enumerate(faces):
            pt = sg.surface_evaluate(params, 1.0, 2.0)
            queries.append(pt)
            sg.surface_nearest(params, pt)
            first_patches.append(sg._patch(params))

        # Revisit all 64 faces: every _Patch, its scan grid, and nearest cache stay resident.
        for idx, params in enumerate(faces):
            cached = sg._patch(params)
            assert cached is first_patches[idx]
            assert (6, 6) in cached._scans
            assert (queries[idx], 6, False, False) in cached.nearest

        # Cache stays bounded at _PATCH_CACHE_SIZE when more faces are added.
        extra = sg._PATCH_CACHE_SIZE + 12
        for idx in range(64, extra):
            params = _make_patch_params(3, 3, rational=False, seed=200 + idx)
            sg._patch(params)
        assert len(sg._patches) == sg._PATCH_CACHE_SIZE
    finally:
        sg._patches.clear()
