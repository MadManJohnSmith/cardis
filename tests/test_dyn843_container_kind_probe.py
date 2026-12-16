"""dyn-843 (N-211, #809): CATSeeBodyCont / CATXDocLinkCont pinned-kind probe.

CI-safe: the committed CSVs and a synthetic block, no corpus and no OCCT.
"""

from __future__ import annotations

import csv
import importlib.util
import struct
import subprocess
import sys
from pathlib import Path

from fixtures_gen import storage_property_block

from catpart.geometry import pool, store

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "scripts" / "triage" / "build_dyn843_container_kind_probe.py"
DATA = ROOT / "docs" / "evidence" / "data"
ROWS = DATA / "dyn-843-container-kind-probe.csv"
CONTROL = DATA / "dyn-843-container-kind-probe-control.csv"


def _load_builder():
    spec = importlib.util.spec_from_file_location("dyn843_probe_under_test", BUILDER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_committed_csvs_pass_check():
    result = subprocess.run(
        [sys.executable, str(BUILDER), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr + result.stdout


def test_one_row_per_frame_block_and_no_pinned_kind():
    rows = _rows(ROWS)
    assert len(rows) == 46
    assert len({row["sha256"] for row in rows}) == 43
    names = [row["block_name"] for row in rows]
    assert names.count("CATSeeBodyCont") == 43
    assert names.count("CATXDocLinkCont") == 3
    assert {row["shipped_outcome"] for row in rows} == {"none"}
    assert {row["result"] for row in rows} == {"no pinned kind"}
    assert sum(int(row["raw_v5_cfv2"]) + int(row["raw_cb0001"]) for row in rows) == 0


def test_control_shows_the_detector_fires_outside_the_frame():
    control = {(row["container"], row["kind"]): row for row in _rows(CONTROL)}
    assert int(control[("*", "dev-parts-probed")]["parts"]) > 0
    for kind in ("pool-group", "facet-record", "seebody-node", "face-gp-subrecord"):
        assert int(control[("CATSeeBodyCont", kind)]["blocks"]) > 0, kind
    assert int(control[("CATXDocLinkCont", "pool-group")]["blocks"]) > 0
    assert all(
        row["frame_blocks"] in ("", "0") for row in control.values()
    ), "a frame block accepted a kind but the rows say none did"


def _block_with(payload: bytes) -> tuple[bytes, int]:
    head = storage_property_block(b"CATSeeBodyCont", b"CATContainer")
    data = b"\x00" * 64 + head + b"\x00" * 32 + payload + b"\x00" * 64
    return data, 64


def _pool_group(count_field: int, vertices: int) -> bytes:
    body = pool.FULL_WRAP + pool.POOL_SUBKIND + bytes([count_field])
    for i in range(vertices):
        body += pool.VREC + struct.pack("<fff", 1.0 + i, 2.0, 3.0)
    return body


def test_headerless_pool_group_is_found_where_the_shipped_locator_sees_no_store():
    probe = _load_builder()
    data, blk = _block_with(_pool_group(3, 3))
    blocks = store.valid_blocks(data)
    assert blocks == [(blk, "CATSeeBodyCont")]
    assert store.locate_store(data, blk, blocks, 0, container=store.CONTAINER_SEEBODY) is None
    row = probe.probe_block(data, blk, blocks, 0, [])
    offset = data.find(pool.FULL_WRAP)
    assert row["result"] == f"pool-group found at offset {offset}"
    assert row["pool_vertices"] == 3
    assert row["first_offset_in_block"] == offset - blk


def test_a_pool_group_that_does_not_walk_exact_is_not_a_found_kind():
    probe = _load_builder()
    data, blk = _block_with(_pool_group(4, 3))
    blocks = store.valid_blocks(data)
    row = probe.probe_block(data, blk, blocks, 0, [])
    assert row["result"] == "no pinned kind"
    assert row["pool_rejected"] == 1
