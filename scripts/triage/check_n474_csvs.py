#!/usr/bin/env python3
"""Check the N-474 cylinder-sense CSVs (issue #878).

Re-derives every figure the evidence note quotes from the committed CSVs:

1. ``ab-n474-parts.csv`` is the one N-401 part refused with
   ``face-degenerate-triangle``, its ``outcome`` follows from its before
   and after refusals, and the after refusal is no longer
   ``face-degenerate-triangle``;
2. ``n474-identity.csv`` is exactly the Dev parts that were ``exact_ok``
   before this change (N-401 ``exact_ok`` plus the N-428 gains) and every
   STEP digest is unchanged.

``--summary`` prints the headline figures.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
CAUSE = "face-degenerate-triangle"


def _rows(name: str) -> list[dict]:
    return list(csv.DictReader((DATA / name).open(encoding="utf-8")))


def _outcome(row: dict) -> str:
    before, after = row["before_refusal"], row["after_refusal"]
    if before and not after:
        return "gained_exact"
    if not before and after:
        return "lost_exact"
    if before != after:
        return "moved_cause"
    return "unchanged"


def check() -> tuple[list[str], dict]:
    errors: list[str] = []
    n401 = _rows("n401-dev-parts.csv")
    n428 = _rows("ab-n428-parts.csv")
    parts = _rows("ab-n474-parts.csv")
    identity = _rows("n474-identity.csv")

    cohort = sorted(r["sha256"] for r in n401 if r["refusal"] == CAUSE)
    if sorted(r["sha256"] for r in parts) != cohort:
        errors.append(f"part rows are not the N-401 {CAUSE} parts {cohort}")
    for row in parts:
        if row["before_refusal"] != CAUSE:
            errors.append(f"{row['sha256'][:12]} before refusal is not {CAUSE}")
        if row["after_refusal"] == CAUSE:
            errors.append(f"{row['sha256'][:12]} still refuses with {CAUSE}")
        if row["outcome"] != _outcome(row):
            errors.append(f"{row['sha256'][:12]} outcome disagrees with refusals")

    exact = {r["sha256"] for r in n401 if r["status"] == "exact_ok"}
    exact |= {r["sha256"] for r in n428 if r["outcome"] == "gained_exact"}
    if sorted(r["sha256"] for r in identity) != sorted(exact):
        errors.append("identity rows are not the exact_ok parts before N-474")
    changed = [
        r["sha256"][:12]
        for r in identity
        if r["same"] != "true"
        or r["before_sha16"] != r["after_sha16"]
        or r["after_refusal"]
    ]
    if changed:
        errors.append(f"STEP changed on exact_ok parts: {changed[:5]}")

    summary = {
        "cohort_parts": len(parts),
        "gained_exact": sum(r["outcome"] == "gained_exact" for r in parts),
        "moved_cause": sum(r["outcome"] == "moved_cause" for r in parts),
        "after_refusals": ";".join(r["after_refusal"] for r in parts),
        "exact_parts_checked": len(identity),
        "exact_parts_changed": len(changed),
    }
    return errors, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)
    errors, summary = check()
    for error in errors:
        print(f"FAIL {error}", file=sys.stderr)
    if args.summary:
        for key, value in summary.items():
            print(f"{key}={value}")
    if not errors:
        print("n474 csvs OK")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
