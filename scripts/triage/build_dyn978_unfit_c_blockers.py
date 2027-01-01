#!/usr/bin/env python3
"""Build the dyn-978 CSV and the Result table of its note (issue #846).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* docs/evidence/data/dyn-978-unfit-c-blockers.csv
* the table between the markers under Result in
  docs/evidence/2027-01-01-dyn-978-unfit-c-blockers.md

Run::

    python scripts/triage/build_dyn978_unfit_c_blockers.py          # write both
    python scripts/triage/build_dyn978_unfit_c_blockers.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn978_unfit_c_blockers.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-978-unfit-c-blockers.md"
CSV = ROOT / "docs/evidence/data/dyn-978-unfit-c-blockers.csv"
BEGIN = "<!-- dyn-978:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-978:result-table:end -->"

# TODO: the CSV columns.
PARTS = ROOT / "docs/evidence/data/dyn-978-unfit-c-parts.csv"
FIELDS = ("blocker", "parts", "float32_spacing_above_rule3")


RULE3_MM = 0.001


def build() -> list[dict[str, str]]:
    """Parts per blocker, and how many of them have a coarse float32 mesh."""
    with PARTS.open(newline="") as handle:
        parts = list(csv.DictReader(handle))
    found: dict[str, list[dict[str, str]]] = {}
    for part in parts:
        blocker = part["outcome"]
        if blocker in ("unfitted-faces", "emitter-timeout", "fit-budget-exceeded"):
            blocker = f"{blocker}, stored road: {part['stored_road_refusal']}".removesuffix(
                ", stored road: "
            )
        found.setdefault(blocker, []).append(part)
    rows = [
        {
            "blocker": blocker,
            "parts": str(len(members)),
            "float32_spacing_above_rule3": str(
                sum(float(m["float32_spacing_mm"]) > RULE3_MM for m in members)
            ),
        }
        for blocker, members in sorted(found.items(), key=lambda item: (-len(item[1]), item[0]))
    ]
    rows.append(
        {
            "blocker": "total",
            "parts": str(len(parts)),
            "float32_spacing_above_rule3": str(
                sum(float(m["float32_spacing_mm"]) > RULE3_MM for m in parts)
            ),
        }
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
            print(f"dyn-978: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-978: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-978: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
