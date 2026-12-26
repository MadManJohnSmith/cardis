"""Rigid 4x4 transforms for the assembly graph (millimetres).

A transform is a tuple of 16 floats, row-major homogeneous:

    [ r00 r01 r02 tx ]
    [ r10 r11 r12 ty ]
    [ r20 r21 r22 tz ]
    [  0   0   0  1  ]

The placement convention is the W9 walk's: ``assembly = t + R @ local``,
so composing a parent placement ``P`` with a child placement ``C`` is the
plain matrix product ``P @ C`` and a point maps as ``T @ [x, y, z, 1]``.

Poses arrive as the 7-tuples of :func:`catpart.fixtures_assembly.
resolve_owned_assembly`: ``[tx, ty, tz, qw, qx, qy, qz]`` (translation in
mm, w-first unit quaternion).  The quaternion is normalised here; a
zero-norm quaternion is a malformed record and raises instead of being
silently turned into a rotation.

The module also decodes the modern 129-byte transform record
(``b5 13 27 79`` / ``b5 03 27 79``).  Its 15 ``f64le`` payload doubles are
``[translation(3), A(3), B(3), 1.0, 1.0, bounding box(4)]``: ``A`` and
``B`` are the first two **rows** of a right-handed rotation matrix, not a
quaternion.  The third row is ``A x B``, so ``R = [A; B; A x B]`` in
row-major order.  The row convention was pinned empirically against
co-located ``8d 81`` ``_Position`` matrices; see
``tests/test_transforms_129b_frame.py``.
"""

from __future__ import annotations

import math
import struct
from collections.abc import Sequence
from dataclasses import dataclass

from catpart._math3d import cross as _cross3, dot as _dot3, norm as _norm3

#: The identity placement.
IDENTITY = (
    1.0, 0.0, 0.0, 0.0,
    0.0, 1.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0,
    0.0, 0.0, 0.0, 1.0,
)

_EPS = 1e-12


def quaternion_rotation(qw: float, qx: float, qy: float, qz: float) -> tuple[float, ...]:
    """Row-major 3x3 rotation (9 floats) from a w-first quaternion.

    Raises :class:`ValueError` for a non-finite or zero-norm quaternion: a
    malformed placement must fail closed, never become an identity.
    """
    values = (qw, qx, qy, qz)
    if not all(math.isfinite(v) for v in values):
        raise ValueError(f"non-finite quaternion: {values!r}")
    norm = math.sqrt(qw * qw + qx * qx + qy * qy + qz * qz)
    if norm < _EPS:
        raise ValueError(f"zero-norm quaternion: {values!r}")
    w, x, y, z = (v / norm for v in values)
    return (
        1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w),
        2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w),
        2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y),
    )


def pose_to_matrix(pose: Sequence[float]) -> tuple[float, ...]:
    """4x4 placement from a W9 pose ``[tx, ty, tz, qw, qx, qy, qz]``."""
    if len(pose) != 7:
        raise ValueError(f"pose needs 7 values, got {len(pose)}")
    tx, ty, tz, qw, qx, qy, qz = (float(v) for v in pose)
    if not all(math.isfinite(v) for v in (tx, ty, tz)):
        raise ValueError(f"non-finite translation: {(tx, ty, tz)!r}")
    r = quaternion_rotation(qw, qx, qy, qz)
    return (
        r[0], r[1], r[2], tx,
        r[3], r[4], r[5], ty,
        r[6], r[7], r[8], tz,
        0.0, 0.0, 0.0, 1.0,
    )


def matmul(a: Sequence[float], b: Sequence[float]) -> tuple[float, ...]:
    """Compose two 4x4 transforms (``a @ b``: apply ``b`` first, then ``a``)."""
    return tuple(
        sum(a[4 * i + k] * b[4 * k + j] for k in range(4))
        for i in range(4)
        for j in range(4)
    )


def apply(matrix: Sequence[float], point: Sequence[float]) -> tuple[float, float, float]:
    """Map one point through a 4x4 transform (affine, w = 1)."""
    x, y, z = point[0], point[1], point[2]
    return (
        matrix[0] * x + matrix[1] * y + matrix[2] * z + matrix[3],
        matrix[4] * x + matrix[5] * y + matrix[6] * z + matrix[7],
        matrix[8] * x + matrix[9] * y + matrix[10] * z + matrix[11],
    )


def transform_bbox(
    matrix: Sequence[float], bbox: dict | None
) -> dict | None:
    """World bbox of an axis-aligned local bbox through ``matrix``.

    The eight corners are mapped and re-bounded, which is exact for an
    axis-aligned box only under an axis-aligned rotation; for a general
    rotation it is the conservative enclosing box (the same reading the
    pose matcher uses). Returns ``None`` when ``bbox`` is ``None``.
    """
    if bbox is None:
        return None
    lo = bbox["min"]
    hi = bbox["max"]
    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []
    for x in (lo[0], hi[0]):
        for y in (lo[1], hi[1]):
            for z in (lo[2], hi[2]):
                px, py, pz = apply(matrix, (x, y, z))
                xs.append(px)
                ys.append(py)
                zs.append(pz)
    return {"min": [min(xs), min(ys), min(zs)], "max": [max(xs), max(ys), max(zs)]}


def union_bbox(a: dict | None, b: dict | None) -> dict | None:
    """Component-wise union of two bboxes (``None`` is the empty union)."""
    if a is None:
        return b
    if b is None:
        return a
    return {
        "min": [min(a["min"][i], b["min"][i]) for i in range(3)],
        "max": [max(a["max"][i], b["max"][i]) for i in range(3)],
    }


def bbox_center(bbox: dict) -> tuple[float, float, float]:
    """Centre of an axis-aligned bbox."""
    return tuple((bbox["min"][i] + bbox["max"][i]) / 2.0 for i in range(3))


def rotation_angle_deg(matrix: Sequence[float]) -> float:
    """Rotation angle (degrees) of a 4x4's 3x3 block, from its trace."""
    trace = matrix[0] + matrix[5] + matrix[10]
    cosine = max(-1.0, min(1.0, (trace - 1.0) / 2.0))
    return math.degrees(math.acos(cosine))


def inverse(matrix: Sequence[float]) -> tuple[float, ...]:
    """Inverse of a rigid 4x4 (``R^T``, ``-R^T t``); raises on a singular R."""
    r = (matrix[0], matrix[1], matrix[2],
         matrix[4], matrix[5], matrix[6],
         matrix[8], matrix[9], matrix[10])
    t = (matrix[3], matrix[7], matrix[11])
    det = (
        r[0] * (r[4] * r[8] - r[5] * r[7])
        - r[1] * (r[3] * r[8] - r[5] * r[6])
        + r[2] * (r[3] * r[7] - r[4] * r[6])
    )
    if not math.isfinite(det) or abs(det) < 1e-12:
        raise ValueError("non-invertible rotation block")
    rt = (
        r[0], r[3], r[6],
        r[1], r[4], r[7],
        r[2], r[5], r[8],
    )
    ti = (
        -(rt[0] * t[0] + rt[1] * t[1] + rt[2] * t[2]),
        -(rt[3] * t[0] + rt[4] * t[1] + rt[5] * t[2]),
        -(rt[6] * t[0] + rt[7] * t[1] + rt[8] * t[2]),
    )
    return (
        rt[0], rt[1], rt[2], ti[0],
        rt[3], rt[4], rt[5], ti[1],
        rt[6], rt[7], rt[8], ti[2],
        0.0, 0.0, 0.0, 1.0,
    )


def pose_delta(a: Sequence[float], b: Sequence[float]) -> dict:
    """Difference between two 4x4 placements: ``b`` relative to ``a``.

    ``translation`` is the displacement of the origin in mm (in ``a``'s
    frame is irrelevant for its norm), ``distance_mm`` its length and
    ``rotation_deg`` the angle of the relative rotation.
    """
    relative = matmul(inverse(a), b)
    t = (relative[3], relative[7], relative[11])
    return {
        "translation": [t[0], t[1], t[2]],
        "distance_mm": math.sqrt(t[0] * t[0] + t[1] * t[1] + t[2] * t[2]),
        "rotation_deg": rotation_angle_deg(relative),
    }


# --- 129-byte modern transform record (R18-R26 CATCtorProxyCont) -------------

#: Length of the modern 129-byte transform record.
RECORD_129B_LEN = 129
#: Primary magic for the 129-byte transform record (``\xb5\x13\x27\x79``).
RECORD_129B_MAGIC_R20 = b"\xb5\x13\x27\x79"
#: Alternative magic for the 129-byte transform record (``\xb5\x03\x27\x79``).
RECORD_129B_MAGIC_R20_ALT = b"\xb5\x03\x27\x79"
#: Invariant separator byte between the header and the ``f64le`` payload.
SEPARATOR_BYTE = 0x80
#: Strict tolerance for the two-row frame and the ``d9``/``d10`` unit fields.
FRAME_TOL = 1e-4
#: Maximum physical translation bound (1e7 mm = 10 km), mirrored from the port.
TRANSLATION_BOUND_MAX = 1e7

_RECORD_129B_PREFIXES = (RECORD_129B_MAGIC_R20[:3], RECORD_129B_MAGIC_R20_ALT[:3])


@dataclass(frozen=True)
class Transform129B:
    """A decoded 129-byte modern transform record.

    The payload is ``translation(3) + A(3) + B(3) + scale(2) + bbox(4)``.
    ``A`` and ``B`` are the first two rows of the rotation; the third is
    ``A x B``.  ``rotation`` is the resulting row-major 3x3 matrix (9
    floats), ``quaternion`` its w-first unit-quaternion equivalent, and
    ``scale`` the two ``d9``/``d10`` fields (both ``1.0`` in the corpus).
    """

    tag_id: int
    translation: tuple[float, float, float]
    rotation: tuple[float, ...]
    quaternion: tuple[float, float, float, float]
    scale: tuple[float, float]
    bounding_box: tuple[float, float, float, float]


def frame_rotation(
    a: Sequence[float],
    b: Sequence[float],
    *,
    tol: float = FRAME_TOL,
) -> tuple[float, ...]:
    """Row-major 3x3 rotation from the record's two stored frame rows.

    ``a`` and ``b`` are rows 0 and 1 of the rotation; row 2 is ``a x b``,
    which makes the matrix right-handed (``det = +1``).  Raises
    :class:`ValueError` unless both rows are finite, unit length and
    mutually orthogonal within ``tol``.
    """
    if len(a) != 3 or len(b) != 3:
        raise ValueError(f"frame rows need 3 values, got {len(a)} and {len(b)}")
    row_a = (float(a[0]), float(a[1]), float(a[2]))
    row_b = (float(b[0]), float(b[1]), float(b[2]))
    if not all(math.isfinite(v) for v in row_a + row_b):
        raise ValueError("non-finite frame row")
    norm_a = _norm3(row_a)
    norm_b = _norm3(row_b)
    if abs(norm_a - 1.0) > tol:
        raise ValueError(f"first frame row is not unit: |A| = {norm_a!r}")
    if abs(norm_b - 1.0) > tol:
        raise ValueError(f"second frame row is not unit: |B| = {norm_b!r}")
    dot = _dot3(row_a, row_b)
    if abs(dot) > tol:
        raise ValueError(f"frame rows are not orthogonal: A . B = {dot!r}")
    row_c = _cross3(row_a, row_b)
    return row_a + row_b + row_c


def mat3_to_quat(rotation: Sequence[float]) -> tuple[float, float, float, float]:
    """W-first unit quaternion from a row-major 3x3 rotation matrix.

    Mirrors the port's ``mat3_to_quat``: the result is normalised and
    ``qw`` is pinned non-negative so the same rotation has one sign.
    """
    if len(rotation) != 9:
        raise ValueError(f"rotation needs 9 values, got {len(rotation)}")
    m00, m01, m02, m10, m11, m12, m20, m21, m22 = (
        float(v) for v in rotation
    )
    if not all(
        math.isfinite(v)
        for v in (m00, m01, m02, m10, m11, m12, m20, m21, m22)
    ):
        raise ValueError("non-finite rotation matrix")
    trace = m00 + m11 + m22
    if trace > 0.0:
        s = math.sqrt(trace + 1.0) * 2.0
        qw, qx, qy, qz = (
            0.25 * s,
            (m21 - m12) / s,
            (m02 - m20) / s,
            (m10 - m01) / s,
        )
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(max(0.0, 1.0 + m00 - m11 - m22)) * 2.0
        qw, qx, qy, qz = (
            (m21 - m12) / s,
            0.25 * s,
            (m01 + m10) / s,
            (m02 + m20) / s,
        )
    elif m11 > m22:
        s = math.sqrt(max(0.0, 1.0 + m11 - m00 - m22)) * 2.0
        qw, qx, qy, qz = (
            (m02 - m20) / s,
            (m01 + m10) / s,
            0.25 * s,
            (m12 + m21) / s,
        )
    else:
        s = math.sqrt(max(0.0, 1.0 + m22 - m00 - m11)) * 2.0
        qw, qx, qy, qz = (
            (m10 - m01) / s,
            (m02 + m20) / s,
            (m12 + m21) / s,
            0.25 * s,
        )
    norm = math.sqrt(qw * qw + qx * qx + qy * qy + qz * qz)
    if norm <= 1e-12:
        raise ValueError("degenerate rotation matrix: zero-norm quaternion")
    qw, qx, qy, qz = (v / norm for v in (qw, qx, qy, qz))
    if qw < 0.0:
        qw, qx, qy, qz = -qw, -qx, -qy, -qz
    return qw, qx, qy, qz


def decode_129b_record(data: bytes) -> Transform129B | None:
    """Decode one 129-byte modern transform record, or ``None``.

    Fails closed on: a short buffer, an unrecognised magic, a separator
    other than ``0x80``, a non-finite double, a translation beyond
    :data:`TRANSLATION_BOUND_MAX`, a frame row that is not unit length, a
    non-zero ``A . B``, or a ``d9``/``d10`` field other than ``1.0``.
    Tolerances are :data:`FRAME_TOL` (``1e-4``).
    """
    if len(data) < RECORD_129B_LEN:
        return None
    if data[:4] not in (RECORD_129B_MAGIC_R20, RECORD_129B_MAGIC_R20_ALT):
        return None
    if data[8] != SEPARATOR_BYTE:
        return None

    tag_id = struct.unpack_from("<I", data, 4)[0]
    doubles = struct.unpack_from("<15d", data, 9)
    if not all(math.isfinite(v) for v in doubles):
        return None

    translation = (doubles[0], doubles[1], doubles[2])
    if any(abs(v) > TRANSLATION_BOUND_MAX for v in translation):
        return None

    try:
        rotation = frame_rotation(doubles[3:6], doubles[6:9])
    except ValueError:
        return None

    scale = (doubles[9], doubles[10])
    if any(abs(v - 1.0) > FRAME_TOL for v in scale):
        return None

    quaternion = mat3_to_quat(rotation)
    bounding_box = (doubles[11], doubles[12], doubles[13], doubles[14])
    return Transform129B(
        tag_id=tag_id,
        translation=translation,
        rotation=rotation,
        quaternion=quaternion,
        scale=scale,
        bounding_box=bounding_box,
    )


def scan_129b_frame_records(data: bytes) -> list[Transform129B]:
    """Every decodable 129-byte frame record in ``data``, in byte order."""
    records: list[Transform129B] = []
    i = 0
    limit = len(data) - RECORD_129B_LEN
    while i <= limit:
        if (
            data[i : i + 3] in _RECORD_129B_PREFIXES
            and data[i + 8] == SEPARATOR_BYTE
        ):
            record = decode_129b_record(data[i : i + RECORD_129B_LEN])
            if record is not None:
                records.append(record)
                i += RECORD_129B_LEN
                continue
        i += 1
    return records
