"""CI-safe pin for the dyn-802 independent recount of dyn-790.

Regenerates the checks into a tmp file and compares byte-for-byte with the
committed CSV. The recount reads committed CSV/JSON only (no corpus
payload, no held-out v2 file). Exactly two rows are not MATCH, both
already documented by dyn-790/dyn-750/dyn-726/dyn-716/dyn-706/dyn-694/
dyn-684/dyn-670/dyn-657/dyn-642/dyn-625: the stale ``header.py:46`` guard
citation (STALE) and the crash label superseded at HEAD by dyn-169
(SUPERSEDED).
"""

from __future__ import annotations

import csv
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/recount_dyn802_dyn790_via_collect_all_dict_and_tokenize.py"
CHECKS = ROOT / "docs/evidence/data/dyn-802-dyn790-recount-checks.csv"
#: N-103 (#802) superseded the K/C rows listed by dyn-806; CHECKS stays the
#: pre-N-103 snapshot and the recount now regenerates this copy.
CURRENT = ROOT / "docs/evidence/data/dyn-806-n103-supersedes-dyn142-recounts/dyn-802-dyn790-recount-checks.csv"


def test_checks_csv_regenerates_byte_for_byte(tmp_path: Path) -> None:
    out = tmp_path / "checks.csv"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out.read_bytes() == CURRENT.read_bytes()


def test_only_documented_rows_are_not_match() -> None:
    with CHECKS.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    tally = Counter(row["result"].split(" ")[0] for row in rows)
    assert tally == {"MATCH": len(rows) - 2, "STALE": 1, "SUPERSEDED": 1}
    flagged = {row["subject"] for row in rows if row["result"] != "MATCH"}
    assert flagged == {"header.py", "4097889236a2"}
