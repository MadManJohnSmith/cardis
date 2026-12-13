"""Pin dyn-806: N-103 (#802) supersedes exact rows of the dyn-142 recount chain.

The pre-N-103 checks CSVs stay byte-identical; dyn-806 writes superseding
copies that differ only in the N-103 rows, and the recounts check those
copies.  ``supersede`` must relabel only the exact N-103 ``MISMATCH``, so any
other drift (or a revert of N-103) still fails.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/build_dyn806_n103_supersedes_dyn142_recounts.py"
PRE_N103 = ROOT / "docs/evidence/data/dyn-802-dyn790-recount-checks.csv"


def _builder():
    spec = importlib.util.spec_from_file_location("dyn806_builder", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_superseding_copies_and_ledger_are_current() -> None:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--check"], cwd=ROOT, capture_output=True, text=True
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_copies_differ_from_the_pre_n103_csvs_only_in_the_delta_rows() -> None:
    b = _builder()
    assert len(b.DELTAS) == 34
    for name, delta in b.DELTAS.items():
        old = (b.DATA / name).read_text(encoding="utf-8").splitlines()
        new = b.superseding_csv(b.DATA / name).read_text(encoding="utf-8").splitlines()
        assert len(old) == len(new), name
        changed = {o.split(",", 1)[0] for o, n in zip(old, new) if o != n}
        assert changed == set(delta), name
        assert all(n.endswith(',"SUPERSEDED (N-103, #802)"') for o, n in zip(old, new) if o != n)


def _row(check_id: str, observed: str, result: str) -> dict[str, str]:
    return {"check_id": check_id, "observed": observed, "result": result}


def test_supersede_relabels_only_the_exact_n103_mismatch() -> None:
    b = _builder()
    before, after = b.ORDER["K110"]
    rows = [
        _row("K110", after, "MISMATCH"),
        _row("K031", "something else", "MISMATCH"),
        _row("K061", after, "MISMATCH"),
    ]
    out = b.supersede(rows, PRE_N103)
    assert [r["result"] for r in out] == [b.TAG, "MISMATCH", "MISMATCH"]
    # A revert of N-103 regenerates the old value as MATCH: not superseded,
    # so the recount no longer reproduces the superseding copy.
    assert b.supersede([_row("K110", before, "MATCH")], PRE_N103)[0]["result"] == "MATCH"


def test_as_published_maps_superseded_rows_back_to_the_pre_n103_match() -> None:
    b = _builder()
    before, after = b.ORDER["K110"]
    superseded = b.supersede([_row("K110", after, "MISMATCH")], PRE_N103)
    assert b.as_published(superseded, PRE_N103) == [_row("K110", before, "MATCH")]
