#!/usr/bin/env python3
"""Check the dyn-975 note against its CSVs (no part is needed).

Run::

    python scripts/triage/build_dyn975_shell_residue.py          # write the table
    python scripts/triage/build_dyn975_shell_residue.py --check  # compare, write nothing
"""

from __future__ import annotations

import argparse
import collections
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-975-shell-residue.md"
BEGIN = "<!-- dyn-975:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-975:result-table:end -->"


def _rows(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def table() -> str:
    lines = ["| part | group | before | now |", "|---|---|---|---|"]
    lines += [
        f"| `{r['sha12']}` | {r['group']} | {r['before']} | {r['after']} |"
        for r in _rows("dyn-975-residue.csv")
    ]
    change = collections.Counter(r["change"] for r in _rows("ab-73b7813-5675709-dyn975-edges.csv"))
    lines += ["", "| A/B change | parts |", "|---|---|"]
    lines += [f"| {key} | {count} |" for key, count in sorted(change.items())]
    return "\n".join(lines)


def problems() -> list[str]:
    found = []
    residue = {r["sha12"]: r for r in _rows("dyn-975-residue.csv")}
    found += [f"{sha}: no reason" for sha, r in residue.items() if not r["reason"]]
    found += [
        f"{r['sha12']}: stores a solid and has no verdict"
        for r in _rows("dyn-975-shell-lumps.csv")
        if int(r["lumps"]) and r["sha12"] not in residue
    ]
    found += [
        f"{r['sha256'][:12]}: lost"
        for r in _rows("ab-73b7813-5675709-dyn975-edges.csv")
        if r["change"] == "lost"
    ]
    ran = {r["sha256"][:12] for r in _rows("ab-73b7813-5675709-dyn975-edges.csv")}
    found += [
        f"{r['sha12']}: an edge was replaced and it is not in the A/B"
        for r in _rows("dyn-975-ab-reach.csv")
        if int(r["replaced"]) and r["sha12"] not in ran
    ]
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    note = NOTE.read_text(encoding="utf-8")
    head, _, rest = note.partition(BEGIN + "\n")
    _, _, tail = rest.partition(END)
    built = f"{head}{BEGIN}\n{table()}\n{END}{tail}"
    found = problems()
    if not args.check:
        NOTE.write_text(built, encoding="utf-8")
    elif built != note:
        found.append("the table of the note differs from the CSVs")
    for problem in found:
        print(f"FAIL {problem}")
    print(f"build_dyn975_shell_residue: {len(found)} problems")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
