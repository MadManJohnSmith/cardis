"""Typed values of the framed object streams: integers, strings, truth values.

:mod:`catpart.parametric.spec_tree` reads float64 values that sit beside an
inline name.  The framed writer generation stores no inline name: a stream
carries one string pool, and every name, type and text value is a reference
into it.  This module walks that stream by its own length fields and decodes
the typed values.  The measurements are in
``docs/evidence/2027-01-01-typed-parameter-values.md``; the layout is in
``docs/format/parametric-records.md`` section 7.

``scan_typed_values(data, owners=True)`` also says which feature holds each
value.  After the objects a stream stores one link record per object, in the
same order, and the record names the object that owns it; see
``docs/evidence/2027-01-01-typed-value-owners.md``.

Nothing is searched for inside a stream.  Every chunk, attribute record and
literal must end exactly where the enclosing length says; an object whose
records do not is counted in ``unparsed`` and yields no guessed value.  A
stream whose chunk chain does not close is skipped and counted.

The decoder is Python only: the Rust twin decodes ``scan_spec_tree``, whose
output this module does not change.  It never raises on malformed input.
"""

from __future__ import annotations

import dataclasses
import re
import struct
from typing import NamedTuple

KIND_REAL = "real"
KIND_MAGNITUDE = "magnitude"
KIND_INTEGER = "integer"
KIND_BOOLEAN = "boolean"
KIND_ENUMERATION = "enumeration"
KIND_STRING = "string"

SOURCE_LITERAL = "literal"
SOURCE_ATTRIBUTE = "attribute"

#: Type codes, the second byte of an attribute's type word.  The codes that
#: also head a literal mean the same there.
_DOUBLE, _TRUTH, _BYTES, _ENUM, _TEXT = 0x07, 0x08, 0x0A, 0x11, 0x12
_MAGNITUDE, _LINK, _INT, _PATH = 0x15, 0x18, 0x1C, 0x1D
#: Attribute codes only ever seen with an absent value: links between
#: objects, whose targets are stored elsewhere in the stream.
_ATTRIBUTE_KINDS = {
    _DOUBLE: KIND_REAL,
    _TRUTH: KIND_BOOLEAN,
    _TEXT: KIND_STRING,
    _INT: KIND_INTEGER,
}
_LITERAL_KINDS = {
    _DOUBLE: KIND_REAL,
    _ENUM: KIND_ENUMERATION,
    _TEXT: KIND_STRING,
    _MAGNITUDE: KIND_MAGNITUDE,
    _INT: KIND_INTEGER,
}
_LIST_FLAG = 0x20
_EXTENDED_FLAG = 0x10000

_STREAM_MAGIC = b"OSMX"
_ABSENT = 0xFE
_SHORT_REF_BASE = 0x34
_LONG_REF = 0x32
#: The stream header (version text, then a ``7c 03`` or ``7c 0c`` chunk) is at
#: most this long; the corpus maximum is far below it.
_HEADER_WINDOW = 400
#: From this stream version on, an object header names its type and itself;
#: before it, itself only.
_TWO_TEXT_VERSION = 31
#: From this version on, a link record opens with a byte of presence bits;
#: before it, that byte also holds the class number in its high half.
_LINK_BITS_VERSION = 30
#: From this version on, a byte after the presence bits says whether the class
#: is a number or a link.
_CLASS_FORM_VERSION = 35
#: The attribute that holds the display name of an object.
_ALIAS = "MMAlias"
#: Owner chains longer than this give no owner.  The corpus maximum is 13; the
#: limit ends cycles and keeps the scan linear on damaged input.
_OWNER_DEPTH = 64
#: The object form byte of an object with records and no value.
_PLAIN_OBJECT = 0
#: The object form byte of a literal: a typed value follows its attributes.
_LITERAL_OBJECT = 2
_SIGNATURE_PARAMETER = re.compile(r"#(\d+)_\s*:")


class _Malformed(Exception):
    """A record that does not follow the measured layout."""


@dataclasses.dataclass(frozen=True)
class ValueOwner:
    """One object that holds a value, or holds its holder.

    ``number`` is the instance number the file stores beside ``name``, for
    the types that have one.  ``alias`` is the stored display name of an
    object that has its own.  ``type_name`` is ``None`` in the oldest layouts.
    ``offset`` is the first byte of the object.
    """

    name: str
    number: int | None
    type_name: str | None
    alias: str | None
    offset: int

    @property
    def label(self) -> str:
        """The alias, or the name with its number: ``Sketch.2``."""
        if self.alias:
            return self.alias
        return self.name if self.number is None else f"{self.name}.{self.number}"


@dataclasses.dataclass(frozen=True)
class TypedValue:
    """One decoded value.

    ``type_name`` is the stored type text of a literal (``LENGTH``,
    ``Integer``, ``PrismLimitType``) and ``None`` when none is stored.
    ``is_set`` is a literal's own flag; an unset literal keeps the stored
    default in ``value``.  A list attribute has a tuple as ``value``.
    ``offset`` is the first byte of the record.

    ``owners`` is the chain of objects that hold the value, nearest first, up
    to the part (``Limit.1``, ``Pad.2``, ``HybridBody.1``, ``Part1``).  For an
    attribute the first one is the object that carries it.  It is ``None``
    when it was not asked for or the links do not resolve.
    """

    name: str
    kind: str
    type_name: str | None
    value: float | int | str | tuple
    is_set: bool
    source: str
    offset: int
    owners: tuple[ValueOwner, ...] | None = None
    #: For a literal double stored in full, the first of its 8 bytes.
    payload: int | None = dataclasses.field(default=None, compare=False)


@dataclasses.dataclass(frozen=True)
class Relation:
    """One relation: its expression and the signature that declares it."""

    name: str
    body: str
    signature: str
    offset: int


@dataclasses.dataclass(frozen=True)
class TypedValues:
    """What the framed streams of one file hold, in byte order."""

    values: tuple[TypedValue, ...]
    relations: tuple[Relation, ...]
    streams: int
    streams_skipped: int
    unparsed: int

    def literals(self) -> tuple[TypedValue, ...]:
        """The literal objects: one value each, with a stored type."""
        return tuple(v for v in self.values if v.source == SOURCE_LITERAL)


class _Stream(NamedTuple):
    """One framed stream: its layout version and where its objects lie."""

    version: int
    sealed: bool
    objects: list[tuple[int, int]]
    pool: list[str]
    links: tuple[int, int]


class _Cursor:
    """A reader over ``data[pos:end]`` that refuses to cross ``end``."""

    def __init__(self, data: bytes, pos: int, end: int, pool: list[str]):
        self.data, self.pos, self.end, self.pool = data, pos, end, pool

    def take(self, count: int) -> bytes:
        if count < 0 or self.pos + count > self.end:
            raise _Malformed
        chunk = self.data[self.pos : self.pos + count]
        self.pos += count
        return chunk

    def byte(self) -> int:
        return self.take(1)[0]

    def absent(self) -> bool:
        """Consume an absent marker if one is next."""
        if self.pos < self.end and self.data[self.pos] == _ABSENT:
            self.pos += 1
            return True
        return False

    def integer(self) -> int:
        lead = self.byte()
        if lead == 0x80:
            return int.from_bytes(self.take(4), "little", signed=True)
        if 0x81 <= lead <= 0xD0:
            return lead - 0x81
        if 0xD1 <= lead <= 0xE4:
            return (lead - 0xD1) << 8 | self.byte()
        if lead == 0xE8:
            return int.from_bytes(self.take(2), "little")
        if lead == 0xE9:
            return int.from_bytes(self.take(3), "little")
        raise _Malformed

    def text(self) -> str:
        """A pool reference: zero-based in one byte, one-based in a u32."""
        lead = self.byte()
        if lead == _LONG_REF:
            index = int.from_bytes(self.take(4), "little") - 1
        elif lead >= _SHORT_REF_BASE and lead != _ABSENT:
            index = lead - _SHORT_REF_BASE
        else:
            raise _Malformed
        if not 0 <= index < len(self.pool):
            raise _Malformed
        item = self.pool[index]
        if item is None:
            raise _Malformed
        return item

    def real(self) -> float:
        lead = self.byte()
        if lead == 0xE6:
            return struct.unpack("<d", self.take(8))[0]
        if lead in (0xE7, 0xE8, 0xE9):
            return {0xE7: 1.0, 0xE8: 0.0, 0xE9: -1.0}[lead]
        raise _Malformed

    def reals(self) -> None:
        for _ in range(self.integer()):
            self.real()

    def texts(self) -> None:
        for _ in range(-self.integer()):
            self.text()


def _scalar(cursor: _Cursor, code: int):
    if code == _DOUBLE:
        return cursor.real()
    if code == _TRUTH:
        value = cursor.integer()
        if value not in (0, 1):
            raise _Malformed
        return bool(value)
    if code == _INT:
        return cursor.integer()
    if code in (_TEXT, _PATH):
        return cursor.text()
    if code == _LINK:
        cursor.integer()
        if cursor.data[cursor.pos : cursor.pos + 1] == b"\xe5":
            cursor.take(1)
            cursor.take(int.from_bytes(cursor.take(4), "little"))
        else:
            cursor.integer()
        if cursor.data[cursor.pos : cursor.pos + 1] != b"\xfe":
            cursor.integer()
        return None
    raise _Malformed


def _attribute(cursor: _Cursor) -> tuple[str, int, object]:
    """One attribute record: ``(name, type code, value)``."""
    name = cursor.text()
    cursor.integer()  # the attribute's own id
    if cursor.data[cursor.pos] not in (0xE8, 0xE9):
        raise _Malformed
    word = cursor.integer()
    code = word >> 8 & 0xFF
    if not cursor.absent():
        cursor.text()  # the declared type text, empty for most attributes
    value: object = None
    if not cursor.absent():
        if word & _LIST_FLAG:
            count = cursor.integer()
            if count < 0:
                raise _Malformed
            if count:
                cursor.byte()  # 0x81 on every measured list
            if code == _BYTES:
                cursor.take(count)
            else:
                value = tuple(_scalar(cursor, code) for _ in range(count))
        else:
            value = _scalar(cursor, code)
    if word & _EXTENDED_FLAG:
        cursor.integer()
        cursor.reals()
        for _ in range(3):
            cursor.integer()
        cursor.texts()
        cursor.reals()
        cursor.texts()
    if not cursor.absent():
        cursor.text()
    return name, code, value


def _literal(cursor: _Cursor) -> tuple[str, bool, str | None, object, int | None]:
    """One literal: ``(kind, is_set, type name, value, payload offset)``."""
    cursor.integer()  # flags, not decoded
    code = cursor.integer()
    is_set = cursor.integer()
    if code not in _LITERAL_KINDS or is_set not in (0, 1):
        raise _Malformed
    type_name = None if cursor.absent() else cursor.text()
    payload = None
    if code in (_DOUBLE, _MAGNITUDE):
        if cursor.data[cursor.pos : cursor.pos + 1] == b"\xe6":
            payload = cursor.pos + 1
        value: object = cursor.real()
    elif code == _TEXT:
        value = cursor.text()
    else:
        value = cursor.integer()
    return _LITERAL_KINDS[code], bool(is_set), type_name, value, payload


def _length(data: bytes, pos: int, end: int, chunk: int) -> int:
    """The length of the ``7c <chunk>`` record at ``pos``, header included."""
    if data[pos : pos + 2] != bytes((0x7C, chunk)):
        raise _Malformed
    length = int.from_bytes(data[pos + 2 : pos + 6], "little")
    if length < 6 or pos + length > end:
        raise _Malformed
    return length


def _pool(data: bytes, pos: int, end: int) -> list[str | None]:
    cursor = _Cursor(data, pos, end, [])
    count = cursor.integer()
    items: list[str | None] = []
    while cursor.pos < end:
        lead = cursor.byte()
        size = lead - 1 if lead else int.from_bytes(cursor.take(4), "little")
        try:
            items.append(cursor.take(size).decode("utf-8"))
        except UnicodeDecodeError:
            items.append(None)  # a reference to it fails its object
    if len(items) != count:
        raise _Malformed
    return items


def _stream(data: bytes, start: int) -> _Stream:
    """The objects and the string pool of the stream at ``start``."""
    size = len(data)
    window = min(size, start + _HEADER_WINDOW)
    # The header is this stream's own: looking past a second magic would
    # decode the next stream once for each stray magic before it.
    following = data.find(_STREAM_MAGIC, start + 1, window)
    if following >= 0:
        window = following
    heads = [
        (pos, chunk)
        for chunk in (0x03, 0x0C)
        if (pos := data.find(bytes((0x7C, chunk)), start, window)) >= 0
    ]
    if not heads:
        raise _Malformed
    head, chunk = min(heads)
    after = head + _length(data, head, size, chunk)
    # One compact integer may separate the header from the object table.
    table = data.find(b"\x7c\x04", after - 2, after + 8)
    if table < 0:
        raise _Malformed
    end = table + _length(data, table, size, 0x04)
    pos, objects = table + 6, []
    while data[pos : pos + 2] == b"\x7c\x05":
        length = _length(data, pos, end, 0x05)
        objects.append((pos, pos + length))
        pos += length
    if pos != end - 1 or data[pos] != 0xDE:
        raise _Malformed
    links = end + 6, end + _length(data, end, size, 0x08)
    pos = links[1]
    pos += _length(data, pos, size, 0x0B)
    if data[pos : pos + 1] != b"\xfe":
        raise _Malformed
    pos += 1
    pool = _pool(data, pos + 6, pos + _length(data, pos, size, 0x02))
    return _Stream(data[start + 4] - 0x81, chunk == 0x0C, objects, pool, links)


def _header(cursor: _Cursor, version: int) -> tuple[str | None, str]:
    """The type text (``None`` in the oldest layout) and name of an object."""
    type_text = None
    if version >= _TWO_TEXT_VERSION:
        cursor.take(2)  # flags, not decoded
        type_text = None if cursor.absent() else cursor.text()
    return type_text, "" if cursor.absent() else cursor.text()


def _seal(cursor: _Cursor) -> None:
    """The identifier that closes an object of the newer stream header."""
    if cursor.absent():
        cursor.take(17)
    else:
        cursor.integer()
        cursor.byte()


def _identity(stream: _Stream, data: bytes, start: int, end: int, alias: str | None):
    """The id of the object at ``start`` and how it is called."""
    body = start + 7 + _length(data, start + 7, end, 0x06)
    cursor = _Cursor(data, start + 13, body, stream.pool)
    type_text, name = _header(cursor, stream.version)
    number = None
    if stream.version >= _TWO_TEXT_VERSION:
        identifier = _object_id(cursor)
        _seal(cursor)
        if data[start + 14] & 8:
            number = cursor.integer()
    else:
        for _ in range(3):
            cursor.integer()  # not decoded
        _seal(cursor)
        if cursor.take(2)[0] & 1:
            number = cursor.integer()
        identifier = _object_id(cursor)
    if number is not None and number < 0:
        number = None
    return identifier, ValueOwner(name, number, type_text, alias, start)


def _object_id(cursor: _Cursor) -> int:
    if cursor.byte() != 0xEA:
        raise _Malformed
    return int.from_bytes(cursor.take(4), "little")


def _link(cursor: _Cursor) -> int | None:
    """An object id of this stream, or ``None`` for none or one elsewhere."""
    if cursor.absent():
        return None
    lead = cursor.data[cursor.pos]
    if lead not in (0xE5, 0xF6):
        return cursor.integer()
    cursor.take(1)
    cursor.take(16 if lead == 0xF6 else int.from_bytes(cursor.take(4), "little"))
    cursor.integer()
    return None


def _owner_link(cursor: _Cursor, version: int) -> int | None:
    """The owner id a link record stores; the cursor ends after its head."""
    bits = cursor.byte()
    if version < _LINK_BITS_VERSION:
        if bits >> 4 == 0:
            form = cursor.byte()
            if form == 0xFD:
                cursor.integer()  # a class number past the half byte
            elif form == _ABSENT:
                _link(cursor)
                cursor.text()  # the class by name, at its first use
            else:
                raise _Malformed
        if bits & 1:
            _link(cursor)
        if bits & 2:
            cursor.integer()
        owner = _link(cursor)
        if bits & 4:
            _link(cursor)
        return owner
    by_name = bits & 1
    if by_name:
        cursor.text()
    if version >= _CLASS_FORM_VERSION:
        if bits & 4:
            if by_name or cursor.byte() == 0:
                _link(cursor)
            else:
                cursor.integer()
    else:
        if bits & 2:
            cursor.integer()
        if bits & 4:
            _link(cursor)
    if bits & 8:
        cursor.integer()
    owner = _link(cursor) if bits & 0x10 else None
    if bits & 0x40:
        _link(cursor)  # a second object, not decoded
    return owner


def _owner_chains(
    stream: _Stream, data: bytes, aliases: list[str | None]
) -> list[tuple[ValueOwner, ...] | None]:
    """For each object, itself and every object above it, or ``None``.

    The link records follow the order of the objects.  When their chain does
    not close or their count differs, no object gets an owner.
    """
    nothing: list = [None] * len(stream.objects)
    pos, end = stream.links
    found: list[int | None] = []
    table: dict[int, tuple[ValueOwner, int | None] | None] = {}
    for (first, last), alias in zip(stream.objects, aliases):
        try:
            stop = pos + _length(data, pos, end, 0x09)
        except _Malformed:
            return nothing
        identifier = None
        if data[first + 7 : first + 9] == b"\x7c\x06":
            try:
                number, node = _identity(stream, data, first, last, alias)
                cursor = _Cursor(data, pos + 6, stop, stream.pool)
                owner = _owner_link(cursor, stream.version)
                if cursor.pos + _length(data, cursor.pos, stop, 0x0A) != stop:
                    raise _Malformed
            except (_Malformed, IndexError):
                pass
            else:
                identifier = number
                # An id used twice names neither object.
                table[number] = None if number in table else (node, owner)
        found.append(identifier)
        pos = stop
    if pos != end:
        return nothing
    return [_chain(table, identifier) for identifier in found]


def _chain(table: dict, identifier: int | None) -> tuple[ValueOwner, ...] | None:
    chain: list[ValueOwner] = []
    while len(chain) < _OWNER_DEPTH:
        entry = table.get(identifier)
        if entry is None:
            return None
        node, identifier = entry
        chain.append(node)
        if identifier is None:
            return tuple(chain)
    return None


def _object(stream: _Stream, data: bytes, start: int, end: int):
    """The values and the relation of one object, or ``_Malformed``."""
    if data[start + 7 : start + 9] != b"\x7c\x06":
        if data[start + 6] in (_PLAIN_OBJECT, _LITERAL_OBJECT):
            raise _Malformed
        return [], None  # a short object form that holds no records
    pool = stream.pool
    body = start + 7 + _length(data, start + 7, end, 0x06)
    type_text, name = _header(_Cursor(data, start + 13, body, pool), stream.version)
    stop = body + _length(data, body, end, 0x07)
    cursor = _Cursor(data, body + 6, stop, pool)
    values, texts = [], {}
    while cursor.pos < stop - 1:
        offset = cursor.pos
        attribute, code, value = _attribute(cursor)
        if value is None or code not in _ATTRIBUTE_KINDS:
            continue
        if code == _TEXT and isinstance(value, str):
            texts[attribute] = value
        kind = _ATTRIBUTE_KINDS[code]
        values.append(
            TypedValue(attribute, kind, None, value, True, SOURCE_ATTRIBUTE, offset)
        )
    # The catalogue object at the head of a stream has no closing marker.
    if cursor.pos < stop and not cursor.absent():
        raise _Malformed
    cursor = _Cursor(data, stop, end, pool)
    if data[start + 6] == _LITERAL_OBJECT:
        kind, is_set, type_name, value, payload = _literal(cursor)
        if type_text is not None and type_name not in (None, type_text):
            raise _Malformed
        values.append(
            TypedValue(
                name, kind, type_name, value, is_set, SOURCE_LITERAL, stop, payload=payload
            )
        )
    if stream.sealed:
        _seal(cursor)
    if cursor.pos != end:
        raise _Malformed
    relation = None
    if "body" in texts and "param" in texts:
        relation = Relation(name, texts["body"], texts["param"], start)
    return values, relation


def _with_owners(
    stream: _Stream, data: bytes, decoded: list[list[TypedValue]]
) -> list[list[TypedValue]]:
    """The values of each object of a stream, with their owners filled in."""
    aliases = [
        next((v.value for v in found if v.name == _ALIAS and _is_text(v)), None)
        for found in decoded
    ]
    out = []
    for found, chain in zip(decoded, _owner_chains(stream, data, aliases)):
        if chain is not None:
            # A literal is an object itself, so its owners start above it.
            held = {SOURCE_ATTRIBUTE: chain, SOURCE_LITERAL: chain[1:]}
            found = [dataclasses.replace(v, owners=held[v.source]) for v in found]
        out.append(found)
    return out


def _is_text(value: TypedValue) -> bool:
    return value.source == SOURCE_ATTRIBUTE and isinstance(value.value, str)


def signature_parameters(signature: str) -> tuple[int, ...]:
    """The parameter numbers a relation signature declares (``#1_ : ...``)."""
    return tuple(int(number) for number in _SIGNATURE_PARAMETER.findall(signature))


def scan_typed_values(
    data: bytes | bytearray | memoryview, *, owners: bool = False
) -> TypedValues:
    """Decode the typed values of every framed object stream in ``data``.

    With ``owners`` each value also says which objects hold it.
    """
    raw = bytes(data)
    values: list[TypedValue] = []
    relations: list[Relation] = []
    streams = skipped = unparsed = 0
    start = raw.find(_STREAM_MAGIC)
    while start >= 0:
        try:
            stream = _stream(raw, start)
        except (_Malformed, IndexError):
            skipped += 1
        else:
            streams += 1
            decoded: list[list[TypedValue]] = []
            for first, last in stream.objects:
                try:
                    found, relation = _object(stream, raw, first, last)
                except (_Malformed, IndexError):
                    unparsed += 1
                    found, relation = [], None
                decoded.append(found)
                if relation is not None:
                    relations.append(relation)
            if owners:
                decoded = _with_owners(stream, raw, decoded)
            for found in decoded:
                values.extend(found)
        start = raw.find(_STREAM_MAGIC, start + 1)
    return TypedValues(tuple(values), tuple(relations), streams, skipped, unparsed)
