"""End-to-end headless PNG rendering pipeline for CATIA V5 parts (stdlib-only).

Decodes geometry directly via :func:`catpart.geometry.export._export_data`
without writing temporary mesh files, rasterizes to RGBA via the pure-Python
Z-buffer, encodes PNG via ``zlib`` + ``struct``, writes atomically via a
same-directory temp file, and returns a ``render-summary-v1`` dict.
"""

from __future__ import annotations

import mmap
from pathlib import Path

from catpart.export.atomic import write_atomically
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
WARN_UNUSABLE_COORDINATE = "unusable-coordinate"
#: Same bound as ``MAX_COORDINATE_MM`` in ``site/viewer/mass_properties.js``.
MAX_COORDINATE_MM = 1e9


def _drop_unusable(vertices, triangles):
    """Leave out non-finite or out-of-range points and the triangles using them.

    A damaged file can carry them: one NaN stops the rasterizer, and one point
    far outside the part shrinks the rest to nothing in the fitted camera.
    """
    remap: list[int | None] = []
    kept = []
    for point in vertices:
        if all(abs(c) <= MAX_COORDINATE_MM for c in point):  # False for NaN
            remap.append(len(kept))
            kept.append(point)
        else:
            remap.append(None)
    if len(kept) == len(remap):
        return vertices, triangles, 0
    count = len(remap)
    faces = [
        tuple(remap[i] for i in tri)
        for tri in triangles
        if all(0 <= i < count and remap[i] is not None for i in tri)
    ]
    return kept, faces, len(remap) - len(kept)


def _write_png_atomically(
    out_path: Path | str,
    width: int,
    height: int,
    pixels: bytes | bytearray | memoryview,
) -> None:
    """Write PNG bytes atomically to ``out_path`` via a same-dir temp file."""
    write_atomically(
        out_path, lambda fh: write_rgba_png(fh, width, height, pixels)
    )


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
    drawn, faces, unusable = _drop_unusable(vertices, triangles)
    if unusable:
        bounding_box = None  # the decoder's box covers the points left out
    resolved_view, camera = fit_camera(
        drawn,
        width,
        height,
        view=view,
        camera_direction=camera_direction,
        up=up,
        projection=projection,
    )
    # With every triangle left out, draw nothing rather than a point cloud.
    nothing = unusable and triangles and not faces
    pixels, render_mode = rasterize_mesh(
        [] if nothing else drawn,
        faces,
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
    if unusable:
        warnings.append(
            {
                "class": WARN_UNUSABLE_COORDINATE,
                "detail": f"{unusable} vertices with a non-finite or out-of-range "
                f"coordinate and {len(triangles) - len(faces)} triangles not drawn",
            }
        )
    if render_mode == "empty":
        warnings.append(
            {
                "class": WARN_EMPTY_MESH,
                "detail": "decoded mesh has no vertices or triangles to draw; wrote background-only PNG",
            }
        )

    if bounding_box is None and drawn:
        xs = [v[0] for v in drawn]
        ys = [v[1] for v in drawn]
        zs = [v[2] for v in drawn]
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
