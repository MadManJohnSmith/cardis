#!/usr/bin/env python3
"""Build the dyn-965 CSV and the Result table of its note (issue #872).

Run::

    python scripts/triage/build_dyn965_patch_cache.py          # write both
    python scripts/triage/build_dyn965_patch_cache.py --check  # recompute, compare, write nothing
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-965-patch-cache.md"
CSV = ROOT / "docs/evidence/data/dyn-965-patch-cache.csv"
SLOW = ROOT / "docs/evidence/data/dyn-965-slow.csv"
BEGIN = "<!-- dyn-965:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-965:result-table:end -->"
FIELDS = ("measure", "base", "head")
LIMIT_S = 300.0


def build() -> list[dict[str, str]]:
    """Summary rows from the committed run CSV."""
    with SLOW.open(newline="") as handle:
        slow = list(csv.DictReader(handle))
    both = [r for r in slow if r["base_cpu_s"] and r["head_cpu_s"]]

    def row(measure: str, base: object, head: object) -> dict[str, str]:
        return {"measure": measure, "base": str(base), "head": str(head)}

    def under(side: str) -> int:
        return sum(1 for r in slow if r[side] and float(r[side]) < LIMIT_S)

    def peak(side: str) -> int:
        return max(int(r[side]) for r in both)

    return [
        row("slow parts run", len(slow), len(slow)),
        row("slow parts under the emitter cap, CPU time", under("base_cpu_s"), under("head_cpu_s")),
        row(
            "CPU s of the parts that ended on both sides",
            round(sum(float(r["base_cpu_s"]) for r in both), 1),
            round(sum(float(r["head_cpu_s"]) for r in both), 1),
        ),
        row("largest peak memory, MB", peak("base_peak_rss_mb"), peak("head_peak_rss_mb")),
        row("parts that ended on both sides", len(both), len(both)),
        row(
            "of them, same STEP, mesh and metadata",
            "",
            sum(1 for r in both if r["same_step_mesh_metadata"] == "true"),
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
            print(f"dyn-965: FAIL, out of date: {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-965: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-965: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
