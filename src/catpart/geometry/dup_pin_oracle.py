"""The dup-pin oracle (U4-D): independent verification of the welded loops.

The dup-pin law (``vote.dup_pin_map``) pins every loop-referenced skip
slot to the bit-exact coordinates of its immediately preceding written
element.  Its own battery (``curves.loop_is_battery_supported`` — the
pinned coordinates coplanar against the record's stored normal) leaves
the normal-less loops untested: the audit measured 90.4% of the loops
not verifiable and 95.6% precision on the rest
(docs/evidence/2026-11-29-phase4-fidelity-and-laws.md, debt #1's oracle
half; the ablation half runs elsewhere).  This module is the
independent oracle: it verifies the pins WITHOUT the dup rule and
WITHOUT the stored normal.

The signal
----------

A skip slot has no words in the file, so its coordinates cannot be read
directly — the refuted hypotheses (geometry/curves.py docstring) rule
out every hidden coordinate source.  What an oracle can still test is
WHICH written element the law picked.  A facet loop walks a face's
boundary ring; the ring's written points tile boundary curves the
writer recorded separately as ``33 3X`` records.  So each skip
position carries an independent constraint, derived without the dup
rule:

- constraint side (no law anywhere): the nearest written elements on
  both sides of the skip along the loop, and the ``33 3X`` curves they
  lie on — parsed by the canonical walker
  (:func:`catpart.brep.curves.iter_curve_records`), decoded by the
  shipped law-checked accessors, at :data:`curves.R_TOL` (the stage-4a
  cross-check tolerance — not the battery's ``PLANE_TOL``);
- tested side (the law's claim only): the pinned point must lie on
  those curves.

A wrong pin — the law grabbing a written element that is a copy of a
DIFFERENT vertex — lands off the skip's boundary curves and measures
``violated``.  A pin to another copy of the SAME vertex has identical
coordinates and is undetectable, and irrelevant: the emitted
coordinates are the same.

Per-skip verdicts
-----------------

- ``verified`` — the pin lies on a curve BOTH written neighbors lie on
  (the strict form: a mid-curve skip);
- ``verified-corner`` — the strict intersection is empty and the pin
  lies on a curve at least one neighbor lies on (a real corner: the
  skip's vertex is the meeting point of two curves, so it lies on each
  while the neighbors may share none);
- ``violated`` — the neighbors carry curve memberships and the pin is
  on none of them;
- ``undecided`` — no written neighbor lies on any record (B-spline-only
  boundaries, or no records at all), or the loop is shorter than 3;
- ``unpinnable`` — the law itself fails the loop closed (no preceding
  written element); the weld never emits these: counted, not scored.

Secondary signals: the ``coincident-neighbor`` flag (the pin equals an
immediate loop neighbor's coordinates — consistent both with the
writer's degenerate-quad convention and with a one-step-off pin, so it
is reported, never auto-scored either way) and the cross-loop slot
consistency (the same skip slot referenced by several loops gives
independent constraints; a slot ``verified`` in one loop and
``violated`` in another is a ``slot-conflict`` — impossible under the
law unless one loop's constraint is wrong, so it is measured and
named).

What this does NOT discriminate
-------------------------------

- bit-exactness: passing means the pin is CONSISTENT with the skip's
  boundary geometry, not proven identical to the writer's vertex — no
  independent per-slot coordinate source exists;
- ``33 37``/``33 33`` records carry no plane normal, so the circle
  constraint is the spherical shell ``||p - c| - |r|| <= tol``, weaker
  than true curve membership (the midring's direction pair is in-plane
  but the plane itself is unknown); the line constraint is the segment
  ``P -> P+Q`` only, and only when the G2 laws hold (``p_rep_ok`` and
  ``length_ok`` — the same gate the display applies; a law-failing
  record's field roles are open, so it constrains nothing);
- an adjacent-step pin (the neighboring ring point on the same curve)
  passes the curve test; the ``coincident-neighbor`` flag catches the
  degenerate special case, but a general one-step-off pin on a coarse
  ring sits inside the oracle's blind spot at ring-spacing scale;
- records are parsed over the whole file body, so a foreign record can
  in principle contribute a constraint — self-guarded: a curve only
  constrains a skip whose own written neighbors lie on it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from catpart.brep import curves as brep_curves
from catpart.geometry import curves
from catpart.geometry.errors import ExportError
from catpart.geometry.vote import dup_pin_map

#: Tolerance of the curve constraints: the stage-4a cross-check's
#: |distance - |r||| bound (f32 rounding), NOT the battery's PLANE_TOL.
CURVE_TOL = curves.R_TOL

#: |pin - neighbor| below which the pin coincides with the neighbor's
#: coordinates (bit-scale: the pins are copies of f32 words).
COINCIDENT_TOL = 1e-9

VERIFIED = "verified"
CORNER = "verified-corner"
VIOLATED = "violated"
UNDECIDED = "undecided"
UNPINNABLE = "unpinnable"

#: The loop verdict classes (report CSVs carry them in this order).
LOOP_VERDICTS = (VERIFIED, CORNER, "partial", VIOLATED, UNDECIDED, UNPINNABLE)


@dataclass
class SkipVerdict:
    """One skip position inside one loop."""

    slot: int
    verdict: str
    coincident_neighbor: bool = False
    skip_run: int = 1
    strict_curves: int = 0
    reason: str = ""


def curve_set(records, data):
    """The circle/line constraints behind the parsed ``33 3X`` records.

    ``records`` is :func:`catpart.brep.curves.iter_curve_records`
    output and ``data`` the full buffer (``decode_line`` reads the
    40-B block by offset).  A record that fails its decoder or whose
    G2 laws fail constrains nothing (its field roles are open).  A
    circle or midring yields the shell constraint
    ``("circle", (center, |r|))``; a law-holding line yields
    ``("line", (P, Q))`` whose segment spans ``P -> P+Q``.
    """
    out = []
    for rec in records:
        if rec.family == brep_curves.FAMILY_LINE:
            try:
                seg = brep_curves.decode_line(rec, data)
            except ExportError:
                continue
            if not (seg.p_rep_ok and seg.length_ok):
                continue
            f = seg.floats
            out.append(("line", ((f[0], f[1], f[2]), (f[3], f[4], f[5]))))
            continue
        arc = None
        if rec.family == brep_curves.FAMILY_CIRCLE:
            try:
                arc = brep_curves.decode_circle(rec)
            except ExportError:
                continue
        elif rec.family == brep_curves.FAMILY_MIDRING:
            try:
                arc = brep_curves.decode_midring(rec)
            except ExportError:
                continue
        if arc is not None:
            out.append(("circle", (arc.center, abs(arc.radius))))
    return out


def _on_circle(p, g, tol):
    (cx, cy, cz), r = g
    d = math.sqrt((p[0] - cx) ** 2 + (p[1] - cy) ** 2 + (p[2] - cz) ** 2)
    return abs(d - r) <= tol


def _on_line(p, seg, tol):
    (ax, ay, az), (qx, qy, qz) = seg
    bx, by, bz = ax + qx, ay + qy, az + qz
    vx, vy, vz = bx - ax, by - ay, bz - az
    wx, wy, wz = p[0] - ax, p[1] - ay, p[2] - az
    l2 = vx * vx + vy * vy + vz * vz
    if l2 == 0.0:
        return math.sqrt(wx * wx + wy * wy + wz * wz) <= tol
    t = (wx * vx + wy * vy + wz * vz) / l2
    t = max(0.0, min(1.0, t))
    dx, dy, dz = wx - t * vx, wy - t * vy, wz - t * vz
    return math.sqrt(dx * dx + dy * dy + dz * dz) <= tol


def _memberships(pt, cset, tol):
    """The curves ``pt`` lies on (within ``tol``)."""
    return [
        (kind, g)
        for kind, g in cset
        if (_on_circle(pt, g, tol) if kind == "circle" else _on_line(pt, g, tol))
    ]


def _nearest_written(loop, elements, start, step):
    """Steps to the nearest loop position with written coordinates,
    walking cyclically from ``start`` in ``step`` direction
    (``None`` when every other position is a skip)."""
    n = len(loop)
    for k in range(1, n):
        if elements[loop[(start + step * k) % n]][1] is not None:
            return k
    return None


def _coincident(a, b):
    return (
        math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)
        <= COINCIDENT_TOL
    )


def classify_loop_skips(loop, elements, pins, cset, tol=CURVE_TOL):
    """Per-skip verdicts for one loop (its skip positions only).

    ``pins`` is :func:`curves.pin_skips` output (the law's coordinates,
    the tested side).  The constraint side reads only ``elements`` (the
    written words) and ``cset`` (the raw-byte records).
    """
    n = len(loop)
    out = []
    if n < 3:
        return out
    for i, r in enumerate(loop):
        if elements[r][1] is not None:
            continue
        pin = pins.get(r)
        if pin is None:
            out.append(
                SkipVerdict(r, UNPINNABLE, reason="no preceding written element")
            )
            continue
        k_back = _nearest_written(loop, elements, i, -1)
        k_fwd = _nearest_written(loop, elements, i, +1)
        if k_back is None or k_fwd is None:
            out.append(
                SkipVerdict(
                    r,
                    UNDECIDED,
                    skip_run=n,
                    reason="all-skip loop: no written neighbor",
                )
            )
            continue
        run = (k_back - 1) + (k_fwd - 1) + 1
        p_back = elements[loop[(i - k_back) % n]][1]
        p_fwd = elements[loop[(i + k_fwd) % n]][1]
        coincident = _coincident(pin, p_back) or _coincident(pin, p_fwd)
        m_back = set(_memberships(p_back, cset, tol))
        m_fwd = set(_memberships(p_fwd, cset, tol))
        if not m_back and not m_fwd:
            out.append(
                SkipVerdict(
                    r,
                    UNDECIDED,
                    coincident,
                    run,
                    0,
                    "no curve-record coverage on the written neighbors",
                )
            )
            continue
        pin_m = set(_memberships(pin, cset, tol))
        strict = m_back & m_fwd
        if strict and (pin_m & strict):
            out.append(SkipVerdict(r, VERIFIED, coincident, run, len(strict), ""))
        elif pin_m & (m_back | m_fwd):
            out.append(
                SkipVerdict(
                    r,
                    CORNER,
                    coincident,
                    run,
                    len(strict),
                    "pin on one neighbor's curve only (corner form)",
                )
            )
        else:
            out.append(
                SkipVerdict(
                    r,
                    VIOLATED,
                    coincident,
                    run,
                    len(strict),
                    "pin off every curve the written neighbors lie on",
                )
            )
    return out


def verify_loop(normal, loop, elements, pins, cset, tol=CURVE_TOL):
    """One dropped loop's oracle verdict.

    The battery class it would face is computed alongside for the
    cross-tab only (the shipped gate — no part of the oracle's
    decision)."""
    if dup_pin_map(elements, loop) is None:
        return {
            "verdict": UNPINNABLE,
            "skips": [],
            "counts": {v: 0 for v in LOOP_VERDICTS},
            "battery": "unpinnable",
            "n_refs": len(loop),
        }
    sv = classify_loop_skips(loop, elements, pins, cset, tol)
    counts = {v: 0 for v in LOOP_VERDICTS}
    for s in sv:
        counts[s.verdict] += 1
    decidable = counts[VERIFIED] + counts[CORNER]
    if counts[VIOLATED]:
        verdict = VIOLATED
    elif decidable == 0:
        verdict = UNDECIDED
    elif counts[UNDECIDED] or counts[CORNER]:
        verdict = "partial"
    else:
        verdict = VERIFIED
    if normal is None:
        battery = "normal-less"
    else:
        pts = curves.loop_pinned_points(loop, elements, pins)
        ok = pts is not None and curves.loop_is_battery_supported(normal, pts)
        battery = "coplanar" if ok else "nonplanar"
    return {
        "verdict": verdict,
        "skips": sv,
        "counts": counts,
        "battery": battery,
        "n_refs": len(loop),
    }


def verify_reps(reps, cset, tol=CURVE_TOL):
    """All dropped loops over the captured reps, plus cross-loop slots.

    ``reps`` is a list of ``(mk, normal, loop, elements, pins)`` rows —
    one per dropped loop of each unique element space.  Returns
    ``(loop_rows, slot_map)``: per-loop verdict dicts (with ``mk`` and
    ``normal`` attached) and ``{slot: {verdict: count}}`` over the skip
    verdicts — the cross-loop consistency signal.
    """
    loop_rows = []
    slot_map: dict[int, dict[str, int]] = {}
    for mk, normal, loop, elements, pins in reps:
        row = verify_loop(normal, loop, elements, pins, cset, tol)
        row["mk"] = mk
        row["normal"] = normal
        loop_rows.append(row)
        for s in row["skips"]:
            slot_map.setdefault(s.slot, {}).setdefault(s.verdict, 0)
            slot_map[s.slot][s.verdict] += 1
    return loop_rows, slot_map


def slot_classes(slot_map):
    """The cross-loop slot consistency classes.

    ``consistent`` — no referencing loop's verdict is ``violated`` and
    at least one is decidable; ``conflict`` — the same slot verified in
    one loop and violated in another (impossible under the law unless
    one loop's constraint is wrong); ``violated`` — violated wherever
    decidable; ``undecided`` — never decidable.
    """
    classes = {"consistent": 0, "conflict": 0, "violated": 0, "undecided": 0}
    for counts in slot_map.values():
        if counts.get(VERIFIED) and counts.get(VIOLATED):
            classes["conflict"] += 1
        elif counts.get(VIOLATED):
            classes["violated"] += 1
        elif counts.get(VERIFIED) or counts.get(CORNER):
            classes["consistent"] += 1
        else:
            classes["undecided"] += 1
    return classes


def selftest():
    """The committed synthetic negatives for the discriminating edges.

    Builds raw ``33 3X`` records (the canonical 7-B header layout),
    parses them through :func:`catpart.brep.curves.iter_curve_records`
    and pins the classifier against each verdict class: an on-curve pin
    verifies, an off-circle pin violates, a corner pin takes the corner
    form, an uncovered skip stays undecided, a pin equal to its
    neighbor flags coincident, a law-holding line constrains, an
    off-segment pin violates, and an unpinnable loop fails closed.
    Returns the failures list (empty = pass).
    """
    import struct

    def _rec(fam, declared_len, payload):
        # the canonical 7-B header: <u8 a><u8 b><u16le id><00><u16le len>
        return (
            b"\x02\x00"
            + struct.pack("<H", 7)
            + b"\x00"
            + struct.pack("<H", declared_len)
            + bytes((0x33, fam))
            + payload
        )

    def _circle_rec(cx, cy, cz, r):
        return _rec(
            brep_curves.FAMILY_CIRCLE, 18, struct.pack(">4f", cx, cy, cz, r) + b"\x00\x00"
        )

    def _line_rec(p, q):
        norm = math.sqrt(q[0] ** 2 + q[1] ** 2 + q[2] ** 2)
        block = struct.pack("<10f", *p, *q, *p, norm)
        return _rec(brep_curves.FAMILY_LINE, 2, block)

    data = _circle_rec(0.0, 0.0, 0.0, 10.0) + _line_rec((100.0, 0.0, 0.0), (0.0, 20.0, 0.0))
    records = brep_curves.iter_curve_records(data, 0, len(data))
    cset = curve_set(records, data)
    failures = []

    def _check(name, got, want):
        if got != want:
            failures.append(f"{name}: got {got!r}, want {want!r}")

    _check("curve set size", len(cset), 2)

    # Written ring on the r=10 circle (45-degree steps, z=0); slot 4 is
    # the skip whose law-pin (the preceding write, bit-exact copy) is
    # ring[3] — on the circle.
    ring = [
        (10.0, 0.0, 0.0),
        (7.0710678, 7.0710678, 0.0),
        (0.0, 10.0, 0.0),
        (-7.0710678, 7.0710678, 0.0),
    ]
    els = [(0, tuple(p)) for p in ring] + [(1, None), (0, tuple(ring[3]))]
    pins, _kinds = curves.pin_skips(els)
    sv = classify_loop_skips([3, 4, 0, 1], els, pins, cset)
    _check("on-circle pin", [s.verdict for s in sv], [VERIFIED])
    _check("on-circle strict", sv[0].strict_curves >= 1, True)

    # The off-circle pin: the law grabbed the wrong written element —
    # the skip's PRECEDING write (bit-exact copy, region slot 3) is off
    # the circle while both loop neighbors stay on it.
    els_bad = (
        [(0, tuple(p)) for p in ring[:3]]
        + [(0, (10.0, 10.0, 0.0)), (1, None), (0, tuple(ring[3]))]
    )
    pins_bad, _ = curves.pin_skips(els_bad)
    sv = classify_loop_skips([5, 4, 0, 2], els_bad, pins_bad, cset)
    _check("off-circle pin", [s.verdict for s in sv], [VIOLATED])

    # The corner form: the two neighbors lie on DIFFERENT curves and
    # share none; the pin (region slot 1, a line point) lies on one of
    # them.  The loop walks circle-point, skip, line-point, pin,
    # circle-point.
    els_corner = [
        (0, (10.0, 0.0, 0.0)),
        (0, (100.0, 0.0, 0.0)),
        (1, None),
        (0, (100.0, 20.0, 0.0)),
        (0, (-7.0710678, 7.0710678, 0.0)),
    ]
    pins_c, _ = curves.pin_skips(els_corner)
    sv = classify_loop_skips([0, 2, 3, 1, 4], els_corner, pins_c, cset)
    _check("corner pin", [s.verdict for s in sv], [CORNER])

    # Undecided: the neighbors lie on no record.
    els_open = [
        (0, (500.0, 500.0, 500.0)),
        (1, None),
        (0, (600.0, 500.0, 500.0)),
        (0, (700.0, 500.0, 500.0)),
    ]
    pins_o, _ = curves.pin_skips(els_open)
    sv = classify_loop_skips([0, 1, 2, 3], els_open, pins_o, cset)
    _check("uncovered skip", [s.verdict for s in sv], [UNDECIDED])

    # Coincident neighbor: the pin equals the next written neighbor's
    # coordinates (the degenerate-quad ambiguity) — verified here (it
    # is on the circle) and flagged.
    els_coin = [
        (0, (10.0, 0.0, 0.0)),
        (1, None),
        (0, (0.0, 10.0, 0.0)),
        (0, (-7.0710678, 7.0710678, 0.0)),
    ]
    pins_coin, _ = curves.pin_skips(els_coin)
    sv = classify_loop_skips([0, 1, 2, 3], els_coin, pins_coin, cset)
    _check("coincident verified", [s.verdict for s in sv], [VERIFIED])
    _check("coincident flag", sv[0].coincident_neighbor, True)

    # Line constraint: a written mid-segment point and a skip pinned to
    # another point of the same segment verify; an off-segment pin
    # violates.
    els_line = [
        (0, (100.0, 0.0, 0.0)),
        (0, (100.0, 10.0, 0.0)),
        (1, None),
        (0, (100.0, 20.0, 0.0)),
    ]
    pins_l, _ = curves.pin_skips(els_line)
    sv = classify_loop_skips([0, 1, 2, 3], els_line, pins_l, cset)
    _check("on-line pin", [s.verdict for s in sv], [VERIFIED])
    els_line_bad = [
        (0, (100.0, 0.0, 0.0)),
        (0, (100.0, 5.0, 5.0)),
        (1, None),
        (0, (100.0, 20.0, 0.0)),
    ]
    pins_lb, _ = curves.pin_skips(els_line_bad)
    sv = classify_loop_skips([0, 2, 3, 1], els_line_bad, pins_lb, cset)
    _check("off-line pin", [s.verdict for s in sv], [VIOLATED])

    # Unpinnable: the skip at slot 0 has no preceding write — the law
    # fails the loop closed (dup_pin_map None) and the oracle does not
    # score it.
    els_un = [(1, None), (0, (10.0, 0.0, 0.0)), (0, (0.0, 10.0, 0.0))]
    pins_u, _ = curves.pin_skips(els_un)
    row = verify_loop(None, [0, 1, 2], els_un, pins_u, cset)
    _check("unpinnable loop", row["verdict"], UNPINNABLE)

    return failures
