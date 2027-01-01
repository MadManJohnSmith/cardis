#!/usr/bin/env python3
"""dyn-963: how far the cylinder walls of the Dev meshes go inside their radius.

For every cylinder-wall face of a mesh that the ``e5_planar`` body decoder
builds, measure the strip (``_triangulate_cylinder_face``) and the triangles
that reach the final mesh.  ``src/`` is not changed.

    --run --corpus-root DIR   measure the Dev parts present under DIR
                              (repeatable; DIR holds the manifest local_path)
    --check                   corpus-free: claims follow from the CSV
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data" / "dyn-963-cylinder-walls.csv"
COLUMNS = (
    "sha256", "face", "radius_mm", "strip_turn_deg", "strip_depth_mm",
    "final_turn_deg", "final_depth_mm",
)
FOU = "740a5d6654ebc5961e631868323d6c59f6d5c4b7bbd0e22c698cb355993b538e"


def _segment_distance(a, b) -> float:
    step = (b[0] - a[0], b[1] - a[1])
    length = step[0] ** 2 + step[1] ** 2
    t = 0.0 if length == 0.0 else max(0.0, min(1.0, -(a[0] * step[0] + a[1] * step[1]) / length))
    return math.hypot(a[0] + t * step[0], a[1] + t * step[1])


def _turn_and_depth(basis, triangles) -> tuple[str, str]:
    """The widest side in angle, and the depth inside the radius, of 3D triangles."""
    origin, u_axis, v_axis, radius = basis[:4]
    turn = depth = 0.0
    for triangle in triangles:
        flat = []
        for point in triangle:
            relative = [point[i] - origin[i] for i in range(3)]
            flat.append(
                tuple(sum(relative[i] * axis[i] for i in range(3)) for axis in (u_axis, v_axis))
            )
        angles = [math.atan2(y, x) for x, y in flat]
        turn = max(turn, *(abs(math.remainder(angles[i] - angles[i - 1], math.tau)) for i in range(3)))
        depth = max(depth, *(radius - _segment_distance(flat[i - 1], flat[i]) for i in range(3)))
    return f"{math.degrees(turn):.1f}", f"{depth:.4f}"


def _measure(job):
    sha, path = job
    sys.path.insert(0, str(ROOT / "src"))
    from catpart.geometry import e5_planar as e5
    from catpart.geometry.errors import ExportError
    from catpart.geometry.export import export_mesh_with_faces

    rows = {}
    decode_body = e5._decode_body

    def measured(body_id, face_ids, records):
        body = decode_body(body_id, face_ids, records)
        if body is None:
            return None
        for face_id in face_ids:
            surface_id, surface_class, loops = e5._decode_face(face_id, records)
            wall = records[surface_id]
            if surface_class == e5.FILLET:
                wall = e5._fillet_surface(records, surface_id)
            if wall[0] != e5.CYLINDER:
                continue
            basis = e5._cylinder_basis(wall[1])
            strip_turn = strip_depth = ""
            if len(loops) == 1:
                solved = e5._solve_vertex_coordinates(list(loops))
                strip = solved and e5._triangulate_cylinder_face(loops[0], solved[0])
                if strip:
                    points = {
                        key: point
                        for edge in loops[0].edges
                        for key, point, _uv in e5._edge_entries(edge, solved[0])
                    }
                    strip_turn, strip_depth = _turn_and_depth(
                        basis, [[points[key] for key in t] for t in strip]
                    )
            final = _turn_and_depth(
                basis,
                [
                    [body.vertices[k] for k in t]
                    for t, owner in zip(body.triangles, body.triangle_face_ids, strict=True)
                    if owner == face_id
                ],
            )
            rows[face_id] = (sha, face_id, f"{basis[3]:.4f}", strip_turn, strip_depth, *final)
        return body

    e5._decode_body = measured
    try:
        export_mesh_with_faces(Path(path).read_bytes())
    except ExportError:
        pass
    finally:
        e5._decode_body = decode_body
    return [rows[face] for face in sorted(rows)]


def run(roots: list[Path]) -> None:
    with (ROOT / "manifests" / "corpus-manifest.csv").open(newline="") as handle:
        manifest = [r for r in csv.DictReader(handle) if r["split"] == "dev" and r["kind"] == "part"]
    jobs = {}
    for row in manifest:
        for root in roots:
            if (root / row["local_path"]).is_file():
                jobs[row["sha256"]] = str(root / row["local_path"])
    with concurrent.futures.ProcessPoolExecutor(max_workers=2) as pool:
        rows = [line for result in pool.map(_measure, sorted(jobs.items())) for line in result]
    with DATA.open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(COLUMNS)
        writer.writerows(rows)
    print(f"{len(jobs)} Dev parts, {len(rows)} cylinder-wall faces")


def check() -> None:
    with DATA.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 58 and len({r["sha256"] for r in rows}) == 9
    assert max(float(r["final_turn_deg"]) for r in rows) <= 30.0
    replaced = [r for r in rows if r["strip_turn_deg"] and float(r["strip_turn_deg"]) > 30.0]
    assert sorted(
        (r["sha256"], r["strip_turn_deg"], r["strip_depth_mm"], r["final_turn_deg"], r["final_depth_mm"])
        for r in replaced
    ) == [
        (FOU, "35.6", "0.1437", "15.0", "0.0257"),
        (FOU, "46.4", "0.2423", "15.0", "0.0257"),
    ]
    print("dyn-963: OK")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", action="store_true")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--corpus-root", type=Path, action="append", default=[])
    args = parser.parse_args()
    if args.check:
        check()
    else:
        run(args.corpus_root or [ROOT])


if __name__ == "__main__":
    main()
