"""Round-trip writer v0 (N-520, #889): header + container table + trailer.

:func:`plan_rewrite` partitions a CATIA V5 document into spans, each tagged
with the ``docs/format/`` page that documents it, and :func:`rewrite_file`
writes the document back from that plan:

- **re-serialised** spans are rebuilt from the parsed models, never copied:
  the outer header bytes 0-24 (:mod:`catpart.header`, header.md 1.1), every
  container-name table record (:mod:`catpart.containers`, container-table.md
  3.1), the writer registration block (:mod:`catpart.trailer`, trailer.md
  4.2) and the 36-byte trailer (trailer.md 4.1);
- **carried** spans are copied byte for byte as typed opaque spans: bytes
  the parsed models do not hold (header bytes 24-32, a record's f7 field,
  the pre-region header area 32-64), the tail catalog region, the storage
  block property sections and the regions the tail catalog names.

The plan fails closed: a byte that no documented span covers is reported as
an uncovered gap, classified by structure, and nothing is written.

Coverage sources, and the page each one cites:

- ``[32, 64)``: the 64-byte header area no catalog region claims
  (tail-catalog.md 2.1, law R1: the region chain starts at 64).  Its extent
  is documented; its content is not (carried opaque).
- ``[dword8, dword8 + dword12)``: the ``CATIA_V5 CB0001\\0`` tail region,
  only when that magic sits at dword8 (tail-catalog.md 2.2, TL-magic, law H1).
- catalog regions: the ``(X, Y)`` region record of every catalog entry the
  documented walk reads (tail-catalog.md 2.3: entry 0, then
  ``[hdr84][xrec13][fil87][name]`` entries; a broken walk continues by the
  resync re-anchoring of TL-walk-ok, whose entries are labelled candidate),
  plus the trailer's final region record ``(B, C)`` (TL-trailer-xrec).  A
  region is accepted only inside the body ``[64, dword8)`` (laws R1/R2).
- catalog extents: every extent of every stream the catalog lists, and the
  free extents of its root record (tail-catalog.md 2.7).  They need the whole
  catalog to decode; otherwise only the region records above count.  On the
  dual-region generation the previous catalog at ``[dword16, dword16 +
  dword20)`` and the streams it lists are claimed too;
- catalogs embedded in the body: the catalog itself, the zero run after it
  and the regions it names (tail-catalog.md 2.6);
- storage block property sections: from a ``34 12 CATStorageProperty``
  block start to the nearest next block, ``OSMX``, ``CATIA_V5 CB0001\\0`` or
  dword8 (payload-blocks.md 5.1, PL-C2 region rule).  The bytes from an
  ``OSMX``/``CB0001`` boundary up to the next block are the stream
  territory (geometry.md 6.1, GE-Z1: claimed by no catalog entry on deep
  files): only a catalog region covers them.

Uncovered bytes are classified by where they lie: inside a stream territory
-> ``geometry-stream``; anywhere else -> ``tail-catalog`` (the body outside
the property sections is documented only through the catalog regions).

Honest limits: the output being byte-identical proves the parsed models plus
the carried spans are lossless; it does not prove CATIA V5 opens the file
(no CATIA session was used), and a carried span is only located, not
understood.
"""

from __future__ import annotations

import dataclasses
import errno
import hashlib
import heapq
import itertools
import mmap
import os
import re
from pathlib import Path

from catpart import containers, header, tail_catalog, trailer
from catpart.export.atomic import write_atomically
from catpart.geometry import store as store_lib
from catpart.tail_catalog import CB0001

#: Version of the summary document :func:`rewrite_file` returns.
REWRITE_SCHEMA_VERSION = 0

PAGE_HEADER = "docs/format/header.md"
PAGE_TAIL = "docs/format/tail-catalog.md"
PAGE_TABLE = "docs/format/container-table.md"
PAGE_TRAILER = "docs/format/trailer.md"
PAGE_PAYLOAD = "docs/format/payload-blocks.md"

STRUCT_HEADER = "header"
STRUCT_TABLE = "container-table"
STRUCT_TAIL = "tail-catalog"
STRUCT_TRAILER = "trailer-registration"
STRUCT_GEOMETRY = "geometry-stream"
#: The failure classes of the round-trip measurement (#889 "Done when").
STRUCTURES = (STRUCT_HEADER, STRUCT_TABLE, STRUCT_TAIL, STRUCT_TRAILER, STRUCT_GEOMETRY)
#: Structure of a storage block property section (not a failure class: the
#: PL-C2 section always covers itself).
STRUCT_PAYLOAD = "payload-block"

MODE_RESERIALISED = "reserialised"
MODE_CARRIED = "carried"

CONFIDENCE_ESTABLISHED = "established"
CONFIDENCE_CANDIDATE = "candidate"

#: The region chain's origin: no catalog region starts below it (law R1).
HEADER_AREA_END = 64
#: Header bytes 24-32: zeros (24-28) / uncaptured (28-32), not parsed.
_HEADER_PARSED_END = 24
OSMX = b"OSMX"
_REGISTRATION_SIZE = 41
_F7_AT = 24  # container record field f7 (open, not reported): S+24..S+28

# Tagging priority of the carried sources (higher wins a shared byte);
# re-serialised spans sit above all of them.
_PRIO_RESERIALISED = 100
_PRIO_CARRIED_FIELD = 90
_PRIO_TAIL = 60
_PRIO_HEADER_AREA = 55
_PRIO_PROPERTY = 50
_PRIO_CATALOG = 40
_PRIO_EMBEDDED_REGION = 30
_PRIO_PREVIOUS = 35
_PRIO_PADDING = 20
_PRIO_FREE = 10

_ZERO_RUN = re.compile(rb"\x00*")

ERROR_NOT_CATIA = "not-a-catia-container"
ERROR_HEADER_RANGE = "header-out-of-range"
ERROR_OVERLAP = "overlapping-structures"
ERROR_TABLE_DRIFT = "table-scan-drift"
ERROR_UNCOVERED = "uncovered-bytes"
ERROR_MISMATCH = "round-trip-mismatch"
ERROR_SAME_PATH = "output-is-input"
ERROR_IO = "io-error"


class RewriteError(Exception):
    """A classified refusal: ``error_class``, the failing ``structure``, ``detail``."""

    def __init__(
        self,
        error_class: str,
        structure: str | None,
        detail: str,
        summary: dict | None = None,
    ) -> None:
        super().__init__(f"{error_class} ({structure}): {detail}")
        self.error_class = error_class
        self.structure = structure
        self.detail = detail
        #: The rewrite summary, when the output was written (round-trip-mismatch).
        self.summary = summary

    def to_json(self) -> dict:
        return {
            "error_class": self.error_class,
            "structure": self.structure,
            "detail": self.detail,
        }


@dataclasses.dataclass(frozen=True)
class Span:
    """One planned byte interval ``[start, end)`` of the output.

    ``payload`` holds the re-serialised bytes of a re-serialised span and is
    ``None`` for a carried span (copied from the input).
    """

    start: int
    end: int
    mode: str
    kind: str
    structure: str
    page: str
    claim: str
    confidence: str = CONFIDENCE_ESTABLISHED
    label: str | None = None
    payload: bytes | None = dataclasses.field(default=None, repr=False, compare=False)

    @property
    def length(self) -> int:
        return self.end - self.start

    def to_json(self) -> dict:
        return {
            "start": self.start,
            "end": self.end,
            "mode": self.mode,
            "kind": self.kind,
            "structure": self.structure,
            "page": self.page,
            "claim": self.claim,
            "confidence": self.confidence,
            "label": self.label,
        }


@dataclasses.dataclass(frozen=True)
class Gap:
    """Bytes ``[start, end)`` no documented span covers."""

    start: int
    end: int
    structure: str

    def to_json(self) -> dict:
        return {"start": self.start, "end": self.end, "structure": self.structure}


@dataclasses.dataclass(frozen=True)
class CatalogEntry:
    """One catalog region record read by the walk (tail-catalog.md 2.3)."""

    name: str
    x: int
    y: int
    resync: bool


@dataclasses.dataclass(frozen=True)
class RewritePlan:
    """The span partition of one document (exact when ``gaps`` is empty)."""

    size: int
    spans: tuple[Span, ...]
    gaps: tuple[Gap, ...]
    catalog: tuple[CatalogEntry, ...]
    walk_complete: bool

    @property
    def covered(self) -> bool:
        return not self.gaps

    def summary(self) -> dict:
        by_kind: dict[str, int] = {}
        by_mode: dict[str, int] = {}
        for span in self.spans:
            by_kind[span.kind] = by_kind.get(span.kind, 0) + span.length
            by_mode[span.mode] = by_mode.get(span.mode, 0) + span.length
        by_structure: dict[str, int] = {}
        for gap in self.gaps:
            by_structure[gap.structure] = (
                by_structure.get(gap.structure, 0) + gap.end - gap.start
            )
        return {
            "size": self.size,
            "spans": len(self.spans),
            "bytes_by_mode": dict(sorted(by_mode.items())),
            "bytes_by_kind": dict(sorted(by_kind.items())),
            "uncovered_bytes": sum(gap.end - gap.start for gap in self.gaps),
            "uncovered_by_structure": dict(sorted(by_structure.items())),
            "catalog": {
                "walk_complete": self.walk_complete,
                "entries_primary": sum(1 for e in self.catalog if not e.resync),
                "entries_resync": sum(1 for e in self.catalog if e.resync),
            },
        }


# ---------------------------------------------------------------------------
# serialisers (the inverse of the shipped parsers)


def serialise_header(info: header.HeaderInfo) -> bytes:
    """Header bytes 0-24 from :class:`catpart.header.HeaderInfo` (header.md 1.1).

    The magic is NUL-padded to 8 bytes; the dwords are big-endian; bytes
    16-24 are the ff x 8 marker or, on the dual-region generation, dword16
    and dword20.
    """
    magic = info.magic.encode("latin-1")
    if len(magic) > header.MAGIC_SIZE:
        raise ValueError(f"magic longer than {header.MAGIC_SIZE} bytes")
    out = magic.ljust(header.MAGIC_SIZE, b"\x00")
    out += info.header_dword.to_bytes(4, "big") + info.header_dword12.to_bytes(4, "big")
    if info.ff8_at_16_24:
        out += header.FF8
    else:
        out += (info.header_dword16 or 0).to_bytes(4, "big")
        out += (info.header_dword20 or 0).to_bytes(4, "big")
    return out


def record_layout(record: containers.ContainerRecord) -> tuple[bytes, bytes]:
    """A container record without its f7 field (container-table.md 3.1).

    Returns ``(head, rest)``: ``head`` is S+0..S+24 (f1, f2, f3, idx, f5,
    f6), ``rest`` is S+28..end (f8, the f9 anchor, f10 by law T1, the
    zero-padded names, the T3 tail constant and the GUID).  The record is
    ``head + f7 + rest``; f7 (S+24..S+28) is open and not reported, so the
    writer carries it.
    """

    def le(value: int) -> bytes:
        return value.to_bytes(4, "little")

    names = (
        record.name.encode("ascii") + b"\x00" + record.parent_name.encode("ascii") + b"\x00"
    )
    area = containers._ceil8(len(names))  # the shipped law T1
    head = (
        le(record.stream_id)
        + le(record.weight)
        + le(record.table_id)
        + le(record.index)
        + le(containers.F5_CONST)
        + le(2)
    )
    rest = (
        le(0)
        + le(containers.ANCHOR)
        + le(area // 8 + 1)
        + names.ljust(area, b"\x00")
        + containers.RECORD_TAIL
        + bytes.fromhex(record.guid)
    )
    return head, rest


def serialise_registration(info: trailer.RegistrationInfo) -> bytes:
    """The 41-byte writer registration block (trailer.md 4.2)."""
    out = info.tag.encode("ascii")
    for text in (info.company, info.product, info.code):
        raw = text.encode("ascii")
        out += len(raw).to_bytes(4, "little") + raw
    return out


def serialise_trailer(info: trailer.TrailerInfo) -> bytes:
    """The 36-byte trailer: seven big-endian dwords + ``CB__END\\0`` (trailer.md 4.1)."""
    dwords = (
        info.a,
        info.registration_offset,
        info.c,
        info.d,
        info.e,
        info.f,
        info.tail_region_length,
    )
    return b"".join(value.to_bytes(4, "big") for value in dwords) + trailer.MARKER


# ---------------------------------------------------------------------------
# tail catalog walk (tail-catalog.md 2.2-2.3; documented, read here only to
# locate the regions it names)


def walk_catalog(tail: bytes, *, resync: bool = True) -> tuple[tuple[CatalogEntry, ...], bool]:
    """Walk the catalog of a tail image (bytes ``dword8..EOF``).

    Delegates to :func:`catpart.tail_catalog.parse_tail_catalog` and returns
    ``(entries, complete)``.  ``resync=False`` stops at the primary walk
    (only established entries).
    """
    catalog = tail_catalog.parse_tail_catalog(tail, resync=resync)
    if catalog is None or catalog.entry0 is None:
        return (), False
    entries = tuple(
        CatalogEntry(name=entry.name.text, x=entry.x, y=entry.y, resync=entry.resync)
        for entry in catalog.entries
    )
    return entries, catalog.walk_complete


# ---------------------------------------------------------------------------
# planning


@dataclasses.dataclass(frozen=True)
class _Claim:
    priority: int
    sequence: int
    span: Span


def _scan_records(data) -> list[tuple[int, int, containers.ContainerRecord]]:
    """The container records with their byte extents, in file order.

    Mirrors :func:`catpart.containers.parse_container_table` (same anchor
    scan, same validator) but keeps each record's start and end offsets.
    """
    buf = bytes(data[: containers.SCAN_WINDOW])
    anchor = containers.ANCHOR.to_bytes(4, "little")
    out: list[tuple[int, int, containers.ContainerRecord]] = []
    pos = buf.find(anchor)
    while pos >= 0:
        if pos < header.HEADER_SIZE:
            pos = buf.find(anchor, pos + 1)
            continue
        parsed = containers._parse_record(buf, pos - 32)  # the shipped model
        if parsed is None:
            pos = buf.find(anchor, pos + 1)
            continue
        record, end = parsed
        out.append((pos - 32, end, record))
        pos = buf.find(anchor, end)
    return out


def _reserialised_claims(data, size: int, info: header.HeaderInfo) -> list[Span]:
    spans = [
        Span(
            0,
            _HEADER_PARSED_END,
            MODE_RESERIALISED,
            "header",
            STRUCT_HEADER,
            PAGE_HEADER,
            "HDR-magic/HDR-dword8/HDR-d8-plus-d12/HDR-ff8",
            payload=serialise_header(info),
        ),
        Span(
            _HEADER_PARSED_END,
            header.HEADER_SIZE,
            MODE_CARRIED,
            "header_reserved",
            STRUCT_HEADER,
            PAGE_HEADER,
            "HDR-zeros-24-28",
            label="bytes 24-32 (24-28 zeros; 28-32 open)",
        ),
    ]
    records = _scan_records(data)
    if [r for _, _, r in records] != containers.parse_container_table(data):
        raise RewriteError(
            ERROR_TABLE_DRIFT, STRUCT_TABLE, "record scan disagrees with parse_container_table"
        )
    for start, end, record in records:
        head, rest = record_layout(record)
        f7 = start + _F7_AT
        spans.append(
            Span(start, f7, MODE_RESERIALISED, "container_record", STRUCT_TABLE,
                 PAGE_TABLE, "TB-found/T1/T2/T3", label=record.name, payload=head)
        )
        spans.append(
            Span(f7, f7 + 4, MODE_CARRIED, "container_record_f7", STRUCT_TABLE,
                 PAGE_TABLE, "(f7) open", label=record.name)
        )
        spans.append(
            Span(f7 + 4, end, MODE_RESERIALISED, "container_record", STRUCT_TABLE,
                 PAGE_TABLE, "TB-found/T1/T2/T3", label=record.name, payload=rest)
        )
    info_trailer = trailer.parse_trailer(data)
    if info_trailer is not None:
        spans.append(
            Span(size - trailer.TRAILER_SIZE, size, MODE_RESERIALISED, "trailer",
                 STRUCT_TRAILER, PAGE_TRAILER, "TR-exists/TR-A..G",
                 payload=serialise_trailer(info_trailer))
        )
        if info_trailer.registration is not None:
            at = info_trailer.registration_offset
            spans.append(
                Span(at, at + _REGISTRATION_SIZE, MODE_RESERIALISED,
                     "registration_block", STRUCT_TRAILER, PAGE_TRAILER,
                     "TR-registration",
                     payload=serialise_registration(info_trailer.registration))
            )
    ordered = sorted(spans, key=lambda span: (span.start, span.end))
    for left, right in itertools.pairwise(ordered):
        if right.start < left.end:
            raise RewriteError(
                ERROR_OVERLAP,
                right.structure,
                f"{right.kind} at {right.start} overlaps {left.kind} [{left.start}, {left.end})",
            )
    return ordered


def _storage_sections(data, d8: int) -> tuple[list[Span], list[tuple[int, int]]]:
    """PL-C2 property sections and the stream territories after them."""
    names: dict[int, str] = {}
    for start, name in store_lib.valid_blocks(data):
        names.setdefault(start, name)
    starts = sorted(names)
    sections: list[Span] = []
    territories: list[tuple[int, int]] = []
    for i, start in enumerate(starts):
        if not HEADER_AREA_END <= start < d8:
            continue
        region_end = min(starts[i + 1], d8) if i + 1 < len(starts) else d8
        boundaries = [
            at
            for at in (data.find(OSMX, start + 2, region_end), data.find(CB0001, start + 2, region_end))
            if at >= 0
        ]
        boundary = min(boundaries) if boundaries else region_end
        sections.append(
            Span(start, boundary, MODE_CARRIED, "storage_block", STRUCT_PAYLOAD,
                 PAGE_PAYLOAD, "PL-C2-region-rule", label=names.get(start))
        )
        if boundary < region_end:
            territories.append((boundary, region_end))
    return sections, territories


def _embedded_claims(data, d8: int, *, resync: bool) -> list[tuple[Span, int]]:
    """Catalogs in the body, their zero padding and regions (tail-catalog.md 2.6)."""
    out: list[tuple[Span, int]] = []
    for found in tail_catalog.find_embedded_catalogs(data, d8, resync=resync):
        out.append(
            (Span(found.start, found.end, MODE_CARRIED, "embedded_catalog", STRUCT_TAIL,
                  PAGE_TAIL, "TL-emb-trailer"), _PRIO_TAIL)
        )
        pad_end = _ZERO_RUN.match(data, found.end, d8).end()
        out.append(
            (Span(found.end, pad_end, MODE_CARRIED, "embedded_catalog_padding", STRUCT_TAIL,
                  PAGE_TAIL, "TL-emb-padding", confidence=CONFIDENCE_CANDIDATE), _PRIO_PADDING)
        )
        # A nested document's regions obey the tail laws (TL-emb-nested); what a
        # catalog with no header of its own names is only a candidate.
        confidence = CONFIDENCE_ESTABLISHED if found.nested else CONFIDENCE_CANDIDATE
        claim = "TL-emb-nested" if found.nested else "TL-emb-before"
        for lo, hi, name in found.regions:
            if lo >= HEADER_AREA_END:
                out.append(
                    (Span(lo, hi, MODE_CARRIED, "embedded_catalog_region", STRUCT_TAIL,
                          PAGE_TAIL, claim, confidence=confidence, label=name),
                     _PRIO_EMBEDDED_REGION)
                )
    return out


def _extent_claims(data, info: header.HeaderInfo) -> list[tuple[Span, int]]:
    """Stream and free extents of the catalog, and the previous one (tail-catalog.md 2.7)."""

    def carried(start: int, end: int, kind: str, claim: str, label: str | None = None) -> Span:
        return Span(start, end, MODE_CARRIED, kind, STRUCT_TAIL, PAGE_TAIL, claim, label=label)

    def streams(catalog, kind: str, claim: str, priority: int):
        return [
            (carried(e.start, e.start + e.length, kind, claim, stream.name), priority)
            for stream in catalog.streams
            for e in stream.extents
            if e.start >= HEADER_AREA_END
        ]

    out: list[tuple[Span, int]] = []
    d8 = info.header_dword
    catalog = tail_catalog.decode_extent_catalog(data[d8 : d8 + info.header_dword12])
    if catalog is not None:
        out += streams(catalog, "catalog_region", "TL-ext-list", _PRIO_CATALOG)
        out += [
            (carried(e.start, e.start + e.length, "free_extent", "TL-ext-free"), _PRIO_FREE)
            for e in catalog.free
            if e.start >= HEADER_AREA_END
        ]
    if info.header_dword16 is not None and info.header_dword20 is not None:
        start, end = info.header_dword16, info.header_dword16 + info.header_dword20
        previous = tail_catalog.decode_extent_catalog(data[start:end])
        if previous is not None:
            out.append((carried(start, end, "previous_catalog", "TL-ext-previous"), _PRIO_PREVIOUS))
            out += streams(previous, "previous_catalog_region", "TL-ext-previous", _PRIO_PREVIOUS)
    return out


def _partition(size: int, claims: list[_Claim]) -> tuple[list[Span], list[tuple[int, int]]]:
    """Assign every byte to the highest-priority claim; return spans + holes."""
    points = {0, size}
    for claim in claims:
        points.add(claim.span.start)
        points.add(claim.span.end)
    ordered_points = sorted(points)
    ordered = sorted(claims, key=lambda c: (c.span.start, -c.priority, c.sequence))
    heap: list[tuple[int, int, int]] = []
    index = 0
    spans: list[Span] = []
    holes: list[tuple[int, int]] = []
    last_claim = None
    for lo, hi in itertools.pairwise(ordered_points):
        while index < len(ordered) and ordered[index].span.start <= lo:
            claim = ordered[index]
            heapq.heappush(heap, (-claim.priority, claim.sequence, claim.span.end))
            index += 1
        while heap and heap[0][2] <= lo:
            heapq.heappop(heap)
        if hi <= lo:
            continue
        if not heap:
            if holes and holes[-1][1] == lo:
                holes[-1] = (holes[-1][0], hi)
            else:
                holes.append((lo, hi))
            last_claim = None
            continue
        sequence = heap[0][1]
        if last_claim == sequence and spans and spans[-1].end == lo:
            spans[-1] = dataclasses.replace(spans[-1], end=hi)
        else:
            winner = claims[sequence].span
            spans.append(dataclasses.replace(winner, start=lo, end=hi))
        last_claim = sequence
    return spans, holes


def plan_rewrite(data, *, resync: bool = True) -> RewritePlan:
    """Plan the rewrite of ``data`` (``bytes`` or a read-only :class:`mmap.mmap`).

    ``resync=False`` drops the candidate-labelled resync catalog entries
    from the coverage (a sensitivity check; the writer always uses them).

    Raises :class:`RewriteError` when the header cannot anchor a plan (fewer
    than 64 bytes, no ``V5_CFV2`` magic, dword8 outside ``[64, size]``),
    when two re-serialised structures overlap, or when the record scan
    drifts from :func:`catpart.containers.parse_container_table`.  Uncovered
    bytes are not an exception here: they come back as classified ``gaps``.
    """
    size = len(data)
    if size < HEADER_AREA_END:
        raise RewriteError(
            ERROR_NOT_CATIA, STRUCT_HEADER, f"{size} bytes: below the 64-byte header area"
        )
    info = header.parse_header(bytes(data[: header.HEADER_SIZE]))
    if info.magic != "V5_CFV2":
        raise RewriteError(ERROR_NOT_CATIA, STRUCT_HEADER, f"magic {info.magic!r}")
    d8 = info.header_dword
    if not HEADER_AREA_END <= d8 <= size:
        raise RewriteError(
            ERROR_HEADER_RANGE, STRUCT_HEADER, f"dword8 {d8} outside [64, {size}]"
        )

    claims: list[_Claim] = []

    def add(span: Span, priority: int) -> None:
        start = max(0, min(size, span.start))
        end = max(0, min(size, span.end))
        if end > start:
            span = dataclasses.replace(span, start=start, end=end)
            claims.append(_Claim(priority, len(claims), span))

    for span in _reserialised_claims(data, size, info):
        add(span, _PRIO_RESERIALISED if span.mode == MODE_RESERIALISED else _PRIO_CARRIED_FIELD)
    add(
        Span(header.HEADER_SIZE, HEADER_AREA_END, MODE_CARRIED, "header_area",
             STRUCT_HEADER, PAGE_TAIL, "TL-R1-min64",
             label="64-byte header area; extent documented, content open"),
        _PRIO_HEADER_AREA,
    )
    tail_magic = bytes(data[d8 : d8 + len(CB0001)]) == CB0001
    entries: tuple[CatalogEntry, ...] = ()
    complete = False
    if tail_magic:
        add(
            Span(d8, d8 + info.header_dword12, MODE_CARRIED, "tail_catalog",
                 STRUCT_TAIL, PAGE_TAIL, "TL-magic/H1"),
            _PRIO_TAIL,
        )
        entries, complete = walk_catalog(bytes(data[d8:size]), resync=resync)
    regions = [(e.x, e.y, e.name, e.resync) for e in entries]
    # Before the region records: at equal priority the strict decode wins.
    for span, priority in _extent_claims(data, info):
        add(span, priority)
    info_trailer = trailer.parse_trailer(data)
    if (
        tail_magic
        and info_trailer is not None
        and info_trailer.a == 1
        and info_trailer.c == info_trailer.d
    ):
        regions.append((info_trailer.registration_offset, info_trailer.c, "(trailer xrec)", False))
    for x, y, name, resync in regions:
        if y > 0 and HEADER_AREA_END <= x and x + y <= d8:
            add(
                Span(x, x + y, MODE_CARRIED, "catalog_region", STRUCT_TAIL, PAGE_TAIL,
                     "TL-walk-ok (resync)" if resync else "xrec/TL-Y-laws",
                     confidence=CONFIDENCE_CANDIDATE if resync else CONFIDENCE_ESTABLISHED,
                     label=name),
                _PRIO_CATALOG,
            )
    for span, priority in _embedded_claims(data, d8, resync=resync):
        add(span, priority)
    sections, territories = _storage_sections(data, d8)
    for span in sections:
        add(span, _PRIO_PROPERTY)

    spans, holes = _partition(size, claims)
    gaps = tuple(_classify(lo, hi, d8, territories) for lo, hi in holes)
    return RewritePlan(
        size=size,
        spans=tuple(spans),
        gaps=tuple(g for split in gaps for g in split),
        catalog=entries,
        walk_complete=complete,
    )


def _classify(lo: int, hi: int, d8: int, territories: list[tuple[int, int]]) -> list[Gap]:
    """Split an uncovered hole at stream-territory edges and classify each piece."""
    if lo < HEADER_AREA_END:
        return [Gap(lo, hi, STRUCT_HEADER)]
    if lo >= d8:
        return [Gap(lo, hi, STRUCT_TAIL)]
    cuts = {lo, hi}
    for start, end in territories:
        if start < hi and end > lo:
            cuts.update(x for x in (start, end) if lo < x < hi)
    points = sorted(cuts)
    out: list[Gap] = []
    for a, b in itertools.pairwise(points):
        inside = any(start <= a < end for start, end in territories)
        structure = STRUCT_GEOMETRY if inside else STRUCT_TAIL
        if out and out[-1].structure == structure and out[-1].end == a:
            out[-1] = Gap(out[-1].start, b, structure)
        else:
            out.append(Gap(a, b, structure))
    return out


# ---------------------------------------------------------------------------
# writing


def first_difference(plan: RewritePlan, data) -> Span | None:
    """The first re-serialised span whose bytes differ from the input, or ``None``."""
    for span in plan.spans:
        if span.payload is not None and bytes(data[span.start : span.end]) != span.payload:
            return span
    return None


_CHUNK = 8 * 1024 * 1024


def _write(plan: RewritePlan, data, fh):
    digest = hashlib.sha256()
    for span in plan.spans:
        if span.payload is not None:
            if len(span.payload) != span.length:
                raise RewriteError(
                    ERROR_MISMATCH, span.structure,
                    f"{span.kind} at {span.start}: model gives {len(span.payload)} bytes "
                    f"for a {span.length}-byte span",
                )
            fh.write(span.payload)
            digest.update(span.payload)
            continue
        position = span.start
        while position < span.end:
            piece = data[position : min(span.end, position + _CHUNK)]
            fh.write(piece)
            digest.update(piece)
            position += len(piece)
    return digest


def _write_output(plan: RewritePlan, data, output: Path):
    """Write the plan to ``output`` atomically and return the digest.

    A link named as output is written through to its target, and a pipe or a
    device is written to directly.
    """
    target = output
    if os.path.islink(output) and (os.path.isfile(output) or not os.path.exists(output)):
        target = Path(os.path.realpath(output))
    if os.path.isfile(target) and not os.access(target, os.W_OK):
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(output))
    digest = []
    write_atomically(target, lambda fh: digest.append(_write(plan, data, fh)))
    return digest[0]


def _hash_plan(plan: RewritePlan, data) -> "hashlib._Hash":
    """Hash the rewritten byte stream without writing to disk."""
    digest = hashlib.sha256()
    for span in plan.spans:
        if span.payload is not None:
            digest.update(span.payload)
            continue
        position = span.start
        while position < span.end:
            piece = data[position : min(span.end, position + _CHUNK)]
            digest.update(piece)
            position += len(piece)
    return digest


def rewrite_buffer(
    data,
    output: Path | None,
    *,
    source: Path | str = "<memory>",
) -> dict:
    """Rewrite an already-mapped byte buffer ``data`` and return ``rewrite-summary-v0``.

    When ``output`` is ``None`` the rewritten byte stream is hashed in memory
    without opening an output file (used by the fitness round-trip check).
    Preserves every :class:`RewriteError` contract of :func:`rewrite_file`.
    """
    if len(data) == 0:
        raise RewriteError(ERROR_NOT_CATIA, STRUCT_HEADER, "empty file")
    try:
        plan = plan_rewrite(data)
        if plan.gaps:
            first = plan.gaps[0]
            raise RewriteError(
                ERROR_UNCOVERED,
                first.structure,
                f"{plan.summary()['uncovered_bytes']} bytes in {len(plan.gaps)} gaps; "
                f"first [{first.start}, {first.end})",
                summary=plan.summary(),
            )
        input_digest = hashlib.sha256(data).hexdigest()
        if output is None:
            output_digest = _hash_plan(plan, data).hexdigest()
        else:
            output_digest = _write_output(plan, data, output).hexdigest()
        differing = first_difference(plan, data)
    except OSError as exc:
        raise RewriteError(ERROR_IO, None, str(exc)) from exc
    summary = {
        "schema_version": REWRITE_SCHEMA_VERSION,
        "input": str(source),
        "output": "" if output is None else str(output),
        "input_sha256": input_digest,
        "output_sha256": output_digest,
        "identical": input_digest == output_digest,
        **plan.summary(),
    }
    if input_digest != output_digest:
        where = differing.to_json() if differing is not None else None
        raise RewriteError(
            ERROR_MISMATCH,
            differing.structure if differing is not None else None,
            f"output sha256 differs; first differing span: {where}",
            summary=summary,
        )
    return summary


def rewrite_file(source: Path, output: Path) -> dict:
    """Rewrite ``source`` to ``output`` and return the ``rewrite-summary-v0`` dict.

    Raises :class:`RewriteError`: the planning refusals of
    :func:`plan_rewrite`, ``uncovered-bytes`` (nothing is written),
    ``output-is-input``, ``io-error``, and ``round-trip-mismatch`` when the
    written bytes differ from the input (the output is kept for inspection;
    the error names the first differing re-serialised structure).  The
    ``uncovered-bytes`` and ``round-trip-mismatch`` errors carry the plan or
    rewrite summary as ``error.summary``.
    """
    try:
        if output.exists() and os.path.samefile(source, output):
            raise RewriteError(ERROR_SAME_PATH, None, f"{output} is the input file")
        size = source.stat().st_size
    except OSError as exc:
        raise RewriteError(ERROR_IO, None, str(exc)) from exc
    if size == 0:
        raise RewriteError(ERROR_NOT_CATIA, STRUCT_HEADER, "empty file")
    try:
        with open(source, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as data:
            return rewrite_buffer(data, output, source=source)
    except OSError as exc:
        raise RewriteError(ERROR_IO, None, str(exc)) from exc


if __name__ == "__main__":  # pragma: no cover - exercised via python -m catpart.rewrite
    import sys

    from catpart.cli import main_rewrite

    sys.exit(main_rewrite())
