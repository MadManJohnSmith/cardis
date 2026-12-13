#!/usr/bin/env python3
"""Build the N-448 store-circle edge fallback CSVs (issue #864).

Inputs (run outputs, not committed):

- ``--diag-before`` / ``--diag-after``: JSONL of
  ``diag_n448_store_circles.py --arm before|after`` over the cohort;
- ``--runner-after``: JSONL of ``exact_step_corpus_run.py`` (OCCT,
  Rules 1-3) over the cohort with ``exact_step_emitter:emit_exact_step``;
- ``--identity``: JSONL of ``n448_step_identity.py`` over every N-401
  ``exact_ok`` part.

The cohort is every N-401 Dev part whose primary cause is
``edge-spline-exceeded`` (``docs/evidence/data/n401-dev-parts.csv``).

Outputs in ``docs/evidence/data/``:

- ``n448-cohort.csv``: one row per cohort part, failing edges before and
  after, and the OCCT result after.  A part whose probe hit its time cap
  in either arm has ``diag_complete=false`` and empty edge counts: its
  partial edge lists depend on how far each arm got, so they are left out
  of every edge total;
- ``n448-edge-pairs.csv``: failing edges per surface pair, how many have a
  store circle within 1e-4 mm of every chain vertex, and how many the
  fallback closes;
- ``n448-identity.csv``: per N-401 ``exact_ok`` part, the STEP digest with
  and without the fallback.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
N401 = DATA / "n401-dev-parts.csv"
CORPUS_PREFIX = "/home/user/corpus/"

#: A store circle "matches" an edge when every chain vertex is this close
#: to its sphere (reported, not used by the emitter).
MATCH_MM = 1e-4

COHORT_FIELDS = (
    "sha256", "local_path", "n401_status", "n401_cause",
    "diag_complete", "failing_edges_before", "failing_edges_after",
    "edges_with_store_circle", "store_line_matches",
    "after_status", "after_refusal", "rule1_ok", "rule2_ok", "rule3_ok",
    "rel_volume_err", "volume_tol_rel",
)
PAIR_FIELDS = ("surface_pair", "failing_before", "store_circle_match", "closed_by_fallback", "failing_after")
IDENTITY_FIELDS = ("sha256", "local_path", "before_sha16", "after_sha16", "before_refusal", "after_refusal", "same")


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _local(path: str) -> str:
    marker = "/corpus/corpus/"
    position = path.find(marker)
    return path[position + len("/corpus/"):] if position >= 0 else path


def _pair(edge: dict) -> str:
    return " x ".join(sorted((edge["a"], edge["b"])))


def _matches(edge: dict) -> bool:
    return bool(edge.get("best_circle")) and edge["best_circle"][0] <= MATCH_MM


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def build(args: argparse.Namespace) -> dict[str, list[dict]]:
    n401 = list(csv.DictReader(N401.open(encoding="utf-8")))
    by_path = {row["local_path"]: row for row in n401}
    cohort = [row for row in n401 if row["primary_cause"] == "edge-spline-exceeded"]
    before = {_local(r["part"]): r for r in _jsonl(args.diag_before)}
    after = {_local(r["part"]): r for r in _jsonl(args.diag_after)}
    runner = {r["part_id"]: r for r in _jsonl(args.runner_after)}

    cohort_rows: list[dict] = []
    failing_before: Counter = Counter()
    failing_after: Counter = Counter()
    match: Counter = Counter()
    for row in cohort:
        path = row["local_path"]
        diag_b = before[path]
        diag_a = after[path]
        complete = "error" not in diag_b and "error" not in diag_a
        for edge in diag_b["edges"] if complete else ():
            failing_before[_pair(edge)] += 1
            if _matches(edge):
                match[_pair(edge)] += 1
        for edge in diag_a["edges"] if complete else ():
            failing_after[_pair(edge)] += 1
        result = runner[row["sha256"]]
        cohort_rows.append(
            {
                "sha256": row["sha256"],
                "local_path": path,
                "n401_status": row["status"],
                "n401_cause": row["primary_cause"],
                "diag_complete": _cell(complete),
                "failing_edges_before": len(diag_b["edges"]) if complete else "",
                "failing_edges_after": len(diag_a["edges"]) if complete else "",
                "edges_with_store_circle": sum(_matches(e) for e in diag_b["edges"]) if complete else "",
                "store_line_matches": sum(bool(e.get("store_line")) for e in diag_b["edges"]) if complete else "",
                "after_status": result["status"],
                "after_refusal": result["refusal"] or "",
                "rule1_ok": _cell(result.get("rule1_ok")),
                "rule2_ok": _cell(result.get("rule2_ok")),
                "rule3_ok": _cell(result.get("rule3_ok")),
                "rel_volume_err": _cell(result.get("rel_volume_err")),
                "volume_tol_rel": _cell(result.get("volume_tol_rel")),
            }
        )
    pair_rows = [
        {
            "surface_pair": pair,
            "failing_before": failing_before[pair],
            "store_circle_match": match[pair],
            "closed_by_fallback": failing_before[pair] - failing_after[pair],
            "failing_after": failing_after[pair],
        }
        for pair in sorted(failing_before, key=lambda p: (-failing_before[p], p))
    ]
    identity_rows = []
    for item in sorted(_jsonl(args.identity), key=lambda r: _local(r["part"])):
        path = _local(item["part"])
        identity_rows.append(
            {
                "sha256": by_path[path]["sha256"],
                "local_path": path,
                "before_sha16": item["before"][0],
                "after_sha16": item["after"][0],
                "before_refusal": item["before"][1] or "",
                "after_refusal": item["after"][1] or "",
                "same": _cell(item["same"]),
            }
        )
    return {
        "n448-cohort.csv": cohort_rows,
        "n448-edge-pairs.csv": pair_rows,
        "n448-identity.csv": identity_rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--diag-before", type=Path, required=True)
    parser.add_argument("--diag-after", type=Path, required=True)
    parser.add_argument("--runner-after", type=Path, required=True)
    parser.add_argument("--identity", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=DATA)
    args = parser.parse_args(argv)
    fields = {
        "n448-cohort.csv": COHORT_FIELDS,
        "n448-edge-pairs.csv": PAIR_FIELDS,
        "n448-identity.csv": IDENTITY_FIELDS,
    }
    for name, rows in build(args).items():
        with (args.out_dir / name).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields[name], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        print(f"wrote {name}: {len(rows)} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
