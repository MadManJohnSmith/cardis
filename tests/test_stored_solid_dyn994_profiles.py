"""Line and offset-curve profiles of a sweep (classes 0x64 and 0x6E)."""

from __future__ import annotations

import math
import struct

import pytest

from catpart.brep import stored_solid as ss


def _line(point, direction, low, high, one=1.0) -> bytes:
    return b"\x80" + struct.pack("<9d", *point, *direction, one, low, high)


def test_a_line_profile_runs_from_its_point_along_its_direction() -> None:
    point, knots, curve = ss._line_profile(_line((1.0, 2.0, 3.0), (0.0, 1.0, 0.0), -0.5, 2.0))
    assert point(0.25) == pytest.approx((1.0, 2.25, 3.0))
    assert knots == (-0.5, 2.0)
    assert curve["control_points"] == (point(-0.5), point(2.0))


@pytest.mark.parametrize(
    "payload",
    [
        _line((0.0, 0.0, 0.0), (2.0, 0.0, 0.0), 0.0, 1.0),
        _line((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), 1.0, 0.0),
        _line((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), 0.0, 1.0, one=2.0),
        _line((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), 0.0, 1.0)[:-8],
    ],
)
def test_a_line_record_of_another_shape_is_refused(payload) -> None:
    with pytest.raises(ss.Unread):
        ss._line_profile(payload)


@pytest.mark.parametrize("distance", [0.0, -0.5, 2.0])
def test_the_offset_of_a_parabola_stays_at_its_distance(distance) -> None:
    base = {
        "degree": 2,
        "control_points": ((0.0, 0.0, 0.0), (5.0, 10.0, 0.0), (10.0, 0.0, 0.0)),
        "weights": (1.0, 1.0, 1.0),
        "knots": (0.0, 1.0),
        "multiplicities": (3, 3),
    }
    point, knots, curve = ss._offset_curve(base, distance, (0.0, 0.0, 1.0), 0.0, 1.0)
    assert (knots[0], knots[-1]) == (0.0, 1.0)
    assert len(curve["control_points"]) == 3 * (len(knots) - 1) + 1
    for t in (0.0, 0.13, 0.5, 0.87, 1.0):
        on_base = (10.0 * t, 20.0 * t * (1.0 - t), 0.0)
        tangent = (10.0, 20.0 - 40.0 * t)
        length = math.hypot(*tangent)
        across = (tangent[1] / length, -tangent[0] / length, 0.0)
        there = tuple(p + distance * a for p, a in zip(on_base, across))
        assert math.dist(point(t), there) <= 1e-6
        written = ss._rational_point(
            curve, curve["control_points"], curve["weights"], t
        )
        assert math.dist(written, there) <= 1e-6


def _offset_record(base: int, distance: float, low: float, high: float) -> bytes:
    rest = bytes(16) + b"\x01\0\0\0" + struct.pack("<6d", distance, 0.0, 0.0, 1.0, low, high)
    return bytes([base]) + rest


def _reader(monkeypatch, records: dict) -> ss.Store:
    reader = object.__new__(ss.Store)
    monkeypatch.setattr(reader, "_record", records.__getitem__, raising=False)
    monkeypatch.setattr(ss, "references", lambda payload: ([payload[0]], 1))
    return reader


@pytest.mark.parametrize("names", [{1: 1}, {1: 2, 2: 1}])
def test_an_offset_profile_that_names_itself_is_refused(monkeypatch, names) -> None:
    records = {i: (ss.OFFSET_CURVE, _offset_record(j, 1.0, 0.0, 1.0)) for i, j in names.items()}
    with pytest.raises(ss.Unread):
        _reader(monkeypatch, records)._profile(1)


def test_an_offset_profile_over_a_vanishing_range_is_refused(monkeypatch) -> None:
    with pytest.raises(ss.Unread):
        _reader(monkeypatch, {})._offset_profile(_offset_record(1, 1.0, 0.0, 5e-324))


def test_an_offset_that_overflows_is_refused() -> None:
    base = {
        "degree": 2,
        "control_points": ((0.0, 0.0, 0.0), (5.0, 10.0, 0.0), (10.0, 0.0, 0.0)),
        "weights": (1.0, 1.0, 1.0),
        "knots": (0.0, 1.0),
        "multiplicities": (3, 3),
    }
    with pytest.raises(ss.Unread):
        ss._offset_curve(base, 1e308, (0.0, 0.0, 1.0), 0.0, 1.0)
