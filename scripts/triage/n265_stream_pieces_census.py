#!/usr/bin/env python3
"""Which Dev parts store a stream in several pieces, and what that costs (N-265, #1147).

For every ``split=dev``, ``kind=part`` row of the manifest whose file is
under ``--corpus-root`` with the manifest's sha256, rebuild the bytes with
:func:`catpart.stream_pieces.rebuild_streams`.  When a piece moves, export
the mesh from the raw and from the rebuilt bytes and score both with the L2
gate of the fitness runner.

Writes ``dyn-884-stream-pieces-parts.csv`` (one row per part read).  A part
that is missing or whose bytes differ from the manifest is listed with
status ``missing`` / ``other-bytes`` and is not read further.

Usage::

    PYTHONPATH=src python3 scripts/triage/n265_stream_pieces_census.py \\
        --corpus-root <root> [--out <csv>] [--jobs 4] [--max-bytes N]
    python3 scripts/triage/n265_stream_pieces_census.py --check

``--check`` needs no corpus: it counts the committed rows and refuses a part
that stops passing L2, whose closed mesh opens, or whose catalog does not
walk to its trailer.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.fitness.runner import _score_export  # noqa: E402
from catpart.geometry import export  # noqa: E402
from catpart.geometry.errors import ExportError  # noqa: E402
from catpart.stream_pieces import rebuild_streams  # noqa: E402

MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
OUT = ROOT / "docs" / "evidence" / "data" / "dyn-884-stream-pieces-parts.csv"
ARM = ("l2", "failed_check", "error_class", "vertices", "triangles", "open_edges", "closed")
FIELDS = (
    "sha256",
    "local_path",
    "status",
    "reason",
    "outer",
    "nested",
    *(f"raw_{name}" for name in ARM),
    *(f"rebuilt_{name}" for name in ARM),
    "mesh",
)


def faces(vertices, triangles) -> bytes:
    """A digest of the triangles by position, whatever their order."""
    soup = []
    for triangle in triangles:
        a, b, c = (tuple(vertices[index]) for index in triangle)
        soup.append(min((a, b, c), (b, c, a), (c, a, b)))
    return hashlib.sha256(repr(sorted(soup)).encode()).digest()


def measure(data, route=export._export_data) -> tuple[dict, bytes, bytes]:
    """The L2 score of one export, a digest of the mesh and one of its faces."""
    try:
        summary, vertices, triangles = route(data)[:3]
        summary.setdefault("quality", export.quality_block(summary))
    except ExportError as exc:
        return {"l2": "fail", "error_class": exc.error_class}, b"", b""
    except Exception as exc:  # noqa: BLE001 - one part must not stop the census
        return {"l2": "fail", "error_class": f"crash:{type(exc).__name__}"}, b"", b""
    score = _score_export(summary)
    mesh = score["mesh"]
    digest = hashlib.sha256(repr((vertices, triangles)).encode()).digest()
    return {
        "l2": score["status"],
        "failed_check": score["failed_check"] or "",
        "vertices": score["vertex_count"],
        "triangles": score["triangle_count"],
        "open_edges": mesh["boundary_edge_count"],
        "closed": mesh["closed"],
    }, digest, faces(vertices, triangles)


def census_row(job: tuple[str, dict]) -> dict:
    root, part = job
    row = {"sha256": part["sha256"], "local_path": part["local_path"]}
    path = Path(root) / part["local_path"]
    if not path.is_file():
        return {**row, "status": "missing"}
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != part["sha256"]:
        return {**row, "status": "other-bytes"}
    result = rebuild_streams(data)
    if result.reason:
        return {**row, "status": "refused", "reason": result.reason}
    outer = next((line for line in result.log if line.startswith("outer")), "")
    nested = [line.rsplit(": ", 1)[1] for line in result.log if line.startswith("nested")]
    row["outer"] = "whole" if outer == "outer: whole" else "moved"
    row["nested"] = " ".join(nested)
    if not result.moved:
        return {**row, "status": "whole"}
    # ``_export_data`` puts the streams in one piece; its routes do not.
    before, mesh_before, faces_before = measure(data, export._export_routes)
    after, mesh_after, faces_after = measure(result.data)
    if before != after or faces_before != faces_after:
        mesh = "changed"
    else:
        mesh = "same" if mesh_before == mesh_after else "other-order"
    return {
        **row,
        "status": "rebuilt",
        **{f"raw_{name}": before.get(name, "") for name in ARM},
        **{f"rebuilt_{name}": after.get(name, "") for name in ARM},
        "mesh": mesh,
    }


def check(path: Path = OUT) -> int:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    bad = [
        f"{row['sha256'][:12]}: worse on the rebuilt bytes"
        for row in rows
        if (row["raw_l2"] == "pass" and row["rebuilt_l2"] != "pass")
        or (row["raw_closed"] == "True" and row["rebuilt_closed"] != "True")
    ]
    bad += [
        f"{row['sha256'][:12]}: {row['reason']}"
        for row in rows
        if row["status"] == "refused" and row["reason"] != "not-a-catia-container"
    ]
    status = Counter(row["status"] for row in rows)
    mesh = Counter(row["mesh"] for row in rows if row["mesh"])
    print(f"{len(rows)} parts: {dict(sorted(status.items()))}, meshes: {dict(sorted(mesh.items()))}")
    print("\n".join(bad), end="\n" if bad else "")
    return 1 if bad else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--min-bytes", type=int, default=0, help="skip smaller parts")
    parser.add_argument("--max-bytes", type=int, help="skip larger parts (a quick look)")
    args = parser.parse_args()
    if args.check:
        return check()
    if args.corpus_root is None:
        parser.error("--corpus-root is needed without --check")
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        parts = [
            row
            for row in csv.DictReader(handle)
            if row["split"] == "dev" and row["kind"] == "part"
        ]
    limit = args.max_bytes or sys.maxsize
    parts = [row for row in parts if args.min_bytes <= int(row["size_bytes"]) <= limit]
    parts.sort(key=lambda row: int(row["size_bytes"]))
    rows = []
    with ProcessPoolExecutor(args.jobs) as pool:
        jobs = [(str(args.corpus_root), part) for part in parts]
        for done, row in enumerate(pool.map(census_row, jobs), 1):
            rows.append(row)
            if done % 100 == 0:
                print(f"{done}/{len(parts)}", file=sys.stderr, flush=True)
    rows.sort(key=lambda row: row["sha256"])
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, FIELDS, restval="", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return check(args.out)


if __name__ == "__main__":
    raise SystemExit(main())
