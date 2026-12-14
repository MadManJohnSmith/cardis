#!/usr/bin/env python3
"""Check the N-476 decoded B-spline containment CSVs (issue #880).

Re-derives every figure the evidence note quotes from the committed CSVs:

1. ``ab-n476-parts.csv`` is exactly the N-401 Dev parts whose primary
   cause is ``unsupported-surface``, in N-401 order, every one still
   refuses with that cause before the change, and every ``outcome``
   follows from its before and after columns;
2. no part loses ``exact_ok``;
3. ``n476-identity.csv`` is exactly the Dev parts that were ``exact_ok``
   before this change (N-401 ``exact_ok`` plus the N-428, N-475,
   N-472, N-471 and N-473 gains) and every STEP digest is unchanged.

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
CAUSE = "unsupported-surface"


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


def check() -> tuple[list[str], dict]:
    errors: list[str] = []
    n401 = _rows("n401-dev-parts.csv")
    n428 = _rows("ab-n428-parts.csv")
    n475 = _rows("ab-n475-parts.csv")
    n472 = _rows("ab-n472-parts.csv")
    n471 = _rows("ab-n471-parts.csv")
    n473 = _rows("ab-n473-parts.csv")
    parts = _rows("ab-n476-parts.csv")
    identity = _rows("n476-identity.csv")

    cohort = [r["sha256"] for r in n401 if r["primary_cause"] == CAUSE]
    if [r["sha256"] for r in parts] != cohort:
        errors.append(f"part rows are not the N-401 {CAUSE} parts in order")
    for row in parts:
        tag = row["sha256"][:12]
        if row["before_cause"] != CAUSE:
            errors.append(f"{tag} before cause is {row['before_cause']}, not {CAUSE}")
        if row["outcome"] != _outcome(row):
            errors.append(f"{tag} outcome disagrees with its columns")
        if row["outcome"] == "lost_exact":
            errors.append(f"{tag} lost exact_ok")

    exact = {r["sha256"] for r in n401 if r["status"] == "exact_ok"}
    exact |= {r["sha256"] for r in n428 if r["outcome"] == "gained_exact"}
    exact |= {r["sha256"] for r in n475 if r["outcome"] == "gained_exact"}
    exact |= {r["sha256"] for r in n472 if r["outcome"] == "gained_exact"}
    exact |= {r["sha256"] for r in n471 if r["outcome"] == "gained_exact"}
    exact |= {r["sha256"] for r in n473 if r["outcome"] == "gained_exact"}
    if sorted(r["sha256"] for r in identity) != sorted(exact):
        errors.append("identity rows are not the exact_ok parts before N-476")
    changed = [
        r["sha256"][:12]
        for r in identity
        if r["same"] != "true"
        or r["before_sha16"] != r["after_sha16"]
        or r["after_refusal"]
    ]
    if changed:
        errors.append(f"STEP changed on exact_ok parts: {changed[:5]}")

    outcomes = Counter(r["outcome"] for r in parts)
    after_causes = Counter(r["after_cause"] for r in parts)
    summary = {
        "parts": len(parts),
        "gained_exact": outcomes.get("gained_exact", 0),
        "moved_cause": outcomes.get("moved_cause", 0),
        "unchanged": outcomes.get("unchanged", 0),
        "lost_exact": outcomes.get("lost_exact", 0),
        "after_causes": ";".join(f"{k}={v}" for k, v in sorted(after_causes.items())),
        "valid_solid_rule3_only": sum(
            r["rule1_ok"] == "true"
            and r["rule2_ok"] == "true"
            and r["rule3_ok"] == "false"
            for r in parts
        ),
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
        print("n476 csvs OK")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
