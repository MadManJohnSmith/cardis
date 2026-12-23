#!/usr/bin/env python3
"""dyn-826 (N-304, #830): SRF-06 surface of revolution, store record census.

SRF-06 was left documented-open by BR4 (``2026-11-17-br4-quadrics.md``):
cylinder, cone and sphere ARE revolutions, so a tessellation cannot tell a
revolution's construction history apart.  This census asks the store side:
which surface record kinds do the decoded faces reference, and does one of
them carry a profile curve reference plus a rotation axis?

Scope.  The record vocabulary is the E5 typed object graph
(``catpart.geometry.e5_planar._record_index``: the admitted ``e5 0d`` runs of
the part's ``CATPrtCont`` regions).  A *face* is an E5 class-0x00 record that
satisfies the shipped face law of ``e5_planar._decode_face`` (two or more
references, a measured face tail); its first reference is its *surface
record*, whose class byte is the *surface kind*.  The same record walker is
also run over the located store spans (``curve_index._store_spans``, the
``locate_store`` bodies) to state whether any E5 record lives there.

Per surface kind the census records the face-referenced records, the files,
the class total in the index, the payload length distribution, the
reference count, the referenced classes, and two flags:

* ``curve_ref``: a reference to a curve record (3D: 0xc0, 0xbf, 0xc1, 0x82,
  0x78; p-curve: 0x96, 0x97, 0x98, 0x9b, 0xa0, 0xaa);
* ``axis``: an 8-aligned f64 triple of unit norm (``|n^2 - 1| <= 1e-9``,
  the e5_planar frame tolerance) in the payload after the references;
  ``frame`` when three consecutive unit triples are orthonormal and
  right-handed.

The 0xd3 record (the only kind with a curve reference and an orthonormal
frame) is decoded here (measured, read-only):

``1 reference (the profile curve) | origin O | U | V | W (orthonormal,
W = U x V) | u_min u_max v_min v_max | u32 (0, k) | scale | 1.0 1.0 | 0.0 |
u32 0 | f64 (undecoded)`` = 180 bytes after the reference.

Independent checks, each on bytes the layout law does not read:

* meridian law: the profile curve (0x82 3D B-spline, or a 0xa0/0x98 p-curve
  on a 0xc8 plane, directly or behind one 0xc0) lies in one plane through
  the axis line ``(O, W)``: every profile sample's out-of-plane distance
  ``<= 1e-6`` mm (the dyn-140 kind-1 seam tolerance, unchanged);
* vertex support: L2 mesh vertices (``export_mesh_with_faces``) within
  ``1e-3`` mm (``surface_fit.TOL_MM``) of the revolved surface, inside the
  record's ``v`` window (profile parameter offset) and, separately, inside
  its ``u`` window read as ``angle = u / scale`` from U toward V.  The same
  count with the axis swapped to the U line is the control.

``--exact`` runs the fitness exact path (``export_mesh_with_faces`` then
``refine_face_groups``, as ``catpart.fitness.runner._exact_step_export``)
per Dev part, with a 300 s per-part limit (the dyn-125 cap), and records the
``SURFACE_OF_REVOLUTION`` groups ``fit_revolution_group`` produced, with the
best axis agreement against the part's 0xd3 axes.  ``--exact-d3`` runs the
same path on the parts that carry a 0xd3 face surface and lists every refined
group with at least 90 % of its points on a 0xd3 surface (in its u and v
windows) and what the ladder fitted it as.

What the census does NOT discriminate: records outside the admitted E5 runs
(a5-family frames, the BR3 ``33 3X`` families, the CGM bulk) are not looked
at; a kind seen only behind a face that fails the face law is not counted;
the role of the 0xd3 limits is read from the measured values, the u32/f64
slots after the markers stay undecoded.

Usage::

    PYTHONPATH=src python3 scripts/triage/dyn826_srf06_revolution_store.py \\
        --corpus-root /path/to/corpus-root          # census CSVs
    PYTHONPATH=src python3 scripts/triage/dyn826_srf06_revolution_store.py \\
        --corpus-root /path/to/corpus-root --exact  # exact-path CSV
    PYTHONPATH=src python3 scripts/triage/dyn826_srf06_revolution_store.py \
        --corpus-root /path/to/corpus-root --exact-d3  # 0xd3 group CSV
    python3 scripts/triage/dyn826_srf06_revolution_store.py --check
    python3 scripts/triage/dyn826_srf06_revolution_store.py --selftest
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import math
import signal
import statistics
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CENSUS_FILES = ROOT / "docs/evidence/data/brep-census-files.csv"
DATA = ROOT / "docs/evidence/data"

KINDS_CSV = "dyn-826-srf06-kinds.csv"
D3_CSV = "dyn-826-srf06-d3-records.csv"
FILES_CSV = "dyn-826-srf06-files.csv"
EXACT_CSV = "dyn-826-srf06-exact-parts.csv"
D3_GROUPS_CSV = "dyn-826-srf06-exact-d3-groups.csv"
CLAIMS_CSV = "dyn-826-srf06-claims.csv"

FACE = 0x00
REVOLUTION = 0xD3
EXTRUSION = 0xD2
PLANE = 0xC8
CURVE = 0xC0
BSPLINE_3D = 0x82
ELLIPSE_PCURVE = 0x98
SPLINE_PCURVE = 0xA0
CURVE_3D_KINDS = frozenset({0xC0, 0xBF, 0xC1, 0x82, 0x78})
PCURVE_KINDS = frozenset({0x96, 0x97, 0x98, 0x9B, 0xA0, 0xAA})

UNIT_TOL = 1e-9  # e5_planar frame tolerance, unchanged
MERIDIAN_TOL = 1e-6  # dyn-140 kind-1 seam tolerance (mm), unchanged
SUPPORT_TOL = 1e-3  # surface_fit.TOL_MM (mm), unchanged
ANGLE_SLACK = 1e-6  # rad, window edge slack for the u reading
D3_REMAINDER = 180
PROFILE_SAMPLES = 2048
EXACT_TIMEOUT_S = 300  # the dyn-125 per-part cap
AXIS_REPORT_DEG = 0.5  # reporting bin for the exact cross-check, not a gate
AXIS_REPORT_MM = 0.05  # reporting bin for the exact cross-check, not a gate
D3_GROUP_SHARE = 0.9  # reporting bin: a group "on 0xd3" when >= 90 % of its points are
D3_GROUP_MIN_POINTS = 10  # reporting bin: smaller groups fit a plane or cylinder trivially
CONFIRMED_BAR = 0.98
CONFIRMED_MIN_OBS = 30

KIND_COLUMNS = (
    "kind",
    "face_records",
    "files",
    "class_records",
    "len_mode",
    "len_min",
    "len_median",
    "len_max",
    "refs_mode",
    "ref_classes_top",
    "curve_ref_records",
    "axis_records",
    "frame_records",
    "curve_axis_records",
)
D3_COLUMNS = (
    "sha256",
    "record_id",
    "face_referenced",
    "payload_len",
    "layout_ok",
    "profile_chain",
    "angle_span_rad",
    "v_span",
    "profile_span",
    "v_within_profile",
    "meridian_dev_mm",
    "meridian_ok",
    "profile_azimuth_deg",
    "mesh_vertices",
    "on_surface_v",
    "on_surface_uv",
    "control_u_axis",
)
FILE_COLUMNS = ("sha256", "l2_status", "e5_index", "face_surfaces", "n_0xd3", "n_0xd2")
EXACT_COLUMNS = (
    "sha256",
    "l2_status",
    "carries_0xd3",
    "exact_status",
    "groups",
    "fitted",
    "fitted_revolution",
    "revolution_best_deg",
    "revolution_best_mm",
    "revolution_agree",
)
D3_GROUP_COLUMNS = (
    "sha256",
    "face_id",
    "component_id",
    "points",
    "on_0xd3",
    "fitted_entity",
    "axis_deg",
    "axis_mm",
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


def fmt_float(value) -> str:
    return "" if value is None else f"{value:.6g}"


def label_for(passes: int, observations: int) -> str:
    """ADR-0009 label of a law: confirmed at >= 0.98 on >= 30 observations."""
    if observations == 0:
        return "unknown"
    if passes == 0:
        return "negative"
    if observations >= CONFIRMED_MIN_OBS and passes / observations >= CONFIRMED_BAR:
        return "confirmed"
    return "candidate"


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(a):
    return math.sqrt(_dot(a, a))


def unit_triple(remainder: bytes, offset: int) -> bool:
    if offset + 24 > len(remainder):
        return False
    triple = struct.unpack_from("<3d", remainder, offset)
    if not all(math.isfinite(v) for v in triple):
        return False
    return abs(_dot(triple, triple) - 1.0) <= UNIT_TOL


def axis_flags(remainder: bytes) -> tuple[bool, bool]:
    """``(axis, frame)`` of a payload remainder (8-aligned from its start)."""
    units = [off for off in range(0, len(remainder) - 23, 8) if unit_triple(remainder, off)]
    if not units:
        return False, False
    unit_set = set(units)
    for off in units:
        if off + 24 in unit_set and off + 48 in unit_set:
            u, v, w = (struct.unpack_from("<3d", remainder, off + k) for k in (0, 24, 48))
            if (
                max(abs(_dot(u, v)), abs(_dot(u, w)), abs(_dot(v, w))) <= UNIT_TOL
                and _norm(_sub(_cross(u, v), w)) <= UNIT_TOL
            ):
                return True, True
    return True, False


def parse_d3(remainder: bytes):
    """The 0xd3 body after its reference, or ``None`` (layout law)."""
    if len(remainder) != D3_REMAINDER:
        return None
    values = struct.unpack_from("<16d", remainder, 0)
    if not all(math.isfinite(v) for v in values):
        return None
    origin, u_axis, v_axis, w_axis = (values[i : i + 3] for i in (0, 3, 6, 9))
    u_min, u_max, v_min, v_max = values[12:16]
    scale = struct.unpack_from("<d", remainder, 136)[0]
    markers = struct.unpack_from("<2d", remainder, 144)
    for axis in (u_axis, v_axis, w_axis):
        if abs(_dot(axis, axis) - 1.0) > UNIT_TOL:
            return None
    if max(abs(_dot(u_axis, v_axis)), abs(_dot(u_axis, w_axis)), abs(_dot(v_axis, w_axis))) > UNIT_TOL:
        return None
    if _norm(_sub(_cross(u_axis, v_axis), w_axis)) > UNIT_TOL:
        return None
    if markers != (1.0, 1.0) or not (math.isfinite(scale) and scale > 0.0):
        return None
    if not (u_min < u_max and v_min < v_max):
        return None
    if (u_max - u_min) / scale > 2.0 * math.pi * (1.0 + 1e-7):
        return None
    return {
        "origin": origin,
        "u": u_axis,
        "v": v_axis,
        "w": w_axis,
        "u_min": u_min,
        "u_max": u_max,
        "v_min": v_min,
        "v_max": v_max,
        "scale": scale,
    }


def parse_bspline_82(body: bytes):
    """A non-rational 0x82 body: (degree, knots, mults, poles) or ``None``.

    The E5 lane (5 u32 ``degree, a, b, n, q``, n f64 knots, n u32
    multiplicities) at 0, the ``00 00`` marker, then ``sum(m) - degree - 1``
    3D f64 poles (the dyn-820 0x82 layout; the 37-byte tail is not read).
    """
    if len(body) < 20:
        return None
    degree, _a, _b, count, _q = struct.unpack_from("<5I", body, 0)
    if not (1 <= degree <= 15 and 2 <= count <= 512):
        return None
    start = 20 + 12 * count
    if start + 2 > len(body):
        return None
    knots = struct.unpack_from(f"<{count}d", body, 20)
    mults = struct.unpack_from(f"<{count}I", body, 20 + 8 * count)
    if not all(math.isfinite(k) for k in knots) or any(
        knots[i] >= knots[i + 1] for i in range(count - 1)
    ):
        return None
    if body[start : start + 2] != b"\x00\x00":
        return None
    poles = sum(mults) - degree - 1
    if poles < degree + 1 or start + 2 + 24 * poles > len(body):
        return None
    points = [struct.unpack_from("<3d", body, start + 2 + 24 * i) for i in range(poles)]
    if not all(math.isfinite(c) for p in points for c in p):
        return None
    return degree, knots, mults, points


def ellipse_full(E, payload: bytes):
    """A whole 0x98 ellipse, ``(cu, cv, a, b, theta0, scale, total)``, in the
    reading that this note was measured with: ``theta0`` is a start angle.
    It agrees with ``e5_planar._ellipse98`` only for an angle of 0 or pi;
    dyn-909 found that the word is the tilt of the first axis.
    """
    ellipse = E._ellipse98(payload)
    if ellipse is None:
        return None
    cu, cv, a, b, theta0, scale, _start, end = ellipse
    if abs(end - 2.0 * math.pi * scale) > 1e-6 * end:
        return None
    return cu, cv, a, b, theta0, scale, end


def ellipse_partial(remainder: bytes):
    """A 0x98 remainder that ``ellipse_full`` refuses only because its end
    parameter is less than a full turn ``2*pi*hypot(a, b)``: the dyn-826
    reading of a partial ellipse, ``(cu, cv, a, b, theta0, scale, end,
    "partial")``.  Every other field keeps its law.
    """
    if len(remainder) not in (72, 80) or struct.unpack_from("<2I", remainder, 16) != (1, 1):
        return None
    cu, cv = struct.unpack_from("<2d", remainder, 0)
    a, b, theta0 = struct.unpack_from("<3d", remainder, 24)
    end, marker = struct.unpack_from("<2d", remainder, 56)
    values = (cu, cv, a, b, theta0, end)
    if not all(math.isfinite(v) for v in values) or a <= 0.0 or b <= 0.0 or marker != 1.0:
        return None
    scale = math.hypot(a, b)
    if not 0.0 < end < 2.0 * math.pi * scale:
        return None
    return cu, cv, a, b, theta0, scale, end, "partial"


def meridian(point, origin, axis):
    """``(h, r, radial)`` of ``point`` about the axis line ``(origin, axis)``."""
    d = _sub(point, origin)
    h = _dot(d, axis)
    radial = (d[0] - h * axis[0], d[1] - h * axis[1], d[2] - h * axis[2])
    return h, _norm(radial), radial


def meridian_deviation(samples, origin, axis):
    """Largest out-of-plane distance of ``samples`` from one meridian plane."""
    coords = [meridian(p, origin, axis) for p in samples]
    best = max(coords, key=lambda c: c[1])
    if best[1] <= 0.0:
        return 0.0, best[2]
    ref = tuple(c / best[1] for c in best[2])
    normal = _cross(axis, ref)
    return max(abs(_dot(c[2], normal)) for c in coords), ref


def angle_in_window(angle: float, low: float, high: float) -> bool:
    span = high - low
    offset = (angle - low) % (2.0 * math.pi)
    return offset <= span + ANGLE_SLACK or offset >= 2.0 * math.pi - ANGLE_SLACK


# --- profile evaluation -----------------------------------------------------


def _modules():
    sys.path.insert(0, str(ROOT / "src"))
    from catpart.brep import curve_index, spline_geometry
    from catpart.geometry import e5_planar, grid

    return e5_planar, grid, curve_index, spline_geometry


def profile_function(E, SG, records, curve_id):
    """``(chain, t0, t1, f)`` for a 0xd3 profile reference, or ``(chain,)``."""
    record = records.get(curve_id)
    if record is None:
        return ("missing",)
    chain = [hexclass(record[0])]
    if record[0] == CURVE:
        refs = E._references(record[1])
        if refs is None or len(refs[0]) != 1 or refs[0][0] not in records:
            return (">".join(chain),)
        curve_id = refs[0][0]
        record = records[curve_id]
        chain.append(hexclass(record[0]))
    label = ">".join(chain)
    cls, payload = record
    refs = E._references(payload)
    if refs is None:
        return (label,)
    if cls == BSPLINE_3D:
        parsed = parse_bspline_82(payload[refs[1] :])
        if parsed is None:
            return (label,)
        degree, knots, mults, poles = parsed
        params = {
            "degree": degree,
            "control_points": poles,
            "knots": list(knots),
            "multiplicities": list(mults),
        }
        return label, knots[0], knots[-1], lambda t: SG.curve_evaluate(params, t)
    if cls in (ELLIPSE_PCURVE, SPLINE_PCURVE):
        if len(refs[0]) != 1 or refs[0][0] not in records:
            return (label,)
        plane = records[refs[0][0]]
        label += ">" + hexclass(plane[0])
        if plane[0] != PLANE or E._plane_basis(plane[1]) is None:
            return (label,)
        plane_payload = plane[1]
        if cls == ELLIPSE_PCURVE:
            ellipse = ellipse_full(E, payload) or ellipse_partial(payload[refs[1] :])
            if ellipse is None:
                return (label,)
            if len(ellipse) == 8:
                label = label.replace(hexclass(ELLIPSE_PCURVE), hexclass(ELLIPSE_PCURVE) + "p")
            cu, cv, a, b, theta0, scale, total = ellipse[:7]

            def ellipse_point(t):
                theta = theta0 + t / scale
                return E._plane_point(plane_payload, cu + a * math.cos(theta), cv + b * math.sin(theta))

            return label, 0.0, total, ellipse_point
        parsed = E._spline_a0(payload)
        if parsed is None:
            return (label,)
        knots, us, vs, dus, dvs, acc_u, acc_v = parsed

        def spline_point(t):
            index = min(max(_bisect(knots, t), 0), len(knots) - 2)
            h = knots[index + 1] - knots[index]
            s = (t - knots[index]) / h
            out = []
            for vals, ders, accs in ((us, dus, acc_u), (vs, dvs, acc_v)):
                coeffs = E._quintic_coeffs(
                    vals[index], vals[index + 1], ders[index], ders[index + 1], accs[index], accs[index + 1], h
                )
                value = coeffs[5]
                for coeff in reversed(coeffs[:-1]):
                    value = value * s + coeff
                out.append(value)
            return E._plane_point(plane_payload, out[0], out[1])

        return label, knots[0], knots[-1], spline_point
    return (label,)


def _bisect(knots, t):
    import bisect

    return bisect.bisect_right(knots, t) - 1


def _sample(function, t0, t1, count):
    out = []
    for i in range(count + 1):
        point = function(t0 + (t1 - t0) * i / count)
        if point is None or not all(math.isfinite(c) for c in point):
            return None
        out.append(point)
    return out


def _support(vertices, samples, origin, axis, ref, second, window):
    """Counts of :func:`support_indices`: ``(on_surface, in_window)``."""
    on, inside = support_indices(vertices, samples, origin, axis, ref, second, window)
    return len(on), len(inside)


def support_indices(vertices, samples, origin, axis, ref, second, window):
    """Vertices within SUPPORT_TOL of the revolved profile samples' polyline.

    The meridian distance to the sampled profile polyline (segment-exact);
    ``window`` is ``(low, high)`` angles from ``ref`` toward ``second`` or
    ``None``.  Returns the index sets ``(on_surface, in_window)``.
    """
    poly = [meridian(p, origin, axis)[:2] for p in samples]
    hs = [p[0] for p in poly]
    rs = [p[1] for p in poly]
    lo_h, hi_h = min(hs) - SUPPORT_TOL, max(hs) + SUPPORT_TOL
    lo_r, hi_r = min(rs) - SUPPORT_TOL, max(rs) + SUPPORT_TOL
    on, inside = set(), set()
    for index, x in enumerate(vertices):
        h, r, radial = meridian(x, origin, axis)
        if not (lo_h <= h <= hi_h and lo_r <= r <= hi_r):
            continue
        best = math.inf
        for i in range(len(poly) - 1):
            ah, ar = poly[i]
            bh, br = poly[i + 1]
            dh, dr = bh - ah, br - ar
            length2 = dh * dh + dr * dr
            s = 0.0 if length2 == 0.0 else max(0.0, min(1.0, ((h - ah) * dh + (r - ar) * dr) / length2))
            dist = math.hypot(h - ah - s * dh, r - ar - s * dr)
            if dist < best:
                best = dist
        if best > SUPPORT_TOL:
            continue
        on.add(index)
        if window is not None:
            angle = math.atan2(_dot(radial, second), _dot(radial, ref))
            if angle_in_window(angle, window[0], window[1]):
                inside.add(index)
    return on, inside


# --- census -----------------------------------------------------------------


def face_surfaces(E, records):
    """``{surface_id: kind}`` of every face (the e5_planar face law)."""
    out = {}
    for _rid, (cls, payload) in records.items():
        if cls != FACE:
            continue
        refs = E._references(payload)
        if refs is None or len(refs[0]) < 2 or payload[refs[1] :] not in E._FACE_TAILS:
            continue
        surface_id = refs[0][0]
        if surface_id in records:
            out[surface_id] = records[surface_id][0]
    return out


def describe_record(E, records, payload):
    refs = E._references(payload)
    if refs is None:
        return None
    ids, end = refs
    classes = tuple(records[i][0] if i in records else -1 for i in ids)
    curve_ref = any(c in CURVE_3D_KINDS or c in PCURVE_KINDS for c in classes)
    axis, frame = axis_flags(payload[end:])
    return len(payload), len(ids), classes, curve_ref, axis, frame


def d3_rows(E, SG, records, faces, data, sha):
    rows = []
    d3_ids = sorted(rid for rid, (cls, _p) in records.items() if cls == REVOLUTION)
    if not d3_ids:
        return rows
    vertices = None
    for rid in d3_ids:
        payload = records[rid][1]
        refs = E._references(payload)
        parsed = None if refs is None or len(refs[0]) != 1 else parse_d3(payload[refs[1] :])
        row = {column: "" for column in D3_COLUMNS}
        row.update(
            sha256=sha,
            record_id=rid,
            face_referenced=int(rid in faces),
            payload_len=len(payload),
            layout_ok=int(parsed is not None),
        )
        if parsed is None:
            rows.append(row)
            continue
        row["angle_span_rad"] = fmt_float((parsed["u_max"] - parsed["u_min"]) / parsed["scale"])
        row["v_span"] = fmt_float(parsed["v_max"] - parsed["v_min"])
        profile = profile_function(E, SG, records, refs[0][0])
        row["profile_chain"] = profile[0]
        if len(profile) == 1:
            rows.append(row)
            continue
        _label, t0, t1, function = profile
        row["profile_span"] = fmt_float(t1 - t0)
        within = parsed["v_min"] >= 0.0 and t0 + parsed["v_max"] <= t1 + 1e-9 * max(1.0, abs(t1))
        row["v_within_profile"] = int(within)
        full = _sample(function, t0, t1, 256)
        if full is None:
            rows.append(row)
            continue
        origin, w_axis = parsed["origin"], parsed["w"]
        deviation, ref = meridian_deviation(full, origin, w_axis)
        row["meridian_dev_mm"] = f"{deviation:.3e}"
        row["meridian_ok"] = int(deviation <= MERIDIAN_TOL)
        row["profile_azimuth_deg"] = fmt_float(
            round(math.degrees(math.atan2(_dot(ref, parsed["v"]), _dot(ref, parsed["u"]))), 6) + 0.0
        )
        if not within:
            rows.append(row)
            continue
        window_samples = _sample(
            function, t0 + parsed["v_min"], t0 + parsed["v_max"], PROFILE_SAMPLES
        )
        if window_samples is None:
            rows.append(row)
            continue
        if vertices is None:
            vertices = _mesh_vertices(data)
        row["mesh_vertices"] = len(vertices)
        on, inside = _support(
            vertices,
            window_samples,
            origin,
            w_axis,
            parsed["u"],
            parsed["v"],
            (parsed["u_min"] / parsed["scale"], parsed["u_max"] / parsed["scale"]),
        )
        control, _ = _support(vertices, window_samples, origin, parsed["u"], parsed["v"], parsed["w"], None)
        row.update(on_surface_v=on, on_surface_uv=inside, control_u_axis=control)
        rows.append(row)
    return rows


def _mesh_vertices(data):
    sys.path.insert(0, str(ROOT / "src"))
    from catpart.geometry.export import export_mesh_with_faces

    try:
        _summary, vertices, _triangles, _groups = export_mesh_with_faces(data)
    except Exception:  # noqa: BLE001 - a failed export is a zero-vertex row
        return []
    return sorted({tuple(float(c) for c in v) for v in vertices})


def _work(item):
    sha, l2_status, local = item
    E, grid, curve_index, SG = _modules()
    data = local.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        return sha, l2_status, "sha-mismatch", None
    store_records = sum(len(grid._records(data, lo, hi)) for lo, hi in curve_index._store_spans(data))
    try:
        records = E._record_index(data)
    except (IndexError, ValueError, struct.error):
        records = None
    measured = {"store_records": store_records, "index": records is not None}
    if records:
        faces = face_surfaces(E, records)
        kinds = collections.defaultdict(list)
        for surface_id, kind in faces.items():
            kinds[kind].append(describe_record(E, records, records[surface_id][1]))
        measured["kinds"] = dict(kinds)
        measured["class_counts"] = collections.Counter(cls for cls, _p in records.values())
        measured["d3"] = d3_rows(E, SG, records, faces, data, sha)
        measured["faces"] = len(faces)
    return sha, l2_status, "ok", measured


def dev_items(corpus_root: Path):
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
    return items, missing


def _run(worker, items, jobs, chunksize=4):
    if jobs > 1:
        from multiprocessing import Pool

        with Pool(jobs) as pool:
            return pool.map(worker, items, chunksize=chunksize)
    return [worker(item) for item in items]


def aggregate(results):
    kinds = collections.defaultdict(list)
    kind_files = collections.Counter()
    class_records = collections.Counter()
    files = []
    d3 = []
    scan = collections.Counter()
    for sha, l2_status, status, measured in results:
        scan[status] += 1
        if measured is None:
            continue
        scan["store_records"] += measured["store_records"]
        scan["store_record_files"] += int(measured["store_records"] > 0)
        scan["index"] += int(measured["index"])
        file_kinds = measured.get("kinds", {})
        for kind, described in file_kinds.items():
            kinds[kind].extend(described)
            kind_files[kind] += 1
        for kind in file_kinds:
            class_records[kind] += measured["class_counts"][kind]
        d3.extend(measured.get("d3", []))
        files.append(
            {
                "sha256": sha,
                "l2_status": l2_status,
                "e5_index": int(measured["index"]),
                "face_surfaces": measured.get("faces", 0),
                "n_0xd3": len(file_kinds.get(REVOLUTION, [])),
                "n_0xd2": len(file_kinds.get(EXTRUSION, [])),
            }
        )
    kind_rows = []
    for kind in sorted(kinds):
        described = [d for d in kinds[kind] if d is not None]
        lengths = collections.Counter(d[0] for d in described)
        ref_counts = collections.Counter(d[1] for d in described)
        ref_classes = collections.Counter(
            "+".join(hexclass(c) if c >= 0 else "missing" for c in d[2]) or "none" for d in described
        )
        top = ";".join(f"{name}:{count}" for name, count in sorted(ref_classes.items(), key=lambda x: (-x[1], x[0]))[:4])
        all_lengths = sorted(d[0] for d in described)
        kind_rows.append(
            {
                "kind": hexclass(kind),
                "face_records": len(kinds[kind]),
                "files": kind_files[kind],
                "class_records": class_records[kind],
                "len_mode": min(lengths, key=lambda k: (-lengths[k], k)),
                "len_min": all_lengths[0],
                "len_median": fmt_float(statistics.median(all_lengths)),
                "len_max": all_lengths[-1],
                "refs_mode": min(ref_counts, key=lambda k: (-ref_counts[k], k)),
                "ref_classes_top": top,
                "curve_ref_records": sum(1 for d in described if d[3]),
                "axis_records": sum(1 for d in described if d[4]),
                "frame_records": sum(1 for d in described if d[5]),
                "curve_axis_records": sum(1 for d in described if d[3] and d[4]),
            }
        )
    d3.sort(key=lambda r: (r["sha256"], int(r["record_id"])))
    files.sort(key=lambda r: r["sha256"])
    return scan, kind_rows, d3, files


def _count(rows, field, value="1"):
    return sum(1 for r in rows if str(r[field]) == value)


def make_claims(scan, missing, kind_rows, d3, files, exact, groups=None):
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

    read = scan["ok"]
    add(
        "DYN826_files_read",
        "Dev CATParts read with a matching sha256",
        "dev parts",
        read + scan["sha-mismatch"] + missing,
        read,
        f"missing locally: {missing}; sha mismatch: {scan['sha-mismatch']}",
        label="fact",
    )
    add(
        "DYN826_e5_index_dev",
        "parts whose E5 record index builds (CATPrtCont admitted runs)",
        "dev parts read",
        read,
        scan["index"],
        "e5_planar._record_index, unchanged",
        label="fact",
    )
    add(
        "DYN826_e5_in_store_spans",
        "admitted e5 0d records inside the located store spans",
        "dev parts read",
        read,
        scan["store_record_files"],
        f"records: {scan['store_records']}; the surface records live in CATPrtCont, not in the locate_store bodies",
    )
    flagged = [r for r in kind_rows if int(r["curve_axis_records"])]
    add(
        "DYN826_curve_axis_kinds",
        "face surface kinds with a record that references a curve and carries a unit axis",
        "face surface kinds",
        len(kind_rows),
        len(flagged),
        "kinds: " + ";".join(f"{r['kind']}({r['curve_axis_records']}/{r['face_records']})" for r in flagged),
        label="fact",
    )
    framed = [r for r in flagged if int(r["frame_records"])]
    add(
        "DYN826_curve_frame_kinds",
        "of those, kinds whose records carry an orthonormal right-handed frame",
        "curve+axis kinds",
        len(flagged),
        len(framed),
        "kinds: " + ";".join(r["kind"] for r in framed),
        label="fact",
    )
    add(
        "DYN826_d3_layout",
        "0xd3 records that close on the 180-byte layout law (one reference, frame, limits, markers)",
        "0xd3 records",
        len(d3),
        _count(d3, "layout_ok"),
        "all 0xd3 records of the index, face-referenced or not",
    )
    profiled = [r for r in d3 if r["meridian_ok"] != ""]
    add(
        "DYN826_d3_profile_evaluable",
        "0xd3 records whose profile reference evaluates (0x82, or 0xa0/0x98 on a 0xc8 plane, behind at most one 0xc0)",
        "0xd3 layout records",
        _count(d3, "layout_ok"),
        len(profiled),
        "chains: " + ";".join(f"{k}:{v}" for k, v in sorted(collections.Counter(r["profile_chain"] for r in d3 if str(r["layout_ok"]) == "1").items())),
    )
    add(
        "DYN826_d3_meridian",
        "profile lies in one plane through the axis line (O, W) within 1e-6 mm",
        "0xd3 evaluable profiles",
        len(profiled),
        _count(profiled, "meridian_ok"),
        "independent of the layout law: the profile bytes are another record",
    )
    v_rows = [r for r in d3 if r["v_within_profile"] != ""]
    add(
        "DYN826_d3_v_window",
        "v limits read as a profile parameter offset fall inside the profile domain",
        "0xd3 evaluable profiles",
        len(v_rows),
        _count(v_rows, "v_within_profile"),
        "v_min >= 0 and t0 + v_max <= t1",
    )
    support = [r for r in d3 if r["on_surface_v"] != ""]
    add(
        "DYN826_d3_vertex_support",
        "records with >= 1 L2 mesh vertex within 1e-3 mm of the revolved surface in the u and v windows",
        "0xd3 records with a profile window",
        len(support),
        sum(1 for r in support if int(r["on_surface_uv"]) > 0),
        "vertices: v window "
        + str(sum(int(r["on_surface_v"]) for r in support))
        + ", u and v windows "
        + str(sum(int(r["on_surface_uv"]) for r in support))
        + ", control (axis swapped to U) "
        + str(sum(int(r["control_u_axis"]) for r in support)),
    )
    add(
        "DYN826_d3_axis_beats_control",
        "records whose u-and-v-window support exceeds the U-axis control support",
        "0xd3 records with a profile window",
        len(support),
        sum(1 for r in support if int(r["on_surface_uv"]) > int(r["control_u_axis"])),
        "the control asks whether the profile also revolves about U (it lies in a plane containing U too)",
    )
    present = [r for r in files if int(r["n_0xd3"])]
    add(
        "DYN826_srf06_presence_dev",
        "Dev parts with a face whose surface record is 0xd3",
        "dev parts read",
        read,
        len(present),
        "label follows the 0xd3 decode, which rests on fewer than 30 records",
        label="candidate" if present else "negative",
    )
    add(
        "DYN826_srf06_presence_l2pass_dev",
        "Dev L2-pass parts with a face whose surface record is 0xd3",
        "dev L2-pass parts read",
        sum(1 for r in files if r["l2_status"] == "pass"),
        sum(1 for r in present if r["l2_status"] == "pass"),
        "files CSV covers every part read",
        label="candidate" if present else "negative",
    )
    if exact:
        ran = [r for r in exact if r["exact_status"] == "ok"]
        revolution_parts = [r for r in ran if int(r["fitted_revolution"])]
        add(
            "DYN826_exact_ran",
            "Dev parts the exact path (export + refine_face_groups) finished within 300 s",
            "dev parts read",
            len(exact),
            len(ran),
            "statuses: " + ";".join(f"{k}:{v}" for k, v in sorted(collections.Counter(r["exact_status"] for r in exact).items())),
            label="fact",
        )
        add(
            "DYN826_exact_revolution_parts",
            "parts with >= 1 SURFACE_OF_REVOLUTION group from fit_revolution_group",
            "exact-ran parts",
            len(ran),
            len(revolution_parts),
            "groups: " + str(sum(int(r["fitted_revolution"]) for r in ran)),
            label="fact",
        )
        add(
            "DYN826_exact_revolution_with_d3",
            "of the parts with a fitted revolution, those carrying a 0xd3 face surface",
            "parts with a fitted revolution",
            len(revolution_parts),
            sum(1 for r in revolution_parts if r["carries_0xd3"] == "1"),
            "the superset problem: most fitted revolutions are not 0xd3 store surfaces",
        )
        d3_parts = [r for r in ran if r["carries_0xd3"] == "1"]
        add(
            "DYN826_exact_d3_parts_revolution",
            "of the exact-ran parts carrying 0xd3, those with a fitted revolution",
            "exact-ran 0xd3 parts",
            len(d3_parts),
            sum(1 for r in d3_parts if int(r["fitted_revolution"])),
            "",
        )
        add(
            "DYN826_exact_axis_agree",
            f"fitted revolutions in 0xd3 parts whose axis lies within {AXIS_REPORT_DEG} deg and {AXIS_REPORT_MM} mm of a 0xd3 axis line",
            "fitted revolution groups in 0xd3 parts",
            sum(int(r["fitted_revolution"]) for r in d3_parts),
            sum(int(r["revolution_agree"] or 0) for r in d3_parts),
            "reporting bin, not a tolerance",
        )
    if groups is not None:
        large = [r for r in groups if int(r["points"]) >= D3_GROUP_MIN_POINTS]
        entities = collections.Counter(r["fitted_entity"] for r in large)
        small = collections.Counter(r["fitted_entity"] for r in groups if int(r["points"]) < D3_GROUP_MIN_POINTS)
        add(
            "DYN826_exact_d3_groups_revolution",
            f"exact-path groups of >= {D3_GROUP_MIN_POINTS} points with >= {D3_GROUP_SHARE:.0%} of them on a 0xd3 surface, fitted as SURFACE_OF_REVOLUTION",
            "groups on a 0xd3 surface (0xd3 parts)",
            len(large),
            entities.get("SURFACE_OF_REVOLUTION", 0),
            "fits: "
            + ";".join(f"{k}:{v}" for k, v in sorted(entities.items()))
            + f"; smaller groups ({sum(small.values())}): "
            + ";".join(f"{k}:{v}" for k, v in sorted(small.items())),
        )
    return claims


# --- exact path cross-check ---------------------------------------------------


class _Timeout(Exception):
    pass


def _alarm(_signum, _frame):
    raise _Timeout


def line_agreement(origin_a, axis_a, origin_b, axis_b):
    """``(angle_deg, distance_mm)`` between two axis lines."""
    cosine = min(1.0, abs(_dot(axis_a, axis_b)) / (_norm(axis_a) * _norm(axis_b)))
    angle = math.degrees(math.acos(cosine))
    unit_b = tuple(c / _norm(axis_b) for c in axis_b)
    d = _sub(origin_a, origin_b)
    h = _dot(d, unit_b)
    distance = _norm((d[0] - h * unit_b[0], d[1] - h * unit_b[1], d[2] - h * unit_b[2]))
    return angle, distance


def _exact_work(item):
    sha, l2_status, local = item
    E, _grid, _curve_index, _SG = _modules()
    from catpart.brep.surface_fit import refine_face_groups
    from catpart.geometry.export import export_mesh_with_faces

    row = {column: "" for column in EXACT_COLUMNS}
    row.update(sha256=sha, l2_status=l2_status)
    data = local.read_bytes()
    try:
        records = E._record_index(data)
    except (IndexError, ValueError, struct.error):
        records = None
    axes = []
    if records:
        faces = face_surfaces(E, records)
        for surface_id, kind in faces.items():
            if kind != REVOLUTION:
                continue
            payload = records[surface_id][1]
            refs = E._references(payload)
            parsed = None if refs is None else parse_d3(payload[refs[1] :])
            if parsed is not None:
                axes.append((parsed["origin"], parsed["w"]))
    row["carries_0xd3"] = int(bool(records) and any(k == REVOLUTION for k in face_surfaces(E, records).values()))
    previous = signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(EXACT_TIMEOUT_S)
    try:
        _summary, vertices, _triangles, groups = export_mesh_with_faces(data)
        refined, fitted = refine_face_groups(vertices, groups)
    except _Timeout:
        row["exact_status"] = "timeout"
        return row
    except Exception as error:  # noqa: BLE001 - the class is the row's status
        row["exact_status"] = f"error:{type(error).__name__}"
        return row
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
    surfaces = [s for s in fitted.values() if s is not None]
    revolutions = [s for s in surfaces if s.entity == "SURFACE_OF_REVOLUTION"]
    row.update(exact_status="ok", groups=len(refined), fitted=len(surfaces), fitted_revolution=len(revolutions))
    if revolutions and axes:
        best = []
        agree = 0
        for surface in revolutions:
            origin = tuple(float(c) for c in surface.params["origin"])
            axis = tuple(float(c) for c in surface.params["axis"])
            pairs = [line_agreement(origin, axis, o, w) for o, w in axes]
            angle, distance = min(pairs, key=lambda p: (p[0] > AXIS_REPORT_DEG, p[1], p[0]))
            best.append((angle, distance))
            agree += int(angle <= AXIS_REPORT_DEG and distance <= AXIS_REPORT_MM)
        angle, distance = min(best, key=lambda p: (p[1], p[0]))
        row.update(
            revolution_best_deg=f"{angle:.4g}",
            revolution_best_mm=f"{distance:.4g}",
            revolution_agree=agree,
        )
    return row


def d3_surfaces(E, SG, records):
    """``(record_id, parsed, window_samples)`` of every evaluable 0xd3."""
    out = []
    for rid in sorted(r for r, (cls, _p) in records.items() if cls == REVOLUTION):
        payload = records[rid][1]
        refs = E._references(payload)
        parsed = None if refs is None or len(refs[0]) != 1 else parse_d3(payload[refs[1] :])
        if parsed is None:
            continue
        profile = profile_function(E, SG, records, refs[0][0])
        if len(profile) == 1:
            continue
        _label, t0, t1, function = profile
        if parsed["v_min"] < 0.0 or t0 + parsed["v_max"] > t1 + 1e-9 * max(1.0, abs(t1)):
            continue
        samples = _sample(function, t0 + parsed["v_min"], t0 + parsed["v_max"], PROFILE_SAMPLES)
        if samples is not None:
            out.append((rid, parsed, samples))
    return out


def _exact_d3_work(item):
    """Exact-path groups whose points lie on a 0xd3 surface, and their fit."""
    sha, _l2_status, local = item
    E, _grid, _curve_index, SG = _modules()
    from catpart.brep import surface_fit as sf
    from catpart.geometry.export import export_mesh_with_faces

    data = local.read_bytes()
    records = E._record_index(data)
    surfaces = d3_surfaces(E, SG, records) if records else []
    previous = signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(EXACT_TIMEOUT_S)
    try:
        _summary, vertices, _triangles, groups = export_mesh_with_faces(data)
        refined, fitted = sf.refine_face_groups(vertices, groups)
    except (_Timeout, Exception):  # noqa: BLE001 - the part then has no group rows
        return []
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
    rows = []
    for group in refined:
        triangles, _refs = sf._group_triangles(vertices, group)
        points = sorted({tuple(float(c) for c in p) for t in triangles for p in t})
        if not points:
            continue
        on = set()
        for _rid, parsed, samples in surfaces:
            window = (parsed["u_min"] / parsed["scale"], parsed["u_max"] / parsed["scale"])
            _all, inside = support_indices(
                points, samples, parsed["origin"], parsed["w"], parsed["u"], parsed["v"], window
            )
            on |= inside
        if len(on) < D3_GROUP_SHARE * len(points):
            continue
        surface = fitted.get((group.face_id, group.component_id))
        row = {
            "sha256": sha,
            "face_id": group.face_id,
            "component_id": group.component_id,
            "points": len(points),
            "on_0xd3": len(on),
            "fitted_entity": "unfitted" if surface is None else surface.entity,
            "axis_deg": "",
            "axis_mm": "",
        }
        if surface is not None and surface.entity == "SURFACE_OF_REVOLUTION":
            origin = tuple(float(c) for c in surface.params["origin"])
            axis = tuple(float(c) for c in surface.params["axis"])
            angle, distance = min(
                (line_agreement(origin, axis, p["origin"], p["w"]) for _r, p, _s in surfaces),
                key=lambda pair: (pair[1], pair[0]),
            )
            row.update(axis_deg=f"{angle:.4g}", axis_mm=f"{distance:.4g}")
        rows.append(row)
    return rows


# --- output -----------------------------------------------------------------


def write_csv(path: Path, columns, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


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


def rebuild_claims(out_dir: Path, scan=None, missing=None):
    """Claims from the committed CSVs (+ the scan counters when building)."""
    kinds = _read(out_dir, KINDS_CSV, KIND_COLUMNS)
    d3 = _read(out_dir, D3_CSV, D3_COLUMNS)
    files = _read(out_dir, FILES_CSV, FILE_COLUMNS)
    exact = _read(out_dir, EXACT_CSV, EXACT_COLUMNS) if (out_dir / EXACT_CSV).is_file() else []
    groups = (
        _read(out_dir, D3_GROUPS_CSV, D3_GROUP_COLUMNS) if (out_dir / D3_GROUPS_CSV).is_file() else None
    )
    return kinds, d3, files, exact, groups


# --- --check: corpus-free re-derivation ------------------------------------


def check(out_dir: Path) -> int:
    kinds, d3, files, exact, groups = rebuild_claims(out_dir)
    claims = _read(out_dir, CLAIMS_CSV, CLAIM_COLUMNS)
    problems = []

    def expect(label, got, want):
        if str(got) != str(want):
            problems.append(f"{label}: {got} != {want}")

    by_kind = {row["kind"]: row for row in kinds}
    by_claim = {row["claim"]: row for row in claims}
    expect("claims unique", len(by_claim), len(claims))
    expect("files sorted unique", [r["sha256"] for r in files], sorted({r["sha256"] for r in files}))
    expect("kinds sorted unique", [r["kind"] for r in kinds], sorted({r["kind"] for r in kinds}))
    for row in kinds:
        face = int(row["face_records"])
        for field in ("curve_ref_records", "axis_records", "frame_records", "curve_axis_records"):
            if int(row[field]) > face:
                problems.append(f"{row['kind']}: {field} exceeds face_records")
        if int(row["frame_records"]) > int(row["axis_records"]):
            problems.append(f"{row['kind']}: frame exceeds axis")
        if int(row["face_records"]) > int(row["class_records"]):
            problems.append(f"{row['kind']}: face records exceed class records")
        if not int(row["len_min"]) <= float(row["len_median"]) <= int(row["len_max"]):
            problems.append(f"{row['kind']}: length order")
    for name, field in ((hexclass(REVOLUTION), "n_0xd3"), (hexclass(EXTRUSION), "n_0xd2")):
        row = by_kind.get(name)
        expect(f"{name} face records (files csv)", sum(int(r[field]) for r in files), row["face_records"] if row else 0)
        expect(f"{name} files (files csv)", sum(1 for r in files if int(r[field])), row["files"] if row else 0)
    expect(
        "face surfaces total",
        sum(int(r["face_surfaces"]) for r in files),
        sum(int(r["face_records"]) for r in kinds),
    )
    d3_face = sum(1 for r in d3 if r["face_referenced"] == "1")
    expect("0xd3 face-referenced records", d3_face, by_kind[hexclass(REVOLUTION)]["face_records"] if hexclass(REVOLUTION) in by_kind else 0)
    for row in d3:
        if row["on_surface_v"] != "" and int(row["on_surface_uv"]) > int(row["on_surface_v"]):
            problems.append(f"d3 {row['sha256'][:12]}/{row['record_id']}: uv support exceeds v support")
        if row["meridian_ok"] != "":
            expect(
                f"d3 {row['record_id']} meridian flag",
                row["meridian_ok"],
                int(float(row["meridian_dev_mm"]) <= MERIDIAN_TOL),
            )
    d3_shas = {r["sha256"] for r in files if int(r["n_0xd3"])}
    for row in exact:
        expect(f"exact {row['sha256'][:12]} carries", row["carries_0xd3"], int(row["sha256"] in d3_shas))
        if row["exact_status"] == "ok" and int(row["fitted_revolution"]) > int(row["fitted"]):
            problems.append(f"exact {row['sha256'][:12]}: revolution exceeds fitted")
        if row["revolution_agree"] != "" and int(row["revolution_agree"]) > int(row["fitted_revolution"]):
            problems.append(f"exact {row['sha256'][:12]}: agree exceeds revolutions")
    try:
        scan, missing = _scan_from_claims(claims)
    except (KeyError, ValueError, IndexError) as error:
        problems.append(f"scan counters from claims: {error!r}")
        scan, missing = collections.Counter(), 0
    expect("files rows", len(files), scan["ok"])
    expect("e5 index files", sum(int(r["e5_index"]) for r in files), scan["index"])
    for row in groups or []:
        if int(row["on_0xd3"]) > int(row["points"]) or int(row["on_0xd3"]) < D3_GROUP_SHARE * int(row["points"]):
            problems.append(f"d3 group {row['sha256'][:12]}/{row['face_id']}: share out of bin")
        if row["sha256"] not in d3_shas:
            problems.append(f"d3 group {row['sha256'][:12]}: part carries no 0xd3")
    rebuilt = make_claims(scan, missing, kinds, d3, files, exact, groups)
    expect("claim ids", [r["claim"] for r in claims], [r["claim"] for r in rebuilt])
    for got, want in zip(claims, rebuilt, strict=False):
        for field in CLAIM_COLUMNS:
            expect(f"claim {want['claim']} {field}", got[field], want[field])
    if problems:
        for problem in problems:
            print(f"FAIL {problem}", file=sys.stderr)
        return 1
    print(f"ok: {len(kinds)} kinds, {len(d3)} 0xd3 records, {len(files)} files, {len(exact)} exact rows, {len(claims)} claims")
    return 0


# --- --selftest ---------------------------------------------------------------


def _d3_bytes(origin, u, v, w, limits, scale, markers=(1.0, 1.0)):
    body = struct.pack("<16d", *origin, *u, *v, *w, *limits)
    body += struct.pack("<2I", 0, 1) + struct.pack("<d", scale) + struct.pack("<2d", *markers)
    body += struct.pack("<d", 0.0) + struct.pack("<I", 0) + struct.pack("<d", 0.5)
    return body


def selftest() -> int:
    problems = []
    frame = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    good = _d3_bytes(*frame, (0.0, math.pi * 2.0, 0.0, 1.0), 2.0)
    if len(good) != D3_REMAINDER:
        problems.append(f"d3 fixture length {len(good)}")
    parsed = parse_d3(good)
    if parsed is None or parsed["scale"] != 2.0 or parsed["w"] != (0.0, 0.0, 1.0):
        problems.append("d3 parse")
    left = _d3_bytes(frame[0], frame[1], frame[2], (0.0, 0.0, -1.0), (0.0, 1.0, 0.0, 1.0), 1.0)
    if parse_d3(left) is not None:
        problems.append("left-handed frame accepted")
    if parse_d3(_d3_bytes(*frame, (0.0, 1.0, 0.0, 1.0), 1.0, markers=(1.0, 0.0))) is not None:
        problems.append("bad marker accepted")
    if parse_d3(_d3_bytes(*frame, (0.0, 7.0, 0.0, 1.0), 1.0)) is not None:
        problems.append("over-full turn accepted")
    if parse_d3(good[:-1]) is not None:
        problems.append("short record accepted")
    if axis_flags(good) != (True, True):
        problems.append("frame not flagged")
    if axis_flags(struct.pack("<3d", 0.6, 0.8, 0.0) + bytes(16)) != (True, False):
        problems.append("lone axis not flagged")
    if axis_flags(struct.pack("<3d", 0.6, 0.8, 0.1)) != (False, False):
        problems.append("non-unit triple flagged")
    lane = struct.pack("<5I", 2, 0, 0, 2, 0) + struct.pack("<2d", 0.0, 1.0) + struct.pack("<2I", 3, 3)
    poles = ((1.0, 0.0, 0.0), (2.0, 0.0, 1.0), (1.0, 0.0, 2.0))
    body = lane + b"\x00\x00" + b"".join(struct.pack("<3d", *p) for p in poles) + bytes(37)
    bs = parse_bspline_82(body)
    if bs is None or bs[0] != 2 or bs[3] != list(poles):
        problems.append("0x82 parse")
    if parse_bspline_82(lane + b"\x01\x00" + body[len(lane) + 2 :]) is not None:
        problems.append("rational 0x82 accepted")
    dev, _ref = meridian_deviation(list(poles), (0.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    if dev != 0.0:
        problems.append("meridian deviation of an in-plane profile")
    dev, _ref = meridian_deviation(list(poles) + [(1.0, 0.5, 1.0)], (0.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    if not dev > MERIDIAN_TOL:
        problems.append("off-plane profile passes")
    if not angle_in_window(-0.1, 6.0, 6.5) or angle_in_window(1.0, 0.0, 0.5):
        problems.append("angle window")
    angle, distance = line_agreement((0.0, 1.0, 5.0), (0.0, 0.0, 2.0), (0.0, 0.0, 0.0), (0.0, 0.0, -1.0))
    if angle > 1e-9 or abs(distance - 1.0) > 1e-12:
        problems.append("line agreement")
    # Vertex support: a cylinder band (profile line r = 1, h in [0, 1]).
    samples = [(1.0, 0.0, h / 8.0) for h in range(9)]
    ring = [(math.cos(a / 10.0), math.sin(a / 10.0), 0.5) for a in range(63)]
    on, inside = _support(ring, samples, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, math.pi))
    if on != 63 or inside != 32:
        problems.append(f"support {on}/{inside}")
    if label_for(16, 16) != "candidate" or label_for(30, 30) != "confirmed" or label_for(0, 5) != "negative":
        problems.append("labels")
    if problems:
        for problem in problems:
            print(f"FAIL {problem}", file=sys.stderr)
        return 1
    print("selftest ok")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--out-dir", type=Path, default=DATA)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--exact", action="store_true", help="run the exact-path cross-check")
    parser.add_argument(
        "--exact-d3", action="store_true", help="map the exact-path groups of the 0xd3 parts to 0xd3 surfaces"
    )
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.check:
        return check(args.out_dir)
    if args.corpus_root is None:
        parser.error("--corpus-root is required to build")
    items, missing = dev_items(args.corpus_root)
    if args.exact_d3:
        d3_parts = {r["sha256"] for r in _read(args.out_dir, FILES_CSV, FILE_COLUMNS) if int(r["n_0xd3"])}
        nested = _run(_exact_d3_work, [i for i in items if i[0] in d3_parts], args.jobs, chunksize=1)
        rows = sorted((r for part in nested for r in part), key=lambda r: (r["sha256"], str(r["face_id"]), str(r["component_id"])))
        write_csv(args.out_dir / D3_GROUPS_CSV, D3_GROUP_COLUMNS, rows)
    elif args.exact:
        rows = _run(_exact_work, items, args.jobs, chunksize=1)
        rows.sort(key=lambda r: r["sha256"])
        write_csv(args.out_dir / EXACT_CSV, EXACT_COLUMNS, rows)
    else:
        scan, kind_rows, d3, files = aggregate(_run(_work, items, args.jobs))
        write_csv(args.out_dir / KINDS_CSV, KIND_COLUMNS, kind_rows)
        write_csv(args.out_dir / D3_CSV, D3_COLUMNS, d3)
        write_csv(args.out_dir / FILES_CSV, FILE_COLUMNS, files)
    kinds, d3, files, exact, groups = rebuild_claims(args.out_dir)
    previous = _read(args.out_dir, CLAIMS_CSV, CLAIM_COLUMNS) if (args.out_dir / CLAIMS_CSV).is_file() else None
    if args.exact or args.exact_d3:
        if previous is None:
            raise SystemExit("run the census first: the claims need its scan counters")
        scan, missing = _scan_from_claims(previous)
    claims = make_claims(scan, missing, kinds, d3, files, exact, groups)
    write_csv(args.out_dir / CLAIMS_CSV, CLAIM_COLUMNS, claims)
    print(f"wrote {len(kinds)} kinds, {len(d3)} 0xd3 records, {len(files)} files, {len(exact)} exact rows, {len(claims)} claims")
    return 0


def _scan_from_claims(claims):
    by_claim = {row["claim"]: row for row in claims}
    scan = collections.Counter()
    read_claim = by_claim["DYN826_files_read"]
    scan["ok"] = int(read_claim["passes"])
    note = dict(part.split(": ") for part in read_claim["note"].split("; "))
    scan["sha-mismatch"] = int(note["sha mismatch"])
    scan["index"] = int(by_claim["DYN826_e5_index_dev"]["passes"])
    store = by_claim["DYN826_e5_in_store_spans"]
    scan["store_record_files"] = int(store["passes"])
    scan["store_records"] = int(store["note"].split(";")[0].split(": ")[1])
    return scan, int(note["missing locally"])


if __name__ == "__main__":
    sys.exit(main())
