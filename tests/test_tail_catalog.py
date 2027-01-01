"""Lossless tail-catalog parse (N-521, #890): ``catpart.tail_catalog``.

The tails are assembled by hand from the layouts of tail-catalog.md 2.2-2.3
(the corpus never reaches CI); the Dev measurement is dyn-830, whose note
table the last test re-derives from the committed CSV.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from catpart import rewrite, tail_catalog
from fixtures_gen import extent_catalog

ROOT = Path(__file__).resolve().parents[1]
CB0001 = b"CATIA_V5 CB0001\x00"
TS = bytes.fromhex("44a61e3001dc9e72")


def name_field(text: str, marker: int | None = None) -> bytes:
    body = text.encode("utf-16-le") + b"\x00\x00"
    if marker is not None:
        body = marker.to_bytes(2, "little") + body
    return len(body).to_bytes(2, "little") + body


def hdr84(seq: int, space: int, y: int, size: int = 84) -> bytearray:
    raw = bytearray(84)
    raw[2] = 0x6A
    raw[6:8] = seq.to_bytes(2, "little")
    raw[8:12] = space.to_bytes(4, "little")
    raw[12] = space
    raw[13:17] = y.to_bytes(4, "big")
    raw[21:29] = TS
    raw[48] = 0x12
    return raw[:size]


def entry(seq: int, space: int, x: int, y: int, next_space: int, next_y: int, name: bytes) -> bytes:
    fixed = hdr84(seq, space, y)
    fixed += b"\x01" + x.to_bytes(4, "big") + y.to_bytes(4, "big") + y.to_bytes(4, "big")
    fil = bytearray(87)
    fil[104 - 97] = 1
    fil[108 - 97] = 3
    fil[112 - 97] = next_space
    fil[113 - 97 : 117 - 97] = next_y.to_bytes(4, "big")
    fil[121 - 97 : 129 - 97] = TS
    fil[148 - 97] = 0x12
    return bytes(fixed + fil) + name


REGIONS = [
    ("CATIA1", 1, 64, 94),
    ("GesToler", 2, 158, 24),
    ("CATStorageProperty", 2, 182, 300),
]


def build_tail(*, trailer: bool = True, break_at: int | None = None, blob: bytes = b"") -> bytes:
    """A tail with entry 0, three entries, the end block and the trailer.

    ``break_at`` clears that entry's xrec flag (the primary walk stops
    there and the resync picks up the next entry); ``blob`` is inserted
    before the last entry (bytes the resync skips).
    """
    header = (
        bytes([0x4E]) + (1000).to_bytes(2, "big") + (64).to_bytes(2, "big")
        + (12).to_bytes(2, "big") + b"\x00" + (3).to_bytes(2, "little")
        + (4).to_bytes(2, "little") + bytes.fromhex("033e3500036b2700")
    )
    m = 86
    entry0 = bytearray(m + 87)
    entry0[0:4] = m.to_bytes(4, "big")
    entry0[4:8] = (1).to_bytes(4, "big")
    record = len(entry0) - 72
    entry0[record] = 0x01
    entry0[record + 1 : record + 5] = (94).to_bytes(4, "big")
    entry0[record + 9 : record + 17] = TS
    entry0[record + 36] = 0x12
    tail = CB0001 + header + bytes(28) + bytes(entry0) + name_field(".0e01a0000acb")
    for k, (text, space, x, y) in enumerate(REGIONS):
        nxt = REGIONS[k + 1] if k + 1 < len(REGIONS) else ("", 2, 0, 274)
        marker = 3 if text == "CATStorageProperty" else None
        raw = bytearray(entry(k + 2, space, x, y, nxt[1], nxt[3], name_field(text, marker)))
        if k == break_at:
            raw[84] = 0x00
        if k == len(REGIONS) - 1:
            tail += blob
        tail += bytes(raw)
    if trailer:
        tail += bytes(hdr84(5, 2, 274, 81))
        length = len(tail) + 36
        tail += b"".join(v.to_bytes(4, "big") for v in (1, 482, 274, 274, 0, 0, length))
        tail += b"CB__END\x00"
    else:
        tail += bytes(200)
    return tail


def test_round_trip_and_fields() -> None:
    tail = build_tail()
    catalog = tail_catalog.parse_tail_catalog(tail)
    assert catalog is not None
    assert tail_catalog.serialise_tail_catalog(catalog) == tail
    assert catalog.walk_complete
    assert catalog.preamble["cnt_a"] == 3 and catalog.preamble["cnt_b"] == 4
    assert catalog.preamble["var8"] == bytes.fromhex("033e3500036b2700")
    assert catalog.entry0.head["m"] == 86 and catalog.entry0.record["x0"] == 94
    assert catalog.entry0.body == bytes(86 + 87 - 8 - 72)
    assert [(e.name.text, e.x, e.y) for e in catalog.entries] == [(n, x, y) for n, _, x, y in REGIONS]
    assert [e.name.form for e in catalog.entries] == ["storage", "storage", "property"]
    first, second = catalog.entries[:2]
    assert first.fixed["seq"] == 2 and first.fixed["space"] == 1
    assert first.fixed["y_next"] == second.y and first.fixed["space_next"] == second.fixed["space_copy"]
    assert first.fixed["fil_ts1"] == TS and first.fixed["fil_marker"] == 0x12
    assert catalog.end_block["seq"] == 5 and catalog.end_block["y_hdr"] == 274
    assert catalog.trailer["g"] == len(tail)
    summary = catalog.summary()
    assert summary["residue_nonzero"] == 0
    assert summary["opaque_bytes"] == len(catalog.entry0.body)
    assert summary["entries_primary"] == 3 and summary["entries_resync"] == 0


def test_resync_skip_is_carried_opaque() -> None:
    blob = b"\xaa" * 37
    tail = build_tail(break_at=1, blob=blob)
    catalog = tail_catalog.parse_tail_catalog(tail)
    assert catalog.to_bytes() == tail
    assert not catalog.walk_complete
    # the broken GesToler entry and the blob are skipped, the resync
    # re-anchors on the CATStorageProperty entry
    assert [(e.name.text, e.resync) for e in catalog.entries] == [
        ("CATIA1", False),
        ("CATStorageProperty", True),
    ]
    skips = [item for item in catalog.items if isinstance(item, tail_catalog.Opaque)]
    assert len(skips) == 1 and skips[0].data.endswith(blob)
    assert catalog.end_block is not None and catalog.trailing == b""
    walked, complete = rewrite.walk_catalog(tail)
    assert [(e.name, e.x, e.y, e.resync) for e in walked] == [
        (e.name.text, e.x, e.y, e.resync) for e in catalog.entries
    ]
    assert complete == catalog.walk_complete


def test_trailer_less_tail_keeps_trailing_bytes() -> None:
    tail = build_tail(trailer=False)
    catalog = tail_catalog.parse_tail_catalog(tail)
    assert catalog.to_bytes() == tail
    assert catalog.trailer is None and catalog.end_block is None
    assert catalog.trailing.endswith(bytes(100))


def test_nonzero_residue_survives_and_is_counted() -> None:
    tail = bytearray(build_tail())
    first = tail.index(name_field("CATIA1")) - 184
    tail[first + 100] = 0x7F  # a documented-zero byte of fil87
    tail[40] = 0x01  # the preamble's zero area
    catalog = tail_catalog.parse_tail_catalog(bytes(tail))
    assert catalog.to_bytes() == bytes(tail)
    assert catalog.summary()["residue_nonzero"] == 2


def test_name_nul_slot_is_kept_as_read() -> None:
    field = name_field("Format")
    odd = field[:-2] + b"\x00\x01"
    tail = build_tail()
    tail = tail.replace(name_field("GesToler"), name_field("GesToler")[:-2] + b"\x00\x01", 1)
    catalog = tail_catalog.parse_tail_catalog(tail)
    assert catalog.to_bytes() == tail
    assert catalog.entries[1].name.terminator == b"\x00\x01"
    assert tail_catalog.read_name(odd + b"\x00\x00", 0, relaxed=False)[0].to_bytes() == odd


def test_no_tail() -> None:
    assert tail_catalog.parse_tail_catalog(b"\x00" * 200) is None
    assert tail_catalog.parse_tail_catalog(CB0001 + bytes(40)) is None
    assert tail_catalog.round_trip(b"") is None


def test_magic_only_tail_is_all_trailing() -> None:
    tail = CB0001 + bytes(48) + b"\x55" * 300
    catalog = tail_catalog.parse_tail_catalog(tail)
    assert catalog.entry0 is None and not catalog.items
    assert catalog.to_bytes() == tail
    assert catalog.summary()["opaque_bytes"] == 300
    assert rewrite.walk_catalog(tail) == ((), False)


def test_walk_catalog_ignores_decoy_entry0_at_offset_100() -> None:
    tail = bytearray(build_tail())
    # Craft a decoy root record at offset 28 (72 bytes before offset 100)
    # and a valid strict name field at offset 100 inside entry0.body.
    tail[28] = 0x01
    tail[33:37] = b"\x00\x00\x00\x00"
    decoy = name_field("DECOY") + b"\x00\x00"
    tail[100 : 100 + len(decoy)] = decoy
    crafted = bytes(tail)

    catalog = tail_catalog.parse_tail_catalog(crafted)
    assert catalog is not None and catalog.walk_complete
    walked, complete = rewrite.walk_catalog(crafted)
    assert complete is True
    assert [(e.name, e.x, e.y, e.resync) for e in walked] == [
        (e.name.text, e.x, e.y, e.resync) for e in catalog.entries
    ]
    assert [e.name for e in walked] == [n for n, _, _, _ in REGIONS]


def test_walk_catalog_short_buffers_match_parse_tail_catalog() -> None:
    for buf in (b"", b"\x00" * 50, CB0001 + bytes(34), CB0001 + bytes(83)):
        assert len(buf) < 100
        assert tail_catalog.parse_tail_catalog(buf) is None
        assert rewrite.walk_catalog(buf) == ((), False)
        assert rewrite.walk_catalog(buf, resync=False) == ((), False)


def _measurer():
    spec = importlib.util.spec_from_file_location(
        "measure_dyn830", ROOT / "scripts/triage/measure_dyn830_tail_catalog_lossless.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["measure_dyn830"] = module
    spec.loader.exec_module(module)
    return module


def test_dyn830_note_rederives_and_every_measured_tail_round_trips() -> None:
    dyn830 = _measurer()
    rows = dyn830.read_csv()
    note = dyn830.NOTE.read_text(encoding="utf-8")
    assert note == dyn830.splice(note, dyn830.render_table(rows))
    measured = [r for r in rows if r["status"] == dyn830.STATUS_MEASURED]
    assert measured and all(r["round_trip"] == "yes" for r in measured)
    assert all(r["rewrite_walk_agrees"] == "yes" for r in measured)


STREAMS = [
    ("CATIA1", [(500, 94)]),
    ("Data", [(300, 40), (100, 20), (200, 5)]),
    ("Empty", []),
    ("Format", [(600, 30)]),
]


def test_extent_catalog_reads_split_empty_and_free_extents() -> None:
    image = extent_catalog([(64, 3), (120, 7)], STREAMS, padding=50)
    catalog = tail_catalog.decode_extent_catalog(image)
    assert catalog is not None and catalog.length == len(image) - 50
    assert [(e.start, e.length) for e in catalog.free] == [(64, 3), (120, 7)]
    assert [(s.name, [(e.start, e.length) for e in s.extents]) for s in catalog.streams] == STREAMS
    data = catalog.streams[1]
    assert data.size == 65 and [e.logical for e in data.extents] == [0, 40, 60]


@pytest.mark.parametrize("law", ["copy", "logical", "size", "count", "length", "padding", "cut"])
def test_extent_catalog_refuses_a_record_that_breaks_a_law(law: str) -> None:
    image = bytearray(extent_catalog([], STREAMS, padding=8))
    row = image.index((100).to_bytes(4, "big") + (20).to_bytes(4, "big") * 2)
    if law == "cut":
        del image[row:]
    else:
        at = {
            "copy": row + 11,
            "logical": row + 15,
            "size": row - 20 - 86 + 17,
            "count": row - 20 - 1,
            "length": len(image) - 8 - 9,
            "padding": len(image) - 1,
        }[law]
        image[at] ^= 1
    assert tail_catalog.decode_extent_catalog(bytes(image)) is None


def test_n84_note_table_rederives_from_its_csv() -> None:
    spec = importlib.util.spec_from_file_location(
        "n84_catalog_extents", ROOT / "scripts/triage/n84_catalog_extents.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main(["--check"]) == 0
