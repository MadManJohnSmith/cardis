#!/usr/bin/env python3
"""Build the dyn-957 CSV and the Result table of its note (issue #798).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* docs/evidence/data/dyn-957-mesh-export-speed.csv
* the table between the markers under Result in
  docs/evidence/2027-01-01-dyn-957-mesh-export-speed.md

Run::

    python scripts/triage/build_dyn957_mesh_export_speed.py          # write both
    python scripts/triage/build_dyn957_mesh_export_speed.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn957_mesh_export_speed.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-957-mesh-export-speed.md"
CSV = ROOT / "docs/evidence/data/dyn-957-mesh-export-speed.csv"
BEGIN = "<!-- dyn-957:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-957:result-table:end -->"

RUNS = ROOT / "docs/evidence/data/dyn-957-runs.csv"
PARTS = ROOT / "docs/evidence/data/dyn-957-all-dev.csv"
ARMS = ("base", "new", "am", "both")
FIELDS = ("key", "value")


def build() -> list[dict[str, str]]:
    """Totals of the two committed raw CSVs, in a stable order."""
    with RUNS.open(newline="", encoding="utf-8") as fh:
        runs = list(csv.DictReader(fh))
    with PARTS.open(newline="", encoding="utf-8") as fh:
        parts = list(csv.DictReader(fh))
    rows: list[dict[str, str]] = []

    def add(key: str, value: object) -> None:
        rows.append({"key": key, "value": str(value)})

    top = {r["sha12"] for r in runs}
    add("slowest parts timed", len(top))
    for arm in ARMS:
        totals = [
            sum(float(r["export_s"]) for r in runs if r["arm"] == arm and r["rep"] == rep)
            for rep in sorted({r["rep"] for r in runs})
        ]
        add(f"slowest parts, export s, {arm}, mean of runs", f"{sum(totals) / len(totals):.1f}")
        add(f"slowest parts, export s, {arm}, min-max", f"{min(totals):.1f}-{max(totals):.1f}")
    add("Dev files run", len(parts))
    for command in ("inspect", "export"):
        for arm in ("base", "new", "both"):
            total = sum(float(r[f"{command}_{arm}_s"] or 0) for r in parts)
            add(f"all files, {command} s, {arm}, one run", f"{total:.1f}")
        add(
            f"{command} outputs that differ from base (new or both)",
            sum(r[f"{command}_same"] != "True" for r in parts),
        )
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
            print(f"dyn-957: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-957: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-957: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
