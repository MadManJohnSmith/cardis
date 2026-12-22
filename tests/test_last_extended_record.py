"""The last multi-primitive record of a store, when it ends on no header.

A record's references can hold byte patterns that look like a record header.
Inside the store the true end is then the later header the record ends on
(#65). The last record has no later header: the store goes on with its next
list, here the 8-byte colour entries that measured parts carry (#1186).
"""

from __future__ import annotations

import struct

import pytest

from catpart.geometry import composite

GRID = 30
#: 900 written elements on the plane z = 0, one per grid point.
FLAT = [(0, (float(i % GRID), float(i // GRID), 0.0)) for i in range(GRID * GRID)]
#: Refs 0x0141, 0x01ff: their bytes ``01 41 01 ff`` read as a record header.
TRIANGLES = (0x0141, 0x01FF, 7, 40, 41, 71)
POLYGON = (90, 95, 245, 240)
COLOURS = bytes.fromhex("300404ffffffd2d2") * 6


def _record(refs=TRIANGLES + POLYGON, normal=(0.0, 0.0, 1.0)):
    head = bytes((0x01, 0x4F, 2, 0, 1, 0xFF)) + struct.pack("<I", len(refs))
    return (
        head
        + struct.pack("<fff", *normal)
        + bytes((4,))
        + struct.pack(">%dH" % len(refs), *refs)
    )


def _read(body, elements=FLAT, shipped=()):
    return composite.parse_extended_facet_records(
        body,
        0,
        len(body),
        element_count=len(FLAT),
        elements=elements,
        shipped_spans=shipped,
    )[0]


def test_the_last_record_is_read_when_its_content_proves_it() -> None:
    record = _record()
    (got,) = _read(record + COLOURS)
    assert tuple(got.refs) == TRIANGLES + POLYGON
    assert (got.triangles, got.counts, got.width) == (2, (4,), 2)
    assert got.end == len(record)


def test_a_record_before_an_escaped_header_is_not_read_at_half_width() -> None:
    """A header whose first count escapes (``01 47 ff``) is not in the list of
    ends either. The one-byte reading stops before the false header."""
    refs = (*POLYGON, 40, 41, 71, 7, 0x0141, 0x01FF)
    record = _record(refs)
    (got,) = _read(record + bytes.fromhex("0147ff3a010000") + bytes(9))
    assert (tuple(got.refs), got.width, got.end) == (refs, 2, len(record))


@pytest.mark.parametrize(
    "record",
    [
        pytest.param(
            _record(normal=(0.0, 0.6, 0.8)), id="a loop off the plane of the normal"
        ),
        pytest.param(
            _record((0x0141, 0x01FF, 7, 40, 40, 71) + POLYGON),
            id="a repeat in a triangle",
        ),
        pytest.param(
            _record((0x0141, 0x01FF, 7, 40, 41, 900) + POLYGON),
            id="a ref past the elements",
        ),
    ],
)
def test_the_last_record_stays_unread_when_its_content_does_not_hold(record) -> None:
    assert _read(record + COLOURS) == []


def test_nothing_is_read_without_the_elements_to_prove_it() -> None:
    assert _read(_record() + COLOURS, elements=None) == []


def test_the_last_record_never_covers_a_record_already_read() -> None:
    record = _record()
    inside = (len(record) - 6, len(record) - 2)
    assert _read(record + COLOURS, shipped=(inside,)) == []
