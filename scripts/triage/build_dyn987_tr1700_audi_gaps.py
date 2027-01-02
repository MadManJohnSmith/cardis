#!/usr/bin/env python3
"""dyn-987: totals of the TR-1700 and Audi re-measurement, before and after.

Reads committed files only.  The per-product, per-assignment and per-triangle
tables come from ``scan_dyn987_tr1700_rerun.py`` and
``scan_dyn987_audi_missing.py``, which need the parts.  ``--check`` recomputes
the summary and writes nothing.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "docs/evidence/data"
OUT = "dyn-987-summary.csv"
REASONS = [
    "missing_solid_export", "offset_or_radius_mismatch", "angle_mismatch",
    "extra_or_missing_face_count", "frame_unaligned", "unsupported_surface_type",
    "other_reason",
]


def rows(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def export_class(states: list[bool]) -> str:
    if not states:
        return "no-catpart"
    if all(states):
        return "all-parts-exported"
    return "some-parts-exported" if any(states) else "no-part-exported"


def summary() -> list[dict[str, object]]:
    out: list[dict[str, object]] = []

    def add(section: str, key: str, before: object, after: object) -> None:
        out.append({"section": section, "key": key, "before": before, "after": after})

    old = rows("n502-issue83-rerun-per-step.csv")
    new = rows("dyn-987-issue83-per-step.csv")
    for key in ("oracle_faces_total", "faces_matched_halfcyl", "solids_paired",
                "parts_total", "parts_exported", "parts_failed"):
        add("tr1700", key, sum(int(r[key]) for r in old), sum(int(r[key]) for r in new))
    for a, b in zip(old, new, strict=True):
        assert a["step_file"] == b["step_file"]
        add("tr1700_matched_by_step", a["step_file"],
            a["faces_matched_halfcyl"], b["faces_matched_halfcyl"])

    products = rows("dyn-987-tr1700-products.csv")
    states: dict[tuple[str, str], list[bool]] = {}
    for r in rows("dyn-987-tr1700-assignments.csv"):
        states.setdefault((r["step_file"], r["product_name"]), []).append(r["status"] == "exported")
    short = [r for r in products if int(r["unmatched_faces"])]
    for reason in REASONS:
        add("unmatched_faces_by_reason", reason, "", sum(int(r[reason]) for r in short))
    faces: Counter = Counter()
    for r in short:
        key = export_class(states.get((r["step_file"], r["product_name"]), []))
        faces[key] += int(r["unmatched_faces"])
    for key, count in sorted(faces.items()):
        add("unmatched_faces_by_product_export", key, "", count)
    causes = Counter(r["cause"] for r in rows("dyn-987-tr1700-assignments.csv")
                     if r["status"] != "exported")
    for key, count in sorted(causes.items()):
        add("assignments_not_exported", key, "", count)

    mesh = rows("dyn-987-tr1700-mesh-ab.csv")
    changed = [r for r in mesh if r["changed"] == "1"]
    add("tr1700_mesh", "parts", len(mesh), len(mesh))
    add("tr1700_mesh", "changed_parts", "", len(changed))
    add("tr1700_mesh", "parts_with_more_triangles", "",
        sum(int(r["triangles_fix"]) > int(r["triangles_main"]) for r in changed))
    add("tr1700_mesh", "parts_with_fewer_triangles", "",
        sum(int(r["triangles_fix"]) < int(r["triangles_main"]) for r in changed))
    add("tr1700_mesh", "triangles", sum(int(r["triangles_main"]) for r in mesh),
        sum(int(r["triangles_fix"]) for r in mesh))
    add("tr1700_mesh", "parts_below_the_1275_parent", "",
        sum(r["triangles_before_1275"] != ""
            and int(r["triangles_fix"]) < int(r["triangles_before_1275"]) for r in changed))

    audi = json.loads((DATA / "phase4-weld-diagnosis-audi.json").read_text(encoding="utf-8"))
    missing = rows("dyn-987-audi-missing-triangles.csv")
    add("audi", "reference_triangles", audi["ref_triangles"], audi["ref_triangles"])
    add("audi", "missing_triangles", audi["ref_triangles"] - audi["ours_triangles"], len(missing))
    add("audi", "missing_area_mm2", round(audi["area_ref_mm2"] - audi["area_ours_mm2"]),
        round(sum(float(r["area_mm2"]) for r in missing)))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, ["section", "key", "before", "after"], lineterminator="\n")
    writer.writeheader()
    writer.writerows(summary())
    path = DATA / OUT
    if not args.check:
        path.write_text(buffer.getvalue(), encoding="utf-8")
        return 0
    if not path.is_file() or path.read_text(encoding="utf-8") != buffer.getvalue():
        print(f"FAIL {OUT} differs from a rebuild")
        return 1
    print("PASS dyn-987")
    return 0


if __name__ == "__main__":
    sys.exit(main())
