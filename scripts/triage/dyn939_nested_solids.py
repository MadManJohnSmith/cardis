#!/usr/bin/env python3
"""Exact parts of dyn-939 with a solid inside another solid (#1309, #1204).

Like ``dyn890_nested_solids.py``, but records ``mesh_components`` and ``road``
so parts written from the stored-solid and framed-solid roads (#1281, #1283)
are audited per emitted OCCT solid via ``BRepClass3d_SolidClassifier`` instead
of being skipped, and ``wall_as_solid`` is attributed per solid using
``shell_closure_planar_cap_solids`` (so an outer housing cap does not flag
pre-closed inner bodies).
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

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

_OCCT_CLASSIFY_SCRIPT = r"""
import json
import random
import sys
from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Tool
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepGProp import BRepGProp
from OCP.BRepTopAdaptor import BRepTopAdaptor_FClass2d
from OCP.gp import gp_Pnt, gp_Pnt2d
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import TopAbs_FACE, TopAbs_IN, TopAbs_ON, TopAbs_SOLID, TopAbs_VERTEX
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS
from OCP.BRepTools import BRepTools

step_path = sys.argv[1]
samples = int(sys.argv[2])
eps_mm = float(sys.argv[3])

reader = STEPControl_Reader()
if reader.ReadFile(step_path) != IFSelect_RetDone:
    raise RuntimeError(f"STEP read failed: {step_path}")
reader.TransferRoots()
shape = reader.OneShape()

solids = []
exp = TopExp_Explorer(shape, TopAbs_SOLID)
while exp.More():
    solids.append(TopoDS.Solid(exp.Current()))
    exp.Next()

volumes = []
boxes = []
face_points = []
rng = random.Random(0)

for solid in solids:
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(solid, props)
    volumes.append(float(props.Mass()))

    box = Bnd_Box()
    BRepBndLib.Add_s(solid, box)
    xmin, ymin, zmin, xmax, ymax, zmax = box.Get()
    boxes.append(((xmin, xmax), (ymin, ymax), (zmin, zmax)))

    pts = []
    fexp = TopExp_Explorer(solid, TopAbs_FACE)
    while fexp.More():
        face = TopoDS.Face(fexp.Current())
        surf = BRep_Tool.Surface_s(face)
        u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
        fcls = BRepTopAdaptor_FClass2d(face, 1e-7)
        found = False
        for fu in (0.5, 0.25, 0.75):
            for fv in (0.5, 0.25, 0.75):
                u = u0 + fu * (u1 - u0)
                v = v0 + fv * (v1 - v0)
                state = fcls.Perform(gp_Pnt2d(u, v))
                if state in (TopAbs_IN, TopAbs_ON):
                    p = surf.Value(u, v)
                    pts.append((float(p.X()), float(p.Y()), float(p.Z())))
                    found = True
                    break
            if found:
                break
        if not found:
            vexp = TopExp_Explorer(face, TopAbs_VERTEX)
            if vexp.More():
                p = BRep_Tool.Pnt_s(TopoDS.Vertex(vexp.Current()))
                pts.append((float(p.X()), float(p.Y()), float(p.Z())))
        fexp.Next()
    if len(pts) > samples:
        pts = rng.sample(pts, samples)
    face_points.append(pts)

pairs = []
for i in range(len(solids)):
    if volumes[i] <= 0.0 or not face_points[i]:
        continue
    for j in range(len(solids)):
        if volumes[j] <= volumes[i]:
            continue
        if any(
            boxes[i][k][1] < boxes[j][k][0] + eps_mm
            or boxes[i][k][0] > boxes[j][k][1] - eps_mm
            for k in range(3)
        ):
            continue
        clf = BRepClass3d_SolidClassifier(solids[j])
        inside = 0
        for x, y, z in face_points[i]:
            clf.Perform(gp_Pnt(x, y, z), eps_mm)
            if clf.State() == TopAbs_IN:
                inside += 1
        share = inside / len(face_points[i])
        if share > 0.0:
            pairs.append([i, j, share])

print(json.dumps(pairs))
"""


def nested_pairs_mesh(
    vertices: Any,
    solids: list[list[tuple[int, int, int]]],
    volumes: list[float],
) -> list[tuple[int, int, float]]:
    """Return ``(small_idx, large_idx, inside_share)`` for nested mesh solids."""
    boxes = []
    for solid in solids:
        points = [vertices[i] for triangle in solid for i in triangle]
        boxes.append([(min(p[k] for p in points), max(p[k] for p in points)) for k in range(3)])
    rng = random.Random(0)
    pairs: list[tuple[int, int, float]] = []
    for i, small in enumerate(solids):
        for j, large in enumerate(solids):
            if volumes[i] <= 0 or volumes[j] <= volumes[i]:
                continue
            if any(
                boxes[i][k][1] < boxes[j][k][0] + base.EPS_MM
                or boxes[i][k][0] > boxes[j][k][1] - base.EPS_MM
                for k in range(3)
            ):
                continue
            sample = rng.sample(small, min(base.SAMPLES, len(small)))
            centroids = [[sum(vertices[idx][k] for idx in t) / 3 for k in range(3)] for t in sample]
            share = sum(base._winding(p, vertices, large) > base.INSIDE for p in centroids) / len(
                centroids
            )
            if share > 0:
                pairs.append((i, j, share))
    return pairs


def occt_nested_pairs(
    step_text: str,
    *,
    occ_python: str | None = None,
    samples: int = base.SAMPLES,
    eps_mm: float = base.EPS_MM,
) -> list[tuple[int, int, float]]:
    """Classify sampled face points of each emitted OCCT solid against larger solids.

    Runs in the dedicated OCCT interpreter (``exact_step_validate._resolve_occ_python``)
    so ``--check`` and CI stay OCCT-free.
    """
    if not step_text:
        return []
    sys.path[:0] = [str(base.ROOT / "scripts/triage")]
    import exact_step_validate

    python_bin = exact_step_validate._resolve_occ_python(occ_python)
    with tempfile.TemporaryDirectory(prefix="dyn939-occt-nested-") as tmpdir:
        step_path = Path(tmpdir) / "part.stp"
        step_path.write_text(step_text, encoding="utf-8")
        proc = subprocess.run(
            [str(python_bin), "-c", _OCCT_CLASSIFY_SCRIPT, str(step_path), str(samples), str(eps_mm)],
            capture_output=True,
            text=True,
            check=True,
        )
    raw = json.loads(proc.stdout.strip() or "[]")
    return [(int(small), int(large), float(share)) for small, large, share in raw]


def _wall_as_solid(
    pairs: list[tuple[int, int, float]],
    capped_solids: set[int],
) -> int:
    """True iff at least one nested inner solid itself carries a planar cap."""
    return int(any(small in capped_solids for small, _large, _share in pairs))


def _scan_part(job: tuple[Any, ...]) -> dict[str, str]:
    if len(job) == 2:
        corpus_root, part = job
        occ_python = None
    else:
        corpus_root, part, occ_python = job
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
    capped_solids = {int(idx) for idx in (meta.get("shell_closure_planar_cap_solids") or ())}
    if road == "mesh":
        n_solids = len(solids)
        pairs = nested_pairs_mesh(
            vertices, solids, [signed_volume(vertices, solid) for solid in solids]
        )
    else:
        stored = meta.get("stored_solids")
        n_solids = int(stored if stored is not None else export.shell_count)
        pairs = occt_nested_pairs(export.step_text, occ_python=occ_python)
    shares = [share for _small, _large, share in pairs]
    return {
        "sha256": part["sha256"],
        "n_solids": str(n_solids),
        "mesh_components": str(len(solids)),
        "road": road,
        "planar_caps": str(caps),
        "nested_pairs": str(len(shares)),
        "max_inside_share": f"{max(shares, default=0.0):.3f}",
        "wall_as_solid": str(_wall_as_solid(pairs, capped_solids)),
        "local_path": part["local_path"],
    }


def scan(corpus_root: str, jobs: int, *, occ_python: str | None = None) -> int:
    with ProcessPoolExecutor(jobs) as pool:
        rows = list(
            pool.map(_scan_part, [(corpus_root, part, occ_python) for part in base._several_solids()])
        )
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
        if row["wall_as_solid"] not in {"0", "1"}:
            failures.append(f"{row['sha256'][:12]}: invalid wall_as_solid {row['wall_as_solid']!r}")
        elif (row["wall_as_solid"] == "1" and not (nested and caps)) or nested != (
            float(row["max_inside_share"]) > 0
        ):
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--scan", metavar="CORPUS_ROOT")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--occ-python", default=None)
    args = parser.parse_args(argv)
    return check() if args.check else scan(args.scan, args.jobs, occ_python=args.occ_python)


base._scan_part = _scan_part
base.scan = scan
base.check = check

if __name__ == "__main__":
    raise SystemExit(main())
