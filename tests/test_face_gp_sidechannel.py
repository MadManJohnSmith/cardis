"""The face-gp side channel (cp-02): per-triangle face ids and metadata."""

from __future__ import annotations

import struct

from catpart.geometry import face_gp
from catpart.geometry.export import _export_data, export_mesh_with_faces

import fixtures_gen

POINTS = [(10.0 * i, 5.0 * (i % 3), 2.0 + i) for i in range(12)]


def _declared_array(points):
    floats = [v for p in points for v in p]
    return (
        struct.pack("<I", len(floats))
        + struct.pack("<I", 3)
        + struct.pack("<I", 0)
        + struct.pack("<f", 0.2)
        + b"".join(struct.pack("<f", v) for v in floats)
    )


def _sub(flag, tris, rgb, kind=None):
    if kind is None:
        kind = 3 if flag == face_gp.FLAG_FACE_GP else 0
    header = struct.pack("<4I", kind, len(tris), 0, 0)
    body = b""
    for tri in tris:
        body += b"".join(struct.pack(">H", 3 * v) for v in tri)
    if flag == face_gp.FLAG_FACE_GP:
        between = bytes([4]) + struct.pack("<3h", 0, 0, 32767)
    else:
        between = bytes([0])
    red, green, blue = rgb
    attr = bytes([0x30, 0, 0, 0xff, 0xff, blue, green, red])
    if flag == face_gp.FLAG_FACE_GP:
        attr = bytes([0x30, 0, 0, 0xff, 0xff, blue, green, red])
    return (
        bytes([flag])
        + b"\x11" * 48
        + header
        + between
        + body
        + b"\x00"
        + attr
    )


def _span(*subs):
    prefix = struct.pack("<I", 14) + b"CATSurfacicRep"
    pad = b"\x00" * (63 - len(prefix))
    return (
        struct.pack("<I", 14)
        + b"CATSurfacicRep"
        + pad
        + _declared_array(POINTS)
        + b"\x00" + struct.pack("<I", 0)
        + b"".join(subs)
        + struct.pack("<I", 11)
        + b"CAT3DBagRep"
    )


A_COLOR = (0x30, 0x20, 0x10)
B_COLOR = (0x60, 0x50, 0x40)
C_COLOR = (0x90, 0x80, 0x70)


def _fixture():
    first = _sub(face_gp.FLAG_FACE_GP, [(0, 1, 2), (2, 3, 4)], A_COLOR)
    second = _sub(face_gp.FLAG_COUNTER_TABLE, [(2, 1, 0), (5, 6, 7)], B_COLOR, kind=0)
    third = _sub(face_gp.FLAG_FACE_GP, [(0, 1, 8), (0, 1, 9)], C_COLOR)
    body = _span(first, second, third)
    prefix = fixtures_gen.storage_property_block(b"CATPrtCont", b"CATContainer") + b"\x00" * 64
    return prefix + body, body, (first, second, third), len(prefix)


def test_tracked_export_is_bit_identical():
    data, _body, _subs, _prefix = _fixture()
    baseline = _export_data(data)
    tracked = _export_data(data, track_faces=True)
    assert tracked[:3] == baseline
    summary, vertices, triangles, _track = tracked
    assert summary["bagrep_face_gp"]["records"] == 1
    assert vertices and triangles


def test_face_groups_are_records_with_marker_offset_and_rgb():
    data, body, subs, prefix = _fixture()
    _summary, _vertices, _triangles, groups = export_mesh_with_faces(data)
    assert groups
    assert {g.provenance for g in groups} == {"record"}
    assert all(g.source_marker in {"0x51", "0x50"} for g in groups)
    assert {g.source_marker for g in groups} == {"0x51", "0x50"}

    offsets = {prefix + body.find(sub): color for sub, color in zip(subs, (A_COLOR, B_COLOR, C_COLOR))}
    for group in groups:
        assert group.source_offset in offsets
        assert group.rgb == offsets[group.source_offset]


def test_dedup_and_guard_keep_the_side_channel_aligned():
    data, body, subs, prefix = _fixture()
    scan = face_gp.scan_part(data)
    assert scan is not None
    assert scan.dedup_dropped == 1
    assert scan.guard_refused == 1
    assert len(scan.tri_face_ids) == len(scan.triangles) == 3
    assert scan.tri_face_ids == (0, 0, 1)
    assert set(scan.face_meta) == {0, 1}
    assert scan.face_meta[0]["source_marker"] == "0x51"
    assert scan.face_meta[1]["source_marker"] == "0x50"
    assert scan.face_meta[0]["rgb"] == A_COLOR
    assert scan.face_meta[1]["rgb"] == B_COLOR
    assert scan.face_meta[0]["source_offset"] == prefix + body.find(subs[0])
    assert scan.face_meta[1]["source_offset"] == prefix + body.find(subs[1])
