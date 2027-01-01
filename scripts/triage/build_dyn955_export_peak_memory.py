#!/usr/bin/env python3
"""Build the dyn-955 CSV and the Result table of its note (issue #798).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* docs/evidence/data/dyn-955-export-peak-memory.csv
* the table between the markers under Result in
  docs/evidence/2027-01-01-dyn-955-export-peak-memory.md

Run::

    python scripts/triage/build_dyn955_export_peak_memory.py          # write both
    python scripts/triage/build_dyn955_export_peak_memory.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn955_export_peak_memory.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-955-export-peak-memory.md"
CSV = ROOT / "docs/evidence/data/dyn-955-export-peak-memory.csv"
BEGIN = "<!-- dyn-955:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-955:result-table:end -->"

PARTS = ROOT / "docs/evidence/data/dyn-955-export-peak-memory-parts.csv"
FIELDS = ("population", "parts", "size_mb", "base_peak_mb", "head_peak_mb", "identical")
TOP = 10


def _mb(kb: int) -> str:
    return f"{kb / 1024:.0f}"


def build() -> list[dict[str, str]]:
    """All parts, then the TOP parts by base peak; peaks are the largest of the set."""
    with PARTS.open(newline="", encoding="utf-8") as fh:
        parts = list(csv.DictReader(fh))
    parts.sort(key=lambda r: (-int(r["base_rss_kb"]), r["sha12"]))

    def row(name: str, members: list[dict[str, str]]) -> dict[str, str]:
        return {
            "population": name,
            "parts": str(len(members)),
            "size_mb": f"{sum(int(r['size_bytes']) for r in members) / 1e6:.0f}",
            "base_peak_mb": _mb(max(int(r["base_rss_kb"]) for r in members)),
            "head_peak_mb": _mb(max(int(r["head_rss_kb"]) for r in members)),
            "identical": str(sum(int(r["identical"]) for r in members)),
        }

    return [row("all Dev parts", parts)] + [row(r["sha12"], [r]) for r in parts[:TOP]]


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
            print(f"dyn-955: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-955: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-955: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
