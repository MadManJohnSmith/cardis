#!/usr/bin/env python3
"""Build the CSV and the Result tables of the N-470 note (#874).

Inputs, all committed: ``ab-n471-parts.csv`` to ``ab-n476-parts.csv`` (the
parts of each sub-issue and what its fix gave) and ``dyn890-dev-parts.csv``
(the official run on all of Dev).

Outputs: ``docs/evidence/data/n470-small-families.csv``, one row per part,
``n470-small-families-counts.csv`` with the counts, and the two tables between
the markers in the note.

Run::

    python scripts/triage/build_n470_small_families.py          # write all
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
COUNTS = DATA / "n470-small-families-counts.csv"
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


def _text(fields: tuple[str, ...], rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def counts(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    out = []
    for family in [name for name, _issue in FAMILIES.values()] + ["all"]:
        own = [r for r in rows if family in ("all", r["family"])]
        exact = sum(r["official_status"] == "exact_ok" for r in own)
        same = sum(r["official_cause"] == r["family"] for r in own)
        out += [
            {"count": "parts", "name": family, "parts": str(len(own))},
            {"count": "exact_ok", "name": family, "parts": str(exact)},
            {"count": "same cause", "name": family, "parts": str(same)},
        ]
    left = Counter(r["official_cause"] for r in rows if r["official_cause"])
    for cause, parts in sorted(left.items(), key=lambda x: (-x[1], x[0])):
        out.append({"count": "cause now", "name": cause, "parts": str(parts)})
    return out


def tables(rows: list[dict[str, str]]) -> dict[str, str]:
    numbers = {(c["count"], c["name"]): c["parts"] for c in counts(rows)}
    families = ["| Issue | Family | Parts | `exact_ok` now | Still refused for this cause |", "|---|---|---:|---:|---:|"]
    for family, issue in [*FAMILIES.values(), ("all", None)]:
        cells = [numbers[kind, family] for kind in ("parts", "exact_ok", "same cause")]
        label = f"#{issue} | `{family}`" if issue else " | all"
        families.append(f"| {label} | {' | '.join(cells)} |")
    causes = ["| Cause now | Parts |", "|---|---:|"]
    causes += [f"| `{name}` | {parts} |" for (kind, name), parts in numbers.items() if kind == "cause now"]
    return {"families": "\n".join(families), "left": "\n".join(causes)}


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
    want = {
        CSV: _text(FIELDS, rows),
        COUNTS: _text(("count", "name", "parts"), counts(rows)),
        NOTE: note_text(note, rows),
    }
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
