#!/usr/bin/env python3
"""dyn-987: the reference triangles the Audi export lacks, one row per triangle.

Exports the CATPart in process, records every unit that
``mesh.EdgeGuard.admit`` refuses (with its coordinates), matches the export
against the same-tessellation reference STL with the snap of
``p4_weld_diagnosis.py``, and writes for each missing reference triangle the
refused unit that holds it and the use count of its three edges in the export
and in the reference.  Needs the two Audi files; it writes no coordinates.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import mmap
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))

from p4_weld_diagnosis import SNAP_MM, read_stl

HEADER = [
    "triangle", "area_mm2", "refused_unit", "refused_site", "unit_triangles",
    "unit_triangles_missing", "export_edge_uses", "reference_edge_uses",
]


def edges(tri):
    a, b, c = tri
    return [tuple(sorted(e)) for e in ((a, b), (b, c), (c, a))]


def export_with_refusals(path: Path):
    from catpart.geometry import mesh
    from catpart.geometry.export import _export_data

    refused: list[tuple[str, list]] = []
    original = mesh.EdgeGuard.admit

    def admit(self, tris):
        accepted = original(self, tris)
        if not accepted and tris:
            frame = sys._getframe(1)
            site = f"{Path(frame.f_code.co_filename).name}:{frame.f_code.co_name}"
            need = max(max(t) for t in tris)
            while frame is not None:
                points = frame.f_locals.get("points")
                if isinstance(points, (list, tuple)) and len(points) > need:
                    refused.append((site, [[tuple(points[i]) for i in t] for t in tris]))
                    break
                frame = frame.f_back
            else:
                refused.append((site, []))
        return accepted

    mesh.EdgeGuard.admit = admit
    try:
        with path.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
            _summary, vertices, triangles = _export_data(data)
    finally:
        mesh.EdgeGuard.admit = original
    return np.asarray(vertices, dtype=np.float64), triangles, refused


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catpart", type=Path, required=True)
    parser.add_argument("--stl", type=Path, required=True)
    parser.add_argument("--out-csv", type=Path, required=True)
    args = parser.parse_args()

    vertices, triangles, refused = export_with_refusals(args.catpart)
    ref_vertices, ref_triangles = read_stl(args.stl)
    tree = cKDTree(ref_vertices)

    def snap(points):
        distance, index = tree.query(np.asarray(points, dtype=np.float64))
        return [int(i) if d <= SNAP_MM else -1 for d, i in zip(np.atleast_1d(distance), np.atleast_1d(index))]

    ours_index = snap(vertices)
    ours = [tuple(ours_index[i] for i in t) for t in triangles]
    exported = Counter(tuple(sorted(t)) for t in ours)
    export_uses = Counter(e for t in ours for e in edges(t))
    reference = [tuple(int(i) for i in t) for t in ref_triangles]
    ref_uses = Counter(e for t in reference for e in edges(t))

    missing = []
    left = exported.copy()
    for number, tri in enumerate(reference):
        key = tuple(sorted(tri))
        if left[key]:
            left[key] -= 1
        else:
            missing.append((number, tri))
    extra = sum(left.values())

    units = [(site, [tuple(sorted(snap(t))) for t in tris]) for site, tris in refused]
    missing_keys = {tuple(sorted(t)) for _, t in missing}
    rows = []
    for number, tri in missing:
        a, b, c = ref_vertices[list(tri)]
        key = tuple(sorted(tri))
        unit = next((i for i, (_, tris) in enumerate(units) if key in tris), None)
        rows.append({
            "triangle": number,
            "area_mm2": round(float(np.linalg.norm(np.cross(b - a, c - a))) / 2, 3),
            "refused_unit": "" if unit is None else unit,
            "refused_site": "" if unit is None else units[unit][0],
            "unit_triangles": "" if unit is None else len(units[unit][1]),
            "unit_triangles_missing": "" if unit is None else sum(k in missing_keys for k in units[unit][1]),
            "export_edge_uses": ";".join(str(export_uses[e]) for e in edges(tri)),
            "reference_edge_uses": ";".join(str(ref_uses[e]) for e in edges(tri)),
        })
    with args.out_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, HEADER, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    for path in (args.catpart, args.stl):
        print(f"sha256 {hashlib.sha256(path.read_bytes()).hexdigest()} {path.name}")
    print(f"reference={len(reference)} exported={len(triangles)} missing={len(rows)} "
          f"extra={extra} missing_area_mm2={sum(r['area_mm2'] for r in rows):.3f} "
          f"refused_units={len(refused)}")
    for i, (site, tris) in enumerate(units):
        print(f"unit {i} {site} triangles={len(tris)} missing={sum(k in missing_keys for k in tris)} "
              f"exported_already={sum(k in exported for k in tris)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
