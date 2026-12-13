import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/recount_dyn763_rederive744_palmdown.py"
OUT = ROOT / "docs/evidence/data/dyn-763-dyn744-recount-checks.csv"
TARGET = ROOT / "docs/evidence/data/dyn-744-dyn669-recount-checks.csv"


def test_dyn763_recount_reproduces_dyn744():
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)], capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 0, proc.stderr
    assert "91/91 checks MATCH" in proc.stdout

    with OUT.open(newline="", encoding="utf-8") as fh:
        mine = list(csv.DictReader(fh))
    with TARGET.open(newline="", encoding="utf-8") as fh:
        reference = list(csv.DictReader(fh))

    assert len(mine) == 91
    assert [r["check_id"] for r in mine] == [r["check_id"] for r in reference]
    assert all(r["result"] == "MATCH" for r in mine)
    assert all(r["observed"] == r["expected"] for r in mine)
    assert [r["expected"] for r in mine] == [r["expected"] for r in reference]
