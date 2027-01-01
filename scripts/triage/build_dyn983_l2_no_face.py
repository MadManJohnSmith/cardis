#!/usr/bin/env python3
"""The tables of the dyn-983 note, from its committed CSVs (no corpus).

Run::

    python scripts/triage/build_dyn983_l2_no_face.py          # write the tables
    python scripts/triage/build_dyn983_l2_no_face.py --check  # compare, write nothing

The scan itself is ``scan_dyn983_l2_no_face.py``; ``--check`` also asks that
every committed verdict is the one its measured row supports.
"""

from __future__ import annotations

import argparse
import collections
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts/triage"), str(ROOT / "src")]

from scan_dyn983_l2_no_face import verdict  # noqa: E402

NOTE = ROOT / "docs/evidence/2027-01-01-dyn-983-l2-no-face-rescan.md"
SCAN = ROOT / "docs/evidence/data/dyn-983-l2-no-face-scan.csv"
OLD = ROOT / "docs/evidence/data/dyn-948-l2-no-face-census.csv"


def _rows(path: Path) -> dict[str, dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["sha12"]: row for row in csv.DictReader(handle)}


def tables(scan: dict, old: dict) -> dict[str, str]:
    pairs = collections.Counter((old[s]["verdict"], scan[s]["verdict"]) for s in old)
    match = ["| dyn-948 verdict | this scan | parts |", "|---|---|---:|"]
    match += [f"| {a} | {b} | {n} |" for (a, b), n in sorted(pairs.items())]
    match.append(f"| **all** | | {len(old)} |")
    differ = ["| sha12 | dyn-948 | this scan | wires | points | unused sweeps |", "|---|---|---|---:|---:|---:|"]
    differ += [
        f"| `{s}` | {old[s]['verdict']} | {r['verdict']} | {r['wires']} | {r['points']} | {r['unused_sweeps']} |"
        for s, r in scan.items()
        if r["verdict"] != old[s]["verdict"]
    ]
    return {"match": "\n".join(match) + "\n", "differ": "\n".join(differ) + "\n"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    scan, old = _rows(SCAN), _rows(OLD)
    if scan.keys() != old.keys():
        print("the scan and dyn-948 do not hold the same parts", file=sys.stderr)
        return 1
    wrong = [s for s, row in scan.items() if verdict(row | {"magic": int(row["magic"])}) != row["verdict"]]
    if wrong:
        print(f"verdicts that their row does not support: {wrong}", file=sys.stderr)
        return 1
    text = new = NOTE.read_text(encoding="utf-8")
    for name, table in tables(scan, old).items():
        block = re.compile(rf"(<!-- dyn-983:{name}:begin[^\n]*-->\n).*?(<!-- dyn-983:{name}:end -->)", re.S)
        new, found = block.subn(lambda m: m.group(1) + table + m.group(2), new)
        if not found:
            print(f"markers of table {name} missing", file=sys.stderr)
            return 1
    if args.check:
        if new != text:
            print("dyn-983 tables are stale", file=sys.stderr)
            return 1
        return 0
    NOTE.write_text(new, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
