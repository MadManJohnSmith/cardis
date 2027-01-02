"""The stored curves, revolutions and extrusions, on bytes built from their laws (#1232)."""

from __future__ import annotations

import math
import struct
import sys
from pathlib import Path

import fixtures_gen as gen
import pytest

from catpart.brep import stored_profiles as sp
from catpart.brep import stored_topology as st
from catpart.geometry import export, grid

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


def _bspline(form: str, flag: int = 0, number: float = 1.0, base: int = 0) -> bytes:
    if form == STEPS:
        # Without ids the file leaves the multiplicities out: two knots only.
        head = _numbers(form, 3, 2) + b"\x0c" + _floats(0.0, 5.0) + b"\x01"
        segments, end = (1, 1), 5.0
    else:
        head = _numbers(form, 2, 0, flag, 3, base) + _floats(*KNOTS) + _numbers(form, 3, 1, 3)
        head += b"\x00\x00" if form == E5 else b"\x01"
        segments, end = (1, 2), 3.0
    tail = _numbers(form, *segments, wide="H") + _floats(0.0, end, number, 0.0)
    return head + _flat(POLES) + tail + (b"\x00" if form == E5 else b"\x00\x07")


def _quintic(t: float, order: int) -> tuple[float, float, float]:
    """A curve of degree 5 and its derivatives."""
    powers = ((1.0, 0.0, 0.5, 0.0, 0.0, 0.01), (0.0, 2.0, 0.0, -0.3), (3.0, 0.0, 0.0, 0.0, 0.02))
    return tuple(
        sum(c * math.perm(i, order) * t ** (i - order) for i, c in enumerate(row) if i >= order)
        for row in powers
    )


def _hermite(form: str, base: int = 0) -> bytes:
    if form == STEPS:
        head = _numbers(form, 5, 3) + b"\x0c" + _floats(*KNOTS)
    else:
        head = _numbers(form, 5, 0, 0, 3, base) + _floats(*KNOTS) + _numbers(form, 6, 3, 6)
    columns = [zip(*(_quintic(t, order) for t in KNOTS)) for order in range(3)]
    point, first, second = (_flat(rows) for rows in columns)
    one = _numbers(form, 1, wide="H")
    body = head + _numbers(form, 3, wide="H") + point + first + one + second + _floats(0.0, 5.0)
    return body if form == E5 else body + b"\x07"


def _extrusion(form: str, **change) -> bytes:
    law = {"direction": (0.0, 0.6, 0.8), "v": (-1.0, 9.0), "one": 1.0, "zero": 0.0}
    law |= {"range": (0.0, 3.0), "segments": (1, 2)} | change
    numbers = _floats(*law["direction"], *law["v"], law["one"], law["zero"], *law["range"])
    return numbers + _numbers(form, *law["segments"])


def _revolution(form: str, **change) -> bytes:
    law = {"axes": (*U, *V, *W), "u": (0.0, 4.0), "scale": 2.0, "marks": (1.0, 1.0, 0.0)}
    law |= {"range": (0.0, 3.0), "segments": (1, 2), "base": 0, "last": 2.0} | change
    numbers = _floats(*ORIGIN, *law["axes"], *law["u"], *law["range"])
    marks = _floats(law["scale"], *law["marks"])
    tail = _numbers(form, law["base"]) + _floats(law["last"])
    return numbers + _numbers(form, *law["segments"]) + marks + tail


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


@pytest.mark.parametrize("form", [E5, IDS])
def test_the_lane_of_a_hermite_curve_can_say_where_segment_one_starts(form: str) -> None:
    curve = sp.read_hermite(_hermite(form, base=1))
    assert (curve.base, curve.used) == (1, (0.0, 5.0))
    assert sp.read_hermite(_hermite(form, base=2)) is None  # no segment starts at the last knot
    assert sp.read_bspline(_bspline(form, base=1)) is None  # never seen in a B-spline curve


@pytest.mark.parametrize(
    ("token", "value"),
    [("83", 3), ("1807a1", 0xA107), ("48a101", 0x10000A1), ("7004050c", 0xC050400)],
)
def test_an_id_has_up_to_four_bytes(token: str, value: int) -> None:
    payload = b"\x81" + bytes.fromhex(token)
    named = sp.FramedRecord(0, FRAMED[sp.EXTRUSION], memoryview(payload), True).reference()
    assert named == (value, len(payload))
    cut = sp.FramedRecord(0, FRAMED[sp.EXTRUSION], memoryview(payload[:-1]), True)
    assert cut.reference() is None
    # A tag with another bit is no id.
    other = memoryview(b"\x81\x09\x05")
    assert sp.FramedRecord(0, FRAMED[sp.EXTRUSION], other, True).reference() is None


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


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize(
    ("kind", "change"),
    [
        (sp.EXTRUSION, {"zero": 1.0}),
        (sp.EXTRUSION, {"range": (3.0, 3.0), "segments": (1, 1)}),
        (sp.EXTRUSION, {"range": (0.0, math.nan)}),
        (sp.REVOLUTION, {"marks": (2.0, 1.0, 0.0)}),
        (sp.REVOLUTION, {"marks": (1.0, 2.0, 0.0)}),
        (sp.REVOLUTION, {"marks": (1.0, 1.0, 1.0)}),
        (sp.REVOLUTION, {"range": (3.0, 3.0), "segments": (1, 1)}),
        (sp.REVOLUTION, {"last": math.nan}),
        (sp.BSPLINE, {"number": 2.0}),
    ],
)
def test_one_wrong_number_is_refused(form: str, kind: int, change: dict) -> None:
    assert READERS[kind](LAWS[kind](form, **change)) is None


def _wide(form: str, *lane: int, inner: int, knots=KNOTS) -> bytes:
    """The head of a curve record: its lane, its knots and the multiplicities."""
    ends = lane[0] + 1
    return _numbers(form, *lane) + _floats(*knots) + _numbers(form, ends, inner, ends)


@pytest.mark.parametrize("form", [E5, IDS])
@pytest.mark.parametrize(
    ("kind", "lane", "inner"),
    [
        (sp.BSPLINE, (2, 1, 0, 3, 0), 1),  # the second number is always 0
        (sp.BSPLINE, (2, 0, 2, 3, 0), 1),  # the flag is 0 or 1
        (sp.HERMITE, (5, 0, 1, 3, 0), 3),  # no flag in a Hermite curve
        (sp.HERMITE, (5, 0, 0, 3, 0), 2),  # and its inner knots are triple
    ],
)
def test_another_lane_is_refused(form: str, kind: int, lane: tuple, inner: int) -> None:
    body = LAWS[kind](form)
    right = (2, 0, 0, 3, 0) if kind == sp.BSPLINE else (5, 0, 0, 3, 0)
    head = _wide(form, *right, inner=1 if kind == sp.BSPLINE else 3)
    assert body.startswith(head)
    assert READERS[kind](_wide(form, *lane, inner=inner) + body[len(head) :]) is None


@pytest.mark.parametrize("form", [E5, IDS])
def test_an_inner_knot_has_no_full_multiplicity(form: str) -> None:
    """With one pole more the length is right, and the curve would have a gap."""
    head = _wide(form, 2, 0, 0, 3, 0, inner=1)
    rest = _bspline(form)[len(head) :]
    mark = 2 if form == E5 else 1
    poles = rest[:mark] + _flat(POLES[:1]) * 2 + rest[mark:]
    assert sp.read_bspline(_wide(form, 2, 0, 0, 3, 0, inner=2) + poles[:mark] + poles[mark + 24 :])
    assert sp.read_bspline(_wide(form, 2, 0, 0, 3, 0, inner=3) + poles) is None


def test_a_short_bspline_record_has_two_knots_and_a_short_hermite_one_degree_five() -> None:
    three = _numbers(STEPS, 1, 3) + b"\x0c" + _floats(*KNOTS) + b"\x01" + _flat(POLES[:2])
    three += _numbers(STEPS, 1, 1) + _floats(0.0, 1.0, 1.0, 0.0) + b"\x00\x07"
    assert sp.read_bspline(three) is None
    body = _hermite(STEPS)
    assert sp.read_hermite(_step(4) + body[1:]) is None


@pytest.mark.parametrize("kind", CURVES)
@pytest.mark.parametrize("form", FORMS)
def test_a_curve_uses_a_range_inside_its_knots(kind: int, form: str) -> None:
    body = LAWS[kind](form)
    end = body.rindex(_floats(3.0 if kind == sp.BSPLINE and form != STEPS else 5.0))
    assert READERS[kind](body[:end] + _floats(5.5) + body[end + 8 :]) is None
    start = body.rindex(_floats(0.0), 0, end + 1)
    assert READERS[kind](body[:start] + _floats(-0.5) + body[start + 8 :]) is None


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("kind", SURFACES)
@pytest.mark.parametrize("segments", [(0, 1), (2, 1)])
def test_a_segment_counts_from_one_and_goes_forward(form: str, kind: int, segments: tuple) -> None:
    assert READERS[kind](LAWS[kind](form, segments=segments)) is None


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("which", [0, 1])
def test_a_hermite_curve_counts_its_knots_again(form: str, which: int) -> None:
    """The count before the points, and the 1 before the second derivatives."""
    values = _flat(zip(*(_quintic(t, 0) for t in KNOTS)))
    count = _hermite(form).index(values) - len(_numbers(form, 3, wide="H"))
    at = (count, count + len(_numbers(form, 3, wide="H")) + 2 * len(values))[which]
    body = _hermite(form)
    size = len(_numbers(form, 1, wide="H"))
    assert body[at : at + size] == _numbers(form, (3, 1)[which], wide="H")
    assert sp.read_hermite(body[:at] + _numbers(form, 2, wide="H") + body[at + size :]) is None


def test_the_last_number_of_a_bspline_curve_is_zero() -> None:
    body = _bspline(E5)
    assert sp.read_bspline(body[:-9] + _floats(1.0) + body[-1:]) is None


@pytest.mark.usefixtures("whole_file")
def test_a_run_has_ids_only_when_all_its_tokens_have_four_bytes() -> None:
    frames = [(7, 0x5D, b"\x03\x00", None), (9, 0x5D, b"\x03\x00", None)]
    # The third token has one byte, so the two of four bytes are steps too, and
    # 7 as a step of four bytes is not one.
    mixed = _stream(IDS, frames) + _record(STEPS, 11, 9, 0x5D, b"\x03\x00", None)
    assert all(not frame.has_ids for run in sp.framed_runs(mixed) for frame in run)
    # A step that ends before its token is refused.
    wrong = b"\xb3\x03\x5d\x02" + _step(5) + b"\x05" + b"\x03\x00"
    assert [frame for run in sp.framed_runs(wrong) for frame in run] == []


def test_a_base_of_zero_in_the_record_wins() -> None:
    turned = sp.read_revolution(_revolution(E5, base=0))
    assert turned.range.on_knots(KNOTS, 1) == (0.0, 5.0)


@pytest.mark.parametrize("form", [E5, IDS])
def test_the_flag_of_a_bspline_curve_lets_the_number_after_the_range_change(form: str) -> None:
    assert sp.read_bspline(_bspline(form, flag=1, number=2.0)).poles == POLES


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize(("base", "segment"), [(0, 1), (0, 2), (1, 1)])
def test_a_range_starts_at_the_knot_of_its_segment(form: str, base: int, segment: int) -> None:
    """The base is in the revolution, and an extrusion takes the one of its profile."""
    change = {"range": (0.5, 1.5), "segments": (segment, segment)}
    knot = KNOTS[base + segment - 1]
    turned = sp.read_revolution(_revolution(form, base=base, **change))
    moved = sp.read_extrusion(_extrusion(form, **change))

    assert turned.range.on_knots(KNOTS) == (knot + 0.5, knot + 1.5)
    assert moved.range.on_knots(KNOTS, base) == (knot + 0.5, knot + 1.5)
    assert turned.range.on_knots(KNOTS[: base + segment]) is None


def test_a_hermite_curve_with_a_pole_out_of_range_is_refused() -> None:
    """Every number is finite, and a knot step times a derivative is not."""
    knots, values = _floats(0.0, 1e200, 2e200), _floats(*[1e200] * 9)
    head = _numbers(E5, 5, 0, 0, 3, 0) + knots + _numbers(E5, 6, 3, 6)
    head += _numbers(E5, 3, wide="H")
    body = head + values + values + b"\x01\x00" + values + _floats(0.0, 2e200)
    small = body.replace(_floats(1e200), _floats(1.0)).replace(_floats(2e200), _floats(2.0))

    assert sp.read_hermite(small) is not None
    assert sp.read_hermite(body) is None


@pytest.fixture
def whole_file(monkeypatch) -> None:
    """One region that is the whole data."""
    monkeypatch.setattr(grid, "regions", lambda data, _container="": [(0, len(data))])


@pytest.mark.usefixtures("whole_file")
@pytest.mark.parametrize(("count", "want"), [(1, [[40]]), (2, [[40], [2]]), (3, [[40, 42, 44]])])
def test_only_three_frames_in_a_row_are_a_run(count: int, want: list) -> None:
    """A shorter row gives each frame alone, and its step counts from zero."""
    records = [(40 + 2 * index, 0x5D, b"\x03\x00", None) for index in range(count)]
    runs = sp.framed_runs(NOISE + _stream(STEPS, records) + NOISE)
    assert [[frame.record_id for frame in run] for run in runs] == want


@pytest.mark.usefixtures("whole_file")
@pytest.mark.parametrize(("more", "found"), [(0, 1), (1, 0)])
def test_the_longest_frame_is_the_limit(more: int, found: int) -> None:
    stream = _record(IDS, 7, 0, 0x5D, bytes((1 << 20) - 1 + more), None)
    assert len(list(sp.framed_runs(stream))) == found


@pytest.mark.usefixtures("whole_file")
@pytest.mark.parametrize("start", [b"", struct.pack("<5I", 5, 0, 0, sp.MAX_KNOTS, 0)])
def test_long_frames_that_overlap_are_read_once(monkeypatch, start: bytes) -> None:
    """Each header says that its payload is most of the file."""
    size = 1 << 18
    unit = b"\xa5\x03\x15" + struct.pack("<I", size) + b"\x05" + start
    data = unit * (size // len(unit)) + bytes(size)
    read = []

    class Counted(sp._Reader):
        def raw(self, layout: str) -> tuple:
            read.append(struct.calcsize("<" + layout))
            return super().raw(layout)

    monkeypatch.setattr(sp, "_Reader", Counted)

    assert list(sp.stored_profiles(data)) == []
    assert 0 < sum(read) <= 16 * len(data)
    # A payload that is a view of the file costs nothing until it is read.
    frames = [frame for run in sp.framed_runs(data) for frame in run]
    assert len(frames) == size // len(unit)
    assert all(frame.payload.obj is data for frame in frames)


def test_an_id_that_repeats_hides_no_e5_record() -> None:
    records = [
        (300, sp.BSPLINE, _bspline(E5), None),
        (300, sp.HERMITE, _hermite(E5), None),
        (400, sp.EXTRUSION, _extrusion(E5), 300),
    ]
    data = _part(E5, records)
    found = [(item.record_id, item.record_class) for item in sp.stored_profiles(data)]
    assert found == [(300, sp.BSPLINE), (300, sp.HERMITE), (400, sp.EXTRUSION)]

    # The census counts them and follows no reference.
    (store,) = census.stores(data)
    assert (store.repeated, store.records) == (1, {})
    assert store.classes == (sp.BSPLINE, sp.HERMITE, sp.EXTRUSION)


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


PLANE = _floats(4.0, 0.0, 1.0) + b"\xc0" + _floats(0.0, 1.0, 0.0, 0.0, 0.0, 1.0)


def _tally(records, check, *more) -> census.Tally:
    """One check of the census on one run without ids."""
    (store,) = census.stores(_part(STEPS, records))
    out = census.Tally()
    check(store, out, *more)
    return out


def _counts(tally: census.Tally, check: str, kind: str) -> list[int]:
    return [tally[(STEPS, check, kind), name] for name in ("cases", "hold", "control_hold")]


def _edge(direction, other=(0x27, PLANE, None), along: int = 1, there: float = 0.0):
    """An extrusion of a B-spline curve and another surface, with one line on each."""

    def line(surface: int, kind: int, fixed: float, own: int) -> bytes:
        return _step(own - surface) + struct.pack("<H3d", kind, fixed, 0.0, 4.0)

    return [
        (1, FRAMED[sp.BSPLINE], _bspline(STEPS), None),
        (2, FRAMED[sp.EXTRUSION], _extrusion(STEPS, direction=direction, v=(0.0, 4.0)), 1),
        (3, *other),
        (4, 0x18, line(2, along, 5.0, 4), None),
        (5, 0x18, line(3, 1, there, 5), None),
        (6, 0x24, b"\x82" + _step(2) + _step(1) + b"\x0b", None),
    ]


def test_the_census_compares_an_edge_with_its_other_surface() -> None:
    """An extrusion of a B-spline curve and a plane share one straight edge."""
    good = _tally(_edge((0.0, 0.0, 1.0)), census.check_edges)
    bad = _tally(_edge((0.0, 1.0, 0.0)), census.check_edges)
    assert _counts(good, "edge", "extrusion") == [1, 1, 0]
    assert _counts(bad, "edge", "extrusion") == [1, 0, 0]


def test_the_census_leaves_out_an_edge_along_the_profile() -> None:
    tally = _tally(_edge((0.0, 0.0, 1.0), along=2), census.check_edges)
    assert _counts(tally, "edge", "extrusion") == [0, 0, 0]


def test_a_wrong_direction_holds_between_two_extrusions() -> None:
    """The control is wrong on both, so such an edge says nothing of the direction."""
    twin = FRAMED[sp.EXTRUSION], _extrusion(STEPS, direction=(0.0, 0.0, 1.0), v=(0.0, 4.0)), 1
    tally = _tally(_edge((0.0, 0.0, 1.0), twin, there=5.0), census.check_edges)
    assert _counts(tally, "edge, same class", "extrusion") == [1, 1, 1]


def test_the_wrong_readings_of_a_revolution() -> None:
    curve = 1, FRAMED[sp.BSPLINE], _bspline(STEPS), None
    others = [(3, 0x5D, b"\x03\x00", None)]
    turned = 2, FRAMED[sp.REVOLUTION], _revolution(STEPS), 1
    (store,) = census.stores(_part(STEPS, [curve, turned, *others]))
    right, back, from_u = (census.surface(store, 2, wrong) for wrong in ("", "back", "from U"))

    assert back(0.0, 1.0) == pytest.approx(right(0.0, -1.0))
    assert math.dist(back(0.0, 1.0), right(0.0, 1.0)) > 1.0
    # The profile starts at (0, 0, 0): 6 and 7 mm from the axis along U and V.
    assert right(0.0, 0.0) == pytest.approx(POLES[0], abs=1e-12)
    assert from_u(0.0, 0.0) == pytest.approx((0.0, 6.0 + math.hypot(6.0, 7.0), 7.0))


@pytest.mark.parametrize(
    ("other", "want"),
    [
        (_bspline(STEPS), [0, 0, 0]),
        (_bspline(STEPS).replace(_floats(4.0), _floats(9.0)), [2, 2, 0]),
    ],
)
def test_a_copy_of_a_curve_is_no_evidence_at_a_vertex(other: bytes, want: list) -> None:
    """Two curves that start at one vertex, the same or with another last pole."""
    start = b"\x81" + _step(2) + _floats(0.0) + _step(1)
    records = [
        (1, FRAMED[sp.BSPLINE], _bspline(STEPS), None),
        (2, FRAMED[sp.BSPLINE], other, None),
        (3, 0x06, start, None),
        (4, 0x06, start, None),
        (5, 0x05, b"\x82" + _step(2) + _step(1), None),
    ]
    tally = _tally(records, census.check_curves)
    assert _counts(tally, "curve point, vertex", "B-spline curve")[:2] == want[:2]
    assert _counts(tally, "curve point, other law", "B-spline curve") == [0, 0, 0]


@pytest.mark.parametrize(
    ("off", "count", "check", "want"),
    [(0.0, 12, "mesh", [1, 1]), (0.0, 9, "mesh", [1, 0]), (0.1, 12, "mesh", [1, 0])]
    + [(0.0, 0, "mesh, empty", [1, 0]), (0.0, 0, "mesh", [0, 0])],
)
def test_the_mesh_has_to_be_on_the_surface(monkeypatch, off, count, check, want) -> None:
    """The mesh is on the extrusion at its first pole, or ``off`` mm away."""
    x, y, z = POLES[0]
    vertices = [(x - off, y, z + step) for step in range(count)]
    monkeypatch.setattr(export, "export_mesh_with_faces", lambda _data: (None, vertices))
    tally = _tally(_edge((0.0, 0.0, 1.0)), census.check_mesh, b"")
    assert _counts(tally, check, "B-spline curve")[:2] == want


@pytest.mark.parametrize(
    ("profile", "want", "lost"),
    [(1, [1, 1], [0, 0]), (3, [1, 0], [0, 0]), (4, [0, 0], [1, 1]), (90, [0, 0], [1, 0])],
)
def test_a_reference_has_to_name_a_curve(profile: int, want: list, lost: list) -> None:
    """A curve record, a plane, an id between two others and one after the last."""
    records = [
        (1, 0x24, b"\x80", None),
        (3, 0x27, PLANE, None),
        (5, FRAMED[sp.EXTRUSION], _extrusion(STEPS), profile),
    ]
    tally = _tally(records, census.check_references)
    checks = "reference, not in the run", "reference, lost inside its ids"
    assert _counts(tally, "reference", "profile")[:2] == want
    assert [_counts(tally, check, "profile")[0] for check in checks] == lost


@pytest.mark.parametrize(
    ("passes", "cases", "distinct", "want"),
    [
        (30, 30, None, "confirmed"),
        (29, 29, None, "candidate"),
        (300, 300, (30, 30, 30), "confirmed"),
        (300, 300, (29, 29, 29), "candidate"),
        (300, 300, (40, 40, 29), "candidate"),
        (299, 300, (40, 39, 39), "candidate"),
        (97, 100, (50, 50, 50), "candidate"),
        (0, 300, (40, 0, 0), "negative"),
        (0, 0, (0, 0, 0), "unknown"),
    ],
)
def test_a_label_needs_distinct_cases_that_the_control_breaks(passes, cases, distinct, want):
    assert census.label(passes, cases, distinct) == want


def test_a_distinct_case_holds_when_all_its_copies_do() -> None:
    tally = census.Tally()
    for what, hold, control in ((1, True, False), (1, False, False), (2, True, False)):
        tally.see("edge", "extrusion", what, hold, control)
    for what, hold, control in ((3, True, True), (3, True, False), (4, False, False)):
        tally.see("edge", "extrusion", what, hold, control)
    # 1 and 4 fail in a copy, 3 holds with a copy where the control does too.
    assert sorted(tally.seen.values()) == [(False, False)] * 2 + [(True, False), (True, True)]


@pytest.mark.parametrize("kind", [sp.BSPLINE, sp.EXTRUSION])
def test_a_refused_record_is_a_distinct_case_that_fails(kind: int) -> None:
    broken = LAWS[kind](STEPS) + b"\x08"
    others = [(number, 0x5D, b"\x03\x00", None) for number in (20, 21)]
    planted = 1, FRAMED[kind], broken, 1 if kind in SURFACES else None
    tally = _tally([planted, *others], census.see_refused)
    assert list(tally.seen.values()) == [(False, False)]


@pytest.mark.parametrize("turn", [0.0, 0.5])
def test_the_start_angle_of_an_ellipse_turns_its_axes(turn: float) -> None:
    body = _floats(1.0, 2.0) + struct.pack("<2I", 1, 1) + _floats(3.0, 4.0, turn, 0.0, 5.0, 1.0)
    at, used, _knots, _base = census.read_ellipse(None, body, False)
    assert used == (0.0, 5.0)
    # The first axis, 3 long, at the angle of the turn.
    assert at(0.0) == pytest.approx((1.0 + 3.0 * math.cos(turn), 2.0 + 3.0 * math.sin(turn)))


def test_a_point_of_a_curve_counts_from_the_knot_of_its_segment() -> None:
    records = [(300, sp.BSPLINE, _bspline(E5), None)]
    records += [(number, sp.HERMITE, _hermite(E5), None) for number in (301, 302)]
    (store,) = census.stores(_part(E5, records))
    want = sp.read_bspline(_bspline(E5)).evaluate(KNOTS[1] + 0.5)
    assert census.vertex_point(store, (300, 0.5, 2)) == pytest.approx(want)


@pytest.mark.usefixtures("whole_file")
@pytest.mark.parametrize("count", [1, 2, 3, 5])
def test_wanted_classes_keep_the_runs_and_their_ids(count: int) -> None:
    """A run with no wanted record is still there, so run numbers do not move."""
    records = [
        (40 + 2 * index, 0x5D if index % 2 else 0x5E, b"\x03\x00", None) for index in range(count)
    ]
    data = NOISE + _stream(STEPS, records) + NOISE
    every = [[(f.record_id, f.record_class) for f in run] for run in sp.framed_runs(data)]
    wanted = [[(f.record_id, f.record_class) for f in run] for run in sp.framed_runs(data, {0x5D})]
    assert wanted == [[item for item in run if item[1] == 0x5D] for run in every]


def test_only_a_record_of_the_asked_class_is_kept() -> None:
    topology = st.Topology({1: (st.EDGE, b"")})

    assert topology.parts(1, st.BODY) is None
    assert topology.parts(2, st.BODY) is None
    assert not topology._parts
