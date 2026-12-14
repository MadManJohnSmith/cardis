#!/usr/bin/env python3
"""Build the N-474 cylinder-sense CSVs (issue #878).

Inputs:

- ``--before-part`` / ``--after-part``: ``exact_step_emitter.py --json``
  output for the one N-474 part, with the sense gate off
  (``emit_exact_step_sense_blind_cylinders``) and on (default emitter);
- ``--identity``: JSONL of ``n448_step_identity.py --before-arm
  emit_exact_step_sense_blind_cylinders`` over every Dev part that was
  ``exact_ok`` on main before this change (the N-401 ``exact_ok`` parts
  plus the N-428 gains).

Outputs (``--out-dir``, default ``docs/evidence/data``):

- ``ab-n474-parts.csv``: the N-474 part, refusal and annotation before
  and after;
- ``n474-identity.csv``: per exact part, the STEP digest with the gate off
  and on.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
N401 = DATA / "n401-dev-parts.csv"

PART_FIELDS = (
    "sha256",
    "local_path",
    "n401_status",
    "n401_cause",
    "before_refusal",
    "before_annotation",
    "after_refusal",
    "after_annotation",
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


def _local(path: str) -> str:
    marker = "/corpus/"
    index = path.find(marker + "corpus/")
    return path[index + len(marker) :] if index >= 0 else path


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]


def outcome(before_refusal: str, after_refusal: str) -> str:
    if before_refusal and not after_refusal:
        return "gained_exact"
    if not before_refusal and after_refusal:
        return "lost_exact"
    if before_refusal != after_refusal:
        return "moved_cause"
    return "unchanged"


def build(args: argparse.Namespace) -> dict[str, list[dict]]:
    n401 = {
        row["local_path"]: row for row in csv.DictReader(N401.open(encoding="utf-8"))
    }
    before = json.loads(args.before_part.read_text(encoding="utf-8"))
    after = json.loads(args.after_part.read_text(encoding="utf-8"))
    path = _local(before["part"])
    if _local(after["part"]) != path:
        raise SystemExit("before and after are different parts")
    before_refusal = before.get("refusal") or ""
    after_refusal = after.get("refusal") or ""
    part_rows = [
        {
            "sha256": n401[path]["sha256"],
            "local_path": path,
            "n401_status": n401[path]["status"],
            "n401_cause": n401[path]["primary_cause"],
            "before_refusal": before_refusal,
            "before_annotation": "; ".join(before["metadata"].get("annotations", [])),
            "after_refusal": after_refusal,
            "after_annotation": "; ".join(after["metadata"].get("annotations", [])),
            "outcome": outcome(before_refusal, after_refusal),
        }
    ]
    identity_rows = []
    for item in sorted(_jsonl(args.identity), key=lambda r: _local(r["part"])):
        local = _local(item["part"])
        identity_rows.append(
            {
                "sha256": n401[local]["sha256"],
                "local_path": local,
                "before_sha16": item["before"][0],
                "after_sha16": item["after"][0],
                "before_refusal": item["before"][1] or "",
                "after_refusal": item["after"][1] or "",
                "same": _cell(item["same"]),
            }
        )
    return {"ab-n474-parts.csv": part_rows, "n474-identity.csv": identity_rows}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--before-part", type=Path, required=True)
    parser.add_argument("--after-part", type=Path, required=True)
    parser.add_argument("--identity", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=DATA)
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    fields = {"ab-n474-parts.csv": PART_FIELDS, "n474-identity.csv": IDENTITY_FIELDS}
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
