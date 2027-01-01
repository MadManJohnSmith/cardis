"""Tests for the fail-closed in-place byte patch primitive (dyn-70).

Corpus-free: every document is assembled with the shipped
``fixtures_assembly.build_catfile`` writer, so the header, container table and
trailer are genuine-shaped and a patch can be re-parsed end to end.  The
records embedded in the payload are hand-built to the measured laws:

- ``fe``-marked parameter names with an inline ``e6`` float64 (dyn-14 V-01);
- ``8d81`` position matrices with run-length doubles (P3/W9);
- 129-byte ``b51327`` transform records with two orthonormal frame rows
  (dyn-57 R-01).
"""

from __future__ import annotations

import math
import struct

import pytest

from catpart import patch
from catpart.fixtures_assembly import (
    KIND_RECORDS,
    POSITION_EXPLICIT_HEADER,
    RECORD_129B_MAGIC_R20,
    SEPARATOR_BYTE,
    build_catfile,
)

E6, E7, E8, E9 = 0xE6, 0xE7, 0xE8, 0xE9
IDENTITY_ROTATION = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
Z90_ROTATION = (0.0, -1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)
Z45 = math.sqrt(0.5)
Z45_ROTATION = (Z45, -Z45, 0.0, Z45, Z45, 0.0, 0.0, 0.0, 1.0)


# ---------------------------------------------------------------------------
# builders


def document(payload: bytes) -> bytes:
    # No CATIA identity storage-property block: it would make the surrounding
    # payload part of a storage block, and the semantic byte map prioritises
    # a storage block over the spec-tree value sites inside it.
    return build_catfile(records=KIND_RECORDS["part"], payload=payload)


def parameter(name: bytes, value: float, gap: bytes = b"\x80\x00\x00\x00\x00\x00\xe8\x00\x00\x00\x00") -> bytes:
    return (
        b"\xfe"
        + bytes([len(name) + 1])
        + name
        + gap
        + b"\xe6"
        + struct.pack("<d", value)
        + b"\x9f"
    )


def _component(value: float, tag: int) -> bytes:
    if tag == E6:
        return b"\xe6" + struct.pack("<d", value)
    fixed = {E7: 1.0, E8: 0.0, E9: -1.0}[tag]
    assert value == fixed
    return bytes([tag])


def position_8d81(rotation, translation, tags) -> bytes:
    values = tuple(rotation) + tuple(translation)
    body = b"".join(_component(value, tag) for value, tag in zip(values, tags))
    return POSITION_EXPLICIT_HEADER + b"\x8d\x81" + body


IDENTITY_TAGS = (E7, E8, E8, E8, E7, E8, E8, E8, E7, E6, E6, E6)
ALL_E6 = (E6,) * 12


def record_129b(translation, row_a, row_b, object_id: int = 7) -> bytes:
    record = bytearray(RECORD_129B_MAGIC_R20)
    record += struct.pack("<I", object_id)
    record.append(SEPARATOR_BYTE)
    record += struct.pack("<3d", *translation)
    record += struct.pack("<3d", *row_a)
    record += struct.pack("<3d", *row_b)
    record += struct.pack("<2d", 1.0, 1.0)
    record += struct.pack("<4d", -1e7, 1e7, -1e7, 1e7)
    assert len(record) == 129
    return bytes(record)


def slots_of(data: bytes, kind: str):
    return [slot for slot in patch.list_editable_slots(data) if slot.kind == kind]


# ---------------------------------------------------------------------------
# parameter_f64


def test_list_parameter_slots():
    data = document(parameter(b"Radius", 12.5) + parameter(b"Thickness", 0.25))
    slots = slots_of(data, patch.KIND_PARAMETER_F64)
    assert [slot.name for slot in slots] == ["Radius", "Thickness"]
    assert [slot.current_value for slot in slots] == [12.5, 0.25]
    assert [slot.length for slot in slots] == [8, 8]
    for slot in slots:
        assert slot.dictionary_id == "parameter_value"
        assert slot.confidence == "candidate"
        assert slot.offset == data.index(b"\xe6" + struct.pack("<d", slot.current_value)) + 1
        assert any("tessellation" in caveat for caveat in slot.caveats)
        assert any("CATIA V5 session" in caveat for caveat in slot.caveats)


def test_patch_parameter_roundtrip():
    data = document(parameter(b"Radius", 12.5))
    slot = slots_of(data, patch.KIND_PARAMETER_F64)[0]
    result = patch.apply_patches(data, [patch.PatchEdit(slot.slot_id, 30.0)])
    assert len(result.data) == len(data)
    assert result.edits_applied == 1
    assert result.by_kind == {patch.KIND_PARAMETER_F64: 1}
    assert "spec_tree" in result.attribution["by_layer"]
    assert "assembly" not in result.attribution["by_layer"]
    patched = slots_of(result.data, patch.KIND_PARAMETER_F64)
    assert [entry.current_value for entry in patched] == [30.0]
    changed = [i for i in range(len(data)) if data[i] != result.data[i]]
    assert changed
    assert all(slot.offset <= i < slot.offset + slot.length for i in changed)


def test_patch_multiple_parameter_edits():
    data = document(parameter(b"Radius", 12.5) + parameter(b"Thickness", 0.25))
    radius, thickness = slots_of(data, patch.KIND_PARAMETER_F64)
    result = patch.apply_patches(
        data,
        [
            patch.PatchEdit(radius.slot_id, 2.0),
            patch.PatchEdit(thickness.slot_id, 4.0),
        ],
    )
    assert result.edits_applied == 2
    assert [slot.current_value for slot in slots_of(result.data, patch.KIND_PARAMETER_F64)] == [
        2.0,
        4.0,
    ]


def test_ambiguous_parameter_site_is_not_listed():
    ambiguous = (
        b"\xfe\x07Radius"
        + b"\xe6"
        + struct.pack("<d", 1.0)
        + b"\xe6"
        + struct.pack("<d", 2.0)
    )
    data = document(ambiguous)
    assert slots_of(data, patch.KIND_PARAMETER_F64) == []


def test_parameter_outside_envelope_is_rejected():
    data = document(parameter(b"Radius", 12.5))
    slot = slots_of(data, patch.KIND_PARAMETER_F64)[0]
    with pytest.raises(patch.PatchError, match="envelope"):
        patch.apply_patches(data, [patch.PatchEdit(slot.slot_id, 0.0)])


# ---------------------------------------------------------------------------
# transform_8d81


def test_list_8d81_slots():
    rotation = Z90_ROTATION
    data = document(position_8d81(rotation, (1.0, 2.0, 3.0), ALL_E6))
    slots = slots_of(data, patch.KIND_TRANSFORM_8D81)
    assert len(slots) == 1
    slot = slots[0]
    assert slot.length == 2 + 12 * 9
    assert slot.current_value["rotation"] == rotation
    assert slot.current_value["translation"] == (1.0, 2.0, 3.0)
    assert slot.dictionary_id == "position_layer"
    assert slot.confidence == "candidate"


def test_patch_8d81_translation_roundtrip():
    data = document(position_8d81(Z90_ROTATION, (1.0, 2.0, 3.0), ALL_E6))
    slot = slots_of(data, patch.KIND_TRANSFORM_8D81)[0]
    new_translation = (4.0, 5.0, 6.0)
    result = patch.apply_patches(
        data,
        [
            patch.PatchEdit(
                slot.slot_id,
                {"rotation": Z90_ROTATION, "translation": new_translation},
            )
        ],
    )
    after = slots_of(result.data, patch.KIND_TRANSFORM_8D81)[0]
    assert after.current_value["translation"] == new_translation
    assert after.current_value["rotation"] == Z90_ROTATION
    assert "assembly" in result.attribution["by_layer"]


def test_patch_8d81_rotation_roundtrip():
    data = document(position_8d81(Z90_ROTATION, (1.0, 2.0, 3.0), ALL_E6))
    slot = slots_of(data, patch.KIND_TRANSFORM_8D81)[0]
    result = patch.apply_patches(
        data,
        [
            patch.PatchEdit(
                slot.slot_id,
                {"rotation": Z45_ROTATION, "translation": (1.0, 2.0, 3.0)},
            )
        ],
    )
    after = slots_of(result.data, patch.KIND_TRANSFORM_8D81)[0]
    assert after.current_value["rotation"] == Z45_ROTATION
    assert "assembly" in result.attribution["by_layer"]


def test_8d81_one_byte_component_cannot_change():
    data = document(position_8d81(IDENTITY_ROTATION, (1.0, 2.0, 3.0), IDENTITY_TAGS))
    slot = slots_of(data, patch.KIND_TRANSFORM_8D81)[0]
    with pytest.raises(patch.PatchError, match="one-byte tag"):
        patch.apply_patches(
            data,
            [
                patch.PatchEdit(
                    slot.slot_id,
                    {"rotation": Z45_ROTATION, "translation": (1.0, 2.0, 3.0)},
                )
            ],
        )


def test_8d81_translation_bound_is_enforced():
    data = document(position_8d81(Z90_ROTATION, (1.0, 2.0, 3.0), ALL_E6))
    slot = slots_of(data, patch.KIND_TRANSFORM_8D81)[0]
    with pytest.raises(patch.PatchError, match="bound"):
        patch.apply_patches(
            data,
            [
                patch.PatchEdit(
                    slot.slot_id,
                    {"rotation": Z90_ROTATION, "translation": (2e7, 2.0, 3.0)},
                )
            ],
        )


# ---------------------------------------------------------------------------
# transform_129b


def test_list_129b_slots():
    accepted = record_129b((1.0, 2.0, 3.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    non_canonical = record_129b((4.0, 5.0, 6.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0), object_id=8)
    data = document(accepted + non_canonical)
    slots = slots_of(data, patch.KIND_TRANSFORM_129B)
    assert len(slots) == 2
    assert slots[0].offset == data.index(accepted)
    assert slots[0].length == 129
    assert slots[0].current_value["translation"] == (1.0, 2.0, 3.0)
    assert slots[1].current_value["row_b"] == (1.0, 0.0, 0.0)
    for slot in slots:
        assert slot.dictionary_id == "transform_record"
        assert slot.confidence == "confirmed"


def test_patch_129b_translation_roundtrip():
    record = record_129b((1.0, 2.0, 3.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    data = document(record)
    slot = slots_of(data, patch.KIND_TRANSFORM_129B)[0]
    result = patch.apply_patches(
        data,
        [
            patch.PatchEdit(
                slot.slot_id,
                {"translation": (7.0, 8.0, 9.0),
                 "row_a": (1.0, 0.0, 0.0),
                 "row_b": (0.0, 1.0, 0.0)},
            )
        ],
    )
    after = slots_of(result.data, patch.KIND_TRANSFORM_129B)[0]
    assert after.current_value["translation"] == (7.0, 8.0, 9.0)
    assert "assembly" in result.attribution["by_layer"]


def test_patch_129b_rotation_roundtrip_keeps_parser_acceptance():
    record = record_129b((1.0, 2.0, 3.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    data = document(record)
    slot = slots_of(data, patch.KIND_TRANSFORM_129B)[0]
    # Rotate the frame about the x axis: A is unchanged and B0 stays 0, so
    # the shipped parser's unit-quaternion window keeps accepting the record.
    angle = math.radians(10.0)
    cos, sin = math.cos(angle), math.sin(angle)
    result = patch.apply_patches(
        data,
        [
            patch.PatchEdit(
                slot.slot_id,
                {"translation": (1.0, 2.0, 3.0),
                 "row_a": (1.0, 0.0, 0.0),
                 "row_b": (0.0, cos, sin)},
            )
        ],
    )
    after = slots_of(result.data, patch.KIND_TRANSFORM_129B)[0]
    assert after.current_value["row_b"] == (0.0, cos, sin)


def test_129b_edit_that_flips_parser_acceptance_is_rejected():
    record = record_129b((1.0, 2.0, 3.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    data = document(record)
    slot = slots_of(data, patch.KIND_TRANSFORM_129B)[0]
    with pytest.raises(patch.PatchError, match="129b parser"):
        patch.apply_patches(
            data,
            [
                patch.PatchEdit(
                    slot.slot_id,
                    {"translation": (1.0, 2.0, 3.0),
                     "row_a": (0.0, 1.0, 0.0),
                     "row_b": (1.0, 0.0, 0.0)},
                )
            ],
        )


def test_129b_bad_frame_is_rejected():
    record = record_129b((1.0, 2.0, 3.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    data = document(record)
    slot = slots_of(data, patch.KIND_TRANSFORM_129B)[0]
    with pytest.raises(patch.PatchError, match="orthogonal"):
        patch.apply_patches(
            data,
            [
                patch.PatchEdit(
                    slot.slot_id,
                    {"translation": (1.0, 2.0, 3.0),
                     "row_a": (1.0, 0.0, 0.0),
                     "row_b": (1.0, 0.0, 0.0)},
                )
            ],
        )


@pytest.mark.parametrize(
    "bad_translation",
    [(2e7, 2.0, 3.0), (1.0, -2e7, 3.0), (1.0, 2.0, 1e7 + 1.0)],
)
def test_129b_translation_bound_is_enforced(bad_translation):
    # #1301.10: 129b transform edits must enforce TRANSLATION_BOUND like 8d81.
    record = record_129b((1.0, 2.0, 3.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    data = document(record)
    slot = slots_of(data, patch.KIND_TRANSFORM_129B)[0]
    with pytest.raises(patch.PatchError, match="bound"):
        patch.apply_patches(
            data,
            [
                patch.PatchEdit(
                    slot.slot_id,
                    {"translation": bad_translation,
                     "row_a": (1.0, 0.0, 0.0),
                     "row_b": (0.0, 1.0, 0.0)},
                )
            ],
        )


# ---------------------------------------------------------------------------
# fail-closed rejections


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_parameter_is_rejected(value):
    data = document(parameter(b"Radius", 12.5))
    slot = slots_of(data, patch.KIND_PARAMETER_F64)[0]
    with pytest.raises(patch.PatchError, match="non-finite"):
        patch.apply_patches(data, [patch.PatchEdit(slot.slot_id, value)])


def test_non_finite_transform_is_rejected():
    data = document(position_8d81(Z90_ROTATION, (1.0, 2.0, 3.0), ALL_E6))
    slot = slots_of(data, patch.KIND_TRANSFORM_8D81)[0]
    with pytest.raises(patch.PatchError, match="non-finite"):
        patch.apply_patches(
            data,
            [
                patch.PatchEdit(
                    slot.slot_id,
                    {"rotation": Z90_ROTATION, "translation": (float("nan"), 2.0, 3.0)},
                )
            ],
        )


def test_non_orthonormal_rotation_is_rejected():
    data = document(position_8d81(Z90_ROTATION, (1.0, 2.0, 3.0), ALL_E6))
    slot = slots_of(data, patch.KIND_TRANSFORM_8D81)[0]
    with pytest.raises(patch.PatchError, match="orthonormal"):
        patch.apply_patches(
            data,
            [
                patch.PatchEdit(
                    slot.slot_id,
                    {"rotation": (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 2.0),
                     "translation": (1.0, 2.0, 3.0)},
                )
            ],
        )


def test_reflection_is_rejected():
    data = document(position_8d81(Z90_ROTATION, (1.0, 2.0, 3.0), ALL_E6))
    slot = slots_of(data, patch.KIND_TRANSFORM_8D81)[0]
    with pytest.raises(patch.PatchError, match="reflection"):
        patch.apply_patches(
            data,
            [
                patch.PatchEdit(
                    slot.slot_id,
                    {"rotation": (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, -1.0),
                     "translation": (1.0, 2.0, 3.0)},
                )
            ],
        )


def test_overlapping_edits_are_rejected():
    data = document(parameter(b"Radius", 12.5))
    slot = slots_of(data, patch.KIND_PARAMETER_F64)[0]
    with pytest.raises(patch.PatchError, match="overlapping"):
        patch.apply_patches(
            data,
            [
                patch.PatchEdit(slot.slot_id, 2.0),
                patch.PatchEdit(slot.slot_id, 3.0),
            ],
        )


def test_unknown_slot_is_rejected():
    data = document(parameter(b"Radius", 12.5))
    with pytest.raises(patch.PatchError, match="unknown slot_id"):
        patch.apply_patches(data, [patch.PatchEdit("parameter_f64@0#nope", 2.0)])


def test_truncated_input_is_rejected():
    with pytest.raises(patch.PatchError, match="truncated"):
        patch.apply_patches(b"\x00" * 8, [])


def test_garbage_input_has_no_slots_and_rejects_edits():
    garbage = bytes(range(256)) * 4
    assert patch.list_editable_slots(garbage) == []
    with pytest.raises(patch.PatchError, match="unknown slot_id"):
        patch.apply_patches(garbage, [patch.PatchEdit("parameter_f64@0#nope", 1.0)])


def test_no_edit_is_a_verified_no_op():
    data = document(parameter(b"Radius", 12.5))
    result = patch.apply_patches(data, [])
    assert result.data == data
    assert result.changed_bytes == 0
    assert result.edits_applied == 0


# ---------------------------------------------------------------------------
# invariants


def test_length_and_collateral_invariants_on_a_mixed_batch():
    payload = (
        parameter(b"Radius", 12.5)
        + position_8d81(Z90_ROTATION, (1.0, 2.0, 3.0), ALL_E6)
        + record_129b((1.0, 2.0, 3.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    )
    data = document(payload)
    slots = {slot.kind: slot for slot in patch.list_editable_slots(data)}
    edits = [
        patch.PatchEdit(slots[patch.KIND_PARAMETER_F64].slot_id, 20.0),
        patch.PatchEdit(
            slots[patch.KIND_TRANSFORM_8D81].slot_id,
            {"rotation": Z45_ROTATION, "translation": (4.0, 5.0, 6.0)},
        ),
        patch.PatchEdit(
            slots[patch.KIND_TRANSFORM_129B].slot_id,
            {"translation": (7.0, 8.0, 9.0),
             "row_a": (1.0, 0.0, 0.0),
             "row_b": (0.0, 1.0, 0.0)},
        ),
    ]
    result = patch.apply_patches(data, edits)
    assert len(result.data) == len(data)
    assert result.edits_applied == 3
    assert set(result.by_kind) == {
        patch.KIND_PARAMETER_F64,
        patch.KIND_TRANSFORM_8D81,
        patch.KIND_TRANSFORM_129B,
    }
    changed = {i for i in range(len(data)) if data[i] != result.data[i]}
    allowed = set()
    for start, end in result.edited_spans:
        allowed.update(range(start, end))
    assert changed <= allowed
    assert result.changed_bytes == len(changed)
    assert result.attribution["unexplained_bytes"] <= result.attribution["changed_bytes"]
    # Untouched structure is byte-identical outside the edited spans.
    for index in range(len(data)):
        if index not in allowed:
            assert data[index] == result.data[index]


def test_listing_is_deterministic():
    data = document(
        parameter(b"Radius", 12.5)
        + position_8d81(Z90_ROTATION, (1.0, 2.0, 3.0), ALL_E6)
        + record_129b((1.0, 2.0, 3.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    )
    assert patch.list_editable_slots(data) == patch.list_editable_slots(data)
    ids = [slot.slot_id for slot in patch.list_editable_slots(data)]
    assert len(ids) == len(set(ids))


def test_result_to_dict_is_json_ready():
    import json

    data = document(parameter(b"Radius", 12.5))
    slot = slots_of(data, patch.KIND_PARAMETER_F64)[0]
    result = patch.apply_patches(data, [patch.PatchEdit(slot.slot_id, 2.0)])
    document_json = result.to_dict()
    assert document_json["schema_version"] == patch.PATCH_SCHEMA_VERSION
    assert json.loads(json.dumps(document_json)) == document_json
    slot_json = slot.to_dict()
    assert json.loads(json.dumps(slot_json)) == slot_json
