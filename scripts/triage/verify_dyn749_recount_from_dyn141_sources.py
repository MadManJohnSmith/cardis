#!/usr/bin/env python3
"""dyn-771: independent recount of dyn-749's recount of dyn-710.

dyn-749 re-derived dyn-141's TR-1700 export-gap numbers and published 291
checks: 290 MATCH plus one deliberate MISMATCH (C182, the prose of dyn-141's
Limites section), in a checks CSV byte-identical to the one dyn-710 had
published (sha256 936b29ef...).  This script repeats that derivation from
dyn-141's eight committed source CSVs alone, using exact ``Fraction``
arithmetic.  It never reads dyn-749's note or checks CSV as an input: the
expected side is dyn-344's checks CSV, committed on main and digest-checked
before use, and dyn-749's artifacts are only bytes to compare against at the
very end (``--against``).

Model, exact throughout:

    step_unit_cost(step)  = found_faces(step) / expanded_assignments(step)
    cell_faces(step, c)    = failed_assignments(step, c) * step_unit_cost(step)

Rounding is half-up (ties away from zero) and happens only when a value is
formatted.

Architecture: an object graph rather than a functional pipeline.  ``Reckoning``
derives the grid once; each block of observations is a ``View`` subclass with
an ``entries()`` method; ``Checkbook.settle`` matches observations against the
claims by description, popping as it goes and rejecting leftovers.

Writes ``docs/evidence/data/dyn-771-dyn749-recount-checks.csv`` and exits 1 by
design while C182 is the only mismatch.  CSV-only and local: no corpus, OCCT,
STEP, runtime JSONL or held-out v2 data is touched.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs" / "evidence"
DATA = EVIDENCE / "data"
DYN141_NOTE = EVIDENCE / "2026-12-12-dyn-141-tr1700-export-gap.md"
CLAIMS_CSV = DATA / "dyn-344-dyn275-recount-checks.csv"
OUTPUT_CSV = DATA / "dyn-771-dyn749-recount-checks.csv"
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


# -- IO and exact text ----------------------------------------------------


def load(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fixed(value: Fraction | int, places: int) -> str:
    """Half-up (ties away from zero) decimal text at ``places`` decimals."""
    scaled = abs(Fraction(value)) * 10**places
    units, rest = divmod(scaled.numerator, scaled.denominator)
    if 2 * rest >= scaled.denominator:
        units += 1
    sign = "-" if value < 0 else ""
    if not places:
        return f"{sign}{units}"
    whole, decimals = divmod(units, 10**places)
    return f"{sign}{whole}.{decimals:0{places}d}"


def trimmed(value: Fraction | int) -> str:
    text = fixed(value, 10)
    return text.rstrip("0").rstrip(".") if "." in text else text


def parse_causes(cell: str) -> Counter[str]:
    tally: Counter[str] = Counter()
    for entry in filter(None, cell.split(";")):
        cause, _, count = entry.rpartition(":")
        tally[cause] += int(count)
    return tally


# -- derived grid ---------------------------------------------------------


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


@dataclass(frozen=True)
class CauseTally:
    failed: Counter
    faces: dict[str, Fraction]
    by_faces: tuple[str, ...]
    by_failed: tuple[str, ...]
    rank: dict[str, int]
    total: int


class Reckoning:
    """The TR-1700 grid, derived once from the eight source CSVs."""

    def __init__(self, tables: dict[str, list[dict[str, str]]],
                 fixtures: dict[str, list[dict[str, str]]]) -> None:
        self.tables = tables
        self.fixtures = fixtures
        self.steps = self._steps()
        self.cells = self._cells()
        self.causes = self._cause_tally()
        self.recovery, self.scope = self._coverage()

    def _steps(self) -> dict[str, Step]:
        oracle: Counter[str] = Counter()
        found: Counter[str] = Counter()
        expanded: Counter[str] = Counter()
        for row in self.tables["catia-step-oracle-join.csv"]:
            step = row["step_file"]
            faces = int(row["n_faces"])
            oracle[step] += faces
            if row["catpart_found"] != "1":
                continue
            found[step] += faces
            expanded[step] += sum(1 for stem in row["catpart_stem"].split(";") if stem)

        steps: dict[str, Step] = {}
        for row in self.tables["issue83-wave6-per-step.csv"]:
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

    def _cells(self) -> dict[tuple[str, str], tuple[int, Fraction]]:
        return {(step.name, cause): (count, count * step.unit_cost)
                for step in self.steps.values()
                for cause, count in step.causes}

    def _cause_tally(self) -> CauseTally:
        failed: Counter[str] = Counter()
        faces: dict[str, Fraction] = defaultdict(Fraction)
        for (_, cause), (count, estimate) in self.cells.items():
            failed[cause] += count
            faces[cause] += estimate
        by_faces = tuple(sorted(faces, key=lambda cause: (-faces[cause], cause)))
        by_failed = tuple(sorted(failed, key=lambda cause: (-failed[cause], cause)))
        return CauseTally(
            failed=failed,
            faces=dict(faces),
            by_faces=by_faces,
            by_failed=by_failed,
            rank={cause: index + 1 for index, cause in enumerate(by_faces)},
            total=sum(failed.values()),
        )

    def _coverage(self) -> tuple[dict[str, Fraction], dict[str, Fraction]]:
        dyn126 = {row["population"]: row for row in self.tables["dyn-126-summary.csv"]}
        dyn134 = {row["metric"]: row["value"] for row in self.tables["dyn-134-far-summary.csv"]}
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

    def section(self, section: str) -> dict[str, int]:
        return {row["key"]: int(row["wave6_count"])
                for row in self.tables["issue83-wave6-summary.csv"]
                if row["section"] == section}


# -- observation views ----------------------------------------------------


class View:
    """One labelled block of observations."""

    def entries(self) -> dict[str, str]:
        raise NotImplementedError


class HashView(View):
    def entries(self) -> dict[str, str]:
        values = {}
        for name in (*SOURCE_FILES, *FIXTURE_FILES):
            values[f"{name} sha256"] = sha256(DATA / name)
        values[f"{DYN141_NOTE.name} sha256"] = sha256(DYN141_NOTE)
        return values


class PopulationView(View):
    def __init__(self, reckoning: Reckoning) -> None:
        self.r = reckoning

    def entries(self) -> dict[str, str]:
        steps = self.r.steps
        join_rows = self.r.tables["catia-step-oracle-join.csv"]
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
            "join expanded assignments total": str(
                sum(step.assignments for step in steps.values())),
            "multi-stem join rows total": str(sum(
                1 for row in join_rows
                if sum(1 for stem in row["catpart_stem"].split(";") if stem) > 1)),
            "wave6 summary part_failure total": str(
                sum(self.r.section("part_failure").values())),
            "missing_solid_export faces (wave6 summary)": str(
                self.r.section("unmatched_reason")["missing_solid_export"]),
        }


class PerStepView(View):
    def __init__(self, reckoning: Reckoning) -> None:
        self.r = reckoning

    def entries(self) -> dict[str, str]:
        values: dict[str, str] = {}
        for name in sorted(self.r.steps):
            step = self.r.steps[name]
            values.update({
                f"{name} expanded assignments": str(step.assignments),
                f"{name} found oracle faces": str(step.found_faces),
                f"{name} faces/assignment (4dp)": fixed(step.unit_cost, 4),
                f"{name} estimated faces behind failed (4dp)":
                    fixed(step.failed * step.unit_cost, 4),
                f"{name} parts_exported": str(step.exported),
                f"{name} parts_failed": str(step.failed),
            })
        return values


class CellView(View):
    def __init__(self, reckoning: Reckoning) -> None:
        self.r = reckoning

    def entries(self) -> dict[str, str]:
        cells = self.r.cells
        published = self.r.fixtures["dyn-141-per-step-cause.csv"]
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


class CauseView(View):
    def __init__(self, reckoning: Reckoning) -> None:
        self.r = reckoning

    def entries(self) -> dict[str, str]:
        tally = self.r.causes
        summary = self.r.section("part_failure")
        values = {
            "cause set": str(sorted(tally.failed)),
            "cause counts sum": str(tally.total),
        }
        for cause in CAUSE_ORDER:
            estimate = tally.faces[cause]
            cause_scope = self.r.scope[cause]
            values.update({
                f"{cause} failed assignments": str(tally.failed[cause]),
                f"{cause} wave6-summary part_failure count": str(summary.get(cause)),
                f"{cause} estimated faces (4dp)": fixed(estimate, 4),
                f"{cause} share of failed (9dp)": fixed(
                    Fraction(tally.failed[cause], tally.total), 9),
                f"{cause} rank by estimated faces": str(tally.rank[cause]),
                f"{cause} faces at measured ticket rate (4dp)": fixed(
                    estimate * self.r.recovery[cause], 4),
                f"{cause} faces in design scope (4dp)": fixed(estimate * cause_scope, 4),
                f"{cause} faces outside design scope (4dp)": fixed(
                    estimate - estimate * cause_scope, 4),
                f"{cause} design scope fraction": trimmed(cause_scope),
                f"{cause} measured recovery fraction": trimmed(self.r.recovery[cause]),
            })
        return values


class RankingView(View):
    def __init__(self, reckoning: Reckoning) -> None:
        self.r = reckoning

    def entries(self) -> dict[str, str]:
        tally = self.r.causes
        faces, failed = tally.faces, tally.failed
        pairs = list(combinations(tally.by_failed, 2))
        strict = [(a, b) for a, b in pairs if failed[a] > failed[b]]
        ties = [(a, b) for a, b in pairs if failed[a] == failed[b]]
        flipped = [(a, b) for a, b in strict if faces[a] < faces[b]]
        pair = flipped[0] if flipped else None
        top3 = sum(failed[cause] for cause in LIVE_CAUSES)
        return {
            "full cause order by estimated faces": ">".join(tally.by_faces),
            "full cause order by failed assignments": ">".join(tally.by_failed),
            "top-3 order by estimated faces": ">".join(tally.by_faces[:3]),
            "top-3 assignments (279+130+88)": str(top3),
            "top-3 share of 507 pct (4dp)": fixed(Fraction(top3, tally.total) * 100, 4),
            "strict failed-assignment order pairs": str(len(strict)),
            "pairs with equal failed counts (not ordered)": str(len(ties)),
            "only strict count-order pair whose faces order is reversed":
                ">".join(pair) if pair else "",
            "that pair's order by estimated faces":
                ">".join(sorted(pair, key=lambda cause: -faces[cause])) if pair else "",
            "dyn-141 Límites ll.196-199: strict count-order pairs whose "
            "estimated-faces order agrees": f"{len(strict) - len(flipped)}/{len(strict)}",
        }


class PoolView(View):
    def __init__(self, reckoning: Reckoning) -> None:
        self.r = reckoning

    def entries(self) -> dict[str, str]:
        by_step = sum((Fraction(step.failed) * step.unit_cost
                       for step in self.r.steps.values()), Fraction(0))
        by_cause = sum(self.r.causes.faces.values(), Fraction(0))
        rounded = sum((Fraction(row["estimated_faces_behind_failed"])
                       for row in self.r.fixtures["dyn-141-per-step.csv"]), Fraction(0))
        missing = self.r.section("unmatched_reason")["missing_solid_export"]
        return {
            "failed pool, by STEP route (4dp)": fixed(by_step, 4),
            "failed pool, by cause route (4dp)": fixed(by_cause, 4),
            "dyn-141 rounded per-STEP cells sum (4dp)": fixed(rounded, 4),
            "420361 missing_solid_export minus failed pool (4dp)": fixed(
                Fraction(missing) - by_cause, 4),
        }


class ResidualView(View):
    def __init__(self, reckoning: Reckoning) -> None:
        self.r = reckoning

    def entries(self) -> dict[str, str]:
        tally = self.r.causes
        rest = [cause for cause in CAUSE_ORDER if cause not in LIVE_CAUSES]
        count = sum(tally.failed[cause] for cause in rest)
        faces = sum((tally.faces[cause] for cause in rest), Fraction(0))
        return {
            "causes without a live ticket": str(len(rest)),
            "assignments in residual causes": str(count),
            "residual estimated faces (4dp)": fixed(faces, 4),
            "residual share of 507 pct (4dp)": fixed(
                Fraction(count, tally.total) * 100, 4),
        }


class DevView(View):
    def __init__(self, reckoning: Reckoning) -> None:
        self.r = reckoning

    def entries(self) -> dict[str, str]:
        rows = self.r.tables["dyn-125-dev-taxonomy.csv"]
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
        compare = self.r.fixtures["dyn-141-dev-compare.csv"]
        values = {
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
            tr_share = Fraction(self.r.causes.failed[cause], self.r.causes.total)
            dev_share = Fraction(parts.get(cause, 0), non_exact)
            values.update({
                f"{cause} TR failed assignments": str(self.r.causes.failed[cause]),
                f"{cause} dev parts": str(parts.get(cause, 0)),
                f"{cause} TR share (9dp)": fixed(tr_share, 9),
                f"{cause} dev share (9dp)": fixed(dev_share, 9),
                f"{cause} share delta pp (8dp)": fixed(
                    tr_share * 100 - dev_share * 100, 8),
                f"{cause} in dev taxonomy": str(int(parts.get(cause, 0) > 0)),
                f"{cause} dev statuses": ";".join(sorted(statuses.get(cause, ()))),
            })
        return values


class TicketView(View):
    def __init__(self, reckoning: Reckoning) -> None:
        self.r = reckoning

    def entries(self) -> dict[str, str]:
        dyn126 = {row["population"]: row for row in self.r.tables["dyn-126-summary.csv"]}
        dyn127 = {row["metric"]: row["value"]
                  for row in self.r.tables["dyn-127-run-summary.csv"]}
        dyn134 = {row["metric"]: row["value"]
                  for row in self.r.tables["dyn-134-far-summary.csv"]}
        census = self.r.tables["dyn-128-edge-spline-parts.csv"]
        sample = int(dyn126["cohort_no_closed_shell"]["sample_size"])
        gained = int(dyn126["cohort_no_closed_shell"]["gained_exact"])
        far_in_solid = int(dyn134["far_groups_in_solids"])
        h1 = (int(dyn134["subfamily_h1_decoded_confirmed_in_solid"])
              + int(dyn134["subfamily_h1_decoded_dense_confirmed_in_solid"]))
        unfitted = self.r.causes.faces["unfitted-faces"]
        in_scope = unfitted * Fraction(h1, far_in_solid)
        return {
            "dyn-126 no-closed-shell sample size": str(sample),
            "dyn-126 no-closed-shell gained exact": str(gained),
            "dyn-126 measured rate": f"{gained}/{sample}",
            "no-closed-shell faces at 6/100 (4dp)": fixed(
                self.r.causes.faces["no-closed-shell"] * Fraction(gained, sample), 4),
            "dyn-127 unfitted sample parts": dyn127["cohort_sample_parts"],
            "dyn-127 unfitted gained exact": dyn127["cohort_gained_exact"],
            "dyn-127 measured rate":
                f"{dyn127['cohort_gained_exact']}/{dyn127['cohort_sample_parts']}",
            "dyn-127 fit_complete (intermediate, not exact)": dyn127["cohort_fit_complete"],
            "dyn-127 far-bearing parts": dyn127["cohort_n_class_far_above_tolerance"],
            "dyn-134 sampled far parts": str(int(dyn134["sampled_parts"])),
            "dyn-134 far parts equals dyn-127 far cohort":
                str(int(dyn134["population_far_parts"])),
            "dyn-134 far groups": str(int(dyn134["far_groups"])),
            "dyn-134 in-solid far groups": str(far_in_solid),
            "dyn-134 in-solid + outside far groups": str(
                far_in_solid + int(dyn134["far_groups_outside_solids"])),
            "dyn-134p2 H1 in-solid groups": str(h1),
            "dyn-134p2 H1 scope groups": f"{h1}/{far_in_solid}",
            "dyn-134p2 H1 scope fraction (10dp)":
                fixed(Fraction(h1, far_in_solid), 10),
            "unfitted faces in dyn-134p2 scope (4dp)": fixed(in_scope, 4),
            "unfitted faces outside dyn-134p2 scope (4dp)": fixed(unfitted - in_scope, 4),
            "dyn-128 edge-spline census parts": str(len(census)),
            "dyn-128 census refused parts": str(
                sum(1 for row in census if row["status"] == "refused")),
        }


class MdCompartView(View):
    def __init__(self, reckoning: Reckoning) -> None:
        self.r = reckoning

    def entries(self) -> dict[str, str]:
        step = self.r.steps["MD-Compart-02A-mtu"]
        count, estimate = self.r.cells[("MD-Compart-02A-mtu", "loop-role-undecided")]
        loop_faces = sum((value for (_, cause), (_, value) in self.r.cells.items()
                          if cause == "loop-role-undecided"), Fraction(0))
        return {
            "MD-Compart found faces": str(step.found_faces),
            "MD-Compart expanded assignments": str(step.assignments),
            "MD-Compart faces/assignment (4dp)": fixed(step.unit_cost, 4),
            "MD-Compart loop-role assignments": str(count),
            "MD-Compart loop-role faces (4dp)": fixed(estimate, 4),
            "MD-Medio loop-role faces (4dp)": fixed(
                self.r.cells[("MD-Medio-Stern", "loop-role-undecided")][1], 4),
            "MD-MTU loop-role faces (4dp)": fixed(
                self.r.cells[("MD-MTU-16V-652-MB81", "loop-role-undecided")][1], 4),
            "loop-role assignments": str(sum(
                count for (_, cause), (count, _) in self.r.cells.items()
                if cause == "loop-role-undecided")),
            "loop-role STEPs": str(len({name for (name, cause) in self.r.cells
                                        if cause == "loop-role-undecided"})),
            "loop-role total faces (4dp)": fixed(loop_faces, 4),
            "MD-Compart share of loop-role faces pct (4dp)":
                fixed(estimate / loop_faces * 100, 4),
        }


class Dyn185View(View):
    def __init__(self, reckoning: Reckoning) -> None:
        self.r = reckoning

    def entries(self) -> dict[str, str]:
        rows = self.r.fixtures["dyn-185-dyn141-recount-checks.csv"]
        bad = [row for row in rows if row["result"] != "MATCH"]
        cell = self.r.cells[("MD-Compart-02A-mtu", "loop-role-undecided")][1]
        return {
            "dyn-185 checks rows": str(len(rows)),
            "dyn-185 MATCH rows": str(sum(1 for row in rows if row["result"] == "MATCH")),
            "dyn-185 MISMATCH rows": str(len(bad)),
            "dyn-185 mismatch id/category":
                f"{bad[0]['check_id']}/{bad[0]['category']}" if len(bad) == 1 else "unexpected",
            "dyn-185 C109 observed equals derived MD-Compart loop-role cell (4dp)":
                fixed(cell, 4) if len(bad) == 1 else "missing",
        }


# -- settlement -----------------------------------------------------------


class Checkbook:
    """Claims indexed by description; each observation is settled once."""

    def __init__(self, claims: list[dict[str, str]]) -> None:
        self.claims = claims

    def settle(self, observations: dict[str, str]) -> list[dict[str, str]]:
        remaining = dict(observations)
        rows = []
        for claim in self.claims:
            label = claim["description"]
            if label not in remaining:
                raise SystemExit(
                    f"no observation for claim {claim['check_id']}: {label!r}")
            observed = remaining.pop(label)
            rows.append({
                "check_id": claim["check_id"],
                "category": claim["category"],
                "description": label,
                "expected": claim["expected"],
                "observed": observed,
                "result": "MATCH" if claim["expected"] == observed else "MISMATCH",
            })
        if remaining:
            raise SystemExit(f"observations without a claim: {sorted(remaining)}")
        return rows


def views(reckoning: Reckoning) -> tuple[View, ...]:
    return (
        HashView(),
        PopulationView(reckoning),
        PerStepView(reckoning),
        CellView(reckoning),
        CauseView(reckoning),
        RankingView(reckoning),
        PoolView(reckoning),
        ResidualView(reckoning),
        DevView(reckoning),
        TicketView(reckoning),
        MdCompartView(reckoning),
        Dyn185View(reckoning),
    )


def observations(reckoning: Reckoning) -> dict[str, str]:
    merged: dict[str, str] = {}
    for view in views(reckoning):
        for label, value in view.entries().items():
            if label in merged:
                raise SystemExit(f"duplicate observation label: {label!r}")
            merged[label] = value
    return merged


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--against", type=Path, metavar="CSV",
        help="compare the written CSV bytes with another checks CSV; never read as input")
    args = parser.parse_args()

    if sha256(CLAIMS_CSV) != CLAIMS_SHA256:
        raise SystemExit("expected checks CSV digest changed")
    claims = load(CLAIMS_CSV.name)
    tables = {name: load(name) for name in SOURCE_FILES}
    fixtures = {name: load(name) for name in FIXTURE_FILES}
    rows = Checkbook(claims).settle(observations(Reckoning(tables, fixtures)))

    OUTPUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_CSV.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=CSV_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    tally = Counter(row["result"] for row in rows)
    print(f"dyn-771 recount of dyn-749: {len(rows)} checks, {tally['MATCH']} MATCH, "
          f"{tally['MISMATCH']} MISMATCH; {OUTPUT_CSV.name} sha256 {sha256(OUTPUT_CSV)}")
    for row in rows:
        if row["result"] == "MISMATCH":
            print(f"MISMATCH {row['check_id']} [{row['category']}] {row['description']}: "
                  f"expected {row['expected']}, observed {row['observed']}")
    if args.against is not None:
        same = args.against.read_bytes() == OUTPUT_CSV.read_bytes()
        print(f"against {args.against}: {'byte-identical' if same else 'DIFFERS'}")
    return 1 if tally["MISMATCH"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
