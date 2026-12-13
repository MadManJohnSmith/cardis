"""N-401: full-Dev exact STEP CSVs, CI-safe (no corpus, no OCCT)."""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "triage" / "check_exact_step_n401_csvs.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_exact_step_n401_csvs_under_test", CHECKER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_committed_csvs_pass_checker():
    proc = subprocess.run([sys.executable, str(CHECKER)], cwd=ROOT, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "n401 CSVs ok" in proc.stdout


def test_worker_lost_exemption_is_narrow():
    checker = _load()
    parts = _rows(checker.PARTS)
    lost = [row for row in parts if checker.worker_lost(row)]
    assert len(lost) <= 1
    for row in lost:
        assert row["status"] == "validation_failed" and not row["rel_volume_err"]
    sample = dict(lost[0]) if lost else None
    if sample:
        sample["rel_volume_err"] = "0.5"
        assert not checker.worker_lost(sample)
        sample = dict(lost[0])
        sample["refusal"] = "rule3: volume"
        assert not checker.worker_lost(sample)


def test_segments_must_tile_the_dev_indexes():
    checker = _load()
    ok = {"shard_segments": "0-300@a;300-1381@b"}
    assert checker.check_segments(ok) == []
    for bad in ("0-300@a;301-1381@b", "0-300@a;299-1381@b", "0-1380@a", "10-1381@a", "0-1381"):
        assert checker.check_segments({"shard_segments": bad}), bad


def test_solo_table_names_every_timeout_and_lost_worker(tmp_path: Path):
    checker = _load()
    parts = _rows(checker.PARTS)
    solo = _rows(checker.SOLO)
    assert [(r["dev_index"], r["sha256"]) for r in solo] == checker.solo_expected_ids(parts)
    assert checker.check_solo(parts) == []
    broken = [dict(r) for r in solo]
    broken[0]["reproduced"] = "0" if broken[0]["reproduced"] == "1" else "1"
    tmp = tmp_path / "n401-solo-rerun.csv"
    with tmp.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=checker.builder.SOLO_HEADER, lineterminator="\n")
        writer.writeheader()
        writer.writerows(broken)
    assert any("reproduced flag" in f for f in checker.check_solo(parts, tmp))


def test_vs_dyn125_matches_the_headline():
    checker = _load()
    vs = _rows(checker.VS_DYN125)
    parts = _rows(checker.PARTS)
    exact = sum(row["status"] == "exact_ok" for row in parts)
    retained = sum(row["movement"] == "retained_exact" for row in vs)
    gained = sum(row["movement"] == "gained" for row in vs)
    assert retained + gained == exact
    assert all(row["movement"] in ("retained_exact", "gained", "lost", "still_failing") for row in vs)
