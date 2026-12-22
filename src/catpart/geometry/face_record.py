"""The body of one CAT3DFaceGP face record.

``CATSurfacicRep`` (:mod:`catpart.geometry.face_gp`) and the compact see-body
nodes (:mod:`catpart.geometry.seebody_gp`) write the head of a face record in
two different ways. After the head, both have the same body::

    3 references per triangle
    one count per strip, then the references of the strips
    one count per fan, then the references of the fans
    u8 0 and the graphic attribute of THIS record: 8 bytes,
    [0x20|0x30|0xb0] a b ff A B G R   (A is ff, except in a 0xb0 one)

Counts and references are u8, or u16be when ``width`` is 2. Nothing is
searched for: the counts of the head say where the body ends, and the
attribute must be there.

Evidence: docs/evidence/2026-12-22-dyn-883-seebody-face-chain.md.
"""

from __future__ import annotations

import dataclasses
import struct

#: The two face-record flags: 0x51 = planar, 0x50 = curved.
FLAG_PLANAR = 0x51
FLAG_CURVED = 0x50

#: The references of the triangles of one record, its strips and fans together,
#: and the references of each.
MAX_STREAM = 1_000_000

#: The zero byte and the graphic attribute that end a face record.
TAIL_BYTES = 9


@dataclasses.dataclass(frozen=True)
class FaceBody:
    corners: tuple[int, ...]
    strips: tuple[tuple[int, ...], ...]
    fans: tuple[tuple[int, ...], ...]
    #: Where the next record starts.
    end: int
    #: The attribute is where the counts say.
    closed: bool
    rgb: tuple[int, int, int]


def read_body(
    data, at: int, end: int, width: int, n_tris: int, n_strips: int, n_fans: int
) -> tuple[FaceBody | None, int]:
    """The body at ``at`` and where the reading stopped.

    The body is ``None`` when its counts do not fit before ``end``.
    """
    end = min(end, len(data))
    if max(3 * n_tris, n_strips + n_fans) > MAX_STREAM or at + 3 * n_tris * width > end:
        return None, at
    letter = "B" if width == 1 else "H"

    def take(n: int) -> tuple[int, ...]:
        nonlocal at
        values = struct.unpack_from(f">{n}{letter}", data, at)
        at += n * width
        return values

    corners = take(3 * n_tris)
    runs = []
    for n_runs in (n_strips, n_fans):
        if at + n_runs * width > end:
            return None, at
        counts = take(n_runs)
        total = sum(counts)
        if total > MAX_STREAM or at + total * width > end:
            return None, at
        values = take(total)
        cursor = 0
        loops = []
        for count in counts:
            loops.append(values[cursor : cursor + count])
            cursor += count
        runs.append(tuple(loops))
    if at + TAIL_BYTES > end:
        return None, at
    flag, opacity = data[at + 1], data[at + 5]
    body = FaceBody(
        corners=corners,
        strips=runs[0],
        fans=runs[1],
        end=at + TAIL_BYTES,
        closed=(
            data[at] == 0
            and data[at + 4] == 0xFF
            and (flag == 0xB0 or (flag in (0x20, 0x30) and opacity == 0xFF))
        ),
        rgb=(data[at + 8], data[at + 7], data[at + 6]),
    )
    return body, at


def unit_normal(normal) -> bool:
    """An i16 normal of length 32767."""
    return abs(sum(value * value for value in normal) ** 0.5 - 32767) <= 40
