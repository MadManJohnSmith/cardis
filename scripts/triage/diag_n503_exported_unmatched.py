#!/usr/bin/env python3
"""Why MD-Medio-Stern's exported products still leave faces unmatched (#884).

`MD-Medio-Stern` has 196,231 oracle faces and 186,967 unmatched ones.  A
sample of the `no-closed-shell` class showed that most of its CATParts
export on the current emitter, so the largest remaining class is not a
refusal but a *mismatch*: solids that exist in our STEP and are still not
credited by the matcher.  This script measures that population product by
product, with the shipped matcher and its unchanged `STANDARD` band:

* per oracle solid: the exported solid it paired with (if any) and the
  worst face residual of the pairing, or the first reason it did not pair;
* per oracle face that is not credited: the first reason code of
  `step_oracle_fidelity.classify_unmatched` and the nearest same-type
  exported face with both parameter sets and the measured angle/distance;
* per product: the sums and the cause histogram.

Nothing is re-tuned: `pair_solids`, `match_faces`, `compare_surfaces` and
`classify_unmatched` are called as shipped.  A product is in scope when at
least one of its CATPart stems emitted in the committed sample
(`n503-medio-stern-sample.csv`).

Modes::

    # measure (needs the W9 snapshot, the oracle JSONL and the merged run dir)
    diag_n503_exported_unmatched.py --run \\
        --w9-dir ~/.local/state/catpart-parser/w9-sub/<snapshot> \\
        --oracle-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-26/oracle_solids.jsonl \\
        --run-dir ~/.local/state/catpart-parser/coding-plan/runs/n502-merged \\
        --join-csv docs/evidence/data/n501-tr1700-product-failure.csv \\
        --sample-csv docs/evidence/data/n503-medio-stern-sample.csv \\
        --out-products .runtime/n503/diag/products.csv \\
        --out-solids .runtime/n503/diag/solids.csv

    # pure in-memory checks of the classification helpers
    diag_n503_exported_unmatched.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[2]
for entry in (str(ROOT / "src"), str(ROOT / "scripts" / "triage")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import issue83_verdict as v  # noqa: E402
import step_oracle_fidelity as sof  # noqa: E402
from catpart.geometry.export import export_mesh_with_faces  # noqa: E402

STEP = "MD-Medio-Stern"

#: A nearest-miss is "near" when its band-normalised score is at most this
#: many band widths: the measured ceiling split per cause.
NEAR_FACTOR = 10.0
FAR_FACTOR = 100.0

PRODUCT_COLUMNS = (
    "sha12",
    "product_name",
    "stems",
    "emitted_stems",
    "oracle_solids",
    "oracle_faces",
    "our_solids",
    "our_faces",
    "decoded_groups",
    "decoded_triangles",
    "solids_paired",
    "faces_credited_strict",
    "faces_credited_halfcyl",
    "faces_unmatched",
    "cause_solid_not_paired",
    "cause_no_candidate",
    "cause_count_gate",
    "cause_zero_face_overlap",
    "cause_unsupported_surface_type",
    "cause_angle_mismatch",
    "cause_offset_or_radius_mismatch",
    "cause_extra_or_missing_face_count",
    "cause_frame_unaligned",
    "near_miss_faces",
    "far_miss_faces",
    "hopeless_faces",
    "top_cause",
    "top_cause_faces",
)

SOLID_COLUMNS = (
    "sha12",
    "product_name",
    "oracle_solid_eid",
    "oracle_faces",
    "our_solid_eid",
    "our_faces",
    "paired",
    "matched_strict",
    "matched_halfcyl",
    "max_pair_angle_rad",
    "max_pair_distance_mm",
    "unpaired_reason",
    "best_candidate_faces",
    "count_delta",
    "ungated_matched",
    "ungated_halfcyl",
    "ungated_max_distance_mm",
    "first_unmatched_face_index",
    "first_unmatched_entity",
    "first_unmatched_reason",
    "first_unmatched_angle_rad",
    "first_unmatched_distance_mm",
    "nearest_our_face_index",
    "nearest_our_entity",
    "oracle_params",
    "nearest_our_params",
)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _params(surface: Any) -> str:
    """Compact, deterministic parameter text of one surface."""
    pieces = []
    for key in sorted(surface.params):
        value = surface.params[key]
        if isinstance(value, (int, float)):
            pieces.append(f"{key}={float(value):.9g}")
        elif isinstance(value, (list, tuple)) and all(
            isinstance(item, (int, float)) for item in value
        ):
            pieces.append(
                f"{key}=(" + ",".join(f"{float(item):.9g}" for item in value) + ")"
            )
        else:
            pieces.append(f"{key}={value}")
    if surface.axial is not None:
        pieces.append(f"axial=({surface.axial[0]:.9g},{surface.axial[1]:.9g})")
    if surface.angular is not None:
        pieces.append(
            f"angular=({surface.angular[0]:.9g},{surface.angular[1]:.9g})"
        )
    return ";".join(pieces)


def _nearest(face: Any, our_faces: Sequence[Any]) -> tuple[int, Any] | None:
    best: tuple[int, sof.SurfaceDiff] | None = None
    for index, mine in enumerate(our_faces):
        diff = sof.compare_surfaces(face, mine)
        if not diff.same_type:
            continue
        if best is None or (diff.angle, diff.distance) < (
            best[1].angle,
            best[1].distance,
        ):
            best = (index, diff)
    return best


def _miss_band(diff: Any) -> str:
    """Classify a nearest miss by its band-normalised size."""
    if not math.isfinite(diff.angle) or not math.isfinite(diff.distance):
        return "hopeless"
    score = max(
        diff.angle / sof.STANDARD.angle, diff.distance / sof.STANDARD.distance
    )
    if score <= NEAR_FACTOR:
        return "near"
    if score <= FAR_FACTOR:
        return "far"
    return "hopeless"


def _stems_by_product(join_rows: list[dict], step: str) -> dict[str, set[str]]:
    stems: dict[str, set[str]] = defaultdict(set)
    for row in join_rows:
        if row.get("step_file") != step:
            continue
        for stem in (row.get("catpart_stem") or "").split(";"):
            if stem:
                stems[row["product_name"]].add(stem)
    return stems


def _sha12_by_stem(join_rows: list[dict], step: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for row in join_rows:
        if row.get("step_file") != step:
            continue
        hashes = (row.get("catpart_sha256") or "").split(";")
        stems = (row.get("catpart_stem") or "").split(";")
        for stem, sha in zip(stems, hashes):
            if stem and sha:
                out.setdefault(stem, sha[:12])
    return out


def measure(args: argparse.Namespace) -> int:
    join_rows = read_csv(args.join_csv)
    emitted = {
        row["stem"]
        for row in read_csv(args.sample_csv)
        if row.get("status") == "emitted"
    }
    stems_by_product = _stems_by_product(join_rows, STEP)
    sha_by_stem = _sha12_by_stem(join_rows, STEP)
    oracle_all = sof.load_oracle_jsonl(args.oracle_jsonl)
    oracle_by_step: dict[str, list[sof.Solid]] = defaultdict(list)
    for solid in oracle_all:
        oracle_by_step[solid.step_file].append(solid)
    oracle = oracle_by_step[STEP]
    mine, parse_failures = v.load_exported_solids(args.run_dir / "exported")
    for failure in parse_failures:
        print(f"warning: unparsable export {failure}", file=sys.stderr)
    assigned = sof._assign_step_files(mine, dict(oracle_by_step), join_rows)
    step_mine = assigned.get(STEP, [])
    poses = sof.walk_poses(args.w9_dir, sorted(oracle_by_step))
    occurrences = sof.walk_occurrences(args.w9_dir, sorted(oracle_by_step))
    transform = sof._step_transforms(STEP, oracle, poses, occurrences)
    allowed = sof._allowed_pairs(STEP, oracle, step_mine, join_rows)
    per_solid = sof._per_solid_transforms(transform, oracle)

    decoded: dict[str, tuple[int, int]] = {}

    def decoded_counts(stem: str) -> tuple[int, int]:
        """(face groups, triangles) of one CATPart mesh, decoded once."""
        if stem not in decoded:
            path = args.w9_dir / "Submarine-Tr-1700-S42-Catia" / f"{stem}.CATPart"
            try:
                with open(path, "rb") as handle:
                    data = handle.read()
                _summary, _vertices, triangles, groups = export_mesh_with_faces(data)
                decoded[stem] = (len(groups), len(triangles))
            except Exception:  # noqa: BLE001 - a decode defect is a census cell
                decoded[stem] = (-1, -1)
        return decoded[stem]

    product_rows: dict[str, dict[str, Any]] = {}
    solid_rows: list[dict[str, Any]] = []
    measured = 0
    for oi, solid in enumerate(oracle):
        stems = stems_by_product.get(solid.product_name, set())
        if not stems & emitted:
            continue  # product has no emitting CATPart: out of this census
        if args.limit is not None and measured >= args.limit:
            break
        measured += 1
        pose = per_solid[oi]
        placed = sof.Solid(
            solid.step_file,
            solid.solid_eid,
            solid.solid_name,
            solid.product_name,
            [sof.transform_surface(face, pose) for face in solid.faces],
            solid.volume,
            solid.unit_clause,
        )
        candidate_idx = (
            sorted(allowed.get(oi, ())) if allowed is not None
            else list(range(len(step_mine)))
        )
        candidates = [step_mine[mi] for mi in candidate_idx]
        sha12 = next(
            (sha_by_stem[stem] for stem in sorted(stems) if stem in sha_by_stem),
            "",
        )
        product = product_rows.setdefault(
            solid.product_name,
            {
                "sha12": sha12,
                "product_name": solid.product_name,
                "stems": ";".join(sorted(stems)),
                "emitted_stems": ";".join(sorted(stems & emitted)),
                "oracle_solids": 0,
                "oracle_faces": 0,
                "our_solids": len(candidates),
                "our_faces": sum(len(item.faces) for item in candidates),
                "decoded_groups": sum(
                    decoded_counts(stem)[0] for stem in sorted(stems & emitted)
                ),
                "decoded_triangles": sum(
                    decoded_counts(stem)[1] for stem in sorted(stems & emitted)
                ),
                "solids_paired": 0,
                "faces_credited_strict": 0,
                "faces_credited_halfcyl": 0,
                "faces_unmatched": 0,
                "cause_solid_not_paired": 0,
                "cause_no_candidate": 0,
                "cause_count_gate": 0,
                "cause_zero_face_overlap": 0,
                "cause_unsupported_surface_type": 0,
                "cause_angle_mismatch": 0,
                "cause_offset_or_radius_mismatch": 0,
                "cause_extra_or_missing_face_count": 0,
                "cause_frame_unaligned": 0,
                "near_miss_faces": 0,
                "far_miss_faces": 0,
                "hopeless_faces": 0,
            },
        )
        product["oracle_solids"] += 1
        product["oracle_faces"] += len(placed.faces)
        row: dict[str, Any] = {
            "sha12": sha12,
            "product_name": solid.product_name,
            "oracle_solid_eid": solid.solid_eid,
            "oracle_faces": len(placed.faces),
            "our_solid_eid": "",
            "our_faces": 0,
            "paired": 0,
            "matched_strict": 0,
            "matched_halfcyl": 0,
            "max_pair_angle_rad": "",
            "max_pair_distance_mm": "",
            "unpaired_reason": "",
            "best_candidate_faces": "",
            "count_delta": "",
            "ungated_matched": "",
            "ungated_halfcyl": "",
            "ungated_max_distance_mm": "",
            "first_unmatched_face_index": "",
            "first_unmatched_entity": "",
            "first_unmatched_reason": "",
            "first_unmatched_angle_rad": "",
            "first_unmatched_distance_mm": "",
            "nearest_our_face_index": "",
            "nearest_our_entity": "",
            "oracle_params": "",
            "nearest_our_params": "",
        }
        if not candidates:
            product["cause_no_candidate"] += len(placed.faces)
            product["faces_unmatched"] += len(placed.faces)
            row["unpaired_reason"] = "no_candidate"
            solid_rows.append(row)
            continue
        paired = sof.pair_solids(candidates, [placed], band=sof.STANDARD)
        pair = paired.get(0)
        if pair is None:
            compatible = [
                mi for mi, item in zip(candidate_idx, candidates)
                if sof._counts_compatible(item, placed)
            ]
            reason = "count_gate" if not compatible else "zero_face_overlap"
            product[f"cause_{reason}"] += len(placed.faces)
            product["cause_solid_not_paired"] += len(placed.faces)
            product["faces_unmatched"] += len(placed.faces)
            row["unpaired_reason"] = reason
            # What the unchanged matcher would say without the count gate:
            # report only, the gate itself is not bypassed in the census of
            # paired solids above.
            best = min(
                range(len(candidates)),
                key=lambda k: (
                    abs(len(candidates[k].faces) - len(placed.faces)), k
                ),
            )
            ungated = sof.match_faces(
                candidates[best].faces, placed.faces, sof.STANDARD
            )
            row["best_candidate_faces"] = len(candidates[best].faces)
            row["count_delta"] = (
                len(candidates[best].faces) - len(placed.faces)
            )
            row["ungated_matched"] = ungated.strict
            row["ungated_halfcyl"] = ungated.equiv
            worst = 0.0
            for i, j in ungated.pairs + ungated.halfcyl_extra:
                diff = sof.compare_surfaces(
                    candidates[best].faces[i], placed.faces[j]
                )
                if math.isfinite(diff.distance):
                    worst = max(worst, diff.distance)
            row["ungated_max_distance_mm"] = worst
            if placed.faces:
                face = placed.faces[0]
                row["first_unmatched_face_index"] = 0
                row["first_unmatched_entity"] = face.entity
                row["oracle_params"] = _params(face)
                nearest = _nearest(face, candidates[best].faces)
                if nearest is not None:
                    index, diff = nearest
                    row["nearest_our_face_index"] = index
                    row["nearest_our_entity"] = candidates[best].faces[index].entity
                    row["nearest_our_params"] = _params(candidates[best].faces[index])
                    row["first_unmatched_angle_rad"] = diff.angle
                    row["first_unmatched_distance_mm"] = diff.distance
                    row["first_unmatched_reason"] = (
                        "no_pair_" + _miss_band(diff)
                    )
            solid_rows.append(row)
            continue
        mi, match = pair
        our = candidates[mi]
        product["solids_paired"] += 1
        product["faces_credited_strict"] += match.strict
        product["faces_credited_halfcyl"] += match.equiv
        row.update(
            {
                "our_solid_eid": our.solid_eid,
                "our_faces": len(our.faces),
                "paired": 1,
                "matched_strict": match.strict,
                "matched_halfcyl": match.equiv,
            }
        )
        worst_angle = 0.0
        worst_distance = 0.0
        for i, j in match.pairs + match.halfcyl_extra:
            diff = sof.compare_surfaces(our.faces[i], placed.faces[j])
            if math.isfinite(diff.angle):
                worst_angle = max(worst_angle, diff.angle)
            if math.isfinite(diff.distance):
                worst_distance = max(worst_distance, diff.distance)
        row["max_pair_angle_rad"] = worst_angle
        row["max_pair_distance_mm"] = worst_distance
        credited = {j for _, j in match.pairs} | {j for _, j in match.halfcyl_extra}
        first = True
        for fi, face in enumerate(placed.faces):
            if fi in credited:
                continue
            product["faces_unmatched"] += 1
            reason, _detail = sof.classify_unmatched(
                face, our.faces, sof.STANDARD, pose.label
            )
            product[f"cause_{reason}"] += 1
            nearest = _nearest(face, our.faces)
            miss = _miss_band(nearest[1]) if nearest is not None else "hopeless"
            if miss == "hopeless":
                product["hopeless_faces"] += 1
            else:
                product[f"{miss}_miss_faces"] += 1
            if first:
                first = False
                row["first_unmatched_face_index"] = fi
                row["first_unmatched_entity"] = face.entity
                row["first_unmatched_reason"] = reason
                row["oracle_params"] = _params(face)
                if nearest is not None:
                    index, diff = nearest
                    row["nearest_our_face_index"] = index
                    row["nearest_our_entity"] = our.faces[index].entity
                    row["nearest_our_params"] = _params(our.faces[index])
                    row["first_unmatched_angle_rad"] = diff.angle
                    row["first_unmatched_distance_mm"] = diff.distance
        solid_rows.append(row)

    cause_columns = [column for column in PRODUCT_COLUMNS if column.startswith("cause_")]
    for product in product_rows.values():
        counts = {column: int(product.get(column, 0)) for column in cause_columns}
        top = max(counts.items(), key=lambda item: (item[1], item[0]))
        product["top_cause"] = top[0].removeprefix("cause_")
        product["top_cause_faces"] = top[1]
    products = sorted(
        product_rows.values(),
        key=lambda row: (-int(row["faces_unmatched"]), row["product_name"]),
    )
    solid_rows.sort(
        key=lambda row: (
            row["product_name"],
            row["oracle_solid_eid"] if row["oracle_solid_eid"] is not None else -1,
        )
    )
    args.out_products.parent.mkdir(parents=True, exist_ok=True)
    with args.out_products.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(PRODUCT_COLUMNS), lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(products)
    with args.out_solids.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(SOLID_COLUMNS), lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(solid_rows)
    print(
        f"{len(products)} products, {len(solid_rows)} oracle solids, "
        f"{sum(int(row['faces_unmatched']) for row in products)} unmatched faces"
    )
    return 0


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------


def _selftest() -> int:
    failures: list[str] = []

    def check(condition: bool, message: str) -> None:
        if not condition:
            failures.append(message)

    plane = sof.Surface(sof.PLANE, {"origin": (0.0, 0.0, 0.0), "normal": (0.0, 0.0, 1.0)})
    other = sof.Surface(sof.PLANE, {"origin": (0.0, 0.0, 2.0), "normal": (0.0, 0.0, 1.0)})
    index, diff = _nearest(plane, [other])
    check(index == 0 and abs(diff.distance - 2.0) < 1e-9, "nearest plane distance")
    check(_miss_band(diff) == "hopeless", "2 mm off a 1e-3 band is hopeless")
    close = sof.Surface(sof.PLANE, {"origin": (0.0, 0.0, 5e-4), "normal": (0.0, 0.0, 1.0)})
    check(_miss_band(_nearest(plane, [close])[1]) == "near", "half-band miss is near")
    check("radius=5" in _params(sof.Surface(sof.CYLINDER, {"radius": 5.0})), "params text")
    if failures:
        for message in failures:
            print(f"SELFTEST FAILED: {message}", file=sys.stderr)
        return 1
    print("selftest ok")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--w9-dir", type=Path, default=None)
    parser.add_argument("--oracle-jsonl", type=Path, default=None)
    parser.add_argument("--run-dir", type=Path, default=None)
    parser.add_argument("--join-csv", type=Path, default=None)
    parser.add_argument("--sample-csv", type=Path, default=None)
    parser.add_argument("--out-products", type=Path, default=None)
    parser.add_argument("--out-solids", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=None,
                        help="debug: cap the oracle solids measured")
    args = parser.parse_args(argv)
    if args.selftest:
        return _selftest()
    if args.run:
        missing = [
            name for name in (
                "w9_dir", "oracle_jsonl", "run_dir", "join_csv", "sample_csv",
                "out_products", "out_solids",
            ) if getattr(args, name) is None
        ]
        if missing:
            parser.error("--run missing " + ", ".join("--" + n.replace("_", "-") for n in missing))
        return measure(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
