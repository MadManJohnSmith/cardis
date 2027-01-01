"""The solid of the framed records of ``CATPrtCont`` (#1283, dyn-935).

The records are made byte by byte from the law of the note, in both forms: a
cube whose faces are planes and whose edges have one line on each of them.
"""

from __future__ import annotations

import math
import struct

import fixtures_gen as gen
import pytest

from catpart.brep import framed_solid as fs
from catpart.brep import stored_solid as ss
from catpart.brep.exact_types import FaceGroup
from tests.test_stored_topology import cube


def signed(value: int) -> bytes:
    """A number with its sign, as short as the file writes it."""
    size, sign = (value, 0) if value >= 0 else (-value - 1, 2)
    if size < 64:
        return bytes((size << 2 | 1 | sign,))
    raw = size.to_bytes((size.bit_length() + 7) // 8, "little")
    return bytes((len(raw) << 2 | sign,)) + raw


class Records:
    """A list of framed records, written with ids or with positions."""

    def __init__(self) -> None:
        self.rows: list[tuple[int, tuple[int, ...], bytes, bytes]] = []

    def add(self, record_class: int, ids: tuple[int, ...], with_ids: bytes, packed: bytes) -> int:
        self.rows.append((record_class, ids, with_ids, packed))
        return len(self.rows)

    def part(self, by_id: bool) -> bytes:
        stream = b""
        for place, (record_class, ids, with_ids, packed) in enumerate(self.rows, start=1):
            if by_id:
                payload = bytes((0x80 + len(ids), *(0x80 + i for i in ids))) + with_ids
                token = bytes((place,))
            else:
                counted = record_class not in {*fs._FIXED, *fs._NONE, 0x5E}
                payload = bytes((0x80 + len(ids),)) if counted else b""
                payload += b"".join(signed(place - i) for i in ids) + packed
                token = signed(1)
            stream += bytes((0xB2, 0x03, record_class, len(payload))) + token + payload
        noise = b"\x00" * 64
        block = gen.storage_property_block(b"CATPrtCont", b"CATContainer")
        return gen.build_catpart(
            header_dword=0x0000_0100, payload=block + noise + stream + noise, pad_before_table=0x600
        )


def bits(senses, head: int, first: int) -> bytes:
    value = head
    for index, sense in enumerate(senses):
        value |= (sense == 1) << (first + index)
    return value.to_bytes((first + len(senses) + 7) // 8, "little") + b"\x01"


def shorts(*values: int) -> bytes:
    return struct.pack(f"<{len(values)}h", *values)


def solid_cube(size: float = 10.0):
    """The records of a cube, and its mesh."""
    records = Records()
    faces = [[tuple(size * x for x in p) for p in face] for face in cube(0.0)]
    planes = []
    for face in faces:
        u = tuple((b - a) / size for a, b in zip(face[0], face[1]))
        v = tuple((b - a) / size for a, b in zip(face[0], face[3]))
        frame = struct.pack("<9d", *face[0], *u, *v)
        limits = struct.pack("<6d", 0.0, size, 0.0, size, 1.0, 1.0)
        absent = sum((x == 0.0) << k for k, x in enumerate((*u, *v)))
        packed = frame[:24] + bytes((0x40 | absent,))
        packed += struct.pack("<2d", *(x for x in (*u, *v) if x)) + limits[:32]
        planes.append((records.add(0x27, (), frame + limits, packed), face[0], u, v))
    points = sorted({p for face in faces for p in face})
    corner = {p: records.add(0x5D, (), b"\0", b"\0") for p in points}
    edges: dict[tuple, int] = {}
    uses = {}
    for face in faces:
        for a, b in zip(face, face[1:] + face[:1]):
            uses.setdefault((min(a, b), max(a, b)), []).append(face)
    for (a, b), (one, other) in uses.items():
        way = tuple((y - x) / size for x, y in zip(a, b))
        forms = []
        for face in (one, other):
            plane, origin, u, v = planes[faces.index(face)]
            offset = [x - o for x, o in zip(a, origin)]
            numbers = [sum(x * y for x, y in zip(offset, axis)) for axis in (u, v)]
            numbers += [sum(x * y for x, y in zip(way, axis)) for axis in (u, v)]
            line = struct.pack("<6d", *numbers, 0.0, size)
            forms.append(records.add(0x18, (plane,), b"\x01" + line, b"\x01" + line))
        curve = records.add(0x23, tuple(forms), b"\x81", b"\x81")
        ends = []
        for value in (0.0, size):
            one = struct.pack("<dI", value, 1) * 2
            # Both numbers are an end of the line of the first form.
            how = b"\x88" if value == 0.0 else b"\x84"
            ends.append(records.add(0x06, (curve, forms[0]), b"\x82" + one, how))
        named = (curve, corner[a], corner[b], *ends)
        edges[a, b] = records.add(0x5E, named, b"\x21", b"\x21")
    shell = []
    for face, (plane, *_frame) in zip(faces, planes):
        ids, senses = [], []
        for a, b in zip(face, face[1:] + face[:1]):
            ids += [plane, edges[min(a, b), max(a, b)]]
            senses += [1, 1, 1 if a < b else -1]
        loop = records.add(
            0x62,
            (*ids, plane),
            b"\x84" + shorts(1, *senses, 1),
            b"\x84" + bits(senses, 0, 8),
        )
        shell.append(records.add(0x5F, (plane, loop), b"\x05", b"\x05"))
    held = records.add(
        0x61, tuple(shell), b"\x86" + shorts(1, *[1] * 6, 1), bits([1] * 6, 1, 4)
    )
    cell = records.add(0x60, (held,), b"", b"")
    lump = records.add(0x65, (cell,), b"\x05\x0d", b"\x05\x0d")
    records.add(0x5B, (lump,), b"", b"")
    groups = []
    for index, face in enumerate(faces):
        a, b, c, d = (points.index(p) for p in face)
        groups.append(FaceGroup(index, 0, ((a, b, c), (a, c, d)), "record"))
    return records, points, groups


@pytest.mark.parametrize("by_id", [True, False])
def test_a_cube_is_written_with_its_six_planes(by_id: bool) -> None:
    records, points, groups = solid_cube()
    export = fs.framed_solid_step(records.part(by_id), points, groups)
    assert export.refusal is None
    assert export.step_text.count("ADVANCED_FACE") == 6
    assert export.step_text.count("EDGE_CURVE") == 12
    assert export.step_text.count("MANIFOLD_SOLID_BREP") == 1


def test_a_reference_that_goes_wrong_refuses_the_part() -> None:
    records, points, groups = solid_cube()
    record_class, ids, with_ids, packed = records.rows[-5]
    records.rows[-5] = (record_class, (ids[0], ids[1] - 1), with_ids, packed)
    export = fs.framed_solid_step(records.part(True), points, groups)
    assert export.step_text == ""
    assert export.refusal.startswith("stored-solid: ")


@pytest.mark.parametrize(
    ("tail", "expected"),
    [
        # The first parameter stays: at its low end, or at a number.
        (b"\x1d", (1.0, 0.0, 0.0, 1.0, 5.0, 9.0)),
        (b"\x0d" + struct.pack("<d", 2.5), (2.5, 0.0, 0.0, 1.0, 5.0, 9.0)),
        # The second one stays, and the first goes from its low end to a number.
        (b"\x06" + struct.pack("<2d", 6.0, 2.0), (0.0, 6.0, 1.0, 0.0, 1.0, 2.0)),
        # From end to end, from the middle, backwards, at the high end of v.
        (b"\xa4", (2.0, 9.0, -1.0, 0.0, -1.0, 1.0)),
        # A high limit that is the low one with the other sign.
        (
            b"\x08" + struct.pack("<5d", -2.0, 4.0, 5.0, 0.6, 0.8),
            (4.0, 5.0, 0.6, 0.8, -2.0, 2.0),
        ),
    ],
)
def test_a_short_line_takes_its_numbers_from_the_surface(tail: bytes, expected) -> None:
    found = fs._short_line(tail, (1.0, 3.0, 5.0, 9.0))
    assert struct.unpack("<6d", found) == expected


def test_a_line_that_needs_an_unknown_surface_is_not_read() -> None:
    assert fs._short_line(b"\x1d", None) is None
    assert fs._short_line(b"\x1d" + bytes(8), (0.0, 1.0, 0.0, 1.0)) is None


@pytest.mark.parametrize(
    "tail",
    [
        b"",
        bytes(8),
        b"\x1d" + bytes(7),
        bytes(16),
        b"\x1d\x00",
        b"\x1d" + bytes(4),
        b"\x1d" + bytes(6),
        b"\x1d" + bytes(9),
        b"\x1d" + bytes(14),
    ],
)
def test_short_line_rejects_malformed_tail_lengths(tail: bytes) -> None:
    assert fs._short_line(tail, (1.0, 3.0, 5.0, 9.0)) is None


def test_read_framed_records_ignores_malformed_line_tails_and_empty_refs() -> None:
    def part_with_line_payload(payload: bytes) -> bytes:
        data = bytearray(b"V5_CFV2\x00" + b"\x00" * 24)
        data += b"\x34\x12CATStorageProperty" + b"\x00" * 10 + b"CATUnicodeString"
        data += b"\xa0\x02\x00\x00\x00\x00\x34\x0aCATPrtCont" + b"\x00" * 64
        for token in (1, 2, 3, 4):
            data += bytes([0xB2, 0x03, 0x18, len(payload), token]) + payload
        return bytes(data)

    for payload in (
        b"\x81\x81" + bytes(8),
        b"\x81\x81" + bytes(16),
        b"\x81\x81\x1d" + bytes(4),
        b"\x80\x1d",
        b"\x80" + bytes(8),
    ):
        assert fs.read_framed_records(part_with_line_payload(payload)) == {}


def test_an_offset_cylinder_keeps_the_arc_length_of_the_first_one() -> None:
    """Radius 2 after an offset of 1 from radius 3: a full turn is 6 pi long."""
    axes = b"\x2e" + struct.pack("<2d", 1.0, 1.0)
    limits = struct.pack("<5d", 2.0, 0.0, 6.0 * math.pi, 0.0, 4.0)
    tail = bytes(24) + axes + limits + b"\x06" + struct.pack("<d", 2.0 / 3.0)
    surface = ss._cylinder(b"\x80" + fs._cylinder(0, tail, False))
    assert surface.scales[0] == pytest.approx(3.0)
    assert surface.point(1.5 * math.pi, 1.0) == pytest.approx((0.0, 2.0, 1.0))
    # A start does not turn it, and a byte with no meaning refuses it.
    start = tail[:-9] + b"\x02" + struct.pack("<2d", 2.0 / 3.0, 1.0)
    assert fs._cylinder(0, start, False) == fs._cylinder(0, tail, False)
    assert fs._cylinder(0, tail[:-9] + b"\x47" + tail[-8:], False) is None


def torus(major: float, minor: float, w: float = 1.0, scales=None) -> bytes:
    frame = (0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, w)
    turn = (0.0, 2.0 * math.pi) * 2 + (0.0, math.pi) * 2
    return b"\x80" + struct.pack(
        "<25d", *frame, major, minor, *turn, *(scales or (major, minor)), 0.0
    )


def test_a_torus_can_be_an_offset_or_have_a_left_handed_frame() -> None:
    plain, offset = ss._torus(torus(5.0, 1.0)), ss._torus(torus(5.0, 1.0, scales=(5.0, 2.0)))
    assert offset.point(1.0, 1.0) == pytest.approx(plain.point(1.0, 0.5))
    left = ss._torus(torus(5.0, 1.0, w=-1.0))
    x, y, z = plain.point(1.0, 0.5)
    assert left.point(1.0, 0.5) == pytest.approx((x, y, -z))
    assert (plain.flipped, left.flipped) == (False, True)


def fillet(radii: tuple[float, float], angle: float, middle: float = math.nan) -> bytes:
    """A ball that rolls along x with a radius that can change, over 10 mm."""
    columns = []
    for x, radius in zip((0.0, 10.0), radii):
        first = (x, radius, 0.0)
        second = (x, radius * math.cos(angle), radius * math.sin(angle))
        columns.append([*first, *second, x, 0.0, 0.0, angle])
    speed = [(b - a) / 10.0 for a, b in zip(*columns)]
    numbers = [*columns[0], *columns[1], *speed, *speed, *([0.0] * 20)]
    head = struct.pack("<3IB", 2, 5, 2, 4) + struct.pack("<2d", 0.0, 10.0)
    end = struct.pack("<6d", 0.0, 10.0, 0.0, max(radii), max(radii), middle)
    return head + b"\x01" + struct.pack("<60d", *numbers) + end + bytes(15)


@pytest.mark.parametrize("radii", [(2.0, 2.0), (1.0, 3.0), (0.0, 4.0)])
def test_the_second_parameter_of_a_fillet_is_a_share_of_its_angle(radii) -> None:
    payload = fillet(radii, 1.6)
    surface = ss._swept(ss.FILLET, payload)
    last = max(radii)
    assert ss.swept_limits(ss.FILLET, payload) == (0.0, 10.0, 0.0, last)
    for share in (0.0, 0.2, 0.5, 0.9, 1.0):
        radius = 0.5 * sum(radii)
        turn = 1.6 * share
        expected = (5.0, radius * math.cos(turn), radius * math.sin(turn))
        assert surface.point(5.0, last * share) == pytest.approx(expected, abs=1e-9)


def test_a_fillet_whose_angle_is_wrong_is_not_read() -> None:
    payload = bytearray(fillet((1.0, 3.0), 1.6))
    at = 13 + 16 + 1 + 8 * 9
    payload[at : at + 8] = struct.pack("<d", 1.5)
    assert ss._swept(ss.FILLET, bytes(payload)) is None


def patch(marker: bytes, weights: tuple[float, ...], end: int) -> bytes:
    """A flat square of 4 by 2 with straight sides, with packed lanes."""
    lanes = b""
    for size in (4.0, 2.0):
        lanes += b"\x05\x01\x01\x09\x01" + struct.pack("<2d", 0.0, size) + b"\x09\x09"
    poles = [(x, y, 0.0) for x in (0.0, 4.0) for y in (0.0, 2.0)]
    numbers = [value for pole in poles for value in pole]
    return lanes + marker + struct.pack(f"<{12 + len(weights)}d", *numbers, *weights) + bytes(end)


@pytest.mark.parametrize(
    ("marker", "weights", "end"),
    [
        (b"\0\0", (), 152),
        (b"\1\0", (1.0, 1.0, 0.5, 0.5), 154),
        (b"\x01", (), 141),
        (b"\x05", (1.0, 1.0, 0.5, 0.5), 141),
    ],
)
def test_the_length_of_a_patch_tells_its_markers_apart(marker, weights, end) -> None:
    found = fs._spline_surface(0, patch(marker, weights, end), True)
    surface = ss._nurbs(b"\x80" + found)
    assert surface.frame.get("weights") == ((weights[:2], weights[2:]) if weights else None)
    assert surface.point(4.0, 1.0) == pytest.approx((4.0, 1.0, 0.0))
    assert fs._spline_surface(0, patch(marker, weights, end + 3), True) is None


def test_a_line_of_poles_is_the_profile_of_a_sweep() -> None:
    found = fs._spline_surface(0, patch(b"\1\0", (1.0, 1.0, 0.5, 0.5), 152), True)
    surface = ss._nurbs(b"\x80" + found)
    line = ss.Form(ss.LINE_FORM, 1, lambda t: (t + 1.0, 0.5), (0.0,), (1.0, 0.5, 1.0, 0.0))
    curve = ss._line_of_poles(line, surface)
    assert curve["knots"] == [-1.0, 3.0]
    for t in (-1.0, 0.3, 3.0):
        there = ss._rational_point(curve, curve["control_points"], curve["weights"], t)
        assert there == pytest.approx(surface.point(t + 1.0, 0.5))


def test_a_segment_before_the_first_one_has_a_number_below_zero() -> None:
    form = ss.Form(ss.BSPLINE_FORM, 1, lambda t: (t, 0.0), (0.0, 1.0, 2.0, 4.0), base=2)
    assert form.parameter(0.5, 1) == 2.5
    assert form.parameter(0.5, -1) == 0.5
    with pytest.raises(ss.Unread):
        form.parameter(0.0, -5)


def test_the_emitter_asks_the_framed_records_after_a_refusal(tmp_path, monkeypatch) -> None:
    from tests.test_exact_step_emitter import ese as emitter

    records, points, groups = solid_cube()
    triangles = [t for g in groups for t in g.triangles]
    monkeypatch.setattr(
        emitter, "export_mesh_with_faces", lambda data: (None, points, triangles, groups)
    )
    part = tmp_path / "cube.CATPart"
    part.write_bytes(records.part(by_id=False))
    refused = emitter._refusal("unfitted-faces")
    monkeypatch.setattr(emitter, "_emit_from_groups", lambda *a, **k: (refused, []))

    export, _vertices, found = emitter.emit_exact_step(part)
    assert export.refusal is None and found == triangles
    assert export.metadata["first_refusal"] == "unfitted-faces"
    assert export.metadata["road"] == "framed_solids"

    # A shell with no senses.
    records.rows[-4] = (*records.rows[-4][:2], b"", b"")
    part.write_bytes(records.part(by_id=False))
    still, *_rest = emitter.emit_exact_step(part)
    assert still.refusal == "unfitted-faces"
    assert still.metadata["framed_solids"].startswith("stored-solid: ")


def test_a_record_that_cannot_be_read_is_a_refusal(monkeypatch) -> None:
    """The first result of the part must stay (#1283)."""

    def broken(_data):
        raise IndexError("short record")

    monkeypatch.setattr(fs, "read_framed_records", broken)
    export = fs.framed_solid_step(b"", (), ())
    assert export.refusal == "framed-solid: IndexError: short record"
    assert export.step_text == ""


def _spline_a0_payload(base: int, knots: tuple[float, ...], low: float, high: float) -> bytes:
    header = struct.pack("<3IIi", 5, 0, 0, len(knots), base)
    return b"\x81\x81" + header + struct.pack(f"<{len(knots)}d", *knots) + struct.pack("<2d", low, high)


def test_limit_validates_spline_knot_base_offset() -> None:
    records = {1: (0xA0, _spline_a0_payload(1, (2.0, 5.0, 9.0), 10.0, 20.0))}
    assert fs._limit(records, 1, False) == 5.0
    assert fs._limit(records, 1, True) == 15.0

    for bad_base in (-4, -(1 << 31), -1, (1 << 31) - 1, 100):
        bad_records = {1: (0xA0, _spline_a0_payload(bad_base, (2.0, 5.0), 10.0, 20.0))}
        assert fs._limit(bad_records, 1, False) is None

    # Truncated 0xA0 payload shorter than named_end + 20 (still >= 16 bytes for limits).
    truncated = {1: (0xA0, b"\x81\x81" + b"\x00" * 16)}
    assert fs._limit(truncated, 1, False) is None


@pytest.mark.parametrize("bad_count", [0, 1, 0x1FFF_FFFE, 0xFFFF_FFFF])
def test_extent_e7_rejects_bad_or_overflowing_count(bad_count: int) -> None:
    payload = b"\x80" + b"\xff" * 12 + struct.pack("<I", bad_count) + b"\x00" * 12
    assert fs._extent({1: (0xE7, payload)}, 1) is None


def test_extent_rejects_truncated_c8_and_e7_and_bad_wrapper() -> None:
    # Truncated 0xC8 (needs >= 105 bytes; includes 80-byte reproducer size).
    assert fs._extent({1: (0xC8, b"\x80" * 80)}, 1) is None
    assert fs._extent({1: (0xC8, b"\x80" * 104)}, 1) is None
    # Truncated 0xE7 (needs at + 28 <= len(payload)).
    assert fs._extent({1: (0xE7, b"\x80" * 28)}, 1) is None
    # Truncated 0xE7 in second lane.
    lane0 = (
        b"\x00" * 12
        + struct.pack("<I", 2)
        + b"\x00" * 4
        + struct.pack("<2d", 1.0, 2.0)
        + b"\x00" * 8
    )
    assert fs._extent({1: (0xE7, b"\x80" + lane0 + b"\x00" * 20)}, 1) is None
    # Wrapper surface with empty or malformed references.
    assert fs._extent({1: (0xD4, b"\x80")}, 1) is None
    assert fs._extent({1: (0xD4, b"")}, 1) is None


def test_short_line_and_edge_helpers_handle_malformed_records() -> None:
    # Empty or 8-byte malformed tail does not raise struct.error / IndexError.
    assert fs._short_line(b"", None) is None
    assert fs._short_line(b"\x01" + b"\x00" * 7, None) is None
    # _place_on_curve with short PARAMETER payload returns None.
    assert fs._place_on_curve({1: (fs.PARAMETER, b"\x81\x81\x00\x00")}, 1) is None
    # _close with empty ids or short/malformed PARAMETER payload does not raise.
    recs = {1: (fs.PARAMETER, b"\x81\x81\x00\x00"), 2: (fs.PARAMETER, b"")}
    fs._close(recs, 1, [])
    # A record long enough to reach the first id, so that no ids is what stops it.
    open_end = b"\x81\x81" + b"\0" * 4 + struct.pack("<di", *fs._AFTER)
    closing = {1: (fs.PARAMETER, open_end)}
    fs._close(closing, 1, [])
    assert closing == {1: (fs.PARAMETER, open_end)}
    fs._close(recs, 1, [99])
    fs._close(recs, 2, [99])
    # _edges with malformed or wrong-arity EDGE references does not raise.
    edge_recs = {1: (fs.EDGE, b""), 2: (fs.EDGE, b"\x82\x81\x82")}
    fs._edges(edge_recs)


def test_curve_lane_rejects_out_of_range_base() -> None:
    def counted(base: int) -> bytes:
        return struct.pack("<2IBi2dB", 5, 2, 0, base, 0.0, 1.0, 1)

    assert fs._curve_lane(counted(0), 0, False) is not None
    assert fs._curve_lane(counted(1), 0, False) is not None
    assert fs._curve_lane(counted(-1), 0, False) is None
    assert fs._curve_lane(counted(2), 0, False) is None
    # A surface lane does not use the number, so it does not gate the decode.
    assert fs._lane(counted(2), 0, False) is not None

    def by_id(base: int) -> bytes:
        return (
            b"".join(signed(v) for v in (5, 0, 0, 2, base))
            + struct.pack("<2d", 0.0, 1.0)
            + signed(6)
            + signed(6)
        )

    assert fs._curve_lane(by_id(0), 0, True) is not None
    assert fs._curve_lane(by_id(-4), 0, True) is None
    assert fs._curve_lane(by_id(2), 0, True) is None
    assert fs._lane(by_id(2), 0, True) is not None


def test_synthetic_negative_base_catpart_does_not_crash(tmp_path, capsys) -> None:
    import json

    from catpart.cli import main_export

    header = b"V5_CFV2\x00" + b"\x00" * 24
    block = (
        b"\x34\x12CATStoragePropertyCATUnicodeString\xa0\x02\x00\x00\x00\x00\x34\x0aCATPrtCont"
    )

    def frame(cls: int, tok: int, body: bytes) -> bytes:
        return bytes([0xB2, 0x03, cls, len(body), tok]) + body

    spline_tail = struct.pack("<3IIi", 5, 0, 0, 2, -4) + b"\x00" * 22
    payload = (
        header
        + block
        + frame(0x20, 1, b"\x81\x81" + spline_tail)
        + frame(0x06, 2, b"\x82\x81\x81\x14")
        + frame(0x60, 3, b"\x80")
        + frame(0x60, 4, b"\x80")
    )

    records = fs.read_framed_records(payload)
    assert isinstance(records, dict)

    part = tmp_path / "neg_base.CATPart"
    part.write_bytes(payload)
    rc = main_export([str(part)])
    assert rc == 1
    err = json.loads(capsys.readouterr().err)
    assert err["error_class"] == "missing-geometry-store"


def test_limit_a0_rejects_negative_base_in_header() -> None:
    # base = -1 would index into named_end + 12 if not explicitly rejected.
    records = {1: (0xA0, _a0_payload((1,), -1, (2.5, 4.0), 10.0, 20.0))}
    assert fs._limit(records, 1, False) is None
    assert fs._limit(records, 1, True) is None


def _a0_payload(refs: tuple[int, ...], base: int, knots: tuple[float, ...], low: float, high: float) -> bytes:
    head = bytes((0x80 + len(refs), *(0x80 + r for r in refs)))
    return (
        head
        + bytes(16)
        + struct.pack("<i", base)
        + struct.pack(f"<{len(knots)}d", *knots)
        + struct.pack("<2d", low, high)
    )


def test_limit_a0_valid_and_malformed_offsets() -> None:
    valid = {1: (0xA0, _a0_payload((1,), 1, (2.5, 4.0), 10.0, 20.0))}
    assert fs._limit(valid, 1, False) == 6.0
    assert fs._limit(valid, 1, True) == 16.0

    # Negative base (-4 with named_end=6 -> knot_off=-6), i32::MIN, and i32::MAX.
    for base in (-4, -(1 << 31), (1 << 31) - 1):
        records = {1: (0xA0, _a0_payload((1, 2, 3, 4, 5), base, (1.0,), 10.0, 20.0))}
        assert fs._limit(records, 1, False) is None
        assert fs._limit(records, 1, True) is None

    # Short 0xA0 payloads: len < 16, named[1] + 20 > len, knot_off + 8 > len, and bad refs.
    assert fs._limit({1: (0xA0, b"\x81\x89\x00")}, 1, True) is None
    assert fs._limit({1: (0xA0, b"\x85\x81\x82\x83\x84\x85" + bytes(16))}, 1, True) is None
    assert fs._limit({1: (0xA0, _a0_payload((1,), 5, (), 0.0, 1.0))}, 1, True) is None
    assert fs._limit({1: (0xA0, b"\x00" + bytes(32))}, 1, True) is None
    assert fs._limit({1: (fs._CURVE, b"\x00")}, 1, True) is None


def test_extent_guards_short_e7_c8_and_made_surfaces_refs() -> None:
    # Short 0xE7 with overflowing count = 0x20000000 (21-byte payload).
    tail_e7 = b"\x00" * 12 + struct.pack("<I", 0x20000000) + b"\x00" * 4
    assert fs._extent({1: (0xE7, b"\x80" + tail_e7)}, 1) is None

    # Short 0xE7 missing first double and count < 2.
    assert fs._extent({1: (0xE7, b"\x80" + b"\x00" * 12 + struct.pack("<I", 2) + b"\x00" * 8)}, 1) is None
    assert fs._extent({1: (0xE7, b"\x80" + b"\x00" * 12 + struct.pack("<I", 1) + b"\x00" * 64)}, 1) is None

    # Valid two-lane 0xE7 payload.
    valid_e7 = bytearray(b"\x80")
    for low, high in ((1.5, 4.5), (-2.0, 8.0)):
        valid_e7 += b"\x00" * 12 + struct.pack("<I", 2) + b"\x00" * 4
        valid_e7 += struct.pack("<2d", low, high) + b"\x00" * 8
    assert fs._extent({1: (0xE7, bytes(valid_e7))}, 1) == (1.5, 4.5, -2.0, 8.0)

    # Short 0xC8 payload (< 105 bytes) vs valid 0xC8 payload (105 bytes).
    assert fs._extent({1: (0xC8, b"\x80" + b"\x00" * 103)}, 1) is None
    valid_c8 = b"\x80" + b"\x00" * 72 + struct.pack("<4d", 0.0, 10.0, -5.0, 5.0)
    assert len(valid_c8) == 105
    assert fs._extent({1: (0xC8, valid_c8)}, 1) == (0.0, 10.0, -5.0, 5.0)

    # MADE_SURFACES wrapper with malformed reference header (None) or empty reference list.
    wrapper_class = next(iter(fs.MADE_SURFACES))
    assert fs._extent({1: (wrapper_class, b"")}, 1) is None
    assert fs._extent({1: (wrapper_class, b"\x00")}, 1) is None
    assert fs._extent({1: (wrapper_class, b"\x80")}, 1) is None
    assert fs._extent({1: (wrapper_class, b"\x81\x82"), 2: (0xC8, valid_c8)}, 1) == (
        0.0,
        10.0,
        -5.0,
        5.0,
    )


def test_read_framed_records_fails_closed_on_e7_count_overflow() -> None:
    tail_e7 = b"\x00" * 12 + struct.pack("<I", 0x20000000) + b"\x00" * 4
    data = bytearray(b"V5_CFV2\x00" + b"\x00" * 24)
    data += b"\x34\x12CATStorageProperty" + b"\x00" * 10 + b"CATUnicodeString"
    data += b"\xa0\x02\x00\x00\x00\x00\x34\x0aCATPrtCont" + b"\x00" * 64
    data += bytes([0xB2, 0x03, 0x34, 1 + len(tail_e7), 1]) + b"\x80" + tail_e7
    data += bytes([0xB2, 0x03, 0x18, 3, 2]) + b"\x81\x81\x04"
    data += bytes([0xB2, 0x03, 0x5F, 1, 3]) + b"\x80"
    data += bytes([0xB2, 0x03, 0x5F, 1, 4]) + b"\x80"
    records = fs.read_framed_records(bytes(data))
    assert 1 in records and 2 not in records


@pytest.mark.parametrize("builder", ["_pole_form", "_spline_surface"])
def test_multiplicities_below_the_degree_are_refused(monkeypatch, builder) -> None:
    lane = (5, (0.0, 1.0), (1, 1), 0, 0)
    monkeypatch.setattr(fs, "_lane", lambda tail, at, by_id: lane)
    # For the surface, two negative lanes multiply to 16 poles that fit this tail.
    tail = b"\x01" + b"\0" * 200 if builder == "_pole_form" else b"\0" * (2 + 24 * 16 + 152)
    assert getattr(fs, builder)(0, tail, False) is None
