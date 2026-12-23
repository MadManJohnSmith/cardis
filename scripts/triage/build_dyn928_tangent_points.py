#!/usr/bin/env python3
"""Build the dyn-928 CSV and the Result table of its note (#1256).

``--from-run`` writes ``docs/evidence/data/dyn-928-parts.csv`` from the raw
runs.  ``--steps BEFORE AFTER`` are two JSONL files with one row
``[sha12, refusal, hash of the STEP text]`` per exact part of dyn-890, on
``main`` and with the change.  ``--runs DIR`` has the JSONL files of
``exact_step_corpus_run.py`` with the change, for the parts whose text is not
the same.

Run::

    python scripts/triage/build_dyn928_tangent_points.py --from-run --steps A B --runs DIR
    python scripts/triage/build_dyn928_tangent_points.py          # write the table
    python scripts/triage/build_dyn928_tangent_points.py --check  # compare, write nothing
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-23-dyn-928-tangent-points.md"
PARTS = ROOT / "docs/evidence/data/dyn-928-parts.csv"
BEGIN = "<!-- dyn-928:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-928:result-table:end -->"
FIELDS = ("sha12", "step", "official_after")


def _steps(path: Path) -> dict[str, tuple[str | None, str]]:
    rows = map(json.loads, path.read_text(encoding="utf-8").splitlines())
    return {sha: (refusal, digest) for sha, refusal, digest in rows}


def from_run(before: Path, after: Path, runs: Path) -> None:
    old, new = _steps(before), _steps(after)
    official = {}
    for path in sorted(runs.glob("p*.jsonl")):
        for row in map(json.loads, path.read_text(encoding="utf-8").splitlines()):
            official[row["part_id"][:12]] = row["status"]
    rows = []
    for sha in sorted(old.keys() & new.keys()):
        refusal, _digest = old[sha]
        if refusal is not None and refusal.startswith("export-failed"):
            continue  # the public file changed, so this machine does not have the part
        same = old[sha] == new[sha]
        rows.append((sha, "same" if same else "changed", "" if same else official[sha]))
    with open(PARTS, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(FIELDS)
        writer.writerows(rows)


def table() -> str:
    with open(PARTS, encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    changed = [row for row in rows if row["step"] == "changed"]
    exact = sum(row["official_after"] == "exact_ok" for row in changed)
    lines = [
        ("exact parts of dyn-890 that ran", len(rows)),
        ("the same STEP file, byte by byte", len(rows) - len(changed)),
        ("another STEP file", len(changed)),
        ("of those, `exact_ok` with the official runner", exact),
        ("exact parts lost", len(changed) - exact),
    ]
    text = io.StringIO()
    text.write("| | parts |\n|---|---:|\n")
    for name, value in lines:
        text.write(f"| {name} | {value} |\n")
    return text.getvalue()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the dyn-928 CSV and note table")
    parser.add_argument("--from-run", action="store_true", help="write the CSV from the raw runs")
    parser.add_argument("--steps", nargs=2, type=Path, metavar=("BEFORE", "AFTER"))
    parser.add_argument("--runs", type=Path)
    parser.add_argument("--check", action="store_true", help="compare with the committed note, write nothing")
    args = parser.parse_args(argv)
    if args.from_run:
        if not args.steps or not args.runs:
            parser.error("--from-run needs --steps and --runs")
        from_run(*args.steps, args.runs)
    note = NOTE.read_text(encoding="utf-8")
    head, rest = note.split(BEGIN, 1)
    want = f"{head}{BEGIN}\n{table()}{END}{rest.split(END, 1)[1]}"
    if args.check:
        print("dyn-928: ok" if want == note else "dyn-928: the table of the note is stale")
        return int(want != note)
    NOTE.write_text(want, encoding="utf-8")
    print("dyn-928: wrote the note's table")
    return 0


if __name__ == "__main__":
    sys.exit(main())
