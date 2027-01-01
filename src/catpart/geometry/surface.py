"""Exact ``a5 03 34`` B-spline surfaces: decode, evaluate, tessellate.

This is the shipped half of ``docs/evidence/2026-11-19-surface-head.md``
(the payload grammar) joined to
``docs/evidence/2026-11-19-surface-tessellation.md`` (the mesh) and
``docs/evidence/2026-11-19-join-order-probe.md`` (the second subtype).

Three head grammars share the marker.  The **two-lane** record (subtype 0)
is a self-delimiting degree-5, C2, non-rational tensor-product B-spline:
each lane block names ``n`` distinct knots, the pole net is exactly
``3*n_u`` by ``3*n_v`` triples, and the only constant
``(degree, interior multiplicity)`` pair that maps a lane of ``n`` knots
to ``3*n`` poles is ``(5, 3)``.  The **patch** record (subtype 4) carries
the u lane without a mode field, then the v direction's own degree and
lane.  Its grid is ``3*n_u`` by ``(degree_v + 1) + 3*(n_v - 2)``, and a
closing middle byte selects a 32-byte rational layout (coordinates then
weights) or the 24-byte non-rational one.  Both grammars close on the
measured 152/154-byte tail; the grid is predicted, never searched for.

The **compact** record (``docs/evidence/2026-11-21-surface-compact-head.md``)
is recognised before the ``+8`` byte is read, because it has no subtype
field: each lane stores its degree, knot count and either implicit clamped
multiplicities or an explicit multiplicity vector, so its pole net is
``sum(mult_u) - degree_u - 1`` by ``sum(mult_v) - degree_v - 1``.  Its tail
is not a closure law (141..3597 bytes measured); the grid is still
predicted by the head and validated by the net, never by a tail size.
This grammar's knots are not chord-length, so it is also the only branch
that does not apply the chord-length band.

The **E5** record (``docs/evidence/2026-11-22-e5-class-table.md``) is the
``e5 0d`` bulk dialect's class ``0x00e7``: the compact grammar's pole law
with u32 fields, a two-value pole marker (plain ``00 00``, rational
``01 00`` whose weights follow the coordinate net in the same v-major
order), and a v-major pole net (pole ``(i, j)`` at ``grid + 24*(j*poles_u
+ i)``).  It runs after the ``a5 03 34`` frames under the same battery and
folds into the mesh only when at least one of its surfaces tessellated
(the no-regret law: with nothing tessellated every pre-E5 output is
unchanged).

The tessellator subdivides each knot span by a bounded adaptive tensor
grid: cells whose centre departs from the bilinear cell by more than
``1e-3`` of the pole-net bounding-box diagonal refine that span (never
the whole patch), up to a fixed per-span and total sample budget.  A
tensor grid has no T-junctions, so every patch is a manifold sheet with
boundary by construction.  Patches are concatenated into one mesh with
disjoint index spaces — no topology join is attempted between records.

The evaluable test is the probe's measured battery: exact corner poles,
finite samples on a 21x21 lattice, containment in the pole hull, no
normal fold, model scale and a chord-length-coherent knot span.  A
surface that fails is not tessellated and is counted, never exported.
"""

from __future__ import annotations

import bisect
import dataclasses
import itertools
import math
import re
import struct

from catpart.geometry import grid, mesh, store

#: Marker that seeds the surface scan (A family, flag 0x03, class 0x34).
SURFACE_MARKER = b"\xa5\x03\x34"
#: Class byte of the consolidated freeform surface record.
SURFACE_CLASS = 0x34
#: The two decoded payload subtypes: the two-lane surface and the patch.
SUBTYPE_TWO_LANE = 0
SUBTYPE_PATCH = 4
#: Grammar discriminator of the compact head.  It is not a stored byte: this
#: grammar has no subtype field, and is recognised by its own lane tokens.
SUBTYPE_COMPACT = 2
#: Compact lane markers: implicit clamped multiplicities, explicit vector.
COMPACT_KNOTS_IMPLICIT = 0x0C
COMPACT_KNOTS_EXPLICIT = 0x04
#: Bytes that open the compact pole net (measured 0x01 and 0x05).
COMPACT_POLE_MARKERS = (0x01, 0x05)
#: Compact lane limits (measured degrees 1..5, knot counts 2..16).
MAX_COMPACT_DEGREE = 15
MAX_COMPACT_KNOTS = 64
#: Record tag at the head of each lane block and at the second lane.
HEAD_TAG = 5
#: Second-lane tag byte after the u lane.
LANE_TAG = 1
#: Closing bytes after the v lane (two-lane) and the measured middle flags.
CLOSING = b"\x01\x00\x00"
CLOSING_RATIONAL = 0x01
#: A lane length is a distinct-knot count: small, and never zero.
MIN_LANE = 2
MAX_LANE = 256
#: The two measured surface payload tails (the bulk probe's closure law).
SURFACE_TAILS = (152, 154)

#: Degree and interior multiplicity of the two-lane grammar (both
#: directions) and of the patch grammar's u direction.
DEGREE = 5
MULTIPLICITY = 3
#: Largest v degree a patch head may declare (corpus range: 1..5).
MAX_PATCH_DEGREE = 16

#: The E5 bulk dialect's exact-surface record class (the ``e5 0d`` stream's
#: ``class:u16le`` value; docs/evidence/2026-11-22-e5-class-table.md).
E5_SURFACE_CLASS = 0x00E7
#: Payload tag that opens an E5 surface record: one u32 header per lane.
E5_SURFACE_TAG = 0x80
#: The two measured pole-net markers: non-rational, and coordinates then
#: weights (rational).  The rational tail satisfies
#: ``tail - 8 * poles == 148`` and the non-rational tail is ``148`` on the
#: population, so the marker is what selects the 32-byte layout — the same
#: coordinates-then-weights convention the patch grammar's closing byte uses.
E5_POLE_MARKER_PLAIN = b"\x00\x00"
E5_POLE_MARKER_RATIONAL = b"\x01\x00"
E5_POLE_MARKERS = (E5_POLE_MARKER_PLAIN, E5_POLE_MARKER_RATIONAL)
#: Measured E5 lane limits (degrees 1..15, knot counts 2..256).
E5_MAX_DEGREE = 15
E5_MAX_KNOTS = 256

#: Header of a framed class-``0x34`` record at any token width.  ``a5 03 34``
#: is ``SURFACE_MARKER``; the others are read for exact surfaces only.
_WIDE_SURFACE_HEADER = re.compile(rb"[\xa5-\xa8][\x03\x13\x83]\x34", re.DOTALL)
#: What the packed payload leaves after its net: 141 bytes on 99.8 % of the
#: Dev records and 142 or 143 on the rest (dyn-903).
PACKED_TAILS = (141, 142, 143)
#: The packed pole markers, plain and rational: 0 and 1 as packed integers.
PACKED_POLE_MARKERS = (0x01, 0x05)

#: Plausible model coordinate magnitude (mm): the bulk probe's upper band.
#: There is no lower floor — a pole may legitimately sit at 0 or 1e-16.
NET_CEIL = 1e6
#: A coordinate outside a 100 m envelope is not a two-lane part coordinate.
#: A patch is admitted to a 1 km envelope: the merged-allocation frames the
#: surface-head note measured sit at ~993 m and are still refused by the
#: chord-length and fold checks, while a coherent 211 m patch is real.
MODEL_SCALE_TWO_LANE = 1e5
MODEL_SCALE_PATCH = 1e6
#: ``u knot span / pole-polygon arc length`` band for a chord-length lane.
ARC_RATIO_BAND = (0.5, 2.0)
#: Parameter-lattice steps used by the evaluable battery.
NORMAL_STEPS = 20
#: Corner-pole residual bound, relative to the pole-net diagonal.
CORNER_TOL = 1e-9

#: Maximum chord error as a fraction of the pole-net bbox diagonal.
TOLERANCE_FRACTION = 1e-3
#: Cells per span before the first refinement round.
INITIAL_STEPS = 2
#: Hard per-span subdivision cap (2**MAX_REFINEMENTS cells at most).
MAX_STEPS = 16
#: Refinement rounds before the budget stops the loop.
MAX_ROUNDS = 8
#: Total parameter samples per patch (vertices, not triangles).
MAX_GRID_POINTS = 65_536
#: A triangle whose area is below this fraction of diagonal^2 is degenerate.
DEGENERATE_AREA_FRACTION = 1e-12


@dataclasses.dataclass(frozen=True)
class SurfaceHead:
    """The decoded head of one surface payload; ``grid`` is predicted.

    ``degree_v`` is the patch grammar's stored v degree and 5 for the
    two-lane grammar; ``rational`` selects the 32-byte coordinate-then-
    weights layout.  The two stored grammars are clamped with interior
    multiplicity 3, so ``poles = (degree + 1) + 3*(n - 2)`` per direction.
    The compact grammar stores its multiplicities: ``mult_u``/``mult_v``
    are then non-empty and ``poles = sum(mult) - degree - 1``.
    """

    start: int
    end: int
    n_u: int
    n_v: int
    knots_u: tuple[float, ...]
    knots_v: tuple[float, ...]
    mode_u: int
    mode_v: int
    grid: int
    subtype: int = SUBTYPE_TWO_LANE
    degree_u: int = DEGREE
    degree_v: int = DEGREE
    rational: bool = False
    mult_u: tuple[int, ...] = ()
    mult_v: tuple[int, ...] = ()

    @property
    def head_bytes(self) -> int:
        return self.grid - self.start

    @property
    def poles_u(self) -> int:
        if self.subtype == SUBTYPE_COMPACT:
            return sum(self.mult_u) - self.degree_u - 1
        return (self.degree_u + 1) + MULTIPLICITY * (self.n_u - 2)

    @property
    def poles_v(self) -> int:
        if self.subtype == SUBTYPE_COMPACT:
            return sum(self.mult_v) - self.degree_v - 1
        return (self.degree_v + 1) + MULTIPLICITY * (self.n_v - 2)

    @property
    def points(self) -> int:
        return self.poles_u * self.poles_v

    @property
    def bytes_per_pole(self) -> int:
        return 32 if self.rational else 24

    @property
    def net_bytes(self) -> int:
        return self.bytes_per_pole * self.points

    @property
    def tail(self) -> int:
        return self.end - (self.grid + self.net_bytes)

    @property
    def scale_limit(self) -> float:
        if self.subtype == SUBTYPE_TWO_LANE:
            return MODEL_SCALE_TWO_LANE
        return MODEL_SCALE_PATCH

    @property
    def knots(self) -> tuple[tuple[float, ...], tuple[float, ...]]:
        if self.subtype == SUBTYPE_COMPACT:
            return (
                compact_knot_vector(self.knots_u, self.mult_u),
                compact_knot_vector(self.knots_v, self.mult_v),
            )
        return (
            knot_vector(self.knots_u, self.degree_u),
            knot_vector(self.knots_v, self.degree_v),
        )

    @property
    def lanes_monotone(self) -> bool:
        return _strictly_increasing(self.knots_u) and _strictly_increasing(self.knots_v)


@dataclasses.dataclass(frozen=True)
class SurfaceAssessment:
    """The evaluable battery's measurements for one decoded surface.

    ``arc_applicable`` is false only on the compact grammar, whose knots are
    not chord-length (measured median ratio 3.14, 25.4 % inside the band):
    there the corner residual, hull, folds, finiteness and scale remain the
    grid-integrity gates and the band is not a coherency law.
    """

    corner_residual: float
    finite: bool
    hull_violations: int
    folds: int
    arc_ratio: float
    bbox: tuple[float, float, float, float, float, float]
    scale_ok: bool = True
    arc_applicable: bool = True

    @property
    def plausible_scale(self) -> bool:
        return self.scale_ok

    @property
    def arc_coherent(self) -> bool:
        low, high = ARC_RATIO_BAND
        return low <= self.arc_ratio <= high

    @property
    def arc_ok(self) -> bool:
        return self.arc_coherent or not self.arc_applicable

    @property
    def evaluable(self) -> bool:
        return (
            self.corner_residual <= CORNER_TOL
            and self.finite
            and self.hull_violations == 0
            and self.folds == 0
            and self.plausible_scale
            and self.arc_ok
        )


@dataclasses.dataclass(frozen=True)
class TessellatedPatch:
    """One surface's triangle sheet (indices are patch-local)."""

    vertices: tuple[tuple[float, float, float], ...]
    triangles: tuple[tuple[int, int, int], ...]
    degenerate: int
    tolerance: float
    grid_points: int
    manifold: bool
    oriented: bool


@dataclasses.dataclass(frozen=True)
class SurfaceScan:
    """One part's surface census plus the merged tessellation.

    The ``e5_*`` fields are the E5 dialect's own census (class ``0x00e7``
    records of the ``e5 0d`` stream).  They fold into the totals and the
    mesh only when at least one E5 surface tessellated — otherwise the
    E5 records are invisible to the route decision and every pre-E5
    output is unchanged (the no-regret law of
    ``docs/evidence/2026-11-22-e5-class-table.md``).
    """

    block: int | None
    candidates: int
    decoded: int
    evaluable: int
    tessellated: int
    refused: int
    manifold_patches: int
    vertices: tuple[tuple[float, float, float], ...]
    triangles: tuple[tuple[int, int, int], ...]
    degenerate: int
    tolerances: tuple[float, ...]
    points: int
    e5_candidates: int = 0
    e5_decoded: int = 0
    e5_evaluable: int = 0
    e5_tessellated: int = 0
    e5_refused: int = 0
    #: Degenerate tessellation triangles filtered, not exported — the
    #: member-filter law of ``docs/evidence/2026-11-22-e5-class-table.md``:
    #: a collapsed pole row/edge evaluates to zero-area cells that the
    #: tensor grid drops; the skips are named here and on the
    #: ``surface-members-filtered`` warning and never count as degenerate
    #: (the L2 gate's ``degenerate_triangle_count`` stays 0).
    degenerate_filtered: int = 0
    #: Tessellated surfaces shown over the FULL parametric knot domain
    #: (the 2026-11-29 phase-4 audit's B-spline debt: the export "puede
    #: mostrar superficie de más; ningún cheque lo detecta").  The record
    #: tail (152/154 B two-lane and patch, 141..3597 B compact,
    #: 142..152 B E5) is measured but not interpreted and may carry
    #: trim/display data the decode never applies
    #: (docs/evidence/2026-11-21-surface-compact-head.md,
    #: docs/evidence/2026-11-22-e5-class-table.md section 7), and no trim
    #: grammar is documented anywhere, so every shown surface is the
    #: untrimmed one.  The check's signal is the decoded head's own byte
    #: evidence: a non-empty record tail on a tessellated surface.  A
    #: zero-tail compact record decodes (the tail is not a closure law
    #: there) and is the committed synthetic negative.
    untrimmed_domain: int = 0
    #: Sum of the uninterpreted tail bytes over the counted surfaces.
    untrimmed_tail_bytes: int = 0

    @property
    def has_mesh(self) -> bool:
        return bool(self.triangles)


def _u8(data, off: int) -> int:
    return data[off]


def _u32le(data, off: int) -> int:
    return struct.unpack_from("<I", data, off)[0]


def _f64le(data, off: int) -> float:
    return struct.unpack_from("<d", data, off)[0]


def _strictly_increasing(values) -> bool:
    return all(a < b for a, b in itertools.pairwise(values))


def _parse_frame(data, pos: int, hi: int):
    """``(payload, end, class)`` of an A-family frame at ``pos``, or ``None``."""
    if pos < 0 or pos + 8 > hi:
        return None
    family = data[pos]
    if not 0xA5 <= family <= 0xA8:
        return None
    if data[pos + 1] not in (0x03, 0x13, 0x83):
        return None
    width = family - 0xA4
    payload = pos + 7 + width
    length = int.from_bytes(data[pos + 3 : pos + 7], "little")
    end = payload + length
    if payload > hi or end > hi:
        return None
    return payload, end, data[pos + 2]


def _surface_block(data) -> tuple[int, int] | None:
    """The first ``CATPrtCont`` block's ``(start, region_end)``."""
    blocks = store.valid_blocks(data)
    outer = int.from_bytes(data[8:12], "big") if len(data) >= 12 else 0
    for blk, name in blocks:
        if name == "CATPrtCont":
            return blk, store.probe_region(data, blk, blocks, outer)
    return None


def candidate_frames(data) -> list[tuple[int, int, int]]:
    """Every marker-class ``a5 03 34`` frame ``(start, payload, end)``."""
    region = _surface_block(data)
    if region is None:
        return []
    lo, hi = region
    out: list[tuple[int, int, int]] = []
    pos = lo
    while True:
        hit = data.find(SURFACE_MARKER, pos, hi)
        if hit < 0 or hit + 8 > hi:
            return out
        pos = hit + 1
        record = _parse_frame(data, hit, hi)
        if record is None or record[2] != SURFACE_CLASS:
            continue
        out.append((hit, record[0], record[1]))


def _parse_compact_lane(data, pos: int, end: int):
    """One compact lane block at ``pos``; ``(degree, n, knots, mult, next)``.

    ``None`` when the three head bytes are not a lane block or the lane does
    not close.  The first two bytes are ``(degree << 2) | 1`` and
    ``(knot_count << 2) | 1``; the third is the lane's own marker: ``0x0c``
    for implicit clamped multiplicities, ``0x04`` for an explicit vector of
    ``(mult << 2) | 1`` bytes after the knots.
    """
    if pos + 3 > end:
        return None
    token_degree = _u8(data, pos)
    token_count = _u8(data, pos + 1)
    marker = _u8(data, pos + 2)
    if marker not in (COMPACT_KNOTS_IMPLICIT, COMPACT_KNOTS_EXPLICIT):
        return None
    if token_degree & 3 != 1 or token_count & 3 != 1:
        return None
    degree = token_degree >> 2
    n = token_count >> 2
    if not 1 <= degree <= MAX_COMPACT_DEGREE:
        return None
    if not MIN_LANE <= n <= MAX_COMPACT_KNOTS:
        return None
    lane = pos + 3
    if lane + 8 * n > end:
        return None
    knots = tuple(_f64le(data, lane + 8 * i) for i in range(n))
    if not _strictly_increasing(knots):
        return None
    nxt = lane + 8 * n
    if marker == COMPACT_KNOTS_EXPLICIT:
        if nxt + n > end:
            return None
        tokens = data[nxt : nxt + n]
        if any(token & 3 != 1 for token in tokens):
            return None
        mult = tuple(token >> 2 for token in tokens)
        if any(count < 1 for count in mult):
            return None
        nxt += n
    else:
        mult = (degree + 1,) + (1,) * (n - 2) + (degree + 1,)
    if sum(mult) - degree - 1 < 2:
        return None
    return degree, n, knots, mult, nxt


def parse_compact_head(data, payload: int, end: int) -> SurfaceHead | None:
    """Decode the compact head (``docs/evidence/2026-11-21-surface-compact-head.md``).

    ::

        +0        u8  (degree_u << 2) | 1
        +1        u8  (n_u << 2) | 1
        +2        u8  0x0c | 0x04        implicit clamped / explicit mult
        +3        f64 knots_u[n_u]       strictly increasing
                  u8  (mult << 2) | 1    only for the 0x04 marker
                  …                      the same block for v
                  u8  0x01 | 0x05        opens the pole net
                  24 B × poles_u × poles_v

    ``poles = sum(multiplicities) - degree - 1`` per direction, which is
    ``(degree + 1) + (n - 2)`` for the implicit form.  The tail is not a
    closure law here (141..3597 B measured), so the net length is the only
    closure check: the grid must end inside the frame with a non-negative
    tail.  Positive dispatch: this grammar has no subtype byte, so the lane
    tokens must match before anything is read at ``payload + 8``.
    """
    if payload + 6 > end:
        return None
    first = _parse_compact_lane(data, payload, end)
    if first is None:
        return None
    degree_u, n_u, knots_u, mult_u, pos = first
    second = _parse_compact_lane(data, pos, end)
    if second is None:
        return None
    degree_v, n_v, knots_v, mult_v, pos = second
    if pos + 1 > end:
        return None
    if _u8(data, pos) not in COMPACT_POLE_MARKERS:
        return None
    grid = pos + 1
    head = SurfaceHead(
        start=payload,
        end=end,
        n_u=n_u,
        n_v=n_v,
        knots_u=knots_u,
        knots_v=knots_v,
        mode_u=0,
        mode_v=0,
        grid=grid,
        subtype=SUBTYPE_COMPACT,
        degree_u=degree_u,
        degree_v=degree_v,
        mult_u=mult_u,
        mult_v=mult_v,
    )
    if head.poles_u < 2 or head.poles_v < 2:
        return None
    if grid + head.net_bytes > end:
        return None
    return head


def parse_e5_surface(data, payload: int, end: int) -> SurfaceHead | None:
    """Decode the E5 dialect's exact-surface record (class ``0x00e7``).

    Measured layout (corpus rates in
    ``docs/evidence/2026-11-22-e5-class-table.md``)::

        0x80 | deg_v:u32 | a:u32 | b:u32 | n_v:u32 | q:u32
             | knots_v f64[n_v]    strictly increasing
             | mults_v u32[n_v]    each >= 1
             | deg_u:u32 | a2:u32 | b2:u32 | n_u:u32 | q2:u32
             | knots_u f64[n_u]    strictly increasing
             | mults_u u32[n_u]    each >= 1
             | 00 00 | 01 00       pole marker: plain / rational
             | pole net            v-major outer (see :func:`e5_pole_data`)
             | tail                148 B law (not a closure gate)

    ``poles = sum(mult) - degree - 1`` per direction — the compact head's
    pole law with u32 fields instead of byte tokens.  The ``a``/``b``/``q``
    slots are a measured vocabulary (a=b=0 on all but a handful of
    records; ``q`` in 0..5 mirrored between lanes), reported by the probe
    and not interpreted, so they do not gate the decode; the knot
    monotonicity, the multiplicity law and the net-fit closure are the
    validators.  The tail is not a closure law here either (148 B on
    97 % of the population, 142..152 on the rest): the grid is predicted
    by the head and validated by the net, never by a tail size.
    """
    if payload + 21 > end or _u8(data, payload) != E5_SURFACE_TAG:
        return None
    deg_v, _a, _b, n_v, _q = (_u32le(data, payload + 1 + 4 * i) for i in range(5))
    if not 1 <= deg_v <= E5_MAX_DEGREE:
        return None
    if not MIN_LANE <= n_v <= E5_MAX_KNOTS:
        return None
    pos = payload + 21
    if pos + 12 * n_v > end:
        return None
    knots_v = tuple(_f64le(data, pos + 8 * i) for i in range(n_v))
    if not _strictly_increasing(knots_v):
        return None
    pos += 8 * n_v
    mult_v = tuple(_u32le(data, pos + 4 * i) for i in range(n_v))
    pos += 4 * n_v
    if any(count < 1 for count in mult_v):
        return None
    if pos + 20 > end:
        return None
    deg_u, _a2, _b2, n_u, _q2 = (_u32le(data, pos + 4 * i) for i in range(5))
    pos += 20
    if not 1 <= deg_u <= E5_MAX_DEGREE:
        return None
    if not MIN_LANE <= n_u <= E5_MAX_KNOTS:
        return None
    if pos + 12 * n_u > end:
        return None
    knots_u = tuple(_f64le(data, pos + 8 * i) for i in range(n_u))
    if not _strictly_increasing(knots_u):
        return None
    pos += 8 * n_u
    mult_u = tuple(_u32le(data, pos + 4 * i) for i in range(n_u))
    pos += 4 * n_u
    if any(count < 1 for count in mult_u):
        return None
    if pos + 2 > end or bytes(data[pos : pos + 2]) not in E5_POLE_MARKERS:
        return None
    grid = pos + 2
    head = SurfaceHead(
        start=payload,
        end=end,
        n_u=n_u,
        n_v=n_v,
        knots_u=knots_u,
        knots_v=knots_v,
        mode_u=0,
        mode_v=0,
        grid=grid,
        subtype=SUBTYPE_COMPACT,
        degree_u=deg_u,
        degree_v=deg_v,
        rational=bytes(data[pos : pos + 2]) == E5_POLE_MARKER_RATIONAL,
        mult_u=mult_u,
        mult_v=mult_v,
    )
    if head.poles_u < 2 or head.poles_v < 2:
        return None
    if grid + head.net_bytes > end:
        return None
    return head


def parse_surface_head(data, payload: int, end: int) -> SurfaceHead | None:
    """Decode one payload head; ``None`` when its arithmetic does not close.

    The grid offset is *predicted* by the head, never searched for: the
    tag, both lane lengths, both strictly increasing lanes, the closing
    bytes and a measured 152/154-byte tail must all agree.  The compact
    grammar has no subtype field and is tried first, positively, on its own
    lane tokens; the two stored grammars are then selected by the byte at
    ``+8``.
    """
    compact = parse_compact_head(data, payload, end)
    if compact is not None:
        return compact
    if payload + 9 > end:
        return None
    subtype = _u8(data, payload + 8)
    if subtype == SUBTYPE_PATCH:
        return parse_patch_head(data, payload, end)
    if subtype != SUBTYPE_TWO_LANE:
        return None
    if payload + 13 > end:
        return None
    if _u32le(data, payload) != HEAD_TAG:
        return None
    n_u = _u32le(data, payload + 4)
    if not MIN_LANE <= n_u <= MAX_LANE:
        return None
    if _u8(data, payload + 8) != 0:
        return None
    mode_u = _u32le(data, payload + 9)
    lane_u = payload + 13
    if lane_u + 8 * n_u + 14 > end:
        return None
    knots_u = tuple(_f64le(data, lane_u + 8 * i) for i in range(n_u))
    if not _strictly_increasing(knots_u):
        return None
    second = lane_u + 8 * n_u
    if _u8(data, second) != LANE_TAG:
        return None
    if _u32le(data, second + 1) != HEAD_TAG:
        return None
    n_v = _u32le(data, second + 5)
    if not MIN_LANE <= n_v <= MAX_LANE:
        return None
    if _u8(data, second + 9) != 0:
        return None
    mode_v = _u32le(data, second + 10)
    lane_v = second + 14
    if lane_v + 8 * n_v + len(CLOSING) > end:
        return None
    knots_v = tuple(_f64le(data, lane_v + 8 * i) for i in range(n_v))
    if not _strictly_increasing(knots_v):
        return None
    close = lane_v + 8 * n_v
    if bytes(data[close : close + len(CLOSING)]) != CLOSING:
        return None
    head = SurfaceHead(
        start=payload,
        end=end,
        n_u=n_u,
        n_v=n_v,
        knots_u=knots_u,
        knots_v=knots_v,
        mode_u=mode_u,
        mode_v=mode_v,
        grid=close + len(CLOSING),
    )
    if head.tail not in SURFACE_TAILS:
        return None
    return head


def parse_patch_head(data, payload: int, end: int) -> SurfaceHead | None:
    """Decode the subtype-4 patch head (``docs/evidence/2026-11-19-join-order-probe.md``).

    ::

        +0    u32 5                 record tag
        +4    u32 n_u               u distinct-knot count
        +8    u8  4                 subtype
        +9    f64 knots_u[n_u]      strictly increasing (no mode field)
              u8  1                 lane tag
              u32 degree_v          the v direction's degree (1..5 measured)
              u32 n_v               v distinct-knot count
              u8  4                 subtype
              f64 knots_v[n_v]      strictly increasing
              u8  rational          1 = coordinates then weights
              u8  x                  closing byte (measured 0)
              u8  0                  closing byte

    The u direction is degree 5 / multiplicity 3 exactly as in the
    two-lane grammar, so ``poles_u = 3*n_u``.  The v direction is clamped
    at the stored degree, so ``poles_v = (degree_v + 1) + 3*(n_v - 2)``.
    The closing middle byte selects the 32-byte rational layout; the
    frame must still close on a measured tail.
    """
    if payload + 22 > end:
        return None
    if _u32le(data, payload) != HEAD_TAG:
        return None
    n_u = _u32le(data, payload + 4)
    if not MIN_LANE <= n_u <= MAX_LANE:
        return None
    lane_u = payload + 9
    if lane_u + 8 * n_u + 14 > end:
        return None
    knots_u = tuple(_f64le(data, lane_u + 8 * i) for i in range(n_u))
    if not _strictly_increasing(knots_u):
        return None
    second = lane_u + 8 * n_u
    if _u8(data, second) != LANE_TAG:
        return None
    degree_v = _u32le(data, second + 1)
    if not 1 <= degree_v <= MAX_PATCH_DEGREE:
        return None
    n_v = _u32le(data, second + 5)
    if not MIN_LANE <= n_v <= MAX_LANE:
        return None
    if _u8(data, second + 9) != SUBTYPE_PATCH:
        return None
    lane_v = second + 10
    if lane_v + 8 * n_v + len(CLOSING) > end:
        return None
    knots_v = tuple(_f64le(data, lane_v + 8 * i) for i in range(n_v))
    if not _strictly_increasing(knots_v):
        return None
    close = lane_v + 8 * n_v
    closing = bytes(data[close : close + len(CLOSING)])
    if closing[0] != 0x01 or closing[2] != 0x00 or closing[1] not in (0x00, 0x01):
        return None
    head = SurfaceHead(
        start=payload,
        end=end,
        n_u=n_u,
        n_v=n_v,
        knots_u=knots_u,
        knots_v=knots_v,
        mode_u=0,
        mode_v=degree_v,
        grid=close + len(CLOSING),
        subtype=SUBTYPE_PATCH,
        degree_u=DEGREE,
        degree_v=degree_v,
        rational=closing[1] == CLOSING_RATIONAL,
    )
    if head.poles_u < 2 or head.poles_v < 2:
        return None
    if head.tail not in SURFACE_TAILS:
        return None
    return head


def compact_knot_vector(distinct, multiplicities) -> tuple[float, ...]:
    """The full knot vector of a compact lane: each value repeated ``mult`` times."""
    if len(distinct) != len(multiplicities):
        raise ValueError("a compact lane needs one multiplicity per knot")
    out: list[float] = []
    for value, count in zip(distinct, multiplicities):
        out.extend([value] * count)
    return tuple(out)


def knot_vector(distinct, degree: int = DEGREE) -> tuple[float, ...]:
    """Clamped degree-``degree`` knots with multiplicity-3 interior values."""
    if len(distinct) < 2:
        raise ValueError("a knot lane needs at least two distinct values")
    out = [distinct[0]] * (degree + 1)
    for value in distinct[1:-1]:
        out.extend([value] * MULTIPLICITY)
    out.extend([distinct[-1]] * (degree + 1))
    return tuple(out)


def _local_basis(t: float, knots, degree: int, count: int) -> tuple[int, list[float]]:
    """Active knot-span start index and ``degree + 1`` Cox-de Boor weights at ``t``."""
    if count <= 0 or degree < 0:
        return 0, []
    width = count + degree
    limit = min(len(knots) - 1, width)
    if limit <= 0:
        return 0, []
    if knots[0] <= t < knots[limit]:
        span = bisect.bisect_right(knots, t, 0, limit) - 1
    else:
        span = -1
        for i in range(limit - 1, -1, -1):
            if knots[i] < knots[i + 1]:
                span = i
                break
        if span < 0:
            return 0, []
    # Local-window Cox-de Boor recurrence: O(degree^2) work over only the
    # active support window, performing the exact same IEEE-754 operations
    # as the full-table recurrence (and the Rust port).
    lo = span
    hi = span
    current = [1.0]
    for p in range(1, degree + 1):
        new_lo = max(0, lo - 1)
        new_hi = min(width - p - 1, hi)
        if new_lo > new_hi:
            return 0, []
        nxt = [0.0] * (new_hi - new_lo + 1)
        for i in range(new_lo, new_hi + 1):
            val = 0.0
            if lo <= i <= hi:
                den = knots[i + p] - knots[i]
                if den > 0.0:
                    val += (t - knots[i]) / den * current[i - lo]
            if lo <= i + 1 <= hi:
                den = knots[i + p + 1] - knots[i + 1]
                if den > 0.0:
                    val += (knots[i + p + 1] - t) / den * current[i + 1 - lo]
            nxt[i - new_lo] = val
        lo, hi, current = new_lo, new_hi, nxt
    if lo >= count:
        return 0, []
    if hi >= count:
        current = current[: count - lo]
    return lo, current


def basis_values(t: float, knots, degree: int, count: int) -> list[float]:
    """All ``count`` degree-``degree`` basis values at ``t`` (Cox-de Boor)."""
    out = [0.0] * count
    start, weights = _local_basis(t, knots, degree, count)
    if weights:
        out[start : start + len(weights)] = weights
    return out


def _basis_slice(
    t: float, knots, degree: int, count: int
) -> tuple[tuple[int, float], ...]:
    """Compact non-zero ``(index, value)`` basis entries in ascending order."""
    return tuple(
        (i, w)
        for i, w in enumerate(basis_values(t, knots, degree, count))
        if w != 0.0
    )


def _evaluate_basis(
    poles: list[list[tuple[float, float, float]]],
    bu: tuple[tuple[int, float], ...],
    bv: tuple[tuple[int, float], ...],
    weights=None,
) -> tuple[float, float, float]:
    """Evaluate the surface from precomputed non-zero 1D basis slices.

    Preserves the exact ``f64`` multiplication and summation order of
    :func:`evaluate`, including the ``weight == 0.0`` guard and the
    rational ``total == 0.0`` check.
    """
    if weights is None:
        out0 = 0.0
        out1 = 0.0
        out2 = 0.0
        for i, wi in bu:
            row = poles[i]
            for j, wj in bv:
                weight = wi * wj
                if weight == 0.0:
                    continue
                point = row[j]
                out0 += weight * point[0]
                out1 += weight * point[1]
                out2 += weight * point[2]
        return (out0, out1, out2)
    out0 = 0.0
    out1 = 0.0
    out2 = 0.0
    total = 0.0
    for i, wi in bu:
        row = poles[i]
        wrow = weights[i]
        for j, wj in bv:
            weight = wi * wj
            if weight == 0.0:
                continue
            value = weight * wrow[j]
            point = row[j]
            out0 += value * point[0]
            out1 += value * point[1]
            out2 += value * point[2]
            total += value
    if total == 0.0:
        raise ZeroDivisionError("rational surface weight sum vanished")
    return (out0 / total, out1 / total, out2 / total)


def evaluate(
    poles: list[list[tuple[float, float, float]]],
    knots_u,
    knots_v,
    u: float,
    v: float,
    degree_u: int = DEGREE,
    degree_v: int = DEGREE,
    weights=None,
) -> tuple[float, float, float]:
    """Evaluate the tensor-product surface at ``(u, v)``.

    ``weights`` is ``None`` for a non-rational patch and a parallel matrix
    for a rational one; the rational sum is divided by the total weight,
    which is what makes the corner poles reproduce exactly either way.
    """
    nu = len(poles)
    nv = len(poles[0])
    start_u, bu = _local_basis(u, knots_u, degree_u, nu)
    start_v, bv = _local_basis(v, knots_v, degree_v, nv)
    if weights is None:
        ox = oy = oz = 0.0
        for du, wi in enumerate(bu):
            if wi == 0.0:
                continue
            row = poles[start_u + du]
            for dv, wj in enumerate(bv):
                weight = wi * wj
                if weight == 0.0:
                    continue
                px, py, pz = row[start_v + dv]
                ox += weight * px
                oy += weight * py
                oz += weight * pz
        return (ox, oy, oz)
    ox = oy = oz = 0.0
    total = 0.0
    for du, wi in enumerate(bu):
        if wi == 0.0:
            continue
        row = poles[start_u + du]
        wrow = weights[start_u + du]
        for dv, wj in enumerate(bv):
            weight = wi * wj
            if weight == 0.0:
                continue
            j = start_v + dv
            value = weight * wrow[j]
            px, py, pz = row[j]
            ox += value * px
            oy += value * py
            oz += value * pz
            total += value
    if total == 0.0:
        raise ZeroDivisionError("rational surface weight sum vanished")
    return (ox / total, oy / total, oz / total)


def pole_data(data, head: SurfaceHead):
    """The pole matrix and (for rational heads) its parallel weight matrix.

    Coordinates are row-major, ``poles_u`` rows of ``poles_v`` triples; a
    rational record appends the ``points`` weights after the coordinates.
    """
    nv = head.poles_v
    poles = [
        [
            struct.unpack_from("<3d", data, head.grid + 24 * (i * nv + j))
            for j in range(nv)
        ]
        for i in range(head.poles_u)
    ]
    if not head.rational:
        return poles, None
    base = head.grid + 24 * head.points
    weights = [
        [_f64le(data, base + 8 * (i * nv + j)) for j in range(nv)]
        for i in range(head.poles_u)
    ]
    return poles, weights


def pole_net(data, head: SurfaceHead) -> list[list[tuple[float, float, float]]]:
    """The ``poles_u x poles_v`` coordinate matrix the head predicts."""
    return pole_data(data, head)[0]


def _packed_integer(data, pos: int, end: int) -> tuple[int, int] | None:
    """``(value, next)`` of a packed integer: ``(value << 2) | 1`` in one byte,
    or a tag and one, two or three little-endian bytes."""
    if pos >= end:
        return None
    tag = _u8(data, pos)
    if tag & 3 == 1:
        return tag >> 2, pos + 1
    width = {0x08: 1, 0x18: 2, 0x38: 3}.get(tag)
    if width is None or pos + 1 + width > end:
        return None
    return int.from_bytes(data[pos + 1 : pos + 1 + width], "little"), pos + 1 + width


def _packed_lane(data, pos: int, end: int):
    """``(degree, knots, multiplicities, next)`` of one packed E5 lane."""
    fields = []
    for _ in range(5):
        parsed = _packed_integer(data, pos, end)
        if parsed is None:
            return None
        value, pos = parsed
        fields.append(value)
    degree, _a, _b, count, _q = fields
    if not 1 <= degree <= E5_MAX_DEGREE or not MIN_LANE <= count <= E5_MAX_KNOTS:
        return None
    if pos + 8 * count > end:
        return None
    knots = struct.unpack_from(f"<{count}d", data, pos)
    if not _strictly_increasing(knots):
        return None
    pos += 8 * count
    mults = []
    for _ in range(count):
        parsed = _packed_integer(data, pos, end)
        if parsed is None or parsed[0] < 1:
            return None
        mults.append(parsed[0])
        pos = parsed[1]
    if sum(mults) - degree - 1 < 2:
        return None
    return degree, knots, tuple(mults), pos


def parse_packed_surface(data, payload: int, end: int) -> SurfaceHead | None:
    """Decode a framed class-``0x34`` record with the E5 surface payload.

    The fields and their order are the ones of :func:`parse_e5_surface`, v
    lane first and a v-major net.  Every ``u32`` is a packed integer and the
    pole marker is one byte.  The record has to close on ``PACKED_TAILS``
    (``docs/evidence/2026-12-22-dyn-903-wide-surface-records.md``).
    """
    if payload >= end or _u8(data, payload) != E5_SURFACE_TAG:
        return None
    lane_v = _packed_lane(data, payload + 1, end)
    if lane_v is None:
        return None
    lane_u = _packed_lane(data, lane_v[3], end)
    if lane_u is None or lane_u[3] >= end:
        return None
    marker = _u8(data, lane_u[3])
    if marker not in PACKED_POLE_MARKERS:
        return None
    head = SurfaceHead(
        start=payload,
        end=end,
        n_u=len(lane_u[1]),
        n_v=len(lane_v[1]),
        knots_u=lane_u[1],
        knots_v=lane_v[1],
        mode_u=0,
        mode_v=0,
        grid=lane_u[3] + 1,
        subtype=SUBTYPE_COMPACT,
        degree_u=lane_u[0],
        degree_v=lane_v[0],
        rational=marker == PACKED_POLE_MARKERS[1],
        mult_u=lane_u[2],
        mult_v=lane_v[2],
    )
    if head.tail not in PACKED_TAILS:
        return None
    return head


def wide_surface_frames(data) -> list[tuple[int, int, int]]:
    """Every framed class-``0x34`` record ``candidate_frames`` leaves out.

    ``(start, payload, end)``, one per distinct payload: a file can store the
    same surface in more than one copy of its stream.
    """
    known = {start for start, _payload, _end in candidate_frames(data)}
    seen: set[bytes] = set()
    out = []
    for low, high in grid.regions(data):
        for match in _WIDE_SURFACE_HEADER.finditer(data, low, high):
            start = match.start()
            record = _parse_frame(data, start, high)
            if start in known or record is None:
                continue
            payload, end, _class = record
            content = bytes(data[payload:end])
            if content not in seen:
                seen.add(content)
                out.append((start, payload, end))
    return out


def e5_pole_data(data, head: SurfaceHead):
    """The E5 pole matrix and (rational) its parallel weight matrix.

    The E5 pole net is stored **v-major outer**: pole ``(i, j)`` sits at
    ``grid + 24 * (j * poles_u + i)`` — consecutive ``poles_u`` triples are
    the u-polygon at a fixed v, which is what makes the E5 census' row law
    (rows ``= poles_v``) hold.  The orientation is corpus-pinned: on the
    non-square nets 85 evaluate *only* under this reading and none *only*
    under the u-major one.  A rational net appends the weights in the same
    order after the coordinates (the marker ``01 00`` law).
    """
    nu = head.poles_u
    nv = head.poles_v
    poles = [
        [
            struct.unpack_from("<3d", data, head.grid + 24 * (j * nu + i))
            for j in range(nv)
        ]
        for i in range(nu)
    ]
    if not head.rational:
        return poles, None
    base = head.grid + 24 * head.points
    weights = [
        [_f64le(data, base + 8 * (j * nu + i)) for j in range(nv)]
        for i in range(nu)
    ]
    return poles, weights


def e5_surface_frames(data) -> list[tuple[int, int]]:
    """Every admitted E5 record of class ``0x00e7`` as ``(payload, end)``.

    The record walk is the grid module's admitted-run law; the surface
    class filter is the E5 class table's exact-surface family.
    """
    return [
        (payload, end)
        for payload, end, cls in grid.e5_records(data)
        if cls == E5_SURFACE_CLASS
    ]


def _bbox(points) -> tuple[float, float, float, float, float, float]:
    return (
        min(p[0] for p in points),
        max(p[0] for p in points),
        min(p[1] for p in points),
        max(p[1] for p in points),
        min(p[2] for p in points),
        max(p[2] for p in points),
    )


def _distance(a, b) -> float:
    """Euclidean distance, verbatim ``sqrt(dx^2 + dy^2 + dz^2)``.

    ``math.dist`` uses CPython's overflow-safe scaling and can differ in the
    last bit from the port's expression; the PLY tolerance is derived from
    this value, so the two implementations must share the plain form.
    """
    dx = a[0] - b[0]
    dy = a[1] - b[1]
    dz = a[2] - b[2]
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def _diagonal(box) -> float:
    return _distance((box[0], box[2], box[4]), (box[1], box[3], box[5]))


def _pole_arc_polyline(poles, lo: int, hi: int) -> float:
    nv = len(poles[0])
    return sum(
        sum(_distance(poles[r][j], poles[r + 1][j]) for j in range(nv)) / nv
        for r in range(lo, hi)
    )


def assess(head: SurfaceHead, poles, weights=None) -> SurfaceAssessment:
    """Run the evaluable battery (the surface-head note's four checks)."""
    knots_u, knots_v = head.knots
    u0, u1 = head.knots_u[0], head.knots_u[-1]
    v0, v1 = head.knots_v[0], head.knots_v[-1]
    steps = NORMAL_STEPS
    us = [u0 + (u1 - u0) * a / steps for a in range(steps + 1)]
    vs = [v0 + (v1 - v0) * b / steps for b in range(steps + 1)]
    nu = len(poles)
    nv = len(poles[0])
    bu_list = [_basis_slice(u, knots_u, head.degree_u, nu) for u in us]
    bv_list = [_basis_slice(v, knots_v, head.degree_v, nv) for v in vs]
    grid = [
        [_evaluate_basis(poles, bu, bv, weights) for bv in bv_list]
        for bu in bu_list
    ]
    box = _bbox([p for row in poles for p in row])
    diagonal = _diagonal(box) or 1.0
    corners = (
        _distance(grid[0][0], poles[0][0]),
        _distance(grid[-1][-1], poles[-1][-1]),
        _distance(grid[0][-1], poles[0][-1]),
        _distance(grid[-1][0], poles[-1][0]),
    )
    finite = all(math.isfinite(c) for row in grid for point in row for c in point)
    violations = sum(
        1
        for row in grid
        for point in row
        for k in range(3)
        if not (box[2 * k] - 1e-6 <= point[k] <= box[2 * k + 1] + 1e-6)
    )
    normals: dict[tuple[int, int], tuple[float, float, float]] = {}
    for a in range(steps):
        for b in range(steps):
            p00, p01, p10 = grid[a][b], grid[a][b + 1], grid[a + 1][b]
            du = [p01[k] - p00[k] for k in range(3)]
            dv = [p10[k] - p00[k] for k in range(3)]
            normal = (
                du[1] * dv[2] - du[2] * dv[1],
                du[2] * dv[0] - du[0] * dv[2],
                du[0] * dv[1] - du[1] * dv[0],
            )
            length = math.sqrt(sum(c * c for c in normal))
            if length > 0.0:
                normals[(a, b)] = tuple(c / length for c in normal)
    folds = 0
    for (a, b), normal in normals.items():
        for neighbour in ((a, b + 1), (a + 1, b)):
            other = normals.get(neighbour)
            if other is not None and sum(normal[k] * other[k] for k in range(3)) < 0:
                folds += 1
    arc = _pole_arc_polyline(poles, 0, len(poles) - 1)
    arc_ratio = (u1 - u0) / arc if arc > 0 else 0.0
    return SurfaceAssessment(
        corner_residual=max(corners) / diagonal,
        finite=finite,
        hull_violations=violations,
        folds=folds,
        arc_ratio=arc_ratio,
        bbox=box,
        scale_ok=max(abs(c) for c in box) <= head.scale_limit,
        arc_applicable=head.subtype != SUBTYPE_COMPACT,
    )


def _plausible(value: float) -> bool:
    """A finite model coordinate inside the bulk probe's 1 km band.

    There is no lower floor: a pole legitimately sits at ``0`` or ``1e-16``
    where the patch crosses its own coordinate plane.  The upper band is
    what rejects a predicted grid landing on non-numeric bytes (the
    two-lane note's four coincidences decode to ~1e307).
    """
    return math.isfinite(value) and abs(value) <= NET_CEIL


def plausible_net(poles) -> bool:
    """Every pole is a finite model coordinate (the tail-closed gate)."""
    return all(_plausible(c) for row in poles for point in row for c in point)


def plausible_weights(weights) -> bool:
    """A rational net's weights are finite and strictly positive."""
    if weights is None:
        return True
    return all(math.isfinite(value) and value > 0.0 for row in weights for value in row)


def _sample_axis(distinct, counts):
    """Sample one parameter axis, recording each segment's knot span."""
    values: list[float] = []
    spans: list[int] = []
    for span, count in enumerate(counts):
        lo, hi = distinct[span], distinct[span + 1]
        step = hi - lo
        for k in range(count):
            values.append(lo + step * k / count)
            spans.append(span)
    values.append(distinct[-1])
    return values, spans


def _refined(counts, errors, tolerance):
    changed = False
    for span, error in enumerate(errors):
        if error > tolerance and counts[span] < MAX_STEPS:
            counts[span] *= 2
            changed = True
    return changed


def _area2(a, b, c) -> float:
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    cx = uy * vz - uz * vy
    cy = uz * vx - ux * vz
    cz = ux * vy - uy * vx
    return math.sqrt(cx * cx + cy * cy + cz * cz)


def tessellate(
    head: SurfaceHead,
    poles,
    weights=None,
    tolerance_factor: float = TOLERANCE_FRACTION,
) -> TessellatedPatch | None:
    """Tessellate one evaluable surface; ``None`` when no sane mesh exists.

    A per-patch tensor grid keeps the sheet manifold: subdivisions are
    whole knot spans, so adjacent cells share the same vertices and no
    T-junction is created.  The refinement error is the distance between
    the surface at a cell's parameter centre and the bilinear cell
    centre, checked against ``tolerance_factor * diagonal``.
    """
    knots_u, knots_v = head.knots
    distinct_u, distinct_v = head.knots_u, head.knots_v
    degree_u, degree_v = head.degree_u, head.degree_v
    nu = len(poles)
    nv_poles = len(poles[0])
    rational = weights is not None
    box = _bbox([p for row in poles for p in row])
    diagonal = _diagonal(box) or 1.0
    tolerance = tolerance_factor * diagonal
    counts_u = [INITIAL_STEPS] * (len(distinct_u) - 1)
    counts_v = [INITIAL_STEPS] * (len(distinct_v) - 1)

    u_curves: dict[float, tuple[list[float], ...]] = {}
    v_bases_cache: dict[float, tuple[int, list[float]]] = {}
    point_cache: dict[tuple[float, float], tuple[float, float, float]] = {}

    def _u_curve(u: float) -> tuple[list[float], ...]:
        curve = u_curves.get(u)
        if curve is not None:
            return curve
        start_u, bu = _local_basis(u, knots_u, degree_u, nu)
        cx = [0.0] * nv_poles
        cy = [0.0] * nv_poles
        cz = [0.0] * nv_poles
        if not rational:
            for du, wi in enumerate(bu):
                if wi == 0.0:
                    continue
                row = poles[start_u + du]
                for j in range(nv_poles):
                    px, py, pz = row[j]
                    cx[j] += wi * px
                    cy[j] += wi * py
                    cz[j] += wi * pz
            curve = (cx, cy, cz)
        else:
            cw = [0.0] * nv_poles
            for du, wi in enumerate(bu):
                if wi == 0.0:
                    continue
                row = poles[start_u + du]
                wrow = weights[start_u + du]
                for j in range(nv_poles):
                    w = wi * wrow[j]
                    px, py, pz = row[j]
                    cx[j] += w * px
                    cy[j] += w * py
                    cz[j] += w * pz
                    cw[j] += w
            curve = (cx, cy, cz, cw)
        u_curves[u] = curve
        return curve

    def _v_basis(v: float) -> tuple[int, list[float]]:
        entry = v_bases_cache.get(v)
        if entry is None:
            entry = _local_basis(v, knots_v, degree_v, nv_poles)
            v_bases_cache[v] = entry
        return entry

    def _eval_from_curve(
        curve: tuple[list[float], ...],
        start_v: int,
        bv: list[float],
    ) -> tuple[float, float, float]:
        if not rational:
            cx, cy, cz = curve
            ox = oy = oz = 0.0
            for dv, wj in enumerate(bv):
                if wj == 0.0:
                    continue
                idx = start_v + dv
                ox += wj * cx[idx]
                oy += wj * cy[idx]
                oz += wj * cz[idx]
            return (ox, oy, oz)
        cx, cy, cz, cw = curve
        ox = oy = oz = ow = 0.0
        for dv, wj in enumerate(bv):
            if wj == 0.0:
                continue
            idx = start_v + dv
            ox += wj * cx[idx]
            oy += wj * cy[idx]
            oz += wj * cz[idx]
            ow += wj * cw[idx]
        if ow == 0.0:
            raise ZeroDivisionError("rational surface weight sum vanished")
        return (ox / ow, oy / ow, oz / ow)

    best = None
    for _ in range(MAX_ROUNDS):
        us, span_u = _sample_axis(distinct_u, counts_u)
        vs, span_v = _sample_axis(distinct_v, counts_v)
        if len(us) * len(vs) > MAX_GRID_POINTS:
            break
        v_bases = [_v_basis(v) for v in vs]
        grid = []
        for u in us:
            curve = None
            row = []
            for v, (start_v, bv) in zip(vs, v_bases):
                key = (u, v)
                pt = point_cache.get(key)
                if pt is None:
                    if curve is None:
                        curve = _u_curve(u)
                    pt = _eval_from_curve(curve, start_v, bv)
                    point_cache[key] = pt
                row.append(pt)
            grid.append(row)
        best = (us, vs, grid)
        errors_u = [0.0] * len(counts_u)
        errors_v = [0.0] * len(counts_v)
        mid_us = [(us[i] + us[i + 1]) / 2.0 for i in range(len(us) - 1)]
        mid_vs = [(vs[j] + vs[j + 1]) / 2.0 for j in range(len(vs) - 1)]
        mid_v_bases = [_v_basis(mv) for mv in mid_vs]
        for i, mu in enumerate(mid_us):
            curve = None
            row0 = grid[i]
            row1 = grid[i + 1]
            su = span_u[i]
            for j, (mv, (start_v, bv)) in enumerate(zip(mid_vs, mid_v_bases)):
                p00, p10 = row0[j], row1[j]
                p01, p11 = row0[j + 1], row1[j + 1]
                middle = (
                    (p00[0] + p10[0] + p01[0] + p11[0]) / 4.0,
                    (p00[1] + p10[1] + p01[1] + p11[1]) / 4.0,
                    (p00[2] + p10[2] + p01[2] + p11[2]) / 4.0,
                )
                key = (mu, mv)
                centre = point_cache.get(key)
                if centre is None:
                    if curve is None:
                        curve = _u_curve(mu)
                    centre = _eval_from_curve(curve, start_v, bv)
                    point_cache[key] = centre
                deviation = _distance(centre, middle)
                if deviation > errors_u[su]:
                    errors_u[su] = deviation
                if deviation > errors_v[span_v[j]]:
                    errors_v[span_v[j]] = deviation
        changed = _refined(counts_u, errors_u, tolerance)
        changed = _refined(counts_v, errors_v, tolerance) or changed
        if not changed:
            break
    if best is None:
        return None
    us, vs, grid = best
    nv = len(vs)
    vertices = [grid[i][j] for i in range(len(us)) for j in range(nv)]
    triangles: list[tuple[int, int, int]] = []
    degenerate = 0
    area_floor = DEGENERATE_AREA_FRACTION * diagonal * diagonal
    for i in range(len(us) - 1):
        for j in range(nv - 1):
            a = i * nv + j
            b = (i + 1) * nv + j
            c = (i + 1) * nv + j + 1
            d = i * nv + j + 1
            if _area2(vertices[a], vertices[b], vertices[c]) > area_floor:
                triangles.append((a, b, c))
            else:
                degenerate += 1
            if _area2(vertices[a], vertices[c], vertices[d]) > area_floor:
                triangles.append((a, c, d))
            else:
                degenerate += 1
    if not triangles:
        return None
    stats = mesh.mesh_stats(triangles)
    if not stats.manifold:
        return None
    return TessellatedPatch(
        vertices=tuple(vertices),
        triangles=tuple(triangles),
        degenerate=degenerate,
        tolerance=tolerance,
        grid_points=len(vertices),
        manifold=stats.manifold,
        oriented=stats.oriented,
    )


def _scan_e5_surface(
    data,
    payload: int,
    end: int,
    tolerance_factor: float,
) -> tuple[TessellatedPatch | None, str, int, int]:
    """Decode, assess and tessellate one E5 ``0x00e7`` record.

    Returns ``(patch, status, points, tail_bytes)`` with ``status`` one of
    ``"undecoded"``, ``"implausible"`` (head decoded, net implausible —
    not counted as decoded), ``"refused"`` (battery or tessellation
    failed), ``"tessellated"``.  ``tail_bytes`` is the decoded head's
    uninterpreted record tail (the untrimmed-domain signal; 0 when the
    head did not decode).
    """
    head = parse_e5_surface(data, payload, end)
    if head is None:
        return None, "undecoded", 0, 0
    poles, weights = e5_pole_data(data, head)
    if not plausible_net(poles) or not plausible_weights(weights):
        return None, "implausible", 0, 0
    if not assess(head, poles, weights).evaluable:
        return None, "refused", head.points, head.tail
    patch = tessellate(head, poles, weights, tolerance_factor)
    if patch is None:
        return None, "refused", head.points, head.tail
    return patch, "tessellated", head.points, head.tail


def scan_part(data, tolerance_factor: float = TOLERANCE_FRACTION) -> SurfaceScan:
    """Census one part and merge every tessellatable surface's mesh.

    A decoded surface that fails the evaluable battery, or whose
    tessellation is not a manifold sheet, is counted as refused and
    contributes no triangle.  Nothing is welded between surfaces: each
    patch keeps its own index space (the task's "no topology joins").

    The E5 dialect's ``0x00e7`` records (``e5_surface_frames``) run after
    the ``a5 03 34`` frames under the same battery.  They fold into the
    totals and the mesh only when at least one of them tessellated; with
    nothing tessellated the E5 census rides on the ``e5_*`` fields alone
    and the totals, the mesh and the route decision are exactly what they
    were before the E5 route existed (the no-regret law).
    """
    region = _surface_block(data)
    frames = candidate_frames(data)
    decoded = 0
    evaluable = 0
    tessellated = 0
    refused = 0
    manifold_patches = 0
    vertices: list[tuple[float, float, float]] = []
    triangles: list[tuple[int, int, int]] = []
    tolerances: list[float] = []
    degenerate = 0
    degenerate_filtered = 0
    untrimmed_domain = 0
    untrimmed_tail_bytes = 0
    points = 0
    for _start, payload, end in frames:
        head = parse_surface_head(data, payload, end)
        if head is None:
            continue
        poles, weights = pole_data(data, head)
        if not plausible_net(poles) or not plausible_weights(weights):
            continue
        decoded += 1
        points += head.points
        if not assess(head, poles, weights).evaluable:
            refused += 1
            continue
        evaluable += 1
        patch = tessellate(head, poles, weights, tolerance_factor)
        if patch is None:
            refused += 1
            continue
        tessellated += 1
        if head.tail > 0:
            untrimmed_domain += 1
            untrimmed_tail_bytes += head.tail
        if mesh.mesh_stats(list(patch.triangles)).manifold:
            manifold_patches += 1
        base = len(vertices)
        vertices.extend(patch.vertices)
        triangles.extend((a + base, b + base, c + base) for a, b, c in patch.triangles)
        tolerances.append(patch.tolerance)
        degenerate_filtered += patch.degenerate
    e5_frames = e5_surface_frames(data)
    e5_candidates = len(e5_frames)
    e5_decoded = 0
    e5_evaluable = 0
    e5_tessellated = 0
    e5_refused = 0
    e5_patches: list[TessellatedPatch] = []
    e5_points = 0
    e5_untrimmed_domain = 0
    e5_untrimmed_tail_bytes = 0
    for payload, end in e5_frames:
        patch, status, record_points, record_tail = _scan_e5_surface(
            data, payload, end, tolerance_factor
        )
        if status == "undecoded" or status == "implausible":
            continue
        e5_decoded += 1
        e5_points += record_points
        if status == "refused":
            e5_refused += 1
            continue
        e5_evaluable += 1
        if record_tail > 0:
            e5_untrimmed_domain += 1
            e5_untrimmed_tail_bytes += record_tail
        e5_patches.append(patch)
    if e5_patches:
        e5_tessellated = len(e5_patches)
        points += e5_points
        for patch in e5_patches:
            if mesh.mesh_stats(list(patch.triangles)).manifold:
                manifold_patches += 1
            base = len(vertices)
            vertices.extend(patch.vertices)
            triangles.extend(
                (a + base, b + base, c + base) for a, b, c in patch.triangles
            )
            tolerances.append(patch.tolerance)
            degenerate_filtered += patch.degenerate
        candidates = len(frames) + e5_candidates
        decoded += e5_decoded
        evaluable += e5_evaluable
        tessellated += e5_tessellated
        refused += e5_refused
        untrimmed_domain += e5_untrimmed_domain
        untrimmed_tail_bytes += e5_untrimmed_tail_bytes
    else:
        e5_decoded = 0
        e5_evaluable = 0
        e5_refused = 0
        candidates = len(frames)
    return SurfaceScan(
        block=None if region is None else region[0],
        candidates=candidates,
        decoded=decoded,
        evaluable=evaluable,
        tessellated=tessellated,
        refused=refused,
        manifold_patches=manifold_patches,
        vertices=tuple(vertices),
        triangles=tuple(triangles),
        degenerate=degenerate,
        tolerances=tuple(tolerances),
        points=points,
        e5_candidates=e5_candidates,
        e5_decoded=e5_decoded,
        e5_evaluable=e5_evaluable,
        e5_tessellated=e5_tessellated,
        e5_refused=e5_refused,
        degenerate_filtered=degenerate_filtered,
        untrimmed_domain=untrimmed_domain,
        untrimmed_tail_bytes=untrimmed_tail_bytes,
    )


# --------------------------------------------------------------------------
# Decoded exact B-spline surfaces (cp-05)
# --------------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class DecodedBSplineSurface:
    """A read-only view of one decoded tensor-product B-spline surface.

    ``decode_exact_surfaces`` normalizes every grammar (two-lane, patch,
    compact and E5) to this record: distinct knots plus one multiplicity
    per knot, the control-point grid (u-major rows of ``(x, y, z)``), the
    parallel rational weights when the record is rational and not all
    ones, the control-point bounding box and the byte provenance.  The
    reader is deliberately dumb: it never fits, trims or evaluates here.

    Every instance satisfies the closed ``exact_types`` B-spline contract:
    ``sum(u_multiplicities) == len(control_points) + u_degree + 1`` and
    ``sum(v_multiplicities) == len(control_points[0]) + v_degree + 1``.
    """

    u_degree: int
    v_degree: int
    control_points: tuple[tuple[tuple[float, float, float], ...], ...]
    u_knots: tuple[float, ...]
    v_knots: tuple[float, ...]
    u_multiplicities: tuple[int, ...]
    v_multiplicities: tuple[int, ...]
    weights: tuple[tuple[float, ...], ...] | None
    bbox: tuple[float, float, float, float, float, float]
    source_family: str
    source_offset: int

    @property
    def u_knot_vector(self) -> tuple[float, ...]:
        """The full u knot vector (each distinct value repeated by its mult)."""
        return tuple(
            value
            for value, count in zip(self.u_knots, self.u_multiplicities)
            for _ in range(count)
        )

    @property
    def v_knot_vector(self) -> tuple[float, ...]:
        """The full v knot vector (each distinct value repeated by its mult)."""
        return tuple(
            value
            for value, count in zip(self.v_knots, self.v_multiplicities)
            for _ in range(count)
        )

    @property
    def u_domain(self) -> tuple[float, float]:
        """The valid u parameter interval, clamped or not."""
        return _lane_domain(self.u_knot_vector, self.u_degree)

    @property
    def v_domain(self) -> tuple[float, float]:
        """The valid v parameter interval, clamped or not."""
        return _lane_domain(self.v_knot_vector, self.v_degree)


def _lane_domain(knots: tuple[float, ...], degree: int) -> tuple[float, float]:
    """The standard B-spline domain ``[U[p], U[m-p]]``."""

    if len(knots) > 2 * degree:
        return (knots[degree], knots[-1 - degree])
    return (knots[0], knots[-1])


def _lane_multiplicities(
    head: SurfaceHead, axis: str
) -> tuple[tuple[float, ...], tuple[int, ...]] | None:
    """Distinct knots and multiplicities of one head direction.

    The compact and E5 grammars store the multiplicities; the two-lane and
    patch grammars store only distinct knots and are clamped with the
    ``3`` interior law, so their multiplicities are reconstructed here.
    """

    if axis == "u":
        distinct, stored, degree = head.knots_u, head.mult_u, head.degree_u
    else:
        distinct, stored, degree = head.knots_v, head.mult_v, head.degree_v
    if stored:
        multiplicities = tuple(int(count) for count in stored)
    elif head.subtype == SUBTYPE_COMPACT:
        return None
    else:
        multiplicities = (
            (degree + 1,) + (MULTIPLICITY,) * (len(distinct) - 2) + (degree + 1,)
        )
    if len(multiplicities) != len(distinct):
        return None
    return tuple(float(value) for value in distinct), multiplicities


def _decoded_surface(
    head: SurfaceHead,
    poles,
    weights,
    source_family: str,
    source_offset: int,
) -> DecodedBSplineSurface | None:
    """Normalize one decoded pole net, failing closed on any contract break."""

    if not poles or not poles[0]:
        return None
    rows = len(poles)
    columns = len(poles[0])
    if rows < 2 or columns < 2:
        return None
    if any(len(row) != columns for row in poles):
        return None
    lanes = (_lane_multiplicities(head, "u"), _lane_multiplicities(head, "v"))
    if lanes[0] is None or lanes[1] is None:
        return None
    (u_knots, u_mult), (v_knots, v_mult) = lanes
    if rows != head.poles_u or columns != head.poles_v:
        return None
    if sum(u_mult) != rows + head.degree_u + 1:
        return None
    if sum(v_mult) != columns + head.degree_v + 1:
        return None
    if not _strictly_increasing(u_knots) or not _strictly_increasing(v_knots):
        return None
    if not plausible_net(poles):
        return None
    if not plausible_weights(weights):
        return None
    grid = tuple(
        tuple((float(point[0]), float(point[1]), float(point[2])) for point in row)
        for row in poles
    )
    normalized_weights = None
    if weights is not None:
        matrix = tuple(
            tuple(float(value) for value in row) for row in weights
        )
        if len(matrix) != rows or any(len(row) != columns for row in matrix):
            return None
        if any(value != 1.0 for row in matrix for value in row):
            normalized_weights = matrix
    return DecodedBSplineSurface(
        u_degree=int(head.degree_u),
        v_degree=int(head.degree_v),
        control_points=grid,
        u_knots=u_knots,
        v_knots=v_knots,
        u_multiplicities=u_mult,
        v_multiplicities=v_mult,
        weights=normalized_weights,
        bbox=_bbox([point for row in grid for point in row]),
        source_family=source_family,
        source_offset=int(source_offset),
    )


def decode_exact_surfaces(data) -> tuple[DecodedBSplineSurface, ...]:
    """Every decodable exact B-spline surface of a part, fail-closed.

    The surface families are walked in their shipped order: the
    ``a5 03 34`` marker frames (two-lane, patch and compact grammars), the
    E5 ``0x00e7`` records and then the class-``0x34`` frames of the other
    widths, which hold any of those grammars or the packed E5 one.  A record whose head does not close,
    whose pole net is implausible, whose weights are not positive, or
    whose multiplicities disagree with the pole law is discarded; the
    tuple never carries a partially decoded surface.
    """

    decoded: list[DecodedBSplineSurface] = []
    for start, payload, end in candidate_frames(data):
        head = parse_surface_head(data, payload, end)
        if head is None:
            continue
        poles, weights = pole_data(data, head)
        surface = _decoded_surface(head, poles, weights, "a5-03-34", start)
        if surface is not None:
            decoded.append(surface)
    for payload, end in e5_surface_frames(data):
        head = parse_e5_surface(data, payload, end)
        if head is None:
            continue
        poles, weights = e5_pole_data(data, head)
        surface = _decoded_surface(head, poles, weights, "e5-0xe7", payload)
        if surface is not None:
            decoded.append(surface)
    for start, payload, end in wide_surface_frames(data):
        head = parse_packed_surface(data, payload, end)
        read = e5_pole_data
        if head is None:
            head = parse_surface_head(data, payload, end)
            read = pole_data
        if head is None:
            continue
        surface = _decoded_surface(head, *read(data, head), "wide-34", start)
        if surface is not None:
            decoded.append(surface)
    return tuple(decoded)
