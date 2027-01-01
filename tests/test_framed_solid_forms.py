"""The shorter payload forms of the framed records (``framed_solid``, dyn-935).

Each test writes a record tail byte by byte and checks the E5 payload that the
reader makes from it, or that it refuses the tail.
"""

from __future__ import annotations

import struct

import pytest

from catpart.brep import framed_solid as fs
from tests.test_framed_solid import shorts, signed

ONES = struct.pack("<2I", 1, 1)


def doubles(*values: float) -> bytes:
    return struct.pack(f"<{len(values)}d", *values)


def named(*ids: int) -> bytes:
    return fs._named(ids)


# -- shells, loops, lumps -----------------------------------------------------


def test_a_shell_with_ids_is_kept_or_rebuilt_from_its_side() -> None:
    head = bytes((0x82,))  # the count again, then what follows it
    full = head + shorts(1, 1, -1, 0)
    assert fs._shell(2, full, True) == full
    # The short form has the number of the side, the senses and one byte.
    short = head + signed(3) + shorts(1, -1) + b"\x01"
    assert fs._shell(2, short, True) == bytes((0x82,)) + shorts(3, 1, -1, 0)
    assert fs._shell(3, short, True) is None
    assert fs._shell(2, head + signed(3) + shorts(1, -1), True) is None


def test_a_shell_by_position_takes_its_number_from_the_low_bits() -> None:
    # The senses start at bit 4: the first face forward, the second reversed.
    for low, number in ((1, 1), (3, 3), (15, -1)):
        tail = bytes((low | 0x10, 0x01))
        assert fs._shell(2, tail, False) == bytes((0x82,)) + shorts(number, 1, -1, 0)
    assert fs._shell(2, b"\x02\x01", False) is None
    assert fs._shell(2, b"", False) is None


@pytest.mark.parametrize("mark", [b"\x01\x00", b"\xff\xff"])
def test_a_loop_with_ids_turns_its_edges_by_the_hand_of_the_loop(mark: bytes) -> None:
    hand = struct.unpack("<h", mark)[0]
    tail = bytes((0x81,)) + mark + shorts(1, 1, -1)
    assert fs._loop(2, tail, True) == fs._uses(1, [-hand])


def test_a_loop_with_three_packed_numbers_needs_a_hand_of_one() -> None:
    def tail(hand: int) -> bytes:
        return bytes((0x81,)) + signed(hand) + signed(0) + signed(0) + shorts(1, -1, -1)

    assert fs._loop(2, tail(-1), True) == fs._uses(1, [-1])
    assert fs._loop(2, tail(1), True) == fs._uses(1, [1])
    assert fs._loop(2, tail(2), True) is None
    assert fs._loop(2, tail(1)[:-1], True) is None
    assert fs._loop(2, bytes((0x81,)) + signed(1), True) is None
    # A count of edges that does not fit the references.
    assert fs._loop(6, tail(1), True) is None


def test_a_lump_that_counts_its_shells_is_written_as_numbers() -> None:
    assert fs._lump(2, signed(2) + signed(3), False) == struct.pack("<Ih", 2, 3)
    assert fs._lump(1, signed(2) + signed(3), False) == signed(2) + signed(3)


def test_a_long_list_of_ids_has_a_count_of_four_bytes() -> None:
    found = fs._named(range(200))
    assert found[:5] == b"\x78" + struct.pack("<I", 200)
    assert fs._named_count(200) == found[:5]
    assert len(found) == 5 + 5 * 200


# -- parameters ---------------------------------------------------------------


def test_a_parameter_has_a_number_and_a_segment_for_each_curve() -> None:
    long = doubles(2.5) + struct.pack("<i", 1) + doubles(4.0) + struct.pack("<i", 3)
    wanted = struct.pack("<I", 2) + long
    assert fs._parameter(2, long, False) == wanted
    assert fs._parameter(2, bytes((0x82,)) + long, True) == wanted
    assert fs._parameter(1, bytes((0x82,)) + long, True) is None
    # Packed, the segment takes one byte.
    packed = doubles(2.5) + signed(1) + doubles(4.0) + signed(3)
    assert fs._parameter(2, packed, False) == wanted
    assert fs._parameter(2, packed + b"\x00", False) is None
    assert (
        fs._parameter(2, doubles(2.5) + signed(-9) + doubles(4.0) + signed(3), False)
        is None
    )


# -- lines, conics, planes, offsets -------------------------------------------


def test_a_line_form_with_its_kind_in_one_or_two_bytes() -> None:
    wanted = doubles(3.0, 0.0, 0.0, 1.0, -1.0, 2.0)
    body = doubles(3.0, -1.0, 2.0)
    assert fs._line_form(0, bytes((1 << 2 | 1,)) + body, False) == wanted
    assert fs._line_form(0, struct.pack("<H", 1) + body, False) == wanted
    assert fs._line_form(0, struct.pack("<H", 2) + body, False) == doubles(
        0.0, 3.0, 1.0, 0.0, -1.0, 2.0
    )
    general = doubles(1.0, 2.0, 0.6, 0.8, 0.0, 5.0)
    assert fs._line_form(0, struct.pack("<H", 0) + general, False) == general
    assert fs._line_form(0, struct.pack("<H", 3) + body, False) is None
    assert fs._line_form(0, body, False) is None


@pytest.mark.parametrize(("form", "count"), [(fs._arc_form, 3), (fs._ellipse_form, 5)])
def test_a_conic_gets_back_the_ones_and_the_unit_that_it_leaves_out(
    form, count
) -> None:
    centre = doubles(1.0, 2.0)
    middle = doubles(*range(3, 3 + count))
    end = b"ENDBYTES"
    wanted = centre + ONES + middle + doubles(1.0) + end
    for ones in (ONES, b"\x05\x05", b""):
        # The unit is a byte, or is there in full.
        assert form(0, centre + ones + middle + b"\x01" + end, False) == wanted
        full = centre + ones + middle + doubles(1.0) + end
        # Without the ones the full form has a length that is kept as it is.
        assert form(0, full, False) == (wanted if ones else full)
        assert (
            form(0, centre + ones + middle + b"\x00" + doubles(1.0) + end, False)
            == wanted
        )
    assert form(0, wanted, False) == wanted
    assert form(0, centre + b"\x05\x05" + middle + doubles(2.0) + end, False) is None
    assert form(0, centre, False) is None


def test_a_plane_with_a_mask_fills_in_what_it_leaves_out() -> None:
    far = fs._FAR
    # Origin all zero, x axis (1, 0, 0), y axis (0, 1, 0), no limits.
    mask = 0x1000 | 0x800 | 0b111 | 0b110 << 4 | 1 << 3 | 0b101 << 8 | 1 << 7
    wanted = doubles(0, 0, 0, 1, 0, 0, 0, 1, 0, -far, far, -far, far, 1, 1)
    assert fs._masked_plane(bytes((8, mask & 0xFF, mask >> 8))) == wanted
    # With the limits: they come after the origin and the axes.
    limited = mask & ~0x1000
    tail = bytes((8, limited & 0xFF, limited >> 8)) + doubles(0.0, 2.0, 0.0, 3.0)
    assert fs._masked_plane(tail) == doubles(
        0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 2, 0, 3, 1, 1
    )
    # The same mask with its high four bits beside the byte that gives its size.
    narrow = bytes((4 | (limited >> 8) << 4, limited & 0xFF))
    assert fs._masked_plane(narrow + tail[3:]) == fs._masked_plane(tail)
    # Too few numbers, too many, and a mask without its marker bit.
    assert fs._masked_plane(tail[:-8]) is None
    assert fs._masked_plane(tail + doubles(9.0)) is None
    bare = limited & ~0x800
    assert fs._masked_plane(bytes((8, bare & 0xFF, bare >> 8)) + tail[3:]) is None
    assert fs._masked_plane(b"\x09\x00\x00") is None
    assert fs._masked_plane(b"\x08") is None


def test_an_offset_surface_has_one_base_and_a_finite_distance() -> None:
    body = doubles(2.5)
    assert fs._offset_surface(1, body, False) == body
    assert fs._offset_surface(1, b"\x01" + body, False) == body
    assert fs._offset_surface(2, body, False) is None
    assert fs._offset_surface(1, b"\x02" + body, False) is None
    assert fs._offset_surface(1, doubles(float("inf")), False) is None


# -- curves with knots ----------------------------------------------------------


def lane(
    degree: int, knots: tuple[float, ...], how: bytes = b"\x0c", base: int = 0
) -> bytes:
    """A lane by position: degree and count, how it ends, and the knots."""
    head = signed(degree) + signed(len(knots)) + how
    if how == b"\0":
        head += signed(base)
    return head + doubles(*knots) + (b"" if how == b"\x0c" else b"\x01")


@pytest.mark.parametrize("how", [b"\x0c", b"\x04", b"\0"])
def test_a_packed_lane_leaves_out_the_usual_multiplicities(how: bytes) -> None:
    tail = lane(5, (0.0, 1.0, 3.0), how, base=1)
    found = fs._lane(tail, 0, False)
    assert found == (5, (0.0, 1.0, 3.0), (6, 3, 6), 1 if how == b"\0" else 0, len(tail))
    # The end byte is needed by the forms that have it.
    if how != b"\x0c":
        assert fs._lane(tail[:-1], 0, False) is None


def test_a_lane_with_bad_knots_or_degree_is_refused() -> None:
    assert fs._lane(lane(5, (0.0, 1.0, 1.0)), 0, False) is None
    assert fs._lane(lane(16, (0.0, 1.0)), 0, False) is None
    assert fs._lane(lane(5, (0.0,)), 0, False) is None
    assert fs._lane(signed(5) + signed(2) + b"\x07", 0, False) is None
    assert fs._lane(signed(5), 0, False) is None


def test_a_lane_with_ids_has_its_multiplicities() -> None:
    def tail(*counts: int) -> bytes:
        fields = (3, 0, 0, 2, 0)
        head = b"".join(signed(v) for v in fields) + doubles(0.0, 2.0)
        return head + b"".join(signed(v) for v in counts)

    assert fs._lane(tail(4, 4), 0, True) == (3, (0.0, 2.0), (4, 4), 0, len(tail(4, 4)))
    assert fs._lane(tail(4, 0), 0, True) is None
    assert fs._lane(tail(4), 0, True) is None


def test_a_curve_of_degree_five_gets_its_full_record() -> None:
    knots = (0.0, 1.0)
    n = len(knots)
    head = lane(5, knots)
    values = doubles(*range(4 * n))
    second = doubles(*range(100, 100 + 2 * n + 2))
    wanted = (
        struct.pack("<4Ii2d2I", 5, 0, 0, n, 0, *knots, 6, 6)
        + struct.pack("<Hh", n, 0)
        + values
        + b"\x01\0"
        + second
    )
    # The count and a byte, the values, a byte, the second derivatives with the
    # two limits, and a last byte.
    body = signed(n) + b"\x00" + values + b"\x07" + second + b"\x07"
    assert len(body) == len(signed(n)) + 1 + 48 * n + 1 + 17
    assert fs._spline_form(0, head + body, False) == wanted
    assert fs._spline_form(0, head + body + b"\x00" * 5, False) is None
    assert fs._spline_form(0, lane(3, knots) + body, False) is None
    assert fs._spline_form(0, b"", False) is None


def test_a_curve_with_ids_that_is_already_whole_is_only_cut() -> None:
    whole = struct.pack("<3I", 5, 0, 0) + bytes(90)
    assert len(whole) % 60 == 42
    assert fs._spline_form(0, whole, True) == whole
    assert fs._spline_form(0, whole + b"\x00\x00", True) == whole


# -- parameters that name each number once ------------------------------------


def parameter_record(curve: int, value: float, segment: int = 1) -> tuple[int, bytes]:
    return fs.PARAMETER, named(curve) + struct.pack("<I", 1) + struct.pack(
        "<di", value, segment
    )


def arc(low: float, high: float) -> tuple[int, bytes]:
    """An arc (0x97), with its limits 32 bytes after its references."""
    return 0x97, named(1) + bytes(32) + doubles(low, high)


def line(low: float, high: float) -> tuple[int, bytes]:
    """A line (0x96), with its limits at the end."""
    return 0x96, named(1) + doubles(low, high)


def curve(*forms: int) -> tuple[int, bytes]:
    return fs._CURVE, named(*forms)


def numbers(*pairs: tuple[float, int]) -> bytes:
    return struct.pack("<I", len(pairs)) + b"".join(
        struct.pack("<di", *p) for p in pairs
    )


def test_the_limits_of_a_curve_come_from_its_record() -> None:
    records = {10: arc(1.5, 7.0), 11: line(2.0, 9.0), 12: curve(11), 13: curve(13)}
    assert (fs._limit(records, 10, False), fs._limit(records, 10, True)) == (1.5, 7.0)
    # A curve with one form ends where the form does.
    assert (fs._limit(records, 12, False), fs._limit(records, 12, True)) == (2.0, 9.0)
    # One that names itself, and a place that is not a curve, have none.
    assert fs._limit(records, 13, False) is None
    assert fs._limit(records, 99, False) is None
    # Two forms: the curve has its own limits after its references.
    two = fs._CURVE, named(10, 11) + bytes(3) + doubles(-4.0, 4.0)
    assert fs._limit({20: two}, 20, True) == 4.0
    assert fs._limit({20: (two[0], two[1][:-1])}, 20, True) is None
    # A form that is too short for its limits.
    assert fs._limit({30: (0x97, named(1) + bytes(8))}, 30, False) is None


def test_a_short_parameter_reads_its_own_numbers_and_segments() -> None:
    records = {1: curve(2), 2: line(0.0, 5.0)}
    # Curve and one form, each with a number after the byte and no segment.
    tail = b"\x00" + doubles(0.25, 0.75)
    assert fs._short_parameter(records, [1, 2], tail) == numbers((0.25, 1), (0.75, 1))
    marked = b"\x00" + doubles(0.25) + signed(2) + doubles(0.75) + signed(3)
    assert fs._short_parameter(records, [1, 2], marked) == numbers((0.25, 2), (0.75, 3))
    # One segment for two numbers goes to the one that is not a line or conic:
    # here the curve, and then the form when that is a spline.
    one = b"\x00" + doubles(0.25) + signed(2) + doubles(0.75)
    assert fs._short_parameter(records, [1, 2], one) == numbers((0.25, 2), (0.75, 1))
    records = {1: line(0.0, 5.0), 2: (0xA0, b"")}
    last = b"\x00" + doubles(0.25) + doubles(0.75) + signed(2)
    assert fs._short_parameter(records, [1, 2], last) == numbers((0.25, 1), (0.75, 2))


def test_a_short_parameter_takes_numbers_from_the_ends_of_a_form() -> None:
    records = {1: curve(2), 2: line(0.5, 5.0)}
    # The curve has the number of its first form, which is the high end of it.
    assert fs._short_parameter(records, [1, 2], bytes((0x80 | 1 << 2,))) == numbers(
        (5.0, 1), (5.0, 1)
    )
    # The curve is before or after the ends that it does not give.
    assert fs._short_parameter(records, [1, 2], bytes((1 << 4 | 2 << 2,))) == numbers(
        (fs._AFTER[0], fs._AFTER[1]), (0.5, 1)
    )
    assert fs._short_parameter(records, [1, 2], bytes((2 << 4 | 1 << 2,))) == numbers(
        (fs._BEFORE[0], fs._BEFORE[1]), (5.0, 1)
    )


def test_a_short_parameter_that_does_not_fit_is_refused() -> None:
    records = {1: curve(2), 2: line(0.5, 5.0)}
    assert fs._short_parameter(records, [1], b"\x00") is None
    assert fs._short_parameter(records, [1, 2], b"") is None
    # A form says 3, a two-form byte on one form, and the shared number given twice.
    assert fs._short_parameter(records, [1, 2], bytes((3 << 2,))) is None
    assert fs._short_parameter(records, [1, 2], b"\x01") is None
    assert (
        fs._short_parameter(records, [1, 2], bytes((0x80 | 1 << 4 | 1 << 2,))) is None
    )
    # Numbers that are missing, and a segment that is not a number of one byte.
    assert fs._short_parameter(records, [1, 2], b"\x00" + doubles(0.25)) is None
    bad = b"\x00" + doubles(0.25) + b"\x02" + doubles(0.75) + signed(1)
    assert fs._short_parameter(records, [1, 2], bad) is None
    # The end of a form that is not there.
    assert fs._short_parameter({}, [1, 2], bytes((1 << 4 | 1 << 2,))) is None


def test_the_open_end_of_a_curve_gets_its_number() -> None:
    form = line(0.5, 5.0)
    records = {2: form, 7: (fs.PARAMETER, named(2) + numbers(fs._AFTER))}
    fs._close(records, 7, [2])
    assert records[7][1] == named(2) + numbers((5.0, 1))
    records = {2: form, 7: (fs.PARAMETER, named(2) + numbers(fs._BEFORE))}
    fs._close(records, 7, [2])
    assert records[7][1] == named(2) + numbers((0.5, 1))
    # A number that is set, a record that is not a parameter, and no curve.
    for records, ids in (
        ({2: form, 7: (fs.PARAMETER, named(2) + numbers((1.0, 1)))}, [2]),
        ({2: form, 7: (fs.EDGE, named(2))}, [2]),
        ({2: form, 7: (fs.PARAMETER, named(2) + numbers(fs._AFTER))}, []),
        ({7: (fs.PARAMETER, named(2) + numbers(fs._AFTER))}, [2]),
        ({7: (fs.PARAMETER, named(2) + b"\x01")}, [2]),
    ):
        before = dict(records)
        fs._close(records, 7, ids)
        assert records == before


# -- edges --------------------------------------------------------------------


def test_an_edge_gets_its_curve_and_goes_the_way_of_its_parameter() -> None:
    records = {
        3: (fs.PARAMETER, named(1) + numbers((2.0, 1))),
        4: (fs.PARAMETER, named(1) + numbers((8.0, 1))),
        5: (fs.PARAMETER, named(2) + numbers((8.0, 1))),
        10: (fs.EDGE, named(20, 21, 3, 4)),
        11: (fs.EDGE, named(20, 21, 4, 3)),
        # Ends on two curves: without a curve it goes, with one it stays.
        12: (fs.EDGE, named(20, 21, 3, 5)),
        13: (fs.EDGE, named(9, 20, 21, 3, 5)),
        14: (fs.EDGE, named(20, 21, 3)),
        15: (fs.EDGE, named(20, 21, 3, 99)),
    }
    fs._edges(records)
    assert records[10][1] == named(1, 20, 21, 3, 4)
    assert records[11][1] == named(1, 21, 20, 3, 4)
    assert 12 not in records and 15 not in records
    assert records[13][1] == named(9, 20, 21, 3, 5)
    assert records[14][1] == named(20, 21, 3)
