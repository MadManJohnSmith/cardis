"""The stored tori whose tube crosses their own axis (#1253, dyn-923).

A torus record of a round edge on a small shaft can have a tube that is wider
than the distance from its centre to the axis.  The part of the tube on the far
side of the axis is inside the solid, and the face lies on the outer part, where
the tube is a plain surface of revolution without a crossing.

``TOROIDAL_SURFACE`` is only for a tube that stays off the axis.  The outer part
between two angles around the axis and two angles along the tube is a rational
B-spline: an arc turned around an axis has one with no error, so nothing is
fitted here.
"""

from __future__ import annotations

import cmath
import dataclasses
import functools
import math
import struct
from collections.abc import Sequence
from typing import Any

from catpart.brep.stored_surfaces import _framed_records, _torus
from catpart.geometry import e5_planar

Point3 = tuple[float, float, float]
_TURN = 2.0 * math.pi
#: The widest range of one patch: at a whole turn a weight of it is zero.  A range
#: around the axis over this is cut down to the one of the face.
_MAX_RANGE = 1.5 * math.pi


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _arc(low: float, high: float) -> list[tuple[complex, float]]:
    """An arc of the unit circle as one Bezier curve of degree 4.

    Each pole is ``(weight * point, weight)``.  With ``w`` a curve of degree 2 in
    the complex plane, ``w * w / |w|**2`` is on the unit circle everywhere.  Every
    weight is positive for an arc of less than one turn.
    """
    quarter = 0.25 * (high - low)
    corner = 1.0 / math.cos(0.5 * quarter)
    turn = cmath.exp(0.5j * (high + low))
    a, b, c = cmath.exp(-1j * quarter), complex(corner), cmath.exp(1j * quarter)
    squares = (a * a, a * b, (a * c + 2.0 * b * b) / 3.0, b * c, c * c)
    weights = (
        1.0,
        (a * b.conjugate()).real,
        ((a * c.conjugate()).real + 2.0 * corner * corner) / 3.0,
        (b * c.conjugate()).real,
        1.0,
    )
    return [(square * turn, weight) for square, weight in zip(squares, weights)]


def _past(angle: float, limits: tuple[float, float]) -> float:
    """How far an angle is outside its limits."""
    middle = 0.5 * (limits[0] + limits[1])
    offset = abs(math.remainder(angle - middle, _TURN))
    return max(0.0, offset - 0.5 * (limits[1] - limits[0]))


@dataclasses.dataclass(frozen=True)
class StoredSpindle:
    """The outer part of a torus with ``major <= minor``, between the limits.

    ``around`` are the limits of the angle around the axis, from U to V, and
    ``along`` the ones along the tube, from the outside to the axis.
    """

    origin: Point3
    u_axis: Point3
    v_axis: Point3
    axis: Point3
    major: float
    minor: float
    around: tuple[float, float]
    along: tuple[float, float]
    entity = "B_SPLINE_SURFACE_WITH_KNOTS"

    @functools.cached_property
    def box(self) -> tuple[Point3, Point3]:
        """A box around the whole torus."""
        reach = [
            (self.major + self.minor) * math.sqrt(max(0.0, 1.0 - value * value))
            + self.minor * abs(value)
            for value in self.axis
        ]
        return (  # type: ignore[return-value]
            tuple(self.origin[k] - reach[k] for k in range(3)),
            tuple(self.origin[k] + reach[k] for k in range(3)),
        )

    def _place(self, point: Sequence[float]) -> tuple[float, float, float]:
        """The offset of a point along U, V and the axis."""
        offset = [point[k] - self.origin[k] for k in range(3)]
        return _dot(offset, self.u_axis), _dot(offset, self.v_axis), _dot(offset, self.axis)

    def distance(self, point: Sequence[float]) -> float:
        """Distance from a point to the outer part, and past the limits also along it.

        Two records can be the same torus with other limits.
        """
        x, y, z = self._place(point)
        radial = math.hypot(x, y)
        past_turn = _past(math.atan2(y, x), self.around)
        past_tube = _past(math.atan2(z, radial - self.major), self.along)
        return math.hypot(
            math.hypot(radial - self.major, z) - self.minor,
            radial * past_turn,
            self.minor * past_tube,
        )

    def normal(self, point: Sequence[float]) -> Point3 | None:
        """The normal of :attr:`params` near a point."""
        x, y, z = self._place(point)
        radial = math.hypot(x, y)
        length = math.hypot(radial - self.major, z)
        if length <= 0.0:
            return None
        out = (radial - self.major) / length
        parts = (out * x / radial, out * y / radial) if radial > 0.0 else (0.0, 0.0)
        u, v = self.u_axis, self.v_axis
        cross = (
            u[1] * v[2] - u[2] * v[1],
            u[2] * v[0] - u[0] * v[2],
            u[0] * v[1] - u[1] * v[0],
        )
        sense = -math.copysign(1.0, _dot(cross, self.axis))
        return tuple(  # type: ignore[return-value]
            sense * (parts[0] * u[k] + parts[1] * v[k] + z / length * self.axis[k])
            for k in range(3)
        )

    def for_face(self, points: Sequence[Sequence[float]]) -> StoredSpindle | None:
        """The same torus with the angles of a face, when the limits are too wide.

        A record of one whole turn can have two faces of half a turn each.  None
        when the face itself goes too far around.
        """
        if self.around[1] - self.around[0] <= _MAX_RANGE:
            return self
        places = [self._place(point) for point in points]
        angles = sorted(
            math.atan2(y, x) % _TURN for x, y, _z in places if math.hypot(x, y) > 1e-3
        )
        if not angles:
            return None
        gaps = [b - a for a, b in zip(angles, [*angles[1:], angles[0] + _TURN])]
        widest = max(range(len(gaps)), key=gaps.__getitem__)
        if gaps[widest] < _TURN - _MAX_RANGE:
            return None
        low = angles[(widest + 1) % len(angles)]
        high = low + _TURN - gaps[widest]
        return dataclasses.replace(self, around=(low, high))

    @functools.cached_property
    def params(self) -> dict[str, Any]:
        """The rational B-spline surface, in the parameters of its STEP entity."""
        points, weights = [], []
        for tube, tube_weight in _arc(*self.along):
            row, row_weights = [], []
            out = self.major * tube_weight + self.minor * tube.real
            up = self.minor * tube.imag
            for turn, turn_weight in _arc(*self.around):
                weight = tube_weight * turn_weight
                row.append(
                    tuple(
                        self.origin[k]
                        + (
                            out * (turn.real * self.u_axis[k] + turn.imag * self.v_axis[k])
                            + up * turn_weight * self.axis[k]
                        )
                        / weight
                        for k in range(3)
                    )
                )
                row_weights.append(weight)
            points.append(tuple(row))
            weights.append(tuple(row_weights))
        return {
            "u_degree": 4,
            "v_degree": 4,
            "control_points": tuple(points),
            "weights": tuple(weights),
            "u_knots": self.along,
            "u_multiplicities": (5, 5),
            "v_knots": self.around,
            "v_multiplicities": (5, 5),
        }


def _spindle(payload: bytes) -> StoredSpindle | None:
    """The record as a :class:`StoredSpindle`, or None for any other torus.

    Words 14 and 15 are the limits around the axis, and 18 and 19 the ones along
    the tube, which can be some turns away from the outside of the tube.
    """
    torus = _torus(payload)
    if torus is None:
        return None
    origin, axis, major, minor = torus
    values = struct.unpack_from("<25d", payload, 1)
    around = values[14:16]
    turns = _TURN * round(0.5 * (values[18] + values[19]) / _TURN)
    along = (values[18] - turns, values[19] - turns)
    if major > minor:
        return None
    lobe = math.acos(-major / minor)
    if (
        not 0.0 < around[1] - around[0] <= _TURN * (1.0 + 1e-9)
        or not 0.0 < along[1] - along[0] <= _MAX_RANGE
        or not -lobe - 1e-9 <= along[0]
        or not along[1] <= lobe + 1e-9
    ):
        return None
    return StoredSpindle(origin, values[3:6], values[6:9], axis, major, minor, around, along)


def read_stored_spindles(data) -> tuple[StoredSpindle, ...]:
    """The tori of the part whose tube crosses their own axis."""
    records = [*(e5_planar._record_index(data) or {}).values(), *_framed_records(data)]
    return tuple(
        dict.fromkeys(
            spindle
            for record_class, payload in records
            if record_class == e5_planar.TORUS
            and (spindle := _spindle(payload)) is not None
        )
    )
