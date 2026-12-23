"""The census of framed records of dyn-896, on synthetic streams (#1197).

Its zero for ``CGMGeom`` is a negative, so a planted record has to be found.
"""

from __future__ import annotations

import sys
from pathlib import Path

import fixtures_gen as gen
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "triage"))

import build_issue813_last_two_parts as census  # noqa: E402
import probe_bulk_stream as bulk  # noqa: E402


def _frame(record_class: int, record_id: int, payload: bytes) -> bytes:
    """A record with a one-byte id, in the form that its length asks for."""
    size = len(payload)
    if size < 256:
        return bytes((0xB2, 0x03, record_class, size, record_id)) + payload
    head = bytes((0xA5, 0x03, record_class)) + size.to_bytes(4, "little")
    return head + bytes((record_id,)) + payload


def _part(container: bytes, frames: list[bytes]) -> bytes:
    """One stream of the container, with bytes that are no record around it."""
    block = gen.storage_property_block(container, b"CATContainer")
    noise = b"\x00" * 64
    return gen.build_catpart(
        header_dword=0x0000_0100,
        payload=block + noise + b"".join(frames) + noise,
        pad_before_table=0x600,
    )


@pytest.mark.parametrize("container", ["CGMGeom", "CATPrtCont"])
def test_planted_records_are_found(container: str) -> None:
    frames = [_frame(census.VERTEX, number, b"\x80") for number in range(1, 4)]
    found = census.measure_mirror(_part(container.encode(), frames))
    assert found[f"framed records in {container}"] == "3"


def test_the_limits_of_the_scan() -> None:
    """Two records in a row are too few, and 1 MiB is the longest payload."""
    short = [_frame(census.VERTEX, number, b"\x80") for number in range(1, 3)]
    found = census.measure_mirror(_part(b"CGMGeom", short))
    assert found["framed records in CGMGeom"] == "0"

    longest = _frame(census.VERTEX, 3, bytes(bulk.MAX_PAYLOAD))
    found = census.measure_mirror(_part(b"CGMGeom", [*short, longest]))
    assert found["framed records in CGMGeom"] == "3"


def test_a_face_and_its_loop_are_counted() -> None:
    frames = [
        _frame(census.FACE, 1, b"\x82\x82\x83"),
        _frame(census.FRAME_PLANE, 2, b"\x80"),
        _frame(census.LOOP, 3, b"\x80"),
    ]
    found = census.measure_mirror(_part(b"CATPrtCont", frames))
    assert found["faces"] == found["faces with one surface and its loops"] == "1"
    assert found["references that name a record"] == "2"


def test_a_reference_reads_each_of_the_seven_forms() -> None:
    payload = b"\x88" + bytes(
        (0x85, 0x08, 1, 0x10, 2, 0x18, 3, 4, 0x20, 5, 0x28, 6, 7, 0x30, 8, 9)
    ) + bytes((0x38, 10, 11, 12))  # fmt: skip
    assert census._framed_references(payload) == [
        5, 0x01, 0x0200, 0x0403, 0x050000, 0x070006, 0x090800, 0x0C0B0A,
    ]  # fmt: skip
    assert census._framed_references(payload[:-1]) is None
