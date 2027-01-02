#!/usr/bin/env python3
"""Build the dyn-1013 CSV and the Result table of its note (issue #871).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* docs/evidence/data/dyn-1013-mesh-holes.csv
* the table between the markers under Result in
  docs/evidence/2027-01-02-dyn-1013-mesh-holes.md

Run::

    python scripts/triage/build_dyn1013_mesh_holes.py          # write both
    python scripts/triage/build_dyn1013_mesh_holes.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn1013_mesh_holes.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-02-dyn-1013-mesh-holes.md"
CSV = ROOT / "docs/evidence/data/dyn-1013-mesh-holes.csv"
BEGIN = "<!-- dyn-1013:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-1013:result-table:end -->"

RUNS = ROOT / "docs/evidence/data/dyn-1013-mesh-holes-runs.csv"
FIELDS = (
    "sha12", "reason", "boundary_edges", "refused_triangles", "refused_blocked",
    "boundary_on_refused", "addable", "boundary_after_adding", "rim_to_stored_edge_mm",
)


def reason(run: dict[str, str]) -> str:
    """Why the part's reference mesh stays open, from the measured counts."""
    if int(run["refused_triangles"]) == 0:
        return "no-triangle-refused"
    if int(run["boundary_after_adding"]) == int(run["boundary_edges"]):
        return "manifold-guard-nothing-fits"
    return "manifold-guard-open-after-partial"


def build() -> list[dict[str, str]]:
    """One row per part of the committed runs, with its reason."""
    with RUNS.open(newline="", encoding="utf-8") as handle:
        return [{f: reason(run) if f == "reason" else run[f] for f in FIELDS} for run in csv.DictReader(handle)]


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
            print(f"dyn-1013: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-1013: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-1013: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
