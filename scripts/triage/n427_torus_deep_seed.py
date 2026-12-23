#!/usr/bin/env python3
"""The two torus faces that dyn-127 left as ``search-miss`` (#853, dyn-906).

``--measure`` reads the two parts of ``dyn-127-unfitted-face-census.csv``,
starts the torus fit from every axis, and compares the best torus with the
facets of the face.  ``--check`` reads only the repository::

    python scripts/triage/n427_torus_deep_seed.py --measure --corpus-root CORPUS
    python scripts/triage/n427_torus_deep_seed.py --check
"""

from __future__ import annotations

import argparse
import csv
import io
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts/triage")]
CENSUS = ROOT / "docs/evidence/data/dyn-127-unfitted-face-census.csv"
CSV = ROOT / "docs/evidence/data/dyn-906-torus-deep-seed.csv"
FIELDS = (
    "sha12",
    "face_id",
    "component_id",
    "vertices",
    "facets",
    "plane_max_mm",
    "major_mm",
    "minor_mm",
    "vertices_max_mm",
    "least_turn_deg",
    "facet_middle_max_mm",
)
GATE_MM = 1e-3


def census() -> list[tuple[str, int, int]]:
    with CENSUS.open(encoding="utf-8", newline="") as handle:
        return sorted(
            (row["part_id"][:12], int(row["face_id"]), int(row["component_id"]))
            for row in csv.DictReader(handle)
            if row["cls"] == "search-miss" and row["best_family"] == "torus"
        )


def compare(vertices, group, axes) -> tuple[float, ...]:
    """The best torus from any start, against the vertices and the facets.

    The starts are every axis with every seed that ``fit_torus_group`` has: the
    centroid, the rows of the mesh and the scan for the circle of the tube.  Of the
    tori that pass the vertices, the one nearest to the facets counts, so a real
    torus cannot hide behind another one.  A triangle with no area has no side.
    """
    from catpart.brep import surface_fit as fit
    from catpart.brep.stored_surfaces import StoredSurface

    triangles, _refs = fit._group_triangles(vertices, group)
    triangles = [t for t in triangles if fit._unit(fit._triangle_cross(t)) is not None]
    points = fit._unique_points(triangles)
    middle = fit._centroid(points)
    centered = [fit._sub(point, middle) for point in points]
    starts = []
    own = fit._torus_axis_seeds(centered, triangles, ())
    for axis in dict.fromkeys((*fit._expand_axis_pool(axes, True), *own)):
        starts.append((axis, None))
        starts += [(axis, seed) for seed in fit._torus_ring_seeds(centered, axis)]
    for axis, origin, _major, _minor in fit._torus_tube_circle_seeds(centered, triangles, middle):
        recovered = fit._torus_variable_projection(centered, axis, origin)
        if recovered is not None:
            starts.append(recovered)

    def against_facets(torus) -> tuple[float, float]:
        """The least turn of a facet, and the farthest middle of one."""
        center = fit._add(torus.center, middle)
        sizes = {"major_radius": torus.major_radius, "minor_radius": torus.minor_radius}
        surface = StoredSurface("TOROIDAL_SURFACE", center, torus.axis, sizes)
        turns, gaps = [], []
        for triangle in triangles:
            facet = fit._unit(fit._triangle_cross(triangle))
            normals = [normal for point in triangle if (normal := surface.normal(point))]
            turns += [
                math.degrees(math.acos(min(1.0, abs(fit._dot(facet, normal)))))
                for normal in normals
            ]
            gaps.append(surface.distance(fit._centroid(list(triangle))))
        return min(turns), max(gaps)

    found = []
    for axis, seed in starts:
        torus = fit._torus_candidate(
            centered, triangles, axis, middle, lm_points=centered, circle_seed=seed
        )
        if torus is not None:
            found.append((torus, *against_facets(torus)))
    torus, turn, gap = min(found, key=lambda item: (max(item[0].max_mm, GATE_MM), item[2]))
    plane = fit._plane_geometry(points, triangles)[3]
    sizes = (torus.major_radius, torus.minor_radius, torus.max_mm)
    return len(points), len(triangles), plane, *sizes, turn, gap


def measure(corpus_root: Path) -> list[dict[str, str]]:
    from exact_step_emitter import emit_exact_step

    from catpart.brep import surface_fit

    with (ROOT / "manifests/corpus-manifest.csv").open(encoding="utf-8", newline="") as handle:
        paths = {r["sha256"][:12]: r["local_path"] for r in csv.DictReader(handle) if r["split"] == "dev"}
    original = surface_fit.fit_torus_group
    rows = []
    for sha12, face, component in census():
        seen = {}

        def watched(vertices, group, **options):
            if (group.face_id, group.component_id) == (face, component) and not seen:
                seen["values"] = compare(vertices, group, options["neighbor_axes"])
            return original(vertices, group, **options)

        surface_fit.fit_torus_group = watched
        try:
            emit_exact_step(corpus_root / paths[sha12])
        finally:
            surface_fit.fit_torus_group = original
        values = (sha12, face, component, *seen["values"])
        rows.append(dict(zip(FIELDS, (f"{v:.4g}" if isinstance(v, float) else str(v) for v in values), strict=True)))
    return rows


def check() -> str | None:
    with CSV.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if [(r["sha12"], int(r["face_id"]), int(r["component_id"])) for r in rows] != census():
        return "the CSV and the census of dyn-127 do not have the same faces"
    for row in rows:
        if float(row["vertices_max_mm"]) > GATE_MM or float(row["least_turn_deg"]) < 45.0:
            return f"{row['sha12']}: not the result of the note"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="read only the repository")
    mode.add_argument("--measure", action="store_true", help="fit the faces and write the CSV")
    parser.add_argument("--corpus-root", type=Path)
    args = parser.parse_args(argv)
    if args.measure:
        if args.corpus_root is None:
            parser.error("--measure needs --corpus-root")
        out = io.StringIO()
        writer = csv.DictWriter(out, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(measure(args.corpus_root))
        CSV.write_text(out.getvalue(), encoding="utf-8")
    problem = check()
    print(f"dyn-906: {'FAIL, ' + problem if problem else 'ok, 2 faces'}")
    return int(problem is not None)


if __name__ == "__main__":
    sys.exit(main())
