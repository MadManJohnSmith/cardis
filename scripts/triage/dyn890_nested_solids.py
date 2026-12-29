#!/usr/bin/env python3
"""Exact parts of dyn-890 with a solid inside another solid (#1184, #1204).

When the planar-cap step closes the wall of a hole on its own, the wall becomes
a second solid inside the block. Rule 3 does not see it, because it compares the
solid with the mesh after the caps. This script emits again every ``exact_ok``
part with more than one solid and tests, with the winding number, whether wall
centroids of a solid are inside a larger one.

``--scan`` needs the Dev corpus and writes the CSV. ``--check`` needs neither
the corpus nor OCCT: it compares the CSV with ``dyn890-dev-parts.csv``.
"""

from __future__ import annotations

import argparse
import csv
import math
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
PARTS = DATA / "dyn890-dev-parts.csv"
OUT = DATA / "dyn890-nested-solids.csv"
HEADER = ("sha256", "n_solids", "planar_caps", "nested_pairs", "max_inside_share", "wall_as_solid", "local_path")
SAMPLES = 40
EPS_MM = 1e-3
INSIDE = 0.9


def _winding(point, vertices, triangles) -> float:
    total = 0.0
    for triangle in triangles:
        a, b, c = ([vertices[i][k] - point[k] for k in range(3)] for i in triangle)
        la, lb, lc = (math.sqrt(sum(x * x for x in side)) for side in (a, b, c))
        det = (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            - a[1] * (b[0] * c[2] - b[2] * c[0])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        )
        ab, bc, ca = (sum(x * y for x, y in zip(p, q)) for p, q in ((a, b), (b, c), (c, a)))
        total += 2 * math.atan2(det, la * lb * lc + ab * lc + bc * la + ca * lb)
    return total / (4 * math.pi)


def nested_shares(vertices, solids, volumes) -> list[float]:
    """Share of sampled wall centroids inside a larger solid, one per nested pair."""
    boxes = []
    for solid in solids:
        points = [vertices[i] for triangle in solid for i in triangle]
        boxes.append([(min(p[k] for p in points), max(p[k] for p in points)) for k in range(3)])
    rng = random.Random(0)
    shares = []
    for i, small in enumerate(solids):
        for j, large in enumerate(solids):
            if volumes[i] <= 0 or volumes[j] <= volumes[i]:
                continue
            if any(boxes[i][k][1] < boxes[j][k][0] + EPS_MM or boxes[i][k][0] > boxes[j][k][1] - EPS_MM for k in range(3)):
                continue
            sample = rng.sample(small, min(SAMPLES, len(small)))
            centroids = [[sum(vertices[i][k] for i in t) / 3 for k in range(3)] for t in sample]
            share = sum(_winding(p, vertices, large) > INSIDE for p in centroids) / len(centroids)
            if share > 0:
                shares.append(share)
    return shares


def _scan_part(job: tuple[str, dict[str, str]]) -> dict[str, str]:
    corpus_root, part = job
    sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts/triage")]
    from exact_step_emitter import emit_exact_step

    from catpart.brep.shell_closure import _components
    from catpart.geometry.mesh import signed_volume

    export, vertices, triangles = emit_exact_step(Path(corpus_root) / part["local_path"])
    if export.refusal:
        raise RuntimeError(f"{part['sha256'][:12]}: refused now: {export.refusal}")
    flat = [tuple(triangle) for triangle in triangles]
    solids = [[flat[i] for i in member] for member in _components([(0, t) for t in flat])]
    shares = nested_shares(vertices, solids, [signed_volume(vertices, solid) for solid in solids])
    caps = int(export.metadata.get("shell_closure_planar_caps") or 0)
    return {
        "sha256": part["sha256"],
        "n_solids": str(len(solids)),
        "planar_caps": str(caps),
        "nested_pairs": str(len(shares)),
        "max_inside_share": f"{max(shares, default=0.0):.3f}",
        "wall_as_solid": str(int(bool(shares) and caps > 0)),
        "local_path": part["local_path"],
    }


def _several_solids() -> list[dict[str, str]]:
    with PARTS.open(newline="") as handle:
        return [r for r in csv.DictReader(handle) if r["status"] == "exact_ok" and int(r["n_solids"]) > 1]


def scan(corpus_root: str, jobs: int) -> int:
    with ProcessPoolExecutor(jobs) as pool:
        rows = list(pool.map(_scan_part, [(corpus_root, part) for part in _several_solids()]))
    with OUT.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, HEADER, lineterminator="\n")
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda row: row["sha256"]))
    return check()


def check() -> int:
    with OUT.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    parts = {part["sha256"]: part for part in _several_solids()}
    failures = []
    if {row["sha256"] for row in rows} != set(parts) or len(rows) != len(parts):
        failures.append("the rows are not the exact parts with more than one solid")
    for row in rows:
        nested, caps = int(row["nested_pairs"]) > 0, int(row["planar_caps"]) > 0
        if row["wall_as_solid"] != str(int(nested and caps)) or nested != (float(row["max_inside_share"]) > 0):
            failures.append(f"{row['sha256'][:12]}: columns disagree")
        if row["sha256"] in parts and row["n_solids"] != parts[row["sha256"]]["n_solids"]:
            failures.append(f"{row['sha256'][:12]}: n_solids differs from the run")
    for failure in failures:
        print(f"FAIL {failure}")
    nested_rows = sum(int(row["nested_pairs"]) > 0 for row in rows)
    walls = sum(row["wall_as_solid"] == "1" for row in rows)
    print(f"{OUT.name}: {len(rows)} parts, {nested_rows} nested, {walls} with a wall as a solid")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--scan", metavar="CORPUS_ROOT")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args(argv)
    return check() if args.check else scan(args.scan, args.jobs)


if __name__ == "__main__":
    raise SystemExit(main())
