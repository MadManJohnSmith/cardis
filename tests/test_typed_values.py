"""Typed values of framed object streams, on synthetic streams.

The repo writes no framed stream, so the fixtures build one from the measured
layout (docs/format/parametric-records.md section 7).
"""

import random
import struct

import pytest

from catpart.parametric import scan_spec_tree, scan_typed_values
from catpart.parametric.typed_values import signature_parameters

FE = b"\xfe"
DOUBLE, TRUTH, BYTES, ENUM, TEXT = 0x07, 0x08, 0x0A, 0x11, 0x12
MAGNITUDE, INT = 0x15, 0x1C
LIST, EXTENDED = 0x20, 0x10000


def integer(value):
    if 0 <= value < 0x50:
        return bytes((0x81 + value,))
    if 0 <= value < 0x1400:
        return bytes((0xD1 + (value >> 8), value & 0xFF))
    return b"\x80" + struct.pack("<i", value)


def real(value):
    short = {1.0: b"\xe7", 0.0: b"\xe8", -1.0: b"\xe9"}
    return short.get(value) or b"\xe6" + struct.pack("<d", value)


def chunk(kind, payload):
    return bytes((0x7C, kind)) + struct.pack("<I", len(payload) + 6) + payload


class Stream:
    """Builds one framed stream; strings enter the pool on first use."""

    def __init__(self, version=0xA0, sealed=False):
        self.version, self.sealed = version, sealed
        self.pool, self.objects = ["catalogManager", ""], []
        self.links = []

    def text(self, value):
        if value not in self.pool:
            self.pool.append(value)
        index = self.pool.index(value)
        if index <= 201:
            return bytes((0x34 + index,))
        return b"\x32" + struct.pack("<I", index + 1)

    def attribute(self, name, code, payload, flags=0, extra=b""):
        word = 0xC0 | code << 8 | flags
        size = 3 if word > 0xFFFF else 2
        lead = b"\xe9" if size == 3 else b"\xe8"
        head = self.text(name) + integer(900) + lead + word.to_bytes(size, "little")
        return head + self.text("") + payload + extra + FE

    def add(
        self,
        name,
        type_text="Feature",
        attributes=b"",
        literal=None,
        number=None,
        owner=None,
        ident=None,
    ):
        """Adds an object; ``owner`` is an id, or the bytes of a link record."""
        ident = len(self.objects) + 1 if ident is None else ident
        mark = b"\xea" + struct.pack("<I", ident)
        seal = integer(70000) + b"\x00"
        if self.version >= 0xA0:
            flags = b"\x00\x04" if number is None else b"\x00\x08"
            header = flags + self.text(type_text) + self.text(name) + mark + seal
            header += b"" if number is None else integer(number)
        else:
            flags = b"\x04\x00" if number is None else b"\x05\x00"
            header = self.text(name) + integer(0) * 3 + seal + flags
            header += (b"" if number is None else integer(number)) + mark
        self.links.append(owner if isinstance(owner, bytes) else self.link(owner))
        body = chunk(0x06, header) + chunk(0x07, attributes + FE)
        if literal is not None:
            body += literal
        if self.sealed:
            body += integer(70000) + b"\x00"
        form = b"\x00" if literal is None else b"\x02"
        self.objects.append(chunk(0x05, form + body))

    def link(self, owner):
        """The head of a link record: a class number, then the owner."""
        if self.version < 0x9F:
            return b"\x24" + (FE if owner is None else integer(owner)) + FE
        newer = self.version >= 0xA4
        bits = (4 if newer else 2) | (0 if owner is None else 0x10)
        head = bytes((bits,)) + (b"\x01" if newer else b"") + integer(5)
        return head + (b"" if owner is None else integer(owner))

    def literal(self, name, type_text, code, payload, is_set=True, **place):
        kind = FE if type_text is None else self.text(type_text)
        value = integer(3) + integer(code) + integer(int(is_set)) + kind + payload
        self.add(name, type_text or "Any", literal=value, **place)

    def build(self):
        items = b""
        links = b"".join(chunk(0x09, x + chunk(0x0A, FE)) for x in self.links)
        for value in self.pool:
            raw = value.encode()
            if len(raw) < 0x31:
                items += bytes((len(raw) + 1,)) + raw
            else:
                items += b"\x00" + struct.pack("<I", len(raw)) + raw
        return (
            b"OSMX"
            + bytes((self.version, 0x82))
            + b"NOTHING built on a date\xe7\x04"
            + chunk(0x0C if self.sealed else 0x03, FE)
            + integer(111)
            + chunk(0x04, b"".join(self.objects) + b"\xde")
            + chunk(0x08, links)
            + chunk(0x0B, b"")
            + FE
            + chunk(0x02, integer(len(self.pool)) + items)
        )


@pytest.mark.parametrize("sealed", [False, True])
def test_literals_carry_type_value_and_flag(sealed):
    stream = Stream(sealed=sealed)
    stream.literal("Depth", "LENGTH", MAGNITUDE, real(12.5))
    stream.literal("Ratio", "Real", DOUBLE, real(-1.0), is_set=False)
    stream.literal("Nb1", "Integer", INT, integer(70000))
    stream.literal("Count", None, INT, integer(-1))
    stream.literal("Material", "String", TEXT, stream.text("Steel A42"))
    stream.literal("Limit", "PrismLimitType", ENUM, integer(3))
    result = scan_typed_values(b"junk" + stream.build() + b"junk")
    assert [
        (v.name, v.kind, v.type_name, v.value, v.is_set) for v in result.literals()
    ] == [
        ("Depth", "magnitude", "LENGTH", 12.5, True),
        ("Ratio", "real", "Real", -1.0, False),
        ("Nb1", "integer", "Integer", 70000, True),
        ("Count", "integer", None, -1, True),
        ("Material", "string", "String", "Steel A42", True),
        ("Limit", "enumeration", "PrismLimitType", 3, True),
    ]
    assert (result.streams, result.streams_skipped, result.unparsed) == (1, 0, 0)


def test_attributes_of_every_kind_and_lists():
    s = Stream()
    attributes = (
        s.attribute("Angle", DOUBLE, real(90.5))
        + s.attribute("Flip", TRUTH, integer(1))
        + s.attribute("Mode", INT, integer(4))
        + s.attribute("Alias", TEXT, s.text("Línea 1"))
        + s.attribute("Blob", BYTES, integer(3) + b"\x81\xfe\xfe\xfe", LIST)
        + s.attribute("Absent", DOUBLE, FE)
        + s.attribute("Empty", INT, integer(0), LIST)
        + s.attribute("Axis", DOUBLE, integer(3) + b"\x81\xe7\xe8\xe9", LIST)
    )
    s.add("Sketch.1", attributes=attributes)
    result = scan_typed_values(s.build())
    assert [(v.name, v.kind, v.value) for v in result.values] == [
        ("Angle", "real", 90.5),
        ("Flip", "boolean", True),
        ("Mode", "integer", 4),
        ("Alias", "string", "Línea 1"),
        ("Empty", "integer", ()),
        ("Axis", "real", (1.0, 0.0, -1.0)),
    ]
    assert result.unparsed == 0


def test_extended_attribute_keeps_the_record_after_it_aligned():
    s = Stream()
    limits = integer(7) + integer(0) * 4 + integer(-2) + s.text("") + s.text("Unit")
    limits += integer(1) + real(2.0) + integer(0)
    s.add(
        "Bend",
        attributes=s.attribute("Level", INT, integer(2), EXTENDED, limits)
        + s.attribute("After", INT, integer(9)),
    )
    values = scan_typed_values(s.build()).values
    assert [(v.name, v.value) for v in values] == [("Level", 2), ("After", 9)]


def test_references_past_the_one_byte_range():
    s = Stream()
    for index in range(260):
        s.text(f"filler-{index}")
    for index in (199, 200, 250):
        s.literal(f"filler-{index}", "Integer", INT, integer(index))
    values = scan_typed_values(s.build()).values
    assert [(v.name, v.value) for v in values] == [
        ("filler-199", 199),
        ("filler-200", 200),
        ("filler-250", 250),
    ]


def test_oldest_header_names_the_object_only():
    s = Stream(version=0x9D)
    s.literal("Radius", "LENGTH", MAGNITUDE, real(1.0))
    (value,) = scan_typed_values(s.build()).values
    assert (value.name, value.type_name, value.value) == ("Radius", "LENGTH", 1.0)


def test_relation_text_and_signature():
    s = Stream()
    body = "if #1_ > #2_ { #1_ = #2_ } " * 4
    signature = "(#1_ :  #In LENGTH,#2_ :  #In LENGTH) : VoidType\n"
    attributes = s.attribute("body", TEXT, s.text(body))
    s.add(
        "Formula.1",
        attributes=attributes + s.attribute("param", TEXT, s.text(signature)),
    )
    s.add("NotARelation", attributes=attributes)  # a body with no signature
    (relation,) = scan_typed_values(s.build()).relations
    assert (relation.name, relation.body) == ("Formula.1", body)
    assert signature_parameters(relation.signature) == (1, 2)


def test_a_record_that_does_not_close_is_counted_not_guessed():
    s = Stream()
    s.literal("Bad", "LENGTH", MAGNITUDE, real(3.5) + b"\x00")
    s.add("BadFlag", attributes=s.attribute("Flip", TRUTH, integer(2)))
    s.literal("Good", "LENGTH", MAGNITUDE, real(4.5))
    result = scan_typed_values(s.build())
    assert [v.name for v in result.values] == ["Good"]
    assert result.unparsed == 2


def test_a_stray_magic_before_a_stream_does_not_repeat_its_values():
    s = Stream()
    s.literal("Depth", "LENGTH", MAGNITUDE, real(12.5))
    result = scan_typed_values(b"OSMX\xa0" * 3 + s.build())
    assert [v.value for v in result.values] == [12.5]
    assert (result.streams, result.streams_skipped) == (1, 3)


def test_damaged_text_count_and_object_tag_give_no_value():
    s = Stream()
    s.literal("Material", "String", TEXT, s.text("Steel"))
    s.add("List", attributes=s.attribute("A", INT, b"\x80\xff\xff\xff\xff\x81", LIST))
    s.literal("Good", "LENGTH", MAGNITUDE, real(4.5))
    result = scan_typed_values(s.build().replace(b"Steel", b"Ste\xffl"))
    assert [v.name for v in result.values] == ["Good"]
    assert result.unparsed == 2
    damaged = scan_typed_values(s.build().replace(b"\x7c\x06", b"\x7c\x66"))
    assert (damaged.values, damaged.unparsed) == ((), 3)


def test_each_record_check_refuses_a_value():
    s = Stream()
    s.literal("Zero", "String", TEXT, b"\x32" + struct.pack("<I", 0))
    s.literal("Other", "LENGTH", MAGNITUDE, real(1.0))
    s.objects[-1] = s.objects[-1].replace(
        integer(1) + s.text("LENGTH") + b"\xe7", integer(2) + s.text("LENGTH") + b"\xe7"
    )
    s.add("Any", "ANGLE", literal=integer(3) + integer(INT) + integer(1) + s.text("MASS") + integer(5))
    s.add("Open", attributes=s.attribute("Mode", INT, integer(4)))
    # The attribute chunk ends in something other than the closing marker.
    s.objects[-1] = s.objects[-1][:-1] + integer(0)
    result = scan_typed_values(s.build())
    assert (result.values, result.unparsed) == ((), 4)


def test_a_pool_or_object_table_that_does_not_close_skips_the_stream():
    s = Stream()
    s.literal("Depth", "LENGTH", MAGNITUDE, real(12.5))
    data = s.build()
    count = chunk(0x02, integer(len(s.pool)))[6:]
    at = data.rindex(b"\x7c\x02") + 6
    wrong_count = data[:at] + integer(len(s.pool) + 1) + data[at + len(count) :]
    # Chunk 08 holds the link records here, so match its tag alone.
    assert data.count(b"\xde\x7c\x08") == 1
    no_end_mark = data.replace(b"\xde\x7c\x08", b"\xdf\x7c\x08")
    for damaged in (wrong_count, no_end_mark):
        result = scan_typed_values(damaged)
        assert (result.values, result.streams_skipped) == ((), 1)


def test_truncated_or_mutated_streams_never_raise():
    s = Stream(sealed=True)
    s.literal("Depth", "LENGTH", MAGNITUDE, real(12.5))
    s.add("Sketch.1", attributes=s.attribute("Mode", INT, integer(4)))
    data = s.build()
    for cut in range(len(data)):
        assert scan_typed_values(data[:cut]).values == ()
    generator = random.Random(83)
    for _ in range(3000):
        mutated = bytearray(data)
        for _ in range(3):
            mutated[generator.randrange(len(data))] = generator.randrange(256)
        scan_typed_values(mutated)


def labels(values):
    return {
        v.name: None if v.owners is None else [o.label for o in v.owners]
        for v in values
    }


@pytest.mark.parametrize("version", [0x9D, 0x9F, 0xA0, 0xA1, 0xA4, 0xA5])
def test_owners_name_every_object_above_a_value(version):
    s = Stream(version=version, sealed=version >= 0xA4)
    s.add("Part1", "MechanicalPart")
    s.add("HybridBody", owner=1, number=1)
    for number in (1, 2):
        s.add("Pad", "Pad", number=number, owner=2)
    length = ("LENGTH", MAGNITUDE)
    s.literal("First", *length, real(15.0), owner=3)
    s.literal("Second", *length, real(30.0), owner=4)
    s.add(
        "Hole",
        number=7,
        owner=2,
        attributes=s.attribute("MMAlias", TEXT, s.text("D 6")),
    )
    s.literal("Diameter", *length, real(6.0), owner=7)
    s.literal("Loose", *length, real(1.0))
    data = s.build()
    values = scan_typed_values(data, owners=True).values
    assert labels(values) == {
        "First": ["Pad.1", "HybridBody.1", "Part1"],
        "Second": ["Pad.2", "HybridBody.1", "Part1"],
        "MMAlias": ["D 6", "HybridBody.1", "Part1"],
        "Diameter": ["D 6", "HybridBody.1", "Part1"],
        "Loose": [],
    }
    assert set(labels(scan_typed_values(data).values).values()) == {None}


def test_link_record_forms():
    """The optional fields that stand before the owner do not move it."""
    blob = b"\xe5" + struct.pack("<I", 3) + b"\xfe\xfe\xfe" + integer(4)
    elsewhere = b"\xf6" + bytes(16) + integer(1)
    owner = integer(1)
    forms = {
        0x9D: [b"\x04\xfd" + integer(40) + owner + FE, b"\x24" + owner + owner],
        0xA0: [b"\x1a" + integer(5) + integer(-1) + owner, b"\x16\x85" + blob + owner],
        0xA4: [b"\x54\x01\x85" + owner + owner, b"\x14\x00" + blob + owner],
    }
    for version, heads in forms.items():
        s = Stream(version=version)
        s.add("Part1")
        for index, head in enumerate(heads):
            s.literal(f"V{index}", "Integer", INT, integer(1), owner=head)
        outside = s.link(1)[:-1] if version >= 0x9F else b"\x24"
        outside += elsewhere + (b"" if version >= 0x9F else FE)
        s.literal("Outside", "Integer", INT, integer(1), owner=outside)
        found = labels(scan_typed_values(s.build(), owners=True).values)
        assert found == {"V0": ["Part1"], "V1": ["Part1"], "Outside": []}


def test_links_that_do_not_resolve_give_no_owner():
    def scan(change):
        s = Stream()
        s.add("Part1")
        s.add("Sketch", number=1, owner=1)
        s.literal("Radius", "LENGTH", MAGNITUDE, real(2.0), owner=2)
        change(s)
        (value,) = scan_typed_values(s.build(), owners=True).values
        assert value.value == 2.0
        return labels([value])["Radius"]

    def link(index, owner):
        return lambda s: s.links.__setitem__(index, s.link(owner))

    assert scan(lambda s: None) == ["Sketch.1", "Part1"]
    assert scan(link(1, 99)) is None  # an owner that is not there
    assert scan(link(0, 2)) is None  # a cycle
    assert scan(link(2, 3)) is None  # its own owner
    assert scan(lambda s: s.add("Other", ident=2)) is None  # two with one id
    assert scan(lambda s: s.links.pop()) is None  # fewer records than objects
    assert scan(lambda s: s.links.append(s.link(1))) is None  # more records
    assert scan(lambda s: s.links.__setitem__(2, s.link(2) + FE)) is None


def test_a_long_owner_chain_is_refused_in_linear_work():
    s = Stream()
    for index in range(3000):
        s.add("Body", owner=index or None)
    s.literal("Deep", "Integer", INT, integer(1), owner=3000)
    s.literal("Near", "Integer", INT, integer(1), owner=2)
    values = scan_typed_values(s.build(), owners=True).values
    assert labels(values) == {"Deep": None, "Near": ["Body", "Body"]}


def test_damaged_links_never_raise():
    s = Stream(sealed=True, version=0xA4)
    s.add("Part1")
    s.add("Sketch", number=1, owner=1, attributes=s.attribute("Mode", INT, integer(4)))
    s.literal("Radius", "LENGTH", MAGNITUDE, real(2.0), owner=2)
    data = s.build()
    for cut in range(len(data)):
        scan_typed_values(data[:cut], owners=True)
    generator = random.Random(84)
    for _ in range(4000):
        mutated = bytearray(data)
        for _ in range(3):
            mutated[generator.randrange(len(data))] = generator.randrange(256)
        plain = scan_typed_values(mutated)
        owned = scan_typed_values(mutated, owners=True)
        assert repr([v.value for v in owned.values]) == repr(
            [v.value for v in plain.values]
        )
        assert owned.unparsed == plain.unparsed


def test_the_spec_tree_reader_sees_no_value_in_a_framed_stream():
    """The gap this reader closes: there the names have no value beside them."""
    s = Stream()
    s.literal("Hole_Depth", "LENGTH", MAGNITUDE, real(12.5))
    data = s.build()
    assert scan_spec_tree(data).parameters() == ()
    assert scan_typed_values(data).values[0].value == 12.5
