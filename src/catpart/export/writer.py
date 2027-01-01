"""Multi-format mesh export dispatch and atomic file writing (stdlib-only).

Wraps :func:`catpart.geometry.export._export_data` so ``catpart-export`` can
emit binary PLY, binary STL, ASCII OBJ, or binary glTF 2.0 (GLB) without
modifying the core CATIA geometry decoder under :mod:`catpart.geometry`.
"""

from __future__ import annotations

import math
import os
import tempfile
from pathlib import Path

from catpart._inputs import open_input
from catpart.export.glb import write_binary_glb
from catpart.export.obj import write_ascii_obj
from catpart.export.stl import write_binary_stl
from catpart.geometry.errors import ExportError
from catpart.geometry.export import _export_data
from catpart.geometry.ply import write_binary_little_endian_ply

SUPPORTED_FORMATS: tuple[str, ...] = ("ply", "stl", "obj", "glb")

EXPORT_UNITS: dict[str, float] = {
    "mm": 1.0,
    "cm": 0.1,
    "m": 0.001,
    "in": 1.0 / 25.4,
}

_FORMAT_WRITERS = {
    "ply": write_binary_little_endian_ply,
    "stl": write_binary_stl,
    "obj": write_ascii_obj,
    "glb": write_binary_glb,
}


def resolve_export_scale(
    unit: str | None = None,
    scale: float | None = None,
) -> tuple[str, float]:
    """Resolve ``(export_unit, scale_factor)`` from ``unit`` or ``scale``.

    CATIA V5 ``.CATPart`` coordinates are assumed to be millimetres. When
    neither ``unit`` nor ``scale`` is given, returns ``("mm", 1.0)`` so
    existing callers receive raw unscaled coordinates.
    """
    if unit is not None and scale is not None:
        raise ValueError("unit and scale are mutually exclusive")
    if unit is not None:
        normalized = unit.lower()
        if normalized not in EXPORT_UNITS:
            supported = ", ".join(EXPORT_UNITS)
            raise ValueError(
                f"unsupported export unit {unit!r}; expected one of: {supported}"
            )
        return normalized, EXPORT_UNITS[normalized]
    if scale is not None:
        factor = float(scale)
        if not math.isfinite(factor) or factor <= 0.0:
            raise ValueError(f"export scale must be a positive finite float, got {scale!r}")
        return "custom", factor
    return "mm", 1.0


def resolve_export_format(
    fmt: str | None = None,
    out_path: Path | str | None = None,
) -> str:
    """Resolve the target mesh format from an explicit flag or output suffix.

    When ``fmt`` is provided it takes precedence and must be one of
    :data:`SUPPORTED_FORMATS`. Otherwise, if ``out_path`` carries a
    non-empty suffix it must match one of :data:`SUPPORTED_FORMATS`
    (``.ply``, ``.stl``, ``.obj``, ``.glb``, case-insensitive); an
    unrecognized suffix raises :class:`ValueError`. Extensionless paths
    and ``out_path=None`` default to ``"ply"``.
    """
    if fmt is not None:
        normalized = fmt.lower()
        if normalized not in _FORMAT_WRITERS:
            supported = ", ".join(SUPPORTED_FORMATS)
            raise ValueError(
                f"unsupported export format {fmt!r}; expected one of: {supported}"
            )
        return normalized
    if out_path is not None:
        raw_suffix = Path(out_path).suffix
        if raw_suffix:
            suffix = raw_suffix.lower().lstrip(".")
            if suffix in _FORMAT_WRITERS:
                return suffix
            supported = ", ".join(SUPPORTED_FORMATS)
            raise ValueError(
                f"unsupported export suffix {raw_suffix!r}; expected one of: "
                f"{supported} (or pass --format to override)"
            )
    return "ply"


def _write_mesh_atomically(out_path, writer, vertices, triangles) -> None:
    """Write mesh bytes atomically to ``out_path`` via a same-dir temp file."""
    target = Path(out_path)
    if target.exists() and not target.is_file():
        with open(target, "wb") as fh:
            writer(fh, vertices, triangles)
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
            writer(fh, vertices, triangles)
        os.replace(tmp_name, target)
        tmp_name = None
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def export_mesh(
    path,
    out_path,
    *,
    fmt: str | None = None,
    unit: str | None = None,
    scale: float | None = None,
) -> dict:
    """Export ``path``'s nested-store geometry to ``out_path``.

    ``path`` accepts a filesystem path (``str`` or :class:`os.PathLike`) or
    an in-memory bytes-like buffer (``bytes``, ``bytearray``, ``memoryview``).
    Supports binary PLY (default), binary STL, ASCII OBJ, and binary glTF
    2.0 (GLB). The target format is selected via ``fmt`` or inferred from
    ``out_path``'s suffix (extensionless paths default to ``"ply"``;
    unrecognized suffixes raise :class:`ValueError`).

    Optional ``unit`` (``mm``, ``cm``, ``m``, ``in``) or ``scale`` (positive
    float) scales output vertex coordinates from assumed millimetre file
    units and records ``export_unit`` and ``scale_factor`` in the returned
    ``export-summary-v1`` dict when either option is explicitly provided.

    Returns the summary dict (schema ``export-summary-v1``). Raises
    :class:`ExportError` on every classified failure (including
    ``truncated-header`` on 0-byte inputs); the output file is written
    atomically only after the whole store decodes, so failures leave no
    partial output.
    """
    resolved_fmt = resolve_export_format(fmt, out_path)
    export_unit, scale_factor = resolve_export_scale(unit, scale)
    writer = _FORMAT_WRITERS[resolved_fmt]
    try:
        loaded = open_input(path)
    except (OSError, ValueError) as exc:
        raise ExportError("unreadable-file", str(exc)) from exc
    with loaded:
        if loaded.size == 0:
            label = str(loaded.path) if loaded.path is not None else "<bytes>"
            raise ExportError(
                "truncated-header",
                f"{label}: empty file (the 32-byte header is the smallest documented structure)",
            )
        summary, vertices, triangles = _export_data(loaded.data)
    if scale_factor != 1.0:
        vertices = [
            (x * scale_factor, y * scale_factor, z * scale_factor)
            for x, y, z in vertices
        ]
    try:
        _write_mesh_atomically(out_path, writer, vertices, triangles)
    except OSError as exc:
        raise ExportError("io-error", f"cannot write {out_path}: {exc}") from exc
    if unit is not None or scale is not None:
        summary["export_unit"] = export_unit
        summary["scale_factor"] = scale_factor
    return summary
