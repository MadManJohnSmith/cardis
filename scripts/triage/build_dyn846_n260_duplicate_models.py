#!/usr/bin/env python3
"""Build the dyn-846 Dev duplicate-model CSV and note table (issue #825).

Reads committed CSVs only (manifest, dyn-129 L2 census, N-401 full Dev
exact run) and finds, for every failing Dev part (`l2_status=fail` or
exact `status != exact_ok`), other Dev parts with the same basename whose
size is within +/-2% of the larger size:

    abs(failing_size - twin_size) <= 0.02 * max(failing_size, twin_size)

All candidate pairs are written to the pairs CSV (including twins that
also fail); the summary CSV counts failing parts and pairs by twin status.

Run::

    python scripts/triage/build_dyn846_n260_duplicate_models.py
    python scripts/triage/build_dyn846_n260_duplicate_models.py --check
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-17-dyn-846-n260-duplicate-models.md"
CSV = ROOT / "docs/evidence/data/dyn-846-n260-duplicate-models.csv"
PAIRS_CSV = ROOT / "docs/evidence/data/dyn-846-n260-duplicate-model-pairs.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CENSUS = ROOT / "docs/evidence/data/dyn-129-census.csv"
EXACT = ROOT / "docs/evidence/data/n401-dev-parts.csv"
BEGIN = "<!-- dyn-846:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-846:result-table:end -->"

FIELDS = ("metric", "value", "note")
PAIR_FIELDS = (
    "failing_sha256",
    "failing_sha12",
    "twin_sha256",
    "twin_sha12",
    "name",
    "failing_path",
    "twin_path",
    "failing_size_bytes",
    "twin_size_bytes",
    "size_delta_frac",
    "failing_l2_status",
    "failing_exact_status",
    "failing_primary_cause",
    "twin_l2_status",
    "twin_exact_status",
    "twin_primary_cause",
    "twin_outcome",
    "twin_status",
)
TOLERANCE = 0.02


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _load() -> list[dict[str, str | int]]:
    manifest = [
        row
        for row in _read(MANIFEST)
        if row["split"] == "dev" and row["kind"] == "part"
    ]
    census = {
        row["sha256"]: row for row in _read(CENSUS) if row["split"] == "dev"
    }
    exact = {row["sha256"]: row for row in _read(EXACT)}
    parts = []
    for row in manifest:
        sha = row["sha256"]
        if sha not in exact:
            raise SystemExit(f"dyn-846: {sha[:12]} missing from n401-dev-parts.csv")
        census_row = census.get(sha)
        if census_row is not None and census_row["l2_status"] != "fail":
            raise SystemExit(
                f"dyn-846: {sha[:12]} has unexpected dyn-129 l2_status "
                f"{census_row['l2_status']!r}"
            )
        parts.append(
            {
                "sha256": sha,
                "sha12": sha[:12],
                "path": row["path"],
                "name": row["path"].rsplit("/", 1)[-1],
                "size_bytes": int(row["size_bytes"]),
                "l2_status": "fail" if census_row is not None else "pass",
                "exact_status": exact[sha]["status"],
                "primary_cause": exact[sha]["primary_cause"],
            }
        )
    seen = {part["sha256"] for part in parts}
    if len(seen) != len(parts):
        raise SystemExit("dyn-846: duplicate sha256 in Dev part manifest frame")
    return parts


def _failing(part: dict[str, str | int]) -> bool:
    return part["l2_status"] != "pass" or part["exact_status"] != "exact_ok"


def _twin_outcome(twin: dict[str, str | int]) -> str:
    if twin["l2_status"] == "pass" and twin["exact_status"] == "exact_ok":
        return "pass-both"
    if twin["l2_status"] == "pass":
        return "l2-pass-exact-fail"
    return "fail-both"


def compute() -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    parts = _load()
    failing = [part for part in parts if _failing(part)]
    by_name: dict[str, list[dict[str, str | int]]] = defaultdict(list)
    for part in parts:
        by_name[str(part["name"])].append(part)

    pairs = []
    for fail_part in failing:
        for twin in by_name[str(fail_part["name"])]:
            if twin["sha256"] == fail_part["sha256"]:
                continue
            f_size = int(fail_part["size_bytes"])
            t_size = int(twin["size_bytes"])
            larger = max(f_size, t_size)
            if larger == 0 or abs(f_size - t_size) > TOLERANCE * larger:
                continue
            delta = abs(f_size - t_size) / larger
            outcome = _twin_outcome(twin)
            pairs.append(
                {
                    "failing_sha256": str(fail_part["sha256"]),
                    "failing_sha12": str(fail_part["sha12"]),
                    "twin_sha256": str(twin["sha256"]),
                    "twin_sha12": str(twin["sha12"]),
                    "name": str(fail_part["name"]),
                    "failing_path": str(fail_part["path"]),
                    "twin_path": str(twin["path"]),
                    "failing_size_bytes": str(f_size),
                    "twin_size_bytes": str(t_size),
                    "size_delta_frac": format(delta, ".6f"),
                    "failing_l2_status": str(fail_part["l2_status"]),
                    "failing_exact_status": str(fail_part["exact_status"]),
                    "failing_primary_cause": str(fail_part["primary_cause"]),
                    "twin_l2_status": str(twin["l2_status"]),
                    "twin_exact_status": str(twin["exact_status"]),
                    "twin_primary_cause": str(twin["primary_cause"]),
                    "twin_outcome": outcome,
                    "twin_status": f"l2={twin['l2_status']};exact={twin['exact_status']}",
                }
            )
    pairs.sort(key=lambda row: (row["failing_sha256"], row["twin_sha256"]))

    failing_sha = {str(part["sha256"]) for part in failing}
    with_any_twin = {row["failing_sha256"] for row in pairs}
    with_l2_twin = {
        row["failing_sha256"]
        for row in pairs
        if row["twin_l2_status"] == "pass"
    }
    with_exact_twin = {
        row["failing_sha256"]
        for row in pairs
        if row["twin_exact_status"] == "exact_ok"
    }
    with_both_twin = {
        row["failing_sha256"]
        for row in pairs
        if row["twin_outcome"] == "pass-both"
    }
    only_failing_twins = with_any_twin - with_l2_twin
    same_name_any_size = {
        str(part["sha256"])
        for part in failing
        if len(by_name[str(part["name"])]) > 1
    }
    l2_fail = sum(part["l2_status"] == "fail" for part in parts)
    exact_fail = sum(part["exact_status"] != "exact_ok" for part in parts)
    if exact_fail != len(failing):
        raise SystemExit(
            "dyn-846: failing union differs from exact failures; "
            "an exact_ok part may be failing L2?"
        )

    def count_rows(predicate) -> int:
        return sum(1 for row in pairs if predicate(row))

    summary = [
        {"metric": "dev_parts", "value": str(len(parts)), "note": "manifest split=dev kind=part"},
        {"metric": "l2_fail", "value": str(l2_fail), "note": "dyn-129-census l2_status=fail"},
        {
            "metric": "exact_fail",
            "value": str(exact_fail),
            "note": "n401-dev-parts status != exact_ok",
        },
        {
            "metric": "failing_union",
            "value": str(len(failing)),
            "note": "L2 fail or exact fail; the 101 L2 failures are a subset",
        },
        {
            "metric": "failing_same_name_any_size",
            "value": str(len(same_name_any_size)),
            "note": "failing parts with another Dev part of the same basename",
        },
        {
            "metric": "failing_with_twin_within_2pct",
            "value": str(len(with_any_twin)),
            "note": "failing parts with >=1 same-name twin within +/-2% size",
        },
        {
            "metric": "twin_pairs_within_2pct",
            "value": str(len(pairs)),
            "note": "failing-part/twin rows in the pairs CSV",
        },
        {
            "metric": "failing_with_l2_pass_twin",
            "value": str(len(with_l2_twin)),
            "note": "failing parts with >=1 twin whose l2_status=pass",
        },
        {
            "metric": "l2_pass_twin_pairs",
            "value": str(count_rows(lambda row: row["twin_l2_status"] == "pass")),
            "note": "pairs with twin l2_status=pass",
        },
        {
            "metric": "failing_with_exact_ok_twin",
            "value": str(len(with_exact_twin)),
            "note": "failing parts with >=1 twin whose exact status=exact_ok",
        },
        {
            "metric": "exact_ok_twin_pairs",
            "value": str(count_rows(lambda row: row["twin_exact_status"] == "exact_ok")),
            "note": "pairs with twin exact_ok (all also l2 pass)",
        },
        {
            "metric": "failing_with_both_pass_twin",
            "value": str(len(with_both_twin)),
            "note": "failing parts with a twin passing both L2 and exact",
        },
        {
            "metric": "twin_l2_pass_exact_fail_pairs",
            "value": str(count_rows(lambda row: row["twin_outcome"] == "l2-pass-exact-fail")),
            "note": "pairs whose twin passes L2 but fails exact",
        },
        {
            "metric": "twin_both_fail_pairs",
            "value": str(count_rows(lambda row: row["twin_outcome"] == "fail-both")),
            "note": "pairs whose twin also fails both dimensions",
        },
        {
            "metric": "failing_only_failing_twins",
            "value": str(len(only_failing_twins)),
            "note": "failing parts whose within-2% twins all fail L2",
        },
    ]
    return summary, pairs


def _render(fields: tuple[str, ...], rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _table(rows: list[dict[str, str]]) -> str:
    def cell(value: object) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(FIELDS) + " |", "|" + "---|" * len(FIELDS)]
    lines += ["| " + " | ".join(cell(row[field]) for field in FIELDS) + " |" for row in rows]
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(
            f"dyn-846: result-table markers not found in {NOTE.relative_to(ROOT)}"
        )
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def check_pairs(summary: list[dict[str, str]], pairs: list[dict[str, str]]) -> list[str]:
    problems = []
    metrics = {row["metric"]: row["value"] for row in summary}
    expected_pairs = int(metrics.get("twin_pairs_within_2pct", "-1"))
    if len(pairs) != expected_pairs:
        problems.append(f"pairs rows {len(pairs)} != summary {expected_pairs}")
    if int(metrics.get("failing_with_l2_pass_twin", "0")) > int(
        metrics.get("failing_with_twin_within_2pct", "0")
    ):
        problems.append("L2-pass twins exceed all within-2% twins")
    if int(metrics.get("l2_fail", "0")) > int(metrics.get("exact_fail", "0")):
        problems.append("L2 failures exceed exact failures")
    for row in pairs:
        if row["failing_sha256"] == row["twin_sha256"]:
            problems.append("pair with itself")
        if row["failing_l2_status"] == "pass" and row["failing_exact_status"] == "exact_ok":
            problems.append(f"{row['failing_sha12']}: failing part passes both")
        if float(row["size_delta_frac"]) > TOLERANCE + 1e-12:
            problems.append(f"{row['failing_sha12']}/{row['twin_sha12']}: size outside 2%")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    summary, pairs = compute()
    problems = check_pairs(summary, pairs)
    want = {
        CSV: _render(FIELDS, summary),
        PAIRS_CSV: _render(PAIR_FIELDS, pairs),
        NOTE: splice(NOTE.read_text(encoding="utf-8"), _table(summary)),
    }
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            problems.append("out of date (rerun without --check): " + ", ".join(stale))
        for problem in problems:
            print(f"dyn-846: FAIL {problem}", file=sys.stderr)
        if problems:
            return 1
        print(f"dyn-846: ok, {len(summary)} summary row(s), {len(pairs)} pair row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    for problem in problems:
        print(f"dyn-846: WARN {problem}", file=sys.stderr)
    print(
        f"dyn-846: wrote {CSV.name} ({len(summary)} rows), {PAIRS_CSV.name} "
        f"({len(pairs)} rows) and the note table"
    )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
