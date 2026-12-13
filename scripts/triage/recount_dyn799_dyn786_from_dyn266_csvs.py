#!/usr/bin/env python3
"""Independent recount of dyn-786 from the dyn-266 CSVs.

Every observed value is re-derived from the four local dyn-266 CSVs
(equivalence, counters, stages, groups). dyn-786's published checks CSV
is read read-only from its branch and used only as the comparison
target: its values are never fed into the derivation. No dyn-786 or
dyn-799 artefact is edited, and no corpus payload, STEP file, runtime
JSONL or held-out data is read.
"""

from __future__ import annotations

import argparse
import csv
import io
import subprocess
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
TARGET_BRANCH = "origin/fleet/dyn-786-dyn358-recount"
TARGET_CHECKS = "docs/evidence/data/dyn-786-dyn358-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
OUT = DATA / "dyn-799-dyn786-recount-checks.csv"
COUNTER_PREFIX_LEN = 12
PART_PREFIX_LEN = 8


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


def read_target() -> list[dict[str, str]]:
    return list(
        csv.DictReader(io.StringIO(git_show_text(TARGET_BRANCH, TARGET_CHECKS)))
    )


def prefix_of(part_id: str, length: int) -> str:
    return part_id[:length]


def yes_no(flag: bool) -> str:
    return "yes" if flag else "no"


def derive(equivalence, counters, stages, groups) -> dict[tuple[str, str], str]:
    parts = [row["part_id"] for row in equivalence]
    prefixes = {prefix_of(part, COUNTER_PREFIX_LEN) for part in parts}
    if len(prefixes) != len(parts):
        raise SystemExit("part id prefixes are not unique")

    counter_by_key = {(row["part_id"], row["arm"]): row for row in counters}

    group_residuals: dict[tuple[str, str], int] = defaultdict(int)
    group_rows: dict[tuple[str, str], int] = defaultdict(int)
    for row in groups:
        key = (row["part_id"], row["arm"])
        group_residuals[key] += int(row["residual_evaluations"])
        group_rows[key] += 1

    observed: dict[tuple[str, str], str] = {}

    def put(category: str, description: str, value: str) -> None:
        key = (category, description)
        if key in observed:
            raise SystemExit(f"duplicate check: {key}")
        observed[key] = value

    put("parts", "number of parts", str(len(parts)))
    put(
        "parts",
        "parts with baseline timeout",
        str(sum(row["baseline_status"] == "timeout" for row in equivalence)),
    )
    put(
        "parts",
        "parts with variant timeout",
        str(sum(row["variant_status"] == "timeout" for row in equivalence)),
    )
    put(
        "parts",
        "parts with exact_ok in both arms",
        str(
            sum(
                row["baseline_status"] == "exact_ok"
                and row["variant_status"] == "exact_ok"
                for row in equivalence
            )
        ),
    )
    put(
        "equivalence",
        "exact losses between completed parts",
        str(
            sum(
                row["both_complete"].lower() == "true"
                and row["step_exact_equal"].lower() != "true"
                for row in equivalence
            )
        ),
    )
    put(
        "equivalence",
        "all parts not-proven-timeout",
        yes_no(
            all(row["equivalence_claim"] == "not-proven-timeout" for row in equivalence)
        ),
    )
    put("equivalence", "stages rows", str(len(stages)))

    for row in counters:
        residual = int(row["residual_evaluations"])
        calls = int(row["group_calls"])
        if calls == 0 and residual == 0:
            continue
        key = (row["part_id"], row["arm"])
        label = f"{prefix_of(row['part_id'], COUNTER_PREFIX_LEN)} {row['arm']}"
        put(
            "counter_vs_groups",
            f"{label} residual_evaluations matches groups sum",
            str(group_residuals[key]),
        )
        put(
            "counter_vs_groups",
            f"{label} group_calls matches groups count",
            str(group_rows[key]),
        )

    for part_id in parts:
        baseline = counter_by_key[(part_id, "baseline")]
        variant = counter_by_key[(part_id, "variant")]
        baseline_residual = int(baseline["residual_evaluations"])
        variant_residual = int(variant["residual_evaluations"])
        part_label = prefix_of(part_id, PART_PREFIX_LEN)
        counter_label = prefix_of(part_id, COUNTER_PREFIX_LEN)
        if baseline_residual == 0 and variant_residual == 0:
            put(
                "timeout_part", f"{part_label} baseline groups", baseline["group_calls"]
            )
            put("timeout_part", f"{part_label} variant groups", variant["group_calls"])
            continue
        delta = (variant_residual - baseline_residual) / baseline_residual * 100
        if delta < 0:
            put("residual_savings", f"{counter_label} delta percent", f"{delta:.2f}%")
        else:
            baseline_groups = int(baseline["group_calls"])
            variant_groups = int(variant["group_calls"])
            put("throughput", f"{part_label} baseline groups", str(baseline_groups))
            put("throughput", f"{part_label} variant groups", str(variant_groups))
            put(
                "throughput",
                f"{part_label} variant groups > baseline",
                yes_no(variant_groups > baseline_groups),
            )

    return observed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    target = read_target()
    observed = derive(
        read_dyn266("equivalence"),
        read_dyn266("counters"),
        read_dyn266("stages"),
        read_dyn266("groups"),
    )

    records = []
    for row in target:
        key = (row["category"], row["description"])
        if key not in observed:
            raise SystemExit(f"target check not re-derived: {row['check_id']} {key}")
        mine = observed[key]
        records.append(
            {
                "check_id": row["check_id"],
                "category": row["category"],
                "description": row["description"],
                "expected": row["observed"],
                "observed": mine,
                "result": "MATCH" if mine == row["observed"] else "MISMATCH",
            }
        )
    if len(records) != len(observed):
        raise SystemExit(
            f"derived {len(observed)} checks but target has {len(records)} rows"
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(records)
    mismatches = sum(record["result"] != "MATCH" for record in records)
    print(
        f"dyn-799/dyn-786: {len(records)} checks, {mismatches} mismatches -> {args.out}"
    )
    return 0 if mismatches == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
