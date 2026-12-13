#!/usr/bin/env python3
"""Build the N-411..N-415 no-closed-shell shard CSVs (issues #839..#843).

The population is the N-401 Dev parts whose primary cause is
``no-closed-shell`` and that the dyn-126 sample did not measure: 173
parts, sorted by sha256.  Shard K holds the rows the issues name
(1-35, 36-70, 71-105, 106-139, 140-173).

Inputs:

* ``--after`` -- the corpus-runner JSONL of the default emitter (the
  dyn-126 rescue path) on those parts;
* ``--probe`` -- ``probe_n411_ncs_rescue.py`` JSONL with the emitter's
  rescue metadata for the same parts.

Outputs, in ``--out-dir``:

* ``n411-ncs-shard-K.csv`` for K = 1..5, one row per part;
* ``n411-ncs-summary.csv`` with per-shard and total counts.

Usage::

    python scripts/triage/build_n411_ncs_shards.py \
        --after after.jsonl --probe probe.jsonl [--out-dir docs/evidence/data]
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
TRIAGE = ROOT / "scripts" / "triage"
if str(TRIAGE) not in sys.path:
    sys.path.insert(0, str(TRIAGE))

import exact_step_corpus_run as corpus_run  # noqa: E402

DATA = ROOT / "docs" / "evidence" / "data"

# 1-based inclusive row ranges, as the issues state them.
SHARDS = ((1, 1, 35), (2, 36, 70), (3, 71, 105), (4, 106, 139), (5, 140, 173))

PART_COLUMNS = (
    "shard",
    "row",
    "sha256",
    "rel_path",
    "n401_status",
    "n401_primary_cause",
    "after_status",
    "after_primary_cause",
    "after_refusal",
    "after_rule1_ok",
    "after_rule2_ok",
    "after_rule3_ok",
    "outcome",
    "probe_status",
    "rescue_attempted",
    "rescue_planar_caps",
    "rescue_triangle_count",
    "rescue_initial_detail",
    "pool",
)

SUMMARY_COLUMNS = (
    "shard",
    "parts",
    "gained_exact",
    "still_no_closed_shell",
    "moved_cause",
    "runner_error",
    "empty_pool",
    "nonempty_pool",
    "pool_unknown",
)


def population() -> list[dict[str, str]]:
    n401 = list(csv.DictReader((DATA / "n401-dev-parts.csv").open(encoding="utf-8")))
    sampled = {
        r["sha256"]
        for r in csv.DictReader(
            (DATA / "dyn-126-sample-parts.csv").open(encoding="utf-8")
        )
    }
    rows = [
        r
        for r in n401
        if r["primary_cause"] == "no-closed-shell" and r["sha256"] not in sampled
    ]
    return sorted(rows, key=lambda r: r["sha256"])


def _jsonl(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        part_id = str(row.get("part_id", ""))
        if not part_id or part_id in rows:
            raise SystemExit(f"{path}:{number}: missing or duplicate part_id")
        if "split" in row and row["split"] != "dev":
            raise SystemExit(f"{path}:{number}: non-dev row")
        rows[part_id] = row
    return rows


def _flag(value: Any) -> str:
    return "yes" if value is True else "no" if value is False else ""


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def outcome(n401_cause: str, status: str, cause: str) -> str:
    if status == "exact_ok":
        return "gained_exact"
    if status == "error":
        return "runner_error"
    if cause == n401_cause:
        return "still_no_closed_shell"
    return "moved_cause"


def pool(probe: dict[str, Any]) -> str:
    """Classify the rescue pool the way the dyn-126 note splits its cohort."""
    if probe.get("probe_status") != "ok":
        return "unknown"
    if probe.get("refusal") != "no-closed-shell":
        return "not-refused-no-closed-shell"
    count = probe.get("triangle_count")
    if count == 0:
        return "empty"
    if isinstance(count, int) and count > 0:
        return "non-empty"
    return "unknown"


def build(after_path: Path, probe_path: Path, out_dir: Path) -> list[Path]:
    rows = population()
    if len(rows) != SHARDS[-1][2]:
        raise SystemExit(f"population has {len(rows)} parts, expected {SHARDS[-1][2]}")
    after = _jsonl(after_path)
    probes = _jsonl(probe_path)
    ids = {r["sha256"] for r in rows}
    for name, got in (("after", after), ("probe", probes)):
        if set(got) != ids:
            missing = sorted(ids - set(got))[:3]
            extra = sorted(set(got) - ids)[:3]
            raise SystemExit(
                f"{name}: part set differs; missing={missing} extra={extra}"
            )

    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    summary: list[dict[str, str]] = []
    totals: dict[str, int] = {key: 0 for key in SUMMARY_COLUMNS[1:]}
    for shard, first, last in SHARDS:
        shard_rows: list[dict[str, str]] = []
        for index in range(first, last + 1):
            base = rows[index - 1]
            run = after[base["sha256"]]
            probe = probes[base["sha256"]]
            status = _text(run.get("status"))
            cause = corpus_run._primary_cause(run)
            shard_rows.append(
                {
                    "shard": str(shard),
                    "row": str(index),
                    "sha256": base["sha256"],
                    "rel_path": base["local_path"],
                    "n401_status": base["status"],
                    "n401_primary_cause": base["primary_cause"],
                    "after_status": status,
                    "after_primary_cause": cause,
                    "after_refusal": _text(run.get("refusal")),
                    "after_rule1_ok": _flag(run.get("rule1_ok")),
                    "after_rule2_ok": _flag(run.get("rule2_ok")),
                    "after_rule3_ok": _flag(run.get("rule3_ok")),
                    "outcome": outcome(base["primary_cause"], status, cause),
                    "probe_status": _text(probe.get("probe_status")),
                    "rescue_attempted": "yes"
                    if probe.get("rescue_no_closed_shell")
                    else "",
                    "rescue_planar_caps": _text(probe.get("shell_closure_planar_caps")),
                    "rescue_triangle_count": _text(probe.get("triangle_count")),
                    "rescue_initial_detail": _text(
                        probe.get("rescue_initial_detail") or probe.get("detail")
                    ),
                    "pool": pool(probe),
                }
            )
        path = out_dir / f"n411-ncs-shard-{shard}.csv"
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=PART_COLUMNS, lineterminator="\n"
            )
            writer.writeheader()
            writer.writerows(shard_rows)
        written.append(path)
        counts = summarize(shard_rows)
        summary.append({"shard": str(shard), **{k: str(v) for k, v in counts.items()}})
        for key, value in counts.items():
            totals[key] += value
    summary.append({"shard": "total", **{k: str(v) for k, v in totals.items()}})
    path = out_dir / "n411-ncs-summary.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=SUMMARY_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(summary)
    written.append(path)
    return written


def summarize(rows: list[dict[str, str]]) -> dict[str, int]:
    return {
        "parts": len(rows),
        "gained_exact": sum(r["outcome"] == "gained_exact" for r in rows),
        "still_no_closed_shell": sum(
            r["outcome"] == "still_no_closed_shell" for r in rows
        ),
        "moved_cause": sum(r["outcome"] == "moved_cause" for r in rows),
        "runner_error": sum(r["outcome"] == "runner_error" for r in rows),
        "empty_pool": sum(r["pool"] == "empty" for r in rows),
        "nonempty_pool": sum(r["pool"] == "non-empty" for r in rows),
        "pool_unknown": sum(
            r["pool"] in {"unknown", "not-refused-no-closed-shell"} for r in rows
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--probe", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=DATA)
    args = parser.parse_args(argv)
    for path in build(args.after, args.probe, args.out_dir):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
