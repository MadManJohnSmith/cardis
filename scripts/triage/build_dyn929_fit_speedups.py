#!/usr/bin/env python3
"""dyn-929 (#1264): the exact writer with and without the fit speedups of PR #1535.

    B=scripts/triage/build_dyn929_fit_speedups.py
    python $B --build RUNS   # RUNS holds base-*.jsonl and p1535-*.jsonl
    python $B --check

The JSON lines come from ``exact_step_corpus_run.py`` (same flags on both
sides). ``--build`` writes the CSV and the tables of the note; ``--check``
compares the tables with the CSV and writes nothing. Standard library only.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data/dyn-929-fit-speedups.csv"
NOTE = ROOT / "docs/evidence/2026-12-31-dyn-929-fit-speedups.md"
BEFORE = ROOT / "docs/evidence/data/dyn939-dev-parts.csv"
SOLO = ROOT / "docs/evidence/data/dyn939-solo-rerun.csv"
ARMS = {"base": "base", "head": "p1535"}
BEGIN = "<!-- dyn-929:{}:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-929:{}:end -->"
FIELDS = ["sha256", "set"] + [
    f"{arm}_{name}"
    for arm in ARMS
    for name in ("end", "emit_ms", "validate_ms", "faces", "volume_mm3")
]


def end_of(record: dict) -> str:
    if record["status"] == "exact_ok":
        return "exact_ok"
    cause = (record.get("refusal") or record["status"]).split(":")[0]
    return cause.strip()


def read_runs(runs: Path, prefix: str) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for path in sorted(runs.glob(f"{prefix}-*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            out[record["part_id"]] = record
    return out


def build(runs: Path) -> None:
    with BEFORE.open(newline="", encoding="utf-8") as fh:
        exact = {r["sha256"] for r in csv.DictReader(fh) if r["status"] == "exact_ok"}
    with SOLO.open(newline="", encoding="utf-8") as fh:
        slow = {
            r["sha256"]
            for r in csv.DictReader(fh)
            if r["solo_primary_cause"] == "timeout"
        }
    arms = {arm: read_runs(runs, prefix) for arm, prefix in ARMS.items()}
    if set(arms["base"]) != set(arms["head"]):
        raise SystemExit("the two sides did not run the same parts")
    rows = []
    for sha in sorted(arms["base"]):
        if sha not in exact | slow:
            raise SystemExit(f"{sha} is in neither list")
        row = {"sha256": sha, "set": "exact" if sha in exact else "timeout"}
        for arm in ARMS:
            record = arms[arm][sha]
            row[f"{arm}_end"] = end_of(record)
            row[f"{arm}_emit_ms"] = round(record.get("emit_ms") or 0)
            row[f"{arm}_validate_ms"] = round(record.get("validate_ms") or 0)
            row[f"{arm}_faces"] = record.get("n_faces") or 0
            row[f"{arm}_volume_mm3"] = record.get("volume_mm3") or ""
        rows.append(row)
    with DATA.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def tables(rows: list[dict]) -> dict[str, str]:
    exact = [r for r in rows if r["set"] == "exact"]
    slow = [r for r in rows if r["set"] == "timeout"]
    totals = [
        "| side | exact parts of dyn-939 run | `exact_ok` | emitter seconds |",
        "|---|---:|---:|---:|",
    ]
    for arm, label in (("base", "`main`"), ("head", "with #1535")):
        ok = sum(r[f"{arm}_end"] == "exact_ok" for r in exact)
        seconds = round(sum(int(r[f"{arm}_emit_ms"]) for r in exact) / 1000)
        totals.append(
            f"| {label} | {len(exact)} | {ok} | {seconds:,} "
            f"[derived: sum of {arm}_emit_ms] |"
        )
    ends = sorted({r[f"{a}_end"] for r in slow for a in ARMS})
    lines = [
        f"| end of the {len(slow)} parts that timed out in dyn-939 | `main` | with #1535 |",
        "|---|---:|---:|",
    ]
    for end in ends:
        counts = [sum(r[f"{a}_end"] == end for r in slow) for a in ARMS]
        lines.append(
            f"| `{end}` | {counts[0]} [derived: count] | {counts[1]} [derived: count] |"
        )
    return {"exact": "\n".join(totals), "slow": "\n".join(lines)}


def filled(note: str, blocks: dict[str, str]) -> str:
    for name, table in blocks.items():
        head, rest = note.split(BEGIN.format(name), 1)
        _, tail = rest.split(END.format(name), 1)
        note = f"{head}{BEGIN.format(name)}\n{table}\n{END.format(name)}{tail}"
    return note


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", type=Path, metavar="RUNS", help="write CSV and tables")
    mode.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.build:
        build(args.build)
    with DATA.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    note = NOTE.read_text(encoding="utf-8")
    new = filled(note, tables(rows))
    if args.build:
        NOTE.write_text(new, encoding="utf-8")
        return 0
    if new != note:
        print("the tables of the note differ from the CSV", file=sys.stderr)
        return 1
    print(f"ok: {len(rows)} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
