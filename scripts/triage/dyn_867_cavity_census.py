#!/usr/bin/env python3
"""Census of Dev parts with more than one closed shell, before and after closure (dyn-867).

For every Dev part of ``manifests/corpus-manifest.csv`` the script decodes the
stored triangle soup, splits it into edge-connected components *without*
changing any winding (the stored signed volume), records containment, then
runs :func:`catpart.brep.shell_closure.close_shells` and repeats the split on
its output.  A part is written when the closure output has more than one
closed component.

Three CSVs are produced:

* ``docs/evidence/data/dyn-867-cavity-parts.csv`` -- one row per such part:
  closed shells, solids and voids (the emitter's grouping), the contained
  shells by the winding they have in the file, and the Rule 3 reference
  volume (``rule3_reference``) next to the same sum with every closed shell
  turned outward (``rule3_reference_outward``, the reference before ADR-0012);
* ``docs/evidence/data/dyn-867-cavity-shells.csv`` -- one row per shell of
  those parts: stored signed volume and orientation, post-closure signed
  volume and orientation, whether it is contained in another shell;
* ``docs/evidence/data/dyn-867-cavity-summary.csv`` -- the counts.

Run from the worktree root::

    PYTHONPATH=src python scripts/triage/dyn_867_cavity_census.py
    PYTHONPATH=src python scripts/triage/dyn_867_cavity_census.py --check

``--check`` recomputes the census from the corpus and fails on any drift from
the committed CSVs.  It needs the corpus (``--corpus-root``, ``CATPART_CORPUS_ROOT``
or ``CATPART_CORPUS``), so it is not corpus-free.
"""

from __future__ import annotations

import argparse
import csv
import io
import os
import sys
from collections import defaultdict
from functools import partial
from multiprocessing import Pool
from pathlib import Path
from typing import Sequence

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.brep import exact_solid as es  # noqa: E402
from catpart.brep.shell_closure import close_shells  # noqa: E402
from catpart.geometry.export import export_mesh_with_faces  # noqa: E402

DEFAULT_CORPUS = (
    os.environ.get("CATPART_CORPUS_ROOT")
    or os.environ.get("CATPART_CORPUS")
    or "/home/alan/dev/catpart-corpus"
)
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
PARTS_CSV = ROOT / "docs/evidence/data/dyn-867-cavity-parts.csv"
SHELLS_CSV = ROOT / "docs/evidence/data/dyn-867-cavity-shells.csv"
SUMMARY_CSV = ROOT / "docs/evidence/data/dyn-867-cavity-summary.csv"

PART_COLUMNS = [
    "sha256", "sha12", "local_path", "decode_status",
    "closed_shells", "solids", "void_shells",
    "contained_stored_inward", "contained_stored_outward",
    "rule3_reference_outward", "rule3_reference",
]
SUMMARY_COLUMNS = ["metric", "value"]
SHELL_COLUMNS = [
    "sha256", "sha12", "shell_index", "raw_component_id", "raw_closed", "raw_reason",
    "raw_signed_volume", "raw_orientation", "post_component_id", "post_signed_volume",
    "post_orientation", "mapped", "contained_in", "is_void", "bbox_min", "bbox_max",
]


def _components(vertices: Sequence[Sequence[float]], groups):
    """Edge-connected components with the stored winding (no flip)."""
    points = tuple(es._point(vertex) for vertex in vertices)
    records: list[tuple[int, tuple[int, int, int]]] = []
    for group_index, group in enumerate(groups):
        for triangle in group.triangles:
            records.append((group_index, tuple(int(corner) for corner in triangle)))
    if not records:
        return []
    edge_uses: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    for triangle_index, (_group, (a, b, c)) in enumerate(records):
        for start, end in ((a, b), (b, c), (c, a)):
            edge_uses[(min(start, end), max(start, end))].append(
                (triangle_index, 1 if start < end else -1)
            )
    from catpart.geometry.mesh import DisjointSet, signed_volume

    disjoint = DisjointSet(len(records))
    for uses in edge_uses.values():
        first = uses[0][0]
        for triangle_index, _sign in uses[1:]:
            disjoint.union(first, triangle_index)
    members: dict[int, list[int]] = defaultdict(list)
    for triangle_index in range(len(records)):
        members[disjoint.find(triangle_index)].append(triangle_index)
    components = []
    for component_id, root in enumerate(sorted(members)):
        indices = sorted(members[root])
        component_edges: dict[tuple[int, int], list[int]] = {}
        for triangle_index in indices:
            a, b, c = records[triangle_index][1]
            for start, end in ((a, b), (b, c), (c, a)):
                component_edges.setdefault((min(start, end), max(start, end)), []).append(
                    1 if start < end else -1
                )
        refusal = es._component_manifold_refusal(component_edges)
        corners = [records[index][1] for index in indices]
        vertex_indices = sorted({corner for triangle in corners for corner in triangle})
        bbox_min, bbox_max = es._bbox(points, vertex_indices)
        volume = signed_volume(points, corners)
        coords = frozenset(
            tuple(round(float(value), 6) for value in points[corner])
            for triangle in corners for corner in triangle
        )
        components.append({
            "component_id": component_id,
            "corners": corners,
            "points": points,
            "signed_volume": volume,
            "bbox_min": bbox_min,
            "bbox_max": bbox_max,
            "coords": coords,
            "closed": refusal is None and abs(volume) > 1e-12,
            "reason": "" if refusal is None else f"{refusal[0]}: {refusal[1]}",
        })
    return components


def _contains(outer, inner) -> bool:
    for axis in range(3):
        if inner["bbox_min"][axis] <= outer["bbox_min"][axis]:
            return False
        if inner["bbox_max"][axis] >= outer["bbox_max"][axis]:
            return False
    probe = es._interior_probe(inner["points"], inner["corners"], inner["signed_volume"])
    return es._point_inside_shell(probe, outer["points"], outer["corners"])


def _map_raw_to_post(raw, post) -> dict[int, int]:
    mapping: dict[int, int] = {}
    for component in post:
        best_id, best_score = -1, 0.0
        for candidate in raw:
            shared = len(component["coords"] & candidate["coords"])
            union = len(component["coords"] | candidate["coords"]) or 1
            score = shared / union
            if score > best_score:
                best_id, best_score = candidate["component_id"], score
        if best_score >= 0.5:
            mapping[component["component_id"]] = best_id
    return mapping


def _orientation(volume: float | None) -> str:
    return "" if not volume else "outward" if volume > 0 else "inward"


def _census_one(corpus_root: Path, row: dict[str, str]) -> dict:
    result: dict = {
        "sha256": row["sha256"], "sha12": row["sha256"][:12],
        "local_path": row["local_path"], "decode_status": "ok", "shells": [],
        "closed_shells": 0, "solids": 0, "void_shells": 0,
        "contained_stored_inward": 0, "contained_stored_outward": 0,
        "rule3_reference_outward": 0.0, "rule3_reference": 0.0,
    }
    data = (corpus_root / row["local_path"]).read_bytes()
    try:
        _summary, vertices, _triangles, groups = export_mesh_with_faces(data)
    except Exception as exc:  # noqa: BLE001 - decoded failures are reported, never invented
        result["decode_status"] = f"error:{type(exc).__name__}"
        return result
    raw = _components(vertices, groups)
    closure = close_shells(vertices, groups)
    post = _components(closure.vertices, closure.face_groups)
    post_closed = [component for component in post if component["closed"]]
    if len(post_closed) <= 1:
        return result
    extraction = es.extract_closed_components(closure.vertices, closure.face_groups)
    raw_by_id = {component["component_id"]: component for component in raw}
    mapping = _map_raw_to_post(raw, post)
    containers = {}
    for inner in post_closed:
        candidates = [
            outer for outer in post_closed
            if outer["component_id"] != inner["component_id"] and _contains(outer, inner)
        ]
        containers[inner["component_id"]] = (
            min(candidates, key=lambda item: abs(item["signed_volume"]))["component_id"]
            if candidates else ""
        )
    for component in post:
        container = containers.get(component["component_id"], "")
        raw_id = mapping.get(component["component_id"])
        raw_volume = raw_by_id[raw_id]["signed_volume"] if raw_id is not None else None
        result["shells"].append({
            "shell_index": len(result["shells"]),
            "raw_component_id": raw_id if raw_id is not None else "",
            "raw_closed": int(bool(raw_id is not None and raw_by_id[raw_id]["closed"])),
            "raw_reason": raw_by_id[raw_id]["reason"] if raw_id is not None else "unmapped",
            "raw_signed_volume": raw_volume if raw_volume is not None else "",
            "raw_orientation": _orientation(raw_volume),
            "post_component_id": component["component_id"],
            "post_signed_volume": component["signed_volume"],
            "post_orientation": _orientation(component["signed_volume"]),
            "mapped": int(raw_id is not None),
            "contained_in": container,
            "is_void": int(container != "" and component["signed_volume"] < 0),
            "bbox_min": ";".join(f"{value:.9g}" for value in component["bbox_min"]),
            "bbox_max": ";".join(f"{value:.9g}" for value in component["bbox_max"]),
        })
    contained = [shell for shell in result["shells"] if shell["contained_in"] != ""]
    result.update({
        "closed_shells": len(post_closed),
        "solids": len(extraction.solids),
        "void_shells": sum(len(solid.voids) for solid in extraction.solids),
        "contained_stored_inward": sum(
            1 for shell in contained if shell["raw_orientation"] == "inward"
        ),
        "contained_stored_outward": sum(
            1 for shell in contained if shell["raw_orientation"] == "outward"
        ),
        "rule3_reference_outward": sum(
            abs(component["signed_volume"]) if component["closed"] else component["signed_volume"]
            for component in post
        ),
        "rule3_reference": sum(component["signed_volume"] for component in post),
    })
    return result


def _dev_rows() -> list[dict[str, str]]:
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        return [
            row for row in csv.DictReader(handle)
            if row["split"] == "dev" and row["kind"] == "part"
        ]


def _format(value):
    return f"{value:.12g}" if isinstance(value, float) else value


def _csv(rows, columns) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({column: _format(row.get(column, "")) for column in columns})
    return buffer.getvalue()


def build(jobs: int, corpus_root: Path) -> tuple[str, str, str, dict[str, int]]:
    rows = _dev_rows()
    with Pool(max(1, jobs)) as pool:
        census = pool.map(partial(_census_one, corpus_root), rows, chunksize=4)
    census.sort(key=lambda row: row["sha256"])
    multi = [row for row in census if int(row["closed_shells"]) > 1]
    shells = [
        {"sha256": row["sha256"], "sha12": row["sha12"], **shell}
        for row in multi for shell in row["shells"]
    ]
    stats = {
        "dev_parts": len(rows),
        "decoded": sum(1 for row in census if row["decode_status"] == "ok"),
        "decode_errors": sum(1 for row in census if row["decode_status"] != "ok"),
        "multi_shell_parts": len(multi),
        "parts_with_contained_shell": sum(
            1 for row in multi if row["contained_stored_inward"] or row["contained_stored_outward"]
        ),
        "contained_stored_outward": sum(row["contained_stored_outward"] for row in multi),
        "contained_stored_inward": sum(row["contained_stored_inward"] for row in multi),
        "parts_with_cavity": sum(1 for row in multi if row["void_shells"]),
        "void_shells": sum(row["void_shells"] for row in multi),
    }
    summary = [{"metric": key, "value": value} for key, value in stats.items()]
    return (
        _csv(multi, PART_COLUMNS),
        _csv(shells, SHELL_COLUMNS),
        _csv(summary, SUMMARY_COLUMNS),
        stats,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--jobs", type=int, default=12)
    parser.add_argument("--check", action="store_true", help="recompute and compare with the committed CSVs")
    parser.add_argument("--corpus-root", type=Path, default=Path(DEFAULT_CORPUS))
    args = parser.parse_args(argv)
    if not args.corpus_root.is_dir():
        parser.error(f"no corpus at {args.corpus_root}")
    parts_text, shells_text, summary_text, stats = build(args.jobs, args.corpus_root)
    print(" ".join(f"{key}={value}" for key, value in stats.items()))
    outputs = (
        (PARTS_CSV, parts_text),
        (SHELLS_CSV, shells_text),
        (SUMMARY_CSV, summary_text),
    )
    if args.check:
        ok = True
        for path, text in outputs:
            if not path.is_file() or path.read_text(encoding="utf-8") != text:
                print(f"drift in {path}", file=sys.stderr)
                ok = False
        return 0 if ok else 1
    for path, text in outputs:
        path.write_text(text, encoding="utf-8")
    print("wrote " + ", ".join(str(path) for path, _text in outputs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
