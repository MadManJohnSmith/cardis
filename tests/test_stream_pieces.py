"""Synthetic tests for :mod:`catpart.stream_pieces` (N-265, #1147).

Every fixture is built in the test from the record law: no CATIA binaries.
"""

from __future__ import annotations

import importlib.util
import tracemalloc
from pathlib import Path

import catpart.stream_pieces as sp
import fixtures_gen
from catpart.geometry import export

V5 = sp.V5_MAGIC
HEADER = 32


# ---------------------------------------------------------------------------
# fixture builder


def _name_field(name: str) -> bytes:
    raw = name.encode("utf-16-be") + b"\x00\x00"
    return len(raw).to_bytes(2, "big") + raw


def _record_len(seq: int, k: int, name: str | None) -> int:
    size = sp.RECORD_HEAD + sp.EXTENT_SIZE * k
    if seq == sp.STREAM_ROOT:
        size += sp.ROOT_EXTRA
    if name is None:
        size += 4 + len(sp.CB_END)  # the trailer follows the last record
    else:
        size += sp.NAME_PREFIX + len(_name_field(name))
    return size


def _record(seq: int, kind: int, size: int, extents, name: str | None) -> bytes:
    """One catalog record: [head M][k extents][prefix 78][name], or no name."""
    k = len(extents)
    m = sp.RECORD_HEAD + sp.EXTENT_SIZE * k
    head = bytearray(m)
    head[0:4] = m.to_bytes(4, "big")
    head[4:8] = seq.to_bytes(4, "big")
    head[8:10] = kind.to_bytes(2, "big")
    head[14:18] = size.to_bytes(4, "big")
    head[82:86] = k.to_bytes(4, "big")
    for i, (start, length, position, index) in enumerate(extents):
        at = sp.RECORD_HEAD + sp.EXTENT_SIZE * i
        head[at : at + 4] = start.to_bytes(4, "big")
        head[at + 4 : at + 8] = length.to_bytes(4, "big")
        head[at + 8 : at + 12] = length.to_bytes(4, "big")
        head[at + 12 : at + 16] = position.to_bytes(4, "big")
        head[at + 16 : at + 20] = index.to_bytes(4, "big")
    extra = b"\x00" * sp.ROOT_EXTRA if seq == sp.STREAM_ROOT else b""
    if name is None:
        # the last record: [u32 catalog length][CB__END], no name field
        return bytes(head) + extra + b"\x00\x00\x00\x00" + sp.CB_END
    return bytes(head) + extra + b"\x00" * sp.NAME_PREFIX + _name_field(name)


def build_file(
    streams,
    layout,
    *,
    catalog_after: int | None = None,
    root_blob: bytes = b"ROOTDATA",
    filler: bytes = b"",
):
    """Build one synthetic V5 file.

    ``streams``: ``[(name, payload, cuts)]``; ``cuts`` splits the payload
    into pieces.  ``layout``: the file order of the slots as
    ``(stream index, piece index)`` - every piece exactly once.
    ``catalog_after``: place the catalog after that many layout slots
    (default: at the end); the rest of the slots follow it.
    ``filler``: bytes inserted after every slot (a gap the catalog does
    not name).
    """
    pieces = []
    for stream_i, (name, payload, cuts) in enumerate(streams):
        bounds = [0, *cuts, len(payload)]
        for i in range(len(bounds) - 1):
            pieces.append(
                {
                    "stream": stream_i,
                    "payload": payload[bounds[i] : bounds[i + 1]],
                    "position": bounds[i],
                    "index": i,
                }
            )
    assert sorted(layout) == sorted((p["stream"], p["index"]) for p in pieces)
    slots = [next(p for p in pieces if (p["stream"], p["index"]) == key) for key in layout]
    before = slots if catalog_after is None else slots[:catalog_after]
    after = [] if catalog_after is None else slots[catalog_after:]

    names = [name for name, _, _ in streams]
    ks = [len(cuts) + 1 for _, _, cuts in streams]
    catalog_len = (
        sp.PREAMBLE_SIZE
        + _record_len(sp.STREAM_ROOT, 1, "root")
        + sum(
            _record_len(i + 2, ks[i], names[i] if i < len(names) - 1 else None)
            for i in range(len(streams))
        )
    )

    pos = HEADER
    root_start = pos
    pos += len(root_blob)
    for piece in before:
        piece["start"] = pos
        pos += len(piece["payload"]) + len(filler)
    catalog_at = pos
    pos += catalog_len
    for piece in after:
        piece["start"] = pos
        pos += len(piece["payload"]) + len(filler)

    extents = {i: [] for i in range(len(streams))}
    for piece in pieces:
        extents[piece["stream"]].append(
            (piece["start"], len(piece["payload"]), piece["position"], piece["index"])
        )
    catalog = bytearray(sp.PREAMBLE_SIZE)
    catalog[0:16] = sp.CB0001
    catalog += _record(sp.STREAM_ROOT, 0, 0, [(root_start, len(root_blob), 0, 1)], "root")
    for i, (name, payload, cuts) in enumerate(streams):
        catalog += _record(
            i + 2,
            sp.TYPE_STREAM,
            len(payload),
            extents[i],
            name if i < len(streams) - 1 else None,
        )
    trailer = len(catalog) - 4 - len(sp.CB_END)
    catalog[trailer : trailer + 4] = len(catalog).to_bytes(4, "big")
    assert len(catalog) == catalog_len, (len(catalog), catalog_len)

    # the physical layout: header, before slots, catalog, after slots
    chunks = [bytes([0]) * 0]
    body = bytearray(root_blob)
    for piece in before:
        body.extend(piece["payload"])
        body.extend(filler)
    head = bytearray(HEADER)
    head[0:8] = V5
    head[8:12] = catalog_at.to_bytes(4, "big")
    head[12:16] = len(catalog).to_bytes(4, "big")
    head[16:24] = b"\xff" * 8
    rest = bytearray()
    for piece in after:
        rest.extend(piece["payload"])
        rest.extend(filler)
    chunks = [bytes(head), bytes(body), bytes(catalog), bytes(rest)]
    return b"".join(chunks)


def _catalog(data, origin=0):
    catalog = sp.read_catalog(data, origin)
    assert catalog is not None
    return catalog


def _record_offset(data, index: int) -> int:
    """Offset of catalog record ``index`` (0 = root) in a fixture."""
    catalog = _catalog(data)
    p = catalog.start + sp.PREAMBLE_SIZE
    for _ in range(index):
        m = int.from_bytes(data[p : p + 4], "big")
        seq = int.from_bytes(data[p + 4 : p + 8], "big")
        q = p + m
        if seq == sp.STREAM_ROOT:
            q += sp.ROOT_EXTRA
        ln = int.from_bytes(data[q + sp.NAME_PREFIX : q + sp.NAME_PREFIX + 2], "big")
        p = q + sp.NAME_PREFIX + 2 + ln
    return p


# ---------------------------------------------------------------------------
# the walk


def test_pieces_ascending():
    data = build_file(
        [("A", b"a" * 30, [10, 20])],
        layout=[(0, 0), (0, 1), (0, 2)],
    )
    (stream,) = _catalog(data).streams
    assert [p.position for p in stream.pieces] == [0, 10, 20]
    assert [p.length for p in stream.pieces] == [10, 10, 10]
    assert [p.start for p in stream.pieces] == sorted(p.start for p in stream.pieces)
    # pieces listed in order and contiguous: nothing to move
    assert _catalog(data).fragmented
    assert not _catalog(data).needs_rebuild


def test_pieces_descending_list_order():
    data = build_file(
        [("A", b"a" * 30, [10, 20])],
        layout=[(0, 2), (0, 0), (0, 1)],
    )
    (stream,) = _catalog(data).streams
    # the law sorts by position whatever order the file lists them
    assert [p.position for p in stream.pieces] == [0, 10, 20]
    assert [p.start for p in stream.pieces] != sorted(p.start for p in stream.pieces)
    assert _catalog(data).fragmented
    assert b"".join(
        data[p.start : p.start + p.length] for p in stream.pieces
    ) == b"a" * 30


def test_k_one_two_six():
    payload = bytes(range(60))
    data = build_file(
        [
            ("one", payload[:12], []),
            ("two", payload[12:36], [8]),
            ("six", payload[36:], [4, 8, 12, 16, 20]),
        ],
        layout=[(2, 5), (0, 0), (1, 1), (2, 0), (1, 0), (2, 3), (2, 1), (2, 4), (2, 2)],
    )
    by_seq = {s.seq: s for s in _catalog(data).streams}
    assert len(by_seq[2].pieces) == 1  # one
    assert len(by_seq[3].pieces) == 2  # two
    assert len(by_seq[4].pieces) == 6  # six


# ---------------------------------------------------------------------------
# the rebuild


def test_whole_file_returns_the_same_object():
    data = build_file(
        [("A", b"a" * 30, []), ("B", b"b" * 8, [])],
        layout=[(0, 0), (1, 0)],
    )
    assert sp.in_one_piece(data) is data
    result = sp.rebuild_streams(data)
    assert not result.moved and result.reason is None


def _assert_catalog_names(data, rebuilt, origin=0, source_origin=0):
    """The rebuilt catalog finds every stream, whole, and nothing is left to move."""
    before, after = _catalog(data, source_origin), _catalog(rebuilt, origin)
    assert not after.needs_rebuild
    for old, new in zip(before.entries, after.entries, strict=True):
        assert (old.seq, old.size, old.name) == (new.seq, new.size, new.name)
        want = b"".join(data[p.start : p.end] for p in old.pieces)
        assert b"".join(rebuilt[p.start : p.end] for p in new.pieces) == want
        if new.seq != sp.STREAM_ROOT:
            start = new.pieces[0].start
            assert rebuilt[start : start + new.size] == want


def test_rebuild_puts_each_stream_in_one_piece():
    streams = [
        ("A", bytes(range(30)), [10, 20]),
        ("B", b"B" * 25, [5]),
        ("C", b"C" * 6, []),
    ]
    payloads = {i + 2: payload for i, (name, payload, _) in enumerate(streams)}
    data = build_file(
        streams,
        layout=[(0, 2), (1, 1), (0, 0), (2, 0), (1, 0), (0, 1)],
    )
    result = sp.rebuild_streams(data)
    assert result.moved and result.reason is None
    assert len(result.data) == len(data)
    for payload in payloads.values():
        assert payload in result.data
    _assert_catalog_names(data, result.data)


def test_a_second_rebuild_finds_nothing_to_move():
    data = build_file(
        [("A", bytes(range(30)), [10, 20]), ("B", b"B" * 25, [5])],
        layout=[(0, 2), (1, 1), (0, 0), (1, 0), (0, 1)],
        catalog_after=2,
    )
    once = sp.in_one_piece(data)
    assert once != data
    assert sp.in_one_piece(once) is once


def test_a_stream_goes_where_its_opening_bytes_are():
    # The second piece sits in a hole before the block that names the
    # stream: the stream must stay behind that block.
    data = build_file(
        [("BLOCK", b"b" * 8, []), ("STORE", b"S" * 10 + b"T" * 4, [10])],
        layout=[(1, 1), (0, 0), (1, 0)],
    )
    out = sp.rebuild_streams(data)
    assert out.reason is None
    assert out.moved
    assert b"b" * 8 + b"S" * 10 + b"T" * 4 in out.data


def _catalog_without_starts(data) -> bytes:
    """The bytes of the catalog, with the starts of its pieces set to zero."""
    catalog = _catalog(data)
    raw = bytearray(data[catalog.start : catalog.end])
    for piece in (piece for entry in catalog.entries for piece in entry.pieces):
        raw[piece.at - catalog.start : piece.at - catalog.start + 4] = bytes(4)
    return bytes(raw)


def test_rebuild_is_a_permutation():
    import collections

    data = build_file(
        [("A", b"0123456789", [3, 7]), ("B", b"abcdef", [2])],
        layout=[(0, 1), (1, 1), (0, 2), (0, 0), (1, 0)],
        filler=b"GAP!",
    )
    rebuilt = sp.in_one_piece(data)
    assert len(rebuilt) == len(data)
    old, new = _catalog(data), _catalog(rebuilt)
    assert collections.Counter(data[: old.start]) == collections.Counter(rebuilt[: new.start])
    assert _catalog_without_starts(data) == _catalog_without_starts(rebuilt)
    _assert_catalog_names(data, rebuilt)


def test_catalog_in_the_middle_moves_and_patches_dword8():
    data = build_file(
        [("A", b"A" * 20, [10]), ("B", b"B" * 12, [6])],
        layout=[(0, 0), (0, 1), (1, 0), (1, 1)],
        catalog_after=1,  # A's second piece sits after the catalog
        filler=b"..",
    )
    old_catalog = int.from_bytes(data[8:12], "big")
    catalog = _catalog(data)
    payloads = {stream.seq: stream for stream in catalog.streams}
    result = sp.rebuild_streams(data)
    assert result.moved and result.reason is None
    new_catalog = int.from_bytes(result.data[8:12], "big")
    assert new_catalog != old_catalog
    assert _catalog_without_starts(data) == _catalog_without_starts(result.data)
    _assert_catalog_names(data, result.data)
    assert len(result.data) == len(data)
    for seq, stream in payloads.items():
        start = stream.pieces[0].start
        payload = b"".join(
            data[p.start : p.start + p.length] for p in stream.pieces
        )
        assert result.data[start : start + stream.size] == payload, seq


def test_nested_file_split_across_part_stores():
    nested = build_file(
        [("NA", b"n" * 18, [6]), ("NB", b"m" * 10, [4])],
        layout=[(0, 1), (1, 1), (0, 0), (1, 0)],
    )
    cut = [len(nested) // 3, 2 * len(nested) // 3]
    outer = build_file(
        [("MainDataStream", nested, cut), ("Other", b"o" * 40, [15])],
        layout=[(0, 1), (1, 1), (0, 2), (1, 0), (0, 0)],
    )
    result = sp.rebuild_streams(outer)
    assert result.moved and result.reason is None
    at = result.data.find(V5, 8)
    assert at > 0
    inner = _catalog(result.data, at)
    assert inner.start == at + int.from_bytes(result.data[at + 8 : at + 12], "big")
    for payload in (b"n" * 18, b"m" * 10):
        assert payload in result.data
    _assert_catalog_names(nested, result.data, origin=at)


def test_the_mesh_export_reads_each_stream_in_one_piece():
    store = fixtures_gen._geometry_store("geometry")
    body = store[HEADER : int.from_bytes(store[8:12], "big")]
    nested = build_file([("MainDataStream", body, [])], layout=[(0, 0)], root_blob=b"")
    block = fixtures_gen._nested_store_block(b"CATStdCont", nested)
    third = len(block) // 3
    whole = build_file([("Part", block, []), ("Other", b"o" * 90, [])], layout=[(0, 0), (1, 0)])
    split = build_file(
        [("Part", block, [third, 2 * third]), ("Other", b"o" * 90, [30])],
        layout=[(0, 2), (1, 0), (0, 0), (1, 1), (0, 1)],
    )
    _summary, vertices, triangles = export._export_data(whole)
    assert triangles
    assert export._export_data(split)[1:] == (vertices, triangles)


# ---------------------------------------------------------------------------
# fail closed


def _assert_fails(data, reason):
    result = sp.rebuild_streams(data)
    assert not result.moved
    assert result.data is data
    assert reason in (result.reason or ""), result.reason


def _nested(streams, layout):
    """A whole outer file whose stream holds a nested file."""
    return build_file([("Part", build_file(streams, layout), [])], layout=[(0, 0)])


def test_the_input_never_changes():
    data = bytearray(_nested([("N", b"n" * 18, [6])], [(0, 1), (0, 0)]))
    before = bytes(data)
    result = sp.rebuild_streams(data)
    assert result.moved
    assert data == before != result.data
    assert sp.rebuild_streams(memoryview(before)).data == result.data


def test_a_piece_inside_the_header_fails_closed():
    data = bytearray(build_file([("A", b"a" * 8, [])], layout=[(0, 0)]))
    field = _record_offset(bytes(data), 1) + sp.RECORD_HEAD
    data[field : field + 4] = (8).to_bytes(4, "big")
    _assert_fails(bytes(data), "piece-out-of-range")


def shared_catalog(headers: int) -> bytes:
    """Many nested headers that name one catalog, whose pieces are all empty."""
    size = 16 * headers
    catalog = bytearray(sp.PREAMBLE_SIZE)
    catalog[:16] = sp.CB0001
    catalog += _record(2, sp.TYPE_STREAM, 0, [(0, 0, 0, i) for i in range(200)], None)
    head = b"".join(
        V5 + (size - 16 * i).to_bytes(4, "big") + bytes(4) for i in range(headers)
    )
    return build_file([("Part", head + catalog, [])], layout=[(0, 0)])


def test_headers_that_share_a_catalog_stop_at_the_limit():
    assert sp.rebuild_streams(shared_catalog(3)).reason is None
    _assert_fails(shared_catalog(60), "nested-work-limit")


def test_overlapping_pieces_fail_closed():
    data = bytearray(
        build_file(
            [("A", b"a" * 20, [10]), ("B", b"b" * 20, [10])],
            layout=[(0, 0), (1, 0), (0, 1), (1, 1)],
        )
    )
    # point B's second extent at A's second piece
    a = _catalog(bytes(data)).streams[0]
    b_at = _record_offset(bytes(data), 2)
    field = b_at + sp.RECORD_HEAD + sp.EXTENT_SIZE  # B's extent 1, start field
    data[field : field + 4] = a.pieces[1].start.to_bytes(4, "big")
    _assert_fails(bytes(data), "piece-overlap")


def test_short_stream_fails_closed():
    data = bytearray(
        build_file(
            [("A", b"a" * 20, [10])],
            layout=[(0, 0), (0, 1)],
        )
    )
    p = _record_offset(bytes(data), 1)  # A's record
    data[p + 14 : p + 18] = (21).to_bytes(4, "big")  # declared 21, pieces add to 20
    _assert_fails(bytes(data), "stream-short")


def test_truncated_catalog_fails_closed():
    data = build_file([("A", b"a" * 20, [10])], layout=[(0, 0), (0, 1)])
    catalog = _catalog(data)
    _assert_fails(data[: catalog.start + 70], "catalog-truncated")


def test_bad_record_length_fails_closed():
    data = bytearray(build_file([("A", b"a" * 8, [])], layout=[(0, 0)]))
    p = _record_offset(bytes(data), 0)
    data[p : p + 4] = (999).to_bytes(4, "big")
    _assert_fails(bytes(data), "record-length")


def test_missing_catalog_magic_fails_closed():
    data = bytearray(build_file([("A", b"a" * 8, [])], layout=[(0, 0)]))
    lo = int.from_bytes(data[8:12], "big")
    data[lo] = 0
    _assert_fails(bytes(data), "catalog-magic-missing")


def test_not_a_catia_file():
    data = b"not a catia file at all"
    result = sp.rebuild_streams(data)
    assert not result.moved and result.data is data
    assert result.reason == "not-a-catia-container"


# ---------------------------------------------------------------------------
# the Rust twin's shared fixtures


def test_parity_fixtures_are_fresh():
    """``port/tests/stream_pieces_parity.rs`` compares against this file."""
    root = Path(__file__).resolve().parents[1]
    script = root / "scripts" / "triage" / "gen_n265_stream_pieces_fixtures.py"
    spec = importlib.util.spec_from_file_location("gen_n265", script)
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    assert generator.DEFAULT_OUT.read_text(encoding="utf-8") == generator.render()


# ---------------------------------------------------------------------------
# memory


def test_the_rebuild_holds_one_copy_of_the_file():
    nested = build_file(
        [("A", b"n" * 100_000, [50_000]), ("B", b"m" * 100, [])],
        layout=[(0, 1), (1, 0), (0, 0)],
    )
    data = build_file(
        [("MainDataStream", nested, [len(nested) // 2]), ("Big", b"o" * 2_000_000, [9])],
        layout=[(0, 1), (1, 1), (1, 0), (0, 0)],
    )
    tracemalloc.start()
    try:
        result = sp.rebuild_streams(data)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert result.moved and result.reason is None
    assert any(line.startswith("nested@") and "moved" in line for line in result.log)
    assert type(result.data) is bytes
    # the output, the nested region (twice at most), nothing else of that size
    assert peak < len(data) + 3 * len(nested)


def test_a_nested_rebuild_inside_a_whole_file_leaves_the_input_alone():
    nested = build_file(
        [("A", b"n" * 18, [6, 12]), ("B", b"m" * 10, [])],
        layout=[(0, 2), (1, 0), (0, 0), (0, 1)],
    )
    data = bytearray(build_file([("MainDataStream", nested, [])], layout=[(0, 0)]))
    before = bytes(data)
    result = sp.rebuild_streams(data)
    assert result.moved and result.reason is None
    assert result.log[0] == "outer: whole"
    assert data == before and result.data != before
    assert b"n" * 18 in result.data
