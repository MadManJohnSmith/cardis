#!/usr/bin/env python3
"""Build the dyn-976 CSV and the Result table of its note (issue #798).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* docs/evidence/data/dyn-976-version-census.csv
* the table between the markers under Result in
  docs/evidence/2027-01-01-dyn-976-version-census.md

Run::

    python scripts/triage/build_dyn976_version_census.py          # write both
    python scripts/triage/build_dyn976_version_census.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn976_version_census.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-976-version-census.md"
CSV = ROOT / "docs/evidence/data/dyn-976-version-census.csv"
BEGIN = "<!-- dyn-976:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-976:result-table:end -->"

MANIFEST = ROOT / "manifests/corpus-manifest.csv"
PARTS = ROOT / "docs/evidence/data/dyn-976-version-census-parts.csv"
FIELDS = ("rule", "detected", "of", "unknown")


def build() -> list[dict[str, str]]:
    """Detected files under three rules, from the manifest and the Dev census."""
    with MANIFEST.open(newline="") as fh:
        files = [r for r in csv.DictReader(fh) if r["magic_ok"] == "yes"]
    with PARTS.open(newline="") as fh:
        census = list(csv.DictReader(fh))
    total = len(files)
    recorded = sum(r["detected_version"] != "unknown" for r in files)
    head = recorded + sum(r["head_64k"] != "unknown" for r in census)
    whole = recorded + sum(r["whole_file"] != "unknown" for r in census)
    return [
        {"rule": rule, "detected": str(n), "of": str(total), "unknown": str(total - n)}
        for rule, n in (
            ("manifest column as committed", recorded),
            ("current detector, same window", head),
            ("both laws over the whole file", whole),
        )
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
            print(f"dyn-976: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-976: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-976: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
