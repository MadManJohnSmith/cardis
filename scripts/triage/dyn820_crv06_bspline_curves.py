#!/usr/bin/env python3
"""dyn-820 (N-302, #828): CRV-06 reopening census on store curve records.

CRV-06 (NURBS/B-spline curve) was closed as a documented negative on "zero
knot/weight payload signatures" in the CGMGeom region (BR5-06d).  This census
asks the same question of the store records that exist now:

* every ``33 3X`` curve record that ``catpart.brep.curves.iter_curve_records``
  walks (families 0x32, 0x33, 0x36, 0x37, 0x38), located exactly as
  ``catpart.brep.curve_index.extract_store_curves`` does;
* every E5 record (``catpart.geometry.e5_planar._record_index``), which
  includes the edge p-curve records of #824 (0x96, 0x97, 0xa0).

Detector.  A *knot lane* is the E5 B-spline lane grammar measured on the
0xe7 surface record (``docs/evidence/2026-11-22-e5-class-table.md``): five
u32 ``(degree, a, b, n, q)`` with ``1 <= degree <= 15``, ``a, b, q <= 16``,
``2 <= n <= 512``, then ``n`` strictly increasing finite f64 knots
(``|k| < 1e7``), then ``n`` u32 multiplicities ``1 <= m <= degree + 1`` with
``sum(m) - degree - 1 >= degree + 1`` poles.  The lane is searched at every
start offset below 48 (64 for a ``33 3X`` payload) of the record body (the
payload after its references).  A record "carries a lane" when one start
offset satisfies the grammar.

Per-class layouts (measured here, each a closure law on the record length):

* 0x82: lane at 0, ``00 00`` marker, ``P`` 3D f64 poles, 37-byte tail;
* 0xaa: lane at 2, ``P`` 2D f64 poles, 37-byte tail (a p-curve: one
  reference, its surface);
* 0x78: lane at 0 with degree 5 and multiplicities ``(6, 3, ..., 3, 6)``,
  u16 ``n``, grouped f64 ``x, y, z, dx, dy, dz`` at the knots, u16 flag 1,
  ``d2x, d2y, d2z``, and the ``(0.0, T)`` trailer with ``T`` the last knot:
  the 3D twin of the 0xa0 quintic Hermite p-curve;
* 0xa0: ``catpart.geometry.e5_planar._spline_a0`` (read, never changed).

Independent check (vertex agreement).  For every edge-use (class 0xff,
``curve, v0, v1, start, end``) each form its curve record lists that the
start/end parameter records key is evaluated at its start and end values
(start -> ``v0``, end -> ``v1``): 0x96 lines on their plane, cylinder, cone
or 0xd2 surface (the N-254 maps), 0xa0/0xaa p-curves on the same maps,
0x82/0x78 directly in 3D.  A point is compared with the nearest point that a
form of a *different* curve record puts on the same vertex.  Spline parameters
are read "local" (the segment's left knot plus the stored value, the
e5_planar law) and, for 0x82/0xaa, also "global" (the stored value alone).
Agreement within ``1e-6`` mm (the dyn-140 kind-1 seam tolerance, unchanged)
is the pass.

What the census does NOT discriminate: the lane detector finds the E5 lane
grammar only (a B-spline written in another grammar, or in the a5-family
frames, is not looked for); the vertex test covers only vertices that a form
of another edge also evaluates; a record's semantic role (edge curve, sweep
data) is read from the classes that reference it, which is an inference.

Usage::

    PYTHONPATH=src python3 scripts/triage/dyn820_crv06_bspline_curves.py \\
        --corpus-root /path/to/corpus-root          # writes the CSV family
    python3 scripts/triage/dyn820_crv06_bspline_curves.py --check
    python3 scripts/triage/dyn820_crv06_bspline_curves.py --selftest
"""

from __future__ import annotations

import argparse
import bisect
import collections
import csv
import hashlib
import math
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CENSUS_FILES = ROOT / "docs/evidence/data/brep-census-files.csv"
DATA = ROOT / "docs/evidence/data"

KINDS_CSV = "dyn-820-crv06-kinds.csv"
SHAPES_CSV = "dyn-820-crv06-shapes.csv"
VERTEX_CSV = "dyn-820-crv06-vertex.csv"
FILES_CSV = "dyn-820-crv06-files.csv"
CLAIMS_CSV = "dyn-820-crv06-claims.csv"
A0_CSV = "dyn-820-crv06-a0-stages.csv"

# Record kinds.
PCURVE96 = 0x96
ARC97 = 0x97
SPLINE_A0 = 0xA0
BSPLINE_2D = 0xAA
BSPLINE_3D = 0x82
HERMITE_3D = 0x78
EDGE_PCURVES = (PCURVE96, ARC97, SPLINE_A0)  # the #824 kinds
CURVE_KINDS = (SPLINE_A0, BSPLINE_2D, BSPLINE_3D, HERMITE_3D)
CURVE_3D = (BSPLINE_3D, HERMITE_3D)
REFERENCE_KINDS = (PCURVE96, SPLINE_A0, BSPLINE_2D, BSPLINE_3D, HERMITE_3D)

LANE_SEARCH_E5 = 48
LANE_SEARCH_C33 = 64
MAX_DEGREE = 15
MAX_SLOT = 16
MAX_KNOTS = 512
MAX_KNOT = 1e7
TAIL_82 = 37
TAIL_AA = 37
PAIR_TOLERANCE = 1e-6  # dyn-140 kind-1 seam tolerance (mm), unchanged
DOMAIN_SLACK = 1e-9
CONFIRMED_BAR = 0.98
CONFIRMED_MIN_OBS = 30

KIND_COLUMNS = (
    "scope",
    "kind",
    "records",
    "files",
    "lane_records",
    "lane_files",
    "layout_records",
    "referrers",
)
SHAPE_COLUMNS = ("kind", "degree", "knots", "poles", "records", "files")
VERTEX_COLUMNS = (
    "kind",
    "surface_class",
    "reading",
    "reference_kind",
    "checks",
    "files",
    "le_tol",
    "le_1e-3",
    "gt_1e-3",
    "rate_le_tol",
    "worst_mm",
)
A0_COLUMNS = ("stage", "records", "files")
FILE_COLUMNS = (
    "sha256",
    "l2_status",
    "n_0x82",
    "n_0x82_layout",
    "n_0x78",
    "n_0x78_layout",
    "n_0xaa",
    "n_0xaa_layout",
    "n_0xa0",
    "n_0xa0_layout",
)
CLAIM_COLUMNS = (
    "claim",
    "statement",
    "scope",
    "observations",
    "passes",
    "rate",
    "label",
    "note",
)


# --- pure helpers (exercised by --selftest) ---------------------------------


def hexclass(value) -> str:
    return f"0x{value:02x}"


def fmt_rate(passes: int, observations: int) -> str:
    return f"{passes / observations:.6f}" if observations else ""


def label_for(passes: int, observations: int) -> str:
    """ADR-0009 label of a law: confirmed at >= 0.98 on >= 30 observations."""
    if observations == 0:
        return "unknown"
    if passes == 0:
        return "negative"
    if observations >= CONFIRMED_MIN_OBS and passes / observations >= CONFIRMED_BAR:
        return "confirmed"
    return "candidate"


def lane_at(body: bytes, start: int):
    """The E5 knot lane at ``start``: (degree, knots, mults, poles, end)."""
    if start < 0 or start + 20 > len(body):
        return None
    degree, slot_a, slot_b, count, slot_q = struct.unpack_from("<5I", body, start)
    if not (
        1 <= degree <= MAX_DEGREE
        and slot_a <= MAX_SLOT
        and slot_b <= MAX_SLOT
        and slot_q <= MAX_SLOT
        and 2 <= count <= MAX_KNOTS
    ):
        return None
    end = start + 20 + 12 * count
    if end > len(body):
        return None
    knots = struct.unpack_from(f"<{count}d", body, start + 20)
    if not all(math.isfinite(k) and abs(k) < MAX_KNOT for k in knots):
        return None
    if any(knots[i] >= knots[i + 1] for i in range(count - 1)):
        return None
    mults = struct.unpack_from(f"<{count}I", body, start + 20 + 8 * count)
    if not all(1 <= m <= degree + 1 for m in mults):
        return None
    poles = sum(mults) - degree - 1
    if poles < degree + 1:
        return None
    return degree, knots, mults, poles, end


def find_lane(body: bytes, search: int):
    """First start offset below ``search`` where a knot lane parses."""
    for start in range(min(search, max(0, len(body) - 19))):
        lane = lane_at(body, start)
        if lane is not None:
            return start, lane
    return None


def parse_bspline_3d(body: bytes):
    """0x82: (degree, knots, mults, 3D poles) or None."""
    lane = lane_at(body, 0)
    if lane is None:
        return None
    degree, knots, mults, poles, end = lane
    if len(body) != end + 2 + 24 * poles + TAIL_82 or body[end : end + 2] != b"\x00\x00":
        return None
    net = [struct.unpack_from("<3d", body, end + 2 + 24 * i) for i in range(poles)]
    if not all(math.isfinite(c) for pole in net for c in pole):
        return None
    return degree, knots, mults, net


def parse_bspline_2d(body: bytes):
    """0xaa: (degree, knots, mults, 2D poles) or None."""
    lane = lane_at(body, 2)
    if lane is None or body[:2] != b"\x00\x00":
        return None
    degree, knots, mults, poles, end = lane
    if len(body) != end + 16 * poles + TAIL_AA:
        return None
    net = [struct.unpack_from("<2d", body, end + 16 * i) for i in range(poles)]
    if not all(math.isfinite(c) for pole in net for c in pole):
        return None
    return degree, knots, mults, net


def parse_hermite_3d(body: bytes):
    """0x78: (knots, values[3n x 2], accelerations) in the 0xa0 grammar, or None."""
    lane = lane_at(body, 0)
    if lane is None:
        return None
    degree, knots, mults, _poles, end = lane
    count = len(knots)
    if (
        degree != 5
        or mults != (6,) + (3,) * (count - 2) + (6,)
        or len(body) != end + 72 * count + 20
        or struct.unpack_from("<H", body, end)[0] != count
        or struct.unpack_from("<H", body, end + 2 + 48 * count)[0] != 1
        or struct.unpack_from("<2d", body, len(body) - 16) != (0.0, knots[-1])
    ):
        return None
    values = struct.unpack_from(f"<{6 * count}d", body, end + 2)
    accelerations = struct.unpack_from(f"<{3 * count}d", body, end + 4 + 48 * count)
    if not all(math.isfinite(v) for v in (*values, *accelerations)):
        return None
    return knots, values, accelerations


A0_STAGES = ("parsed", "references", "shape", "knots", "multiplicities", "flag", "trailer-subrange", "trailer-other", "values")


def a0_stage(remainder: bytes, ref_count: int) -> str:
    """First ``_spline_a0`` stage that a 0xa0 record fails, or ``parsed``.

    The stages replay the decoder's checks in its order; ``trailer-subrange``
    is a record whose closing ``(t0, t1)`` pair is not ``(0.0, T)`` but an
    increasing pair inside ``[0, T]``, which the decoder reads since #820.
    --selftest pins the ``parsed`` stage to the decoder itself.
    """
    if ref_count != 1:
        return "references"
    if len(remainder) < 42:
        return "shape"
    head = struct.unpack_from("<7I", remainder, 0)
    count = head[3]
    if head != (5, 0, 0, count, 0, 0, 0) or count < 2 or len(remainder) != 42 + 60 * count:
        return "shape"
    knots = (0.0,) + struct.unpack_from(f"<{count - 1}d", remainder, 28)
    if not all(math.isfinite(k) and 0.0 < k < 1e6 for k in knots[1:]) or any(
        knots[i] >= knots[i + 1] for i in range(count - 1)
    ):
        return "knots"
    mults = struct.unpack_from(f"<{count + 1}I", remainder, 28 + 8 * (count - 1))
    if mults != (6,) + (3,) * (count - 2) + (6, count):
        return "multiplicities"
    start = 24 + 12 * count
    if struct.unpack_from("<H", remainder, start + 32 * count)[0] != 1:
        return "flag"
    values = struct.unpack_from(f"<{4 * count}d", remainder, start)
    accelerations = struct.unpack_from(f"<{2 * count}d", remainder, start + 32 * count + 2)
    t0, t1 = struct.unpack_from("<2d", remainder, len(remainder) - 16)
    if (t0, t1) != (0.0, knots[-1]):
        if math.isfinite(t0) and math.isfinite(t1) and 0.0 <= t0 < t1 <= knots[-1]:
            return "trailer-subrange"
        return "trailer-other"
    if not all(math.isfinite(v) for v in (*values, *accelerations)):
        return "values"
    return "parsed"


def quintic_coeffs(p0, p1, m0, m1, a0, a1, h):
    """Quintic in s = (t - t0) / h matching value, slope, curvature at both ends.

    The same algebra as ``e5_planar._quintic_coeffs`` (kept local so the
    selftest runs without the package); --selftest compares the two.
    """
    c0 = p0
    c1 = h * m0
    c2 = h * h * a0 / 2.0
    r0 = p1 - c0 - c1 - c2
    r1 = h * m1 - c1 - 2.0 * c2
    r2 = h * h * a1 - 2.0 * c2
    s1 = r1 - 3.0 * r0
    s2 = r2 - 6.0 * r0
    c5 = (s2 - 6.0 * s1) / 2.0
    c4 = s1 - 2.0 * c5
    c3 = r0 - c4 - c5
    return c0, c1, c2, c3, c4, c5


def hermite_eval(knots, lanes, parameter):
    """Evaluate a grouped-array Hermite curve; ``lanes`` = (values, d1, d2) per axis."""
    index = min(max(bisect.bisect_right(knots, parameter) - 1, 0), len(knots) - 2)
    h = knots[index + 1] - knots[index]
    fraction = (parameter - knots[index]) / h
    out = []
    for values, slopes, curvatures in lanes:
        coeffs = quintic_coeffs(
            values[index],
            values[index + 1],
            slopes[index],
            slopes[index + 1],
            curvatures[index],
            curvatures[index + 1],
            h,
        )
        acc = coeffs[5]
        for coeff in reversed(coeffs[:-1]):
            acc = acc * fraction + coeff
        out.append(acc)
    return tuple(out)


def hermite_3d_lanes(parsed):
    knots, values, accelerations = parsed
    n = len(knots)
    return [
        (values[axis * n : (axis + 1) * n], values[(3 + axis) * n : (4 + axis) * n], accelerations[axis * n : (axis + 1) * n])
        for axis in range(3)
    ]


def residual_bin(distance: float) -> str:
    if distance <= PAIR_TOLERANCE:
        return "le_tol"
    if distance <= 1e-3:
        return "le_1e-3"
    return "gt_1e-3"


def in_domain(knots, value: float) -> bool:
    return knots[0] - DOMAIN_SLACK <= value <= knots[-1] + DOMAIN_SLACK


# --- corpus side -------------------------------------------------------------


def _modules():
    sys.path.insert(0, str(ROOT / "src"))
    from catpart.brep import curve_index, curves, spline_geometry
    from catpart.geometry import e5_planar

    return e5_planar, curves, curve_index, spline_geometry


def _surface_point(E, records, surface_id, u, v):
    """The N-254 surface maps (plane, cylinder, cone, 0xd2), read-only."""
    record = records.get(surface_id)
    if record is None:
        return None
    surface_class, payload = record
    if surface_class == E.PLANE:
        point = E._plane_point(payload, u, v)
    elif surface_class == E.CYLINDER:
        basis = E._cylinder_basis(payload)
        point = None if basis is None else E._cylinder_point(basis, u, v)
    elif surface_class == E.CONE:
        basis = E._cone_basis(payload)
        point = None if basis is None else E._cone_point(basis, u, v)
    elif surface_class == E.EXTRUSION:
        basis = E._d2_basis(records, surface_id)
        point = None if basis is None else E._d2_point(basis, u, v)
    else:
        return None
    if point is None or not all(math.isfinite(c) for c in point):
        return None
    return point


def _forms(E, records, curve_id, depth=0):
    """Leaf forms listed by a curve record (composites flattened, depth 3)."""
    record = records.get(curve_id)
    if record is None or record[0] not in (E.CURVE, E.CIRCLE_CURVE, E.COMPOSITE_CURVE):
        return []
    refs = E._references(record[1])
    if refs is None:
        return []
    out = []
    for ref_id in refs[0]:
        sub = records.get(ref_id)
        if sub is not None and sub[0] in (E.CURVE, E.CIRCLE_CURVE, E.COMPOSITE_CURVE) and depth < 3:
            out.extend(_forms(E, records, ref_id, depth + 1))
        elif ref_id not in out:
            out.append(ref_id)
    return out


def census_c33(curves, curve_index, data):
    spans = curve_index._store_spans(data)
    walked = []
    for lo, hi in spans:
        walked.extend(curves.iter_curve_records(data, lo, hi))
    if not walked:
        walked = list(curves.iter_curve_records(data, 0, len(data)))
    counts = collections.Counter()
    lanes = collections.Counter()
    for rec in walked:
        counts[rec.family] += 1
        if find_lane(rec.payload, LANE_SEARCH_C33) is not None:
            lanes[rec.family] += 1
    return counts, lanes


def census_e5(E, SG, records):
    counts = collections.Counter()
    lanes = collections.Counter()
    layout = collections.Counter()
    shapes = collections.Counter()
    referrers = collections.Counter()
    a0_stages = collections.Counter()
    evaluators = {}
    for record_id in sorted(records):
        record_class, payload = records[record_id]
        counts[record_class] += 1
        refs = E._references(payload)
        body = payload[refs[1] :] if refs is not None else payload
        if record_class == SPLINE_A0:
            a0_stages[a0_stage(body, len(refs[0])) if refs is not None else "references"] += 1
        if find_lane(body, LANE_SEARCH_E5) is not None:
            lanes[record_class] += 1
        if refs is not None:
            for ref_id in refs[0]:
                target = records.get(ref_id)
                if target is not None and target[0] in CURVE_KINDS:
                    referrers[(target[0], record_class)] += 1
        if record_class not in CURVE_KINDS or refs is None:
            continue
        if record_class == BSPLINE_3D and not refs[0]:
            parsed = parse_bspline_3d(body)
            if parsed is not None:
                degree, knots, mults, net = parsed
                params = {"degree": degree, "knots": knots, "multiplicities": mults, "control_points": net}
                evaluators[record_id] = (record_class, knots, None, lambda t, p=params: SG.curve_evaluate(p, t))
                shapes[(record_class, degree, len(knots), len(net))] += 1
        elif record_class == HERMITE_3D and not refs[0]:
            parsed = parse_hermite_3d(body)
            if parsed is not None:
                knots = parsed[0]
                lanes3 = hermite_3d_lanes(parsed)
                evaluators[record_id] = (record_class, knots, None, lambda t, k=knots, la=lanes3: hermite_eval(k, la, t))
                shapes[(record_class, 5, len(knots), 3 * len(knots))] += 1
        elif record_class == BSPLINE_2D and len(refs[0]) == 1:
            parsed = parse_bspline_2d(body)
            if parsed is not None:
                degree, knots, mults, net = parsed
                params = {"degree": degree, "knots": knots, "multiplicities": mults, "control_points": net}
                evaluators[record_id] = (record_class, knots, refs[0][0], lambda t, p=params: SG.curve_evaluate_2d(p, t))
                shapes[(record_class, degree, len(knots), len(net))] += 1
        elif record_class == SPLINE_A0:
            parsed = E._spline_a0(payload)
            if parsed is not None:
                knots, us, vs, dus, dvs, acc_u, acc_v = parsed
                lanes2 = [(us, dus, acc_u), (vs, dvs, acc_v)]
                evaluators[record_id] = (
                    record_class,
                    knots,
                    refs[0][0],
                    lambda t, k=knots, la=lanes2: hermite_eval(k, la, t),
                )
                shapes[(record_class, 5, len(knots), 3 * len(knots))] += 1
        if record_id in evaluators:
            layout[record_class] += 1
    return counts, lanes, layout, shapes, referrers, evaluators, a0_stages


def vertex_check(E, records, evaluators):
    """Vertex agreement (see the module docstring) and the domain law."""
    points = collections.defaultdict(list)  # vertex -> [(kind, form, curve, reading, point)]
    domain = collections.Counter()
    for record_id in sorted(records):
        record_class, payload = records[record_id]
        if record_class != E.EDGE_USE:
            continue
        refs = E._references(payload)
        if refs is None or len(refs[0]) != 5:
            continue
        curve_id, v0, v1, start_id, end_id = refs[0]
        start = records.get(start_id)
        end = records.get(end_id)
        if start is None or end is None or start[0] != E.PARAMETER or end[0] != E.PARAMETER:
            continue
        start_entries = E._parameter_entries(start[1])
        end_entries = E._parameter_entries(end[1])
        if start_entries is None or end_entries is None:
            continue
        for form in _forms(E, records, curve_id):
            if form not in start_entries or form not in end_entries:
                continue
            record = records.get(form)
            if record is None:
                continue
            ends = ((v0, start_entries[form]), (v1, end_entries[form]))
            if record[0] == PCURVE96:
                form_refs = E._references(record[1])
                coeffs = E._pcurve96_coeffs(record[1])
                if form_refs is None or len(form_refs[0]) != 1 or coeffs is None:
                    continue
                for vertex, (value, marker) in ends:
                    if marker != 1:
                        continue
                    point = _surface_point(
                        E, records, form_refs[0][0], coeffs[0] + coeffs[2] * value, coeffs[1] + coeffs[3] * value
                    )
                    if point is not None:
                        points[vertex].append((PCURVE96, form, curve_id, "line", point, ""))
                continue
            if form not in evaluators:
                continue
            kind, knots, surface_id, evaluate = evaluators[form]
            surface = records.get(surface_id) if surface_id is not None else None
            surface_name = "3d" if surface_id is None else hexclass(surface[0]) if surface else "none"
            readings = ("local",) if kind in (SPLINE_A0, HERMITE_3D) else ("local", "global")
            for vertex, (value, marker) in ends:
                local = knots[min(marker - 1, len(knots) - 1)] + value
                if kind in CURVE_3D or kind == BSPLINE_2D:
                    domain[(kind, "checks")] += 1
                    if in_domain(knots, local):
                        domain[(kind, "in_domain")] += 1
                for reading in readings:
                    parameter = local if reading == "local" else value
                    try:
                        point = evaluate(parameter)
                    except (ValueError, ZeroDivisionError, IndexError):
                        continue
                    if surface_id is not None:
                        point = _surface_point(E, records, surface_id, point[0], point[1])
                        if point is None:
                            continue
                    if all(math.isfinite(c) for c in point):
                        points[vertex].append((kind, form, curve_id, reading, point, surface_name))
    results = collections.Counter()
    worst = {}
    for vertex in sorted(points):
        entries = points[vertex]
        for kind, _form, curve_id, reading, point, surface_name in entries:
            if kind == PCURVE96:
                continue
            for reference_kind in REFERENCE_KINDS:
                others = [
                    p
                    for k, _f, c, r, p, _s in entries
                    if k == reference_kind and c != curve_id and r in ("line", "local")
                ]
                if not others:
                    continue
                distance = min(math.dist(point, other) for other in others)
                if not math.isfinite(distance):
                    distance = math.inf
                key = (kind, surface_name, reading, reference_kind)
                results[key + ("checks",)] += 1
                results[key + (residual_bin(distance),)] += 1
                worst[key] = max(worst.get(key, 0.0), distance)
    return results, worst, domain


def _work(item):
    sha, l2_status, local = item
    E, curves, curve_index, SG = _modules()
    data = local.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        return sha, l2_status, "sha-mismatch", None
    c33_counts, c33_lanes = census_c33(curves, curve_index, data)
    try:
        records = E._record_index(data)
    except (IndexError, ValueError, struct.error):
        records = None
    measured = {"c33_counts": c33_counts, "c33_lanes": c33_lanes}
    if records:
        counts, lanes, layout, shapes, referrers, evaluators, a0_stages = census_e5(E, SG, records)
        results, worst, domain = vertex_check(E, records, evaluators)
        measured.update(
            counts=counts,
            lanes=lanes,
            layout=layout,
            shapes=shapes,
            referrers=referrers,
            vertex=results,
            worst=worst,
            domain=domain,
            a0_stages=a0_stages,
        )
    return sha, l2_status, "ok", measured


def build(corpus_root: Path, jobs: int):
    l2 = {}
    with CENSUS_FILES.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["split"] == "dev":
                l2[row["sha256"]] = row["l2_status"]
    items = []
    missing = 0
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["split"] != "dev" or row["kind"] != "part":
                continue  # held-out rows never reach a path
            local = corpus_root / row["local_path"]
            if local.is_file():
                items.append((row["sha256"], l2.get(row["sha256"], ""), local))
            else:
                missing += 1
    items.sort()
    if jobs > 1:
        from multiprocessing import Pool

        with Pool(jobs) as pool:
            results = pool.map(_work, items, chunksize=4)
    else:
        results = [_work(item) for item in items]
    return results, missing


def aggregate(results, missing):
    scan = collections.Counter()
    c33 = collections.Counter()
    c33_files = collections.Counter()
    c33_lanes = collections.Counter()
    c33_lane_files = collections.Counter()
    e5 = collections.Counter()
    e5_files = collections.Counter()
    lanes = collections.Counter()
    lane_files = collections.Counter()
    layout = collections.Counter()
    shapes = collections.Counter()
    shape_files = collections.Counter()
    referrers = collections.Counter()
    vertex = collections.Counter()
    vertex_files = collections.Counter()
    worst = {}
    domain = collections.Counter()
    presence = collections.Counter()
    a0_stages = collections.Counter()
    a0_files = collections.Counter()
    file_rows = []
    for sha, l2_status, state, measured in results:
        scan[state] += 1
        if measured is None:
            continue
        scan[f"l2:{l2_status or 'none'}"] += 1
        for family, n in measured["c33_counts"].items():
            c33[family] += n
            c33_files[family] += 1
        for family, n in measured["c33_lanes"].items():
            c33_lanes[family] += n
            c33_lane_files[family] += 1
        if "counts" not in measured:
            continue
        for kind, n in measured["counts"].items():
            e5[kind] += n
            e5_files[kind] += 1
        for kind, n in measured["lanes"].items():
            lanes[kind] += n
            lane_files[kind] += 1
        layout.update(measured["layout"])
        for key, n in measured["shapes"].items():
            shapes[key] += n
            shape_files[key] += 1
        referrers.update(measured["referrers"])
        for key, n in measured["vertex"].items():
            vertex[key] += n
            if key[-1] == "checks":
                vertex_files[key[:-1]] += 1
        for key, value in measured["worst"].items():
            worst[key] = max(worst.get(key, 0.0), value)
        domain.update(measured["domain"])
        for stage, n in measured["a0_stages"].items():
            a0_stages[stage] += n
            a0_files[stage] += 1
        counts = measured["counts"]
        lay = measured["layout"]
        if any(counts[k] for k in CURVE_KINDS):
            file_rows.append(
                {
                    "sha256": sha,
                    "l2_status": l2_status,
                    "n_0x82": counts[BSPLINE_3D],
                    "n_0x82_layout": lay[BSPLINE_3D],
                    "n_0x78": counts[HERMITE_3D],
                    "n_0x78_layout": lay[HERMITE_3D],
                    "n_0xaa": counts[BSPLINE_2D],
                    "n_0xaa_layout": lay[BSPLINE_2D],
                    "n_0xa0": counts[SPLINE_A0],
                    "n_0xa0_layout": lay[SPLINE_A0],
                }
            )
    file_rows.sort(key=lambda row: row["sha256"])

    kind_rows = []
    for family in sorted(c33):
        kind_rows.append(
            {
                "scope": "c33",
                "kind": f"33 {family:02x}",
                "records": c33[family],
                "files": c33_files[family],
                "lane_records": c33_lanes[family],
                "lane_files": c33_lane_files[family],
                "layout_records": "",
                "referrers": "",
            }
        )
    for kind in sorted(e5):
        if kind not in EDGE_PCURVES and not lanes[kind]:
            continue
        refs = sorted(
            ((record_class, n) for (target, record_class), n in referrers.items() if target == kind),
            key=lambda entry: (-entry[1], entry[0]),
        )
        kind_rows.append(
            {
                "scope": "e5",
                "kind": hexclass(kind),
                "records": e5[kind],
                "files": e5_files[kind],
                "lane_records": lanes[kind],
                "lane_files": lane_files[kind],
                "layout_records": layout[kind] if kind in CURVE_KINDS else "",
                "referrers": ";".join(f"{hexclass(c)}:{n}" for c, n in refs),
            }
        )
    shape_rows = [
        {
            "kind": hexclass(kind),
            "degree": degree,
            "knots": knots,
            "poles": poles,
            "records": shapes[(kind, degree, knots, poles)],
            "files": shape_files[(kind, degree, knots, poles)],
        }
        for kind, degree, knots, poles in sorted(shapes)
    ]
    vertex_rows = []
    for key in sorted({k[:4] for k in vertex}):
        checks = vertex[key + ("checks",)]
        vertex_rows.append(
            {
                "kind": hexclass(key[0]),
                "surface_class": key[1],
                "reading": key[2],
                "reference_kind": hexclass(key[3]),
                "checks": checks,
                "files": vertex_files[key],
                "le_tol": vertex[key + ("le_tol",)],
                "le_1e-3": vertex[key + ("le_1e-3",)],
                "gt_1e-3": vertex[key + ("gt_1e-3",)],
                "rate_le_tol": fmt_rate(vertex[key + ("le_tol",)], checks),
                "worst_mm": repr(worst.get(key, 0.0)),
            }
        )
    for row in file_rows:
        if row["n_0x82_layout"] or row["n_0x78_layout"]:
            presence["dev"] += 1
            if row["l2_status"] == "pass":
                presence["l2"] += 1
        if any(row[f"n_{hexclass(k)}_layout"] for k in CURVE_KINDS):
            presence["any_dev"] += 1
    a0_rows = [
        {"stage": stage, "records": a0_stages[stage], "files": a0_files[stage]}
        for stage in A0_STAGES
        if a0_stages[stage]
    ]
    claims = make_claims(scan, missing, kind_rows, vertex_rows, domain, presence, a0_stages)
    return kind_rows, shape_rows, vertex_rows, file_rows, claims, a0_rows


def _vertex_sum(vertex_rows, kind, reading, field):
    return sum(
        int(row[field])
        for row in vertex_rows
        if row["kind"] == hexclass(kind) and row["reading"] == reading
    )


def make_claims(scan, missing, kind_rows, vertex_rows, domain, presence, a0_stages):
    by_kind = {row["kind"]: row for row in kind_rows}
    files_read = scan["ok"]
    l2_pass = scan["l2:pass"]
    claims = []

    def add(claim, statement, scope, observations, passes, note, label=None):
        claims.append(
            {
                "claim": claim,
                "statement": statement,
                "scope": scope,
                "observations": observations,
                "passes": passes,
                "rate": fmt_rate(passes, observations),
                "label": label or label_for(passes, observations),
                "note": note,
            }
        )

    add(
        "DYN820_files_read",
        "Dev CATParts read and matching their manifest sha256",
        "dev parts",
        files_read + scan["sha-mismatch"] + missing,
        files_read,
        f"missing locally {missing}; sha mismatch {scan['sha-mismatch']}; held-out parts never opened",
        label="confirmed",
    )
    c33_rows = [row for row in kind_rows if row["scope"] == "c33"]
    add(
        "DYN820_c33_knot_lane",
        "walked 33 3X store curve records whose payload carries an E5 knot lane",
        "dev parts",
        sum(int(r["records"]) for r in c33_rows),
        sum(int(r["lane_records"]) for r in c33_rows),
        "families " + ";".join(r["kind"] for r in c33_rows) + "; no 33 3X family carries knots or poles",
    )
    pc = [by_kind[hexclass(k)] for k in (PCURVE96, ARC97)]
    add(
        "DYN820_96_97_knot_lane",
        "0x96 line and 0x97 arc p-curve records that carry an E5 knot lane",
        "dev parts",
        sum(int(r["records"]) for r in pc),
        sum(int(r["lane_records"]) for r in pc),
        "the #824 line and arc kinds are not B-spline records",
    )
    for kind, name, statement in (
        (BSPLINE_3D, "DYN820_82_layout", "0x82 records with no reference that close as lane + 00 00 + 24*P (3D poles) + 37"),
        (HERMITE_3D, "DYN820_78_layout", "0x78 records with no reference that close as the 3D quintic Hermite grammar"),
        (BSPLINE_2D, "DYN820_aa_layout", "0xaa records with one reference that close as 00 00 + lane + 16*P (2D poles) + 37"),
        (SPLINE_A0, "DYN820_a0_layout", "0xa0 records that e5_planar._spline_a0 parses (quintic Hermite p-curve)"),
    ):
        row = by_kind[hexclass(kind)]
        add(name, statement, "dev parts", int(row["records"]), int(row["layout_records"]), f"files {row['files']}")
    a0_total = sum(a0_stages.values())
    add(
        "DYN820_a0_lane_closure",
        "0xa0 records that close the decoder's grammar up to the trailer: parsed, or a (t0, t1) trailer inside [0, T]",
        "dev parts",
        a0_total,
        a0_stages["parsed"] + a0_stages["trailer-subrange"],
        f"trailer-subrange {a0_stages['trailer-subrange']}: _spline_a0 requires (0.0, T); see dyn-820-crv06-a0-stages.csv",
    )
    for kind, name in ((BSPLINE_3D, "DYN820_82_domain"), (HERMITE_3D, "DYN820_78_domain"), (BSPLINE_2D, "DYN820_aa_domain")):
        add(
            name,
            f"edge-use parameter values of {hexclass(kind)} forms (local reading) inside the record's knot domain",
            "dev parts",
            domain[(kind, "checks")],
            domain[(kind, "in_domain")],
            "the edge-use parameter records are separate records from the curve",
        )
    for kind, reading, name in (
        (BSPLINE_3D, "local", "DYN820_82_vertex"),
        (HERMITE_3D, "local", "DYN820_78_vertex"),
        (BSPLINE_2D, "local", "DYN820_aa_vertex"),
        (BSPLINE_2D, "global", "DYN820_aa_vertex_global"),
        (SPLINE_A0, "local", "DYN820_a0_vertex"),
    ):
        observations = _vertex_sum(vertex_rows, kind, reading, "checks")
        add(
            name,
            f"{hexclass(kind)} endpoints ({reading} parameter) within 1e-6 mm of a form of another edge on the same vertex",
            "dev parts",
            observations,
            _vertex_sum(vertex_rows, kind, reading, "le_tol"),
            "one observation per (endpoint, reference kind); see dyn-820-crv06-vertex.csv",
        )
    add(
        "DYN820_crv06_presence_dev",
        "Dev parts with >= 1 3D B-spline curve record that closes its layout (0x82 or 0x78)",
        "dev parts",
        files_read,
        presence["dev"],
        "presence fraction; held-out parts (61) not measured (ADR-0005)",
        label="confirmed",
    )
    add(
        "DYN820_crv06_presence_l2pass_dev",
        "Dev L2-pass parts with >= 1 3D B-spline curve record that closes its layout (0x82 or 0x78)",
        "dev L2-pass parts (brep-census-files.csv)",
        l2_pass,
        presence["l2"],
        "presence fraction; the 56 held-out L2-pass parts of the 1,089 are not measured (ADR-0005)",
        label="confirmed",
    )
    add(
        "DYN820_bspline_curve_presence_dev",
        "Dev parts with >= 1 B-spline curve record of any kind that closes its layout (0x82, 0x78, 0xaa, 0xa0)",
        "dev parts",
        files_read,
        presence["any_dev"],
        "includes 2D p-curves (0xaa, 0xa0)",
        label="confirmed",
    )
    return claims


def write(out_dir: Path, tables) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, columns, rows in zip(
        (KINDS_CSV, SHAPES_CSV, VERTEX_CSV, FILES_CSV, CLAIMS_CSV, A0_CSV),
        (KIND_COLUMNS, SHAPE_COLUMNS, VERTEX_COLUMNS, FILE_COLUMNS, CLAIM_COLUMNS, A0_COLUMNS),
        tables,
        strict=True,
    ):
        with (out_dir / name).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


# --- --check: corpus-free re-derivation ------------------------------------


def _read(out_dir: Path, name: str, columns):
    path = out_dir / name
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        if tuple(header) != columns:
            raise SystemExit(f"{path}: header mismatch")
        rows = []
        for line_no, raw in enumerate(reader, 2):
            if len(raw) != len(columns):
                raise SystemExit(f"{path}:{line_no}: width {len(raw)} != {len(columns)}")
            rows.append(dict(zip(columns, raw, strict=True)))
    return rows


def check(out_dir: Path) -> int:
    kinds = _read(out_dir, KINDS_CSV, KIND_COLUMNS)
    shapes = _read(out_dir, SHAPES_CSV, SHAPE_COLUMNS)
    vertex = _read(out_dir, VERTEX_CSV, VERTEX_COLUMNS)
    files = _read(out_dir, FILES_CSV, FILE_COLUMNS)
    claims = _read(out_dir, CLAIMS_CSV, CLAIM_COLUMNS)
    a0_rows = _read(out_dir, A0_CSV, A0_COLUMNS)
    problems = []

    def expect(label, got, want):
        if got != want:
            problems.append(f"{label}: {got} != {want}")

    by_kind = {row["kind"]: row for row in kinds}
    claim_by_id = {row["claim"]: row for row in claims}
    expect("claims unique", len(claim_by_id), len(claims))
    expect("files sorted unique", [r["sha256"] for r in files], sorted({r["sha256"] for r in files}))
    for kind in CURVE_KINDS:
        name = hexclass(kind)
        row = by_kind.get(name)
        if row is None:
            problems.append(f"kind {name} missing")
            continue
        expect(f"{name} records (files csv)", sum(int(r[f"n_{name}"]) for r in files), int(row["records"]))
        expect(f"{name} files (files csv)", sum(1 for r in files if int(r[f"n_{name}"])), int(row["files"]))
        expect(f"{name} layout (files csv)", sum(int(r[f"n_{name}_layout"]) for r in files), int(row["layout_records"]))
        expect(
            f"{name} layout (shapes csv)",
            sum(int(r["records"]) for r in shapes if r["kind"] == name),
            int(row["layout_records"]),
        )
        if any(int(r[f"n_{name}_layout"]) > int(r[f"n_{name}"]) for r in files):
            problems.append(f"{name}: layout exceeds records in a file row")
    for row in kinds:
        if int(row["lane_records"]) > int(row["records"]) or int(row["lane_files"]) > int(row["files"]):
            problems.append(f"kind {row['kind']}: lane counts exceed totals")
    for row in vertex:
        bins = int(row["le_tol"]) + int(row["le_1e-3"]) + int(row["gt_1e-3"])
        key = f"{row['kind']}/{row['surface_class']}/{row['reading']}/{row['reference_kind']}"
        expect(f"vertex {key} bins", bins, int(row["checks"]))
        expect(f"vertex {key} rate", row["rate_le_tol"], fmt_rate(int(row["le_tol"]), int(row["checks"])))
    for row in claims:
        expect(f"claim {row['claim']} rate", row["rate"], fmt_rate(int(row["passes"]), int(row["observations"])))
    c33_rows = [r for r in kinds if r["scope"] == "c33"]
    claim = claim_by_id.get("DYN820_c33_knot_lane")
    if claim is None:
        problems.append("claim DYN820_c33_knot_lane missing")
    else:
        expect("c33 observations", int(claim["observations"]), sum(int(r["records"]) for r in c33_rows))
        expect("c33 passes", int(claim["passes"]), sum(int(r["lane_records"]) for r in c33_rows))
    for kind, claim_id in (
        (BSPLINE_3D, "DYN820_82_layout"),
        (HERMITE_3D, "DYN820_78_layout"),
        (BSPLINE_2D, "DYN820_aa_layout"),
        (SPLINE_A0, "DYN820_a0_layout"),
    ):
        claim = claim_by_id.get(claim_id)
        row = by_kind.get(hexclass(kind))
        if claim is None or row is None:
            problems.append(f"claim {claim_id} missing")
            continue
        expect(f"{claim_id}", (int(claim["observations"]), int(claim["passes"])), (int(row["records"]), int(row["layout_records"])))
    for kind, reading, claim_id in (
        (BSPLINE_3D, "local", "DYN820_82_vertex"),
        (HERMITE_3D, "local", "DYN820_78_vertex"),
        (BSPLINE_2D, "local", "DYN820_aa_vertex"),
        (BSPLINE_2D, "global", "DYN820_aa_vertex_global"),
        (SPLINE_A0, "local", "DYN820_a0_vertex"),
    ):
        claim = claim_by_id.get(claim_id)
        if claim is None:
            problems.append(f"claim {claim_id} missing")
            continue
        expect(
            claim_id,
            (int(claim["observations"]), int(claim["passes"])),
            (_vertex_sum(vertex, kind, reading, "checks"), _vertex_sum(vertex, kind, reading, "le_tol")),
        )
    a0 = {row["stage"]: int(row["records"]) for row in a0_rows}
    if set(a0) - set(A0_STAGES):
        problems.append(f"a0 stages: unknown {sorted(set(a0) - set(A0_STAGES))}")
    if SPLINE_A0 in CURVE_KINDS and hexclass(SPLINE_A0) in by_kind:
        expect("a0 stages total", sum(a0.values()), int(by_kind[hexclass(SPLINE_A0)]["records"]))
        expect("a0 parsed stage", a0.get("parsed", 0), int(by_kind[hexclass(SPLINE_A0)]["layout_records"]))
    closure = claim_by_id.get("DYN820_a0_lane_closure")
    if closure is None:
        problems.append("claim DYN820_a0_lane_closure missing")
    else:
        expect(
            "a0 closure",
            (int(closure["observations"]), int(closure["passes"])),
            (sum(a0.values()), a0.get("parsed", 0) + a0.get("trailer-subrange", 0)),
        )
    present = [r for r in files if int(r["n_0x82_layout"]) or int(r["n_0x78_layout"])]
    for claim_id, want in (
        ("DYN820_crv06_presence_dev", len(present)),
        ("DYN820_crv06_presence_l2pass_dev", sum(1 for r in present if r["l2_status"] == "pass")),
        (
            "DYN820_bspline_curve_presence_dev",
            sum(1 for r in files if any(int(r[f"n_{hexclass(k)}_layout"]) for k in CURVE_KINDS)),
        ),
    ):
        claim = claim_by_id.get(claim_id)
        if claim is None:
            problems.append(f"claim {claim_id} missing")
        else:
            expect(f"{claim_id} passes", int(claim["passes"]), want)
    read = claim_by_id.get("DYN820_files_read")
    for claim_id in ("DYN820_crv06_presence_dev", "DYN820_bspline_curve_presence_dev"):
        if read is not None and claim_id in claim_by_id:
            expect(f"{claim_id} observations", claim_by_id[claim_id]["observations"], read["passes"])
    if problems:
        for problem in problems:
            print(f"FAIL {problem}", file=sys.stderr)
        return 1
    print(
        f"ok: {len(kinds)} kinds, {len(shapes)} shapes, {len(vertex)} vertex rows, "
        f"{len(files)} files, {len(claims)} claims"
    )
    return 0


# --- --selftest ---------------------------------------------------------------


def _lane_bytes(degree, knots, mults, slots=(0, 0, 0)):
    head = struct.pack("<5I", degree, slots[0], slots[1], len(knots), slots[2])
    return head + struct.pack(f"<{len(knots)}d", *knots) + struct.pack(f"<{len(mults)}I", *mults)


def selftest() -> int:
    lane = _lane_bytes(3, (0.0, 1.0, 2.0), (4, 1, 4))
    poles = [(float(i), 2.0 * i, -1.0) for i in range(5)]
    body82 = lane + b"\x00\x00" + b"".join(struct.pack("<3d", *p) for p in poles) + bytes(TAIL_82)
    body_aa = b"\x00\x00" + _lane_bytes(1, (0.0, 4.0), (2, 2)) + struct.pack("<4d", 0.0, 0.0, 4.0, 2.0) + bytes(TAIL_AA)
    knots78 = (0.0, 2.0)
    values78 = (0.0, 2.0, 1.0, 1.0, 5.0, 5.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0)  # x y z, dx dy dz
    body78 = (
        _lane_bytes(5, knots78, (6, 6))
        + struct.pack("<H", 2)
        + struct.pack("<12d", *values78)
        + struct.pack("<H", 1)
        + struct.pack("<6d", *([0.0] * 6))
        + struct.pack("<2d", 0.0, 2.0)
    )
    parsed78 = parse_hermite_3d(body78)

    def a0_remainder(trailer):
        return (
            struct.pack("<7I", 5, 0, 0, 2, 0, 0, 0)
            + struct.pack("<d", 2.0)
            + struct.pack("<3I", 6, 6, 2)
            + struct.pack("<8d", 0.0, 1.0, 0.0, 0.0, 0.5, 0.5, 0.0, 0.0)
            + struct.pack("<H", 1)
            + struct.pack("<4d", 0.0, 0.0, 0.0, 0.0)
            + struct.pack("<2d", *trailer)
        )

    a0_ok = a0_remainder((0.0, 2.0))
    cases = [
        (a0_stage(a0_ok, 1), "parsed"),
        (a0_stage(a0_ok, 2), "references"),
        (a0_stage(a0_ok[:-1], 1), "shape"),
        (a0_stage(a0_remainder((0.5, 2.0)), 1), "trailer-subrange"),
        (a0_stage(a0_remainder((0.0, 3.0)), 1), "trailer-other"),
        (lane_at(lane, 0)[3], 5),
        (lane_at(_lane_bytes(3, (0.0, 0.0), (4, 4)), 0), None),  # knots not increasing
        (lane_at(_lane_bytes(3, (0.0, 1.0), (5, 4)), 0), None),  # mult > degree + 1
        (lane_at(_lane_bytes(3, (0.0, 1.0), (2, 2)), 0), None),  # too few poles
        (find_lane(b"\x07" * 3 + lane, 48)[0], 3),
        (find_lane(bytes(40), 48), None),
        (parse_bspline_3d(body82)[3][4], (4.0, 8.0, -1.0)),
        (parse_bspline_3d(body82 + b"\x00"), None),
        (parse_bspline_2d(body_aa)[3], [(0.0, 0.0), (4.0, 2.0)]),
        (parsed78 is not None, True),
        (parse_hermite_3d(body78[:-8] + struct.pack("<d", 3.0)), None),  # trailer != last knot
        (hermite_eval(knots78, hermite_3d_lanes(parsed78), 1.0), (1.0, 1.0, 5.0)),
        (residual_bin(1e-6), "le_tol"),
        (residual_bin(1e-4), "le_1e-3"),
        (residual_bin(math.inf), "gt_1e-3"),
        (label_for(0, 0), "unknown"),
        (label_for(0, 10), "negative"),
        (label_for(29, 29), "candidate"),
        (label_for(98, 100), "confirmed"),
        (in_domain((0.0, 1.0), 1.0 + 1e-10), True),
        (in_domain((0.0, 1.0), 1.1), False),
        (fmt_rate(1, 3), "0.333333"),
        (fmt_rate(0, 0), ""),
    ]
    failures = [(index, got, want) for index, (got, want) in enumerate(cases) if got != want]
    try:
        E, _curves, _index, SG = _modules()
    except ImportError:
        E = SG = None
    if E is not None:
        args = (1.0, 3.0, 0.5, -0.25, 0.1, 0.2, 1.5)
        if quintic_coeffs(*args) != E._quintic_coeffs(*args):
            failures.append(("quintic", "local copy", "differs from e5_planar._quintic_coeffs"))
        # The committed stages are from the decoder that read only the whole
        # range. Since #820 it reads the sub-range too (re-measured in the
        # evidence note), and still no trailer outside [0, T].
        prefix = bytes((0x81, 0x08, 0x05))
        if E._spline_a0(prefix + a0_ok) is None:
            failures.append(("a0", "parsed stage", "decoder refuses it"))
        if E._spline_a0(prefix + a0_remainder((0.5, 2.0))) is None:
            failures.append(("a0", "trailer-subrange", "decoder refuses it"))
        if E._spline_a0(prefix + a0_remainder((0.0, 3.0))) is not None:
            failures.append(("a0", "trailer-other", "decoder reads it"))
        lane82 = parse_bspline_3d(body82)
        params = {"degree": lane82[0], "knots": lane82[1], "multiplicities": lane82[2], "control_points": lane82[3]}
        if SG.curve_evaluate(params, 2.0) != (4.0, 8.0, -1.0):
            failures.append(("bspline", "clamped end", SG.curve_evaluate(params, 2.0)))
    for index, got, want in failures:
        print(f"FAIL case {index}: {got!r} != {want!r}", file=sys.stderr)
    if failures:
        return 1
    print(f"selftest ok: {len(cases)} cases")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--out-dir", type=Path, default=DATA)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.check:
        return check(args.out_dir)
    if args.corpus_root is None:
        parser.error("--corpus-root is required to build the family")
    results, missing = build(args.corpus_root, args.jobs)
    write(args.out_dir, aggregate(results, missing))
    return check(args.out_dir)


if __name__ == "__main__":
    raise SystemExit(main())
