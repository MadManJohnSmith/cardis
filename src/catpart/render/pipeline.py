"""End-to-end headless PNG rendering pipeline for CATIA V5 parts (stdlib-only).

Decodes geometry directly via :func:`catpart.geometry.export._export_data`
without writing temporary mesh files, rasterizes to RGBA via the pure-Python
Z-buffer, encodes PNG via ``zlib`` + ``struct``, writes atomically via a
same-directory temp file, and returns a ``render-summary-v1`` dict.
"""

from __future__ import annotations

import math
import mmap
import os
import tempfile
from pathlib import Path

from catpart.geometry.errors import ExportError
from catpart.geometry.export import _export_data
from catpart.render.camera import (
    DEFAULT_HEIGHT,
    DEFAULT_WIDTH,
    Vec3,
    fit_camera,
    parse_background,
)
from catpart.render.png import write_rgba_png
from catpart.render.rasterizer import rasterize_mesh

RENDER_SCHEMA_VERSION = 1
WARN_EMPTY_MESH = "empty-mesh"
WARN_NON_FINITE = "non-finite-vertex"


def _write_png_atomically(
    out_path: Path | str,
    width: int,
    height: int,
    pixels: bytes | bytearray | memoryview,
) -> None:
    """Write PNG bytes atomically to ``out_path`` via a same-dir temp file."""
    target = Path(out_path)
    if target.exists() and not target.is_file():
        with open(target, "wb") as fh:
            write_rgba_png(fh, width, height, pixels)
        return
    tmp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_name = fh.name
            write_rgba_png(fh, width, height, pixels)
        os.replace(tmp_name, target)
        tmp_name = None
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def _drop_non_finite(vertices, triangles):
    """Remove NaN/infinite vertices and every triangle that references one."""
    remap: dict[int, int] = {}
    kept = []
    for index, vertex in enumerate(vertices):
        if all(math.isfinite(c) for c in vertex):
            remap[index] = len(kept)
            kept.append(vertex)
    if len(kept) == len(vertices):
        return vertices, triangles
    tris = [
        (remap[a], remap[b], remap[c])
        for a, b, c in triangles
        if a in remap and b in remap and c in remap
    ]
    return kept, tris


def _to_unit_box(vertices):
    """Recentre and rescale into ``[-1, 1]^3``.

    The camera is refitted to the mesh, so this leaves the picture unchanged
    while keeping projection, normals and the float32 depth buffer in range
    for any finite coordinate magnitude.
    """
    if not vertices:
        return vertices
    lows = [min(axis) for axis in zip(*vertices)]
    highs = [max(axis) for axis in zip(*vertices)]
    # Halve before combining so that opposite extremes cannot overflow.
    center = [lo * 0.5 + hi * 0.5 for lo, hi in zip(lows, highs)]
    half = max(hi * 0.5 - lo * 0.5 for lo, hi in zip(lows, highs)) or 1.0
    return [tuple((c - m) / half for c, m in zip(v, center)) for v in vertices]


def render_mesh_to_png(
    vertices: list[Vec3] | tuple[Vec3, ...],
    triangles: list[tuple[int, int, int]] | tuple[tuple[int, int, int], ...],
    out_path: Path | str,
    *,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    view: str = "iso",
    camera_direction: Vec3 | None = None,
    up: Vec3 | None = None,
    projection: str = "perspective",
    background: str = "dark",
    transparent: bool = False,
    decode_warnings: list[dict] | None = None,
    bounding_box: dict | None = None,
) -> dict:
    """Rasterize decoded ``(vertices, triangles)`` and write an atomic RGBA PNG.

    Returns a ``render-summary-v1`` summary dict.
    """
    bg_hex, bg_rgba = parse_background(background, transparent=transparent)
    decoded_count = len(vertices)
    vertices, triangles = _drop_non_finite(vertices, triangles)
    dropped = decoded_count - len(vertices)
    if dropped:
        bounding_box = None
    fitted = _to_unit_box(vertices)
    resolved_view, camera = fit_camera(
        fitted,
        width,
        height,
        view=view,
        camera_direction=camera_direction,
        up=up,
        projection=projection,
    )
    pixels, render_mode = rasterize_mesh(
        fitted,
        triangles,
        camera,
        width,
        height,
        bg_rgba,
    )
    try:
        _write_png_atomically(out_path, width, height, pixels)
    except OSError as exc:
        raise ExportError("io-error", f"cannot write {out_path}: {exc}") from exc

    warnings: list[dict] = list(decode_warnings) if decode_warnings else []
    if dropped:
        warnings.append(
            {
                "class": WARN_NON_FINITE,
                "detail": f"dropped {dropped} vertices with NaN or infinite coordinates",
            }
        )
    if render_mode == "empty":
        warnings.append(
            {
                "class": WARN_EMPTY_MESH,
                "detail": "decoded mesh has no vertices or triangles; wrote background-only PNG",
            }
        )

    if bounding_box is None and vertices:
        xs = [v[0] for v in vertices]
        ys = [v[1] for v in vertices]
        zs = [v[2] for v in vertices]
        bounding_box = {
            "min": [min(xs), min(ys), min(zs)],
            "max": [max(xs), max(ys), max(zs)],
        }

    return {
        "schema_version": RENDER_SCHEMA_VERSION,
        "schema": "render-summary-v1",
        "format": "png",
        "width": width,
        "height": height,
        "projection": camera.projection,
        "view": resolved_view,
        "camera_direction": [
            camera.direction[0],
            camera.direction[1],
            camera.direction[2],
        ],
        "camera_up": [
            camera.up[0],
            camera.up[1],
            camera.up[2],
        ],
        "background": bg_hex,
        "transparent": bool(transparent),
        "render_mode": render_mode,
        "vertex_count": len(vertices),
        "triangle_count": len(triangles),
        "bounding_box": bounding_box,
        "warnings": warnings,
    }


def render_part(
    path: Path | str,
    out_path: Path | str,
    *,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    view: str = "iso",
    camera_direction: Vec3 | None = None,
    up: Vec3 | None = None,
    projection: str = "perspective",
    background: str = "dark",
    transparent: bool = False,
) -> dict:
    """Decode ``path`` via ``_export_data`` and render a 2D PNG to ``out_path``.

    Raises :class:`ExportError` on every classified failure without leaving a
    partial output file.
    """
    src = Path(path)
    try:
        file_size = src.stat().st_size
    except OSError as exc:
        raise ExportError("unreadable-file", str(exc)) from exc
    if file_size == 0:
        raise ExportError("missing-geometry-store", f"empty file (0 bytes): {src}")

    try:
        with open(src, "rb") as fh:
            data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
    except OSError as exc:
        raise ExportError("unreadable-file", str(exc)) from exc
    try:
        export_summary, vertices, triangles = _export_data(data)
    finally:
        data.close()

    verts = vertices if isinstance(vertices, (list, tuple)) else list(vertices)
    tris = triangles if isinstance(triangles, (list, tuple)) else list(triangles)
    bbox = export_summary.get("bounding_box") if verts else None
    decode_warnings = export_summary.get("warnings", [])

    return render_mesh_to_png(
        verts,
        tris,
        out_path,
        width=width,
        height=height,
        view=view,
        camera_direction=camera_direction,
        up=up,
        projection=projection,
        background=background,
        transparent=transparent,
        decode_warnings=decode_warnings,
        bounding_box=bbox,
    )
