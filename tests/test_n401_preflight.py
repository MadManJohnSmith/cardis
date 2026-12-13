"""N-401 wrapper preflight: corpus-free checks of the resume validator."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "run_exact_step_n401_dev.py"


def _load():
    spec = importlib.util.spec_from_file_location("n401_preflight_under_test", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MANIFEST = [{"sha256": f"{i:064x}", "local_path": f"corpus/org/{i}.CATPart"} for i in range(3)]


def _exact(i: int) -> dict[str, object]:
    return {
        "part_id": MANIFEST[i]["sha256"],
        "split": "dev",
        "rel_path": MANIFEST[i]["local_path"],
        "status": "exact_ok",
        "refusal": None,
        "rule1_ok": True,
        "rule2_ok": True,
        "rule3_ok": True,
        "volume_mm3": 10.0,
        "mesh_volume_mm3": 10.0,
        "rel_volume_err": 0.0,
        "max_vertex_dist_mm": 0.0,
        "volume_tol_rel": 1e-6,
        "emit_ms": 1.0,
        "validate_ms": 2.0,
        "rss_mb": 10.0,
    }


def _worker_lost(i: int) -> dict[str, object]:
    row = _exact(i)
    row.update(
        status="validation_failed",
        refusal="worker: worker restart after timeout/crash; stderr tail: <none>",
        rule2_ok=False,
        rule3_ok=False,
        volume_mm3=None,
        rel_volume_err=None,
        max_vertex_dist_mm=None,
        volume_tol_rel=None,
    )
    return row


def _write(path: Path, rows: list[dict[str, object]]) -> Path:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def test_worker_lost_after_rule1_is_accepted_without_tolerance(tmp_path: Path):
    pre = _load()
    rows = pre.validate_resume_jsonl(_write(tmp_path / "r.jsonl", [_exact(0), _worker_lost(1)]), MANIFEST)
    assert len(rows) == 2


@pytest.mark.parametrize(
    "change",
    [
        {"rel_volume_err": 0.5},  # Rule 3 produced an operand
        {"max_vertex_dist_mm": 0.1},
        {"refusal": "validator: rule3 volume"},  # not a worker loss
        {"status": "error"},
    ],
)
def test_rule3_rows_still_need_their_tolerance(tmp_path: Path, change: dict[str, object]):
    pre = _load()
    row = _worker_lost(0)
    row.update(change)
    with pytest.raises(pre.PreflightError, match="without a tolerance"):
        pre.validate_resume_jsonl(_write(tmp_path / "r.jsonl", [row]), MANIFEST)


def test_exact_row_without_tolerance_is_rejected(tmp_path: Path):
    pre = _load()
    row = _exact(0)
    row["volume_tol_rel"] = None
    with pytest.raises(pre.PreflightError, match="without a tolerance"):
        pre.validate_resume_jsonl(_write(tmp_path / "r.jsonl", [row]), MANIFEST)
