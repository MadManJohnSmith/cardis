"""Independent recount of dyn-747 from id -> (before, after) maps.

Each part gets a 2-bit mask (bit 0 = exact before, bit 1 = exact
after); transition counts are tallies over mask values. Cross-ticket
overlaps use a per-id ticket bitmask (one bit per ticket). The
published dyn-747 figures appear only as the expected side of the
*_join_dyn747 checks (CLAIMED_747) and never feed a derivation.
No dyn-747 artifact is read at runtime. CSV-only, no corpus run.
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
OUT_DEFAULT = DATA / "dyn-764-dyn747-recount-checks.csv"

CLAIMED_747 = {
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


def mask_tally(
    rows: list[dict[str, str]], id_col: str, before_col: str, after_col: str
) -> dict[str, int]:
    tally: dict[str, int] = {}
    for row in rows:
        part_id = row[id_col]
        if part_id in tally:
            raise ValueError(f"duplicate id {part_id} in {id_col}")
        mask = (1 if row[before_col] == "exact_ok" else 0) | (
            2 if row[after_col] == "exact_ok" else 0
        )
        tally[part_id] = mask
    return tally


def transition_counts(tally: dict[str, int]) -> Counter[int]:
    return Counter(tally.values())


def ids_with_mask(tally: dict[str, int], wanted: int) -> list[str]:
    return [part_id for part_id, mask in tally.items() if mask == wanted]


def anchored_ids(tally: dict[str, int], anchor_exact: dict[str, bool]) -> list[str]:
    return [
        part_id
        for part_id, mask in tally.items()
        if mask & 2 and not anchor_exact.get(part_id, False)
    ]


def flag_mismatches(
    tally: dict[str, int], rows: list[dict[str, str]], id_col: str, pred
) -> int:
    flagged = {row[id_col]: bool(pred(row)) for row in rows}
    return sum(1 for part_id, mask in tally.items() if (mask == 2) != flagged[part_id])


def anchored_flag_mismatches(
    tally: dict[str, int],
    rows: list[dict[str, str]],
    id_col: str,
    anchor_exact: dict[str, bool],
    pred,
) -> int:
    flagged = {row[id_col]: bool(pred(row)) for row in rows}
    return sum(
        1
        for part_id, mask in tally.items()
        if bool(mask & 2 and not anchor_exact.get(part_id, False)) != flagged[part_id]
    )


def ticket_bitmask(id_lists: list[list[str]]) -> dict[str, int]:
    combined: dict[str, int] = {}
    for bit, ids in enumerate(id_lists):
        for part_id in ids:
            combined[part_id] = combined.get(part_id, 0) | (1 << bit)
    return combined


def pair_overlap_counts(combined: dict[str, int]) -> dict[tuple[int, int], int]:
    counts: dict[tuple[int, int], int] = {}
    for i in range(len(TICKETS)):
        for j in range(i + 1, len(TICKETS)):
            counts[(i, j)] = sum(
                1 for mask in combined.values() if mask & (1 << i) and mask & (1 << j)
            )
    return counts


class Log:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def record(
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

    log = Log()
    rec = log.record

    parts125 = read_rows("dyn-125-dev-parts.csv")
    summ125 = {row["row"]: row for row in read_rows("dyn-125-dev-summary.csv")}
    anchor_row = {row["sha256"]: row for row in parts125}
    anchor_exact = {pid: row["status"] == "exact_ok" for pid, row in anchor_row.items()}
    baseline_exact = sum(1 for row in parts125 if row["status"] == "exact_ok")
    populations = {
        cause: sum(
            1
            for row in parts125
            if row["status"] == "emitter_refused" and row["primary_cause"] == cause
        )
        for cause in ("no-closed-shell", "edge-spline-exceeded", "unfitted-faces")
    }

    src125 = "dyn-125-dev-summary.csv;dyn-125-dev-parts.csv"
    rec(
        "baseline",
        src125,
        "denominator (summary)",
        summ125["all_dev_parts"]["denominator"],
        len(parts125),
    )
    rec(
        "baseline",
        src125,
        "exact_ok count from status column (summary)",
        summ125["all_dev_parts"]["exact_ok"],
        baseline_exact,
    )
    rec(
        "baseline",
        "dyn-125-dev-parts.csv",
        "unique part ids equal row count",
        len(parts125),
        len(anchor_row),
    )
    rec(
        "baseline_join_dyn747",
        "dyn-125-dev-parts.csv",
        "baseline exact_ok (dyn-747 claimed)",
        CLAIMED_747["baseline_exact"],
        baseline_exact,
    )
    rec(
        "baseline_join_dyn747",
        "dyn-125-dev-parts.csv",
        "total parts (dyn-747 claimed)",
        CLAIMED_747["total_parts"],
        len(parts125),
    )
    rec(
        "dyn125_population_join_dyn747",
        "dyn-125-dev-parts.csv",
        "dyn-125 emitter_refused population no-closed-shell (dyn-747 claimed)",
        CLAIMED_747["pop_no_closed_shell"],
        populations["no-closed-shell"],
    )
    rec(
        "dyn125_population_join_dyn747",
        "dyn-125-dev-parts.csv",
        "dyn-125 emitter_refused population edge-spline-exceeded (dyn-747 claimed)",
        CLAIMED_747["pop_edge_spline"],
        populations["edge-spline-exceeded"],
    )
    rec(
        "dyn125_population_join_dyn747",
        "dyn-125-dev-parts.csv",
        "dyn-125 emitter_refused population unfitted-faces (dyn-747 claimed)",
        CLAIMED_747["pop_unfitted"],
        populations["unfitted-faces"],
    )

    tallies: dict[str, dict[str, int]] = {}
    anchored_map: dict[str, list[str]] = {}
    causal_map: dict[str, list[str]] = {}
    cohort_map: dict[str, list[str]] = {}

    # dyn-126
    rows126_all = read_rows("dyn-126-sample-parts.csv")
    cohort126 = [r for r in rows126_all if r["population"] == "cohort_no_closed_shell"]
    slice126 = [r for r in rows126_all if r["population"] == "regression_exact_ok"]
    summ126 = {row["population"]: row for row in read_rows("dyn-126-summary.csv")}[
        "cohort_no_closed_shell"
    ]
    summ126_reg = {row["population"]: row for row in read_rows("dyn-126-summary.csv")}[
        "regression_exact_ok"
    ]
    src126 = "dyn-126-summary.csv;dyn-126-sample-parts.csv"
    tally126 = mask_tally(cohort126, "sha256", "before_status", "after_status")
    cnt126 = transition_counts(tally126)
    anch126 = anchored_ids(tally126, anchor_exact)
    gain126 = ids_with_mask(tally126, 2)
    tallies["dyn126"], causal_map["dyn126"] = tally126, gain126
    anchored_map["dyn126"], cohort_map["dyn126"] = anch126, list(tally126)
    rec(
        "dyn126_summary_join",
        src126,
        "measured rows (summary)",
        summ126["sample_size"],
        len(cohort126),
    )
    rec(
        "dyn126_summary_join",
        src126,
        "before exact_ok from status columns (summary)",
        summ126["before_exact"],
        cnt126[1] + cnt126[3],
    )
    rec(
        "dyn126_summary_join",
        src126,
        "after exact_ok from status columns (summary)",
        summ126["after_exact"],
        cnt126[2] + cnt126[3],
    )
    rec(
        "dyn126_summary_join",
        src126,
        "causal gained set size (summary)",
        summ126["gained_exact"],
        cnt126[2],
    )
    rec(
        "dyn126_summary_join",
        src126,
        "causal lost set size (summary)",
        summ126["lost_exact"],
        cnt126[1],
    )
    rec(
        "dyn126_flag_join",
        src126,
        "causal gained set equals flagged set (symmetric difference)",
        0,
        flag_mismatches(
            tally126, cohort126, "sha256", lambda r: r["outcome"] == "gained_exact"
        ),
    )
    rec(
        "dyn126_join_dyn747",
        src126,
        "causal gained (dyn-747 claimed)",
        CLAIMED_747["causal"][0],
        len(gain126),
    )
    rec(
        "dyn126_join_dyn747",
        src126,
        "anchored gained (dyn-747 claimed)",
        CLAIMED_747["anchored"][0],
        len(anch126),
    )
    rec(
        "dyn126_join_dyn747",
        src126,
        "anchored minus causal (intervening retained, dyn-747 claimed)",
        CLAIMED_747["diffs"][0],
        len(anch126) - len(gain126),
    )
    rec(
        "dyn126_anchor",
        "dyn-125-dev-parts.csv",
        "causal gains already exact_ok in dyn-125 anchor (must be 0)",
        0,
        sum(1 for pid in gain126 if anchor_exact.get(pid, False)),
    )
    rec(
        "dyn126_anchor",
        src126,
        "cohort ids absent from dyn-125 parts file (must be 0)",
        0,
        sum(1 for pid in tally126 if pid not in anchor_row),
    )
    rec(
        "dyn126_summary_join",
        src126,
        "retained exact from status columns (summary)",
        summ126["retained_exact"],
        cnt126[3],
    )
    rec(
        "dyn126_summary_join",
        src126,
        "still failing from after_status (summary)",
        summ126["still_failing"],
        cnt126[0],
    )
    rec(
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
    tally126_reg = mask_tally(slice126, "sha256", "before_status", "after_status")
    cnt126_reg = transition_counts(tally126_reg)
    rec(
        "dyn126_regression",
        src126,
        "regression measured rows (summary)",
        summ126_reg["sample_size"],
        len(slice126),
    )
    rec(
        "dyn126_regression",
        src126,
        "regression lost set size (summary)",
        summ126_reg["lost_exact"],
        cnt126_reg[1],
    )
    rec(
        "dyn126_regression_join_dyn747",
        "dyn-126-sample-parts.csv",
        "regression lost (dyn-747 claimed)",
        CLAIMED_747["reg126_lost"],
        cnt126_reg[1],
    )
    rec(
        "dyn126_remainder_join_dyn747",
        "dyn-125-dev-parts.csv;dyn-126-sample-parts.csv",
        "unmeasured remainder of no-closed-shell population (dyn-747 claimed)",
        CLAIMED_747["remainder126"],
        populations["no-closed-shell"] - len(cohort126),
    )

    # dyn-128 phase 2
    rows128 = read_rows("dyn-128-phase2-cohort.csv")
    reg128 = read_rows("dyn-128-phase2-regression.csv")
    summ128 = metric_map("dyn-128-phase2-summary.csv")
    src128 = "dyn-128-phase2-summary.csv;dyn-128-phase2-cohort.csv"
    tally128 = mask_tally(rows128, "sha256", "same_base_before_status", "after_status")
    tally128_d1 = mask_tally(
        rows128, "sha256", "same_base_before_status", "d1_only_status"
    )
    cnt128 = transition_counts(tally128)
    cnt128_d1 = transition_counts(tally128_d1)
    anch128 = anchored_ids(tally128, anchor_exact)
    gain128 = ids_with_mask(tally128, 2)
    tallies["dyn128p2"], causal_map["dyn128p2"] = tally128, gain128
    anchored_map["dyn128p2"], cohort_map["dyn128p2"] = anch128, list(tally128)
    d2_gained = sum(
        1
        for row in rows128
        if row["d1_only_status"] != "exact_ok" and row["after_status"] == "exact_ok"
    )
    d2_lost = sum(
        1
        for row in rows128
        if row["d1_only_status"] == "exact_ok" and row["after_status"] != "exact_ok"
    )
    rec(
        "dyn128p2_summary_join",
        src128,
        "measured rows (summary)",
        summ128["cohort_parts"],
        len(rows128),
    )
    rec(
        "dyn128p2_summary_join",
        src128,
        "before exact_ok from status columns (summary)",
        summ128["same_base_before_exact_ok"],
        cnt128[1] + cnt128[3],
    )
    rec(
        "dyn128p2_summary_join",
        src128,
        "after exact_ok from status columns (summary)",
        summ128["after_exact_ok"],
        cnt128[2] + cnt128[3],
    )
    rec(
        "dyn128p2_summary_join",
        src128,
        "causal gained set size (summary)",
        summ128["gained_vs_same_base"],
        cnt128[2],
    )
    rec(
        "dyn128p2_summary_join",
        src128,
        "causal lost set size (summary)",
        summ128["lost_vs_same_base"],
        cnt128[1],
    )
    rec(
        "dyn128p2_flag_join",
        src128,
        "causal gained set equals flagged set (symmetric difference)",
        0,
        flag_mismatches(
            tally128, rows128, "sha256", lambda r: r["gained_vs_same_base"] == "1"
        ),
    )
    rec(
        "dyn128p2_join_dyn747",
        src128,
        "causal gained (dyn-747 claimed)",
        CLAIMED_747["causal"][1],
        len(gain128),
    )
    rec(
        "dyn128p2_join_dyn747",
        src128,
        "anchored gained (dyn-747 claimed)",
        CLAIMED_747["anchored"][1],
        len(anch128),
    )
    rec(
        "dyn128p2_join_dyn747",
        src128,
        "anchored minus causal (intervening retained, dyn-747 claimed)",
        CLAIMED_747["diffs"][1],
        len(anch128) - len(gain128),
    )
    rec(
        "dyn128p2_anchor",
        "dyn-125-dev-parts.csv",
        "causal gains already exact_ok in dyn-125 anchor (must be 0)",
        0,
        sum(1 for pid in gain128 if anchor_exact.get(pid, False)),
    )
    rec(
        "dyn128p2_anchor",
        src128,
        "cohort ids absent from dyn-125 parts file (must be 0)",
        0,
        sum(1 for pid in tally128 if pid not in anchor_row),
    )
    rec(
        "dyn128p2_summary_join",
        src128,
        "anchored gained set size (summary)",
        summ128["gained_vs_dyn125"],
        len(anch128),
    )
    rec(
        "dyn128p2_summary_join",
        src128,
        "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
        0,
        anchored_flag_mismatches(
            tally128,
            rows128,
            "sha256",
            anchor_exact,
            lambda r: r["gained_vs_dyn125"] == "1",
        ),
    )
    rec(
        "dyn128p2_summary_join",
        src128,
        "anchor exact_ok rows in cohort (summary)",
        summ128["dyn125_before_exact_ok"],
        sum(1 for pid in tally128 if anchor_exact.get(pid, False)),
    )
    rec(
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
    rec(
        "dyn128p2_summary_join",
        src128,
        "D1-only exact_ok from d1_only_status (summary)",
        summ128["d1_only_exact_ok"],
        cnt128_d1[2] + cnt128_d1[3],
    )
    rec(
        "dyn128p2_summary_join",
        src128,
        "D1 causal gained from status columns (summary)",
        summ128["gained_d1_vs_same_base"],
        cnt128_d1[2],
    )
    rec(
        "dyn128p2_summary_join",
        src128,
        "D2 gained over D1 from status columns (summary)",
        summ128["gained_d2_over_d1"],
        d2_gained,
    )
    rec(
        "dyn128p2_summary_join",
        src128,
        "D1 lost from status columns (summary)",
        summ128["lost_d1_vs_same_base"],
        cnt128_d1[1],
    )
    rec(
        "dyn128p2_summary_join",
        src128,
        "D2 lost from status columns (summary)",
        summ128["lost_d2_over_d1"],
        d2_lost,
    )
    tally128_reg = mask_tally(reg128, "sha256", "dyn125_status", "after_status")
    cnt128_reg = transition_counts(tally128_reg)
    src128_reg = "dyn-128-phase2-summary.csv;dyn-128-phase2-regression.csv"
    rec(
        "dyn128p2_regression",
        src128_reg,
        "regression measured rows (summary)",
        summ128["regression_sample_parts"],
        len(reg128),
    )
    rec(
        "dyn128p2_regression",
        src128_reg,
        "regression lost from after_status (summary)",
        summ128["regression_lost"],
        cnt128_reg[1],
    )
    rec(
        "dyn128p2_regression",
        src128_reg,
        "regression retained flag count (summary)",
        summ128["regression_retained"],
        sum(1 for r in reg128 if r["retained"] == "1"),
    )
    rec(
        "dyn128p2_regression",
        "dyn-128-phase2-regression.csv",
        "regression retained-flag mismatches vs after_status (must be 0)",
        0,
        sum(
            1
            for r in reg128
            if (r["retained"] == "1") != (r["after_status"] == "exact_ok")
        ),
    )

    # dyn-131 phase 2
    rows131 = read_rows("dyn-131-phase2-parts.csv")
    reg131 = read_rows("dyn-131-phase2-regression.csv")
    summ131 = metric_map("dyn-131-phase2-summary.csv")
    src131 = "dyn-131-phase2-summary.csv;dyn-131-phase2-parts.csv"
    tally131 = mask_tally(rows131, "sha256", "same_base_before_status", "after_status")
    cnt131 = transition_counts(tally131)
    anch131 = anchored_ids(tally131, anchor_exact)
    gain131 = ids_with_mask(tally131, 2)
    tallies["dyn131p2"], causal_map["dyn131p2"] = tally131, gain131
    anchored_map["dyn131p2"], cohort_map["dyn131p2"] = anch131, list(tally131)
    rec(
        "dyn131p2_summary_join",
        src131,
        "measured rows (summary)",
        summ131["target_parts"],
        len(rows131),
    )
    rec(
        "dyn131p2_summary_join",
        src131,
        "before exact_ok from status columns (summary)",
        summ131["same_base_before_exact_ok"],
        cnt131[1] + cnt131[3],
    )
    rec(
        "dyn131p2_summary_join",
        src131,
        "after exact_ok from status columns (summary)",
        summ131["after_exact_ok"],
        cnt131[2] + cnt131[3],
    )
    rec(
        "dyn131p2_summary_join",
        src131,
        "causal gained set size (summary)",
        summ131["gained_vs_same_base"],
        cnt131[2],
    )
    rec(
        "dyn131p2_summary_join",
        src131,
        "causal lost set size (summary)",
        summ131["lost_vs_same_base"],
        cnt131[1],
    )
    rec(
        "dyn131p2_flag_join",
        src131,
        "causal gained set equals flagged set (symmetric difference)",
        0,
        flag_mismatches(
            tally131, rows131, "sha256", lambda r: r["gained_vs_same_base"] == "1"
        ),
    )
    rec(
        "dyn131p2_join_dyn747",
        src131,
        "causal gained (dyn-747 claimed)",
        CLAIMED_747["causal"][2],
        len(gain131),
    )
    rec(
        "dyn131p2_join_dyn747",
        src131,
        "anchored gained (dyn-747 claimed)",
        CLAIMED_747["anchored"][2],
        len(anch131),
    )
    rec(
        "dyn131p2_join_dyn747",
        src131,
        "anchored minus causal (intervening retained, dyn-747 claimed)",
        CLAIMED_747["diffs"][2],
        len(anch131) - len(gain131),
    )
    rec(
        "dyn131p2_anchor",
        "dyn-125-dev-parts.csv",
        "causal gains already exact_ok in dyn-125 anchor (must be 0)",
        0,
        sum(1 for pid in gain131 if anchor_exact.get(pid, False)),
    )
    rec(
        "dyn131p2_anchor",
        src131,
        "cohort ids absent from dyn-125 parts file (must be 0)",
        0,
        sum(1 for pid in tally131 if pid not in anchor_row),
    )
    rec(
        "dyn131p2_summary_join",
        src131,
        "anchored gained set size (summary)",
        summ131["gained_vs_dyn125"],
        len(anch131),
    )
    rec(
        "dyn131p2_summary_join",
        src131,
        "anchored set equals gained_vs_dyn125 flag set (symmetric difference)",
        0,
        anchored_flag_mismatches(
            tally131,
            rows131,
            "sha256",
            anchor_exact,
            lambda r: r["gained_vs_dyn125"] == "1",
        ),
    )
    rec(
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
    rec(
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
    rec(
        "dyn131p2_summary_join",
        src131,
        "kernel-invalid targets from subcluster (summary)",
        summ131["target_kernel_invalid"],
        sum(1 for r in rows131 if r["subcluster"] == "rule3-valid-kernel-invalid"),
    )
    rec(
        "dyn131p2_summary_join",
        src131,
        "open-shell targets from subcluster (summary)",
        summ131["target_open_shell"],
        sum(1 for r in rows131 if r["subcluster"] == "open-shell-3-free-edges"),
    )
    rec(
        "dyn131p2_summary_join",
        src131,
        "kernel-invalid causal gains (summary)",
        summ131["gained_kernel_invalid"],
        sum(
            1
            for r in rows131
            if r["subcluster"] == "rule3-valid-kernel-invalid"
            and tally131[r["sha256"]] == 2
        ),
    )
    rec(
        "dyn131p2_summary_join",
        src131,
        "open-shell causal gains (summary)",
        summ131["gained_open_shell"],
        sum(
            1
            for r in rows131
            if r["subcluster"] == "open-shell-3-free-edges"
            and tally131[r["sha256"]] == 2
        ),
    )
    tally131_reg = mask_tally(reg131, "sha256", "dyn125_status", "after_status")
    cnt131_reg = transition_counts(tally131_reg)
    src131_reg = "dyn-131-phase2-summary.csv;dyn-131-phase2-regression.csv"
    rec(
        "dyn131p2_regression",
        src131_reg,
        "regression measured rows (summary)",
        summ131["regression_sample_parts"],
        len(reg131),
    )
    rec(
        "dyn131p2_regression",
        src131_reg,
        "regression lost from after_status (summary)",
        summ131["regression_lost"],
        cnt131_reg[1],
    )
    rec(
        "dyn131p2_regression",
        src131_reg,
        "regression retained flag count (summary)",
        summ131["regression_retained"],
        sum(1 for r in reg131 if r["retained"] == "1"),
    )
    rec(
        "dyn131p2_regression",
        "dyn-131-phase2-regression.csv",
        "regression retained-flag mismatches vs after_status (must be 0)",
        0,
        sum(
            1
            for r in reg131
            if (r["retained"] == "1") != (r["after_status"] == "exact_ok")
        ),
    )

    # dyn-134 phase 2
    rows134 = read_rows("dyn-134-phase2-cohort.csv")
    reg134 = read_rows("dyn-134-phase2-regression.csv")
    summ134 = metric_map("dyn-134-phase2-summary.csv")
    src134 = "dyn-134-phase2-summary.csv;dyn-134-phase2-cohort.csv"
    tally134 = mask_tally(rows134, "part_id", "before_status", "after_status")
    cnt134 = transition_counts(tally134)
    anch134 = anchored_ids(tally134, anchor_exact)
    gain134 = ids_with_mask(tally134, 2)
    tallies["dyn134p2"], causal_map["dyn134p2"] = tally134, gain134
    anchored_map["dyn134p2"], cohort_map["dyn134p2"] = anch134, list(tally134)
    rec(
        "dyn134p2_summary_join",
        src134,
        "measured rows (summary)",
        summ134["cohort_sample_parts"],
        len(rows134),
    )
    rec(
        "dyn134p2_summary_join",
        src134,
        "before exact_ok from status columns (summary)",
        summ134["cohort_before_exact"],
        cnt134[1] + cnt134[3],
    )
    rec(
        "dyn134p2_summary_join",
        src134,
        "after exact_ok from status columns (summary)",
        summ134["cohort_after_exact"],
        cnt134[2] + cnt134[3],
    )
    rec(
        "dyn134p2_summary_join",
        src134,
        "causal gained set size (summary)",
        summ134["cohort_gained_exact"],
        cnt134[2],
    )
    rec(
        "dyn134p2_summary_join",
        src134,
        "causal lost set size (summary)",
        summ134["cohort_lost_exact"],
        cnt134[1],
    )
    rec(
        "dyn134p2_flag_join",
        src134,
        "causal gained set equals flagged set (symmetric difference)",
        0,
        flag_mismatches(
            tally134, rows134, "part_id", lambda r: r["movement"] == "gained"
        ),
    )
    rec(
        "dyn134p2_join_dyn747",
        src134,
        "causal gained (dyn-747 claimed)",
        CLAIMED_747["causal"][3],
        len(gain134),
    )
    rec(
        "dyn134p2_join_dyn747",
        src134,
        "anchored gained (dyn-747 claimed)",
        CLAIMED_747["anchored"][3],
        len(anch134),
    )
    rec(
        "dyn134p2_join_dyn747",
        src134,
        "anchored minus causal (intervening retained, dyn-747 claimed)",
        CLAIMED_747["diffs"][3],
        len(anch134) - len(gain134),
    )
    rec(
        "dyn134p2_anchor",
        "dyn-125-dev-parts.csv",
        "causal gains already exact_ok in dyn-125 anchor (must be 0)",
        0,
        sum(1 for pid in gain134 if anchor_exact.get(pid, False)),
    )
    rec(
        "dyn134p2_anchor",
        src134,
        "cohort ids absent from dyn-125 parts file (must be 0)",
        0,
        sum(1 for pid in tally134 if pid not in anchor_row),
    )
    rec(
        "dyn134p2_summary_join",
        src134,
        "retained exact from status columns (summary)",
        summ134["cohort_retained_exact"],
        cnt134[3],
    )
    rec(
        "dyn134p2_summary_join",
        src134,
        "still refused from after_status (summary)",
        summ134["cohort_still_refused"],
        cnt134[0],
    )
    rec(
        "dyn134p2_summary_join",
        src134,
        "fit-complete rows from fit_complete column (summary)",
        summ134["cohort_fit_complete"],
        sum(1 for r in rows134 if r["fit_complete"] == "1"),
    )
    rec(
        "dyn134p2_summary_join",
        src134,
        "after rows still at unfitted-faces (summary)",
        summ134["cohort_after_unfitted_faces"],
        sum(1 for r in rows134 if r["after_cause"] == "unfitted-faces"),
    )
    rec(
        "dyn134p2_summary_join",
        src134,
        "after timeout rows from after_cause (summary)",
        summ134["cohort_after_timeouts"],
        sum(1 for r in rows134 if r["after_cause"].startswith("timeout")),
    )
    rec(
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
    rec(
        "dyn134p2_anchor_join_dyn747",
        "dyn-134-phase2-cohort.csv",
        "cohort rows with before_cause edge-spline-exceeded (dyn-747 claimed)",
        CLAIMED_747["edge_cause_in_134"],
        sum(1 for r in rows134 if r["before_cause"] == "edge-spline-exceeded"),
    )
    rec(
        "dyn134p2_anchor_join_dyn747",
        "dyn-134-phase2-cohort.csv",
        "causal gains with census_band no_closed_shell (dyn-747 claimed)",
        CLAIMED_747["band_gain_134"],
        sum(
            1
            for r in rows134
            if r["census_band"] == "no_closed_shell" and tally134[r["part_id"]] == 2
        ),
    )
    tally134_reg = mask_tally(reg134, "part_id", "before_status", "after_status")
    cnt134_reg = transition_counts(tally134_reg)
    src134_reg = "dyn-134-phase2-summary.csv;dyn-134-phase2-regression.csv"
    rec(
        "dyn134p2_regression",
        src134_reg,
        "regression measured rows (summary)",
        summ134["regression_sample_parts"],
        len(reg134),
    )
    rec(
        "dyn134p2_regression",
        src134_reg,
        "regression lost set size (summary)",
        summ134["regression_lost"],
        cnt134_reg[1],
    )
    rec(
        "dyn134p2_regression",
        src134_reg,
        "regression before exact_ok (summary)",
        summ134["regression_before_exact"],
        cnt134_reg[1] + cnt134_reg[3],
    )
    rec(
        "dyn134p2_regression",
        src134_reg,
        "regression after exact_ok (summary)",
        summ134["regression_after_exact"],
        cnt134_reg[2] + cnt134_reg[3],
    )
    rec(
        "dyn134p2_regression",
        src134_reg,
        "regression retained set size (summary)",
        summ134["regression_retained"],
        cnt134_reg[3],
    )
    rec(
        "dyn134p2_remainder_join_dyn747",
        "dyn-125-dev-parts.csv;dyn-134-phase2-cohort.csv",
        "unmeasured remainder of unfitted-faces population (dyn-747 claimed)",
        CLAIMED_747["remainder134"],
        populations["unfitted-faces"] - len(rows134),
    )

    overlap_src = (
        "re-derived id maps from dyn126/dyn128p2/dyn131p2/dyn134p2 status columns"
    )
    for category, pool_map in (
        ("overlap_causal", causal_map),
        ("overlap_anchored", anchored_map),
        ("overlap_cohort", cohort_map),
    ):
        combined = ticket_bitmask([pool_map[t] for t in TICKETS])
        pair_counts = pair_overlap_counts(combined)
        label = category.removeprefix("overlap_")
        for (i, j), count in pair_counts.items():
            rec(
                category,
                overlap_src,
                f"{label} overlap {TICKETS[i]} x {TICKETS[j]} (dyn-747 claimed)",
                CLAIMED_747["overlap"],
                count,
            )

    causal_lists = [causal_map[t] for t in TICKETS]
    anchored_lists = [anchored_map[t] for t in TICKETS]
    causal_combined = ticket_bitmask(causal_lists)
    anchored_combined = ticket_bitmask(anchored_lists)
    causal_sum = sum(len(ids) for ids in causal_lists)
    anchored_sum = sum(len(ids) for ids in anchored_lists)
    causal_total = baseline_exact + causal_sum
    anchored_total = baseline_exact + anchored_sum
    total_src = "dyn-125-dev-parts.csv;re-derived gain sets of the four tickets"
    rec(
        "total_join_dyn747",
        total_src,
        "causal union size equals sum of causal gains",
        causal_sum,
        len(causal_combined),
    )
    rec(
        "total_join_dyn747",
        total_src,
        "anchored union size equals sum of anchored gains",
        anchored_sum,
        len(anchored_combined),
    )
    rec(
        "total_join_dyn747",
        total_src,
        "causal total baseline plus gains (dyn-747 claimed)",
        CLAIMED_747["causal_total"],
        causal_total,
    )
    rec(
        "total_join_dyn747",
        total_src,
        "anchored total baseline plus gains (dyn-747 claimed)",
        CLAIMED_747["anchored_total"],
        anchored_total,
    )
    rec(
        "total_join_dyn747",
        total_src,
        "intervening between anchors (anchored minus causal, dyn-747 claimed)",
        CLAIMED_747["interval_diff"],
        anchored_sum - causal_sum,
    )
    rec(
        "total_join_dyn747",
        total_src,
        "reconciliation interval (dyn-747 claimed)",
        CLAIMED_747["interval"],
        f"[{causal_total}, {anchored_total}]",
    )
    rec(
        "total",
        total_src,
        "causal gains already exact in anchor (must be 0)",
        0,
        sum(1 for pid in causal_combined if anchor_exact.get(pid, False)),
    )
    rec(
        "total",
        total_src,
        "anchored gains already exact in anchor (must be 0)",
        0,
        sum(1 for pid in anchored_combined if anchor_exact.get(pid, False)),
    )

    fieldnames = [
        "check_id",
        "category",
        "source",
        "description",
        "expected",
        "observed",
        "result",
    ]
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
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(log.rows)
    return 0 if matches == len(log.rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
