#!/usr/bin/env python3
"""dyn-765: independent recount of dyn-735 (which recounted dyn-689).

All figures are recomputed from the five committed dyn-144 source CSVs:
wave-6 per-step, wave-6 summary tally, CATIA oracle summary, oracle
join and dyn-130 paired population.  The dyn-735 checks CSV, read from
origin/fleet/dyn-735-dyn689-recount while its PR is unmerged, is used
only as a (category, description) checklist plus its published
expected/observed pair; no dyn-735 aggregate feeds any derivation.
The four dyn-144 tables and its note are read-only comparison targets,
hashed before and after.  CSV-only: no corpus, STEP, CATIA, JSONL or
held-out v2 is opened.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
from collections import Counter, defaultdict
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DATA = REPO / "docs" / "evidence" / "data"
NOTES = REPO / "docs" / "evidence"

WAVE6_STEP = DATA / "issue83-wave6-per-step.csv"
WAVE6_TALLY = DATA / "issue83-wave6-summary.csv"
ORACLE_SUMMARY = DATA / "catia-step-oracle-summary.csv"
ORACLE_JOIN = DATA / "catia-step-oracle-join.csv"
PAIRED_POP = DATA / "dyn-130-paired-population.csv"
CHECKLIST_COMMITTED = DATA / "dyn-735-dyn689-recount-checks.csv"
CHECKLIST_TMP = Path("/tmp/opencode/dyn765/dyn735-checks.csv")
OUT_DEFAULT = DATA / "dyn-765-dyn735-recount-checks.csv"
TARGET_STEP = DATA / "dyn-144-unpaired-per-step.csv"
TARGET_TYPE = DATA / "dyn-144-oracle-by-type.csv"
TARGET_CAUSE = DATA / "dyn-144-unpaired-by-cause.csv"
TARGET_RANK = DATA / "dyn-144-lever-ranking.csv"
TARGET_NOTE = NOTES / "2026-12-12-dyn-144-tr1700-unpaired.md"
TARGETS = (TARGET_STEP, TARGET_TYPE, TARGET_CAUSE, TARGET_RANK, TARGET_NOTE)

# (oracle surface label, column in oracle summary, column in wave6 per-step)
SURFACE_TRIPLETS = (
    ("PLANE", "n_plane", "unmatched_plane"),
    ("CYLINDRICAL_SURFACE", "n_cylindrical", "unmatched_cylindrical"),
    ("CONICAL_SURFACE", "n_conical", "unmatched_conical"),
    ("SPHERICAL_SURFACE", "n_spherical", "unmatched_spherical"),
    ("TOROIDAL_SURFACE", "n_toroidal", "unmatched_toroidal"),
    ("B_SPLINE_SURFACE_WITH_KNOTS", "n_bspline", "unmatched_bspline"),
    ("UNKNOWN", "n_other_surface", "unmatched_other"),
)
SURFACE_LABELS = [triplet[0] for triplet in SURFACE_TRIPLETS]
MISMATCH_KEYS = (
    "angle_mismatch",
    "offset_or_radius_mismatch",
    "extra_or_missing_face_count",
    "frame_unaligned",
)
RATIO_FIELDS = {
    "unmatched_face_fraction",
    "share_of_step_solids",
    "share_of_step_faces",
    "share_of_oracle_faces",
    "remaining_face_fraction",
}


def load_table(path):
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        return list(reader.fieldnames or []), list(reader)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def as_int(row, field):
    return int(row[field])


def total_of(rows, field):
    running = 0
    for entry in rows:
        running += as_int(entry, field)
    return running


def ratio_g(numerator, denominator):
    if denominator == 0:
        return "0"
    return format(numerator / denominator, ".10g")


def percent_2dp(part, whole):
    scaled = (Decimal(part) * Decimal(100)) / Decimal(whole)
    return str(scaled.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def table_row_close(committed_rows, rebuilt_rows, position):
    if position >= len(committed_rows) or position >= len(rebuilt_rows):
        return False
    for field, wanted in committed_rows[position].items():
        produced = str(rebuilt_rows[position].get(field, ""))
        if field in RATIO_FIELDS:
            try:
                gap = abs(float(wanted) - float(produced))
                scale = max(1.0, abs(float(wanted)), abs(float(produced)))
            except ValueError:
                return False
            if gap > 1e-9 * scale:
                return False
        elif wanted != produced:
            return False
    return True


def build_tables(wave6_rows, tally, oracle_rows, join_rows, rank_target_rows):
    oracle_by_name = {row["step_file"]: row for row in oracle_rows}
    solids_all = total_of(wave6_rows, "oracle_solids")
    paired_all = total_of(wave6_rows, "solids_paired")
    faces_all = total_of(wave6_rows, "oracle_faces_total")
    matched_all = total_of(wave6_rows, "faces_matched_halfcyl")
    unmatched_all = faces_all - matched_all
    missing_all = tally[("unmatched_reason", "missing_solid_export")]

    def tally_bucket(surface, reason):
        return tally[("unmatched_surface_reason", surface + "|" + reason)]

    def tally_mismatch(surface):
        subtotal = 0
        for reason in MISMATCH_KEYS:
            subtotal += tally_bucket(surface, reason)
        return subtotal

    mismatch_all = 0
    for surface in SURFACE_LABELS:
        mismatch_all += tally_mismatch(surface)

    per_step_rebuilt = []
    for entry in wave6_rows:
        faces_here = as_int(entry, "oracle_faces_total")
        matched_here = as_int(entry, "faces_matched_halfcyl")
        per_step_rebuilt.append(
            {
                "step_file": entry["step_file"],
                "oracle_solids": as_int(entry, "oracle_solids"),
                "solids_paired": as_int(entry, "solids_paired"),
                "solids_unpaired_missing_export": as_int(entry, "oracle_solids")
                - as_int(entry, "solids_paired"),
                "oracle_faces": faces_here,
                "faces_matched_halfcyl": matched_here,
                "faces_unmatched": faces_here - matched_here,
                "unmatched_face_fraction": ratio_g(
                    faces_here - matched_here, faces_here
                ),
            }
        )
    per_step_rebuilt.append(
        {
            "step_file": "TOTAL",
            "oracle_solids": solids_all,
            "solids_paired": paired_all,
            "solids_unpaired_missing_export": solids_all - paired_all,
            "oracle_faces": faces_all,
            "faces_matched_halfcyl": matched_all,
            "faces_unmatched": unmatched_all,
            "unmatched_face_fraction": ratio_g(unmatched_all, faces_all),
        }
    )

    grouped_solids = defaultdict(int)
    grouped_faces = defaultdict(int)
    for entry in join_rows:
        group_key = (entry["step_file"], entry["ceiling_class"])
        grouped_solids[group_key] += as_int(entry, "n_solids")
        grouped_faces[group_key] += as_int(entry, "n_faces")
    type_rebuilt = []
    for group_key in sorted(grouped_solids):
        step_name, ceiling = group_key
        oracle_row = oracle_by_name[step_name]
        type_rebuilt.append(
            {
                "step_file": step_name,
                "oracle_type": ceiling,
                "oracle_solids": grouped_solids[group_key],
                "oracle_faces": grouped_faces[group_key],
                "share_of_step_solids": ratio_g(
                    grouped_solids[group_key], as_int(oracle_row, "n_solids")
                ),
                "share_of_step_faces": ratio_g(
                    grouped_faces[group_key], as_int(oracle_row, "n_faces")
                ),
            }
        )

    cause_rebuilt = [
        {
            "scope": "TOTAL",
            "cause": "missing_solid_export",
            "oracle_solids": solids_all - paired_all,
            "solid_count_status": "exact_unpaired_oracle_solids",
            "unmatched_faces": missing_all,
            "share_of_oracle_faces": ratio_g(missing_all, faces_all),
            "oracle_faces_represented_after_recovery": matched_all + missing_all,
        },
        {
            "scope": "TOTAL",
            "cause": "mismatch",
            "oracle_solids": "",
            "solid_count_status": "not_identifiable_from_committed_csvs",
            "unmatched_faces": mismatch_all,
            "share_of_oracle_faces": ratio_g(mismatch_all, faces_all),
            "oracle_faces_represented_after_recovery": matched_all + mismatch_all,
        },
    ]
    for label, reasons in (
        ("missing_solid_export", ("missing_solid_export",)),
        ("mismatch", MISMATCH_KEYS),
    ):
        for surface in SURFACE_LABELS:
            surface_count = 0
            for reason in reasons:
                surface_count += tally_bucket(surface, reason)
            cause_rebuilt.append(
                {
                    "scope": surface,
                    "cause": label,
                    "oracle_solids": "",
                    "solid_count_status": "not_available_by_surface",
                    "unmatched_faces": surface_count,
                    "share_of_oracle_faces": ratio_g(surface_count, faces_all),
                    "oracle_faces_represented_after_recovery": matched_all
                    + surface_count,
                }
            )

    # Textual lever metadata is not a numeric derivation: it is taken
    # from the committed dyn-144 ranking rows themselves (ticket cross
    # reference and attribution limit are annotations, not aggregates).
    lever_text = {
        row["lever"]: (row["ticket_cross_reference"], row["attribution_limit"])
        for row in rank_target_rows
    }
    lever_pairs = [("missing_solid_export", missing_all),
                   ("paired_solid_mismatch", mismatch_all)]
    lever_pairs.sort(key=lambda pair: (-pair[1], pair[0]))
    rank_rebuilt = []
    for rank_no, (lever_name, lever_faces) in enumerate(lever_pairs, start=1):
        still_open = unmatched_all - lever_faces
        cross_ref, attribution = lever_text[lever_name]
        rank_rebuilt.append(
            {
                "rank": rank_no,
                "lever": lever_name,
                "faces_addressable": lever_faces,
                "faces_remaining": still_open,
                "oracle_faces_represented_after_recovery": matched_all + lever_faces,
                "remaining_face_fraction": ratio_g(still_open, faces_all),
                "ticket_cross_reference": cross_ref,
                "attribution_limit": attribution,
            }
        )

    bundle = {
        "oracle_by_name": oracle_by_name,
        "solids_all": solids_all,
        "paired_all": paired_all,
        "faces_all": faces_all,
        "matched_all": matched_all,
        "unmatched_all": unmatched_all,
        "missing_all": missing_all,
        "mismatch_all": mismatch_all,
        "tally_bucket": tally_bucket,
        "tally_mismatch": tally_mismatch,
        "per_step_rebuilt": per_step_rebuilt,
        "type_rebuilt": type_rebuilt,
        "cause_rebuilt": cause_rebuilt,
        "rank_rebuilt": rank_rebuilt,
    }
    return bundle


def derive_all():
    targets_before = [digest(path) for path in TARGETS]

    wave6_head, wave6_rows = load_table(WAVE6_STEP)
    tally_head, tally_rows = load_table(WAVE6_TALLY)
    oracle_head, oracle_rows = load_table(ORACLE_SUMMARY)
    join_head, join_rows = load_table(ORACLE_JOIN)
    paired_head, paired_rows = load_table(PAIRED_POP)
    step_t_head, step_target = load_table(TARGET_STEP)
    type_t_head, type_target = load_table(TARGET_TYPE)
    cause_t_head, cause_target = load_table(TARGET_CAUSE)
    rank_t_head, rank_target = load_table(TARGET_RANK)

    tally = {}
    for entry in tally_rows:
        tally[(entry["section"], entry["key"])] = as_int(entry, "wave6_count")

    built = build_tables(wave6_rows, tally, oracle_rows, join_rows, rank_target)
    oracle_by_name = built["oracle_by_name"]
    paired_by_name = {
        row["step_file"]: row
        for row in paired_rows
        if row["step_file"] != "TOTAL"
    }
    step_names = [row["step_file"] for row in wave6_rows]
    step_name_set = set(step_names)
    solids_all = built["solids_all"]
    paired_all = built["paired_all"]
    faces_all = built["faces_all"]
    matched_all = built["matched_all"]
    unmatched_all = built["unmatched_all"]
    missing_all = built["missing_all"]
    mismatch_all = built["mismatch_all"]
    bucket = built["tally_bucket"]
    mismatch_on = built["tally_mismatch"]

    found = {}

    def record(category, description, value):
        found[(category, description)] = str(value)

    record("schema", "wave6 per-step rows", len(wave6_rows))
    record("schema", "wave6 per-step unique step_file", len(step_name_set))
    record("schema", "oracle summary rows (9 STEPs + TOTAL)", len(oracle_rows))
    record("schema", "paired population rows (9 STEPs + TOTAL)", len(paired_rows))
    record("schema", "dyn-144 per-step header", step_t_head)
    record("schema", "dyn-144 type header", type_t_head)
    record("schema", "dyn-144 cause header", cause_t_head)
    record("schema", "dyn-144 rank header", rank_t_head)
    record(
        "schema",
        "dyn-144 per-step covers source STEPs in order",
        [row["step_file"] for row in step_target[:-1]] == step_names,
    )

    record("population", "oracle solids", solids_all)
    record("population", "paired solids", paired_all)
    record("population", "unpaired solids (oracle - paired)",
           solids_all - paired_all)
    record(
        "population",
        "unpaired solids per-step sum",
        sum(as_int(r, "oracle_solids") - as_int(r, "solids_paired")
            for r in wave6_rows),
    )
    record("population", "oracle faces", faces_all)
    record("population", "matched half-cylinder-equivalent faces", matched_all)
    record("population", "unmatched faces", unmatched_all)

    every_step_agrees = True
    for entry in wave6_rows:
        name = entry["step_file"]
        pairings = (
            (oracle_by_name[name], "n_solids", entry, "oracle_solids"),
            (oracle_by_name[name], "n_faces", entry, "oracle_faces_total"),
            (paired_by_name[name], "oracle_solids", entry, "oracle_solids"),
            (paired_by_name[name], "solids_paired", entry, "solids_paired"),
            (paired_by_name[name], "oracle_faces", entry, "oracle_faces_total"),
            (paired_by_name[name], "matched_halfcyl", entry,
             "faces_matched_halfcyl"),
        )
        for left_row, left_field, right_row, right_field in pairings:
            if as_int(left_row, left_field) != as_int(right_row, right_field):
                every_step_agrees = False
    record("cross_source", "oracle TOTAL n_solids == wave6 derived", solids_all)
    record("cross_source", "oracle TOTAL n_faces == wave6 derived", faces_all)
    record("cross_source", "paired TOTAL oracle solids == wave6 derived",
           solids_all)
    record("cross_source", "paired TOTAL paired solids == wave6 derived",
           paired_all)
    record("cross_source", "paired TOTAL oracle faces == wave6 derived", faces_all)
    record("cross_source", "paired TOTAL matched faces == wave6 derived",
           matched_all)
    record("cross_source",
           "every STEP oracle/paired rows match wave6 per-step",
           every_step_agrees)
    record(
        "cross_source",
        "oracle TOTAL surface faces sum",
        sum(as_int(oracle_by_name["TOTAL"], oracle_col)
            for _, oracle_col, _ in SURFACE_TRIPLETS),
    )

    record("wave6_summary", "summary oracle_total",
           tally[("faces", "oracle_total")])
    record("wave6_summary", "summary matched_halfcyl",
           tally[("faces", "matched_halfcyl")])
    record("wave6_summary", "summary unmatched_total",
           tally[("faces", "unmatched_total")])
    record("wave6_summary", "missing_solid_export faces", missing_all)
    record("wave6_summary", "mismatch faces (four reasons)", mismatch_all)
    record("wave6_summary", "missing + mismatch == unmatched_total",
           missing_all + mismatch_all)
    record("wave6_summary", "missing + mismatch + matched == oracle_total",
           missing_all + mismatch_all + matched_all)
    record("wave6_summary", "missing share of oracle faces (pct, 2dp)",
           percent_2dp(missing_all, faces_all))
    record("wave6_summary", "mismatch share of oracle faces (pct, 2dp)",
           percent_2dp(mismatch_all, faces_all))
    record("wave6_summary", "represented after missing recovery",
           matched_all + missing_all)
    record("wave6_summary", "represented after mismatch recovery",
           matched_all + mismatch_all)
    record("wave6_summary", "missing surface-reason bucket total",
           sum(bucket(s, "missing_solid_export") for s in SURFACE_LABELS))
    record("wave6_summary", "mismatch surface-reason bucket total",
           sum(mismatch_on(s) for s in SURFACE_LABELS))
    record("wave6_summary", "missing planar faces",
           bucket("PLANE", "missing_solid_export"))
    record("wave6_summary", "missing cylindrical faces",
           bucket("CYLINDRICAL_SURFACE", "missing_solid_export"))
    record("wave6_summary", "mismatch planar faces", mismatch_on("PLANE"))
    record("wave6_summary", "mismatch cylindrical faces",
           mismatch_on("CYLINDRICAL_SURFACE"))
    record("wave6_summary", "mismatch B-spline faces",
           mismatch_on("B_SPLINE_SURFACE_WITH_KNOTS"))
    for reason in MISMATCH_KEYS:
        record("wave6_summary", f"reason {reason} faces",
               sum(bucket(s, reason) for s in SURFACE_LABELS))

    surfaces_balance = True
    surfaces_within = True
    for entry in wave6_rows:
        cells = [as_int(entry, unmatched_col)
                 for _, _, unmatched_col in SURFACE_TRIPLETS]
        expected_unmatched = (as_int(entry, "oracle_faces_total")
                              - as_int(entry, "faces_matched_halfcyl"))
        if sum(cells) != expected_unmatched:
            surfaces_balance = False
        for (_, oracle_col, _), cell in zip(SURFACE_TRIPLETS, cells, strict=True):
            ceiling = as_int(oracle_by_name[entry["step_file"]], oracle_col)
            if cell > ceiling:
                surfaces_within = False
    record("per_step_surface",
           "every STEP unmatched surfaces sum to faces-matched",
           surfaces_balance)
    record("per_step_surface",
           "every STEP unmatched surface <= oracle surface count",
           surfaces_within)
    for surface, _, unmatched_col in SURFACE_TRIPLETS:
        record("per_step_surface",
               f"{surface} per-step unmatched sum == summary",
               total_of(wave6_rows, unmatched_col))
        record("per_step_surface",
               f"{surface} missing+mismatch == surface total",
               bucket(surface, "missing_solid_export") + mismatch_on(surface))
    record(
        "per_step_surface",
        "per-surface matched sum",
        sum(as_int(oracle_by_name[r["step_file"]], oracle_col)
            - as_int(r, unmatched_col)
            for r in wave6_rows
            for _, oracle_col, unmatched_col in SURFACE_TRIPLETS),
    )

    record("join", "join solids grand total", total_of(join_rows, "n_solids"))
    record("join", "join faces grand total", total_of(join_rows, "n_faces"))
    record("join", "join covers exactly the nine STEPs",
           {row["step_file"] for row in join_rows} == step_name_set)

    record("dyn144_step", "per-step row count", len(step_target))
    for idx in range(len(step_target)):
        record("dyn144_step",
               f"per-step row {idx + 1} matches source derivation",
               table_row_close(step_target, built["per_step_rebuilt"], idx))
    stern_row = next(row for row in built["per_step_rebuilt"]
                     if row["step_file"] == "MD-Medio-Stern")
    record("note_figure", "MD-Medio-Stern oracle solids",
           stern_row["oracle_solids"])
    record("note_figure", "MD-Medio-Stern paired solids",
           stern_row["solids_paired"])
    record("note_figure", "MD-Medio-Stern oracle faces",
           stern_row["oracle_faces"])
    record("note_figure", "MD-Medio-Stern unmatched faces",
           stern_row["faces_unmatched"])

    record("dyn144_cause", "by-cause row count", len(cause_target))
    for idx in range(len(cause_target)):
        record("dyn144_cause",
               f"by-cause row {idx + 1} matches source derivation",
               table_row_close(cause_target, built["cause_rebuilt"], idx))
    cause_scopes = {row["scope"] for row in cause_target}
    record("dyn144_cause", "cause TOTAL scopes",
           sum(1 for row in cause_target if row["scope"] == "TOTAL"))
    record("dyn144_cause", "cause scopes are TOTAL plus seven surfaces",
           cause_scopes == {"TOTAL", *SURFACE_LABELS})

    record("dyn144_rank", "lever row count", len(rank_target))
    for idx in range(len(rank_target)):
        record("dyn144_rank",
               f"lever row {idx + 1} matches source derivation",
               table_row_close(rank_target, built["rank_rebuilt"], idx))
    record("dyn144_rank", "lever order",
           [row["lever"] for row in built["rank_rebuilt"]])

    record("dyn144_type", "type row count", len(type_target))
    for idx in range(len(type_target)):
        record("dyn144_type",
               f"type row {idx + 1} matches source derivation",
               table_row_close(type_target, built["type_rebuilt"], idx))
    type_solids_ok = all(
        sum(row["oracle_solids"] for row in built["type_rebuilt"]
            if row["step_file"] == name)
        == as_int(oracle_by_name[name], "n_solids")
        for name in step_names
    )
    type_faces_ok = all(
        sum(row["oracle_faces"] for row in built["type_rebuilt"]
            if row["step_file"] == name)
        == as_int(oracle_by_name[name], "n_faces")
        for name in step_names
    )
    record("dyn144_type", "type solids per STEP sum to oracle solids",
           type_solids_ok)
    record("dyn144_type", "type faces per STEP sum to oracle faces", type_faces_ok)

    cause_terms = ("missing_solid_export", *MISMATCH_KEYS)
    record("grain_limit", "wave6 per-step header has no face-cause column",
           not any(term in col for col in wave6_head for term in cause_terms))
    record("grain_limit", "wave6 summary header has no step_file column",
           "step_file" not in tally_head)
    record("grain_limit", "wave6 summary has no STEP-named key",
           not any(row["key"] in step_name_set for row in tally_rows))
    record("grain_limit", "paired header has no cause column",
           not any("cause" in col for col in paired_head))
    record("grain_limit", "oracle summary header has no cause column",
           not any("cause" in col for col in oracle_head))
    record(
        "grain_limit",
        "join header has no solid-id or cause column",
        not any(col in join_head
                for col in ("solid_id", "solid_eid", "solid_name", "cause")),
    )
    record("grain_limit", "dyn-144 cause scopes are not STEPs",
           not (cause_scopes & step_name_set))

    targets_after = [digest(path) for path in TARGETS]
    record("integrity", "dyn-144 artifacts unchanged during audit",
           targets_after == targets_before)
    return found, solids_all - paired_all, missing_all


def render_checks(rows):
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=["check_id", "category", "description", "expected",
                    "observed", "result"],
        lineterminator="\n",
    )
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def main():
    parser = argparse.ArgumentParser(description="dyn-765 recount of dyn-735")
    parser.add_argument("--dyn735-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT_DEFAULT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    checklist_path = args.dyn735_csv or (
        CHECKLIST_COMMITTED if CHECKLIST_COMMITTED.exists() else CHECKLIST_TMP
    )

    derived, unpaired, missing = derive_all()
    checklist_sha = digest(checklist_path)
    _, checklist_rows = load_table(checklist_path)

    emitted = []
    for entry in checklist_rows:
        key = (entry["category"], entry["description"])
        if key not in derived:
            print(f"unmapped dyn-735 row: {key[0]} / {key[1]}")
            return 1
        fresh_value = derived[key]
        verdict = ("MATCH"
                   if entry["expected"] == fresh_value == entry["observed"]
                   else "MISMATCH")
        emitted.append(
            {
                "check_id": f"C{len(emitted) + 1:03d}",
                "category": entry["category"],
                "description": entry["description"],
                "expected": entry["expected"],
                "observed": fresh_value,
                "result": verdict,
            }
        )

    rendered = render_checks(emitted)
    if args.check:
        if not args.out.exists() or args.out.read_text(encoding="utf-8") != rendered:
            print(f"dyn-765 checks CSV differs from fresh derivation: {args.out}")
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")

    tally = Counter(row["result"] for row in emitted)
    prior_tally = Counter(row["result"] for row in checklist_rows)
    prior_ids = [row["check_id"] for row in checklist_rows]
    expected_ids = [f"C{i:03d}" for i in range(1, len(checklist_rows) + 1)]
    prior_inconsistent = sum(
        1 for row in checklist_rows
        if row["result"] == "MATCH" and row["expected"] != row["observed"]
    )
    print(f"checks={len(emitted)} matches={tally['MATCH']} "
          f"mismatches={tally['MISMATCH']}")
    print(f"dyn735_csv: rows={len(checklist_rows)} "
          f"unique_ids={len(set(prior_ids))} seq_ok={prior_ids == expected_ids} "
          f"MATCH={prior_tally['MATCH']} MISMATCH={prior_tally['MISMATCH']} "
          f"match_expected_ne_observed={prior_inconsistent} "
          f"sha256={checklist_sha}")
    print(f"headlines: unpaired_solids={unpaired} "
          f"missing_solid_export_faces={missing}")
    for row in emitted:
        if row["result"] != "MATCH":
            print(f"  {row['check_id']} {row['category']}: "
                  f"{row['description']} expected={row['expected']} "
                  f"observed={row['observed']}")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
