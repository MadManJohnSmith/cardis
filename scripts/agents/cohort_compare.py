#!/usr/bin/env python3
"""Select Dev parts by sha12 and compare two exact-STEP runs part by part.

Used by ``scripts/agents/cohort_vm.sh``::

    cohort_compare.py select  --ids SHA12,... --out-dir DIR
    cohort_compare.py compare --ids SHA12,... --arm FILE --out FILE --base FILE...

``select`` writes a one-row manifest per part and refuses an id that is not a
Dev part (ADR-0005: a held-out file is never opened).  ``compare`` writes one
row per id with ``delta``:

* ``gained`` / ``lost`` -- ``exact_ok`` on one side only;
* ``timeout`` -- the verdict differs and a side hit the emitter's cap or lost
  the OCCT worker (its cap, or a crash).  That can be VM load: rerun the part
  alone before calling it gained or lost;
* ``changed`` -- not exact on either side, with another status or refusal;
* ``same``;
* ``no-base`` / ``missing`` -- no row in the base / in the arm.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"


def select(ids: list[str], manifest: Path, out_dir: Path) -> None:
    with manifest.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fields = list(reader.fieldnames or [])
        rows = {row["sha256"][:12]: row for row in reader if (row["split"], row["kind"]) == ("dev", "part")}
    refused = [i for i in ids if i not in rows]
    if refused:
        raise SystemExit(f"cohort: not Dev parts of {manifest.name}: {' '.join(refused)}")
    for i in ids:
        with (out_dir / f"{i}.csv").open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fields)
            writer.writeheader()
            writer.writerow(rows[i])


def load(paths: list[Path]) -> dict[str, dict]:
    """Rows by sha12; a later row of the same part wins, as with ``--resume``."""
    rows = {}
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                rows[row["part_id"][:12]] = row
    return rows


def timed_out(row: dict) -> bool:
    # Written by exact_step_corpus_run.py and PersistentOCCTValidator.validate.
    return str(row.get("refusal") or "").startswith(
        (
            "timeout:",
            "worker: worker_timeout:",
            "worker: worker restart after timeout",
        )
    )


def delta(base: dict | None, arm: dict | None) -> str:
    if arm is None:
        return "missing"
    if base is None:
        return "no-base"
    before, after = base["status"] == "exact_ok", arm["status"] == "exact_ok"
    if before != after:
        if timed_out(base) or timed_out(arm):
            return "timeout"
        return "gained" if after else "lost"
    same = (base["status"], base.get("refusal")) == (arm["status"], arm.get("refusal"))
    return "same" if same else "changed"


def compare(ids: list[str], base: dict[str, dict], arm: dict[str, dict], out: Path) -> Counter:
    counts: Counter = Counter()
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["sha12", "base_status", "base_refusal", "arm_status", "arm_refusal", "delta"])
        for i in ids:
            b, a = base.get(i), arm.get(i)
            counts[delta(b, a)] += 1
            cells = [(row or {}).get(key) or "" for row in (b, a) for key in ("status", "refusal")]
            writer.writerow([i, *cells, delta(b, a)])
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("select")
    one.add_argument("--manifest", type=Path, default=MANIFEST)
    one.add_argument("--out-dir", type=Path, required=True)
    two = sub.add_parser("compare")
    two.add_argument("--arm", type=Path, required=True)
    two.add_argument("--out", type=Path, required=True)
    two.add_argument("--base", type=Path, nargs="*", default=[])
    for command in (one, two):
        command.add_argument("--ids", required=True, help="comma-separated sha12 list")
    args = parser.parse_args(argv)
    ids = sorted(set(args.ids.split(",")))
    if args.command == "select":
        select(ids, args.manifest, args.out_dir)
        return 0
    base = load([p for p in args.base if p.is_file()])
    if not base:
        print("cohort: WARNING: no base run found, every part is no-base; set COHORT_BASE", file=sys.stderr)
    counts = compare(ids, base, load([args.arm]), args.out)
    print(f"cohort: {len(ids)} parts:", ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
