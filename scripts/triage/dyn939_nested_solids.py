#!/usr/bin/env python3
"""Exact parts of dyn-939 with a solid inside another solid (#1309, #1204).

Like ``dyn890_nested_solids.py``, but records ``mesh_components`` and ``road``
so parts written from the stored-solid road (#1281, e.g. ``3ddf27f7b9f0``:
2 stored solids, 1 mesh component, 0 planar caps) are distinguished from
mesh-built solids instead of falsely failing the mesh component count check.
"""

from __future__ import annotations

import csv
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import dyn890_nested_solids as base

HEADER = (
    "sha256",
    "n_solids",
    "mesh_components",
    "road",
    "planar_caps",
    "nested_pairs",
    "max_inside_share",
    "wall_as_solid",
    "local_path",
)
base.PARTS = base.DATA / "dyn939-dev-parts.csv"
base.OUT = base.DATA / "dyn939-nested-solids.csv"
base.HEADER = HEADER


def _scan_part(job: tuple[str, dict[str, str]]) -> dict[str, str]:
    corpus_root, part = job
    sys.path[:0] = [str(base.ROOT / "src"), str(base.ROOT / "scripts/triage")]
    from exact_step_emitter import emit_exact_step

    from catpart.brep.shell_closure import _components
    from catpart.geometry.mesh import signed_volume

    export, vertices, triangles = emit_exact_step(Path(corpus_root) / part["local_path"])
    if export.refusal:
        raise RuntimeError(f"{part['sha256'][:12]}: refused now: {export.refusal}")
    flat = [tuple(triangle) for triangle in triangles]
    solids = [[flat[i] for i in member] for member in _components([(0, t) for t in flat])]
    meta = export.metadata or {}
    road = str(meta.get("road") or "mesh")
    caps = int(meta.get("shell_closure_planar_caps") or 0)
    if road == "mesh":
        n_solids = len(solids)
        shares = base.nested_shares(vertices, solids, [signed_volume(vertices, solid) for solid in solids])
    else:
        stored = meta.get("stored_solids")
        n_solids = int(stored if stored is not None else export.shell_count)
        shares = []
    return {
        "sha256": part["sha256"],
        "n_solids": str(n_solids),
        "mesh_components": str(len(solids)),
        "road": road,
        "planar_caps": str(caps),
        "nested_pairs": str(len(shares)),
        "max_inside_share": f"{max(shares, default=0.0):.3f}",
        "wall_as_solid": str(int(bool(shares) and caps > 0)),
        "local_path": part["local_path"],
    }


def scan(corpus_root: str, jobs: int) -> int:
    with ProcessPoolExecutor(jobs) as pool:
        rows = list(pool.map(_scan_part, [(corpus_root, part) for part in base._several_solids()]))
    with base.OUT.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, HEADER, lineterminator="\n")
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda row: row["sha256"]))
    return check()


def check() -> int:
    with base.OUT.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    parts = {part["sha256"]: part for part in base._several_solids()}
    failures = []
    if {row["sha256"] for row in rows} != set(parts) or len(rows) != len(parts):
        failures.append("the rows are not the exact parts with more than one solid")
    for row in rows:
        nested, caps = int(row["nested_pairs"]) > 0, int(row["planar_caps"]) > 0
        if row["wall_as_solid"] != str(int(nested and caps)) or nested != (float(row["max_inside_share"]) > 0):
            failures.append(f"{row['sha256'][:12]}: columns disagree")
        if row["sha256"] in parts and row["n_solids"] != parts[row["sha256"]]["n_solids"]:
            failures.append(f"{row['sha256'][:12]}: n_solids differs from the run")
        if row["road"] not in {"mesh", "stored_solids", "framed_solids"}:
            failures.append(f"{row['sha256'][:12]}: unexpected road {row['road']!r}")
        if row["road"] == "mesh" and row["mesh_components"] != row["n_solids"]:
            failures.append(f"{row['sha256'][:12]}: mesh_components differs from n_solids")
        if row["road"] != "mesh" and caps:
            failures.append(f"{row['sha256'][:12]}: non-mesh road reports planar_caps")
    for failure in failures:
        print(f"FAIL {failure}")
    nested_rows = sum(int(row["nested_pairs"]) > 0 for row in rows)
    walls = sum(row["wall_as_solid"] == "1" for row in rows)
    stored_rows = sum(row["road"] != "mesh" for row in rows)
    print(
        f"{base.OUT.name}: {len(rows)} parts, {nested_rows} nested, "
        f"{walls} with a wall as a solid, {stored_rows} from stored-solid road"
    )
    return 1 if failures else 0


base._scan_part = _scan_part
base.scan = scan
base.check = check

if __name__ == "__main__":
    raise SystemExit(base.main())
