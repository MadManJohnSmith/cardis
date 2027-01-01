"""Shared E5 compact unsigned token and reference-list decoder.

CATIA V5 E5 records encode unsigned integers (counts and record IDs) as
compact tokens:

* ``0x80..=0xFF``: inline value ``tag - 0x80`` (0..=127), 1 byte total.
* ``0x08..=0x78`` with low 3 bits zero (``tag & 0x07 == 0``): a 4-bit mask in
  bits 3..=6 selecting which of the four little-endian payload bytes follow.

Two explicit tag-validation modes are supported:

* :attr:`TagMode.ALL`: all 15 non-zero 4-bit masks (``0x08`` through ``0x78``).
  Used by general B-rep and framed-record decoders.
* :attr:`TagMode.E5_PLANAR`: only the 6 measured ``e5_planar`` masks
  (``0x08``, ``0x10``, ``0x18``, ``0x30``, ``0x38``, ``0x78``), failing closed
  with ``None`` on unmeasured masks.

1:1 Rust twin: ``port/src/geometry/e5_tokens.rs``.
"""

from __future__ import annotations

import enum

E5_PLANAR_TAGS: frozenset[int] = frozenset((0x08, 0x10, 0x18, 0x30, 0x38, 0x78))


class TagMode(enum.Enum):
    """Explicit tag-mask validation policy for E5 compact tokens."""

    ALL = "all"
    E5_PLANAR = "e5_planar"


def compact(
    payload: bytes | memoryview,
    offset: int = 0,
    *,
    mode: TagMode = TagMode.ALL,
) -> tuple[int, int] | None:
    """Decode one E5 compact unsigned token and the offset after it.

    Returns ``(value, next_offset)``, or ``None`` when ``offset`` is out of
    bounds, the tag byte is invalid for ``mode``, or the payload is truncated.
    """
    if offset < 0 or offset >= len(payload):
        return None
    tag = payload[offset]
    offset += 1
    if tag >= 0x80:
        return tag - 0x80, offset
    if mode is TagMode.ALL:
        if tag & 0x07 or not tag:
            return None
    elif mode is TagMode.E5_PLANAR:
        if tag not in E5_PLANAR_TAGS:
            return None
    else:
        return None
    value = 0
    for index in range(4):
        if tag >> (3 + index) & 1:
            if offset >= len(payload):
                return None
            value |= payload[offset] << (8 * index)
            offset += 1
    return value, offset


def references(
    payload: bytes | memoryview,
    *,
    mode: TagMode = TagMode.ALL,
) -> tuple[list[int], int] | None:
    """Decode the counted reference list at the start of an E5 record.

    Returns ``(ids, next_offset)``, or ``None`` when the count or any entry
    fails to decode or ``count`` exceeds the remaining payload bytes.
    """
    head = compact(payload, 0, mode=mode)
    if head is None:
        return None
    count, offset = head
    if count > len(payload) - offset:
        return None
    result: list[int] = []
    for _ in range(count):
        item = compact(payload, offset, mode=mode)
        if item is None:
            return None
        value, offset = item
        result.append(value)
    return result, offset
