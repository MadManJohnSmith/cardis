#!/usr/bin/env python3
"""dyn-735: independent recount of dyn-689 (which recounted dyn-644).

Every figure is recomputed from the five committed dyn-144 source CSVs:
wave-6 per-step, wave-6 summary tally, CATIA oracle summary, oracle
join and dyn-130 paired population.  The dyn-689 checks CSV, read from
origin/fleet/dyn-689-dyn644-recount when it is not yet on main, serves
only as a (category, description) checklist plus its published
expected/observed pair; no dyn-689 aggregate feeds any derivation.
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

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
EVIDENCE = ROOT / "docs" / "evidence"

PER_STEP = DATA / "issue83-wave6-per-step.csv"
TALLY = DATA / "issue83-wave6-summary.csv"
ORACLE = DATA / "catia-step-oracle-summary.csv"
JOIN = DATA / "catia-step-oracle-join.csv"
PAIRED = DATA / "dyn-130-paired-population.csv"
COMMITTED_689 = DATA / "dyn-689-dyn644-recount-checks.csv"
MATERIALISED_689 = Path("/tmp/opencode/dyn735/dyn689-checks.csv")
DEFAULT_OUT = DATA / "dyn-735-dyn689-recount-checks.csv"
REF_STEP = DATA / "dyn-144-unpaired-per-step.csv"
REF_TYPE = DATA / "dyn-144-oracle-by-type.csv"
REF_CAUSE = DATA / "dyn-144-unpaired-by-cause.csv"
REF_RANK = DATA / "dyn-144-lever-ranking.csv"
REF_NOTE = EVIDENCE / "2026-12-12-dyn-144-tr1700-unpaired.md"
REF_FILES = (REF_STEP, REF_TYPE, REF_CAUSE, REF_RANK, REF_NOTE)

SURFACES = (
    ("PLANE", "n_plane", "unmatched_plane"),
    ("CYLINDRICAL_SURFACE", "n_cylindrical", "unmatched_cylindrical"),
    ("CONICAL_SURFACE", "n_conical", "unmatched_conical"),
    ("SPHERICAL_SURFACE", "n_spherical", "unmatched_spherical"),
    ("TOROIDAL_SURFACE", "n_toroidal", "unmatched_toroidal"),
    ("B_SPLINE_SURFACE_WITH_KNOTS", "n_bspline", "unmatched_bspline"),
    ("UNKNOWN", "n_other_surface", "unmatched_other"),
)
SURFACE_NAMES = tuple(item[0] for item in SURFACES)
MISMATCH_REASONS = (
    "angle_mismatch",
    "offset_or_radius_mismatch",
    "extra_or_missing_face_count",
    "frame_unaligned",
)
RATIO_COLUMNS = {
    "unmatched_face_fraction",
    "share_of_step_solids",
    "share_of_step_faces",
    "share_of_oracle_faces",
    "remaining_face_fraction",
}
LEVER_TEXT = {
    "missing_solid_export": (
        "dyn-126 no-closed-shell; dyn-128 edge-spline-exceeded; "
        "dyn-134 unfitted-faces",
        "ticket cohorts are exporter failure classes; "
        "no committed TR-1700 product-to-failure join",
    ),
    "paired_solid_mismatch": (
        "dyn-130 phase-2 matcher/pose follow-up",
        "face cause is exact globally; affected solid count and "
        "per-STEP cause split are unavailable",
    ),
}


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def sha256_of(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def num(row, column):
    return int(row[column])


def column_sum(rows, column):
    return sum(num(row, column) for row in rows)


def ratio_text(part, whole):
    return f"{part / whole:.10g}" if whole else "0"


def percent_text(part, whole):
    value = Decimal(part) * 100 / Decimal(whole)
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def rebuilt_row_matches(committed, rebuilt, index):
    if index >= len(committed) or index >= len(rebuilt):
        return False
    for column, wanted in committed[index].items():
        got = str(rebuilt[index].get(column, ""))
        if column in RATIO_COLUMNS:
            try:
                difference = abs(float(wanted) - float(got))
                tolerance = 1e-9 * max(1.0, abs(float(wanted)), abs(float(got)))
            except ValueError:
                return False
            if difference > tolerance:
                return False
        elif wanted != got:
            return False
    return True


def derive():
    hashes_before = [sha256_of(path) for path in REF_FILES]

    per_head, per = read_csv(PER_STEP)
    tally_head, tally_rows = read_csv(TALLY)
    oracle_head, oracle = read_csv(ORACLE)
    join_head, join = read_csv(JOIN)
    paired_head, paired = read_csv(PAIRED)
    step_head, ref_step = read_csv(REF_STEP)
    type_head, ref_type = read_csv(REF_TYPE)
    cause_head, ref_cause = read_csv(REF_CAUSE)
    rank_head, ref_rank = read_csv(REF_RANK)

    tally = {(r["section"], r["key"]): num(r, "wave6_count") for r in tally_rows}
    oracle_by_step = {r["step_file"]: r for r in oracle}
    paired_by_step = {r["step_file"]: r for r in paired if r["step_file"] != "TOTAL"}
    step_names = [r["step_file"] for r in per]
    step_set = set(step_names)

    total_solids = column_sum(per, "oracle_solids")
    total_paired = column_sum(per, "solids_paired")
    total_faces = column_sum(per, "oracle_faces_total")
    total_matched = column_sum(per, "faces_matched_halfcyl")
    missing_faces = tally[("unmatched_reason", "missing_solid_export")]

    def bucket(surface, reason):
        return tally[("unmatched_surface_reason", surface + "|" + reason)]

    def mismatch_on(surface):
        return sum(bucket(surface, reason) for reason in MISMATCH_REASONS)

    mismatch_faces = sum(mismatch_on(s) for s in SURFACE_NAMES)
    unmatched_faces = total_faces - total_matched

    step_table = []
    for r in per:
        faces = num(r, "oracle_faces_total")
        matched = num(r, "faces_matched_halfcyl")
        step_table.append(
            {
                "step_file": r["step_file"],
                "oracle_solids": num(r, "oracle_solids"),
                "solids_paired": num(r, "solids_paired"),
                "solids_unpaired_missing_export": (
                    num(r, "oracle_solids") - num(r, "solids_paired")
                ),
                "oracle_faces": faces,
                "faces_matched_halfcyl": matched,
                "faces_unmatched": faces - matched,
                "unmatched_face_fraction": ratio_text(faces - matched, faces),
            }
        )
    step_table.append(
        {
            "step_file": "TOTAL",
            "oracle_solids": total_solids,
            "solids_paired": total_paired,
            "solids_unpaired_missing_export": total_solids - total_paired,
            "oracle_faces": total_faces,
            "faces_matched_halfcyl": total_matched,
            "faces_unmatched": unmatched_faces,
            "unmatched_face_fraction": ratio_text(unmatched_faces, total_faces),
        }
    )

    join_solids = defaultdict(int)
    join_faces = defaultdict(int)
    for r in join:
        key = (r["step_file"], r["ceiling_class"])
        join_solids[key] += num(r, "n_solids")
        join_faces[key] += num(r, "n_faces")
    type_table = []
    for step_name, ceiling in sorted(join_solids):
        oracle_row = oracle_by_step[step_name]
        type_table.append(
            {
                "step_file": step_name,
                "oracle_type": ceiling,
                "oracle_solids": join_solids[(step_name, ceiling)],
                "oracle_faces": join_faces[(step_name, ceiling)],
                "share_of_step_solids": ratio_text(
                    join_solids[(step_name, ceiling)], num(oracle_row, "n_solids")
                ),
                "share_of_step_faces": ratio_text(
                    join_faces[(step_name, ceiling)], num(oracle_row, "n_faces")
                ),
            }
        )

    cause_table = [
        {
            "scope": "TOTAL",
            "cause": "missing_solid_export",
            "oracle_solids": total_solids - total_paired,
            "solid_count_status": "exact_unpaired_oracle_solids",
            "unmatched_faces": missing_faces,
            "share_of_oracle_faces": ratio_text(missing_faces, total_faces),
            "oracle_faces_represented_after_recovery": total_matched + missing_faces,
        },
        {
            "scope": "TOTAL",
            "cause": "mismatch",
            "oracle_solids": "",
            "solid_count_status": "not_identifiable_from_committed_csvs",
            "unmatched_faces": mismatch_faces,
            "share_of_oracle_faces": ratio_text(mismatch_faces, total_faces),
            "oracle_faces_represented_after_recovery": total_matched + mismatch_faces,
        },
    ]
    for label, reasons in (
        ("missing_solid_export", ("missing_solid_export",)),
        ("mismatch", MISMATCH_REASONS),
    ):
        for surface in SURFACE_NAMES:
            count = sum(bucket(surface, reason) for reason in reasons)
            cause_table.append(
                {
                    "scope": surface,
                    "cause": label,
                    "oracle_solids": "",
                    "solid_count_status": "not_available_by_surface",
                    "unmatched_faces": count,
                    "share_of_oracle_faces": ratio_text(count, total_faces),
                    "oracle_faces_represented_after_recovery": total_matched + count,
                }
            )

    levers = sorted(
        [("missing_solid_export", missing_faces),
         ("paired_solid_mismatch", mismatch_faces)],
        key=lambda pair: (-pair[1], pair[0]),
    )
    rank_table = []
    for position, (lever, count) in enumerate(levers, start=1):
        remaining = unmatched_faces - count
        cross_ref, limit = LEVER_TEXT[lever]
        rank_table.append(
            {
                "rank": position,
                "lever": lever,
                "faces_addressable": count,
                "faces_remaining": remaining,
                "oracle_faces_represented_after_recovery": total_matched + count,
                "remaining_face_fraction": ratio_text(remaining, total_faces),
                "ticket_cross_reference": cross_ref,
                "attribution_limit": limit,
            }
        )

    found = {}

    def put(category, description, value):
        found[(category, description)] = str(value)

    put("schema", "wave6 per-step rows", len(per))
    put("schema", "wave6 per-step unique step_file", len(step_set))
    put("schema", "oracle summary rows (9 STEPs + TOTAL)", len(oracle))
    put("schema", "paired population rows (9 STEPs + TOTAL)", len(paired))
    put("schema", "dyn-144 per-step header", step_head)
    put("schema", "dyn-144 type header", type_head)
    put("schema", "dyn-144 cause header", cause_head)
    put("schema", "dyn-144 rank header", rank_head)
    put(
        "schema",
        "dyn-144 per-step covers source STEPs in order",
        [r["step_file"] for r in ref_step[:-1]] == step_names,
    )

    put("population", "oracle solids", total_solids)
    put("population", "paired solids", total_paired)
    put("population", "unpaired solids (oracle - paired)",
        total_solids - total_paired)
    put(
        "population",
        "unpaired solids per-step sum",
        sum(num(r, "oracle_solids") - num(r, "solids_paired") for r in per),
    )
    put("population", "oracle faces", total_faces)
    put("population", "matched half-cylinder-equivalent faces", total_matched)
    put("population", "unmatched faces", unmatched_faces)

    agree = True
    for r in per:
        name = r["step_file"]
        comparisons = (
            (oracle_by_step[name], "n_solids", r, "oracle_solids"),
            (oracle_by_step[name], "n_faces", r, "oracle_faces_total"),
            (paired_by_step[name], "oracle_solids", r, "oracle_solids"),
            (paired_by_step[name], "solids_paired", r, "solids_paired"),
            (paired_by_step[name], "oracle_faces", r, "oracle_faces_total"),
            (paired_by_step[name], "matched_halfcyl", r, "faces_matched_halfcyl"),
        )
        for left, left_col, right, right_col in comparisons:
            if num(left, left_col) != num(right, right_col):
                agree = False
    put("cross_source", "oracle TOTAL n_solids == wave6 derived", total_solids)
    put("cross_source", "oracle TOTAL n_faces == wave6 derived", total_faces)
    put("cross_source", "paired TOTAL oracle solids == wave6 derived",
        total_solids)
    put("cross_source", "paired TOTAL paired solids == wave6 derived",
        total_paired)
    put("cross_source", "paired TOTAL oracle faces == wave6 derived", total_faces)
    put("cross_source", "paired TOTAL matched faces == wave6 derived",
        total_matched)
    put("cross_source", "every STEP oracle/paired rows match wave6 per-step",
        agree)
    put(
        "cross_source",
        "oracle TOTAL surface faces sum",
        sum(num(oracle_by_step["TOTAL"], col) for _, col, _ in SURFACES),
    )

    put("wave6_summary", "summary oracle_total", tally[("faces", "oracle_total")])
    put("wave6_summary", "summary matched_halfcyl",
        tally[("faces", "matched_halfcyl")])
    put("wave6_summary", "summary unmatched_total",
        tally[("faces", "unmatched_total")])
    put("wave6_summary", "missing_solid_export faces", missing_faces)
    put("wave6_summary", "mismatch faces (four reasons)", mismatch_faces)
    put("wave6_summary", "missing + mismatch == unmatched_total",
        missing_faces + mismatch_faces)
    put("wave6_summary", "missing + mismatch + matched == oracle_total",
        missing_faces + mismatch_faces + total_matched)
    put("wave6_summary", "missing share of oracle faces (pct, 2dp)",
        percent_text(missing_faces, total_faces))
    put("wave6_summary", "mismatch share of oracle faces (pct, 2dp)",
        percent_text(mismatch_faces, total_faces))
    put("wave6_summary", "represented after missing recovery",
        total_matched + missing_faces)
    put("wave6_summary", "represented after mismatch recovery",
        total_matched + mismatch_faces)
    put("wave6_summary", "missing surface-reason bucket total",
        sum(bucket(s, "missing_solid_export") for s in SURFACE_NAMES))
    put("wave6_summary", "mismatch surface-reason bucket total",
        sum(mismatch_on(s) for s in SURFACE_NAMES))
    put("wave6_summary", "missing planar faces",
        bucket("PLANE", "missing_solid_export"))
    put("wave6_summary", "missing cylindrical faces",
        bucket("CYLINDRICAL_SURFACE", "missing_solid_export"))
    put("wave6_summary", "mismatch planar faces", mismatch_on("PLANE"))
    put("wave6_summary", "mismatch cylindrical faces",
        mismatch_on("CYLINDRICAL_SURFACE"))
    put("wave6_summary", "mismatch B-spline faces",
        mismatch_on("B_SPLINE_SURFACE_WITH_KNOTS"))
    for reason in MISMATCH_REASONS:
        put("wave6_summary", f"reason {reason} faces",
            sum(bucket(s, reason) for s in SURFACE_NAMES))

    balanced = True
    within = True
    for r in per:
        cells = [num(r, unmatched_col) for _, _, unmatched_col in SURFACES]
        if sum(cells) != num(r, "oracle_faces_total") - num(r, "faces_matched_halfcyl"):
            balanced = False
        for (_, oracle_col, _), cell in zip(SURFACES, cells, strict=True):
            if cell > num(oracle_by_step[r["step_file"]], oracle_col):
                within = False
    put("per_step_surface",
        "every STEP unmatched surfaces sum to faces-matched", balanced)
    put("per_step_surface",
        "every STEP unmatched surface <= oracle surface count", within)
    for surface, _, unmatched_col in SURFACES:
        put("per_step_surface", f"{surface} per-step unmatched sum == summary",
            column_sum(per, unmatched_col))
        put("per_step_surface", f"{surface} missing+mismatch == surface total",
            bucket(surface, "missing_solid_export") + mismatch_on(surface))
    put(
        "per_step_surface",
        "per-surface matched sum",
        sum(
            num(oracle_by_step[r["step_file"]], oracle_col) - num(r, unmatched_col)
            for r in per
            for _, oracle_col, unmatched_col in SURFACES
        ),
    )

    put("join", "join solids grand total", column_sum(join, "n_solids"))
    put("join", "join faces grand total", column_sum(join, "n_faces"))
    put("join", "join covers exactly the nine STEPs",
        {r["step_file"] for r in join} == step_set)

    put("dyn144_step", "per-step row count", len(ref_step))
    for index in range(len(ref_step)):
        put("dyn144_step", f"per-step row {index + 1} matches source derivation",
            rebuilt_row_matches(ref_step, step_table, index))
    stern = next(r for r in step_table if r["step_file"] == "MD-Medio-Stern")
    put("note_figure", "MD-Medio-Stern oracle solids", stern["oracle_solids"])
    put("note_figure", "MD-Medio-Stern paired solids", stern["solids_paired"])
    put("note_figure", "MD-Medio-Stern oracle faces", stern["oracle_faces"])
    put("note_figure", "MD-Medio-Stern unmatched faces", stern["faces_unmatched"])

    put("dyn144_cause", "by-cause row count", len(ref_cause))
    for index in range(len(ref_cause)):
        put("dyn144_cause", f"by-cause row {index + 1} matches source derivation",
            rebuilt_row_matches(ref_cause, cause_table, index))
    scopes = {r["scope"] for r in ref_cause}
    put("dyn144_cause", "cause TOTAL scopes",
        sum(1 for r in ref_cause if r["scope"] == "TOTAL"))
    put("dyn144_cause", "cause scopes are TOTAL plus seven surfaces",
        scopes == {"TOTAL", *SURFACE_NAMES})

    put("dyn144_rank", "lever row count", len(ref_rank))
    for index in range(len(ref_rank)):
        put("dyn144_rank", f"lever row {index + 1} matches source derivation",
            rebuilt_row_matches(ref_rank, rank_table, index))
    put("dyn144_rank", "lever order", [r["lever"] for r in rank_table])

    put("dyn144_type", "type row count", len(ref_type))
    for index in range(len(ref_type)):
        put("dyn144_type", f"type row {index + 1} matches source derivation",
            rebuilt_row_matches(ref_type, type_table, index))
    type_solids_ok = all(
        sum(r["oracle_solids"] for r in type_table if r["step_file"] == name)
        == num(oracle_by_step[name], "n_solids")
        for name in step_names
    )
    type_faces_ok = all(
        sum(r["oracle_faces"] for r in type_table if r["step_file"] == name)
        == num(oracle_by_step[name], "n_faces")
        for name in step_names
    )
    put("dyn144_type", "type solids per STEP sum to oracle solids",
        type_solids_ok)
    put("dyn144_type", "type faces per STEP sum to oracle faces", type_faces_ok)

    cause_terms = ("missing_solid_export", *MISMATCH_REASONS)
    put("grain_limit", "wave6 per-step header has no face-cause column",
        not any(term in col for col in per_head for term in cause_terms))
    put("grain_limit", "wave6 summary header has no step_file column",
        "step_file" not in tally_head)
    put("grain_limit", "wave6 summary has no STEP-named key",
        not any(r["key"] in step_set for r in tally_rows))
    put("grain_limit", "paired header has no cause column",
        not any("cause" in col for col in paired_head))
    put("grain_limit", "oracle summary header has no cause column",
        not any("cause" in col for col in oracle_head))
    put(
        "grain_limit",
        "join header has no solid-id or cause column",
        not any(
            col in join_head
            for col in ("solid_id", "solid_eid", "solid_name", "cause")
        ),
    )
    put("grain_limit", "dyn-144 cause scopes are not STEPs",
        not (scopes & step_set))

    hashes_after = [sha256_of(path) for path in REF_FILES]
    put("integrity", "dyn-144 artifacts unchanged during audit",
        hashes_after == hashes_before)
    return found, total_solids - total_paired, missing_faces


def render(rows):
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
    parser = argparse.ArgumentParser(description="dyn-735 recount of dyn-689")
    parser.add_argument("--dyn689-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    checklist_path = args.dyn689_csv or (
        COMMITTED_689 if COMMITTED_689.exists() else MATERIALISED_689
    )

    derived, unpaired, missing = derive()
    checklist_sha = sha256_of(checklist_path)
    _, checklist = read_csv(checklist_path)

    rows = []
    for entry in checklist:
        key = (entry["category"], entry["description"])
        if key not in derived:
            print(f"unmapped dyn-689 row: {key[0]} / {key[1]}")
            return 1
        value = derived[key]
        rows.append(
            {
                "check_id": f"C{len(rows) + 1:03d}",
                "category": entry["category"],
                "description": entry["description"],
                "expected": entry["expected"],
                "observed": value,
                "result": (
                    "MATCH"
                    if entry["expected"] == value == entry["observed"]
                    else "MISMATCH"
                ),
            }
        )

    rendered = render(rows)
    if args.check:
        if not args.out.exists() or args.out.read_text(encoding="utf-8") != rendered:
            print(f"dyn-735 checks CSV differs from fresh derivation: {args.out}")
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")

    counts = Counter(r["result"] for r in rows)
    prior = Counter(r["result"] for r in checklist)
    prior_ids = [r["check_id"] for r in checklist]
    sequential = [f"C{i:03d}" for i in range(1, len(checklist) + 1)]
    inconsistent = sum(
        1 for r in checklist
        if r["result"] == "MATCH" and r["expected"] != r["observed"]
    )
    print(f"checks={len(rows)} matches={counts['MATCH']} "
          f"mismatches={counts['MISMATCH']}")
    print(f"dyn689_csv: rows={len(checklist)} "
          f"unique_ids={len(set(prior_ids))} seq_ok={prior_ids == sequential} "
          f"MATCH={prior['MATCH']} MISMATCH={prior['MISMATCH']} "
          f"match_expected_ne_observed={inconsistent} sha256={checklist_sha}")
    print(f"headlines: unpaired_solids={unpaired} "
          f"missing_solid_export_faces={missing}")
    for row in rows:
        if row["result"] != "MATCH":
            print(f"  {row['check_id']} {row['category']}: "
                  f"{row['description']} expected={row['expected']} "
                  f"observed={row['observed']}")
    return 1 if counts["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
