#!/usr/bin/env python3
"""Build the dyn-915 CSV and the Result table of its note (issue #1231).

``dyn-915-e5-sweeps.csv`` has one row per Dev part with a fillet or a ruled
surface in its E5 store, and a few more that the reader of #1227 brings to the
end: the official result of dyn-890, and the result of the tree of the note
without and with the normal at a side of a patch that is one point.

The two runs are ``exact_step_corpus_run.py`` with its default emitter. Run::

    build_dyn915_e5_sweeps.py --build BEFORE.jsonl AFTER.jsonl
    build_dyn915_e5_sweeps.py --check     # the table is the CSV; no corpus
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-23-dyn-915-e5-sweeps.md"
DATA = ROOT / "docs/evidence/data/dyn-915-e5-sweeps.csv"
OFFICIAL = ROOT / "docs/evidence/data/dyn890-dev-parts.csv"
BEGIN = "<!-- dyn-915:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-915:result-table:end -->"
RUNS = ("official", "before", "after")
FIELDS = ("sha12", "path", *RUNS)


def _result(row: dict) -> str:
    """``exact_ok``, or the first words of why not."""
    if row["status"] == "exact_ok":
        return "exact_ok"
    return str(row["refusal"] or row["status"]).partition(":")[0]


def part_rows(before: Path, after: Path) -> list[dict[str, str]]:
    sides = []
    for run in (before, after):
        lines = run.read_text(encoding="utf-8").splitlines()
        sides.append({row["part_id"]: row for row in map(json.loads, lines)})
    if sides[0].keys() != sides[1].keys():
        raise SystemExit("dyn-915: the two runs do not have the same parts")
    with OFFICIAL.open(newline="", encoding="utf-8") as fh:
        official = {row["sha256"]: row for row in csv.DictReader(fh)}
    return [
        {
            "sha12": part[:12],
            "path": row["rel_path"],
            "official": official[part]["primary_cause"],
            "before": _result(row),
            "after": _result(sides[1][part]),
        }
        for part, row in sorted(sides[0].items())
    ]


def summary(rows: list[dict[str, str]]) -> str:
    counts = {run: Counter(row[run] for row in rows) for run in RUNS}
    results = sorted(set().union(*counts.values()), key=lambda name: (name != "exact_ok", name))
    head = ["| | official | before | after |", "|---|---:|---:|---:|"]
    lines = [("parts", [len(rows)] * len(RUNS))]
    lines += [(f"`{name}`", [counts[run][name] for run in RUNS]) for name in results]
    lines.append(
        ("exact before and not after", ["", "", sum(
            row["before"] == "exact_ok" != row["after"] for row in rows
        )])
    )
    return "\n".join([*head, *(f"| {name} | {' | '.join(map(str, n))} |" for name, n in lines)])


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def splice(note: str, table: str) -> str:
    """The note with the text between BEGIN and END replaced by the table."""
    head, begin, rest = note.partition(BEGIN + "\n")
    _, end, tail = rest.partition(END)
    if not begin or not end:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", type=Path, nargs=2, help="write the CSV and the table")
    mode.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.build:
        DATA.write_text(render_csv(part_rows(*args.build)), encoding="utf-8")
    with DATA.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note, summary(rows))
    if args.check:
        if want != note:
            print("dyn-915: FAIL, the table of the note is not the CSV", file=sys.stderr)
            return 1
        print(f"dyn-915: ok, {len(rows)} row(s)")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-915: {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
