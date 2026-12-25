"""Semantic byte map of a CATIA V5 document (dyn-65).

:func:`map_document_bytes` partitions ``[0, len(data))`` of any byte string
into a gap-free, non-overlapping sequence of :class:`ByteSpan` records, each
labelled with the semantic layer that owns it, a kind, the
``docs/format/dictionary.json`` entry it relies on and a confidence label
(``confirmed`` / ``candidate`` / ``inference`` / ``negative`` / ``unknown``).

The map only reuses shipped decoders -- it never re-decodes a structure:

- the outer header (:mod:`catpart.header`),
- the container-name table (:mod:`catpart.containers`),
- storage blocks and nested stream stores (:mod:`catpart.geometry.store`),
- spec-tree framed names and value sites
  (:mod:`catpart.parametric.spec_tree`),
- assembly transform records, ``_Position`` matrices and the framed
  structure pool (:mod:`catpart.fixtures_assembly`),
- the tail region and the trailer (:mod:`catpart.trailer`).

Every structural claim is clamped to the buffer and given a priority; the
partition then assigns each elementary byte interval to the highest-priority
claim covering it (a stable, deterministic sweep).  Bytes no decoder claims
stay :data:`LAYER_UNMAPPED`.  Because the partition is built from the buffer
length alone, the accounting invariants hold for *any* input -- empty,
truncated, random or a genuine part/product:

    spans[0].start == 0
    spans[-1].end == len(data)
    spans[i].end == spans[i + 1].start
    sum(span.end - span.start for span in spans) == len(data)

Nested structures (a stream store inside a storage block, a registration
block, a container's name area, pool items) travel as ``children`` of the
top-level span that contains them; children never participate in the
top-level partition.
"""

from __future__ import annotations

import dataclasses
import heapq
import struct

from catpart import containers, header, trailer
from catpart.geometry import store as store_lib
from catpart.parametric import spec_tree
from catpart import fixtures_assembly as assembly_lib

# ---------------------------------------------------------------------------
# vocabulary

CONFIDENCE_CONFIRMED = "confirmed"
CONFIDENCE_CANDIDATE = "candidate"
CONFIDENCE_INFERENCE = "inference"
CONFIDENCE_NEGATIVE = "negative"
CONFIDENCE_UNKNOWN = "unknown"

CONFIDENCE_RANK = {
    CONFIDENCE_CONFIRMED: 4,
    CONFIDENCE_CANDIDATE: 3,
    CONFIDENCE_INFERENCE: 2,
    CONFIDENCE_NEGATIVE: 1,
    CONFIDENCE_UNKNOWN: 0,
}

LAYER_HEADER = "header"
LAYER_CONTAINER_TABLE = "container_table"
LAYER_STORAGE = "storage_block"
LAYER_GEOMETRY = "geometry_store"
LAYER_SPEC_TREE = "spec_tree"
LAYER_ASSEMBLY = "assembly"
LAYER_TAIL = "tail_catalog"
LAYER_TRAILER = "trailer"
LAYER_UNMAPPED = "unmapped"

#: Priorities of the top-level claim families (higher wins a shared byte).
_PRIO_HEADER = 100
_PRIO_TRAILER = 95
_PRIO_REGISTRATION = 94
_PRIO_CONTAINER = 90
_PRIO_STORAGE = 80
#: Validated assembly records are more specific than a storage-block region,
#: so they stay visible inside one (a transform is attributed as a transform).
_PRIO_ASSEMBLY = 85
_PRIO_VALUE = 62
_PRIO_SPEC_NAME = 60
_PRIO_STRING_POOL = 55
_PRIO_TAIL = 20

_DICT_HEADER = "header.outer"
_DICT_CONTAINER = "container_table"
_DICT_STORAGE = "storage_block"
_DICT_NESTED_STORE = "nested_store"
_DICT_NESTED_CATALOG = "nested_store.catalog_tail"
_DICT_TAIL = "tail_catalog"
_DICT_TRAILER = "trailer"
_DICT_REGISTRATION = "trailer.registration"
_DICT_STRING = "string_framing"
_DICT_FEATURE = "feature_name_framing"
_DICT_PARAM_VALUE = "parameter_value"
_DICT_TRANSFORM = "transform_record"
_DICT_POSITION = "position_layer"
_DICT_POOL = "product_pool"
_DICT_POOL_ITEM = "product_pool.items"


# ---------------------------------------------------------------------------
# dataclasses


@dataclasses.dataclass(frozen=True)
class ByteSpan:
    """One labelled byte interval ``[start, end)``.

    ``semantic_layer`` is the owning decoder family, ``kind`` the concrete
    structure, ``dictionary_id`` the ``docs/format/dictionary.json`` entry
    the label relies on (``None`` when the bytes are unmapped), ``label`` a
    container/block/record name when one exists, and ``confidence`` the
    evidence label.  ``children`` are nested spans inside this one; they are
    informative and never part of the top-level partition.
    """

    start: int
    end: int
    semantic_layer: str
    kind: str
    dictionary_id: str | None = None
    confidence: str = CONFIDENCE_UNKNOWN
    label: str | None = None
    children: tuple["ByteSpan", ...] = ()

    @property
    def length(self) -> int:
        return self.end - self.start

    def to_dict(self, *, with_children: bool = True) -> dict:
        document = {
            "start": self.start,
            "end": self.end,
            "length": self.length,
            "semantic_layer": self.semantic_layer,
            "kind": self.kind,
            "dictionary_id": self.dictionary_id,
            "confidence": self.confidence,
            "label": self.label,
        }
        if with_children:
            document["children"] = [child.to_dict() for child in self.children]
        return document


@dataclasses.dataclass(frozen=True)
class DocumentByteMap:
    """The exact top-level partition of one document's bytes."""

    size: int
    spans: tuple[ByteSpan, ...]

    def __iter__(self):
        return iter(self.spans)

    def __len__(self) -> int:
        return len(self.spans)

    def covered(self) -> int:
        return sum(span.length for span in self.spans)

    def is_exact(self) -> bool:
        """Whether the partition is gap-free, non-overlapping and total."""
        if self.size == 0:
            return not self.spans
        position = 0
        for span in self.spans:
            if span.start != position or span.end <= span.start:
                return False
            position = span.end
        return position == self.size

    def summary(self) -> dict:
        """Per-layer, per-kind and per-confidence byte totals."""
        by_layer: dict[str, int] = {}
        by_kind: dict[str, int] = {}
        by_confidence: dict[str, int] = {}
        for span in self.spans:
            length = span.length
            by_layer[span.semantic_layer] = by_layer.get(span.semantic_layer, 0) + length
            by_kind[span.kind] = by_kind.get(span.kind, 0) + length
            by_confidence[span.confidence] = (
                by_confidence.get(span.confidence, 0) + length
            )
        mapped = self.size - by_layer.get(LAYER_UNMAPPED, 0)
        return {
            "size": self.size,
            "spans": len(self.spans),
            "covered_bytes": self.covered(),
            "mapped_bytes": mapped,
            "unmapped_bytes": by_layer.get(LAYER_UNMAPPED, 0),
            "coverage": (mapped / self.size) if self.size else 0.0,
            "by_layer": dict(sorted(by_layer.items())),
            "by_kind": dict(sorted(by_kind.items())),
            "by_confidence": dict(sorted(by_confidence.items())),
        }

    def to_dict(self) -> dict:
        document = {
            "size": self.size,
            "spans": [span.to_dict() for span in self.spans],
        }
        document["summary"] = self.summary()
        return document


def summary(byte_map: DocumentByteMap) -> dict:
    """Module-level alias of :meth:`DocumentByteMap.summary`."""
    return byte_map.summary()


# ---------------------------------------------------------------------------
# claim construction helpers


@dataclasses.dataclass(frozen=True)
class _Claim:
    priority: int
    sequence: int
    span: ByteSpan


def _child(
    data_len: int,
    start: int,
    end: int,
    layer: str,
    kind: str,
    dictionary_id: str | None,
    confidence: str,
    label: str | None = None,
) -> ByteSpan | None:
    start = max(0, min(data_len, int(start)))
    end = max(0, min(data_len, int(end)))
    if end <= start:
        return None
    return ByteSpan(start, end, layer, kind, dictionary_id, confidence, label)


class _ClaimBuilder:
    def __init__(self, size: int) -> None:
        self.size = size
        self.claims: list[_Claim] = []
        self._sequence = 0

    def add(
        self,
        start: int,
        end: int,
        layer: str,
        kind: str,
        *,
        priority: int,
        dictionary_id: str | None = None,
        confidence: str = CONFIDENCE_UNKNOWN,
        label: str | None = None,
        children: tuple[ByteSpan, ...] = (),
    ) -> None:
        start = max(0, min(self.size, int(start)))
        end = max(0, min(self.size, int(end)))
        if end <= start:
            return
        span = ByteSpan(
            start,
            end,
            layer,
            kind,
            dictionary_id,
            confidence,
            label,
            tuple(children),
        )
        self.claims.append(_Claim(priority, self._sequence, span))
        self._sequence += 1


# ---------------------------------------------------------------------------
# header


def _claim_header(data: bytes, builder: _ClaimBuilder) -> None:
    size = len(data)
    if size == 0:
        return
    if size < header.HEADER_SIZE:
        builder.add(
            0,
            size,
            LAYER_HEADER,
            "truncated_header",
            priority=_PRIO_HEADER,
            dictionary_id=_DICT_HEADER,
            confidence=CONFIDENCE_UNKNOWN,
        )
        return
    magic_ok = bytes(data[: header.MAGIC_SIZE]).rstrip(b"\x00") == b"V5_CFV2"
    builder.add(
        0,
        header.HEADER_SIZE,
        LAYER_HEADER,
        "outer_header",
        priority=_PRIO_HEADER,
        dictionary_id=_DICT_HEADER,
        confidence=CONFIDENCE_CONFIRMED if magic_ok else CONFIDENCE_CANDIDATE,
    )


# ---------------------------------------------------------------------------
# container table


def _container_claims(data: bytes, builder: _ClaimBuilder) -> None:
    """Every validated container record, reusing ``containers._parse_record``."""
    buf = bytes(data[: containers.SCAN_WINDOW])
    anchor = containers.ANCHOR.to_bytes(4, "little")
    pos = buf.find(anchor)
    seen: set[int] = set()
    while pos >= 0:
        if pos < header.HEADER_SIZE:
            pos = buf.find(anchor, pos + 1)
            continue
        start = pos - 32
        parsed = containers._parse_record(buf, start)  # noqa: SLF001 - the shipped model
        if parsed is None:
            pos = buf.find(anchor, pos + 1)
            continue
        record, end = parsed
        if start in seen:
            pos = buf.find(anchor, end)
            continue
        seen.add(start)
        children: list[ByteSpan] = []
        f10 = int.from_bytes(buf[start + 36 : start + 40], "little")
        area = (f10 - 1) * 8 if f10 >= 1 else 0
        names = _child(
            builder.size,
            start + 40,
            start + 40 + area,
            LAYER_CONTAINER_TABLE,
            "container_names",
            _DICT_CONTAINER,
            CONFIDENCE_CONFIRMED,
            record.name,
        )
        if names is not None:
            children.append(names)
        builder.add(
            start,
            end,
            LAYER_CONTAINER_TABLE,
            "container_record",
            priority=_PRIO_CONTAINER,
            dictionary_id=_DICT_CONTAINER,
            confidence=CONFIDENCE_CONFIRMED,
            label=record.name,
            children=tuple(children),
        )
        pos = buf.find(anchor, end)


# ---------------------------------------------------------------------------
# storage blocks / nested stores


def _outer_dword8(data: bytes) -> int:
    return int.from_bytes(data[8:12], "big") if len(data) >= 12 else 0


def _storage_claims(data: bytes, builder: _ClaimBuilder) -> None:
    try:
        blocks = store_lib.valid_blocks(data)
    except (TimeoutError, MemoryError):
        raise
    except Exception:  # noqa: BLE001 - a malformed table just labels less
        return
    if not blocks:
        return
    # Deduplicate identical (start, name) reports, keep file order.
    unique: list[tuple[int, str]] = []
    seen: set[int] = set()
    for start, name in blocks:
        if start in seen:
            continue
        seen.add(start)
        unique.append((start, name))
    d8 = _outer_dword8(data)
    for start, name in unique:
        try:
            end = store_lib.probe_region(data, start, unique, d8)
        except (TimeoutError, MemoryError):
            raise
        except Exception:  # noqa: BLE001
            end = len(data)
        children: list[ByteSpan] = []
        try:
            store = store_lib.locate_store(data, start, unique, d8)
        except (TimeoutError, MemoryError):
            raise
        except Exception:  # noqa: BLE001 - ExportError: no store, block still real
            store = None
        if store is not None:
            if store.origin_kind == store_lib.ORIGIN_KIND_HEADER:
                head = _child(
                    builder.size,
                    store.origin,
                    store.origin + store_lib.HEADER_LEN,
                    LAYER_GEOMETRY,
                    "store_header",
                    _DICT_NESTED_STORE,
                    CONFIDENCE_CANDIDATE,
                )
                if head is not None:
                    children.append(head)
            body = _child(
                builder.size,
                store.body_lo,
                store.body_hi,
                LAYER_GEOMETRY,
                "store_body",
                _DICT_NESTED_STORE,
                CONFIDENCE_CANDIDATE,
            )
            if body is not None:
                children.append(body)
            catalog = _child(
                builder.size,
                store.body_hi,
                store.body_hi + store.catalog_len,
                LAYER_GEOMETRY,
                "store_catalog_tail",
                _DICT_NESTED_CATALOG,
                CONFIDENCE_CANDIDATE,
            )
            if catalog is not None:
                children.append(catalog)
        builder.add(
            start,
            end,
            LAYER_STORAGE,
            "storage_block",
            priority=_PRIO_STORAGE,
            dictionary_id=_DICT_STORAGE,
            confidence=CONFIDENCE_CONFIRMED,
            label=name,
            children=tuple(children),
        )


# ---------------------------------------------------------------------------
# spec tree


def _value_span(data: bytes, item) -> tuple[int, int] | None:
    if item.value is None:
        return None
    needle = bytes((spec_tree.VALUE_TAG,)) + struct.pack("<d", item.value)
    start = item.offset + len(item.name.encode("utf-8"))
    pos = data.find(needle, start, start + spec_tree.VALUE_WINDOW + len(needle))
    if pos < 0:
        return None
    return pos, pos + len(needle)


def _spec_tree_claims(data: bytes, builder: _ClaimBuilder) -> None:
    try:
        tree = spec_tree.scan_spec_tree(data)
    except (TimeoutError, MemoryError):
        raise
    except Exception:  # noqa: BLE001 - the scanner is total, but never trust it
        return
    name_spans: list[tuple[int, int]] = []
    for item in tree.items:
        start = item.offset - 1
        end = item.offset + len(item.name.encode("utf-8"))
        dictionary = (
            _DICT_FEATURE if item.kind == spec_tree.KIND_FEATURE else _DICT_STRING
        )
        builder.add(
            start,
            end,
            LAYER_SPEC_TREE,
            "spec_name",
            priority=_PRIO_SPEC_NAME,
            dictionary_id=dictionary,
            confidence=item.confidence,
        )
        name_spans.append((max(0, start), min(builder.size, end)))
        if item.kind == spec_tree.KIND_PARAMETER:
            value = _value_span(data, item)
            if value is not None:
                builder.add(
                    value[0],
                    value[1],
                    LAYER_SPEC_TREE,
                    "parameter_value",
                    priority=_PRIO_VALUE,
                    dictionary_id=_DICT_PARAM_VALUE,
                    confidence=CONFIDENCE_CANDIDATE,
                )
    # String pools: contiguous runs of framed names (small gaps between them).
    name_spans.sort()
    cluster_start: int | None = None
    cluster_end = -1
    for start, end in name_spans:
        if cluster_start is None:
            cluster_start, cluster_end = start, end
        elif start - cluster_end <= 16:
            cluster_end = max(cluster_end, end)
        else:
            _add_string_pool(builder, cluster_start, cluster_end)
            cluster_start, cluster_end = start, end
    if cluster_start is not None:
        _add_string_pool(builder, cluster_start, cluster_end)


def _add_string_pool(builder: _ClaimBuilder, start: int, end: int) -> None:
    if end - start <= 0:
        return
    builder.add(
        start,
        end,
        LAYER_SPEC_TREE,
        "string_pool",
        priority=_PRIO_STRING_POOL,
        dictionary_id=_DICT_STRING,
        confidence=CONFIDENCE_CANDIDATE,
    )


# ---------------------------------------------------------------------------
# assembly records


def _walk_chain_spans(
    data: bytes, start: int, end: int
) -> list[tuple[int, int, bytes]]:
    """Typed short/long items of a pool body with their byte extents.

    The decode law is :func:`catpart.fixtures_assembly.walk_chain`; this
    walker only keeps the offsets so the pool items can be mapped.
    """
    items: list[tuple[int, int, bytes]] = []
    i = start
    while i < end:
        lead = data[i]
        if lead == 0x00:
            if i + 5 > end:
                return []
            length = struct.unpack_from("<I", data, i + 1)[0]
            if length == 0 or i + 5 + length > end:
                return []
            items.append((i, i + 5 + length, data[i + 5 : i + 5 + length]))
            i += 5 + length
        else:
            total = lead
            if total == 0 or i + total > end:
                return []
            items.append((i, i + total, data[i + 1 : i + total]))
            i += total
    return items


def _best_pool_candidate(data: bytes):
    """The framed structure pool ``scan_structure_pool`` would pick, with offsets."""
    candidates = []
    i = 0
    size = len(data)
    frame_mark = assembly_lib.FRAME_MARK
    while i < size - 7:
        if data[i : i + 2] == frame_mark and data[i + 2] == assembly_lib.FRAME_TAG_POOL:
            length = struct.unpack_from("<I", data, i + 3)[0]
            for table_bytes in (0, 1, 2):
                payload_start = i + 7 + table_bytes
                payload_end = i + 1 + length
                if (
                    int(length) == 6 + table_bytes + (payload_end - payload_start)
                    and payload_end <= size
                ):
                    chain = assembly_lib.walk_chain(data, payload_start, payload_end)
                    if chain:
                        texts = [
                            payload.decode("utf-8", "replace") for _, payload in chain
                        ]
                        tokens = sum(
                            1 for text in texts if text in assembly_lib.POOL_TOKENS
                        )
                        if tokens >= 2:
                            candidates.append(
                                (
                                    tokens,
                                    len(texts),
                                    i,
                                    payload_end,
                                    _walk_chain_spans(data, payload_start, payload_end),
                                )
                            )
            i += 6
        i += 1
    if not candidates:
        return None
    candidates.sort(key=lambda candidate: (candidate[0], candidate[1]), reverse=True)
    return candidates[0]


def _assembly_claims(data: bytes, builder: _ClaimBuilder) -> None:
    try:
        records = assembly_lib.parse_129b_transform_records(data)
    except (TimeoutError, MemoryError):
        raise
    except Exception:  # noqa: BLE001
        records = []
    for record in records:
        offset = record["offset"]
        builder.add(
            offset,
            offset + 129,
            LAYER_ASSEMBLY,
            "transform_129b",
            priority=_PRIO_ASSEMBLY,
            dictionary_id=_DICT_TRANSFORM,
            confidence=CONFIDENCE_CONFIRMED,
        )
    try:
        positions = assembly_lib.parse_position_matrix_records(data)
    except (TimeoutError, MemoryError):
        raise
    except Exception:  # noqa: BLE001
        positions = []
    for record in positions:
        offset = record["offset"]
        builder.add(
            offset,
            offset + 2 + len(record["matrix"]),
            LAYER_ASSEMBLY,
            "position_8d81",
            priority=_PRIO_ASSEMBLY,
            dictionary_id=_DICT_POSITION,
            confidence=CONFIDENCE_CANDIDATE,
        )
    try:
        pool = _best_pool_candidate(data)
    except (TimeoutError, MemoryError):
        raise
    except Exception:  # noqa: BLE001
        pool = None
    if pool is None:
        return
    _tokens, _items, start, end, chain = pool
    children = tuple(
        child
        for item_start, item_end, _text in chain
        if (
            child := _child(
                builder.size,
                item_start,
                item_end,
                LAYER_ASSEMBLY,
                "pool_item",
                _DICT_POOL_ITEM,
                CONFIDENCE_CANDIDATE,
            )
        )
        is not None
    )
    builder.add(
        start,
        end,
        LAYER_ASSEMBLY,
        "structure_pool",
        priority=_PRIO_ASSEMBLY - 1,
        dictionary_id=_DICT_POOL,
        confidence=CONFIDENCE_CANDIDATE,
        children=children,
    )


# ---------------------------------------------------------------------------
# tail region and trailer


def _trailer_claims(data: bytes, builder: _ClaimBuilder) -> None:
    size = len(data)
    try:
        info = trailer.parse_trailer(data)
    except (TimeoutError, MemoryError):
        raise
    except Exception:  # noqa: BLE001
        info = None
    trailer_start = size
    if info is not None:
        start = size - trailer.TRAILER_SIZE
        trailer_start = start
        builder.add(
            start,
            size,
            LAYER_TRAILER,
            "trailer",
            priority=_PRIO_TRAILER,
            dictionary_id=_DICT_TRAILER,
            confidence=CONFIDENCE_CONFIRMED,
        )
        if info.registration is not None:
            reg = info.registration_offset
            builder.add(
                reg,
                reg + 41,
                LAYER_TRAILER,
                "registration_block",
                priority=_PRIO_REGISTRATION,
                dictionary_id=_DICT_REGISTRATION,
                confidence=CONFIDENCE_CONFIRMED,
                label=info.registration.company,
            )
    d8 = _outer_dword8(data)
    if header.HEADER_SIZE <= d8 < trailer_start:
        builder.add(
            d8,
            trailer_start,
            LAYER_TAIL,
            "tail_region",
            priority=_PRIO_TAIL,
            dictionary_id=_DICT_TAIL,
            confidence=CONFIDENCE_CANDIDATE,
        )


# ---------------------------------------------------------------------------
# partition


def _identity(span: ByteSpan) -> tuple:
    return (
        span.semantic_layer,
        span.kind,
        span.dictionary_id,
        span.confidence,
        span.label,
        span.children,
    )


def _merge(spans: list[ByteSpan]) -> tuple[ByteSpan, ...]:
    merged: list[ByteSpan] = []
    for span in spans:
        if (
            merged
            and merged[-1].end == span.start
            and _identity(merged[-1]) == _identity(span)
        ):
            previous = merged[-1]
            merged[-1] = dataclasses.replace(previous, end=span.end)
        else:
            merged.append(span)
    return tuple(merged)


def _unmapped(start: int, end: int) -> ByteSpan:
    return ByteSpan(start, end, LAYER_UNMAPPED, "unmapped_gap", None, CONFIDENCE_UNKNOWN)


def _partition(size: int, claims: list[_Claim]) -> tuple[ByteSpan, ...]:
    """Assign every byte interval to the highest-priority covering claim."""
    if size <= 0:
        return ()
    points = {0, size}
    for claim in claims:
        points.add(claim.span.start)
        points.add(claim.span.end)
    ordered_points = sorted(points)
    ordered_claims = sorted(
        claims, key=lambda claim: (claim.span.start, -claim.priority, claim.sequence)
    )
    heap: list[tuple[int, int, int, ByteSpan]] = []
    index = 0
    spans: list[ByteSpan] = []
    for position in range(len(ordered_points) - 1):
        lo = ordered_points[position]
        hi = ordered_points[position + 1]
        while index < len(ordered_claims) and ordered_claims[index].span.start <= lo:
            claim = ordered_claims[index]
            heapq.heappush(
                heap,
                (-claim.priority, claim.sequence, claim.span.end, claim.span),
            )
            index += 1
        while heap and heap[0][2] <= lo:
            heapq.heappop(heap)
        if hi <= lo:
            continue
        if heap:
            winner = heap[0][3]
            spans.append(
                ByteSpan(
                    lo,
                    hi,
                    winner.semantic_layer,
                    winner.kind,
                    winner.dictionary_id,
                    winner.confidence,
                    winner.label,
                    winner.children,
                )
            )
        else:
            spans.append(_unmapped(lo, hi))
    return _merge(spans)


# ---------------------------------------------------------------------------
# public entry point


def map_document_bytes(data: bytes | bytearray | memoryview) -> DocumentByteMap:
    """Partition ``data`` into an exact, labelled semantic byte map.

    Total on any bytes-like input: a decoder that cannot validate a structure
    simply contributes no claim, and the uncovered bytes stay
    :data:`LAYER_UNMAPPED`.  Never mutates the input.
    """
    raw = bytes(data)
    builder = _ClaimBuilder(len(raw))
    _claim_header(raw, builder)
    _container_claims(raw, builder)
    _storage_claims(raw, builder)
    _assembly_claims(raw, builder)
    _spec_tree_claims(raw, builder)
    _trailer_claims(raw, builder)
    spans = _partition(len(raw), builder.claims)
    return DocumentByteMap(size=len(raw), spans=spans)
