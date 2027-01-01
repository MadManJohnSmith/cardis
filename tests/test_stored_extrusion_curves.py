"""The stored profile curves of extrusions, from records built by hand."""

from __future__ import annotations

import struct

import pytest

from catpart.brep import stored_extrusions as se


def _parabola_record(knots=(0.0, 1.0, 3.0)) -> bytes:
    """A class-0xa0 curve that holds ``(t, t**2)``: values and two derivatives."""
    n = len(knots)
    return b"".join(
        (
            struct.pack("<7I", 5, 0, 0, n, 0, 0, 0),
            struct.pack(f"<{n - 1}d", *knots[1:]),
            struct.pack(f"<{n + 1}I", 6, *([3] * (n - 2)), 6, n),
            struct.pack(f"<{2 * n}d", *knots, *(t * t for t in knots)),
            struct.pack(f"<{2 * n}d", *([1.0] * n), *(2.0 * t for t in knots)),
            struct.pack("<H", 1),
            struct.pack(f"<{2 * n}d", *([0.0] * n), *([2.0] * n)),
            bytes(16),
        )
    )


def _profile(found) -> se.Profile:
    degree, knots, counts, poles, weights = found
    return se.Profile(degree, knots, counts, tuple((x, y, 0.0) for x, y in poles), weights)


def test_a_hermite_curve_on_a_plane_has_its_values_and_slopes():
    profile = _profile(se._hermite_2d(_parabola_record()))
    for t in (0.0, 0.25, 1.0, 1.7, 2.5, 3.0):
        point, slope = profile.at(t)
        assert point == pytest.approx((t, t * t, 0.0))
        assert slope == pytest.approx((1.0, 2.0 * t, 0.0))


@pytest.mark.parametrize(
    "body",
    [
        bytes(10),
        _parabola_record()[:-1],
        _parabola_record(knots=(0.0, 2.0, 1.0)),
        struct.pack("<I", 4) + _parabola_record()[4:],
    ],
    ids=["short", "cut", "knots-go-back", "degree"],
)
def test_a_damaged_hermite_curve_is_refused(body):
    assert se._hermite_2d(body) is None


def _poles_record(knots, points, counts=None, degree=3, tail=39) -> bytes:
    """The poles form: two zeros, the lane, the poles and a tail."""
    lane = struct.pack("<2IB", degree, len(knots), 4) + struct.pack(f"<{len(knots)}d", *knots)
    lane += b"\1" if counts is None else b"\0" + struct.pack(f"<{len(counts)}I", *counts)
    values = [v for point in points for v in point]
    return b"\0\0" + lane + struct.pack(f"<{len(values)}d", *values) + bytes(tail)


#: The Bezier cubic of the line ``(3t, 6t)``.
LINE = [(0.0, 0.0), (1.0, 2.0), (2.0, 4.0), (3.0, 6.0)]


@pytest.mark.parametrize("tail", [39, 42, 44])
def test_poles_without_multiplicities_are_a_clamped_spline(tail):
    found = se._framed_poles(_poles_record((0.0, 1.0), LINE, tail=tail), 0)
    assert found[2] == (4, 4)
    point, slope = _profile(found).at(0.5)
    assert point == pytest.approx((1.5, 3.0, 0.0))
    assert slope == pytest.approx((3.0, 6.0, 0.0))


def test_an_inner_knot_with_no_multiplicity_is_single_for_a_cubic():
    found = se._framed_poles(_poles_record((0.0, 1.0, 2.0), [*LINE, (4.0, 8.0)]), 0)
    assert found[2] == (4, 1, 4)
    assert len(found[3]) == 5


def test_stored_multiplicities_are_used():
    record = _poles_record((0.0, 1.0, 2.0), [*LINE, (4.0, 8.0), (5.0, 10.0)], (4, 2, 4))
    assert se._framed_poles(record, 0)[2] == (4, 2, 4)


@pytest.mark.parametrize(
    "body",
    [
        b"\1\0" + _poles_record((0.0, 1.0), LINE)[2:],
        _poles_record((1.0, 0.0), LINE),
        _poles_record((0.0, 1.0), LINE, (3, 4)),
        _poles_record((0.0, 1.0), LINE, tail=40),
        _poles_record((0.0, 1.0), [*LINE[:3], (float("nan"), 0.0)]),
    ],
    ids=["mark", "knots-go-back", "ends-not-clamped", "tail", "not-finite"],
)
def test_damaged_poles_are_refused(body):
    assert se._framed_poles(body, 0) is None


def _compact_plane(absent: int, axes, limits=()) -> bytes:
    head = struct.pack("<3dB", 1.0, 2.0, 3.0, absent)
    return head + struct.pack(f"<{len(axes) + len(limits)}d", *axes, *limits)


def test_a_compact_plane_leaves_out_the_zeros_of_its_axes():
    # u = (1, 0, 0) and v = (0, 1, 0): only bits 0 and 4 are present.
    body = _compact_plane(0x40 | 0x80 | 0b101110, (1.0, 1.0))
    assert se._framed_plane(body) == ((1.0, 2.0, 3.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    with_limits = _compact_plane(0x40 | 0b101110, (1.0, 1.0), (0.0, 1.0, 0.0, 1.0))
    assert se._framed_plane(with_limits) == se._framed_plane(body)


@pytest.mark.parametrize(
    "axes",
    [(2.0, 1.0), (1.0, 2.0)],
    ids=["u-not-unit", "v-not-unit"],
)
def test_a_plane_with_wrong_axes_is_refused(axes):
    assert se._framed_plane(_compact_plane(0x40 | 0x80 | 0b101110, axes)) is None
