"""The unrolled B-spline kernels give the bits of the loops they replace."""

from __future__ import annotations

import random

import pytest

from catpart.brep import spline_geometry as sg
from catpart.brep.spline_kernels import basis_derivatives_kernel


def _bits(value):
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value.hex()
    return tuple(_bits(item) for item in value)


def _loop_basis(span, t, p, knots, order):
    """Piegl & Tiller A2.3 as loops."""
    ndu = [[0.0] * (p + 1) for _ in range(p + 1)]
    ndu[0][0] = 1.0
    left, right = [0.0] * (p + 1), [0.0] * (p + 1)
    for j in range(1, p + 1):
        left[j] = t - knots[span + 1 - j]
        right[j] = knots[span + j] - t
        saved = 0.0
        for r in range(j):
            denom = ndu[j][r] = right[r + 1] + left[j - r]
            temp = ndu[r][j - 1] / denom if denom else 0.0
            ndu[r][j] = saved + right[r + 1] * temp
            saved = left[j - r] * temp
        ndu[j][j] = saved
    ders = [[0.0] * (p + 1) for _ in range(order + 1)]
    for j in range(p + 1):
        ders[0][j] = ndu[j][p]
    limit = min(order, p)
    if limit > 0:
        a = [[0.0] * (p + 1), [0.0] * (p + 1)]
        for r in range(p + 1):
            s1, s2 = 0, 1
            a[0][0] = 1.0
            for k in range(1, limit + 1):
                d, rk, pk = 0.0, r - k, p - k
                if r >= k:
                    denom = ndu[pk + 1][rk]
                    a[s2][0] = a[s1][0] / denom if denom else 0.0
                    d = a[s2][0] * ndu[rk][pk]
                j1 = 1 if rk >= -1 else -rk
                j2 = k - 1 if (r - 1) <= pk else p - r
                for j in range(j1, j2 + 1):
                    denom = ndu[pk + 1][rk + j]
                    a[s2][j] = (a[s1][j] - a[s1][j - 1]) / denom if denom else 0.0
                    d += a[s2][j] * ndu[rk + j][pk]
                if r <= pk:
                    denom = ndu[pk + 1][r]
                    a[s2][k] = -a[s1][k - 1] / denom if denom else 0.0
                    d += a[s2][k] * ndu[r][pk]
                ders[k][r] = d
                s1, s2 = s2, s1
        factor = float(p)
        for k in range(1, limit + 1):
            ders[k] = [value * factor for value in ders[k]]
            factor *= float(p - k)
    return span - p, ders


@pytest.mark.parametrize("degree", [1, 2, 3, 4, 5, 7])
@pytest.mark.parametrize("order", [0, 1, 2])
def test_basis_kernel_matches_the_loops(degree, order):
    rng = random.Random(degree * 10 + order)
    # A repeated knot and both domain ends, where denominators vanish.
    knots = [0.0] * (degree + 1) + [0.3, 0.3, 0.7] + [1.0] * (degree + 1)
    count = len(knots) - degree - 1
    kernel = basis_derivatives_kernel(degree, order)
    for t in [0.0, 0.3, 0.7, 1.0] + [rng.random() for _ in range(20)]:
        span = sg.find_span(count, degree, t, knots)
        assert _bits(kernel(span, t, knots)) == _bits(
            _loop_basis(span, t, degree, knots, order)
        )


def _loop_jet(patch, u, v, second):
    """The sums of ``_Patch.jet`` as loops."""
    order = 2 if second else 1
    u_start, u_d = patch.u_ders(u, order)
    v_start, v_d = patch.v_ders(v, order)
    pairs = [(0, 0), (1, 0), (0, 1)] + ([(2, 0), (1, 1), (0, 2)] if second else [])
    weights = patch.weights
    axes = 3 if weights is None else 4
    sums = [[0.0] * axes for _ in pairs]
    for i in range(len(u_d[0])):
        inner = [[0.0] * axes for _ in range(order + 1)]
        for j in range(len(v_d[0])):
            pole = patch.control[u_start + i][v_start + j]
            for k in range(order + 1):
                if weights is None:
                    for axis in range(3):
                        inner[k][axis] += v_d[k][j] * pole[axis]
                else:
                    mw = v_d[k][j] * weights[u_start + i][v_start + j]
                    for axis in range(3):
                        inner[k][axis] += mw * pole[axis]
                    inner[k][3] += mw
        for total, (du, dv) in zip(sums, pairs):
            for axis in range(axes):
                total[axis] += u_d[du][i] * inner[dv][axis]
    if weights is None:
        return sums
    inv = 1.0 / sums[0][3]
    s = [sums[0][a] * inv for a in range(3)]
    su = [(sums[1][a] - sums[1][3] * s[a]) * inv for a in range(3)]
    sv = [(sums[2][a] - sums[2][3] * s[a]) * inv for a in range(3)]
    result = [s, su, sv]
    if second:
        wu, wv = sums[1][3], sums[2][3]
        wuu, wuv, wvv = sums[3][3], sums[4][3], sums[5][3]
        result.append(
            [(sums[3][a] - 2.0 * wu * su[a] - wuu * s[a]) * inv for a in range(3)]
        )
        result.append(
            [(sums[4][a] - wu * sv[a] - wv * su[a] - wuv * s[a]) * inv for a in range(3)]
        )
        result.append(
            [(sums[5][a] - 2.0 * wv * sv[a] - wvv * s[a]) * inv for a in range(3)]
        )
    return result


@pytest.mark.parametrize("rational", [False, True])
@pytest.mark.parametrize("degrees", [(1, 1), (2, 3), (3, 3), (5, 4), (2, 6)])
def test_jet_kernel_matches_the_loops(degrees, rational):
    rng = random.Random(str((degrees, rational)))
    p, q = degrees
    u_knots, u_mult = sg.open_uniform_knots(p + 4, p)
    v_knots, v_mult = sg.open_uniform_knots(q + 3, q)

    def grid(value):
        return tuple(tuple(value() for _ in range(q + 3)) for _ in range(p + 4))

    patch = sg._Patch(
        {
            "u_degree": p,
            "v_degree": q,
            "u_knots": u_knots,
            "v_knots": v_knots,
            "u_multiplicities": u_mult,
            "v_multiplicities": v_mult,
            "control_points": grid(
                lambda: tuple(rng.uniform(-9.0, 9.0) for _ in range(3))
            ),
            "weights": grid(lambda: rng.uniform(0.3, 3.0)) if rational else None,
        }
    )
    for _ in range(20):
        u, v = rng.choice([0.0, 1.0, rng.random()]), rng.random()
        for second in (False, True):
            expected = _bits(_loop_jet(patch, u, v, second))
            assert _bits(patch.jet(u, v, second=second)) == expected
            # The remembered answer is the same one.
            assert _bits(patch.jet(u, v, second=second)) == expected


def test_jet_cache_stays_bounded(monkeypatch):
    monkeypatch.setattr(sg, "_JET_CACHE_SIZE", 4)
    knots, mult = sg.open_uniform_knots(3, 2)
    control = tuple(
        tuple((float(i), float(j), float(i * j)) for j in range(3)) for i in range(3)
    )
    patch = sg._Patch(
        {
            "u_degree": 2,
            "v_degree": 2,
            "u_knots": knots,
            "v_knots": knots,
            "u_multiplicities": mult,
            "v_multiplicities": mult,
            "control_points": control,
        }
    )
    first = patch.jet(0.1, 0.2, second=True)
    for index in range(20):
        patch.jet(index / 20.0, index / 30.0, second=True)
        assert len(patch._jets[True]) <= 4
        assert len(patch._u_ders[True]) <= 4 and len(patch._v_ders[True]) <= 4
    assert patch.jet(0.1, 0.2, second=True) == first
