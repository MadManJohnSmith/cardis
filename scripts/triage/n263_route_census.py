#!/usr/bin/env python3
"""Census of the export route and the display points of the Dev parts (N-263, #1143).

One CSV row per part: the L2 result, the route that gave the mesh (``store``,
``surface``, ``grid``, ``face_gp``, ``seebody``, ``display``), the mesh, the
compact see-body mesh that the same bytes can give, and the counts of the
display sidecar. It edits no decoder and opens only ``split=dev`` rows of the
manifest. ``build_dyn891_trimmed_mesh_first.py`` joins the runs of two
checkouts.

    python scripts/triage/n263_route_census.py --corpus-root DIR --source-root CHECKOUT --out base.csv
    python scripts/triage/n263_route_census.py --parts 0f0ff88b4bab,bdd7ec876d08 --out some.csv
"""

from __future__ import annotations

import argparse
import csv
import sys
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"

FIELDS = [
    "sha256",
    "local_path",
    "size_bytes",
    "status",
    "failed_check",
    "route",
    "triangles",
    "boundary_edges",
    "vertices",
    "bbox_min",
    "bbox_max",
    "surface_tessellated",
    "surface_untrimmed",
    "seebody_triangles",
    "seebody_boundary_edges",
    "seebody_bbox_min",
    "seebody_bbox_max",
    "seebody_records_total",
    "seebody_records_accepted",
    "seebody_guard_refused",
    "display_points",
    "display_segments",
    "bagrep_arrays",
    "bagrep_points",
    "display_sources",
    "error",
]


def _route(summary: dict) -> str:
    if "surface_tessellation" in summary:
        return "surface"
    if "grid_meshing" in summary:
        return "grid"
    if "bagrep_face_gp" in summary:
        return "face_gp"
    if "seebody_gp" in summary:
        return "seebody"
    if "no_surface_display" in summary:
        return "display"
    if summary.get("facet_record_count"):
        return "store"
    return "store"


def _mesh_stats(triangles) -> tuple[int, int]:
    from catpart.geometry import mesh

    stats = mesh.mesh_stats(triangles)
    return len(triangles), stats.boundary_edges


def _bbox(vertices) -> tuple[tuple, tuple] | tuple[None, None]:
    from catpart.geometry import mesh

    if not vertices:
        return None, None
    return mesh.bounding_box(vertices)


def measure(row: dict[str, str], corpus_root: str) -> dict[str, str]:
    from catpart.fitness.runner import _score_export
    from catpart.geometry import export, seebody_gp
    from catpart.geometry.errors import ExportError

    path = Path(corpus_root) / row["local_path"]
    record = {field: "" for field in FIELDS}
    record.update(
        sha256=row["sha256"],
        local_path=row["local_path"],
        size_bytes=row["size_bytes"],
    )
    data = path.read_bytes()
    try:
        summary = export._export_data(data)[0]
        scored = _score_export(summary)
        record["status"] = scored["status"]
        record["failed_check"] = scored["failed_check"] or ""
        record["route"] = _route(summary)
        record["triangles"] = str(summary["triangle_count"])
        record["boundary_edges"] = str(summary["mesh"]["boundary_edge_count"])
        record["vertices"] = str(summary["vertex_count"])
        bbox = summary["bounding_box"]
        record["bbox_min"] = " ".join(f"{value:.6g}" for value in bbox["min"])
        record["bbox_max"] = " ".join(f"{value:.6g}" for value in bbox["max"])
        surface = summary.get("surface_tessellation") or {}
        record["surface_tessellated"] = str(surface.get("tessellated", ""))
        record["surface_untrimmed"] = str(surface.get("untrimmed_domain", ""))
        display = summary.get("no_surface_display") or {}
        if display:
            record["display_points"] = str(display.get("points", ""))
            record["display_segments"] = str(display.get("curve_segments", ""))
            record["bagrep_arrays"] = str(display.get("bagrep_arrays", ""))
            record["bagrep_points"] = str(display.get("bagrep_points", ""))
            record["display_sources"] = " ".join(display.get("sources", ()))
    except ExportError as exc:
        # The same classification the L2 gate records: a refusal is a
        # failed part, not a crash.
        record["status"] = "fail"
        record["failed_check"] = exc.error_class
        record["error"] = f"{exc.error_class}: {exc.detail}"
    except Exception as exc:  # noqa: BLE001 - census keeps going
        record["status"] = "crash"
        record["error"] = f"{type(exc).__name__}: {exc}"
        traceback.print_exc()
    try:
        scan = seebody_gp.scan_part(data)
    except Exception as exc:  # noqa: BLE001
        record["error"] = (record["error"] + " " if record["error"] else "") + (
            f"seebody {type(exc).__name__}: {exc}"
        )
        scan = None
    if scan is not None:
        triangles, boundary = _mesh_stats(scan.triangles)
        bbox_min, bbox_max = _bbox(scan.vertices)
        record["seebody_triangles"] = str(triangles)
        record["seebody_boundary_edges"] = str(boundary)
        record["seebody_bbox_min"] = (
            " ".join(f"{value:.6g}" for value in bbox_min) if bbox_min else ""
        )
        record["seebody_bbox_max"] = (
            " ".join(f"{value:.6g}" for value in bbox_max) if bbox_max else ""
        )
        record["seebody_records_total"] = str(scan.records_total)
        record["seebody_records_accepted"] = str(scan.records_accepted)
        record["seebody_guard_refused"] = str(scan.records_total - scan.records_accepted)
    return record


def dev_rows() -> list[dict[str, str]]:
    with MANIFEST.open(newline="") as handle:
        return [
            row
            for row in csv.DictReader(handle)
            if row.get("kind") == "part"
            and row.get("split") == "dev"
            and row.get("local_path")
        ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path, default=ROOT)
    parser.add_argument(
        "--source-root",
        type=Path,
        default=None,
        help="checkout whose src/ is measured (default: this checkout)",
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--parts", default="", help="comma-separated sha12/sha256 prefixes")
    parser.add_argument("--merge", type=Path, nargs="+", help="merge shard CSVs into --out")
    args = parser.parse_args(argv)

    if args.source_root is not None:
        sys.path.insert(0, str(args.source_root.resolve() / "src"))

    if args.merge:
        rows: list[dict[str, str]] = []
        for path in args.merge:
            with path.open(newline="") as handle:
                rows.extend(csv.DictReader(handle))
        rows.sort(key=lambda row: row["sha256"])
        duplicates = len(rows) - len({row["sha256"] for row in rows})
        if duplicates:
            raise SystemExit(f"merge: {duplicates} duplicate part rows")
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        print(f"merged {len(rows)} rows into {args.out}")
        return 0

    rows = dev_rows()
    rows.sort(key=lambda row: row["sha256"])
    if args.parts:
        wanted = tuple(value for value in args.parts.split(",") if value)
        rows = [row for row in rows if row["sha256"].startswith(wanted)]
    if args.offset or args.limit:
        end = args.offset + args.limit if args.limit else None
        rows = rows[args.offset:end]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        if args.jobs <= 1:
            for index, row in enumerate(rows):
                writer.writerow(measure(row, str(args.corpus_root)))
                handle.flush()
                if index % 20 == 0:
                    print(f"{index}/{len(rows)}", flush=True)
        else:
            with ProcessPoolExecutor(max_workers=args.jobs) as pool:
                futures = [
                    pool.submit(measure, row, str(args.corpus_root)) for row in rows
                ]
                for index, future in enumerate(futures):
                    writer.writerow(future.result())
                    handle.flush()
                    if index % 20 == 0:
                        print(f"{index}/{len(rows)}", flush=True)
    print(f"wrote {args.out} ({len(rows)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
