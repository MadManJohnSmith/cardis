#!/usr/bin/env python3
"""The stored-solid writer of this tree against the one of another commit (dyn-991).

Run from the repo root with the Dev corpus under DIR::

    python scripts/triage/dyn991_identity.py --base 415cc39c --corpus-root DIR --out road.csv
    python scripts/triage/dyn991_identity.py ... --only 341bd488e61d,13bb5c0c4961

Both writers get the same mesh and the same records of each Dev part, from the
E5 store and from the framed records.  ``same`` is 1 when they agree on the
refusal, the STEP text, the volume tolerance, the bodies of the mesh, the face
box of every call of ``_box_of`` and every gap of ``_loose_gap``.  A part that
passes ``--cap-s`` gets the row ``late``.  The times are wall-clock.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import multiprocessing
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts" / "triage")]
MODULE = "src/catpart/brep/stored_solid.py"
FIELDS = (
    "sha12", "road", "same", "refusal", "faces", "box_calls", "loose_calls",
    "base_s", "head_s", "base_box_s", "head_box_s",
)


class Late(BaseException):
    """Not an Exception, so that no writer turns it into a refusal."""


def _late(*_args) -> None:
    raise Late


def _watch(module) -> None:
    """Log what the writer chooses, and the time in ``_box_of``."""
    box_of, loose_gap = module._box_of, module._loose_gap
    shown_bodies, tolerance = module._shown_bodies, module._volume_tolerance

    def watched_box(boxes, used):
        faces = getattr(boxes, "boxes", boxes)
        if module.faces is not faces:
            module.faces, module.place = faces, {id(box): i for i, box in enumerate(faces)}
        start = time.perf_counter()
        found = box_of(boxes, used)
        module.box_s += time.perf_counter() - start
        module.log.append(None if found is None else module.place[id(found)])
        module.box_calls += 1
        return found

    def watched(function, counter=None):
        def call(*args):
            found = function(*args)
            module.log.append(repr(found))
            if counter:
                setattr(module, counter, getattr(module, counter) + 1)
            return found
        return call

    module._box_of = watched_box
    module._loose_gap = watched(loose_gap, "loose_calls")
    module._shown_bodies = watched(shown_bodies)
    module._volume_tolerance = watched(tolerance)


def _start(base_file: str) -> None:
    global head, base, emitter, framed
    import exact_step_emitter as emitter
    from catpart.brep import framed_solid as framed
    from catpart.brep import stored_solid as head

    spec = importlib.util.spec_from_file_location("catpart.brep.stored_solid_base", base_file)
    base = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = base
    spec.loader.exec_module(base)
    for module in (head, base):
        _watch(module)


def _write(module, vertices, groups, records) -> tuple[tuple, dict]:
    module.log, module.faces, module.place = [], None, {}
    module.box_s, module.box_calls, module.loose_calls = 0.0, 0, 0
    start = time.perf_counter()
    export = module.stored_solid_step(None, vertices, groups, "x", dict(records))
    took = time.perf_counter() - start
    text = hashlib.sha256(export.step_text.encode()).hexdigest()
    facts = (export.refusal, text, repr(export.chord_vol_tol_rel), len(export.faces), json.dumps(module.log))
    return facts, {
        "refusal": export.refusal or "", "faces": len(export.faces), "s": round(took, 2),
        "box_s": round(module.box_s, 2), "box_calls": module.box_calls,
        "loose_calls": module.loose_calls,
    }


def _part(job: tuple[str, str, int]) -> list[dict]:
    sha12, path, cap = job
    rows = []
    signal.signal(signal.SIGALRM, _late)
    signal.alarm(cap)
    try:
        data = emitter.in_one_piece(Path(path).read_bytes())
        with emitter.whole_curve_loops():
            _summary, vertices, _triangles, groups = emitter.export_mesh_with_faces(data)
        for road, read in (("stored", head.read_records), ("framed", framed.read_framed_records)):
            try:
                records = read(data)
            except Exception:  # noqa: BLE001 - such a part does not reach the writer
                records = None
            if not records:
                continue
            new, n = _write(head, vertices, groups, records)
            old, b = _write(base, vertices, groups, records)
            rows.append({
                "sha12": sha12, "road": road, "same": int(new == old), "refusal": n["refusal"],
                "faces": n["faces"], "box_calls": n["box_calls"], "loose_calls": n["loose_calls"],
                "base_s": b["s"], "head_s": n["s"], "base_box_s": b["box_s"], "head_box_s": n["box_s"],
            })
    except Late:
        rows.append({"sha12": sha12, "road": "late"})
    except Exception as error:  # noqa: BLE001 - no mesh, so no writer runs
        rows.append({"sha12": sha12, "road": "no-mesh", "refusal": str(error)[:80]})
    finally:
        signal.alarm(0)
    return rows or [{"sha12": sha12, "road": "no-records"}]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", required=True, help="commit of the other writer")
    parser.add_argument("--corpus-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--only", default="", help="sha12 of some parts, with commas")
    parser.add_argument("--cap-s", type=int, default=3600)
    parser.add_argument("--jobs", type=int, default=1, help="a large part takes 6 GB")
    args = parser.parse_args()
    only = set(filter(None, args.only.split(",")))
    with (ROOT / "manifests/corpus-manifest.csv").open(newline="") as handle:
        jobs = [
            (row["sha256"][:12], str(args.corpus_root / row["local_path"]), args.cap_s)
            for row in csv.DictReader(handle)
            if row["split"] == "dev" and row["kind"] == "part"
            and (not only or row["sha256"][:12] in only)
        ]
    with tempfile.NamedTemporaryFile("w", suffix=".py") as old:
        old.write(subprocess.check_output(["git", "show", f"{args.base}:{MODULE}"], cwd=ROOT, text=True))
        old.flush()
        with multiprocessing.Pool(args.jobs, _start, (old.name,), maxtasksperchild=20) as pool:
            rows = [row for part in pool.imap_unordered(_part, jobs) for row in part]
    rows.sort(key=lambda row: (row["sha12"], row["road"]))
    with args.out.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, FIELDS, restval="", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    different = sum(row.get("same") == 0 for row in rows)
    print(f"{len(jobs)} parts, {len(rows)} rows, {different} different")
    return 1 if different else 0


if __name__ == "__main__":
    raise SystemExit(main())
