#!/usr/bin/env python3
"""Build the dyn-996 CSV and the Result table of its note (issue #871).

Reads the committed runs and reach CSVs and gives each Rule 3 part one class.

    python scripts/triage/build_dyn996_rule3.py          # write both
    python scripts/triage/build_dyn996_rule3.py --check  # compare only
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "docs/evidence/data/dyn-996-rule3-runs.csv"
REACH = ROOT / "docs/evidence/data/dyn-996-reach.csv"
NOTE = ROOT / "docs/evidence/2027-01-02-dyn-996-rule3-corners.md"
CSV = ROOT / "docs/evidence/data/dyn-996-rule3-classes.csv"
BEGIN = "<!-- dyn-996:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-996:result-table:end -->"
FIELDS = ("sha12", "class", "head_status", "base_max_dist_mm", "base_rel_volume_err", "volume_tol_rel")
#: Past this distance from the origin two float32 values are 0.0078 mm apart.
FAR_MM = 65536


def classify(r: dict[str, str]) -> str:
    if r["base_status"] == "exact_ok":
        return "already-exact"
    if r["head_status"] == "exact_ok":
        return "fixed"
    if r["base_status"] == "emitter_refused":
        return "not-measured"
    if float(r["base_max_dist_mm"]) <= 1e-3:
        return "volume-only"
    sheets = [tuple(map(int, c.split("/"))) for c in r["open_components"].split(";") if c]
    if sheets and r["bad_on_closed"] == "0" and all(open_edges >= tri for tri, open_edges, _bad in sheets):
        return "loose-sheet"
    if int(r["max_coord_mm"]) >= FAR_MM:
        return "float32-far"
    if r["bad_on_open_components"] != "0":
        return "open-component-unlocated"
    return "closed-unlocated"


def build() -> list[dict[str, str]]:
    with RUNS.open(newline="") as f:
        return [{**{k: r[k] for k in FIELDS if k != "class"}, "class": classify(r)} for r in csv.DictReader(f)]


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render_table(rows: list[dict[str, str]]) -> str:
    with REACH.open(newline="") as f:
        reach = list(csv.DictReader(f))
    moved = [r for r in reach if r["corners_moved"] != "0"]
    kept = sum(r["head_status"] == "exact_ok" for r in moved)
    lines = [f"Reach: {len(reach)} exact parts checked, {len(moved)} with a moved corner, {kept} of those still `exact_ok`.", ""]
    lines += ["| class | parts |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in sorted(collections.Counter(r["class"] for r in rows).items())]
    lines += ["", "| " + " | ".join(FIELDS) + " |", "|" + "---|" * len(FIELDS)]
    lines += ["| " + " | ".join(row[f] for f in FIELDS) + " |" for row in rows]
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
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
    note = NOTE.read_text(encoding="utf-8")
    outputs = {CSV: render_csv(rows), NOTE: splice(note, render_table(rows))}
    if args.check:
        stale = [p.name for p, t in outputs.items() if not p.exists() or p.read_text(encoding="utf-8") != t]
        if stale:
            print(f"dyn-996: FAIL, out of date: {', '.join(stale)}", file=sys.stderr)
            return 1
    else:
        for path, text in outputs.items():
            path.write_text(text, encoding="utf-8")
    print(f"dyn-996: ok, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
