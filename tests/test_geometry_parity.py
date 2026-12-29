"""Corpus-free Python <-> Native Rust <-> Shipped WASM geometry parity tests.

Modeled on ``tests/test_product_parity.py``: uses only script-generated
synthetic fixtures (ADR-0003) from ``tests/test_framed_brep.py`` and
``tests/test_composite_repeated_vertex.py`` to compare:

- Python reference (``catpart.geometry.export._export_data`` / ``build_export``)
- Native Rust (``fidelity-cli export``)
- Shipped WASM (``scripts/wasm_parity_worker.mjs`` loading ``site/viewer/pkg``)

In the Python-only CI ``tests`` job (no Rust toolchain), native Rust parity
skips cleanly unless ``GEOMETRY_PARITY_REQUIRE=1`` is set (as in the CI
``port`` job and ``scripts/check.sh``).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from catpart.geometry import build_export
from catpart.geometry.errors import ExportError
from catpart.geometry.export import (
    WARN_FRAMED_BREP_BODY_MESHED,
    WARN_REPEATED_VERTEX_FILTERED,
)

import fixtures_gen as fg
from test_composite_repeated_vertex import _composite_box_with_extra
from test_framed_brep import _framed_cube_part

REPO_ROOT = Path(__file__).resolve().parents[1]
PORT_DIR = REPO_ROOT / "port"
TOOLCHAIN_FILE = PORT_DIR / "rust-toolchain.toml"
WORKER = REPO_ROOT / "scripts" / "wasm_parity_worker.mjs"

sys.path.insert(0, str(REPO_ROOT / "scripts"))
from wasm_parity import compare, python_row  # noqa: E402


def _require_parity() -> bool:
    return os.environ.get("GEOMETRY_PARITY_REQUIRE") == "1"


def _pinned_channel() -> str | None:
    if not TOOLCHAIN_FILE.is_file():
        return None
    for line in TOOLCHAIN_FILE.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("channel"):
            _, _, value = stripped.partition("=")
            return value.strip().strip('"')
    return None


def _rust_unavailable() -> str | None:
    if shutil.which("cargo") is None:
        return "cargo is not on PATH"
    pinned = _pinned_channel()
    rustup = shutil.which("rustup")
    if rustup is None or pinned is None:
        return None
    proc = subprocess.run([rustup, "toolchain", "list"], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return f"rustup toolchain list failed: {proc.stderr.strip()}"
    installed = {line.split()[0].split("-")[0] for line in proc.stdout.splitlines() if line.strip()}
    if pinned not in installed:
        return f"pinned Rust toolchain {pinned} is not installed"
    return None


def _find_or_build_fidelity_cli() -> tuple[Path | None, str | None]:
    for profile in ("debug", "release"):
        candidate = PORT_DIR / "target" / profile / "fidelity-cli"
        if candidate.is_file():
            return candidate, None

    reason = _rust_unavailable()
    if reason is not None:
        return None, reason

    proc = subprocess.run(
        ["cargo", "build", "--locked", "--bin", "fidelity-cli"],
        cwd=PORT_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return None, f"cargo build --locked --bin fidelity-cli failed:\n{proc.stderr}"

    candidate = PORT_DIR / "target" / "debug" / "fidelity-cli"
    if not candidate.is_file():
        return None, f"fidelity-cli binary not found at {candidate} after build"
    return candidate, None


def _build_geometry_fixtures() -> dict[str, bytes]:
    framed_by_id = _framed_cube_part(by_position=False)
    framed_by_pos_wrapped = _framed_cube_part(by_position=True, wrap_plane=True)
    framed_truncated = framed_by_id[: len(framed_by_id) // 2]
    repeated_049 = _composite_box_with_extra(
        fg._facet_record_049((0.0, 1.0, 0.0), (5, 5, 7))
    )
    collinear_04a = _composite_box_with_extra(
        fg._facet_record(0x4A, (0.0, 1.0, 0.0), (3, 4, 5))
    )
    return {
        "framed_cube_by_id": framed_by_id,
        "framed_cube_by_position_wrapped": framed_by_pos_wrapped,
        "framed_cube_truncated": framed_truncated,
        "composite_repeated_0x49": repeated_049,
        "composite_collinear_0x4a": collinear_04a,
    }


def _run_native_rust(cli: Path, part: Path, ply_out: Path) -> dict[str, Any]:
    proc = subprocess.run(
        [str(cli), "export", str(part), str(ply_out)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0:
        return {
            "ok": True,
            "summary": json.loads(proc.stdout),
            "ply_bytes": ply_out.read_bytes(),
        }
    if proc.returncode == 1:
        err = json.loads(proc.stderr.strip().splitlines()[-1])
        return {"ok": False, "error_class": err["error_class"]}
    raise AssertionError(
        f"fidelity-cli exited {proc.returncode} on {part.name}:\n"
        f"stdout: {proc.stdout}\nstderr: {proc.stderr}"
    )


def _run_python_build(part: Path, ply_out: Path) -> dict[str, Any]:
    try:
        summary = build_export(part, ply_out)
    except ExportError as exc:
        return {"ok": False, "error_class": exc.error_class}
    return {
        "ok": True,
        "summary": json.loads(json.dumps(summary)),
        "ply_bytes": ply_out.read_bytes(),
    }


def test_shipped_wasm_pkg_copies_are_byte_identical() -> None:
    pkg_a = (REPO_ROOT / "port" / "pkg" / "port_bg.wasm").read_bytes()
    pkg_b = (REPO_ROOT / "site" / "viewer" / "pkg" / "port_bg.wasm").read_bytes()
    assert pkg_a == pkg_b, "port/pkg/port_bg.wasm and site/viewer/pkg/port_bg.wasm diverged"


def test_python_native_rust_geometry_parity(tmp_path: Path) -> None:
    fixtures = _build_geometry_fixtures()
    py_results: dict[str, tuple[Path, dict[str, Any]]] = {}
    for name in sorted(fixtures):
        part = tmp_path / f"{name}.CATPart"
        part.write_bytes(fixtures[name])
        py_results[name] = (part, _run_python_build(part, tmp_path / f"{name}.py.ply"))

    cli, reason = _find_or_build_fidelity_cli()
    if cli is None:
        if _require_parity():
            pytest.fail(f"GEOMETRY_PARITY_REQUIRE=1 but native Rust unavailable: {reason}")
        return

    mismatches: dict[str, str] = {}
    for name, (part, py) in py_results.items():
        rs = _run_native_rust(cli, part, tmp_path / f"{name}.rs.ply")

        if py["ok"] != rs["ok"]:
            mismatches[name] = f"outcome-mismatch: py={py['ok']} rs={rs['ok']}"
        elif not py["ok"]:
            if py["error_class"] != rs["error_class"]:
                mismatches[name] = (
                    f"error-class-mismatch: py={py['error_class']} rs={rs['error_class']}"
                )
        else:
            if py["summary"] != rs["summary"]:
                mismatches[name] = f"summary-mismatch: py={py['summary']} rs={rs['summary']}"
            elif py["ply_bytes"] != rs["ply_bytes"]:
                mismatches[name] = "ply-bytes-mismatch"

    assert not mismatches, f"Python vs Native Rust geometry mismatches: {mismatches}"


def test_python_shipped_wasm_geometry_parity(tmp_path: Path) -> None:
    if shutil.which("node") is None:
        if _require_parity():
            pytest.fail("GEOMETRY_PARITY_REQUIRE=1 but node is not on PATH")
        return

    fixtures = _build_geometry_fixtures()
    paths: list[Path] = []
    for name in sorted(fixtures):
        path = tmp_path / f"{name}.CATPart"
        path.write_bytes(fixtures[name])
        paths.append(path)

    proc = subprocess.run(
        ["node", str(WORKER)],
        input="\n".join(str(p) for p in paths) + "\n",
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"wasm_parity_worker.mjs failed:\n{proc.stderr}"

    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    assert len(lines) == len(paths)

    wasm_by_name: dict[str, dict[str, Any]] = {}
    mismatches: dict[str, tuple[str, Any, Any]] = {}
    for path, line in zip(paths, lines, strict=True):
        py = python_row(path)
        wa = json.loads(line)
        wasm_by_name[path.stem] = wa
        outcome = compare(py, wa)
        if outcome != "match":
            mismatches[path.stem] = (outcome, py, wa)

    assert not mismatches, (
        f"Python vs Shipped WASM geometry mismatches: {json.dumps(mismatches, indent=2)}"
    )

    # Explicit acceptance assertions on shipped WASM output for PR #1452 decoders.
    for framed_name in ("framed_cube_by_id", "framed_cube_by_position_wrapped"):
        framed_summary = wasm_by_name[framed_name]["summary"]
        assert framed_summary["vertex_count"] == 8
        assert framed_summary["triangle_count"] == 12
        warnings = [w["class"] for w in framed_summary["warnings"]]
        assert WARN_FRAMED_BREP_BODY_MESHED in warnings

    rep_summary = wasm_by_name["composite_repeated_0x49"]["summary"]
    assert rep_summary["triangle_count"] == 12
    assert rep_summary["degenerate_triangle_count"] == 0
    rep_warnings = [w["class"] for w in rep_summary["warnings"]]
    assert WARN_REPEATED_VERTEX_FILTERED in rep_warnings

    collinear_summary = wasm_by_name["composite_collinear_0x4a"]["summary"]
    assert collinear_summary["degenerate_triangle_count"] == 1
    assert not wasm_by_name["framed_cube_truncated"]["ok"]
    assert wasm_by_name["framed_cube_truncated"]["error_class"] == "missing-geometry-store"
