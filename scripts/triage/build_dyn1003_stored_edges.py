#!/usr/bin/env python3
"""Build the dyn-1003 CSV and the Result table of its note (issue #1895).

* docs/evidence/data/dyn-1003-stored-edges.csv
* the table between the markers under Result in
  docs/evidence/2027-01-02-dyn-1003-stored-edges.md

Run::

    python scripts/triage/build_dyn1003_stored_edges.py          # write both
    python scripts/triage/build_dyn1003_stored_edges.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn1003_stored_edges.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-02-dyn-1003-stored-edges.md"
CSV = ROOT / "docs/evidence/data/dyn-1003-stored-edges.csv"
BEGIN = "<!-- dyn-1003:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-1003:result-table:end -->"


PARTS = ROOT / "docs/evidence/data/dyn-1003-stored-edges-parts.csv"
POPULATION = ROOT / "docs/evidence/data/dyn-1003-dev-status.csv"
FIELDS = ("measure", "before", "after")
#: The limit of #1895 in mm, with the rounding of a distance equal to it.
LIMIT = 1e-3 + 1e-9
GROUPS = {
    "settled": "that the writer corrects",
    "at-limit": "at 0.001000000 mm",
    "facet-corner": "where the facet corners hold the edge",
    "surfaces-apart": "where the two surfaces are too far apart",
}


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def build() -> list[dict[str, str]]:
    """Counts over the Dev population, then over the parts with a wide edge."""
    population, parts = _rows(POPULATION), _rows(PARTS)
    sides = ("before", "after")

    def row(measure: str, count) -> dict[str, str]:
        return {"measure": measure, **{side: str(count(side)) for side in sides}}

    exact = {side: [p for p in population if p[side] == "exact_ok"] for side in sides}
    rows = [row("Dev parts exact_ok in the runs compared", lambda s: len(exact[s]))]
    rows += [
        row(
            f"of them with an edge over {text} mm from the surface of its face",
            lambda s, limit=limit: sum(float(p[f"{s}_mm"]) > limit for p in exact[s]),
        )
        for text, limit in (("0.001", LIMIT), ("0.002", 2e-3), ("0.005", 5e-3), ("0.01", 1e-2))
    ]
    for group, text in GROUPS.items():
        here = [p for p in parts if p["group"] == group]
        rows.append(
            row(
                f"parts {text}: edge over the limit",
                lambda s, here=here: sum(float(p[f"{s}_mm"]) > LIMIT for p in here),
            )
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
            print(f"dyn-1003: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-1003: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-1003: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
