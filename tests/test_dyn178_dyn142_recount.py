"""CI-safe pin for the dyn-178 independent recount of dyn-142/dyn-154.

Regenerates the recount checks into a tmp file and compares byte-for-byte
with the committed checks CSV. The audit exits 1 by design: exactly one
mismatch (C140), the stale ``header.py:46`` guard citation inherited from
dyn-142 and already documented by dyn-154. Every CSV+manifest headline
must MATCH.
"""

from __future__ import annotations

import csv
import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "audit_dyn142_recount.py"
DATA = ROOT / "docs" / "evidence" / "data"
CHECKS = DATA / "dyn-178-dyn142-recount-checks.csv"
#: N-103 (#802) superseded the K/C rows listed by dyn-806; CHECKS stays the
#: pre-N-103 snapshot and the recount now regenerates this copy.
CURRENT = ROOT / "docs/evidence/data/dyn-806-n103-supersedes-dyn142-recounts/dyn-178-dyn142-recount-checks.csv"
DYN142 = DATA / "dyn-142-l1-fails.csv"
DYN154 = DATA / "dyn-154-l1-crash.csv"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"


def _run(tmp_out: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(tmp_out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_regeneration_matches_committed_checks(tmp_path: Path) -> None:
    out = tmp_path / "checks.csv"
    proc = _run(out)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert out.read_text(encoding="utf-8") == CURRENT.read_text(encoding="utf-8")


def test_exactly_one_documented_mismatch() -> None:
    rows = _rows(CHECKS)
    assert len(rows) == 148
    mismatches = [r for r in rows if r["result"] == "MISMATCH"]
    assert len(mismatches) == 1
    (only,) = mismatches
    assert only["check_id"] == "C140"
    assert only["category"] == "source_citation"
    assert only["expected"] == "46"
    assert all(r["result"] == "MATCH" for r in rows if r["category"] != "source_citation")


def test_dyn142_frame_recounted_independently() -> None:
    dyn = _rows(DYN142)
    assert len(dyn) == 6
    assert sum(1 for r in dyn if r["classification"] == "missing-invariant") == 5
    assert sum(1 for r in dyn if r["classification"] == "crash") == 1
    assert all(r["magic_ok"] == "no" for r in dyn)

    man = _rows(MANIFEST)
    dev_no = {r["sha256"] for r in man if r["split"] == "dev" and r["magic_ok"] == "no"}
    assert dev_no == {r["sha256"] for r in dyn}
    assert int(sum(1 for r in dyn if int(r["size_bytes"]) < 32)) == 1


def test_dyn154_crash_join() -> None:
    dyn = _rows(DYN142)
    (crash,) = [r for r in dyn if r["classification"] == "crash"]
    (d154,) = _rows(DYN154)
    assert d154["sha256"] == crash["sha256"]
    assert d154["sha256"] == hashlib.sha256(b"placeholder").hexdigest()
    assert crash["path"] == "templates/AssemblyTemplate.CATProduct"
    assert crash["size_bytes"] == "11"
    assert d154["magic_prefix"] == crash["magic"] == "placehol"
