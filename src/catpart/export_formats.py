"""Multi-format 3D mesh writers for ``catpart-export`` (PLY, STL, OBJ, GLB).

Stdlib-only, deterministic serializers over the decoded vertex/triangle/face
geometry produced by :func:`catpart.geometry.export.export_mesh_with_faces`.
Keeping format serialization outside ``src/catpart/geometry/`` keeps the
decode pipeline untouched while letting the CLI emit STL, OBJ, PLY (with
optional native face colors), and binary glTF 2.0 (GLB).
"""

from __future__ import annotations

import json
import math
import mmap
import struct
from pathlib import Path
from typing import BinaryIO

from catpart.geometry.errors import ExportError
from catpart.geometry.export import export_mesh_with_faces

SUPPORTED_FORMATS = ("ply", "stl", "obj", "glb")
_EXT_TO_FORMAT = {
    ".ply": "ply",
    ".stl": "stl",
    ".obj": "obj",
    ".glb": "glb",
}


def resolve_export_format(fmt: str | None, out_path: Path | None) -> str:
    """Resolve the target export format from ``--format`` or ``-o`` suffix.

    Explicit ``fmt`` takes precedence; otherwise a recognized ``out_path``
    extension (``.ply``, ``.stl``, ``.obj``, ``.glb``) is inferred; if neither
    is given or recognized, falls back to ``"ply"``.
    """
    if fmt is not None:
        normalized = fmt.strip().lower()
        if normalized not in SUPPORTED_FORMATS:
            raise ValueError(
                f"unsupported export format {fmt!r}; expected one of {', '.join(SUPPORTED_FORMATS)}"
            )
        return normalized
    if out_path is not None:
        inferred = _EXT_TO_FORMAT.get(out_path.suffix.lower())
        if inferred is not None:
            return inferred
    return "ply"


def _tri_normal(
    v0: tuple[float, float, float],
    v1: tuple[float, float, float],
    v2: tuple[float, float, float],
) -> tuple[float, float, float]:
    ux, uy, uz = v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]
    vx, vy, vz = v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]
    nx = uy * vz - uz * vy
    ny = uz * vx - ux * vz
    nz = ux * vy - uy * vx
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length > 1e-12:
        return (nx / length, ny / length, nz / length)
    return (0.0, 0.0, 0.0)


def _srgb_byte_to_linear(value: int) -> float:
    c = max(0, min(255, int(value))) / 255.0
    if c <= 0.04045:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


def _fmt_obj_float(v: float) -> str:
    if not math.isfinite(v):
        return "0"
    text = f"{v:.7g}"
    return "0" if text == "-0" else text


def _triangle_colors_from_groups(triangles, groups) -> list[tuple[int, int, int]] | None:
    """Build per-triangle RGB colors from ``FaceGroup``s when native colors exist."""
    if not groups or not triangles:
        return None
    if not any(getattr(g, "rgb", None) is not None for g in groups):
        return None
    tri_rgb: dict[tuple[int, int, int], tuple[int, int, int]] = {}
    for g in groups:
        rgb = getattr(g, "rgb", None)
        if rgb is None:
            continue
        color = (int(rgb[0]), int(rgb[1]), int(rgb[2]))
        for tri in g.triangles:
            tri_rgb[(int(tri[0]), int(tri[1]), int(tri[2]))] = color
    if not tri_rgb:
        return None
    default_rgb = (210, 210, 255)
    return [
        tri_rgb.get((int(a), int(b), int(c)), default_rgb)
        for a, b, c in triangles
    ]


def write_binary_stl(fh: BinaryIO, vertices, triangles) -> None:
    """Write a binary little-endian STL mesh."""
    header = b"CARDIS mesh export".ljust(80, b"\x00")
    fh.write(header)
    fh.write(struct.pack("<I", len(triangles)))
    for a, b, c in triangles:
        v0 = vertices[a]
        v1 = vertices[b]
        v2 = vertices[c]
        nx, ny, nz = _tri_normal(v0, v1, v2)
        fh.write(
            struct.pack(
                "<12fH",
                nx, ny, nz,
                v0[0], v0[1], v0[2],
                v1[0], v1[1], v1[2],
                v2[0], v2[1], v2[2],
                0,
            )
        )


def write_obj(
    fh: BinaryIO,
    vertices,
    triangles,
    *,
    object_name: str = "part",
) -> None:
    """Write a plain-text Wavefront OBJ mesh."""
    safe_name = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in object_name).strip("_") or "part"
    lines = ["# CARDIS mesh export\n", f"o {safe_name}\n"]
    for x, y, z in vertices:
        lines.append(f"v {_fmt_obj_float(x)} {_fmt_obj_float(y)} {_fmt_obj_float(z)}\n")
    for a, b, c in triangles:
        lines.append(f"f {a + 1} {b + 1} {c + 1}\n")
    fh.write("".join(lines).encode("utf-8"))


def write_binary_ply(
    fh: BinaryIO,
    vertices,
    triangles,
    *,
    tri_colors: list[tuple[int, int, int]] | None = None,
) -> None:
    """Write a binary little-endian PLY mesh, optionally with per-face RGB."""
    use_colors = bool(tri_colors is not None and len(tri_colors) == len(triangles))
    header_lines = [
        "ply",
        "format binary_little_endian 1.0",
        "comment catpart-export: CATStdCont nested-store geometry (G1/G2/G3 decode model, catpart-parser #32)",
        f"element vertex {len(vertices)}",
        "property float x",
        "property float y",
        "property float z",
        f"element face {len(triangles)}",
        "property list uchar int vertex_indices",
    ]
    if use_colors:
        header_lines.extend(["property uchar red", "property uchar green", "property uchar blue"])
    header_lines.append("end_header\n")
    fh.write("\n".join(header_lines).encode("ascii"))

    for x, y, z in vertices:
        fh.write(struct.pack("<fff", x, y, z))
    if use_colors:
        for (a, b, c), (r, g, bl) in zip(triangles, tri_colors):
            fh.write(struct.pack("<BiiiBBB", 3, a, b, c, r, g, bl))
    else:
        for a, b, c in triangles:
            fh.write(struct.pack("<Biii", 3, a, b, c))


def write_glb(
    fh: BinaryIO,
    vertices,
    triangles,
    *,
    tri_colors: list[tuple[int, int, int]] | None = None,
    name: str = "part",
) -> None:
    """Write a binary glTF 2.0 (``.glb``) mesh with normals and optional native colors."""
    safe_name = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in name).strip("_") or "part"
    use_colors = bool(tri_colors is not None and len(tri_colors) == len(triangles) and len(triangles) > 0)

    pos_buf = bytearray()
    norm_buf = bytearray()
    col_buf = bytearray()
    idx_buf = bytearray()

    min_xyz = [math.inf, math.inf, math.inf]
    max_xyz = [-math.inf, -math.inf, -math.inf]

    def _track_bounds(x: float, y: float, z: float) -> None:
        if x < min_xyz[0]:
            min_xyz[0] = x
        if y < min_xyz[1]:
            min_xyz[1] = y
        if z < min_xyz[2]:
            min_xyz[2] = z
        if x > max_xyz[0]:
            max_xyz[0] = x
        if y > max_xyz[1]:
            max_xyz[1] = y
        if z > max_xyz[2]:
            max_xyz[2] = z

    if use_colors:
        v_count = len(triangles) * 3
        for t_idx, ((a, b, c), (r, g, bl)) in enumerate(zip(triangles, tri_colors)):
            v0, v1, v2 = vertices[a], vertices[b], vertices[c]
            nx, ny, nz = _tri_normal(v0, v1, v2)
            lr, lg, lb = _srgb_byte_to_linear(r), _srgb_byte_to_linear(g), _srgb_byte_to_linear(bl)
            for vx, vy, vz in (v0, v1, v2):
                _track_bounds(vx, vy, vz)
                pos_buf += struct.pack("<fff", vx, vy, vz)
                norm_buf += struct.pack("<fff", nx, ny, nz)
                col_buf += struct.pack("<fff", lr, lg, lb)
            base = t_idx * 3
            idx_buf += struct.pack("<III", base, base + 1, base + 2)
        idx_count = v_count
    else:
        v_count = len(vertices)
        accum = [[0.0, 0.0, 0.0] for _ in range(v_count)]
        for a, b, c in triangles:
            v0, v1, v2 = vertices[a], vertices[b], vertices[c]
            ux, uy, uz = v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2]
            vx, vy, vz = v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2]
            nx = uy * vz - uz * vy
            ny = uz * vx - ux * vz
            nz = ux * vy - uy * vx
            for vi in (a, b, c):
                accum[vi][0] += nx
                accum[vi][1] += ny
                accum[vi][2] += nz
            idx_buf += struct.pack("<III", a, b, c)
        for (x, y, z), (nx, ny, nz) in zip(vertices, accum):
            _track_bounds(x, y, z)
            pos_buf += struct.pack("<fff", x, y, z)
            length = math.sqrt(nx * nx + ny * ny + nz * nz)
            if length > 1e-12:
                norm_buf += struct.pack("<fff", nx / length, ny / length, nz / length)
            else:
                norm_buf += struct.pack("<fff", 0.0, 0.0, 1.0)
        idx_count = len(triangles) * 3

    bin_data = bytearray()
    buffer_views: list[dict] = []
    accessors: list[dict] = []

    def _add_view(payload: bytes | bytearray, target: int) -> int:
        offset = len(bin_data)
        bin_data.extend(payload)
        pad = (4 - (len(payload) % 4)) % 4
        if pad:
            bin_data.extend(b"\x00" * pad)
        idx = len(buffer_views)
        buffer_views.append(
            {
                "buffer": 0,
                "byteOffset": offset,
                "byteLength": len(payload),
                "target": target,
            }
        )
        return idx

    meshes_list: list[dict] = []
    nodes_list: list[dict] = []
    materials_list: list[dict] = []

    if v_count > 0 and idx_count > 0:
        pos_view = _add_view(pos_buf, 34962)
        pos_acc = len(accessors)
        accessors.append(
            {
                "bufferView": pos_view,
                "componentType": 5126,
                "count": v_count,
                "type": "VEC3",
                "min": min_xyz,
                "max": max_xyz,
            }
        )

        norm_view = _add_view(norm_buf, 34962)
        norm_acc = len(accessors)
        accessors.append(
            {
                "bufferView": norm_view,
                "componentType": 5126,
                "count": v_count,
                "type": "VEC3",
            }
        )

        attributes: dict[str, int] = {"POSITION": pos_acc, "NORMAL": norm_acc}
        if use_colors:
            col_view = _add_view(col_buf, 34962)
            col_acc = len(accessors)
            accessors.append(
                {
                    "bufferView": col_view,
                    "componentType": 5126,
                    "count": v_count,
                    "type": "VEC3",
                }
            )
            attributes["COLOR_0"] = col_acc

        idx_view = _add_view(idx_buf, 34963)
        idx_acc = len(accessors)
        accessors.append(
            {
                "bufferView": idx_view,
                "componentType": 5125,
                "count": idx_count,
                "type": "SCALAR",
            }
        )

        materials_list.append(
            {
                "name": "CARDIS Native Color" if use_colors else "CARDIS Default",
                "pbrMetallicRoughness": {
                    "baseColorFactor": [1.0, 1.0, 1.0, 1.0] if use_colors else [0.8235, 0.8235, 1.0, 1.0],
                    "metallicFactor": 0.1,
                    "roughnessFactor": 0.65,
                },
                "doubleSided": True,
            }
        )
        meshes_list.append(
            {
                "name": safe_name,
                "primitives": [
                    {
                        "attributes": attributes,
                        "indices": idx_acc,
                        "material": 0,
                    }
                ],
            }
        )
        nodes_list.append({"name": safe_name, "mesh": 0})

    gltf = {
        "asset": {"version": "2.0", "generator": "CARDIS"},
        "scene": 0,
        "scenes": [{"name": safe_name, "nodes": list(range(len(nodes_list)))}],
        "nodes": nodes_list,
        "meshes": meshes_list,
        "materials": materials_list,
        "accessors": accessors,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": len(bin_data)}],
    }

    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    json_pad = (4 - (len(json_bytes) % 4)) % 4
    if json_pad:
        json_bytes += b" " * json_pad

    bin_pad = (4 - (len(bin_data) % 4)) % 4
    if bin_pad:
        bin_data.extend(b"\x00" * bin_pad)

    total_length = 12 + 8 + len(json_bytes) + 8 + len(bin_data)
    fh.write(struct.pack("<III", 0x46546C67, 2, total_length))
    fh.write(struct.pack("<II", len(json_bytes), 0x4E4F534A))
    fh.write(json_bytes)
    fh.write(struct.pack("<II", len(bin_data), 0x004E4942))
    fh.write(bin_data)


def export_mesh_format(path: Path, out_path: Path, fmt: str) -> dict:
    """Decode ``path`` and write the requested mesh ``fmt`` to ``out_path``.

    Returns the ``export-summary-v1`` dict with ``summary["format"] = fmt``.
    Raises :class:`ExportError` on classified decode or I/O failures.
    """
    normalized = resolve_export_format(fmt, out_path)
    try:
        with open(path, "rb") as fh:
            data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
    except OSError as exc:
        raise ExportError("unreadable-file", str(exc)) from exc
    try:
        summary, vertices, triangles, groups = export_mesh_with_faces(data)
    finally:
        data.close()

    tri_colors = _triangle_colors_from_groups(triangles, groups)
    stem = path.stem or "part"
    try:
        with open(out_path, "wb") as fh:
            if normalized == "stl":
                write_binary_stl(fh, vertices, triangles)
            elif normalized == "obj":
                write_obj(fh, vertices, triangles, object_name=stem)
            elif normalized == "ply":
                write_binary_ply(fh, vertices, triangles, tri_colors=tri_colors)
            elif normalized == "glb":
                write_glb(fh, vertices, triangles, tri_colors=tri_colors, name=stem)
            else:
                raise ExportError("io-error", f"unsupported format: {normalized}")
    except OSError as exc:
        raise ExportError("io-error", f"cannot write {out_path}: {exc}") from exc

    summary["format"] = normalized
    return summary
