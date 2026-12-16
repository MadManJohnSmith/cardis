#!/usr/bin/env python3
"""Build the N-428 store-seed face fallback CSVs (issue #854).

Inputs:

- ``--faces``: the CSV of ``probe_n428_store_seeds.py`` (one row per
  dyn-127 near-miss group in the 1x..2x metric-gate band), copied as is;
- ``--runner-after``: corpus-runner JSONL of the default emitter (fallback
  on) over the part population below;
- ``--runner-before``: corpus-runner JSONL of
  ``exact_step_emitter:emit_exact_step_no_store_faces`` over the parts
  whose after result differs from their N-401 row;
- ``--identity``: JSONL of ``n448_step_identity.py --before-arm
  emit_exact_step_no_store_faces`` over every N-401 ``exact_ok`` part.

The part population is every N-401 Dev part whose primary cause is
``unfitted-faces``, plus the parts of the face cohort.

Outputs (``--out-dir``, default ``docs/evidence/data``):

- ``n428-store-seed-faces.csv``: the face probe;
- ``ab-n428-parts.csv``: per part, the before and after runner results;
- ``n428-identity.csv``: per N-401 ``exact_ok`` part, the STEP digest
  with and without the fallback.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRIAGE = ROOT / "scripts" / "triage"
if str(TRIAGE) not in sys.path:
    sys.path.insert(0, str(TRIAGE))

import exact_step_corpus_run as corpus_run  # noqa: E402

DATA = ROOT / "docs" / "evidence" / "data"
N401 = DATA / "n401-dev-parts.csv"
FACES = "n428-store-seed-faces.csv"

PART_FIELDS = (
    "sha256",
    "local_path",
    "in_face_cohort",
    "n401_status",
    "n401_cause",
    "before_source",
    "before_status",
    "before_cause",
    "after_status",
    "after_cause",
    "after_refusal",
    "rule1_ok",
    "rule2_ok",
    "rule3_ok",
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


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def population(face_parts: set[str]) -> list[dict[str, str]]:
    n401 = list(csv.DictReader(N401.open(encoding="utf-8")))
    return [
        row
        for row in n401
        if row["primary_cause"] == "unfitted-faces" or row["sha256"] in face_parts
    ]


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
    faces = list(csv.DictReader(args.faces.open(encoding="utf-8")))
    face_parts = {row["part_id"] for row in faces}
    after = {r["part_id"]: r for r in _jsonl(args.runner_after)}
    before = {r["part_id"]: r for r in _jsonl(args.runner_before)}
    part_rows: list[dict] = []
    for row in population(face_parts):
        result = after[row["sha256"]]
        after_cause = corpus_run._primary_cause(result)
        if row["sha256"] in before:
            source = "rerun"
            before_status = before[row["sha256"]]["status"]
            before_cause = corpus_run._primary_cause(before[row["sha256"]])
        else:
            source = "n401"
            before_status = row["status"]
            before_cause = row["primary_cause"]
        part_rows.append(
            {
                "sha256": row["sha256"],
                "local_path": row["local_path"],
                "in_face_cohort": _cell(row["sha256"] in face_parts),
                "n401_status": row["status"],
                "n401_cause": row["primary_cause"],
                "before_source": source,
                "before_status": before_status,
                "before_cause": before_cause,
                "after_status": result["status"],
                "after_cause": after_cause,
                "after_refusal": result.get("refusal") or "",
                "rule1_ok": _cell(result.get("rule1_ok")),
                "rule2_ok": _cell(result.get("rule2_ok")),
                "rule3_ok": _cell(result.get("rule3_ok")),
                "outcome": outcome(
                    before_status, result["status"], before_cause, after_cause
                ),
            }
        )
    n401 = {
        row["local_path"]: row for row in csv.DictReader(N401.open(encoding="utf-8"))
    }
    identity_rows = []
    for item in sorted(_jsonl(args.identity), key=lambda r: _local(r["part"])):
        path = _local(item["part"])
        identity_rows.append(
            {
                "sha256": n401[path]["sha256"],
                "local_path": path,
                "before_sha16": item["before"][0],
                "after_sha16": item["after"][0],
                "before_refusal": item["before"][1] or "",
                "after_refusal": item["after"][1] or "",
                "same": _cell(item["same"]),
            }
        )
    return {"ab-n428-parts.csv": part_rows, "n428-identity.csv": identity_rows}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--faces", type=Path, required=True)
    parser.add_argument("--runner-after", type=Path, required=True)
    parser.add_argument("--runner-before", type=Path, required=True)
    parser.add_argument("--identity", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=DATA)
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    if args.faces.resolve() != (args.out_dir / FACES).resolve():
        shutil.copyfile(args.faces, args.out_dir / FACES)
    fields = {"ab-n428-parts.csv": PART_FIELDS, "n428-identity.csv": IDENTITY_FIELDS}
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
