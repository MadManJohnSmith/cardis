#!/usr/bin/env python3
"""What each part of the early-V5 B-rep census gives through the export route (N-220, #810).

One row per part of ``early-brep-census.csv``: does the chain frame, does the
body decode, is the mesh a closed and oriented shell, its volume, and its L2
status on both sides of the all-Dev A/B. Where the file also stores the display
facets of the same body (``face_gp``, another container and another reader), the
row has their volume and the largest distance between the two bounding boxes.

    python scripts/triage/early_brep_outcome.py --corpus-root <corpus>
    python scripts/triage/early_brep_outcome.py --check

``--check`` needs no corpus: the parts are those of the census, the L2 columns
are those of the A/B, and each part that the A/B gains decodes to a closed,
oriented shell of positive volume. Dev split only.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

DATA = ROOT / "docs/evidence/data"
CENSUS_CSV = DATA / "early-brep-census.csv"
AB_CSV = DATA / "ab-f3a4617-a33a8eb-all-dev.csv"
OUT_CSV = DATA / "early-brep-outcome.csv"
FIELDS = (
    "sha12", "framed", "decoded", "faces", "triangles", "closed", "oriented", "volume_mm3",
    "display_triangles", "display_volume_mm3", "display_box_gap_mm", "l2_before", "l2_after",
)


def read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def l2_statuses() -> dict[str, dict[str, str]]:
    return {
        row["sha256"][:12]: {
            "l2_before": f"{row['base_status']} {row['base_detail']}".strip(),
            "l2_after": f"{row['head_status']} {row['head_detail']}".strip(),
        }
        for row in read(AB_CSV)
    }


def volume(body) -> float:
    total = 0.0
    for a, b, c in ((body.vertices[i] for i in triangle) for triangle in body.triangles):
        total += (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            + a[1] * (b[2] * c[0] - b[0] * c[2])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        ) / 6.0
    return total


def box(body) -> list[float]:
    used = [body.vertices[i] for i in {i for triangle in body.triangles for i in triangle}]
    return [side(point[k] for point in used) for side in (min, max) for k in range(3)]


def measure(path: Path) -> dict[str, str]:
    from catpart.geometry import e5_planar, early_brep, face_gp, mesh

    data = path.read_bytes()
    records = early_brep.frame_records(data)
    body = e5_planar._decode_records(records) if records is not None else None
    row = {"framed": str(records is not None), "decoded": str(body is not None)}
    if body is None:
        return row
    stats = mesh.mesh_stats(body.triangles)
    display = face_gp.scan_part(data)
    if display is not None and display.triangles:
        row |= {
            "display_triangles": str(len(display.triangles)),
            "display_volume_mm3": f"{volume(display):.6f}",
            "display_box_gap_mm": f"{max(abs(p - q) for p, q in zip(box(body), box(display))):.6f}",
        }
    return row | {
        "faces": str(len(body.face_ids)),
        "triangles": str(len(body.triangles)),
        "closed": str(stats.closed and stats.manifold),
        "oriented": str(stats.oriented),
        "volume_mm3": f"{volume(body):.6f}",
    }


def check() -> list[str]:
    rows, l2 = read(OUT_CSV), l2_statuses()
    bad = []
    if [r["sha12"] for r in rows] != [r["sha12"] for r in read(CENSUS_CSV)]:
        bad.append("the parts are not those of the census")
    bad += [f"{r['sha12']}: L2 differs from the A/B" for r in rows if r != r | l2[r["sha12"]]]
    good = {
        r["sha12"] for r in rows
        if r["closed"] == r["oriented"] == "True" and float(r["volume_mm3"]) > 0
    }
    gained = {r["sha256"][:12] for r in read(AB_CSV) if r["change"] == "gained"}
    bad += [f"{sha}: gained without a closed positive shell" for sha in sorted(gained - good)]
    return bad


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--corpus-root", type=Path)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    if not args.check:
        if args.corpus_root is None:
            ap.error("--corpus-root is needed without --check")
        paths = {
            r["sha256"][:12]: r["local_path"]
            for r in read(ROOT / "manifests/corpus-manifest.csv")
            if r["split"] == "dev" and r["kind"] == "part"
        }
        l2 = l2_statuses()
        with OUT_CSV.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS, restval="", lineterminator="\n")
            writer.writeheader()
            for row in read(CENSUS_CSV):
                sha = row["sha12"]
                writer.writerow(
                    {"sha12": sha} | measure(args.corpus_root / paths[sha]) | l2[sha]
                )
    bad = check()
    print("\n".join(bad) or f"early_brep_outcome: OK, {len(read(OUT_CSV))} parts")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
