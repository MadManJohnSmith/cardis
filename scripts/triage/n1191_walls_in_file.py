#!/usr/bin/env python3
"""Are the pinned arcs of #1191 cylinders that the file stores? (dyn-894)

For each part of ``--parts-csv`` (column ``sha12``), emit it once and take the
cylinders that ``wall_fit.refit_walls`` gives.  Compare the radius of each one
with the radii of the E5 cylinder records of the same file, within the 1e-3 mm
of the fit.  The position is not compared.

Usage::

    PYTHONPATH=src python3 scripts/triage/n1191_walls_in_file.py \\
        --corpus-root <root> --parts-csv <csv> [--out <csv>]
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT / "src", ROOT / "scripts" / "triage"):
    sys.path.insert(0, str(path))

import exact_step_emitter as emitter  # noqa: E402

from catpart.brep import wall_fit  # noqa: E402
from catpart.geometry import e5_planar  # noqa: E402

TOL_MM = 1e-3
OUT = ROOT / "docs/evidence/data/dyn-894-n1191-stored.csv"
FIELDS = ("sha12", "file", "arcs", "arc_radii", "stored_radii", "radii_in_file")


def stored_radii(data: bytes) -> list[float]:
    found = set()
    for record_class, payload in (e5_planar._record_index(data) or {}).values():
        if record_class == e5_planar.CYLINDER:
            cylinder = e5_planar._cylinder_basis(payload)
            if cylinder is not None:
                found.add(round(float(cylinder[3]), 4))
    return sorted(found)


def pinned_radii(path: Path) -> tuple[int, list[float]]:
    arcs: list[float] = []

    def spy(vertices, groups, fitted, **options):
        out = wall_fit.refit_walls(vertices, groups, fitted, **options)
        arcs[:] = [
            surface.params["radius"]
            for key, surface in out[1].items()
            if surface is not None
            and surface.entity == "CYLINDRICAL_SURFACE"
            and fitted.get(key) != surface
        ]
        return out

    emitter.refit_walls = spy
    emitter.emit_exact_step(path)
    return len(arcs), sorted({round(radius, 4) for radius in arcs})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", type=Path, required=True)
    parser.add_argument("--parts-csv", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    with open(args.parts_csv, encoding="utf-8", newline="") as handle:
        wanted = {row["sha12"] for row in csv.DictReader(handle)}
    manifest = ROOT / "manifests" / "corpus-manifest.csv"
    with open(manifest, encoding="utf-8", newline="") as handle:
        rows = [
            row
            for row in csv.DictReader(handle)
            if row["split"] == "dev" and row["sha256"][:12] in wanted
        ]
    out = []
    for row in rows:
        path = args.corpus_root / row["local_path"]
        arcs, radii = pinned_radii(path)
        stored = stored_radii(path.read_bytes())
        known = sum(any(abs(r - s) <= TOL_MM for s in stored) for r in radii)
        values = (row["sha256"][:12], path.name, arcs, len(radii), len(stored), known)
        out.append(dict(zip(FIELDS, values)))
    with open(args.out, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
