#!/usr/bin/env python3
"""Classify what keeps the `no-closed-shell` Dev parts open (N-417, #845).

For each part, the mesh goes through the closure that the exact-STEP emitter
uses (`close_shells` with planar caps). The boundary edges that remain in the
components that are not flat are split into loops:

* ``crack``: the two sides of the loop are within the ADR-0007 displacement
  budget (2e-3 mm); at an end of the crack the sides meet;
* ``small-hole``: at most 8 edges, planar to the limit of `shell_closure.py`;
* ``small-warped``: at most 8 edges, not planar;
* ``large-opening``: any other loop.

A part is ``no-mesh`` when the export holds no triangle, ``flat-sheet`` when
each of its open components lies in one plane, and ``not-a-shell`` when no edge
is open but no closed outward shell comes out. The class of an open part is the
one of its worst loop: a part is ``crack`` only when all its loops are cracks,
and ``small-hole`` only when no loop is worse than a small hole.

    python scripts/triage/n417_open_component.py --build --corpus-root DIR
    python scripts/triage/n417_open_component.py --check      # no corpus
    python scripts/triage/n417_open_component.py --summary
"""

from __future__ import annotations

import argparse
import csv
import math
import re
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
#: Cosine from which two edges of one loop run the same way (not back along it).
SAME_SIDE_DOT = -0.5
PLANE_FLOOR_MM = 1e-4  # the default tol_mm of close_shells
NOTE = ROOT / "docs" / "evidence" / "2026-12-22-dyn-885-open-components.md"
LOOP_CLASSES = ("crack", "small-hole", "small-warped", "large-opening")  # best to worst
LOOP_COLUMNS = ("n_crack", "n_small_hole", "n_small_warped", "n_large_opening")
HEADER = (
    "sha256",
    "part_class",
    "triangles",
    "boundary_edges_decoded",
    "boundary_edges_left",
    "boundary_edges_left_snap",
    "closure_steps",
    "open_components",
    "flat_components",
    "flat_boundary_edges",
    "closed_shells",
    "non_manifold_edges",
    "n_crack",
    "n_small_hole",
    "n_small_warped",
    "n_large_opening",
    "loop_edges",
    "largest_loop_mm",
    "part_size_mm",
    "warnings",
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
        shell = row["closed_shells"] != "0" and row["non_manifold_edges"] == "0"
        return "closed-now" if shell else "not-a-shell"
    if row["open_components"] == row["flat_components"]:
        return "flat-sheet"
    return next(
        (n for n, c in reversed(list(zip(LOOP_CLASSES, LOOP_COLUMNS))) if row[c] != "0"), "error"
    )


def _segment_distance(p, a, b) -> float:
    d = [b[i] - a[i] for i in range(3)]
    length2 = sum(x * x for x in d)
    t = 0.0
    if length2 > 0.0:
        t = max(0.0, min(1.0, sum((p[i] - a[i]) * d[i] for i in range(3)) / length2))
    return math.dist(p, [a[i] + t * d[i] for i in range(3)])


def _is_crack(loop: list[int], edges, points) -> bool:
    """True when every vertex and every edge middle of the loop has another side.

    The other side is an open edge within the crack tolerance.  An edge of the
    loop itself counts only when the loop comes back along it: the next edge
    on the same side can be as near, when the edges are short.
    """
    count = len(loop)
    steps = {}
    for index, vertex in enumerate(loop):
        after = loop[(index + 1) % count]
        d = [points[after][i] - points[vertex][i] for i in range(3)]
        size = math.sqrt(sum(x * x for x in d)) or 1.0
        steps[vertex, after] = [x / size for x in d]

    def has_other_side(p, ways, own) -> bool:
        for a, b in edges:
            if own <= {a, b}:
                continue
            pa, pb = points[a], points[b]
            if any(
                p[i] < min(pa[i], pb[i]) - CRACK_TOL_MM or p[i] > max(pa[i], pb[i]) + CRACK_TOL_MM
                for i in range(3)
            ):
                continue
            way = steps.get((a, b)) or steps.get((b, a))
            if way is not None and all(
                sum(x * y for x, y in zip(way, here)) > SAME_SIDE_DOT for here in ways
            ):
                continue
            if _segment_distance(p, pa, pb) <= CRACK_TOL_MM:
                return True
        return False

    for index, vertex in enumerate(loop):
        previous, following = loop[index - 1], loop[(index + 1) % count]
        p, before, after = points[vertex], points[previous], points[following]
        arrives, leaves = steps[previous, vertex], steps[vertex, following]
        if math.dist(p, after) > CRACK_TOL_MM:
            middle = [(p[i] + after[i]) / 2.0 for i in range(3)]
            if not has_other_side(middle, [leaves], {vertex, following}):
                return False
        turns_back = sum(x * y for x, y in zip(arrives, leaves)) < 0.0
        if turns_back and (
            _segment_distance(before, p, after) <= CRACK_TOL_MM
            or _segment_distance(after, p, before) <= CRACK_TOL_MM
        ):
            continue  # an end of the crack: both sides leave it together
        if not has_other_side(p, [arrives, leaves], {vertex}):
            return False
    return True


def _loops(triangles) -> list[list[int]]:
    """Simple cycles of the open edges; they split at a pinch vertex."""
    directed = {(t[i], t[(i + 1) % 3]) for t in triangles for i in range(3)}
    uses: Counter[tuple[int, int]] = Counter(
        (min(a, b), max(a, b)) for t in triangles for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0]))
    )
    neighbours: dict[int, list[int]] = defaultdict(list)
    for a, b in sorted(directed):
        if uses[(min(a, b), max(a, b))] == 1:
            neighbours[a].append(b)
            neighbours[b].append(a)
    loops = []
    for start in list(neighbours):
        while neighbours[start]:
            path, position = [start], {start: 0}
            while neighbours[path[-1]]:
                here = path[-1]
                step = neighbours[here].pop()
                neighbours[step].remove(here)
                if step in position:
                    cut = position[step]
                    loops.append(path[cut:])
                    for vertex in path[cut + 1 :]:
                        del position[vertex]
                    del path[cut + 1 :]
                else:
                    position[step] = len(path)
                    path.append(step)
    return loops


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
    snapped = sc.close_shells(
        vertices, groups, allow_planar_caps=True, snap_tol_mm=sc.SNAP_MAX_TOL_MM
    )
    refused = result.refused or snapped.refused
    if refused:
        raise RuntimeError(f"the closure did not run: {refused}")
    points = result.vertices
    flat = sc._flat_triangles(result.face_groups)
    reports = [r for r in sc._component_reports(points, flat) if r.boundary_edges]
    all_edges = [e for e, uses in sc._edge_uses(flat).items() if len(uses) == 1]
    counts: Counter[str] = Counter()
    loops: list[tuple[int, float]] = []
    flat_components = flat_edges = 0
    for report in reports:
        triangles = [flat[position][1] for position in report.positions]
        component_points = [points[q] for q in {q for t in triangles for q in t}]
        tol = max(sc._PLANARITY_REL_TOL * _diagonal(component_points), PLANE_FLOOR_MM)
        if _is_flat(points, triangles, tol):
            flat_components += 1
            flat_edges += report.boundary_edges
            continue
        for loop in _loops(triangles):
            loop_points = [points[q] for q in loop]
            loops.append((len(loop), _extent(loop_points)))
            if _is_crack(loop, all_edges, points):
                counts["crack"] += 1
            elif len(loop) > SMALL_HOLE_EDGES:
                counts["large-opening"] += 1
            else:
                fit = sc._plane_fit(loop_points)
                counts["small-hole" if fit is not None and fit[2] <= tol else "small-warped"] += 1
    loops.sort(reverse=True)
    return {
        "triangles": str(len(flat)),
        "boundary_edges_decoded": str(before),
        "boundary_edges_left": str(len(all_edges)),
        "boundary_edges_left_snap": str(snapped.boundary_edges_after),
        "closure_steps": " ".join(result.steps),
        "open_components": str(len(reports)),
        "flat_components": str(flat_components),
        "flat_boundary_edges": str(flat_edges),
        "closed_shells": str(result.closed_components_after),
        "non_manifold_edges": str(sc._stats(points, flat)[1]),
        **{column: str(counts[name]) for name, column in zip(LOOP_CLASSES, LOOP_COLUMNS)},
        "loop_edges": " ".join(str(n) for n, _size in loops),
        "largest_loop_mm": f"{max((size for _n, size in loops), default=0.0):.6g}",
        "part_size_mm": f"{_extent([points[q] for q in {q for _g, t in flat for q in t}]):.6g}",
        "error": "",
    }


def _one(job: tuple[str, str, str]) -> dict[str, str]:
    from catpart.geometry.export import export_mesh_with_faces

    sha, local_path, root = job
    row = dict.fromkeys(HEADER, "")
    try:
        summary, vertices, triangles, groups = export_mesh_with_faces(
            (Path(root) / local_path).read_bytes()
        )
        row["warnings"] = " ".join(sorted({w["class"] for w in summary.get("warnings", [])}))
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
        name = row["sha256"][:12]
        if row["error"]:
            failures.append(f"{name}: {row['error']}")
            continue
        if row["part_class"] != part_class(row):
            failures.append(f"{name}: part_class does not follow from the counts")
        if row["part_class"] == "no-mesh":
            continue
        n_loops = sum(int(row[k]) for k in LOOP_COLUMNS)
        edges = [int(n) for n in row["loop_edges"].split()]
        left = int(row["boundary_edges_left"])
        if len(edges) != n_loops or sum(edges) + int(row["flat_boundary_edges"]) != left:
            failures.append(f"{name}: loops do not add up to the open edges")
        n_open, n_flat = int(row["open_components"]), int(row["flat_components"])
        if not 0 <= n_flat <= n_open or (n_open > 0) != (left > 0):
            failures.append(f"{name}: component counts are not consistent")
    counts = Counter(row["part_class"] for row in rows)
    table = dict(re.findall(r"^\| `([a-z-]+)`[^|]*\| (\d+) \|$", NOTE.read_text(encoding="utf-8"), re.M))
    for name in sorted(set(counts) | set(table)):
        if int(table.get(name, 0)) != counts[name]:
            failures.append(f"note: {name} is {table.get(name)}, the CSV has {counts[name]}")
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
