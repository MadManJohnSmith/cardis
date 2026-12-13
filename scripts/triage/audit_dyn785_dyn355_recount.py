#!/usr/bin/env python3
"""dyn-785: independent recount of dyn-355's recount of dyn-337.

dyn-355 re-derived the dyn-131 phase-1 residue census from eight committed
CSVs and checked 98 figures against the dyn-337 checks CSV.  This audit does
not import dyn-355's builder and does not reuse any of its aggregates: every
value below is recomputed from the same committed source CSVs
(``dyn-125-dev-parts.csv``, ``dyn-125-dev-taxonomy.csv``,
``dyn-131-residue-parts.csv``, ``dyn-131-residue-clusters.csv``,
``topology-refusals-parts.csv``, ``corner-refit-diag.csv``,
``no-closed-shell-diag.csv``, ``emitter-timeouts-stage-times.csv``) and only
afterwards joined, one row at a time, against the expected side of dyn-355's
committed checks CSV (read-only, materialized from
``origin/fleet/dyn-355-dyn337-recount`` while its PR is unmerged).

The dyn-355 checks CSV supplies join targets only; it is never an input to a
derivation.  The dyn-337 meta rows at the end of that CSV are re-derived from
the dyn-337 checks CSV (``origin/t3/dyn-337-dyn330-recount``).  No dyn-355 or
dyn-337 artifact is edited, and no corpus payload, STEP output, runtime JSONL
or held-out v2 data is read.

Run::

    python scripts/triage/audit_dyn785_dyn355_recount.py

It writes ``docs/evidence/data/dyn-785-dyn355-recount-checks.csv`` and exits
non-zero on any mismatch.  CSV only: no corpus, no OCCT.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import re
import subprocess
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

DYN125_PARTS = DATA / "dyn-125-dev-parts.csv"
DYN125_TAXONOMY = DATA / "dyn-125-dev-taxonomy.csv"
DYN131_PARTS = DATA / "dyn-131-residue-parts.csv"
DYN131_CLUSTERS = DATA / "dyn-131-residue-clusters.csv"
DYN52_PARTS = DATA / "topology-refusals-parts.csv"
DYN18_DIAG = DATA / "corner-refit-diag.csv"
DYN28_CENSUS = DATA / "no-closed-shell-diag.csv"
DYN40_STAGE = DATA / "emitter-timeouts-stage-times.csv"

# The recount chain lives on unmerged branches; the shared checkout may carry
# them under the fleet or the t3 namespace, so both are tried.
DYN355_REFS = (
    "origin/fleet/dyn-355-dyn337-recount",
    "fleet/dyn-355-dyn337-recount",
    "origin/t3/dyn-355-dyn337-recount",
    "t3/dyn-355-dyn337-recount",
)
DYN355_CSV = "docs/evidence/data/dyn-355-dyn337-recount-checks.csv"
DYN337_REFS = ("origin/t3/dyn-337-dyn330-recount", "t3/dyn-337-dyn330-recount")
DYN337_CSV = "docs/evidence/data/dyn-337-dyn330-recount-checks.csv"

OUT = DATA / "dyn-785-dyn355-recount-checks.csv"

SOURCE_HASHES = {
    DYN125_PARTS: "7c843f91603817c36c7562de5edd58e02515411d29b46f9029926ce1b3da24c3",
    DYN125_TAXONOMY: "6338071848b3ce6466647f9019075d549c2dc23d8124219007cf467e0153f47e",
    DYN131_PARTS: "3aa406da9f84577b77dab9b78ee8ba1704b6ef52484db183a0a5b50f1c3e7df1",
    DYN131_CLUSTERS: "e7631d5d367cd9ea099005d8b939115ba9f21f9745e650b3449fa3a69733cc5d",
    DYN52_PARTS: "cde5c6b7688110399d5c7b4d08b7fd52b5c578061afef13f7059d3ca80e00a6e",
    DYN18_DIAG: "f363b7464caafecd131a5e21806c2102981f3ea27098dfe6b7acdbbb43c2fb9b",
    DYN28_CENSUS: "bac7632bb32e4dd6ca3552e745fc92211fb59a99698cc5d78a7d0c1d4f3c3285",
    DYN40_STAGE: "6f20648f09130aa69e31b82b82a678742adfa8a153553abae9a56164c417ca94",
}

# The eight dyn-125 taxonomy groups that make up the residue.
RESIDUE_GROUPS = (
    ("validation_failed", "BRepCheck_CheckFail"),
    ("validation_failed", "rule3"),
    ("validation_failed", "rule1"),
    ("validation_failed", "rule2"),
    ("emitter_refused", "corner-refit-shift-exceeded"),
    ("emitter_refused", "corner-refit-residual-exceeded"),
    ("error", "timeout"),
    ("emitter_refused", "fit-budget-exceeded"),
)

# dyn-131 subclusters that spell out each honest-limit class.
HONEST_SUBCLUSTERS = {
    "rule1-metric-ineligible": {"metric-ineligible-revolution"},
    "rule3-gross-shape": {"volume+distance", "distance-only"},
    "corner-shift": {"displacement-measured", "displacement-inferred"},
    "corner-residual": {
        "envelope-boundary-precision",
        "residual-over-envelope",
    },
    "timeout": {"decoder-bound-profiled", "unprofiled-over-cap"},
    "fit-budget": {"over-fit-budget"},
    "negative-volume-outlier": {"rule3-invalid-negative-volume"},
}

HEADER = ("check_id", "category", "description", "expected", "observed", "result")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def read_git_csv(refs: tuple[str, ...], relative: str) -> list[dict[str, str]]:
    """Read a CSV straight from the first git ref that carries it."""
    last_error: object = None
    for ref in refs:
        try:
            shown = subprocess.run(
                ["git", "show", f"{ref}:{relative}"],
                capture_output=True,
                text=True,
                check=True,
            )
        except (OSError, subprocess.CalledProcessError) as error:
            last_error = error
            continue
        return [dict(row) for row in csv.DictReader(io.StringIO(shown.stdout))]
    raise SystemExit(f"cannot read {relative} from {refs}: {last_error}")


def pct2(count: int, total: int) -> str:
    return str(
        (Decimal(count * 100) / Decimal(total)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    )


def parent(row: dict[str, str]) -> str:
    return f"{row['status']}/{row['primary_cause']}"


def derive() -> dict[str, str]:
    """Recompute every figure from the source CSVs, keyed by its label."""
    derived: dict[str, str] = {}

    for path, digest in SOURCE_HASHES.items():
        derived[f"{path.name} sha256"] = hashlib.sha256(
            path.read_bytes()
        ).hexdigest()

    dyn125 = read_csv(DYN125_PARTS)
    taxonomy = read_csv(DYN125_TAXONOMY)
    parts131 = read_csv(DYN131_PARTS)
    clusters131 = read_csv(DYN131_CLUSTERS)
    dyn52 = {row["sha256"]: row for row in read_csv(DYN52_PARTS)}
    dyn18 = {
        row["sha256"]: row
        for row in read_csv(DYN18_DIAG)
        if row.get("is_first_failure") == "1"
    }
    dyn28 = {row["part_id"]: row for row in read_csv(DYN28_CENSUS)}
    dyn40: dict[str, dict[str, str]] = {}
    for row in read_csv(DYN40_STAGE):
        if row.get("selection") != "timeouts":
            continue
        previous = dyn40.get(row["part_id"])
        if previous is None or (float(row["total_ms"]), row["stage"]) > (
            float(previous["total_ms"]),
            previous["stage"],
        ):
            dyn40[row["part_id"]] = row

    # -- residue population ------------------------------------------------
    residue = [
        row
        for row in dyn125
        if (row["status"], row["primary_cause"]) in RESIDUE_GROUPS
    ]
    residue_sha = {row["sha256"] for row in residue}
    derived["residue parts"] = str(len(residue))
    derived["unique residue sha256"] = str(len(residue_sha))

    tax_by_group = {(row["status"], row["primary_cause"]): row for row in taxonomy}
    for group in RESIDUE_GROUPS:
        rows = [row for row in residue if (row["status"], row["primary_cause"]) == group]
        label = f"{group[0]},{group[1]}"
        sample = ";".join(sorted(row["sha256"] for row in rows)[:5])
        derived[f"{label} rows"] = str(len(rows))
        derived[f"{label} first-five sample"] = sample
        # The taxonomy CSV is a source, not a dyn-355 aggregate: its count and
        # sample must agree with the rows selected from the part table.
        if int(tax_by_group[group]["count"]) != len(rows):
            raise SystemExit(f"dyn-125 taxonomy count disagrees for {label}")
        if tax_by_group[group]["sample_part_ids"] != sample:
            raise SystemExit(f"dyn-125 taxonomy sample disagrees for {label}")

    derived["residue rows that are exact_ok"] = str(
        sum(1 for row in residue if row["status"] == "exact_ok")
    )
    derived["residue paths under corpus/"] = str(
        sum(1 for row in residue if row["local_path"].startswith("corpus/"))
    )
    derived["residue paths naming heldout"] = str(
        sum(1 for row in residue if "heldout" in row["local_path"].lower())
    )

    # -- correctable family ------------------------------------------------
    family = [
        row
        for row in residue
        if row["rule1_ok"] == "1"
        and row["rule2_ok"] == "0"
        and row["rule3_ok"] == "1"
    ]
    family_sha = {row["sha256"] for row in family}
    family_parents = Counter(parent(row) for row in family)
    derived["correctable family parts"] = str(len(family))
    derived["validation_failed/BRepCheck_CheckFail family parts"] = str(
        family_parents.get("validation_failed/BRepCheck_CheckFail", 0)
    )
    derived["validation_failed/rule2 family parts"] = str(
        family_parents.get("validation_failed/rule2", 0)
    )
    derived["family parents (only loop/wire)"] = str(len(family_parents))
    derived["family sha256 unique"] = str(len(family_sha))

    brep = [row for row in family if parent(row) == "validation_failed/BRepCheck_CheckFail"]
    rule2 = [row for row in family if parent(row) == "validation_failed/rule2"]
    derived["BRepCheck family occt_statuses"] = ";".join(
        sorted({row["occt_statuses"] for row in brep})
    )
    brep_free = {
        int(match.group(1))
        for row in brep
        for match in (re.search(r"free_edges=(\d+)", row["refusal"]),)
        if match
    }
    derived["BRepCheck family free edges"] = ";".join(
        str(value) for value in sorted(brep_free)
    )
    derived["BRepCheck family n_solids"] = ";".join(
        sorted({row["n_solids"] for row in brep})
    )
    derived["rule2 family n_solids"] = ";".join(
        sorted({row["n_solids"] for row in rule2})
    )
    derived["rule2 family free_edges=3 in refusal"] = str(
        all("free_edges=3" in row["refusal"] for row in rule2)
    )
    derived["rule2 family valid=True in refusal"] = str(
        all("valid=True" in row["refusal"] for row in rule2)
    )

    # -- dyn-131 target list ----------------------------------------------
    target = {
        row["sha256"]
        for row in parts131
        if row["subcluster"] in {"rule3-valid-kernel-invalid", "open-shell-3-free-edges"}
    }
    correctable_clusters = {
        row["subcluster"]
        for row in clusters131
        if row["classification"] == "correctable"
    }
    derived["dyn-131 target list size"] = str(len(target))
    derived["dyn-131 target list == raw-gate family"] = str(target == family_sha)
    derived["dyn-131 correctable subclusters"] = ";".join(
        sorted(correctable_clusters)
    )
    derived["correctable subcluster count sum"] = str(
        sum(
            int(row["count"])
            for row in clusters131
            if row["classification"] == "correctable"
        )
    )
    derived["family parts labelled correctable"] = str(
        sum(
            1
            for row in parts131
            if row["sha256"] in family_sha and row["subcluster"] in correctable_clusters
        )
    )
    derived["non-family parts labelled correctable"] = str(
        sum(
            1
            for row in parts131
            if row["sha256"] not in family_sha
            and row["subcluster"] in correctable_clusters
        )
    )

    # -- honest limits -----------------------------------------------------
    honest = [row for row in residue if row["sha256"] not in family_sha]
    derived["honest-limit parts"] = str(len(honest))
    derived["correctable + honest"] = str(len(family) + len(honest))

    rule1_rows = [row for row in residue if parent(row) == "validation_failed/rule1"]
    rule3_rows = [row for row in residue if parent(row) == "validation_failed/rule3"]
    shift_rows = [
        row
        for row in residue
        if parent(row) == "emitter_refused/corner-refit-shift-exceeded"
    ]
    residual_rows = [
        row
        for row in residue
        if parent(row) == "emitter_refused/corner-refit-residual-exceeded"
    ]
    timeout_rows = [row for row in residue if parent(row) == "error/timeout"]
    budget_rows = [
        row
        for row in residue
        if parent(row) == "emitter_refused/fit-budget-exceeded"
    ]
    negative = [
        row
        for row in residue
        if row["volume_mm3"].strip() and float(row["volume_mm3"]) <= 0.0
    ]

    shift_measured = 0
    for row in shift_rows:
        for source, key, limit in (
            (dyn52.get(row["sha256"]), "corner_shift_mm", "shift_limit_mm"),
            (dyn18.get(row["sha256"]), "dyn18_shift_mm", "shift_limit_mm"),
        ):
            if (
                source
                and source.get(key) not in (None, "")
                and source.get(limit) not in (None, "")
            ):
                if float(source[key]) > float(source[limit]):
                    shift_measured += 1
                break

    class_counts = {
        "rule1-metric-ineligible": len(rule1_rows),
        "rule3-gross-shape": len(rule3_rows),
        "corner-shift": len(shift_rows),
        "corner-residual": len(residual_rows),
        "timeout": len(timeout_rows),
        "fit-budget": len(budget_rows),
        "negative-volume-outlier": len(negative),
    }
    for name, count in class_counts.items():
        derived[f"{name} parts"] = str(count)
    derived["honest class counts sum"] = str(sum(class_counts.values()))
    derived["corner-shift measured (shift > limit)"] = str(shift_measured)

    sub_counts = Counter(row["subcluster"] for row in parts131)
    for name, subclusters in HONEST_SUBCLUSTERS.items():
        derived[f"dyn-131 subclusters under {name}"] = str(
            sum(sub_counts.get(subcluster, 0) for subcluster in subclusters)
        )

    derived["13/63 pct"] = pct2(len(family), len(residue))
    derived["50/63 pct"] = pct2(len(honest), len(residue))

    # -- recoveries --------------------------------------------------------
    classifications = {row["classification"] for row in clusters131}
    derived["clusters claiming a recovery"] = str(
        sum(
            1
            for row in clusters131
            if row["classification"] not in {"correctable", "honest_limit"}
        )
    )
    derived["classification vocabulary"] = ";".join(sorted(classifications))
    derived["correctable clusters graded proven"] = str(
        sum(
            1
            for row in clusters131
            if row["classification"] == "correctable"
            and row["root_cause_grade"] == "proven"
        )
    )
    derived["residue parts now exact_ok"] = str(
        sum(1 for row in parts131 if row["status"] == "exact_ok")
    )
    derived["parts with a recovery upper bound"] = str(
        sum(
            1
            for row in parts131
            if row["prior_recovery_upper_bound"] not in ("", "none", "emits-invalid")
        )
    )
    derived["phase2 action fix parts"] = str(
        sum(int(row["count"]) for row in clusters131 if row["phase2_action"] == "fix")
    )

    # -- the negative-volume part -----------------------------------------
    derived["parts with OCCT volume <= 0"] = str(len(negative))
    if negative:
        part = negative[0]
        derived["part id prefix"] = part["sha256"][:10]
        derived["OCCT volume mm3"] = part["volume_mm3"]
        derived["mesh volume mm3"] = part["mesh_volume_mm3"]
        derived["solids"] = part["n_solids"]
        derived["rule3_ok"] = part["rule3_ok"]
        derived["in correctable family"] = str(part["sha256"] in family_sha)

    # -- prior joins -------------------------------------------------------
    occt_join = [
        dyn52[row["sha256"]]
        for row in brep
        if row["sha256"] in dyn52
        and dyn52[row["sha256"]].get("sub_mechanism") == "occt-checkfail"
    ]
    derived["BRepCheck family joined to dyn-52 occt-checkfail"] = str(
        len(occt_join)
    )
    derived["dyn-52 bad wires"] = str(
        sum(int(row["deep_bad_wires"] or 0) for row in occt_join)
    )
    derived["dyn-52 seam edges"] = str(
        sum(int(row["deep_seam_edges"] or 0) for row in occt_join)
    )
    derived["dyn-52 bad shells"] = str(
        sum(int(row["deep_bad_shells"] or 0) for row in occt_join)
    )

    # -- dyn-131 table consistency ----------------------------------------
    derived["part rows"] = str(len(parts131))
    derived["cluster rows"] = str(len(clusters131))
    derived["part subcluster counts sum"] = str(sum(sub_counts.values()))
    derived["cluster counts sum"] = str(
        sum(int(row["count"]) for row in clusters131)
    )
    derived["cluster correctable count"] = str(
        sum(
            int(row["count"])
            for row in clusters131
            if row["classification"] == "correctable"
        )
    )
    derived["cluster honest count"] = str(
        sum(
            int(row["count"])
            for row in clusters131
            if row["classification"] == "honest_limit"
        )
    )
    derived["cluster count != per-part count"] = str(
        sum(
            1
            for row in clusters131
            if sub_counts.get(row["subcluster"], 0) != int(row["count"])
        )
    )
    derived["part sha256 unique"] = str(len({row["sha256"] for row in parts131}))
    derived["part sha256 set == residue set"] = str(
        {row["sha256"] for row in parts131} == residue_sha
    )

    triangles = sorted(int(dyn28[row["sha256"]]["n_triangles"]) for row in budget_rows)
    derived["fit-budget dyn-28 triangles"] = ";".join(str(value) for value in triangles)
    derived["fit-budget rows above 475000"] = str(
        sum(1 for value in triangles if value > 475_000)
    )
    derived["timeout rows profiled mesh-export"] = str(
        sum(
            1
            for row in timeout_rows
            if dyn40.get(row["sha256"], {}).get("stage") == "mesh-export"
        )
    )

    return derived


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--dyn355-csv", type=Path, default=None)
    parser.add_argument("--dyn337-csv", type=Path, default=None)
    args = parser.parse_args()

    derived = derive()

    dyn355 = (
        read_csv(args.dyn355_csv)
        if args.dyn355_csv
        else read_git_csv(DYN355_REFS, DYN355_CSV)
    )
    dyn337 = (
        read_csv(args.dyn337_csv)
        if args.dyn337_csv
        else read_git_csv(DYN337_REFS, DYN337_CSV)
    )
    derived["dyn-337 checks rows"] = str(len(dyn337))
    derived["dyn-337 checks MATCH"] = str(
        sum(1 for row in dyn337 if row["result"] == "MATCH")
    )
    derived["dyn-337 checks MISMATCH"] = str(
        sum(1 for row in dyn337 if row["result"] != "MATCH")
    )

    checks: list[dict[str, str]] = []
    for row in dyn355:
        observed = derived.get(row["description"], "<no independent derivation>")
        expected = row["expected"]
        checks.append(
            {
                "check_id": f"J{row['check_id'][1:]}",
                "category": "dyn355_join",
                "description": row["description"],
                "expected": expected,
                "observed": observed,
                "result": "MATCH" if observed == expected else "MISMATCH",
            }
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=HEADER, extrasaction="raise")
        writer.writeheader()
        writer.writerows(checks)

    failures = [check for check in checks if check["result"] == "MISMATCH"]
    print(
        "dyn-355 recount (dyn-785): %d parts, %d family, %d honest, "
        "%d checks, %d mismatches"
        % (
            int(derived.get("residue parts", "0")),
            int(derived.get("correctable family parts", "0")),
            int(derived.get("honest-limit parts", "0")),
            len(checks),
            len(failures),
        )
    )
    for failure in failures:
        print(
            "MISMATCH %s: %s (expected %s, observed %s)"
            % (
                failure["check_id"],
                failure["description"],
                failure["expected"],
                failure["observed"],
            )
        )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
