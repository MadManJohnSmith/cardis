"""Fail-closed mesh reconstruction of length-framed CATPrtCont B-rep solids.

Older CATIA V5 parts without an E5 store keep their exact B-rep topology and
geometry in length-framed ``CATPrtCont`` records (:mod:`catpart.brep.framed_solid`).
:func:`framed_solid.read_framed_records` translates both the ``by_id`` and
``by_position`` framed encodings into E5-compatible ``(class_u16, payload)``
records.  This module adapts those records to the low-byte E5 record graph
consumed by :mod:`catpart.geometry.e5_planar`:

* surface wrappers (``0xd4``, ``0xd6``, ``0xf2``, ``0xf4``) are dereferenced
  on faces, loops and p-curves (up to 4 hops, failing closed on cycles);
* ``0x209`` loop tails produced by ``framed_solid._uses`` are zero-padded to
  the exact ``9 + 6*e`` / ``7 + 6*e`` length ``e5_planar._decode_loop`` checks;
* ``0x1ff`` edge records whose trailing ``0x21`` byte was stripped by
  ``framed_solid._edges`` have ``b"\\x21"`` restored;
* record classes are masked to their low byte (``0x201 -> LINK``,
  ``0x208 -> BODY``, ``0x200 -> FACE``, ``0x209 -> LOOP``,
  ``0x1ff -> EDGE_USE``).

Any unsupported surface, missing reference, non-manifold edge or open shell
fails closed inside :func:`e5_planar._decode_records`.  Then
:mod:`catpart.brep.stored_mesh` cuts the faces of the same solid on the
surfaces of the exact reader, and it fails closed too.
"""

from __future__ import annotations

import struct

from catpart.brep import framed_solid, stored_mesh
from catpart.geometry import e5_planar
from catpart.stream_pieces import in_one_piece

_WRAPPER_SURFACES = frozenset({0xD4, 0xD6, 0xF2, 0xF4})
_PCURVE_CLASSES = frozenset({0x96, 0x97, 0x98, 0x9B, 0xA0, 0xAA})
_MAX_WRAPPER_HOPS = 4


def _named(ids: list[int]) -> bytes:
    """Encode an E5 reference list using ``0x78`` 4-byte tokens."""
    count = (
        bytes([0x80 + len(ids)])
        if len(ids) < 0x80
        else b"\x78" + struct.pack("<I", len(ids))
    )
    return count + b"".join(b"\x78" + struct.pack("<I", rid) for rid in ids)


def _resolve_surface(
    records: dict[int, tuple[int, bytes]], surface_id: int
) -> int | None:
    """Follow wrapper surfaces (0xd4/0xd6/0xf2/0xf4) to the underlying surface."""
    current = surface_id
    seen: set[int] = set()
    for _ in range(_MAX_WRAPPER_HOPS):
        rec = records.get(current)
        if rec is None:
            return current
        cls_low = rec[0] & 0xFF
        if cls_low not in _WRAPPER_SURFACES:
            return current
        if current in seen:
            return None
        seen.add(current)
        refs = e5_planar._references(rec[1])
        if refs is None or not refs[0]:
            return None
        current = refs[0][0]
    rec = records.get(current)
    if rec is not None and (rec[0] & 0xFF) in _WRAPPER_SURFACES:
        return None
    return current


def adapt_records(
    records: dict[int, tuple[int, bytes]],
) -> dict[int, tuple[int, bytes]]:
    """Adapt ``framed_solid.read_framed_records`` output for ``e5_planar``."""
    adapted: dict[int, tuple[int, bytes]] = {}
    for rid, (cls_u16, payload) in records.items():
        cls = cls_u16 & 0xFF
        if cls == e5_planar.FACE:
            refs = e5_planar._references(payload)
            if refs is None or not refs[0]:
                continue
            ids, tail_at = refs
            resolved = _resolve_surface(records, ids[0])
            if resolved is None:
                continue
            if resolved != ids[0]:
                payload = _named([resolved, *ids[1:]]) + payload[tail_at:]
        elif cls in _PCURVE_CLASSES:
            refs = e5_planar._references(payload)
            if refs is None or not refs[0]:
                continue
            ids, tail_at = refs
            resolved = _resolve_surface(records, ids[0])
            if resolved is None:
                continue
            if resolved != ids[0]:
                payload = _named([resolved, *ids[1:]]) + payload[tail_at:]
        elif cls == e5_planar.LOOP:
            refs = e5_planar._references(payload)
            if refs is None:
                continue
            ids, tail_at = refs
            tail = payload[tail_at:]
            if len(ids) % 2 == 1:
                resolved = _resolve_surface(records, ids[-1])
                if resolved is None:
                    continue
                if resolved != ids[-1]:
                    ids = [*ids[:-1], resolved]
                edges = (len(ids) - 1) // 2
                expected_tail = 9 + 6 * edges
            else:
                edges = len(ids) // 2
                expected_tail = 7 + 6 * edges
            if len(tail) < expected_tail:
                tail = tail + b"\x00" * (expected_tail - len(tail))
            payload = _named(ids) + tail
        elif cls == e5_planar.EDGE_USE:
            refs = e5_planar._references(payload)
            if refs is None:
                continue
            if refs[1] == len(payload):
                payload = payload + b"\x21"
        adapted[rid] = (cls, payload)
    return adapted


def decode(data) -> e5_planar.PlanarBodyMesh | None:
    """Return a mesh for one fully resolved length-framed CATPrtCont solid."""
    try:
        records = framed_solid.read_framed_records(in_one_piece(data))
    except TimeoutError:
        raise
    except Exception:  # noqa: BLE001 - malformed framed records fail closed
        return None
    if not records:
        return None
    adapted = adapt_records(records)
    # A face or a surface that ``e5_planar`` cannot cut stops the whole body
    # there.  The reader of the exact solid knows more of them.
    return e5_planar._decode_records(adapted) or stored_mesh.decode(records)
