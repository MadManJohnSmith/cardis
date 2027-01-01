"""The surfaces of revolution that the file stores, as exact rational B-splines.

A revolution is a profile curve that turns around a line: one reference to the
curve, the origin and three axes, of which the third is the line, and then the
two ends of the turn, the two ends of the curve, and a scale.  The turn is the
angle from the profile times the scale (law of dyn-826).
"""

from __future__ import annotations

import dataclasses
import functools
import math
import struct
from collections.abc import Iterator, Sequence
from typing import Any

from catpart.brep import stored_extrusions as ext
from catpart.brep.stored_extrusions import Point3, Profile, _along, _cross, _dot, _sub
from catpart.geometry import e5_planar

REVOLUTION_E5, _REVOLUTION = 0xD3, 0x2D
_BODY = 180


@dataclasses.dataclass(frozen=True)
class Revolution:
    """The profile turned around the line from ``turn[0]`` to ``turn[1]``."""

    profile: Profile
    origin: Point3
    axis: Point3
    turn: tuple[float, float]
    entity = "B_SPLINE_SURFACE_WITH_KNOTS"

    def _around(self, point: Sequence[float], angle: float) -> Point3:
        offset = _sub(point, self.origin)
        foot = _along(self.origin, self.axis, _dot(offset, self.axis))
        out = _sub(point, foot)
        side = _cross(self.axis, out)
        return _along(_along(foot, out, math.cos(angle)), side, math.sin(angle))

    def _flat(self, point: Sequence[float]) -> tuple[float, float]:
        """Radius and height."""
        offset = _sub(point, self.origin)
        height = _dot(offset, self.axis)
        return math.hypot(*_along(offset, self.axis, -height)), height

    @functools.cached_property
    def _azimuth(self) -> Point3:
        """Unit direction from the line to the profile."""
        place = max((p for _, p in self.profile.samples), key=lambda p: self._flat(p)[0])
        offset = _sub(place, self.origin)
        out = _along(offset, self.axis, -_dot(offset, self.axis))
        size = math.hypot(*out)
        return tuple(c / size for c in out)

    def _angle(self, point: Sequence[float]) -> float:
        """Angle from the profile, counted from the middle of the turn."""
        offset = _sub(point, self.origin)
        angle = math.atan2(
            _dot(offset, _cross(self.axis, self._azimuth)), _dot(offset, self._azimuth)
        )
        middle = 0.5 * (self.turn[0] + self.turn[1])
        return math.remainder(angle - middle, 2.0 * math.pi)

    @functools.cached_property
    def box(self) -> tuple[Point3, Point3]:
        poles = [pole for row in self.params["control_points"] for pole in row]
        return (
            tuple(min(pole[k] for pole in poles) for k in range(3)),
            tuple(max(pole[k] for pole in poles) for k in range(3)),
        )

    @functools.cached_property
    def _curve(self) -> list[tuple[float, float, float]]:
        return [(t, *self._flat(p)) for t, p in self.profile.samples]

    @functools.cached_property
    def _feet(self) -> dict[Point3, tuple[float, float]]:
        return {}

    def _foot(self, point: Sequence[float]) -> tuple[float, float]:
        """Distance in the half plane of the point, and the profile parameter.

        Each triangle around a vertex asks for it, so it is kept.
        """
        key = (point[0], point[1], point[2])
        found = self._feet.get(key)
        if found is None:
            found = self._search(key)
            if len(self._feet) >= ext.FEET_KEPT:
                self._feet.clear()
            self._feet[key] = found
        return found

    def _search(self, point: Point3) -> tuple[float, float]:
        radius, height = self._flat(point)
        samples = self._curve
        apart = [math.hypot(r - radius, h - height) for _, r, h in samples]
        best = (math.inf, 0.0)
        for index in sorted(range(len(samples)), key=apart.__getitem__)[:3]:
            low = samples[max(index - 1, 0)][0]
            high = samples[min(index + 1, len(samples) - 1)][0]
            for _ in range(60):
                middle = 0.5 * (low + high)
                place, tangent = self.profile.at(middle)
                r, h = self._flat(place)
                rise = _dot(tangent, self.axis)
                out = _dot(tangent, self._azimuth)
                done = middle == low or middle == high
                if (radius - r) * out + (height - h) * rise > 0.0:
                    low = middle
                else:
                    high = middle
                if done:  # no float is left between them, so no step moves them
                    break
            for parameter in (low, high):
                r, h = self._flat(self.profile.at(parameter)[0])
                gap = math.hypot(radius - r, height - h)
                if gap < best[0]:
                    best = (gap, parameter)
        return best

    def distance(self, point: Sequence[float]) -> float:
        gap, _parameter = self._foot(point)
        half = 0.5 * (self.turn[1] - self.turn[0])
        past = max(abs(self._angle(point)) - half, 0.0) * self._flat(point)[0]
        return math.hypot(gap, past)

    def normal(self, point: Sequence[float]) -> Point3 | None:
        _gap, parameter = self._foot(point)
        place, tangent = self.profile.at(parameter)
        angle = self._angle(point) + 0.5 * (self.turn[0] + self.turn[1])
        flat = Revolution(self.profile, (0.0, 0.0, 0.0), self.axis, self.turn)
        tangent = flat._around(tangent, angle)
        around = _cross(self.axis, _sub(self._around(place, angle), self.origin))
        normal = _cross(around, tangent)
        size = math.hypot(*normal)
        return None if size <= 0.0 else tuple(c / size for c in normal)

    @functools.cached_property
    def params(self) -> dict[str, Any]:
        low, high = self.turn
        arcs = max(1, math.ceil((high - low) / (0.5 * math.pi) - 1e-9))
        half = 0.5 * (high - low) / arcs
        profile = self.profile
        inner = profile.weights or (1.0,) * len(profile.poles)
        rows, weights = [], []
        for index in range(2 * arcs + 1):
            weight = 1.0 if index % 2 == 0 else math.cos(half)
            angle = low + index * half
            row = []
            for pole in profile.poles:
                offset = _sub(pole, self.origin)
                foot = _along(self.origin, self.axis, _dot(offset, self.axis))
                turned = self._around(pole, angle)
                row.append(_along(foot, _sub(turned, foot), 1.0 / weight))
            rows.append(tuple(row))
            weights.append(tuple(weight * w for w in inner))
        return {
            "u_degree": 2,
            "v_degree": profile.degree,
            "control_points": tuple(rows),
            "weights": tuple(weights),
            "u_knots": tuple(low + (high - low) * k / arcs for k in range(arcs + 1)),
            "u_multiplicities": (3, *([2] * (arcs - 1)), 3),
            "v_knots": profile.knots,
            "v_multiplicities": profile.multiplicities,
        }


def _turned(body: bytes, profile: Profile | None) -> Revolution | None:
    values = struct.unpack_from("<16d", body)
    scale, one, two = struct.unpack_from("<3d", body, 136)
    origin, u, v, w = values[:3], values[3:6], values[6:9], values[9:12]
    if (
        profile is None
        or not ext._finite((*values, scale))
        or (one, two) != (1.0, 1.0)
        or scale <= 0.0
        or math.dist(_cross(u, v), w) > 1e-9
        or abs(_dot(u, v)) > 1e-9
        or abs(math.hypot(*u) - 1.0) > 1e-9
        or abs(math.hypot(*v) - 1.0) > 1e-9
        or not 0.0 < (values[13] - values[12]) / scale <= 2.0 * math.pi * (1.0 + 1e-9)
    ):
        return None
    turn = (values[12] / scale, values[13] / scale)
    return Revolution(profile.with_short_spans(), origin, w, turn)


def _e5_revolutions(data) -> Iterator[Revolution | None]:
    records = e5_planar._record_index(data) or {}
    for record_class, payload in records.values():
        refs = e5_planar._references(payload)
        if (
            record_class == REVOLUTION_E5
            and refs is not None
            and len(refs[0]) == 1
            and len(payload) == refs[1] + _BODY
        ):
            yield _turned(payload[refs[1] :], ext._profile(records, refs[0][0]))


def _framed_revolutions(data) -> Iterator[Revolution | None]:
    for frames in ext._runs(data):
        run = ext._Run(data, frames)
        for index, (_token, record_class, _start, _end) in enumerate(frames):
            if record_class != _REVOLUTION:
                continue
            payload = run.payload(index)
            trimmed = run.follow(index, (ext._TRIMMED,))
            if trimmed is not None and len(payload) == trimmed[1] + _BODY:
                yield _turned(payload[trimmed[1] :], ext._framed_profile(run, trimmed[0]))


def read_stored_revolutions(data) -> tuple[Revolution, ...]:
    """The surfaces of revolution that the part stores, each one once."""
    found = (*_e5_revolutions(data), *_framed_revolutions(data))
    return tuple(dict.fromkeys(item for item in found if item is not None))
