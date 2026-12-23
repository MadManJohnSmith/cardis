"""The census of the framed B-rep of dyn-902, on a synthetic stream (#1203)."""

from __future__ import annotations

import struct
import sys
from pathlib import Path

import fixtures_gen as gen
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "triage"))

import build_framed_brep_census as census  # noqa: E402


def _refs(*ids: int) -> bytes:
    return bytes((0x80 + len(ids), *(0x80 + value for value in ids)))


def _square(size: float, *, mark: bytes = b"\x05", ids: bool = True) -> bytes:
    """A part with one square face in z = 0, from (0, 0) to (size, size)."""
    frame = (0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    limits = (1.0, 1.0, -1e6, 1e6, -1e6, 1e6)
    records = [(census.PLANE, b"\x80" + struct.pack("<15d", *frame, *limits))]

    def add(record_class: int, payload: bytes) -> int:
        records.append((record_class, payload))
        return len(records)

    # Bottom, right, top and left: v or u is fixed, the other one runs.
    sides = ((2, 0.0), (1, size), (2, size), (1, 0.0))
    ways = ((0.0, size), (0.0, size), (size, 0.0), (size, 0.0))
    first = len(records) + 5
    corners = [add(census.VERTEX, _refs(first) + b"\x00") for _ in sides]
    loop = []
    for index, ((tag, fixed), way) in enumerate(zip(sides, ways)):
        kind = bytes((4 * tag + 1,)) if len(mark) == 1 else struct.pack("<H", tag)
        numbers = struct.pack("<3d", fixed, 0.0, size)
        form = add(census.LINE_FORM, _refs(1) + kind + numbers)
        curve = add(0x24, _refs(form) + b"\x81")
        ends = [
            add(
                census.PARAMETERS,
                _refs(curve, form) + b"\x82" + (struct.pack("<d", value) + mark) * 2,
            )
            for value in way
        ]
        pair = corners[index], corners[(index + 1) % 4]
        loop += [form, add(census.EDGE, _refs(curve, *pair, *ends) + b"\x21")]
    outline = add(census.LOOP, _refs(*loop, 1) + b"\x84")
    add(census.FACE, _refs(1, outline) + b"\x05")
    stream = b"".join(
        bytes((0xB2, 0x03, kind, len(payload), number if ids else 5)) + payload
        for number, (kind, payload) in enumerate(records, start=1)
    )
    noise = b"\x00" * 64
    block = gen.storage_property_block(b"CATPrtCont", b"CATContainer")
    return gen.build_catpart(
        header_dword=0x0000_0100,
        payload=block + noise + stream + noise,
        pad_before_table=0x600,
    )


@pytest.mark.parametrize("mark", [b"\x05", b"\x01\x00\x00\x00"])
def test_a_planted_face_is_found_with_its_corners(mark: bytes) -> None:
    data = _square(10.0, mark=mark)
    row, laws = census._measure("planted", data)

    assert row["form"] == "ids"
    assert (row["faces"], row["loops"], row["edges"], row["vertices"]) == ("1", "1", "4", "4")
    assert row["references"] == row["named_references"]
    assert (row["faces_on_plane"], row["reference_faces"]) == ("1", "0")
    # Each corner has two edges. With kind 2 read as kind 1, two still agree:
    # (0, 0) and (size, size).
    assert laws["the edges of a vertex end at one point"] == (4, 4, 4, 2)

    records = {token: (kind, payload) for token, kind, payload in census.framed(data)}
    points, _short = census.vertex_points(records)
    assert {some[0] for some in points.values()} == {
        (0.0, 0.0, 0.0),
        (10.0, 0.0, 0.0),
        (10.0, 10.0, 0.0),
        (0.0, 10.0, 0.0),
    }


def test_a_face_with_corners_1_km_away_is_a_reference_plane() -> None:
    row, _laws = census._measure("planted", _square(1e6))
    assert row["reference_faces"] == "1"


def test_tokens_that_repeat_are_not_ids() -> None:
    row, laws = census._measure("planted", _square(10.0, ids=False))
    assert (row["form"], row["faces"], row["references"]) == ("no ids", "1", "0")
    assert laws == {}


def test_a_part_without_framed_records_has_no_row() -> None:
    assert census._measure("planted", gen.build_catpart()) is None
