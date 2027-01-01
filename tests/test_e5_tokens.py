"""Tests for the shared E5 compact token decoder (:mod:`catpart.geometry.e5_tokens`)."""

from __future__ import annotations

import pytest

from catpart.brep import stored_topology
from catpart.geometry import e5_planar, e5_tokens

_TRAILING = bytes((0x11, 0x22, 0x33, 0x44, 0x55))
_MEASURED_PLANAR_TAGS = frozenset((0x08, 0x10, 0x18, 0x30, 0x38, 0x78))
_UNMEASURED_4BIT_TAGS = (0x20, 0x28, 0x40, 0x48, 0x50, 0x58, 0x60, 0x68, 0x70)


def _reference_expected(
    tag: int, trail: bytes, mode: e5_tokens.TagMode
) -> tuple[int, int] | None:
    if tag >= 0x80:
        return tag - 0x80, 1
    if tag == 0 or (tag & 0x07):
        return None
    if mode is e5_tokens.TagMode.E5_PLANAR and tag not in _MEASURED_PLANAR_TAGS:
        return None
    value = 0
    used = 0
    for byte_idx in range(4):
        if tag & (0x08 << byte_idx):
            if used >= len(trail):
                return None
            value |= trail[used] << (8 * byte_idx)
            used += 1
    return value, 1 + used


@pytest.mark.parametrize("mode", [e5_tokens.TagMode.ALL, e5_tokens.TagMode.E5_PLANAR])
def test_compact_all_1536_cases_bytes_and_memoryview(mode: e5_tokens.TagMode) -> None:
    """Every tag byte (0..255) x trailing length (0..5) matches the spec."""
    for tag in range(256):
        for trail_len in range(6):
            trail = _TRAILING[:trail_len]
            payload = bytes((tag,)) + trail
            expected = _reference_expected(tag, trail, mode)
            assert e5_tokens.compact(payload, 0, mode=mode) == expected
            assert e5_tokens.compact(memoryview(payload), 0, mode=mode) == expected
            # Sliced memoryview at a non-zero base offset.
            padded = b"\xff\x00" + payload + b"\xaa"
            view = memoryview(padded)[2 : 2 + len(payload)]
            assert e5_tokens.compact(view, 0, mode=mode) == expected


def test_wrapper_parity_across_all_1536_cases() -> None:
    """stored_topology.compact and e5_planar._reference_token match e5_tokens."""
    for tag in range(256):
        for trail_len in range(6):
            payload = bytes((tag,)) + _TRAILING[:trail_len]
            assert stored_topology.compact(payload, 0) == e5_tokens.compact(
                payload, 0, mode=e5_tokens.TagMode.ALL
            )
            assert e5_planar._reference_token(payload, 0) == e5_tokens.compact(
                payload, 0, mode=e5_tokens.TagMode.E5_PLANAR
            )


@pytest.mark.parametrize("tag", _UNMEASURED_4BIT_TAGS)
def test_e5_planar_fails_closed_on_unmeasured_masks(tag: int) -> None:
    payload = bytes((tag, 0x11, 0x22, 0x33, 0x44))
    assert e5_tokens.compact(payload, 0, mode=e5_tokens.TagMode.ALL) is not None
    assert stored_topology.compact(payload, 0) is not None
    assert e5_tokens.compact(payload, 0, mode=e5_tokens.TagMode.E5_PLANAR) is None
    assert e5_planar._reference_token(payload, 0) is None

    refs_payload = bytes((0x81,)) + payload
    assert e5_tokens.references(refs_payload, mode=e5_tokens.TagMode.ALL) is not None
    assert stored_topology.references(refs_payload) is not None
    assert e5_tokens.references(refs_payload, mode=e5_tokens.TagMode.E5_PLANAR) is None
    assert e5_planar._references(refs_payload) is None


@pytest.mark.parametrize("mode", [e5_tokens.TagMode.ALL, e5_tokens.TagMode.E5_PLANAR])
def test_compact_and_references_bounds_and_truncation(mode: e5_tokens.TagMode) -> None:
    assert e5_tokens.compact(b"", 0, mode=mode) is None
    assert e5_tokens.compact(b"\x80", 1, mode=mode) is None
    assert e5_tokens.compact(b"\x80", -1, mode=mode) is None
    assert e5_tokens.compact(b"\x00\x18\x34\x12", 1, mode=mode) == (0x1234, 4)

    assert e5_tokens.references(b"", mode=mode) is None
    assert e5_tokens.references(b"\x80", mode=mode) == ([], 1)
    assert e5_tokens.references(memoryview(b"\x82\x85\x08\x7f"), mode=mode) == (
        [5, 0x7F],
        4,
    )
    # Oversized count rejected by the early remaining-length bound check.
    assert e5_tokens.references(b"\x78\xff\xff\xff\x7f", mode=mode) is None
    # Truncated token inside reference list.
    assert e5_tokens.references(b"\x81\x18\x34", mode=mode) is None


def test_references_return_types_preserved() -> None:
    payload = b"\x82\x85\x18\x34\x12"
    st_result = stored_topology.references(payload)
    assert st_result == ((5, 0x1234), 5)
    assert isinstance(st_result[0], tuple)

    ep_result = e5_planar._references(payload)
    assert ep_result == ([5, 0x1234], 5)
    assert isinstance(ep_result[0], list)
