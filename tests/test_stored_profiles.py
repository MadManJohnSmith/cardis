"""The stored curves, revolutions and extrusions, on bytes built from their laws (#1232)."""

from __future__ import annotations

import math
import struct
import sys
from pathlib import Path

import fixtures_gen as gen
import pytest

from catpart.brep import stored_profiles as sp
from catpart.geometry import grid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "triage"))

import build_dyn912_stored_profiles as census  # noqa: E402

E5, IDS, STEPS = "E5", "framed, ids", "framed, no ids"
FORMS = (E5, IDS, STEPS)
FRAMED = {twin: kind for kind, twin in sp.FRAMED_CLASSES.items()}
NOISE = b"\x00" * 64

KNOTS = (0.0, 2.0, 5.0)
POLES = ((0.0, 0.0, 0.0), (1.0, 2.0, 0.0), (3.0, 2.0, 1.0), (4.0, 0.0, 1.0))
ORIGIN, U, V, W = (5.0, 6.0, 7.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)


def _floats(*values) -> bytes:
    return struct.pack(f"<{len(values)}d", *values)


def _flat(points) -> bytes:
    return _floats(*(value for point in points for value in point))


def _step(value: int) -> bytes:
    """A signed number of the framed records."""
    odd = value < 0
    size = -value - 1 if odd else value
    if size < 64:
        return bytes((size << 2 | (3 if odd else 1),))
    count = (size.bit_length() + 7) // 8
    return bytes((count << 2 | (2 if odd else 0),)) + size.to_bytes(count, "little")


def _numbers(form: str, *values: int, wide: str = "I") -> bytes:
    if form == E5:
        return struct.pack(f"<{len(values)}{wide}", *values)
    return b"".join(map(_step, values))


def _bspline(form: str) -> bytes:
    if form == STEPS:
        # Without ids the file leaves the multiplicities out: two knots only.
        head = _numbers(form, 3, 2) + b"\x0c" + _floats(0.0, 5.0) + b"\x01"
        segments, end = (1, 1), 5.0
    else:
        head = _numbers(form, 2, 0, 0, 3, 0) + _floats(*KNOTS) + _numbers(form, 3, 1, 3)
        head += b"\x00\x00" if form == E5 else b"\x01"
        segments, end = (1, 2), 3.0
    tail = _numbers(form, *segments, wide="H") + _floats(0.0, end, 1.0, 0.0)
    return head + _flat(POLES) + tail + (b"\x00" if form == E5 else b"\x00\x07")


def _quintic(t: float, order: int) -> tuple[float, float, float]:
    """A curve of degree 5 and its derivatives."""
    powers = ((1.0, 0.0, 0.5, 0.0, 0.0, 0.01), (0.0, 2.0, 0.0, -0.3), (3.0, 0.0, 0.0, 0.0, 0.02))
    return tuple(
        sum(c * math.perm(i, order) * t ** (i - order) for i, c in enumerate(row) if i >= order)
        for row in powers
    )


def _hermite(form: str) -> bytes:
    if form == STEPS:
        head = _numbers(form, 5, 3) + b"\x0c" + _floats(*KNOTS)
    else:
        head = _numbers(form, 5, 0, 0, 3, 0) + _floats(*KNOTS) + _numbers(form, 6, 3, 6)
    columns = [zip(*(_quintic(t, order) for t in KNOTS)) for order in range(3)]
    point, first, second = (_flat(rows) for rows in columns)
    one = _numbers(form, 1, wide="H")
    body = head + _numbers(form, 3, wide="H") + point + first + one + second + _floats(0.0, 5.0)
    return body if form == E5 else body + b"\x07"


def _extrusion(form: str, **change) -> bytes:
    law = {"direction": (0.0, 0.6, 0.8), "v": (-1.0, 9.0), "one": 1.0} | change
    numbers = _floats(*law["direction"], *law["v"], law["one"], 0.0, 0.0, 3.0)
    return numbers + _numbers(form, 1, 2)


def _revolution(form: str, **change) -> bytes:
    law = {"axes": (*U, *V, *W), "u": (0.0, 4.0), "scale": 2.0} | change
    numbers = _floats(*ORIGIN, *law["axes"], *law["u"], 0.0, 3.0)
    marks = _floats(law["scale"], 1.0, 1.0, 0.0)
    return numbers + _numbers(form, 1, 2) + marks + _numbers(form, 0) + _floats(2.0)


CURVES = {sp.BSPLINE: _bspline, sp.HERMITE: _hermite}
SURFACES = {sp.EXTRUSION: _extrusion, sp.REVOLUTION: _revolution}
READERS = {
    sp.BSPLINE: sp.read_bspline,
    sp.HERMITE: sp.read_hermite,
    sp.EXTRUSION: sp.read_extrusion,
    sp.REVOLUTION: sp.read_revolution,
}
LAWS = CURVES | SURFACES


def _record(form: str, record_id: int, before: int, kind: int, body: bytes, profile=None) -> bytes:
    """One record with its header.  ``before`` is the id of the last one."""
    if form == STEPS:
        token = _step(record_id - before)
        head = b"" if profile is None else _step(record_id - profile)
    else:
        token = record_id.to_bytes(4, "little")
        # The mask 0x18 of an id: two bytes.
        head = b"\x80" if profile is None else b"\x81\x18" + profile.to_bytes(2, "little")
    payload = head + body
    if form == E5:
        return b"\xe5\x0d\x03" + struct.pack("<HI", kind, len(payload)) + token + payload
    if len(payload) < 256:
        return bytes((0xB1 + len(token), 3, kind, len(payload))) + token + payload
    return bytes((0xA4 + len(token), 3, kind)) + struct.pack("<I", len(payload)) + token + payload


def _stream(form: str, records) -> bytes:
    """(id, class, body, profile id) records in one run."""
    stream, last = b"", 0
    for record_id, kind, body, profile in records:
        stream += _record(form, record_id, last, kind, body, profile)
        last = record_id
    return stream


def _part(form: str, records) -> bytes:
    """A part with these records in ``CATPrtCont``, and zeros on both sides."""
    block = gen.storage_property_block(b"CATPrtCont", b"CATContainer")
    return gen.build_catpart(
        header_dword=0x0000_0100,
        payload=block + NOISE + _stream(form, records) + NOISE,
        pad_before_table=0x600,
    )


def _class(form: str, kind: int) -> int:
    return kind if form == E5 else FRAMED[kind]


@pytest.mark.parametrize("form", FORMS)
def test_a_part_gives_each_record_with_its_profile(form: str) -> None:
    ids = {sp.BSPLINE: 300, sp.HERMITE: 301, sp.EXTRUSION: 400, sp.REVOLUTION: 401}
    records = [(ids[kind], _class(form, kind), law(form), None) for kind, law in CURVES.items()]
    records.append((400, _class(form, sp.EXTRUSION), _extrusion(form), 300))
    records.append((401, _class(form, sp.REVOLUTION), _revolution(form), 301))
    found = {item.record_class: item for item in sp.stored_profiles(_part(form, records))}

    assert {kind: item.record_id for kind, item in found.items()} == ids
    assert [found[kind].profile for kind in ids] == [None, None, 300, 301]
    assert {(item.run == 0, item.has_ids) for item in found.values()} == {
        (form == E5, form != STEPS)
    }

    extrusion = found[sp.EXTRUSION].item
    assert (extrusion.direction, extrusion.v_min, extrusion.v_max) == ((0.0, 0.6, 0.8), -1.0, 9.0)
    assert extrusion.range.on_knots(KNOTS) == (0.0, 5.0)
    assert extrusion.point((1.0, 1.0, 1.0), 10.0) == (1.0, 7.0, 9.0)

    revolution = found[sp.REVOLUTION].item
    assert (revolution.origin, revolution.axis) == (ORIGIN, W)
    assert revolution.angles == (0.0, 2.0)
    quarter = revolution.point((9.0, 8.0, 7.0), math.pi)
    assert quarter == pytest.approx((9.0, 6.0, 9.0))


def test_a_reference_can_name_a_later_record() -> None:
    records = [
        (70, FRAMED[sp.EXTRUSION], _extrusion(STEPS), 200),
        (200, FRAMED[sp.BSPLINE], _bspline(STEPS), None),
        (10, FRAMED[sp.REVOLUTION], _revolution(STEPS), 200),
    ]
    found = list(sp.stored_profiles(_part(STEPS, records)))
    assert [(item.record_id, item.profile) for item in found] == [(70, 200), (200, None), (10, 200)]


@pytest.mark.parametrize("value", [0, 1, 63, 64, 255, 256, 70000, -1, -64, -65, -257, -70000])
def test_a_step_comes_back(value: int) -> None:
    data = _step(value)
    assert sp.read_step(b"\x07" + data, 1) == (value, 1 + len(data))
    if len(data) > 1:
        assert sp.read_step(data[:-1], 0) is None


@pytest.mark.parametrize("form", FORMS)
def test_a_hermite_curve_is_its_quintic(form: str) -> None:
    curve = sp.read_hermite(_hermite(form))
    assert (curve.degree, curve.multiplicities, curve.used) == (5, (6, 3, 6), (0.0, 5.0))
    for t in (0.0, 0.7, 2.0, 3.1, 5.0):
        assert curve.evaluate(t) == pytest.approx(_quintic(t, 0), abs=1e-9)


@pytest.mark.parametrize("base", [0, 1])
def test_a_wide_hermite_curve_can_say_where_segment_one_starts(base: int) -> None:
    columns = [zip(*(_quintic(t, order) for t in KNOTS)) for order in range(3)]
    point, first, second = (_flat(rows) for rows in columns)
    mark = b"\x04" if base == 0 else b"\x00" + struct.pack("<I", base)
    head = struct.pack("<2I", 5, 3) + mark + _floats(*KNOTS) + b"\x01" + struct.pack("<H", 3)
    body = head + point + first + b"\x01\x00" + second + _floats(2.0, 5.0) + b"\xfe\xff"
    curve = sp.read_hermite(body)
    assert (curve.base, curve.used) == (base, (2.0, 5.0))
    assert curve.evaluate(3.1) == pytest.approx(_quintic(3.1, 0), abs=1e-9)


@pytest.mark.parametrize("form", FORMS)
def test_a_bspline_curve_has_its_knots_poles_and_range(form: str) -> None:
    curve = sp.read_bspline(_bspline(form))
    assert curve.poles == POLES
    assert curve.used == (0.0, 5.0)
    assert curve.evaluate(0.0) == POLES[0]
    assert curve.evaluate(5.0) == POLES[-1]
    if form != STEPS:
        assert (curve.degree, curve.knots, curve.multiplicities) == (2, KNOTS, (3, 1, 3))
        # At the simple knot of a quadratic: 3/5 of one pole and 2/5 of the next.
        middle = [0.6 * a + 0.4 * b for a, b in zip(POLES[1], POLES[2])]
        assert curve.evaluate(2.0) == pytest.approx(middle)


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("kind", LAWS)
def test_another_length_or_a_bad_number_is_refused(kind: int, form: str) -> None:
    body, read = LAWS[kind](form), READERS[kind]
    assert read(body) is not None
    assert read(body[:-1]) is None
    assert read(body + b"\x00") is None
    assert read(b"") is None
    # A NaN in place of one number of the law.
    start = body.index(_floats(5.0 if kind in CURVES else 1.0))
    assert read(body[:start] + _floats(math.nan) + body[start + 8 :]) is None


@pytest.mark.parametrize("form", FORMS)
def test_a_broken_law_is_refused(form: str) -> None:
    tilted = (0.0, 1.0, 1e-6)
    assert sp.read_extrusion(_extrusion(form, direction=(0.0, 0.6, 0.81))) is None
    assert sp.read_extrusion(_extrusion(form, v=(9.0, -1.0))) is None
    assert sp.read_extrusion(_extrusion(form, one=2.0)) is None
    assert sp.read_revolution(_revolution(form, axes=(*tilted, *V, *W))) is None
    assert sp.read_revolution(_revolution(form, axes=(*V, *U, *W))) is None
    assert sp.read_revolution(_revolution(form, u=(4.0, 0.0))) is None
    assert sp.read_revolution(_revolution(form, u=(0.0, 13.0))) is None
    assert sp.read_revolution(_revolution(form, scale=0.0)) is None
    for law, read in ((_bspline, sp.read_bspline), (_hermite, sp.read_hermite)):
        # The last knot moves back to the first one.
        body = law(form)
        start = body.index(_floats(5.0))
        assert read(body[:start] + _floats(0.0) + body[start + 8 :]) is None


@pytest.mark.parametrize("form", [IDS, STEPS])
@pytest.mark.parametrize("kind", LAWS)
@pytest.mark.parametrize("place", ["alone", "first", "last"])
def test_the_scan_finds_a_record_at_the_edges(monkeypatch, place, kind, form) -> None:
    """The region starts with the first record and ends with the last one."""
    planted = (40, FRAMED[kind], LAWS[kind](form), 300 if kind in SURFACES else None)
    others = [(number, 0x5D, b"\x03\x00", None) for number in (20, 21, 22)]
    records = {"alone": [planted], "first": [planted, *others], "last": [*others, planted]}
    monkeypatch.setattr(grid, "regions", lambda data, _container="": [(0, len(data))])
    stream = _stream(form, records[place])

    found = [(item.record_id, item.record_class) for item in sp.stored_profiles(stream)]
    assert found == [(40, kind)]
    # One byte less at an end that the record touches, and it is gone.
    if place != "first":
        assert list(sp.stored_profiles(stream[:-1])) == []
    if place != "last":
        assert list(sp.stored_profiles(stream[1:])) == []


def test_the_census_compares_an_edge_with_its_other_surface() -> None:
    """An extrusion of a B-spline curve and a plane share one straight edge."""
    plane = _floats(4.0, 0.0, 1.0) + b"\xc0" + _floats(0.0, 1.0, 0.0, 0.0, 0.0, 1.0)

    def line(surface: int, kind: int, fixed: float, own: int) -> bytes:
        return _step(own - surface) + struct.pack("<H3d", kind, fixed, 0.0, 4.0)

    def tally(direction) -> census.Tally:
        records = [
            (1, FRAMED[sp.BSPLINE], _bspline(STEPS), None),
            (2, FRAMED[sp.EXTRUSION], _extrusion(STEPS, direction=direction, v=(0.0, 4.0)), 1),
            (3, 0x27, plane, None),
            (4, 0x18, line(2, 1, 5.0, 4), None),
            (5, 0x18, line(3, 1, 0.0, 5), None),
            (6, 0x24, b"\x82" + _step(2) + _step(1) + b"\x0b", None),
        ]
        (store,) = census.stores(_part(STEPS, records))
        out = census.Tally()
        census.check_edges(store, out)
        return out

    key = (STEPS, "edge", "extrusion")
    good, bad = tally((0.0, 0.0, 1.0)), tally((0.0, 1.0, 0.0))
    assert [good[key, name] for name in ("cases", "hold", "control_hold")] == [1, 1, 0]
    assert [bad[key, name] for name in ("cases", "hold", "control_hold")] == [1, 0, 0]
