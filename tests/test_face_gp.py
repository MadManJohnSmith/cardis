"""Corpus-free tests for the CATSurfacicRep face mesh (#1119)."""

from __future__ import annotations

import struct

import pytest

from catpart.geometry import ExportError, build_export, face_gp

import fixtures_gen


def f32le(*values):
    return b"".join(struct.pack("<f", v) for v in values)


def declared_array(points, faces=1, sag=0.2):
    floats = [v for p in points for v in p]
    return (
        struct.pack("<I", len(floats))
        + struct.pack("<I", faces)
        + struct.pack("<I", 0)
        + struct.pack("<f", sag)
        + f32le(*floats)
    )


def sub_record(
    tris=(),
    strips=(),
    fans=(),
    kind=3,
    flag=0x51,
    dangling=True,
    normal=(0, 0, 32767),
):
    header = struct.pack("<4I", kind, len(tris), len(strips), len(fans))
    body = b""
    for tri in tris:
        body += b"".join(struct.pack(">H", 3 * v) for v in tri)
    for loops in (strips, fans):
        body += b"".join(struct.pack(">H", len(values)) for values in loops)
        body += b"".join(struct.pack(">H", v) for values in loops for v in values)
    if flag == 0x51:
        between = bytes([4]) + struct.pack("<3h", *normal)
    else:
        between = bytes([0])
    attr = b"\x30\x04\x04\xff\xff\xd2\xd2\xd2"
    tail = (b"\x00" + attr) if dangling else b""
    return (
        bytes([flag])
        + b"\x11" * 48
        + header
        + between
        + body
        + tail
    )


def counter_table_record(tris=(), strips=(), fans=(), dangling=True):
    return sub_record(
        tris=tris, strips=strips, fans=fans,
        kind=0, flag=0x50, dangling=dangling,
    )


def face_gp_span(points, *subs):
    prefix = struct.pack("<I", 14) + b"CATSurfacicRep"
    pad = b"\x00" * (63 - len(prefix))
    return (
        struct.pack("<I", 14)
        + b"CATSurfacicRep"
        + pad
        + declared_array(points, faces=len(subs) if subs else 1)
        + b"\x00" + struct.pack("<I", 0)
        + b"".join(subs)
        + struct.pack("<I", 11)
        + b"CAT3DBagRep"
    )


TWELVE_POINTS = [(10.0 * i, 5.0 * (i % 3), 2.0 + i) for i in range(12)]


def part(body):
    block = fixtures_gen.storage_property_block(b"CATPrtCont", b"CATContainer")
    return block + b"\x00" * 64 + body


def test_class_record_spans_frame_both_names():
    body = (
        struct.pack("<I", 11) + b"CAT3DBagRep"
        + struct.pack("<I", 14) + b"CATSurfacicRep"
        + b"\x00" * 45 + declared_array(TWELVE_POINTS)
        + b"\x00" + struct.pack("<I", 0)
        + struct.pack("<I", 11) + b"CAT3DBagRep"
    )
    spans = face_gp._class_record_spans(body)
    assert [n for _, _, n in spans] == ["CAT3DBagRep", "CATSurfacicRep", "CAT3DBagRep"]


def test_declared_array_starts_one_word_after_the_count():
    body = face_gp_span(TWELVE_POINTS, sub_record(tris=[(0, 1, 2), (2, 3, 4)]))
    start = body.find(b"CATSurfacicRep") - 4
    # find count at start+63
    cnt = struct.unpack_from("<I", body, start + 63)[0]
    assert cnt == 3 * 12
    pts = struct.unpack_from("<3f", body, start + 63 + 16)
    assert pts == (0.0, 0.0, 2.0)


def test_array_envelope_refuses_junk():
    for pts in ([(1e-40 * i, 2e-40 * i, 3e-40 * i) for i in range(12)],
                [(1e6 + i, 0.0, 0.0) for i in range(12)]):
        body = face_gp_span(pts, sub_record(tris=[(0, 1, 2), (2, 3, 4)]))
        assert face_gp.scan_part(body) is None


def test_decode_reads_triangles_strips_and_fans():
    built = sub_record(
        tris=[(0, 1, 2)],
        strips=[(0, 3, 6, 9)],
        fans=[(0, 6, 9, 12)],
    )
    decoded = face_gp.decode_sub_record(built, 0, len(built))
    assert decoded.kind == 3
    assert (decoded.n_tris, decoded.n_strips, decoded.n_fans) == (1, 1, 1)
    assert decoded.closed_exact
    assert decoded.triangles == (
        (0, 1, 2),
        (0, 1, 2),
        (2, 1, 3),
        (0, 2, 3),
        (0, 3, 4),
    )


def test_closure_is_byte_exact():
    exact = sub_record(tris=[(0, 1, 2), (2, 3, 4)])
    assert face_gp.decode_sub_record(exact, 0, len(exact)).closed_exact
    open_ended = sub_record(tris=[(0, 1, 2), (2, 3, 4)]) + b"\x00"
    assert not face_gp.decode_sub_record(open_ended, 0, len(open_ended)).closed_exact


def test_strict_gate_axes():
    n = len(TWELVE_POINTS)
    built = sub_record(tris=[(0, 1, 2), (2, 3, 4)])
    good = face_gp.decode_sub_record(built, 0, len(built))
    assert face_gp._gate_sub_record(good, n)

    bad = sub_record(tris=[(1, 1, 4)])
    sub = face_gp.decode_sub_record(bad, 0, len(bad))
    assert not face_gp._gate_sub_record(sub, n)

    bad = sub_record(tris=[(0, 1, 20)])
    sub = face_gp.decode_sub_record(bad, 0, len(bad))
    assert not face_gp._gate_sub_record(sub, n)

    # index off 3-multiple
    built = sub_record(tris=[(0, 1, 2)])
    raw = bytearray(built)
    at = built.rfind(struct.pack(">H", 6))
    raw[at:at + 2] = struct.pack(">H", 7)
    sub = face_gp.decode_sub_record(bytes(raw), 0, len(raw))
    assert not face_gp._gate_sub_record(sub, n)

    over = sub_record(tris=[(0, 1, 2), (2, 0, 3), (0, 2, 4)])
    sub = face_gp.decode_sub_record(over, 0, len(over))
    assert not face_gp._gate_sub_record(sub, n)


def test_assembly_dedup_keeps_the_first_winding():
    first = [(0, 1, 2), (2, 3, 4)]
    second = [(2, 1, 0), (2, 3, 4)]
    folded, dropped, refused = face_gp._assemble([first, second])
    assert dropped == 2
    assert refused == 0
    assert folded == first


def test_assembly_guard_refuses_whole_members():
    first = [(0, 1, 2), (2, 3, 0), (0, 3, 5)]
    second = [(0, 3, 4)]
    folded, dropped, refused = face_gp._assemble([first, second])
    assert (folded, dropped, refused) == (first, 0, 1)


def test_scan_folds_the_span_and_offsets_the_second():
    points_b = [(100.0 + i, 1.0 * i, 2.0) for i in range(12)]
    body = (
        struct.pack("<I", 14) + b"CATSurfacicRep"
        + b"\x00" * 45 + declared_array(TWELVE_POINTS)
        + b"\x00" + struct.pack("<I", 0)
        + sub_record(tris=[(0, 1, 2), (2, 3, 4)])
        + struct.pack("<I", 14) + b"CATSurfacicRep"
        + b"\x00" * 45 + declared_array(points_b)
        + b"\x00" + struct.pack("<I", 0)
        + sub_record(tris=[(0, 1, 2)])
        + struct.pack("<I", 11) + b"CAT3DBagRep"
    )
    scan = face_gp.scan_part(body)
    assert scan is not None
    assert scan.records == 2
    assert scan.triangles == ((0, 1, 2), (2, 3, 4), (12, 13, 14))
    assert len(scan.vertices) == 24


def test_export_route_fires_with_the_source_label(tmp_path):
    body = part(face_gp_span(TWELVE_POINTS, sub_record(tris=[(0, 1, 2), (2, 3, 4)])))
    path = tmp_path / "facegp.CATPart"
    path.write_bytes(body)
    summary = build_export(path, tmp_path / "facegp.ply")
    assert summary["triangle_count"] == 2
    assert summary["vertex_count"] == 12
    block = summary["bagrep_face_gp"]
    assert block["source"] == face_gp.SOURCE
    assert block["records"] == 1
    assert block["sub_records_gated"] == 1
    assert summary["mesh"]["manifold"]
    assert summary["degenerate_triangle_count"] == 0


def test_export_falls_through_to_display_without_a_clean_array(tmp_path):
    junk = [(1e-40 * i, 2e-40 * i, 3e-40 * i) for i in range(12)]
    body = part(face_gp_span(junk, sub_record(tris=[(0, 1, 2), (2, 3, 4)])))
    path = tmp_path / "junk.CATPart"
    path.write_bytes(body)
    with pytest.raises(ExportError) as excinfo:
        build_export(path, tmp_path / "junk.ply")
    assert excinfo.value.error_class == "missing-geometry-store"


def test_grid_route_keeps_its_priority(tmp_path):
    body = fixtures_gen.build_fixture("part", seed=0, variant="geometry-point-grid")
    path = tmp_path / "both.CATPart"
    path.write_bytes(body + face_gp_span(TWELVE_POINTS, sub_record(tris=[(0, 1, 2)])))
    summary = build_export(path, tmp_path / "both.ply")
    assert "grid_meshing" in summary
    assert "bagrep_face_gp" not in summary


def test_route_never_raises_on_a_truncated_pattern(tmp_path):
    body = part(face_gp_span(TWELVE_POINTS, sub_record(tris=[(0, 1, 2)])))
    path = tmp_path / "trunc.CATPart"
    path.write_bytes(body[:-40])
    with pytest.raises(ExportError) as excinfo:
        build_export(path, tmp_path / "trunc.ply")
    assert excinfo.value.error_class == "missing-geometry-store"


def test_counter_table_law_reads_triangles_and_the_count_table():
    built = counter_table_record(
        tris=[(0, 1, 2)],
        strips=[(0, 3, 6, 9)],
        fans=[(0, 6, 9, 12)],
    )
    decoded = face_gp.decode_sub_record(built, 0, len(built))
    assert decoded.flag == face_gp.FLAG_COUNTER_TABLE
    assert decoded.kind == face_gp.KIND_COUNTER_TABLE
    assert (decoded.n_tris, decoded.n_strips, decoded.n_fans) == (1, 1, 1)
    assert decoded.closed_exact
    assert decoded.triangles == (
        (0, 1, 2),
        (0, 1, 2),
        (2, 1, 3),
        (0, 2, 3),
        (0, 3, 4),
    )


def test_counter_table_gate_is_the_strict_gate_at_kind_0():
    n = len(TWELVE_POINTS)
    built = counter_table_record(tris=[(0, 1, 2), (2, 3, 4)])
    good = face_gp.decode_sub_record(built, 0, len(built))
    assert face_gp._gate_sub_record(good, n)

    wrong = bytearray(counter_table_record(tris=[(0, 1, 2)]))
    # flip kind
    import struct as _s
    at = bytes(wrong).find(_s.pack("<I", face_gp.KIND_COUNTER_TABLE))
    wrong[at:at + 4] = _s.pack("<I", 3)
    sub = face_gp.decode_sub_record(bytes(wrong), 0, len(wrong))
    assert not face_gp._gate_sub_record(sub, n)

    oob = counter_table_record(tris=[(0, 1, 20)])
    sub = face_gp.decode_sub_record(oob, 0, len(oob))
    assert not face_gp._gate_sub_record(sub, n)

    loose = counter_table_record(tris=[(0, 1, 2)])
    sub = face_gp.decode_sub_record(loose + b"\x00", 0, len(loose) + 1)
    assert not sub.closed_exact
    assert not face_gp._gate_sub_record(sub, n)


def test_counter_table_folds_into_the_span_scan():
    body = face_gp_span(
        TWELVE_POINTS,
        counter_table_record(tris=[(0, 1, 2)], strips=[(6, 9, 12, 15)]),
        sub_record(tris=[(0, 1, 2), (2, 3, 4)]),
    )
    scan = face_gp.scan_part(body)
    assert scan is not None
    assert scan.records == 1
    assert scan.sub_records == 2
    assert scan.sub_records_gated == 2
    assert scan.sub_records_counter == 1
    assert scan.sub_records_counter_gated == 1
    assert scan.triangles == ((0, 1, 2), (2, 3, 4), (4, 3, 5))
    assert scan.dedup_dropped == 2


def test_an_interleaved_counter_table_ends_the_face_gp_record():
    body = face_gp_span(
        TWELVE_POINTS,
        sub_record(tris=[(0, 1, 2), (2, 3, 4)]),
        counter_table_record(strips=[(9, 12, 15)]),
    )
    scan = face_gp.scan_part(body)
    assert scan is not None
    assert scan.sub_records == 2
    assert scan.sub_records_gated == 2
    assert scan.triangles == ((0, 1, 2), (2, 3, 4), (3, 4, 5))


# W13 tests adapted: no _subrecord_positions; check scan returns None
def test_a_flag_52_sibling_is_not_a_sub_record():
    stray = bytes([0x52]) + b"\x11" * 48 + b"\x00" * 40
    body = face_gp_span(TWELVE_POINTS, stray)
    assert face_gp.scan_part(body) is None


def test_a_native_color_header_is_a_valid_sub_record():
    gray = sub_record(tris=[(0, 1, 2)])
    assert gray.endswith(b"\xd2\xd2\xd2")
    scan = face_gp.scan_part(face_gp_span(TWELVE_POINTS, gray[:-3] + b"\x10\x20\x30"))
    assert scan is not None
    assert scan.triangles == ((0, 1, 2),)
    assert [meta["rgb"] for meta in scan.face_meta.values()] == [(0x30, 0x20, 0x10)]


def test_shifted_coordinates_fail_on_old_code():
    # A test that would fail on the old (shifted) layout: points start
    # at count+16 now; the first point must equal the declared coordinate.
    body = face_gp_span(TWELVE_POINTS, sub_record(tris=[(0, 1, 2)]))
    scan = face_gp.scan_part(body)
    assert scan is not None
    assert scan.vertices[0] == TWELVE_POINTS[0]


def test_non_unit_normal_refuses_the_record():
    unit = sub_record(tris=[(0, 1, 2)], normal=(0, 32767, 0))
    assert face_gp._gate_sub_record(face_gp.decode_sub_record(unit, 0, len(unit)), 12)
    short = sub_record(tris=[(0, 1, 2)], normal=(0, 10240, 0))
    assert not face_gp._gate_sub_record(face_gp.decode_sub_record(short, 0, len(short)), 12)


# The records are chained from the end of the points: nothing in the span is
# searched for, so none of the byte runs below may open, split or close one.
GRAPHIC = b"\x30\x04\x04\xff\xff\xff\xd2\xd2"


def test_a_record_that_does_not_close_ends_the_chain_and_is_reported(tmp_path):
    broken = bytearray(sub_record(tris=[(2, 3, 4)]))
    broken[-8] = 0
    body = face_gp_span(
        TWELVE_POINTS,
        sub_record(tris=[(0, 1, 2)]),
        bytes(broken),
        sub_record(tris=[(4, 5, 6)]),
    )
    path = tmp_path / "partial.CATPart"
    path.write_bytes(part(body))
    summary = build_export(path, tmp_path / "partial.ply")
    block = summary["bagrep_face_gp"]
    assert (block["declared_faces"], block["sub_records"], block["sub_records_gated"]) == (3, 1, 1)
    assert summary["triangle_count"] == 1
    assert summary["quality"]["status"] == "partial"
    assert summary["quality"]["declined"] == {"route-records-refused": 2}


def test_every_cut_and_every_wild_count_refuses_without_an_error():
    good = sub_record(tris=[(0, 1, 2)])
    body = face_gp_span(TWELVE_POINTS, good)[: -4 - len(b"CAT3DBagRep")]
    assert face_gp.scan_part(body) is not None
    assert all(face_gp.scan_part(body[:cut]) is None for cut in range(len(body)))
    for counts in ((0, 1 << 31, 1 << 31), (0xFFFFFFFF, 0, 0), (0, 0xFFFFFFFF, 0)):
        raw = bytearray(good)
        struct.pack_into("<3I", raw, face_gp.HEADER_AT + 4, *counts)
        assert face_gp.scan_part(face_gp_span(TWELVE_POINTS, bytes(raw))) is None


def test_a_flag_01_chain_terminator_is_not_a_sub_record():
    stray = b"\x01" + sub_record(tris=[(0, 1, 2)])[1:]
    assert face_gp.scan_part(face_gp_span(TWELVE_POINTS, stray)) is None


def test_a_prefix_sibling_30_04_05_is_not_the_family_signature():
    record = sub_record(tris=[(0, 1, 2)])
    sibling = b"\x30\x04\x05\xff\xff\xff\xd2\xd2\x51"
    inside = record[:1] + sibling + record[1 + len(sibling):]
    scan = face_gp.scan_part(face_gp_span(TWELVE_POINTS, inside))
    assert scan is not None
    assert (scan.sub_records, scan.triangles) == (1, ((0, 1, 2),))


def test_the_chain_filler_never_gates_or_splits_a_record():
    record = sub_record(tris=[(0, 1, 2)])
    filler = (GRAPHIC + b"\x51") * 4
    inside = record[:1] + filler + record[1 + len(filler):]
    scan = face_gp.scan_part(face_gp_span(TWELVE_POINTS, inside))
    assert scan is not None
    assert (scan.sub_records, scan.triangles) == (1, ((0, 1, 2),))
    assert face_gp.scan_part(face_gp_span(TWELVE_POINTS, filler * 4)) is None


def test_a_strip_count_that_overruns_the_span_refuses_the_record():
    record = bytearray(sub_record(strips=[(0, 3, 6)]))
    count_at = face_gp.STREAM_AT_FACEGP
    assert record[count_at : count_at + 2] == struct.pack(">H", 3)
    record[count_at : count_at + 2] = struct.pack(">H", 999)
    sub = face_gp.decode_sub_record(bytes(record), 0, len(record))
    assert sub.n_strips == 1
    assert not sub.closed_exact
    assert not face_gp._gate_sub_record(sub, 12)
    assert face_gp.scan_part(face_gp_span(TWELVE_POINTS, bytes(record))) is None


def test_a_trailing_bytes_record_never_closes():
    record = sub_record(tris=[(0, 1, 2)])
    trailing = record[:-9] + b"\x00\x27\x00\x33" + record[-9:]
    sub = face_gp.decode_sub_record(trailing, 0, len(trailing))
    assert sub.triangles == ((0, 1, 2),)
    assert not sub.closed_exact
    assert not face_gp._gate_sub_record(sub, 12)
    assert face_gp.scan_part(face_gp_span(TWELVE_POINTS, trailing)) is None


def test_an_edge_record_with_inline_points_never_gates():
    # An edge record has float triples where a face record has its counts.
    edge = (
        bytes([face_gp.FLAG_FACE_GP])
        + struct.pack("<I", 0x6AB)
        + struct.pack("<H", 2)
        + b"32"
        + struct.pack("<9f", -50.0, -50.0, 10.0, 60.0, 0.0, 10.0, -50.0, -50.0, 10.0)
        + b"\x00\x03\x00\x01\x00\xff\x04\x00\x00\x01\x80\x00\x00\x04DE@A\x00"
    )
    sub = face_gp.decode_sub_record(edge, 0, len(edge))
    assert not sub.closed_exact
    assert face_gp.scan_part(face_gp_span(TWELVE_POINTS, edge)) is None
