#!/usr/bin/env python3
"""Mechanical check of the dyn-26 Issue #83 verdict CSVs (CI-safe).

The verdict run (``issue83_verdict.py``) writes two committed CSVs and the
evidence note quotes them.  This checker re-derives every aggregate from
the rows themselves, so no prose figure can drift from the data:

* ``issue83-verdict-per-step.csv`` -- one row per TR-1700 reference STEP;
* ``issue83-verdict-summary.csv`` -- long format ``section,key,count,fraction``.

Enforced, with the headers imported from ``issue83_verdict`` (never
duplicated):

1. **Composability** -- both files parse under ``csv.reader`` at the exact
   header width, with clean fields and unique keys.
2. **Per-STEP arithmetic** -- ``matched_strict <= matched_halfcyl <=
   oracle_faces_total``; every percentage re-derived from its numerator and
   denominator; each ``issue83_step_*`` flag is ``int(pct > 50.0)`` (exactly
   50.0 does not pass); solid counters nest; ``parts_total == parts_exported
   + parts_failed``; the failure-cause cell parses and sums to
   ``parts_failed``; the unmatched surface columns sum to
   ``oracle_faces_total - matched_halfcyl`` (every oracle face is either
   credited or explained).
3. **Summary consistency** -- verdict counts and the two Issue #83
   verdicts re-derived from the STEP rows (``count > 50% >= 5``); face
   totals are the row sums; the unmatched surface taxonomy equals the
   per-step column sums; reason and surface x reason rows sum to the
   taxonomy; part counters and the part-failure taxonomy equal the STEP
   rows; every fraction equals its count over its documented denominator.
4. **Upper bounds** -- ``steps_over_50_if_{bspline,conic,both}_supported``
   are recomputed from the per-step percentages plus the unmatched face
   counts of those surface families (optimistic: assumes every such face
   would match).

``--selftest`` builds a valid synthetic 9-STEP fixture with the verdict
module's own writers, then corrupts it one defect at a time (percentage
drift, a flag at exactly 50%, part arithmetic, an unmatched-sum gap, a
wrong verdict count, a wrong surface taxonomy, a wrong upper bound) and
requires each corruption to be caught.
"""

from __future__ import annotations

import argparse
import copy
import csv
import io
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
DATA = ROOT / "docs" / "evidence" / "data"
sys.path.insert(0, str(HERE))

import issue83_verdict as v  # noqa: E402

PER_STEP = DATA / "issue83-verdict-per-step.csv"
SUMMARY = DATA / "issue83-verdict-summary.csv"

PER_STEP_HEADER = v.PER_STEP_HEADER
SUMMARY_HEADER = v.SUMMARY_HEADER
SURFACE_COLUMNS = v.SURFACE_COLUMNS
UNMATCHED_REASONS = v.UNMATCHED_REASONS
ISSUE83_THRESHOLD = v.ISSUE83_THRESHOLD
ISSUE83_NEED = v.ISSUE83_NEED

PCT_TOL = 1e-6
FRACTION_TOL = 1e-6

INT_COLUMNS = tuple(column for column in PER_STEP_HEADER
                    if column not in ("step_file", "pct_faces_strict",
                                      "pct_faces_halfcyl",
                                      "part_failure_causes"))


# ---------------------------------------------------------------------------
# Loading helpers
# ---------------------------------------------------------------------------


def load_rows(path: Path, header: list[str]) -> tuple[list[dict[str, str]],
                                                      list[str]]:
    """Parse one CSV at the exact header width; return rows and failures."""
    failures: list[str] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [], [f"{path.name}: cannot read ({exc})"]
    table = list(csv.reader(io.StringIO(text)))
    if not table:
        return [], [f"{path.name}: empty"]
    if table[0] != header:
        missing = [name for name in header if name not in table[0]]
        extra = [name for name in table[0] if name not in header]
        return [], [f"{path.name}: header differs (missing={missing}, "
                    f"extra={extra})"]
    rows: list[dict[str, str]] = []
    for line_number, row in enumerate(table[1:], start=2):
        if len(row) != len(header):
            failures.append(f"{path.name}: row {line_number} has {len(row)} "
                            f"fields, header has {len(header)}")
            continue
        if any(field != field.strip() for field in row):
            failures.append(f"{path.name}: row {line_number} has a field with "
                            "stray whitespace")
            continue
        rows.append(dict(zip(header, row)))
    return rows, failures


def _int(row: dict, column: str, where: str, failures: list[str]) -> int | None:
    try:
        value = int(row[column])
    except (KeyError, ValueError):
        failures.append(f"{where}: {column} is not an integer ({row.get(column)!r})")
        return None
    if value < 0:
        failures.append(f"{where}: {column} is negative ({value})")
        return None
    return value


def _float(row: dict, column: str, where: str,
           failures: list[str]) -> float | None:
    try:
        value = float(row[column])
    except (KeyError, ValueError):
        failures.append(f"{where}: {column} is not a number ({row.get(column)!r})")
        return None
    if value != value or value in (float("inf"), float("-inf")):
        failures.append(f"{where}: {column} is not finite ({row[column]!r})")
        return None
    return value


def _close(got: float, expected: float, tol: float = PCT_TOL) -> bool:
    return abs(got - expected) <= tol * max(1.0, abs(expected))


# ---------------------------------------------------------------------------
# Per-step CSV
# ---------------------------------------------------------------------------


def check_per_step(rows: list[dict[str, str]],
                   failures: list[str]) -> list[dict[str, object]]:
    """Validate the STEP rows; return them normalised to numbers."""
    if not rows:
        failures.append("issue83-verdict-per-step.csv: no STEP rows")
        return []
    seen: set[str] = set()
    normalised: list[dict[str, object]] = []
    for row in rows:
        step = row.get("step_file", "")
        where = f"per-step[{step or '?'}]"
        if not step:
            failures.append(f"{where}: empty step_file")
            continue
        if step in seen:
            failures.append(f"{where}: duplicate step_file")
        seen.add(step)
        nums: dict[str, object] = {"step_file": step}
        ok = True
        for column in INT_COLUMNS:
            value = _int(row, column, where, failures)
            if value is None:
                ok = False
            nums[column] = value
        for column in ("pct_faces_strict", "pct_faces_halfcyl"):
            value = _float(row, column, where, failures)
            if value is None:
                ok = False
            nums[column] = value
        if not ok:
            continue
        total = nums["oracle_faces_total"]
        strict = nums["faces_matched_strict"]
        half = nums["faces_matched_halfcyl"]
        if not (strict <= half <= total):
            failures.append(f"{where}: need matched_strict <= matched_halfcyl "
                            f"<= oracle_faces_total, got {strict}/{half}/{total}")
        for name, matched in (("strict", strict), ("halfcyl", half)):
            pct = nums[f"pct_faces_{name}"]
            expected = 100.0 * matched / total if total else 0.0
            if not _close(pct, expected):
                failures.append(f"{where}: pct_faces_{name}={pct} but "
                                f"100*{matched}/{total}={expected:.9g}")
            flag = nums[f"issue83_step_{name}"]
            if flag != int(pct > ISSUE83_THRESHOLD):
                failures.append(f"{where}: issue83_step_{name}={flag} but "
                                f"pct={pct} (threshold {ISSUE83_THRESHOLD})")
        if not (nums["solids_complete_strict"] <= nums["solids_complete_equiv"]
                <= nums["solids_paired"] <= nums["oracle_solids"]):
            failures.append(f"{where}: solid counters do not nest "
                            f"(complete_strict <= complete_equiv <= paired "
                            f"<= oracle_solids)")
        if nums["parts_total"] != nums["parts_exported"] + nums["parts_failed"]:
            failures.append(f"{where}: parts_total != parts_exported + "
                            "parts_failed")
        try:
            causes = v.parse_cause_cell(row["part_failure_causes"])
        except ValueError as exc:
            failures.append(f"{where}: bad part_failure_causes ({exc})")
        else:
            if sum(causes.values()) != nums["parts_failed"]:
                failures.append(f"{where}: failure causes sum to "
                                f"{sum(causes.values())}, want "
                                f"parts_failed={nums['parts_failed']}")
            if nums["parts_failed"] and not causes:
                failures.append(f"{where}: parts_failed but no cause")
        nums["part_failure_causes"] = row["part_failure_causes"]
        surfaces = sum(nums[column] for column in SURFACE_COLUMNS.values())
        if surfaces != total - half:
            failures.append(f"{where}: unmatched surface columns sum to "
                            f"{surfaces}, want oracle_faces_total - "
                            f"matched_halfcyl = {total - half}")
        normalised.append(nums)
    return normalised


# ---------------------------------------------------------------------------
# Summary CSV
# ---------------------------------------------------------------------------


def _summary_map(rows: list[dict[str, str]],
                 failures: list[str]) -> dict[tuple[str, str], dict[str, str]]:
    out: dict[tuple[str, str], dict[str, str]] = {}
    for index, row in enumerate(rows, start=2):
        key = (row.get("section", ""), row.get("key", ""))
        if not key[0] or not key[1]:
            failures.append(f"summary row {index}: empty section/key")
            continue
        if key in out:
            failures.append(f"summary: duplicate key {key}")
        out[key] = row
    return out


def _count(stored: dict[tuple[str, str], dict[str, str]], section: str,
           key: str, failures: list[str]) -> int | None:
    row = stored.get((section, key))
    if row is None:
        failures.append(f"summary: missing {section}/{key}")
        return None
    try:
        return int(row["count"])
    except ValueError:
        failures.append(f"summary: {section}/{key} count is not an integer")
        return None


def check_summary(rows: list[dict[str, str]], per_step: list[dict[str, object]],
                  failures: list[str]) -> None:
    stored = _summary_map(rows, failures)
    if not per_step:
        failures.append("summary: cannot check without STEP rows")
        return
    total_faces = sum(int(row["oracle_faces_total"]) for row in per_step)
    strict = sum(int(row["faces_matched_strict"]) for row in per_step)
    half = sum(int(row["faces_matched_halfcyl"]) for row in per_step)
    unmatched_total = total_faces - half
    over_strict = sum(int(row["issue83_step_strict"]) for row in per_step)
    over_half = sum(int(row["issue83_step_halfcyl"]) for row in per_step)

    expected_verdict = {
        "steps_evaluated": len(per_step),
        "steps_over_50_strict": over_strict,
        "steps_over_50_halfcyl": over_half,
        "issue83_strict": int(over_strict >= ISSUE83_NEED),
        "issue83_halfcyl": int(over_half >= ISSUE83_NEED),
    }
    for key, expected in expected_verdict.items():
        got = _count(stored, "verdict", key, failures)
        if got is not None and got != expected:
            failures.append(f"summary: verdict/{key}={got}, want {expected}")

    expected_faces = {
        "oracle_total": total_faces,
        "matched_strict": strict,
        "matched_halfcyl": half,
        "unmatched_total": unmatched_total,
    }
    for key, expected in expected_faces.items():
        got = _count(stored, "faces", key, failures)
        if got is not None and got != expected:
            failures.append(f"summary: faces/{key}={got}, want {expected}")

    def fraction(section: str, key: str, count: int, denominator: int) -> None:
        row = stored.get((section, key))
        if row is None:
            return
        if not row["fraction"]:
            failures.append(f"summary: {section}/{key} has no fraction")
            return
        got = float(row["fraction"])
        expected = count / denominator if denominator else 0.0
        if not _close(got, expected, FRACTION_TOL):
            failures.append(f"summary: {section}/{key} fraction={got}, want "
                            f"{expected:.9g}")

    surface_seen: dict[str, int] = {}
    for entity, column in SURFACE_COLUMNS.items():
        expected = sum(int(row[column]) for row in per_step)
        got = _count(stored, "unmatched_surface", entity, failures)
        if got is not None:
            surface_seen[entity] = got
            if got != expected:
                failures.append(f"summary: unmatched_surface/{entity}={got}, "
                                f"want {expected}")
            fraction("unmatched_surface", entity, got, total_faces)

    reason_seen: dict[str, int] = {}
    for reason in UNMATCHED_REASONS:
        got = _count(stored, "unmatched_reason", reason, failures)
        if got is not None:
            reason_seen[reason] = got
            fraction("unmatched_reason", reason, got, unmatched_total)
    if reason_seen and sum(reason_seen.values()) != unmatched_total:
        failures.append(f"summary: unmatched reasons sum to "
                        f"{sum(reason_seen.values())}, want {unmatched_total}")

    surface_reason: dict[str, int] = defaultdict(int)
    reason_by_pair: dict[str, int] = defaultdict(int)
    for entity in SURFACE_COLUMNS:
        for reason in UNMATCHED_REASONS:
            key = f"{entity}|{reason}"
            got = _count(stored, "unmatched_surface_reason", key, failures)
            if got is None:
                continue
            surface_reason[entity] += got
            reason_by_pair[reason] += got
            fraction("unmatched_surface_reason", key, got, unmatched_total)
    for entity, got in surface_reason.items():
        if entity in surface_seen and got != surface_seen[entity]:
            failures.append(f"summary: surface_reason rows for {entity} sum "
                            f"to {got}, want {surface_seen[entity]}")
    for reason, got in reason_by_pair.items():
        if reason in reason_seen and got != reason_seen[reason]:
            failures.append(f"summary: surface_reason rows for {reason} sum "
                            f"to {got}, want {reason_seen[reason]}")

    parts_total = sum(int(row["parts_total"]) for row in per_step)
    parts_exported = sum(int(row["parts_exported"]) for row in per_step)
    parts_failed = sum(int(row["parts_failed"]) for row in per_step)
    for key, expected in (("parts_total", parts_total),
                          ("parts_exported", parts_exported),
                          ("parts_failed", parts_failed)):
        got = _count(stored, "part", key, failures)
        if got is not None and got != expected:
            failures.append(f"summary: part/{key}={got}, want {expected}")
    failures_by_cause: Counter = Counter()
    for row in per_step:
        failures_by_cause.update(
            v.parse_cause_cell(str(row["part_failure_causes"])))
    for cause, expected in failures_by_cause.items():
        got = _count(stored, "part_failure", cause, failures)
        if got is not None and got != expected:
            failures.append(f"summary: part_failure/{cause}={got}, want "
                            f"{expected}")

    def over_50(extra: dict[str, int]) -> int:
        count = 0
        for row in per_step:
            total = int(row["oracle_faces_total"])
            matched = int(row["faces_matched_halfcyl"]) + extra.get(
                str(row["step_file"]), 0)
            if (100.0 * matched / total if total else 0.0) > ISSUE83_THRESHOLD:
                count += 1
        return count

    bspline = {str(row["step_file"]): int(row["unmatched_bspline"])
               for row in per_step}
    conic = {str(row["step_file"]): sum(int(row[column]) for column in (
        "unmatched_conical", "unmatched_spherical", "unmatched_toroidal"))
        for row in per_step}
    both = {step: bspline[step] + conic[step] for step in bspline}
    for key, expected in (
        ("unmatched_bspline_faces", sum(bspline.values())),
        ("unmatched_conic_faces", sum(conic.values())),
        ("steps_over_50_if_bspline_supported", over_50(bspline)),
        ("steps_over_50_if_conic_supported", over_50(conic)),
        ("steps_over_50_if_bspline_and_conic_supported", over_50(both)),
    ):
        got = _count(stored, "upper_bound", key, failures)
        if got is not None and got != expected:
            failures.append(f"summary: upper_bound/{key}={got}, want {expected}")


# ---------------------------------------------------------------------------
# File-level entry points
# ---------------------------------------------------------------------------


def check_files(per_step_path: Path, summary_path: Path) -> list[str]:
    failures: list[str] = []
    per_step_rows, per_step_failures = load_rows(per_step_path, PER_STEP_HEADER)
    failures.extend(per_step_failures)
    summary_rows, summary_failures = load_rows(summary_path, SUMMARY_HEADER)
    failures.extend(summary_failures)
    per_step = check_per_step(per_step_rows, failures)
    if not summary_failures:
        check_summary(summary_rows, per_step, failures)
    return failures


def check_committed() -> list[str]:
    return check_files(PER_STEP, SUMMARY)


# ---------------------------------------------------------------------------
# Selftest: valid fixture, then one corruption per defect class
# ---------------------------------------------------------------------------


def _write_fixture(directory: Path, rows: list[dict], summary: list[tuple]):
    per_step = directory / "per-step.csv"
    summary_csv = directory / "summary.csv"
    v.write_per_step_csv(per_step, rows)
    v.write_summary_csv(summary_csv, summary)
    return per_step, summary_csv


def _expect_failure(name: str, per_step: Path, summary: Path,
                    failures: list[str], needle: str) -> None:
    found = check_files(per_step, summary)
    if not found:
        failures.append(f"selftest: corruption {name!r} was not caught")
    elif not any(needle in failure for failure in found):
        failures.append(f"selftest: corruption {name!r} caught without "
                        f"{needle!r} in {found}")


def run_selftest() -> list[str]:
    failures: list[str] = []
    rows, unmatched = v._selftest_rows()
    summary = v.build_summary(rows, unmatched)
    with tempfile.TemporaryDirectory(prefix="issue83-check-") as tmp:
        directory = Path(tmp)
        per_step, summary_csv = _write_fixture(directory, rows, summary)
        found = check_files(per_step, summary_csv)
        if found:
            failures.append(f"selftest: valid fixture rejected: {found}")

        def corrupt_rows(name: str, mutate, needle: str) -> None:
            bad = copy.deepcopy(rows)
            mutate(bad)
            path, summary_path = _write_fixture(
                directory / name, bad, v.build_summary(bad, unmatched))
            _expect_failure(name, path, summary_path, failures, needle)

        def pct_drift(bad: list[dict]) -> None:
            bad[0]["pct_faces_halfcyl"] = float(bad[0]["pct_faces_halfcyl"]) + 1.0

        def flag_at_50(bad: list[dict]) -> None:
            bad[0]["pct_faces_halfcyl"] = 50.0
            bad[0]["issue83_step_halfcyl"] = 1

        def part_gap(bad: list[dict]) -> None:
            bad[1]["parts_total"] += 1

        def unmatched_gap(bad: list[dict]) -> None:
            bad[2]["unmatched_plane"] += 1

        def cause_gap(bad: list[dict]) -> None:
            bad[3]["part_failure_causes"] = (
                bad[3]["part_failure_causes"] + ";extra-cause:1")

        corrupt_rows("pct", pct_drift, "pct_faces_halfcyl")
        corrupt_rows("flag50", flag_at_50, "issue83_step_halfcyl")
        corrupt_rows("parts", part_gap, "parts_total")
        corrupt_rows("unmatched", unmatched_gap, "unmatched surface columns")
        corrupt_rows("causes", cause_gap, "failure causes sum")

        bad_summary = copy.deepcopy(summary)
        for index, (section, key, count, fraction) in enumerate(bad_summary):
            if (section, key) == ("verdict", "steps_over_50_halfcyl"):
                bad_summary[index] = (section, key, count - 1, fraction)
        path, summary_path = _write_fixture(directory / "verdict", rows,
                                            bad_summary)
        _expect_failure("verdict", path, summary_path, failures, "verdict/")

        bad_summary = copy.deepcopy(summary)
        for index, (section, key, count, fraction) in enumerate(bad_summary):
            if (section, key) == ("unmatched_surface", "PLANE"):
                bad_summary[index] = (section, key, count + 3, fraction)
        path, summary_path = _write_fixture(directory / "surface", rows,
                                            bad_summary)
        _expect_failure("surface", path, summary_path, failures,
                        "unmatched_surface/PLANE")

        bad_summary = copy.deepcopy(summary)
        for index, (section, key, count, fraction) in enumerate(bad_summary):
            if (section, key) == ("upper_bound",
                                  "steps_over_50_if_bspline_supported"):
                bad_summary[index] = (section, key, count + 1, fraction)
        path, summary_path = _write_fixture(directory / "upper", rows,
                                            bad_summary)
        _expect_failure("upper-bound", path, summary_path, failures,
                        "upper_bound/")
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="check_issue83_verdict_csvs",
        description="Arithmetic/taxonomy check for the dyn-26 Issue #83 "
                    "verdict CSVs.")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--per-step", type=Path, default=PER_STEP,
                        help="verdict per-step CSV (default: the committed one)")
    parser.add_argument("--summary", type=Path, default=SUMMARY,
                        help="verdict summary CSV (default: the committed one)")
    args = parser.parse_args(argv)
    if args.selftest:
        failures = run_selftest()
        if failures:
            for failure in failures:
                print(f"selftest FAIL: {failure}")
            return 1
        print("selftest ok: valid fixture accepted, every corruption caught")
        return 0
    found = check_files(args.per_step, args.summary)
    if found:
        for failure in found:
            print(f"FAIL: {failure}")
        return 1
    print("ok: issue83 verdict CSVs are internally consistent")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
