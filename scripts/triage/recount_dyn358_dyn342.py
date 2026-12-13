#!/usr/bin/env python3
"""Independent recount of dyn-342 (independent recount of dyn-320)."""

from __future__ import annotations

import argparse
import csv
import io
import subprocess
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
DYN342_BRANCH = "origin/main"
DYN342_CHECKS_RELPATH = "docs/evidence/data/dyn-342-dyn320-recount-checks.csv"
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
OUT = DATA / "dyn-358-dyn342-recount-checks.csv"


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


def read_csv_local(name: str) -> list[dict[str, str]]:
    path = DATA / f"dyn-266-refine-ab-{name}.csv"
    if not path.is_file():
        raise SystemExit(f"missing local CSV: {path}")
    with path.open(encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def read_dyn342_checks() -> dict[str, str]:
    text = git_show_text(DYN342_BRANCH, DYN342_CHECKS_RELPATH)
    rows = list(csv.DictReader(io.StringIO(text)))
    return {r["check_id"]: r["expected"] for r in rows}


def yes_no(flag: bool) -> str:
    return "yes" if flag else "no"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    stages = read_csv_local("stages")
    counters = read_csv_local("counters")
    groups = read_csv_local("groups")
    equivalence = read_csv_local("equivalence")

    published = read_dyn342_checks()

    parts = sorted({r["part_id"] for r in equivalence})
    n_parts = len(parts)
    baseline_timeout = sum(1 for r in equivalence if r["baseline_status"] == "timeout")
    variant_timeout = sum(1 for r in equivalence if r["variant_status"] == "timeout")
    exact_ok = sum(1 for r in equivalence if r["equivalent"].lower() == "true")
    all_not_proven = all(r["equivalence_claim"] == "not-proven-timeout" for r in equivalence)
    exact_losses = sum(
        1 for r in equivalence
        if r["both_complete"].lower() == "true" and r["equivalent"].lower() != "true"
    )

    group_resid_sum = defaultdict(int)
    group_count = defaultdict(int)
    for r in groups:
        group_resid_sum[(r["part_id"], r["arm"])] += int(r["residual_evaluations"])
        group_count[(r["part_id"], r["arm"])] += 1

    counter_lookup = {(r["part_id"], r["arm"]): r for r in counters}

    records: list[dict[str, str]] = []

    def add(check_id: str, category: str, description: str, observed: str) -> None:
        expected = published[check_id]
        records.append(
            {
                "check_id": check_id,
                "category": category,
                "description": description,
                "expected": expected,
                "observed": observed,
                "result": "MATCH" if expected == observed else "MISMATCH",
            }
        )

    add("C0001", "parts", "number of parts", str(n_parts))
    add("C0002", "parts", "parts with baseline timeout", str(baseline_timeout))
    add("C0003", "parts", "parts with variant timeout", str(variant_timeout))
    add("C0004", "parts", "parts with exact_ok in both arms", str(exact_ok))
    add("C0005", "equivalence", "exact losses between completed parts", str(exact_losses))
    add("C0006", "equivalence", "all parts not-proven-timeout", yes_no(all_not_proven))
    add("C0007", "equivalence", "stages rows", str(len(stages)))

    cid = 8
    for r in counters:
        pid = r["part_id"]
        arm = r["arm"]
        if int(r["group_calls"]) == 0 and int(r["residual_evaluations"]) == 0:
            continue
        short = pid[:12]
        add(f"C{cid:04d}", "counter_vs_groups",
            f"{short} {arm} residual_evaluations matches groups sum",
            str(group_resid_sum[(pid, arm)]))
        cid += 1
        add(f"C{cid:04d}", "counter_vs_groups",
            f"{short} {arm} group_calls matches groups count",
            str(group_count[(pid, arm)]))
        cid += 1

    for short in ["086a4effaab7", "41e4f9c9cd83", "4d1b6c35efc8"]:
        pid = next(p for p in parts if p.startswith(short))
        b = int(counter_lookup[(pid, "baseline")]["residual_evaluations"])
        v = int(counter_lookup[(pid, "variant")]["residual_evaluations"])
        delta = (v - b) / b * 100
        add(f"C{cid:04d}", "residual_savings", f"{short} delta percent", f"{delta:.2f}%")
        cid += 1

    pid34 = next(p for p in parts if p.startswith("34aebc45ad63"))
    b_groups = int(counter_lookup[(pid34, "baseline")]["group_calls"])
    v_groups = int(counter_lookup[(pid34, "variant")]["group_calls"])
    add(f"C{cid:04d}", "throughput", "34aebc45 baseline groups", str(b_groups))
    cid += 1
    add(f"C{cid:04d}", "throughput", "34aebc45 variant groups", str(v_groups))
    cid += 1
    add(f"C{cid:04d}", "throughput", "34aebc45 variant groups > baseline", yes_no(v_groups > b_groups))
    cid += 1

    pid13 = next(p for p in parts if p.startswith("13bb5c0c4961"))
    add(f"C{cid:04d}", "timeout_part", "13bb5c0c baseline groups",
        counter_lookup[(pid13, "baseline")]["group_calls"])
    cid += 1
    add(f"C{cid:04d}", "timeout_part", "13bb5c0c variant groups",
        counter_lookup[(pid13, "variant")]["group_calls"])
    cid += 1

    assert len(records) == 31, f"expected 31 checks, got {len(records)}"

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(records)
    mismatches = sum(1 for r in records if r["result"] != "MATCH")
    print(f"dyn-358: {len(records)} checks, {mismatches} mismatches -> {args.out}")
    return 0 if mismatches == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
