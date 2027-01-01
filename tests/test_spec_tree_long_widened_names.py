"""Widened names of 31 and 39 bytes: their length byte is a name byte (#1301)."""

from __future__ import annotations

import pytest

from catpart.parametric.spec_tree import extended_names, framed_names


def _framed(text: str) -> bytes:
    raw = text.encode("utf-8")
    return bytes([len(raw) + 1]) + raw


@pytest.mark.parametrize("size", [30, 31, 32, 38, 39])
@pytest.mark.parametrize("prefix", [b"\x00", b"\x00Body"])
def test_widened_name_of_every_length_is_framed(size: int, prefix: bytes) -> None:
    name = "Pad (" + "a" * (size - 6) + ")"
    data = prefix + _framed(name) + _framed("Sketch.1") + b"\x00"
    found = [text for *_, text in extended_names(data, list(framed_names(data)))]
    assert found == [name]
