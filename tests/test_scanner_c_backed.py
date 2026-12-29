"""Regression and performance tests for C-backed binary scanners.

Covers edge cases required to keep exact parity with the former byte-by-byte
loops in ``catpart.fixtures_assembly`` and ``catpart.byte_map``:

- overlapping rejected 129-byte magic prefixes (cursor advances by +1);
- newline bytes (``0x0A``) inside 129-byte headers (``re.DOTALL``);
- back-to-back adjacent valid 129-byte records (cursor advances by +129);
- structure-pool headers near the ``len(data) - 7`` boundary and ``+7``
  cursor advancement;
- multi-megabyte ``map_document_bytes`` performance regression guard.
"""

from __future__ import annotations

import struct
import time

import catpart.fixtures_assembly as fa
from catpart.byte_map import _best_pool_candidate, map_document_bytes
from fixtures_gen import build_fixture


def _make_129b_record(
    *,
    magic: bytes = fa.RECORD_129B_MAGIC_R20,
    tag: int = 1,
    translation: tuple[float, float, float] = (1.0, 2.0, 3.0),
    row_a: tuple[float, float, float] = (1.0, 0.0, 0.0),
    row_b: tuple[float, float, float] = (0.0, 1.0, 0.0),
) -> bytes:
    """Build a valid 129-byte record accepted by both 129b scanners."""
    rec = bytearray(magic)
    rec += struct.pack("<I", tag)
    rec.append(fa.SEPARATOR_BYTE)
    rec += struct.pack("<3d", *translation)
    rec += struct.pack("<3d", *row_a)
    rec += struct.pack("<3d", *row_b)
    rec += struct.pack("<2d", 1.0, 1.0)
    rec += struct.pack("<4d", 0.0, 0.0, 0.0, 0.0)
    assert len(rec) == 129
    return bytes(rec)


def _make_pool_record(tokens: list[str]) -> bytes:
    chain = b"".join(fa.encode_short_item(t) for t in tokens)
    return fa.encode_structure_pool_record(chain)


def test_overlapping_rejected_129b_magic_prefixes() -> None:
    """A rejected candidate advances by 1 byte, never skipping an overlapping record.

    At offset 0 we place a 3-byte magic prefix (``b5 13 27``). Immediately at
    offset 3 starts a valid 129-byte record whose ``object_id`` (bytes 7..10)
    places ``0x80`` at byte 8 (so offset 0 matches the header regex!) and
    ``0x0A`` at byte 10 (exercising ``re.DOTALL`` for offset 3).
    """
    tag = 0x0A008042  # little-endian: 42 80 00 0a -> byte 8 == 0x80, byte 10 == 0x0a
    valid = _make_129b_record(
        magic=fa.RECORD_129B_MAGIC_R20_ALT,
        tag=tag,
        translation=(10.0, 20.0, 30.0),
    )
    data = fa.RECORD_129B_MAGIC_R20[:3] + valid
    assert data[8] == fa.SEPARATOR_BYTE
    assert data[10] == 0x0A

    transforms = fa.parse_129b_transform_records(data)
    frames = fa.parse_129b_frame_records(data)

    assert len(transforms) == 1
    assert transforms[0]["offset"] == 3
    assert transforms[0]["object_id"] == tag
    assert transforms[0]["translation"] == [10.0, 20.0, 30.0]

    assert len(frames) == 1
    assert frames[0]["offset"] == 3
    assert frames[0]["object_id"] == tag
    assert frames[0]["translation"] == [10.0, 20.0, 30.0]


def test_adjacent_valid_129b_records_and_short_buffer() -> None:
    """Back-to-back valid 129-byte records are both found at offsets 0 and 129."""
    rec1 = _make_129b_record(
        magic=fa.RECORD_129B_MAGIC_R20,
        tag=101,
        translation=(1.0, 0.0, 0.0),
    )
    rec2 = _make_129b_record(
        magic=fa.RECORD_129B_MAGIC_R20_ALT,
        tag=202,
        translation=(0.0, 2.0, 0.0),
    )
    data = rec1 + rec2
    assert len(data) == 258

    transforms = fa.parse_129b_transform_records(data)
    frames = fa.parse_129b_frame_records(data)

    assert [r["offset"] for r in transforms] == [0, 129]
    assert [r["object_id"] for r in transforms] == [101, 202]
    assert [r["offset"] for r in frames] == [0, 129]
    assert [r["object_id"] for r in frames] == [101, 202]

    # Truncated by 1 byte: second record is out of bounds; single 128-byte buffer yields none.
    assert [r["offset"] for r in fa.parse_129b_transform_records(data[:-1])] == [0]
    assert [r["offset"] for r in fa.parse_129b_frame_records(data[:-1])] == [0]
    assert fa.parse_129b_transform_records(rec1[:-1]) == []
    assert fa.parse_129b_frame_records(rec1[:-1]) == []


def test_pool_headers_near_end_boundary_and_helper_parity() -> None:
    """Pool headers near len(data) - 7 obey exact bounds and helper parity."""
    header = fa.FRAME_MARK + bytes([fa.FRAME_TAG_POOL])

    # Buffers too short or with header at/after len(data) - 7 must not crash or match.
    for buf in (
        b"",
        header,
        header + b"\x06\x00\x00\x00",  # len == 7 (header at len - 7)
        b"\x00\x00" + header + b"\x06\x00\x00\x00",  # header at len - 7
        header + b"\x06\x00\x00\x00\x00",  # len == 8 (header at len - 8)
    ):
        assert fa.scan_structure_pool(buf) is None
        assert _best_pool_candidate(buf) is None

    # Valid pool followed by trailing headers right at len - 8 and len - 7.
    pool = _make_pool_record(["ASMPRODUCT", "_Component", "PartA", "_Position"])
    for suffix in (
        header + b"\x06\x00\x00\x00",  # trailing header at len - 7
        header + b"\x06\x00\x00\x00\x00",  # trailing header at len - 8
    ):
        buf = b"\x00\x00\x00\x00" + pool + suffix
        scanned = fa.scan_structure_pool(buf)
        candidate = _best_pool_candidate(buf)
        assert scanned is not None
        assert candidate is not None
        tok_count, item_count, texts = scanned
        c_tokens, c_items, c_start, c_end, c_spans = candidate
        assert (tok_count, item_count) == (c_tokens, c_items)
        assert c_start == 4
        assert c_end == 4 + len(pool)
        assert [payload.decode("utf-8") for _, _, payload in c_spans] == texts


def test_pool_cursor_advances_by_seven_on_header_match() -> None:
    """A header match advances the cursor by 7 bytes, matching the legacy loop."""
    header = fa.FRAME_MARK + bytes([fa.FRAME_TAG_POOL])
    pool = _make_pool_record(["ASMPRODUCT", "_Component", "_Position"])
    # Place a fake 3-byte header at offset 0 so the real pool starts at offset 3
    # (inside the 7-byte skip window of offset 0). The +7 advancement skips offset 3.
    embedded_within_7 = header + pool
    assert fa.scan_structure_pool(embedded_within_7) is None
    assert _best_pool_candidate(embedded_within_7) is None

    # Starting the real pool at offset 7 (exact boundary after +7) IS found.
    at_offset_7 = header + b"\x00\x00\x00\x00" + pool
    scanned = fa.scan_structure_pool(at_offset_7)
    candidate = _best_pool_candidate(at_offset_7)
    assert scanned is not None
    assert candidate is not None
    assert candidate[2] == 7


def test_multi_megabyte_scan_performance_regression() -> None:
    """2 MB document mapping stays well below the byte-by-byte baseline (~1.7 s)."""
    base = build_fixture("part", seed=1, variant="geometry")
    target = 2 * 1024 * 1024
    buf = base + b"\x00" * max(0, target - len(base))

    t0 = time.perf_counter()
    doc = map_document_bytes(buf)
    elapsed = time.perf_counter() - t0

    assert doc.is_exact()
    assert doc.size == len(buf)
    # Byte-by-byte scanning takes ~1.7-1.8 s on 2 MB; C-backed search is <0.1 s.
    assert elapsed < 0.5, f"map_document_bytes(2 MB) took {elapsed:.3f}s (expected < 0.5s)"
