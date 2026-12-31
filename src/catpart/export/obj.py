"""Wavefront ASCII OBJ output (stdlib-only).

Vertices are written in walk order (``v x y z``) with 9 significant digits
for exact IEEE 754 float32 round-trip, and faces are written with 1-based
indices (``f a b c``) preserving the decoded counter-clockwise winding
without reordering. A zero-triangle mesh writes all ``v`` lines and no
``f`` lines.
"""

from __future__ import annotations

import re

_OBJ_HEADER = b"# catpart-export: CATStdCont nested-store geometry (G1/G2/G3 decode model)\n"
_OBJ_SCENE_HEADER = b"# catpart-export: CATProduct assembly scene (per-instance o/g groups)\n"
_WS_RE = re.compile(r"[\r\n\t\s]+")
_NON_PRINTABLE_ASCII_RE = re.compile(r"[^\x21-\x7e]")


def sanitize_obj_name(name: str, fallback_index: int = 0) -> str:
    """Sanitize an object/group identifier for Wavefront OBJ output.

    Mirrors ``sanitizeObjName`` in ``site/viewer/export.js`` so CLI and browser
    exports produce consistent ``o``/``g`` group identifiers.
    """
    cleaned = _WS_RE.sub("_", (name or "").strip())
    cleaned = _NON_PRINTABLE_ASCII_RE.sub("_", cleaned)
    return cleaned or f"mesh_{fallback_index + 1}"


def write_ascii_obj(fh, vertices, faces) -> None:
    """Write an ASCII Wavefront OBJ to the open binary file handle ``fh``.

    ``vertices`` is a sequence of ``(x, y, z)`` float triples and ``faces``
    is a sequence of ``(a, b, c)`` 0-based vertex-index triples.
    """
    fh.write(_OBJ_HEADER)
    for x, y, z in vertices:
        fh.write(f"v {float(x):.9g} {float(y):.9g} {float(z):.9g}\n".encode("ascii"))
    for a, b, c in faces:
        fh.write(f"f {a + 1} {b + 1} {c + 1}\n".encode("ascii"))


def write_ascii_obj_scene(fh, instances) -> None:
    """Write a grouped ASCII Wavefront OBJ assembly scene to ``fh``.

    ``instances`` is a sequence of ``(instance_name, vertices, faces)`` where
    ``vertices`` are world-transformed ``(x, y, z)`` triples and ``faces`` are
    0-based ``(a, b, c)`` index triples local to that instance. Emits ``o`` and
    ``g`` directives per instance with globally offset 1-based face indices.
    """
    fh.write(_OBJ_SCENE_HEADER)
    vertex_offset = 1
    for idx, (instance_name, vertices, faces) in enumerate(instances):
        verts = vertices if isinstance(vertices, (list, tuple)) else list(vertices)
        if not verts:
            continue
        group_name = sanitize_obj_name(str(instance_name), idx)
        fh.write(f"o {group_name}\ng {group_name}\n".encode("ascii"))
        for x, y, z in verts:
            fh.write(f"v {float(x):.9g} {float(y):.9g} {float(z):.9g}\n".encode("ascii"))
        for a, b, c in faces:
            fh.write(
                f"f {a + vertex_offset} {b + vertex_offset} {c + vertex_offset}\n".encode(
                    "ascii"
                )
            )
        vertex_offset += len(verts)
