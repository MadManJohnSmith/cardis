#!/usr/bin/env python3
"""Check the N-448 store-circle edge fallback CSVs (issue #864).

Re-derives every figure the evidence note quotes from the committed CSVs:

1. ``n448-cohort.csv`` is exactly the N-401 Dev parts whose primary cause
   is ``edge-spline-exceeded``, in N-401 order;
2. ``n448-edge-pairs.csv`` sums to the cohort's failing-edge totals, and
   ``closed_by_fallback = failing_before - failing_after`` on every row;
3. ``n448-identity.csv`` is exactly the N-401 ``exact_ok`` parts and every
   STEP digest is unchanged (the fallback cannot lose an exact part);
4. no cohort part fails more edges after than before (parts whose probe
   hit its time cap, ``diag_complete=false``, carry no edge counts and
   are left out of the edge totals).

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


def check() -> tuple[list[str], dict]:
    errors: list[str] = []
    n401 = _rows("n401-dev-parts.csv")
    cohort = _rows("n448-cohort.csv")
    pairs = _rows("n448-edge-pairs.csv")
    identity = _rows("n448-identity.csv")

    expected = [r["sha256"] for r in n401 if r["primary_cause"] == "edge-spline-exceeded"]
    if [r["sha256"] for r in cohort] != expected:
        errors.append("cohort is not the N-401 edge-spline-exceeded parts in order")
    complete = [r for r in cohort if r["diag_complete"] == "true"]
    for row in cohort:
        if row["diag_complete"] not in {"true", "false"}:
            errors.append(f"{row['sha256'][:12]} diag_complete is {row['diag_complete']!r}")
        if row["diag_complete"] == "false" and row["failing_edges_before"] != "":
            errors.append(f"{row['sha256'][:12]} incomplete probe carries edge counts")
    before = sum(int(r["failing_edges_before"]) for r in complete)
    after = sum(int(r["failing_edges_after"]) for r in complete)
    for row in complete:
        if int(row["failing_edges_after"]) > int(row["failing_edges_before"]):
            errors.append(f"{row['sha256'][:12]} fails more edges after the fallback")
        if row["n401_cause"] != "edge-spline-exceeded":
            errors.append(f"{row['sha256'][:12]} n401_cause is {row['n401_cause']!r}")
    if sum(int(r["failing_before"]) for r in pairs) != before:
        errors.append("edge-pairs failing_before does not sum to the cohort")
    if sum(int(r["failing_after"]) for r in pairs) != after:
        errors.append("edge-pairs failing_after does not sum to the cohort")
    for row in pairs:
        if int(row["closed_by_fallback"]) != int(row["failing_before"]) - int(row["failing_after"]):
            errors.append(f"{row['surface_pair']}: closed_by_fallback mismatch")
        if int(row["store_circle_match"]) > int(row["failing_before"]):
            errors.append(f"{row['surface_pair']}: more matches than failing edges")
    exact = sorted(r["sha256"] for r in n401 if r["status"] == "exact_ok")
    if sorted(r["sha256"] for r in identity) != exact:
        errors.append("identity rows are not the N-401 exact_ok parts")
    changed = [r["sha256"][:12] for r in identity if r["same"] != "true" or r["before_sha16"] != r["after_sha16"]]
    if changed:
        errors.append(f"STEP changed on exact_ok parts: {changed[:5]}")

    statuses = Counter(r["after_status"] for r in cohort)
    summary = {
        "cohort_parts": len(cohort),
        "probes_complete": len(complete),
        "failing_edges_before": before,
        "failing_edges_after": after,
        "edges_closed": before - after,
        "edges_with_store_circle": sum(int(r["edges_with_store_circle"]) for r in complete),
        "store_line_matches": sum(int(r["store_line_matches"]) for r in complete),
        "parts_without_failing_edge_after": sum(int(r["failing_edges_after"]) == 0 for r in complete),
        "after_exact_ok": statuses.get("exact_ok", 0),
        "after_validation_failed": statuses.get("validation_failed", 0),
        "after_emitter_refused": statuses.get("emitter_refused", 0),
        "exact_parts_checked": len(identity),
        "exact_parts_changed": len(changed),
        "losses": len(changed),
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
        print("n448 csvs OK")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
