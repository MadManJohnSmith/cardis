#!/usr/bin/env python3
"""N-441 (#858): D4 action census and conditioning-cohort evidence family.

The inherited N-441 note claimed ``0 gained / 0 lost`` with no code, no
per-part rows and no command.  This script produces the evidence instead:

``--census``
    Run the dyn-128 edge census instrumentation (one row per failing edge)
    over the 35-part conditioning cohort and count, per part, how often D4
    is reached and how often it returns a curve (an *action*).  Writes
    ``n441-conditioning-census-parts.csv`` and
    ``n441-conditioning-census-edges.csv``.  Run it once with the toggle
    unset (off) and once with ``CATPART_D4_ANALYTIC_QUADRIC=1`` (on).

``--build``
    Join the two census families with the two cohort-arm JSONL exports and
    the regression-sample comparison into the committed family:
    ``n441-conditioning-parts.csv`` (status/refusal before and after, D4
    counters, exact_ok), ``n441-conditioning-edges.csv`` (one row per edge
    that failed before: D4 action, after class and residual),
    ``n441-conditioning-regression.csv`` and
    ``n441-conditioning-summary.csv``.

``--check``
    Recompute ``--build`` from the committed inputs and fail on any
    difference; writes nothing.

Usage::

    PYTHONPATH=src:scripts/triage .venv/bin/python \\
        scripts/triage/n441_conditioning_cause.py --census --out .runtime/n441-census-off
    CATPART_D4_ANALYTIC_QUADRIC=1 PYTHONPATH=src:scripts/triage \\
        .venv/bin/python scripts/triage/n441_conditioning_cause.py \\
        --census --out .runtime/n441-census-on
    .venv/bin/python scripts/triage/n441_conditioning_cause.py --build
    .venv/bin/python scripts/triage/n441_conditioning_cause.py --check
"""

from __future__ import annotations

import argparse
import collections
import csv
import sys
from pathlib import Path
from typing import Iterable, Sequence

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TRIAGE_DIR = Path(__file__).resolve().parent
if str(_TRIAGE_DIR) not in sys.path:
    sys.path.insert(0, str(_TRIAGE_DIR))

import dyn128_edge_spline_census as census  # noqa: E402
from exact_step_emitter import emit_exact_step  # noqa: E402

from catpart.brep import exact_solid  # noqa: E402

DATA = _REPO_ROOT / "docs/evidence/data"
COHORT = DATA / "n441-conditioning-cohort.csv"
CENSUS_OFF = DATA / "n441-conditioning-census-off.csv"
CENSUS_ON = DATA / "n441-conditioning-census-on.csv"
CENSUS_ON_PARTS = DATA / "n441-conditioning-census-on-parts.csv"
ARM_OFF = DATA / "n441-conditioning-arm-off.csv"
ARM_ON = DATA / "n441-conditioning-arm-on.csv"
REGRESSION_IN = DATA / "n441-conditioning-regression-in.csv"
PARTS_OUT = DATA / "n441-conditioning-parts.csv"
EDGES_OUT = DATA / "n441-conditioning-edges.csv"
REGRESSION_OUT = DATA / "n441-conditioning-regression.csv"
SUMMARY_OUT = DATA / "n441-conditioning-summary.csv"

CENSUS_PARTS_HEADER = [
    "sha256",
    "sha12",
    "status",
    "faithful_refusal",
    "n_edges",
    "n_failed_edges",
    "d4_attempts",
    "d4_actions",
    "d4_kinds",
]
CENSUS_EDGES_HEADER = [
    "sha256",
    "sha12",
    "edge_index",
    "entity_pair",
    "surface_a_max_mm",
    "surface_b_max_mm",
    "chain_points",
    "analytic_branch",
    "failure_class",
    "worst_mm",
    "tolerance_sought_mm",
    "d4_action",
    "d4_kind",
]
ARM_HEADER = ["sha12", "status", "refusal"]
REGRESSION_IN_HEADER = [
    "sha12",
    "base_status",
    "base_refusal",
    "arm_status",
    "arm_refusal",
    "delta",
]
PARTS_HEADER = [
    "sha12",
    "local_path",
    "status_before",
    "refusal_before",
    "status_after",
    "refusal_after",
    "delta",
    "exact_ok",
    "d4_attempts",
    "d4_actions",
    "d4_kinds",
]
EDGES_HEADER = [
    "sha12",
    "edge_index",
    "entity_pair",
    "failure_class_before",
    "worst_before",
    "tolerance_before",
    "d4_action",
    "d4_kind",
    "failure_class_after",
    "worst_after",
    "converted",
]
REGRESSION_HEADER = [
    "sha12",
    "base_status",
    "base_refusal",
    "arm_status",
    "arm_refusal",
    "delta",
]
SUMMARY_HEADER = ["metric", "value"]


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _write(path: Path, header: Sequence[str], rows: Iterable[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(header), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in header})


def _number(value: object) -> str:
    if value is None or value == "":
        return ""
    return repr(float(value))


def _cohort() -> list[dict[str, str]]:
    return _read(COHORT)


# ---------------------------------------------------------------------------
# Census with a D4 counter
# ---------------------------------------------------------------------------


def run_census(
    corpus_root: Path, *, limit: int = 0, offset: int = 0
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Per-part D4 counter and per-failing-edge rows for the cohort slice."""
    census._instrument()
    original = exact_solid._d4_analytic_refit

    def counted(*args, **kwargs):
        record = census._CURRENT
        result = original(*args, **kwargs)
        if record is not None:
            record.d4_attempts = getattr(record, "d4_attempts", 0) + 1
            if result is not None:
                record.d4_actions = getattr(record, "d4_actions", 0) + 1
                record.d4_kinds = getattr(record, "d4_kinds", []) + [result.kind]
        return result

    exact_solid._d4_analytic_refit = counted
    cohort = _cohort()[offset:]
    if limit > 0:
        cohort = cohort[:limit]
    part_rows: list[dict[str, str]] = []
    edge_rows: list[dict[str, str]] = []
    for part in cohort:
        census._RECORDS.clear()
        census._PRE_EDGE_FAILURES.clear()
        error = ""
        export = None
        try:
            export, _vertices, _triangles = emit_exact_step(
                corpus_root / part["local_path"],
                merge_cosurface=True,
                tol_mm=1e-3,
                shell_closure=True,
                planar_caps=False,
                absorb_slivers=False,
            )
        except Exception as exc:  # noqa: BLE001 - census keeps going
            error = f"{type(exc).__name__}: {exc}"
        records = list(census._RECORDS)
        failed = [record for record in records if record.refusal]
        refusal = (
            failed[0].refusal
            if failed
            else (getattr(export, "refusal", None) or error or "")
        )
        status = "refused" if refusal else "emitted"
        kinds = collections.Counter(
            kind for record in records for kind in getattr(record, "d4_kinds", [])
        )
        part_rows.append(
            {
                "sha256": part["sha256"],
                "sha12": part["sha12"],
                "status": status,
                "faithful_refusal": refusal,
                "n_edges": str(len(records)),
                "n_failed_edges": str(len(failed)),
                "d4_attempts": str(
                    sum(getattr(record, "d4_attempts", 0) for record in records)
                ),
                "d4_actions": str(
                    sum(getattr(record, "d4_actions", 0) for record in records)
                ),
                "d4_kinds": ";".join(f"{kind}:{count}" for kind, count in sorted(kinds.items())),
            }
        )
        for record in failed:
            edge_rows.append(
                {
                    "sha256": part["sha256"],
                    "sha12": part["sha12"],
                    "edge_index": str(record.edge_index),
                    "entity_pair": record.entity_pair,
                    "surface_a_max_mm": _number(record.surface_a_max_mm),
                    "surface_b_max_mm": _number(record.surface_b_max_mm),
                    "chain_points": str(record.chain_points),
                    "analytic_branch": ";".join(record.analytic_branch) or "none",
                    "failure_class": record.failure_class,
                    "worst_mm": _number(record.worst_mm),
                    "tolerance_sought_mm": _number(record.tolerance_sought_mm),
                    "d4_action": "yes" if getattr(record, "d4_actions", 0) else "no",
                    "d4_kind": (getattr(record, "d4_kinds", []) or [""])[-1],
                }
            )
    part_rows.sort(key=lambda row: row["sha12"])
    edge_rows.sort(key=lambda row: (row["sha12"], int(row["edge_index"])))
    return part_rows, edge_rows


# ---------------------------------------------------------------------------
# Build the committed family
# ---------------------------------------------------------------------------


def _arm_rows(path: Path) -> dict[str, dict[str, str]]:
    rows = {}
    for row in _read(path):
        rows[row["sha12"]] = row
    return rows


def build() -> dict[Path, tuple[Sequence[str], list[dict[str, str]]]]:
    cohort = _cohort()
    arm_off = _arm_rows(ARM_OFF)
    arm_on = _arm_rows(ARM_ON)
    census_on = {row["sha12"]: row for row in _read(CENSUS_ON_PARTS)}
    census_off_edges = {
        (row["sha12"], row["edge_index"]): row for row in _read(CENSUS_OFF)
    }
    census_on_edges = {
        (row["sha12"], row["edge_index"]): row for row in _read(CENSUS_ON)
    }

    parts: list[dict[str, str]] = []
    for part in cohort:
        sha = part["sha12"]
        before = arm_off[sha]
        after = arm_on[sha]
        if (after["status"], after["refusal"]) == (before["status"], before["refusal"]):
            delta = "same"
        elif after["status"] == "exact_ok":
            delta = "gained"
        elif before["status"] == "exact_ok":
            delta = "lost"
        else:
            delta = "changed"
        counter = census_on.get(sha, {})
        parts.append(
            {
                "sha12": sha,
                "local_path": part["local_path"],
                "status_before": before["status"],
                "refusal_before": before["refusal"],
                "status_after": after["status"],
                "refusal_after": after["refusal"],
                "delta": delta,
                "exact_ok": "yes" if after["status"] == "exact_ok" else "no",
                "d4_attempts": counter.get("d4_attempts", ""),
                "d4_actions": counter.get("d4_actions", ""),
                "d4_kinds": counter.get("d4_kinds", ""),
            }
        )

    edges: list[dict[str, str]] = []
    for key, before in census_off_edges.items():
        after = census_on_edges.get(key)
        sha, edge_index = key
        on_counter = census_on.get(sha, {})
        on_kinds = [
            kind.split(":", 1)[0]
            for kind in (on_counter.get("d4_kinds") or "").split(";")
            if kind
        ]
        if after is not None:
            d4_action = after["d4_action"]
            d4_kind = after["d4_kind"]
        else:
            # A converted edge is no longer refused, so the ON census has no
            # row for it.  The ON part counter is the only record of the
            # branch that ran; use it only when it names a single kind.
            d4_action = "converted"
            d4_kind = on_kinds[0] if len(on_kinds) == 1 else ""
        edges.append(
            {
                "sha12": sha,
                "edge_index": edge_index,
                "entity_pair": before["entity_pair"],
                "failure_class_before": before["failure_class"],
                "worst_before": before["worst_mm"],
                "tolerance_before": before["tolerance_sought_mm"],
                "d4_action": d4_action,
                "d4_kind": d4_kind,
                "failure_class_after": "" if after is None else after["failure_class"],
                "worst_after": "" if after is None else after["worst_mm"],
                "converted": "yes" if after is None else "no",
            }
        )
    edges.sort(key=lambda row: (row["sha12"], int(row["edge_index"])))

    regression_in = _read(REGRESSION_IN)
    regression = [
        {
            "sha12": row["sha12"],
            "base_status": row["base_status"],
            "base_refusal": row["base_refusal"],
            "arm_status": row["arm_status"],
            "arm_refusal": row["arm_refusal"],
            "delta": row["delta"],
        }
        for row in regression_in
    ]

    summary: list[dict[str, str]] = []

    def add(metric: str, value: object) -> None:
        summary.append({"metric": metric, "value": str(value)})

    add("cohort_parts", len(parts))
    add("cohort_refused_before", sum(1 for row in parts if row["status_before"] != "exact_ok"))
    add("cohort_refused_after", sum(1 for row in parts if row["status_after"] != "exact_ok"))
    add("cohort_gained", sum(1 for row in parts if row["delta"] == "gained"))
    add("cohort_lost", sum(1 for row in parts if row["delta"] == "lost"))
    add("cohort_changed", sum(1 for row in parts if row["delta"] == "changed"))
    add("cohort_same", sum(1 for row in parts if row["delta"] == "same"))
    add(
        "cohort_exact_ok_parts",
        ";".join(row["sha12"] for row in parts if row["exact_ok"] == "yes"),
    )
    add("d4_attempts", sum(int(row["d4_attempts"] or 0) for row in parts))
    add("d4_actions", sum(int(row["d4_actions"] or 0) for row in parts))
    add(
        "parts_with_d4_actions",
        sum(1 for row in parts if int(row["d4_actions"] or 0) > 0),
    )
    add(
        "d4_kinds",
        ";".join(
            f"{kind}:{count}"
            for kind, count in sorted(
                collections.Counter(
                    item.split(":")[0]
                    for row in parts
                    for item in (row["d4_kinds"] or "").split(";")
                    if item
                    for _ in range(int(item.split(":")[1]))
                ).items()
            )
        ),
    )
    add("failed_edges_before", len(edges))
    add("failed_edges_after", sum(1 for row in edges if row["converted"] == "no"))
    add("failed_edges_converted", sum(1 for row in edges if row["converted"] == "yes"))
    for pair in sorted({row["entity_pair"] for row in edges}):
        rows = [row for row in edges if row["entity_pair"] == pair]
        add(f"edges_before:{pair}", len(rows))
        add(
            f"edges_converted:{pair}",
            sum(1 for row in rows if row["converted"] == "yes"),
        )
    add("regression_parts", len(regression))
    add(
        "regression_base_exact_ok",
        sum(1 for row in regression if row["base_status"] == "exact_ok"),
    )
    add(
        "regression_arm_exact_ok",
        sum(1 for row in regression if row["arm_status"] == "exact_ok"),
    )
    add("regression_lost", sum(1 for row in regression if row["delta"] == "lost"))
    add("regression_gained", sum(1 for row in regression if row["delta"] == "gained"))
    add(
        "regression_pending",
        sum(1 for row in regression if row["delta"] == "pending"),
    )
    return {
        PARTS_OUT: (PARTS_HEADER, parts),
        EDGES_OUT: (EDGES_HEADER, edges),
        REGRESSION_OUT: (REGRESSION_HEADER, regression),
        SUMMARY_OUT: (SUMMARY_HEADER, summary),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--census", action="store_true")
    parser.add_argument("--corpus-root", type=Path, default=Path("/home/alan/dev/catpart-corpus"))
    parser.add_argument("--out", type=Path, default=Path(".runtime/n441-census-off"))
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--merge", type=Path, nargs="+", metavar="DIR")
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.census:
        part_rows, edge_rows = run_census(
            args.corpus_root, limit=args.limit, offset=args.offset
        )
        _write(args.out / "n441-conditioning-census-parts.csv", CENSUS_PARTS_HEADER, part_rows)
        _write(args.out / "n441-conditioning-census-edges.csv", CENSUS_EDGES_HEADER, edge_rows)
        return 0
    if args.merge:
        part_rows, edge_rows = [], []
        for directory in args.merge:
            part_rows.extend(_read(directory / "n441-conditioning-census-parts.csv"))
            edge_rows.extend(_read(directory / "n441-conditioning-census-edges.csv"))
        part_rows.sort(key=lambda row: row["sha12"])
        edge_rows.sort(key=lambda row: (row["sha12"], int(row["edge_index"])))
        _write(args.out / "n441-conditioning-census-parts.csv", CENSUS_PARTS_HEADER, part_rows)
        _write(args.out / "n441-conditioning-census-edges.csv", CENSUS_EDGES_HEADER, edge_rows)
        return 0
    if args.build or args.check:
        produced = build()
        differences = 0
        for path, (header, rows) in produced.items():
            if args.check:
                if not path.is_file():
                    print(f"check FAIL: {path} missing", file=sys.stderr)
                    differences += 1
                    continue
                existing = list(csv.DictReader(path.open(newline="", encoding="utf-8")))
                wanted = [
                    {key: row.get(key, "") for key in header} for row in rows
                ]
                if existing != wanted:
                    print(f"check FAIL: {path} differs", file=sys.stderr)
                    differences += 1
            else:
                _write(path, header, rows)
        if differences:
            return 1
        print("check ok" if args.check else "built")
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
