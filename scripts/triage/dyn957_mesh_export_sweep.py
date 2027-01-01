#!/usr/bin/env python3
"""Time `catpart-inspect` and `catpart-export` per Dev part (dyn-957).

    python scripts/triage/dyn957_mesh_export_sweep.py <checkout> <out.csv> [sha12-list]

Run from the repo root: the manifest and corpus are read there, `catpart` is
imported from <checkout>. Each file runs in a forked child of a warm parent
(POSIX). `*_out` digests the exit code, stdout, stderr and the PLY, so two
arms can be compared. Dev rows only; never opens a held-out file.
"""

from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import os
import sys
import time
from multiprocessing import get_context
from pathlib import Path

COLUMNS = (
    "sha12 kind size inspect_s inspect_rc inspect_out export_s export_rc export_out"
).split()
TIMEOUT_S = 400


def run_one(cli, command: str, path: str, mesh: Path) -> tuple[float, str, str]:
    out, err = io.StringIO(), io.StringIO()
    mesh.unlink(missing_ok=True)
    start = time.perf_counter()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            if command == "inspect":
                code = cli.main_inspect([path])
            else:
                code = cli.main_export([path, "-o", str(mesh)])
        except BaseException as exc:  # noqa: BLE001 - recorded, not hidden
            code = f"EXC {type(exc).__name__}"
    seconds = time.perf_counter() - start
    digest = hashlib.sha256(str(code).encode())
    for text in (out.getvalue(), err.getvalue()):
        digest.update(text.replace(str(mesh), "M").encode())
    if mesh.exists():
        digest.update(mesh.read_bytes())
        mesh.unlink()
    return round(seconds, 4), str(code), digest.hexdigest()[:16]


def child(cli, pipe, path: str, kind: str) -> None:
    mesh = Path(f"/tmp/dyn957-{os.getpid()}.ply")
    result = {"inspect": run_one(cli, "inspect", path, mesh)}
    if kind == "part":
        result["export"] = run_one(cli, "export", path, mesh)
    pipe.send(result)


def main(argv: list[str]) -> None:
    sys.path.insert(0, str(Path(argv[0]) / "src"))
    from catpart import cli

    with open("manifests/corpus-manifest.csv", newline="") as fh:
        rows = [
            row
            for row in csv.DictReader(fh)
            if row["split"] == "dev" and os.path.isfile(row["local_path"])
        ]
    if len(argv) > 2:
        wanted = set(Path(argv[2]).read_text().split())
        rows = [row for row in rows if row["sha256"][:12] in wanted]
    context = get_context("fork")
    empty = ("", "", "")
    with open(argv[1], "w", newline="", buffering=1) as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(COLUMNS)
        for row in rows:
            receive, send = context.Pipe(False)
            process = context.Process(
                target=child, args=(cli, send, row["local_path"], row["kind"])
            )
            process.start()
            send.close()
            result = {"inspect": ("", "timeout", "")}
            if receive.poll(TIMEOUT_S):
                with contextlib.suppress(EOFError):
                    result = receive.recv()
            else:
                process.kill()
            process.join()
            writer.writerow(
                [
                    row["sha256"][:12],
                    row["kind"],
                    row["size_bytes"],
                    *result.get("inspect", empty),
                    *result.get("export", empty),
                ]
            )


if __name__ == "__main__":
    main(sys.argv[1:])
