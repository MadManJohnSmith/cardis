"""Length-framed CATPrtCont B-rep adapter tests (#1203 / 8497f19a04c4)."""

from __future__ import annotations

import struct
from pathlib import Path

from catpart.fitness.runner import L2_PASS, _score_export
from catpart.geometry import build_export, e5_planar, early_brep, framed_brep
from catpart.schema import load_schema
from catpart.schema.validate import validate

import fixtures_gen
from test_e5_planar import _cube_part

#: Inverse class map: E5 class -> framed CATPrtCont class.
E5_TO_FRAMED: dict[int, int] = {
    e5_planar.LINK: framed_brep.FRAMED_LINK,
    e5_planar.BODY: framed_brep.FRAMED_BODY,
    e5_planar.FACE: framed_brep.FRAMED_FACE,
    e5_planar.LOOP: framed_brep.FRAMED_LOOP,
    e5_planar.EDGE_USE: framed_brep.FRAMED_EDGE,
    e5_planar.PARAMETER: framed_brep.FRAMED_PARAMETER,
    e5_planar.PCURVE: framed_brep.FRAMED_LINE,
    e5_planar.ARC_PCURVE: framed_brep.FRAMED_ARC,
    e5_planar.ELLIPSE_PCURVE: framed_brep.FRAMED_ELLIPSE,
    e5_planar.CURVE: 0x23,
    e5_planar.CIRCLE_CURVE: 0x23,
    e5_planar.PLANE: framed_brep.FRAMED_PLANE,
    e5_planar.CYLINDER: framed_brep.FRAMED_CYLINDER,
    e5_planar.CONE: 0x29,
    e5_planar.SPHERE: 0x2A,
    e5_planar.TORUS: 0x2B,
    e5_planar.EXTRUSION: 0x2C,
    e5_planar.FILLET: framed_brep.FRAMED_FILLET,
}


def framed_record(
    rid: int,
    cls: int,
    payload: bytes,
    *,
    flag: int = 0x03,
    width: int | None = None,
    use_a_family: bool = False,
) -> bytes:
    """Encode one A-family (u32 len) or B-family (u8 len) length-framed record."""
    if width is None:
        if rid < 0x100:
            width = 1
        elif rid < 0x10000:
            width = 2
        elif rid < 0x1000000:
            width = 3
        else:
            width = 4
    tok = rid.to_bytes(width, "little")
    if use_a_family or len(payload) > 0xFF:
        header = bytes([framed_brep.A_FAMILY_BASE + width, flag, cls])
        return header + struct.pack("<I", len(payload)) + tok + payload
    header = bytes([framed_brep.B_FAMILY_BASE + width, flag, cls, len(payload)])
    return header + tok + payload


def _wrap_catprtcont(framed_stream: bytes) -> bytes:
    """Wrap a framed B-rep byte stream inside a synthetic CATPart's CATPrtCont block."""
    payload = (
        fixtures_gen.storage_property_block(b"CATPrtCont", b"CATContainer")
        + b"\x00" * 32
        + framed_stream
        + b"\x00" * 32
    )
    return fixtures_gen.build_catpart(
        header_dword=0x0000_0100,
        payload=payload,
        pad_before_table=0x600,
    )


def framed_cube_stream(*, id_offset: int = 0) -> bytes:
    """Convert ``test_e5_planar._cube_part`` into A/B-family length-framed records."""
    records = e5_planar._record_index(_cube_part())
    out = bytearray()
    used: set[int] = set()
    for rid, (cls, payload) in records.items():
        # Re-encode refs with optional id_offset to exercise multi-byte ref tokens
        count = payload[0] - 0x80
        refs, pos = [], 1
        for _ in range(count):
            val, pos = e5_planar._reference_token(payload, pos)
            refs.append(val + id_offset)
            used.add(val)
        tail = payload[pos:]
        fcls = E5_TO_FRAMED.get(cls, cls)
        if fcls == framed_brep.FRAMED_PARAMETER and len(tail) >= 4:
            # Framed parameter tail starts with compact count token instead of u32le
            n_params = struct.unpack_from("<I", tail, 0)[0]
            tail = framed_brep._compact(n_params) + tail[4:]
        reencoded = framed_brep._compact(len(refs)) + b"".join(
            framed_brep._compact(r) for r in refs
        ) + tail
        out.extend(framed_record(rid + id_offset, fcls, reencoded))
    # The synthetic E5 cube omits vertex records; framed chains carry them all.
    for rid in sorted(used - records.keys()):
        out.extend(framed_record(rid + id_offset, 0x5D, b"\x80"))
    return bytes(out)


def framed_cube_catpart(*, id_offset: int = 0) -> bytes:
    return _wrap_catprtcont(framed_cube_stream(id_offset=id_offset))


def test_framed_cube_frames_and_decodes():
    part_bytes = framed_cube_catpart()
    assert e5_planar.decode(part_bytes) is None
    assert early_brep.decode(part_bytes) is None

    framed = framed_brep.frame_records(part_bytes)
    assert framed is not None
    assert any(cls == e5_planar.BODY for cls, _ in framed.values())

    decoded = framed_brep.decode(part_bytes)
    assert decoded is not None
    assert len(decoded.triangles) == 12
    assert len(decoded.vertices) == 8


def test_framed_cube_export_passes_l2_and_schema(tmp_path: Path):
    part = tmp_path / "framed_cube.CATPart"
    part.write_bytes(framed_cube_catpart())

    summary = build_export(part, tmp_path / "framed_cube.ply")
    validate(summary, load_schema("export-summary-v1"))
    assert summary["triangle_count"] == 12
    assert summary["vertex_count"] == 8
    assert summary["mesh"]["closed"] is True
    assert summary["mesh"]["manifold"] is True
    assert summary["mesh"]["oriented"] is True
    assert _score_export(summary)["status"] == L2_PASS


def test_framed_brep_seven_reference_token_forms():
    """All seven E5 bitmask reference token forms (including 0x20 and 0x28) decode."""
    payload = bytes(
        [
            0x88,  # 8 refs
            0x85,  # 5
            0x08, 0x90,  # 0x90
            0x10, 0x02,  # 0x0200
            0x18, 0x34, 0x12,  # 0x1234
            0x20, 0x03,  # 0x030000
            0x28, 0x07, 0x04,  # 0x040007
            0x30, 0x05, 0x06,  # 0x060500
            0x38, 0x01, 0x02, 0x03,  # 0x030201
        ]
    )
    parsed = framed_brep._read_references(payload)
    assert parsed == (
        [5, 0x90, 0x0200, 0x1234, 0x030000, 0x040007, 0x060500, 0x030201],
        len(payload),
    )

    # Round-trip a cube with 3-byte IDs (> 65535) using A/B width-3 tokens
    decoded = framed_brep.decode(framed_cube_catpart(id_offset=70_000))
    assert decoded is not None
    assert len(decoded.triangles) == 12


def test_framed_brep_compact_tails():
    """Compact line (kind 1/2) and cylinder axis-mask tails expand cleanly."""
    # Line kind=1 (fixed u=5.0, v in [1.0, 9.0])
    line1 = bytes([(1 << 2) | 1]) + struct.pack("<3d", 5.0, 1.0, 9.0)
    assert framed_brep._translate_line_tail(line1) == struct.pack(
        "<6d", 5.0, 0.0, 0.0, 1.0, 1.0, 9.0
    )
    # Line kind=2 (fixed v=3.0, u in [0.0, 4.0])
    line2 = bytes([(2 << 2) | 1]) + struct.pack("<3d", 3.0, 0.0, 4.0)
    assert framed_brep._translate_line_tail(line2) == struct.pack(
        "<6d", 0.0, 3.0, 1.0, 0.0, 0.0, 4.0
    )
    # Compact cylinder tail with axis mask (x=(1,0,0), y=(0,1,0) -> absent=0b110110=0x36)
    origin = struct.pack("<3d", 0.0, 0.0, 0.0)
    absent = 0b101110  # only bit0 (x.x) and bit4 (y.y) present -> 2 axis doubles + 5 (r + 4 limits)
    cyl_tail = (
        origin
        + bytes([absent])
        + struct.pack("<7d", 1.0, 1.0, 5.0, 0.0, 6.28, 0.0, 10.0)
        + bytes([0b011])  # z = (0, 0, 1) -> only bit2 present
        + struct.pack("<d", 1.0)
    )
    expanded = framed_brep._translate_cylinder_tail(cyl_tail)
    assert expanded is not None
    assert len(expanded) == 128


def test_framed_brep_malformed_inputs_fail_closed():
    valid = framed_cube_stream()

    # 1. Repeated record ID (200 is the LINK record in valid)
    dup = framed_record(200, framed_brep.FRAMED_PLANE, b"\x80" + b"\x00" * 72) + valid
    assert framed_brep.frame_records(_wrap_catprtcont(dup)) is None

    # 2. Dangling reference in a topology record
    dangling = valid + framed_record(
        999, framed_brep.FRAMED_FACE, framed_brep._compact(1) + framed_brep._compact(88888) + b"\x01\x00"
    )
    assert framed_brep.frame_records(_wrap_catprtcont(dangling)) is None

    # 3. Record ID >= MAX_ID (1 << 24)
    huge_id = framed_record(1 << 24, framed_brep.FRAMED_BODY, b"\x80\x80", width=4) + valid
    assert framed_brep.frame_records(_wrap_catprtcont(huge_id)) is None

    # 4. No body record (unbounded reference plane only)
    ref_plane_only = (
        framed_record(1, framed_brep.FRAMED_PLANE, b"\x80" + struct.pack("<9d", 0, 0, 0, 1, 0, 0, 0, 1, 0))
        + framed_record(2, framed_brep.FRAMED_FACE, b"\x81\x81\x01\x00")
        + framed_record(3, framed_brep.FRAMED_LINK, b"\x81\x82")
    )
    assert framed_brep.decode(_wrap_catprtcont(ref_plane_only)) is None
