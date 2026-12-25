"""The last multi-primitive record of a store, when it ends on no header.

A record's references can hold byte patterns that look like a record header.
Inside the store the true end is then the later header the record ends on
(#65). The last record has no later header: the store goes on with its next
list, here the 8-byte colour entries that measured parts carry (#1186).
"""

from __future__ import annotations

import math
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


def _record(refs=TRIANGLES + POLYGON, normal=(0.0, 0.0, 1.0), ty=2, counts=(4,)):
    head = bytes((0x01, 0x4F, ty, 0, len(counts), 0xFF)) + struct.pack("<I", len(refs))
    body = struct.pack(">%dH" % len(refs), *refs)
    return head + struct.pack("<fff", *normal) + bytes(counts) + body


def _read(body, elements=FLAT, shipped=(), element_count=len(FLAT)):
    return composite.parse_extended_facet_records(
        body,
        0,
        len(body),
        element_count=element_count,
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
        pytest.param(
            _record(normal=(math.nan, 0.0, 1.0)), id="a normal that is not a number"
        ),
        pytest.param(_record(normal=(math.inf, 0.0, 1.0)), id="an infinite normal"),
        pytest.param(_record(normal=(0.0, 0.0, 0.0)), id="a normal of length zero"),
        pytest.param(
            _record((0x0141, 0x01FF, 7, 40, 41, 71, 90, 95), counts=(2,)),
            id="a loop of two references",
        ),
        # A false header in the bytes of the normal, before a record with no refs.
        pytest.param(
            _record(
                (),
                normal=struct.unpack("<fff", b"\x01\x41\x01\xff" + bytes(8)),
                ty=0,
                counts=(),
            ),
            id="no references",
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


#: Two ways to lose a real record behind a small one with no normal. Any byte
#: is a reference inside 900 elements, so its bounds prove nothing.
SMALL = bytes((0x01, 0x43, 1, 1, 0xFF)) + struct.pack("<I", 6) + bytes((3,))
REAL = _record((0x0141, 0x01F0, 7, 40, 41, 71) + POLYGON)


def test_a_false_header_does_not_cover_the_record_behind_it() -> None:
    (got,) = _read(SMALL + bytes((0x10, 0x11, 0x12)) + REAL)
    assert (got.offset, got.marker, got.width) == (len(SMALL) + 3, 0x4F, 2)


def test_a_clean_narrow_reading_wins_over_one_that_ends_on_no_header() -> None:
    body = SMALL + bytes((1, 2, 3, 4, 5, 6)) + bytes((0, 7)) + REAL
    first, second = _read(body, element_count=20_000)
    assert (tuple(first.refs), first.width) == ((1, 2, 3, 4, 5, 6), 1)
    assert (second.marker, tuple(second.refs[6:])) == (0x4F, POLYGON)


def test_a_flat_loop_beside_a_normal_does_not_save_a_false_header() -> None:
    """The store of the third review: a false ``0x4f`` before a real ``0x43``."""
    body = bytes.fromhex(
        "014f020001ff0900000000000000000000000000803f03cd4a01430100ff03000000c66524"
    )
    grid = [(0, (float(i % 200), float(i // 200), 0.0)) for i in range(20_000)]
    (got,) = _read(body, elements=grid, element_count=len(grid))
    assert (got.offset, got.marker, tuple(got.refs)) == (25, 0x43, (0xC6, 0x65, 0x24))


@pytest.mark.parametrize(
    "tail",
    [
        # The store of the fourth review: the first loop repeats 0x02.
        "014f000002ff0900000000000000000000000000803f05042d4e0225025b51d5eb",
        # The same record with a loop of two and a loop of seven.
        "014f000002ff0900000000000000000000000000803f02072d4e0225035b51d5eb",
    ],
)
def test_the_record_behind_can_have_a_loop_that_draws_nothing(tail) -> None:
    body = bytes.fromhex("a1c96101430101ff07000000041943463b34573bf8" + tail)
    grid = [(0, (float(i % 200), float(i // 200), 0.0)) for i in range(20_000)]
    got = _read(body, elements=grid, element_count=len(grid))
    assert [(r.offset, r.end, r.width) for r in got] == [(3, 20, 1), (21, 54, 1)]


def test_a_loop_with_a_repeat_that_ends_on_a_header_stays() -> None:
    """The later forms of the counts read it; the last resort comes after them."""
    body = bytes.fromhex(
        "014f000001ff0400000000000000000000000000803f0415151617" + "01430100ff99000000"
    )
    grid = [(0, (float(i % 200), float(i // 200), 0.0)) for i in range(20_000)]
    (got,) = _read(body, elements=grid, element_count=len(grid))
    assert (tuple(got.refs), got.width, got.end) == ((21, 21, 22, 23), 1, 27)


@pytest.mark.parametrize(
    "table",
    [
        pytest.param(b"\xff" + struct.pack("<I", 300), id="an escaped count"),
        pytest.param(struct.pack(">H", 300), id="a two-byte count"),
    ],
)
def test_the_record_behind_can_have_a_long_count(table) -> None:
    real = bytes((0x01, 0x47, 0, 0, 1, 0xFF)) + struct.pack("<I", 300) + table
    real += struct.pack(">300H", *range(100, 400))
    (got,) = _read(SMALL + bytes((0x10, 0x11, 0x12)) + real)
    assert (got.offset, got.counts) == (len(SMALL) + 3, (300,))


def test_a_record_without_a_normal_covers_a_false_header_of_its_own() -> None:
    refs = (0x0141, 0x01FF, 7, 40, 41, 71)
    record = SMALL + struct.pack(">6H", *refs)
    (got,) = _read(record + COLOURS)
    assert (tuple(got.refs), got.width, got.end) == (refs, 2, len(record))


def test_false_headers_cannot_ask_for_the_same_proof_without_end(monkeypatch) -> None:
    read = []
    real = composite.refs_oob
    monkeypatch.setattr(
        composite,
        "refs_oob",
        lambda refs, count: read.append(len(refs)) or real(refs, count),
    )
    n = 2000
    header = bytes((0x01, 0x47, 0, 0, 1, 0xFF)) + struct.pack("<I", n)
    # The counts of each header escape to ``n``: every one asks for a proof.
    body = (header + b"\xff" + struct.pack("<I", n)) * 1000
    assert _read(body) == []
    assert sum(read) <= 4 * len(body)


# The four points of a later review of #1186 (#1275), in stores with no count of
# their records. In a large element space almost any two bytes are a reference.
MANY = [(0, (float(i % 256), float(i // 256), 0.0)) for i in range(65_400)]


def _words(body):
    return struct.unpack(">%dH" % (len(body) // 2), body)


def test_a_reading_does_not_cover_a_record_whose_count_escapes() -> None:
    """The header 01 47 ff is in no list of headers."""
    inner = bytes.fromhex("0147ff020000000100ff0900000003") + bytes(range(11, 20))
    refs = TRIANGLES + _words(inner) + POLYGON
    body = _record(refs, ty=2 + len(inner) // 6) + COLOURS
    (got,) = _read(body, MANY, element_count=len(MANY))
    assert (got.offset, got.triangles) == (body.index(inner[:3]), 2)


def test_a_repeat_between_strips_stays_where_the_list_closes() -> None:
    refs = (5, 6, 5, 7, 8, 9, 10, 11)
    record = bytes.fromhex("01430002ff080000000404") + bytes(refs)
    body = record + bytes.fromhex("300404ff014202ff") * 4
    (got,) = _read(body, MANY, element_count=len(MANY))
    assert (got.width, tuple(got.refs)) == (1, refs)


def test_a_header_with_no_references_inside_does_not_stop_the_record() -> None:
    refs = (7, *_words(bytes.fromhex("01430000ff000000")), 40) + POLYGON
    (got,) = _read(_record(refs) + COLOURS, MANY, element_count=len(MANY))
    assert tuple(got.refs) == refs


def test_a_loop_that_nobody_can_measure_proves_nothing() -> None:
    """The first element has no point, and none before it to copy."""
    record = _record(TRIANGLES + (0, 95, 245, 240)) + COLOURS
    assert len(_read(record)) == 1
    assert _read(record, [(1, None), *FLAT[1:]]) == []
