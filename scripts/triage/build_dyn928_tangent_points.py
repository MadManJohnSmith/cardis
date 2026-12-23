#!/usr/bin/env python3
"""Build the dyn-928 CSV and the Result table of its note (#1256).

``--from-run`` writes ``docs/evidence/data/dyn-928-parts.csv`` from the raw
runs, one row for each Dev part that writes a STEP file.  ``--steps BEFORE
AFTER`` are JSONL files with rows ``[sha12, refusal, hash of the STEP text]``,
on ``main`` and with the change.  ``--reached FILE`` has the rows ``[sha12,
refusal, hash, count]`` of the other parts, with the change; ``count`` says how
many times the search took its new end.  ``--runs DIR`` has the JSONL files of
``exact_step_corpus_run.py`` with the change, for each part that is not the same.
``--main DIR`` has those of ``main`` without the change, for the parts that are
exact with it and were not in dyn-930.

Run::

    python scripts/triage/build_dyn928_tangent_points.py --from-run --steps A B --reached C --runs D --main E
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
OFFICIAL = ROOT / "docs/evidence/data/dyn930-dev-parts.csv"
FIELDS = ("sha12", "step", "official_dyn930", "official_main", "official_after")


def _jsonl(path: Path) -> list:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _missing(refusal: str | None) -> bool:
    """Whether this machine does not have the part: its public file changed."""
    return refusal is not None and refusal.startswith("export-failed")


def _statuses(runs: Path) -> dict[str, str]:
    paths = sorted(runs.glob("p*.jsonl"))
    return {
        row["part_id"][:12]: row["status"] for path in paths for row in _jsonl(path)
    }


def from_run(
    before: Path, after: Path, reached: Path, runs: Path, main_runs: Path
) -> None:
    old, new = ({row[0]: row[1:3] for row in _jsonl(path)} for path in (before, after))
    steps = {
        sha: "same" if old[sha] == new[sha] else "changed"
        for sha in old.keys() & new.keys()
        if not _missing(old[sha][0])
    }
    for sha, refusal, _digest, count, *_seconds in _jsonl(reached):
        if not _missing(refusal):
            steps[sha] = "reached" if count else "not reached"
    after_run, main_run = _statuses(runs), _statuses(main_runs)
    with open(OFFICIAL, encoding="utf-8", newline="") as handle:
        first = {row["sha256"][:12]: row["status"] for row in csv.DictReader(handle)}
    with open(PARTS, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(FIELDS)
        for sha, step in sorted(steps.items()):
            ran = after_run[sha] if step in ("changed", "reached") else ""
            writer.writerow(
                (sha, step, first[sha], main_run.get(sha, "") if ran else "", ran)
            )


def table() -> str:
    with open(PARTS, encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    ran = [row for row in rows if row["official_after"]]
    was = [
        row
        for row in ran
        if "exact_ok" in (row["official_dyn930"], row["official_main"])
    ]
    now = [row for row in ran if row["official_after"] == "exact_ok"]
    lines = [
        ("parts that write a STEP file", len(rows)),
        ("the new end of the search changes nothing", len(rows) - len(ran)),
        ("the others, through the official runner", len(ran)),
        (
            "exact without the change",
            f"{len(was)} [derived: exact_ok in dyn-930 or on main]",
        ),
        ("exact with the change", len(now)),
        ("exact without the change and lost", sum(row not in now for row in was)),
        ("exact only with the change", sum(row not in was for row in now)),
    ]
    text = io.StringIO()
    text.write("| | parts |\n|---|---:|\n")
    for name, value in lines:
        text.write(f"| {name} | {value} |\n")
    return text.getvalue()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the dyn-928 CSV and note table")
    parser.add_argument(
        "--from-run", action="store_true", help="write the CSV from the raw runs"
    )
    parser.add_argument("--steps", nargs=2, type=Path, metavar=("BEFORE", "AFTER"))
    parser.add_argument("--reached", type=Path)
    parser.add_argument("--runs", type=Path)
    parser.add_argument("--main", type=Path)
    parser.add_argument(
        "--check",
        action="store_true",
        help="compare with the committed note, write nothing",
    )
    args = parser.parse_args(argv)
    if args.from_run:
        if not (args.steps and args.reached and args.runs and args.main):
            parser.error("--from-run needs --steps, --reached, --runs and --main")
        from_run(*args.steps, args.reached, args.runs, args.main)
    note = NOTE.read_text(encoding="utf-8")
    head, rest = note.split(BEGIN, 1)
    want = f"{head}{BEGIN}\n{table()}{END}{rest.split(END, 1)[1]}"
    if args.check:
        print(
            "dyn-928: ok" if want == note else "dyn-928: the table of the note is stale"
        )
        return int(want != note)
    NOTE.write_text(want, encoding="utf-8")
    print("dyn-928: wrote the note's table")
    return 0


if __name__ == "__main__":
    sys.exit(main())
