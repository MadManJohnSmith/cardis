#!/usr/bin/env python3
"""Build the dyn-995 CSV and the Result table of its note (issue #871).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* docs/evidence/data/dyn-995-hull-prefilter.csv
* the table between the markers under Result in
  docs/evidence/2027-01-02-dyn-995-hull-prefilter.md

Run::

    python scripts/triage/build_dyn995_hull_prefilter.py          # write both
    python scripts/triage/build_dyn995_hull_prefilter.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn995_hull_prefilter.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-02-dyn-995-hull-prefilter.md"
CSV = ROOT / "docs/evidence/data/dyn-995-hull-prefilter.csv"
BEGIN = "<!-- dyn-995:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-995:result-table:end -->"

DATA = ROOT / "docs/evidence/data"
FIELDS = ("sha12", "before_wall_s", "after_wall_s", "after_reason", "under_300_s_after")


def _read(name: str) -> dict[str, dict[str, str]]:
    with (DATA / name).open(newline="") as handle:
        return {row["sha12"]: row for row in csv.DictReader(handle)}


def build() -> list[dict[str, str]]:
    """The measured runs beside the walls dyn-971 and dyn-986 committed for them."""
    earlier = _read("dyn-971-timeout-reasons.csv")
    longest = _read("dyn-986-four-parts.csv")
    rows = []
    for sha12, run in sorted(_read("dyn-995-head-runs.csv").items()):
        before = longest[sha12] if sha12 in longest else earlier[sha12]
        rows.append(
            {
                "sha12": sha12,
                "before_wall_s": before["wall_s"],
                "after_wall_s": run["wall_s"],
                "after_reason": run["reason"],
                "under_300_s_after": "yes" if float(run["wall_s"]) < 300 else "no",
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
            print(f"dyn-995: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-995: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-995: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
