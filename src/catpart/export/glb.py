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


def write_binary_glb(fh, vertices, faces, *, scale: float = 1.0) -> None:
    """Write a binary glTF 2.0 (GLB) to the open binary file handle ``fh``.

    ``vertices`` is a sequence of ``(x, y, z)`` float triples and ``faces``
    is a sequence of ``(a, b, c)`` 0-based vertex-index triples. Optional
    ``scale`` scales vertex positions before float32 packing and bounds
    computation.
    """
    scale_factor = float(scale)
    if not math.isfinite(scale_factor) or scale_factor <= 0.0:
        raise ValueError(f"scale must be a positive finite float, got {scale!r}")
    verts = vertices if isinstance(vertices, (list, tuple)) else list(vertices)
    tris = faces if isinstance(faces, (list, tuple)) else list(faces)

    # glTF forbids NaN and infinity: drop the triangles a damaged coordinate
    # reaches and park such a vertex on a usable one so the bounds stay true.
    bad = {i for i, v in enumerate(verts) if not all(map(math.isfinite, v))}
    if bad:
        spare = next((v for i, v in enumerate(verts) if i not in bad), None)
        tris = [t for t in tris if bad.isdisjoint(t)]
        verts = [] if spare is None else [
            spare if i in bad else v for i, v in enumerate(verts)
        ]

    gltf: dict = {
        "asset": {
            "version": "2.0",
            "generator": "cardis",
        },
        "scene": 0,
    }
    bin_data = bytearray()

    if verts:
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
        buffer_views = [
            {
                "buffer": 0,
                "byteOffset": 0,
                "byteLength": len(pos_bytes),
                "target": _TARGET_ARRAY_BUFFER,
            }
        ]
        accessors = [
            {
                "bufferView": 0,
                "componentType": _COMPONENT_TYPE_FLOAT,
                "count": len(verts),
                "type": "VEC3",
                "min": [_clean_zero(min_x), _clean_zero(min_y), _clean_zero(min_z)],
                "max": [_clean_zero(max_x), _clean_zero(max_y), _clean_zero(max_z)],
            }
        ]

        if tris:
            idx_offset = len(bin_data)
            idx_bytes = bytearray(len(tris) * 12)
            for idx, (a, b, c) in enumerate(tris):
                struct.pack_into("<III", idx_bytes, idx * 12, a, b, c)
            bin_data.extend(idx_bytes)
            buffer_views.append(
                {
                    "buffer": 0,
                    "byteOffset": idx_offset,
                    "byteLength": len(idx_bytes),
                    "target": _TARGET_ELEMENT_ARRAY_BUFFER,
                }
            )
            accessors.append(
                {
                    "bufferView": 1,
                    "componentType": _COMPONENT_TYPE_UNSIGNED_INT,
                    "count": len(tris) * 3,
                    "type": "SCALAR",
                }
            )
            primitive: dict = {
                "attributes": {"POSITION": 0},
                "indices": 1,
                "mode": _MODE_TRIANGLES,
            }
        else:
            primitive = {
                "attributes": {"POSITION": 0},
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
