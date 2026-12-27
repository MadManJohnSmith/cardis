"""Early-V5 B-rep chain framing (N-220, #810)."""

import struct
from pathlib import Path

from catpart.fitness.runner import L2_PASS, _score_export
from catpart.geometry import build_export, e5_planar, early_brep
from catpart.schema import load_schema
from catpart.schema.validate import validate

import fixtures_gen
from test_e5_planar import _cube_part

#: E5 low-byte class -> the class that the early chain stores.
EARLY_CLASS = {0x00: 0x200, 0x08: 0x208, 0x09: 0x209, 0xFF: 0x1FF}


def record(rid, cls, refs=(), tail=b"", marker=0x00):
    """One early record: header, body, and the 5 uncounted body bytes."""
    body = b"\x00\x00\x00\x00" + bytes([marker]) + struct.pack("<I", len(refs))
    body += b"".join(struct.pack("<I", ref) for ref in refs) + tail
    length = len(body) - 5
    header = struct.pack("<IH", rid, cls) + b"\xb3\x00\x00\x00\x00\x00"
    header += struct.pack("<I", length)
    return header + body


def minimal_chain():
    return b"".join(
        [
            record(1, 0xC8, marker=0x80, tail=struct.pack("<3d", 0.0, 0.0, 0.0)),
            record(2, 0x208, refs=(3,), tail=struct.pack("<I", 1) + b"\x03\x00\x01\x00\xff\xff"),
            record(3, 0x200, refs=(1, 4), tail=b"\x82\x01\x00"),
            record(4, 0x209, refs=(5, 6), tail=struct.pack("<I", 1) + b"\x01\x00"),
            record(5, 0x1FF, refs=(7,), tail=b"\x01\x00" + struct.pack("<I", 7)),
            record(6, 0x0D, refs=(7,), tail=struct.pack("<I", 2)),
            record(7, 0x0D, refs=(6,), tail=struct.pack("<I", 2)),
        ]
    )


def test_minimal_chain_frames():
    records = early_brep.frame_records(minimal_chain())
    assert records is not None
    assert records[2][0] == 0x08
    assert records[3][0] == 0x00
    # The u32 counts are compact; the loop does not name its surface.
    assert records[4][1] == b"\x82\x85\x86" + b"\x81\x01\x00"


def test_malformed_chains_fail_closed():
    body = record(2, 0x208, refs=(3,), tail=struct.pack("<I", 1))
    face = record(3, 0x200, refs=(2,), tail=b"\x01\x00\x00")
    assert set(early_brep.frame_records(body + face)) == {2, 3}

    past_the_file = bytearray(body + face)
    struct.pack_into("<I", past_the_file, 12, 10**6)
    faults = {
        "no body record": record(3, 0x200, tail=b"\x01\x00\x00"),
        "length past the file": bytes(past_the_file),
        "reference outside the chain": record(1, 0x0D, refs=(99,)) + body + face,
        "count over 24 bits": record(2, 0x208, tail=struct.pack("<I", 1 << 24)),
        "face tail of 4 bytes": body + record(3, 0x200, tail=b"\x01\x00\x00\x00"),
        # The records after the bad one are a good chain on their own.
        "repeated id": record(1, 0x0D) * 2 + body + face,
        "id over 24 bits": record(1 << 24, 0x0D) + body + face,
    }
    framed = {name: early_brep.frame_records(chain) for name, chain in faults.items()}
    assert framed == dict.fromkeys(faults)


def test_a_refused_chain_is_walked_once(monkeypatch):
    # Each suffix of a chain with a broken end was tried again: n*n records.
    chain = b"".join(record(rid, 0x0D, tail=struct.pack("<I", 1)) for rid in range(1, 400))
    broken = bytearray(record(400, 0x0D, tail=struct.pack("<I", 1)))
    struct.pack_into("<I", broken, 12, 10**6)
    monkeypatch.setattr(early_brep, "MAX_RECORDS", 401)
    good = record(500, 0x208, tail=struct.pack("<I", 0))
    assert set(early_brep.frame_records(chain + bytes(broken) + good)) == {500}


def early_cube() -> bytes:
    """The E5 cube of ``test_e5_planar`` with its records in the early form."""
    chain = b""
    records = e5_planar._record_index(_cube_part())
    used = set()
    for rid, (cls, payload) in records.items():
        refs, pos = [], 1
        for _ in range(payload[0] - 0x80):
            value, pos = e5_planar._reference_token(payload, pos)
            refs.append(value)
        tail = payload[pos:]
        if cls == 0x09:
            refs.pop()  # the early loop does not name its surface
            tail = struct.pack("<I", tail[0] - 0x80) + tail[1:-2]
        elif cls == 0x08:
            tail = struct.pack("<I", tail[0] - 0x80) + tail[1:]
        elif cls == 0x00:
            tail += b"\x00"
        used.update(refs)
        chain += record(rid, EARLY_CLASS.get(cls, cls), refs, tail, marker=0x80)
    # The synthetic E5 cube has no vertex records; an early chain has them all.
    for rid in sorted(used - records.keys()):
        chain += record(rid, 0x1FE, tail=struct.pack("<I", 1))
    return fixtures_gen.build_catpart(
        header_dword=0x0000_0100,
        payload=fixtures_gen.storage_property_block(b"CATTTRSCont", b"CATContainer")
        + b"\x00" * 64
        + chain,
        pad_before_table=0x600,
    )


def test_the_export_meshes_an_early_chain(tmp_path: Path):
    part = tmp_path / "early.CATPart"
    part.write_bytes(early_cube())
    assert e5_planar.decode(part.read_bytes()) is None

    summary = build_export(part, tmp_path / "early.ply")
    validate(summary, load_schema("export-summary-v1"))
    assert _score_export(summary)["status"] == L2_PASS
    assert (summary["vertex_count"], summary["triangle_count"]) == (8, 12)
    assert summary["mesh"]["closed"] and summary["mesh"]["oriented"]
    warning_classes = [w["class"] for w in summary["warnings"]]
    assert "early-brep-body-meshed" in warning_classes
    assert "e5-planar-body-meshed" not in warning_classes


def test_early_brep_accepts_two_byte_face_tails():
    body = record(2, 0x208, refs=(3,), tail=struct.pack("<I", 1))
    for tail in (b"\x01\x00", b"\xff\xff"):
        face = record(3, 0x200, refs=(2,), tail=tail)
        framed = early_brep.frame_records(body + face)
        assert framed is not None
        assert framed[3] == (0x00, b"\x81\x82" + tail)
    bad = record(3, 0x200, refs=(2,), tail=b"\x02\x00")
    assert early_brep.frame_records(body + bad) is None

