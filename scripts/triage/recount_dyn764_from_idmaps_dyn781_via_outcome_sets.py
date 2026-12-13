"""Independent recount of dyn-764 from id -> (before, after) outcome maps.

Each measured part becomes an explicit ``(before_exact, after_exact)``
boolean pair; gained/lost/retained/still-failing are plain set
operations, and cross-ticket overlaps are pairwise set intersections.
The figures dyn-764 published appear only as the expected side of the
``*_join_dyn764`` checks (``CLAIMED_764``) and never feed a derivation.
No dyn-764 artifact is read at runtime. CSV-only, no corpus run.
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUT_DEFAULT = DATA / "dyn-781-dyn764-recount-checks.csv"

CLAIMED_764 = {
    "baseline_exact": 530,
    "total_parts": 1381,
    "pop_no_closed_shell": 311,
    "pop_edge_spline": 134,
    "pop_unfitted": 298,
    "causal": [6, 23, 2, 2],
    "anchored": [10, 34, 3, 2],
    "diffs": [4, 11, 1, 0],
    "reg126_lost": 0,
    "remainder126": 211,
    "remainder134": 199,
    "edge_cause_in_134": 3,
    "band_gain_134": 1,
    "overlap": 0,
    "causal_total": 563,
    "anchored_total": 579,
    "interval_diff": 16,
    "interval": "[563, 579]",
}
TICKETS = ["dyn126", "dyn128p2", "dyn131p2", "dyn134p2"]


def read_rows(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def metric_map(name: str) -> dict[str, str]:
    return {row["metric"]: row["value"] for row in read_rows(name)}


def outcome_map(
    rows: list[dict[str, str]], id_col: str, before_col: str, after_col: str
) -> dict[str, tuple[bool, bool]]:
    outcomes: dict[str, tuple[bool, bool]] = {}
    for row in rows:
        part_id = row[id_col]
        if part_id in outcomes:
            raise ValueError(f"duplicate id {part_id} in {id_col}")
        outcomes[part_id] = (
            row[before_col] == "exact_ok",
            row[after_col] == "exact_ok",
        )
    return outcomes


def classify(outcomes: dict[str, tuple[bool, bool]]) -> dict[str, set[str]]:
    before = {part_id for part_id, (was, _) in outcomes.items() if was}
    after = {part_id for part_id, (_, now) in outcomes.items() if now}
    return {
        "all": set(outcomes),
        "before": before,
        "after": after,
        "gained": after - before,
        "lost": before - after,
        "retained": before & after,
        "still_failing": set(outcomes) - before - after,
    }


def flagged_ids(
    rows: list[dict[str, str]], id_col: str, col: str, lit: str
) -> set[str]:
    return {row[id_col] for row in rows if row[col] == lit}


def pairwise_overlaps(pools: dict[str, set[str]]) -> dict[tuple[str, str], int]:
    names = list(pools)
    counts: dict[tuple[str, str], int] = {}
    for i, left in enumerate(names):
        for right in names[i + 1 :]:
            counts[(left, right)] = len(pools[left] & pools[right])
    return counts


class CheckLog:
    FIELDS = [
        "check_id",
        "category",
        "source",
        "description",
        "expected",
        "observed",
        "result",
    ]

    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def expect(
        self, category: str, source: str, description: str, expected, observed
    ) -> None:
        exp, obs = str(expected), str(observed)
        self.rows.append(
            {
                "check_id": f"C{len(self.rows) + 1:03d}",
                "category": category,
                "source": source,
                "description": description,
                "expected": exp,
                "observed": obs,
                "result": "MATCH" if exp == obs else "MISMATCH",
            }
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUT_DEFAULT)
    parser.add_argument("--check", action="store_true", help="verify the committed CSV")
    args = parser.parse_args()

    log = CheckLog()
    expect = log.expect

    parts125 = read_rows("dyn-125-dev-parts.csv")
    summ125 = {row["row"]: row for row in read_rows("dyn-125-dev-summary.csv")}
    anchor_row = {row["sha256"]: row for row in parts125}
    anchor_exact = {
        pid for pid, row in anchor_row.items() if row["status"] == "exact_ok"
    }
    baseline_exact = len(anchor_exact)
    refused_causes = Counter(
        row["primary_cause"] for row in parts125 if row["status"] == "emitter_refused"
    )
    populations = {
        cause: refused_causes[cause]
        for cause in ("no-closed-shell", "edge-spline-exceeded", "unfitted-faces")
    }

    src125 = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    expect(
        "baseline",
        src125,
        "denominator (summary)",
        summ125["all_dev_parts"]["denominator"],
        len(parts125),
    )
    expect(
        "baseline",
        src125,
        "exact_ok from status column (summary)",
        summ125["all_dev_parts"]["exact_ok"],
        baseline_exact,
    )
    expect(
        "baseline",
        "dyn-125-dev-parts.csv",
        "unique part ids equal row count",
        len(parts125),
        len(anchor_row),
    )
    expect(
        "baseline_join_dyn764",
        "dyn-125-dev-parts.csv",
        "baseline exact_ok (dyn-764 claimed)",
        CLAIMED_764["baseline_exact"],
        baseline_exact,
    )
    expect(
        "baseline_join_dyn764",
        "dyn-125-dev-parts.csv",
        "total parts (dyn-764 claimed)",
        CLAIMED_764["total_parts"],
        len(parts125),
    )
    for label, cause, claimed in (
        ("no-closed-shell", "no-closed-shell", CLAIMED_764["pop_no_closed_shell"]),
        (
            "edge-spline-exceeded",
            "edge-spline-exceeded",
            CLAIMED_764["pop_edge_spline"],
        ),
        ("unfitted-faces", "unfitted-faces", CLAIMED_764["pop_unfitted"]),
    ):
        expect(
            "dyn125_population_join_dyn764",
            "dyn-125-dev-parts.csv",
            f"dyn-125 emitter_refused population {label} (dyn-764 claimed)",
            claimed,
            populations[cause],
        )

    causal_map: dict[str, set[str]] = {}
    anchored_map: dict[str, set[str]] = {}
    cohort_map: dict[str, set[str]] = {}

    # dyn-126
    rows126 = read_rows("dyn-126-sample-parts.csv")
    cohort126 = [r for r in rows126 if r["population"] == "cohort_no_closed_shell"]
    reg126 = [r for r in rows126 if r["population"] == "regression_exact_ok"]
    summ126 = {r["population"]: r for r in read_rows("dyn-126-summary.csv")}
    out126 = outcome_map(cohort126, "sha256", "before_status", "after_status")
    sets126 = classify(out126)
    anch126 = sets126["after"] - anchor_exact
    gain126 = sets126["gained"]
    causal_map["dyn126"] = gain126
    anchored_map["dyn126"] = anch126
    cohort_map["dyn126"] = sets126["all"]
    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    for description, field, observed in (
        ("measured rows (summary)", "sample_size", len(cohort126)),
        (
            "before exact_ok from status columns (summary)",
            "before_exact",
            len(sets126["before"]),
        ),
        (
            "after exact_ok from status columns (summary)",
            "after_exact",
            len(sets126["after"]),
        ),
        ("causal gained set size (summary)", "gained_exact", len(gain126)),
        (
            "retained exact from status columns (summary)",
            "retained_exact",
            len(sets126["retained"]),
        ),
        ("causal lost set size (summary)", "lost_exact", len(sets126["lost"])),
        (
            "still failing from after_status (summary)",
            "still_failing",
            len(sets126["still_failing"]),
        ),
    ):
        expect(
            "dyn126_summary_join",
            src126,
            description,
            summ126["cohort_no_closed_shell"][field],
            observed,
        )
    expect(
        "dyn126_flag_join",
        src126,
        "causal gained set equals outcome=gained_exact set (symmetric difference)",
        0,
        len(flagged_ids(cohort126, "sha256", "outcome", "gained_exact") ^ gain126),
    )
    for description, claimed, observed in (
        ("causal gained (dyn-764 claimed)", CLAIMED_764["causal"][0], len(gain126)),
        ("anchored gained (dyn-764 claimed)", CLAIMED_764["anchored"][0], len(anch126)),
        (
            "anchored minus causal (intervening retained, dyn-764 claimed)",
            CLAIMED_764["diffs"][0],
            len(anch126) - len(gain126),
        ),
    ):
        expect("dyn126_join_dyn764", src126, description, claimed, observed)
    expect(
        "dyn126_anchor",
        "dyn-125-dev-parts.csv",
        "causal gains already exact_ok in dyn-125 anchor (must be 0)",
        0,
        len(gain126 & anchor_exact),
    )
    expect(
        "dyn126_anchor",
        src126,
        "cohort ids absent from dyn-125 parts file (must be 0)",
        0,
        len(sets126["all"] - set(anchor_row)),
    )
    expect(
        "dyn126_anchor",
        "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "cohort anchor primary_cause mismatches (must be 0)",
        0,
        sum(
            1
            for r in cohort126
            if anchor_row[r["sha256"]]["primary_cause"] != "no-closed-shell"
        ),
    )
    reg126_sets = classify(
        outcome_map(reg126, "sha256", "before_status", "after_status")
    )
    expect(
        "dyn126_regression",
        src126,
        "regression measured rows (summary)",
        summ126["regression_exact_ok"]["sample_size"],
        len(reg126),
    )
    expect(
        "dyn126_regression",
        src126,
        "regression lost set size (summary)",
        summ126["regression_exact_ok"]["lost_exact"],
        len(reg126_sets["lost"]),
    )
    expect(
        "dyn126_regression_join_dyn764",
        "dyn-126-sample-parts.csv",
        "regression lost (dyn-764 claimed)",
        CLAIMED_764["reg126_lost"],
        len(reg126_sets["lost"]),
    )
    expect(
        "dyn126_remainder_join_dyn764",
        "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "unmeasured remainder of no-closed-shell population (dyn-764 claimed)",
        CLAIMED_764["remainder126"],
        populations["no-closed-shell"] - len(cohort126),
    )

    # dyn-128 phase 2
    rows128 = read_rows("dyn-128-phase2-cohort.csv")
    reg128 = read_rows("dyn-128-phase2-regression.csv")
    summ128 = metric_map("dyn-128-phase2-summary.csv")
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    out128 = outcome_map(rows128, "sha256", "same_base_before_status", "after_status")
    out128_d1 = outcome_map(
        rows128, "sha256", "same_base_before_status", "d1_only_status"
    )
    sets128 = classify(out128)
    sets128_d1 = classify(out128_d1)
    anch128 = sets128["after"] - anchor_exact
    gain128 = sets128["gained"]
    causal_map["dyn128p2"] = gain128
    anchored_map["dyn128p2"] = anch128
    cohort_map["dyn128p2"] = sets128["all"]
    for description, field, observed in (
        ("measured rows (summary)", "cohort_parts", len(rows128)),
        (
            "before exact_ok from status columns (summary)",
            "same_base_before_exact_ok",
            len(sets128["before"]),
        ),
        (
            "after exact_ok from status columns (summary)",
            "after_exact_ok",
            len(sets128["after"]),
        ),
        ("causal gained set size (summary)", "gained_vs_same_base", len(gain128)),
        ("causal lost set size (summary)", "lost_vs_same_base", len(sets128["lost"])),
    ):
        expect("dyn128p2_summary_join", src128, description, summ128[field], observed)
    expect(
        "dyn128p2_flag_join",
        src128,
        "causal gained set equals gained_vs_same_base flag set (symmetric difference)",
        0,
        len(flagged_ids(rows128, "sha256", "gained_vs_same_base", "1") ^ gain128),
    )
    for description, claimed, observed in (
        ("causal gained (dyn-764 claimed)", CLAIMED_764["causal"][1], len(gain128)),
        ("anchored gained (dyn-764 claimed)", CLAIMED_764["anchored"][1], len(anch128)),
        (
            "anchored minus causal (intervening retained, dyn-764 claimed)",
            CLAIMED_764["diffs"][1],
            len(anch128) - len(gain128),
        ),
    ):
        expect("dyn128p2_join_dyn764", src128, description, claimed, observed)
    expect(
        "dyn128p2_anchor",
        "dyn-125-dev-parts.csv",
        "causal gains already exact_ok in dyn-125 anchor (must be 0)",
        0,
        len(gain128 & anchor_exact),
    )
    expect(
        "dyn128p2_anchor",
        src128,
        "cohort ids absent from dyn-125 parts file (must be 0)",
        0,
        len(sets128["all"] - set(anchor_row)),
    )
    expect(
        "dyn128p2_summary_join",
        src128,
        "anchored gained set size (summary)",
        summ128["gained_vs_dyn125"],
        len(anch128),
    )
    expect(
        "dyn128p2_summary_join",
        src128,
        "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
        0,
        len(flagged_ids(rows128, "sha256", "gained_vs_dyn125", "1") ^ anch128),
    )
    expect(
        "dyn128p2_summary_join",
        src128,
        "anchor exact_ok rows in cohort (summary)",
        summ128["dyn125_before_exact_ok"],
        len(sets128["all"] & anchor_exact),
    )
    expect(
        "dyn128p2_summary_join",
        "dyn-128-phase2-cohort.csv",
        "cohort dyn125_status mismatches vs anchor file (must be 0)",
        0,
        sum(
            1
            for r in rows128
            if r["dyn125_status"] != anchor_row[r["sha256"]]["status"]
        ),
    )
    for description, field, observed in (
        (
            "D1-only exact_ok from d1_only_status (summary)",
            "d1_only_exact_ok",
            len(sets128_d1["before"] | sets128_d1["after"]),
        ),
        (
            "D1 causal gained from status columns (summary)",
            "gained_d1_vs_same_base",
            len(sets128_d1["gained"]),
        ),
        (
            "D2 gained over D1 from status columns (summary)",
            "gained_d2_over_d1",
            len(sets128["after"] - sets128_d1["after"]),
        ),
        (
            "D1 lost from status columns (summary)",
            "lost_d1_vs_same_base",
            len(sets128_d1["lost"]),
        ),
        (
            "D2 lost from status columns (summary)",
            "lost_d2_over_d1",
            len(sets128_d1["after"] - sets128["after"]),
        ),
    ):
        expect("dyn128p2_summary_join", src128, description, summ128[field], observed)
    reg128_sets = classify(
        outcome_map(reg128, "sha256", "dyn125_status", "after_status")
    )
    src128_reg = "dyn-128-phase2-summary.csv;dyn-128-phase2-regression.csv"
    expect(
        "dyn128p2_regression",
        src128_reg,
        "regression measured rows (summary)",
        summ128["regression_sample_parts"],
        len(reg128),
    )
    expect(
        "dyn128p2_regression",
        src128_reg,
        "regression lost from after_status (summary)",
        summ128["regression_lost"],
        len(reg128_sets["lost"]),
    )
    expect(
        "dyn128p2_regression",
        src128_reg,
        "regression retained flag count (summary)",
        summ128["regression_retained"],
        len(flagged_ids(reg128, "sha256", "retained", "1")),
    )
    expect(
        "dyn128p2_regression",
        "dyn-128-phase2-regression.csv",
        "regression retained-flag mismatches vs after_status (must be 0)",
        0,
        len(flagged_ids(reg128, "sha256", "retained", "1") ^ reg128_sets["retained"]),
    )

    # dyn-131 phase 2
    rows131 = read_rows("dyn-131-phase2-parts.csv")
    reg131 = read_rows("dyn-131-phase2-regression.csv")
    summ131 = metric_map("dyn-131-phase2-summary.csv")
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    out131 = outcome_map(rows131, "sha256", "same_base_before_status", "after_status")
    sets131 = classify(out131)
    anch131 = sets131["after"] - anchor_exact
    gain131 = sets131["gained"]
    causal_map["dyn131p2"] = gain131
    anchored_map["dyn131p2"] = anch131
    cohort_map["dyn131p2"] = sets131["all"]
    for description, field, observed in (
        ("measured rows (summary)", "target_parts", len(rows131)),
        (
            "before exact_ok from status columns (summary)",
            "same_base_before_exact_ok",
            len(sets131["before"]),
        ),
        (
            "after exact_ok from status columns (summary)",
            "after_exact_ok",
            len(sets131["after"]),
        ),
        ("causal gained set size (summary)", "gained_vs_same_base", len(gain131)),
        ("causal lost set size (summary)", "lost_vs_same_base", len(sets131["lost"])),
    ):
        expect("dyn131p2_summary_join", src131, description, summ131[field], observed)
    expect(
        "dyn131p2_flag_join",
        src131,
        "causal gained set equals gained_vs_same_base flag set (symmetric difference)",
        0,
        len(flagged_ids(rows131, "sha256", "gained_vs_same_base", "1") ^ gain131),
    )
    for description, claimed, observed in (
        ("causal gained (dyn-764 claimed)", CLAIMED_764["causal"][2], len(gain131)),
        ("anchored gained (dyn-764 claimed)", CLAIMED_764["anchored"][2], len(anch131)),
        (
            "anchored minus causal (intervening retained, dyn-764 claimed)",
            CLAIMED_764["diffs"][2],
            len(anch131) - len(gain131),
        ),
    ):
        expect("dyn131p2_join_dyn764", src131, description, claimed, observed)
    expect(
        "dyn131p2_anchor",
        "dyn-125-dev-parts.csv",
        "causal gains already exact_ok in dyn-125 anchor (must be 0)",
        0,
        len(gain131 & anchor_exact),
    )
    expect(
        "dyn131p2_anchor",
        src131,
        "cohort ids absent from dyn-125 parts file (must be 0)",
        0,
        len(sets131["all"] - set(anchor_row)),
    )
    expect(
        "dyn131p2_summary_join",
        src131,
        "anchored gained set size (summary)",
        summ131["gained_vs_dyn125"],
        len(anch131),
    )
    expect(
        "dyn131p2_summary_join",
        src131,
        "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
        0,
        len(flagged_ids(rows131, "sha256", "gained_vs_dyn125", "1") ^ anch131),
    )
    expect(
        "dyn131p2_anchor",
        "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "targets whose anchor status is validation_failed (derived)",
        len(rows131),
        sum(
            1
            for r in rows131
            if anchor_row[r["sha256"]]["status"] == "validation_failed"
        ),
    )
    expect(
        "dyn131p2_anchor",
        "dyn-125-dev-parts.csv;dyn-131-phase2-parts.csv",
        "cohort dyn125_status mismatches vs anchor file (must be 0)",
        0,
        sum(
            1
            for r in rows131
            if r["dyn125_status"] != anchor_row[r["sha256"]]["status"]
        ),
    )
    kernel = flagged_ids(rows131, "sha256", "subcluster", "rule3-valid-kernel-invalid")
    open_shell = flagged_ids(rows131, "sha256", "subcluster", "open-shell-3-free-edges")
    for description, field, observed in (
        (
            "kernel-invalid targets from subcluster (summary)",
            "target_kernel_invalid",
            len(kernel),
        ),
        (
            "open-shell targets from subcluster (summary)",
            "target_open_shell",
            len(open_shell),
        ),
        (
            "kernel-invalid causal gains (summary)",
            "gained_kernel_invalid",
            len(gain131 & kernel),
        ),
        (
            "open-shell causal gains (summary)",
            "gained_open_shell",
            len(gain131 & open_shell),
        ),
    ):
        expect("dyn131p2_summary_join", src131, description, summ131[field], observed)
    reg131_sets = classify(
        outcome_map(reg131, "sha256", "dyn125_status", "after_status")
    )
    src131_reg = "dyn-131-phase2-summary.csv;dyn-131-phase2-regression.csv"
    expect(
        "dyn131p2_regression",
        src131_reg,
        "regression measured rows (summary)",
        summ131["regression_sample_parts"],
        len(reg131),
    )
    expect(
        "dyn131p2_regression",
        src131_reg,
        "regression lost from after_status (summary)",
        summ131["regression_lost"],
        len(reg131_sets["lost"]),
    )
    expect(
        "dyn131p2_regression",
        src131_reg,
        "regression retained flag count (summary)",
        summ131["regression_retained"],
        len(flagged_ids(reg131, "sha256", "retained", "1")),
    )
    expect(
        "dyn131p2_regression",
        "dyn-131-phase2-regression.csv",
        "regression retained-flag mismatches vs after_status (must be 0)",
        0,
        len(flagged_ids(reg131, "sha256", "retained", "1") ^ reg131_sets["retained"]),
    )

    # dyn-134 phase 2
    rows134 = read_rows("dyn-134-phase2-cohort.csv")
    reg134 = read_rows("dyn-134-phase2-regression.csv")
    summ134 = metric_map("dyn-134-phase2-summary.csv")
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    out134 = outcome_map(rows134, "part_id", "before_status", "after_status")
    sets134 = classify(out134)
    anch134 = sets134["after"] - anchor_exact
    gain134 = sets134["gained"]
    causal_map["dyn134p2"] = gain134
    anchored_map["dyn134p2"] = anch134
    cohort_map["dyn134p2"] = sets134["all"]
    for description, field, observed in (
        ("measured rows (summary)", "cohort_sample_parts", len(rows134)),
        (
            "before exact_ok from status columns (summary)",
            "cohort_before_exact",
            len(sets134["before"]),
        ),
        (
            "after exact_ok from status columns (summary)",
            "cohort_after_exact",
            len(sets134["after"]),
        ),
        ("causal gained set size (summary)", "cohort_gained_exact", len(gain134)),
        ("causal lost set size (summary)", "cohort_lost_exact", len(sets134["lost"])),
    ):
        expect("dyn134p2_summary_join", src134, description, summ134[field], observed)
    expect(
        "dyn134p2_flag_join",
        src134,
        "causal gained set equals movement=gained set (symmetric difference)",
        0,
        len(flagged_ids(rows134, "part_id", "movement", "gained") ^ gain134),
    )
    for description, claimed, observed in (
        ("causal gained (dyn-764 claimed)", CLAIMED_764["causal"][3], len(gain134)),
        ("anchored gained (dyn-764 claimed)", CLAIMED_764["anchored"][3], len(anch134)),
        (
            "anchored minus causal (intervening retained, dyn-764 claimed)",
            CLAIMED_764["diffs"][3],
            len(anch134) - len(gain134),
        ),
    ):
        expect("dyn134p2_join_dyn764", src134, description, claimed, observed)
    expect(
        "dyn134p2_anchor",
        "dyn-125-dev-parts.csv",
        "causal gains already exact_ok in dyn-125 anchor (must be 0)",
        0,
        len(gain134 & anchor_exact),
    )
    expect(
        "dyn134p2_anchor",
        src134,
        "cohort ids absent from dyn-125 parts file (must be 0)",
        0,
        len(sets134["all"] - set(anchor_row)),
    )
    for description, field, observed in (
        (
            "retained exact from status columns (summary)",
            "cohort_retained_exact",
            len(sets134["retained"]),
        ),
        (
            "still refused from after_status (summary)",
            "cohort_still_refused",
            len(sets134["still_failing"]),
        ),
        (
            "fit-complete rows from fit_complete column (summary)",
            "cohort_fit_complete",
            len(flagged_ids(rows134, "part_id", "fit_complete", "1")),
        ),
        (
            "after rows still at unfitted-faces (summary)",
            "cohort_after_unfitted_faces",
            sum(1 for r in rows134 if r["after_cause"] == "unfitted-faces"),
        ),
        (
            "after timeout rows from after_cause (summary)",
            "cohort_after_timeouts",
            sum(1 for r in rows134 if r["after_cause"].startswith("timeout")),
        ),
    ):
        expect("dyn134p2_summary_join", src134, description, summ134[field], observed)
    expect(
        "dyn134p2_anchor",
        "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "cohort dyn125_cause mismatches vs anchor file (must be 0)",
        0,
        sum(
            1
            for r in rows134
            if r["dyn125_cause"] != anchor_row[r["part_id"]]["primary_cause"]
        ),
    )
    expect(
        "dyn134p2_anchor_join_dyn764",
        "dyn-134-phase2-cohort.csv",
        "cohort rows with before_cause edge-spline-exceeded (dyn-764 claimed)",
        CLAIMED_764["edge_cause_in_134"],
        sum(1 for r in rows134 if r["before_cause"] == "edge-spline-exceeded"),
    )
    expect(
        "dyn134p2_anchor_join_dyn764",
        "dyn-134-phase2-cohort.csv",
        "causal gains with census_band no_closed_shell (dyn-764 claimed)",
        CLAIMED_764["band_gain_134"],
        sum(
            1
            for r in rows134
            if r["census_band"] == "no_closed_shell" and r["part_id"] in gain134
        ),
    )
    reg134_sets = classify(
        outcome_map(reg134, "part_id", "before_status", "after_status")
    )
    src134_reg = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    for description, field, observed in (
        ("regression measured rows (summary)", "regression_sample_parts", len(reg134)),
        (
            "regression lost set size (summary)",
            "regression_lost",
            len(reg134_sets["lost"]),
        ),
        (
            "regression before exact_ok (summary)",
            "regression_before_exact",
            len(reg134_sets["before"]),
        ),
        (
            "regression after exact_ok (summary)",
            "regression_after_exact",
            len(reg134_sets["after"]),
        ),
        (
            "regression retained set size (summary)",
            "regression_retained",
            len(reg134_sets["retained"]),
        ),
    ):
        expect("dyn134p2_regression", src134_reg, description, summ134[field], observed)
    expect(
        "dyn134p2_remainder_join_dyn764",
        "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "unmeasured remainder of unfitted-faces population (dyn-764 claimed)",
        CLAIMED_764["remainder134"],
        populations["unfitted-faces"] - len(rows134),
    )

    overlap_src = (
        "re-derived id maps from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    )
    for category, pools in (
        ("overlap_causal", causal_map),
        ("overlap_anchored", anchored_map),
        ("overlap_cohort", cohort_map),
    ):
        label = category.removeprefix("overlap_")
        for (left, right), count in pairwise_overlaps(pools).items():
            expect(
                category,
                overlap_src,
                f"{label} overlap {left} x {right} (dyn-764 claimed)",
                CLAIMED_764["overlap"],
                count,
            )

    causal_lists = [causal_map[t] for t in TICKETS]
    anchored_lists = [anchored_map[t] for t in TICKETS]
    causal_union = set().union(*causal_lists)
    anchored_union = set().union(*anchored_lists)
    causal_sum = sum(len(ids) for ids in causal_lists)
    anchored_sum = sum(len(ids) for ids in anchored_lists)
    causal_total = baseline_exact + causal_sum
    anchored_total = baseline_exact + anchored_sum
    total_src = "dyn-125-dev-parts.csv;re-derived gain sets of the four tickets"
    expect(
        "total_join_dyn764",
        total_src,
        "causal ids are disjoint across tickets (union equals sum)",
        causal_sum,
        len(causal_union),
    )
    expect(
        "total_join_dyn764",
        total_src,
        "anchored ids are disjoint across tickets (union equals sum)",
        anchored_sum,
        len(anchored_union),
    )
    expect(
        "total_join_dyn764",
        total_src,
        "causal total baseline plus gains (dyn-764 claimed)",
        CLAIMED_764["causal_total"],
        causal_total,
    )
    expect(
        "total_join_dyn764",
        total_src,
        "anchored total baseline plus gains (dyn-764 claimed)",
        CLAIMED_764["anchored_total"],
        anchored_total,
    )
    expect(
        "total_join_dyn764",
        total_src,
        "intervening between anchors (anchored minus causal, dyn-764 claimed)",
        CLAIMED_764["interval_diff"],
        anchored_sum - causal_sum,
    )
    expect(
        "total_join_dyn764",
        total_src,
        "reconciliation interval (dyn-764 claimed)",
        CLAIMED_764["interval"],
        f"[{causal_total}, {anchored_total}]",
    )
    expect(
        "total",
        total_src,
        "causal gains already exact in anchor (must be 0)",
        0,
        len(causal_union & anchor_exact),
    )
    expect(
        "total",
        total_src,
        "anchored gains already exact in anchor (must be 0)",
        0,
        len(anchored_union & anchor_exact),
    )

    matches = sum(1 for row in log.rows if row["result"] == "MATCH")
    print(
        f"checks={len(log.rows)} matches={matches} mismatches={len(log.rows) - matches}"
    )
    print(
        f"baseline {baseline_exact}/{len(parts125)}; causal {[len(x) for x in causal_lists]} "
        f"sum {causal_sum}; anchored {[len(x) for x in anchored_lists]} sum {anchored_sum}; "
        f"interval [{causal_total}, {anchored_total}] (accounting spread, not a rerun)"
    )
    if args.check:
        with args.out.open(newline="", encoding="utf-8") as handle:
            committed = list(csv.DictReader(handle))
        if committed != log.rows:
            raise SystemExit("committed checks CSV differs from regenerated rows")
        return 0 if matches == len(log.rows) else 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CheckLog.FIELDS)
        writer.writeheader()
        writer.writerows(log.rows)
    return 0 if matches == len(log.rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
