"""Tests for multi-format ``catpart-export`` CLI support (PLY, STL, OBJ, GLB)."""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path

import pytest

from catpart.cli import main_export
from catpart.export_formats import resolve_export_format
from catpart.schema import load_schema
from catpart.schema.validate import validate
from fixtures_gen import build_fixture, build_seebody_crease_fixture

SUMMARY_SCHEMA = "export-summary-v1"


def _parse_stl(path: Path) -> tuple[bytes, list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]]]:
    raw = path.read_bytes()
    assert len(raw) >= 84
    header = raw[:80]
    (tri_count,) = struct.unpack("<I", raw[80:84])
    assert len(raw) == 84 + tri_count * 50
    tris = []
    offset = 84
    for _ in range(tri_count):
        vals = struct.unpack("<12fH", raw[offset : offset + 50])
        normal = vals[0:3]
        v0, v1, v2 = vals[3:6], vals[6:9], vals[9:12]
        assert vals[12] == 0
        tris.append((normal, v0, v1, v2))
        offset += 50
    return header, tris


def _parse_obj(path: Path) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    verts: list[tuple[float, float, float]] = []
    faces: list[tuple[int, int, int]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("v "):
            parts = line.split()
            verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
        elif line.startswith("f "):
            parts = line.split()
            faces.append((int(parts[1]), int(parts[2]), int(parts[3])))
    return verts, faces


def _parse_glb(path: Path) -> tuple[dict, bytes]:
    raw = path.read_bytes()
    assert len(raw) >= 28
    magic, version, total_len = struct.unpack("<III", raw[:12])
    assert magic == 0x46546C67
    assert version == 2
    assert total_len == len(raw)
    json_len, json_type = struct.unpack("<II", raw[12:20])
    assert json_type == 0x4E4F534A
    gltf = json.loads(raw[20 : 20 + json_len].decode("utf-8"))
    bin_off = 20 + json_len
    bin_len, bin_type = struct.unpack("<II", raw[bin_off : bin_off + 8])
    assert bin_type == 0x004E4942
    bin_data = raw[bin_off + 8 : bin_off + 8 + bin_len]
    assert len(bin_data) == bin_len
    return gltf, bin_data


def _parse_ply(path: Path) -> tuple[list[str], int, int, bool]:
    raw = path.read_bytes()
    marker = b"end_header\n"
    end = raw.index(marker) + len(marker)
    header = raw[:end].decode("ascii").splitlines()
    n_verts = int(next(line for line in header if line.startswith("element vertex")).split()[-1])
    n_faces = int(next(line for line in header if line.startswith("element face")).split()[-1])
    has_colors = "property uchar red" in header and "property uchar green" in header and "property uchar blue" in header
    body = raw[end:]
    stride = 16 if has_colors else 13
    assert len(body) == n_verts * 12 + n_faces * stride
    return header, n_verts, n_faces, has_colors


def test_resolve_export_format_precedence() -> None:
    assert resolve_export_format("glb", Path("out.stl")) == "glb"
    assert resolve_export_format("STL", None) == "stl"
    assert resolve_export_format(None, Path("model.obj")) == "obj"
    assert resolve_export_format(None, Path("model.GLB")) == "glb"
    assert resolve_export_format(None, Path("model.stl")) == "stl"
    assert resolve_export_format(None, Path("model.ply")) == "ply"
    assert resolve_export_format(None, Path("model.unknown")) == "ply"
    assert resolve_export_format(None, None) == "ply"


@pytest.mark.parametrize("fmt", ["ply", "stl", "obj", "glb"])
def test_cli_explicit_format_flag(tmp_path: Path, capsys, fmt: str) -> None:
    src = tmp_path / "box.CATPart"
    src.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    out = tmp_path / f"box_out.{fmt}"

    code = main_export([str(src), "--format", fmt, "-o", str(out)])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    summary = json.loads(captured.out)
    validate(summary, load_schema(SUMMARY_SCHEMA))
    assert summary["format"] == fmt
    assert out.exists() and out.stat().st_size > 0

    if fmt == "stl":
        _, tris = _parse_stl(out)
        assert len(tris) == summary["triangle_count"] == 12
        for normal, v0, v1, v2 in tris:
            assert all(math.isfinite(x) for x in (*normal, *v0, *v1, *v2))
    elif fmt == "obj":
        verts, faces = _parse_obj(out)
        assert len(verts) == summary["vertex_count"] == 8
        assert len(faces) == summary["triangle_count"] == 12
        assert all(1 <= idx <= len(verts) for f in faces for idx in f)
    elif fmt == "ply":
        _, n_verts, n_faces, _ = _parse_ply(out)
        assert n_verts == summary["vertex_count"] == 8
        assert n_faces == summary["triangle_count"] == 12
    elif fmt == "glb":
        gltf, _ = _parse_glb(out)
        assert gltf["asset"]["version"] == "2.0"
        assert len(gltf["meshes"]) == 1
        prim = gltf["meshes"][0]["primitives"][0]
        pos_acc = gltf["accessors"][prim["attributes"]["POSITION"]]
        idx_acc = gltf["accessors"][prim["indices"]]
        assert pos_acc["count"] == 8
        assert idx_acc["count"] == 36
        assert pos_acc["min"] == [0.0, 0.0, 0.0]
        assert pos_acc["max"] == [20.0, 100.0, 60.0]


def test_cli_infers_format_from_output_extension(tmp_path: Path, capsys) -> None:
    src = tmp_path / "box.CATPart"
    src.write_bytes(build_fixture("part", seed=7, variant="geometry"))

    for ext in ("stl", "obj", "glb"):
        out = tmp_path / f"inferred.{ext}"
        code = main_export([str(src), "-o", str(out)])
        captured = capsys.readouterr()
        assert code == 0, captured.err
        summary = json.loads(captured.out)
        validate(summary, load_schema(SUMMARY_SCHEMA))
        assert summary["format"] == ext
        assert out.exists() and out.stat().st_size > 0


def test_cli_default_fallback_preserves_legacy_ply_contract(tmp_path: Path, capsys) -> None:
    src = tmp_path / "box.CATPart"
    src.write_bytes(build_fixture("part", seed=7, variant="geometry"))

    code = main_export([str(src)])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    summary = json.loads(captured.out)
    validate(summary, load_schema(SUMMARY_SCHEMA))
    # Default legacy path keeps exact export-summary-v1 keys (no extra format divergence)
    assert "format" not in summary
    default_ply = src.with_suffix(".ply")
    assert default_ply.exists()
    header, n_verts, n_faces, has_colors = _parse_ply(default_ply)
    assert header[0] == "ply"
    assert n_verts == 8 and n_faces == 12 and not has_colors

    # Unrecognized extension without --format falls back to binary PLY
    weird_out = tmp_path / "box.meshdata"
    code2 = main_export([str(src), "-o", str(weird_out)])
    captured2 = capsys.readouterr()
    assert code2 == 0, captured2.err
    header2, n_verts2, n_faces2, _ = _parse_ply(weird_out)
    assert header2[0] == "ply"
    assert n_verts2 == 8 and n_faces2 == 12


def test_cli_default_output_suffix_matches_explicit_format(tmp_path: Path, capsys) -> None:
    src = tmp_path / "widget.CATPart"
    src.write_bytes(build_fixture("part", seed=7, variant="geometry"))

    code = main_export([str(src), "--format", "glb"])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    expected = src.with_suffix(".glb")
    assert expected.exists()
    gltf, _ = _parse_glb(expected)
    assert gltf["asset"]["version"] == "2.0"


def test_cli_preserves_native_colors_in_ply_and_glb(tmp_path: Path, capsys) -> None:
    src = tmp_path / "colored.CATPart"
    src.write_bytes(build_seebody_crease_fixture())

    ply_out = tmp_path / "colored.ply"
    code = main_export([str(src), "--format", "ply", "-o", str(ply_out)])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    _, _, n_faces, has_colors = _parse_ply(ply_out)
    assert n_faces > 0
    assert has_colors is True

    glb_out = tmp_path / "colored.glb"
    code2 = main_export([str(src), "--format", "glb", "-o", str(glb_out)])
    captured2 = capsys.readouterr()
    assert code2 == 0, captured2.err
    gltf, _ = _parse_glb(glb_out)
    prim = gltf["meshes"][0]["primitives"][0]
    assert "COLOR_0" in prim["attributes"]


def test_cli_rejects_invalid_format(tmp_path: Path) -> None:
    src = tmp_path / "box.CATPart"
    src.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    with pytest.raises(SystemExit) as excinfo:
        main_export([str(src), "--format", "step"])
    assert excinfo.value.code == 2
