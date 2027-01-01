"""Length-framed CATPrtCont B-rep mesh fallback tests (#1203).

Verifies Requirement 2 and Requirement 5:
- Older V5 parts without a nested tessellation store or standard E5 store
  that store a closed solid in length-framed CATPrtCont records (both
  ``by_id`` and ``by_position`` dialects, including surface wrappers) mesh
  through ``framed_brep.decode`` and pass L2.
- Summary provenance records ``framed-brep-body-meshed`` (distinct from
  ``e5-planar-body-meshed`` and ``early-brep-body-meshed``) and validates
  against ``export-summary-v1``.
- Malformed or incomplete framed solids fail closed.
- Python and Rust ``fidelity-cli`` produce identical JSON summaries and
  PLY bytes.
"""

from __future__ import annotations

import json
import struct
import subprocess
from pathlib import Path

import pytest

from catpart.brep import framed_solid
from catpart.fitness.runner import L2_PASS, _score_export
from catpart.geometry import build_export, e5_planar, early_brep, framed_brep
from catpart.geometry.errors import ExportError
from catpart.geometry.export import WARN_FRAMED_BREP_BODY_MESHED
from catpart.schema import load_schema
from catpart.schema.validate import validate

import fixtures_gen as fg
from test_e5_planar import _cube_part

ROOT = Path(__file__).resolve().parents[1]

#: E5 low-byte class -> length-framed 1-byte class.
E5_TO_FRAMED = {
    0x01: 0x60,  # CELL (LINK)
    0x08: 0x61,  # SHELL (BODY)
    0x00: 0x5F,  # FACE
    0x09: 0x62,  # LOOP
    0xFF: 0x5E,  # EDGE
    0xBF: 0x24,  # CURVE
    0xC0: 0x24,  # CURVE (planar edge curve)
    0x0E: 0x06,  # PARAMETER
    0x96: 0x18,  # LINE PCURVE
    0xC8: 0x27,  # PLANE
}


def _fidelity_cli() -> Path | None:
    for profile in ("debug", "release"):
        candidate = ROOT / "port" / "target" / profile / "fidelity-cli"
        if candidate.exists():
            return candidate
    return None


def _encode_signed(value: int) -> bytes:
    """Inverse of ``framed_solid._signed``."""
    neg = value < 0
    size = -value - 1 if neg else value
    if size < 64:
        return bytes([(size << 2) | (3 if neg else 1)])
    width = (size.bit_length() + 7) // 8 or 1
    return bytes([(width << 2) | (2 if neg else 0)]) + size.to_bytes(width, "little")


def _compact(value: int) -> bytes:
    if value < 0x80:
        return bytes([0x80 + value])
    if value < 0x100:
        return bytes([0x08, value])
    if value < 0x10000:
        return b"\x18" + struct.pack("<H", value)
    return b"\x78" + struct.pack("<I", value)


def _frame_record(token_bytes: bytes, cls: int, payload: bytes) -> bytes:
    width = len(token_bytes)
    assert 1 <= width <= 4
    if len(payload) < 0x100:
        header = bytes([0xB1 + width, 0x03, cls, len(payload)]) + token_bytes
    else:
        header = bytes([0xA4 + width, 0x03, cls]) + struct.pack("<I", len(payload)) + token_bytes
    return header + payload


def _framed_cube_part(*, by_position: bool = False, wrap_plane: bool = False) -> bytes:
    """Encode ``test_e5_planar._cube_part()`` as length-framed CATPrtCont records."""
    e5_records = e5_planar._record_index(_cube_part())
    assert e5_records is not None

    # Build ordered list of (rid, framed_cls, refs, framed_tail).
    entries: list[tuple[int, int, list[int], bytes]] = []
    next_id = max(e5_records) + 10
    wrapped_plane_map: dict[int, int] = {}

    for rid, (cls, payload) in e5_records.items():
        refs, pos = e5_planar._references(payload)
        tail = payload[pos:]
        fcls = E5_TO_FRAMED[cls]

        if cls == 0xC8:  # PLANE: E5 payload is 120 bytes (9d frame + 4d limits + 2d ones)
            assert len(tail) == 120
            if by_position:
                # Compact plane: origin (24B) + 0x40 (no axes omitted) + 6d axes + 4d limits
                framed_tail = tail[:24] + b"\x40" + tail[24:104]
            else:
                framed_tail = tail
            if wrap_plane and not wrapped_plane_map:
                wrapper_id = next_id
                next_id += 1
                wrapped_plane_map[rid] = wrapper_id
                entries.append((rid, fcls, [], framed_tail))
                entries.append((wrapper_id, 0x38, [rid], b""))
                continue
        elif cls == 0x96:  # LINE PCURVE: 64-byte or 48-byte E5 body -> 2-byte kind=0 + 48B
            if len(tail) == 64:
                u0, v0, _sent, du, dv, t0, t1, _one = struct.unpack("<8d", tail)
                framed_tail = b"\x00\x00" + struct.pack("<6d", u0, v0, du, dv, t0, t1)
            else:
                assert len(tail) == 48
                framed_tail = b"\x00\x00" + tail
        elif cls == 0x0E:  # PARAMETER
            # E5 tail is compact(count) or u32le(count) + 12*count bytes.
            if tail[0] >= 0x80:
                raw_entries = tail[1 : 1 + 12 * len(refs)]
            else:
                raw_entries = tail[4 : 4 + 12 * len(refs)]
            if by_position:
                framed_tail = raw_entries
            else:
                framed_tail = _compact(len(refs)) + raw_entries
        elif cls == 0x09:  # LOOP
            cnt_tok = e5_planar._reference_token(tail, 0)
            assert cnt_tok is not None
            edges = cnt_tok[0]
            if by_position:
                # 1-byte header (whole=+1 -> bit7=0) + 3*edges sense bits (all 1s) + 2-byte end
                n_bits = 3 * edges
                bit_bytes = ((8 + n_bits + 7) // 8) - 1
                sense_val = (1 << n_bits) - 1
                framed_tail = (
                    _compact(edges)
                    + b"\x00"
                    + sense_val.to_bytes(bit_bytes, "little")
                    + b"\x00\x00"
                )
            else:
                # by_id: compact(edges) + <h(1) + <h*(3*edges)
                senses = [1] * (3 * edges)
                framed_tail = _compact(edges) + struct.pack(f"<{3 * edges + 1}h", 1, *senses)
        elif cls == 0x08:  # SHELL
            n = len(refs)
            if by_position:
                # low nibble 1 -> number=1; bits 4..4+n -> all 1s; + 2-byte end
                total_bits = 4 + n
                n_bytes = (total_bits + 7) // 8
                val = 1 | (((1 << n) - 1) << 4)
                framed_tail = val.to_bytes(n_bytes, "little") + b"\x00\x00"
            else:
                framed_tail = tail
        elif cls == 0x00:  # FACE
            framed_tail = b"\x01\x00"
        elif cls == 0x01:  # CELL
            framed_tail = b""
        elif cls == 0xFF:  # EDGE
            framed_tail = b"\x21"
        else:
            framed_tail = tail

        entries.append((rid, fcls, list(refs), framed_tail))

    # Rewrite plane references to point through the wrapper surface when testing wrappers.
    if wrapped_plane_map:
        rewritten = []
        for rid, fcls, refs, framed_tail in entries:
            if fcls == 0x5F and refs and refs[0] in wrapped_plane_map:
                refs = [wrapped_plane_map[refs[0]], *refs[1:]]
            elif fcls == 0x18 and refs and refs[0] in wrapped_plane_map:
                refs = [wrapped_plane_map[refs[0]], *refs[1:]]
            elif fcls == 0x62 and len(refs) % 2 == 1 and refs[-1] in wrapped_plane_map:
                refs = [*refs[:-1], wrapped_plane_map[refs[-1]]]
            rewritten.append((rid, fcls, refs, framed_tail))
        entries = rewritten

    # Also ensure every vertex ID referenced by edges exists as a dummy record
    # in by_position mode so relative steps resolve cleanly.
    if by_position:
        known = {rid for rid, *_ in entries}
        needed = {r for _, _, refs, _ in entries for r in refs} - known
        for vid in sorted(needed):
            entries.append((vid, 0x15, [], b""))

    # Assign positions 1..N for by_position mode.
    pos_of = {rid: idx + 1 for idx, (rid, *_rest) in enumerate(entries)}
    stream = bytearray()
    prev_pos = 0
    for rid, fcls, refs, framed_tail in entries:
        if by_position:
            place = pos_of[rid]
            step = place - prev_pos
            prev_pos = place
            token_bytes = _encode_signed(step)
            if fcls in (0x15, 0x27):
                ref_bytes = b""
            elif fcls == 0x5E:
                ref_bytes = b"".join(_encode_signed(place - pos_of[r]) for r in refs)
            elif fcls == 0x18:
                assert len(refs) == 1
                ref_bytes = _encode_signed(place - pos_of[refs[0]])
            else:
                ref_bytes = _compact(len(refs)) + b"".join(
                    _encode_signed(place - pos_of[r]) for r in refs
                )
            payload = ref_bytes + framed_tail
        else:
            width = max(1, (rid.bit_length() + 7) // 8)
            token_bytes = rid.to_bytes(width, "little")
            payload = _compact(len(refs)) + b"".join(_compact(r) for r in refs) + framed_tail
        stream.extend(_frame_record(token_bytes, fcls, payload))

    return fg.build_catpart(
        header_dword=0x0000_0100,
        payload=fg.storage_property_block(b"CATPrtCont", b"CATContainer")
        + b"\x00" * 64
        + bytes(stream),
        pad_before_table=0x600,
    )


def _run_rust_export(cli: Path, part: Path, ply_out: Path) -> tuple[dict, bytes]:
    proc = subprocess.run(
        [str(cli), "export", str(part), str(ply_out)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout), ply_out.read_bytes()


def test_framed_brep_by_id_meshes_and_matches_rust(tmp_path: Path):
    raw = _framed_cube_part(by_position=False)
    assert e5_planar.decode(raw) is None
    assert early_brep.decode(raw) is None
    assert framed_brep.decode(raw) is not None

    part = tmp_path / "framed_by_id.CATPart"
    part.write_bytes(raw)
    py_ply = tmp_path / "py.ply"
    summary = build_export(part, py_ply)
    validate(summary, load_schema("export-summary-v1"))

    assert _score_export(summary)["status"] == L2_PASS
    assert (summary["vertex_count"], summary["triangle_count"]) == (8, 12)
    assert summary["mesh"]["closed"] and summary["mesh"]["oriented"]
    warning_classes = [w["class"] for w in summary["warnings"]]
    assert WARN_FRAMED_BREP_BODY_MESHED in warning_classes
    assert "e5-planar-body-meshed" not in warning_classes
    assert "early-brep-body-meshed" not in warning_classes

    cli = _fidelity_cli()
    if cli is not None:
        rs_summary, rs_ply = _run_rust_export(cli, part, tmp_path / "rs.ply")
        assert rs_summary == summary
        assert rs_ply == py_ply.read_bytes()


def test_framed_brep_by_position_with_wrapper_meshes_and_matches_rust(tmp_path: Path):
    raw = _framed_cube_part(by_position=True, wrap_plane=True)
    assert e5_planar.decode(raw) is None
    assert early_brep.decode(raw) is None
    assert framed_brep.decode(raw) is not None

    part = tmp_path / "framed_by_pos.CATPart"
    part.write_bytes(raw)
    py_ply = tmp_path / "py.ply"
    summary = build_export(part, py_ply)
    validate(summary, load_schema("export-summary-v1"))

    assert _score_export(summary)["status"] == L2_PASS
    assert (summary["vertex_count"], summary["triangle_count"]) == (8, 12)
    assert summary["mesh"]["closed"] and summary["mesh"]["oriented"]
    warning_classes = [w["class"] for w in summary["warnings"]]
    assert WARN_FRAMED_BREP_BODY_MESHED in warning_classes

    cli = _fidelity_cli()
    if cli is not None:
        rs_summary, rs_ply = _run_rust_export(cli, part, tmp_path / "rs.ply")
        assert rs_summary == summary
        assert rs_ply == py_ply.read_bytes()


def test_framed_brep_malformed_fails_closed():
    raw = _framed_cube_part(by_position=False)
    # Truncate mid-stream so the shell cannot close.
    assert framed_brep.decode(raw[: len(raw) // 2]) is None
    # Wrapper cycle fails closed in adapt_records.
    cyclic = {
        1: (0xD4, framed_brep._named([2])),
        2: (0xD4, framed_brep._named([1])),
    }
    assert framed_brep._resolve_surface(cyclic, 1) is None


def test_framed_brep_cyclic_curve_fails_closed(tmp_path: Path, capsys):
    """Self-referential framed CURVE exits cleanly with missing-geometry-store."""
    from catpart.cli import main_export

    stream = (
        bytes([0xB2, 0x03, 0x23, 2, 1, 0x81, 0x81])
        + bytes([0xB2, 0x03, 0x06, 4, 2, 0x82, 0x81, 0x81, 0x14])
        + bytes([0xB2, 0x03, 0x23, 1, 3, 0x80])
        + bytes([0xB2, 0x03, 0x23, 1, 4, 0x80])
    )
    raw = fg.build_catpart(
        header_dword=0x0000_0100,
        payload=fg.storage_property_block(b"CATPrtCont", b"CATContainer")
        + b"\x00" * 64
        + stream
        + b"\x00" * 64,
        pad_before_table=0x600,
    )
    assert framed_brep.decode(raw) is None

    part = tmp_path / "cyclic_curve.CATPart"
    part.write_bytes(raw)
    py_ply = tmp_path / "py.ply"
    rc = main_export([str(part), "-o", str(py_ply)])
    captured = capsys.readouterr()
    assert rc == 1
    assert "missing-geometry-store" in (captured.out + captured.err)
    assert not py_ply.exists()

    cli = _fidelity_cli()
    if cli is not None:
        rs_ply = tmp_path / "rs.ply"
        proc = subprocess.run(
            [str(cli), "export", str(part), str(rs_ply)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 1
        assert "missing-geometry-store" in (proc.stdout + proc.stderr)
        assert not rs_ply.exists()


def _overflowing_e7_part() -> bytes:
    """Build a minimal V5_CFV2 .CATPart with an overflowing 0xE7 surface record."""
    tail_e7 = b"\xff" * 12 + struct.pack("<I", 0x1FFF_FFFE) + b"\x00" * 12
    rec1 = bytes([0xB2, 0x03, 0x34, 1 + len(tail_e7), 1]) + b"\x80" + tail_e7
    rec2 = bytes([0xB2, 0x03, 0x18, 11, 2]) + b"\x81\x81\x04" + b"\x00" * 8
    rec3 = bytes([0xB2, 0x03, 0x37, 1, 3]) + b"\x80"
    rec4 = bytes([0xB2, 0x03, 0x37, 1, 4]) + b"\x80"
    stream = rec1 + rec2 + rec3 + rec4
    return fg.build_catpart(
        header_dword=0x0000_0100,
        payload=fg.storage_property_block(b"CATPrtCont", b"CATContainer") + stream,
        pad_before_table=0x80,
    )


def _malformed_plane_part() -> bytes:
    """Build a minimal V5_CFV2 .CATPart with a malformed 80-byte framed plane record.

    The plane is refused before it is a ``0xC8`` record; the unit tests of
    ``_extent`` cover the length guard of that class.
    """
    rec1 = bytes([0xB2, 0x03, 0x27, 80, 1]) + b"\x80" + b"\x00" * 79
    rec2 = bytes([0xB2, 0x03, 0x18, 11, 2]) + b"\x81\x81\x04" + b"\x00" * 8
    rec3 = bytes([0xB2, 0x03, 0x37, 1, 3]) + b"\x80"
    rec4 = bytes([0xB2, 0x03, 0x37, 1, 4]) + b"\x80"
    stream = rec1 + rec2 + rec3 + rec4
    return fg.build_catpart(
        header_dword=0x0000_0100,
        payload=fg.storage_property_block(b"CATPrtCont", b"CATContainer") + stream,
        pad_before_table=0x80,
    )


def _cyclic_curve_part() -> bytes:
    """Build a minimal V5_CFV2 .CATPart with a self-referential 0x1BF curve."""

    def _record(token: int, cls: int, refs: list[int], tail: bytes) -> bytes:
        payload = _compact(len(refs)) + b"".join(_compact(r) for r in refs) + tail
        return _frame_record(bytes([token]), cls, payload)

    stream = (
        _record(1, 0x23, [1], b"")
        + _record(2, 0x06, [1, 1], b"\x14")
        + _record(3, 0x60, [], b"")
        + _record(4, 0x60, [], b"")
    )
    return fg.build_catpart(
        header_dword=0x0000_0100,
        payload=fg.storage_property_block(b"CATPrtCont", b"CATContainer") + stream,
        pad_before_table=0x100,
    )


@pytest.mark.parametrize(
    ("name", "raw"),
    [
        ("overflow_e7", _overflowing_e7_part()),
        ("malformed_plane", _malformed_plane_part()),
        ("cyclic_curve", _cyclic_curve_part()),
    ],
)
def test_framed_brep_malformed_reproducers_fail_closed_in_python_and_rust(
    tmp_path: Path, name: str, raw: bytes
):
    assert framed_brep.decode(raw) is None

    part = tmp_path / f"{name}.CATPart"
    part.write_bytes(raw)
    with pytest.raises(ExportError) as exc_info:
        build_export(part, tmp_path / "py.ply")
    assert exc_info.value.error_class == "missing-geometry-store"

    cli = _fidelity_cli()
    if cli is not None:
        proc = subprocess.run(
            [str(cli), "export", str(part), str(tmp_path / "rs.ply")],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 1
        err = json.loads(proc.stderr or proc.stdout)
        assert err["error_class"] == "missing-geometry-store"


def test_framed_brep_decode_exception_boundary_and_timeout_passthrough(monkeypatch):
    def boom(_data):
        raise struct.error("malformed")

    monkeypatch.setattr(framed_solid, "read_framed_records", boom)
    assert framed_brep.decode(b"V5_CFV2\x00" + b"\x00" * 24) is None

    def timed_out(_data):
        raise TimeoutError("budget exceeded")

    monkeypatch.setattr(framed_solid, "read_framed_records", timed_out)
    with pytest.raises(TimeoutError, match="budget exceeded"):
        framed_brep.decode(b"V5_CFV2\x00" + b"\x00" * 24)


def test_curve_limit_rejects_cycles_and_excessive_hops():
    self_cycle = {1: (framed_solid._CURVE, framed_brep._named([1]))}
    assert framed_solid._limit(self_cycle, 1, False) is None
    assert framed_solid._limit(self_cycle, 1, True) is None

    two_cycle = {
        1: (framed_solid._CURVE, framed_brep._named([2])),
        2: (framed_solid._CURVE, framed_brep._named([1])),
    }
    assert framed_solid._limit(two_cycle, 1, False) is None
    assert framed_solid._limit(two_cycle, 1, True) is None

    terminal = framed_brep._named([100, 101]) + b"\x00\x00\x00" + struct.pack("<2d", -2.5, 7.25)
    hops = framed_solid._MAX_CURVE_LIMIT_HOPS

    at_limit = {i: (framed_solid._CURVE, framed_brep._named([i + 1])) for i in range(1, hops + 1)}
    at_limit[hops + 1] = (framed_solid._CURVE, terminal)
    assert framed_solid._limit(at_limit, 1, False) == -2.5
    assert framed_solid._limit(at_limit, 1, True) == 7.25

    over_limit = {
        i: (framed_solid._CURVE, framed_brep._named([i + 1])) for i in range(1, hops + 2)
    }
    over_limit[hops + 2] = (framed_solid._CURVE, terminal)
    assert framed_solid._limit(over_limit, 1, False) is None
    assert framed_solid._limit(over_limit, 1, True) is None


def test_framed_brep_negative_base_fails_closed_in_python_and_rust(tmp_path: Path, capsys):
    from catpart.cli import main_export

    tail_a0 = bytearray(42)
    tail_a0[0] = 5
    struct.pack_into("<i", tail_a0, 16, -4)  # named_end(6) + 20 + 8*(-4) = -6
    stream = b"".join(
        [
            _frame_record(b"\x01", 0x20, bytes([0x81, 0x89]) + bytes(tail_a0)),
            _frame_record(b"\x02", 0x06, bytes([0x82, 0x83, 0x81, 0x84])),
            _frame_record(b"\x03", 0x5B, bytes([0x80])),
            _frame_record(b"\x04", 0x5B, bytes([0x80])),
        ]
    )
    raw = fg.build_catpart(
        header_dword=0x0000_0100,
        payload=fg.storage_property_block(b"CATPrtCont", b"CATContainer") + b"\x00" * 64 + stream,
        pad_before_table=0x600,
    )
    part = tmp_path / "neg_base.CATPart"
    part.write_bytes(raw)
    py_out = tmp_path / "py.ply"

    rc = main_export([str(part), "-o", str(py_out)])
    captured = capsys.readouterr()
    assert rc == 1
    assert json.loads(captured.err)["error_class"] == "missing-geometry-store"

    cli = _fidelity_cli()
    if cli is not None:
        proc = subprocess.run(
            [str(cli), "export", str(part), str(tmp_path / "rs.ply")],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 1
        assert json.loads(proc.stderr)["error_class"] == "missing-geometry-store"


def _minimal_framed_line_part(payload: bytes) -> bytes:
    data = bytearray(b"V5_CFV2\x00" + b"\x00" * 24)
    data += b"\x34\x12CATStorageProperty" + b"\x00" * 10 + b"CATUnicodeString"
    data += b"\xa0\x02\x00\x00\x00\x00\x34\x0aCATPrtCont" + b"\x00" * 64
    for token in (1, 2, 3, 4):
        data += bytes([0xB2, 0x03, 0x18, len(payload), token]) + payload
    return bytes(data)


def test_framed_brep_malformed_short_line_tails_return_classified_error(
    tmp_path: Path, capsys
):
    from catpart.cli import main_export

    malformed_payloads = [
        b"\x81\x81",  # 0-byte tail
        b"\x81\x81" + b"\x00" * 8,  # 8-byte tail (OOB reproducer)
        b"\x81\x81" + b"\x00" * 16,  # 16-byte tail
        b"\x81\x81\x1d" + b"\x00" * 4,  # unaligned 5-byte tail
        b"\x80\x1d",  # empty reference list with 1-byte tail
        b"\x80" + b"\x00" * 8,  # empty reference list with 8-byte tail
    ]
    for idx, payload in enumerate(malformed_payloads):
        raw = _minimal_framed_line_part(payload)
        assert framed_brep.decode(raw) is None

        part = tmp_path / f"malformed_{idx}.CATPart"
        part.write_bytes(raw)
        ply_out = tmp_path / f"malformed_{idx}.ply"
        rc = main_export([str(part), "-o", str(ply_out)])
        captured = capsys.readouterr()
        assert rc == 1
        py_err = json.loads(captured.err)
        assert py_err["error_class"] == "missing-geometry-store"

        cli = _fidelity_cli()
        if cli is not None:
            proc = subprocess.run(
                [str(cli), "export", str(part), str(tmp_path / f"rs_{idx}.ply")],
                capture_output=True,
                text=True,
            )
            assert proc.returncode == 1
            rs_err = json.loads(proc.stderr)
            assert rs_err["error_class"] == py_err["error_class"]
