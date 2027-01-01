#!/usr/bin/env python3
"""One side of a shadow A/B run (N-940, #952): run a sample on one checkout.

``scripts/agents/ab_run.py`` starts this script once per side (base, head),
from that side's checkout, with ``PYTHONPATH=<checkout>/src:<checkout>/scripts/triage``
so every import of ``catpart`` and of the exact-STEP triage modules is the
side's own code.  It uses only the standard library itself, because on the
build VM it runs as an untracked copy inside a checkout of an older commit.

For each part of ``--sample-manifest`` (manifest columns ``sha256``, ``kind``,
``split``, ``local_path``, ``size_bytes``) it prints one line to stdout::

    AB-ROW {"sha256": ..., "level": "l2"|"exact"|"parity", "status": ..., "detail": ...}

The driver parses those lines, so the same output works locally and through
``cloud-build run``.  Levels:

* ``l2``: R-EXPORT.  One child process per part calls the side's
  ``catpart.fitness.runner._measure_l2`` (the ``catpart-export`` seam scored
  by the L2 gate ``_score_export``).  ``status`` is the gate's ``pass`` /
  ``fail`` (``timeout`` / ``error`` when the child did not answer);
  ``detail`` is the failed check or the export's ``error_class``.
* ``exact``: R-EXACT through the side's ``exact_step_corpus_run.py``
  (R-EXACT-SLICE: the persistent OCCT validator, Rules 1-3, the per-part
  timeout), sharded with ``--offset/--limit`` as in
  ``docs/agents/cloud-build.md``.  ``status`` is the runner's row status
  (``exact_ok``, ``emitter_refused``, ``validation_failed``, ``error``);
  ``detail`` its primary cause.
* ``parity``: Python reference export vs native Rust (``fidelity-cli export``)
  and shipped WASM (``scripts/wasm_parity_worker.mjs`` on ``site/viewer/pkg``).
  Compares export summary (strict types for native Rust, JSON-normalized for
  WASM), PLY bytes, WASM vertex/triangle buffers, ``triColors``, and
  ``error_class``.  ``status`` is ``match`` when both native Rust and WASM
  match Python, ``mismatch`` on any divergence, or ``timeout`` / ``error`` on
  harness failures.

A part whose file is missing or whose SHA-256 differs from the manifest is
reported with status ``missing`` and never run.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import mmap
import os
import resource
import shutil
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROW_PREFIX = "AB-ROW "
LEVELS = ("l2", "exact", "parity")
EMITTER = "exact_step_emitter:emit_exact_step"
#: Per-shard soft address-space cap, as the cloud-build recipe (``ulimit -Sv``).
SHARD_ADDRESS_SPACE = 8 * 1024 ** 3


def read_sample_manifest(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def present(corpus_root: Path, row: dict[str, str]) -> bool:
    path = corpus_root / row["local_path"]
    return path.is_file() and _sha256(path) == row["sha256"]


def emit(row: dict[str, str]) -> None:
    sys.stdout.write(ROW_PREFIX + json.dumps(row, sort_keys=True) + "\n")
    sys.stdout.flush()


# --- l2 ---------------------------------------------------------------------


def l2_part(part: Path, ply: Path) -> dict[str, str]:
    """The L2 record of one part, from the side's own runner (child process)."""
    from catpart.fitness.runner import _measure_l2

    record = _measure_l2(part, ply)
    detail = record.get("failed_check") or record.get("error_class") or ""
    return {"status": record["status"], "detail": detail}


def _run_l2_child(part: Path, workdir: Path, timeout: float | None) -> dict[str, str]:
    ply = workdir / (part.name + ".ply")
    try:
        proc = subprocess.run(
            [sys.executable, __file__, "l2-part", str(part), str(ply)],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "detail": f"l2 exceeded {timeout:g}s"}
    finally:
        ply.unlink(missing_ok=True)
    lines = [line for line in proc.stdout.splitlines() if line.startswith("{")]
    if proc.returncode != 0 or not lines:
        tail = (proc.stderr.strip().splitlines() or ["no output"])[-1]
        return {"status": "error", "detail": tail[:200]}
    return json.loads(lines[-1])


def run_l2(rows, corpus_root: Path, jobs: int, timeout: float | None) -> None:
    with tempfile.TemporaryDirectory(prefix="ab-l2-") as tmp:
        def one(index_row):
            index, row = index_row
            work = Path(tmp) / str(index)
            work.mkdir()
            return row, _run_l2_child(corpus_root / row["local_path"], work, timeout)

        with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
            for row, result in pool.map(one, enumerate(rows)):
                emit({"sha256": row["sha256"], "level": "l2", **result})


# --- exact ------------------------------------------------------------------


def _limit_address_space() -> None:  # pragma: no cover - runs in the child
    _, hard = resource.getrlimit(resource.RLIMIT_AS)
    soft = SHARD_ADDRESS_SPACE if hard == resource.RLIM_INFINITY else min(SHARD_ADDRESS_SPACE, hard)
    resource.setrlimit(resource.RLIMIT_AS, (soft, hard))


def primary_cause(row: dict) -> str:
    """The side runner's own primary cause when it has one, else the status."""
    try:
        from exact_step_corpus_run import _primary_cause
    except ImportError:
        return str(row.get("refusal") or "")
    return "" if row.get("status") == "exact_ok" else str(_primary_cause(row))


def run_exact(
    rows,
    sample_manifest: Path,
    corpus_root: Path,
    checkout: Path,
    jobs: int,
    part_timeout_s: float,
    occ_python: str | None,
) -> None:
    runner = checkout / "scripts" / "triage" / "exact_step_corpus_run.py"
    # Shards run over the manifest the driver wrote, restricted to present parts.
    with tempfile.TemporaryDirectory(prefix="ab-exact-") as tmp:
        manifest = Path(tmp) / "present.csv"
        with sample_manifest.open(newline="", encoding="utf-8") as handle:
            fields = csv.DictReader(handle).fieldnames or []
        with manifest.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        shards = max(1, min(jobs, len(rows)))
        size = -(-len(rows) // shards)
        procs = []
        for index in range(shards):
            if index * size >= len(rows):
                break
            out = Path(tmp) / f"shard-{index}.jsonl"
            cmd = [
                sys.executable, str(runner),
                "--manifest", str(manifest),
                "--corpus-root", str(corpus_root),
                "--split", "dev",
                "--offset", str(index * size),
                "--limit", str(size),
                "--out-jsonl", str(out),
                "--emitter", EMITTER,
                "--part-timeout-s", f"{part_timeout_s:g}",
            ]
            if occ_python:
                cmd += ["--occ-python", occ_python]
            log_path = Path(tmp) / f"shard-{index}.log"
            with log_path.open("w", encoding="utf-8") as log:
                proc = subprocess.Popen(
                    cmd, cwd=checkout, stdout=log, stderr=subprocess.STDOUT,
                    preexec_fn=_limit_address_space,
                )
            procs.append((out, log_path, proc))
        found: dict[str, dict] = {}
        for out, log_path, proc in procs:
            proc.wait()
            if out.is_file():
                for line in out.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        record = json.loads(line)
                        found[record["part_id"]] = record
            if proc.returncode != 0:
                tail = log_path.read_text(encoding="utf-8").strip()
                sys.stderr.write(f"exact shard exited {proc.returncode}: {tail[-500:]}\n")
        for row in rows:
            record = found.get(row["sha256"])
            if record is None:
                emit({"sha256": row["sha256"], "level": "exact", "status": "error",
                      "detail": "no-row"})
                continue
            emit({"sha256": row["sha256"], "level": "exact",
                  "status": str(record.get("status", "error")),
                  "detail": primary_cause(record)})


# --- parity -----------------------------------------------------------------


def _pack_sha(fmt: str, values: list) -> str:
    return hashlib.sha256(struct.pack(f"<{len(values)}{fmt}", *values)).hexdigest()


def parity_part(part: Path, ply_out: Path) -> dict:
    """Run the side's Python export for one part (child process)."""
    from catpart.geometry import ply, seebody_gp
    from catpart.geometry.errors import ExportError
    from catpart.geometry.export import _export_data

    size = part.stat().st_size
    if size == 0:
        data_buf = b""
        mm = None
    else:
        fh = part.open("rb")
        mm = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        fh.close()
        data_buf = mm
    try:
        try:
            summary, vertices, triangles = _export_data(data_buf)
        except ExportError as exc:
            return {"ok": False, "error_class": exc.error_class}
        colors: list[int] = []
        if "seebody_gp" in summary:
            scan = seebody_gp.scan_part(bytes(data_buf))
            if scan is None or list(scan.triangles) != list(triangles):
                return {"ok": False, "harness_error": "seebody_gp scan mismatch"}
            colors = [c for rgb in scan.tri_colors for c in rgb]
    finally:
        if mm is not None:
            mm.close()

    with ply_out.open("wb") as out_fh:
        ply.write_binary_little_endian_ply(out_fh, vertices, triangles)
    ply_bytes = ply_out.read_bytes()
    flat_v = [c for v in vertices for c in v]
    flat_t = [i for t in triangles for i in t]
    return {
        "ok": True,
        "summary": summary,
        "ply_sha": hashlib.sha256(ply_bytes).hexdigest(),
        "ply_size": len(ply_bytes),
        "vertices_sha": _pack_sha("f", flat_v),
        "triangles_sha": _pack_sha("I", flat_t),
        "tri_colors_sha": hashlib.sha256(bytes(colors)).hexdigest(),
        "tri_colors_len": len(colors),
    }


def _first_divergence(py_doc, port_doc, path: str = "$") -> str | None:
    """Strict structural equality matching scripts/fidelity_run.py."""
    if type(py_doc) is not type(port_doc):
        return (
            f"{path}: python={py_doc!r} ({type(py_doc).__name__}) "
            f"port={port_doc!r} ({type(port_doc).__name__})"
        )
    if isinstance(py_doc, dict):
        only_py = sorted(set(py_doc) - set(port_doc))
        only_port = sorted(set(port_doc) - set(py_doc))
        if only_py or only_port:
            return f"{path}: key-set differs python-only={only_py} port-only={only_port}"
        for key in py_doc:
            found = _first_divergence(py_doc[key], port_doc[key], f"{path}.{key}")
            if found is not None:
                return found
        return None
    if isinstance(py_doc, list):
        if len(py_doc) != len(port_doc):
            return f"{path}: list length {len(py_doc)} vs {len(port_doc)}"
        for idx, (py_item, port_item) in enumerate(zip(py_doc, port_doc)):
            found = _first_divergence(py_item, port_item, f"{path}[{idx}]")
            if found is not None:
                return found
        return None
    if py_doc != port_doc:
        return f"{path}: python={py_doc!r} port={port_doc!r}"
    return None


def _build_or_find_fidelity_cli(checkout: Path) -> Path:
    port_dir = checkout / "port"
    cargo_toml = port_dir / "Cargo.toml"
    if cargo_toml.is_file():
        cargo = shutil.which("cargo")
        if cargo is None:
            raise RuntimeError("cargo is not on PATH; cannot build fidelity-cli")
        profile = os.environ.get("AB_PARITY_CARGO_PROFILE", "release")
        if profile not in ("debug", "release"):
            raise RuntimeError(f"unsupported AB_PARITY_CARGO_PROFILE={profile!r}")
        cmd = [cargo, "build", "--locked", "--bin", "fidelity-cli"]
        if profile == "release":
            cmd.insert(2, "--release")
        proc = subprocess.run(cmd, cwd=port_dir, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout).strip()[-500:]
            raise RuntimeError(f"cargo build fidelity-cli failed: {tail}")
        candidate = port_dir / "target" / profile / "fidelity-cli"
        if not candidate.is_file():
            raise RuntimeError(f"fidelity-cli missing after cargo build: {candidate}")
        return candidate

    for profile in ("release", "debug"):
        candidate = port_dir / "target" / profile / "fidelity-cli"
        if candidate.is_file():
            return candidate
    raise RuntimeError(f"fidelity-cli not found in {port_dir / 'target'}")


def _resolve_wasm_worker(checkout: Path) -> tuple[Path, Path]:
    if shutil.which("node") is None:
        raise RuntimeError("node is not on PATH; cannot run wasm_parity_worker.mjs")
    viewer_pkg = checkout / "site" / "viewer" / "pkg"
    viewer_wasm = viewer_pkg / "port_bg.wasm"
    if not viewer_wasm.is_file():
        raise RuntimeError(f"missing shipped WASM bundle: {viewer_wasm}")
    port_wasm = checkout / "port" / "pkg" / "port_bg.wasm"
    if port_wasm.is_file() and port_wasm.read_bytes() != viewer_wasm.read_bytes():
        raise RuntimeError("port/pkg/port_bg.wasm and site/viewer/pkg/port_bg.wasm differ")
    worker = checkout / "scripts" / "wasm_parity_worker.mjs"
    if not worker.is_file():
        fallback = Path(__file__).resolve().parents[1] / "wasm_parity_worker.mjs"
        if fallback.is_file():
            worker = fallback
        else:
            raise RuntimeError(f"missing wasm parity worker: {worker}")
    return worker, viewer_pkg


def _run_py_parity_child(part: Path, workdir: Path, timeout: float | None) -> dict:
    py_ply = workdir / "py.ply"
    try:
        proc = subprocess.run(
            [sys.executable, __file__, "parity-part", str(part), str(py_ply)],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"timeout": True, "detail": f"python exceeded {timeout:g}s"}
    finally:
        py_ply.unlink(missing_ok=True)
    lines = [line for line in proc.stdout.splitlines() if line.startswith("{")]
    if proc.returncode != 0 or not lines:
        tail = (proc.stderr.strip().splitlines() or ["no output"])[-1]
        return {"harness_error": f"python parity-part failed: {tail[:200]}"}
    try:
        return json.loads(lines[-1])
    except json.JSONDecodeError as exc:
        return {"harness_error": f"python parity-part invalid JSON: {exc}"}


def _run_rust_export(cli: Path, part: Path, workdir: Path, timeout: float | None) -> dict:
    rs_ply = workdir / "rs.ply"
    try:
        proc = subprocess.run(
            [str(cli), "export", str(part), str(rs_ply)],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"timeout": True, "detail": f"rust exceeded {timeout:g}s"}
    except OSError as exc:
        return {"harness_error": f"cannot execute fidelity-cli: {exc}"}
    try:
        if proc.returncode == 0:
            try:
                summary = json.loads(proc.stdout)
            except json.JSONDecodeError as exc:
                return {"harness_error": f"rust stdout not JSON: {exc}"}
            if not rs_ply.is_file():
                return {"harness_error": "rust PLY output missing"}
            ply_bytes = rs_ply.read_bytes()
            return {
                "ok": True,
                "summary": summary,
                "ply_sha": hashlib.sha256(ply_bytes).hexdigest(),
                "ply_size": len(ply_bytes),
            }
        if proc.returncode == 1:
            lines = [line for line in proc.stderr.splitlines() if line.strip()]
            try:
                payload = json.loads(lines[-1]) if lines else {}
            except json.JSONDecodeError:
                payload = {}
            err_cls = payload.get("error_class")
            if not isinstance(err_cls, str):
                return {"harness_error": f"rust stderr not error_class JSON: {proc.stderr[:200]!r}"}
            return {"ok": False, "error_class": err_cls}
        return {"harness_error": f"rust exit {proc.returncode}: {proc.stderr[:200]!r}"}
    finally:
        rs_ply.unlink(missing_ok=True)


def _compare_rust(py: dict, rs: dict) -> tuple[str, str]:
    if rs.get("timeout"):
        return "timeout", rs["detail"]
    if rs.get("harness_error"):
        return "error", rs["harness_error"]
    if not py["ok"] or not rs["ok"]:
        if py["ok"] != rs["ok"]:
            if py["ok"]:
                return "mismatch", f"rust:outcome-mismatch(py=ok,rust={rs['error_class']})"
            return "mismatch", f"rust:outcome-mismatch(py={py['error_class']},rust=ok)"
        if py["error_class"] != rs["error_class"]:
            return (
                "mismatch",
                f"rust:error-class-mismatch(py={py['error_class']},rust={rs['error_class']})",
            )
        return "match", ""
    div = _first_divergence(py["summary"], rs["summary"])
    if div is not None:
        return "mismatch", f"rust:summary-mismatch({div[:180]})"
    if py["ply_sha"] != rs["ply_sha"] or py["ply_size"] != rs["ply_size"]:
        return (
            "mismatch",
            f"rust:ply-mismatch(py={py['ply_size']}B,rust={rs['ply_size']}B)",
        )
    return "match", ""


def _compare_wasm(py: dict, wa: dict) -> tuple[str, str]:
    if wa.get("timeout"):
        return "timeout", wa["detail"]
    if wa.get("harness_error"):
        return "error", wa["harness_error"]
    if not py["ok"] or not wa["ok"]:
        if py["ok"] != wa["ok"]:
            if py["ok"]:
                return "mismatch", f"wasm:outcome-mismatch(py=ok,wasm={wa.get('error_class')})"
            return "mismatch", f"wasm:outcome-mismatch(py={py['error_class']},wasm=ok)"
        if py["error_class"] != wa.get("error_class"):
            return (
                "mismatch",
                f"wasm:error-class-mismatch(py={py['error_class']},wasm={wa.get('error_class')})",
            )
        return "match", ""
    if py["summary"] != wa.get("summary"):
        return "mismatch", "wasm:summary-mismatch"
    if (
        py["vertices_sha"] != wa.get("vertices_sha")
        or py["triangles_sha"] != wa.get("triangles_sha")
    ):
        return "mismatch", "wasm:mesh-mismatch"
    if (
        py["tri_colors_len"] != wa.get("tri_colors_len")
        or py["tri_colors_sha"] != wa.get("tri_colors_sha")
    ):
        return "mismatch", "wasm:tri-colors-mismatch"
    return "match", ""


def _combine_parity(py: dict, rs: dict, wa: dict) -> dict[str, str]:
    if py.get("timeout"):
        return {"status": "timeout", "detail": py["detail"]}
    if py.get("harness_error"):
        return {"status": "error", "detail": py["harness_error"]}
    rs_status, rs_detail = _compare_rust(py, rs)
    wa_status, wa_detail = _compare_wasm(py, wa)
    if rs_status == "match" and wa_status == "match":
        return {"status": "match", "detail": ""}
    details = [d for d in (rs_detail, wa_detail) if d]
    statuses = {rs_status, wa_status}
    if "mismatch" in statuses:
        return {"status": "mismatch", "detail": "; ".join(details)[:300]}
    if "timeout" in statuses:
        return {"status": "timeout", "detail": "; ".join(details)[:300]}
    return {"status": "error", "detail": "; ".join(details)[:300]}


def _run_parity_shard(
    shard_rows: list[tuple[int, dict[str, str]]],
    corpus_root: Path,
    cli: Path,
    worker: Path,
    pkg_dir: Path,
    tmp_root: Path,
    timeout: float | None,
) -> list[tuple[int, dict[str, str]]]:
    proc: subprocess.Popen[str] | None = None

    def start_worker() -> subprocess.Popen[str]:
        return subprocess.Popen(
            ["node", str(worker), str(pkg_dir)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

    def close_worker(p: subprocess.Popen[str] | None) -> None:
        if p is None:
            return
        try:
            if p.stdin:
                p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()

    results: list[tuple[int, dict[str, str]]] = []
    try:
        proc = start_worker()
        for idx, row in shard_rows:
            part = corpus_root / row["local_path"]
            work = tmp_root / str(idx)
            work.mkdir()
            py = _run_py_parity_child(part, work, timeout)
            if py.get("timeout") or py.get("harness_error"):
                results.append((idx, _combine_parity(py, {}, {})))
                continue
            rs = _run_rust_export(cli, part, work, timeout)
            if proc is None or proc.poll() is not None:
                close_worker(proc)
                proc = start_worker()
            assert proc.stdin is not None and proc.stdout is not None
            try:
                proc.stdin.write(str(part) + "\n")
                proc.stdin.flush()
                line = proc.stdout.readline()
            except OSError as exc:
                wa = {"harness_error": f"wasm worker write failed: {exc}"}
                close_worker(proc)
                proc = None
            else:
                if not line:
                    err_tail = proc.stderr.read()[-200:] if proc.stderr else ""
                    wa = {"harness_error": f"wasm worker died: {err_tail.strip()}"}
                    close_worker(proc)
                    proc = None
                else:
                    try:
                        wa = json.loads(line)
                    except json.JSONDecodeError as exc:
                        wa = {"harness_error": f"wasm worker invalid JSON: {exc}"}
            results.append((idx, _combine_parity(py, rs, wa)))
    finally:
        close_worker(proc)
    return results


def run_parity(
    rows: list[dict[str, str]],
    corpus_root: Path,
    checkout: Path,
    jobs: int,
    timeout: float | None,
) -> None:
    try:
        cli = _build_or_find_fidelity_cli(checkout)
        worker, pkg_dir = _resolve_wasm_worker(checkout)
    except RuntimeError as exc:
        detail = str(exc)[:300]
        for row in rows:
            emit({"sha256": row["sha256"], "level": "parity", "status": "error", "detail": detail})
        return

    workers = max(1, min(jobs, len(rows)))
    shards: list[list[tuple[int, dict[str, str]]]] = [[] for _ in range(workers)]
    for idx, row in enumerate(rows):
        shards[idx % workers].append((idx, row))

    indexed: dict[int, dict[str, str]] = {}
    with tempfile.TemporaryDirectory(prefix="ab-parity-") as tmp:
        tmp_root = Path(tmp)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(
                    _run_parity_shard,
                    shard,
                    corpus_root,
                    cli,
                    worker,
                    pkg_dir,
                    tmp_root,
                    timeout,
                )
                for shard in shards
                if shard
            ]
            for fut in futures:
                for idx, result in fut.result():
                    indexed[idx] = result

    for idx, row in enumerate(rows):
        result = indexed.get(idx, {"status": "error", "detail": "no-row"})
        emit({"sha256": row["sha256"], "level": "parity", **result})


# --- CLI --------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["l2-part"]:
        print(json.dumps(l2_part(Path(args[1]), Path(args[2]))))
        return 0
    if args[:1] == ["parity-part"]:
        print(json.dumps(parity_part(Path(args[1]), Path(args[2]))))
        return 0
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["run"])
    parser.add_argument("--level", action="append", choices=LEVELS, required=True)
    parser.add_argument("--sample-manifest", type=Path, required=True)
    parser.add_argument("--corpus-root", type=Path, required=True)
    parser.add_argument("--checkout", type=Path, default=Path.cwd())
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--part-timeout-s", type=float, default=300.0)
    parser.add_argument("--occ-python", default=None)
    ns = parser.parse_args(args)

    import catpart

    checkout = Path(os.path.abspath(ns.checkout))
    loaded = Path(os.path.abspath(catpart.__file__))
    if checkout not in loaded.parents:
        sys.stderr.write(f"catpart imported from {loaded}, not from {checkout}\n")
        return 2
    rows = read_sample_manifest(ns.sample_manifest)
    corpus_root = ns.corpus_root.expanduser()
    runnable = []
    for row in rows:
        if present(corpus_root, row):
            runnable.append(row)
            continue
        for level in ns.level:
            emit({"sha256": row["sha256"], "level": level, "status": "missing",
                  "detail": row["local_path"]})
    timeout = ns.part_timeout_s or None
    if "l2" in ns.level:
        run_l2(runnable, corpus_root, ns.jobs, timeout)
    if "exact" in ns.level and runnable:
        run_exact(runnable, ns.sample_manifest, corpus_root, checkout, ns.jobs,
                  ns.part_timeout_s, ns.occ_python)
    if "parity" in ns.level and runnable:
        run_parity(runnable, corpus_root, checkout, ns.jobs, timeout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
