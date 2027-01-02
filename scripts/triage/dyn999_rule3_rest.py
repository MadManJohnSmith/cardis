#!/usr/bin/env python3
"""Measure why the Rule 3 parts left by dyn-996 fail (dyn-999). Needs the corpus and OCCT.

    PYTHONPATH=src python scripts/triage/dyn999_rule3_rest.py --out runs.csv
"""

from __future__ import annotations

import argparse
import collections
import csv
import math
import re
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/triage"))

OPEN = ("45ee97344137", "75756ce67e47", "8c61ae2c42ac", "c101493e2327", "ef61cfc2c32c")
CLOSED = ("8c4f570454f5",)
FAR = (
    "059d871a5f0b", "256e0fd42800", "5bd16caf5198", "8811e2f210dd",
    "94f3a5d856bd", "a199326ccae2", "dd213a2eb240",
)
FIELDS = (
    "sha12", "group", "road", "boundary_edges", "declined", "step_volume", "closed_mesh_volume",
    "full_mesh_volume", "volume_tol_rel", "vertices", "bad_vertices", "bad_within_rounding",
    "max_dist_mm", "group_vertices", "others_max_dist_mm", "bad_vertex_copies_in_file",
)


def read_step(text: str):
    from OCP.STEPControl import STEPControl_Reader

    with tempfile.NamedTemporaryFile("w", suffix=".stp") as handle:
        handle.write(text)
        handle.flush()
        reader = STEPControl_Reader()
        reader.ReadFile(handle.name)
        reader.TransferRoots()
    return reader.OneShape()


def shapes(shape, kind):
    from OCP.TopExp import TopExp_Explorer

    explorer = TopExp_Explorer(shape, kind)
    while explorer.More():
        yield explorer.Current()
        explorer.Next()


def distances(shape, points):
    """Distance of each point to the faces of the shape (box pruned)."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_FACE

    faces = []
    for face in shapes(shape, TopAbs_FACE):
        box = Bnd_Box()
        BRepBndLib.Add_s(face, box)
        faces.append((face, box.CornerMin().Coord(), box.CornerMax().Coord()))
    for point in points:
        gaps = sorted(
            (math.hypot(*(max(lo[i] - point[i], point[i] - hi[i], 0.0) for i in range(3))), k)
            for k, (_face, lo, hi) in enumerate(faces)
        )
        vertex = BRepBuilderAPI_MakeVertex(gp_Pnt(*point)).Vertex()
        best = math.inf
        for gap, k in gaps:
            if gap >= best or best <= 1e-6:
                break
            extrema = BRepExtrema_DistShapeShape(vertex, faces[k][0])
            if extrema.IsDone():
                best = min(best, extrema.Value())
        yield best


def half_ulp(point) -> float:
    import numpy

    return 0.5 * math.hypot(*(float(numpy.spacing(numpy.float32(abs(c)))) for c in point))


def measure(path: Path, sha: str) -> dict[str, object]:
    import exact_step_emitter as emitter
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_SOLID

    group = "open" if sha in OPEN else "closed" if sha in CLOSED else "far"
    if group == "far":
        export, vertices, triangles = emitter.emit_exact_step(path)
        road = "primary"
    else:
        export, vertices, triangles = emitter.emit_stored_solid_fallback(path)
        road = export.metadata.get("road", "")
    row: dict[str, object] = {"sha12": sha, "group": group, "road": road}
    if export.refusal:
        row["road"] = f"refused: {export.refusal}"
        return row
    shape = read_step(export.step_text)
    validate = emitter._load_validate_module()
    mesh = [list(map(float, v)) for v in vertices]
    closed, _omitted = validate._split_loose_sheets(mesh, triangles)
    volume = 0.0
    for solid in shapes(shape, TopAbs_SOLID):
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(solid, props)
        volume += props.Mass()
    edges: collections.Counter = collections.Counter()
    for triangle in triangles:
        keys = [tuple(mesh[int(i)]) for i in triangle]
        for a, b in ((0, 1), (1, 2), (2, 0)):
            if keys[a] != keys[b]:
                edges[frozenset((keys[a], keys[b]))] += 1
    data = emitter.in_one_piece(path.read_bytes())
    with emitter.whole_curve_loops():
        summary, _v, _t, groups = emitter.export_mesh_with_faces(data)
    declined = summary.get("quality", {}).get("declined", {})
    row.update(
        boundary_edges=sum(1 for n in edges.values() if n == 1),
        declined=";".join(f"{k}={n}" for k, n in sorted(declined.items())),
        step_volume=round(volume, 6),
        closed_mesh_volume=round(validate._signed_mesh_volume_mm3(mesh, closed), 6),
        full_mesh_volume=round(validate._signed_mesh_volume_mm3(mesh, triangles), 6),
        volume_tol_rel=export.chord_vol_tol_rel,
    )
    if group == "open":
        metric = emitter._validate_export(export, vertices, triangles, None)
        found_max = re.search(r"max_vertex_dist_mm=([-0-9.e]+)", str(metric.get("refusal")))
        row["max_dist_mm"] = float(found_max.group(1)) if found_max else ""
        return row
    points = sorted({tuple(v) for v in mesh})
    found = list(distances(shape, points))
    bad = [(d, p) for d, p in zip(found, points) if d > 1e-3]
    row.update(
        vertices=len(points),
        bad_vertices=len(bad),
        bad_within_rounding=sum(d <= 1e-3 + half_ulp(p) for d, p in bad),
        max_dist_mm=max(found),
    )
    if group == "closed" and bad:
        worst = bad[0][1]
        # The face group of the mesh that holds the bad vertex.
        own = next(
            g for g in groups
            if any(tuple(map(float, _v[j])) == worst for t in g.triangles for j in t)
        )
        ids = {j for t in own.triangles for j in t}
        others = [tuple(map(float, _v[j])) for j in ids if tuple(map(float, _v[j])) != worst]
        row["group_vertices"] = len(ids)
        row["others_max_dist_mm"] = max(distances(shape, others))
        row["bad_vertex_copies_in_file"] = bytes(data).count(struct.pack("<3f", *worst))
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", required=True)
    parser.add_argument("--only", nargs="+")
    args = parser.parse_args()
    parts = {r["sha256"][:12]: r for r in csv.DictReader((ROOT / "manifests/corpus-manifest.csv").open())}
    with open(args.out, "w", newline="") as handle:
        writer = csv.DictWriter(handle, FIELDS, lineterminator="\n")
        writer.writeheader()
        for sha in args.only or OPEN + CLOSED + FAR:
            writer.writerow(measure(ROOT / parts[sha]["local_path"], sha))
            handle.flush()
            print(sha, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
