#!/usr/bin/env python3
"""dyn-987: the Issue #83 match split per STEP product and per assignment.

Reads a finished ``issue83_verdict.py`` export directory (``parts.jsonl`` and
``exported/*.stp``), the oracle JSONL and the TR-1700 snapshot.  Matches with
``issue83_verdict.evaluate_step_instances`` one product at a time, with the
transforms of the whole STEP, and writes one row per product and one row per
(STEP, product, CATPart stem) assignment.
"""

from __future__ import annotations

import argparse
import csv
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--w9-dir", type=Path, required=True)
    parser.add_argument("--oracle-jsonl", type=Path, required=True)
    parser.add_argument("--join-csv", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--products-csv", type=Path, required=True)
    parser.add_argument("--assignments-csv", type=Path, required=True)
    args = parser.parse_args()

    with args.join_csv.open(newline="", encoding="utf-8") as handle:
        join = list(csv.DictReader(handle))
    parts = verdict.load_part_rows(args.out_dir / "parts.jsonl")
    exported = {p.stem for p in (args.out_dir / "exported").glob("*.stp")}
    oracle = sof.load_oracle_jsonl(args.oracle_jsonl)
    by_step: dict[str, list] = defaultdict(list)
    for solid in oracle:
        by_step[solid.step_file].append(solid)
    mine, failures = verdict.load_exported_solids(args.out_dir / "exported")
    for failure in failures:
        print(f"warning: unparsable export {failure}", file=sys.stderr)
    assigned = sof._assign_step_files(mine, dict(by_step), join)
    poses = sof.walk_poses(args.w9_dir, sorted(by_step))
    occurrences = sof.walk_occurrences(args.w9_dir, sorted(by_step))

    stems_of: dict[tuple[str, str], list[str]] = {}
    for row in join:
        bucket = stems_of.setdefault((row["step_file"], row["product_name"]), [])
        bucket += [s.strip() for s in (row["catpart_stem"] or "").split(";")
                   if s.strip() and s.strip() not in bucket]

    products, assignments = [], []
    for step in sorted(by_step):
        solids = by_step[step]
        transform = sof._step_transforms(step, solids, poses, occurrences)
        grouped: dict[str, list] = defaultdict(list)
        for solid in solids:
            grouped[solid.product_name].append(solid)
        for product, group in sorted(grouped.items()):
            row, unmatched = verdict.evaluate_step_instances(
                step, group, assigned.get(step, []), transform, join, band=sof.STANDARD)
            reasons = Counter(reason for _step, _entity, reason in unmatched)
            faces = row["oracle_faces_total"]
            matched = row["faces_matched_halfcyl"]
            products.append({
                "step_file": step, "product_name": product,
                "catpart_stem": ";".join(stems_of.get((step, product), [])),
                "oracle_solids": len(group), "oracle_faces": faces,
                "matched_faces": matched, "unmatched_faces": faces - matched,
                **{reason: reasons.pop(reason, 0) for reason in REASONS},
                "other_reason": sum(reasons.values()),
            })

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
