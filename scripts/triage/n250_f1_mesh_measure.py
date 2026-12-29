#!/usr/bin/env python3
"""Mesh-level measurement of the N-250 0xf1 family on its two Dev parts.

For each part this decodes the winner body with the current E5 decoder and
writes one row:

- faces, faces decoded and blocked, edges of the blocked faces, the blocked
  surface classes and the blocker token counts (surface kinds, edge tails,
  loop tails, parameter maps, edge evaluation);
- when every face decodes: vertices, triangles, closed/manifold/oriented,
  signed volume, bounding box, and the worst distance between a decoded edge
  endpoint and its solved vertex coordinate (the seam residual) with the
  ADR-0007 limit at that point, and the worst distance from the centre of a
  fillet triangle to its torus (a chord across the bore shows here, not in
  the closed-shell checks);
- the L2 export summary (vertex/triangle counts and the failed check).

    PYTHONPATH=src python3 scripts/triage/n250_f1_mesh_measure.py \
        --corpus-root /path/to/corpus
"""

from __future__ import annotations

import argparse
import collections
import csv
import math
import struct
import tempfile
from pathlib import Path

from catpart.brep.exact_solid import _corner_residual_limit
from catpart.geometry import build_export, e5_planar, mesh

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
OUT = ROOT / "docs/evidence/data/n250-f1-mesh.csv"

COLUMNS = (
    "sha12",
    "path",
    "faces",
    "faces_decoded",
    "faces_blocked",
    "edges_blocked",
    "blocked_surface_classes",
    "blocker_counts",
    "vertices",
    "triangles",
    "closed",
    "manifold",
    "oriented",
    "volume",
    "bbox_min",
    "bbox_max",
    "worst_seam_residual",
    "limit",
    "worst_fillet_mm",
    "export_vertices",
    "export_triangles",
    "export_failed_check",
)

PARTS = ("03212512bd13", "b90b748115f4")


def _winner_faces(records):
    linked = e5_planar._linked_bodies(records)
    max_faces = max(len(faces) for _, faces in linked)
    return next(faces for _, faces in linked if len(faces) == max_faces)


def _loop_edges(loop_payload: bytes, surface_id: int):
    refs = e5_planar._references(loop_payload)
    if refs is None:
        return None
    edge_refs = list(refs[0])
    if len(edge_refs) % 2 == 1 and edge_refs[-1] == surface_id:
        edge_refs = edge_refs[:-1]
    if len(edge_refs) % 2 == 1:
        return None
    return list(zip(edge_refs[::2], edge_refs[1::2], strict=True))


def _face_blockers(face_id, surface_class, loop_ids, records) -> list[str]:
    """Blocker tokens of one face, in the order the decoder checks."""
    blockers: list[str] = []
    face_refs = e5_planar._references(records[face_id][1])
    surface_id = face_refs[0][0]
    if surface_class == 0xF1:
        surface = records[surface_id]
        refs = e5_planar._references(surface[1])
        kind = struct.unpack_from("<H", surface[1], refs[1])[0] if refs else None
        blockers.append(f"surface-0xf1-kind-{kind}")
    elif surface_class not in (
        e5_planar.PLANE,
        e5_planar.CYLINDER,
        e5_planar.CONE,
        e5_planar.EXTRUSION,
    ):
        return [f"surface-{surface_class:#04x}"]
    for loop_id in loop_ids:
        loop = records.get(loop_id)
        if loop is None or loop[0] != e5_planar.LOOP:
            blockers.append("loop-record")
            continue
        pairs = _loop_edges(loop[1], surface_id)
        if pairs is None:
            blockers.append("loop-refs")
            continue
        if len(loop[1]) - e5_planar._references(loop[1])[1] not in (
            9 + 6 * len(pairs),
            7 + 6 * len(pairs),
            82 + 6 * len(pairs),
        ):
            blockers.append("loop-tail")
        for _pcurve_id, edge_id in pairs:
            edge = records.get(edge_id)
            if edge is None or edge[0] != e5_planar.EDGE_USE:
                blockers.append("edge-use-record")
                continue
            edge_refs = e5_planar._references(edge[1])
            if edge_refs is None or len(edge_refs[0]) != 5:
                blockers.append("edge-use-refs")
                continue
            tail = edge[1][edge_refs[1] :]
            if tail not in e5_planar._EDGE_USE_TAILS:
                blockers.append(f"edge-tail-{tail.hex()}")
                continue
            start = records.get(edge_refs[0][3])
            end = records.get(edge_refs[0][4])
            if (
                start is None
                or start[0] != e5_planar.PARAMETER
                or end is None
                or end[0] != e5_planar.PARAMETER
                or e5_planar._parameter_map(start[1]) is None
                or e5_planar._parameter_map(end[1]) is None
            ):
                blockers.append("parameter-map")
                continue
            if e5_planar._decode_edge(_pcurve_id, edge_id, records) is None:
                blockers.append("edge-evaluation")
    return list(dict.fromkeys(blockers))


def _worst_fillet_mm(records, mesh_body) -> float:
    """Largest distance from a fillet triangle's centre to its torus."""
    worst = 0.0
    for triangle, face_id in zip(
        mesh_body.triangles, mesh_body.triangle_face_ids, strict=True
    ):
        torus = e5_planar._fillet_torus(
            records, e5_planar._references(records[face_id][1])[0][0]
        )
        if torus is None:
            continue
        origin, _u, _v, axis, major, minor = e5_planar._torus_basis(torus[1])
        corners = [mesh_body.vertices[index] for index in triangle]
        centre = [sum(point[i] for point in corners) / 3.0 - origin[i] for i in range(3)]
        axial = math.sumprod(centre, axis)
        radial = math.sqrt(max(0.0, math.sumprod(centre, centre) - axial * axial))
        worst = max(worst, abs(math.hypot(radial - major, axial) - minor))
    return worst


def build(corpus_root: Path) -> list[dict[str, str]]:
    manifest = {}
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            manifest[row["sha256"][:12]] = row
    rows: list[dict[str, str]] = []
    for sha12 in PARTS:
        entry = manifest.get(sha12)
        if entry is None or entry["split"] != "dev":
            continue
        path = corpus_root / entry["local_path"]
        if not path.is_file():
            continue
        data = path.read_bytes()
        records = e5_planar._record_index(data)
        if records is None:
            continue
        faces = _winner_faces(records)
        decoded = []
        blocked = []
        for face_id in faces:
            face = e5_planar._decode_face(face_id, records)
            if face is None:
                blocked.append(face_id)
            else:
                decoded.append((face_id,) + face)
        blocked_surfaces = collections.Counter()
        blocker_counts = collections.Counter()
        edges_blocked = 0
        for face_id in blocked:
            face_refs = e5_planar._references(records[face_id][1])
            surface_id = face_refs[0][0]
            surface_class = records[surface_id][0]
            blocked_surfaces[
                "0xf1"
                if surface_class == 0xF1
                else f"{surface_class:#04x}"
            ] += 1
            for loop_id in face_refs[0][1:]:
                loop = records.get(loop_id)
                pairs = (
                    _loop_edges(loop[1], surface_id)
                    if loop is not None and loop[0] == e5_planar.LOOP
                    else None
                )
                edges_blocked += len(pairs or ())
            for blocker in _face_blockers(face_id, surface_class, face_refs[0][1:], records):
                blocker_counts[blocker] += 1
        row = {
            "sha12": sha12,
            "path": entry["path"],
            "faces": str(len(faces)),
            "faces_decoded": str(len(decoded)),
            "faces_blocked": str(len(blocked)),
            "edges_blocked": str(edges_blocked),
            "blocked_surface_classes": ";".join(
                f"{name}:{count}" for name, count in sorted(blocked_surfaces.items())
            ),
            "blocker_counts": ";".join(
                f"{name}:{count}" for name, count in sorted(blocker_counts.items())
            ),
            "vertices": "",
            "triangles": "",
            "closed": "",
            "manifold": "",
            "oriented": "",
            "volume": "",
            "bbox_min": "",
            "bbox_max": "",
            "worst_seam_residual": "",
            "limit": "",
            "worst_fillet_mm": "",
        }
        if not blocked:
            solved = e5_planar._solve_vertex_coordinates(
                [loop for _, _, _, loops in decoded for loop in loops]
            )
            mesh_body = e5_planar.decode(data)
            if solved is not None and mesh_body is not None:
                coordinates, _tolerance = solved
                worst = 0.0
                worst_point = None
                for _, _, _, loops in decoded:
                    for loop in loops:
                        for edge in loop.edges:
                            for point in (edge.p0, edge.p1):
                                distance = min(
                                    math.dist(point, coordinates[edge.v0]),
                                    math.dist(point, coordinates[edge.v1]),
                                )
                                if distance > worst:
                                    worst = distance
                                    worst_point = point
                stats = mesh.mesh_stats(mesh_body.triangles)
                volume = mesh.signed_volume(
                    mesh_body.vertices, list(mesh_body.triangles), precise=True
                )
                bbox_min = tuple(
                    min(vertex[i] for vertex in mesh_body.vertices) for i in range(3)
                )
                bbox_max = tuple(
                    max(vertex[i] for vertex in mesh_body.vertices) for i in range(3)
                )
                row.update(
                    {
                        "vertices": str(len(mesh_body.vertices)),
                        "triangles": str(len(mesh_body.triangles)),
                        "closed": str(stats.closed),
                        "manifold": str(stats.manifold),
                        "oriented": str(stats.oriented),
                        "volume": f"{volume:.6g}",
                        "bbox_min": " ".join(f"{value:.6g}" for value in bbox_min),
                        "bbox_max": " ".join(f"{value:.6g}" for value in bbox_max),
                        "worst_seam_residual": f"{worst:.6g}",
                        "limit": ""
                        if worst_point is None
                        else f"{_corner_residual_limit((), worst_point):.6g}",
                        "worst_fillet_mm": f"{_worst_fillet_mm(records, mesh_body):.6g}",
                    }
                )
        with tempfile.TemporaryDirectory() as directory:
            summary = build_export(path, Path(directory) / "export.ply")
        failed = ""
        if summary["triangle_count"] < 1:
            failed = "empty-mesh"
        elif not summary["mesh"]["manifold"]:
            failed = "not-manifold"
        row.update(
            {
                "export_vertices": str(summary["vertex_count"]),
                "export_triangles": str(summary["triangle_count"]),
                "export_failed_check": failed,
            }
        )
        rows.append(row)
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        with args.out.open(newline="", encoding="utf-8") as handle:
            reader = csv.reader(handle)
            if tuple(next(reader)) != COLUMNS:
                raise SystemExit("header mismatch")
            for line_no, row in enumerate(reader, 2):
                if len(row) != len(COLUMNS):
                    raise SystemExit(f"{args.out}:{line_no}: width {len(row)}")
        return 0
    if args.corpus_root is None:
        raise SystemExit("--corpus-root is required to rebuild")
    rows = build(args.corpus_root)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    for row in rows:
        print(row)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
