"""Regression tests for buffer-length guards in ``catpart.geometry.store.block_name``."""

from __future__ import annotations

from pathlib import Path

import pytest

from catpart.cli import main_export
from catpart.geometry import build_export
from catpart.geometry.errors import ExportError
from catpart.geometry.store import block_name, valid_blocks

REPO_ROOT = Path(__file__).resolve().parents[1]
FUZZ_DIR = REPO_ROOT / "tests" / "fixtures" / "fuzz"

TRUNC72 = (
    b"V5_CFV2\x00"
    + b"\x00" * 24
    + b"CATStoragePropertyCATUnicodeString\xa0\x02\x00\x00\x00\x00"
)
TRUNC73 = TRUNC72 + b"\x34"


@pytest.mark.parametrize("payload,expected_len", [(TRUNC72, 72), (TRUNC73, 73)])
def test_block_name_rejects_truncated_headers(payload: bytes, expected_len: int) -> None:
    assert len(payload) == expected_len
    assert block_name(payload, 32) == ("", False)
    assert valid_blocks(payload) == []


@pytest.mark.parametrize(
    "fixture_name",
    [
        "store-span-block-name-eof-at-22.bin",
        "store-span-block-name-eof-at-23.bin",
    ],
)
def test_fuzz_reproducers_do_not_raise_index_error(fixture_name: str) -> None:
    data = (FUZZ_DIR / fixture_name).read_bytes()
    assert valid_blocks(data) == []


@pytest.mark.parametrize("payload", [TRUNC72, TRUNC73])
def test_export_cli_returns_classified_error_on_truncated_block_name(
    tmp_path: Path, capsys, payload: bytes
) -> None:
    in_path = tmp_path / "trunc.CATPart"
    out_path = tmp_path / "out.ply"
    in_path.write_bytes(payload)

    with pytest.raises(ExportError) as exc_info:
        build_export(in_path, out_path)
    assert exc_info.value.error_class == "missing-geometry-store"

    code = main_export([str(in_path), "-o", str(out_path)])
    captured = capsys.readouterr()
    assert code != 0
    assert "missing-geometry-store" in captured.err
    assert "IndexError" not in captured.err
    assert not out_path.exists()
