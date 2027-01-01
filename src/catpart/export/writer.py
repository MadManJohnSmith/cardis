"""Multi-format mesh export dispatch and atomic file writing (stdlib-only).

Wraps :func:`catpart.geometry.export._export_data` so ``catpart-export`` can
emit binary PLY, binary STL, ASCII OBJ, or binary glTF 2.0 (GLB) without
modifying the core CATIA geometry decoder under :mod:`catpart.geometry`.
"""

from __future__ import annotations

import math
import mmap
import os
import tempfile
from pathlib import Path

from catpart._cli_contract import InputValidationError
from catpart.assembly.graph import (
    AssemblyGraphError,
    build_assembly_graph,
    flatten,
)
from catpart.assembly.transforms import apply as apply_transform
from catpart.containers import KIND_PRODUCT, detect_kind, parse_container_table
from catpart.export.glb import write_binary_glb, write_binary_glb_scene
from catpart.export.obj import write_ascii_obj, write_ascii_obj_scene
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


def _write_mesh_atomically(out_path, writer, *args, **kwargs) -> None:
    """Write mesh bytes atomically to ``out_path`` via a same-dir temp file."""
    target = Path(out_path)
    if target.exists() and not target.is_file():
        with open(target, "wb") as fh:
            writer(fh, *args, **kwargs)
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
            writer(fh, *args, **kwargs)
        os.replace(tmp_name, target)
        tmp_name = None
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def _det3(matrix) -> float:
    """Determinant of the upper-left 3x3 block of a row-major 4x4 transform."""
    return (
        matrix[0] * (matrix[5] * matrix[10] - matrix[6] * matrix[9])
        - matrix[1] * (matrix[4] * matrix[10] - matrix[6] * matrix[8])
        + matrix[2] * (matrix[4] * matrix[9] - matrix[5] * matrix[8])
    )


def _decode_part_cached(
    part_path: Path,
    part_name: str,
    cache: dict[str, tuple[str, list, list] | None],
    part_id: str,
) -> tuple[str, list, list] | None:
    """Decode one unique ``.CATPart`` at most once and cache ``(name, verts, tris)``."""
    if part_id in cache:
        return cache[part_id]
    try:
        if part_path.stat().st_size == 0:
            cache[part_id] = None
            return None
        with open(part_path, "rb") as fh:
            with mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as data:
                _summary, vertices, triangles = _export_data(data)
    except (OSError, ExportError, ValueError):
        cache[part_id] = None
        return None
    if not vertices:
        cache[part_id] = None
        return None
    decoded = (part_name, vertices, triangles)
    cache[part_id] = decoded
    return decoded


def _export_assembly(
    product_path: Path,
    out_path,
    resolved_fmt: str,
    *,
    scale_factor: float = 1.0,
) -> dict:
    """Export a ``.CATProduct`` assembly graph to ``out_path`` in ``resolved_fmt``."""
    try:
        graph = build_assembly_graph(product_path, resolve_parts=False)
    except InputValidationError as exc:
        raise ExportError(exc.error_class, exc.detail) from exc
    except OSError as exc:
        raise ExportError("unreadable-file", str(exc)) from exc
    except (AssemblyGraphError, ValueError) as exc:
        raise ExportError("malformed-assembly", str(exc)) from exc

    leaves = flatten(graph)
    node_by_id = {node["id"]: node for node in graph.nodes}
    search_root = Path(graph.document["source"]["search_root"])
    unresolved_reference_count = len(graph.unresolved)

    part_cache: dict[str, tuple[str, list, list] | None] = {}
    placed_instances: list[tuple[str, str, list[float]]] = []
    exported_part_ids: set[str] = set()
    skipped_instance_count = 0

    for leaf in leaves:
        world_transform = leaf["world_transform"]
        if world_transform is None:
            skipped_instance_count += 1
            continue
        part_id = leaf["part"]
        node = node_by_id.get(part_id)
        if node is None:
            skipped_instance_count += 1
            continue
        part_path = search_root / node["file"]
        decoded = _decode_part_cached(part_path, leaf["part_name"], part_cache, part_id)
        if decoded is None:
            skipped_instance_count += 1
            continue
        placed_instances.append((leaf["instance_path"], part_id, world_transform))
        exported_part_ids.add(part_id)

    total_vertices = 0
    total_triangles = 0
    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")

    if resolved_fmt == "glb":
        glb_parts: dict[str, tuple[str, list, list]] = {}
        for _inst_path, part_id, world_transform in placed_instances:
            part_name, local_verts, local_tris = part_cache[part_id]  # type: ignore[misc]
            if part_id not in glb_parts:
                glb_parts[part_id] = (part_name, local_verts, local_tris)
            total_vertices += len(local_verts)
            total_triangles += len(local_tris)
            for v in local_verts:
                wx, wy, wz = apply_transform(world_transform, v)
                if wx < min_x:
                    min_x = wx
                if wy < min_y:
                    min_y = wy
                if wz < min_z:
                    min_z = wz
                if wx > max_x:
                    max_x = wx
                if wy > max_y:
                    max_y = wy
                if wz > max_z:
                    max_z = wz
        if not placed_instances:
            raise ExportError(
                "empty-assembly",
                f"no resolvable placed geometry in {product_path.name} "
                f"(skipped_instances={skipped_instance_count}, "
                f"unresolved_references={unresolved_reference_count})",
            )
        try:
            _write_mesh_atomically(
                out_path,
                write_binary_glb_scene,
                glb_parts,
                placed_instances,
                scale=scale_factor,
            )
        except OSError as exc:
            raise ExportError("io-error", f"cannot write {out_path}: {exc}") from exc
    elif resolved_fmt == "obj":
        obj_instances: list[tuple[str, list[tuple[float, float, float]], list]] = []
        for inst_path, part_id, world_transform in placed_instances:
            _part_name, local_verts, local_tris = part_cache[part_id]  # type: ignore[misc]
            world_verts = [apply_transform(world_transform, v) for v in local_verts]
            for wx, wy, wz in world_verts:
                if wx < min_x:
                    min_x = wx
                if wy < min_y:
                    min_y = wy
                if wz < min_z:
                    min_z = wz
                if wx > max_x:
                    max_x = wx
                if wy > max_y:
                    max_y = wy
                if wz > max_z:
                    max_z = wz
            if scale_factor != 1.0:
                world_verts = [
                    (wx * scale_factor, wy * scale_factor, wz * scale_factor)
                    for wx, wy, wz in world_verts
                ]
            if _det3(world_transform) < 0.0:
                tris = [(a, c, b) for a, b, c in local_tris]
            else:
                tris = local_tris
            total_vertices += len(world_verts)
            total_triangles += len(tris)
            obj_instances.append((inst_path, world_verts, tris))
        if not obj_instances:
            raise ExportError(
                "empty-assembly",
                f"no resolvable placed geometry in {product_path.name} "
                f"(skipped_instances={skipped_instance_count}, "
                f"unresolved_references={unresolved_reference_count})",
            )
        try:
            _write_mesh_atomically(out_path, write_ascii_obj_scene, obj_instances)
        except OSError as exc:
            raise ExportError("io-error", f"cannot write {out_path}: {exc}") from exc
    else:
        merged_vertices: list[tuple[float, float, float]] = []
        merged_triangles: list[tuple[int, int, int]] = []
        for _inst_path, part_id, world_transform in placed_instances:
            _part_name, local_verts, local_tris = part_cache[part_id]  # type: ignore[misc]
            offset = len(merged_vertices)
            world_verts = [apply_transform(world_transform, v) for v in local_verts]
            for wx, wy, wz in world_verts:
                if wx < min_x:
                    min_x = wx
                if wy < min_y:
                    min_y = wy
                if wz < min_z:
                    min_z = wz
                if wx > max_x:
                    max_x = wx
                if wy > max_y:
                    max_y = wy
                if wz > max_z:
                    max_z = wz
            if scale_factor != 1.0:
                world_verts = [
                    (wx * scale_factor, wy * scale_factor, wz * scale_factor)
                    for wx, wy, wz in world_verts
                ]
            merged_vertices.extend(world_verts)
            if _det3(world_transform) < 0.0:
                merged_triangles.extend(
                    (a + offset, c + offset, b + offset) for a, b, c in local_tris
                )
            else:
                merged_triangles.extend(
                    (a + offset, b + offset, c + offset) for a, b, c in local_tris
                )
        total_vertices = len(merged_vertices)
        total_triangles = len(merged_triangles)
        if not placed_instances or (resolved_fmt == "stl" and total_triangles == 0):
            raise ExportError(
                "empty-assembly",
                f"no resolvable placed geometry in {product_path.name} "
                f"(skipped_instances={skipped_instance_count}, "
                f"unresolved_references={unresolved_reference_count})",
            )
        writer = _FORMAT_WRITERS[resolved_fmt]
        try:
            _write_mesh_atomically(
                out_path, writer, merged_vertices, merged_triangles
            )
        except OSError as exc:
            raise ExportError("io-error", f"cannot write {out_path}: {exc}") from exc

    return {
        "schema_version": 1,
        "kind": "assembly",
        "vertex_count": total_vertices,
        "triangle_count": total_triangles,
        "bounding_box": {
            "min": [min_x, min_y, min_z],
            "max": [max_x, max_y, max_z],
        },
        "exported_instance_count": len(placed_instances),
        "skipped_instance_count": skipped_instance_count,
        "unique_part_count": len(exported_part_ids),
        "unresolved_reference_count": unresolved_reference_count,
    }


def export_mesh(
    path,
    out_path,
    *,
    fmt: str | None = None,
    unit: str | None = None,
    scale: float | None = None,
) -> dict:
    """Export ``path``'s geometry (single ``.CATPart`` or ``.CATProduct`` assembly).

    Supports binary PLY (default), binary STL, ASCII OBJ, and binary glTF
    2.0 (GLB). The target format is selected via ``fmt`` or inferred from
    ``out_path``'s suffix (extensionless paths default to ``"ply"``;
    unrecognized suffixes raise :class:`ValueError`).

    Optional ``unit`` (``mm``, ``cm``, ``m``, ``in``) or ``scale`` (positive
    float) scales output vertex coordinates from assumed millimetre file
    units and records ``export_unit`` and ``scale_factor`` in the returned
    summary dict when either option is explicitly provided.

    Single-part ``.CATPart`` inputs return the ``export-summary-v1`` dict
    unchanged. ``.CATProduct`` assemblies are detected via container kind
    (:data:`catpart.containers.KIND_PRODUCT`), resolved with
    :func:`catpart.assembly.graph.build_assembly_graph` (``resolve_parts=False``),
    and written using format-aware scene writers. Raises :class:`ExportError`
    on every classified failure; output files are written atomically only after
    decoding succeeds, so failures leave no partial output.
    """
    resolved_fmt = resolve_export_format(fmt, out_path)
    export_unit, scale_factor = resolve_export_scale(unit, scale)
    writer = _FORMAT_WRITERS[resolved_fmt]
    src_path = Path(path)
    try:
        if src_path.stat().st_size == 0:
            raise ExportError(
                "missing-geometry-store", f"empty file (0 bytes): {src_path}"
            )
        with open(src_path, "rb") as fh:
            data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
    except OSError as exc:
        raise ExportError("unreadable-file", str(exc)) from exc
    is_product = False
    try:
        is_product = detect_kind(parse_container_table(data)) == KIND_PRODUCT
        if not is_product:
            summary, vertices, triangles = _export_data(data)
    finally:
        data.close()
    if is_product:
        summary = _export_assembly(
            src_path, out_path, resolved_fmt, scale_factor=scale_factor
        )
        if unit is not None or scale is not None:
            summary["export_unit"] = export_unit
            summary["scale_factor"] = scale_factor
        return summary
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
