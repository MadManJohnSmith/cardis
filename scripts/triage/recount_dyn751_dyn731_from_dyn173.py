#!/usr/bin/env python3
"""dyn-751: independent recount of dyn-731's recount of dyn-719.

Rebuilds dyn-173's proximate-cause partition from the five raw dyn-173 CSVs
-- classifying every edge, regrouping it per part, and reconciling every
cause, class and summary row -- and stops if any published label, row or
metric contradicts the derivation. It then walks the nested audit chain
dyn-369 -> dyn-345 -> dyn-309 -> dyn-295 one checks CSV at a time, using only
the committed CSVs, never an aggregate published by dyn-731.

dyn-731's checks CSV provides the claims (descriptions, expected and observed
values) that this recount compares against. No dyn-731 or dyn-751 artifact is
edited, and no corpus payload, STEP file, runtime JSONL or held-out v2 data is
read.

Usage:
    python3 scripts/triage/recount_dyn751_dyn731_from_dyn173.py --build
    python3 scripts/triage/recount_dyn751_dyn731_from_dyn173.py --check
    python3 scripts/triage/recount_dyn751_dyn731_from_dyn173.py --selftest
"""

import collections
import csv
import io
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUTPUT = DATA / "dyn-751-dyn731-recount-checks.csv"

DYN173_EDGES = DATA / "dyn-173-dyn128-residual-edges.csv"
DYN173_PARTS = DATA / "dyn-173-dyn128-residual-parts.csv"
DYN173_CAUSES = DATA / "dyn-173-dyn128-residual-causes.csv"
DYN173_CLASSES = DATA / "dyn-173-dyn128-residual-classes.csv"
DYN173_SUMMARY = DATA / "dyn-173-dyn128-residual-summary.csv"

CLAIM_CSV = "docs/evidence/data/dyn-731-dyn719-recount-checks.csv"
CLAIM_REFS = ("origin/fleet/dyn-731-dyn719-recount", "main")

CHAIN = (
    DATA / "dyn-369-dyn345-recount-checks.csv",
    DATA / "dyn-345-dyn309-recount-checks.csv",
    DATA / "dyn-309-dyn295-recount-checks.csv",
    DATA / "dyn-295-dyn270-recount-checks.csv",
)
DEEPEST_LEVEL = 3
AUDIT_CATEGORY = "dyn-369"

CAUSES = ("branch-bridge", "acondicionamiento", "busqueda", "otro")
RANKED_CAUSES = ("branch-bridge", "acondicionamiento", "busqueda")
CORE_CATEGORIES = (
    "population",
    "edge",
    "part",
    "cause",
    "class",
    "mapping",
    "partition",
    "summary",
)
SEARCH_FAILURES = ("newton-stalled", "spline-not-reached", "interpolation-singular")
TIGHT_ONLY = (
    "CYLINDRICAL_SURFACE|PLANE",
    "PLANE|CYLINDRICAL_SURFACE",
    "CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE",
)
REJECTED_CONIC = ("conic:ELLIPSE", "conic:LINE")


def insist(condition, message):
    if not condition:
        raise SystemExit(message)


def load_rows(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def load_claims(relative, refs):
    """Working tree copy first, else the first git ref that still has it."""
    local = ROOT / relative
    if local.exists():
        return load_rows(local)
    for ref in refs:
        shown = subprocess.run(
            ["git", "-C", str(ROOT), "show", f"{ref}:{relative}"],
            capture_output=True,
            text=True,
        )
        if shown.returncode == 0:
            return list(csv.DictReader(io.StringIO(shown.stdout)))
    raise SystemExit(f"missing {relative} in the tree and in refs {refs}")


def classify(edge):
    """dyn-173's documented operational proxy for a single failing edge."""
    failure = edge["failure_class"]
    if failure in SEARCH_FAILURES:
        return "busqueda"
    if failure == "refinement-stagnated":
        return "branch-bridge"
    if failure != "refinement-not-converged":
        return "otro"
    tight_pair = (
        edge["entity_pair"] in TIGHT_ONLY and int(edge["spline_attempts"]) == 1
    )
    if tight_pair or edge["analytic_branch"] in REJECTED_CONIC:
        return "acondicionamiento"
    return "branch-bridge"


def leading_cause(tally):
    """Most frequent cause; ties go branch-bridge, acondicionamiento, busqueda."""
    if not tally:
        return ""
    best = max(tally[cause] for cause in RANKED_CAUSES)
    if best == 0:
        return ""
    return next(cause for cause in RANKED_CAUSES if tally[cause] == best)


def derive_partition():
    """Recompute dyn-173's partition from its five CSVs, validating every layer."""
    edges = load_rows(DYN173_EDGES)
    parts = load_rows(DYN173_PARTS)
    cause_rows = load_rows(DYN173_CAUSES)
    class_rows = load_rows(DYN173_CLASSES)
    summary_rows = load_rows(DYN173_SUMMARY)

    derived_label = {}
    for edge in edges:
        key = (edge["sha256"], edge["edge_index"])
        insist(key not in derived_label, f"repeated dyn-173 edge key {key}")
        derived_label[key] = classify(edge)
    for edge in edges:
        key = (edge["sha256"], edge["edge_index"])
        insist(
            edge["proximate_cause"] == derived_label[key],
            f"dyn-173 edge label disagrees for {key}: "
            f"{edge['proximate_cause']} != {derived_label[key]}",
        )

    part_hashes = [part["sha256"] for part in parts]
    insist(len(set(part_hashes)) == len(part_hashes), "duplicate dyn-173 part hash")
    tally = collections.defaultdict(collections.Counter)
    for edge in edges:
        tally[edge["sha256"]][derived_label[(edge["sha256"], edge["edge_index"])]] += 1
    primary = {sha: leading_cause(tally[sha]) for sha in part_hashes}

    for part in parts:
        sha = part["sha256"]
        counts = tally[sha]
        for cause in CAUSES:
            column = "cause_" + cause.replace("-", "_") + "_edges"
            insist(
                int(part[column]) == counts[cause],
                f"dyn-173 part count disagrees for {sha}: {cause}",
            )
        insist(primary[sha] == part["primary_cause"], f"dyn-173 primary disagrees for {sha}")
        insist(
            sum(counts.values()) == int(part["phase1_fail_edges"]),
            f"dyn-173 phase-1 total disagrees for {sha}",
        )

    per_cause = collections.Counter(derived_label.values())
    parts_with = {
        cause: sum(1 for sha in part_hashes if tally[sha][cause]) for cause in CAUSES
    }
    parts_primary = {
        cause: sum(1 for sha in part_hashes if primary[sha] == cause) for cause in CAUSES
    }
    for row in cause_rows:
        cause = row["proximate_cause"]
        insist(int(row["edges"]) == per_cause[cause], f"cause edges disagree: {cause}")
        insist(
            int(row["parts_with_cause"]) == parts_with[cause],
            f"cause parts disagree: {cause}",
        )
        insist(
            int(row["parts_primary"]) == parts_primary[cause],
            f"cause primary disagree: {cause}",
        )

    per_class = collections.Counter(edge["failure_class"] for edge in edges)
    class_parts = {
        failure: len({edge["sha256"] for edge in edges if edge["failure_class"] == failure})
        for failure in per_class
    }
    for row in class_rows:
        failure = row["failure_class"]
        insist(int(row["edges"]) == per_class[failure], f"class edges disagree: {failure}")
        insist(int(row["parts"]) == class_parts[failure], f"class parts disagree: {failure}")

    multi_cause = sum(
        1
        for sha in part_hashes
        if sum(1 for cause in RANKED_CAUSES if tally[sha][cause]) > 1
    )
    far_overlap = sum(
        1 for part in parts if part["overlap_dyn134_far_part"] not in ("0", "", "False")
    )
    summary = {
        "residual_edge_spline_parts": len(parts),
        "phase1_edges_residual_parts": len(edges),
        "cause_branch_bridge_edges": per_cause["branch-bridge"],
        "cause_acondicionamiento_edges": per_cause["acondicionamiento"],
        "cause_busqueda_edges": per_cause["busqueda"],
        "cause_otro_edges": per_cause["otro"],
        "parts_primary_branch_bridge": parts_primary["branch-bridge"],
        "parts_primary_acondicionamiento": parts_primary["acondicionamiento"],
        "parts_primary_busqueda": parts_primary["busqueda"],
        "parts_with_branch_bridge": parts_with["branch-bridge"],
        "parts_with_acondicionamiento": parts_with["acondicionamiento"],
        "parts_with_busqueda": parts_with["busqueda"],
        "parts_with_multiple_causes": multi_cause,
        "overlap_residual_dyn134_far_parts": far_overlap,
    }
    published_summary = {row["metric"]: int(row["value"]) for row in summary_rows}
    for metric, value in summary.items():
        insist(
            published_summary.get(metric) == value,
            f"dyn-173 summary disagrees for {metric}",
        )

    core = {
        "dyn-173 per-edge rows": len(edges),
        "unique per-edge (sha256, edge_index) keys": len(derived_label),
        "dyn-173 per-part rows": len(parts),
        "unique per-part hashes": len(set(part_hashes)),
        "edges whose part is in the residual part table": sum(
            1 for edge in edges if edge["sha256"] in set(part_hashes)
        ),
        "residual parts carrying at least one edge": sum(1 for sha in part_hashes if tally[sha]),
    }
    for (sha, index), cause in derived_label.items():
        core[f"{sha} edge {index} cause"] = cause
    for sha in part_hashes:
        counts = tally[sha]
        total = sum(counts[cause] for cause in CAUSES)
        core[f"{sha} cause edge counts"] = "/".join(str(counts[cause]) for cause in CAUSES)
        core[f"{sha} primary cause"] = primary[sha]
        core[f"{sha} phase-1 failing edges"] = total
        core[f"{sha} cause counts sum to phase-1 edges"] = total
        core[f"{sha} published primary is a max-count cause"] = (
            str(counts[primary[sha]] == max(counts[cause] for cause in RANKED_CAUSES))
            if primary[sha]
            else "False"
        )
    for cause in CAUSES:
        core[f"{cause} edge total"] = per_cause[cause]
        core[f"{cause} parts with cause"] = parts_with[cause]
        core[f"{cause} parts where primary"] = parts_primary[cause]
    for row in class_rows:
        failure = row["failure_class"]
        allowed = {cause for cause in CAUSES if cause in row["cause_mapping"]}
        core[f"{failure} edge total"] = per_class[failure]
        core[f"{failure} part count"] = class_parts[failure]
        core[f"{failure} edges outside published cause mapping"] = sum(
            1
            for edge in edges
            if edge["failure_class"] == failure
            and derived_label[(edge["sha256"], edge["edge_index"])] not in allowed
        )
    core["cause edge total is the phase-1 residual total"] = sum(per_cause.values())
    core["unclassified edges"] = per_cause["otro"]
    core["part union over causes"] = sum(
        1 for sha in part_hashes if any(tally[sha][cause] for cause in RANKED_CAUSES)
    )
    core["parts carrying more than one cause"] = multi_cause
    core["parts with a primary cause"] = sum(1 for sha in part_hashes if primary[sha])
    for metric, value in summary.items():
        core[f"dyn-173 summary {metric}"] = value
    return core


def audit_child(path):
    """Immediate child a chain CSV audits, e.g. dyn-345 for dyn-369."""
    target = path.stem.split("-")[2]
    return "dyn-" + target[3:]


def summarise_block(rows, path, level, core, chain):
    """One checks CSV as a stats block, recursing into its audit child."""
    insist(rows, f"{path.name}: empty checks CSV")
    ids = [row["check_id"] for row in rows]
    numbers = [int(check_id[1:]) for check_id in ids]
    insist(
        len({check_id[0] for check_id in ids}) == 1
        and numbers == list(range(numbers[0], numbers[0] + len(ids))),
        f"{path.name}: check ids are not contiguous",
    )
    stats = {
        "checks rows": len(rows),
        "matching rows": sum(1 for row in rows if row["result"] == "MATCH"),
        "mismatching rows": sum(1 for row in rows if row["result"] != "MATCH"),
        "rows whose expected equals observed": sum(
            1 for row in rows if row["expected"] == row["observed"]
        ),
        "check id sequence is contiguous": f"{ids[0]}..{ids[-1]}",
        "core rows aligned by description with this recount": sum(
            1
            for row in rows
            if row["category"] in CORE_CATEGORIES and row["description"] in core
        ),
        "core rows whose expected/observed differ from derived": sum(
            1
            for row in rows
            if row["category"] in CORE_CATEGORIES
            and row["description"] in core
            and row["expected"] != str(core[row["description"]])
        ),
        "partition branch-bridge edges": core["branch-bridge edge total"],
        "partition acondicionamiento edges": core["acondicionamiento edge total"],
        "partition busqueda edges": core["busqueda edge total"],
    }
    categories = collections.Counter(row["category"] for row in rows)
    for category in CORE_CATEGORIES:
        stats[f"{category} checks"] = categories[category]
    child_name = audit_child(path)
    for label in sorted(set(categories) - set(CORE_CATEGORIES)):
        stats[f"{label} checks"] = categories[label]
        label_rows = [row for row in rows if row["category"] == label]
        if level >= DEEPEST_LEVEL:
            differ = sum(1 for row in label_rows if row["expected"] != row["observed"])
            aligned = len(label_rows) - differ
        else:
            insist(label == child_name, f"{path.name}: unexpected nested category {label}")
            child = summarise_block(chain[level + 1], CHAIN[level + 1], level + 1, core, chain)
            aligned = sum(1 for row in label_rows if row["description"] in child)
            differ = sum(
                1
                for row in label_rows
                if row["description"] in child
                and row["expected"] != str(child[row["description"]])
            )
        kind = "audit" if label == child_name else "reference"
        stats[f"{label} {kind} rows aligned"] = aligned
        stats[f"{label} {kind} rows whose expected/observed differ"] = differ
    return stats


def derive_checks():
    core = derive_partition()
    chain = [load_rows(path) for path in CHAIN]
    nested = summarise_block(chain[0], CHAIN[0], 0, core, chain)
    claims = load_claims(CLAIM_CSV, CLAIM_REFS)
    checks = []
    for index, claim in enumerate(claims, 1):
        source = nested if claim["category"] == AUDIT_CATEGORY else core
        insist(
            claim["description"] in source,
            f"no derivation for {claim['check_id']}: {claim['description']}",
        )
        expected = str(source[claim["description"]])
        result = (
            "MATCH"
            if expected == claim["expected"] and expected == claim["observed"]
            else "MISMATCH"
        )
        checks.append(
            {
                "check_id": f"R{index:04d}",
                "category": claim["category"],
                "description": claim["description"],
                "expected": expected,
                "observed": claim["observed"],
                "result": result,
            }
        )
    return checks


def disagreements(committed, fresh):
    problems = []
    if len(committed) != len(fresh):
        problems.append(f"row count {len(committed)} != {len(fresh)}")
    for old, new in zip(committed, fresh):
        if old != new:
            problems.append(f"{old.get('check_id', '?')} differs from a fresh derivation")
    mismatches = sum(1 for row in fresh if row["result"] != "MATCH")
    if mismatches:
        problems.append(f"{mismatches} rows disagree with dyn-731")
    return problems


def write_checks(checks):
    with open(OUTPUT, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["check_id", "category", "description", "expected", "observed", "result"],
        )
        writer.writeheader()
        writer.writerows(checks)
    mismatches = sum(1 for check in checks if check["result"] != "MATCH")
    print(f"wrote {OUTPUT.relative_to(ROOT)}: {len(checks)} checks, {mismatches} mismatches")


def verify_checks():
    fresh = derive_checks()
    problems = disagreements(load_rows(OUTPUT), fresh)
    if problems:
        for problem in problems:
            print(f"FAIL: {problem}")
        return 1
    print(f"OK: {len(fresh)} checks, 0 mismatches, {OUTPUT.relative_to(ROOT)} agrees")
    return 0


def selftest():
    def edge(failure, attempts="1", pair="PLANE|PLANE", branch="none"):
        return {
            "failure_class": failure,
            "spline_attempts": attempts,
            "entity_pair": pair,
            "analytic_branch": branch,
        }

    cases = [
        (edge("newton-stalled"), "busqueda"),
        (edge("spline-not-reached"), "busqueda"),
        (edge("interpolation-singular"), "busqueda"),
        (edge("refinement-not-converged", pair="CYLINDRICAL_SURFACE|PLANE"), "acondicionamiento"),
        (edge("refinement-not-converged", pair="PLANE|CYLINDRICAL_SURFACE"), "acondicionamiento"),
        (
            edge("refinement-not-converged", pair="CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE"),
            "acondicionamiento",
        ),
        (
            edge("refinement-not-converged", attempts="2", pair="CYLINDRICAL_SURFACE|PLANE"),
            "branch-bridge",
        ),
        (edge("refinement-not-converged", attempts="2", branch="conic:ELLIPSE"), "acondicionamiento"),
        (edge("refinement-not-converged", attempts="3", branch="conic:LINE"), "acondicionamiento"),
        (edge("refinement-not-converged"), "branch-bridge"),
        (edge("refinement-stagnated"), "branch-bridge"),
        (edge("unexpected-class"), "otro"),
    ]
    for case, wanted in cases:
        got = classify(case)
        if got != wanted:
            print(f"FAIL: {case} -> {got}, wanted {wanted}")
            return 1
    tie = collections.Counter({"branch-bridge": 2, "acondicionamiento": 2, "busqueda": 1})
    if leading_cause(tie) != "branch-bridge":
        print("FAIL: tie-break priority")
        return 1
    second = collections.Counter({"busqueda": 2, "acondicionamiento": 2})
    if leading_cause(second) != "acondicionamiento":
        print("FAIL: second tie-break priority")
        return 1
    if leading_cause(collections.Counter()) != "":
        print("FAIL: empty tally")
        return 1
    good = [{"check_id": "R0001", "result": "MATCH"}]
    corrupted = [dict(good[0], result="MISMATCH")]
    if disagreements(good, good) or not disagreements(good, corrupted):
        print("FAIL: corrupted row is not detected")
        return 1
    print(f"OK: {len(cases) + 4} selftest cases")
    return 0


def main(argv):
    if len(argv) != 2 or argv[1] not in ("--build", "--check", "--selftest"):
        print(__doc__.strip())
        return 2
    if argv[1] == "--build":
        write_checks(derive_checks())
        return 0
    if argv[1] == "--check":
        return verify_checks()
    return selftest()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
