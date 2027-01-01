"""Read a stream that the file stores in several pieces (N-265, #1147).

A CATIA V5 file is a ``V5_CFV2\\0`` container whose tail catalog
(``CATIA_V5 CB0001\\0``) names every stream it stores, with one *extent*
per piece: ``(start, length, length, position in the stream, index)``.
A stream may be split into several pieces that sit far apart in the
file, and the pieces of different streams may interleave; a reader that
walks the raw bytes in file order then falls off the end of one piece
into the bytes of another stream.

This module walks the catalog with the measured record law and rebuilds
the file with every stream in one piece, keeping the file's length.  A
stream goes where its opening bytes are (the
piece at position 0), not at its lowest offset: a file reuses a small
hole near its start for a later piece, and a nested file that moved there
would sit in front of the ``CATSeeBodyCont`` / ``CATStdCont`` block that
names it.
The catalog itself is one more segment: when it is not at the end of the
file its new offset is written back into the header's dword8.  The start
of every piece is written back into its extent, so the rebuilt bytes name
their own streams and a second rebuild finds nothing to move.

Record law (big-endian, measured over the Dev corpus - the walk ends
exactly at the trailer in every Dev file with the V5 magic)::

    records start at catalog + 64
    +0   u32 M = 86 + 20*k        +4  u32 sequence
    +8   u16 type (1 storage, 2 stream)
    +14  u32 stream size         +82 u32 k
    +86  k * { u32 start, u32 length, u32 length, u32 position, u32 index }
    +M   78-byte prefix of the next record (8 more after the root record),
         then u16be name length, name in UTF-16BE + NUL
         (an optional marker 3 or 5 first)
    end: u32 catalog length + "CB__END\\0"

The pieces are sorted by ``position``: files list them in both orders.

Fail closed: when the catalog does not walk to its trailer, when two
pieces overlap, when a stream is short (its pieces do not add up to its
declared size), or when the rebuild cannot cover the file exactly, the
input object is returned unchanged together with the reason.  When
nothing moves, the input object is returned as-is - most files - so the
common path never copies the file.

Dev split only (ADR-0005): this reads no held-out data itself; the
measurements in ``docs/evidence/2026-12-22-dyn-884-stream-pieces.md`` are Dev.
"""

from __future__ import annotations

import io

import dataclasses
import itertools

V5_MAGIC = b"V5_CFV2\x00"
CB0001 = b"CATIA_V5 CB0001\x00"
CB_END = b"CB__END\x00"

HEADER_FIELDS = 16  # the magic, the catalog offset and its length
PREAMBLE_SIZE = 64
RECORD_HEAD = 86
EXTENT_SIZE = 20
NAME_PREFIX = 78
ROOT_EXTRA = 8
MAX_NAME_LEN = 1024
#: The nested files of one input may read and rebuild this many times its
#: size.  Every measured Dev file needs less than one time its size.
MAX_NESTED_WORK = 4

STREAM_ROOT = 1
TYPE_STORAGE = 1
TYPE_STREAM = 2


class StreamCatalogError(ValueError):
    """The catalog at this origin does not walk to its trailer.

    ``reason`` is a short machine-readable phrase; the message adds the
    byte offset where the walk stopped.
    """

    def __init__(self, reason: str, detail: str = ""):
        self.reason = reason
        self.detail = detail
        super().__init__(f"{reason}: {detail}" if detail else reason)


@dataclasses.dataclass(frozen=True)
class Piece:
    """One extent of a stream: where it sits and where it belongs."""

    start: int  # absolute file offset
    length: int
    length_copy: int
    position: int  # offset of this piece inside the stream
    index: int
    at: int  # absolute offset of the extent itself, in the catalog

    @property
    def end(self) -> int:
        return self.start + self.length


@dataclasses.dataclass(frozen=True)
class Stream:
    """One catalog entry: a named stream and its pieces, by position."""

    seq: int
    type: int
    size: int
    name: str
    pieces: tuple[Piece, ...]

    @property
    def fragmented(self) -> bool:
        return len(self.pieces) > 1

    @property
    def needs_rebuild(self) -> bool:
        """True when a piece does not already sit where its stream would put it."""
        if not self.pieces:
            return False
        first = self.pieces[0].start
        return any(piece.start != first + piece.position for piece in self.pieces)


@dataclasses.dataclass(frozen=True)
class Catalog:
    """A walked ``CB0001`` catalog: its extent and the entries it names.

    ``entries`` includes the root entry (``seq == 1``), whose extent is
    not a stream: the rebuild keeps its bytes where they are.
    """

    origin: int  # start of the V5_CFV2 file this catalog belongs to
    start: int  # absolute catalog offset (origin + dword8)
    end: int  # absolute offset just past ``CB__END\\0``
    declared_length: int  # the u32 before ``CB__END``
    entries: tuple[Stream, ...]

    @property
    def streams(self) -> tuple[Stream, ...]:
        return tuple(entry for entry in self.entries if entry.seq != STREAM_ROOT)

    @property
    def fragmented(self) -> bool:
        return any(entry.fragmented for entry in self.streams)

    @property
    def needs_rebuild(self) -> bool:
        return any(entry.needs_rebuild for entry in self.streams)


@dataclasses.dataclass(frozen=True)
class Rebuild:
    """The outcome of :func:`rebuild_streams`.

    ``data`` is the input object itself when nothing moved (or when the
    rebuild failed closed); ``reason`` says why nothing was done.
    """

    data: object
    moved: bool
    reason: str | None = None
    log: tuple[str, ...] = ()

    @property
    def in_one_piece(self) -> bool:
        return self.moved


# ---------------------------------------------------------------------------
# the catalog walk


def _u16(data, at: int) -> int:
    return int.from_bytes(data[at : at + 2], "big")


def _u32(data, at: int) -> int:
    return int.from_bytes(data[at : at + 4], "big")


def _read_name(data, at: int, limit: int) -> tuple[str, int]:
    """The name field at ``at``: ``(text, end)``; raises when it does not fit."""
    if at + 2 > limit:
        raise StreamCatalogError("name-truncated", f"at {at}")
    length = _u16(data, at)
    if length % 2 or length < 2 or length > MAX_NAME_LEN or at + 2 + length > limit:
        raise StreamCatalogError(
            "name-length", f"{length} bytes at {at} (limit {limit})"
        )
    raw = bytes(data[at + 2 : at + 2 + length])
    text = raw.decode("utf-16-be", "replace")
    if text.endswith("\x00"):
        text = text[:-1]
    if text[:1] in ("\x03", "\x05"):
        text = text[1:]
    return text, at + 2 + length


def read_catalog(data, origin: int = 0) -> Catalog | None:
    """Walk the tail catalog of the V5 file at ``origin``.

    Returns ``None`` when ``data[origin:]`` does not start with the
    ``V5_CFV2\\0`` magic (not a CATIA V5 container, or a nested-file
    false positive).  Raises :class:`StreamCatalogError` when the file
    has the magic but the catalog does not walk to its trailer or a
    stream's pieces do not add up.
    """
    size = len(data)
    if origin < 0 or origin + HEADER_FIELDS > size or bytes(data[origin : origin + 8]) != V5_MAGIC:
        return None
    start = origin + _u32(data, origin + 8)
    if start + 16 > size or bytes(data[start : start + 16]) != CB0001:
        raise StreamCatalogError("catalog-magic-missing", f"at {start}")
    p = start + PREAMBLE_SIZE
    entries: list[Stream] = []
    seen: set[int] = set()
    while True:
        if p + RECORD_HEAD > size:
            raise StreamCatalogError("catalog-truncated", f"record at {p}")
        m = _u32(data, p)
        seq = _u32(data, p + 4)
        kind = _u16(data, p + 8)
        stream_size = _u32(data, p + 14)
        k = _u32(data, p + 82)
        if m != RECORD_HEAD + EXTENT_SIZE * k:
            raise StreamCatalogError(
                "record-length", f"M {m} with k {k} at {p} (law M = 86 + 20k)"
            )
        if p + m > size:
            raise StreamCatalogError("record-truncated", f"record at {p} ends at {p + m}")
        if seq in seen:
            raise StreamCatalogError("duplicate-sequence", f"seq {seq} at {p}")
        seen.add(seq)
        pieces = []
        for i in range(k):
            at = p + RECORD_HEAD + EXTENT_SIZE * i
            ps, pl, pl2, pos, idx = (
                _u32(data, at),
                _u32(data, at + 4),
                _u32(data, at + 8),
                _u32(data, at + 12),
                _u32(data, at + 16),
            )
            pieces.append(Piece(origin + ps, pl, pl2, pos, idx, at))
        q = p + m
        if bytes(data[q + 4 : q + 12]) == CB_END:
            # the last record carries no name: its fixed part is followed
            # directly by [u32 catalog length][CB__END]
            entries.append(_stream(seq, kind, stream_size, "", pieces, origin, size))
            end = q + 12
            declared = _u32(data, q)
            break
        if seq == STREAM_ROOT:
            q += ROOT_EXTRA
        name, p = _read_name(data, q + NAME_PREFIX, size)
        entries.append(_stream(seq, kind, stream_size, name, pieces, origin, size))
    catalog = Catalog(
        origin=origin,
        start=start,
        end=end,
        declared_length=declared,
        entries=tuple(entries),
    )
    _check_pieces(catalog)
    return catalog


def _stream(seq, kind, size, name, pieces, origin, limit) -> Stream:
    """Validate one entry's pieces and keep the non-empty ones by position."""
    if seq != STREAM_ROOT:
        if kind not in (TYPE_STORAGE, TYPE_STREAM):
            raise StreamCatalogError("stream-type", f"seq {seq}: type {kind}")
        pos = 0
        for piece in sorted(pieces, key=lambda x: (x.position, x.index)):
            if piece.length != piece.length_copy:
                raise StreamCatalogError(
                    "piece-length",
                    f"seq {seq}: {piece.length} != {piece.length_copy} at {piece.start}",
                )
            if piece.position != pos:
                raise StreamCatalogError(
                    "piece-position",
                    f"seq {seq}: position {piece.position} != {pos} at {piece.start}",
                )
            pos += piece.length
        if pos != size:
            raise StreamCatalogError(
                "stream-short", f"seq {seq}: pieces add to {pos}, declared {size}"
            )
    pieces = [piece for piece in pieces if piece.length]
    pieces.sort(key=lambda x: (x.position, x.index))
    for piece in pieces:
        if piece.start < origin + HEADER_FIELDS or piece.end > limit:
            raise StreamCatalogError(
                "piece-out-of-range", f"seq {seq}: [{piece.start}, {piece.end})"
            )
    return Stream(seq, kind, size, name, tuple(pieces))


def _check_pieces(catalog: Catalog) -> None:
    """No two pieces may overlap (the root entry's extent included)."""
    spans = sorted(
        (piece.start, piece.end, entry.seq)
        for entry in catalog.entries
        for piece in entry.pieces
    )
    for (start, end, seq), (next_start, _, next_seq) in itertools.pairwise(spans):
        if next_start < end:
            raise StreamCatalogError(
                "piece-overlap",
                f"seq {seq} [{start}, {end}) and seq {next_seq} at {next_start}",
            )


def stream_pieces(data, origin: int = 0) -> tuple[Stream, ...]:
    """The streams of the V5 file at ``origin``, each with its pieces.

    Returns ``()`` when there is no V5 magic there; raises
    :class:`StreamCatalogError` when the catalog does not walk.
    """
    catalog = read_catalog(data, origin)
    return () if catalog is None else catalog.streams


# ---------------------------------------------------------------------------
# the rebuild


def _rebuild_region(
    data, catalog: Catalog, *, whole: bool
) -> tuple[list[tuple[int, int]], int | None, list[tuple[int, int]]]:
    """Permute one V5 file's pieces; ``whole`` also moves the catalog.

    The first value is the new order as ``(start, end)`` spans of ``data``;
    nothing is copied here, so a large file is held once (see
    :func:`rebuild_streams`).  The third value lists ``(extent offset, new start)`` for every piece,
    for :func:`_patch_extents`.

    With ``whole`` the region is ``[origin, len(data))`` and the catalog
    is one opaque segment whose new offset is returned (to patch dword8).
    Otherwise the region is ``[origin, catalog.start)`` - a nested file
    inside another file - and the catalog must not be crossed.
    """
    origin = catalog.origin
    region_end = len(data) if whole else catalog.start
    segments: list[tuple[int, int, str, Stream | None]] = []
    for entry in catalog.entries:
        for piece in entry.pieces:
            segments.append((piece.start, piece.end, "piece", entry))
    if whole:
        segments.append((catalog.start, catalog.end, "catalog", None))
    segments.sort(key=lambda segment: (segment[0], segment[1]))
    order: list[tuple[int, int]] = []
    size = 0

    def take(lo: int, hi: int) -> None:
        nonlocal size
        if hi > lo:
            order.append((lo, hi))
            size += hi - lo

    starts: list[tuple[int, int]] = []
    cur = origin
    catalog_at = None
    for start, end, kind, stream in segments:
        if start < cur:
            raise StreamCatalogError(
                "segment-overlap", f"{kind} at {start} < {cur} (region end {region_end})"
            )
        if end > region_end:
            raise StreamCatalogError(
                "segment-beyond-region", f"{kind} [{start}, {end}) > {region_end}"
            )
        take(cur, start)
        cur = start
        if kind == "catalog":
            catalog_at = origin + size
            take(start, end)
            cur = end
        elif stream.seq == STREAM_ROOT:
            # The root entry's extent is not a stream we reorder: keep
            # its bytes where they are.
            starts.extend(
                (piece.at, size) for piece in stream.pieces if piece.start == start
            )
            take(start, end)
            cur = end
        elif start != stream.pieces[0].start:
            cur = end  # this piece travels with its stream
        else:
            for piece in stream.pieces:
                starts.append((piece.at, size))
                take(piece.start, piece.end)
            cur = end
    take(cur, min(region_end, len(data)))
    if size != region_end - origin:
        raise StreamCatalogError(
            "rebuild-length", f"{size} bytes for [{origin}, {region_end})"
        )
    return order, catalog_at, starts


def _write_spans(out: io.BytesIO, data, order: list[tuple[int, int]]) -> None:
    """Append the ``(start, end)`` spans of ``data`` to ``out``, without copies."""
    with memoryview(data) as view:
        for start, end in order:
            out.write(view[start:end])


def _patch_extents(out: io.BytesIO, starts: list[tuple[int, int]], shift: int) -> None:
    """Write each piece's new start into the catalog (moved by ``shift``)."""
    for at, start in starts:
        out.seek(at + shift)
        out.write(start.to_bytes(4, "big"))


def _sized_buffer(size: int) -> io.BytesIO:
    """An in-memory file of ``size`` zero bytes, allocated in one step."""
    out = io.BytesIO()
    if size:
        out.seek(size - 1)
        out.write(b"\0")
        out.seek(0)
    return out


def rebuild_streams(data) -> Rebuild:
    """Rebuild ``data`` with every stream in one piece.

    The outer file is rebuilt first (the catalog may move and its header
    dword is patched), then every nested ``V5_CFV2`` file found in the
    rebuilt bytes.  Any inconsistency returns the *input object* and a
    reason; a file that is already whole is returned as the same object.
    """
    log: list[str] = []
    try:
        outer = read_catalog(data, 0)
    except StreamCatalogError as exc:
        return Rebuild(data, False, f"outer: {exc.reason}", (str(exc),))
    if outer is None:
        return Rebuild(data, False, "not-a-catia-container")
    moved = outer.needs_rebuild
    current: object = data
    # The rebuilt file is written once into ``out``; ``out.getvalue()`` hands
    # its buffer over without a copy as long as no older value is still held.
    out: io.BytesIO | None = None
    if moved:
        try:
            order, catalog_at, starts = _rebuild_region(data, outer, whole=True)
        except StreamCatalogError as exc:
            return Rebuild(data, False, f"outer: {exc.reason}", (str(exc),))
        out = _sized_buffer(len(data))
        _write_spans(out, data, order)
        _patch_extents(out, starts, catalog_at - outer.start)
        if catalog_at != outer.start:
            out.seek(8)
            out.write(catalog_at.to_bytes(4, "big"))
        current = out.getvalue()
        if catalog_at != outer.start:
            log.append(f"outer: catalog {outer.start} -> {catalog_at}")
        else:
            log.append("outer: moved")
    else:
        log.append("outer: whole")

    # Nested V5 files: each is rebuilt inside its own [origin, catalog)
    # region; the outer bytes after it are not touched.
    if not hasattr(current, "find"):  # a memoryview
        current = bytes(current)
    work = 0
    search = 8
    while True:
        at = current.find(V5_MAGIC, search)
        if at < 0:
            break
        search = at + 8
        try:
            nested = read_catalog(current, at)
        except StreamCatalogError as exc:
            # A magic without a walkable catalog behind it is not a
            # nested file we can rebuild; fail closed on a real one.
            try:
                start = at + _u32(current, at + 8)
                real = bytes(current[start : start + 16]) == CB0001
            except Exception:  # short buffer
                real = False
            if real:
                return Rebuild(data, False, f"nested@{at}: {exc.reason}", (str(exc),))
            continue
        if nested is None:
            continue
        work += nested.end - (at if nested.needs_rebuild else nested.start)
        if work > MAX_NESTED_WORK * len(data):
            # Crafted headers can share one catalog; a CATIA file never does.
            return Rebuild(data, False, "nested-work-limit", (f"at {at}",))
        if not nested.needs_rebuild:
            log.append(f"nested@{at}: whole")
            continue
        try:
            order, _, starts = _rebuild_region(current, nested, whole=False)
        except StreamCatalogError as exc:
            return Rebuild(data, False, f"nested@{at}: {exc.reason}", (str(exc),))
        region = io.BytesIO()
        _write_spans(region, current, order)
        if out is None:  # never write into the input
            out = _sized_buffer(len(data))
            _write_spans(out, data, [(0, len(data))])
        current = b""  # drop the old value before writing, or ``out`` copies
        out.seek(at)
        out.write(region.getbuffer())
        _patch_extents(out, starts, 0)
        current = out.getvalue()
        log.append(f"nested@{at}: moved")
        moved = True
    if not moved:
        return Rebuild(data, False, None, tuple(log))
    return Rebuild(current, True, None, tuple(log))


def in_one_piece(data) -> bytes:
    """``data`` with every stream in one piece (same object when whole).

    Accepts ``bytes``-like buffers (``bytes``, ``bytearray``,
    ``memoryview``, a read-only ``mmap``) and returns the input object
    unchanged when nothing moves or when the rebuild fails closed; see
    :func:`rebuild_streams` for the reason.
    """
    return rebuild_streams(data).data
