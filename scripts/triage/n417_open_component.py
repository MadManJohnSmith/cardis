#!/usr/bin/env python3
"""Classify what keeps the `no-closed-shell` Dev parts open (N-417, #845).

For each part, the mesh goes through the closure that the exact-STEP emitter
uses (`close_shells` with planar caps) and the boundary edges that remain are
split into connected loops:

* ``small-hole``: a simple loop of at most 8 edges, planar to the closure's
  own float32 limit;
* ``crack``: every boundary vertex of the loop lies within the ADR-0007
  displacement budget (2e-3 mm) of a boundary edge it does not touch;
* ``large-opening``: any other loop.

A part is ``no-mesh`` when the export holds no triangle, and ``flat-sheet`` when each of its open components lies in one plane:
it is a surface with no thickness, so no closure makes it a solid.

    python scripts/triage/n417_open_component.py --build --corpus-root DIR
    python scripts/triage/n417_open_component.py --check      # no corpus
    python scripts/triage/n417_open_component.py --summary
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

DATA = ROOT / "docs" / "evidence" / "data"
POPULATION = DATA / "n401-dev-parts.csv"
OUT = DATA / "dyn885-open-components.csv"

SMALL_HOLE_EDGES = 8
CRACK_TOL_MM = 2e-3
LOOP_CLASSES = ("small-hole", "crack", "large-opening")
HEADER = (
    "sha256",
    "part_class",
    "triangles",
    "boundary_edges_decoded",
    "boundary_edges_left",
    "closure_steps",
    "open_components",
    "flat_components",
    "n_small_hole",
    "n_crack",
    "n_large_opening",
    "loop_edges",
    "largest_loop_mm",
    "part_size_mm",
    "error",
    "local_path",
)


def part_class(row: dict[str, str]) -> str:
    """The class that the counts of a row imply."""
    if row["error"]:
        return "error"
    if row["triangles"] == "0":
        return "no-mesh"
    if row["boundary_edges_left"] == "0":
        return "closed-now"
    if row["open_components"] == row["flat_components"]:
        return "flat-sheet"
    if row["n_large_opening"] != "0":
        return "large-opening"
    return "crack" if row["n_crack"] != "0" else "small-hole"


def _segment_distance(p, a, b) -> float:
    d = [b[i] - a[i] for i in range(3)]
    length2 = sum(x * x for x in d)
    t = 0.0
    if length2 > 0.0:
        t = max(0.0, min(1.0, sum((p[i] - a[i]) * d[i] for i in range(3)) / length2))
    return math.dist(p, [a[i] + t * d[i] for i in range(3)])


def _is_crack(loop: set[int], edges, points) -> bool:
    for vertex in loop:
        p = points[vertex]
        near = False
        for a, b in edges:
            if vertex in (a, b):
                continue
            pa, pb = points[a], points[b]
            if any(
                p[i] < min(pa[i], pb[i]) - CRACK_TOL_MM or p[i] > max(pa[i], pb[i]) + CRACK_TOL_MM
                for i in range(3)
            ):
                continue
            if _segment_distance(p, pa, pb) <= CRACK_TOL_MM:
                near = True
                break
        if not near:
            return False
    return True


def _extent(points) -> float:
    return max(max(p[i] for p in points) - min(p[i] for p in points) for i in range(3))


def _diagonal(points) -> float:
    return math.dist(
        [min(p[i] for p in points) for i in range(3)],
        [max(p[i] for p in points) for i in range(3)],
    )


def _is_flat(points, triangles, tol: float) -> bool:
    """True when every point lies in the plane of the largest triangle."""
    best, normal, origin = 0.0, None, None
    for a, b, c in triangles:
        u = [points[b][i] - points[a][i] for i in range(3)]
        v = [points[c][i] - points[a][i] for i in range(3)]
        n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
        size = math.sqrt(sum(x * x for x in n))
        if size > best:
            best, normal, origin = size, [x / size for x in n], points[a]
    if normal is None:
        return True
    corners = {index for triangle in triangles for index in triangle}
    return all(
        abs(sum(normal[i] * (points[q][i] - origin[i]) for i in range(3))) <= tol for q in corners
    )


def measure(vertices, groups) -> dict[str, str]:
    from catpart.brep import shell_closure as sc

    before = sc._stats(vertices, sc._flat_triangles(groups))[0]
    result = sc.close_shells(vertices, groups, allow_planar_caps=True)
    points = result.vertices
    flat = sc._flat_triangles(result.face_groups)
    reports = [r for r in sc._component_reports(points, flat) if r.boundary_edges]
    all_edges = [e for e, uses in sc._edge_uses(flat).items() if len(uses) == 1]
    counts: Counter[str] = Counter()
    loops: list[tuple[int, float]] = []
    flat_components = 0
    for report in reports:
        triangles = [flat[position][1] for position in report.positions]
        component_points = [points[q] for q in {q for t in triangles for q in t}]
        tol = max(sc._PLANARITY_REL_TOL * _diagonal(component_points), 1e-6)
        if _is_flat(points, triangles, tol):
            flat_components += 1
        neighbours: dict[int, set[int]] = defaultdict(set)
        for (a, b), uses in sc._edge_uses([(0, t) for t in triangles]).items():
            if len(uses) == 1:
                neighbours[a].add(b)
                neighbours[b].add(a)
        seen: set[int] = set()
        for start in neighbours:
            if start in seen:
                continue
            stack, loop = [start], set()
            while stack:
                q = stack.pop()
                if q not in loop:
                    loop.add(q)
                    stack.extend(neighbours[q] - loop)
            seen |= loop
            n_edges = sum(len(neighbours[q]) for q in loop) // 2
            loops.append((n_edges, _extent([points[q] for q in loop])))
            simple = all(len(neighbours[q]) == 2 for q in loop)
            planar = False
            if simple and n_edges <= SMALL_HOLE_EDGES:
                order, previous = [start], None
                while len(order) < len(loop):
                    step = next(q for q in neighbours[order[-1]] if q != previous and q not in order)
                    previous = order[-1]
                    order.append(step)
                fit = sc._plane_fit([points[q] for q in order])
                planar = fit is not None and fit[2] <= tol
            if _is_crack(loop, all_edges, points):
                counts["crack"] += 1
            elif planar:
                counts["small-hole"] += 1
            else:
                counts["large-opening"] += 1
    loops.sort(reverse=True)
    return {
        "triangles": str(len(flat)),
        "boundary_edges_decoded": str(before),
        "boundary_edges_left": str(len(all_edges)),
        "closure_steps": " ".join(result.steps),
        "open_components": str(len(reports)),
        "flat_components": str(flat_components),
        "n_small_hole": str(counts["small-hole"]),
        "n_crack": str(counts["crack"]),
        "n_large_opening": str(counts["large-opening"]),
        "loop_edges": " ".join(str(n) for n, _size in loops),
        "largest_loop_mm": f"{max((size for _n, size in loops), default=0.0):.6g}",
        "part_size_mm": f"{_extent(points):.6g}",
        "error": "",
    }


def _one(job: tuple[str, str, str]) -> dict[str, str]:
    from catpart.geometry.export import export_mesh_with_faces

    sha, local_path, root = job
    row = dict.fromkeys(HEADER, "")
    try:
        _summary, vertices, triangles, groups = export_mesh_with_faces(
            (Path(root) / local_path).read_bytes()
        )
        if triangles:
            row.update(measure(vertices, groups))
        else:
            row["triangles"] = "0"
    except Exception as exc:  # noqa: BLE001 - the class of the failure is the result
        row["error"] = type(exc).__name__
    row.update(sha256=sha, local_path=local_path)
    row["part_class"] = part_class(row)
    return row


def population(path: Path = POPULATION) -> list[tuple[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return [
            (row["sha256"], row["local_path"])
            for row in csv.DictReader(handle)
            if row["primary_cause"] == "no-closed-shell"
        ]


def read_rows(path: Path = OUT) -> tuple[tuple[str, ...], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return tuple(reader.fieldnames or ()), list(reader)


def check(path: Path = OUT) -> list[str]:
    header, rows = read_rows(path)
    failures = [] if header == HEADER else ["header drift"]
    if [(r["sha256"], r["local_path"]) for r in rows] != population():
        failures.append("rows are not the N-401 no-closed-shell parts in Dev order")
    for row in rows:
        if row["part_class"] != part_class(row):
            failures.append(f"{row['sha256'][:12]}: part_class does not follow from the counts")
        if row["part_class"] in ("error", "no-mesh"):
            continue
        n_loops = sum(int(row[k]) for k in ("n_small_hole", "n_crack", "n_large_opening"))
        edges = [int(n) for n in row["loop_edges"].split()]
        if len(edges) != n_loops or sum(edges) != int(row["boundary_edges_left"]):
            failures.append(f"{row['sha256'][:12]}: loops do not add up to the open edges")
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--summary", action="store_true")
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)
    if args.build:
        if args.corpus_root is None:
            parser.error("--build needs --corpus-root")
        jobs = [(sha, path, str(args.corpus_root)) for sha, path in population()]
        with Pool(args.jobs) as pool:
            rows = pool.map(_one, jobs, chunksize=1)
        with OUT.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=HEADER, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    if args.summary or args.build:
        _h, rows = read_rows()
        for name, count in Counter(row["part_class"] for row in rows).most_common():
            print(f"{name}: {count}")
        return 0
    failures = check()
    for failure in failures:
        print(f"FAIL {failure}")
    if not failures:
        print(f"n417 open components ok: {len(read_rows()[1])} parts")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
