"""Tests for the semantic byte map and diff attribution (dyn-65).

Corpus-free: synthetic CATIA-shaped fixtures from ``fixtures_gen``, the
assembly fixture generator and hand-built framed records.  The central
invariants -- exact total partition, non-overlap, and
``attributed + unexplained == changed`` -- are checked on genuine-shaped
documents and on garbage of every size.
"""

from __future__ import annotations

import json
import random
import struct

import pytest

from catpart.byte_map import (
    LAYER_ASSEMBLY,
    LAYER_CONTAINER_TABLE,
    LAYER_GEOMETRY,
    LAYER_HEADER,
    LAYER_SPEC_TREE,
    LAYER_STORAGE,
    LAYER_TRAILER,
    LAYER_UNMAPPED,
    ByteSpan,
    DocumentByteMap,
    _best_pool_candidate,
    map_document_bytes,
    summary,
)
from catpart.diff.byte_attribution import (
    ByteDiffAttribution,
    attribute_diff_regions,
)
from catpart.fixtures_assembly import (
    FRAME_MARK,
    FRAME_TAG_POOL,
    fixture_assembly_canonical,
    scan_structure_pool,
)
from catpart.patch import list_editable_slots
from fixtures_gen import build_catpart, build_fixture


def _samples() -> list[tuple[str, bytes]]:
    return [
        ("empty", b""),
        ("one-byte", b"\x01"),
        ("short", b"\x00" * 31),
        ("header-only", b"\x00" * 32),
        ("zeros", b"\x00" * 500),
        ("garbage", bytes(range(256)) * 3),
        ("random", random.Random(7).randbytes(4096)),
        ("part", build_fixture("part", seed=1)),
        ("product", build_fixture("product", seed=2)),
        ("geometry", build_fixture("part", seed=3, variant="geometry")),
        ("dual-region", build_fixture("part", seed=4, variant="dual-region")),
        ("truncated-table", build_fixture("part", seed=5, variant="truncated-table")),
        ("missing-trailer", build_fixture("part", seed=6, variant="missing-trailer")),
    ]


def _assert_exact(document: DocumentByteMap) -> None:
    assert isinstance(document, DocumentByteMap)
    assert document.is_exact()
    spans = document.spans
    if document.size == 0:
        assert spans == ()
        assert summary(document)["covered_bytes"] == 0
        return
    assert spans
    assert spans[0].start == 0
    assert spans[-1].end == document.size
    position = 0
    for span in spans:
        assert isinstance(span, ByteSpan)
        assert span.start == position
        assert span.end > span.start
        position = span.end
    assert position == document.size
    assert sum(span.length for span in spans) == document.size
    assert document.covered() == document.size


@pytest.mark.parametrize(
    "name,data", _samples(), ids=[name for name, _ in _samples()]
)
def test_exact_partition_on_any_bytes(name: str, data: bytes) -> None:
    _assert_exact(map_document_bytes(data))


@pytest.mark.parametrize(
    "name,data", _samples(), ids=[name for name, _ in _samples()]
)
def test_summary_accounts_for_every_byte(name: str, data: bytes) -> None:
    document = map_document_bytes(data)
    reported = document.summary()
    assert sum(reported["by_layer"].values()) == len(data)
    assert reported["covered_bytes"] == len(data)
    assert reported["mapped_bytes"] + reported["unmapped_bytes"] == len(data)


def test_deterministic() -> None:
    data = build_fixture("part", seed=9, variant="geometry")
    assert map_document_bytes(data) == map_document_bytes(data)
    assert map_document_bytes(bytes(data)) == map_document_bytes(bytearray(data))


def test_input_not_mutated() -> None:
    data = bytearray(build_fixture("part", seed=1))
    before = bytes(data)
    map_document_bytes(data)
    assert bytes(data) == before


def test_json_serialisable() -> None:
    document = map_document_bytes(build_fixture("part", seed=1, variant="geometry"))
    json.dumps(document.to_dict())


def test_children_stay_inside_parent() -> None:
    document = map_document_bytes(build_fixture("part", seed=3, variant="geometry"))
    seen = 0
    for span in document.spans:
        for child in span.children:
            seen += 1
            assert span.start <= child.start < child.end <= span.end
    assert seen > 0


def test_header_span() -> None:
    document = map_document_bytes(build_fixture("part", seed=1))
    first = document.spans[0]
    assert (first.start, first.end) == (0, 32)
    assert first.semantic_layer == LAYER_HEADER
    assert first.kind == "outer_header"
    assert first.confidence == "confirmed"


def test_container_records_are_mapped() -> None:
    data = build_catpart(records=(("CATPrtCont", "CATContainer"),))
    document = map_document_bytes(data)
    records = [
        span
        for span in document.spans
        if span.semantic_layer == LAYER_CONTAINER_TABLE
        and span.kind == "container_record"
    ]
    assert records
    assert any(span.label == "CATPrtCont" for span in records)
    assert all(span.confidence == "confirmed" for span in records)
    assert any(span.children for span in records)


def test_trailer_is_the_last_span() -> None:
    data = build_fixture("part", seed=1)
    document = map_document_bytes(data)
    last = document.spans[-1]
    assert last.semantic_layer == LAYER_TRAILER
    assert last.kind == "trailer"
    assert last.end == len(data)


def test_missing_trailer_still_exact() -> None:
    data = build_fixture("part", seed=6, variant="missing-trailer")
    document = map_document_bytes(data)
    _assert_exact(document)
    assert all(span.semantic_layer != LAYER_TRAILER for span in document.spans)


def test_geometry_store_block_and_children() -> None:
    data = build_fixture("part", seed=3, variant="geometry")
    document = map_document_bytes(data)
    blocks = [
        span
        for span in document.spans
        if span.semantic_layer == LAYER_STORAGE and span.label == "CATStdCont"
    ]
    assert blocks
    children = [child for block in blocks for child in block.children]
    assert any(child.semantic_layer == LAYER_GEOMETRY for child in children)
    assert any(child.kind == "store_body" for child in children)
    assert any(child.kind == "store_catalog_tail" for child in children)


def _framed(name: str) -> bytes:
    raw = name.encode("ascii")
    return bytes((len(raw) + 1,)) + raw


def test_spec_tree_names_and_parameter_value() -> None:
    payload = b"\xfe" + _framed("Length") + b"\xe6" + struct.pack("<d", 12.5)
    data = build_catpart(payload=payload)
    document = map_document_bytes(data)
    names = [
        span
        for span in document.spans
        if span.semantic_layer == LAYER_SPEC_TREE and span.kind == "spec_name"
    ]
    values = [
        span
        for span in document.spans
        if span.semantic_layer == LAYER_SPEC_TREE and span.kind == "parameter_value"
    ]
    assert names
    assert values
    assert any(span.length == 9 for span in values)  # e6 + f64


def test_assembly_records_and_pool_are_mapped() -> None:
    fixture = fixture_assembly_canonical(seed=42)
    document = map_document_bytes(fixture.product_bytes)
    assembly = [span for span in document.spans if span.semantic_layer == LAYER_ASSEMBLY]
    kinds = {span.kind for span in assembly}
    assert "transform_129b" in kinds
    assert "structure_pool" in kinds
    pool = [span for span in assembly if span.kind == "structure_pool"][0]
    assert pool.children


def test_garbage_is_explicitly_unmapped() -> None:
    document = map_document_bytes(b"\x00" * 500)
    assert document.spans
    unmapped = [
        span for span in document.spans if span.semantic_layer == LAYER_UNMAPPED
    ]
    assert unmapped
    assert all(span.kind == "unmapped_gap" for span in unmapped)
    assert document.summary()["unmapped_bytes"] == 500 - 32


# ---------------------------------------------------------------------------
# diff attribution


def _assert_exact_attribution(result: ByteDiffAttribution) -> None:
    assert isinstance(result, ByteDiffAttribution)
    assert result.is_exact()
    assert result.attributed_bytes + result.unexplained_bytes == result.changed_bytes
    assert result.changed_bytes >= 0
    if result.changed_bytes:
        assert 0.0 <= result.explained_fraction <= 1.0


def test_identical_documents_attribute_nothing() -> None:
    data = build_fixture("part", seed=1, variant="geometry")
    result = attribute_diff_regions(data, data)
    _assert_exact_attribution(result)
    assert result.identical
    assert result.changed_bytes == 0
    assert result.regions == ()


@pytest.mark.parametrize(
    "a,b",
    [
        (b"", b""),
        (b"", b"abc"),
        (b"abc", b""),
        (b"\x00" * 40, b"\xff" * 40),
        (random.Random(1).randbytes(777), random.Random(2).randbytes(999)),
        (build_fixture("part", seed=1), build_fixture("part", seed=2)),
        (
            build_fixture("part", seed=3, variant="geometry"),
            build_fixture("part", seed=4, variant="geometry"),
        ),
        (
            build_fixture("product", seed=5),
            build_fixture("product", seed=6),
        ),
    ],
)
def test_attribution_is_exact_on_any_pair(a: bytes, b: bytes) -> None:
    result = attribute_diff_regions(a, b)
    _assert_exact_attribution(result)
    if a == b:
        assert result.changed_bytes == 0
    else:
        assert result.changed_bytes > 0


def test_regions_sum_to_changed_bytes() -> None:
    a = build_fixture("part", seed=1)
    b = build_fixture("part", seed=2)
    result = attribute_diff_regions(a, b)
    assert not result.truncated
    assert sum(region.length for region in result.regions) == result.changed_bytes
    assert sum(region.attributed for region in result.regions) == result.attributed_bytes
    assert (
        sum(region.unexplained for region in result.regions)
        == result.unexplained_bytes
    )


def test_geometry_change_is_attributed_to_the_storage_block() -> None:
    data = build_fixture("part", seed=3, variant="geometry")
    document = map_document_bytes(data)
    body = next(
        child
        for span in document.spans
        for child in span.children
        if child.kind == "store_body" and child.length > 8
    )
    mutated = bytearray(data)
    mutated[body.start + body.length // 2] ^= 0xFF
    result = attribute_diff_regions(data, bytes(mutated))
    _assert_exact_attribution(result)
    assert result.attributed_bytes > 0
    assert LAYER_STORAGE in result.by_layer or LAYER_GEOMETRY in result.by_layer


def test_parameter_value_change_is_attributed_to_the_spec_tree() -> None:
    def document(value: float) -> bytes:
        return build_catpart(
            payload=b"\xfe" + _framed("Length") + b"\xe6" + struct.pack("<d", value)
        )

    result = attribute_diff_regions(document(12.5), document(13.5))
    _assert_exact_attribution(result)
    assert result.by_layer.get(LAYER_SPEC_TREE, 0) > 0


def test_container_rename_is_reported_by_container_name() -> None:
    a = build_catpart(records=(("CATPrtCont", "CATContainer"),))
    b = build_catpart(records=(("CATMechProdCont", "CATContainer"),))
    result = attribute_diff_regions(a, b)
    _assert_exact_attribution(result)
    assert any("CATPrtCont" in name for name in result.by_container)


def test_empty_side_attributes_only_covered_bytes() -> None:
    data = build_fixture("part", seed=1)
    result = attribute_diff_regions(b"", data)
    _assert_exact_attribution(result)
    assert result.changed_bytes == len(data)
    # The synthetic file is heavily mapped, so most inserted bytes attribute.
    assert result.attributed_bytes > 0


def test_summary_and_to_dict() -> None:
    a = build_fixture("part", seed=1)
    b = build_fixture("part", seed=2)
    result = attribute_diff_regions(a, b)
    document = result.to_dict()
    json.dumps(document)
    assert document["changed_bytes"] == result.changed_bytes
    assert document["attributed_bytes"] == result.attributed_bytes
    assert document["unexplained_bytes"] == result.unexplained_bytes


# #1301.1: a widened name's byte length is not its character count.
_WIDE_NAME = "abcd\u6f22\u6f22"  # 6 characters, 10 bytes; U+6F22 starts with 0xE6


def _wide_parameter(pad: int) -> bytes:
    raw = _WIDE_NAME.encode("utf-8")
    return (b"\x00" * 8 + b"\xfe" + bytes((len(raw) + 1,)) + raw + b"\x00" * pad
            + b"\xe6" + struct.pack("<d", 12.5) + b"\x00" * 40)


@pytest.mark.parametrize("pad", [0, 23])
def test_widened_parameter_name_is_measured_in_bytes(pad: int) -> None:
    data = build_catpart(payload=_wide_parameter(pad))
    document = map_document_bytes(data)
    by_kind = {
        span.kind: span for span in document.spans
        if span.semantic_layer == LAYER_SPEC_TREE
    }
    name_start = data.index(_WIDE_NAME.encode("utf-8"))
    value_start = data.index(b"\xe6" + struct.pack("<d", 12.5))
    assert by_kind["spec_name"].end == name_start + len(_WIDE_NAME.encode("utf-8"))
    assert by_kind["parameter_value"].start == value_start
    slots = [s for s in list_editable_slots(data) if s.name == _WIDE_NAME]
    assert [(s.offset, s.current_value) for s in slots] == [(value_start + 1, 12.5)]


def test_widened_name_value_at_the_window_edge_keeps_its_span() -> None:
    # The scanner's last accepted offset: a window that starts inside the name
    # (character count) ends before the value does.
    data = build_catpart(payload=_wide_parameter(31))
    spans = map_document_bytes(data).spans
    value = [s for s in spans if s.kind == "parameter_value"]
    assert [s.start for s in value] == [data.index(b"\xe6" + struct.pack("<d", 12.5))]


# ---------------------------------------------------------------------------
# _best_pool_candidate boundary and equivalence tests


def _build_framed_pool(items: list[str], table_bytes: bytes = b"") -> bytes:
    chain = b"".join(
        bytes((len(raw) + 1,)) + raw
        for raw in (item.encode("utf-8") for item in items)
    )
    ln = 6 + len(table_bytes) + len(chain)
    return (
        FRAME_MARK
        + bytes((FRAME_TAG_POOL,))
        + struct.pack("<I", ln)
        + table_bytes
        + chain
    )


@pytest.mark.parametrize(
    "buf",
    [
        b"",
        b"\xfe",
        b"\xfe\x7c",
        FRAME_MARK + bytes((FRAME_TAG_POOL,)),
        FRAME_MARK + bytes((FRAME_TAG_POOL,)) + b"\x00\x00\x00\x00",
    ],
)
def test_best_pool_candidate_short_buffers(buf: bytes) -> None:
    assert len(buf) < 8
    assert _best_pool_candidate(buf) is None


@pytest.mark.parametrize("trailing_len", [3, 4, 5, 6, 7])
def test_best_pool_candidate_marker_in_trailing_seven_bytes(trailing_len: int) -> None:
    marker = FRAME_MARK + bytes((FRAME_TAG_POOL,))
    buf = b"\x00" * 16 + marker + b"\x00" * (trailing_len - len(marker))
    assert _best_pool_candidate(buf) is None


def test_best_pool_candidate_false_positive_inside_header() -> None:
    marker = FRAME_MARK + bytes((FRAME_TAG_POOL,))
    valid_pool = _build_framed_pool(["ASMPRODUCT", "_PartNumber", "Base"])

    # Overlapping valid pool at offset 3 (inside [0, 7) header) is skipped.
    assert _best_pool_candidate(marker + valid_pool) is None

    # Valid pool immediately after the 7-byte false-positive header is found at offset 7.
    buf = marker + b"\xff\xff\xff\xff" + valid_pool
    result = _best_pool_candidate(buf)
    assert result is not None
    tokens, count, start, end, spans = result
    assert (tokens, count, start, end) == (2, 3, 7, 7 + len(valid_pool))
    assert [payload.decode("utf-8") for _, _, payload in spans] == [
        "ASMPRODUCT",
        "_PartNumber",
        "Base",
    ]


def test_best_pool_candidate_multiple_candidates_and_equivalence() -> None:
    pool_a = _build_framed_pool(["ASMPRODUCT", "_PartNumber", "Alpha"])
    pool_b = _build_framed_pool(
        ["ASMPRODUCT", "_PartNumber", "_Position", "Beta"],
        table_bytes=b"\xff",
    )
    prefix = b"\x00" * 11
    gap = b"\x00" * 5
    buf = prefix + pool_a + gap + pool_b

    expected_start = len(prefix) + len(pool_a) + len(gap)
    expected_end = expected_start + len(pool_b)

    best = _best_pool_candidate(buf)
    scanned = scan_structure_pool(buf)
    assert best is not None
    assert scanned is not None

    tokens, count, start, end, spans = best
    assert (tokens, count) == (scanned[0], scanned[1])
    assert (start, end) == (expected_start, expected_end)
    assert [payload.decode("utf-8") for _, _, payload in spans] == scanned[2]


def _build_overlapping_framing_payload(
    k: int, m: int, *, with_tokens: bool = True
) -> bytes:
    tail = b"\x0bASMPRODUCT\x07PRDREP" if with_tokens else b"\x05HELLO\x05WORLD"
    total_len = k * 254 + m + len(tail)
    out = bytearray()
    for j in range(k):
        h = 254 * j
        ln = total_len - h - 1
        out.extend(FRAME_MARK)
        out.append(FRAME_TAG_POOL)
        out.extend(struct.pack("<I", ln))
        out.extend(b"\x01" * 247)
    out.extend(b"\x01" * m)
    out.extend(tail)
    return bytes(out)


def test_overlapping_framing_headers_bounded_and_selects_first() -> None:
    payload = _build_overlapping_framing_payload(40, 4000, with_tokens=True)
    scanned = scan_structure_pool(payload)
    best = _best_pool_candidate(payload)
    assert scanned is not None
    assert best is not None
    tok_count, item_count, texts = scanned
    c_tokens, c_items, c_start, c_end, _spans = best
    assert (tok_count, item_count) == (c_tokens, c_items)
    assert tok_count == 2
    assert c_start == 0
    assert c_end == len(payload)
    assert texts[-2:] == ["ASMPRODUCT", "PRDREP"]

    no_tokens = _build_overlapping_framing_payload(40, 4000, with_tokens=False)
    assert scan_structure_pool(no_tokens) is None
    assert _best_pool_candidate(no_tokens) is None


