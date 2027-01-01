#!/usr/bin/env python3
"""Which local Dev parts reach the walls that dyn-956 adds to the exact writer.

Run from the repository root::

    python scripts/triage/dyn956_probe.py --corpus-root DIR > probe.jsonl

For each Dev part under ``DIR`` both stored roads write their text, without the
volume tolerance, in one process with a limit of 300 s.  ``hit`` counts the
calls of ``_Writer._lifted`` that gave a side to lift (or raised).  Where it is
0 the STEP text is the same as before dyn-956: nothing else changed the text.
"""

from __future__ import annotations

import argparse
import csv
import json
import multiprocessing
import queue
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts" / "triage")]

LIMIT_S = 300
TIMED_OUT = "timeout-or-crash"


def _probe(path: Path, out) -> None:
    import exact_step_emitter as emitter
    from catpart.brep import framed_solid, stored_solid

    stored_solid._volume_tolerance = lambda *_args: 1e-4
    hit = [0]
    lifted = stored_solid._Writer._lifted

    def spy(self, *args):
        try:
            found = lifted(self, *args)
        except BaseException:
            hit[0] += 1
            raise
        hit[0] += bool(found)
        return found

    stored_solid._Writer._lifted = spy
    try:
        whole = emitter.in_one_piece(path.read_bytes())
        _summary, vertices, _triangles, groups = emitter.export_mesh_with_faces(whole)
        try:
            records = stored_solid.read_records(whole)
        except Exception:  # noqa: BLE001 - the framed road may still read the part
            records = None
        if records:
            stored_solid.stored_solid_step(None, vertices, groups, "probe", records)
        framed_solid.framed_solid_step(bytes(whole), vertices, groups, "probe")
    except Exception as reason:  # noqa: BLE001 - an unreadable part has no road
        out.put((hit[0], type(reason).__name__))
        return
    out.put((hit[0], "read"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path, required=True)
    args = parser.parse_args()
    context = multiprocessing.get_context("fork")
    with open(ROOT / "manifests" / "corpus-manifest.csv", newline="") as handle:
        rows = [r for r in csv.DictReader(handle) if r["split"] == "dev" and r["kind"] == "part"]
    for row in rows:
        path = args.corpus_root / row["local_path"]
        if not path.is_file():
            continue
        out = context.Queue()
        process = context.Process(target=_probe, args=(path, out))
        process.start()
        hit, how = 0, TIMED_OUT
        end = time.monotonic() + LIMIT_S
        while time.monotonic() < end:
            try:
                hit, how = out.get(timeout=0.5)
                break
            except queue.Empty:
                if not process.is_alive() and out.empty():
                    break
        process.kill()
        process.join()
        print(json.dumps({"sha256": row["sha256"], "hit": hit, "how": how}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
