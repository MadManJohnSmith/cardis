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
import math
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from catpart.cli import build_inspect_report
from catpart.geometry import build_export, e5_planar
from catpart.geometry.errors import ExportError
from catpart.geometry.export import (
    WARN_FRAMED_BREP_BODY_MESHED,
    WARN_REPEATED_VERTEX_FILTERED,
)

import fixtures_gen as fg
from test_composite_repeated_vertex import _composite_box_with_extra
from test_e5_planar import _cube_part
from test_stored_mesh import _cube_with_a_moved_plane
from test_framed_brep import (
    E5_TO_FRAMED,
    _compact,
    _encode_signed,
    _frame_record,
    _framed_cube_part,
)
from test_surface_tessellation import f64, frame, head_bytes, patch_head_bytes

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


def _bulged_bspline_part() -> bytes:
    """Degree-5 B-spline patch with an asymmetric interior z-bulge (PR #1323).

    Corner poles lie on z = 0 while interior poles bulge strongly in z so
    adaptive refinement runs multiple rounds and ``bounding_box`` max z comes
    from an interior evaluated surface point.
    """
    n_u, n_v = 4, 3
    poles_u, poles_v = 3 * n_u, 3 * n_v
    poles = []
    for i in range(poles_u):
        u_norm = i / (poles_u - 1)
        for j in range(poles_v):
            v_norm = j / (poles_v - 1)
            z = (
                18.0 * math.sin(math.pi * u_norm) * math.sin(math.pi * v_norm)
                + 3.5 * math.sin(2.0 * math.pi * u_norm) * math.sin(math.pi * v_norm)
            )
            poles.append((10.0 * i, 8.0 * j, z))
    blob = head_bytes() + b"".join(f64(*pt) for pt in poles) + bytes(152)
    return fg.build_catpart(
        header_dword=0x0000_0100,
        payload=fg.storage_property_block(b"CATPrtCont", b"CATContainer")
        + b"\x00" * 64
        + frame(blob),
        pad_before_table=0x600,
    )


def _rational_bulged_patch_part() -> bytes:
    """Subtype-4 rational B-spline patch with non-uniform weights and interior bulge."""
    poles_u, poles_v = 6, 3
    poles = []
    weights = []
    for i in range(poles_u):
        u_norm = i / (poles_u - 1)
        for j in range(poles_v):
            v_norm = j / (poles_v - 1)
            z = 12.0 * math.sin(math.pi * u_norm) * math.sin(math.pi * v_norm)
            poles.append((10.0 * i, 8.0 * j, z))
            weights.append(1.0 + 0.35 * i + 0.2 * j)
    blob = (
        patch_head_bytes(rational=True)
        + b"".join(f64(*pt) for pt in poles)
        + b"".join(f64(w) for w in weights)
        + bytes(152)
    )
    return fg.build_catpart(
        header_dword=0x0000_0100,
        payload=fg.storage_property_block(b"CATPrtCont", b"CATContainer")
        + b"\x00" * 64
        + frame(blob),
        pad_before_table=0x600,
    )


def _framed_transformed_cube_part() -> bytes:
    """Length-framed B-rep cube whose plane frames are rotated and translated in 3D."""
    e5_records = e5_planar._record_index(_cube_part())
    assert e5_records is not None

    # Rigid rotation (37 deg around Z, then 23 deg around X) + translation.
    cz, sz = math.cos(math.radians(37.0)), math.sin(math.radians(37.0))
    cx, sx = math.cos(math.radians(23.0)), math.sin(math.radians(23.0))
    tx, ty, tz = 12.5, -7.25, 4.75

    def rot(x: float, y: float, z: float) -> tuple[float, float, float]:
        x1, y1, z1 = cz * x - sz * y, sz * x + cz * y, z
        return (x1, cx * y1 - sx * z1, sx * y1 + cx * z1)

    def xform(x: float, y: float, z: float) -> tuple[float, float, float]:
        rx, ry, rz = rot(x, y, z)
        return (rx + tx, ry + ty, rz + tz)

    entries: list[tuple[int, int, list[int], bytes]] = []
    for rid, (cls, payload) in e5_records.items():
        refs, pos = e5_planar._references(payload)
        tail = payload[pos:]
        fcls = E5_TO_FRAMED[cls]

        if cls == 0xC8:  # PLANE: transform origin and u/v axes
            vals = struct.unpack("<15d", tail)
            o = xform(vals[0], vals[1], vals[2])
            u = rot(vals[3], vals[4], vals[5])
            v = rot(vals[6], vals[7], vals[8])
            limits = vals[9:13]
            framed_tail = struct.pack("<3d", *o) + b"\x40" + struct.pack("<10d", *u, *v, *limits)
        elif cls == 0x96:
            if len(tail) == 64:
                u0, v0, _sent, du, dv, t0, t1, _one = struct.unpack("<8d", tail)
                framed_tail = b"\x00\x00" + struct.pack("<6d", u0, v0, du, dv, t0, t1)
            else:
                framed_tail = b"\x00\x00" + tail
        elif cls == 0x0E:
            raw_entries = tail[1 : 1 + 12 * len(refs)] if tail[0] >= 0x80 else tail[4 : 4 + 12 * len(refs)]
            framed_tail = raw_entries
        elif cls == 0x09:
            cnt_tok = e5_planar._reference_token(tail, 0)
            assert cnt_tok is not None
            edges = cnt_tok[0]
            n_bits = 3 * edges
            bit_bytes = ((8 + n_bits + 7) // 8) - 1
            sense_val = (1 << n_bits) - 1
            framed_tail = _compact(edges) + b"\x00" + sense_val.to_bytes(bit_bytes, "little") + b"\x00\x00"
        elif cls == 0x08:
            n = len(refs)
            n_bytes = (4 + n + 7) // 8
            val = 1 | (((1 << n) - 1) << 4)
            framed_tail = val.to_bytes(n_bytes, "little") + b"\x00\x00"
        elif cls == 0x00:
            framed_tail = b"\x01\x00"
        elif cls == 0x01:
            framed_tail = b""
        elif cls == 0xFF:
            framed_tail = b"\x21"
        else:
            framed_tail = tail
        entries.append((rid, fcls, list(refs), framed_tail))

    known = {rid for rid, *_ in entries}
    needed = {r for _, _, refs, _ in entries for r in refs} - known
    for vid in sorted(needed):
        entries.append((vid, 0x15, [], b""))

    pos_of = {rid: idx + 1 for idx, (rid, *_rest) in enumerate(entries)}
    stream = bytearray()
    prev_pos = 0
    for rid, fcls, refs, framed_tail in entries:
        place = pos_of[rid]
        step = place - prev_pos
        prev_pos = place
        token_bytes = _encode_signed(step)
        if fcls in (0x15, 0x27):
            ref_bytes = b""
        elif fcls == 0x5E:
            ref_bytes = b"".join(_encode_signed(place - pos_of[r]) for r in refs)
        elif fcls == 0x18:
            ref_bytes = _encode_signed(place - pos_of[refs[0]])
        else:
            ref_bytes = _compact(len(refs)) + b"".join(_encode_signed(place - pos_of[r]) for r in refs)
        stream.extend(_frame_record(token_bytes, fcls, ref_bytes + framed_tail))

    return fg.build_catpart(
        header_dword=0x0000_0100,
        payload=fg.storage_property_block(b"CATPrtCont", b"CATContainer")
        + b"\x00" * 64
        + bytes(stream),
        pad_before_table=0x600,
    )


def _build_geometry_fixtures() -> dict[str, bytes]:
    framed_by_id = _framed_cube_part(by_position=False)
    framed_by_id_wrapped = _framed_cube_part(by_position=False, wrap_plane=True)
    framed_by_pos_wrapped = _framed_cube_part(by_position=True, wrap_plane=True)
    framed_transformed = _framed_transformed_cube_part()
    framed_truncated = framed_by_id[: len(framed_by_id) // 2]
    repeated_049 = _composite_box_with_extra(
        fg._facet_record_049((0.0, 1.0, 0.0), (5, 5, 7))
    )
    collinear_04a = _composite_box_with_extra(
        fg._facet_record(0x4A, (0.0, 1.0, 0.0), (3, 4, 5))
    )
    return {
        "framed_cube_by_id": framed_by_id,
        "framed_cube_by_id_wrapped": framed_by_id_wrapped,
        "framed_cube_by_position_wrapped": framed_by_pos_wrapped,
        "framed_cube_transformed": framed_transformed,
        "framed_cube_truncated": framed_truncated,
        # Only ``stored_mesh`` meshes it: ``e5_planar`` refuses the moved plane.
        "framed_cube_moved_plane": _cube_with_a_moved_plane(),
        "composite_repeated_0x49": repeated_049,
        "composite_collinear_0x4a": collinear_04a,
        "bspline_bulged_interior_extreme": _bulged_bspline_part(),
        "bspline_patch_rational_bulged": _rational_bulged_patch_part(),
        "bspline_no_evaluable_surface": fg.build_fixture(
            "part", seed=0, variant="geometry-surface-no-evaluable"
        ),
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
    for framed_name in (
        "framed_cube_by_id",
        "framed_cube_by_id_wrapped",
        "framed_cube_by_position_wrapped",
        "framed_cube_transformed",
        "framed_cube_moved_plane",
    ):
        framed_summary = wasm_by_name[framed_name]["summary"]
        assert framed_summary["vertex_count"] == 8
        assert framed_summary["triangle_count"] == 12
        warnings = [w["class"] for w in framed_summary["warnings"]]
        assert WARN_FRAMED_BREP_BODY_MESHED in warnings

    # PR #1323 bulged B-spline interior-extreme assertions.
    bulged_summary = wasm_by_name["bspline_bulged_interior_extreme"]["summary"]
    assert bulged_summary["surface_tessellation"]["tessellated"] == 1
    assert bulged_summary["bounding_box"]["max"][2] > 10.0
    assert bulged_summary["bounding_box"]["min"][2] == pytest.approx(0.0, abs=1e-6)

    rat_summary = wasm_by_name["bspline_patch_rational_bulged"]["summary"]
    assert rat_summary["surface_tessellation"]["tessellated"] == 1
    assert rat_summary["bounding_box"]["max"][2] > 4.0
    assert rat_summary["bounding_box"]["min"][2] == pytest.approx(0.0, abs=1e-6)

    assert not wasm_by_name["bspline_no_evaluable_surface"]["ok"]
    assert wasm_by_name["bspline_no_evaluable_surface"]["error_class"] == "no-evaluable-surface"

    rep_summary = wasm_by_name["composite_repeated_0x49"]["summary"]
    assert rep_summary["triangle_count"] == 12
    assert rep_summary["degenerate_triangle_count"] == 0
    rep_warnings = [w["class"] for w in rep_summary["warnings"]]
    assert WARN_REPEATED_VERTEX_FILTERED in rep_warnings

    collinear_summary = wasm_by_name["composite_collinear_0x4a"]["summary"]
    assert collinear_summary["degenerate_triangle_count"] == 1
    assert not wasm_by_name["framed_cube_truncated"]["ok"]
    assert wasm_by_name["framed_cube_truncated"]["error_class"] == "missing-geometry-store"


def test_shipped_wasm_inspect_keeps_the_null_keys(tmp_path: Path) -> None:
    """``decode_inspect`` has every key of the Python document, ``null`` ones too."""
    if shutil.which("node") is None:
        if _require_parity():
            pytest.fail("GEOMETRY_PARITY_REQUIRE=1 but node is not on PATH")
        return
    part = tmp_path / "part.CATPart"
    part.write_bytes(_cube_part())
    script = (
        "const {readFileSync} = await import('node:fs');"
        "const wasm = await import(process.argv[1]);"
        "wasm.initSync({module: readFileSync(process.argv[2])});"
        "const document = wasm.decode_inspect(readFileSync(process.argv[3]));"
        # JSON.stringify drops a key whose value is undefined, and keeps a null.
        "process.stdout.write(JSON.stringify(document));"
    )
    pkg = REPO_ROOT / "port" / "pkg"
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script,
         (pkg / "port.js").as_uri(), str(pkg / "port_bg.wasm"), str(part)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    expected = json.loads(json.dumps(build_inspect_report(part)))
    assert None in expected.values()
    assert json.loads(proc.stdout) == expected
