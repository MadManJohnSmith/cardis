#!/usr/bin/env python3
"""Build the dyn-964 CSV and the Result table of its note (issue #872).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* docs/evidence/data/dyn-964-emitter-speed.csv
* the table between the markers under Result in
  docs/evidence/2027-01-01-dyn-964-emitter-speed.md

Run::

    python scripts/triage/build_dyn964_emitter_speed.py          # write both
    python scripts/triage/build_dyn964_emitter_speed.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn964_emitter_speed.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-964-emitter-speed.md"
CSV = ROOT / "docs/evidence/data/dyn-964-emitter-speed.csv"
BEGIN = "<!-- dyn-964:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-964:result-table:end -->"

FIELDS = ("measure", "base", "head")
SLOW = ROOT / "docs/evidence/data/dyn-964-slow.csv"
IDENTITY = ROOT / "docs/evidence/data/dyn-964-identity.csv"
LIMIT_S = 300.0


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def build() -> list[dict[str, str]]:
    """Summary rows from the two committed run CSVs."""
    slow = _read(SLOW)
    identity = _read(IDENTITY)
    both = [row for row in slow if row["base_cpu_s"] and row["head_cpu_s"]]

    def row(measure: str, base: object, head: object) -> dict[str, str]:
        return {"measure": measure, "base": str(base), "head": str(head)}

    def under(side: str) -> int:
        return sum(1 for r in slow if r[side] and float(r[side]) < LIMIT_S)

    def count(result: str) -> int:
        return sum(1 for r in identity if r["result"] == result)

    return [
        row("slow parts run", len(slow), len(slow)),
        row("slow parts under the emitter cap, CPU time", under("base_cpu_s"), under("head_cpu_s")),
        row(
            "CPU s of the slow parts that ended on both sides",
            round(sum(float(r["base_cpu_s"]) for r in both), 1),
            round(sum(float(r["head_cpu_s"]) for r in both), 1),
        ),
        row(
            "slow parts with the same STEP, mesh and metadata",
            "",
            sum(1 for r in slow if r["same_step_mesh_metadata"] == "true"),
        ),
        row("sample parts with the same output", "", count("same")),
        row("sample parts with another output", "", count("different")),
        row("sample parts stopped before they ended", "", count("not_finished_90s")),
    ]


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
            print(f"dyn-964: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-964: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-964: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
