"""Wavefront ASCII OBJ output (stdlib-only).

Vertices are written in walk order (``v x y z``) with 9 significant digits
for exact IEEE 754 float32 round-trip, and faces are written with 1-based
indices (``f a b c``) preserving the decoded counter-clockwise winding
without reordering. A zero-triangle mesh writes all ``v`` lines and no
``f`` lines.
"""

from __future__ import annotations

from array import array

_OBJ_HEADER = b"# catpart-export: CATStdCont nested-store geometry (G1/G2/G3 decode model)\n"


def write_ascii_obj(fh, vertices, faces) -> None:
    """Write an ASCII Wavefront OBJ to the open binary file handle ``fh``.

    ``vertices`` is a sequence of ``(x, y, z)`` float triples and ``faces``
    is a sequence of ``(a, b, c)`` 0-based vertex-index triples.
    """
    fh.write(_OBJ_HEADER)
    for vertex in vertices:
        # Round to float32 first, as PLY/STL/GLB store it; 9 digits of the
        # double can read back one float32 step away.
        x, y, z = array("f", vertex)
        fh.write(f"v {x:.9g} {y:.9g} {z:.9g}\n".encode("ascii"))
    for a, b, c in faces:
        fh.write(f"f {a + 1} {b + 1} {c + 1}\n".encode("ascii"))
