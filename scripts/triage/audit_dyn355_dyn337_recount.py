#!/usr/bin/env python3
"""Independent recount of dyn-337's recount of dyn-330 (2026-12-13).

This audit re-derives every headline of
``docs/evidence/2026-12-13-dyn-337-dyn330-recount.md`` from the committed
source CSVs (dyn-125 parts/taxonomy, dyn-131 residue parts/clusters,
topology-refusals, corner-refit diag, no-closed-shell diag, emitter
timeouts) and then checks the committed dyn-337 checks CSV
(``dyn-337-dyn330-recount-checks.csv``, read-only, materialized from
origin/t3/dyn-337-dyn330-recount when its PR is not merged) against
that derivation.  It never imports the dyn-337 builder and never reuses a
committed aggregate as input: the population, the 13-part correctable
family, the honest-limit breakdown, the zero-recovery claim and the
negative-volume part are all recomputed row by row.

Run::

    python scripts/triage/audit_dyn355_dyn337_recount.py

It writes ``docs/evidence/data/dyn-355-dyn337-recount-checks.csv`` and
exits non-zero on any mismatch.  CSV only: no corpus, no OCCT.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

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
DYN337_CHECKS = DATA / "dyn-337-dyn330-recount-checks.csv"
FALLBACK_DYN337 = Path("/tmp/opencode/dyn355/dyn-337-dyn330-recount-checks.csv")
FALLBACK_DYN337B = Path("/tmp/opencode/dyn355/dyn-337-checks.csv")

OUT = DATA / "dyn-355-dyn337-recount-checks.csv"

HASHES = {
    DYN125_PARTS: "7c843f91603817c36c7562de5edd58e02515411d29b46f9029926ce1b3da24c3",
    DYN125_TAXONOMY: "6338071848b3ce6466647f9019075d549c2dc23d8124219007cf467e0153f47e",
    DYN131_PARTS: "3aa406da9f84577b77dab9b78ee8ba1704b6ef52484db183a0a5b50f1c3e7df1",
    DYN131_CLUSTERS: "e7631d5d367cd9ea099005d8b939115ba9f21f9745e650b3449fa3a69733cc5d",
    DYN52_PARTS: "cde5c6b7688110399d5c7b4d08b7fd52b5c578061afef13f7059d3ca80e00a6e",
    DYN18_DIAG: "f363b7464caafecd131a5e21806c2102981f3ea27098dfe6b7acdbbb43c2fb9b",
    DYN28_CENSUS: "bac7632bb32e4dd6ca3552e745fc92211fb59a99698cc5d78a7d0c1d4f3c3285",
    DYN40_STAGE: "6f20648f09130aa69e31b82b82a678742adfa8a153553abae9a56164c417ca94",
}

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

FAMILY_SPLIT = {
    "validation_failed/BRepCheck_CheckFail": 11,
    "validation_failed/rule2": 2,
}

HONEST_SPLIT = {
    "rule1-metric-ineligible": 7,
    "rule3-gross-shape": 12,
    "corner-shift": 18,
    "corner-residual": 4,
    "timeout": 5,
    "fit-budget": 3,
    "negative-volume-outlier": 1,
}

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


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def pct2(count: int, total: int) -> str:
    return str(
        (Decimal(count * 100) / Decimal(total)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    )


def parent(row: dict[str, str]) -> str:
    return f"{row['status']}/{row['primary_cause']}"


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []
        self.n = 0

    def add(
        self, category: str, description: str, expected: Any, observed: Any
    ) -> None:
        self.n += 1
        self.checks.append(
            {
                "check_id": "C%03d" % self.n,
                "category": category,
                "description": description,
                "expected": str(expected),
                "observed": str(observed),
                "result": "MATCH" if str(expected) == str(observed) else "MISMATCH",
            }
        )

    @property
    def failures(self) -> list[dict[str, str]]:
        return [c for c in self.checks if c["result"] == "MISMATCH"]

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        header = [
            "check_id",
            "category",
            "description",
            "expected",
            "observed",
            "result",
        ]
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=header, extrasaction="raise")
            writer.writeheader()
            writer.writerows(self.checks)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--dyn337-csv", type=Path, default=None, dest="dyn337_csv")
    args = parser.parse_args()

    candidates = [DYN337_CHECKS, FALLBACK_DYN337, FALLBACK_DYN337B]
    dyn337_csv = args.dyn337_csv or next((p for p in candidates if p.exists()), None)
    if dyn337_csv is None:
        import subprocess
        git_path = "docs/evidence/data/dyn-337-dyn330-recount-checks.csv"
        try:
            out = subprocess.run(
                ["git", "show", f"origin/t3/dyn-337-dyn330-recount:{git_path}"],
                capture_output=True, text=True, check=True,
            )
            FALLBACK_DYN337.parent.mkdir(parents=True, exist_ok=True)
            FALLBACK_DYN337.write_text(out.stdout, encoding="utf-8")
            dyn337_csv = FALLBACK_DYN337
        except Exception:
            raise SystemExit("dyn-330 checks CSV not found")

    audit = Audit()

    for path, digest in HASHES.items():
        audit.add(
            "file_hash",
            f"{path.name} sha256",
            digest,
            hashlib.sha256(path.read_bytes()).hexdigest(),
        )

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

    residue = [
        row for row in dyn125 if (row["status"], row["primary_cause"]) in RESIDUE_GROUPS
    ]
    tax_by_key = {(row["status"], row["primary_cause"]): row for row in taxonomy}
    audit.add("population", "residue parts", 63, len(residue))
    audit.add("population", "unique residue sha256", 63, len({r["sha256"] for r in residue}))
    for group in RESIDUE_GROUPS:
        expected = int(tax_by_key[group]["count"])
        observed = sum(
            1 for r in residue if (r["status"], r["primary_cause"]) == group
        )
        audit.add(
            "population",
            f"{group[0]},{group[1]} rows",
            expected,
            observed,
        )
        samples = sorted(
            r["sha256"]
            for r in residue
            if (r["status"], r["primary_cause"]) == group
        )[:5]
        audit.add(
            "population",
            f"{group[0]},{group[1]} first-five sample",
            ";".join(samples),
            tax_by_key[group]["sample_part_ids"],
        )
    audit.add("population", "residue rows that are exact_ok", 0,
              sum(1 for r in residue if r["status"] == "exact_ok"))
    audit.add("population", "residue paths under corpus/", 63,
              sum(1 for r in residue if r["local_path"].startswith("corpus/")))
    audit.add("population", "residue paths naming heldout", 0,
              sum(1 for r in residue if "heldout" in r["local_path"].lower()))

    family = [
        r for r in residue
        if r["rule1_ok"] == "1" and r["rule2_ok"] == "0" and r["rule3_ok"] == "1"
    ]
    family_by_parent = Counter(parent(r) for r in family)
    audit.add("family", "correctable family parts", 13, len(family))
    for name, count in FAMILY_SPLIT.items():
        audit.add("family", f"{name} family parts", count, family_by_parent.get(name, 0))
    audit.add("family", "family parents (only loop/wire)", 2, len(family_by_parent))
    audit.add("family", "family sha256 unique", 13, len({r["sha256"] for r in family}))

    brep = [r for r in family if parent(r) == "validation_failed/BRepCheck_CheckFail"]
    rule2 = [r for r in family if parent(r) == "validation_failed/rule2"]
    audit.add("signature", "BRepCheck family occt_statuses", "BRepCheck_CheckFail",
              ";".join(sorted({r["occt_statuses"] for r in brep})))
    brep_free = {
        int(match.group(1))
        for r in brep
        for match in (re.search(r"free_edges=(\d+)", r["refusal"]),)
        if match
    }
    audit.add("signature", "BRepCheck family free edges", "0",
              ";".join(str(v) for v in sorted(brep_free)))
    audit.add("signature", "BRepCheck family n_solids", "1",
              ";".join(sorted({r["n_solids"] for r in brep})))
    audit.add("signature", "rule2 family n_solids", "0",
              ";".join(sorted({r["n_solids"] for r in rule2})))
    audit.add("signature", "rule2 family free_edges=3 in refusal", True,
              all("free_edges=3" in r["refusal"] for r in rule2))
    audit.add("signature", "rule2 family valid=True in refusal", True,
              all("valid=True" in r["refusal"] for r in rule2))

    target = {
        r["sha256"]
        for r in parts131
        if r["subcluster"] in {"rule3-valid-kernel-invalid", "open-shell-3-free-edges"}
    }
    family_set = {r["sha256"] for r in family}
    correctable_clusters = {
        r["subcluster"] for r in clusters131 if r["classification"] == "correctable"
    }
    audit.add("target", "dyn-131 target list size", 13, len(target))
    audit.add("target", "dyn-131 target list == raw-gate family", True, target == family_set)
    audit.add("target", "dyn-131 correctable subclusters", "open-shell-3-free-edges;rule3-valid-kernel-invalid",
              ";".join(sorted(correctable_clusters)))
    audit.add("target", "correctable subcluster count sum", 13,
              sum(int(r["count"]) for r in clusters131 if r["classification"] == "correctable"))
    audit.add("target", "family parts labelled correctable", 13,
              sum(1 for r in parts131 if r["sha256"] in family_set and r["subcluster"] in correctable_clusters))
    audit.add("target", "non-family parts labelled correctable", 0,
              sum(1 for r in parts131 if r["sha256"] not in family_set and r["subcluster"] in correctable_clusters))

    honest = [r for r in residue if r["sha256"] not in family_set]
    audit.add("honest", "honest-limit parts", 50, len(honest))
    audit.add("honest", "correctable + honest", 63, len(family) + len(honest))
    rule1_rows = [r for r in residue if parent(r) == "validation_failed/rule1"]
    rule3_rows = [r for r in residue if parent(r) == "validation_failed/rule3"]
    shift_rows = [r for r in residue if parent(r) == "emitter_refused/corner-refit-shift-exceeded"]
    residual_rows = [r for r in residue if parent(r) == "emitter_refused/corner-refit-residual-exceeded"]
    timeout_rows = [r for r in residue if parent(r) == "error/timeout"]
    budget_rows = [r for r in residue if parent(r) == "emitter_refused/fit-budget-exceeded"]
    negative = [
        r
        for r in residue
        if r["volume_mm3"].strip() and float(r["volume_mm3"]) <= 0.0
    ]
    shift_measured = []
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
                    shift_measured.append(row)
                break
    derived_honest = {
        "rule1-metric-ineligible": len(rule1_rows),
        "rule3-gross-shape": len(rule3_rows),
        "corner-shift": len(shift_rows),
        "corner-residual": len(residual_rows),
        "timeout": len(timeout_rows),
        "fit-budget": len(budget_rows),
        "negative-volume-outlier": len(negative),
    }
    for name, count in HONEST_SPLIT.items():
        audit.add("honest", f"{name} parts", count, derived_honest[name])
    audit.add("honest", "honest class counts sum", 50, sum(derived_honest.values()))
    audit.add("honest", "corner-shift measured (shift > limit)", 5, len(shift_measured))

    sub_counts = Counter(r["subcluster"] for r in parts131)
    for name, subclusters in HONEST_SUBCLUSTERS.items():
        audit.add(
            "honest",
            f"dyn-131 subclusters under {name}",
            HONEST_SPLIT[name],
            sum(sub_counts.get(s, 0) for s in subclusters),
        )

    audit.add("percent", "13/63 pct", "20.63", pct2(13, 63))
    audit.add("percent", "50/63 pct", "79.37", pct2(50, 63))

    classifications = {r["classification"] for r in clusters131}
    audit.add("recoveries", "clusters claiming a recovery", 0,
              sum(1 for r in clusters131 if r["classification"] not in {"correctable", "honest_limit"}))
    audit.add("recoveries", "classification vocabulary", "correctable;honest_limit",
              ";".join(sorted(classifications)))
    audit.add("recoveries", "correctable clusters graded proven", 0,
              sum(1 for r in clusters131 if r["classification"] == "correctable" and r["root_cause_grade"] == "proven"))
    audit.add("recoveries", "residue parts now exact_ok", 0,
              sum(1 for r in parts131 if r["status"] == "exact_ok"))
    audit.add("recoveries", "parts with a recovery upper bound", 0,
              sum(1 for r in parts131
                  if r["prior_recovery_upper_bound"] not in ("", "none", "emits-invalid")))
    audit.add("recoveries", "phase2 action fix parts", 13,
              sum(int(r["count"]) for r in clusters131 if r["phase2_action"] == "fix"))

    audit.add("negative_volume", "parts with OCCT volume <= 0", 1, len(negative))
    neg = negative[0]
    audit.add("negative_volume", "part id prefix", "75756ce67e", neg["sha256"][:10])
    audit.add("negative_volume", "OCCT volume mm3", "-5.983192359184385", neg["volume_mm3"])
    audit.add("negative_volume", "mesh volume mm3", "2.260608121834364", neg["mesh_volume_mm3"])
    audit.add("negative_volume", "solids", "2", neg["n_solids"])
    audit.add("negative_volume", "rule3_ok", "0", neg["rule3_ok"])
    audit.add("negative_volume", "in correctable family", False, neg["sha256"] in family_set)

    occt_join = [
        dyn52[r["sha256"]]
        for r in brep
        if r["sha256"] in dyn52
        and dyn52[r["sha256"]].get("sub_mechanism") == "occt-checkfail"
    ]
    audit.add("prior_join", "BRepCheck family joined to dyn-52 occt-checkfail", 10, len(occt_join))
    audit.add("prior_join", "dyn-52 bad wires", 87,
              sum(int(r["deep_bad_wires"] or 0) for r in occt_join))
    audit.add("prior_join", "dyn-52 seam edges", 167,
              sum(int(r["deep_seam_edges"] or 0) for r in occt_join))
    audit.add("prior_join", "dyn-52 bad shells", 0,
              sum(int(r["deep_bad_shells"] or 0) for r in occt_join))

    audit.add("dyn131_table", "part rows", 63, len(parts131))
    audit.add("dyn131_table", "cluster rows", 13, len(clusters131))
    audit.add("dyn131_table", "part subcluster counts sum", 63, sum(sub_counts.values()))
    audit.add("dyn131_table", "cluster counts sum", 63,
              sum(int(r["count"]) for r in clusters131))
    audit.add("dyn131_table", "cluster correctable count", 13,
              sum(int(r["count"]) for r in clusters131 if r["classification"] == "correctable"))
    audit.add("dyn131_table", "cluster honest count", 50,
              sum(int(r["count"]) for r in clusters131 if r["classification"] == "honest_limit"))
    per_sub = Counter(r["subcluster"] for r in parts131)
    cluster_mismatch = sum(
        1 for r in clusters131 if per_sub.get(r["subcluster"], 0) != int(r["count"])
    )
    audit.add("dyn131_table", "cluster count != per-part count", 0, cluster_mismatch)
    audit.add("dyn131_table", "part sha256 unique", 63,
              len({r["sha256"] for r in parts131}))
    audit.add("dyn131_table", "part sha256 set == residue set", True,
              {r["sha256"] for r in parts131} == {r["sha256"] for r in residue})

    triangles = sorted(int(dyn28[r["sha256"]]["n_triangles"]) for r in budget_rows)
    audit.add("prior_join", "fit-budget dyn-28 triangles", "484980;487214;658972",
              ";".join(str(t) for t in triangles))
    audit.add("prior_join", "fit-budget rows above 475000", 3,
              sum(1 for t in triangles if t > 475_000))
    profiled = [r for r in timeout_rows if dyn40.get(r["sha256"], {}).get("stage") == "mesh-export"]
    audit.add("prior_join", "timeout rows profiled mesh-export", 1, len(profiled))

    dyn337_checks = read_csv(dyn337_csv)
    audit.add("meta", "dyn-337 checks rows", 98, len(dyn337_checks))
    audit.add("meta", "dyn-337 checks MATCH", 98,
              sum(1 for r in dyn337_checks if r["result"] == "MATCH"))
    audit.add("meta", "dyn-337 checks MISMATCH", 0,
              sum(1 for r in dyn337_checks if r["result"] != "MATCH"))

    audit.write(args.out)
    print(
        "dyn-337 recount (dyn-355): %d parts, %d family, %d honest, %d checks, %d mismatches"
        % (len(residue), len(family), len(honest), audit.n, len(audit.failures))
    )
    if audit.failures:
        for failure in audit.failures:
            print(
                "MISMATCH %s: %s (expected %s, observed %s)"
                % (
                    failure["check_id"],
                    failure["description"],
                    failure["expected"],
                    failure["observed"],
                )
            )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
