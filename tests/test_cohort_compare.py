"""Part-by-part comparison of two exact-STEP runs (scripts/agents/cohort_compare.py)."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "agents"))

import cohort_compare as cc  # noqa: E402


def row(status: str, refusal: str | None = None) -> dict:
    return {"status": status, "refusal": refusal}


EXACT, REFUSED = row("exact_ok"), row("emitter_refused", "edge-spline-exceeded")
TIMEOUT = row("error", "timeout: emitter exceeded 300s")


@pytest.mark.parametrize(
    ("base", "arm", "expected"),
    [
        (REFUSED, EXACT, "gained"),
        (EXACT, REFUSED, "lost"),
        (EXACT, TIMEOUT, "timeout"),
        (TIMEOUT, EXACT, "timeout"),
        (TIMEOUT, REFUSED, "changed"),
        (REFUSED, row("emitter_refused", "open-shell"), "changed"),
        (REFUSED, dict(REFUSED), "same"),
        (EXACT, dict(EXACT), "same"),
        (None, EXACT, "no-base"),
        (EXACT, None, "missing"),
    ],
)
def test_delta(base: dict | None, arm: dict | None, expected: str) -> None:
    assert cc.delta(base, arm) == expected


def test_compare_lists_every_requested_part(tmp_path: Path) -> None:
    ids = ["a" * 12, "b" * 12, "c" * 12]
    arm, base = tmp_path / "arm.jsonl", tmp_path / "base.jsonl"
    rows = [{"part_id": "a" * 64, **REFUSED}, {"part_id": "a" * 64, **EXACT}]
    arm.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    base.write_text(json.dumps({"part_id": "a" * 64, **REFUSED}) + "\n", encoding="utf-8")
    out = tmp_path / "compare.csv"
    assert cc.main(["compare", "--ids", ",".join(ids), "--arm", str(arm), "--base", str(base), "--out", str(out)]) == 0
    with out.open(newline="", encoding="utf-8") as f:
        assert [(r["sha12"], r["delta"]) for r in csv.DictReader(f)] == [
            (ids[0], "gained"), (ids[1], "missing"), (ids[2], "missing"),
        ]


def _manifest_ids(split: str) -> list[str]:
    with cc.MANIFEST.open(newline="", encoding="utf-8") as f:
        return [r["sha256"][:12] for r in csv.DictReader(f) if r["split"] == split]


def test_select_writes_dev_parts_and_refuses_held_out_ones(tmp_path: Path) -> None:
    dev, held_out = _manifest_ids("dev"), _manifest_ids("held-out")
    assert dev and held_out
    cc.select(dev[:2], cc.MANIFEST, tmp_path)
    assert sorted(p.stem for p in tmp_path.iterdir()) == sorted(dev[:2])
    with pytest.raises(SystemExit, match=held_out[0]):
        cc.select([dev[0], held_out[0]], cc.MANIFEST, tmp_path)
