#!/usr/bin/env python3
"""Build the cadmpeg analytic-record port CSVs.

Inputs:

- ``--runner-after``: corpus-runner JSONL of the default emitter over the
  N-401 Dev parts that are not ``exact_ok`` and carry at least one
  analytic face record (``iter_analytic_records``);
- ``--runner-before``: the same runner with
  ``exact_step_emitter:emit_exact_step_before_cadmpeg_port``;
- ``--digests-base`` and ``--digests-after``: ``step_digest_run.py`` JSONL
  over the same digest manifest, with ``--checkout`` set to the base
  (main) checkout and to the branch.

Outputs (``--out-dir``, default ``docs/evidence/data``):

- ``ab-cadmpeg-records-parts.csv``: per part, the before and after runner
  results;
- ``cadmpeg-records-identity.csv``: per part of the digest manifest, the
  STEP digest on the base and on the branch.

The port this measured (``iter_analytic_records`` and the A/B arm named
above) was removed on 2026-12-17 by owner decision; the builder and the
CSVs stay as the historical record and cannot be regenerated from this tree.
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
PARTS = "ab-cadmpeg-records-parts.csv"
IDENTITY = "cadmpeg-records-identity.csv"

PART_FIELDS = (
    "sha256",
    "local_path",
    "n401_status",
    "n401_cause",
    "before_status",
    "before_cause",
    "after_status",
    "after_cause",
    "rule1_ok",
    "rule2_ok",
    "rule3_ok",
    "rel_volume_err",
    "volume_tol_rel",
    "before_emit_ms",
    "after_emit_ms",
    "outcome",
)
IDENTITY_FIELDS = (
    "sha256",
    "n401_status",
    "base_sha16",
    "after_sha16",
    "base_refusal",
    "after_refusal",
    "same",
)


def _jsonl(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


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
    n401 = {r["sha256"]: r for r in csv.DictReader(N401.open(encoding="utf-8"))}
    after = {r["part_id"]: r for r in _jsonl(args.runner_after)}
    before = {r["part_id"]: r for r in _jsonl(args.runner_before)}
    if set(after) != set(before):
        raise SystemExit("the two runner arms cover different parts")
    part_rows: list[dict] = []
    for sha in sorted(after):
        old, new, ref = before[sha], after[sha], n401[sha]
        before_cause = corpus_run._primary_cause(old)
        after_cause = corpus_run._primary_cause(new)
        part_rows.append(
            {
                "sha256": sha,
                "local_path": ref["local_path"],
                "n401_status": ref["status"],
                "n401_cause": ref["primary_cause"],
                "before_status": old["status"],
                "before_cause": before_cause,
                "after_status": new["status"],
                "after_cause": after_cause,
                "rule1_ok": _cell(new.get("rule1_ok")),
                "rule2_ok": _cell(new.get("rule2_ok")),
                "rule3_ok": _cell(new.get("rule3_ok")),
                "rel_volume_err": _cell(new.get("rel_volume_err")),
                "volume_tol_rel": _cell(new.get("volume_tol_rel")),
                "before_emit_ms": _cell(old.get("emit_ms")),
                "after_emit_ms": _cell(new.get("emit_ms")),
                "outcome": outcome(
                    old["status"], new["status"], before_cause, after_cause
                ),
            }
        )
    base = {r["sha256"]: r for r in _jsonl(args.digests_base)}
    branch = {r["sha256"]: r for r in _jsonl(args.digests_after)}
    if set(base) != set(branch):
        raise SystemExit("the two digest runs cover different parts")
    identity_rows = []
    for sha in sorted(base):
        old, new = base[sha], branch[sha]
        identity_rows.append(
            {
                "sha256": sha,
                "n401_status": n401[sha]["status"] if sha in n401 else "",
                "base_sha16": old["sha16"],
                "after_sha16": new["sha16"],
                "base_refusal": old["refusal"],
                "after_refusal": new["refusal"],
                "same": _cell(
                    old["sha16"] == new["sha16"] and old["refusal"] == new["refusal"]
                ),
            }
        )
    return {PARTS: part_rows, IDENTITY: identity_rows}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runner-after", type=Path, required=True)
    parser.add_argument("--runner-before", type=Path, required=True)
    parser.add_argument("--digests-base", type=Path, required=True)
    parser.add_argument("--digests-after", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=DATA)
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    fields = {PARTS: PART_FIELDS, IDENTITY: IDENTITY_FIELDS}
    for name, rows in build(args).items():
        with (args.out_dir / name).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields[name], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        print(args.out_dir / name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
