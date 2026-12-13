#!/usr/bin/env python3
"""Independent recount of dyn-354, re-derived from the raw dyn-173 CSVs.

dyn-354 (``origin/fleet/dyn-354-dyn338-recount``) claimed 2,150 checks with
0 mismatches over dyn-173's residual-86 partition, and confirmed dyn-207,
dyn-218, dyn-223, dyn-229, dyn-233, dyn-238, dyn-240, dyn-245, dyn-248,
dyn-252, dyn-255, dyn-258, dyn-261, dyn-265, dyn-268, dyn-286, dyn-299,
dyn-307, dyn-322, dyn-331 and dyn-338. This script does not take any
dyn-354 aggregate as input to its derivation: it reapplies dyn-173's
per-edge cause predicates to the committed dyn-173 edge CSV, rebuilds
every per-part and cause/class/partition/summary table from those
derived labels, and only then compares -- read-only -- against dyn-173's
published tables and the family-validated checks CSVs up to dyn-354.
No dyn-173 or earlier recount artifact is edited; no corpus payload,
STEP file, runtime JSONL or held-out v2 data is read. The only write is
``docs/evidence/data/dyn-784-dyn354-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import csv
import io
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
OUT = DATA / "dyn-784-dyn354-recount-checks.csv"
DYN173_FILES = {
    "edges": "dyn-173-dyn128-residual-edges.csv",
    "parts": "dyn-173-dyn128-residual-parts.csv",
    "causes": "dyn-173-dyn128-residual-causes.csv",
    "classes": "dyn-173-dyn128-residual-classes.csv",
    "summary": "dyn-173-dyn128-residual-summary.csv",
}
DYN173_REFS = ("origin/fleet/dyn-173-dyn128-residual86", "main", "origin/main")
DYN207_REFS = ("main", "origin/main")
DYN218_REFS = ("main", "origin/main", "origin/fleet/dyn-218-dyn207-recount")
DYN223_REFS = ("main", "origin/main", "origin/fleet/dyn-223-dyn218-recount")
DYN229_REFS = ("main", "origin/main")
DYN233_REFS = ("origin/fleet/dyn-233-dyn229-recount", "fleet/dyn-233-dyn229-recount", "main", "origin/main")
DYN238_REFS = ("origin/fleet/dyn-238-dyn233-recount", "fleet/dyn-238-dyn233-recount", "main", "origin/main")
DYN240_REFS = ("origin/fleet/dyn-240-dyn238-recount", "fleet/dyn-240-dyn238-recount", "main", "origin/main")
DYN245_REFS = ("origin/t3/dyn-245-dyn240-recount", "t3/dyn-245-dyn240-recount", "main", "origin/main")
DYN248_REFS = ("origin/t3/dyn-248-dyn245-recount", "t3/dyn-248-dyn245-recount", "main", "origin/main")
DYN252_REFS = ("origin/t3/dyn-252-dyn248-recount", "t3/dyn-252-dyn248-recount", "main", "origin/main")
DYN255_REFS = ("origin/t3/dyn-255-dyn252-recount", "t3/dyn-255-dyn252-recount", "main", "origin/main")
DYN258_REFS = ("origin/t3/dyn-258-dyn255-recount", "t3/dyn-258-dyn255-recount", "main", "origin/main")
DYN261_REFS = ("origin/t3/dyn-261-dyn258-recount", "t3/dyn-261-dyn258-recount", "main", "origin/main")
DYN265_REFS = ("origin/t3/dyn-265-dyn261-recount", "t3/dyn-265-dyn261-recount", "main", "origin/main")
DYN268_REFS = ("origin/t3/dyn268-dyn265-recount", "t3/dyn268-dyn265-recount", "main", "origin/main")
DYN286_REFS = ("origin/fleet/dyn-286-dyn268-recount", "fleet/dyn-286-dyn268-recount", "main", "origin/main")
DYN299_REFS = ("origin/t3/dyn-299-dyn286-recount", "t3/dyn-299-dyn286-recount", "main", "origin/main")
DYN307_REFS = ("origin/t3/dyn-307-dyn299-recount", "t3/dyn-307-dyn299-recount", "main", "origin/main")
DYN322_REFS = ("origin/t3/dyn-322-dyn307-recount", "t3/dyn-322-dyn307-recount", "main", "origin/main")
DYN331_REFS = ("94dbf433", "origin/t3/dyn-331-dyn322-recount", "t3/dyn-331-dyn322-recount", "main", "origin/main")
DYN338_REFS = ("origin/t3/dyn-338-dyn331-recount", "t3/dyn-338-dyn331-recount", "main", "origin/main")
DYN354_REFS = ("origin/fleet/dyn-354-dyn338-recount", "fleet/dyn-354-dyn338-recount", "main", "origin/main")
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]
CAUSES = ("branch-bridge", "acondicionamiento", "busqueda", "otro")
TIE_ORDER = {cause: rank for rank, cause in enumerate(CAUSES)}
SEARCH_FAILURES = {"newton-stalled", "spline-not-reached", "interpolation-singular"}
TIGHT_ONLY_PAIRS = {
    "CYLINDRICAL_SURFACE|PLANE",
    "PLANE|CYLINDRICAL_SURFACE",
    "CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE",
}
CONIC_BRANCHES = {"conic:ELLIPSE", "conic:LINE"}


def parse_csv(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text)))


def git_text(ref: str, rel: str) -> str | None:
    proc = subprocess.run(
        ["git", "show", f"{ref}:{rel}"], cwd=ROOT, capture_output=True, text=True
    )
    return proc.stdout if proc.returncode == 0 else None


def read_dyn173(name: str) -> list[dict[str, str]]:
    path = DATA / DYN173_FILES[name]
    if path.exists():
        return parse_csv(path.read_text(encoding="utf-8"))
    rel = f"docs/evidence/data/{DYN173_FILES[name]}"
    for ref in DYN173_REFS:
        text = git_text(ref, rel)
        if text is not None:
            return parse_csv(text)
    raise SystemExit(f"cannot read {rel} locally or from {DYN173_REFS}")


def read_checks(rel: str, refs: str | tuple[str, ...] | None = None) -> list[dict[str, str]]:
    local = ROOT / rel
    if local.exists():
        return parse_csv(local.read_text(encoding="utf-8"))
    if refs is None:
        raise SystemExit(f"missing checks CSV {rel}")
    candidates = (refs,) if isinstance(refs, str) else refs
    for ref in candidates:
        text = git_text(ref, rel)
        if text is not None:
            return parse_csv(text)
    raise SystemExit(f"cannot read {rel} from {candidates}")


def derive_cause(row: dict[str, str]) -> str:
    failure = row["failure_class"]
    if failure in SEARCH_FAILURES:
        return "busqueda"
    if failure == "refinement-stagnated":
        return "branch-bridge"
    if failure == "refinement-not-converged":
        if row["spline_attempts"] == "1" and row["entity_pair"] in TIGHT_ONLY_PAIRS:
            return "acondicionamiento"
        if row["analytic_branch"] in CONIC_BRANCHES:
            return "acondicionamiento"
        return "branch-bridge"
    return "otro"


def primary_of(counts: Counter[str]) -> str:
    top = max(counts.values())
    tied = [cause for cause, n in counts.items() if n == top]
    return min(tied, key=lambda c: TIE_ORDER.get(c, len(CAUSES)))


def derived_cause_aggregates(cause: str, cause_totals: Counter[str],
                             cause_parts: dict[str, set[str]],
                             primaries: Counter[str]) -> tuple[tuple[str, int], ...]:
    return (
        ("edge count", cause_totals.get(cause, 0)),
        ("part incidence", len(cause_parts.get(cause, ()))),
        ("primary part count", primaries.get(cause, 0)),
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()

    edges = read_dyn173("edges")
    parts = read_dyn173("parts")
    cause_table = read_dyn173("causes")
    class_table = read_dyn173("classes")
    summary = {r["metric"]: r["value"] for r in read_dyn173("summary")}
    dyn207 = read_checks("docs/evidence/data/dyn-207-dyn173-recount-checks.csv", DYN207_REFS)
    dyn218 = read_checks("docs/evidence/data/dyn-218-dyn207-recount-checks.csv", DYN218_REFS)
    dyn223 = read_checks("docs/evidence/data/dyn-223-dyn218-recount-checks.csv", DYN223_REFS)
    dyn229 = read_checks("docs/evidence/data/dyn-229-dyn223-recount-checks.csv", DYN229_REFS)
    dyn233 = read_checks("docs/evidence/data/dyn-233-dyn229-recount-checks.csv", DYN233_REFS)
    dyn238 = read_checks("docs/evidence/data/dyn-238-dyn233-recount-checks.csv", DYN238_REFS)
    dyn240 = read_checks("docs/evidence/data/dyn-240-dyn238-recount-checks.csv", DYN240_REFS)
    dyn245 = read_checks("docs/evidence/data/dyn-245-dyn240-recount-checks.csv", DYN245_REFS)
    dyn248 = read_checks("docs/evidence/data/dyn-248-dyn245-recount-checks.csv", DYN248_REFS)
    dyn252 = read_checks("docs/evidence/data/dyn-252-dyn248-recount-checks.csv", DYN252_REFS)
    dyn255 = read_checks("docs/evidence/data/dyn-255-dyn252-recount-checks.csv", DYN255_REFS)
    dyn258 = read_checks("docs/evidence/data/dyn-258-dyn255-recount-checks.csv", DYN258_REFS)
    dyn261 = read_checks("docs/evidence/data/dyn-261-dyn258-recount-checks.csv", DYN261_REFS)
    dyn265 = read_checks("docs/evidence/data/dyn-265-dyn261-recount-checks.csv", DYN265_REFS)
    dyn268 = read_checks("docs/evidence/data/dyn-268-dyn265-recount-checks.csv", DYN268_REFS)
    dyn286 = read_checks("docs/evidence/data/dyn-286-dyn268-recount-checks.csv", DYN286_REFS)
    dyn299 = read_checks("docs/evidence/data/dyn-299-dyn286-recount-checks.csv", DYN299_REFS)
    dyn307 = read_checks("docs/evidence/data/dyn-307-dyn299-recount-checks.csv", DYN307_REFS)
    dyn322 = read_checks("docs/evidence/data/dyn-322-dyn307-recount-checks.csv", DYN322_REFS)
    dyn331 = read_checks("docs/evidence/data/dyn-331-dyn322-recount-checks.csv", DYN331_REFS)
    dyn338 = read_checks("docs/evidence/data/dyn-338-dyn331-recount-checks.csv", DYN338_REFS)
    dyn354 = read_checks("docs/evidence/data/dyn-354-dyn338-recount-checks.csv", DYN354_REFS)

    checks: list[dict[str, str]] = []
    observed_by_desc: dict[str, str] = {}

    def check(category: str, description: str, expected: object, observed: object) -> None:
        exp, obs = str(expected), str(observed)
        checks.append(
            {
                "check_id": f"C{len(checks) + 1:04d}",
                "category": category,
                "description": description,
                "expected": exp,
                "observed": obs,
                "result": "MATCH" if exp == obs else "MISMATCH",
            }
        )
        observed_by_desc.setdefault(description, obs)

    published_cause = {(r["sha256"], r["edge_index"]): r["proximate_cause"] for r in edges}
    derived_cause = {(r["sha256"], r["edge_index"]): derive_cause(r) for r in edges}
    failure_of = {(r["sha256"], r["edge_index"]): r["failure_class"] for r in edges}
    edges_of_part: dict[str, list[dict[str, str]]] = defaultdict(list)
    for r in edges:
        edges_of_part[r["sha256"]].append(r)
    counts_of_part: dict[str, Counter[str]] = defaultdict(Counter)
    for (sha, _), cause in derived_cause.items():
        counts_of_part[sha][cause] += 1
    part_set = {r["sha256"] for r in parts}

    check("population", "dyn-173 per-edge rows", 1027, len(edges))
    check("population", "unique per-edge (sha256, edge_index) keys", len(edges), len(derived_cause))
    check("population", "dyn-173 per-part rows", 86, len(parts))
    check("population", "unique per-part hashes", len(parts), len(part_set))
    check("population", "edges whose part is in the residual part table", len(edges),
          sum(r["sha256"] in part_set for r in edges))
    check("population", "residual parts carrying at least one edge", len(part_set),
          sum(sha in edges_of_part for sha in part_set))

    for key in sorted(derived_cause):
        check("edge", f"{key[0]} edge {key[1]} cause", published_cause[key], derived_cause[key])

    for row in parts:
        sha, counts = row["sha256"], counts_of_part[row["sha256"]]
        derived_counts = [counts.get(c, 0) for c in CAUSES]
        published_counts = [
            int(row["cause_branch_bridge_edges"]),
            int(row["cause_acondicionamiento_edges"]),
            int(row["cause_busqueda_edges"]),
            int(row["cause_otro_edges"]),
        ]
        check("part", f"{sha} cause edge counts",
              "/".join(map(str, published_counts)), "/".join(map(str, derived_counts)))
        check("part", f"{sha} primary cause", row["primary_cause"], primary_of(counts))
        check("part", f"{sha} phase-1 failing edges", row["phase1_fail_edges"], len(edges_of_part[sha]))
        check("part", f"{sha} cause counts sum to phase-1 edges",
              row["phase1_fail_edges"], sum(published_counts))
        check("part", f"{sha} published primary is a max-count cause", True,
              row["primary_cause"] in {c for c, n in zip(CAUSES, published_counts) if n == max(published_counts)})

    cause_totals = Counter(derived_cause.values())
    cause_parts: dict[str, set[str]] = defaultdict(set)
    for (sha, _), cause in derived_cause.items():
        cause_parts[cause].add(sha)
    primaries = Counter(primary_of(c) for c in counts_of_part.values())
    multi_cause = sum(1 for c in counts_of_part.values() if sum(n > 0 for n in c.values()) > 1)

    published_causes = {r["proximate_cause"]: r for r in cause_table}
    for cause in CAUSES:
        row = published_causes.get(cause, {})
        check("cause", f"{cause} edge total", row.get("edges", 0), cause_totals.get(cause, 0))
        check("cause", f"{cause} parts with cause", row.get("parts_with_cause", 0),
              len(cause_parts.get(cause, ())))
        check("cause", f"{cause} parts where primary", row.get("parts_primary", 0),
              primaries.get(cause, 0))

    class_totals = Counter(failure_of.values())
    class_parts: dict[str, set[str]] = defaultdict(set)
    for (sha, _), failure in failure_of.items():
        class_parts[failure].add(sha)
    for row in class_table:
        failure = row["failure_class"]
        check("class", f"{failure} edge total", row["edges"], class_totals.get(failure, 0))
        check("class", f"{failure} part count", row["parts"], len(class_parts.get(failure, ())))
        allowed = {c for c in CAUSES if c in row["cause_mapping"]}
        check("mapping", f"{failure} edges outside published cause mapping", 0,
              sum(1 for k, c in derived_cause.items() if failure_of[k] == failure and c not in allowed))

    check("partition", "cause edge total is the phase-1 residual total",
          summary.get("phase1_edges_residual_parts", "missing"), sum(cause_totals.values()))
    check("partition", "unclassified edges", 0, cause_totals.get("otro", 0))
    check("partition", "part union over causes", len(part_set),
          len(set().union(*cause_parts.values())))
    check("partition", "parts carrying more than one cause",
          summary.get("parts_with_multiple_causes", "missing"), multi_cause)
    check("partition", "parts with a primary cause", len(part_set), sum(primaries.values()))

    summary_bindings = [
        ("residual_edge_spline_parts", len(part_set)),
        ("phase1_edges_residual_parts", len(edges)),
        ("cause_branch_bridge_edges", cause_totals.get("branch-bridge", 0)),
        ("cause_acondicionamiento_edges", cause_totals.get("acondicionamiento", 0)),
        ("cause_busqueda_edges", cause_totals.get("busqueda", 0)),
        ("cause_otro_edges", cause_totals.get("otro", 0)),
        ("parts_primary_branch_bridge", primaries.get("branch-bridge", 0)),
        ("parts_primary_acondicionamiento", primaries.get("acondicionamiento", 0)),
        ("parts_primary_busqueda", primaries.get("busqueda", 0)),
        ("parts_with_branch_bridge", len(cause_parts.get("branch-bridge", ()))),
        ("parts_with_acondicionamiento", len(cause_parts.get("acondicionamiento", ()))),
        ("parts_with_busqueda", len(cause_parts.get("busqueda", ()))),
        ("parts_with_multiple_causes", multi_cause),
        ("overlap_residual_dyn134_far_parts",
         sum(r["overlap_dyn134_far_part"] == "1" for r in parts)),
    ]
    for metric, observed in summary_bindings:
        check("summary", f"dyn-173 summary {metric}", summary.get(metric, "missing"), observed)

    base_map = dict(observed_by_desc)

    # dyn-207 reference rows (read-only).
    dyn207_match = sum(r["result"] == "MATCH" for r in dyn207)
    check("dyn-207", "published checks rows", 324, len(dyn207))
    check("dyn-207", "published matching rows", 324, dyn207_match)
    check("dyn-207", "published mismatching rows", 0, len(dyn207) - dyn207_match)

    # dyn-218 reference rows (read-only).
    dyn218_match = sum(r["result"] == "MATCH" for r in dyn218)
    check("dyn-218", "published checks rows", 1234, len(dyn218))
    check("dyn-218", "published matching rows", 1234, dyn218_match)
    check("dyn-218", "published mismatching rows", 0, len(dyn218) - dyn218_match)
    check("dyn-218", "published per-edge checks", len(derived_cause),
          sum(r["category"] == "edge" for r in dyn218))
    check("dyn-218", "published per-part checks", 2 * len(part_set),
          sum(r["category"] == "part" for r in dyn218))
    dyn218_expected = {r["description"]: r["expected"] for r in dyn218}
    dyn223_dyn218_expected = {
        r["description"]: r["expected"] for r in dyn223 if r["category"] == "dyn-218"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"{cause} {label}"
            check("dyn-218", f"published {description}",
                  dyn218_expected.get(description, "missing"), observed)

    # dyn-223 reference rows (read-only).
    census_before_dyn223 = Counter(r["category"] for r in checks)
    dyn223_match = sum(r["result"] == "MATCH" for r in dyn223)
    dyn223_census = Counter(r["category"] for r in dyn223)
    check("dyn-223", "published checks rows", 1523, len(dyn223))
    check("dyn-223", "published matching rows", 1523, dyn223_match)
    check("dyn-223", "published mismatching rows", 0, len(dyn223) - dyn223_match)
    for category in sorted(census_before_dyn223):
        check("dyn-223", f"published {category} checks",
              census_before_dyn223[category], dyn223_census.get(category, 0))
    aligned223 = [r for r in dyn223 if r["description"] in base_map]
    check("dyn-223", "published rows aligned by description with this recount",
          1506, len(aligned223))
    check("dyn-223", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned223
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-223", description,
                  dyn223_dyn218_expected.get(description, "missing"), observed)

    # dyn-229 reference rows (read-only).
    census_before_dyn229 = Counter(r["category"] for r in checks)
    dyn229_census = Counter(r["category"] for r in dyn229)
    dyn229_match = sum(r["result"] == "MATCH" for r in dyn229)
    check("dyn-229", "published checks rows", 1547, len(dyn229))
    check("dyn-229", "published matching rows", 1547, dyn229_match)
    check("dyn-229", "published mismatching rows", 0, len(dyn229) - dyn229_match)
    for category in sorted(dyn229_census):
        check("dyn-229", f"published {category} checks",
              census_before_dyn229.get(category, 0), dyn229_census.get(category, 0))
    aligned229 = [r for r in dyn229 if r["description"] in base_map]
    check("dyn-229", "published rows aligned by description with this recount",
          1506, len(aligned229))
    check("dyn-229", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned229
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn229_dyn223_expected = {
        r["description"]: r["expected"] for r in dyn229 if r["category"] == "dyn-223"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-229", description,
                  dyn229_dyn223_expected.get(description, "missing"), observed)

    # dyn-233 reference rows (read-only).
    census_before_dyn233 = Counter(r["category"] for r in checks)
    dyn233_census = Counter(r["category"] for r in dyn233)
    dyn233_match = sum(r["result"] == "MATCH" for r in dyn233)
    check("dyn-233", "published checks rows", 1572, len(dyn233))
    check("dyn-233", "published matching rows", 1572, dyn233_match)
    check("dyn-233", "published mismatching rows", 0, len(dyn233) - dyn233_match)
    for category in sorted(dyn233_census):
        check("dyn-233", f"published {category} checks",
              census_before_dyn233.get(category, 0), dyn233_census.get(category, 0))
    aligned233 = [r for r in dyn233 if r["description"] in base_map]
    check("dyn-233", "published rows aligned by description with this recount",
          1506, len(aligned233))
    check("dyn-233", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned233
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn233_dyn229_expected = {
        r["description"]: r["expected"] for r in dyn233 if r["category"] == "dyn-229"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-233", description,
                  dyn233_dyn229_expected.get(description, "missing"), observed)

    # dyn-238 reference rows (read-only).
    census_before_dyn238 = Counter(r["category"] for r in checks)
    dyn238_census = Counter(r["category"] for r in dyn238)
    dyn238_match = sum(r["result"] == "MATCH" for r in dyn238)
    check("dyn-238", "published checks rows", 1598, len(dyn238))
    check("dyn-238", "published matching rows", 1598, dyn238_match)
    check("dyn-238", "published mismatching rows", 0, len(dyn238) - dyn238_match)
    for category in sorted(dyn238_census):
        check("dyn-238", f"published {category} checks",
              census_before_dyn238.get(category, 0), dyn238_census.get(category, 0))
    aligned238 = [r for r in dyn238 if r["description"] in base_map]
    check("dyn-238", "published rows aligned by description with this recount",
          1506, len(aligned238))
    check("dyn-238", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned238
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn238_dyn233_expected = {
        r["description"]: r["expected"] for r in dyn238 if r["category"] == "dyn-233"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-238", description,
                  dyn238_dyn233_expected.get(description, "missing"), observed)


    # dyn-240 reference rows (read-only).
    census_before_dyn240 = Counter(r["category"] for r in checks)
    dyn240_census = Counter(r["category"] for r in dyn240)
    dyn240_match = sum(r["result"] == "MATCH" for r in dyn240)
    check("dyn-240", "published checks rows", 1625, len(dyn240))
    check("dyn-240", "published matching rows", 1625, dyn240_match)
    check("dyn-240", "published mismatching rows", 0, len(dyn240) - dyn240_match)
    for category in sorted(dyn240_census):
        check("dyn-240", f"published {category} checks",
              census_before_dyn240.get(category, 0), dyn240_census.get(category, 0))
    aligned240 = [r for r in dyn240 if r["description"] in base_map]
    check("dyn-240", "published rows aligned by description with this recount",
          1506, len(aligned240))
    check("dyn-240", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned240
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn240_dyn238_expected = {
        r["description"]: r["expected"] for r in dyn240 if r["category"] == "dyn-238"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-240", description,
                  dyn240_dyn238_expected.get(description, "missing"), observed)


    # dyn-245 reference rows (read-only).
    census_before_dyn245 = Counter(r["category"] for r in checks)
    dyn245_census = Counter(r["category"] for r in dyn245)
    dyn245_match = sum(r["result"] == "MATCH" for r in dyn245)
    check("dyn-245", "published checks rows", 1653, len(dyn245))
    check("dyn-245", "published matching rows", 1653, dyn245_match)
    check("dyn-245", "published mismatching rows", 0, len(dyn245) - dyn245_match)
    for category in sorted(dyn245_census):
        check("dyn-245", f"published {category} checks",
              census_before_dyn245.get(category, 0), dyn245_census.get(category, 0))
    aligned245 = [r for r in dyn245 if r["description"] in base_map]
    check("dyn-245", "published rows aligned by description with this recount",
          1506, len(aligned245))
    check("dyn-245", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned245
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn245_dyn240_expected = {
        r["description"]: r["expected"] for r in dyn245 if r["category"] == "dyn-240"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-245", description,
                  dyn245_dyn240_expected.get(description, "missing"), observed)

    # dyn-248 reference rows (read-only).
    census_before_dyn248 = Counter(r["category"] for r in checks)
    dyn248_census = Counter(r["category"] for r in dyn248)
    dyn248_match = sum(r["result"] == "MATCH" for r in dyn248)
    check("dyn-248", "published checks rows", 1682, len(dyn248))
    check("dyn-248", "published matching rows", 1682, dyn248_match)
    check("dyn-248", "published mismatching rows", 0, len(dyn248) - dyn248_match)
    for category in sorted(dyn248_census):
        check("dyn-248", f"published {category} checks",
              census_before_dyn248.get(category, 0), dyn248_census.get(category, 0))
    aligned248 = [r for r in dyn248 if r["description"] in base_map]
    check("dyn-248", "published rows aligned by description with this recount",
          1506, len(aligned248))
    check("dyn-248", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned248
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn248_dyn245_expected = {
        r["description"]: r["expected"] for r in dyn248 if r["category"] == "dyn-245"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-248", description,
                  dyn248_dyn245_expected.get(description, "missing"), observed)

    # dyn-252 reference rows (read-only).
    census_before_dyn252 = Counter(r["category"] for r in checks)
    dyn252_census = Counter(r["category"] for r in dyn252)
    dyn252_match = sum(r["result"] == "MATCH" for r in dyn252)
    check("dyn-252", "published checks rows", 1712, len(dyn252))
    check("dyn-252", "published matching rows", 1712, dyn252_match)
    check("dyn-252", "published mismatching rows", 0, len(dyn252) - dyn252_match)
    for category in sorted(dyn252_census):
        check("dyn-252", f"published {category} checks",
              census_before_dyn252.get(category, 0), dyn252_census.get(category, 0))
    aligned252 = [r for r in dyn252 if r["description"] in base_map]
    check("dyn-252", "published rows aligned by description with this recount",
          1506, len(aligned252))
    check("dyn-252", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned252
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn252_dyn248_expected = {
        r["description"]: r["expected"] for r in dyn252 if r["category"] == "dyn-248"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-252", description,
                  dyn252_dyn248_expected.get(description, "missing"), observed)

    # dyn-255 reference rows (read-only).
    census_before_dyn255 = Counter(r["category"] for r in checks)
    dyn255_census = Counter(r["category"] for r in dyn255)
    dyn255_match = sum(r["result"] == "MATCH" for r in dyn255)
    check("dyn-255", "published checks rows", 1743, len(dyn255))
    check("dyn-255", "published matching rows", 1743, dyn255_match)
    check("dyn-255", "published mismatching rows", 0, len(dyn255) - dyn255_match)
    for category in sorted(dyn255_census):
        check("dyn-255", f"published {category} checks",
              census_before_dyn255.get(category, 0), dyn255_census.get(category, 0))
    aligned255 = [r for r in dyn255 if r["description"] in base_map]
    check("dyn-255", "published rows aligned by description with this recount",
          1506, len(aligned255))
    check("dyn-255", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned255
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn255_dyn252_expected = {
        r["description"]: r["expected"] for r in dyn255 if r["category"] == "dyn-252"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-255", description,
                  dyn255_dyn252_expected.get(description, "missing"), observed)

    # dyn-258 reference rows (read-only).
    census_before_dyn258 = Counter(r["category"] for r in checks)
    dyn258_census = Counter(r["category"] for r in dyn258)
    dyn258_match = sum(r["result"] == "MATCH" for r in dyn258)
    check("dyn-258", "published checks rows", 1775, len(dyn258))
    check("dyn-258", "published matching rows", 1775, dyn258_match)
    check("dyn-258", "published mismatching rows", 0, len(dyn258) - dyn258_match)
    for category in sorted(dyn258_census):
        check("dyn-258", f"published {category} checks",
              census_before_dyn258.get(category, 0), dyn258_census.get(category, 0))
    aligned258 = [r for r in dyn258 if r["description"] in base_map]
    check("dyn-258", "published rows aligned by description with this recount",
          1506, len(aligned258))
    check("dyn-258", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned258
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn258_dyn255_expected = {
        r["description"]: r["expected"] for r in dyn258 if r["category"] == "dyn-255"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-258", description,
                  dyn258_dyn255_expected.get(description, "missing"), observed)

    # dyn-261 reference rows (read-only).
    census_before_dyn261 = Counter(r["category"] for r in checks)
    dyn261_census = Counter(r["category"] for r in dyn261)
    dyn261_match = sum(r["result"] == "MATCH" for r in dyn261)
    check("dyn-261", "published checks rows", 1808, len(dyn261))
    check("dyn-261", "published matching rows", 1808, dyn261_match)
    check("dyn-261", "published mismatching rows", 0, len(dyn261) - dyn261_match)
    for category in sorted(dyn261_census):
        check("dyn-261", f"published {category} checks",
              census_before_dyn261.get(category, 0), dyn261_census.get(category, 0))
    aligned261 = [r for r in dyn261 if r["description"] in base_map]
    check("dyn-261", "published rows aligned by description with this recount",
          1506, len(aligned261))
    check("dyn-261", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned261
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn261_dyn258_expected = {
        r["description"]: r["expected"] for r in dyn261 if r["category"] == "dyn-258"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-261", description,
                  dyn261_dyn258_expected.get(description, "missing"), observed)

    # dyn-265 reference rows (read-only).
    census_before_dyn265 = Counter(r["category"] for r in checks)
    dyn265_census = Counter(r["category"] for r in dyn265)
    dyn265_match = sum(r["result"] == "MATCH" for r in dyn265)
    check("dyn-265", "published checks rows", 1842, len(dyn265))
    check("dyn-265", "published matching rows", 1842, dyn265_match)
    check("dyn-265", "published mismatching rows", 0, len(dyn265) - dyn265_match)
    for category in sorted(dyn265_census):
        check("dyn-265", f"published {category} checks",
              census_before_dyn265.get(category, 0), dyn265_census.get(category, 0))
    aligned265 = [r for r in dyn265 if r["description"] in base_map]
    check("dyn-265", "published rows aligned by description with this recount",
          1506, len(aligned265))
    check("dyn-265", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned265
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn265_dyn261_expected = {
        r["description"]: r["expected"] for r in dyn265 if r["category"] == "dyn-261"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-265", description,
                  dyn265_dyn261_expected.get(description, "missing"), observed)

    # dyn-268 reference rows (read-only).
    census_before_dyn268 = Counter(r["category"] for r in checks)
    dyn268_census = Counter(r["category"] for r in dyn268)
    dyn268_match = sum(r["result"] == "MATCH" for r in dyn268)
    check("dyn-268", "published checks rows", 1877, len(dyn268))
    check("dyn-268", "published matching rows", 1877, dyn268_match)
    check("dyn-268", "published mismatching rows", 0, len(dyn268) - dyn268_match)
    for category in sorted(dyn268_census):
        check("dyn-268", f"published {category} checks",
              census_before_dyn268.get(category, 0), dyn268_census.get(category, 0))
    aligned268 = [r for r in dyn268 if r["description"] in base_map]
    check("dyn-268", "published rows aligned by description with this recount",
          1506, len(aligned268))
    check("dyn-268", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned268
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn268_dyn265_expected = {
        r["description"]: r["expected"] for r in dyn268 if r["category"] == "dyn-265"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-268", description,
                  dyn268_dyn265_expected.get(description, "missing"), observed)


    # dyn-286 reference rows (read-only).
    census_before_dyn286 = Counter(r["category"] for r in checks)
    dyn286_census = Counter(r["category"] for r in dyn286)
    dyn286_match = sum(r["result"] == "MATCH" for r in dyn286)
    check("dyn-286", "published checks rows", 1913, len(dyn286))
    check("dyn-286", "published matching rows", 1913, dyn286_match)
    check("dyn-286", "published mismatching rows", 0, len(dyn286) - dyn286_match)
    for category in sorted(dyn286_census):
        check("dyn-286", f"published {category} checks",
              census_before_dyn286.get(category, 0), dyn286_census.get(category, 0))
    aligned286 = [r for r in dyn286 if r["description"] in base_map]
    check("dyn-286", "published rows aligned by description with this recount",
          1506, len(aligned286))
    check("dyn-286", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned286
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn286_dyn268_expected = {
        r["description"]: r["expected"] for r in dyn286 if r["category"] == "dyn-268"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-286", description,
                  dyn286_dyn268_expected.get(description, "missing"), observed)

    # dyn-299 reference rows (read-only).
    census_before_dyn299 = Counter(r["category"] for r in checks)
    dyn299_census = Counter(r["category"] for r in dyn299)
    dyn299_match = sum(r["result"] == "MATCH" for r in dyn299)
    check("dyn-299", "published checks rows", 1950, len(dyn299))
    check("dyn-299", "published matching rows", 1950, dyn299_match)
    check("dyn-299", "published mismatching rows", 0, len(dyn299) - dyn299_match)
    for category in sorted(dyn299_census):
        check("dyn-299", f"published {category} checks",
              census_before_dyn299.get(category, 0), dyn299_census.get(category, 0))
    aligned299 = [r for r in dyn299 if r["description"] in base_map]
    check("dyn-299", "published rows aligned by description with this recount",
          1506, len(aligned299))
    check("dyn-299", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned299
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn299_dyn286_expected = {
        r["description"]: r["expected"] for r in dyn299 if r["category"] == "dyn-286"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-299", description,
                  dyn299_dyn286_expected.get(description, "missing"), observed)

    # dyn-307 reference rows (read-only).
    census_before_dyn307 = Counter(r["category"] for r in checks)
    dyn307_census = Counter(r["category"] for r in dyn307)
    dyn307_match = sum(r["result"] == "MATCH" for r in dyn307)
    check("dyn-307", "published checks rows", 1988, len(dyn307))
    check("dyn-307", "published matching rows", 1988, dyn307_match)
    check("dyn-307", "published mismatching rows", 0, len(dyn307) - dyn307_match)
    for category in sorted(dyn307_census):
        check("dyn-307", f"published {category} checks",
              census_before_dyn307.get(category, 0), dyn307_census.get(category, 0))
    aligned307 = [r for r in dyn307 if r["description"] in base_map]
    check("dyn-307", "published rows aligned by description with this recount",
          1506, len(aligned307))
    check("dyn-307", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned307
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn307_dyn299_expected = {
        r["description"]: r["expected"] for r in dyn307 if r["category"] == "dyn-299"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-307", description,
                  dyn307_dyn299_expected.get(description, "missing"), observed)

    # dyn-322 reference rows (read-only).
    census_before_dyn322 = Counter(r["category"] for r in checks)
    dyn322_census = Counter(r["category"] for r in dyn322)
    dyn322_match = sum(r["result"] == "MATCH" for r in dyn322)
    check("dyn-322", "published checks rows", 2027, len(dyn322))
    check("dyn-322", "published matching rows", 2027, dyn322_match)
    check("dyn-322", "published mismatching rows", 0, len(dyn322) - dyn322_match)
    for category in sorted(dyn322_census):
        check("dyn-322", f"published {category} checks",
              census_before_dyn322.get(category, 0), dyn322_census.get(category, 0))
    aligned322 = [r for r in dyn322 if r["description"] in base_map]
    check("dyn-322", "published rows aligned by description with this recount",
          1506, len(aligned322))
    check("dyn-322", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned322
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn322_dyn307_expected = {
        r["description"]: r["expected"] for r in dyn322 if r["category"] == "dyn-307"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-322", description,
                  dyn322_dyn307_expected.get(description, "missing"), observed)

    # dyn-331 reference rows (read-only).
    census_before_dyn331 = Counter(r["category"] for r in checks)
    dyn331_census = Counter(r["category"] for r in dyn331)
    dyn331_match = sum(r["result"] == "MATCH" for r in dyn331)
    check("dyn-331", "published checks rows", 2067, len(dyn331))
    check("dyn-331", "published matching rows", 2067, dyn331_match)
    check("dyn-331", "published mismatching rows", 0, len(dyn331) - dyn331_match)
    for category in sorted(dyn331_census):
        check("dyn-331", f"published {category} checks",
              census_before_dyn331.get(category, 0), dyn331_census.get(category, 0))
    aligned331 = [r for r in dyn331 if r["description"] in base_map]
    check("dyn-331", "published rows aligned by description with this recount",
          1506, len(aligned331))
    check("dyn-331", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned331
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn331_dyn322_expected = {
        r["description"]: r["expected"] for r in dyn331 if r["category"] == "dyn-322"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-331", description,
                  dyn331_dyn322_expected.get(description, "missing"), observed)

    # dyn-338 reference rows (read-only).
    census_before_dyn338 = Counter(r["category"] for r in checks)
    dyn338_census = Counter(r["category"] for r in dyn338)
    dyn338_match = sum(r["result"] == "MATCH" for r in dyn338)
    check("dyn-338", "published checks rows", 2108, len(dyn338))
    check("dyn-338", "published matching rows", 2108, dyn338_match)
    check("dyn-338", "published mismatching rows", 0, len(dyn338) - dyn338_match)
    for category in sorted(dyn338_census):
        check("dyn-338", f"published {category} checks",
              census_before_dyn338.get(category, 0), dyn338_census.get(category, 0))
    aligned338 = [r for r in dyn338 if r["description"] in base_map]
    check("dyn-338", "published rows aligned by description with this recount",
          1506, len(aligned338))
    check("dyn-338", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned338
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn338_dyn331_expected = {
        r["description"]: r["expected"] for r in dyn338 if r["category"] == "dyn-331"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-338", description,
                  dyn338_dyn331_expected.get(description, "missing"), observed)

    # dyn-354 reference rows (read-only).
    census_before_dyn354 = Counter(r["category"] for r in checks)
    dyn354_census = Counter(r["category"] for r in dyn354)
    dyn354_match = sum(r["result"] == "MATCH" for r in dyn354)
    check("dyn-354", "published checks rows", 2150, len(dyn354))
    check("dyn-354", "published matching rows", 2150, dyn354_match)
    check("dyn-354", "published mismatching rows", 0, len(dyn354) - dyn354_match)
    for category in sorted(dyn354_census):
        check("dyn-354", f"published {category} checks",
              census_before_dyn354.get(category, 0), dyn354_census.get(category, 0))
    aligned354 = [r for r in dyn354 if r["description"] in base_map]
    check("dyn-354", "published rows aligned by description with this recount",
          1506, len(aligned354))
    check("dyn-354", "published aligned rows whose expected/observed differ from derived", 0,
          sum(1 for r in aligned354
              if r["expected"] != base_map[r["description"]]
              or r["observed"] != base_map[r["description"]]))
    dyn354_dyn338_expected = {
        r["description"]: r["expected"] for r in dyn354 if r["category"] == "dyn-338"
    }
    for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
        for label, observed in derived_cause_aggregates(cause, cause_totals, cause_parts, primaries):
            description = f"published {cause} {label}"
            check("dyn-354", description,
                  dyn354_dyn338_expected.get(description, "missing"), observed)

    if args.check:
        if not OUT.exists():
            print(f"missing checks CSV: {OUT}", file=sys.stderr)
            return 1
        if parse_csv(OUT.read_text(encoding="utf-8")) != checks:
            print(f"checks differ from {OUT}; run with --build to refresh", file=sys.stderr)
            return 1
    else:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        with OUT.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(checks)

    failures = [r for r in checks if r["result"] != "MATCH"]
    edge_matches = sum(r["category"] == "edge" and r["result"] == "MATCH" for r in checks)
    print(f"dyn-354 recount: {len(checks)} checks, {len(failures)} mismatches; "
          f"{edge_matches} per-edge matches; dyn-207 {dyn207_match}/{len(dyn207)} MATCH; "
          f"dyn-218 {dyn218_match}/{len(dyn218)} MATCH; dyn-223 {dyn223_match}/{len(dyn223)} MATCH; "
          f"dyn-229 {dyn229_match}/{len(dyn229)} MATCH; dyn-233 {dyn233_match}/{len(dyn233)} MATCH; "
          f"dyn-238 {dyn238_match}/{len(dyn238)} MATCH; dyn-240 {dyn240_match}/{len(dyn240)} MATCH; "
          f"dyn-245 {dyn245_match}/{len(dyn245)} MATCH; dyn-248 {dyn248_match}/{len(dyn248)} MATCH; "
          f"dyn-252 {dyn252_match}/{len(dyn252)} MATCH; dyn-255 {dyn255_match}/{len(dyn255)} MATCH; "
          f"dyn-258 {dyn258_match}/{len(dyn258)} MATCH; dyn-261 {dyn261_match}/{len(dyn261)} MATCH; "
          f"dyn-265 {dyn265_match}/{len(dyn265)} MATCH; dyn-268 {dyn268_match}/{len(dyn268)} MATCH; "
          f"dyn-286 {dyn286_match}/{len(dyn286)} MATCH; "
          f"dyn-299 {dyn299_match}/{len(dyn299)} MATCH; "
          f"dyn-307 {dyn307_match}/{len(dyn307)} MATCH; "
          f"dyn-322 {dyn322_match}/{len(dyn322)} MATCH; "
          f"dyn-331 {dyn331_match}/{len(dyn331)} MATCH; "
          f"dyn-338 {dyn338_match}/{len(dyn338)} MATCH; "
          f"dyn-354 {dyn354_match}/{len(dyn354)} MATCH")
    for r in failures:
        print(f"{r['check_id']} {r['description']}: expected {r['expected']}, observed {r['observed']}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())