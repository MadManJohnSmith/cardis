#!/usr/bin/env python3
"""Build the dyn-929 CSV and the Result table of its note (issue #1264).

``dyn-929-exact-derivatives.csv`` has one row per Dev part of three sets:

- ``exact``: exact in dyn-938. ``after`` is the official per-part runner now.
- ``slow``: three parts that pass or nearly pass 300 s. ``before`` and ``after``
  are the same runner without and with the change.
- ``time``: the random sample of dyn-927. ``before`` and ``after`` are how the
  writer ends, with its processor seconds, without and with the change.

Run::

    build_dyn929_exact_derivatives.py --build \\
        EXACT.jsonl SLOW_BEFORE.jsonl SLOW_AFTER.jsonl BEFORE.csv AFTER.csv
    build_dyn929_exact_derivatives.py --check     # the table is the CSV; no corpus

``BEFORE.csv`` and ``AFTER.csv`` are ``build_dyn927_fit_proof.py --emit``.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-23-dyn-929-exact-derivatives.md"
DATA = ROOT / "docs/evidence/data/dyn-929-exact-derivatives.csv"
OFFICIAL = ROOT / "docs/evidence/data/dyn938-dev-parts.csv"
BEGIN = "<!-- dyn-929:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-929:result-table:end -->"
FIELDS = ("set", "sha12", "before", "after", "before_s", "after_s")


def _result(row: dict) -> str:
    """``exact_ok``, or the first words of why not."""
    if row["status"] == "exact_ok":
        return "exact_ok"
    return str(row["refusal"] or row["status"]).partition(":")[0]


def runner_rows(name: str, run: Path) -> list[dict[str, str]]:
    with OFFICIAL.open(newline="", encoding="utf-8") as fh:
        official = {row["sha256"]: row["primary_cause"] for row in csv.DictReader(fh)}
    parts = map(json.loads, run.read_text(encoding="utf-8").splitlines())
    return [
        {
            "set": name,
            "sha12": row["part_id"][:12],
            "before": official[row["part_id"]],
            "after": _result(row),
            "before_s": "",
            "after_s": "",
        }
        for row in sorted(parts, key=lambda row: row["part_id"])
    ]


def time_rows(before: Path, after: Path) -> list[dict[str, str]]:
    sides = []
    for path in (before, after):
        with path.open(newline="", encoding="utf-8") as fh:
            sides.append({row[0]: row[1:] for row in csv.reader(fh) if row})
    if sides[0].keys() != sides[1].keys():
        raise SystemExit("dyn-929: the two runs do not have the same parts")
    return [
        {
            "set": "time",
            "sha12": part,
            "before": row[0],
            "after": sides[1][part][0],
            "before_s": row[2],
            "after_s": sides[1][part][2],
        }
        for part, row in sorted(sides[0].items())
    ]


def slow_rows(before: Path, after: Path) -> list[dict[str, str]]:
    without = {row["sha12"]: row["after"] for row in runner_rows("slow", before)}
    rows = runner_rows("slow", after)
    if without.keys() != {row["sha12"] for row in rows}:
        raise SystemExit("dyn-929: the two slow runs do not have the same parts")
    return [{**row, "before": without[row["sha12"]]} for row in rows]


def summary(rows: list[dict[str, str]]) -> str:
    names = ("exact", "slow", "time")
    sets = {name: [row for row in rows if row["set"] == name] for name in names}
    exact = sum(row["after"] == "exact_ok" for row in sets["exact"])
    seconds = [sum(float(row[key]) for row in sets["time"]) for key in ("before_s", "after_s")]
    slow = [sum(row[key] == "exact_ok" for row in sets["slow"]) for key in ("before", "after")]
    lines = [
        "| | parts |",
        "|---|---:|",
        f"| exact in dyn-938, on this machine | {len(sets['exact'])} |",
        f"| of them, exact with this change | {exact} |",
        f"| slow parts | {len(sets['slow'])} |",
        f"| of them, exact without this change | {slow[0]} |",
        f"| of them, exact with this change | {slow[1]} |",
        f"| sample of dyn-927 | {len(sets['time'])} |",
        f"| of them, the same end | {sum(row['before'] == row['after'] for row in sets['time'])} |",
        f"| processor seconds before | {seconds[0]:.0f} [derived: sum of before_s] |",
        f"| processor seconds after | {seconds[1]:.0f} [derived: sum of after_s] |",
    ]
    return "\n".join(lines)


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
    mode.add_argument("--build", type=Path, nargs=5, help="write the CSV and the table")
    mode.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.build:
        exact, slow_before, slow_after, before, after = args.build
        rows = runner_rows("exact", exact) + slow_rows(slow_before, slow_after)
        DATA.write_text(render_csv(rows + time_rows(before, after)), encoding="utf-8")
    with DATA.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note, summary(rows))
    if args.check:
        if want != note:
            print("dyn-929: FAIL, the table of the note is not the CSV", file=sys.stderr)
            return 1
        print(f"dyn-929: ok, {len(rows)} row(s)")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-929: {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
