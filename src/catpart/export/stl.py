"""Binary little-endian STL output (stdlib-only).

Writes a standard 80-byte binary STL header (never starting with ``solid ``
so parsers never confuse it with ASCII STL), a uint32 little-endian triangle
count, and one 50-byte record per triangle (unit CCW face normal, three
float32 vertex triples, uint16 attribute byte count = 0).

Vertex coordinates and counter-clockwise triangle winding are preserved
verbatim without reordering. A zero-triangle mesh (such as the vertices-only
``no-facet-records`` or ``no-surface-display`` fallbacks) produces a valid
84-byte empty binary STL.
"""

from __future__ import annotations

import math
import struct

_STL_HEADER = (
    b"CARDIS binary STL (catpart-export, G1/G2/G3 decode model)"
).ljust(80, b"\x00")


def _face_normal(
    v0: tuple[float, float, float],
    v1: tuple[float, float, float],
    v2: tuple[float, float, float],
) -> tuple[float, float, float]:
    """Compute the unit CCW normal for triangle ``(v0, v1, v2)``."""
    ux = v1[0] - v0[0]
    uy = v1[1] - v0[1]
    uz = v1[2] - v0[2]
    wx = v2[0] - v0[0]
    wy = v2[1] - v0[1]
    wz = v2[2] - v0[2]
    nx = uy * wz - uz * wy
    ny = uz * wx - ux * wz
    nz = ux * wy - uy * wx
    length = math.sqrt(nx * nx + ny * ny + nz * nz)
    if length > 0.0:
        return (nx / length, ny / length, nz / length)
    return (0.0, 0.0, 0.0)


def write_binary_stl(fh, vertices, faces) -> None:
    """Write a binary little-endian STL to the open binary file handle ``fh``.

    ``vertices`` is a sequence of ``(x, y, z)`` float triples and ``faces``
    is a sequence of ``(a, b, c)`` 0-based vertex-index triples.
    """
    verts = vertices if isinstance(vertices, (list, tuple)) else list(vertices)
    tris = faces if isinstance(faces, (list, tuple)) else list(faces)
    fh.write(_STL_HEADER)
    fh.write(struct.pack("<I", len(tris)))
    for a, b, c in tris:
        v0 = verts[a]
        v1 = verts[b]
        v2 = verts[c]
        nx, ny, nz = _face_normal(v0, v1, v2)
        fh.write(
            struct.pack(
                "<12fH",
                nx,
                ny,
                nz,
                v0[0],
                v0[1],
                v0[2],
                v1[0],
                v1[1],
                v1[2],
                v2[0],
                v2[1],
                v2[2],
                0,
            )
        )
