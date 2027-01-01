#!/usr/bin/env python3
"""The verdict table of the dyn-948 note, from its committed CSV (no corpus).

Run::

    python scripts/triage/build_dyn948_l2_no_face_census.py          # write the table
    python scripts/triage/build_dyn948_l2_no_face_census.py --check  # compare, write nothing
"""

from __future__ import annotations

import argparse
import collections
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-948-l2-no-face-census.md"
CSV = ROOT / "docs/evidence/data/dyn-948-l2-no-face-census.csv"
BLOCK = re.compile(r"(<!-- dyn-948:result-table:begin[^\n]*-->\n).*?(<!-- dyn-948:result-table:end -->)", re.S)


def table() -> str:
    with CSV.open(newline="", encoding="utf-8") as handle:
        counts = collections.Counter(row["verdict"] for row in csv.DictReader(handle))
    lines = ["| verdict | parts |", "|---|---:|"]
    lines += [f"| {verdict} | {parts} |" for verdict, parts in counts.most_common()]
    lines.append(f"| **all** | {sum(counts.values())} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    text = NOTE.read_text(encoding="utf-8")
    new, found = BLOCK.subn(lambda m: m.group(1) + table() + m.group(2), text)
    if not found:
        print("table markers missing", file=sys.stderr)
        return 1
    if args.check:
        if new != text:
            print("dyn-948 table is stale", file=sys.stderr)
            return 1
        return 0
    NOTE.write_text(new, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
