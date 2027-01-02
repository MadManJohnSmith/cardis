#!/usr/bin/env python3
"""dyn-987: the Issue #83 match split per STEP product and per assignment.

Reads a finished ``issue83_verdict.py`` export directory (``parts.jsonl`` and
``exported/*.stp``), the oracle JSONL and the TR-1700 snapshot.  Matches with
``issue83_verdict.evaluate_step_instances`` one product at a time, with the
transforms of the whole STEP, and writes one row per product, one per
(STEP, product, CATPart stem) assignment and the Issue #83 per-STEP rows.

Matching is slow for products with hundreds of solids, so ``--shard I --of N
--parts-dir D`` matches every N-th product into ``D`` and stops, and a last run
with ``--parts-dir D`` and no ``--shard`` writes the CSVs from those files.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import issue83_verdict as verdict
import step_oracle_fidelity as sof

REASONS = [
    "missing_solid_export", "offset_or_radius_mismatch", "angle_mismatch",
    "extra_or_missing_face_count", "frame_unaligned", "unsupported_surface_type",
]
PRODUCT_HEADER = [
    "step_file", "product_name", "catpart_stem", "oracle_solids", "oracle_faces",
    "matched_faces", "unmatched_faces", *REASONS, "other_reason",
]
ASSIGNMENT_HEADER = ["step_file", "product_name", "catpart_stem", "status", "cause", "detail"]


def write(path: Path, header: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def match_shard(args, join, by_step, grouped) -> None:
    mine, failures = verdict.load_exported_solids(args.out_dir / "exported")
    for failure in failures:
        print(f"warning: unparsable export {failure}", file=sys.stderr)
    assigned = sof._assign_step_files(mine, dict(by_step), join)
    poses = sof.walk_poses(args.w9_dir, sorted(by_step))
    occurrences = sof.walk_occurrences(args.w9_dir, sorted(by_step))
    transforms = {step: sof._step_transforms(step, solids, poses, occurrences)
                  for step, solids in by_step.items()}
    order = sorted(grouped, key=lambda key: (-len(grouped[key]), key))
    args.parts_dir.mkdir(parents=True, exist_ok=True)
    out = args.parts_dir / f"shard-{args.shard}.jsonl"
    with out.open("w", encoding="utf-8") as handle:
        for step, product in order[args.shard::args.of]:
            print(f"{step} {product} solids={len(grouped[(step, product)])}",
                  file=sys.stderr, flush=True)
            row, unmatched = verdict.evaluate_step_instances(
                step, grouped[(step, product)], assigned.get(step, []),
                transforms[step], join, band=sof.STANDARD)
            row.pop("matched_pairs", None)
            handle.write(json.dumps(
                {"product": product, "row": row, "unmatched": unmatched}) + "\n")
            handle.flush()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--w9-dir", type=Path, required=True)
    parser.add_argument("--oracle-jsonl", type=Path, required=True)
    parser.add_argument("--join-csv", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--products-csv", type=Path, required=True)
    parser.add_argument("--assignments-csv", type=Path, required=True)
    parser.add_argument("--per-step-csv", type=Path, required=True)
    parser.add_argument("--parts-dir", type=Path, required=True)
    parser.add_argument("--shard", type=int)
    parser.add_argument("--of", type=int, default=1)
    args = parser.parse_args()

    with args.join_csv.open(newline="", encoding="utf-8") as handle:
        join = list(csv.DictReader(handle))
    parts = verdict.load_part_rows(args.out_dir / "parts.jsonl")
    exported = {p.stem for p in (args.out_dir / "exported").glob("*.stp")}
    oracle = sof.load_oracle_jsonl(args.oracle_jsonl)
    by_step: dict[str, list] = defaultdict(list)
    grouped: dict[tuple[str, str], list] = defaultdict(list)
    for solid in oracle:
        by_step[solid.step_file].append(solid)
        grouped[(solid.step_file, solid.product_name)].append(solid)
    stems_of: dict[tuple[str, str], list[str]] = {}
    for row in join:
        bucket = stems_of.setdefault((row["step_file"], row["product_name"]), [])
        bucket += [s.strip() for s in (row["catpart_stem"] or "").split(";")
                   if s.strip() and s.strip() not in bucket]

    if args.shard is not None:
        match_shard(args, join, by_step, grouped)
        return 0

    matches = {}
    for path in sorted(args.parts_dir.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            matches[(record["row"]["step_file"], record["product"])] = record
    absent = sorted(set(grouped) - set(matches))
    if absent:
        raise SystemExit(f"{len(absent)} products are not matched, first {absent[0]}")

    products, assignments, per_step = [], [], []
    for step in sorted(by_step):
        total: Counter = Counter()
        unmatched = []
        for product in sorted(p for s, p in grouped if s == step):
            record = matches[(step, product)]
            row = record["row"]
            unmatched += [tuple(item) for item in record["unmatched"]]
            total.update({k: v for k, v in row.items() if k != "step_file"})
            reasons = Counter(reason for _step, _entity, reason in record["unmatched"])
            faces = row["oracle_faces_total"]
            matched = row["faces_matched_halfcyl"]
            products.append({
                "step_file": step, "product_name": product,
                "catpart_stem": ";".join(stems_of.get((step, product), [])),
                "oracle_solids": len(grouped[(step, product)]), "oracle_faces": faces,
                "matched_faces": matched, "unmatched_faces": faces - matched,
                **{reason: reasons.pop(reason, 0) for reason in REASONS},
                "other_reason": sum(reasons.values()),
            })
        step_parts = [parts.get(stem, {"stem": stem, "status": "error", "refusal": "not-run"})
                      for stem in verdict.join_stems_by_step(join).get(step, [])]
        per_step.append(verdict.finalize_step_row(
            {"step_file": step, **total}, unmatched, step_parts, exported))
    verdict.write_per_step_csv(args.per_step_csv, per_step)

    for (step, product), stems in sorted(stems_of.items()):
        for stem in stems:
            part = parts.get(stem, {"status": "error", "refusal": "not-run"})
            ok = stem in exported
            refusal = "" if ok else str(part.get("refusal") or "export-missing")
            assignments.append({
                "step_file": step, "product_name": product, "catpart_stem": stem,
                "status": "exported" if ok else part.get("status", "error"),
                "cause": "" if ok else verdict.cause_label(refusal, str(part.get("status", "error"))),
                "detail": re.sub(r"/home/[^\s:]+/", "", refusal)[:200],
            })

    write(args.products_csv, PRODUCT_HEADER, products)
    write(args.assignments_csv, ASSIGNMENT_HEADER, assignments)
    print(f"products={len(products)} matched={sum(r['matched_faces'] for r in products)} "
          f"unmatched={sum(r['unmatched_faces'] for r in products)} assignments={len(assignments)} "
          f"not_exported={sum(r['status'] != 'exported' for r in assignments)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
