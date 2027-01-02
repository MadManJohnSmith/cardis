#!/usr/bin/env python3
"""Build the dyn-990 CSV and the Result table of its note (issue #798).

The inputs are the two CSVs that ``u4_skip_slot_truth.py`` writes from the
corpus; this builder reads only them.  Outputs:

* docs/evidence/data/dyn-990-u4-skip-slot-truth.csv
* the table between the markers under Result in
  docs/evidence/2027-01-01-dyn-990-u4-skip-slot-truth.md

Run::

    python scripts/triage/build_dyn990_u4_skip_slot_truth.py          # write both
    python scripts/triage/build_dyn990_u4_skip_slot_truth.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn990_u4_skip_slot_truth.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-990-u4-skip-slot-truth.md"
CSV = ROOT / "docs/evidence/data/dyn-990-u4-skip-slot-truth.csv"
BEGIN = "<!-- dyn-990:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-990:result-table:end -->"

DATA = ROOT / "docs/evidence/data"
PARTS = DATA / "dyn-990-u4-encoding-parts.csv"
POSITIONS = DATA / "dyn-990-u4-twin-positions.csv"
FIELDS = ("measure", "value")


def build() -> list[dict[str, str]]:
    """Counts over the committed per-part and per-position rows."""
    with PARTS.open(newline="") as fh:
        parts = list(csv.DictReader(fh))
    with POSITIONS.open(newline="") as fh:
        pos = list(csv.DictReader(fh))

    def total(field: str) -> int:
        return sum(int(r[field] or 0) for r in parts)

    def count(field: str, value: str) -> int:
        return sum(r[field] == value for r in pos)

    decided = sum(r["oracle"] != "undecided" for r in pos)
    out = [
        ("Dev parts read", sum(r["status"] == "ok" for r in parts)),
        ("distinct point regions", total("regions")),
        ("points written after another point", total("writes")),
        ("of them repeating their first stored word", total("repeated_first_word")),
        ("skip slots", total("skips")),
        ("skip slots with no point before them", total("leading_skips")),
        ("twin loop positions (skipped in one store, written in its twin)", len(pos)),
        ("distinct skip slots among them", len({(r["sha12"], r["store"], r["slot"]) for r in pos})),
        ("parts with such a position", len({r["sha12"] for r in pos})),
        ("positions with a twin in another part", sum(int(r["twins_in_other_parts"]) > 0 for r in pos)),
        ("previous written point matches every twin", count("prev_ok", "yes")),
        ("next written point matches every twin", count("next_ok", "yes")),
        ("point before the previous matches every twin", count("prev2_ok", "yes")),
        ("positions in triangle strips (0x42, 0x4a)", count("marker", "0x42") + count("marker", "0x4a")),
        ("positions in records with no stored normal", count("normal", "none")),
        ("dup-pin oracle decides", decided),
        ("of them it rejects the confirmed point", count("oracle", "violated")),
    ]
    return [{"measure": k, "value": str(v)} for k, v in out]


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
            print(f"dyn-990: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-990: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-990: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
