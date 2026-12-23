#!/usr/bin/env python3
"""Distance between the exact solid and the mesh of a part, both ways (#1206).

Rule 3 asks that each mesh vertex is on the solid, and compares the volumes.  On
a thin tube the volume tolerance passes 1, so nothing refuses a solid that has
material where the mesh has none.  This measures it without the volume:

* ``mesh_to_solid_mm``: the largest distance from the mesh to the solid, on a
  grid of points on each triangle.  It is what the facets cut off the round faces.
* ``solid_to_mesh_mm``: the largest distance from the solid to the mesh.  A solid
  with one piece too many has this one much larger than the other.
* ``control_mm``: the same as ``solid_to_mesh_mm`` after the mesh loses the last
  tenth of its length.  It shows that the measure sees a piece too many.

The emitter runs here; OCCT and VTK run in the Python of ``CATPART_OCC_PYTHON``::

    python scripts/triage/n1206_shape_distance.py --corpus-root DIR \\
        --rel-path a.CATPart --out shape/<sha12>.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OCC_PYTHON = Path.home() / ".local/share/catpart-occ/bin/python"
LINEAR, ANGULAR = 0.01, 0.1


def without_the_end(vertices: list, triangles: list, share: float = 0.1) -> list:
    """The triangles whose centre is not in the last ``share`` of the longest side."""
    spans = [(min(axis), max(axis)) for axis in zip(*vertices, strict=True)]
    axis = max(range(3), key=lambda k: spans[k][1] - spans[k][0])
    low, high = spans[axis]
    limit = high - share * (high - low)
    return [t for t in triangles if sum(vertices[i][axis] for i in t) / 3 <= limit]


def sample_points(vertices: list, triangles: list, steps: int = 8) -> list:
    """The points of a regular grid on each triangle, its corners included."""
    grid = [(i, j, steps - i - j) for i in range(steps + 1) for j in range(steps + 1 - i)]
    return [
        [
            (i * a + j * b + k * c) / steps
            for a, b, c in zip(*(vertices[corner] for corner in triangle), strict=True)
        ]
        for triangle in triangles
        for i, j, k in grid
    ]


def _largest_distance(points: list, vertices: list, triangles: list) -> float:
    from vtkmodules.vtkCommonCore import mutable, vtkPoints
    from vtkmodules.vtkCommonDataModel import (
        vtkCellArray,
        vtkPolyData,
        vtkStaticCellLocator,
    )

    where, cells, surface = vtkPoints(), vtkCellArray(), vtkPolyData()
    where.SetDataTypeToDouble()
    for vertex in vertices:
        where.InsertNextPoint(vertex)
    for triangle in triangles:
        cells.InsertNextCell(3, triangle)
    surface.SetPoints(where)
    surface.SetPolys(cells)
    locator = vtkStaticCellLocator()
    locator.SetDataSet(surface)
    locator.BuildLocator()
    closest, cell, sub, squared = [0.0] * 3, mutable(0), mutable(0), mutable(0.0)
    largest = 0.0
    for point in points:
        locator.FindClosestPoint(point, closest, cell, sub, squared)
        largest = max(largest, float(squared))
    return largest**0.5


def measure(step: str, mesh_path: str) -> dict:
    sys.path.insert(0, str(HERE.parent))
    from ground_truth_step_worker import tessellate

    mesh = json.loads(Path(mesh_path).read_text(encoding="utf-8"))
    vertices, triangles = mesh["vertices"], mesh["triangles"]
    flat, index, facts = tessellate(step, LINEAR, ANGULAR)
    solid_v = [list(flat[i : i + 3]) for i in range(0, len(flat), 3)]
    solid_t = [list(index[i : i + 3]) for i in range(0, len(index), 3)]
    of_solid = solid_v + sample_points(solid_v, solid_t, steps=2)
    return {
        "mesh_to_solid_mm": _largest_distance(
            sample_points(vertices, triangles), solid_v, solid_t
        ),
        "solid_to_mesh_mm": _largest_distance(of_solid, vertices, triangles),
        "control_mm": _largest_distance(
            of_solid, vertices, without_the_end(vertices, triangles)
        ),
        "faces_without_mesh": facts["faces_untriangulated"],
    }


def run(path: Path) -> dict:
    from exact_step_emitter import emit_exact_step

    export, vertices, triangles = emit_exact_step(path)
    row = {"part_id": hashlib.sha256(path.read_bytes()).hexdigest()}
    if export.refusal:
        return {**row, "refusal": export.refusal}
    with tempfile.TemporaryDirectory() as folder:
        step, mesh = Path(folder, "part.stp"), Path(folder, "mesh.json")
        step.write_text(export.step_text, encoding="utf-8")
        mesh.write_text(
            json.dumps(
                {
                    "vertices": [list(v) for v in vertices],
                    "triangles": [list(t) for t in triangles],
                }
            ),
            encoding="utf-8",
        )
        done = subprocess.run(
            [os.environ.get("CATPART_OCC_PYTHON", str(OCC_PYTHON)), __file__]
            + ["--worker", str(step), str(mesh)],
            check=True,
            capture_output=True,
            text=True,
        )
    # OCCT writes its own messages to the same output.
    return {**row, **json.loads(done.stdout.split("RESULT ")[1])}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--rel-path")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--worker", nargs=2, metavar=("STEP", "MESH"))
    args = parser.parse_args()
    if args.worker:
        print("RESULT " + json.dumps(measure(*args.worker)))
        return 0
    if not (args.corpus_root and args.rel_path and args.out):
        parser.error("--corpus-root, --rel-path and --out")
    row = run(args.corpus_root / args.rel_path)
    args.out.write_text(json.dumps(row) + "\n", encoding="utf-8")
    print(json.dumps(row))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
