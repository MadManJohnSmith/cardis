"""An E5 B-rep stream written big-endian: swap its numbers for ``e5_planar``.

Measured on two V5 parts of the CAA documentation
(``CAAMaiUdfForMfgHole*``).  The records are the E5 ones with the header
numbers in big-endian order::

    e5 0d | flag:u8 | class:u16be | length:u32be | id:u32be | payload

The reference tokens of a payload are stored as in the little-endian
form.  Its numbers are swapped: the ``f64`` of the surfaces and p-curves,
the ``u32`` count and entries of a parameter record, and the ``u16``
words of a face, a loop, an edge-use and a body.  The face drops its
third byte, as in the early chain.  The other classes are read for their
references only and stay as they are.

A little-endian record cannot be read as one of these: its length, read
big-endian, is over the payload limit.

:func:`decode` is fail-closed: a repeated id or a record of a translated
class that does not have its layout refuses the whole stream.
"""

from __future__ import annotations

import struct

from catpart.geometry import e5_planar, grid

#: ``e5 0d | flag:u8 | class:u16be | length:u32be | id:u32be``.
_HEADER = struct.Struct(">HBHII")
_MARK = 0xE50D
#: Surfaces whose payload is one marker byte and then ``f64`` values.
_SURFACES = (0xC8, 0xC9, 0xCA, 0xCB, 0xCC)
_PCURVES = (e5_planar.PCURVE, e5_planar.ARC_PCURVE)


def _swap(data: bytes, width: int) -> bytes | None:
    """Each group of ``width`` bytes reversed, None when bytes are left over."""
    if len(data) % width:
        return None
    return b"".join(
        data[at : at + width][::-1] for at in range(0, len(data), width)
    )


def _translate(cls: int, payload: bytes) -> bytes | None:
    """The little-endian payload of one record."""
    if cls in _SURFACES:
        values = _swap(payload[1:], 8)
        return None if values is None else payload[:1] + values
    swapped = cls in (*_PCURVES, e5_planar.PARAMETER, 0x200, 0x1FF, 0x208, 0x209)
    if not swapped:
        return payload
    refs = e5_planar._references(payload)
    if refs is None:
        return None
    head, tail = payload[: refs[1]], payload[refs[1] :]
    if cls in _PCURVES:
        values = _swap(tail, 8)
        return None if values is None else head + values
    if cls == e5_planar.PARAMETER:
        if len(tail) < 4 or len(tail) != 4 + 12 * int.from_bytes(tail[:4], "big"):
            return None
        out = tail[:4][::-1]
        for at in range(4, len(tail), 12):
            out += tail[at : at + 8][::-1] + tail[at + 8 : at + 12][::-1]
        return head + out
    if cls in (0x200, 0x1FF):
        if len(tail) != 3:
            return None
        words = head + tail[:2][::-1]
        return words if cls == 0x200 else words + tail[2:]
    # A loop and a body: a compact count, then u16 words.
    count = e5_planar._reference_token(tail, 0)
    if count is None:
        return None
    words = _swap(tail[count[1] :], 2)
    return None if words is None else head + tail[: count[1]] + words


def _region_records(data, lo: int, hi: int) -> list[tuple[int, int, int, int]]:
    """``(id, class, start, end)`` of every run of three records or more."""
    out: list[tuple[int, int, int, int]] = []
    pos = lo
    while (pos := data.find(b"\xe5\x0d", pos, hi)) >= 0:
        run: list[tuple[int, int, int, int]] = []
        walk = pos
        while walk + _HEADER.size <= hi:
            mark, _flag, cls, length, record_id = _HEADER.unpack_from(data, walk)
            end = walk + _HEADER.size + length
            if mark != _MARK or length > grid.E5_MAX_PAYLOAD or end > hi:
                break
            run.append((record_id, cls, walk + _HEADER.size, end))
            walk = end
        if len(run) >= grid.E5_MIN_CHAIN:
            out.extend(run)
            pos = walk
        else:
            pos += 1
    return out


def frame_records(data) -> dict[int, tuple[int, bytes]] | None:
    """``{id: (class & 0xff, little-endian payload)}``, or None.

    ``CATPrtCont`` first and ``CATTTRSCont`` when it holds no record, as in
    ``e5_planar``.
    """
    if not isinstance(data, bytes):
        data = bytes(data)
    framed: list[tuple[int, int, int, int]] = []
    for container in ("CATPrtCont", "CATTTRSCont"):
        for lo, hi in grid.regions(data, container):
            framed += _region_records(data, lo, hi)
        if framed:
            break
    records: dict[int, tuple[int, bytes]] = {}
    for record_id, cls, start, end in framed:
        payload = _translate(cls, data[start:end])
        if payload is None or record_id in records:
            return None
        records[record_id] = cls & 0xFF, payload
    return records or None


def decode(data) -> e5_planar.PlanarBodyMesh | None:
    """The mesh of the largest body of a big-endian stream, or None."""
    records = frame_records(data)
    return None if records is None else e5_planar._decode_records(records)
