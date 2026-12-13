#!/usr/bin/env python3
"""Independent CSV-only recount of dyn-360 (branch-bridge negative) (dyn-787)."""

from __future__ import annotations

import argparse
import csv
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUT = DATA / "dyn-787-dyn360-recount-checks.csv"

DYN360_REF = "origin/fleet/dyn-360-dyn346-recount"
DYN360_NOTE_REL = "docs/evidence/2026-12-13-dyn-360-dyn346-recount.md"

PARTS = DATA / "dyn-173-dyn128-residual-parts.csv"
EDGES = DATA / "dyn-173-dyn128-residual-edges.csv"
CAUSES = DATA / "dyn-173-dyn128-residual-causes.csv"
SUMMARY = DATA / "dyn-173-dyn128-residual-summary.csv"
DYN346_CHECKS = DATA / "dyn-346-dyn278-recount-checks.csv"
REGRESSION = DATA / "dyn-128-phase2-regression.csv"

EXACT_SOLID = ROOT / "src" / "catpart" / "brep" / "exact_solid.py"
VALIDATOR = ROOT / "scripts" / "triage" / "exact_step_validate.py"

FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CAUSES_ORDER = ("branch-bridge", "acondicionamiento", "busqueda")
PRIORITY = {cause: i for i, cause in enumerate((*CAUSES_ORDER, "otro"))}
TIGHT_PAIRS = {
    "CYLINDRICAL_SURFACE|PLANE",
    "PLANE|CYLINDRICAL_SURFACE",
    "CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE",
}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def cause(edge: dict[str, str]) -> str:
    cls = edge["failure_class"]
    if cls in {"newton-stalled", "spline-not-reached", "interpolation-singular"}:
        return "busqueda"
    if cls == "refinement-not-converged":
        if edge["spline_attempts"] == "1" and edge["entity_pair"] in TIGHT_PAIRS:
            return "acondicionamiento"
        if edge["analytic_branch"] in {"conic:ELLIPSE", "conic:LINE"}:
            return "acondicionamiento"
        return "branch-bridge"
    if cls == "refinement-stagnated":
        return "branch-bridge"
    return "otro"


def parse_const(path: Path, name: str) -> str:
    text = path.read_text(encoding="utf-8")
    match = re.search(rf"^{name}\s*=\s*([0-9.eE+-]+)", text, re.MULTILINE)
    if not match:
        return "MISSING"
    return match.group(1)


def git_show(ref: str, path: str) -> str:
    proc = subprocess.run(
        ["git", "show", f"{ref}:{path}"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode:
        raise SystemExit(f"cannot read {path} from {ref}: {proc.stderr.strip()}")
    return proc.stdout


def git_changed_files(ref: str) -> list[str]:
    proc = subprocess.run(
        ["git", "show", "--name-only", "--pretty=format:", ref],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    return [line for line in proc.stdout.splitlines() if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    parts = read_csv(PARTS)
    edges = read_csv(EDGES)
    causes_rows = {row["proximate_cause"]: row for row in read_csv(CAUSES)}
    summary = {row["metric"]: row["value"] for row in read_csv(SUMMARY)}

    derived = [dict(edge, proximate_cause=cause(edge)) for edge in edges]
    edge_counts = Counter(row["proximate_cause"] for row in derived)
    cause_parts: dict[str, set[str]] = defaultdict(set)
    per_part: dict[str, Counter[str]] = defaultdict(Counter)
    for row in derived:
        cause_parts[row["proximate_cause"]].add(row["sha256"])
        per_part[row["sha256"]][row["proximate_cause"]] += 1
    primary = {
        sha: min(
            (c for c, n in counts.items() if n == max(counts.values())),
            key=lambda c: PRIORITY[c],
        )
        for sha, counts in per_part.items()
        if counts
    }
    multi = sum(
        sum(n > 0 for c, n in counts.items() if c in CAUSES_ORDER) > 1
        for counts in per_part.values()
    )

    checks: list[dict[str, str]] = []

    def add(category: str, description: str, expected: Any, observed: Any) -> None:
        expected, observed = str(expected), str(observed)
        checks.append(
            {
                "check_id": f"C{len(checks) + 1:03d}",
                "category": category,
                "description": description,
                "expected": expected,
                "observed": observed,
                "result": "MATCH" if expected == observed else "MISMATCH",
            }
        )

    add(
        "population",
        "residual cohort parts (dyn-173 parts CSV)",
        summary.get("residual_edge_spline_parts", "MISSING"),
        len(parts),
    )
    add(
        "population",
        "phase-1 edges on residual parts (dyn-173 edges CSV)",
        summary.get("phase1_edges_residual_parts", "MISSING"),
        len(edges),
    )
    for cause_name, label in (
        ("branch-bridge", "branch-bridge edges"),
        ("acondicionamiento", "acondicionamiento edges"),
        ("busqueda", "busqueda edges"),
    ):
        add(
            "cause",
            label,
            causes_rows.get(cause_name, {}).get("edges", "MISSING"),
            edge_counts.get(cause_name, 0),
        )
    add(
        "cause",
        "branch-bridge parts with >=1 edge",
        causes_rows.get("branch-bridge", {}).get("parts_with_cause", "MISSING"),
        len(cause_parts["branch-bridge"]),
    )
    add(
        "cause",
        "branch-bridge primary parts",
        causes_rows.get("branch-bridge", {}).get("parts_primary", "MISSING"),
        sum(v == "branch-bridge" for v in primary.values()),
    )
    add("cause", "unclassified edges", 0, edge_counts.get("otro", 0))
    add(
        "partition",
        "parts with multiple causes",
        summary.get("parts_with_multiple_causes", "MISSING"),
        multi,
    )
    add("partition", "primary labels cover residual cohort", len(parts), len(primary))

    add(
        "pin",
        "SPLINE_SURFACE_TOLERANCE_MM == 5e-5",
        "5.0e-5",
        parse_const(EXACT_SOLID, "SPLINE_SURFACE_TOLERANCE_MM"),
    )
    add(
        "pin",
        "RELAXED_SPLINE_TOLERANCE_MM == 1e-3",
        "1.0e-3",
        parse_const(EXACT_SOLID, "RELAXED_SPLINE_TOLERANCE_MM"),
    )
    add(
        "pin",
        "_SPLINE_MAX_DATA_POINTS == 400",
        "400",
        parse_const(EXACT_SOLID, "_SPLINE_MAX_DATA_POINTS"),
    )
    add(
        "pin",
        "validator MAX_VERTEX_DIST_MM == 1e-3",
        "1e-3",
        parse_const(VALIDATOR, "MAX_VERTEX_DIST_MM"),
    )
    add(
        "pin",
        "validator PLANE_VOLUME_TOL_REL == 1e-6",
        "1e-6",
        parse_const(VALIDATOR, "PLANE_VOLUME_TOL_REL"),
    )

    dyn360_note = git_show(DYN360_REF, DYN360_NOTE_REL)
    add(
        "dyn-360 note",
        "states cohort_gained_exact = 0",
        True,
        "cohort_gained_exact = 0" in dyn360_note,
    )
    add(
        "dyn-360 note",
        "states regression_lost = 0",
        True,
        "regression_lost = 0" in dyn360_note,
    )
    add("dyn-360 note", "mentions 549 branch-bridge edges", True, "549" in dyn360_note)
    add("dyn-360 note", "mentions 36 primary parts", True, "36" in dyn360_note)

    changed_files = git_changed_files(DYN360_REF)
    add(
        "dyn-360 scope",
        "commit touches 3 files (note+csv+script)",
        3,
        len(changed_files),
    )
    add(
        "dyn-360 scope",
        "changed file includes the dyn-360 note",
        DYN360_NOTE_REL,
        DYN360_NOTE_REL if DYN360_NOTE_REL in changed_files else "MISSING",
    )
    add(
        "dyn-360 scope",
        "no src/ file changed",
        0,
        sum(1 for f in changed_files if f.startswith("src/")),
    )

    regression = read_csv(REGRESSION)
    retained = sum(1 for row in regression if row.get("retained") == "1")
    add("regression", "regression sample parts", 150, len(regression))
    add("regression", "regression sample retained count", 150, retained)
    add(
        "regression",
        "regression sample lost count (dyn-346 claim)",
        0,
        len(regression) - retained,
    )

    dyn346_checks = read_csv(DYN346_CHECKS)
    dyn346_failures = [row for row in dyn346_checks if row["result"] != "MATCH"]
    cause_column_diffs = [
        (edge["sha256"], edge["edge_index"], edge["proximate_cause"], cause(edge))
        for edge in edges
        if edge["proximate_cause"] != cause(edge)
    ]

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(checks)

    failures = [row for row in checks if row["result"] != "MATCH"]
    print(
        f"dyn-787 recount of dyn-360: {len(checks)} checks, {len(failures)} mismatches; "
        f"{args.out.relative_to(ROOT)}"
    )
    for row in failures:
        print(
            f"{row['check_id']} {row['description']}: expected {row['expected']}, observed {row['observed']}"
        )
    print(
        f"dyn-346 checks CSV: {len(dyn346_checks)} rows, {len(dyn346_failures)} mismatches"
    )
    for row in cause_column_diffs[:5]:
        print(
            f"proximate_cause disagreement {row[0]} edge {row[1]}: committed {row[2]}, rule {row[3]}"
        )
    return 1 if failures or dyn346_failures or cause_column_diffs else 0


if __name__ == "__main__":
    raise SystemExit(main())
