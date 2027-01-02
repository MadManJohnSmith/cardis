#!/usr/bin/env python3
"""Build the dyn-1011 CSV and the Result table of its note (issue #872).

Run::

    python scripts/triage/build_dyn1011_exact_store_memory.py          # write both
    python scripts/triage/build_dyn1011_exact_store_memory.py --check  # recompute, compare, write nothing
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-02-dyn-1011-exact-store-memory.md"
CSV = ROOT / "docs/evidence/data/dyn-1011-exact-store-memory.csv"
RUNS = ROOT / "docs/evidence/data/dyn-1011-exact-store-memory-runs.csv"
BEGIN = "<!-- dyn-1011:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-1011:result-table:end -->"
FIELDS = ("measure", "base", "head")


def build() -> list[dict[str, str]]:
    """Summary rows from the committed run CSV."""
    with RUNS.open(newline="") as handle:
        runs = list(csv.DictReader(handle))

    def row(measure: str, base: object, head: object) -> dict[str, str]:
        return {"measure": measure, "base": str(base), "head": str(head)}

    def peaks(side: str) -> list[int]:
        return [int(r[f"{side}_peak_mb"]) for r in runs]

    def seconds(side: str) -> float:
        return round(sum(float(r[f"{side}_cpu_s"]) for r in runs), 1)

    return [
        row("parts run", len(runs), len(runs)),
        row("largest peak memory, MB", max(peaks("base")), max(peaks("head"))),
        row("sum of the peaks, MB", sum(peaks("base")), sum(peaks("head"))),
        row("CPU s", seconds("base"), seconds("head")),
        row(
            "parts with the same STEP, metadata and refusal",
            "",
            sum(1 for r in runs if r["same_step_and_metadata"] == "true"),
        ),
    ]


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render_table(rows: list[dict[str, str]]) -> str:
    lines = ["| " + " | ".join(FIELDS) + " |", "|" + "---|" * len(FIELDS)]
    lines += ["| " + " | ".join(row[f] for f in FIELDS) + " |" for row in rows]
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
    want = {
        CSV: render_csv(rows),
        NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows)),
    }
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(f"dyn-1011: FAIL, out of date: {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-1011: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-1011: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
