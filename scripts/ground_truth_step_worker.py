#!/usr/bin/env python3
"""Tessellate one STEP reference with OCCT for the ground-truth harness.

Run by :mod:`benchmark_ground_truth` under the OCCT interpreter (the
dedicated ``catpart-occ`` venv, ``CATPART_OCC_PYTHON``, or any Python
that imports ``OCP``), so the harness itself stays stdlib-only and never
imports ``OCP`` (the same split as ``scripts/triage/exact_step_validate.py``).

Usage::

    ground_truth_step_worker.py STEP OUT LINEAR_DEFLECTION ANGULAR_DEFLECTION

The deflections come from the harness, which pins them; this worker
meshes with ``BRepMesh_IncrementalMesh`` in relative mode, sequentially
(``isInParallel=False``, so the mesh is reproducible), and writes OUT as:

- the 8-byte magic ``GTSTEP1\\0``;
- ``<QQ`` vertex count, triangle count;
- the vertices as little-endian float64 ``x y z`` triples (millimetres,
  OCCT's STEP reader default), each face's location applied;
- the triangles as little-endian int32 index triples, reversed faces
  re-wound so every triangle follows its face's orientation.

Vertices are per face (a shared edge's nodes appear once per face); the
harness merges them the way it merges an STL's per-facet corners. One
JSON line on stdout reports ``solids``, ``faces`` and
``faces_untriangulated`` (faces OCCT left without a mesh: their area is
missing from the reference, so the harness reports the count). OCCT's
own messages share stdout and may come before or after that line. Exit 3
when the file cannot be read or holds no shape.
"""

from __future__ import annotations

import array
import json
import struct
import sys

MAGIC = b"GTSTEP1\0"


def tessellate(step_path: str, linear: float, angular: float):
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    reader = STEPControl_Reader()
    if reader.ReadFile(step_path) != IFSelect_RetDone:
        raise ValueError(f"{step_path}: OCCT could not read the STEP file")
    reader.TransferRoots()
    shape = reader.OneShape()
    if shape is None or shape.IsNull():
        raise ValueError(f"{step_path}: the STEP file transfers no shape")

    BRepMesh_IncrementalMesh(shape, linear, True, angular, False)

    vertices = array.array("d")
    triangles = array.array("i")
    faces = untriangulated = solids = 0
    explorer = TopExp_Explorer(shape, TopAbs_SOLID)
    while explorer.More():
        solids += 1
        explorer.Next()
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    while explorer.More():
        face = TopoDS.Face(explorer.Current())
        explorer.Next()
        faces += 1
        location = TopLoc_Location()
        triangulation = BRep_Tool.Triangulation_s(face, location)
        if triangulation is None or triangulation.NbTriangles() == 0:
            untriangulated += 1
            continue
        transform = location.Transformation()
        base = len(vertices) // 3
        for i in range(1, triangulation.NbNodes() + 1):
            point = triangulation.Node(i).Transformed(transform)
            vertices.extend((point.X(), point.Y(), point.Z()))
        reversed_face = face.Orientation() == TopAbs_REVERSED
        for i in range(1, triangulation.NbTriangles() + 1):
            a, b, c = triangulation.Triangle(i).Get()
            if reversed_face:
                b, c = c, b
            triangles.extend((base + a - 1, base + b - 1, base + c - 1))
    if faces == 0:
        raise ValueError(f"{step_path}: the STEP shape has no faces")
    return vertices, triangles, {"solids": solids, "faces": faces, "faces_untriangulated": untriangulated}


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    step_path, out_path, linear, angular = argv[0], argv[1], float(argv[2]), float(argv[3])
    try:
        vertices, triangles, facts = tessellate(step_path, linear, angular)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 3
    with open(out_path, "wb") as fh:
        fh.write(MAGIC)
        fh.write(struct.pack("<QQ", len(vertices) // 3, len(triangles) // 3))
        if sys.byteorder != "little":
            vertices.byteswap()
            triangles.byteswap()
        vertices.tofile(fh)
        triangles.tofile(fh)
    print(json.dumps(facts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
