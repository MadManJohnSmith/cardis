"""Binary glTF 2.0 (GLB) output (stdlib-only).

Produces a self-contained glTF 2.0 binary container:
- 12-byte GLB header (``glTF`` magic, version 2, total 4-byte-aligned length),
- JSON chunk (``JSON``, padded with ASCII spaces ``0x20`` to 4-byte alignment),
- BIN chunk (``BIN\\x00``, omitted when empty, padded with NUL bytes to 4-byte
  alignment).

Vertex coordinates are packed as IEEE 754 float32 ``VEC3`` in walk order with
exact float32 ``min``/``max`` bounds on the ``POSITION`` accessor. Triangle
indices are packed as ``UNSIGNED_INT`` (``SCALAR``) preserving decoded
counter-clockwise winding without reordering.

Zero-triangle fallbacks are handled cleanly:
- vertices-only (e.g. ``no-facet-records``): emits a ``POINTS`` primitive
  (``mode = 0``) with the ``POSITION`` accessor and no indices.
- empty mesh (e.g. ``no-surface-display``): emits a valid minimal glTF 2.0
  document with an empty scene and no BIN chunk.
"""

from __future__ import annotations

import json
import math
import struct

_GLB_MAGIC = b"glTF"
_GLB_VERSION = 2
_CHUNK_TYPE_JSON = b"JSON"
_CHUNK_TYPE_BIN = b"BIN\x00"

_COMPONENT_TYPE_FLOAT = 5126
_COMPONENT_TYPE_UNSIGNED_INT = 5125
_TARGET_ARRAY_BUFFER = 34962
_TARGET_ELEMENT_ARRAY_BUFFER = 34963
_MODE_POINTS = 0
_MODE_TRIANGLES = 4


def _clean_zero(value: float) -> float:
    return 0.0 if value == 0.0 else value


def _det3(matrix) -> float:
    """Determinant of the upper-left 3x3 block of a row-major 4x4 matrix."""
    return (
        matrix[0] * (matrix[5] * matrix[10] - matrix[6] * matrix[9])
        - matrix[1] * (matrix[4] * matrix[10] - matrix[6] * matrix[8])
        + matrix[2] * (matrix[4] * matrix[9] - matrix[5] * matrix[8])
    )


def _validate_scale(scale: float) -> float:
    scale_factor = float(scale)
    if not math.isfinite(scale_factor) or scale_factor <= 0.0:
        raise ValueError(f"scale must be a positive finite float, got {scale!r}")
    return scale_factor


def _row_major_to_col_major(matrix, *, translation_scale: float = 1.0) -> list[float]:
    """Transpose a row-major 4x4 matrix to glTF 2.0 column-major order."""
    tx = float(matrix[3]) * translation_scale
    ty = float(matrix[7]) * translation_scale
    tz = float(matrix[11]) * translation_scale
    return [
        _clean_zero(float(matrix[0])),
        _clean_zero(float(matrix[4])),
        _clean_zero(float(matrix[8])),
        _clean_zero(float(matrix[12])),
        _clean_zero(float(matrix[1])),
        _clean_zero(float(matrix[5])),
        _clean_zero(float(matrix[9])),
        _clean_zero(float(matrix[13])),
        _clean_zero(float(matrix[2])),
        _clean_zero(float(matrix[6])),
        _clean_zero(float(matrix[10])),
        _clean_zero(float(matrix[14])),
        _clean_zero(tx),
        _clean_zero(ty),
        _clean_zero(tz),
        _clean_zero(float(matrix[15])),
    ]


def _append_positions(
    verts: list | tuple,
    bin_data: bytearray,
    buffer_views: list[dict],
    accessors: list[dict],
    *,
    scale_factor: float = 1.0,
) -> int:
    """Pack float32 VEC3 positions into ``bin_data`` and return accessor index."""
    pos_offset = len(bin_data)
    pos_bytes = bytearray(len(verts) * 12)
    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")
    for idx, (x, y, z) in enumerate(verts):
        if scale_factor != 1.0:
            x *= scale_factor
            y *= scale_factor
            z *= scale_factor
        struct.pack_into("<fff", pos_bytes, idx * 12, x, y, z)
        px, py, pz = struct.unpack_from("<fff", pos_bytes, idx * 12)
        if px < min_x:
            min_x = px
        if py < min_y:
            min_y = py
        if pz < min_z:
            min_z = pz
        if px > max_x:
            max_x = px
        if py > max_y:
            max_y = py
        if pz > max_z:
            max_z = pz

    bin_data.extend(pos_bytes)
    view_idx = len(buffer_views)
    buffer_views.append(
        {
            "buffer": 0,
            "byteOffset": pos_offset,
            "byteLength": len(pos_bytes),
            "target": _TARGET_ARRAY_BUFFER,
        }
    )
    acc_idx = len(accessors)
    accessors.append(
        {
            "bufferView": view_idx,
            "componentType": _COMPONENT_TYPE_FLOAT,
            "count": len(verts),
            "type": "VEC3",
            "min": [_clean_zero(min_x), _clean_zero(min_y), _clean_zero(min_z)],
            "max": [_clean_zero(max_x), _clean_zero(max_y), _clean_zero(max_z)],
        }
    )
    return acc_idx


def _append_indices(
    tris: list | tuple,
    bin_data: bytearray,
    buffer_views: list[dict],
    accessors: list[dict],
    *,
    flip_winding: bool = False,
) -> int:
    """Pack uint32 SCALAR triangle indices into ``bin_data`` and return accessor index."""
    idx_offset = len(bin_data)
    idx_bytes = bytearray(len(tris) * 12)
    if flip_winding:
        for idx, (a, b, c) in enumerate(tris):
            struct.pack_into("<III", idx_bytes, idx * 12, a, c, b)
    else:
        for idx, (a, b, c) in enumerate(tris):
            struct.pack_into("<III", idx_bytes, idx * 12, a, b, c)
    bin_data.extend(idx_bytes)
    view_idx = len(buffer_views)
    buffer_views.append(
        {
            "buffer": 0,
            "byteOffset": idx_offset,
            "byteLength": len(idx_bytes),
            "target": _TARGET_ELEMENT_ARRAY_BUFFER,
        }
    )
    acc_idx = len(accessors)
    accessors.append(
        {
            "bufferView": view_idx,
            "componentType": _COMPONENT_TYPE_UNSIGNED_INT,
            "count": len(tris) * 3,
            "type": "SCALAR",
        }
    )
    return acc_idx


def _write_glb_container(fh, gltf: dict, bin_data: bytearray) -> None:
    """Write the 12-byte GLB header, padded JSON chunk, and optional BIN chunk."""
    json_bytes = json.dumps(
        gltf, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    json_pad = (-len(json_bytes)) % 4
    json_chunk = json_bytes + (b" " * json_pad)

    if bin_data:
        bin_pad = (-len(bin_data)) % 4
        bin_chunk = bytes(bin_data) + (b"\x00" * bin_pad)
        total_length = 12 + 8 + len(json_chunk) + 8 + len(bin_chunk)
    else:
        bin_chunk = b""
        total_length = 12 + 8 + len(json_chunk)

    fh.write(_GLB_MAGIC)
    fh.write(struct.pack("<II", _GLB_VERSION, total_length))
    fh.write(struct.pack("<I", len(json_chunk)))
    fh.write(_CHUNK_TYPE_JSON)
    fh.write(json_chunk)
    if bin_chunk:
        fh.write(struct.pack("<I", len(bin_chunk)))
        fh.write(_CHUNK_TYPE_BIN)
        fh.write(bin_chunk)


def write_binary_glb(fh, vertices, faces, *, scale: float = 1.0) -> None:
    """Write a binary glTF 2.0 (GLB) to the open binary file handle ``fh``.

    ``vertices`` is a sequence of ``(x, y, z)`` float triples and ``faces``
    is a sequence of ``(a, b, c)`` 0-based vertex-index triples. Optional
    ``scale`` scales vertex positions before float32 packing and bounds
    computation.
    """
    scale_factor = _validate_scale(scale)
    verts = vertices if isinstance(vertices, (list, tuple)) else list(vertices)
    tris = faces if isinstance(faces, (list, tuple)) else list(faces)

    gltf: dict = {
        "asset": {
            "version": "2.0",
            "generator": "cardis",
        },
        "scene": 0,
    }
    bin_data = bytearray()

    if verts:
        buffer_views: list[dict] = []
        accessors: list[dict] = []
        pos_acc = _append_positions(
            verts, bin_data, buffer_views, accessors, scale_factor=scale_factor
        )

        if tris:
            idx_acc = _append_indices(tris, bin_data, buffer_views, accessors)
            primitive: dict = {
                "attributes": {"POSITION": pos_acc},
                "indices": idx_acc,
                "mode": _MODE_TRIANGLES,
            }
        else:
            primitive = {
                "attributes": {"POSITION": pos_acc},
                "mode": _MODE_POINTS,
            }

        gltf["scenes"] = [{"nodes": [0]}]
        gltf["nodes"] = [{"mesh": 0}]
        gltf["meshes"] = [{"primitives": [primitive]}]
        gltf["buffers"] = [{"byteLength": len(bin_data)}]
        gltf["bufferViews"] = buffer_views
        gltf["accessors"] = accessors
    else:
        gltf["scenes"] = [{}]

    _write_glb_container(fh, gltf, bin_data)


def write_binary_glb_scene(
    fh, parts: dict, instances, *, scale: float = 1.0
) -> None:
    """Write an instanced multi-part binary glTF 2.0 (GLB) scene to ``fh``.

    ``parts`` maps each unique ``part_key`` to ``(part_name, vertices, faces)``.
    ``instances`` is a sequence of ``(instance_name, part_key, world_matrix)``
    where ``world_matrix`` is a 16-float row-major 4x4 transform in millimetres.
    Optional ``scale`` scales vertex positions and node translation components
    before float32 packing and bounds computation.

    Shared parts are deduplicated into one glTF mesh and accessor set (with
    triangle winding flipped when ``det3(world_matrix) < 0`` so mirrored
    instances preserve outward normals), and each placed instance is emitted as
    a glTF node with its ``name`` and column-major 4x4 ``matrix``.
    """
    scale_factor = _validate_scale(scale)
    gltf: dict = {
        "asset": {
            "version": "2.0",
            "generator": "cardis",
        },
        "scene": 0,
    }
    bin_data = bytearray()
    buffer_views: list[dict] = []
    accessors: list[dict] = []
    meshes: list[dict] = []
    nodes: list[dict] = []

    pos_accessor_by_part: dict[object, int] = {}
    mesh_index_by_key: dict[tuple[object, bool], int] = {}

    for instance_name, part_key, world_matrix in instances:
        part_name, raw_verts, raw_tris = parts[part_key]
        verts = raw_verts if isinstance(raw_verts, (list, tuple)) else list(raw_verts)
        if not verts:
            continue
        tris = raw_tris if isinstance(raw_tris, (list, tuple)) else list(raw_tris)
        flip_winding = bool(tris) and (_det3(world_matrix) < 0.0)
        mesh_cache_key = (part_key, flip_winding)

        mesh_idx = mesh_index_by_key.get(mesh_cache_key)
        if mesh_idx is None:
            pos_acc = pos_accessor_by_part.get(part_key)
            if pos_acc is None:
                pos_acc = _append_positions(
                    verts,
                    bin_data,
                    buffer_views,
                    accessors,
                    scale_factor=scale_factor,
                )
                pos_accessor_by_part[part_key] = pos_acc

            if tris:
                idx_acc = _append_indices(
                    tris,
                    bin_data,
                    buffer_views,
                    accessors,
                    flip_winding=flip_winding,
                )
                primitive: dict = {
                    "attributes": {"POSITION": pos_acc},
                    "indices": idx_acc,
                    "mode": _MODE_TRIANGLES,
                }
            else:
                primitive = {
                    "attributes": {"POSITION": pos_acc},
                    "mode": _MODE_POINTS,
                }

            mesh_idx = len(meshes)
            meshes.append({"name": str(part_name), "primitives": [primitive]})
            mesh_index_by_key[mesh_cache_key] = mesh_idx

        nodes.append(
            {
                "name": str(instance_name),
                "mesh": mesh_idx,
                "matrix": _row_major_to_col_major(
                    world_matrix, translation_scale=scale_factor
                ),
            }
        )

    if nodes:
        gltf["scenes"] = [{"nodes": list(range(len(nodes)))}]
        gltf["nodes"] = nodes
        gltf["meshes"] = meshes
        gltf["buffers"] = [{"byteLength": len(bin_data)}]
        gltf["bufferViews"] = buffer_views
        gltf["accessors"] = accessors
    else:
        gltf["scenes"] = [{}]

    _write_glb_container(fh, gltf, bin_data)
