#!/usr/bin/env python3
"""Independent recount of dyn-358 from the dyn-266 CSVs."""

from __future__ import annotations

import argparse
import csv
import io
import subprocess
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DYN358_BRANCH = "origin/fleet/dyn-358-dyn342-recount"
DYN358_CHECKS_RELPATH = "docs/evidence/data/dyn-358-dyn342-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
OUT = DATA / "dyn-786-dyn358-recount-checks.csv"
SAVINGS_PREFIXES = ("086a4effaab7", "41e4f9c9cd83", "4d1b6c35efc8")
THROUGHPUT_PREFIX = "34aebc45ad63"
EMPTY_PREFIX = "13bb5c0c4961"


def git_show_text(branch: str, relpath: str) -> str:
    proc = subprocess.run(
        ["git", "show", f"{branch}:{relpath}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise SystemExit(f"cannot read {relpath} from {branch}: {proc.stderr.strip()}")
    return proc.stdout


def read_dyn266(name: str) -> list[dict[str, str]]:
    path = DATA / f"dyn-266-refine-ab-{name}.csv"
    if not path.is_file():
        raise SystemExit(f"missing local CSV: {path}")
    with path.open(encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_published() -> dict[str, dict[str, str]]:
    rows = list(csv.DictReader(io.StringIO(git_show_text(DYN358_BRANCH, DYN358_CHECKS_RELPATH))))
    return {row["check_id"]: row for row in rows}


def part_by_prefix(parts: list[str], prefix: str) -> str:
    matches = [part for part in parts if part.startswith(prefix)]
    if len(matches) != 1:
        raise SystemExit(f"prefix {prefix} matched {len(matches)} parts")
    return matches[0]


def yes_no(flag: bool) -> str:
    return "yes" if flag else "no"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    equivalence = read_dyn266("equivalence")
    counters = read_dyn266("counters")
    stages = read_dyn266("stages")
    groups = read_dyn266("groups")
    published = read_published()

    parts = [row["part_id"] for row in equivalence]
    counter_by_key = {(row["part_id"], row["arm"]): row for row in counters}

    group_residuals: dict[tuple[str, str], int] = defaultdict(int)
    group_rows: dict[tuple[str, str], int] = defaultdict(int)
    for row in groups:
        key = (row["part_id"], row["arm"])
        group_residuals[key] += int(row["residual_evaluations"])
        group_rows[key] += 1

    observed: dict[str, str] = {}
    observed["C0001"] = str(len(parts))
    observed["C0002"] = str(sum(row["baseline_status"] == "timeout" for row in equivalence))
    observed["C0003"] = str(sum(row["variant_status"] == "timeout" for row in equivalence))
    observed["C0004"] = str(sum(row["equivalent"].lower() == "true" for row in equivalence))
    observed["C0005"] = str(
        sum(
            row["both_complete"].lower() == "true" and row["equivalent"].lower() != "true"
            for row in equivalence
        )
    )
    observed["C0006"] = yes_no(
        all(row["equivalence_claim"] == "not-proven-timeout" for row in equivalence)
    )
    observed["C0007"] = str(len(stages))

    next_id = 8
    for row in counters:
        if int(row["group_calls"]) == 0 and int(row["residual_evaluations"]) == 0:
            continue
        key = (row["part_id"], row["arm"])
        observed[f"C{next_id:04d}"] = str(group_residuals[key])
        next_id += 1
        observed[f"C{next_id:04d}"] = str(group_rows[key])
        next_id += 1

    for prefix in SAVINGS_PREFIXES:
        part_id = part_by_prefix(parts, prefix)
        baseline = int(counter_by_key[(part_id, "baseline")]["residual_evaluations"])
        variant = int(counter_by_key[(part_id, "variant")]["residual_evaluations"])
        observed[f"C{next_id:04d}"] = f"{(variant - baseline) / baseline * 100:.2f}%"
        next_id += 1

    throughput_part = part_by_prefix(parts, THROUGHPUT_PREFIX)
    baseline_groups = int(counter_by_key[(throughput_part, "baseline")]["group_calls"])
    variant_groups = int(counter_by_key[(throughput_part, "variant")]["group_calls"])
    observed[f"C{next_id:04d}"] = str(baseline_groups)
    next_id += 1
    observed[f"C{next_id:04d}"] = str(variant_groups)
    next_id += 1
    observed[f"C{next_id:04d}"] = yes_no(variant_groups > baseline_groups)
    next_id += 1

    empty_part = part_by_prefix(parts, EMPTY_PREFIX)
    observed[f"C{next_id:04d}"] = counter_by_key[(empty_part, "baseline")]["group_calls"]
    next_id += 1
    observed[f"C{next_id:04d}"] = counter_by_key[(empty_part, "variant")]["group_calls"]
    next_id += 1

    expected_ids = [f"C{index:04d}" for index in range(1, 32)]
    if sorted(observed) != expected_ids or sorted(published) != expected_ids:
        raise SystemExit("check id mismatch between derived and published sets")

    records = [
        {
            "check_id": check_id,
            "category": published[check_id]["category"],
            "description": published[check_id]["description"],
            "expected": published[check_id]["expected"],
            "observed": observed[check_id],
            "result": "MATCH" if published[check_id]["expected"] == observed[check_id] else "MISMATCH",
        }
        for check_id in expected_ids
    ]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(records)
    mismatches = sum(record["result"] != "MATCH" for record in records)
    print(f"dyn-786: {len(records)} checks, {mismatches} mismatches -> {args.out}")
    return 0 if mismatches == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
