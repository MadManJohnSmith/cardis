#!/usr/bin/env python3
"""Check the N-411..N-415 no-closed-shell shard CSVs (issues #839..#843).

Re-derives every figure the evidence note quotes from the committed CSVs:

1. the five ``n411-ncs-shard-K.csv`` files hold exactly the N-401 Dev
   ``no-closed-shell`` parts that the dyn-126 sample left unmeasured,
   sorted by sha256, split at the issue row ranges;
2. every row's ``outcome`` follows from its N-401 cause and its after
   status and cause, and its ``pool`` from the probe's triangle count;
3. ``n411-ncs-summary.csv`` equals the counts of the shard files.

``--summary`` prints the totals.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRIAGE = ROOT / "scripts" / "triage"
if str(TRIAGE) not in sys.path:
    sys.path.insert(0, str(TRIAGE))

import build_n411_ncs_shards as build  # noqa: E402

DATA = build.DATA


def _rows(name: str) -> list[dict[str, str]]:
    return list(csv.DictReader((DATA / name).open(encoding="utf-8")))


def check() -> tuple[list[str], dict[str, dict[str, int]]]:
    errors: list[str] = []
    population = build.population()
    counts: dict[str, dict[str, int]] = {}
    totals = {key: 0 for key in build.SUMMARY_COLUMNS[1:]}
    for shard, first, last in build.SHARDS:
        rows = _rows(f"n411-ncs-shard-{shard}.csv")
        expected = [r["sha256"] for r in population[first - 1 : last]]
        if [r["sha256"] for r in rows] != expected:
            errors.append(f"shard {shard}: rows are not population rows {first}-{last}")
        if [r["row"] for r in rows] != [str(i) for i in range(first, last + 1)]:
            errors.append(f"shard {shard}: row numbers are not {first}-{last}")
        for row in rows:
            tag = f"shard {shard} {row['sha256'][:12]}"
            if row["shard"] != str(shard):
                errors.append(f"{tag}: shard column is {row['shard']!r}")
            if row["n401_primary_cause"] != "no-closed-shell":
                errors.append(f"{tag}: N-401 cause is {row['n401_primary_cause']!r}")
            want = build.outcome(
                row["n401_primary_cause"],
                row["after_status"],
                row["after_primary_cause"],
            )
            if row["outcome"] != want:
                errors.append(f"{tag}: outcome {row['outcome']!r}, expected {want!r}")
            if row["outcome"] == "gained_exact" and not (
                row["after_rule1_ok"]
                == row["after_rule2_ok"]
                == row["after_rule3_ok"]
                == "yes"
            ):
                errors.append(f"{tag}: exact_ok without Rules 1-3")
            count = row["rescue_triangle_count"]
            if row["pool"] == "empty" and count != "0":
                errors.append(f"{tag}: empty pool with {count!r} triangles")
            if row["pool"] == "non-empty" and not (count.isdigit() and int(count) > 0):
                errors.append(f"{tag}: non-empty pool with {count!r} triangles")
            if row["pool"] in {"empty", "non-empty"} and row["probe_status"] != "ok":
                errors.append(f"{tag}: pool from a probe that did not finish")
        shard_counts = build.summarize(rows)
        counts[str(shard)] = shard_counts
        for key, value in shard_counts.items():
            totals[key] += value
    counts["total"] = totals

    summary = {r["shard"]: r for r in _rows("n411-ncs-summary.csv")}
    if sorted(summary) != sorted(counts):
        errors.append(f"summary shards are {sorted(summary)}")
    for shard, shard_counts in counts.items():
        row = summary.get(shard, {})
        for key, value in shard_counts.items():
            if row.get(key) != str(value):
                errors.append(f"summary {shard} {key}: {row.get(key)!r} != {value}")
    return errors, counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)
    errors, counts = check()
    for error in errors:
        print(f"FAIL {error}", file=sys.stderr)
    if args.summary:
        for shard, values in counts.items():
            print(shard, " ".join(f"{k}={v}" for k, v in values.items()))
    if not errors:
        print("n411 ncs shard csvs OK")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
