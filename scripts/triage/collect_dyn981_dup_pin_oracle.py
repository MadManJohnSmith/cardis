#!/usr/bin/env python3
"""Collect one ``dup_pin_oracle.py`` run per part into the dyn-981 per-part CSV.

``--runs`` holds one directory per part, named by sha256[:12], with the
oracle's stdout in ``log`` and its loops CSV.  Run::

    python scripts/triage/collect_dyn981_dup_pin_oracle.py --runs <dir>
"""
import argparse
import collections
import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/evidence/data/dyn-981-dup-pin-oracle-dev-parts.csv"
NUMBERS = ("loops", "battery_supported", "summary_dup_pin_loops", "curve_records",
           "skips_verified", "skips_corner", "skips_violated", "skips_undecided")
SLOTS = ("consistent", "conflict", "violated", "undecided")
LOOPS = ("verified", "partial", "violated", "undecided", "unpinnable")
LINE = re.compile(
    r"loops=(\d+) battery-supported=(\d+) summary-dup-pin-loops=(\d+) curves=(\d+) "
    r"skips\(v/c/x/u\)=(\d+)/(\d+)/(\d+)/(\d+) slots=(\{.*\})"
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", required=True, type=Path)
    args = parser.parse_args()
    fields = ["sha12", "finished", *NUMBERS,
              *(f"slots_{s}" for s in SLOTS), *(f"loops_{v}" for v in LOOPS)]
    rows = []
    for run in sorted(p for p in args.runs.iterdir() if p.is_dir()):
        row = dict.fromkeys(fields, "")
        row.update(sha12=run.name, finished="no")
        match = LINE.search((run / "log").read_text())
        if match:
            slots = json.loads(match.group(9))
            with (run / "dup-pin-oracle-loops.csv").open(newline="") as fh:
                verdicts = collections.Counter(r["verdict"] for r in csv.DictReader(fh))
            row.update(zip(NUMBERS, match.groups()[:8]), finished="yes")
            row.update({f"slots_{s}": slots[s] for s in SLOTS})
            row.update({f"loops_{v}": verdicts[v] for v in LOOPS})
        rows.append(row)
    with OUT.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
