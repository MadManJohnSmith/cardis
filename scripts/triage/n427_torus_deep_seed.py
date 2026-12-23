#!/usr/bin/env python3
"""The two torus faces that dyn-127 left as ``search-miss`` (#853, dyn-906).

``--measure`` reads the two parts of ``dyn-127-unfitted-face-census.csv``,
starts the torus fit from every axis, and compares the best torus with the
facets of the face.  ``--control`` runs the same search on patches of known tori,
far from the origin.  ``--check`` reads only the repository::

    python scripts/triage/n427_torus_deep_seed.py --measure --corpus-root CORPUS
    python scripts/triage/n427_torus_deep_seed.py --control
    python scripts/triage/n427_torus_deep_seed.py --check
"""

from __future__ import annotations

import argparse
import csv
import io
import itertools
import math
import random
import struct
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
    "follows_major_mm",
    "follows_minor_mm",
    "follows_vertices_max_mm",
)
GATE_MM = 1e-3
#: The limit of ``surface_fit.WHOLE_FACE_MAX_TURN_DEG``.
FOLLOW_DEG = 45.0
#: Radii of the tube for the starts, in lengths of the face.
TUBES = (0.05, 0.1, 0.2, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0)
ORIGIN = (0.0, 0.0, 0.0)


def census() -> list[tuple[str, int, int]]:
    with CENSUS.open(encoding="utf-8", newline="") as handle:
        return sorted(
            (row["part_id"][:12], int(row["face_id"]), int(row["component_id"]))
            for row in csv.DictReader(handle)
            if row["cls"] == "search-miss" and row["best_family"] == "torus"
        )


def spoke(torus, point) -> tuple[float, ...]:
    """From the centre circle of the tube to a point.  Zero on the axis."""
    from catpart.brep import surface_fit as fit

    delta = fit._sub(point, torus.center)
    height = fit._dot(delta, torus.axis)
    flat = fit._unit(fit._sub(delta, fit._scale(torus.axis, height)))
    if flat is None:
        return (0.0, 0.0, 0.0)
    return fit._sub(delta, fit._scale(flat, torus.major_radius))


def turns(torus, triangles) -> list[float]:
    """Angles in degrees between each facet and the torus at its corners.

    A triangle with no area has no direction, so it does not count.
    """
    from catpart.brep import surface_fit as fit

    found = []
    for triangle in triangles:
        facet = fit._unit(fit._triangle_cross(triangle))
        if facet is None:
            continue
        for point in triangle:
            normal = fit._unit(spoke(torus, point))
            if normal is not None:
                found.append(math.degrees(math.acos(min(1.0, abs(fit._dot(facet, normal))))))
    return found


def first_starts(triangles, axes):
    """The search before the control: one start per axis, through the centroid."""
    from catpart.brep import surface_fit as fit

    points = fit._unique_points(triangles)
    for axis in fit._expand_axis_pool(axes, True):
        yield fit._torus_candidate(points, triangles, axis, ORIGIN)


def more_starts(triangles, axes):
    """The starts that the control needs, from the cheap ones to the many ones."""
    from catpart.brep import surface_fit as fit

    points = fit._unique_points(triangles)

    def start(axis, circle):
        return fit._torus_candidate(points, triangles, axis, ORIGIN, circle_seed=circle)

    # The axis can be far from the centroid: get its place from the facet
    # normals, and from the rows of the mesh.
    for axis, origin, _major, _minor in fit._torus_tube_circle_seeds(points, triangles, ORIGIN):
        profiled = fit._torus_variable_projection(points, axis, origin)
        if profiled is not None:
            yield start(*profiled)
    seeds = fit._torus_axis_seeds(points, triangles, axes)
    for axis in seeds:
        for circle in fit._torus_ring_seeds(points, axis):
            yield start(axis, circle)


def other_tubes(triangles, torus):
    """Tori about the axis of ``torus``, with tubes of many radii.

    Two rows of vertices fit many tubes, and the start decides which one comes
    out.  So hold the radius of the tube, and put its centre along the mean
    normal of the facets, on both sides.
    """
    from catpart.brep import surface_fit as fit

    points = fit._unique_points(triangles)
    size = fit._bbox_diagonal(points)
    base, _major, _minor, u0, v0 = in_frame(torus)
    e1, e2 = fit._perp_basis(torus.axis)
    foot = fit._add(fit._scale(e1, u0), fit._scale(e2, v0))
    profile = []
    for triangle in triangles:
        normal = fit._unit(fit._triangle_cross(triangle))
        delta = fit._sub(fit._centroid(list(triangle)), foot)
        height = fit._dot(delta, torus.axis)
        flat = fit._sub(delta, fit._scale(torus.axis, height))
        out = fit._unit(flat)
        if normal is not None and out is not None:
            profile.append((height, fit._norm(flat), fit._dot(normal, torus.axis), fit._dot(normal, out)))
    height, radius, up, outward = (sum(column) / len(profile) for column in zip(*profile, strict=True))
    for tube in TUBES:
        for minor in (tube * size, -tube * size):
            major = radius - minor * outward
            if major > 0.0:
                held = hold_tube(points, torus.axis, (height - minor * up, major, abs(minor), u0, v0))
                if held is not None:
                    yield held
                    yield fit._torus_candidate(points, triangles, held.axis, ORIGIN, circle_seed=in_frame(held))


def hold_tube(points, axis, circle):
    """The best torus from one start, with the radius of the tube held."""
    from catpart.brep import surface_fit as fit

    height, major, minor, u0, v0 = circle
    e1, e2 = fit._perp_basis(axis)
    refined = fit._levenberg_marquardt_generic(
        lambda params: fit._torus_residuals(points, axis, e1, e2, [*params, minor]),
        [0.0, 0.0, u0, v0, height, major],
        [1e-7, 1e-7, *(1e-7 * max(1.0, abs(height), major, minor),) * 4],
    )
    if refined is None:
        return None
    params, gaps = refined
    tilted, foot, height, major, minor = fit._torus_geometry(axis, e1, e2, [*params, minor])
    center = fit._add(foot, fit._scale(tilted, height))
    return fit._TorusFit(tilted, center, major, minor, fit._rms(gaps), fit._max_abs(gaps), True)


def in_frame(torus) -> tuple[float, ...]:
    """The torus as a ``circle_seed`` of ``_torus_candidate`` for its own axis."""
    from catpart.brep import surface_fit as fit

    e1, e2 = fit._perp_basis(torus.axis)
    height, u0, v0 = (fit._dot(torus.center, direction) for direction in (torus.axis, e1, e2))
    return height, torus.major_radius, torus.minor_radius, u0, v0


def search(triangles, axes, *, deep: bool = True):
    """``(nearest to the vertices, nearest of those that the facets follow)``.

    It stops when a ring torus is within the tolerance and the facets follow it.
    """
    nearest = follows = None

    def starts():
        yield from first_starts(triangles, axes)
        if deep:
            yield from more_starts(triangles, axes)
            yield from other_tubes(triangles, nearest)

    for torus in starts():
        if torus is None:
            continue
        if nearest is None or torus.max_mm < nearest.max_mm:
            nearest = torus
        if torus.major_radius <= torus.minor_radius or max(turns(torus, triangles)) > FOLLOW_DEG:
            continue
        if follows is None or torus.max_mm < follows.max_mm:
            follows = torus
        if follows.max_mm <= GATE_MM:
            break
    return nearest, follows


def centred(vertices, group):
    """The triangles of the group, moved so that the mean vertex is the origin."""
    from catpart.brep import surface_fit as fit

    triangles, _refs = fit._group_triangles(vertices, group)
    middle = fit._centroid(fit._unique_points(triangles))
    return [tuple(fit._sub(point, middle) for point in triangle) for triangle in triangles]


def compare(vertices, group, axes) -> tuple[float, ...]:
    """The best torus, and the best one that the facets follow."""
    from catpart.brep import surface_fit as fit

    triangles = centred(vertices, group)
    points = fit._unique_points(triangles)
    torus, follows = search(triangles, axes)
    gaps = [
        abs(fit._norm(spoke(torus, fit._centroid(list(triangle)))) - torus.minor_radius)
        for triangle in triangles
    ]
    plane = fit._plane_geometry(points, triangles)[3]
    rest = (None,) * 3
    if follows is not None:
        rest = (follows.major_radius, follows.minor_radius, follows.max_mm)
    return (
        len(points),
        len(triangles),
        plane,
        torus.major_radius,
        torus.minor_radius,
        torus.max_mm,
        min(turns(torus, triangles)),
        max(gaps),
        *rest,
    )


def patch(major, minor, around, tube, rows, center, axis):
    """Facets on a known torus: 5 steps around the axis and ``rows`` around the tube."""
    from catpart.brep import surface_fit as fit

    axis = fit._unit(axis)
    e1, e2 = fit._perp_basis(axis)
    grid = []
    for i, j in itertools.product(range(6), range(rows + 1)):
        u, v = math.radians(10.0 + around * i / 5), math.radians(20.0 + tube * j / rows)
        flat = major + minor * math.cos(v)
        point = [
            center[k]
            + flat * (math.cos(u) * e1[k] + math.sin(u) * e2[k])
            + minor * math.sin(v) * axis[k]
            for k in range(3)
        ]
        # The numbers of a file are f32.
        grid.append(struct.unpack("<3f", struct.pack("<3f", *point)))
    corners = [i * (rows + 1) + j for i in range(5) for j in range(rows)]
    facets = [f for a in corners for f in ((a, a + rows + 1, a + rows + 2), (a, a + rows + 2, a + 1))]
    middle = fit._centroid(grid)
    return [tuple(fit._sub(grid[k], middle) for k in facet) for facet in facets]


def control() -> list[tuple[tuple[float, ...], bool, bool]]:
    """``(patch, found by one start per axis, found by the search)`` for 48 patches."""
    rng = random.Random(1)
    found = []
    for size in itertools.product((3.5, 20.0), (0.5, 2.0), (40, 120), (30, 90), (1, 2, 4)):
        center = [rng.uniform(-200.0, 200.0) for _ in range(3)]
        triangles = patch(*size, center, [rng.gauss(0.0, 1.0) for _ in range(3)])
        # The only axis that a neighbour gives is a wrong one.
        hits = [search(triangles, [(0.0, 0.0, 1.0)], deep=deep)[1] for deep in (False, True)]
        found.append((size, *(hit is not None and hit.max_mm <= GATE_MM for hit in hits)))
    return found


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
        rows.append(dict(zip(FIELDS, ("" if v is None else f"{v:.4g}" if isinstance(v, float) else str(v) for v in values), strict=True)))
    return rows


def check() -> str | None:
    with CSV.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if [(r["sha12"], int(r["face_id"]), int(r["component_id"])) for r in rows] != census():
        return "the CSV and the census of dyn-127 do not have the same faces"
    for row in rows:
        if float(row["vertices_max_mm"]) > GATE_MM or float(row["least_turn_deg"]) < 45.0:
            return f"{row['sha12']}: not the result of the note"
        if row["follows_vertices_max_mm"] and float(row["follows_vertices_max_mm"]) <= GATE_MM:
            return f"{row['sha12']}: a torus that the facets follow passes the vertices"
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="read only the repository")
    mode.add_argument("--measure", action="store_true", help="fit the faces and write the CSV")
    mode.add_argument("--control", action="store_true", help="search on known tori")
    parser.add_argument("--corpus-root", type=Path)
    args = parser.parse_args(argv)
    if args.control:
        found = control()
        print(f"{sum(row[2] for row in found)} of {len(found)}; one start per axis: {sum(row[1] for row in found)}")
        print("missed:", [row[0] for row in found if not row[2]])
        return 0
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
