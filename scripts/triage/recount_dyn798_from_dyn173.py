#!/usr/bin/env python3
"""Independent recount of dyn-784, re-derived from the raw dyn-173 CSVs.

dyn-784 (``origin/fleet/dyn-784-dyn354-recount``) claimed 2,193 checks with
0 mismatches over dyn-173's residual-86 partition, and confirmed dyn-207
through dyn-354. This script does not take any dyn-784 (or dyn-354, or any
earlier recount) aggregate as input to its derivation: it reapplies
dyn-173's documented per-edge cause predicates to the committed dyn-173
edge CSV, rebuilds every per-part and cause/class/partition/summary table
from those derived labels, and only then compares -- read-only -- against
dyn-173's published tables and the family checks CSVs up to dyn-784.
The only write is ``docs/evidence/data/dyn-798-dyn784-recount-checks.csv``.
No dyn-173, dyn-784 or earlier recount artifact is edited; no corpus
payload, STEP file, runtime JSONL or held-out v2 data is read.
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
OUT = DATA / "dyn-798-dyn784-recount-checks.csv"
DYN173_FILES = {
    "edges": "dyn-173-dyn128-residual-edges.csv",
    "parts": "dyn-173-dyn128-residual-parts.csv",
    "causes": "dyn-173-dyn128-residual-causes.csv",
    "classes": "dyn-173-dyn128-residual-classes.csv",
    "summary": "dyn-173-dyn128-residual-summary.csv",
}
DYN173_REFS = ("origin/fleet/dyn-173-dyn128-residual86", "main", "origin/main")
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
MAIN_REFS = ("main", "origin/main")
# (label, checks-CSV relpath, fallback refs, published row count)
# Row counts are the published totals each generation claims; they are
# comparison targets only, never inputs to the partition derivation.
CHAIN = [
    ("207", "docs/evidence/data/dyn-207-dyn173-recount-checks.csv", MAIN_REFS, 324),
    ("218", "docs/evidence/data/dyn-218-dyn207-recount-checks.csv",
     ("main", "origin/main", "origin/fleet/dyn-218-dyn207-recount"), 1234),
    ("223", "docs/evidence/data/dyn-223-dyn218-recount-checks.csv",
     ("main", "origin/main", "origin/fleet/dyn-223-dyn218-recount"), 1523),
    ("229", "docs/evidence/data/dyn-229-dyn223-recount-checks.csv", MAIN_REFS, 1547),
    ("233", "docs/evidence/data/dyn-233-dyn229-recount-checks.csv",
     ("origin/fleet/dyn-233-dyn229-recount", "fleet/dyn-233-dyn229-recount") + MAIN_REFS, 1572),
    ("238", "docs/evidence/data/dyn-238-dyn233-recount-checks.csv",
     ("origin/fleet/dyn-238-dyn233-recount", "fleet/dyn-238-dyn233-recount") + MAIN_REFS, 1598),
    ("240", "docs/evidence/data/dyn-240-dyn238-recount-checks.csv",
     ("origin/fleet/dyn-240-dyn238-recount", "fleet/dyn-240-dyn238-recount") + MAIN_REFS, 1625),
    ("245", "docs/evidence/data/dyn-245-dyn240-recount-checks.csv",
     ("origin/t3/dyn-245-dyn240-recount", "t3/dyn-245-dyn240-recount") + MAIN_REFS, 1653),
    ("248", "docs/evidence/data/dyn-248-dyn245-recount-checks.csv",
     ("origin/t3/dyn-248-dyn245-recount", "t3/dyn-248-dyn245-recount") + MAIN_REFS, 1682),
    ("252", "docs/evidence/data/dyn-252-dyn248-recount-checks.csv",
     ("origin/t3/dyn-252-dyn248-recount", "t3/dyn-252-dyn248-recount") + MAIN_REFS, 1712),
    ("255", "docs/evidence/data/dyn-255-dyn252-recount-checks.csv",
     ("origin/t3/dyn-255-dyn252-recount", "t3/dyn-255-dyn252-recount") + MAIN_REFS, 1743),
    ("258", "docs/evidence/data/dyn-258-dyn255-recount-checks.csv",
     ("origin/t3/dyn-258-dyn255-recount", "t3/dyn-258-dyn255-recount") + MAIN_REFS, 1775),
    ("261", "docs/evidence/data/dyn-261-dyn258-recount-checks.csv",
     ("origin/t3/dyn-261-dyn258-recount", "t3/dyn-261-dyn258-recount") + MAIN_REFS, 1808),
    ("265", "docs/evidence/data/dyn-265-dyn261-recount-checks.csv",
     ("origin/t3/dyn-265-dyn261-recount", "t3/dyn-265-dyn261-recount") + MAIN_REFS, 1842),
    ("268", "docs/evidence/data/dyn-268-dyn265-recount-checks.csv",
     ("origin/t3/dyn268-dyn265-recount", "t3/dyn268-dyn265-recount") + MAIN_REFS, 1877),
    ("286", "docs/evidence/data/dyn-286-dyn268-recount-checks.csv",
     ("origin/fleet/dyn-286-dyn268-recount", "fleet/dyn-286-dyn268-recount") + MAIN_REFS, 1913),
    ("299", "docs/evidence/data/dyn-299-dyn286-recount-checks.csv",
     ("origin/t3/dyn-299-dyn286-recount", "t3/dyn-299-dyn286-recount") + MAIN_REFS, 1950),
    ("307", "docs/evidence/data/dyn-307-dyn299-recount-checks.csv",
     ("origin/t3/dyn-307-dyn299-recount", "t3/dyn-307-dyn299-recount") + MAIN_REFS, 1988),
    ("322", "docs/evidence/data/dyn-322-dyn307-recount-checks.csv",
     ("origin/t3/dyn-322-dyn307-recount", "t3/dyn-322-dyn307-recount") + MAIN_REFS, 2027),
    ("331", "docs/evidence/data/dyn-331-dyn322-recount-checks.csv",
     ("94dbf433", "origin/t3/dyn-331-dyn322-recount", "t3/dyn-331-dyn322-recount") + MAIN_REFS, 2067),
    ("338", "docs/evidence/data/dyn-338-dyn331-recount-checks.csv",
     ("origin/t3/dyn-338-dyn331-recount", "t3/dyn-338-dyn331-recount") + MAIN_REFS, 2108),
    ("354", "docs/evidence/data/dyn-354-dyn338-recount-checks.csv",
     ("origin/fleet/dyn-354-dyn338-recount", "fleet/dyn-354-dyn338-recount") + MAIN_REFS, 2150),
    ("784", "docs/evidence/data/dyn-784-dyn354-recount-checks.csv",
     ("origin/fleet/dyn-784-dyn354-recount", "fleet/dyn-784-dyn354-recount") + MAIN_REFS, 2193),
]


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


def read_checks(rel: str, refs: tuple[str, ...]) -> list[dict[str, str]]:
    local = ROOT / rel
    if local.exists():
        return parse_csv(local.read_text(encoding="utf-8"))
    for ref in refs:
        text = git_text(ref, rel)
        if text is not None:
            return parse_csv(text)
    raise SystemExit(f"cannot read {rel} locally or from {refs}")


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

    checks: list[dict[str, str]] = []
    observed_by_desc: dict[str, str] = {}

    def check(category: str, description: str, expected: object, observed: object) -> None:
        exp, obs = str(expected), str(observed)
        checks.append({
            "check_id": f"C{len(checks) + 1:04d}",
            "category": category,
            "description": description,
            "expected": exp,
            "observed": obs,
            "result": "MATCH" if exp == obs else "MISMATCH",
        })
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
              row["primary_cause"] in {c for c, n in zip(CAUSES, published_counts)
                                        if n == max(published_counts)})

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
              sum(1 for k, c in derived_cause.items()
                  if failure_of[k] == failure and c not in allowed))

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
    chain_notes: list[str] = []

    def cause_aggregates() -> list[tuple[str, int]]:
        out: list[tuple[str, int]] = []
        for cause in ("branch-bridge", "acondicionamiento", "busqueda"):
            out += [
                (f"{cause} edge count", cause_totals.get(cause, 0)),
                (f"{cause} part incidence", len(cause_parts.get(cause, ()))),
                (f"{cause} primary part count", primaries.get(cause, 0)),
            ]
        return out

    prev_label: str | None = None
    for label, rel, refs, expected_rows in CHAIN:
        rows = read_checks(rel, refs)
        category = f"dyn-{label}"
        census_before = Counter(r["category"] for r in checks)
        matches = sum(r["result"] == "MATCH" for r in rows)
        check(category, "published checks rows", expected_rows, len(rows))
        check(category, "published matching rows", expected_rows, matches)
        check(category, "published mismatching rows", 0, len(rows) - matches)
        if label == "218":
            check(category, "published per-edge checks", len(derived_cause),
                  sum(r["category"] == "edge" for r in rows))
            check(category, "published per-part checks", 2 * len(part_set),
                  sum(r["category"] == "part" for r in rows))
            expected_map = {r["description"]: r["expected"] for r in rows}
            for agg_label, observed in cause_aggregates():
                check(category, f"published {agg_label}",
                      expected_map.get(agg_label, "missing"), observed)
        elif label != "207":
            gen_census = Counter(r["category"] for r in rows)
            for gen_category in sorted(gen_census):
                check(category, f"published {gen_category} checks",
                      census_before.get(gen_category, 0), gen_census[gen_category])
            aligned = [r for r in rows if r["description"] in base_map]
            check(category, "published rows aligned by description with this recount",
                  len(base_map), len(aligned))
            check(category, "published aligned rows whose expected/observed differ from derived", 0,
                  sum(1 for r in aligned
                      if r["expected"] != base_map[r["description"]]
                      or r["observed"] != base_map[r["description"]]))
            prev_expected = {
                r["description"]: r["expected"]
                for r in rows if r["category"] == f"dyn-{prev_label}"
            }
            for agg_label, observed in cause_aggregates():
                description = f"published {agg_label}"
                check(category, description, prev_expected.get(description, "missing"), observed)
        chain_notes.append(f"dyn-{label} {matches}/{len(rows)} MATCH")
        prev_label = label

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
    print(f"dyn-798 recount: {len(checks)} checks, {len(failures)} mismatches; "
          f"{edge_matches} per-edge matches; " + "; ".join(chain_notes))
    for r in failures:
        print(f"{r['check_id']} {r['description']}: expected {r['expected']}, observed {r['observed']}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
