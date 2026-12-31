"""Unit and CLI tests for stdlib mesh writers (STL, OBJ, GLB) and batch CLIs.

Covers:
- Binary STL writer: 80-byte non-'solid ' header, triangle count, 50-byte
  records, CCW outward normals, vertex coordinates, and zero-triangle empty STL.
- ASCII OBJ writer: ``v`` coordinates and 1-based ``f`` indices preserving CCW
  winding, plus vertices-only fallback.
- Binary glTF 2.0 (GLB) writer: 12-byte magic/version/length header, 4-byte
  chunk alignment, JSON accessor bounds and BIN buffer parse-back, vertices-only
  ``POINTS`` primitive, and empty-mesh fallback.
- ``catpart-export`` single-file backward compatibility, ``--format`` and
  ``-o`` suffix inference, ``--output-dir`` creation, collision safety, usage
  error exit code 2, and batch partial-failure continuation (exit code 1).
- ``catpart-inspect`` single-file backward compatibility and multi-file batch
  mode with partial-failure continuation.
"""

from __future__ import annotations

import io
import json
import math
import struct
from pathlib import Path

import pytest

from catpart.cli import main_export, main_inspect
from catpart.export import (
    SUPPORTED_FORMATS,
    export_mesh,
    resolve_export_format,
    write_ascii_obj,
    write_binary_glb,
    write_binary_stl,
)
from catpart.fixtures_assembly import (
    fixture_assembly_canonical,
    write_to_directory as write_assembly_to_directory,
)
from catpart.schema import load_schema
from catpart.schema.validate import validate
from fixtures_gen import build_fixture


# --- parse-back helpers (stdlib-only) --------------------------------------


def parse_binary_stl(raw: bytes):
    assert len(raw) >= 84
    header = raw[:80]
    assert not header.startswith(b"solid ")
    (tri_count,) = struct.unpack("<I", raw[80:84])
    assert len(raw) == 84 + 50 * tri_count
    triangles = []
    offset = 84
    for _ in range(tri_count):
        vals = struct.unpack("<12fH", raw[offset : offset + 50])
        normal = vals[0:3]
        v0 = vals[3:6]
        v1 = vals[6:9]
        v2 = vals[9:12]
        attr = vals[12]
        assert attr == 0
        triangles.append((normal, v0, v1, v2))
        offset += 50
    return header, tri_count, triangles


def parse_ascii_obj(text: str):
    vertices = []
    faces = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if parts[0] == "v":
            assert len(parts) == 4
            vertices.append(tuple(float(v) for v in parts[1:4]))
        elif parts[0] == "f":
            assert len(parts) == 4
            faces.append(tuple(int(i) for i in parts[1:4]))
    return vertices, faces


def parse_binary_glb(raw: bytes):
    assert len(raw) >= 20
    assert len(raw) % 4 == 0
    magic = raw[0:4]
    version, total_length = struct.unpack("<II", raw[4:12])
    assert magic == b"glTF"
    assert version == 2
    assert total_length == len(raw)

    json_len, json_type = struct.unpack("<I4s", raw[12:20])
    assert json_type == b"JSON"
    assert json_len % 4 == 0
    json_end = 20 + json_len
    gltf = json.loads(raw[20:json_end].decode("utf-8"))

    bin_chunk = None
    if json_end < len(raw):
        bin_len, bin_type = struct.unpack("<I4s", raw[json_end : json_end + 8])
        assert bin_type == b"BIN\x00"
        assert bin_len % 4 == 0
        bin_start = json_end + 8
        assert bin_start + bin_len == len(raw)
        bin_chunk = raw[bin_start : bin_start + bin_len]
    return gltf, bin_chunk


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


# --- format resolution unit tests ------------------------------------------


def test_resolve_export_format() -> None:
    assert SUPPORTED_FORMATS == ("ply", "stl", "obj", "glb")
    assert resolve_export_format(None, None) == "ply"
    assert resolve_export_format(None, Path("mesh")) == "ply"
    assert resolve_export_format(None, Path("mesh.ply")) == "ply"
    assert resolve_export_format(None, Path("mesh.STL")) == "stl"
    assert resolve_export_format(None, Path("mesh.obj")) == "obj"
    assert resolve_export_format(None, Path("mesh.glb")) == "glb"
    for bad_name, bad_suffix in (
        ("mesh.unknown", ".unknown"),
        ("mesh.gltf", ".gltf"),
        ("mesh.STEP", ".STEP"),
    ):
        with pytest.raises(ValueError) as excinfo:
            resolve_export_format(None, Path(bad_name))
        msg = str(excinfo.value)
        assert bad_suffix in msg
        for fmt in SUPPORTED_FORMATS:
            assert fmt in msg
        assert "--format" in msg
    assert resolve_export_format("glb", Path("mesh.stl")) == "glb"
    with pytest.raises(ValueError, match="unsupported export format"):
        resolve_export_format("step", Path("mesh.step"))


# --- mesh writer unit tests (including vertices-only & empty) --------------


def test_stl_writer_vertices_only_and_empty() -> None:
    buf_pts = io.BytesIO()
    write_binary_stl(buf_pts, [(1.0, 2.0, 3.0), (4.0, 5.0, 6.0)], [])
    _, tri_count, tris = parse_binary_stl(buf_pts.getvalue())
    assert tri_count == 0
    assert tris == []

    buf_empty = io.BytesIO()
    write_binary_stl(buf_empty, [], [])
    assert len(buf_empty.getvalue()) == 84


def test_obj_writer_vertices_only_and_empty() -> None:
    buf_pts = io.BytesIO()
    write_ascii_obj(buf_pts, [(1.5, -2.25, 3.0), (0.0, 0.0, 10.0)], [])
    verts, faces = parse_ascii_obj(buf_pts.getvalue().decode("ascii"))
    assert verts == [(1.5, -2.25, 3.0), (0.0, 0.0, 10.0)]
    assert faces == []

    buf_empty = io.BytesIO()
    write_ascii_obj(buf_empty, [], [])
    verts, faces = parse_ascii_obj(buf_empty.getvalue().decode("ascii"))
    assert verts == [] and faces == []


def test_glb_writer_vertices_only_and_empty() -> None:
    # Vertices-only -> POINTS primitive (mode 0)
    buf_pts = io.BytesIO()
    write_binary_glb(buf_pts, [(1.0, 2.0, 3.0), (4.0, -5.0, 6.0)], [])
    gltf, bin_chunk = parse_binary_glb(buf_pts.getvalue())
    assert gltf["asset"]["version"] == "2.0"
    prim = gltf["meshes"][0]["primitives"][0]
    assert prim["mode"] == 0
    assert "indices" not in prim
    pos_acc = gltf["accessors"][0]
    assert pos_acc["count"] == 2
    assert pos_acc["min"] == [1.0, -5.0, 3.0]
    assert pos_acc["max"] == [4.0, 2.0, 6.0]
    assert bin_chunk is not None and len(bin_chunk) == 24

    # Empty mesh -> minimal glTF 2.0 with empty scene and no BIN chunk
    buf_empty = io.BytesIO()
    write_binary_glb(buf_empty, [], [])
    gltf_empty, bin_empty = parse_binary_glb(buf_empty.getvalue())
    assert gltf_empty["asset"]["version"] == "2.0"
    assert gltf_empty["scenes"] == [{}]
    assert bin_empty is None


# --- single-file multi-format export through catpart-export ----------------


def test_single_file_export_stl_obj_glb_by_suffix(tmp_path: Path, capsys) -> None:
    part = tmp_path / "box.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    schema = load_schema("export-summary-v1")

    # Baseline default PLY (schema-v1 + format/output_path metadata)
    assert main_export([str(part)]) == 0
    ply_summary = json.loads(capsys.readouterr().out)
    validate(ply_summary, schema)
    ply_out = part.with_suffix(".ply")
    assert ply_out.is_file()
    assert ply_summary["format"] == "ply"
    assert ply_summary["output_path"] == str(ply_out)
    ply_core = {k: v for k, v in ply_summary.items() if k not in ("format", "output_path")}

    # STL inferred from -o suffix
    stl_out = tmp_path / "out.stl"
    assert main_export([str(part), "-o", str(stl_out)]) == 0
    stl_summary = json.loads(capsys.readouterr().out)
    validate(stl_summary, schema)
    assert stl_summary["format"] == "stl"
    assert stl_summary["output_path"] == str(stl_out)
    assert {k: v for k, v in stl_summary.items() if k not in ("format", "output_path")} == ply_core
    _, tri_count, stl_tris = parse_binary_stl(stl_out.read_bytes())
    assert tri_count == 12
    # Check CCW outward normals on the 20x100x60 box (centroid = (10, 50, 30))
    centroid = (10.0, 50.0, 30.0)
    for normal, v0, v1, v2 in stl_tris:
        assert math.isclose(math.sqrt(_dot(normal, normal)), 1.0, rel_tol=1e-5)
        face_center = (
            (v0[0] + v1[0] + v2[0]) / 3.0,
            (v0[1] + v1[1] + v2[1]) / 3.0,
            (v0[2] + v1[2] + v2[2]) / 3.0,
        )
        assert _dot(normal, _sub(face_center, centroid)) > 0.0

    # OBJ inferred from -o suffix
    obj_out = tmp_path / "out.obj"
    assert main_export([str(part), "-o", str(obj_out)]) == 0
    obj_summary = json.loads(capsys.readouterr().out)
    validate(obj_summary, schema)
    assert obj_summary["format"] == "obj"
    assert obj_summary["output_path"] == str(obj_out)
    assert {k: v for k, v in obj_summary.items() if k not in ("format", "output_path")} == ply_core
    obj_verts, obj_faces = parse_ascii_obj(obj_out.read_text(encoding="ascii"))
    assert len(obj_verts) == 8
    assert len(obj_faces) == 12
    for a, b, c in obj_faces:
        assert 1 <= a <= 8 and 1 <= b <= 8 and 1 <= c <= 8
        normal = _cross(
            _sub(obj_verts[b - 1], obj_verts[a - 1]),
            _sub(obj_verts[c - 1], obj_verts[a - 1]),
        )
        face_center = tuple(
            (obj_verts[a - 1][i] + obj_verts[b - 1][i] + obj_verts[c - 1][i]) / 3.0
            for i in range(3)
        )
        assert _dot(normal, _sub(face_center, centroid)) > 0.0

    # GLB inferred from -o suffix
    glb_out = tmp_path / "out.glb"
    assert main_export([str(part), "-o", str(glb_out)]) == 0
    glb_summary = json.loads(capsys.readouterr().out)
    validate(glb_summary, schema)
    assert glb_summary["format"] == "glb"
    assert glb_summary["output_path"] == str(glb_out)
    assert {k: v for k, v in glb_summary.items() if k not in ("format", "output_path")} == ply_core
    gltf, bin_chunk = parse_binary_glb(glb_out.read_bytes())
    assert gltf["asset"]["version"] == "2.0"
    assert gltf["meshes"][0]["primitives"][0]["mode"] == 4
    pos_acc = gltf["accessors"][0]
    idx_acc = gltf["accessors"][1]
    assert pos_acc["count"] == 8
    assert pos_acc["min"] == [0.0, 0.0, 0.0]
    assert pos_acc["max"] == [20.0, 100.0, 60.0]
    assert idx_acc["count"] == 36
    assert bin_chunk is not None
    # Verify decoded GLB vertices and triangle winding
    glb_verts = [struct.unpack_from("<fff", bin_chunk, i * 12) for i in range(8)]
    idx_offset = gltf["bufferViews"][1]["byteOffset"]
    glb_faces = [
        struct.unpack_from("<III", bin_chunk, idx_offset + i * 12) for i in range(12)
    ]
    for a, b, c in glb_faces:
        normal = _cross(_sub(glb_verts[b], glb_verts[a]), _sub(glb_verts[c], glb_verts[a]))
        face_center = tuple(
            (glb_verts[a][i] + glb_verts[b][i] + glb_verts[c][i]) / 3.0 for i in range(3)
        )
        assert _dot(normal, _sub(face_center, centroid)) > 0.0


def test_single_file_explicit_format_flag_sets_default_suffix(
    tmp_path: Path, capsys
) -> None:
    part = tmp_path / "bracket.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    assert main_export([str(part), "--format", "glb"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    glb_path = part.with_suffix(".glb")
    assert glb_path.is_file()
    summary = json.loads(captured.out)
    assert summary["format"] == "glb"
    assert summary["output_path"] == str(glb_path)
    gltf, _ = parse_binary_glb(glb_path.read_bytes())
    assert gltf["accessors"][0]["count"] == 8


@pytest.mark.parametrize("bad_name", ["out.gltf", "out.step"])
def test_single_file_export_rejects_unsupported_suffix_without_writing(
    tmp_path: Path, capsys, bad_name: str
) -> None:
    part = tmp_path / "sample.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    out = tmp_path / bad_name

    with pytest.raises(SystemExit) as excinfo:
        main_export([str(part), "-o", str(out)])
    assert excinfo.value.code == 2
    assert not out.exists()
    captured = capsys.readouterr()
    assert captured.out == ""
    assert Path(bad_name).suffix in captured.err
    for fmt in SUPPORTED_FORMATS:
        assert fmt in captured.err
    assert "--format" in captured.err


def test_single_file_export_warns_on_format_suffix_mismatch(
    tmp_path: Path, capsys
) -> None:
    part = tmp_path / "sample.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    out = tmp_path / "mesh.ply"
    schema = load_schema("export-summary-v1")

    code = main_export([str(part), "--format", "stl", "-o", str(out)])
    captured = capsys.readouterr()
    assert code == 0
    assert "warning:" in captured.err
    assert "stl" in captured.err
    assert ".ply" in captured.err

    summary = json.loads(captured.out)
    validate(summary, schema)
    assert summary["format"] == "stl"
    assert summary["output_path"] == str(out)
    _, tri_count, _ = parse_binary_stl(out.read_bytes())
    assert tri_count == 12


def test_single_file_export_extensionless_output_defaults_to_ply(
    tmp_path: Path, capsys
) -> None:
    part = tmp_path / "sample.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    out = tmp_path / "mesh_no_ext"

    code = main_export([str(part), "-o", str(out)])
    captured = capsys.readouterr()
    assert code == 0
    assert captured.err == ""
    assert out.is_file()
    assert out.read_bytes().startswith(b"ply\n")
    summary = json.loads(captured.out)
    assert summary["format"] == "ply"
    assert summary["output_path"] == str(out)


def test_export_mesh_atomic_leaves_no_file_on_decode_error(tmp_path: Path) -> None:
    bad = tmp_path / "bad.CATPart"
    bad.write_bytes(build_fixture("part", seed=1))
    out = tmp_path / "bad.stl"
    with pytest.raises(Exception) as excinfo:
        export_mesh(bad, out, fmt="stl")
    assert excinfo.value.error_class == "missing-geometry-store"
    assert not out.exists()


# --- multi-file batch catpart-export ---------------------------------------


def test_batch_export_multiple_files_to_output_dir(tmp_path: Path, capsys) -> None:
    part_a = tmp_path / "a.CATPart"
    part_b = tmp_path / "b.CATPart"
    part_a.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    part_b.write_bytes(build_fixture("part", seed=8, variant="geometry-open-shell"))
    out_dir = tmp_path / "nested" / "out"
    assert not out_dir.exists()

    code = main_export([str(part_a), str(part_b), "--format", "stl", "--output-dir", str(out_dir)])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.err == ""
    assert out_dir.is_dir()

    out_a = out_dir / "a.stl"
    out_b = out_dir / "b.stl"
    assert out_a.is_file()
    assert out_b.is_file()
    assert parse_binary_stl(out_a.read_bytes())[1] == 12
    assert parse_binary_stl(out_b.read_bytes())[1] == 10

    records = json.loads(captured.out)
    assert isinstance(records, list)
    assert len(records) == 2
    assert records[0]["path"] == str(part_a)
    assert records[0]["output_path"] == str(out_a)
    assert records[0]["format"] == "stl"
    assert records[0]["triangle_count"] == 12
    assert records[1]["path"] == str(part_b)
    assert records[1]["output_path"] == str(out_b)
    assert records[1]["triangle_count"] == 10
    schema = load_schema("export-summary-v1")
    for rec in records:
        validate(rec, schema)


def test_batch_export_rejects_output_flag_with_multiple_inputs(
    tmp_path: Path, capsys
) -> None:
    part_a = tmp_path / "a.CATPart"
    part_b = tmp_path / "b.CATPart"
    part_a.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    part_b.write_bytes(build_fixture("part", seed=8, variant="geometry"))

    with pytest.raises(SystemExit) as excinfo:
        main_export([str(part_a), str(part_b), "-o", str(tmp_path / "out.stl")])
    assert excinfo.value.code == 2
    assert "-o/--output" in capsys.readouterr().err


def test_batch_export_rejects_output_and_output_dir_together(
    tmp_path: Path, capsys
) -> None:
    part = tmp_path / "a.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    with pytest.raises(SystemExit) as excinfo:
        main_export([str(part), "-o", str(tmp_path / "a.stl"), "--output-dir", str(tmp_path / "out")])
    assert excinfo.value.code == 2
    assert "--output-dir" in capsys.readouterr().err


def test_batch_export_rejects_stem_collision_without_overwriting(
    tmp_path: Path, capsys
) -> None:
    dir1 = tmp_path / "dir1"
    dir2 = tmp_path / "dir2"
    dir1.mkdir()
    dir2.mkdir()
    p1 = dir1 / "part.CATPart"
    p2 = dir2 / "part.CATPart"
    p1.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    p2.write_bytes(build_fixture("part", seed=8, variant="geometry"))
    out_dir = tmp_path / "out"

    with pytest.raises(SystemExit) as excinfo:
        main_export([str(p1), str(p2), "--format", "obj", "--output-dir", str(out_dir)])
    assert excinfo.value.code == 2
    assert "collision" in capsys.readouterr().err
    assert not out_dir.exists()


def test_batch_export_partial_failure_continues_and_exits_1(
    tmp_path: Path, capsys
) -> None:
    good_a = tmp_path / "a.CATPart"
    bad = tmp_path / "bad.CATPart"
    good_b = tmp_path / "b.CATPart"
    good_a.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    bad.write_bytes(build_fixture("part", seed=1))  # no CATStdCont store
    good_b.write_bytes(build_fixture("part", seed=9, variant="geometry"))
    out_dir = tmp_path / "out"

    code = main_export(
        [str(good_a), str(bad), str(good_b), "--format", "obj", "--output-dir", str(out_dir)]
    )
    captured = capsys.readouterr()
    assert code == 1
    assert (out_dir / "a.obj").is_file()
    assert not (out_dir / "bad.obj").exists()
    assert (out_dir / "b.obj").is_file()

    records = json.loads(captured.out)
    assert [r["path"] for r in records] == [str(good_a), str(good_b)]

    err_lines = [json.loads(line) for line in captured.err.strip().splitlines()]
    assert len(err_lines) == 1
    assert err_lines[0]["path"] == str(bad)
    assert err_lines[0]["error_class"] == "missing-geometry-store"
    assert err_lines[0]["detail"]


def test_batch_export_mixed_assembly_directory_skips_catproduct_and_exits_0(
    tmp_path: Path, capsys
) -> None:
    fixture = fixture_assembly_canonical()
    asm_dir = tmp_path / "canonical_assembly"
    asm_dir.mkdir()
    write_assembly_to_directory(fixture, asm_dir)
    out_dir = tmp_path / "out"

    code = main_export([str(asm_dir), "--output-dir", str(out_dir)])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert "skipped 1 .CATProduct" in captured.err
    assert "cardis assembly" in captured.err

    records = json.loads(captured.out)
    assert isinstance(records, list)
    assert len(records) == 3
    assert [Path(r["path"]).name for r in records] == [
        "Arm.CATPart",
        "Base.CATPart",
        "Bolt.CATPart",
    ]
    schema = load_schema("export-summary-v1")
    for rec in records:
        validate(rec, schema)
        assert Path(rec["output_path"]).is_file()
    assert not (out_dir / "CanonicalAssembly.ply").exists()


def test_batch_export_same_stem_catpart_and_catproduct_avoids_collision(
    tmp_path: Path, capsys
) -> None:
    fixture = fixture_assembly_canonical()
    asm_dir = tmp_path / "same_stem"
    asm_dir.mkdir()
    product_path = asm_dir / fixture.product_filename
    product_path.write_bytes(fixture.product_bytes)
    part_path = asm_dir / "CanonicalAssembly.CATPart"
    part_path.write_bytes(fixture.part_files["Base.CATPart"])

    code = main_export([str(asm_dir)])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert "skipped 1 .CATProduct" in captured.err

    records = json.loads(captured.out)
    assert isinstance(records, list)
    assert len(records) == 1
    assert records[0]["path"] == str(part_path)
    assert part_path.with_suffix(".ply").is_file()
    validate(records[0], load_schema("export-summary-v1"))


def test_batch_export_product_only_directory_exits_1_with_guidance(
    tmp_path: Path, capsys
) -> None:
    fixture = fixture_assembly_canonical()
    product_dir = tmp_path / "product_only"
    product_dir.mkdir()
    (product_dir / fixture.product_filename).write_bytes(fixture.product_bytes)

    code = main_export([str(product_dir)])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""

    error = json.loads(captured.err)
    assert error["error_class"] == "no-input-files"
    detail = error["detail"]
    assert ".CATProduct" in detail
    assert "skipped 1" in detail.lower()
    assert "cardis assembly" in detail
    assert ".CATPart" in detail


def test_explicit_catproduct_single_file_and_batch_emit_plain_language_guidance(
    tmp_path: Path, capsys
) -> None:
    fixture = fixture_assembly_canonical()
    asm_dir = tmp_path / "explicit"
    asm_dir.mkdir()
    write_assembly_to_directory(fixture, asm_dir)
    product_path = asm_dir / fixture.product_filename
    part_path = asm_dir / "Base.CATPart"

    jargon_tokens = ("G1 N1", "204/1,377", "stage-3a")

    # Single-file explicit .CATProduct argument
    code_single = main_export([str(product_path)])
    captured_single = capsys.readouterr()
    assert code_single == 1
    assert captured_single.out == ""
    assert not product_path.with_suffix(".ply").exists()
    single_err = json.loads(captured_single.err)
    assert single_err["error_class"] == "unsupported-product-file"
    assert "cardis assembly" in single_err["detail"]
    assert ".CATPart" in single_err["detail"]
    for token in jargon_tokens:
        assert token not in single_err["detail"]

    # Batch mode explicit .CATProduct alongside a valid .CATPart
    out_dir = tmp_path / "batch_out"
    code_batch = main_export(
        [str(part_path), str(product_path), "--output-dir", str(out_dir)]
    )
    captured_batch = capsys.readouterr()
    assert code_batch == 1
    records = json.loads(captured_batch.out)
    assert [r["path"] for r in records] == [str(part_path)]
    assert (out_dir / "Base.ply").is_file()
    assert not (out_dir / "CanonicalAssembly.ply").exists()

    batch_errs = [json.loads(line) for line in captured_batch.err.strip().splitlines()]
    assert len(batch_errs) == 1
    assert batch_errs[0]["path"] == str(product_path)
    assert batch_errs[0]["error_class"] == "unsupported-product-file"
    assert "cardis assembly" in batch_errs[0]["detail"]
    assert ".CATPart" in batch_errs[0]["detail"]
    for token in jargon_tokens:
        assert token not in batch_errs[0]["detail"]


# --- multi-file batch catpart-inspect --------------------------------------


def test_batch_inspect_multiple_files_success(
    build_catpart, tmp_path: Path, capsys
) -> None:
    part_a = tmp_path / "a.CATPart"
    part_b = tmp_path / "b.CATPart"
    part_a.write_bytes(build_catpart())
    part_b.write_bytes(build_catpart(with_marker=False))

    code = main_inspect([str(part_a), str(part_b)])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.err == ""

    records = json.loads(captured.out)
    assert isinstance(records, list)
    assert len(records) == 2
    assert records[0]["path"] == str(part_a)
    assert records[0]["detected_version"] == "V5R21SP0HF0"
    assert records[1]["path"] == str(part_b)
    assert records[1]["detected_version"] == "unknown"
    schema = load_schema("v1")
    for rec in records:
        validate(rec, schema)


def test_batch_inspect_partial_failure_continues_and_exits_1(
    build_catpart, tmp_path: Path, capsys
) -> None:
    part_a = tmp_path / "a.CATPart"
    missing = tmp_path / "absent.CATPart"
    part_b = tmp_path / "b.CATPart"
    part_a.write_bytes(build_catpart())
    part_b.write_bytes(build_catpart())

    code = main_inspect([str(part_a), str(missing), str(part_b)])
    captured = capsys.readouterr()
    assert code == 1
    assert "absent.CATPart" in captured.err
    assert "catpart-inspect: error:" in captured.err

    records = json.loads(captured.out)
    assert [r["path"] for r in records] == [str(part_a), str(part_b)]


# --- CLI --unit and --scale export tests -----------------------------------


def test_cli_export_unit_meters_scales_glb_and_stl_and_reports_metadata(
    tmp_path: Path, capsys
) -> None:
    part = tmp_path / "cube.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))

    # Default export (raw mm; omits optional export_unit/scale_factor for parity)
    out_mm = tmp_path / "cube_mm.stl"
    assert main_export([str(part), "-o", str(out_mm)]) == 0
    rec_mm = json.loads(capsys.readouterr().out)
    assert "export_unit" not in rec_mm
    assert "scale_factor" not in rec_mm
    _, _, tris_mm = parse_binary_stl(out_mm.read_bytes())

    # Explicit --unit mm records metadata with scale_factor 1.0
    out_explicit_mm = tmp_path / "cube_explicit_mm.stl"
    assert main_export([str(part), "-o", str(out_explicit_mm), "--unit", "mm"]) == 0
    rec_explicit_mm = json.loads(capsys.readouterr().out)
    assert rec_explicit_mm["export_unit"] == "mm"
    assert rec_explicit_mm["scale_factor"] == 1.0
    validate(rec_explicit_mm, load_schema("export-summary-v1"))

    # Meter export (--unit m -> scale 0.001)
    out_m = tmp_path / "cube_m.stl"
    assert main_export([str(part), "-o", str(out_m), "--unit", "m"]) == 0
    rec_m = json.loads(capsys.readouterr().out)
    assert rec_m["export_unit"] == "m"
    assert rec_m["scale_factor"] == pytest.approx(0.001)
    validate(rec_m, load_schema("export-summary-v1"))
    _, _, tris_m = parse_binary_stl(out_m.read_bytes())
    for (_, *verts_mm), (_, *verts_m) in zip(tris_mm, tris_m, strict=True):
        for p_mm, p_m in zip(verts_mm, verts_m, strict=True):
            assert list(p_m) == pytest.approx([c * 0.001 for c in p_mm], rel=1e-5, abs=1e-6)

    # GLB export in inches (--unit in)
    out_glb = tmp_path / "cube_in.glb"
    assert main_export([str(part), "-o", str(out_glb), "--unit", "in"]) == 0
    rec_glb = json.loads(capsys.readouterr().out)
    assert rec_glb["export_unit"] == "in"
    assert rec_glb["scale_factor"] == pytest.approx(1.0 / 25.4)
    gltf, _ = parse_binary_glb(out_glb.read_bytes())
    pos_acc = gltf["accessors"][0]
    bbox_max_mm = rec_mm["bounding_box"]["max"]
    assert pos_acc["max"] == pytest.approx([c / 25.4 for c in bbox_max_mm], rel=1e-5, abs=1e-5)


def test_cli_export_custom_scale_and_batch_forwarding(tmp_path: Path, capsys) -> None:
    part_a = tmp_path / "a.CATPart"
    part_b = tmp_path / "b.CATPart"
    part_a.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    part_b.write_bytes(build_fixture("part", seed=8, variant="geometry"))
    out_dir = tmp_path / "scaled_out"

    code = main_export(
        [
            str(part_a),
            str(part_b),
            "--format",
            "obj",
            "--output-dir",
            str(out_dir),
            "--scale",
            "0.1",
        ]
    )
    captured = capsys.readouterr()
    assert code == 0, captured.err
    records = json.loads(captured.out)
    assert len(records) == 2
    for rec in records:
        assert rec["export_unit"] == "custom"
        assert rec["scale_factor"] == pytest.approx(0.1)
        validate(rec, load_schema("export-summary-v1"))


def test_cli_export_rejects_unit_and_scale_together_and_non_positive_scale(
    tmp_path: Path, capsys
) -> None:
    part = tmp_path / "a.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))

    with pytest.raises(SystemExit) as exc_both:
        main_export([str(part), "--unit", "m", "--scale", "0.001"])
    assert exc_both.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err

    with pytest.raises(SystemExit) as exc_zero:
        main_export([str(part), "--scale", "0"])
    assert exc_zero.value.code == 2
    assert "positive" in capsys.readouterr().err

    with pytest.raises(SystemExit) as exc_neg:
        main_export([str(part), "--scale", "-2.5"])
    assert exc_neg.value.code == 2
    assert "positive" in capsys.readouterr().err
