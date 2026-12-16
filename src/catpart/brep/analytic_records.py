"""Analytic surface records of the standard nested store (``00 33 3X``).

Ported from cadmpeg-codec-catia (Apache-2.0,
https://github.com/cadmpeg/cadmpeg): the record grammar of its CATIA V5
specification ``docs/formats/catia.md`` §5.8 (CC-BY-4.0) and the decoder
of ``crates/cadmpeg-codec-catia/src/families/standard/records.rs``
(``surface_prefixes``, ``face_bounds_at``, ``decode_curved``,
``axis_from_xy``).  The Rust code was re-written here in stdlib Python;
the changes are the record dataclass, the exact_types parameter
mapping and the fail-closed validation style of this package.

One record per face of a standard-nested part::

    tag:u32le  <prebyte:u8>  00 33 <kind>  <params: BE f32 ...>
    <bounds: 10 LE f32>  <sense: 01 | ff>

=========  ======  =======  ======  ======  =====  ===================
surface    kind    prebyte  length  bounds  sense  BE f32 parameters
=========  ======  =======  ======  ======  =====  ===================
cylinder   ``33``  ``1a``   73      +32     +72    px py pz ax ay r
cone       ``34``  ``1a``   73      +32     +72    x y z ax ay semi
sphere     ``35``  ``12``   65      +24     +64    cx cy cz r
torus      ``38``  ``1e``   77      +36     +76    cx cy cz ax ay R r
=========  ======  =======  ======  ======  =====  ===================

Offsets are record-relative (record start = ``00`` marker - 5).  Only
two axis components are stored: ``az = sign * sqrt(1 - ax^2 - ay^2)``
with the sign carried by the signed radius (cylinder), semi-angle
(cone) or major radius (torus).  The cone point is the apex (radius 0);
the radius grows along ``+axis``.  The ten bounds floats are the
trimmed face's AABB centre, its half-extents, a bounding-sphere centre
and radius; the AABB must sit inside the sphere (3 binary32 ULPs of
slack).  The sense byte is the face orientation relative to the
canonical normal.

Plane records (kind ``32``) carry no inline parameters (their normal is
tag-bridged to another record) and are not decoded here.

Note on overlap with :mod:`catpart.brep.curves`: its ``33 33``
"mid-ring" and ``33 38`` "conic" families are these cylinder and torus
records read as curves; this module reads them as the surfaces the
cadmpeg grammar says they are.  The two readers are independent and
neither changes the other.

Detector honesty: the walker accepts any byte window that matches the
template, has finite parameters, valid bounds and a sense byte.  It does
NOT bind a record to a face (cadmpeg's positional binding through the
FBB roster is not ported); consumers must verify every record against
geometry before using it, as :mod:`catpart.brep.analytic_face_fallback`
does.
"""

from __future__ import annotations

import dataclasses
import math
import struct

__all__ = [
    "AnalyticRecord",
    "KINDS",
    "iter_analytic_records",
]

#: kind byte -> (entity, prebyte, record length, bounds offset,
#: sense offset, parameter count); offsets are record-relative.
KINDS: dict[int, tuple[str, int, int, int, int, int]] = {
    0x33: ("CYLINDRICAL_SURFACE", 0x1A, 73, 32, 72, 6),
    0x34: ("CONICAL_SURFACE", 0x1A, 73, 32, 72, 6),
    0x35: ("SPHERICAL_SURFACE", 0x12, 65, 24, 64, 4),
    0x38: ("TOROIDAL_SURFACE", 0x1E, 77, 36, 76, 7),
}

#: Record start relative to the ``00 33`` marker.
MARKER = 5
#: First BE f32 parameter, record-relative.
PARAMS = 8

#: Stored XY axis pairs above this squared norm are not unit vectors.
AXIS_NORM2_MAX = 1.0 + 1e-4
#: Binary32 roundoff below which ``1 - ax^2 - ay^2`` means ``az == 0``.
AXIS_Z_ROUNDOFF = 4.0 * 2.0**-23
#: Binary32 ULPs of slack in the AABB-inside-sphere containment law.
BOUNDS_ULPS = 3.0
#: ``f32(pi / 2)``: cone half-angles at or above it are refused.
F32_HALF_PI = struct.unpack("<f", struct.pack("<f", math.pi / 2))[0]


@dataclasses.dataclass(frozen=True)
class AnalyticRecord:
    """One decoded analytic face record.

    ``params`` follows :func:`catpart.brep.exact_types.validate_surface_params`
    except for cones, whose ``origin`` is the apex and ``radius`` is 0
    (callers re-base the cone on their face).  ``aabb_center`` /
    ``aabb_half`` are the stored trimmed-face box; ``forward`` is the
    stored face sense.
    """

    offset: int
    entity: str
    params: dict
    aabb_center: tuple[float, float, float]
    aabb_half: tuple[float, float, float]
    forward: bool

    def __post_init__(self) -> None:
        if self.entity not in {spec[0] for spec in KINDS.values()}:
            raise ValueError(f"entity {self.entity!r} is not an analytic record kind")
        if self.offset < 0:
            raise ValueError(f"offset: expected >= 0, got {self.offset}")
        for value in (*self.aabb_center, *self.aabb_half):
            if not math.isfinite(value):
                raise ValueError("aabb: expected finite values")
        if min(self.aabb_half) < 0.0:
            raise ValueError("aabb_half: expected non-negative half-extents")


def _f32_ulp(value: float) -> float:
    magnitude = abs(value)
    if magnitude < 2.0**-126:
        return 2.0**-149
    _mantissa, exponent = math.frexp(magnitude)
    return 2.0 ** (exponent - 24)


def _bounds(values: tuple[float, ...]) -> bool:
    """cadmpeg ``face_bounds_at``: finite, non-negative, box inside sphere."""
    if not all(math.isfinite(value) for value in values):
        return False
    if min(values[3], values[4], values[5], values[9]) < 0.0:
        return False
    for axis in range(3):
        error = abs(values[axis] - values[6 + axis]) + values[3 + axis] - values[9]
        slack = BOUNDS_ULPS * max(
            _f32_ulp(values[i]) for i in (axis, 6 + axis, 3 + axis, 9)
        )
        if error > slack:
            return False
    return True


def _axis(ax: float, ay: float, signed: float) -> tuple[float, float, float] | None:
    """cadmpeg ``axis_from_xy``: recover ``az`` from the unit-norm law."""
    norm2 = ax * ax + ay * ay
    if norm2 > AXIS_NORM2_MAX:
        return None
    residual = 1.0 - norm2
    az = math.copysign(math.sqrt(residual), signed) if residual > AXIS_Z_ROUNDOFF else 0.0
    length = math.sqrt(ax * ax + ay * ay + az * az)
    if not length > 0.0:
        return None
    return (ax / length, ay / length, az / length)


def _decode(kind: int, values: tuple[float, ...]) -> dict | None:
    if kind == 0x35:
        cx, cy, cz, radius = values
        if not radius > 0.0:
            return None
        return {"center": (cx, cy, cz), "radius": radius}
    if kind == 0x38:
        cx, cy, cz, ax, ay, major, minor = values
        if major == 0.0 or not minor > 0.0:
            return None
        axis = _axis(ax, ay, major)
        if axis is None:
            return None
        return {
            "origin": (cx, cy, cz),
            "axis": axis,
            "major_radius": abs(major),
            "minor_radius": minor,
        }
    if kind == 0x33:
        px, py, pz, ax, ay, radius = values
        if radius == 0.0:
            return None
        axis = _axis(ax, ay, radius)
        if axis is None:
            return None
        return {"origin": (px, py, pz), "axis": axis, "radius": abs(radius)}
    if kind == 0x34:
        x, y, z, ax, ay, semi = values
        if semi == 0.0 or abs(semi) >= F32_HALF_PI:
            return None
        axis = _axis(ax, ay, semi)
        if axis is None:
            return None
        return {"origin": (x, y, z), "axis": axis, "radius": 0.0, "semi_angle": abs(semi)}
    return None


def iter_analytic_records(data, lo: int = 0, hi: int | None = None) -> list[AnalyticRecord]:
    """Every complete analytic record in ``data[lo:hi]``, in byte order.

    The strict template is cadmpeg's ``surface_prefixes``: the marker
    ``00 33 <kind>`` with the kind's prebyte in front, a record that fits
    the window, and a sense byte of ``01``/``ff``.  On top of it the
    parameters must be finite and decode to a carrier and the bounds
    must pass the containment law; anything else is skipped silently.
    """
    end = len(data) if hi is None else min(int(hi), len(data))
    start = max(int(lo), 0)
    out: list[AnalyticRecord] = []
    position = start + MARKER
    while True:
        marker = data.find(b"\x00\x33", position, end)
        if marker < 0:
            break
        position = marker + 1
        if marker + 2 >= end:
            break
        kind = data[marker + 2]
        spec = KINDS.get(kind)
        if spec is None:
            continue
        entity, prebyte, length, bounds_at, sense_at, count = spec
        record = marker - MARKER
        if record < start or record + length > end or data[marker - 1] != prebyte:
            continue
        sense = data[record + sense_at]
        if sense not in (0x01, 0xFF):
            continue
        values = struct.unpack_from(f">{count}f", data, record + PARAMS)
        if not all(math.isfinite(value) for value in values):
            continue
        bounds = struct.unpack_from("<10f", data, record + bounds_at)
        if not _bounds(bounds):
            continue
        params = _decode(kind, values)
        if params is None:
            continue
        out.append(
            AnalyticRecord(
                offset=record,
                entity=entity,
                params=params,
                aabb_center=bounds[0:3],
                aabb_half=bounds[3:6],
                forward=sense == 0x01,
            )
        )
    return out
