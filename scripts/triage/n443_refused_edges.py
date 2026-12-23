#!/usr/bin/env python3
"""List the edges of one Dev part that the exact exporter cannot build (N-443, #860).

For each refused edge the row says how far the mesh chain is from the two
fitted surfaces, and how far a curve through that chain is from them.  A chain
that lies on both surfaces, with no curve of theirs along it, means that one of
the two surfaces is not the one of the model.

Instrumentation only: the exporter does not change, OCCT is not needed, and a
refused edge is replaced by a line so that the later edges are listed too.

Run, for every part of a list::

    python scripts/triage/n443_refused_edges.py --corpus-root CORPUS --part SHA12 --out DIR
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT / "src")]

from exact_step_emitter import emit_exact_step  # noqa: E402

from catpart.brep import exact_solid  # noqa: E402

FIELDS = (
    "sha12",
    "edge",
    "surface_a",
    "surface_b",
    "fit_mm",
    "chain_points",
    "chord_mm",
    "chain_to_surfaces_mm",
    "curve_to_surfaces_mm",
)


def _distance(point, surfaces) -> float:
    return max(exact_solid._surface_distance(tuple(point), s) for s in surfaces)


def _curve_distance(points, surfaces) -> float | None:
    """How far a cubic through the chain leaves the surfaces between its points."""
    kept = [points[0]]
    for point in points[1:]:
        if math.dist(point, kept[-1]) > 1e-9:
            kept.append(point)
    if len(kept) < 2:
        return None
    if len(kept) == 2:
        a, b = kept
        return max(
            _distance([x + (y - x) * k / 16 for x, y in zip(a, b)], surfaces) for k in range(17)
        )
    degree = min(3, len(kept) - 1)
    try:
        at = exact_solid._chord_parameters(kept)
        control, knots = exact_solid._interpolate_spline(kept, degree)
    except exact_solid.ExactSolidError:
        return None
    return max(
        _distance(
            exact_solid._evaluate_spline(control, degree, knots, left + f * (right - left)), surfaces
        )
        for left, right in zip(at, at[1:])
        for f in (0.25, 0.5, 0.75)
    )


def refused_edges(path: Path, sha12: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    build = exact_solid._build_edge_curve
    seen = 0

    def listed(surface_a, surface_b, chain, start, end, *args, **kwargs):
        nonlocal seen
        seen += 1
        try:
            return build(surface_a, surface_b, chain, start, end, *args, **kwargs)
        except exact_solid.ExactSolidError as error:
            if error.refusal != "edge-spline-exceeded":
                raise
        surfaces = (surface_a, surface_b)
        points = [tuple(start), *(tuple(p) for p in list(chain)[1:-1]), tuple(end)]
        curve = _curve_distance(points, surfaces)
        rows.append(
            {
                "sha12": sha12,
                "edge": str(seen - 1),
                "surface_a": surface_a.entity,
                "surface_b": surface_b.entity,
                "fit_mm": f"{max(s.max_mm for s in surfaces):.3g}",
                "chain_points": str(len(points)),
                "chord_mm": f"{math.dist(start, end):.4g}",
                "chain_to_surfaces_mm": f"{max(_distance(p, surfaces) for p in points):.3g}",
                "curve_to_surfaces_mm": "" if curve is None else f"{curve:.3g}",
            }
        )
        return exact_solid.EdgeCurveGeometry(
            kind="LINE", start=tuple(start), end=tuple(end), closed=False, direction=None
        )

    exact_solid._build_edge_curve = listed
    try:
        emit_exact_step(path)
    finally:
        exact_solid._build_edge_curve = build
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", type=Path, required=True)
    parser.add_argument("--part", required=True, help="sha12 or sha256 of a Dev part")
    parser.add_argument("--out", type=Path, required=True, help="directory for <sha12>.json")
    args = parser.parse_args(argv)
    with open(ROOT / "manifests/corpus-manifest.csv", encoding="utf-8", newline="") as handle:
        found = [r for r in csv.DictReader(handle) if r["sha256"].startswith(args.part)]
    if len(found) != 1 or found[0]["split"] != "dev":
        raise SystemExit(f"{args.part}: not one Dev part of the manifest")
    sha12 = found[0]["sha256"][:12]
    rows = refused_edges(args.corpus_root / found[0]["local_path"], sha12)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"{sha12}.json").write_text(json.dumps(rows), encoding="utf-8")
    print(f"{sha12}: {len(rows)} refused edge(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
