#!/usr/bin/env python3
"""Compare the whole-face surfaces of a part with the ones in its file (N-443, #860).

``refine_face_groups`` may read a face as one cone, sphere or torus where the
split at the sharp dihedrals gives several surfaces.  Vertices alone do not prove
that such a surface is in the model.  Many Dev files store the exact surfaces
(E5 records), so there the answer can be checked:

* a torus (class 0xcc) is read with ``e5_planar._torus_basis``, and both radii
  must agree within 1e-3 mm;
* no reader covers every cone (0xca) and sphere (0xcb) record, so one f64 word of
  a stored record must be the semi-angle or the radius, within 1e-4.

The position is not compared, because the solid of a part can be moved.

Instrumentation only: the exporter does not change and OCCT is not needed.

Run, for every part of a list::

    python scripts/triage/n443_whole_faces_in_file.py --corpus-root CORPUS --part SHA12 --out DIR
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT / "src")]

from exact_step_emitter import emit_exact_step  # noqa: E402

from catpart.brep import surface_fit  # noqa: E402
from catpart.geometry import e5_planar  # noqa: E402

FIELDS = ("sha12", "entity", "stored_records", "whole_faces", "in_file")
CLASSES = {"CONICAL_SURFACE": 0xCA, "SPHERICAL_SURFACE": 0xCB, "TOROIDAL_SURFACE": 0xCC}
TORUS_MATCH_MM = 1e-3
WORD_MATCH = 1e-4


def _in_file(surface, bodies: list[bytes]) -> bool:
    params = surface.params
    if surface.entity == "TOROIDAL_SURFACE":
        radii = [basis[4:6] for basis in map(e5_planar._torus_basis, bodies) if basis is not None]
        return any(
            abs(params["major_radius"] - major) <= TORUS_MATCH_MM
            and abs(params["minor_radius"] - minor) <= TORUS_MATCH_MM
            for major, minor in radii
        )
    if surface.entity == "SPHERICAL_SURFACE":
        wanted = (params["radius"],)
    else:  # a record may hold the angle to the axis or to the base
        wanted = (params["semi_angle"], math.pi / 2 - params["semi_angle"])
    return any(
        abs(word - value) <= WORD_MATCH
        for body in bodies
        for (word,) in struct.iter_unpack("<d", body[1 : 1 + (len(body) - 1) // 8 * 8])
        for value in wanted
    )


def compare(path: Path, sha12: str) -> list[dict[str, str]]:
    accepted = []
    judge = surface_fit._is_one_curved_face

    def judged(surface, *args):
        ok = judge(surface, *args)
        if ok:
            accepted.append(surface)
        return ok

    surface_fit._is_one_curved_face = judged
    try:
        emit_exact_step(path)
    finally:
        surface_fit._is_one_curved_face = judge
    records = (e5_planar._record_index(path.read_bytes()) or {}).values()
    rows = []
    for entity, kind in CLASSES.items():
        faces = [surface for surface in accepted if surface.entity == entity]
        if faces:
            bodies = [body for record_kind, body in records if record_kind == kind]
            found = sum(_in_file(surface, bodies) for surface in faces)
            values = (sha12, entity, len(bodies), len(faces), found)
            rows.append(dict(zip(FIELDS, map(str, values))))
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
    rows = compare(args.corpus_root / found[0]["local_path"], sha12)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"{sha12}.json").write_text(json.dumps(rows), encoding="utf-8")
    print(f"{sha12}: {sum(int(r['whole_faces']) for r in rows)} whole face(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
