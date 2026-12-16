#!/usr/bin/env python3
"""Check the cadmpeg analytic-record port CSVs.

Re-derives every figure the evidence note quotes from the committed CSVs:

1. ``ab-cadmpeg-records-parts.csv`` holds distinct N-401 Dev parts that are
   not ``exact_ok`` in N-401, and every ``outcome`` follows from its before
   and after columns;
2. no part loses ``exact_ok``;
3. in ``cadmpeg-records-identity.csv`` every part the base writes a STEP
   for has the same digest and no refusal on the branch.

``--summary`` prints the headline figures.
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"


def _rows(name: str) -> list[dict]:
    return list(csv.DictReader((DATA / name).open(encoding="utf-8")))


def _outcome(row: dict) -> str:
    before, after = row["before_status"], row["after_status"]
    if before != "exact_ok" and after == "exact_ok":
        return "gained_exact"
    if before == "exact_ok" and after != "exact_ok":
        return "lost_exact"
    if row["before_cause"] != row["after_cause"]:
        return "moved_cause"
    return "unchanged"


def _count(rows: list[dict], column: str) -> str:
    return ";".join(f"{k}={v}" for k, v in sorted(Counter(r[column] for r in rows).items()))


def check() -> tuple[list[str], dict]:
    errors: list[str] = []
    n401 = {r["sha256"]: r for r in _rows("n401-dev-parts.csv")}
    parts = _rows("ab-cadmpeg-records-parts.csv")
    identity = _rows("cadmpeg-records-identity.csv")

    shas = [r["sha256"] for r in parts]
    if len(set(shas)) != len(shas):
        errors.append("a part appears twice in the part rows")
    for row in parts:
        tag = row["sha256"][:12]
        ref = n401.get(row["sha256"])
        if ref is None:
            errors.append(f"{tag} is not an N-401 Dev part")
        elif ref["status"] == "exact_ok" or ref["status"] != row["n401_status"]:
            errors.append(f"{tag} N-401 status is wrong or exact_ok")
        if row["outcome"] != _outcome(row):
            errors.append(f"{tag} outcome disagrees with its columns")
        if row["outcome"] == "lost_exact":
            errors.append(f"{tag} lost exact_ok")

    written = [r for r in identity if r["base_sha16"]]
    changed = [
        r["sha256"][:12]
        for r in written
        if r["after_sha16"] != r["base_sha16"] or r["after_refusal"]
    ]
    if changed:
        errors.append(f"STEP changed on parts the base writes: {changed[:5]}")
    for row in identity:
        same = row["base_sha16"] == row["after_sha16"] and (
            row["base_refusal"] == row["after_refusal"]
        )
        if row["same"] != ("true" if same else "false"):
            errors.append(f"{row['sha256'][:12]} same flag disagrees with its columns")

    outcomes = Counter(r["outcome"] for r in parts)
    summary = {
        "parts": len(parts),
        "before_status": _count(parts, "before_status"),
        "after_status": _count(parts, "after_status"),
        "gained_exact": outcomes.get("gained_exact", 0),
        "moved_cause": outcomes.get("moved_cause", 0),
        "unchanged": outcomes.get("unchanged", 0),
        "lost_exact": outcomes.get("lost_exact", 0),
        "identity_parts": len(identity),
        "identity_base_written": len(written),
        "identity_base_written_changed": len(changed),
        "identity_newly_written": sum(
            1 for r in identity if not r["base_sha16"] and r["after_sha16"]
        ),
        "identity_refusal_moved": sum(
            1
            for r in identity
            if not r["base_sha16"] and r["base_refusal"] != r["after_refusal"]
        ),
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
        print("cadmpeg records csvs OK")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
