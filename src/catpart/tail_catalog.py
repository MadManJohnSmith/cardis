"""Lossless parse of the ``CATIA_V5 CB0001\\0`` tail catalog (N-521, #890).

:func:`parse_tail_catalog` reads a tail image (the bytes ``dword8..EOF``)
into the structures ``docs/format/tail-catalog.md`` documents, and
:func:`serialise_tail_catalog` writes them back.  The pair is lossless:
``serialise_tail_catalog(parse_tail_catalog(tail)) == tail`` for every tail
that starts with the magic (Dev measurement:
``docs/evidence/2026-12-15-dyn-830-tail-catalog-lossless.md``).

Structures (offsets relative to the tail start, tail-catalog.md 2.2-2.3):

- the **preamble** ``[0, 64)``: magic, the 20-byte tail header
  (TL-header-constants, TL-cnt-law) and the zero area;
- **entry 0** ``[64, name0)``: ``[u32be M][u32be seq]``, the open
  M-quantum body, then the 72-byte root record ``[01][X0 u32be][u32be 0]
  [ts8 x3][000][12][35 zeros]`` that ends at name0 (TL-e0-laws), and the
  name0 field;
- the **catalog entries**, each ``[hdr84][xrec13][fil87]`` (184 bytes) plus
  a UTF-16 name field (law N1), read by the primary walk (law W1) and, past
  a walk stop, by the resync re-anchoring of TL-walk-ok (entries flagged
  ``resync``; the bytes the resync skips are kept as opaque items);
- the **end block** (81 bytes, TL-endblock) and the 36-byte **trailer**
  record (TL-trailer-xrec, trailer.md);
- **trailing** bytes: whatever lies between the last parsed structure and
  the trailer (the zero tail end of the no-trailer generation, the rest of
  a walk that neither the primary walk nor the resync reads).

Every fixed-length record is held as its decoded fields plus a *residue*:
the record's bytes that no field covers (the documented zero runs).  The
serialiser rebuilds a record from the residue and the fields, so a nonzero
byte where the page documents zeros survives the round trip and is counted
(``residue_nonzero``) instead of being lost.  Field values whose semantics
are open (the ts8 values, the 8 file-dependent header bytes, the fil87
u8 slots) are kept as decoded, not interpreted.

What is not parsed is carried opaque and counted (``opaque_bytes``): the
entry-0 M-quantum body, resync skips and the trailing bytes.  The parse
reports; it never validates the corpus laws (the walk's own acceptance
checks aside) and never repairs.

:func:`decode_extent_catalog` is the other, strict reading of the same image:
the extent list of every record (tail-catalog.md 2.7), which the walk above
reads only when it holds exactly one extent.
"""

from __future__ import annotations

import dataclasses

CB0001 = b"CATIA_V5 CB0001\x00"
CB_END = b"CB__END\x00"

PREAMBLE_SIZE = 64
ENTRY_FIXED = 184
END_BLOCK_SIZE = 81
TRAILER_SIZE = 36
_ROOT_RECORD = 72  # entry 0's record before name0 (TL-e0-laws)
_ENTRY0_HEAD = 8  # [u32be M][u32be seq]
_MIN_TAIL = 100
_XREC_AT = 84
_HDR84_ANCHOR = b"\x00\x00\x6a\x00\x00"
_MAX_NAME_LEN = 1024


# ---------------------------------------------------------------------------
# fixed-length records


@dataclasses.dataclass(frozen=True)
class Field:
    """One field of a fixed layout: ``size`` bytes at ``offset``."""

    name: str
    offset: int
    size: int
    codec: str  # "u8" | "u16le" | "u16be" | "u32le" | "u32be" | "raw"


@dataclasses.dataclass(frozen=True)
class Layout:
    name: str
    size: int
    fields: tuple[Field, ...]


def _field(name: str, offset: int, codec: str, size: int | None = None) -> Field:
    widths = {"u8": 1, "u16le": 2, "u16be": 2, "u32le": 4, "u32be": 4}
    return Field(name, offset, widths[codec] if size is None else size, codec)


#: Preamble: magic + tail header (+16..+36) + zeros (+36..+64).
PREAMBLE = Layout(
    "preamble",
    PREAMBLE_SIZE,
    (
        _field("magic", 0, "raw", 16),
        _field("tag", 16, "u8"),
        _field("k1000", 17, "u16be"),
        _field("origin", 19, "u16be"),
        _field("k12", 21, "u16be"),
        _field("cnt_a", 24, "u16le"),
        _field("cnt_b", 26, "u16le"),
        _field("var8", 28, "raw", 8),
    ),
)

#: Entry 0 head: ``[u32be M][u32be seq]`` at tail offset 64.
ENTRY0_HEAD = Layout(
    "entry0-head",
    _ENTRY0_HEAD,
    (_field("m", 0, "u32be"), _field("seq", 4, "u32be")),
)

#: Entry 0's root record: the 72 bytes ending at name0.
ROOT_RECORD = Layout(
    "entry0-record",
    _ROOT_RECORD,
    (
        _field("flag", 0, "u8"),
        _field("x0", 1, "u32be"),
        _field("zero", 5, "u32be"),
        _field("ts1", 9, "raw", 8),
        _field("ts2", 17, "raw", 8),
        _field("ts3", 25, "raw", 8),
        _field("marker", 36, "u8"),
    ),
)

_HDR84_FIELDS = (
    _field("tag", 2, "u8"),
    _field("seq", 6, "u16le"),
    _field("space", 8, "u32le"),
    _field("space_copy", 12, "u8"),
    _field("y_hdr", 13, "u32be"),
    _field("ts1", 21, "raw", 8),
    _field("ts2", 29, "raw", 8),
    _field("ts3", 37, "raw", 8),
    _field("marker", 48, "u8"),
)

#: A catalog entry's fixed part: ``[hdr84][xrec13][fil87]``.
ENTRY = Layout(
    "entry",
    ENTRY_FIXED,
    _HDR84_FIELDS
    + (
        _field("flag", 84, "u8"),
        _field("x", 85, "u32be"),
        _field("y", 89, "u32be"),
        _field("y_copy", 93, "u32be"),
        _field("fil_u8a", 104, "u8"),
        _field("fil_u8b", 108, "u8"),
        _field("space_next", 112, "u8"),
        _field("y_next", 113, "u32be"),
        _field("fil_ts1", 121, "raw", 8),
        _field("fil_ts2", 129, "raw", 8),
        _field("fil_ts3", 137, "raw", 8),
        _field("fil_marker", 148, "u8"),
    ),
)

#: The end block: the final record's hdr84 truncated after its marker.
END_BLOCK = Layout("end-block", END_BLOCK_SIZE, _HDR84_FIELDS)

#: The trailer record: seven big-endian dwords + ``CB__END\\0`` (trailer.md).
TRAILER = Layout(
    "trailer",
    TRAILER_SIZE,
    tuple(_field(name, 4 * i, "u32be") for i, name in enumerate("abcdefg"))
    + (_field("end_marker", 28, "raw", 8),),
)


def _decode(codec: str, raw: bytes) -> int | bytes:
    if codec == "raw":
        return raw
    return int.from_bytes(raw, "little" if codec.endswith("le") else "big")


def _encode(field: Field, value: int | bytes) -> bytes:
    if field.codec == "raw":
        if len(value) != field.size:
            raise ValueError(f"{field.name}: {len(value)} bytes, expected {field.size}")
        return bytes(value)
    return value.to_bytes(field.size, "little" if field.codec.endswith("le") else "big")


@dataclasses.dataclass(frozen=True)
class Record:
    """A fixed-length record: its decoded fields and the residue bytes.

    ``residue`` is the record with every field's bytes zeroed: the bytes
    the page documents as zeros (plus any nonzero byte found there).
    """

    layout: Layout
    values: dict
    residue: bytes

    @classmethod
    def read(cls, layout: Layout, raw: bytes) -> Record:
        if len(raw) != layout.size:
            raise ValueError(f"{layout.name}: {len(raw)} bytes, expected {layout.size}")
        residue = bytearray(raw)
        values = {}
        for field in layout.fields:
            chunk = raw[field.offset : field.offset + field.size]
            values[field.name] = _decode(field.codec, chunk)
            residue[field.offset : field.offset + field.size] = bytes(field.size)
        return cls(layout, values, bytes(residue))

    def __getitem__(self, name: str) -> int | bytes:
        return self.values[name]

    def to_bytes(self) -> bytes:
        out = bytearray(self.residue)
        for field in self.layout.fields:
            out[field.offset : field.offset + field.size] = _encode(field, self.values[field.name])
        return bytes(out)

    @property
    def residue_nonzero(self) -> int:
        return sum(1 for byte in self.residue if byte)

    def to_json(self) -> dict:
        return {
            name: value.hex() if isinstance(value, bytes) else value
            for name, value in self.values.items()
        }


# ---------------------------------------------------------------------------
# name fields (law N1)


@dataclasses.dataclass(frozen=True)
class NameField:
    """A UTF-16 name field: storage form or property form (marker 3|5)."""

    text: str
    marker: int | None = None  # None = storage form
    terminator: bytes = b"\x00\x00"

    @property
    def form(self) -> str:
        return "storage" if self.marker is None else "property"

    def to_bytes(self) -> bytes:
        text = self.text.encode("utf-16-le")
        body = text + self.terminator
        if self.marker is not None:
            body = self.marker.to_bytes(2, "little") + body
        return len(body).to_bytes(2, "little") + body


def read_name(tail: bytes, at: int, *, relaxed: bool) -> tuple[NameField, int] | None:
    """The name field at ``at``: ``(field, end)`` or ``None`` (law N1).

    ``u16le len`` then, in the storage form, ``len == 2*chars + 2``; in the
    property form a marker u16 (3 or 5) precedes the text and ``len ==
    2*chars + 4``.  Chars are UTF-16LE >= U+0020.  The strict form (primary
    walk) requires the next record's ``00 00`` right after the field, the
    relaxed form (resync) the field's own NUL character.  The two closing
    bytes are kept as read, so a field whose NUL slot is not zero still
    round-trips.
    """
    size = len(tail)
    if at + 4 > size:
        return None
    length = int.from_bytes(tail[at : at + 2], "little")
    if length % 2 or length < 6 or length > _MAX_NAME_LEN or at + 2 + length > size:
        return None
    end = at + 2 + length
    if relaxed:
        if tail[end - 2 : end] != b"\x00\x00":
            return None
    elif tail[end : end + 2] != b"\x00\x00":
        return None
    for text_at, marker in ((at + 2, None), (at + 4, int.from_bytes(tail[at + 2 : at + 4], "little"))):
        if marker is not None and marker not in (3, 5):
            continue
        chars = (end - 2 - text_at) // 2
        if chars < 1:
            continue
        try:
            text = tail[text_at : text_at + 2 * chars].decode("utf-16-le")
        except UnicodeDecodeError:
            continue
        if text and all(ord(char) >= 32 for char in text):
            return NameField(text, marker, bytes(tail[end - 2 : end])), end
    return None


# ---------------------------------------------------------------------------
# the catalog


@dataclasses.dataclass(frozen=True)
class Entry0:
    """The root entry: head, open M-quantum body, root record, name0."""

    head: Record
    body: bytes
    record: Record
    name: NameField

    def to_bytes(self) -> bytes:
        return self.head.to_bytes() + self.body + self.record.to_bytes() + self.name.to_bytes()


@dataclasses.dataclass(frozen=True)
class CatalogEntry:
    """One ``[hdr84][xrec13][fil87][name]`` entry."""

    fixed: Record
    name: NameField
    resync: bool = False

    @property
    def x(self) -> int:
        return self.fixed["x"]

    @property
    def y(self) -> int:
        return self.fixed["y"]

    def to_bytes(self) -> bytes:
        return self.fixed.to_bytes() + self.name.to_bytes()


@dataclasses.dataclass(frozen=True)
class Opaque:
    """Bytes the walk skipped (a resync skip), carried as-is."""

    data: bytes

    def to_bytes(self) -> bytes:
        return self.data


@dataclasses.dataclass(frozen=True)
class TailCatalog:
    """A parsed tail image; :meth:`to_bytes` is the lossless serialiser."""

    preamble: Record
    entry0: Entry0 | None
    items: tuple[CatalogEntry | Opaque, ...]
    end_block: Record | None
    trailing: bytes
    trailer: Record | None
    walk_complete: bool

    @property
    def entries(self) -> tuple[CatalogEntry, ...]:
        return tuple(item for item in self.items if isinstance(item, CatalogEntry))

    def to_bytes(self) -> bytes:
        parts = [self.preamble.to_bytes()]
        if self.entry0 is not None:
            parts.append(self.entry0.to_bytes())
        parts.extend(item.to_bytes() for item in self.items)
        if self.end_block is not None:
            parts.append(self.end_block.to_bytes())
        parts.append(self.trailing)
        if self.trailer is not None:
            parts.append(self.trailer.to_bytes())
        return b"".join(parts)

    def records(self) -> list[Record]:
        out = [self.preamble]
        if self.entry0 is not None:
            out += [self.entry0.head, self.entry0.record]
        out += [entry.fixed for entry in self.entries]
        out += [r for r in (self.end_block, self.trailer) if r is not None]
        return out

    @property
    def opaque_bytes(self) -> int:
        skipped = sum(len(item.data) for item in self.items if isinstance(item, Opaque))
        body = len(self.entry0.body) if self.entry0 is not None else 0
        return skipped + body + len(self.trailing)

    def summary(self) -> dict:
        entries = self.entries
        return {
            "length": len(self.to_bytes()),
            "walk_complete": self.walk_complete,
            "entry0": self.entry0 is not None,
            "entries_primary": sum(1 for e in entries if not e.resync),
            "entries_resync": sum(1 for e in entries if e.resync),
            "resync_skips": sum(1 for item in self.items if isinstance(item, Opaque)),
            "end_block": self.end_block is not None,
            "trailer": self.trailer is not None,
            "opaque_bytes": self.opaque_bytes,
            "trailing_bytes": len(self.trailing),
            "residue_nonzero": sum(r.residue_nonzero for r in self.records()),
        }


def _find_name0(tail: bytes, limit: int) -> tuple[NameField, int, int] | None:
    """name0: the first strict name field whose root record sits 72 B before it.

    The search starts where an entry-0 head and root record fit
    (64 + 8 + 72); the record must open ``[01][X0][u32be 0]`` (TL-e0-laws).
    """
    at = PREAMBLE_SIZE + _ENTRY0_HEAD + _ROOT_RECORD
    while at < limit:
        read = read_name(tail, at, relaxed=False)
        if read is not None:
            record = tail[at - _ROOT_RECORD : at - _ROOT_RECORD + 9]
            if record[0] == 0x01 and record[5:9] == b"\x00\x00\x00\x00":
                return read[0], at, read[1]
        at += 1
    return None


def _entry_at(tail: bytes, base: int, *, relaxed: bool) -> tuple[CatalogEntry, int] | None:
    """The entry at ``base``: flag 01, Y1 == Y2, then a name field (W1)."""
    if base + ENTRY_FIXED > len(tail) or tail[base + _XREC_AT] != 0x01:
        return None
    if tail[base + 89 : base + 93] != tail[base + 93 : base + 97]:
        return None
    read = read_name(tail, base + ENTRY_FIXED, relaxed=relaxed)
    if read is None or read[1] > len(tail) - 28:
        return None
    fixed = Record.read(ENTRY, tail[base : base + ENTRY_FIXED])
    return CatalogEntry(fixed, read[0], resync=relaxed), read[1]


def parse_tail_catalog(tail: bytes, *, resync: bool = True) -> TailCatalog | None:
    """Parse a tail image (bytes ``dword8..EOF``), or ``None`` without one.

    A tail exists when the image starts with ``CATIA_V5 CB0001\\0`` and
    holds at least 100 bytes.  The walk is the documented one: entry 0, then
    entries 184 B + name apart until the trailer zone (W1); a walk stop is
    continued, when ``resync`` is set, by re-anchoring on the next
    ``00 00 6a 00 00`` whose entry validates (flag 01, Y1 == Y2, relaxed
    name).  The parse never fails on a tail with the magic: what the walk
    does not read is carried opaque.
    """
    tail = bytes(tail)
    size = len(tail)
    if size < _MIN_TAIL or tail[:16] != CB0001:
        return None
    preamble = Record.read(PREAMBLE, tail[:PREAMBLE_SIZE])
    limit = size - TRAILER_SIZE
    has_trailer = tail.endswith(CB_END)

    entry0 = None
    items: list[CatalogEntry | Opaque] = []
    complete = False
    position = PREAMBLE_SIZE
    found = _find_name0(tail, limit)
    if found is not None:
        name0, name_at, position = found
        record_at = name_at - _ROOT_RECORD
        entry0 = Entry0(
            head=Record.read(ENTRY0_HEAD, tail[PREAMBLE_SIZE : PREAMBLE_SIZE + _ENTRY0_HEAD]),
            body=tail[PREAMBLE_SIZE + _ENTRY0_HEAD : record_at],
            record=Record.read(ROOT_RECORD, tail[record_at:name_at]),
            name=name0,
        )
        while True:
            if position + ENTRY_FIXED > size or position + _XREC_AT > limit:
                complete = True  # trailer territory: clean end
                break
            if tail[position + _XREC_AT] != 0x01 or (
                tail[position + 89 : position + 93] != tail[position + 93 : position + 97]
            ):
                break  # flag or Y1 == Y2 check: the walk stops here
            if position + ENTRY_FIXED >= limit:
                complete = True  # no room for another name: clean end
                break
            read = _entry_at(tail, position, relaxed=False)
            if read is None:
                break  # name check
            items.append(read[0])
            position = read[1]
        if resync and not complete:
            cursor = position
            while cursor + ENTRY_FIXED + 8 <= limit:
                base = tail.find(_HDR84_ANCHOR, cursor, limit)
                if base < 0:
                    break
                read = _entry_at(tail, base, relaxed=True)
                if read is None:
                    cursor = base + 1
                    continue
                if base > position:
                    items.append(Opaque(tail[position:base]))
                items.append(read[0])
                position = cursor = read[1]

    trailer = None
    end = size
    if has_trailer and position <= limit:
        trailer = Record.read(TRAILER, tail[limit:])
        end = limit
    end_block = None
    middle = tail[position:end]
    if (
        trailer is not None
        and len(middle) == END_BLOCK_SIZE
        and middle[2] == 0x6A
        and middle[48] == 0x12
    ):
        end_block = Record.read(END_BLOCK, middle)
        middle = b""
    return TailCatalog(
        preamble=preamble,
        entry0=entry0,
        items=tuple(items),
        end_block=end_block,
        trailing=middle,
        trailer=trailer,
        walk_complete=complete,
    )


def serialise_tail_catalog(catalog: TailCatalog) -> bytes:
    """The tail image of ``catalog`` (the inverse of :func:`parse_tail_catalog`)."""
    return catalog.to_bytes()


def round_trip(tail: bytes) -> bool | None:
    """``True`` when parse -> serialise reproduces ``tail``; ``None`` without a tail."""
    catalog = parse_tail_catalog(tail)
    if catalog is None:
        return None
    return catalog.to_bytes() == bytes(tail)


# ---------------------------------------------------------------------------
# extent lists (tail-catalog.md 2.7)

_COUNT_AT = 82  # the record count, from a record's ``M`` dword
_EXTENT_SIZE = 20
_EXTENT_BASE = 86  # M == 86 + 20 * count: the offset where the list ends
_ROOT_NAME_GAP = 87  # list end -> name field, root record
_NAME_GAP = 79  # list end -> name field, every other record


@dataclasses.dataclass(frozen=True)
class Extent:
    """``[start, start + length)`` of the file, holding ``logical`` onwards of its stream."""

    start: int
    length: int
    logical: int = 0


@dataclasses.dataclass(frozen=True)
class CatalogStream:
    """A named stream: ``size`` bytes stored in ``extents`` (file order)."""

    name: str
    size: int
    extents: tuple[Extent, ...]


@dataclasses.dataclass(frozen=True)
class ExtentCatalog:
    """Every record of a catalog with its extents, and the free extents.

    ``length`` is the catalog's own length (the trailer's ``G``); the bytes of
    the image after it are zero.
    """

    free: tuple[Extent, ...]
    streams: tuple[CatalogStream, ...]
    length: int


def decode_extent_catalog(tail: bytes) -> ExtentCatalog | None:
    """Every record of a catalog image, or ``None`` if one breaks a 2.7 law.

    A record is ``[M u32be] ... [count u32be][count x 20-byte extent]`` with
    ``M == 86 + 20 * count``.  The root record lists the free extents; the
    record after a name field lists the extents of the stream of that name.
    Nothing is resynchronised or guessed: a damaged catalog gives ``None``.
    """
    tail = bytes(tail)
    if tail[:16] != CB0001:
        return None
    root = _read_extents(tail, PREAMBLE_SIZE)
    if root is None:
        return None
    free, at = root
    streams: list[CatalogStream] = []
    name_at = at + _ROOT_NAME_GAP
    while True:
        read = read_name(tail, name_at, relaxed=True)
        if read is None:
            return None
        base = read[1] - 1  # M's high byte doubles as the name field's last one
        listed = _read_extents(tail, base)
        if listed is None:
            return None
        rows, at = listed
        size = int.from_bytes(tail[base + 14 : base + 18], "big")
        logical = 0
        for row in sorted(rows, key=lambda row: (row[3], row[1])):
            if row[1] != row[2] or row[3] != logical:
                return None
            logical += row[1]
        if logical != size:
            return None
        streams.append(CatalogStream(read[0].text, size, _as_extents(rows)))
        if tail[at + 4 : at + 12] == CB_END:
            length = at + 12
            if int.from_bytes(tail[at : at + 4], "big") != length or any(tail[length:]):
                return None
            return ExtentCatalog(_as_extents(free), tuple(streams), length)
        name_at = at + _NAME_GAP


def _as_extents(rows: list[tuple[int, ...]]) -> tuple[Extent, ...]:
    return tuple(Extent(row[0], row[1], row[3]) for row in rows)


def _read_extents(tail: bytes, base: int) -> tuple[list[tuple[int, ...]], int] | None:
    """The five-dword extent rows of the record at ``base`` and the offset after them."""
    at = base + _COUNT_AT
    count = int.from_bytes(tail[at : at + 4], "big")
    end = at + 4 + _EXTENT_SIZE * count
    if end > len(tail) or int.from_bytes(tail[base : base + 4], "big") != _EXTENT_BASE + _EXTENT_SIZE * count:
        return None
    rows = [
        tuple(int.from_bytes(tail[row + 4 * i : row + 4 * i + 4], "big") for i in range(5))
        for row in range(at + 4, end, _EXTENT_SIZE)
    ]
    return rows, end


# ---------------------------------------------------------------------------
# catalogs embedded in the body (tail-catalog.md 2.6)

_V5_MAGIC = b"V5_CFV2\x00"


@dataclasses.dataclass(frozen=True)
class EmbeddedCatalog:
    """A ``CB0001`` catalog that sits in the body, at ``[start, end)``.

    ``base`` is the offset its region records count from: the ``V5_CFV2``
    header of the nested document whose dword8 points at ``start``, or 0 when
    no nested header does (``nested`` is then ``False``).
    """

    start: int
    end: int
    base: int
    nested: bool
    catalog: TailCatalog

    @property
    def regions(self) -> tuple[tuple[int, int, str], ...]:
        """``(start, end, name)`` of the named regions that lie before the catalog.

        The entries' regions plus the trailer's own record, as for the tail
        (TL-trailer-xrec: ``[1][B][C][D]`` with ``C == D``).
        """
        named = [(e.x, e.y, e.name.text) for e in self.catalog.entries]
        last = self.catalog.trailer
        if last is not None and last["a"] == 1 and last["c"] == last["d"]:
            named.append((last["b"], last["c"], "(trailer xrec)"))
        return tuple(
            (self.base + x, self.base + x + y, name)
            for x, y, name in named
            if y and self.base + x + y <= self.start
        )


def find_embedded_catalogs(data, limit: int, *, resync: bool = True) -> list[EmbeddedCatalog]:
    """The catalogs inside ``data[1:limit]`` (``bytes`` or :class:`mmap.mmap`).

    A hit counts only when it is self-delimiting: a ``CB__END`` trailer whose
    ``G`` dword equals the distance from the magic to the end of that marker.
    A magic with no such trailer is not reported.
    """
    bases = {}
    for at in _positions(data, _V5_MAGIC, 1, limit):
        d8 = int.from_bytes(data[at + 8 : at + 12], "big")
        bases[at + d8] = at
    # One pass over the markers, keyed by the start each trailer names: a
    # search from every magic is quadratic on a damaged file.
    ends: dict[int, int] = {}
    for marker in _positions(data, CB_END, 1, limit):
        end = marker + len(CB_END)
        start = end - int.from_bytes(data[marker - 4 : marker], "big")
        if 1 <= start <= marker:
            ends.setdefault(start, end)
    out: list[EmbeddedCatalog] = []
    for start in _positions(data, CB0001, 1, limit):
        end = ends.get(start)
        if end is None or (out and start < out[-1].end):
            continue
        catalog = parse_tail_catalog(bytes(data[start:end]), resync=resync)
        if catalog is not None:
            base = bases.get(start, 0)
            out.append(EmbeddedCatalog(start, end, base, start in bases, catalog))
    return out


def _positions(data, needle: bytes, start: int, limit: int):
    at = data.find(needle, start, limit)
    while at >= 0:
        yield at
        at = data.find(needle, at + 1, limit)
