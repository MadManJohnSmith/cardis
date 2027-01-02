#!/usr/bin/env python3
"""Build the dyn-994 CSV and the Result table of its note (issue #836).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* docs/evidence/data/dyn-994-sweep-profiles.csv
* the table between the markers under Result in
  docs/evidence/2027-01-02-dyn-994-sweep-profiles.md

Run::

    python scripts/triage/build_dyn994_sweep_profiles.py          # write both
    python scripts/triage/build_dyn994_sweep_profiles.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn994_sweep_profiles.py
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-02-dyn-994-sweep-profiles.md"
CSV = ROOT / "docs/evidence/data/dyn-994-sweep-profiles.csv"
BEGIN = "<!-- dyn-994:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-994:result-table:end -->"

RUNS = ROOT / "docs/evidence/data/dyn-994-sweep-profiles-exact.csv"
FIELDS = ("dyn980_status", "head_status", "parts")


def build() -> list[dict[str, str]]:
    """Parts by their status in dyn-980 and their status on the change."""
    with RUNS.open(newline="") as handle:
        runs = list(csv.DictReader(handle))
    found = collections.Counter((r["dyn980_status"], r["head_status"]) for r in runs)
    rows = [
        {"dyn980_status": before, "head_status": after, "parts": str(count)}
        for (before, after), count in sorted(found.items())
    ]
    rows.append({"dyn980_status": "total", "head_status": "", "parts": str(len(runs))})
    return rows


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render_table(rows: list[dict[str, str]]) -> str:
    def cell(value: object) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(FIELDS) + " |", "|" + "---|" * len(FIELDS)]
    lines += ["| " + " | ".join(cell(row[f]) for f in FIELDS) + " |" for row in rows]
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    """The note with the text between BEGIN and END replaced by the table."""
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    rows = build()
    want = {CSV: render_csv(rows), NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows))}
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(f"dyn-994: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-994: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-994: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
