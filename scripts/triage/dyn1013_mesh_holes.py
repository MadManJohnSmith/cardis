#!/usr/bin/env python3
"""Where the holes of five Rule 3 reference meshes come from (dyn-1013). Needs the corpus and OCCT.

    PYTHONPATH=src:scripts/triage python scripts/triage/dyn1013_mesh_holes.py

The parts are the "mesh-has-holes" rows of dyn-999, all in the dev split.
"""

from __future__ import annotations

import collections
import csv
import math
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts/triage")]

PARTS = ("45ee97344137", "75756ce67e47", "8c61ae2c42ac", "c101493e2327", "ef61cfc2c32c")
OUT = ROOT / "docs/evidence/data/dyn-1013-mesh-holes-runs.csv"


def sides(triangle):
    return [frozenset((triangle[i], triangle[(i + 1) % 3])) for i in range(3)]


def rim_to_stored_edges(path: Path, points) -> float:
    """Largest distance of a point to the edges of the fallback road's solid."""
    import exact_step_emitter as emitter
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer

    export, _vertices, _triangles = emitter.emit_stored_solid_fallback(path)
    with tempfile.NamedTemporaryFile("w", suffix=".stp") as handle:
        handle.write(export.step_text)
        handle.flush()
        reader = STEPControl_Reader()
        reader.ReadFile(handle.name)
        reader.TransferRoots()
    explorer = TopExp_Explorer(reader.OneShape(), TopAbs_EDGE)
    edges = []
    while explorer.More():
        box = Bnd_Box()
        BRepBndLib.Add_s(explorer.Current(), box)
        edges.append((explorer.Current(), box.CornerMin().Coord(), box.CornerMax().Coord()))
        explorer.Next()
    worst = 0.0
    for point in points:
        vertex = BRepBuilderAPI_MakeVertex(gp_Pnt(*point)).Vertex()
        gaps = sorted(
            (math.hypot(*(max(lo[i] - point[i], point[i] - hi[i], 0.0) for i in range(3))), k)
            for k, (_edge, lo, hi) in enumerate(edges)
        )
        best = math.inf
        for gap, k in gaps:
            if gap >= best or best <= 1e-6:
                break
            extrema = BRepExtrema_DistShapeShape(vertex, edges[k][0])
            if extrema.IsDone():
                best = min(best, extrema.Value())
        worst = max(worst, best)
    return worst


def measure(path: Path) -> dict[str, object]:
    import exact_step_emitter as emitter
    from catpart.geometry import composite, mesh

    refused_batches: list = []
    current: list = [None]
    admit, loop_triangles = mesh.EdgeGuard.admit, composite._loop_triangles

    def spy_loop(kind, indices, points):
        current[0] = points
        return loop_triangles(kind, indices, points)

    def spy_admit(guard, triangles):
        accepted = admit(guard, triangles)
        if not accepted:
            points = current[0]
            refused_batches.append(
                [tuple(tuple(map(float, points[int(i)])) for i in t) for t in triangles]
            )
        return accepted

    mesh.EdgeGuard.admit, composite._loop_triangles = spy_admit, spy_loop
    try:
        data = emitter.in_one_piece(path.read_bytes())
        with emitter.whole_curve_loops():
            summary, vertices, triangles, _groups = emitter.export_mesh_with_faces(data)
    finally:
        mesh.EdgeGuard.admit, composite._loop_triangles = admit, loop_triangles

    points = [tuple(map(float, v)) for v in vertices]
    mesh_triangles = [tuple(points[int(i)] for i in t) for t in triangles]
    uses = collections.Counter(s for t in mesh_triangles for s in sides(t))
    boundary = {edge for edge, n in uses.items() if n == 1}
    present = {frozenset(t) for t in mesh_triangles}
    refused = {}
    for batch in refused_batches:
        for triangle in batch:
            key = frozenset(triangle)
            if len(key) == 3 and key not in present:
                refused[key] = triangle
    blocked = sum(any(uses[s] >= 2 for s in sides(t)) for t in refused.values())
    on_refused = sum(any(edge <= key for key in refused) for edge in boundary)
    filled = collections.Counter(uses)
    added = 0
    for triangle in refused.values():
        three = sides(triangle)
        if all(filled[s] < 2 for s in three) and any(filled[s] == 1 for s in three):
            filled.update(three)
            added += 1
    return {
        "triangles": len(mesh_triangles),
        "boundary_edges": len(boundary),
        "refused_triangles": len(refused),
        "refused_blocked": blocked,
        "boundary_on_refused": on_refused,
        "addable": added,
        "boundary_after_adding": sum(1 for n in filled.values() if n == 1),
        "rim_to_stored_edge_mm": f"{rim_to_stored_edges(path, sorted({p for e in boundary for p in e})):.3g}",
    }


def main() -> int:
    with (ROOT / "manifests/corpus-manifest.csv").open() as handle:
        rows = {r["sha256"][:12]: r["local_path"] for r in csv.DictReader(handle)}
    out = []
    for sha in PARTS:
        out.append({"sha12": sha, **measure(ROOT / rows[sha])})
        print(out[-1], flush=True)
    with OUT.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(out[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
