#!/usr/bin/env python3
"""Tables of dyn-956, the walls a micrometre high that the exact writer adds.

``--build DIR`` writes the two measured CSVs from the run files in ``DIR``
(``ab_{base,head}*.jsonl`` for the local parts where the new code runs,
``dbase*.jsonl`` and ``new*.jsonl`` for the fetched parts, ``final_probe.jsonl``
from ``dyn956_probe.py``).  Both then print the table of the note; ``--check``
compares it with the note and needs no corpus.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
AB = DATA / "dyn-956-ab.csv"
PROBE = DATA / "dyn-956-probe.csv"
NOTE = ROOT / "docs" / "evidence" / "2027-01-01-dyn-956-letter-walls.md"
BEGIN = "<!-- dyn-956:table:begin (written by the builder from the CSVs; do not edit) -->"
END = "<!-- dyn-956:table:end -->"


def _runs(folder: Path, pattern: str) -> dict[str, dict]:
    found = {}
    for path in sorted(folder.glob(pattern)):
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            found[row["part_id"]] = row
    return found


def _write(path: Path, header: list[str], rows: list[list]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def _change(base: str, head: str) -> str:
    if base == head:
        return "same"
    if head == "exact_ok":
        return "gained"
    return "lost" if base == "exact_ok" else "changed"


def build(folder: Path) -> None:
    rows = []
    for where, base, head in (("local", "ab_base*", "ab_head*"), ("fetched", "dbase*", "new*")):
        before, after = _runs(folder, base + ".jsonl"), _runs(folder, head + ".jsonl")
        if set(before) != set(after):
            raise SystemExit(f"{where}: the two arms do not have the same parts")
        for sha in sorted(before):
            a, b = before[sha]["status"], after[sha]["status"]
            rows.append([sha, where, a, b, _change(a, b)])
    _write(AB, ["sha256", "corpus", "base_status", "head_status", "change"], rows)
    probe = [
        json.loads(line)
        for line in (folder / "final_probe.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    _write(
        PROBE,
        ["sha256", "hit", "how"],
        [[r["sha256"], int(bool(r["hit"])), r["how"]] for r in probe],
    )


def table() -> str:
    with open(AB, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    with open(PROBE, newline="", encoding="utf-8") as handle:
        probe = list(csv.DictReader(handle))
    lines = [
        "| Corpus | Parts read | New code runs | Measured | Gained | Lost | Same |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for where in ("local", "fetched"):
        here = [r for r in rows if r["corpus"] == where]
        count = {k: sum(r["change"] == k for r in here) for k in ("gained", "lost", "same")}
        read = len(probe) if where == "local" else len(here)
        runs = sum(r["hit"] == "1" for r in probe) if where == "local" else "-"
        lines.append(
            f"| {where} | {read} | {runs} | {len(here)} | {count['gained']} "
            f"| {count['lost']} | {count['same']} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, metavar="DIR")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.build:
        build(args.build)
    made = table()
    if args.check:
        text = NOTE.read_text(encoding="utf-8")
        found = text.partition(BEGIN)[2].partition(END)[0].strip()
        if found != made:
            print("dyn-956: the table of the note is not the table of the CSVs", file=sys.stderr)
            return 1
        print("dyn-956: ok")
        return 0
    print(made)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
