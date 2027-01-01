"""Behaviour of the differ's instance and constraint sections (#81, #83).

The product walk gives dictionaries, so the sides here are built by hand: no
corpus part is needed.
"""

from __future__ import annotations

import math
import struct

import pytest

from catpart.diff import version_diff as vd

HALF = math.sqrt(0.5)
NO_TURN = [0.0, 0.0, 0.0, 1.0]
QUARTER_TURN = [0.0, 0.0, HALF, HALF]


def side(instances=None, constraints=(), data=b"", kind=vd.KIND_PRODUCT) -> vd._Side:
    return vd._Side(
        data=data,
        size=len(data),
        sha256="",
        kind=kind,
        detected_version=None,
        spec_items=(),
        product=None if instances is None else {"instances": instances},
        product_error=None,
        constraints=tuple(constraints),
        mesh=None,
        mesh_error=None,
    )


def instance(name, transform=None, status="decoded", part="P1") -> dict:
    return {
        "instance_name": name,
        "part_number": part,
        "transform": transform,
        "placement_status": status,
    }


def framed(name: str) -> bytes:
    return bytes((len(name) + 1,)) + name.encode("ascii")


def diff(old, new, data_a=b"", data_b=b""):
    spans = vd._SpanCollector()
    return vd._diff_instances(
        side(old, data=data_a), side(new, data=data_b), spans
    ), spans


def test_a_moved_instance_has_its_step_and_turn_and_explains_its_bytes() -> None:
    old = [1.0, 2.0, 3.0, *NO_TURN]
    new = [11.0, 2.0, 0.0, *QUARTER_TURN]
    data_a = b"\xaa" * 5 + struct.pack("<3d", *old[:3]) + struct.pack("<4d", *old[3:])
    data_b = b"\xbb" * 9 + struct.pack("<3d", *new[:3])
    found, spans = diff(
        [instance("A.1", old)], [instance("A.1", new)], data_a=data_a, data_b=data_b
    )
    (moved,) = found["moved"]
    assert moved["instance_name"] == "A.1"
    assert moved["translation_delta"] == [10.0, 0.0, -3.0]
    assert moved["rotation_delta_deg"] == pytest.approx(90.0)
    assert spans.merged() == ([(5, 61)], [(9, 33)])
    assert found["added"] == found["removed"] == found["placement_changed"] == []


def test_transform_bytes_that_are_there_twice_explain_nothing() -> None:
    old = [1.0, 2.0, 3.0, *NO_TURN]
    new = [4.0, 2.0, 3.0, *NO_TURN]
    twice = struct.pack("<3d", *old[:3]) * 2
    _found, spans = diff([instance("A.1", old)], [instance("A.1", new)], data_a=twice)
    assert spans.merged() == ([], [])


def test_the_last_bit_of_a_transform_is_not_a_move() -> None:
    old = [1.0, 2.0, 3.0, *NO_TURN]
    new = [math.nextafter(1.0, 2.0), 2.0, 3.0, *NO_TURN]
    found, _spans = diff([instance("A.1", old)], [instance("A.1", new)])
    assert found["moved"] == []


def test_a_step_that_is_not_finite_is_not_reported_as_a_move() -> None:
    old = [1.0, 2.0, 3.0, *NO_TURN]
    new = [math.inf, 2.0, 3.0, *NO_TURN]
    found, _spans = diff([instance("A.1", old)], [instance("A.1", new)])
    assert found["moved"] == []


def test_instances_of_one_name_are_counted() -> None:
    one = instance("A.1", part="old")
    found, spans = diff(
        [one, one, instance("B.100")],
        [one, instance("Car.1")],
        data_a=b"\x00" + framed("B.100"),
        data_b=framed("Car.1"),
    )
    assert [(e["instance_name"], e["part_number"]) for e in found["removed"]] == [
        ("A.1", "old"),
        ("B.100", "P1"),
    ]
    assert [e["instance_name"] for e in found["added"]] == ["Car.1"]
    assert spans.merged() == ([(1, 7)], [(0, 6)])


def test_a_placement_that_loses_its_transform_is_a_change_of_status() -> None:
    found, _spans = diff(
        [instance("A.1", [0.0, 0.0, 0.0, *NO_TURN])],
        [instance("A.1", None, status="no_binding")],
    )
    (change,) = found["placement_changed"]
    assert (change["old_status"], change["new_status"]) == ("decoded", "no_binding")
    assert found["moved"] == []


def test_instances_are_unavailable_without_two_products() -> None:
    spans = vd._SpanCollector()
    found = vd._diff_instances(side(None), side([instance("A.1")]), spans)
    assert found["status"] == "unavailable"
    assert found["added"] == []


@pytest.mark.parametrize("zero_side", [0, 1])
def test_a_turn_from_a_zero_quaternion_has_no_angle(zero_side: int) -> None:
    transforms = [[0.0] * 3 + NO_TURN, [0.0] * 3 + NO_TURN]
    transforms[zero_side] = [0.0] * 7
    assert vd._rotation_delta_deg(*transforms) is None


def test_constraints_are_counted_by_name_and_typed_by_prefix() -> None:
    spans = vd._SpanCollector()
    a = side(constraints=["Fix.1", "Fix.1", "Offset.2"], data=framed("Offset.2"))
    b = side(constraints=["Fix.1", "Contact.7"], data=b"\x01" + framed("Contact.7"))
    found = vd._diff_constraints(a, b, spans)
    assert [(e["name"], e["type"]) for e in found["removed"]] == [
        ("Fix.1", "Fix"),
        ("Offset.2", "Offset"),
    ]
    assert [(e["name"], e["type"]) for e in found["added"]] == [
        ("Contact.7", "Contact")
    ]
    assert spans.merged() == ([(0, 9)], [(1, 11)])


def test_constraints_of_a_part_are_not_compared() -> None:
    spans = vd._SpanCollector()
    found = vd._diff_constraints(
        side(constraints=["Fix.1"], kind="part"), side(constraints=[]), spans
    )
    assert found == {"status": "negative", "added": [], "removed": []}


@pytest.mark.parametrize("name", ["ab", "x" * 40])
def test_a_name_out_of_the_framed_lengths_has_no_span(name: str) -> None:
    assert vd._find_framed_span(framed(name), name) is None
