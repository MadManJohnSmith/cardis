"""Fail-closed, length-preserving in-place byte patching (dyn-70).

This is the first *write* primitive of the parser: it edits the payload of
already-decoded, fixed-width CATIA V5 byte structures without ever moving a
byte, so every pointer, offset and length field of the document stays valid.

The primitive is deliberately narrow.  A byte is only editable when a
shipped decoder has already located the exact field:

- :data:`KIND_PARAMETER_F64` -- the 8-byte little-endian float64 payload of an
  inline ``e6`` parameter value site of the specification tree
  (:func:`catpart.parametric.spec_tree.scan_spec_tree`, dyn-14 V-01).  The
  site is exposed only when exactly one plausible ``e6`` payload exists in
  the 32-byte window *and* it unpacks to the value the scan decoded: an
  ambiguous association is skipped, never guessed.
- :data:`KIND_TRANSFORM_8D81` -- the 12 run-length encoded doubles (3x3
  rotation rows + translation) of a ``_Position`` layer ``8d81`` record
  (:func:`catpart.fixtures_assembly.parse_position_matrix_records`, P3).
- :data:`KIND_TRANSFORM_129B` -- the 129-byte ``b51327``/``b50327``
  transform record: ``d0..d2`` translation, ``A = d3..d5`` and
  ``B = d6..d8`` the two measured orthonormal frame rows
  (``docs/evidence/2026-12-07-tr1700-units-and-129b.md``, dyn-57 R-01:
  ``|A| = |B| = 1``, ``A.B = 0`` and ``d9 = d10 = 1`` in 577/577 records).

:func:`apply_patches` is fail-closed.  Before touching a byte it rejects
non-finite values, rotations that are not orthonormal (``max|R^T R - I| >
1e-9``), reflections (``det(R) ~ -1``), overlapping edits, unknown slot ids
and values that cannot be encoded in the record's existing byte width.  After
writing it verifies, on the patched bytes themselves: the length is
unchanged, every changed byte lies inside an edited slot, every slot still
lists at the same id (untouched slots decode identically, edited slots decode
to the requested value), the header/container table/trailer parse identically
and :func:`catpart.diff.byte_attribution.attribute_diff_regions` explains
every changed byte (``unexplained_bytes == 0``).

Honest limits (also carried in each slot's ``caveats``): an in-place
spec-tree parameter edit does not regenerate CATIA tessellation or
``CGMGeom`` geometry without CATIA V5, and opening a patched document in a
live CATIA V5 session has not been verified without a CATIA license.  The
primitive proves byte-level consistency, not that CATIA accepts the file.
"""

from __future__ import annotations

import bisect
import dataclasses
import itertools
import math
import struct
from collections.abc import Mapping, Sequence

from catpart import byte_map, containers, fixtures_assembly, header, trailer
from catpart.diff import byte_attribution
from catpart.diff.version_diff import _changed_spans
from catpart.parametric import spec_tree, typed_values

#: Version of the JSON documents :meth:`EditableSlot.to_dict` /
#: :meth:`PatchResult.to_dict` emit.
PATCH_SCHEMA_VERSION = 1

KIND_PARAMETER_F64 = "parameter_f64"
KIND_TRANSFORM_8D81 = "transform_8d81"
KIND_TRANSFORM_129B = "transform_129b"

KIND_TYPED_REAL = "typed_real"

SLOT_KINDS = (KIND_PARAMETER_F64, KIND_TRANSFORM_8D81, KIND_TRANSFORM_129B, KIND_TYPED_REAL)

DICT_PARAMETER_VALUE = "parameter_value"
DICT_POSITION = "position_layer"
DICT_TRANSFORM = "transform_record"
DICT_TYPED_VALUE = "parameters"

CONFIDENCE_CONFIRMED = "confirmed"
CONFIDENCE_CANDIDATE = "candidate"

#: Two-row / three-row frame tolerances: the hard dyn-57 invariants are exact
#: on the corpus, so a 1e-9 band is generous without accepting a bad frame.
ORTHONORMAL_TOL = 1e-9
DETERMINANT_TOL = 1e-9
#: The shipped 8d81 decoder refuses translations beyond this magnitude; the
#: patch keeps that bound so a patched record stays decodable.
TRANSLATION_BOUND = 1e7

#: 129-byte record framing (dyn-57).
RECORD_129B_LENGTH = 129
RECORD_129B_MARKERS = (b"\xb5\x13\x27", b"\xb5\x03\x27")
RECORD_129B_SEPARATOR = 0x80

_CAVEAT_LIVE = (
    "opening the patched document in a live CATIA V5 session has not been "
    "verified without a CATIA license; byte-level consistency is proven, "
    "CATIA acceptance is not"
)
_CAVEAT_PARAM = (
    "in-place spec-tree parameter edits do not regenerate CATIA "
    "tessellation/CGMGeom without CATIA V5: the stored value changes, the "
    "derived geometry does not"
)
_CAVEAT_PARAM_LAW = (
    "the parameter/value association is the dyn-14 candidate value law "
    "(the first plausible e6 float64 within the 32-byte window); the byte "
    "offset is unique and verified, the semantic link is not confirmed"
)
_CAVEAT_8D81 = (
    "run-length encoded: components stored as one-byte e7/e8/e9 tags "
    "(1.0/0.0/-1.0) cannot change value without changing the record length, "
    "so only their exact existing value is accepted"
)
_CAVEAT_8D81_SEMANTICS = (
    "the 12 doubles are read as 3x3 rotation rows then translation (W9/P3 "
    "position layer); the _Position-to-instance binding is the W9 candidate law"
)
_CAVEAT_129B = (
    "only d0..d8 are editable: the 9-byte header, d9/d10 (measured exactly 1) "
    "and d11..d14 (bbox sentinels/extents) are preserved byte-exactly"
)
_CAVEAT_129B_FRAME = (
    "the rotation frame is the two measured rows A and B (dyn-57 R-01); the "
    "third row is C = A x B, so the frame is right-handed by construction"
)
_CAVEAT_REGEN = (
    "in-place transform edits change only the stored matrix: CATIA "
    "recomputation, constraint solving and assembly regeneration are not run"
)
_CAVEAT_TYPED = (
    "only this stored literal changes: other copies of the value, features "
    "driven by it, relations and the derived geometry keep their old state "
    "until CATIA updates the part"
)


class PatchError(ValueError):
    """A patch request that cannot be applied safely (fail-closed)."""


@dataclasses.dataclass(frozen=True)
class EditableSlot:
    """One verified, length-preserving editable byte field.

    ``offset``/``length`` delimit the structure the slot owns (the exact
    record for transforms, the 8-byte payload for a parameter value).
    ``current_value`` is the decoded value: a float for
    :data:`KIND_PARAMETER_F64`, ``{"rotation", "translation", "encoding"}``
    for :data:`KIND_TRANSFORM_8D81` and ``{"translation", "row_a", "row_b"}``
    for :data:`KIND_TRANSFORM_129B`.  ``dictionary_id`` is the
    ``docs/format/dictionary.json`` entry the decode relies on and
    ``caveats`` carries the honest limits of the edit.
    """

    slot_id: str
    kind: str
    name: str
    offset: int
    length: int
    current_value: object
    dictionary_id: str
    confidence: str
    caveats: tuple[str, ...] = ()
    #: For a typed real: the type text the file stores (``LENGTH``, ``Real``)
    #: and the literal's own set flag.  ``None`` for every other kind.
    stored_type: str | None = None
    is_set: bool | None = None

    @property
    def span(self) -> tuple[int, int]:
        return self.offset, self.offset + self.length

    def to_dict(self) -> dict:
        typed = (
            {"stored_type": self.stored_type, "is_set": self.is_set}
            if self.kind == KIND_TYPED_REAL
            else {}
        )
        return {
            **typed,
            "slot_id": self.slot_id,
            "kind": self.kind,
            "name": self.name,
            "offset": self.offset,
            "length": self.length,
            "current_value": _jsonable(self.current_value),
            "dictionary_id": self.dictionary_id,
            "confidence": self.confidence,
            "caveats": list(self.caveats),
        }


@dataclasses.dataclass(frozen=True)
class PatchEdit:
    """One requested change: the slot to edit and its new decoded value.

    ``value`` is a float for :data:`KIND_PARAMETER_F64`, a 12-float sequence
    (rotation row-major then translation) -- or a mapping with ``rotation``
    and ``translation`` -- for :data:`KIND_TRANSFORM_8D81`, and a 9-float
    sequence (translation, row A, row B) or a mapping with ``translation``,
    ``row_a`` and ``row_b`` for :data:`KIND_TRANSFORM_129B`.
    """

    slot_id: str
    value: object


@dataclasses.dataclass(frozen=True)
class PatchResult:
    """The verified outcome of one :func:`apply_patches` call.

    ``data`` is the patched buffer (same length as the input),
    ``edited_spans`` the ``[start, end)`` of every edited slot, and
    ``changed_bytes`` the number of bytes that actually differ.  ``by_kind``
    counts the applied edits and ``attribution`` is the summary of the
    independent diff attribution that explained them.
    """

    data: bytes
    edits_applied: int
    edited_spans: tuple[tuple[int, int], ...]
    changed_bytes: int
    by_kind: dict[str, int]
    attribution: dict

    def to_dict(self) -> dict:
        return {
            "schema_version": PATCH_SCHEMA_VERSION,
            "edits_applied": self.edits_applied,
            "edited_spans": [list(span) for span in self.edited_spans],
            "changed_bytes": self.changed_bytes,
            "by_kind": dict(sorted(self.by_kind.items())),
            "attribution": self.attribution,
        }


def _jsonable(value):
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_jsonable(item) for item in value]
    return value


def _as_bytes(data) -> bytes:
    if isinstance(data, bytes):
        return data
    if isinstance(data, bytearray):
        return bytes(data)
    return bytes(memoryview(data))


def _finite(value: float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _require_finite(values, where: str) -> None:
    for value in values:
        if not _finite(value):
            raise PatchError(f"{where}: non-finite value {value!r} (NaN/Inf are rejected)")


def _same_value(left, right) -> bool:
    """Exact structural equality for decoded slot values (floats included)."""
    if isinstance(left, Mapping) and isinstance(right, Mapping):
        return left.keys() == right.keys() and all(
            _same_value(left[key], right[key]) for key in left
        )
    if isinstance(left, (tuple, list)) and isinstance(right, (tuple, list)):
        return len(left) == len(right) and all(
            _same_value(a, b) for a, b in zip(left, right)
        )
    if isinstance(left, float) and isinstance(right, float):
        return left == right or (math.isnan(left) and math.isnan(right))
    return left == right


# ---------------------------------------------------------------------------
# parameter value sites


def _plausible_value(value: float) -> bool:
    return (
        math.isfinite(value)
        and spec_tree.VALUE_FLOOR < abs(value) < spec_tree.VALUE_CEIL
    )


def _parameter_slots(raw: bytes) -> list[EditableSlot]:
    slots: list[EditableSlot] = []
    names = list(spec_tree.framed_names(raw))
    starts = [entry[0] for entry in names]
    merged: list[int] | None = None
    for item in spec_tree.scan_spec_tree(raw).items:
        if item.kind != spec_tree.KIND_PARAMETER or item.value is None:
            continue
        position = bisect.bisect_right(starts, item.offset)
        if position and starts[position - 1] == item.offset:
            limit = starts[position] if position < len(starts) else len(raw)
        else:
            if merged is None:
                extended = [entry[0] for entry in spec_tree.extended_names(raw, names)]
                merged = sorted(starts + extended)
            position = bisect.bisect_right(merged, item.offset)
            limit = merged[position] if position < len(merged) else len(raw)
        start = item.offset + len(item.name.encode("utf-8"))
        end = min(len(raw), start + spec_tree.VALUE_WINDOW, limit)
        candidates: list[tuple[int, float]] = []
        position = raw.find(bytes((spec_tree.VALUE_TAG,)), start, end)
        while position >= 0:
            if position + 9 <= end:
                decoded = struct.unpack_from("<d", raw, position + 1)[0]
                if _plausible_value(decoded):
                    candidates.append((position, decoded))
            position = raw.find(bytes((spec_tree.VALUE_TAG,)), position + 1, end)
        if len(candidates) != 1:
            # Zero: no verified payload.  More than one: the association is
            # ambiguous, so the site is not editable (never guessed).
            continue
        tag_offset, decoded = candidates[0]
        if decoded != item.value:
            continue
        payload = tag_offset + 1
        slots.append(
            EditableSlot(
                slot_id=f"{KIND_PARAMETER_F64}@{payload}#{item.name}",
                kind=KIND_PARAMETER_F64,
                name=item.name,
                offset=payload,
                length=8,
                current_value=decoded,
                dictionary_id=DICT_PARAMETER_VALUE,
                confidence=CONFIDENCE_CANDIDATE,
                caveats=(_CAVEAT_PARAM, _CAVEAT_PARAM_LAW, _CAVEAT_LIVE),
            )
        )
    return slots


# ---------------------------------------------------------------------------
# 8d81 position matrices


def _decode_8d81(matrix: bytes):
    """The 12 ``(value, payload_offset, length, tag)`` components or ``None``."""
    components: list[tuple[float, int, int, int]] = []
    index = 0
    while index < len(matrix) and len(components) < 12:
        tag = matrix[index]
        if tag == 0xE6:
            if index + 9 > len(matrix):
                return None
            value = struct.unpack_from("<d", matrix, index + 1)[0]
            components.append((value, index + 1, 8, tag))
            index += 9
        elif tag in (0xE7, 0xE8, 0xE9):
            value = {0xE7: 1.0, 0xE8: 0.0, 0xE9: -1.0}[tag]
            components.append((value, index, 1, tag))
            index += 1
        else:
            return None
    if len(components) != 12:
        return None
    return components


def _transform_8d81_slots(raw: bytes) -> list[EditableSlot]:
    slots: list[EditableSlot] = []
    for index, record in enumerate(
        fixtures_assembly.parse_position_matrix_records(raw)
    ):
        matrix = record["matrix"]
        components = _decode_8d81(matrix)
        if components is None:
            continue
        rotation = tuple(component[0] for component in components[:9])
        translation = tuple(component[0] for component in components[9:])
        slots.append(
            EditableSlot(
                slot_id=f"{KIND_TRANSFORM_8D81}@{record['offset']}#{index}",
                kind=KIND_TRANSFORM_8D81,
                name=f"position_8d81[{record['kind']}]#{index}",
                offset=record["offset"],
                length=2 + len(matrix),
                current_value={
                    "rotation": rotation,
                    "translation": translation,
                    "encoding": tuple(component[3] for component in components),
                },
                dictionary_id=DICT_POSITION,
                confidence=CONFIDENCE_CANDIDATE,
                caveats=(
                    _CAVEAT_8D81,
                    _CAVEAT_8D81_SEMANTICS,
                    _CAVEAT_REGEN,
                    _CAVEAT_LIVE,
                ),
            )
        )
    return slots


# ---------------------------------------------------------------------------
# 129-byte transform records


def _norm(vector: Sequence[float]) -> float:
    return math.sqrt(sum(value * value for value in vector))

def _dot(left: Sequence[float], right: Sequence[float]) -> float:
    return sum(a * b for a, b in zip(left, right))

def _cross(left: Sequence[float], right: Sequence[float]) -> tuple[float, float, float]:
    return (
        left[1] * right[2] - left[2] * right[1],
        left[2] * right[0] - left[0] * right[2],
        left[0] * right[1] - left[1] * right[0],
    )


def _determinant(rows: Sequence[Sequence[float]]) -> float:
    (a, b, c), (d, e, f), (g, h, i) = rows
    return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)


def _validate_rotation(rows: Sequence[Sequence[float]], where: str) -> None:
    """Reject non-orthonormal matrices and reflections (fail-closed)."""
    _require_finite([value for row in rows for value in row], where)
    worst = max(
        abs(sum(rows[k][i] * rows[k][j] for k in range(3)) - (1.0 if i == j else 0.0))
        for i in range(3)
        for j in range(3)
    )
    if worst > ORTHONORMAL_TOL:
        raise PatchError(
            f"{where}: rotation is not orthonormal (max|R^T R - I| = {worst!r} > "
            f"{ORTHONORMAL_TOL!r})"
        )
    determinant = _determinant(rows)
    if abs(determinant - 1.0) > DETERMINANT_TOL:
        if abs(determinant + 1.0) <= DETERMINANT_TOL:
            raise PatchError(
                f"{where}: rotation is a reflection (det = {determinant!r}): a "
                "negative-determinant frame is rejected"
            )
        raise PatchError(
            f"{where}: rotation determinant {determinant!r} is not +1"
        )


def _validate_two_row_frame(
    row_a: Sequence[float], row_b: Sequence[float], where: str
) -> None:
    _require_finite(list(row_a) + list(row_b), where)
    for label, row in (("A", row_a), ("B", row_b)):
        error = abs(_norm(row) - 1.0)
        if error > ORTHONORMAL_TOL:
            raise PatchError(
                f"{where}: |{label}| = {_norm(row)!r} is not 1 (error {error!r} > "
                f"{ORTHONORMAL_TOL!r})"
            )
    dot = abs(_dot(row_a, row_b))
    if dot > ORTHONORMAL_TOL:
        raise PatchError(
            f"{where}: A.B = {dot!r} is not 0 (rows are not orthogonal)"
        )
    # The right-handed third row makes the 3x3 determinant +1 by
    # construction; validating it still rejects a degenerate frame.
    _validate_rotation([tuple(row_a), tuple(row_b), _cross(row_a, row_b)], where)


def _canonical_quaternion_accepted(doubles: Sequence[float]) -> bool:
    """Whether the shipped 129b parser accepts ``d3..d6`` as a unit quaternion.

    That parser (``fixtures_assembly.parse_129b_transform_records``) checks
    ``|(d3, d4, d5, d6)|^2 == 1``; dyn-57 showed it is a field-split artifact,
    but the shipped semantic byte map still uses it, so the patch keeps the
    acceptance state unchanged and its attribution stays exact.
    """
    norm2 = sum(doubles[index] * doubles[index] for index in range(3, 7))
    return abs(norm2 - 1.0) <= 1e-9


def _transform_129b_slots(raw: bytes) -> list[EditableSlot]:
    slots: list[EditableSlot] = []
    index = 0
    position = 0
    limit = len(raw) - RECORD_129B_LENGTH
    while position <= limit:
        marker = raw[position : position + 3]
        if (
            marker in RECORD_129B_MARKERS
            and raw[position + 8] == RECORD_129B_SEPARATOR
        ):
            doubles = list(struct.unpack_from("<15d", raw, position + 9))
            if all(math.isfinite(value) for value in doubles):
                row_a = doubles[3:6]
                row_b = doubles[6:9]
                try:
                    _validate_two_row_frame(row_a, row_b, "129b listing")
                except PatchError:
                    pass
                else:
                    if (
                        abs(doubles[9] - 1.0) <= ORTHONORMAL_TOL
                        and abs(doubles[10] - 1.0) <= ORTHONORMAL_TOL
                    ):
                        object_id = struct.unpack_from("<I", raw, position + 4)[0]
                        slots.append(
                            EditableSlot(
                                slot_id=f"{KIND_TRANSFORM_129B}@{position}#{index}",
                                kind=KIND_TRANSFORM_129B,
                                name=(
                                    f"transform_129b[{marker.hex()}]"
                                    f"#{index}:oid={object_id}"
                                ),
                                offset=position,
                                length=RECORD_129B_LENGTH,
                                current_value={
                                    "translation": tuple(doubles[0:3]),
                                    "row_a": tuple(row_a),
                                    "row_b": tuple(row_b),
                                },
                                dictionary_id=DICT_TRANSFORM,
                                confidence=CONFIDENCE_CONFIRMED,
                                caveats=(
                                    _CAVEAT_129B,
                                    _CAVEAT_129B_FRAME,
                                    _CAVEAT_REGEN,
                                    _CAVEAT_LIVE,
                                ),
                            )
                        )
                        position += RECORD_129B_LENGTH
                        index += 1
                        continue
        position += 1
    return slots


# ---------------------------------------------------------------------------
# public listing


def _typed_slots(raw: bytes) -> list[EditableSlot]:
    """Real literals of the framed streams that are stored as 8 full bytes."""
    slots: list[EditableSlot] = []
    for value in typed_values.scan_typed_values(raw, owners=True).literals():
        if value.payload is None or not math.isfinite(value.value):
            continue
        path = [owner.label for owner in reversed(value.owners or ())]
        name = " > ".join([*path, value.name])
        slots.append(
            EditableSlot(
                slot_id=f"{KIND_TYPED_REAL}@{value.payload}#{value.name}",
                kind=KIND_TYPED_REAL,
                name=name,
                offset=value.payload,
                length=8,
                current_value=value.value,
                dictionary_id=DICT_TYPED_VALUE,
                confidence=CONFIDENCE_CANDIDATE,
                caveats=(_CAVEAT_TYPED, _CAVEAT_LIVE),
                stored_type=value.type_name,
                is_set=value.is_set,
            )
        )
    return slots


def list_editable_slots(data: bytes, *, typed: bool = False) -> list[EditableSlot]:
    """Every verified, length-preserving editable field of ``data``.

    Total on any bytes-like input (garbage yields no slots) and
    deterministic: slots are ordered by byte offset, then kind, then id.
    Ambiguous parameter value sites are deliberately not listed.  With
    ``typed`` the real literals of the framed streams are listed too.
    """
    raw = _as_bytes(data)
    slots = (
        _parameter_slots(raw)
        + _transform_8d81_slots(raw)
        + _transform_129b_slots(raw)
        + (_typed_slots(raw) if typed else [])
    )
    slots.sort(key=lambda slot: (slot.offset, slot.kind, slot.slot_id))
    return slots


# ---------------------------------------------------------------------------
# value normalisation


def _as_float(value, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PatchError(f"{where}: expected a real number, got {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise PatchError(f"{where}: non-finite value {value!r} (NaN/Inf are rejected)")
    return number


def _vector(value, size: int, where: str) -> tuple[float, ...]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        raise PatchError(f"{where}: expected a sequence of {size} numbers, got {value!r}")
    if len(value) != size:
        raise PatchError(f"{where}: expected {size} numbers, got {len(value)}")
    return tuple(_as_float(item, where) for item in value)


def _rows(value, where: str) -> tuple[tuple[float, ...], ...]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        raise PatchError(f"{where}: expected 3 rows, got {value!r}")
    if len(value) != 3:
        raise PatchError(f"{where}: expected 3 rows, got {len(value)}")
    return tuple(_vector(row, 3, where) for row in value)


def _normalise_8d81(value, where: str) -> tuple[float, ...]:
    if isinstance(value, Mapping):
        if "rotation" not in value or "translation" not in value:
            raise PatchError(f"{where}: mapping needs 'rotation' and 'translation'")
        rotation = value["rotation"]
        if (
            isinstance(rotation, Sequence)
            and not isinstance(rotation, (str, bytes, bytearray))
            and len(rotation) == 3
            and all(isinstance(row, Sequence) for row in rotation)
        ):
            flat = tuple(number for row in _rows(rotation, where) for number in row)
        else:
            flat = _vector(rotation, 9, where)
        translation = _vector(value["translation"], 3, where)
        return flat + translation
    return _vector(value, 12, where)


def _normalise_129b(value, where: str) -> tuple[float, ...]:
    if isinstance(value, Mapping):
        missing = {"translation", "row_a", "row_b"} - set(value)
        if missing:
            raise PatchError(f"{where}: mapping missing {sorted(missing)}")
        return (
            _vector(value["translation"], 3, where)
            + _vector(value["row_a"], 3, where)
            + _vector(value["row_b"], 3, where)
        )
    return _vector(value, 9, where)


# ---------------------------------------------------------------------------
# per-slot write preparation


def _prepare_writes(raw: bytes, slot: EditableSlot, value) -> tuple[list[tuple[int, bytes]], object]:
    """The ``(offset, bytes)`` writes for one edit and its normalised value."""
    where = f"slot {slot.slot_id!r}"
    if slot.kind == KIND_PARAMETER_F64:
        number = _as_float(value, where)
        if not _plausible_value(number):
            raise PatchError(
                f"{where}: value {number!r} is outside the dyn-14 parameter envelope "
                f"({spec_tree.VALUE_FLOOR!r} < |v| < {spec_tree.VALUE_CEIL!r}); the "
                "patched document would no longer decode it as a parameter"
            )
        return [(slot.offset, struct.pack("<d", number))], number

    if slot.kind == KIND_TYPED_REAL:
        number = _as_float(value, where)
        return [(slot.offset, struct.pack("<d", number))], number

    if slot.kind == KIND_TRANSFORM_8D81:
        numbers = _normalise_8d81(value, where)
        _require_finite(numbers, where)
        rotation = (numbers[0:3], numbers[3:6], numbers[6:9])
        _validate_rotation(rotation, where)
        translation = numbers[9:12]
        if any(abs(component) > TRANSLATION_BOUND for component in translation):
            raise PatchError(
                f"{where}: translation {translation!r} exceeds the shipped 8d81 "
                f"decoder bound {TRANSLATION_BOUND!r}"
            )
        matrix = raw[slot.offset + 2 : slot.offset + slot.length]
        components = _decode_8d81(matrix)
        if components is None:  # pragma: no cover - listing already verified it
            raise PatchError(f"{where}: record no longer decodes")
        writes: list[tuple[int, bytes]] = []
        for component, number in zip(components, numbers):
            _old, payload_offset, _length, tag = component
            absolute = slot.offset + 2 + payload_offset
            if tag == 0xE6:
                writes.append((absolute, struct.pack("<d", number)))
            else:
                fixed = {0xE7: 1.0, 0xE8: 0.0, 0xE9: -1.0}[tag]
                if number != fixed:
                    raise PatchError(
                        f"{where}: component stored as a one-byte tag {tag:#04x} "
                        f"({fixed!r}) cannot become {number!r} without changing "
                        "the record length"
                    )
        return writes, {
            "rotation": tuple(numbers[0:9]),
            "translation": tuple(translation),
            "encoding": tuple(component[3] for component in components),
        }

    if slot.kind == KIND_TRANSFORM_129B:
        numbers = _normalise_129b(value, where)
        _require_finite(numbers, where)
        translation = numbers[0:3]
        if any(abs(component) > TRANSLATION_BOUND for component in translation):
            raise PatchError(
                f"{where}: translation {translation!r} exceeds the shipped 129b "
                f"decoder bound {TRANSLATION_BOUND!r}"
            )
        row_a = numbers[3:6]
        row_b = numbers[6:9]
        _validate_two_row_frame(row_a, row_b, where)
        record = raw[slot.offset : slot.offset + RECORD_129B_LENGTH]
        old_doubles = list(struct.unpack_from("<15d", record, 9))
        new_doubles = list(old_doubles)
        new_doubles[0:9] = list(numbers)
        if _canonical_quaternion_accepted(old_doubles) != _canonical_quaternion_accepted(
            new_doubles
        ):
            raise PatchError(
                f"{where}: the edit would change whether the shipped 129b parser "
                "accepts the record (its unit-quaternion window d3..d6); the "
                "semantic byte map's attribution would no longer be exact"
            )
        writes = [
            (slot.offset + 9 + 8 * index, struct.pack("<d", numbers[index]))
            for index in range(9)
        ]
        return writes, {
            "translation": tuple(translation),
            "row_a": tuple(row_a),
            "row_b": tuple(row_b),
        }

    raise PatchError(f"{where}: unknown slot kind {slot.kind!r}")  # pragma: no cover


# ---------------------------------------------------------------------------
# post-patch verification


def _layer_at(document: byte_map.DocumentByteMap, offset: int) -> str:
    starts = [span.start for span in document.spans]
    index = bisect.bisect_right(starts, offset) - 1
    if index < 0:
        return byte_map.LAYER_UNMAPPED
    span = document.spans[index]
    if span.start <= offset < span.end:
        return span.semantic_layer
    return byte_map.LAYER_UNMAPPED


_ALLOWED_LAYERS = {
    # The typed reader places the payload by the stream's own length fields.
    # The byte map has no claim of its own for framed streams: some lie in a
    # storage block or a spec-tree claim, others in no claim.
    KIND_TYPED_REAL: frozenset(
        {byte_map.LAYER_SPEC_TREE, byte_map.LAYER_STORAGE, byte_map.LAYER_UNMAPPED}
    ),
    # The value site is a spec-tree structure, but a coarser storage-block
    # claim can enclose it and wins the byte-map priority; the edit is still
    # confined to the verified e6 payload and never changes the layer.
    KIND_PARAMETER_F64: frozenset(
        {byte_map.LAYER_SPEC_TREE, byte_map.LAYER_STORAGE}
    ),
    KIND_TRANSFORM_8D81: frozenset({byte_map.LAYER_ASSEMBLY}),
    # dyn-57: the shipped 129b parser drops the non-unit-quaternion records,
    # so the byte map honestly labels those bytes storage_block.  The patch
    # never changes that acceptance state (checked above).
    KIND_TRANSFORM_129B: frozenset(
        {byte_map.LAYER_ASSEMBLY, byte_map.LAYER_STORAGE}
    ),
}


def _verify(
    raw: bytes,
    patched: bytes,
    prepared: Sequence[tuple[EditableSlot, list[tuple[int, bytes]], object]],
) -> tuple[int, dict]:
    if len(patched) != len(raw):
        raise PatchError(
            f"length changed: {len(raw)} -> {len(patched)} bytes (patching is "
            "length-preserving by construction)"
        )
    changed = [index for index in range(len(raw)) if raw[index] != patched[index]]
    allowed: set[int] = set()
    for slot, _writes, _value in prepared:
        allowed.update(range(slot.offset, slot.offset + slot.length))
    outside = [index for index in changed if index not in allowed]
    if outside:
        raise PatchError(
            f"collateral change outside the edited slots at bytes {outside[:8]!r}"
            f"{'...' if len(outside) > 8 else ''}"
        )

    typed = any(slot.kind == KIND_TYPED_REAL for slot, _writes, _value in prepared)
    before = {slot.slot_id: slot for slot in list_editable_slots(raw, typed=typed)}
    after = {slot.slot_id: slot for slot in list_editable_slots(patched, typed=typed)}
    if set(before) != set(after):
        missing = sorted(set(before) - set(after))[:4]
        added = sorted(set(after) - set(before))[:4]
        raise PatchError(
            "the slot set changed after patching "
            f"(missing {missing!r}, added {added!r}): an edit disturbed a "
            "neighbouring structure"
        )
    edited = {slot.slot_id: value for slot, _writes, value in prepared}
    for slot_id, slot in before.items():
        if slot_id in edited:
            continue
        if not _same_value(slot.current_value, after[slot_id].current_value):
            raise PatchError(
                f"untouched slot {slot_id!r} changed "
                f"{slot.current_value!r} -> {after[slot_id].current_value!r}"
            )
    for slot_id, value in edited.items():
        if not _same_value(after[slot_id].current_value, value):
            raise PatchError(
                f"edited slot {slot_id!r} decodes to "
                f"{after[slot_id].current_value!r}, requested {value!r}"
            )

    try:
        header_before = header.parse_header(raw[: header.HEADER_SIZE])
        header_after = header.parse_header(patched[: header.HEADER_SIZE])
    except ValueError as error:
        raise PatchError(f"not a CATIA V5 container: {error}") from None
    if header_before != header_after:
        raise PatchError("the outer header changed")
    if containers.parse_container_table(raw) != containers.parse_container_table(patched):
        raise PatchError("the container table changed")
    if trailer.parse_trailer(raw) != trailer.parse_trailer(patched):
        raise PatchError("the trailer changed")

    document_before = byte_map.map_document_bytes(raw)
    document_after = byte_map.map_document_bytes(patched)
    for index in changed:
        layer_before = _layer_at(document_before, index)
        layer_after = _layer_at(document_after, index)
        if layer_before != layer_after:
            raise PatchError(
                f"byte {index} changed semantic layer {layer_before!r} -> "
                f"{layer_after!r}"
            )
        owner = next(
            slot.kind
            for slot, _writes, _value in prepared
            if slot.offset <= index < slot.offset + slot.length
        )
        if layer_after not in _ALLOWED_LAYERS[owner]:
            raise PatchError(
                f"byte {index} of a {owner} edit is attributed to {layer_after!r}, "
                f"not {sorted(_ALLOWED_LAYERS[owner])!r}"
            )

    attribution = byte_attribution.attribute_diff_regions(raw, patched)
    if not attribution.is_exact():
        raise PatchError("diff attribution is not arithmetically exact")
    allowed_layers: set[str] = set()
    for slot, _writes, _value in prepared:
        allowed_layers |= _ALLOWED_LAYERS[slot.kind]
    # Chunk-granular regions also attribute unchanged bytes (the trailer, the
    # tail catalog, ...), so ``by_layer`` may legitimately name more layers
    # than the edit touched.  What must hold is that every changed byte's own
    # layer was explained.
    changed_layers = {_layer_at(document_after, index) for index in changed}
    # Bytes of a typed real that the byte map does not claim have no layer to
    # explain; the slot check above already confines them to the payload.
    unmapped = sum(
        1
        for slot, _writes, _value in prepared
        if slot.kind == KIND_TYPED_REAL
        for index in changed
        if slot.offset <= index < slot.offset + slot.length
        and _layer_at(document_after, index) == byte_map.LAYER_UNMAPPED
    )
    missing_layers = changed_layers - set(attribution.by_layer)
    if unmapped:
        missing_layers.discard(byte_map.LAYER_UNMAPPED)
    if missing_layers:
        raise PatchError(
            f"diff attribution did not explain changed layer(s) {sorted(missing_layers)!r}"
        )
    if not changed_layers <= allowed_layers:
        raise PatchError(
            f"changed layer(s) {sorted(changed_layers - allowed_layers)!r} are not "
            f"allowed for these edits ({sorted(allowed_layers)!r})"
        )
    # ``_changed_spans`` is chunk-granular, so a region may include unchanged
    # bytes.  With a length-preserving patch every region is balanced
    # (same start and length on both sides), so bytes pair index-wise: a
    # changed byte whose two sides share a mapped layer is always attributed.
    # The only bytes that can stay unexplained are therefore *unchanged*
    # padding inside a region -- bounded exactly by the region overstatement.
    changed_set = set(changed)
    region_bytes = 0
    changed_in_regions = 0
    balanced = True
    for a_lo, a_hi, b_lo, b_hi in _changed_spans(raw, patched):
        length = max(a_hi - a_lo, b_hi - b_lo)
        region_bytes += length
        if a_lo != b_lo or (a_hi - a_lo) != (b_hi - b_lo):
            balanced = False
        changed_in_regions += sum(
            1 for index in range(a_lo, a_hi) if index in changed_set
        )
    budget = region_bytes - changed_in_regions + unmapped
    if balanced:
        if attribution.unexplained_bytes > budget:
            raise PatchError(
                f"diff attribution left {attribution.unexplained_bytes} unexplained "
                f"byte(s), more than the {budget} unchanged byte(s) a chunk-granular "
                "region can carry"
            )
    elif attribution.unexplained_bytes != 0:  # pragma: no cover - substitution-only
        raise PatchError(
            f"diff attribution left {attribution.unexplained_bytes} unexplained "
            "byte(s) in an unbalanced changed region"
        )
    return len(changed), attribution.summary()


# ---------------------------------------------------------------------------
# public entry point


def apply_patches(data: bytes, edits: Sequence[PatchEdit]) -> PatchResult:
    """Apply ``edits`` in place and return the verified result, or raise.

    Fails closed with :class:`PatchError` on any unsafe request: a non-finite
    value, a non-orthonormal or reflected rotation, an overlapping or
    duplicate edit, an unknown slot id, a value that cannot be encoded in the
    existing byte width, or a post-patch verification failure.  The input is
    never mutated and the output always has exactly the input's length.
    """
    raw = _as_bytes(data)
    if len(raw) < header.HEADER_SIZE:
        raise PatchError(
            f"truncated input: {len(raw)} bytes is shorter than the "
            f"{header.HEADER_SIZE}-byte CATIA V5 header"
        )
    try:
        header.parse_header(raw[: header.HEADER_SIZE])
    except ValueError as error:
        raise PatchError(f"not a CATIA V5 container: {error}") from None
    edits = tuple(edits)
    for edit in edits:
        if not isinstance(edit, PatchEdit):
            raise PatchError(f"expected PatchEdit, got {edit!r}")

    typed = any(edit.slot_id.startswith(f"{KIND_TYPED_REAL}@") for edit in edits)
    slots = {slot.slot_id: slot for slot in list_editable_slots(raw, typed=typed)}
    seen: set[str] = set()
    prepared: list[tuple[EditableSlot, list[tuple[int, bytes]], object]] = []
    for edit in edits:
        if edit.slot_id in seen:
            raise PatchError(
                f"overlapping edits: slot {edit.slot_id!r} is edited more than once"
            )
        seen.add(edit.slot_id)
        slot = slots.get(edit.slot_id)
        if slot is None:
            raise PatchError(f"unknown slot_id {edit.slot_id!r} (not found in this document)")
        writes, value = _prepare_writes(raw, slot, edit.value)
        prepared.append((slot, writes, value))

    spans = sorted(
        (slot.offset, slot.offset + slot.length, slot.slot_id)
        for slot, _writes, _value in prepared
    )
    for previous, current in itertools.pairwise(spans):
        if current[0] < previous[1]:
            raise PatchError(
                f"overlapping edits: {previous[2]!r} {previous[:2]} and "
                f"{current[2]!r} {current[:2]} share bytes"
            )

    patched = bytearray(raw)
    for _slot, writes, _value in prepared:
        for offset, payload in writes:
            patched[offset : offset + len(payload)] = payload
    patched_bytes = bytes(patched)

    changed_bytes, attribution = _verify(raw, patched_bytes, prepared)
    by_kind: dict[str, int] = {}
    for slot, _writes, _value in prepared:
        by_kind[slot.kind] = by_kind.get(slot.kind, 0) + 1
    return PatchResult(
        data=patched_bytes,
        edits_applied=len(prepared),
        edited_spans=tuple((slot.offset, slot.offset + slot.length) for slot, _w, _v in prepared),
        changed_bytes=changed_bytes,
        by_kind=by_kind,
        attribution=attribution,
    )
