#!/usr/bin/env python3
"""Build the dyn-1001 CSV and the Result table of its note (issue #1895).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* docs/evidence/data/dyn-1001-far-edges.csv
* the table between the markers under Result in
  docs/evidence/2027-01-02-dyn-1001-far-edges.md

Run::

    python scripts/triage/build_dyn1001_far_edges.py          # write both
    python scripts/triage/build_dyn1001_far_edges.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn1001_far_edges.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-02-dyn-1001-far-edges.md"
CSV = ROOT / "docs/evidence/data/dyn-1001-far-edges.csv"
BEGIN = "<!-- dyn-1001:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-1001:result-table:end -->"


PARTS = ROOT / "docs/evidence/data/dyn-1001-far-edges-parts.csv"
POPULATION = ROOT / "docs/evidence/data/dyn-1001-dev-status.csv"
FIELDS = ("measure", "before", "after")
#: Limits of the distance from an edge to the surface of its own face, in mm.
LIMITS = (0.001, 0.01, 0.1, 1.0)


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def build() -> list[dict[str, str]]:
    """Counts over the parts with a far edge, then over the Dev population."""
    parts = _rows(PARTS)
    sides = ("before", "after")

    def row(measure: str, count) -> dict[str, str]:
        return {"measure": measure, **{side: str(count(side)) for side in sides}}

    rows = [
        row("parts where the writer finds an edge that left its face", lambda _side: len(parts)),
        row("of them exact_ok", lambda s: sum(p[f"{s}_status"] == "exact_ok" for p in parts)),
        row("of them written from the stored solid",
            lambda s: sum(p[f"{s}_road"] in ("stored_solids", "framed_solids") for p in parts)),
        row("fitted faces in them", lambda s: sum(int(p[f"{s}_fitted"]) for p in parts)),
    ]
    rows += [
        row(f"of them with an edge over {limit:g} mm from its surface",
            lambda s, limit=limit: sum(float(p[f"{s}_mm"]) > limit for p in parts))
        for limit in LIMITS
    ]
    population = _rows(POPULATION)
    rows.append(row("Dev parts exact_ok in the runs compared",
                    lambda s: sum(p[s] == "exact_ok" for p in population)))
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
            print(f"dyn-1001: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-1001: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-1001: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
