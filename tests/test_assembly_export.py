"""Corpus-free tests for structured scene-graph .CATProduct assembly export.

Covers:
- Multi-format CLI export (``cardis export`` / ``main_export``) of ``.CATProduct``
  assemblies to GLB, OBJ, STL, and PLY.
- GLB mesh deduplication (one glTF mesh/accessor set per unique ``.CATPart``),
  per-instance node names (``instance_path``), and column-major 4x4 placement
  matrices transposed from CARDIS row-major transforms.
- Single decode per unique ``.CATPart`` (``resolve_parts=False`` + in-memory cache).
- OBJ per-instance ``o``/``g`` object groups with world-transformed vertices and
  offset 1-based face indices.
- STL and PLY merged world-space triangles with outward CCW normals.
- Negative 3x3 determinant winding flip for mirrored instances across STL, OBJ,
  PLY, and GLB.
- Incomplete assemblies (missing children, undecodable placements never given
  identity transforms) and zero-geometry failure (exit 1, JSON error on stderr,
  no output file written).
- Batch directory export with mixed ``.CATPart`` and ``.CATProduct`` files
  including parallel worker execution (``-j 2``).
"""

from __future__ import annotations

import io
import json
import math
import struct
from pathlib import Path

import pytest

import catpart.export.writer as writer_mod
import catpart.fixtures_assembly as fa
from catpart.assembly.transforms import apply as apply_transform
from catpart.assembly.transforms import matmul, pose_to_matrix
from catpart.cli import main_export
from catpart.export import (
    export_mesh,
    write_ascii_obj_scene,
    write_binary_glb_scene,
)
from test_export_v1 import parse_ply
from test_mesh_writers_and_batch_cli import (
    _cross,
    _dot,
    _sub,
    parse_binary_glb,
    parse_binary_stl,
)

_RZ90 = (math.cos(math.pi / 4), 0.0, 0.0, math.sin(math.pi / 4))
_BOX_LOCAL_CENTROID = (10.0, 50.0, 30.0)


def _product(name: str, items: list, payload: bytes = b"") -> bytes:
    chain = b"".join(
        fa.encode_short_item(item) if isinstance(item, str) else item
        for item in items
    )
    pool = fa.encode_structure_pool_record(chain)
    return fa.build_catfile(
        records=fa.KIND_RECORDS["product"],
        identity_name2=name,
        payload=pool + payload,
    )


def _record(t: tuple, q: tuple = (1.0, 0.0, 0.0, 0.0), oid: int = 1) -> bytes:
    return fa.encode_129b_transform_record(t, q, object_id=oid)


def _nested_product(name: str, child: str, t: tuple) -> bytes:
    return _product(
        name,
        [
            "ASMPRODUCT",
            name,
            "_Component",
            child,
            "_InstanceName",
            f"{child}.1",
            "_Position",
            "IsRoot",
        ],
        _record(t),
    )


def _parse_grouped_obj(text: str):
    """Parse an OBJ with ``o``/``g`` groups, ``v`` lines, and 1-based ``f`` lines."""
    vertices: list[tuple[float, float, float]] = []
    groups: list[dict] = []
    current: dict | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        tag = parts[0]
        if tag == "o":
            current = {"o": parts[1], "g": None, "faces": [], "v_count": 0}
            groups.append(current)
        elif tag == "g":
            assert current is not None
            current["g"] = parts[1]
        elif tag == "v":
            assert len(parts) == 4
            vertices.append(tuple(float(x) for x in parts[1:4]))
            if current is not None:
                current["v_count"] += 1
        elif tag == "f":
            assert len(parts) == 4
            assert current is not None
            current["faces"].append(tuple(int(i) for i in parts[1:4]))
    return vertices, groups


def _apply_col_major(col_m: list[float], pt: tuple[float, float, float]):
    x, y, z = pt
    return (
        col_m[0] * x + col_m[4] * y + col_m[8] * z + col_m[12],
        col_m[1] * x + col_m[5] * y + col_m[9] * z + col_m[13],
        col_m[2] * x + col_m[6] * y + col_m[10] * z + col_m[14],
    )


def _extract_glb_mesh(gltf: dict, bin_chunk: bytes, mesh_idx: int):
    prim = gltf["meshes"][mesh_idx]["primitives"][0]
    pos_acc = gltf["accessors"][prim["attributes"]["POSITION"]]
    pos_bv = gltf["bufferViews"][pos_acc["bufferView"]]
    verts = [
        struct.unpack_from("<fff", bin_chunk, pos_bv["byteOffset"] + i * 12)
        for i in range(pos_acc["count"])
    ]
    idx_acc = gltf["accessors"][prim["indices"]]
    idx_bv = gltf["bufferViews"][idx_acc["bufferView"]]
    tris = [
        struct.unpack_from("<III", bin_chunk, idx_bv["byteOffset"] + i * 12)
        for i in range(idx_acc["count"] // 3)
    ]
    return verts, tris


def _assert_box_outward_normals(verts, tris, centroid) -> None:
    assert len(tris) == 12
    for a, b, c in tris:
        v0, v1, v2 = verts[a], verts[b], verts[c]
        normal = _cross(_sub(v1, v0), _sub(v2, v0))
        face_center = tuple((v0[i] + v1[i] + v2[i]) / 3.0 for i in range(3))
        assert _dot(normal, _sub(face_center, centroid)) > 0.0


# --- multi-format canonical assembly CLI export ----------------------------


def test_canonical_assembly_export_all_formats(tmp_path: Path, capsys) -> None:
    fixture = fa.fixture_assembly_canonical()
    fa.write_to_directory(fixture, tmp_path)
    product = tmp_path / fixture.product_filename

    # 3 distinct parts (Base, Arm, Bolt), each is the 8-vert / 12-tri synthetic box
    # GLB
    glb_out = tmp_path / "canonical.glb"
    assert main_export([str(product), "-o", str(glb_out)]) == 0
    glb_summary = json.loads(capsys.readouterr().out)
    assert glb_summary["format"] == "glb"
    assert glb_summary["output_path"] == str(glb_out)
    assert glb_summary["kind"] == "assembly"
    assert glb_summary["vertex_count"] == 24
    assert glb_summary["triangle_count"] == 36
    assert glb_summary["exported_instance_count"] == 3
    assert glb_summary["skipped_instance_count"] == 0
    assert glb_summary["unique_part_count"] == 3
    assert glb_summary["unresolved_reference_count"] == 0
    glb_core = {
        k: v for k, v in glb_summary.items() if k not in ("format", "output_path")
    }

    gltf, bin_chunk = parse_binary_glb(glb_out.read_bytes())
    assert bin_chunk is not None
    assert len(gltf["meshes"]) == 3
    assert len(gltf["nodes"]) == 3
    assert gltf["scenes"] == [{"nodes": [0, 1, 2]}]
    nodes_by_name = {node["name"]: node for node in gltf["nodes"]}
    assert set(nodes_by_name) == {"Base.1", "Arm.1", "Bolt.1"}

    expected_arm_row = pose_to_matrix([10.0, 20.0, 30.0, *_RZ90])
    expected_arm_col = [
        expected_arm_row[0], expected_arm_row[4], expected_arm_row[8], expected_arm_row[12],
        expected_arm_row[1], expected_arm_row[5], expected_arm_row[9], expected_arm_row[13],
        expected_arm_row[2], expected_arm_row[6], expected_arm_row[10], expected_arm_row[14],
        expected_arm_row[3], expected_arm_row[7], expected_arm_row[11], expected_arm_row[15],
    ]
    assert nodes_by_name["Arm.1"]["matrix"] == pytest.approx(expected_arm_col)

    # OBJ
    obj_out = tmp_path / "canonical.obj"
    assert main_export([str(product), "--format", "obj", "-o", str(obj_out)]) == 0
    obj_summary = json.loads(capsys.readouterr().out)
    assert obj_summary["format"] == "obj"
    assert obj_summary["output_path"] == str(obj_out)
    assert {
        k: v for k, v in obj_summary.items() if k not in ("format", "output_path")
    } == glb_core
    obj_verts, obj_groups = _parse_grouped_obj(obj_out.read_text(encoding="ascii"))
    assert len(obj_verts) == 24
    assert [g["o"] for g in obj_groups] == sorted(["Base.1", "Arm.1", "Bolt.1"])
    assert all(g["o"] == g["g"] for g in obj_groups)
    assert all(len(g["faces"]) == 12 for g in obj_groups)
    arm_group = next(g for g in obj_groups if g["o"] == "Arm.1")
    arm_centroid = apply_transform(expected_arm_row, _BOX_LOCAL_CENTROID)
    _assert_box_outward_normals(
        obj_verts,
        [(a - 1, b - 1, c - 1) for a, b, c in arm_group["faces"]],
        arm_centroid,
    )

    # STL
    stl_out = tmp_path / "canonical.stl"
    assert main_export([str(product), "--format", "stl", "-o", str(stl_out)]) == 0
    stl_summary = json.loads(capsys.readouterr().out)
    assert stl_summary["format"] == "stl"
    assert stl_summary["output_path"] == str(stl_out)
    assert {
        k: v for k, v in stl_summary.items() if k not in ("format", "output_path")
    } == glb_core
    _, tri_count, stl_tris = parse_binary_stl(stl_out.read_bytes())
    assert tri_count == 36
    for normal, _v0, _v1, _v2 in stl_tris:
        assert math.isclose(math.sqrt(_dot(normal, normal)), 1.0, rel_tol=1e-5)

    # PLY
    ply_out = tmp_path / "canonical.ply"
    assert main_export([str(product), "--format", "ply", "-o", str(ply_out)]) == 0
    ply_summary = json.loads(capsys.readouterr().out)
    assert ply_summary["format"] == "ply"
    assert ply_summary["output_path"] == str(ply_out)
    assert {
        k: v for k, v in ply_summary.items() if k not in ("format", "output_path")
    } == glb_core
    _, ply_verts, ply_faces, _ = parse_ply(ply_out)
    assert len(ply_verts) == 24
    assert len(ply_faces) == 36
    for a, b, c in ply_faces:
        assert 0 <= a < 24 and 0 <= b < 24 and 0 <= c < 24


# --- GLB deduplication, nested hierarchy, and single-decode caching --------


def test_glb_deduplicates_repeated_part_and_decodes_once(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    product_bytes = _product(
        "Twice",
        [
            "ASMPRODUCT",
            "Twice",
            "_Component",
            "Widget",
            "_InstanceName",
            "Widget.1",
            "_Position",
            "_Component",
            "Widget",
            "_InstanceName",
            "Widget.2",
            "_Position",
            "IsRoot",
        ],
        _record((0.0, 0.0, 0.0), oid=1) + _record((50.0, 0.0, 0.0), oid=2),
    )
    product_path = tmp_path / "Twice.CATProduct"
    product_path.write_bytes(product_bytes)
    (tmp_path / "Widget.CATPart").write_bytes(fa.generate_synthetic_part("Widget"))

    decode_calls = 0
    orig_export_data = writer_mod._export_data

    def counting_export_data(data):
        nonlocal decode_calls
        decode_calls += 1
        return orig_export_data(data)

    monkeypatch.setattr(writer_mod, "_export_data", counting_export_data)

    glb_out = tmp_path / "twice.glb"
    assert main_export([str(product_path), "-o", str(glb_out)]) == 0
    summary = json.loads(capsys.readouterr().out)

    # Decoded only once even though Widget is instanced twice!
    assert decode_calls == 1
    assert summary["unique_part_count"] == 1
    assert summary["exported_instance_count"] == 2
    assert summary["vertex_count"] == 16
    assert summary["triangle_count"] == 24

    gltf, bin_chunk = parse_binary_glb(glb_out.read_bytes())
    assert bin_chunk is not None
    assert len(gltf["meshes"]) == 1
    assert len(gltf["nodes"]) == 2
    assert [n["name"] for n in gltf["nodes"]] == ["Widget.1", "Widget.2"]
    assert gltf["nodes"][0]["mesh"] == 0
    assert gltf["nodes"][1]["mesh"] == 0
    # Second instance translated +50 along X (index 12 in column-major 4x4)
    assert gltf["nodes"][0]["matrix"][12:15] == pytest.approx([0.0, 0.0, 0.0])
    assert gltf["nodes"][1]["matrix"][12:15] == pytest.approx([50.0, 0.0, 0.0])


def test_nested_subassembly_composes_world_transform_in_glb_and_obj(
    tmp_path: Path, capsys
) -> None:
    t_root = (1.0, 2.0, 3.0)
    t_sub = (10.0, 20.0, 30.0)
    (tmp_path / "Sub.CATProduct").write_bytes(_nested_product("Sub", "Widget", t_sub))
    (tmp_path / "Widget.CATPart").write_bytes(fa.generate_synthetic_part("Widget"))
    root_path = tmp_path / "Root.CATProduct"
    root_path.write_bytes(_nested_product("Root", "Sub", t_root))

    expected_world = matmul(
        pose_to_matrix([*t_root, 1, 0, 0, 0]),
        pose_to_matrix([*t_sub, 1, 0, 0, 0]),
    )

    glb_out = tmp_path / "nested.glb"
    assert main_export([str(root_path), "-o", str(glb_out)]) == 0
    capsys.readouterr()
    gltf, _ = parse_binary_glb(glb_out.read_bytes())
    assert len(gltf["nodes"]) == 1
    assert gltf["nodes"][0]["name"] == "Sub.1/Widget.1"
    assert gltf["nodes"][0]["matrix"][12:15] == pytest.approx([11.0, 22.0, 33.0])

    obj_out = tmp_path / "nested.obj"
    assert main_export([str(root_path), "-o", str(obj_out)]) == 0
    capsys.readouterr()
    obj_verts, obj_groups = _parse_grouped_obj(obj_out.read_text(encoding="ascii"))
    assert [g["o"] for g in obj_groups] == ["Sub.1/Widget.1"]
    assert [g["g"] for g in obj_groups] == ["Sub.1/Widget.1"]
    expected_centroid = apply_transform(expected_world, _BOX_LOCAL_CENTROID)
    _assert_box_outward_normals(
        obj_verts,
        [(a - 1, b - 1, c - 1) for a, b, c in obj_groups[0]["faces"]],
        expected_centroid,
    )


# --- mirrored instances (negative 3x3 determinant) -------------------------


def test_mirrored_instance_flips_winding_in_all_formats(
    tmp_path: Path, monkeypatch
) -> None:
    """A negative-determinant transform preserves outward normals in STL/OBJ/PLY/GLB."""
    product_path = tmp_path / "Mirror.CATProduct"
    product_path.write_bytes(_nested_product("Mirror", "Widget", (0.0, 0.0, 0.0)))
    (tmp_path / "Widget.CATPart").write_bytes(fa.generate_synthetic_part("Widget"))

    # Reflection across X (det = -1) plus translation (100, 0, 0)
    mirror_row_major = [
        -1.0, 0.0, 0.0, 100.0,
        0.0, 1.0, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        0.0, 0.0, 0.0, 1.0,
    ]
    orig_flatten = writer_mod.flatten

    def mirrored_flatten(graph):
        leaves = orig_flatten(graph)
        for leaf in leaves:
            leaf["world_transform"] = list(mirror_row_major)
        return leaves

    monkeypatch.setattr(writer_mod, "flatten", mirrored_flatten)
    mirrored_centroid = apply_transform(mirror_row_major, _BOX_LOCAL_CENTROID)
    assert mirrored_centroid == pytest.approx((90.0, 50.0, 30.0))

    # STL
    stl_out = tmp_path / "mirror.stl"
    export_mesh(product_path, stl_out, fmt="stl")
    _, tri_count, stl_tris = parse_binary_stl(stl_out.read_bytes())
    assert tri_count == 12
    for normal, v0, v1, v2 in stl_tris:
        face_center = tuple((v0[i] + v1[i] + v2[i]) / 3.0 for i in range(3))
        assert _dot(normal, _sub(face_center, mirrored_centroid)) > 0.0

    # OBJ
    obj_out = tmp_path / "mirror.obj"
    export_mesh(product_path, obj_out, fmt="obj")
    obj_verts, obj_groups = _parse_grouped_obj(obj_out.read_text(encoding="ascii"))
    _assert_box_outward_normals(
        obj_verts,
        [(a - 1, b - 1, c - 1) for a, b, c in obj_groups[0]["faces"]],
        mirrored_centroid,
    )

    # PLY
    ply_out = tmp_path / "mirror.ply"
    export_mesh(product_path, ply_out, fmt="ply")
    _, ply_verts, ply_faces, _ = parse_ply(ply_out)
    _assert_box_outward_normals(ply_verts, ply_faces, mirrored_centroid)

    # GLB
    glb_out = tmp_path / "mirror.glb"
    export_mesh(product_path, glb_out, fmt="glb")
    gltf, bin_chunk = parse_binary_glb(glb_out.read_bytes())
    assert bin_chunk is not None
    node = gltf["nodes"][0]
    local_verts, glb_tris = _extract_glb_mesh(gltf, bin_chunk, node["mesh"])
    world_verts = [_apply_col_major(node["matrix"], v) for v in local_verts]
    _assert_box_outward_normals(world_verts, glb_tris, mirrored_centroid)


# --- incomplete assemblies and zero-geometry failure -----------------------


def test_incomplete_assembly_skips_missing_and_undecodable_without_identity(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    # Product references ValidPart, Ghost (missing), and UnplacedPart (will have None transform)
    product_bytes = _product(
        "Partial",
        [
            "ASMPRODUCT",
            "Partial",
            "_Component",
            "ValidPart",
            "_InstanceName",
            "ValidPart.1",
            "_Position",
            "_Component",
            "Ghost",
            "_InstanceName",
            "Ghost.1",
            "_Position",
            "_Component",
            "UnplacedPart",
            "_InstanceName",
            "UnplacedPart.1",
            "_Position",
            "IsRoot",
        ],
        _record((10.0, 0.0, 0.0), oid=1)
        + _record((20.0, 0.0, 0.0), oid=2)
        + _record((30.0, 0.0, 0.0), oid=3),
    )
    product_path = tmp_path / "Partial.CATProduct"
    product_path.write_bytes(product_bytes)
    (tmp_path / "ValidPart.CATPart").write_bytes(fa.generate_synthetic_part("ValidPart"))
    (tmp_path / "UnplacedPart.CATPart").write_bytes(fa.generate_synthetic_part("UnplacedPart"))

    orig_flatten = writer_mod.flatten

    def flatten_with_undecodable(graph):
        leaves = orig_flatten(graph)
        for leaf in leaves:
            if leaf["part_name"] == "UnplacedPart":
                leaf["world_transform"] = None
        return leaves

    monkeypatch.setattr(writer_mod, "flatten", flatten_with_undecodable)

    glb_out = tmp_path / "partial.glb"
    code = main_export([str(product_path), "-o", str(glb_out)])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    summary = json.loads(captured.out)

    assert summary["exported_instance_count"] == 1
    assert summary["skipped_instance_count"] == 1
    assert summary["unique_part_count"] == 1
    assert summary["unresolved_reference_count"] >= 1
    assert summary["vertex_count"] == 8
    assert summary["triangle_count"] == 12

    gltf, _ = parse_binary_glb(glb_out.read_bytes())
    assert [n["name"] for n in gltf["nodes"]] == ["ValidPart.1"]


def test_zero_geometry_assembly_exits_1_and_writes_no_file(
    tmp_path: Path, capsys
) -> None:
    product_path = tmp_path / "Empty.CATProduct"
    product_path.write_bytes(_nested_product("Empty", "MissingPart", (0.0, 0.0, 0.0)))
    out_glb = tmp_path / "empty.glb"

    code = main_export([str(product_path), "-o", str(out_glb)])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    err = json.loads(captured.err.strip())
    assert err["error_class"] == "empty-assembly"
    assert "no resolvable placed geometry" in err["detail"]
    assert not out_glb.exists()


# --- batch directory export with mixed parts and assemblies ----------------


def test_batch_directory_export_mixed_parts_and_assemblies_parallel(
    tmp_path: Path, capsys
) -> None:
    cad_dir = tmp_path / "cad"
    cad_dir.mkdir()
    fixture = fa.fixture_assembly_canonical()
    fa.write_to_directory(fixture, cad_dir)
    out_dir = tmp_path / "out"

    code = main_export(
        [str(cad_dir), "--format", "glb", "--output-dir", str(out_dir), "-j", "2"]
    )
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.err == ""

    records = json.loads(captured.out)
    # 3 CATPart files + 1 CATProduct file = 4 exported files
    assert len(records) == 4
    by_name = {Path(r["path"]).name: r for r in records}
    assert fixture.product_filename in by_name
    prod_rec = by_name[fixture.product_filename]
    assert prod_rec["kind"] == "assembly"
    assert prod_rec["exported_instance_count"] == 3
    assert prod_rec["unique_part_count"] == 3
    assert Path(prod_rec["output_path"]).is_file()

    # Single-part records keep export-summary-v1 fields (no "kind": "assembly")
    part_rec = by_name["Base.CATPart"]
    assert "kind" not in part_rec
    assert part_rec["vertex_count"] == 8
    assert part_rec["triangle_count"] == 12


# --- unit tests for scene writers edge cases -------------------------------


def test_scene_writers_empty_and_sanitized_names() -> None:
    buf_glb = io.BytesIO()
    write_binary_glb_scene(buf_glb, {}, [])
    gltf, bin_chunk = parse_binary_glb(buf_glb.getvalue())
    assert gltf["asset"]["version"] == "2.0"
    assert gltf["scenes"] == [{}]
    assert bin_chunk is None

    buf_obj = io.BytesIO()
    write_ascii_obj_scene(
        buf_obj,
        [
            ("Sub A/Part 1", [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)], [(0, 1, 2)]),
            ("   ", [(2.0, 0.0, 0.0), (3.0, 0.0, 0.0), (2.0, 1.0, 0.0)], [(0, 1, 2)]),
        ],
    )
    verts, groups = _parse_grouped_obj(buf_obj.getvalue().decode("ascii"))
    assert len(verts) == 6
    assert [g["o"] for g in groups] == ["Sub_A/Part_1", "mesh_2"]
    assert [g["g"] for g in groups] == ["Sub_A/Part_1", "mesh_2"]
    assert groups[0]["faces"] == [(1, 2, 3)]
    assert groups[1]["faces"] == [(4, 5, 6)]


def test_assembly_export_unit_and_scale_metadata_and_geometry(
    tmp_path: Path, capsys
) -> None:
    fixture = fa.fixture_assembly_canonical()
    fa.write_to_directory(fixture, tmp_path)
    product_path = tmp_path / fixture.product_filename

    out_glb_mm = tmp_path / "asm_mm.glb"
    assert main_export([str(product_path), "-o", str(out_glb_mm)]) == 0
    rec_mm = json.loads(capsys.readouterr().out)
    assert "export_unit" not in rec_mm
    assert "scale_factor" not in rec_mm
    gltf_mm, _ = parse_binary_glb(out_glb_mm.read_bytes())

    out_glb_m = tmp_path / "asm_m.glb"
    assert main_export([str(product_path), "-o", str(out_glb_m), "--unit", "m"]) == 0
    rec_m = json.loads(capsys.readouterr().out)
    assert rec_m["export_unit"] == "m"
    assert rec_m["scale_factor"] == pytest.approx(0.001)
    gltf_m, _ = parse_binary_glb(out_glb_m.read_bytes())
    for acc_mm, acc_m in zip(gltf_mm["accessors"], gltf_m["accessors"], strict=True):
        if acc_mm["type"] == "VEC3":
            assert acc_m["min"] == pytest.approx(
                [c * 0.001 for c in acc_mm["min"]], rel=1e-5, abs=1e-6
            )
            assert acc_m["max"] == pytest.approx(
                [c * 0.001 for c in acc_mm["max"]], rel=1e-5, abs=1e-6
            )
    for node_mm, node_m in zip(gltf_mm["nodes"], gltf_m["nodes"], strict=True):
        assert node_m["matrix"][:12] == pytest.approx(node_mm["matrix"][:12], abs=1e-6)
        assert node_m["matrix"][12:15] == pytest.approx(
            [c * 0.001 for c in node_mm["matrix"][12:15]], rel=1e-5, abs=1e-6
        )

    out_stl_mm = tmp_path / "asm_mm.stl"
    assert main_export([str(product_path), "-o", str(out_stl_mm)]) == 0
    capsys.readouterr()
    _, _, tris_mm = parse_binary_stl(out_stl_mm.read_bytes())

    out_stl_scaled = tmp_path / "asm_scaled.stl"
    assert (
        main_export([str(product_path), "-o", str(out_stl_scaled), "--scale", "0.1"])
        == 0
    )
    rec_stl = json.loads(capsys.readouterr().out)
    assert rec_stl["export_unit"] == "custom"
    assert rec_stl["scale_factor"] == pytest.approx(0.1)
    _, _, tris_scaled = parse_binary_stl(out_stl_scaled.read_bytes())
    for (_, *verts_mm), (_, *verts_s) in zip(tris_mm, tris_scaled, strict=True):
        for p_mm, p_s in zip(verts_mm, verts_s, strict=True):
            assert list(p_s) == pytest.approx(
                [c * 0.1 for c in p_mm], rel=1e-5, abs=1e-6
            )

