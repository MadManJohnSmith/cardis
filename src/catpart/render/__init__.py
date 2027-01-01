"""Headless stdlib-only 2D PNG software rasterizer for CARDIS."""

from __future__ import annotations

from catpart.render.camera import (
    BACKGROUND_PRESETS,
    CATIA_VIEW_PRESETS,
    DEFAULT_HEIGHT,
    DEFAULT_WIDTH,
    MAX_RENDER_DIM,
    PROJECTION_NAMES,
    VIEW_NAMES,
    CameraBasis,
    fit_camera,
    parse_background,
    parse_resolution,
    parse_vec3,
    resolve_camera_vectors,
)
from catpart.render.pipeline import (
    RENDER_SCHEMA_VERSION,
    WARN_EMPTY_MESH,
    render_mesh_to_png,
    render_part,
)
from catpart.render.png import PNG_SIGNATURE, encode_rgba_png, write_rgba_png
from catpart.render.rasterizer import rasterize_mesh

__all__ = [
    "BACKGROUND_PRESETS",
    "CATIA_VIEW_PRESETS",
    "CameraBasis",
    "DEFAULT_HEIGHT",
    "DEFAULT_WIDTH",
    "MAX_RENDER_DIM",
    "PNG_SIGNATURE",
    "PROJECTION_NAMES",
    "RENDER_SCHEMA_VERSION",
    "VIEW_NAMES",
    "WARN_EMPTY_MESH",
    "encode_rgba_png",
    "fit_camera",
    "parse_background",
    "parse_resolution",
    "parse_vec3",
    "rasterize_mesh",
    "render_mesh_to_png",
    "render_part",
    "resolve_camera_vectors",
    "write_rgba_png",
]
