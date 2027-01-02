#!/usr/bin/env python3
"""Python == native Rust == shipped WASM over every Dev part.

Per ``kind=part``, ``split=dev`` manifest row, five comparisons from one
Python decode:

- ``inspect_native``: schema-v1 inspect document vs ``fidelity-cli inspect``;
- ``inspect_wasm``: the same vs ``decode_inspect``;
- ``export_native``: export summary and PLY bytes vs ``fidelity-cli export``;
- ``export_wasm``: ``scripts/wasm_parity.py``'s comparison vs ``decode_export``;
- ``byte_map``: ``map_document_bytes`` vs the port's ``byte_map_parity``
  test bridge (the byte map has no CLI or WASM entry).

A cell is ``match`` or a divergence label; anything the harness could not
finish is ``harness-*`` and never counts as a match. Held-out rows are
dropped before a path is built (ADR-0005). Local-only (ADR-0003).

    (cd port && cargo build --release &&
     cargo test --release --test byte_map_parity --no-run)
    python scripts/triage/parity_all_dev.py --corpus-root <root> \\
        --out /tmp/shard0.jsonl --shard 0/2
    python scripts/triage/parity_all_dev.py --merge /tmp/shard*.jsonl --csv out.csv

A rerun appends only the rows the ``--out`` file does not hold yet.
"""

from __future__ import annotations

import argparse
import csv
import gc
import json
import mmap
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]

import fidelity_run  # noqa: E402
import wasm_parity  # noqa: E402

from catpart.byte_map import map_document_bytes  # noqa: E402
from catpart.cli import NotACatiaContainerError, build_inspect_report  # noqa: E402
from catpart.geometry import ply, seebody_gp  # noqa: E402
from catpart.geometry.errors import ExportError  # noqa: E402
from catpart.geometry.export import _export_data  # noqa: E402

CAPABILITIES = ("inspect_native", "inspect_wasm", "export_native", "export_wasm", "byte_map")
COLUMNS = ("sha256", "python_outcome", *CAPABILITIES, "detail")
CLI = ROOT / "port" / "target" / "release" / "fidelity-cli"
TIMEOUT = 900
DATA = ROOT / "docs" / "evidence" / "data" / "dyn-989-parity-all-dev.csv"
NOTE = ROOT / "docs" / "evidence" / "2027-01-01-dyn-989-wasm-inspect-null-keys.md"


def dev_parts() -> list[dict]:
    with (ROOT / "manifests" / "corpus-manifest.csv").open(newline="", encoding="utf-8") as fh:
        return [r for r in csv.DictReader(fh) if r["split"] == "dev" and r["kind"] == "part"]


def bridge_binary() -> Path:
    found = sorted(
        (p for p in (ROOT / "port" / "target" / "release" / "deps").glob("byte_map_parity-*") if not p.suffix),
        key=lambda p: p.stat().st_mtime,
    )
    if not found:
        raise SystemExit("build first: cargo test --release --test byte_map_parity --no-run")
    return found[-1]


def python_inspect(path: Path) -> dict:
    try:
        return {"ok": True, "document": json.loads(json.dumps(build_inspect_report(path)))}
    except NotACatiaContainerError:
        return {"ok": False, "error_class": "not-catia-container"}
    except (OSError, ValueError):
        return {"ok": False, "error_class": "crash"}


def python_export(path: Path, ply_path: Path) -> dict:
    """``wasm_parity.python_row`` that also writes the PLY of the same decode."""
    with path.open("rb") as fh:
        data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
    try:
        try:
            summary, vertices, triangles = _export_data(data)
        except ExportError as exc:
            return {"ok": False, "error_class": exc.error_class}
        colors: list[int] = []
        if "seebody_gp" in summary:
            scan = seebody_gp.scan_part(bytes(data))
            assert scan is not None and list(scan.triangles) == list(triangles), path
            colors = [c for rgb in scan.tri_colors for c in rgb]
    finally:
        data.close()
    with ply_path.open("wb") as fh:
        ply.write_binary_little_endian_ply(fh, vertices, triangles)
    return {
        "ok": True,
        "summary": json.loads(json.dumps(summary)),
        "vertices_sha": wasm_parity._sha("f", [c for v in vertices for c in v]),
        "triangles_sha": wasm_parity._sha("I", [i for t in triangles for i in t]),
        "tri_colors_sha": wasm_parity.hashlib.sha256(bytes(colors)).hexdigest(),
        "tri_colors_len": len(colors),
    }


def native(args: list[str]) -> tuple[dict | None, str]:
    """One ``fidelity-cli`` run as ``(result, "")`` or ``(None, harness label)``."""
    try:
        proc = subprocess.run([str(CLI), *args], capture_output=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return None, "harness-timeout"
    if proc.returncode == 0:
        return {"ok": True, "document": json.loads(proc.stdout)}, ""
    if proc.returncode == 1:
        return {"ok": False, "error_class": json.loads(proc.stderr)["error_class"]}, ""
    return None, f"harness-exit-{proc.returncode}"


def compare_documents(py: dict, other: dict, key: str = "document") -> tuple[str, str]:
    if py["ok"] != other["ok"]:
        return "outcome-mismatch", f"python={py.get('error_class', 'ok')} port={other.get('error_class', 'ok')}"
    if not py["ok"]:
        same = py["error_class"] == other["error_class"]
        return ("match", "") if same else ("error-class-mismatch", f"{py['error_class']}!={other['error_class']}")
    found = fidelity_run.first_divergence(py[key], other["document"])
    return ("match", "") if found is None else ("document-mismatch", found)


def without_nulls(value):
    if isinstance(value, dict):
        return {k: without_nulls(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [without_nulls(v) for v in value]
    return value


def compare_wasm_inspect(py: dict, wa: dict) -> tuple[str, str]:
    """JSON numbers crossing JS have no int/float distinction, so ``==``."""
    if not (py["ok"] and wa["ok"]):
        return compare_documents(py, wa)
    if py["document"] == wa["document"]:
        return "match", ""
    absent = sorted(k for k, v in py["document"].items() if v is None and k not in wa["document"])
    if without_nulls(py["document"]) == without_nulls(wa["document"]):
        return "null-keys-omitted", ",".join(absent)
    return "document-mismatch", fidelity_run.first_divergence(py["document"], wa["document"])


def byte_map(path: Path, tmp: Path, bridge: Path) -> tuple[str, str]:
    link, out = tmp / "part.bin", tmp / "part.json"
    link.unlink(missing_ok=True)
    out.unlink(missing_ok=True)
    link.symlink_to(path)
    try:
        subprocess.run(
            [str(bridge), "dump_documents_for_parity", "--exact"],
            env={**os.environ, "BYTE_MAP_PARITY_DIR": str(tmp)},
            capture_output=True,
            timeout=TIMEOUT,
            check=True,
        )
        port = json.loads(out.read_bytes())
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return "harness-error", type(exc).__name__
    data = path.read_bytes()
    py = json.loads(json.dumps(map_document_bytes(data).to_dict()))
    found = fidelity_run.first_divergence(py, port)
    return ("match", "") if found is None else ("document-mismatch", found)


def run_part(path: Path, tmp: Path, worker, bridge: Path) -> dict:
    row: dict[str, str] = {}
    notes: list[str] = []

    def put(name: str, outcome: str, detail: str = "") -> None:
        row[name] = outcome
        if detail:
            notes.append(f"{name}: {detail}"[:300])

    py_inspect = python_inspect(path)
    port, harness = native(["inspect", str(path)])
    put("inspect_native", *((harness, "") if port is None else compare_documents(py_inspect, port)))

    py_ply, port_ply = tmp / "py.ply", tmp / "port.ply"
    py_ply.unlink(missing_ok=True)
    port_ply.unlink(missing_ok=True)
    py = python_export(path, py_ply)
    row["python_outcome"] = "ok" if py["ok"] else py["error_class"]
    port, harness = native(["export", str(path), str(port_ply)])
    if port is None:
        put("export_native", harness)
    else:
        outcome, detail = compare_documents(py, port, key="summary")
        if outcome == "match" and py["ok"] and py_ply.read_bytes() != port_ply.read_bytes():
            outcome = "ply-mismatch"
        put("export_native", outcome, detail)

    worker.stdin.write(f"{path}\n")
    worker.stdin.flush()
    line = worker.stdout.readline()
    if not line:
        put("inspect_wasm", "harness-worker-died")
        put("export_wasm", "harness-worker-died")
    else:
        wa = json.loads(line)
        put("inspect_wasm", *compare_wasm_inspect(py_inspect, wa["inspect"]))
        put("export_wasm", wasm_parity.compare(py, wa["export"]), wa["export"].get("raw") or "")

    put("byte_map", *byte_map(path, tmp, bridge))
    row["detail"] = "; ".join(notes)
    return row


def start_worker():
    return subprocess.Popen(
        ["node", str(Path(__file__).with_name("parity_all_dev_worker.mjs"))],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
    )


def sweep(args) -> None:
    index, count = (int(x) for x in args.shard.split("/"))
    rows = sorted(dev_parts(), key=lambda r: (int(r["size_bytes"]), r["sha256"]))[index::count]
    done = set()
    if args.out.exists():
        done = {json.loads(line)["sha256"] for line in args.out.read_text().splitlines()}
    bridge = bridge_binary()
    worker = start_worker()
    with tempfile.TemporaryDirectory() as tmp, args.out.open("a") as out:
        for row in rows:
            path = args.corpus_root / row["local_path"]
            if row["sha256"] in done or not path.is_file():
                continue
            print(row["sha256"][:12], row["size_bytes"], flush=True)
            started = time.time()
            try:
                result = run_part(path, Path(tmp), worker, bridge)
            except Exception as exc:  # recorded per part, never a match
                result = {name: "harness-error" for name in CAPABILITIES}
                result["python_outcome"] = "harness-error"
                result["detail"] = f"{type(exc).__name__}: {exc}"[:300]
            if worker.poll() is not None:
                worker = start_worker()
            result |= {"sha256": row["sha256"], "seconds": round(time.time() - started, 1)}
            out.write(json.dumps(result) + "\n")
            out.flush()
            gc.collect()
    worker.stdin.close()
    worker.wait(timeout=60)


def tally(rows: list[dict]) -> str:
    """The note's figure block, composed from the committed CSV alone."""
    lines = [f"parts: {len(rows)}"]
    for name in ("python_outcome", *CAPABILITIES):
        counts = sorted(Counter(r[name] for r in rows).items(), key=lambda kv: (-kv[1], kv[0]))
        lines.append(f"{name}: " + ", ".join(f"{value} {n}" for value, n in counts))
    return "\n".join(lines)


def check() -> int:
    with DATA.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if [r["sha256"] for r in rows] != sorted(r["sha256"] for r in dev_parts()):
        print("FAIL: the CSV does not hold one row per Dev part", file=sys.stderr)
        return 1
    if tally(rows) not in NOTE.read_text(encoding="utf-8"):
        print("FAIL: the note's figures differ from the CSV:\n" + tally(rows), file=sys.stderr)
        return 1
    print("PASS")
    return 0


def merge(paths: list[Path], csv_path: Path) -> int:
    got = {}
    for path in paths:
        for line in path.read_text().splitlines():
            record = json.loads(line)
            got[record["sha256"]] = record
    rows = []
    for part in sorted(dev_parts(), key=lambda r: r["sha256"]):
        record = got.get(part["sha256"])
        if record is None:
            record = {name: "not-measured" for name in ("python_outcome", *CAPABILITIES)}
            record |= {"sha256": part["sha256"], "detail": ""}
        rows.append(record)
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, COLUMNS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(tally(rows))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--corpus-root", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--shard", default="0/1")
    ap.add_argument("--merge", type=Path, nargs="+")
    ap.add_argument("--csv", type=Path)
    ap.add_argument("--check", action="store_true", help="verify the committed note against its CSV")
    args = ap.parse_args()
    if args.check:
        return check()
    if args.merge:
        return merge(args.merge, args.csv)
    sweep(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
