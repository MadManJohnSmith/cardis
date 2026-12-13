#!/usr/bin/env python3
"""Record the dyn-126 rescue metadata for a list of Dev parts (N-411..N-415).

The corpus runner persists the status and the OCCT rule flags of each part
but not the emitter metadata that says why a ``no-closed-shell`` part
stayed refused (``rescue_initial_detail``, the triangle count, the number
of planar caps).  This probe re-emits each part with the default emitter
(:func:`exact_step_emitter.emit_exact_step`, rescue on), in a child
process with a wall-clock cap and an address-space cap, and writes one
JSONL row per part.  It never validates and never writes STEP; the status
column of the evidence comes from the corpus runner.

Usage::

    python scripts/triage/probe_n411_ncs_rescue.py PARTS.tsv \
        --corpus-root ~/corpus --out probe.jsonl [--timeout-s 300]

``PARTS.tsv`` holds ``sha256<TAB>local_path`` lines.  Rows already in
``--out`` are skipped, so a stopped probe resumes.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import resource
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
TRIAGE = ROOT / "scripts" / "triage"
for entry in (str(ROOT / "src"), str(TRIAGE)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

ADDRESS_SPACE_BYTES = 8 * 1024**3

METADATA_KEYS = (
    "rescue_no_closed_shell",
    "rescue_initial_detail",
    "rescue_initial_triangle_count",
    "shell_closure_planar_caps",
    "shell_closure_steps",
    "vertex_count",
    "triangle_count",
    "group_count",
    "detail",
)


def _child(path: str, conn: Any) -> None:
    resource.setrlimit(resource.RLIMIT_AS, (ADDRESS_SPACE_BYTES, ADDRESS_SPACE_BYTES))
    try:
        import exact_step_emitter

        export, _vertices, _triangles = exact_step_emitter.emit_exact_step(Path(path))
        metadata = export.metadata or {}
        row: dict[str, Any] = {
            "probe_status": "ok",
            "refusal": export.refusal or "",
            "emitted": bool(export.step_text) and not export.refusal,
        }
        for key in METADATA_KEYS:
            value = metadata.get(key)
            if key == "shell_closure_steps" and value is not None:
                value = "|".join(str(step) for step in value)
            row[key] = value
        conn.send(row)
    except MemoryError:
        conn.send({"probe_status": "error", "error": "MemoryError"})
    except Exception as exc:  # noqa: BLE001 - the evidence row records the defect
        conn.send(
            {"probe_status": "error", "error": f"{type(exc).__name__}: {exc}"[:500]}
        )
    finally:
        conn.close()


def probe(path: Path, timeout_s: float) -> dict[str, Any]:
    ctx = mp.get_context("fork")
    parent, child = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_child, args=(str(path), child))
    started = time.monotonic()
    proc.start()
    child.close()
    row: dict[str, Any] | None = None
    if parent.poll(timeout_s):
        try:
            row = parent.recv()
        except EOFError:
            row = None
    if row is None:
        if proc.is_alive():
            proc.kill()
            row = {"probe_status": "timeout"}
        else:
            proc.join()
            row = {"probe_status": "error", "error": f"child exit {proc.exitcode}"}
    proc.join(10)
    if proc.is_alive():
        proc.kill()
        proc.join()
    row["probe_s"] = round(time.monotonic() - started, 3)
    return row


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("parts", type=Path)
    parser.add_argument("--corpus-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--timeout-s", type=float, default=300.0)
    args = parser.parse_args(argv)

    done: set[str] = set()
    if args.out.is_file():
        with args.out.open(encoding="utf-8") as handle:
            done = {json.loads(line)["part_id"] for line in handle if line.strip()}
    parts = [
        line.rstrip("\n").split("\t")[:2]
        for line in args.parts.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    with args.out.open("a", encoding="utf-8") as out:
        for index, (part_id, rel_path) in enumerate(parts, 1):
            if part_id in done:
                continue
            row = {"part_id": part_id, "rel_path": rel_path}
            row.update(probe(args.corpus_root / rel_path, args.timeout_s))
            out.write(json.dumps(row, sort_keys=True, default=str) + "\n")
            out.flush()
            print(
                f"[{index}/{len(parts)}] {part_id[:12]} {row['probe_status']} "
                f"{row.get('refusal', '')} {row['probe_s']}s",
                flush=True,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
