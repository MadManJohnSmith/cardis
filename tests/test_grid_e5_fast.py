"""Fast-path parity for the ``e5 0d`` record walk (``grid._records``).

The marker scan used to be a one-byte Python walk; it now jumps to the
next marker with the buffer's own ``find`` when the buffer has one
(``bytes``/``bytearray``) and keeps the walk only for a ``memoryview``.
These tests pin bit-for-bit parity against the one-byte reference on
synthetic buffers (exact chains, short chains, false or overlapping
``e5 0d`` hits inside payloads, several buffer types and windows) and a
sanity/speed check on a multi-megabyte buffer with a few markers.

Fixtures are synthetic; no corpus binary is read.
"""

from __future__ import annotations

import struct

import pytest

from catpart.geometry import grid

import fixtures_gen
from timing_guard import best_seconds


def record(payload: bytes, cls: int = 0x00E7, ident: int = 1) -> bytes:
    """``e5 0d | flag | class:u16le | length:u32le | id:u32le | payload``."""
    return (
        b"\xe5\x0d"
        + b"\x03"
        + struct.pack("<H", cls)
        + struct.pack("<I", len(payload))
        + struct.pack("<I", ident)
        + payload
    )


def records_reference(data, lo: int, hi: int):
    """The pre-optimization one-byte walk, verbatim (the parity oracle)."""
    out = []
    pos = lo
    while pos < hi - grid.E5_HEADER_BYTES:
        first = grid._parse_record(data, pos, hi)
        if first is None:
            pos += 1
            continue
        run = []
        walk = pos
        while walk < hi:
            parsed = grid._parse_record(data, walk, hi)
            if parsed is None:
                break
            run.append(parsed)
            walk = parsed[1]
        if len(run) >= grid.E5_MIN_CHAIN:
            out.extend((pos, payload, end, cls) for payload, end, cls in run)
            pos = walk
        else:
            pos += 1
    return out


def part(records: bytes) -> bytes:
    """A CATPrtCont block with a record stream after it."""
    block = fixtures_gen.storage_property_block(b"CATPrtCont", b"CATContainer")
    return block + b"\x00" * 64 + records


def good_chain() -> bytes:
    return (
        record(b"", cls=0x000E)
        + record(b"", cls=0x00E7)
        + record(b"", cls=0x000D)
    )


def synthetic_buffers() -> dict[str, bytes]:
    """Buffers exercising every branch of the admitted-run walk."""
    return {
        "empty": b"",
        "junk_only": b"\x00\x11\x22" * 40,
        "exact_chain": good_chain(),
        "short_chain": record(b"") * (grid.E5_MIN_CHAIN - 1),
        "lone_marker": b"\xe5\x0d",
        "trailing_marker": b"\x00" * 20 + b"\xe5\x0d",
        # Markers inside admitted payloads are never visited as starts.
        "marker_in_payload": record(b"\xe5\x0d" * 3) * grid.E5_MIN_CHAIN,
        # ... but a short run is not admitted, so the scan resumes inside it.
        "short_chain_marker_in_payload": record(b"\xe5\x0d\xe5\x0d")
        * (grid.E5_MIN_CHAIN - 1),
        "overlapping_markers": b"\xe5\x0d\xe5\x0d\xe5\x0d\x03\x00\x00",
        "bad_length": (
            b"\xe5\x0d\x03\xe7\x00"
            + struct.pack("<I", grid.E5_MAX_PAYLOAD + 1)
            + b"\x00" * 4
        ),
        "truncated_record": record(b"abcdef")[:-2],
        "two_runs": good_chain() + b"junk" + good_chain(),
        "junk_then_run": b"\x00" * 100 + good_chain() + b"\x11" * 50,
        "run_then_short": good_chain() + record(b""),
        "short_then_run": record(b"") + good_chain(),
    }


BUFFER_TYPES = {
    "bytes": bytes,
    "bytearray": bytearray,
    "memoryview": memoryview,
}


@pytest.mark.parametrize("name", sorted(synthetic_buffers()))
@pytest.mark.parametrize("kind", sorted(BUFFER_TYPES))
def test_records_match_the_one_byte_reference(name: str, kind: str) -> None:
    raw = synthetic_buffers()[name]
    data = BUFFER_TYPES[kind](raw)
    assert grid._records(data, 0, len(raw)) == records_reference(data, 0, len(raw))


@pytest.mark.parametrize("kind", sorted(BUFFER_TYPES))
@pytest.mark.parametrize("lo, trim", [(0, 0), (4, 0), (0, 7), (3, 5)])
def test_records_match_the_reference_on_windows(kind: str, lo: int, trim: int) -> None:
    raw = b"\x00" * 5 + good_chain() + b"\x00" * 10 + good_chain() + b"\x00" * 5
    data = BUFFER_TYPES[kind](raw)
    hi = len(raw) - trim
    assert grid._records(data, lo, hi) == records_reference(data, lo, hi)


def test_public_e5_records_matches_the_reference_on_a_part() -> None:
    data = part(good_chain() + record(b"") + good_chain())
    expected = []
    for block, hi in grid.regions(data):
        for _start, payload, end, cls in records_reference(data, block, hi):
            expected.append((payload, end, cls))
    assert grid.e5_records(data) == expected
    # The three pieces are contiguous, so they chain into one 7-record run.
    assert len(expected) == 2 * grid.E5_MIN_CHAIN + 1


def test_multi_megabyte_scan_is_fast_and_finds_the_few_markers() -> None:
    filler = b"\x00" * (4 << 20)
    data = filler + good_chain() + filler + good_chain() + filler
    (elapsed,), (found,) = best_seconds(lambda: grid._records(data, 0, len(data)))
    assert len(found) == 2 * grid.E5_MIN_CHAIN
    # A one-byte walk would visit ~12M positions; find is milliseconds.
    # The bound is deliberately generous so it never flakes in CI.
    assert elapsed < 2.0
