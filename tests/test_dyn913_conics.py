"""dyn-913: the section of a cone by a plane, and the search for conic records (#1232)."""

from __future__ import annotations

import dataclasses
import math
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

import build_dyn913_conics as dyn913  # noqa: E402

from catpart.fitness import l3  # noqa: E402

ANGLE = math.radians(30)
CONE = dyn913.cone_frame(dyn913.cone_payload(ANGLE))


def _normal(tilt: float) -> tuple[float, float, float]:
    """The normal of a plane at ``tilt`` from the axis of the cone."""
    return math.cos(tilt), 0.0, math.sin(tilt)


@pytest.mark.parametrize(
    ("tilt", "want"),
    [
        (math.pi / 2, "circle"),
        (math.radians(60), "ellipse"),
        (ANGLE + 1e-7, "ellipse"),
        (ANGLE, "parabola"),
        (ANGLE - 1e-7, "hyperbola"),
        (0.0, "hyperbola"),
    ],
)
def test_the_section_follows_the_angle_to_the_axis(tilt: float, want: str) -> None:
    normal = _normal(tilt)
    away = tuple(5.0 * value for value in normal)

    assert dyn913.classify(away, normal, CONE) == want
    # The side of the plane and of the axis says nothing.
    assert dyn913.classify(away, tuple(-value for value in normal), CONE) == want


@pytest.mark.parametrize(("degrees", "want"), [(0, "line"), (30, "line"), (60, "point")])
def test_a_plane_through_the_apex_gives_no_conic(degrees: float, want: str) -> None:
    assert dyn913.classify((0.0, 0.0, 0.0), _normal(math.radians(degrees)), CONE) == want


def test_the_stored_angle_is_measured_from_the_plane_across_the_axis() -> None:
    apex, axis, angle = CONE
    wall = (math.sin(ANGLE), 0.0, math.cos(ANGLE))

    assert (apex, axis, angle) == ((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), pytest.approx(ANGLE))
    assert dyn913.to_cone(CONE, wall) == pytest.approx(0.0, abs=1e-12)


@pytest.mark.parametrize("eccentricity", [0.0, 0.5, 1.0, 1.4])
def test_five_points_give_the_eccentricity(eccentricity: float) -> None:
    points = []
    for around in (-0.9, -0.4, 0.1, 0.5, 1.1):
        away = 3.0 / (1.0 + eccentricity * math.cos(around))
        # Turned and moved, so no axis of the conic is an axis of the plane.
        points.append((7.0 + away * math.cos(around + 0.6), away * math.sin(around + 0.6)))

    found = dyn913.fitted_eccentricity(points)

    assert found == pytest.approx(eccentricity, abs=1e-5)


@pytest.mark.parametrize(("degrees", "want"), [(0, "hyperbola"), (30, "parabola"), (50, "ellipse")])
def test_a_planted_section_is_found_and_measured(degrees: float, want: str) -> None:
    records = dyn913.planted(ANGLE, math.radians(degrees))

    result = dyn913.measure_data("planted", dyn913.as_part(dyn913.e5_stream(records)))

    ((form, plane_class, cone_class, section),) = result["pairs"]
    assert (form, plane_class, cone_class, section["section"]) == ("E5", 0xA0, 0x96, want)
    spline = section["spline"]
    assert spline["own_cone_mm"] < 1e-4 < spline["chord_mm"]
    assert spline["fitted_eccentricity"] == pytest.approx(spline["eccentricity"], abs=2e-2)


def _classes(records: list[tuple[int, bytes]], stream) -> dict:
    return dyn913.measure_data("planted", dyn913.as_part(stream(records)))


@pytest.mark.parametrize("place", [0, 1, 2])
@pytest.mark.parametrize(
    ("form", "stream", "filler"),
    [("E5", dyn913.e5_stream, 0x96), ("framed", dyn913.framed_stream, 0x18)],
)
def test_an_unused_class_is_found_in_the_shortest_run(form, stream, filler, place) -> None:
    for number in dyn913.FREE[form]:
        records = [(filler, bytes(72))] * 3
        records[place] = number, bytes(72)

        result = _classes(records, stream)

        assert result["classes"][form, number] == 1
        rows = dyn913.build([result], 1)["curve-classes"]
        (row,) = (r for r in rows if r["form"] == form and r["class"] == f"0x{number:02x}")
        assert (row["reading"], row["records"]) == ("not used", "1")


def test_a_lone_e5_record_is_found_by_the_search_of_the_whole_file() -> None:
    result = _classes([(0x9A, bytes(72))], dyn913.e5_stream)

    assert not result["classes"]
    assert result["loose"]


def test_a_conic_record_on_an_edge_changes_the_claim() -> None:
    result = _classes(dyn913.planted(ANGLE, 0.0, on_plane=0x9A), dyn913.e5_stream)

    claims = {row["claim"]: row for row in dyn913.build([result], 1)["conics-claims"]}

    assert claims["DYN913_hyperbola_position"]["passes"] == "1"
    assert claims["DYN913_parabola_position"]["passes"] == "0"


def test_a_parabola_written_as_a_polynomial_is_counted() -> None:
    limits = struct.pack("<4d", 0, 1, 0, 1)
    slope = b"\x01\x00\x81" + struct.pack("<3d", 0, 1, 0)
    square = b"\x01\x00\x82" + struct.pack("<4d", 0, 1, 2, 0)
    cosine = b"\x41\x09" + struct.pack("<4d", 1, 0, 1, 0)

    line, curve = dyn913.functions(limits + slope + square)

    assert (dyn913.square_terms(line), dyn913.square_terms(curve)) == (0, 1)
    assert dyn913.signature(dyn913.functions(limits + slope + cosine)[1]) == "cosine"


def test_the_committed_tables_add_up(capsys: pytest.CaptureFixture[str]) -> None:
    assert dyn913.main(["--check"]) == 0
    assert "dyn-913: ok" in capsys.readouterr().out


def test_the_l3_scorer_takes_the_two_claims_as_a_documented_negative() -> None:
    names = {"CRV-04": "parabola", "CRV-05": "hyperbola"}
    registry = tuple(
        dataclasses.replace(
            row,
            outcome=l3.DOCUMENTED_NEGATIVE,
            evidence="docs/evidence/data/dyn-913-conics-claims.csv",
            claim_id=f"DYN913_{names[row.construct_id]}_position",
            claim_scope="",
        )
        if row.construct_id in names
        else row
        for row in l3.RESOLUTION_REGISTRY
    )

    scored = {row.construct_id: row for row in l3.score_l3(ROOT, registry).constructs}

    assert [scored[name].outcome for name in names] == [l3.DOCUMENTED_NEGATIVE] * 2
