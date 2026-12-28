"""Repeated-vertex standard facet filtering vs zero-area degenerate gate.

Verifies Requirement 3 (PalmDown5motors2.CATPart / bad44bdf52f5):
- Standard short facet records (0x42/0x49/0x4a/0x4c) with file-authored
  repeated-vertex triangles (two equal vertex indices) are filtered into
  ``repeated_vertex_filtered`` + warning ``repeated-vertex-facets-filtered``
  (and counted in ``quality.filtered_degenerate``), leaving
  ``degenerate_triangle_count == 0`` so L2 passes.
- Zero-area triangles with distinct vertex indices (e.g. collinear points)
  remain counted in ``degenerate_triangle_count`` and still fail the L2
  ``degenerate-triangles`` gate.
- Python and Rust ``fidelity-cli`` produce identical JSON summaries and
  PLY bytes for both cases.
"""

from __future__ import annotations

import json
import struct
import subprocess
from pathlib import Path

from catpart.fitness.runner import L2_FAIL, L2_PASS, _score_export
from catpart.geometry import build_export
from catpart.geometry.export import WARN_REPEATED_VERTEX_FILTERED
from catpart.schema import load_schema
from catpart.schema.validate import validate

import fixtures_gen as fg

ROOT = Path(__file__).resolve().parents[1]


def _fidelity_cli() -> Path | None:
    for profile in ("debug", "release"):
        candidate = ROOT / "port" / "target" / profile / "fidelity-cli"
        if candidate.exists():
            return candidate
    return None


def _composite_box_with_extra(extra_record: bytes) -> bytes:
    """Build a synthetic composite CATPart box with one extra facet record."""
    elements = fg._composite_elements(fg.COMPOSITE_POINTS)
    node_payload = fg._composite_node_payload(elements, None)
    edge_records = b"".join(
        b"\x02\x02" + struct.pack(">BB", a, b) for a, b in fg.COMPOSITE_EDGES
    )
    body_parts = [
        fg.NESTED_FULL_WRAP
        + fg.NESTED_POOL_SUBKIND
        + bytes([len(fg.COMPOSITE_POOL_WALK)])
        + b"".join(
            fg.NESTED_VREC + struct.pack("<fff", *v) for v in fg.COMPOSITE_POOL_WALK
        ),
        fg.NESTED_FULL_WRAP
        + fg.NESTED_EDGE_SUBKIND
        + bytes([12])
        + edge_records,
        b"\x04\x04\xfd\xff" + node_payload,
    ]
    for marker, normal, refs in fg.COMPOSITE_FACES:
        body_parts.append(fg._facet_record(marker, normal, refs, width=1))
    body_parts.append(extra_record)
    body = b"".join(body_parts)
    catalog_len = fg.NESTED_CATALOG_LEN
    header = (
        fg.MAGIC
        + struct.pack(">II", 32 + len(body), catalog_len)
        + b"\xff" * 8
        + b"\x00" * 8
    )
    catalog = (
        fg.NESTED_CB0001
        + struct.pack(">7I", 1, 0, 0xE7, 0xE7, 0, 0, catalog_len)
        + fg.TRAILER_MARKER
    )
    tail126 = fg.registration_block() + b"\x00" * (126 - 41)
    store_bytes = header + body + catalog + tail126
    prop = fg.storage_property_block(b"CATStdCont", b"CATContainer")
    preamble = 250 - len(prop)
    return fg.build_catpart(
        header_dword=0x0000_0100,
        payload=prop + b"\x00" * preamble + store_bytes,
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


def test_standard_0x49_repeated_vertex_filtered_and_passes_l2(tmp_path: Path):
    """A 0x49 loop repeating a vertex index (PalmDown5motors2 shape) is filtered."""
    extra = fg._facet_record_049((0.0, 1.0, 0.0), (5, 5, 7))
    part = tmp_path / "repeated_0x49.CATPart"
    part.write_bytes(_composite_box_with_extra(extra))

    py_ply = tmp_path / "py.ply"
    summary = build_export(part, py_ply)
    validate(summary, load_schema("export-summary-v1"))

    assert _score_export(summary)["status"] == L2_PASS
    assert summary["triangle_count"] == 12
    assert summary["degenerate_triangle_count"] == 0
    assert summary["composite"]["repeated_vertex_filtered"] == 1
    assert summary["quality"]["filtered_degenerate"] == 1
    warning_classes = [w["class"] for w in summary["warnings"]]
    assert WARN_REPEATED_VERTEX_FILTERED in warning_classes

    cli = _fidelity_cli()
    if cli is not None:
        rs_summary, rs_ply = _run_rust_export(cli, part, tmp_path / "rs.ply")
        assert rs_summary == summary
        assert rs_ply == py_ply.read_bytes()


def test_collinear_distinct_vertices_still_fail_l2_degenerate_gate(tmp_path: Path):
    """Zero-area distinct-vertex triangles remain degenerate and fail L2."""
    # Points 3, 4, 5 are collinear: (0, 110, 0), (0, 110, 30), (0, 110, 60).
    extra = fg._facet_record(0x4A, (0.0, 1.0, 0.0), (3, 4, 5))
    part = tmp_path / "collinear_0x4a.CATPart"
    part.write_bytes(_composite_box_with_extra(extra))

    py_ply = tmp_path / "py.ply"
    summary = build_export(part, py_ply)
    validate(summary, load_schema("export-summary-v1"))

    scored = _score_export(summary)
    assert scored["status"] == L2_FAIL
    assert scored["failed_check"] == "degenerate-triangles"
    assert summary["triangle_count"] == 12
    assert summary["degenerate_triangle_count"] == 1
    assert "repeated_vertex_filtered" not in summary["composite"]
    warning_classes = [w["class"] for w in summary["warnings"]]
    assert WARN_REPEATED_VERTEX_FILTERED not in warning_classes

    cli = _fidelity_cli()
    if cli is not None:
        rs_summary, rs_ply = _run_rust_export(cli, part, tmp_path / "rs.ply")
        assert rs_summary == summary
        assert rs_ply == py_ply.read_bytes()
