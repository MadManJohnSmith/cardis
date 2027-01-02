"""The file says how many facet records a store has (#1241, dyn-922).

``02 0a`` and a count stand before the first record, and the records follow
one another without a gap. A record that the readers by header leave out is
read when the bytes in its place are the missing records, in one way only.
"""

from __future__ import annotations

import struct

import pytest

from catpart.geometry import composite, export

COUNT = 900
END = bytes.fromhex("300404ffffffd2d2") * 4


def _record(marker, refs, *, ty=0, b3=0, b4=0, counts=(), width=2):
    head = bytes((0x01, marker))
    for bit, value in ((1, ty), (2, b3), (4, b4)):
        if marker & bit:
            head += bytes((value,)) if value < 255 else b"\xff" + struct.pack("<I", value)
    head += b"\xff" + struct.pack("<I", len(refs))
    if marker & 8:
        head += struct.pack("<fff", 0.0, 0.0, 1.0)
    return head + bytes(counts) + b"".join(r.to_bytes(width, "big") for r in refs)


#: A strip record that the reader by header takes in any place.
PLAIN = _record(0x42, (300, 301, 302, 303), b3=1, counts=(4,))
#: One byte per reference in a triangle list with a normal.
NARROW = _record(0x49, (7, 40, 41, 71, 90, 95), ty=2, width=1)
#: A header whose first count escapes: 300 triangles and one strip.
ESCAPED = _record(
    0x47, [i % COUNT for i in range(900)] + [5, 6, 7], ty=300, b3=1, counts=(3,)
)
#: The references 0x014a, 0x00ff look like the header of another record.
FALSE_HEADER = _record(0x42, (0x014A, 0x00FF, 7, 8, 9), b3=2, counts=(2, 3))


def _store(*records, declared=None, end=END):
    count = len(records) if declared is None else declared
    return b"\x3e\x00\x04\x02\x0a" + bytes((count,)) + b"".join(records) + end


def _markers(body, element_count=COUNT):
    elements = [(0, (float(i % 30), float(i // 30), 0.0)) for i in range(element_count)]
    records, _n = composite.parse_strip_records(
        body, 0, len(body), element_count, elements=elements
    )
    extended, _n = composite.parse_extended_facet_records(
        body,
        0,
        len(body),
        element_count,
        elements=elements,
        shipped_spans=composite._short_record_spans(body, len(body), records),
    )
    read = [(r[0], tuple(r[4])) for r in records]
    return [refs for _o, refs in sorted(read + [(r.offset, tuple(r.refs)) for r in extended])]


REFS = {
    PLAIN: (300, 301, 302, 303),
    NARROW: (7, 40, 41, 71, 90, 95),
    ESCAPED: (*range(900), 5, 6, 7),
    FALSE_HEADER: (0x014A, 0x00FF, 7, 8, 9),
}


@pytest.mark.parametrize("record", [NARROW, ESCAPED, FALSE_HEADER])
@pytest.mark.parametrize("place", [0, 1, 2])
def test_a_missing_record_is_read_in_any_place(record, place) -> None:
    store = [PLAIN, PLAIN]
    store.insert(place, record)
    assert _markers(_store(*store)) == [REFS[r] for r in store]


def test_records_with_no_references_count_and_draw_nothing() -> None:
    empty = _record(0x40, ())
    store = _store(PLAIN, empty, NARROW, empty, PLAIN)
    assert _markers(store) == [REFS[PLAIN], REFS[NARROW], REFS[PLAIN]]


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(_store(PLAIN, NARROW, PLAIN, declared=4), id="one record too few"),
        pytest.param(_store(PLAIN, NARROW, PLAIN, declared=2), id="one record too many"),
        pytest.param(_store(PLAIN, NARROW + b"\x00", PLAIN), id="a byte that no record has"),
        pytest.param(_store(PLAIN, PLAIN, NARROW, end=bytes(32)), id="no end of the list"),
        pytest.param(
            _store(PLAIN, _record(0x49, (7, 40, 41, 71, 90, 95), ty=1), PLAIN),
            id="counts that do not add up",
        ),
    ],
)
def test_nothing_is_read_when_the_file_does_not_agree(body) -> None:
    assert _markers(body) == [REFS[PLAIN], REFS[PLAIN]]


def test_a_reference_past_the_elements_is_not_a_record() -> None:
    assert _markers(_store(PLAIN, NARROW, PLAIN), element_count=304)[1] == REFS[NARROW]
    wide = _record(0x49, (7, 40, 41, 71, 90, 895), ty=2)
    assert len(_markers(_store(PLAIN, wide, PLAIN), element_count=304)) == 2


def test_bytes_with_two_readings_are_not_read() -> None:
    """Four triangles of one-byte references and a strip, or the same triangles
    with two-byte references over all the bytes."""
    triangles = _record(0x41, (0, 9, 1, 7, 2, 5, 0, 8, 1, 3, 2, 4), ty=4, width=1)
    strip = _record(0x42, (10, 1, 30), b3=1, counts=(3,), width=1)
    body = triangles + strip
    ends = {r.end for r in composite._readings_at(body, 0, len(body), COUNT)}
    assert ends == {len(triangles), len(body)}
    assert composite._tile_records(body, 0, len(body), None, COUNT) is None
    # The count of the file tells them apart when they are the last ones.
    store = body + END
    for number in (1, 2):
        assert len(composite._tile_records(store, 0, len(store), number, COUNT)) == number


#: Two strips of two-byte references that also read as one-byte references. The
#: end of that reading is in the middle of the record (Dev part c101493e2327).
HALF = _record(
    0x42,
    (0x0304, 0x015C, 0x0303, 0x0151, 0x0301, 0x0148, 0x02FF, 0x0151, 0x0301),
    b3=2,
    counts=(5, 4),
)


def test_the_list_corrects_a_record_read_at_half_its_width() -> None:
    """#1275: the count of the file goes before the reader by header."""
    after = _record(0x43, (20, 21, 22, 30, 31, 32), ty=1, b3=1, counts=(3,))
    refs = struct.unpack(">9H", HALF[-18:])
    assert _markers(_store(PLAIN, HALF, after)) == [
        REFS[PLAIN],
        refs,
        (20, 21, 22, 30, 31, 32),
    ]


def test_a_record_of_another_list_is_not_of_this_store() -> None:
    """#1275: the record after the points of the next store counts on those points
    (Dev part aed33a663178)."""
    other = _store(_record(0x42, (0, 1, 2, 3), b3=1, counts=(4,), width=1))
    store = _store(PLAIN, NARROW, PLAIN) + bytes(48) + other
    assert _markers(store) == [REFS[PLAIN], REFS[NARROW], REFS[PLAIN]]


def test_a_record_read_at_half_its_width_is_not_drawn_twice() -> None:
    """#1275: the half reading ends on a reference ``01 4x``, which looks like
    the start of the next record."""
    body = bytes.fromhex(
        "3e0004020a02014201ff0500000005013b032702e40204011b"
        "014402ff0a000000050502e2030001400055011401410204030001400140"
    )
    one, two = struct.unpack(">5H", body[15:25]), struct.unpack(">10H", body[35:55])
    assert _markers(body + END) == [one, two]


def test_false_counts_share_one_budget(monkeypatch) -> None:
    read = []
    real = composite.refs_oob
    monkeypatch.setattr(
        composite,
        "refs_oob",
        lambda refs, count: read.append(len(refs)) or real(refs, count),
    )
    # Each count stands before a record that ends where the list closes.
    unit, times, last = 21, 600, _record(0x42, (300, 301, 302, 303), b3=1, counts=(4,))
    body = b""
    for i in range(times):
        n = unit * (times - i) - 16
        size = struct.pack("<I", n)
        body += b"\x02\x0a\x02\x01\x44\x01\xff" + size + b"\xff" + size + bytes(5)
    body += b"\x30\x04\x04\xff" + last
    assert len(body) == unit * times + 4 + len(last)
    composite._records_counted(body, 0, len(body), [(len(body) - len(last), len(body))], COUNT)
    assert sum(read) <= 5 * len(body)



def test_a_second_counted_list_is_reported_as_unread() -> None:
    """#1900: the reading keeps the first list, and says how many it left."""
    first = _store(PLAIN, PLAIN)
    body = first + bytes(48) + _store(PLAIN, PLAIN) + bytes(48) + _store(PLAIN, NARROW)
    spans = [(6, 6 + len(PLAIN)), (6 + len(PLAIN), 6 + 2 * len(PLAIN))]
    assert composite.unread_counted_lists(body, 0, len(body), spans) == 2
    assert composite.unread_counted_lists(first, 0, len(first), spans) == 0
    warnings: list = []
    export._append_unread_lists_warning(warnings, 2)
    assert export.quality_block({"warnings": warnings})["status"] == "partial"
