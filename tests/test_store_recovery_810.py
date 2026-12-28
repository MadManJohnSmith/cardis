"""Secondary #810 self-named-tail store recovery tests."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from catpart.fitness.runner import L2_PASS, _score_export
from catpart.geometry import ExportError, build_export, store
from catpart.schema import load_schema
from catpart.schema.validate import validate

import fixtures_gen


def _self_named_catalog(
    block_name: bytes,
    inner_payload: bytes,
    *,
    corrupt_trailer: bool = False,
) -> bytes:
    """Build a self-named-tail CB0001..CB__END catalog inside a block region.

    Placed before ``region_end - 126`` (by padding after ``CB__END``) so the
    two fixed-length header-less windows in ``store.locate_store`` miss it,
    exercising ``store.locate_self_named_stores``.
    """
    tail_prefix = fixtures_gen.NESTED_CB0001 + block_name + b"\x00"
    tail_len = len(tail_prefix) + 36
    c_val = len(inner_payload)
    d_val = c_val + 1 if corrupt_trailer else c_val
    trailer = (
        struct.pack(">7I", 1, 0, c_val, d_val, 0, 0, tail_len)
        + b"CB__END\x00"
    )
    return inner_payload + tail_prefix + trailer


def _part_with_self_named_block(
    block_name: bytes,
    inner_payload: bytes,
    *,
    corrupt_trailer: bool = False,
) -> bytes:
    # Pad at least 200 bytes after CB__END so the fixed TAIL126 / region_end
    # windows in locate_store() do not match — only locate_self_named_stores()
    # locates this catalog.
    block = (
        fixtures_gen.storage_property_block(block_name, b"CATContainer")
        + b"\x00" * (store.HDRLESS_BODY - len(fixtures_gen.storage_property_block(block_name, b"CATContainer")))
        + _self_named_catalog(block_name, inner_payload, corrupt_trailer=corrupt_trailer)
        + b"\x00" * 200
    )
    return fixtures_gen.build_catpart(
        header_dword=0x0000_0100,
        payload=block,
        pad_before_table=0x600,
    )


def _blocks_and_d8(data: bytes) -> tuple[list[tuple[int, str]], int]:
    return store.valid_blocks(data), struct.unpack_from(">I", data, 8)[0]


def _canonical_inner_body() -> bytes:
    """Extract the inner geometry body (between V5_CFV2 header and CB0001)."""
    canonical = fixtures_gen._geometry_store("geometry")
    return canonical[32 : canonical.index(fixtures_gen.NESTED_CB0001)]


def test_self_named_store_recovers_geometry_and_passes_l2(tmp_path: Path):
    """A valid geometry payload inside a self-named-tail CATIA catalog
    recovers via the secondary #810 pass and passes L2."""
    inner = _canonical_inner_body()
    part_bytes = _part_with_self_named_block(b"CATIA", inner)
    blocks, d8_outer = _blocks_and_d8(part_bytes)

    # Primary locators must NOT match this shape
    assert all(
        store.locate_store(part_bytes, blk, blocks, d8_outer, container=store.CONTAINER_OTHER) is None
        for blk, _ in blocks
    )

    # Secondary self-named locator locates it
    spans = store.locate_self_named_stores(part_bytes, blocks, d8_outer)
    assert len(spans) == 1
    assert spans[0].container == store.CONTAINER_OTHER
    assert spans[0].tail_law == store.TAIL_LAW_SELF_NAMED

    part = tmp_path / "self_named.CATPart"
    part.write_bytes(part_bytes)
    summary = build_export(part, tmp_path / "self_named.ply")
    validate(summary, load_schema("export-summary-v1"))
    assert summary["triangle_count"] == 12
    assert summary["vertex_count"] == 8
    assert summary["mesh"]["closed"] is True
    assert summary["mesh"]["manifold"] is True
    assert summary["store_recovery"] == {
        "container": "other-container",
        "tail_law": "self-named",
        "container_name": "CATIA",
    }
    assert _score_export(summary)["status"] == L2_PASS


def test_self_named_catalog_without_geometry_preserves_missing_geometry_store(tmp_path: Path):
    """Dual-catalog parts whose self-named catalog carries no geometry must
    fail closed with missing-geometry-store (never emit an empty mesh)."""
    part_bytes = _part_with_self_named_block(b"CATIA", b"\x00" * 128)
    blocks, d8_outer = _blocks_and_d8(part_bytes)
    assert len(store.locate_self_named_stores(part_bytes, blocks, d8_outer)) == 1

    part = tmp_path / "self_named_empty.CATPart"
    part.write_bytes(part_bytes)
    with pytest.raises(ExportError) as excinfo:
        build_export(part, tmp_path / "self_named_empty.ply")
    assert excinfo.value.error_class == "missing-geometry-store"


def test_self_named_catalog_malformed_trailer_fails_closed(tmp_path: Path):
    """A self-named catalog with C != D in its trailer is ignored."""
    inner = _canonical_inner_body()
    part_bytes = _part_with_self_named_block(b"CATIA", inner, corrupt_trailer=True)
    blocks, d8_outer = _blocks_and_d8(part_bytes)

    assert store.locate_self_named_stores(part_bytes, blocks, d8_outer) == []

    part = tmp_path / "self_named_bad.CATPart"
    part.write_bytes(part_bytes)
    with pytest.raises(ExportError) as excinfo:
        build_export(part, tmp_path / "self_named_bad.ply")
    assert excinfo.value.error_class == "missing-geometry-store"


def test_self_named_skips_named_probe_containers(tmp_path: Path):
    """Corrupted named-container stores (e.g. geometry-bad-nested-magic in
    CATStdCont) must not be bypassed by locate_self_named_stores."""
    part_bytes = fixtures_gen.build_fixture("part", seed=5, variant="geometry-bad-nested-magic")
    blocks, d8_outer = _blocks_and_d8(part_bytes)
    assert store.locate_self_named_stores(part_bytes, blocks, d8_outer) == []

    part = tmp_path / "bad_nested.CATPart"
    part.write_bytes(part_bytes)
    with pytest.raises(ExportError) as excinfo:
        build_export(part, tmp_path / "bad_nested.ply")
    assert excinfo.value.error_class == "missing-geometry-store"
