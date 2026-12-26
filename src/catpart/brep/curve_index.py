"""Store curve index and coaxial seeds for exact-STEP seeding (dyn-04).

Builds, per part, an index of the decoded ``33 3X`` store curves
(:mod:`catpart.brep.curves`) plus the coaxial cylinder/cone seeds and
the ellipse/line edge matchers the exact-STEP face pass needs to turn
mesh face groups into ``CYLINDRICAL_SURFACE`` / ``CONICAL_SURFACE`` /
``PLANE`` claims (plan of 2026-12-06, Issue #83: maximize the
``decoded`` face share of the 925 closed ``dev`` parts).

Everything here is an INDEX of records the census walker already
accepts — it never re-judges whether a byte range is a curve.  The
per-record decode laws stay in :mod:`catpart.brep.curves`: a record
whose own decoder raises (malformed layout, direction law, ``b > 0``)
stays unindexed, and a ``33 32`` line is indexed only when both G2
laws hold (``p_rep_ok and length_ok``), the strictest consumer of the
measured-law flags so far.

Contract style follows :mod:`catpart.brep.exact_types`: frozen
dataclasses that validate in ``__post_init__`` and raise
:class:`ValueError`, so a consumer can trust any instance it holds;
stdlib-only imports (``tests/test_import_hygiene.py``).
"""

from __future__ import annotations

import dataclasses
import math

from catpart.brep import curves
from catpart.geometry import display
from catpart.geometry.errors import ExportError

__all__ = [
    "IndexedCircle",
    "IndexedConic",
    "IndexedLine",
    "CoaxialCylinderSeed",
    "CoaxialConeSeed",
    "StoreCurveIndex",
    "extract_store_curves",
    "infer_coaxial_pairs",
    "match_ellipse_for_edge",
    "match_line_for_edge",
]

#: Unit-vector tolerance shared with ``exact_types`` (``|n| - 1``).
UNIT_TOL = 1e-6

#: The oblique-intersection window of :func:`match_ellipse_for_edge`
#: (``|n . a|``): outside it the plane is tangent/parallel (no ellipse)
#: or perpendicular (a circle, not an ellipse).
ELLIPSE_DOT_FLOOR = 1e-3
ELLIPSE_DOT_CEIL_SLACK = 1e-6

#: Relative tolerance of the semi-axis law (f32-decoded axes against an
#: f64 fit radius; 0.1% sits well above f32 rounding and far below the
#: discrimination the edge pass needs).
ELLIPSE_REL_TOL = 1e-3

#: The seed semi-angle window: inside ``exact_types``' ``CONICAL_SURFACE``
#: contract (``0 < angle < pi/2``) with a 0.005 rad margin so every seed
#: validates under that contract without re-checking.
SEMI_ANGLE_FLOOR = 0.005
SEMI_ANGLE_CEIL = math.pi / 2.0 - 0.005

#: Default ``max_separation_mm`` of :func:`infer_coaxial_pairs` — the
#: rim-circle distance bound that keeps the pair search sub-quadratic
#: when the caller gives none.  Part-scale (the corpus envelope is
#: 100 m; callers with larger parts pass the bound explicitly).
DEFAULT_MAX_SEPARATION_MM = 5000.0

#: Rounding grids of the redundant-seed dedup keys (mm / rad): exact
#: for bit-identical pairs, best-effort for float noise between seeds
#: of the same surface found from different ring pairs.
_KEY_ORIGIN_GRID = 6
_KEY_DIR_GRID = 9
_KEY_ANGLE_GRID = 9


# ------------------------------------------------------------ validation


def _num(value, label: str) -> float:
    """A finite non-bool number, or :class:`ValueError`."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label}: expected a number, got {value!r}")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{label}: expected a finite number, got {value!r}")
    return value


def _vec3(value, label: str) -> tuple[float, float, float]:
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        raise ValueError(f"{label}: expected a 3-tuple, got {value!r}")
    vec = tuple(_num(c, f"{label}[{i}]") for i, c in enumerate(value))
    return (vec[0], vec[1], vec[2])


def _vec2(value, label: str) -> tuple[float, float]:
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValueError(f"{label}: expected a 2-tuple, got {value!r}")
    vec = tuple(_num(c, f"{label}[{i}]") for i, c in enumerate(value))
    return (vec[0], vec[1])


def _unit_vec3(value, label: str) -> tuple[float, float, float]:
    vec = _vec3(value, label)
    norm = math.sqrt(vec[0] * vec[0] + vec[1] * vec[1] + vec[2] * vec[2])
    if abs(norm - 1.0) > UNIT_TOL:
        raise ValueError(
            f"{label}: expected a unit vector (|norm-1| <= 1e-6), got {value!r}"
        )
    return vec


def _nonnegative(value, label: str) -> float:
    num = _num(value, label)
    if num < 0.0:
        raise ValueError(f"{label}: expected >= 0, got {value!r}")
    return num


def _positive(value, label: str) -> float:
    num = _num(value, label)
    if num <= 0.0:
        raise ValueError(f"{label}: expected > 0, got {value!r}")
    return num


def _offset_or_ident(value, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{label}: expected a non-negative int, got {value!r}")
    return value


# ------------------------------------------------------------ dataclasses


@dataclasses.dataclass(frozen=True)
class IndexedCircle:
    """An indexed ``33 37`` / ``33 33`` circle (radius sign folded).

    ``radius`` is ``abs(r)`` of the decoded record: ``33 33`` mid-ring
    radii are observed negative corpus-wide, and the index stores the
    magnitude so the coaxial pair search compares one law.  ``family``
    keeps the record family (``curves.FAMILY_CIRCLE`` /
    ``curves.FAMILY_MIDRING``) and ``offset``/``ident`` point back at
    the walked record.
    """

    center: tuple[float, float, float]
    radius: float
    family: int
    offset: int
    ident: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "center", _vec3(self.center, "center"))
        radius = _num(self.radius, "radius")
        radius = abs(radius)
        if radius <= 0.0:
            raise ValueError(f"radius: expected a non-zero magnitude, got {self.radius!r}")
        object.__setattr__(self, "radius", radius)
        if self.family not in (curves.FAMILY_CIRCLE, curves.FAMILY_MIDRING):
            raise ValueError(
                f"family: expected 33 37 or 33 33, got {self.family!r}"
            )
        _offset_or_ident(self.offset, "offset")
        _offset_or_ident(self.ident, "ident")


@dataclasses.dataclass(frozen=True)
class IndexedConic:
    """An indexed ``33 38`` conic (axis magnitudes folded).

    ``semi_a``/``semi_b`` are the decoded axes' magnitudes (``abs``);
    ``b > 0`` is already the decode law, ``a`` is folded for symmetry.
    """

    center: tuple[float, float, float]
    direction: tuple[float, float]
    semi_a: float
    semi_b: float
    offset: int
    ident: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "center", _vec3(self.center, "center"))
        object.__setattr__(self, "direction", _vec2(self.direction, "direction"))
        a = abs(_num(self.semi_a, "semi_a"))
        b = abs(_num(self.semi_b, "semi_b"))
        if a <= 0.0 or b <= 0.0:
            raise ValueError(
                f"semi_a/semi_b: expected non-zero magnitudes, got "
                f"({self.semi_a!r}, {self.semi_b!r})"
            )
        object.__setattr__(self, "semi_a", a)
        object.__setattr__(self, "semi_b", b)
        _offset_or_ident(self.offset, "offset")
        _offset_or_ident(self.ident, "ident")


@dataclasses.dataclass(frozen=True)
class IndexedLine:
    """An indexed ``33 32`` segment (both G2 laws verified).

    Constructed only from a walked record whose decode measured
    ``p_rep_ok and length_ok`` — the strict reading of the G2
    ``[P][Q][P]+|Q|`` block.  ``p0 = P``, ``p1 = P + Q`` (f64 sums of
    the f32 components) and ``length = |Q|`` recomputed, so the three
    fields agree with each other rather than with the stored f32
    length float.
    """

    p0: tuple[float, float, float]
    p1: tuple[float, float, float]
    length: float
    offset: int
    ident: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "p0", _vec3(self.p0, "p0"))
        object.__setattr__(self, "p1", _vec3(self.p1, "p1"))
        _nonnegative(self.length, "length")
        _offset_or_ident(self.offset, "offset")
        _offset_or_ident(self.ident, "ident")


@dataclasses.dataclass(frozen=True)
class CoaxialCylinderSeed:
    """A ``CYLINDRICAL_SURFACE`` candidate from two equal-radius circles.

    ``origin`` is ``circle_a``'s center and ``axis`` the unit vector
    ``circle_a.center -> circle_b.center``; ``radius`` is the (equal
    within the pair tolerance) circle radius.  A seed is a candidate,
    never a proof: nothing here binds the circles to one face.
    """

    origin: tuple[float, float, float]
    axis: tuple[float, float, float]
    radius: float
    circle_a: IndexedCircle
    circle_b: IndexedCircle

    def __post_init__(self) -> None:
        object.__setattr__(self, "origin", _vec3(self.origin, "origin"))
        object.__setattr__(self, "axis", _unit_vec3(self.axis, "axis"))
        _nonnegative(self.radius, "radius")
        if not isinstance(self.circle_a, IndexedCircle):
            raise ValueError(f"circle_a: expected IndexedCircle, got {self.circle_a!r}")
        if not isinstance(self.circle_b, IndexedCircle):
            raise ValueError(f"circle_b: expected IndexedCircle, got {self.circle_b!r}")


@dataclasses.dataclass(frozen=True)
class CoaxialConeSeed:
    """A ``CONICAL_SURFACE`` candidate from two different-radius circles.

    ``origin`` is the SMALLER circle's center, ``axis`` the unit vector
    oriented toward the larger radius, ``radius`` the smaller circle's
    radius and ``semi_angle = atan(|dr| / dist)`` — inside the
    ``CONICAL_SURFACE`` contract of :mod:`catpart.brep.exact_types`
    (``0.005 < angle < pi/2 - 0.005``), so a seed validates there
    without re-checking.
    """

    origin: tuple[float, float, float]
    axis: tuple[float, float, float]
    radius: float
    semi_angle: float
    circle_a: IndexedCircle
    circle_b: IndexedCircle

    def __post_init__(self) -> None:
        object.__setattr__(self, "origin", _vec3(self.origin, "origin"))
        object.__setattr__(self, "axis", _unit_vec3(self.axis, "axis"))
        _nonnegative(self.radius, "radius")
        angle = _num(self.semi_angle, "semi_angle")
        if not SEMI_ANGLE_FLOOR < angle < SEMI_ANGLE_CEIL:
            raise ValueError(
                f"semi_angle: expected {SEMI_ANGLE_FLOOR} < angle < "
                f"{SEMI_ANGLE_CEIL} (the CONICAL_SURFACE contract with a "
                f"0.005 rad margin), got {self.semi_angle!r}"
            )
        if not isinstance(self.circle_a, IndexedCircle):
            raise ValueError(f"circle_a: expected IndexedCircle, got {self.circle_a!r}")
        if not isinstance(self.circle_b, IndexedCircle):
            raise ValueError(f"circle_b: expected IndexedCircle, got {self.circle_b!r}")


@dataclasses.dataclass(frozen=True)
class StoreCurveIndex:
    """The decoded store curves of one part, deduped by record offset."""

    circles: tuple[IndexedCircle, ...]
    conics: tuple[IndexedConic, ...]
    lines: tuple[IndexedLine, ...]
    spans_scanned: int

    def __post_init__(self) -> None:
        for name in ("circles", "conics", "lines"):
            value = getattr(self, name)
            if not isinstance(value, tuple):
                object.__setattr__(self, name, tuple(value))
        _offset_or_ident(self.spans_scanned, "spans_scanned")


# --------------------------------------------------------------- extract


def _store_spans(data) -> list[tuple[int, int]]:
    """The container-probing law's store bodies, in byte order.

    The same located regions the display walk reads
    (``catpart.geometry.display._located_store_regions``); a locator
    failure contributes no span and the caller falls back to the whole
    buffer.
    """
    try:
        regions = display._located_store_regions(data)
    except Exception:  # noqa: BLE001 - a failed probe contributes nothing
        return []
    return sorted((int(lo), int(hi)) for lo, hi in regions)


def _index_records(records, data) -> tuple[
    tuple[IndexedCircle, ...], tuple[IndexedConic, ...], tuple[IndexedLine, ...]
]:
    """Decode walked records into index entries, deduped by ``(family, offset)``.

    A record whose own decode law raises (:class:`ExportError`) or that
    fails its index invariant (:class:`ValueError`) stays unindexed —
    the index is a census of the records the decoders accept, never a
    second judge.  First occurrence wins, in record order (spans are
    scanned in byte order, so the result is deterministic).
    """
    circles: dict[tuple[int, int], IndexedCircle] = {}
    conics: dict[tuple[int, int], IndexedConic] = {}
    lines: dict[tuple[int, int], IndexedLine] = {}
    for rec in records:
        key = (rec.family, rec.offset)
        try:
            if rec.family == curves.FAMILY_CIRCLE:
                arc = curves.decode_circle(rec)
                circles.setdefault(
                    key,
                    IndexedCircle(
                        arc.center, arc.radius, rec.family, rec.offset, rec.ident
                    ),
                )
            elif rec.family == curves.FAMILY_MIDRING:
                arc = curves.decode_midring(rec)
                circles.setdefault(
                    key,
                    IndexedCircle(
                        arc.center, arc.radius, rec.family, rec.offset, rec.ident
                    ),
                )
            elif rec.family == curves.FAMILY_CONIC:
                arc = curves.decode_conic(rec)
                conics.setdefault(
                    key,
                    IndexedConic(
                        arc.center,
                        arc.direction,
                        arc.semi_a,
                        arc.semi_b,
                        rec.offset,
                        rec.ident,
                    ),
                )
            elif rec.family == curves.FAMILY_LINE:
                seg = curves.decode_line(rec, data)
                if not (seg.p_rep_ok and seg.length_ok):
                    continue
                f = seg.floats
                px, py, pz = f[0], f[1], f[2]
                qx, qy, qz = f[3], f[4], f[5]
                lines.setdefault(
                    key,
                    IndexedLine(
                        (px, py, pz),
                        (px + qx, py + qy, pz + qz),
                        math.sqrt(qx * qx + qy * qy + qz * qz),
                        rec.offset,
                        rec.ident,
                    ),
                )
        except (ExportError, ValueError):
            continue
    return tuple(circles.values()), tuple(conics.values()), tuple(lines.values())


def _bbox_points(item) -> tuple[tuple[float, float, float], ...]:
    """The anchor points an item is placed by in the AABB filter."""
    if isinstance(item, IndexedCircle) or isinstance(item, IndexedConic):
        return (item.center,)
    if isinstance(item, IndexedLine):
        return (item.p0, item.p1)
    raise ValueError(f"expected an indexed curve, got {item!r}")


def _in_bbox(point: tuple[float, float, float], bbox, pad: float) -> bool:
    (x0, y0, z0), (x1, y1, z1) = bbox
    return (
        x0 - pad <= point[0] <= x1 + pad
        and y0 - pad <= point[1] <= y1 + pad
        and z0 - pad <= point[2] <= z1 + pad
    )


def extract_store_curves(
    data,
    *,
    bbox: tuple[tuple[float, float, float], tuple[float, float, float]] | None = None,
    pad_mm: float | None = None,
) -> StoreCurveIndex:
    """Index the ``33 3X`` curve records of a part's nested stores.

    The located store bodies (the container-probing law of
    :mod:`catpart.geometry.display`) are scanned in byte order with
    :func:`catpart.brep.curves.iter_curve_records`; only when NO located
    span produces a record does the walk fall back to the whole buffer
    (parts whose stores sit outside the probing law still index their
    curves, marked by ``spans_scanned == 1``).  Records decode through
    the shared per-family decoders and dedupe by ``(family, offset)``.

    ``bbox`` — the part's AABB as ``(min_corner, max_corner)`` — filters
    the index to curves whose anchor points (the center, or either line
    endpoint) fall inside the box grown by ``pad_mm``; the default pad
    is ``max(1.0, 0.05 * bbox diagonal)``.  ``None`` disables filtering.
    """
    for i, corner in enumerate(bbox or ()):
        _vec3(corner, f"bbox[{i}]")
    if pad_mm is not None:
        _nonnegative(pad_mm, "pad_mm")

    spans = _store_spans(data)
    records: list[curves.CurveRecord] = []
    productive = False
    for lo, hi in spans:
        recs = curves.iter_curve_records(data, lo, hi)
        if recs:
            productive = True
        records.extend(recs)
    if not productive:
        records = list(curves.iter_curve_records(data, 0, len(data)))
        spans_scanned = 1
    else:
        spans_scanned = len(spans)

    circles, conics, lines = _index_records(records, data)
    if bbox is not None:
        pad = pad_mm if pad_mm is not None else _default_pad_mm(bbox)
        circles = tuple(c for c in circles if _kept(c, bbox, pad))
        conics = tuple(c for c in conics if _kept(c, bbox, pad))
        lines = tuple(c for c in lines if _kept(c, bbox, pad))
    return StoreCurveIndex(
        circles=circles, conics=conics, lines=lines, spans_scanned=spans_scanned
    )


def _default_pad_mm(bbox) -> float:
    (x0, y0, z0), (x1, y1, z1) = bbox
    diag = math.sqrt(
        (x1 - x0) ** 2 + (y1 - y0) ** 2 + (z1 - z0) ** 2
    )
    return max(1.0, 0.05 * diag)


def _kept(item, bbox, pad: float) -> bool:
    return any(_in_bbox(p, bbox, pad) for p in _bbox_points(item))


# ------------------------------------------------------------ coaxial pairs


def _canonical_line_key(
    origin: tuple[float, float, float], axis: tuple[float, float, float]
) -> tuple[float, float, float, float, float, float]:
    """The sign-canonical axis line of a seed: closest point to the
    world origin plus the sign-folded unit direction.  Two seeds of the
    same surface (same axis line, found from different ring pairs)
    project onto the same key."""
    ax = axis
    ox = origin
    if (ax[0], ax[1], ax[2]) < (-ax[0], -ax[1], -ax[2]):
        ax = (-ax[0], -ax[1], -ax[2])
        ox = (-ox[0], -ox[1], -ox[2])
    t = ox[0] * ax[0] + ox[1] * ax[1] + ox[2] * ax[2]
    return (
        round(ox[0] - t * ax[0], _KEY_ORIGIN_GRID),
        round(ox[1] - t * ax[1], _KEY_ORIGIN_GRID),
        round(ox[2] - t * ax[2], _KEY_ORIGIN_GRID),
        round(ax[0], _KEY_DIR_GRID),
        round(ax[1], _KEY_DIR_GRID),
        round(ax[2], _KEY_DIR_GRID),
    )


def _cell_key(center, cell: float) -> tuple[int, int, int]:
    return (
        math.floor(center[0] / cell),
        math.floor(center[1] / cell),
        math.floor(center[2] / cell),
    )


_NEIGHBOR_DELTAS = tuple(
    (dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
)


def infer_coaxial_pairs(
    circles,
    *,
    radius_tol_mm: float = 1e-3,
    min_separation_mm: float = 1e-3,
    max_separation_mm: float | None = None,
    max_seeds: int = 256,
) -> tuple[tuple[CoaxialCylinderSeed, ...], tuple[CoaxialConeSeed, ...]]:
    """Infer cylinder/cone seeds from pairs of indexed circles.

    Two circles emit a CYLINDER seed when their radii match within
    ``radius_tol_mm`` and their centers are ``min_separation_mm`` ..
    ``max_separation_mm`` apart — the seed axis is the center line,
    normalized.  Two circles of different radii emit a CONE seed when
    ``atan(|dr| / dist)`` lands in the seed semi-angle window; the
    origin is the smaller circle's center and the axis points toward
    the larger radius.

    Pair comparisons are bounded by a spatial hash on the circle
    centers (cell size ``= max_separation_mm``, default
    :data:`DEFAULT_MAX_SEPARATION_MM`), so large tables stay fast;
    redundant seeds — the same axis line, radius and semi-angle found
    from different ring pairs of one surface — dedupe through the
    canonical line key.  Emission order is deterministic (circles in
    index order, neighbor cells in a fixed order); ``max_seeds`` caps
    the TOTAL across both families, cylinders first.
    """
    circles = tuple(circles)
    for c in circles:
        if not isinstance(c, IndexedCircle):
            raise ValueError(f"expected IndexedCircle entries, got {c!r}")
    _positive(radius_tol_mm, "radius_tol_mm")
    _nonnegative(min_separation_mm, "min_separation_mm")
    if max_separation_mm is not None:
        _positive(max_separation_mm, "max_separation_mm")
    if isinstance(max_seeds, bool) or not isinstance(max_seeds, int) or max_seeds < 0:
        raise ValueError(f"max_seeds: expected a non-negative int, got {max_seeds!r}")
    sep_max = (
        DEFAULT_MAX_SEPARATION_MM if max_separation_mm is None else max_separation_mm
    )
    min_sq = min_separation_mm * min_separation_mm
    max_sq = sep_max * sep_max

    grid: dict[tuple[int, int, int], list[int]] = {}
    for idx, c in enumerate(circles):
        grid.setdefault(_cell_key(c.center, sep_max), []).append(idx)

    cyl_seeds: list[CoaxialCylinderSeed] = []
    cone_seeds: list[CoaxialConeSeed] = []
    seen_cyl: set[tuple] = set()
    seen_cone: set[tuple] = set()
    done = False
    for i, a in enumerate(circles):
        if len(cyl_seeds) + len(cone_seeds) >= max_seeds:
            break
        base = _cell_key(a.center, sep_max)
        for dx, dy, dz in _NEIGHBOR_DELTAS:
            bucket = grid.get((base[0] + dx, base[1] + dy, base[2] + dz))
            if not bucket:
                continue
            for j in bucket:
                if j <= i:
                    continue
                b = circles[j]
                vx = b.center[0] - a.center[0]
                vy = b.center[1] - a.center[1]
                vz = b.center[2] - a.center[2]
                d_sq = vx * vx + vy * vy + vz * vz
                if d_sq < min_sq or d_sq > max_sq or d_sq == 0.0:
                    continue
                d = math.sqrt(d_sq)
                dr = abs(a.radius - b.radius)
                if dr <= radius_tol_mm:
                    key = (*_canonical_line_key(a.center, (vx / d, vy / d, vz / d)),
                           round(a.radius, _KEY_ORIGIN_GRID))
                    if key not in seen_cyl:
                        seen_cyl.add(key)
                        cyl_seeds.append(
                            CoaxialCylinderSeed(
                                a.center, (vx / d, vy / d, vz / d), a.radius, a, b
                            )
                        )
                else:
                    semi = math.atan(dr / d)
                    if SEMI_ANGLE_FLOOR < semi < SEMI_ANGLE_CEIL:
                        small, big = (a, b) if a.radius < b.radius else (b, a)
                        sx = big.center[0] - small.center[0]
                        sy = big.center[1] - small.center[1]
                        sz = big.center[2] - small.center[2]
                        sdist = math.sqrt(sx * sx + sy * sy + sz * sz)
                        axis = (sx / sdist, sy / sdist, sz / sdist)
                        key = (
                            *_canonical_line_key(small.center, axis),
                            round(small.radius, _KEY_ORIGIN_GRID),
                            round(semi, _KEY_ANGLE_GRID),
                        )
                        if key not in seen_cone:
                            seen_cone.add(key)
                            cone_seeds.append(
                                CoaxialConeSeed(
                                    small.center, axis, small.radius, semi, small, big
                                )
                            )
                if len(cyl_seeds) + len(cone_seeds) >= max_seeds:
                    done = True
                    break
            if done:
                break
    return tuple(cyl_seeds), tuple(cone_seeds)


# ------------------------------------------------------------- edge match


def _point_axis_distance(
    point: tuple[float, float, float],
    origin: tuple[float, float, float],
    axis: tuple[float, float, float],
) -> float:
    """Distance from ``point`` to the infinite axis line."""
    wx = point[0] - origin[0]
    wy = point[1] - origin[1]
    wz = point[2] - origin[2]
    t = wx * axis[0] + wy * axis[1] + wz * axis[2]
    px = wx - t * axis[0]
    py = wy - t * axis[1]
    pz = wz - t * axis[2]
    return math.sqrt(px * px + py * py + pz * pz)


def _point_segment_distance(seg: IndexedLine, point) -> float:
    """Distance from ``point`` to the stored segment (ends included)."""
    if seg.length <= 0.0:
        return math.dist(point, seg.p0)
    ux = (seg.p1[0] - seg.p0[0]) / seg.length
    uy = (seg.p1[1] - seg.p0[1]) / seg.length
    uz = (seg.p1[2] - seg.p0[2]) / seg.length
    wx = point[0] - seg.p0[0]
    wy = point[1] - seg.p0[1]
    wz = point[2] - seg.p0[2]
    s = wx * ux + wy * uy + wz * uz
    s = min(max(s, 0.0), seg.length)
    return math.dist(
        (seg.p0[0] + ux * s, seg.p0[1] + uy * s, seg.p0[2] + uz * s), point
    )


def match_ellipse_for_edge(
    conics,
    plane_normal,
    cyl_axis,
    cyl_origin,
    cyl_radius: float,
    *,
    tol_mm: float = 1e-2,
) -> IndexedConic | None:
    """The indexed conic of an oblique ``PLANE x CYLINDER`` edge, or ``None``.

    A plane with normal ``n`` cutting a cylinder of radius ``R`` and
    axis ``a`` yields an ellipse with semi-axes ``R`` and
    ``R / |n . a|`` — but only for the oblique window
    ``1e-3 < |n . a| < 1 - 1e-6`` (tangent/parallel planes give no
    ellipse, perpendicular ones give a circle).  A conic matches when
    its smaller semi-axis closes on ``R``, its larger closes on
    ``R / |n . a|`` (relative tolerance :data:`ELLIPSE_REL_TOL`) and its
    center sits within ``tol_mm`` of the cylinder axis.  First match in
    index order wins.
    """
    n = _unit_vec3(plane_normal, "plane_normal")
    a = _unit_vec3(cyl_axis, "cyl_axis")
    _vec3(cyl_origin, "cyl_origin")
    radius = _positive(cyl_radius, "cyl_radius")
    _nonnegative(tol_mm, "tol_mm")
    dot = n[0] * a[0] + n[1] * a[1] + n[2] * a[2]
    if not (ELLIPSE_DOT_FLOOR < abs(dot) < 1.0 - ELLIPSE_DOT_CEIL_SLACK):
        return None
    minor_target = radius
    major_target = radius / abs(dot)
    for conic in conics:
        if not isinstance(conic, IndexedConic):
            raise ValueError(f"expected IndexedConic entries, got {conic!r}")
        low = min(conic.semi_a, conic.semi_b)
        high = max(conic.semi_a, conic.semi_b)
        if not math.isclose(low, minor_target, rel_tol=ELLIPSE_REL_TOL, abs_tol=1e-6):
            continue
        if not math.isclose(high, major_target, rel_tol=ELLIPSE_REL_TOL, abs_tol=1e-6):
            continue
        if _point_axis_distance(conic.center, cyl_origin, a) > tol_mm:
            continue
        return conic
    return None


def match_line_for_edge(
    lines,
    p0,
    p1,
    *,
    tol_mm: float = 2e-3,
) -> IndexedLine | None:
    """The indexed ``33 32`` segment of a straight edge, or ``None``.

    A stored segment matches when BOTH edge endpoints lie within
    ``tol_mm`` of it: that covers the two endpoint orders and the
    longer collinear segment covering ``[p0, p1]`` alike (an endpoint
    match is the both-at-the-ends case of the same distance law).
    Zero-length stored segments match only degenerate edges.  First
    match in index order wins.
    """
    start = _vec3(p0, "p0")
    end = _vec3(p1, "p1")
    _nonnegative(tol_mm, "tol_mm")
    for seg in lines:
        if not isinstance(seg, IndexedLine):
            raise ValueError(f"expected IndexedLine entries, got {seg!r}")
        if _point_segment_distance(seg, start) <= tol_mm and (
            _point_segment_distance(seg, end) <= tol_mm
        ):
            return seg
    return None
