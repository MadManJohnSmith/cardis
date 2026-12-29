"""Regression tests for split per-tab evidence JSON payloads and evidence.html."""

from __future__ import annotations

import csv
import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
EVIDENCE_HTML = SITE / "evidence.html"
EVIDENCE_DIR = SITE / "evidence-data"
MANIFEST_PATH = EVIDENCE_DIR / "manifest.json"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_evidence_html_has_no_sync_bundle_and_fetches_manifest() -> None:
    html = EVIDENCE_HTML.read_text(encoding="utf-8")
    assert not re.search(r'<script[^>]+src=["\']evidence-data\.js["\']', html)
    assert "evidence-data/manifest.json" in html
    assert "fetch(" in html
    assert not (SITE / "evidence-data.js").exists()


def test_manifest_and_per_tab_positional_arrays_match_csvs() -> None:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    tables = manifest["tables"]
    assert len(tables) == 12

    required_keys = {"id", "title", "note", "source", "columns", "row_count", "data"}
    total_tab_bytes = 0

    for entry in tables:
        assert required_keys.issubset(entry.keys())
        tab_path = SITE / entry["data"]
        assert tab_path.is_file(), f"missing per-tab file: {tab_path}"
        total_tab_bytes += tab_path.stat().st_size

        payload = json.loads(tab_path.read_text(encoding="utf-8"))
        assert set(payload.keys()) == {"columns", "rows"}
        assert isinstance(payload["columns"], list)
        assert isinstance(payload["rows"], list)
        assert payload["columns"] == entry["columns"]
        assert len(payload["rows"]) == entry["row_count"]

        for row in payload["rows"]:
            assert isinstance(row, list), f"{entry['id']} rows must be positional arrays"
            assert len(row) == len(payload["columns"])
            assert all(isinstance(cell, str) for cell in row)

        with (ROOT / entry["source"]).open(newline="", encoding="utf-8") as fh:
            csv_rows = list(csv.DictReader(fh))
        csv_cols = list(csv_rows[0].keys())
        assert payload["columns"] == csv_cols
        assert len(payload["rows"]) == len(csv_rows)
        for csv_row, json_row in zip(csv_rows, payload["rows"]):
            assert [str(csv_row[c]) for c in csv_cols] == json_row

    # Legacy evidence-data.js embedded JSON was 581,936 bytes; compact positional
    # arrays should reduce all 12 tables by at least 60% (< 232,774 bytes).
    assert total_tab_bytes < 232_774
    # Initial load (manifest + Tab 0) should cut the 582,027 B bundle by > 97%.
    tab0_bytes = (SITE / tables[0]["data"]).stat().st_size
    assert MANIFEST_PATH.stat().st_size + tab0_bytes < 15_000


def test_build_evidence_data_check_mode_passes() -> None:
    builder = _load_module("build_evidence_data", ROOT / "scripts" / "build_evidence_data.py")
    assert builder.main(["--check"]) == 0


def test_audit_site_remaining_evidence_mirror_passes() -> None:
    audit = _load_module("audit_site_remaining", ROOT / "scripts" / "audit_site_remaining.py")
    audit.CHECKS.clear()
    audit.audit_evidence()

    mirror_checks = [c for c in audit.CHECKS if c["check_id"].startswith("EVD-MIRROR-")]
    assert len(mirror_checks) == 12
    assert all(c["status"] == "PASS" for c in mirror_checks)
    assert all(c["status"] == "PASS" for c in audit.CHECKS)
