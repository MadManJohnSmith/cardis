#!/usr/bin/env python3
"""Independent CSV-only recount of dyn-346 (branch-bridge negative) (dyn-360)."""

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
OUT = DATA / "dyn-360-dyn346-recount-checks.csv"

DYN346_REF = "56efad702c9a22632a6ecc5893c0dd04b9e49698"
DYN346_NOTE_REL = "docs/evidence/2026-12-13-dyn-346-dyn278-recount.md"

COHORT = DATA / "dyn-128-phase2-cohort.csv"
EDGES = DATA / "dyn-128-edge-spline-edges.csv"
REGRESSION = DATA / "dyn-128-phase2-regression.csv"

EXACT_SOLID = ROOT / "src" / "catpart" / "brep" / "exact_solid.py"
VALIDATOR = ROOT / "scripts" / "triage" / "exact_step_validate.py"

FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CAUSES = ("branch-bridge", "acondicionamiento", "busqueda")
PRIORITY = {cause: i for i, cause in enumerate((*CAUSES, "otro"))}
TIGHT_PAIRS = {
    "CYLINDRICAL_SURFACE|PLANE",
    "PLANE|CYLINDRICAL_SURFACE",
    "CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE",
}


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), [dict(row) for row in reader]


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


def git_show(ref_path: str) -> str:
    proc = subprocess.run(
        ["git", "show", f"{DYN346_REF}:{ref_path}"], cwd=ROOT,
        capture_output=True, text=True, check=False,
    )
    if proc.returncode:
        raise SystemExit(f"cannot read {ref_path} from {DYN346_REF}: {proc.stderr.strip()}")
    return proc.stdout


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()

    _cohort_header, cohort = read_csv(COHORT)
    _edge_header, all_edges = read_csv(EDGES)
    _reg_header, regression = read_csv(REGRESSION)

    residual = [r for r in cohort if r["after_status"] == "emitter_refused"
                and r["after_refusal"] == "edge-spline-exceeded"]
    residual_ids = {r["sha256"] for r in residual}
    derived_edges = [dict(r, proximate_cause=cause(r)) for r in all_edges
                     if r["sha256"] in residual_ids]
    edge_counts = Counter(r["proximate_cause"] for r in derived_edges)
    cause_parts: dict[str, set[str]] = defaultdict(set)
    per_part: dict[str, Counter[str]] = defaultdict(Counter)
    for row in derived_edges:
        cause_parts[row["proximate_cause"]].add(row["sha256"])
        per_part[row["sha256"]][row["proximate_cause"]] += 1
    primary = {}
    for sha in sorted(residual_ids):
        counts = per_part[sha]
        primary[sha] = min(
            (c for c, n in counts.items() if n == max(counts.values())),
            key=lambda c: PRIORITY[c],
        ) if counts else ""

    checks: list[dict[str, str]] = []

    def add(category: str, description: str, expected: Any, observed: Any) -> None:
        expected, observed = str(expected), str(observed)
        checks.append({"check_id": f"C{len(checks) + 1:03d}", "category": category,
                       "description": description, "expected": expected,
                       "observed": observed,
                       "result": "MATCH" if expected == observed else "MISMATCH"})

    add("population", "residual cohort parts (dyn-173 input)", 86, len(residual_ids))
    add("population", "phase-1 edges on residual parts", 1027, len(derived_edges))
    add("cause", "branch-bridge edges", 549, edge_counts.get("branch-bridge", 0))
    add("cause", "branch-bridge parts with >=1 edge", 47, len(cause_parts["branch-bridge"]))
    add("cause", "branch-bridge primary parts", 36,
        sum(v == "branch-bridge" for v in primary.values()))
    add("cause", "acondicionamiento edges", 235, edge_counts.get("acondicionamiento", 0))
    add("cause", "busqueda edges", 243, edge_counts.get("busqueda", 0))
    add("cause", "unclassified edges", 0, edge_counts.get("otro", 0))
    add("partition", "parts with multiple causes", 40,
        sum(sum(n > 0 for c, n in counts.items() if c in CAUSES) > 1
            for counts in per_part.values()))
    add("partition", "primary labels cover residual cohort", 86, len(primary))

    add("pin", "SPLINE_SURFACE_TOLERANCE_MM == 5e-5", "5.0e-5",
        parse_const(EXACT_SOLID, "SPLINE_SURFACE_TOLERANCE_MM"))
    add("pin", "RELAXED_SPLINE_TOLERANCE_MM == 1e-3", "1.0e-3",
        parse_const(EXACT_SOLID, "RELAXED_SPLINE_TOLERANCE_MM"))
    add("pin", "_SPLINE_MAX_DATA_POINTS == 400", "400",
        parse_const(EXACT_SOLID, "_SPLINE_MAX_DATA_POINTS"))
    add("pin", "validator MAX_VERTEX_DIST_MM == 1e-3", "1e-3",
        parse_const(VALIDATOR, "MAX_VERTEX_DIST_MM"))
    add("pin", "validator PLANE_VOLUME_TOL_REL == 1e-6", "1e-6",
        parse_const(VALIDATOR, "PLANE_VOLUME_TOL_REL"))

    dyn346_note = git_show(DYN346_NOTE_REL)
    add("dyn-346 note", "states cohort_gained_exact = 0", True,
        "cohort_gained_exact=0" in dyn346_note)
    add("dyn-346 note", "states regression_lost = 0", True,
        "regression_lost=0" in dyn346_note)
    add("dyn-346 note", "mentions 549 branch-bridge edges", True,
        "549" in dyn346_note)
    add("dyn-346 note", "mentions 36 primary parts", True,
        "36" in dyn346_note)

    changed = subprocess.run(
        ["git", "show", "--name-only", "--pretty=format:", DYN346_REF], cwd=ROOT,
        capture_output=True, text=True, check=False,
    )
    changed_files = [f for f in changed.stdout.splitlines() if f.strip()]
    add("dyn-346 scope", "commit touches 3 files (note+csv+script)", 3, len(changed_files))
    add("dyn-346 scope", "changed file includes the dyn-346 note", DYN346_NOTE_REL,
        changed_files[0] if changed_files else "MISSING")
    add("dyn-346 scope", "no src/ file changed", 0,
        sum(1 for f in changed_files if f.startswith("src/")))

    add("regression", "regression sample parts", 150, len(regression))
    add("regression", "regression sample retained count", 150,
        sum(1 for r in regression if r.get("retained") == "1"))
    add("regression", "regression sample lost count (dyn-346 claim)", 0,
        len(regression) - sum(1 for r in regression if r.get("retained") == "1"))

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(checks)

    failures = [r for r in checks if r["result"] != "MATCH"]
    print(f"dyn-360 recount: {len(checks)} checks, {len(failures)} mismatches; {args.out.relative_to(ROOT)}")
    for row in failures:
        print(f"{row['check_id']} {row['description']}: expected {row['expected']}, observed {row['observed']}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
