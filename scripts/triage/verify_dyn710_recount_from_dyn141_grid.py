#!/usr/bin/env python3
"""dyn-749: independent recount of dyn-710's dyn-685 recount.

The published recount (dyn-710) re-derived dyn-141's TR-1700 export-gap
numbers and reported 291 checks: 290 MATCH plus one deliberate MISMATCH
(C182, the prose of dyn-141's Limites section), with a checks CSV whose
sha256 is 936b29ef...  This script re-derives the same observations from
dyn-141's eight committed source CSVs alone.  It never opens dyn-710's
note or checks CSV: the only aggregate it reads is dyn-344's committed
checks CSV, used strictly as the expected side (ids, categories,
descriptions, expected cells) and digest-checked first.

Model, exact throughout:

    step_unit_cost(step)  = found_faces(step) / expanded_assignments(step)
    cell_faces(step, c)    = failed_assignments(step, c) * step_unit_cost(step)

Arithmetic is ``Fraction``; rounding is half-up (ties away from zero) and
happens only when a value is formatted.

Shape: a plain functional pipeline.  ``build_view`` folds small dict
fragments into one nested view; ``PROBE_GROUPS`` is an explicit tuple of
``(label, extractor)`` pairs, not a decorator registry or a generator
bookkeeping object; reconciliation is row-driven over the claims CSV.

Writes ``docs/evidence/data/dyn-749-dyn710-recount-checks.csv`` and exits
1 by design while C182 is the only mismatch.  CSV-only and local: no
corpus, OCCT, STEP, runtime JSONL or held-out v2 data is touched.
"""

from __future__ import annotations

import csv
import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from typing import Mapping

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs" / "evidence"
DATA = EVIDENCE / "data"
DYN141_NOTE = EVIDENCE / "2026-12-12-dyn-141-tr1700-export-gap.md"
CLAIMS_CSV = DATA / "dyn-344-dyn275-recount-checks.csv"
OUTPUT_CSV = DATA / "dyn-749-dyn710-recount-checks.csv"
CLAIMS_SHA256 = "936b29eff218640f976ce143e40d46566d3f8770c572305c93dea48439112303"
CSV_COLUMNS = ("check_id", "category", "description", "expected", "observed", "result")

SOURCE_FILES = (
    "issue83-wave6-per-step.csv",
    "issue83-wave6-summary.csv",
    "catia-step-oracle-join.csv",
    "dyn-125-dev-taxonomy.csv",
    "dyn-126-summary.csv",
    "dyn-127-run-summary.csv",
    "dyn-128-edge-spline-parts.csv",
    "dyn-134-far-summary.csv",
)
FIXTURE_FILES = (
    "dyn-141-per-step.csv",
    "dyn-141-per-step-cause.csv",
    "dyn-141-cause-ranking.csv",
    "dyn-141-dev-compare.csv",
    "dyn-185-dyn141-recount-checks.csv",
)
CAUSE_ORDER = (
    "no-closed-shell",
    "unfitted-faces",
    "edge-spline-exceeded",
    "loop-role-undecided",
    "corner-refit-degenerate",
    "corner-refit-shift-exceeded",
    "timeout",
    "unsupported-surface",
)
LIVE_CAUSES = CAUSE_ORDER[:3]


# -- IO -------------------------------------------------------------------


def load(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def section_counts(tables: Mapping[str, list[dict[str, str]]],
                   section: str) -> dict[str, int]:
    return {row["key"]: int(row["wave6_count"])
            for row in tables["issue83-wave6-summary.csv"]
            if row["section"] == section}


# -- exact decimal text ---------------------------------------------------


def _rounded_units(value: Fraction | int, places: int) -> tuple[int, str]:
    """Half-up (ties away from zero) integer units at ``places`` decimals."""
    number = abs(Fraction(value))
    units, rest = divmod(number.numerator * 10**places, number.denominator)
    if rest * 2 >= number.denominator:
        units += 1
    return units, "-" if Fraction(value) < 0 else ""


def fixed(value: Fraction | int, places: int) -> str:
    units, sign = _rounded_units(value, places)
    if places == 0:
        return f"{sign}{units}"
    scale = 10**places
    return f"{sign}{units // scale}.{units % scale:0{places}d}"


def trimmed(value: Fraction | int) -> str:
    text = fixed(value, 10)
    return text.rstrip("0").rstrip(".") if "." in text else text


# -- source grid ----------------------------------------------------------


@dataclass(frozen=True)
class Step:
    name: str
    oracle_faces: int
    wave6_oracle: int
    found_faces: int
    assignments: int
    parts: int
    exported: int
    failed: int
    causes: tuple[tuple[str, int], ...]

    @property
    def unit_cost(self) -> Fraction:
        return Fraction(self.found_faces, self.assignments)


def parse_causes(cell: str) -> Counter[str]:
    tally: Counter[str] = Counter()
    for entry in filter(None, cell.split(";")):
        cause, _, count = entry.rpartition(":")
        tally[cause] += int(count)
    return tally


def step_rows(tables: Mapping[str, list[dict[str, str]]]) -> dict[str, Step]:
    join_rows = tables["catia-step-oracle-join.csv"]
    oracle: Counter[str] = Counter()
    found: Counter[str] = Counter()
    expanded: Counter[str] = Counter()
    for row in join_rows:
        step = row["step_file"]
        faces = int(row["n_faces"])
        oracle[step] += faces
        if row["catpart_found"] != "1":
            continue
        found[step] += faces
        expanded[step] += sum(1 for stem in row["catpart_stem"].split(";") if stem)

    steps: dict[str, Step] = {}
    for row in tables["issue83-wave6-per-step.csv"]:
        name = row["step_file"]
        steps[name] = Step(
            name=name,
            oracle_faces=oracle[name],
            wave6_oracle=int(row["oracle_faces_total"]),
            found_faces=found[name],
            assignments=expanded[name],
            parts=int(row["parts_total"]),
            exported=int(row["parts_exported"]),
            failed=int(row["parts_failed"]),
            causes=tuple(sorted(parse_causes(row["part_failure_causes"]).items())),
        )
    if set(steps) != set(oracle):
        raise SystemExit("wave-6 rows and oracle join cover different STEP sets")
    return steps


def cell_rows(steps: Mapping[str, Step]) -> dict[tuple[str, str], tuple[int, Fraction]]:
    return {(step.name, cause): (count, count * step.unit_cost)
            for step in steps.values()
            for cause, count in step.causes}


def cause_totals(cells: Mapping[tuple[str, str], tuple[int, Fraction]]) -> dict:
    failed: Counter[str] = Counter()
    faces: dict[str, Fraction] = defaultdict(Fraction)
    for (_, cause), (count, estimate) in cells.items():
        failed[cause] += count
        faces[cause] += estimate
    by_faces = sorted(faces, key=lambda cause: (-faces[cause], cause))
    by_failed = sorted(failed, key=lambda cause: (-failed[cause], cause))
    return {
        "failed": failed,
        "faces": faces,
        "by_faces": by_faces,
        "by_failed": by_failed,
        "rank": {cause: index + 1 for index, cause in enumerate(by_faces)},
        "total_failed": sum(failed.values()),
    }


def recovery_and_scope(tables: Mapping[str, list[dict[str, str]]],
                       ) -> tuple[dict[str, Fraction], dict[str, Fraction]]:
    dyn126 = {row["population"]: row for row in tables["dyn-126-summary.csv"]}
    dyn134 = {row["metric"]: row["value"] for row in tables["dyn-134-far-summary.csv"]}
    sample = int(dyn126["cohort_no_closed_shell"]["sample_size"])
    gained = int(dyn126["cohort_no_closed_shell"]["gained_exact"])
    in_solid = int(dyn134["far_groups_in_solids"])
    h1 = (int(dyn134["subfamily_h1_decoded_confirmed_in_solid"])
          + int(dyn134["subfamily_h1_decoded_dense_confirmed_in_solid"]))

    recovery = dict.fromkeys(CAUSE_ORDER, Fraction(0))
    recovery["no-closed-shell"] = Fraction(gained, sample)
    scope = dict.fromkeys(CAUSE_ORDER, Fraction(0))
    scope.update({
        "no-closed-shell": Fraction(1),
        "unfitted-faces": Fraction(h1, in_solid),
        "edge-spline-exceeded": Fraction(1),
    })
    return recovery, scope


# -- view -----------------------------------------------------------------


def build_view(tables: Mapping[str, list[dict[str, str]]],
               fixtures: Mapping[str, list[dict[str, str]]]) -> dict:
    steps = step_rows(tables)
    cells = cell_rows(steps)
    causes = cause_totals(cells)
    recovery, scope = recovery_and_scope(tables)
    return {
        "tables": tables,
        "fixtures": fixtures,
        "steps": steps,
        "join_rows": tables["catia-step-oracle-join.csv"],
        "cells": cells,
        "causes": causes,
        "recovery": recovery,
        "scope": scope,
    }


# -- probes ---------------------------------------------------------------


def digest_probes() -> dict[str, str]:
    return {
        **{f"{name} sha256": sha256(DATA / name) for name in SOURCE_FILES},
        **{f"{name} sha256": sha256(DATA / name) for name in FIXTURE_FILES},
        f"{DYN141_NOTE.name} sha256": sha256(DYN141_NOTE),
    }


def population_probes(tables: Mapping[str, list[dict[str, str]]],
                      steps: Mapping[str, Step]) -> dict[str, str]:
    join_rows = tables["catia-step-oracle-join.csv"]
    parts = sum(step.parts for step in steps.values())
    exported = sum(step.exported for step in steps.values())
    failed = sum(step.failed for step in steps.values())
    oracle = sum(step.oracle_faces for step in steps.values())
    found = sum(step.found_faces for step in steps.values())
    return {
        "wave6 per-step rows": str(len(steps)),
        "oracle-join rows": str(len(join_rows)),
        "STEP sets equal (join vs wave6)": str(sorted(steps)),
        "assignments (parts_total sum)": str(parts),
        "exported assignments sum": str(exported),
        "failed assignments sum": str(failed),
        "exported+failed": str(exported + failed),
        "exported share pct (4dp)": fixed(Fraction(exported, parts) * 100, 4),
        "join expanded assignments == parts_total per STEP (mismatch count)":
            str(sum(1 for step in steps.values() if step.assignments != step.parts)),
        "join oracle faces == wave6 oracle_faces_total per STEP (mismatch count)":
            str(sum(1 for step in steps.values() if step.oracle_faces != step.wave6_oracle)),
        "oracle faces total": str(oracle),
        "found oracle faces total": str(found),
        "not-found oracle faces total": str(oracle - found),
        "found+not-found == oracle total": str(found + (oracle - found)),
        "join expanded assignments total": str(sum(step.assignments for step in steps.values())),
        "multi-stem join rows total": str(sum(
            1 for row in join_rows
            if sum(1 for stem in row["catpart_stem"].split(";") if stem) > 1)),
        "wave6 summary part_failure total": str(sum(section_counts(tables, "part_failure").values())),
        "missing_solid_export faces (wave6 summary)": str(
            section_counts(tables, "unmatched_reason")["missing_solid_export"]),
    }


def per_step_probes(steps: Mapping[str, Step]) -> dict[str, str]:
    probes: dict[str, str] = {}
    for name in sorted(steps):
        step = steps[name]
        probes.update({
            f"{name} expanded assignments": str(step.assignments),
            f"{name} found oracle faces": str(step.found_faces),
            f"{name} faces/assignment (4dp)": fixed(step.unit_cost, 4),
            f"{name} estimated faces behind failed (4dp)": fixed(step.failed * step.unit_cost, 4),
            f"{name} parts_exported": str(step.exported),
            f"{name} parts_failed": str(step.failed),
        })
    return probes


def cell_probes(cells: Mapping[tuple[str, str], tuple[int, Fraction]],
                fixtures: Mapping[str, list[dict[str, str]]]) -> dict[str, str]:
    published = fixtures["dyn-141-per-step-cause.csv"]
    empty = (0, Fraction(0))
    return {
        "(STEP,cause) groups recomputed": str(len(cells)),
        "(STEP,cause) set": str(sorted(cells)),
        "(STEP,cause) count cells vs dyn-141 csv (mismatch count)": str(sum(
            1 for row in published
            if cells.get((row["step_file"], row["cause"]), empty)[0]
            != int(row["failed_assignments"]))),
        "(STEP,cause) faces cells vs dyn-141 csv 4dp (mismatch count)": str(sum(
            1 for row in published
            if fixed(cells.get((row["step_file"], row["cause"]), empty)[1], 4)
            != row["estimated_oracle_faces_behind_cause"])),
    }


def cause_probes(tables: Mapping[str, list[dict[str, str]]],
                 causes: Mapping, recovery: Mapping[str, Fraction],
                 scope: Mapping[str, Fraction]) -> dict[str, str]:
    summary = section_counts(tables, "part_failure")
    probes = {
        "cause set": str(sorted(causes["failed"])),
        "cause counts sum": str(causes["total_failed"]),
    }
    for cause in CAUSE_ORDER:
        estimate = causes["faces"][cause]
        cause_scope = scope[cause]
        probes.update({
            f"{cause} failed assignments": str(causes["failed"][cause]),
            f"{cause} wave6-summary part_failure count": str(summary.get(cause)),
            f"{cause} estimated faces (4dp)": fixed(estimate, 4),
            f"{cause} share of failed (9dp)": fixed(
                Fraction(causes["failed"][cause], causes["total_failed"]), 9),
            f"{cause} rank by estimated faces": str(causes["rank"][cause]),
            f"{cause} faces at measured ticket rate (4dp)": fixed(
                estimate * recovery[cause], 4),
            f"{cause} faces in design scope (4dp)": fixed(estimate * cause_scope, 4),
            f"{cause} faces outside design scope (4dp)": fixed(
                estimate - estimate * cause_scope, 4),
            f"{cause} design scope fraction": trimmed(cause_scope),
            f"{cause} measured recovery fraction": trimmed(recovery[cause]),
        })
    return probes


def ranking_probes(causes: Mapping) -> dict[str, str]:
    faces, failed = causes["faces"], causes["failed"]
    pairs = list(combinations(causes["by_failed"], 2))
    strict = [(a, b) for a, b in pairs if failed[a] > failed[b]]
    ties = [(a, b) for a, b in pairs if failed[a] == failed[b]]
    flipped = [(a, b) for a, b in strict if faces[a] < faces[b]]
    pair = flipped[0] if flipped else None
    top3 = sum(failed[cause] for cause in LIVE_CAUSES)
    return {
        "full cause order by estimated faces": ">".join(causes["by_faces"]),
        "full cause order by failed assignments": ">".join(causes["by_failed"]),
        "top-3 order by estimated faces": ">".join(causes["by_faces"][:3]),
        "top-3 assignments (279+130+88)": str(top3),
        "top-3 share of 507 pct (4dp)": fixed(
            Fraction(top3, causes["total_failed"]) * 100, 4),
        "strict failed-assignment order pairs": str(len(strict)),
        "pairs with equal failed counts (not ordered)": str(len(ties)),
        "only strict count-order pair whose faces order is reversed":
            ">".join(pair) if pair else "",
        "that pair's order by estimated faces":
            ">".join(sorted(pair, key=lambda cause: -faces[cause])) if pair else "",
        "dyn-141 Límites ll.196-199: strict count-order pairs whose "
        "estimated-faces order agrees": f"{len(strict) - len(flipped)}/{len(strict)}",
    }


def pool_probes(tables: Mapping[str, list[dict[str, str]]],
                steps: Mapping[str, Step], causes: Mapping,
                fixtures: Mapping[str, list[dict[str, str]]]) -> dict[str, str]:
    by_step = sum((Fraction(step.failed) * step.unit_cost
                   for step in steps.values()), Fraction(0))
    by_cause = sum(causes["faces"].values(), Fraction(0))
    rounded = sum((Fraction(row["estimated_faces_behind_failed"])
                   for row in fixtures["dyn-141-per-step.csv"]), Fraction(0))
    missing = section_counts(tables, "unmatched_reason")["missing_solid_export"]
    return {
        "failed pool, by STEP route (4dp)": fixed(by_step, 4),
        "failed pool, by cause route (4dp)": fixed(by_cause, 4),
        "dyn-141 rounded per-STEP cells sum (4dp)": fixed(rounded, 4),
        "420361 missing_solid_export minus failed pool (4dp)": fixed(
            Fraction(missing) - by_cause, 4),
    }


def residual_probes(causes: Mapping) -> dict[str, str]:
    rest = [cause for cause in CAUSE_ORDER if cause not in LIVE_CAUSES]
    count = sum(causes["failed"][cause] for cause in rest)
    faces = sum((causes["faces"][cause] for cause in rest), Fraction(0))
    return {
        "causes without a live ticket": str(len(rest)),
        "assignments in residual causes": str(count),
        "residual estimated faces (4dp)": fixed(faces, 4),
        "residual share of 507 pct (4dp)": fixed(
            Fraction(count, causes["total_failed"]) * 100, 4),
    }


def dev_probes(tables: Mapping[str, list[dict[str, str]]], causes: Mapping,
               fixtures: Mapping[str, list[dict[str, str]]]) -> dict[str, str]:
    rows = tables["dyn-125-dev-taxonomy.csv"]
    total = sum(int(row["count"]) for row in rows)
    exact = sum(int(row["count"]) for row in rows if row["status"] == "exact_ok")
    non_exact = total - exact
    parts: Counter[str] = Counter()
    statuses: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        if row["status"] == "exact_ok":
            continue
        parts[row["primary_cause"]] += int(row["count"])
        statuses[row["primary_cause"]].add(row["status"])
    top3 = sum(parts[cause] for cause in LIVE_CAUSES)
    compare = fixtures["dyn-141-dev-compare.csv"]
    probes = {
        "dev taxonomy parts total": str(total),
        "dev exact_ok parts": str(exact),
        "dev non-exact denominator": str(non_exact),
        "dev exact_ok pct (4dp)": fixed(Fraction(exact, total) * 100, 4),
        "dev top-3 count": str(top3),
        "dev top-3 share pct (4dp)": fixed(Fraction(top3, non_exact) * 100, 4),
        "dyn-141 dev-compare rows": str(len(compare)),
        "dyn-141 dev-compare has no exact_ok row":
            str(all(row["cause"] != "exact_ok" for row in compare)),
    }
    for cause in CAUSE_ORDER:
        tr_share = Fraction(causes["failed"][cause], causes["total_failed"])
        dev_share = Fraction(parts.get(cause, 0), non_exact)
        probes.update({
            f"{cause} TR failed assignments": str(causes["failed"][cause]),
            f"{cause} dev parts": str(parts.get(cause, 0)),
            f"{cause} TR share (9dp)": fixed(tr_share, 9),
            f"{cause} dev share (9dp)": fixed(dev_share, 9),
            f"{cause} share delta pp (8dp)": fixed(
                tr_share * 100 - dev_share * 100, 8),
            f"{cause} in dev taxonomy": str(int(parts.get(cause, 0) > 0)),
            f"{cause} dev statuses": ";".join(sorted(statuses.get(cause, ()))),
        })
    return probes


def ticket_probes(tables: Mapping[str, list[dict[str, str]]],
                  causes: Mapping) -> dict[str, str]:
    dyn126 = {row["population"]: row for row in tables["dyn-126-summary.csv"]}
    dyn127 = {row["metric"]: row["value"] for row in tables["dyn-127-run-summary.csv"]}
    dyn134 = {row["metric"]: row["value"] for row in tables["dyn-134-far-summary.csv"]}
    census = tables["dyn-128-edge-spline-parts.csv"]
    sample = int(dyn126["cohort_no_closed_shell"]["sample_size"])
    gained = int(dyn126["cohort_no_closed_shell"]["gained_exact"])
    far_in_solid = int(dyn134["far_groups_in_solids"])
    h1 = (int(dyn134["subfamily_h1_decoded_confirmed_in_solid"])
          + int(dyn134["subfamily_h1_decoded_dense_confirmed_in_solid"]))
    unfitted = causes["faces"]["unfitted-faces"]
    in_scope = unfitted * Fraction(h1, far_in_solid)
    return {
        "dyn-126 no-closed-shell sample size": str(sample),
        "dyn-126 no-closed-shell gained exact": str(gained),
        "dyn-126 measured rate": f"{gained}/{sample}",
        "no-closed-shell faces at 6/100 (4dp)": fixed(
            causes["faces"]["no-closed-shell"] * Fraction(gained, sample), 4),
        "dyn-127 unfitted sample parts": dyn127["cohort_sample_parts"],
        "dyn-127 unfitted gained exact": dyn127["cohort_gained_exact"],
        "dyn-127 measured rate": f"{dyn127['cohort_gained_exact']}/{dyn127['cohort_sample_parts']}",
        "dyn-127 fit_complete (intermediate, not exact)": dyn127["cohort_fit_complete"],
        "dyn-127 far-bearing parts": dyn127["cohort_n_class_far_above_tolerance"],
        "dyn-134 sampled far parts": str(int(dyn134["sampled_parts"])),
        "dyn-134 far parts equals dyn-127 far cohort": str(int(dyn134["population_far_parts"])),
        "dyn-134 far groups": str(int(dyn134["far_groups"])),
        "dyn-134 in-solid far groups": str(far_in_solid),
        "dyn-134 in-solid + outside far groups": str(
            far_in_solid + int(dyn134["far_groups_outside_solids"])),
        "dyn-134p2 H1 in-solid groups": str(h1),
        "dyn-134p2 H1 scope groups": f"{h1}/{far_in_solid}",
        "dyn-134p2 H1 scope fraction (10dp)": fixed(Fraction(h1, far_in_solid), 10),
        "unfitted faces in dyn-134p2 scope (4dp)": fixed(in_scope, 4),
        "unfitted faces outside dyn-134p2 scope (4dp)": fixed(unfitted - in_scope, 4),
        "dyn-128 edge-spline census parts": str(len(census)),
        "dyn-128 census refused parts": str(
            sum(1 for row in census if row["status"] == "refused")),
    }


def md_compart_probes(steps: Mapping[str, Step],
                      cells: Mapping[tuple[str, str], tuple[int, Fraction]],
                      ) -> dict[str, str]:
    step = steps["MD-Compart-02A-mtu"]
    count, estimate = cells[("MD-Compart-02A-mtu", "loop-role-undecided")]
    loop_faces = sum((value for (_, cause), (_, value) in cells.items()
                      if cause == "loop-role-undecided"), Fraction(0))
    return {
        "MD-Compart found faces": str(step.found_faces),
        "MD-Compart expanded assignments": str(step.assignments),
        "MD-Compart faces/assignment (4dp)": fixed(step.unit_cost, 4),
        "MD-Compart loop-role assignments": str(count),
        "MD-Compart loop-role faces (4dp)": fixed(estimate, 4),
        "MD-Medio loop-role faces (4dp)": fixed(
            cells[("MD-Medio-Stern", "loop-role-undecided")][1], 4),
        "MD-MTU loop-role faces (4dp)": fixed(
            cells[("MD-MTU-16V-652-MB81", "loop-role-undecided")][1], 4),
        "loop-role assignments": str(sum(
            count for (_, cause), (count, _) in cells.items()
            if cause == "loop-role-undecided")),
        "loop-role STEPs": str(len({name for (name, cause) in cells
                                    if cause == "loop-role-undecided"})),
        "loop-role total faces (4dp)": fixed(loop_faces, 4),
        "MD-Compart share of loop-role faces pct (4dp)": fixed(
            estimate / loop_faces * 100, 4),
    }


def dyn185_probes(fixtures: Mapping[str, list[dict[str, str]]],
                  cells: Mapping[tuple[str, str], tuple[int, Fraction]],
                  ) -> dict[str, str]:
    rows = fixtures["dyn-185-dyn141-recount-checks.csv"]
    bad = [row for row in rows if row["result"] != "MATCH"]
    return {
        "dyn-185 checks rows": str(len(rows)),
        "dyn-185 MATCH rows": str(sum(1 for row in rows if row["result"] == "MATCH")),
        "dyn-185 MISMATCH rows": str(len(bad)),
        "dyn-185 mismatch id/category":
            f"{bad[0]['check_id']}/{bad[0]['category']}" if len(bad) == 1 else "unexpected",
        "dyn-185 C109 observed equals derived MD-Compart loop-role cell (4dp)":
            fixed(cells[("MD-Compart-02A-mtu", "loop-role-undecided")][1], 4)
            if len(bad) == 1 else "missing",
    }


def reconcile(claims: list[dict[str, str]], view: dict) -> list[dict[str, str]]:
    observed: dict[str, str] = {}
    fragments = [
        digest_probes(),
        population_probes(view["tables"], view["steps"]),
        per_step_probes(view["steps"]),
        cell_probes(view["cells"], view["fixtures"]),
        cause_probes(view["tables"], view["causes"], view["recovery"], view["scope"]),
        ranking_probes(view["causes"]),
        pool_probes(view["tables"], view["steps"], view["causes"], view["fixtures"]),
        residual_probes(view["causes"]),
        dev_probes(view["tables"], view["causes"], view["fixtures"]),
        ticket_probes(view["tables"], view["causes"]),
        md_compart_probes(view["steps"], view["cells"]),
        dyn185_probes(view["fixtures"], view["cells"]),
    ]
    for fragment in fragments:
        for label, value in fragment.items():
            if label in observed:
                raise SystemExit(f"duplicate check label: {label!r}")
            observed[label] = value

    declared = {row["description"] for row in claims}
    if declared != set(observed):
        raise SystemExit(
            "check structure drift: "
            f"missing={sorted(declared - set(observed))} "
            f"extra={sorted(set(observed) - declared)}")
    return [{
        "check_id": row["check_id"],
        "category": row["category"],
        "description": row["description"],
        "expected": row["expected"],
        "observed": observed[row["description"]],
        "result": "MATCH" if row["expected"] == observed[row["description"]] else "MISMATCH",
    } for row in claims]


def main() -> int:
    if sha256(CLAIMS_CSV) != CLAIMS_SHA256:
        raise SystemExit("expected checks CSV digest changed")
    claims = load(CLAIMS_CSV.name)
    tables = {name: load(name) for name in SOURCE_FILES}
    fixtures = {name: load(name) for name in FIXTURE_FILES}
    rows = reconcile(claims, build_view(tables, fixtures))

    OUTPUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_CSV.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=CSV_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    tally = Counter(row["result"] for row in rows)
    print(f"dyn-749 recount of dyn-710: {len(rows)} checks, {tally['MATCH']} MATCH, "
          f"{tally['MISMATCH']} MISMATCH")
    for row in rows:
        if row["result"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']} [{row['category']}] "
                  f"{row['description']}: expected {row['expected']}, "
                  f"observed {row['observed']}")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
