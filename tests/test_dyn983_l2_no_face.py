"""What the dyn-983 scanner calls a model face, on records made by hand."""

import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/triage"))

import scan_dyn983_l2_no_face as scan


def _square(side: float, surface: int = scan.PLANE, face: int = 1):
    """One face with four straight edges ``side`` long."""
    base = face * 100
    records = {face: (scan.FACE, (base, base + 1), b""), base: (surface, (), b"")}
    uses = []
    for k in range(4):
        pcurve, edge, curve, start, stop = (base + 10 * (k + 1) + i for i in range(5))
        records[pcurve] = (scan.LINE, (base,), b"")
        records[edge] = (scan.EDGE, (curve, 0, start, stop), b"")
        for end, at in ((start, 0.0), (stop, side)):
            records[end] = (0x0E, (curve,), b"\x81" + struct.pack("<di", at, 1))
        uses += [pcurve, edge]
    records[base + 1] = (scan.LOOP, tuple(uses), b"")
    return records


@pytest.mark.parametrize(
    ("side", "kind"),
    [(2e6, "reference-plane"), (2e7, "reference-plane"), (1e5, "axis-square"), (50.0, "model")],
)
def test_a_plane_square_is_classed_by_its_side(side, kind):
    assert scan.face_kind(_square(side), 1) == kind


def test_a_face_on_another_surface_is_a_model_face():
    assert scan.face_kind(_square(2e6, surface=0xC9), 1) == "model"


def test_a_face_with_a_missing_edge_end_is_a_model_face():
    records = _square(2e6)
    del records[113]
    assert scan.face_kind(records, 1) == "model"


def test_axis_squares_count_only_in_whole_systems():
    one = scan.measure_records(_square(1e5))
    assert (one["axis_squares"], one["model_faces"]) == (0, 1)
    three = _square(1e5, face=1) | _square(1e5, face=2) | _square(1e5, face=3)
    whole = scan.measure_records(three)
    assert (whole["axis_squares"], whole["model_faces"]) == (3, 0)


@pytest.mark.parametrize(
    ("changed", "expected"),
    [
        ({}, "reference planes only"),
        ({"points": 1}, "points or curves, with reference planes"),
        ({"points": 1, "unused_sweeps": 2}, "unused construction surfaces only"),
        ({"model_faces": 1}, "model face"),
        ({"model_faces": 1, "lumps": 1}, "model solid"),
        ({"faces": 0}, "no face record read"),
        ({"magic": 0}, "not a CATIA file"),
    ],
)
def test_verdict(changed, expected):
    row = {"magic": 1, "faces": 3, "model_faces": 0, "lumps": 0, "wires": 0, "points": 0, "unused_sweeps": 0}
    assert scan.verdict(row | changed) == expected
