"""Part-by-part comparison of two exact-STEP runs (scripts/agents/cohort_compare.py)."""

from __future__ import annotations

import csv
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts" / "agents"), str(ROOT / "scripts" / "triage")]

import cohort_compare as cc  # noqa: E402
import exact_step_corpus_run as runner  # noqa: E402
import exact_step_validate as esv  # noqa: E402


def row(status: str, refusal: str | None = None) -> dict:
    return {"status": status, "refusal": refusal}


EXACT, REFUSED = row("exact_ok"), row("emitter_refused", "edge-spline-exceeded")


@pytest.mark.parametrize(
    ("base", "arm", "expected"),
    [
        (REFUSED, EXACT, "gained"),
        (EXACT, REFUSED, "lost"),
        (REFUSED, row("emitter_refused", "open-shell"), "changed"),
        (REFUSED, dict(REFUSED), "same"),
        (EXACT, dict(EXACT), "same"),
        (None, EXACT, "no-base"),
        (EXACT, None, "missing"),
    ],
)
def test_delta(base: dict | None, arm: dict | None, expected: str) -> None:
    assert cc.delta(base, arm) == expected


# Answers the validator's readiness ping, then hangs on the first solid.
HUNG_WORKER = f"""#!{sys.executable}
import json, sys, time
for line in sys.stdin:
    if json.loads(line)["op"] == "ping":
        print(json.dumps({{"ok": True}}), flush=True)
    else:
        time.sleep(60)
"""


def _hung_part(side: str, tmp_path: Path) -> dict:
    """The row the corpus runner writes when the emitter or the OCCT worker hangs."""
    python = tmp_path / "python"
    python.write_text(HUNG_WORKER, encoding="utf-8")
    python.chmod(0o755)
    face = SimpleNamespace(entity="PLANE", provenance="fitted", rms_mm=0.0, max_mm=0.0)
    solid = SimpleNamespace(step_text="x", faces=[face], refusal=None, chord_vol_tol_rel=1e-6)

    def emit(path: Path) -> SimpleNamespace:
        if side == "emitter":
            time.sleep(60)
        return solid

    item = {"part_id": "a" * 64, "split": "dev", "rel_path": "x.CATPart"}
    with esv.PersistentOCCTValidator(occ_python=python, timeout_s=0.2) as validator:
        return runner._process_part(item, 0, emit, validator, None, False, tmp_path, tmp_path, part_timeout_s=0.2)


@pytest.mark.parametrize("side", ["emitter", "worker"])
def test_a_part_that_hung_is_neither_gained_nor_lost(side: str, tmp_path: Path) -> None:
    hung = _hung_part(side, tmp_path)
    assert hung["status"] != "exact_ok" and "timeout" in hung["refusal"]
    assert cc.delta(EXACT, hung) == cc.delta(hung, EXACT) == "timeout"
    assert cc.delta(hung, REFUSED) == "changed"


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


def _manifest_ids(split: str, kind: str = "part") -> list[str]:
    with cc.MANIFEST.open(newline="", encoding="utf-8") as f:
        return [r["sha256"][:12] for r in csv.DictReader(f) if (r["split"], r["kind"]) == (split, kind)]


def test_select_writes_dev_parts_and_refuses_the_rest(tmp_path: Path) -> None:
    dev, held_out, products = _manifest_ids("dev"), _manifest_ids("held-out"), _manifest_ids("dev", "product")
    assert dev and held_out and products
    cc.select(dev[:2], cc.MANIFEST, tmp_path)
    assert sorted(p.stem for p in tmp_path.iterdir()) == sorted(dev[:2])
    for refused in (held_out[0], products[0]):
        with pytest.raises(SystemExit, match=refused):
            cc.select([dev[0], refused], cc.MANIFEST, tmp_path)
