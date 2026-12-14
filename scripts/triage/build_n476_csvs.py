#!/usr/bin/env python3
"""Build the N-476 decoded B-spline containment CSVs (issue #880).

Inputs:

- ``--runner-after``: corpus-runner JSONL of the default emitter over the
  N-401 Dev parts whose primary cause is ``unsupported-surface``;
- ``--runner-before``: the same runner with
  ``exact_step_emitter:emit_exact_step_fixed_bspline_nearest_scan``;
- ``--identity``: JSONL of ``n448_step_identity.py --before-arm
  emit_exact_step_fixed_bspline_nearest_scan`` over every Dev part that
  was ``exact_ok`` on main before this change (the N-401 ``exact_ok`` parts
  plus the N-428, N-475, N-472, N-471 and N-473 gains).

Outputs (``--out-dir``, default ``docs/evidence/data``):

- ``ab-n476-parts.csv``: per part, the before and after runner results;
- ``n476-identity.csv``: per exact part, the STEP digest before and after.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRIAGE = ROOT / "scripts" / "triage"
if str(TRIAGE) not in sys.path:
    sys.path.insert(0, str(TRIAGE))

import exact_step_corpus_run as corpus_run  # noqa: E402

DATA = ROOT / "docs" / "evidence" / "data"
N401 = DATA / "n401-dev-parts.csv"
CAUSE = "unsupported-surface"

PART_FIELDS = (
    "sha256",
    "local_path",
    "n401_status",
    "n401_cause",
    "before_status",
    "before_cause",
    "after_status",
    "after_cause",
    "after_refusal",
    "rule1_ok",
    "rule2_ok",
    "rule3_ok",
    "rel_volume_err",
    "volume_tol_rel",
    "outcome",
)
IDENTITY_FIELDS = (
    "sha256",
    "local_path",
    "before_sha16",
    "after_sha16",
    "before_refusal",
    "after_refusal",
    "same",
)


def _jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _local(path: str) -> str:
    marker = "/corpus/corpus/"
    position = path.find(marker)
    return path[position + len("/corpus/") :] if position >= 0 else path


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def outcome(
    before_status: str, after_status: str, before_cause: str, after_cause: str
) -> str:
    if before_status != "exact_ok" and after_status == "exact_ok":
        return "gained_exact"
    if before_status == "exact_ok" and after_status != "exact_ok":
        return "lost_exact"
    if before_cause != after_cause:
        return "moved_cause"
    return "unchanged"


def build(args: argparse.Namespace) -> dict[str, list[dict]]:
    n401 = list(csv.DictReader(N401.open(encoding="utf-8")))
    after = {r["part_id"]: r for r in _jsonl(args.runner_after)}
    before = {r["part_id"]: r for r in _jsonl(args.runner_before)}
    part_rows: list[dict] = []
    for row in n401:
        if row["primary_cause"] != CAUSE:
            continue
        result = after[row["sha256"]]
        old = before[row["sha256"]]
        before_cause = corpus_run._primary_cause(old)
        after_cause = corpus_run._primary_cause(result)
        part_rows.append(
            {
                "sha256": row["sha256"],
                "local_path": row["local_path"],
                "n401_status": row["status"],
                "n401_cause": row["primary_cause"],
                "before_status": old["status"],
                "before_cause": before_cause,
                "after_status": result["status"],
                "after_cause": after_cause,
                "after_refusal": result.get("refusal") or "",
                "rule1_ok": _cell(result.get("rule1_ok")),
                "rule2_ok": _cell(result.get("rule2_ok")),
                "rule3_ok": _cell(result.get("rule3_ok")),
                "rel_volume_err": _cell(result.get("rel_volume_err")),
                "volume_tol_rel": _cell(result.get("volume_tol_rel")),
                "outcome": outcome(
                    old["status"], result["status"], before_cause, after_cause
                ),
            }
        )
    by_path = {row["local_path"]: row for row in n401}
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
    return {"ab-n476-parts.csv": part_rows, "n476-identity.csv": identity_rows}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runner-after", type=Path, required=True)
    parser.add_argument("--runner-before", type=Path, required=True)
    parser.add_argument("--identity", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=DATA)
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    fields = {"ab-n476-parts.csv": PART_FIELDS, "n476-identity.csv": IDENTITY_FIELDS}
    for name, rows in build(args).items():
        with (args.out_dir / name).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=fields[name], lineterminator="\n"
            )
            writer.writeheader()
            writer.writerows(rows)
        print(args.out_dir / name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
