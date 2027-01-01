#!/usr/bin/env python3
"""Build the dyn-959 CSV and the Result table of its note (issue #798).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* docs/evidence/data/dyn-959-rule3-face-order.csv
* the table between the markers under Result in
  docs/evidence/2027-01-01-dyn-959-rule3-face-order.md

Run::

    python scripts/triage/build_dyn959_rule3_face_order.py          # write both
    python scripts/triage/build_dyn959_rule3_face_order.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn959_rule3_face_order.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-959-rule3-face-order.md"
CSV = ROOT / "docs/evidence/data/dyn-959-rule3-face-order.csv"
BEGIN = "<!-- dyn-959:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-959:result-table:end -->"

FIELDS = ("key", "value")
DATA = ROOT / "docs/evidence/data"


def _read(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def build() -> list[dict[str, str]]:
    """Summary of the three committed measurement CSVs."""
    same = _read("dyn-959-identity.csv")
    sweep = _read("dyn-959-worker-sweep.csv")
    runner = _read("dyn-959-runner.csv")
    both = [r for r in sweep if r["base_s"] and r["new_s"]]
    out = [
        ("identity parts", len(same)),
        ("identity parts with the same kernel facts", sum(int(r["same"]) for r in same)),
        ("identity validate seconds, base", f"{sum(float(r['base_ms']) for r in same) / 1000:.1f}"),
        ("identity validate seconds, new", f"{sum(float(r['new_ms']) for r in same) / 1000:.1f}"),
        ("60 s timeout parts measured", len(sweep)),
        ("of those, timed on base and new", len(both)),
        ("of those, same kernel facts", sum(int(r["same_facts"]) for r in both)),
        ("seconds, base (parts timed on both)", f"{sum(float(r['base_s']) for r in both):.1f}"),
        ("seconds, new (parts timed on both)", f"{sum(float(r['new_s']) for r in both):.1f}"),
        ("runner parts", len(runner)),
        ("runner exact_ok, base", sum(r["base_status"] == "exact_ok" for r in runner)),
        ("runner exact_ok, new", sum(r["new_status"] == "exact_ok" for r in runner)),
    ]
    return [{"key": key, "value": str(value)} for key, value in out]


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
            print(f"dyn-959: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-959: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-959: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
