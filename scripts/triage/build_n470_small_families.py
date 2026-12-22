#!/usr/bin/env python3
"""Build the CSV and the Result tables of the N-470 note (#874).

Inputs, all committed: ``ab-n471-parts.csv`` to ``ab-n476-parts.csv`` (the
parts of each sub-issue and what its fix gave) and ``dyn890-dev-parts.csv``
(the official run on all of Dev).

Outputs: ``docs/evidence/data/n470-small-families.csv``, one row per part, and
the two tables between the markers in the note.

Run::

    python scripts/triage/build_n470_small_families.py          # write both
    python scripts/triage/build_n470_small_families.py --check  # compare only
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2026-12-22-n470-small-families.md"
CSV = DATA / "n470-small-families.csv"
OFFICIAL = DATA / "dyn890-dev-parts.csv"
FAMILIES = {
    "n471": ("cone-apex-degenerate", 875),
    "n472": ("shell-non-manifold", 876),
    "n473": ("sphere-pole-degenerate", 877),
    "n474": ("face-degenerate-triangle", 878),
    "n475": ("loop-role-undecided", 879),
    "n476": ("unsupported-surface", 880),
}
FIELDS = ("sha12", "issue", "family", "n401_cause", "official_status", "official_cause")
BEGIN = "<!-- n470:{0}:begin (written by the builder from the CSVs; do not edit) -->"
END = "<!-- n470:{0}:end -->"


def _read(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def build() -> list[dict[str, str]]:
    official = {row["sha256"]: row for row in _read(OFFICIAL)}
    rows = []
    for name, (family, issue) in FAMILIES.items():
        for part in _read(DATA / f"ab-{name}-parts.csv"):
            now = official[part["sha256"]]
            cause = "" if now["status"] == "exact_ok" else now["refusal"] or now["primary_cause"]
            values = (part["sha256"][:12], str(issue), family, part["n401_cause"], now["status"], cause.split(":", 1)[0])
            rows.append(dict(zip(FIELDS, values)))
    return rows


def csv_text(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def tables(rows: list[dict[str, str]]) -> dict[str, str]:
    lines = ["| Issue | Family | Parts | `exact_ok` now | Still refused for this cause |", "|---|---|---:|---:|---:|"]
    left: Counter[str] = Counter()
    for family, issue in FAMILIES.values():
        own = [r for r in rows if r["family"] == family]
        exact = sum(r["official_status"] == "exact_ok" for r in own)
        same = sum(r["official_cause"] == family for r in own)
        lines.append(f"| #{issue} | `{family}` | {len(own)} | {exact} | {same} |")
    exact = sum(r["official_status"] == "exact_ok" for r in rows)
    same = sum(r["official_cause"] == r["family"] for r in rows)
    lines.append(f"| | all | {len(rows)} | {exact} | {same} |")
    left.update(r["official_cause"] for r in rows if r["official_status"] != "exact_ok")
    causes = ["| Cause now | Parts |", "|---|---:|"]
    causes += [f"| `{cause}` | {count} |" for cause, count in sorted(left.items(), key=lambda x: (-x[1], x[0]))]
    return {"families": "\n".join(lines), "left": "\n".join(causes)}


def note_text(note: str, rows: list[dict[str, str]]) -> str:
    for name, table in tables(rows).items():
        begin, end = BEGIN.format(name), END.format(name)
        head, rest = note.split(begin, 1)
        note = f"{head}{begin}\n{table}\n{end}{rest.split(end, 1)[1]}"
    return note


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the N-470 CSV and note tables")
    parser.add_argument("--check", action="store_true", help="compare with the committed files, write nothing")
    args = parser.parse_args(argv)
    rows = build()
    note = NOTE.read_text(encoding="utf-8")
    want = {CSV: csv_text(rows), NOTE: note_text(note, rows)}
    if args.check:
        stale = [p.name for p, text in want.items() if not p.exists() or p.read_text(encoding="utf-8") != text]
        print(f"n470: {'stale: ' + ', '.join(stale) if stale else f'ok, {len(rows)} part(s)'}")
        return 1 if stale else 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"n470: wrote {CSV.name} and the tables, {len(rows)} part(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
