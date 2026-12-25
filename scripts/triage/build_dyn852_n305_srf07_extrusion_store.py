#!/usr/bin/env python3
"""dyn-852 (N-305, #831): SRF-07 extrusion 0xd2 store record census.

SRF-07 (extruded surface) was left documented-open by BR4 on the superset
bound: a circular-profile extrusion IS a cylinder, so the tessellation cannot
separate construction history.  The store E5 graph carries class 0xd2 records.
This census asks the same store-side question #830 asked for SRF-06:

* every Dev CATPart's E5 record index (``e5_planar._record_index``) is walked
  to count class-0xd2 records, their face references, their located store-span
  records and their profile chains;
* each 0xd2 payload closes a measured 80-byte remainder layout: one reference
  (the profile curve), a unit extrusion direction, ``(v_min, v_max, 1.0)``,
  ``(0, slot_b, u_limit)`` and a ``(1, k)`` tail pair;
* every profile reference is classified by chain (0x82 / 0x78 3D B-spline or
  Hermite, 0xaa / 0xa0 / 0x98 2D p-curve on a 0xc8 plane, behind a 0xc0
  curve wrapper) and evaluated when its record closes.  The 0xa0 trailer
  subrange reading and the 0x98 partial-ellipse reading are measured here;
  the shipped parsers are not changed;
* an independent profile-planarity check and L2 mesh-vertex support check
  measure the surface ``profile(t) + v * direction`` inside ``[v_min, v_max]``
  (``1e-3`` mm, ``surface_fit.TOL_MM``);
* ``--exact`` runs the fitness exact path on the 32 Dev parts with a
  face-referenced 0xd2 record to count fitted surface entities, including
  ``SURFACE_OF_LINEAR_EXTRUSION``.  The exact emitter does not ship an
  extrusion fitter (follow-up issue #861), so the expected count is zero.

``--check`` reads the five committed CSVs only and validates the frame,
layout, chain and claim invariants and the note tables; ``--selftest`` pins
the pure helpers.

Run::

    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn852_n305_srf07_extrusion_store.py \\
        --scan --corpus-root /home/alan/dev/catpart-corpus --jobs 4
    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn852_n305_srf07_extrusion_store.py \\
        --exact --corpus-root /home/alan/dev/catpart-corpus --jobs 4
    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn852_n305_srf07_extrusion_store.py --check
    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn852_n305_srf07_extrusion_store.py --selftest
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import importlib.util
import io
import math
import signal
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CENSUS_FILES = ROOT / "docs/evidence/data/brep-census-files.csv"
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2026-12-17-dyn-852-n305-srf07-extrusion-store.md"

RECORDS_CSV = "dyn-852-n305-d2-records.csv"
FILES_CSV = "dyn-852-n305-files.csv"
CHAINS_CSV = "dyn-852-n305-chains.csv"
EXACT_CSV = "dyn-852-n305-exact-parts.csv"
CLAIMS_CSV = "dyn-852-n305-claims.csv"

BEGIN = "<!-- dyn-852:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-852:result-table:end -->"

FACE = 0x00
PLANE = 0xC8
CURVE = 0xC0
BSPLINE_3D = 0x82
HERMITE_3D = 0x78
BSPLINE_2D = 0xAA
SPLINE_A0 = 0xA0
ELLIPSE_98 = 0x98
CIRCLE_CURVE = 0xBF
WRAPPER_6E = 0x6E
EXTRUSION = 0xD2

D2_REMAINDER = 80
UNIT_TOL = 1e-9
PLANAR_TOL = 1e-6
SUPPORT_TOL = 1e-3
V_WINDOW_SLACK = 1e-6
PROFILE_SAMPLES = 1024
PLANARITY_SAMPLES = 128
EXACT_TIMEOUT_S = 300
CONFIRMED_BAR = 0.98
CONFIRMED_MIN_OBS = 30

RECORD_COLUMNS = (
    "sha256",
    "sha12",
    "record_id",
    "face_referenced",
    "payload_len",
    "layout_ok",
    "direction_norm",
    "direction_unit",
    "v_min",
    "v_max",
    "v_span",
    "slot_a",
    "slot_b",
    "slot_b_zero",
    "u_limit",
    "slot_b_le_limit",
    "tail_a",
    "tail_k",
    "profile_chain",
    "profile_evaluable",
    "profile_variant",
    "profile_refused",
    "shipped_basis_ok",
    "planarity_dev_mm",
    "planarity_ok",
    "mesh_vertices",
    "on_surface",
    "on_surface_vwindow",
)
FILE_COLUMNS = (
    "sha256",
    "l2_status",
    "e5_index",
    "store_records",
    "face_surfaces",
    "n_0xd2_face",
    "n_0xd2_class",
)
CHAIN_COLUMNS = (
    "chain",
    "records",
    "files",
    "face_referenced",
    "layout_ok",
    "evaluable",
    "a0_subrange_variant",
    "ellipse_partial_variant",
    "refused_plane_basis",
    "refused_a0_shape",
    "refused_missing",
    "refused_unsupported",
    "refused_other",
)
EXACT_COLUMNS = (
    "sha256",
    "l2_status",
    "carries_0xd2",
    "exact_status",
    "groups",
    "fitted",
    "fitted_extrusion",
    "fitted_entities",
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


# --- dynamic helpers --------------------------------------------------------


_MODULES: dict[str, object] = {}


def _load_module(name: str):
    if name not in _MODULES:
        spec = importlib.util.spec_from_file_location(
            name, ROOT / "scripts/triage" / f"{name}.py"
        )
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _MODULES[name] = module
    return _MODULES[name]


def _modules():
    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))
    from catpart.brep import curve_index, spline_geometry
    from catpart.geometry import e5_planar, grid

    return e5_planar, grid, curve_index, spline_geometry


# --- pure helpers (exercised by --selftest) ---------------------------------


def hexclass(value: int) -> str:
    return f"0x{value:02x}"


def fmt_rate(passes: int, observations: int) -> str:
    return f"{passes / observations:.6f}" if observations else ""


def fmt_float(value: float | None, digits: int = 6) -> str:
    return "" if value is None else f"{value:.{digits}g}"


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


def parse_d2(remainder: bytes) -> dict | None:
    """The 0xd2 80-byte remainder layout, or ``None``."""
    if len(remainder) != D2_REMAINDER:
        return None
    values = struct.unpack_from("<9d", remainder, 0)
    if not all(math.isfinite(value) for value in values):
        return None
    direction = values[0:3]
    v_min, v_max, v_marker = values[3:6]
    slot_a, slot_b, u_limit = values[6:9]
    tail_a, tail_k = struct.unpack_from("<2I", remainder, 72)
    norm = _norm(direction)
    if abs(norm - 1.0) > UNIT_TOL:
        return None
    if v_marker != 1.0 or not v_min < v_max:
        return None
    if slot_a != 0.0 or slot_b < 0.0 or not 0.0 <= slot_b <= u_limit or u_limit <= 0.0:
        return None
    if tail_a != 1 or tail_k < 1:
        return None
    return {
        "direction": direction,
        "direction_norm": norm,
        "v_min": v_min,
        "v_max": v_max,
        "slot_a": slot_a,
        "slot_b": slot_b,
        "u_limit": u_limit,
        "tail_a": tail_a,
        "tail_k": tail_k,
    }


def _parse_a0_remainder(remainder: bytes):
    if len(remainder) < 42:
        return None
    head = struct.unpack_from("<7I", remainder, 0)
    span_count = head[3]
    if (
        head != (5, 0, 0, span_count, 0, 0, 0)
        or span_count < 2
        or len(remainder) != 42 + 60 * span_count
    ):
        return None
    knots = (0.0,) + struct.unpack_from(f"<{span_count - 1}d", remainder, 28)
    if not all(
        math.isfinite(value) and 0.0 < value < 1e6 for value in knots[1:]
    ) or any(knots[index] >= knots[index + 1] for index in range(len(knots) - 1)):
        return None
    multiplicities = struct.unpack_from(
        f"<{span_count + 1}I", remainder, 28 + 8 * (span_count - 1)
    )
    if multiplicities != (6,) + (3,) * (span_count - 2) + (6, span_count):
        return None
    start = 24 + 12 * span_count
    values = struct.unpack_from(f"<{4 * span_count}d", remainder, start)
    tail = start + 32 * span_count
    if struct.unpack_from("<H", remainder, tail)[0] != 1:
        return None
    accelerations = struct.unpack_from(f"<{2 * span_count}d", remainder, tail + 2)
    t0, t1 = struct.unpack_from("<2d", remainder, len(remainder) - 16)
    if not (
        math.isfinite(t0)
        and math.isfinite(t1)
        and 0.0 <= t0 < t1 <= knots[-1]
        and all(math.isfinite(value) for value in (*values, *accelerations))
    ):
        return None
    return (
        knots,
        values[:span_count],
        values[span_count : 2 * span_count],
        values[2 * span_count : 3 * span_count],
        values[3 * span_count :],
        accelerations[:span_count],
        accelerations[span_count:],
        t0,
        t1,
    )


def _plane_map(records, plane_id, E):
    record = records.get(plane_id)
    if record is None or record[0] != PLANE:
        return None
    basis = E._plane_basis(record[1])
    if basis is None:
        return None
    origin, u_axis, v_axis = basis

    def point(a: float, b: float):
        return tuple(origin[i] + a * u_axis[i] + b * v_axis[i] for i in range(3))

    return point


def _chain_label(records, curve_id, E) -> str:
    if curve_id not in records:
        return "missing"
    parts = []
    current = curve_id
    for _ in range(6):
        record = records.get(current)
        if record is None:
            parts.append("missing")
            break
        cls = record[0]
        parts.append(hexclass(cls))
        if cls in (PLANE, EXTRUSION, 0xC9, 0xCA, 0xCC, 0xD3):
            break
        refs = E._references(record[1])
        if refs is None or len(refs[0]) != 1:
            break
        current = refs[0][0]
    return ">".join(parts)


def profile_eval(records, curve_id, E, SG, d820, d826) -> dict:
    """``chain``, ``evaluable``, ``variant``, ``refused`` and evaluator."""
    chain = _chain_label(records, curve_id, E)

    def evaluate(cid: int):
        record = records.get(cid)
        if record is None:
            return None, "missing-target"
        cls, payload = record
        refs = E._references(payload)
        if cls == CURVE:
            if refs is None or len(refs[0]) != 1:
                return None, "unsupported-chain"
            return evaluate(refs[0][0])
        if cls == BSPLINE_3D:
            body = payload[refs[1] :] if refs is not None else payload
            parsed = d820.parse_bspline_3d(body)
            if parsed is None:
                return None, "parse-failed"
            degree, knots, mults, net = parsed
            params = {
                "degree": degree,
                "knots": knots,
                "multiplicities": mults,
                "control_points": net,
            }
            return (
                {
                    "t0": knots[0],
                    "t1": knots[-1],
                    "function": lambda t, p=params: SG.curve_evaluate(p, t),
                    "variant": "",
                },
                "",
            )
        if cls == HERMITE_3D:
            body = payload[refs[1] :] if refs is not None else payload
            parsed = d820.parse_hermite_3d(body)
            if parsed is None:
                return None, "parse-failed"
            knots = parsed[0]
            lanes = d820.hermite_3d_lanes(parsed)
            return (
                {
                    "t0": knots[0],
                    "t1": knots[-1],
                    "function": lambda t, k=knots, la=lanes: d820.hermite_eval(
                        k, la, t
                    ),
                    "variant": "",
                },
                "",
            )
        if cls == BSPLINE_2D:
            if refs is None or len(refs[0]) != 1:
                return None, "parse-failed"
            plane = _plane_map(records, refs[0][0], E)
            if plane is None:
                return None, "plane-basis-refused"
            parsed = d820.parse_bspline_2d(payload[refs[1] :])
            if parsed is None:
                return None, "parse-failed"
            degree, knots, mults, net = parsed
            params = {
                "degree": degree,
                "knots": knots,
                "multiplicities": mults,
                "control_points": net,
            }
            return (
                {
                    "t0": knots[0],
                    "t1": knots[-1],
                    "function": lambda t, p=params, pm=plane: pm(
                        *SG.curve_evaluate_2d(p, t)
                    ),
                    "variant": "",
                },
                "",
            )
        if cls == SPLINE_A0:
            if refs is None or len(refs[0]) != 1:
                return None, "parse-failed"
            plane = _plane_map(records, refs[0][0], E)
            if plane is None:
                return None, "plane-basis-refused"
            stage = d820.a0_stage(payload[refs[1] :], len(refs[0]))
            # The decoder reads sub-range trailers since #820; they keep
            # their own variant here.
            parsed = None if stage == "trailer-subrange" else E._spline_a0(payload)
            if parsed is not None:
                knots, us, vs, dus, dvs, acc_u, acc_v = parsed
                lanes = [(us, dus, acc_u), (vs, dvs, acc_v)]
                return (
                    {
                        "t0": knots[0],
                        "t1": knots[-1],
                        "function": lambda t, k=knots, la=lanes, pm=plane: pm(
                            *d820.hermite_eval(k, la, t)
                        ),
                        "variant": "",
                    },
                    "",
                )
            if stage != "trailer-subrange":
                return None, "a0-shape"
            extended = _parse_a0_remainder(payload[refs[1] :])
            if extended is None:
                return None, "a0-shape"
            knots, us, vs, dus, dvs, acc_u, acc_v, t0, t1 = extended
            lanes = [(us, dus, acc_u), (vs, dvs, acc_v)]
            return (
                {
                    "t0": t0,
                    "t1": t1,
                    "function": lambda t, k=knots, la=lanes, pm=plane: pm(
                        *d820.hermite_eval(k, la, t)
                    ),
                    "variant": "a0-trailer-subrange",
                },
                "",
            )
        if cls == ELLIPSE_98:
            if refs is None or len(refs[0]) != 1:
                return None, "parse-failed"
            plane = _plane_map(records, refs[0][0], E)
            if plane is None:
                return None, "plane-basis-refused"
            ellipse = d826.ellipse_full(E, payload)
            variant = ""
            if ellipse is None:
                ellipse = d826.ellipse_partial(payload[refs[1] :])
                variant = "ellipse-partial"
            if ellipse is None:
                return None, "parse-failed"
            cu, cv, semi_a, semi_b, theta0, scale, total = ellipse[:7]

            def point(t: float):
                theta = theta0 + t / scale
                return plane(
                    cu + semi_a * math.cos(theta),
                    cv + semi_b * math.sin(theta),
                )

            return (
                {
                    "t0": 0.0,
                    "t1": float(total),
                    "function": point,
                    "variant": variant,
                },
                "",
            )
        if cls == CIRCLE_CURVE:
            return None, "unsupported-chain"
        if cls == WRAPPER_6E:
            return None, "unsupported-chain"
        return None, "unsupported-chain"

    parsed, refused = evaluate(curve_id)
    if parsed is None:
        return {
            "chain": chain,
            "evaluable": False,
            "variant": "",
            "refused": refused,
            "function": None,
            "t0": None,
            "t1": None,
        }
    return {
        "chain": chain,
        "evaluable": True,
        "variant": parsed["variant"],
        "refused": "",
        "function": parsed["function"],
        "t0": parsed["t0"],
        "t1": parsed["t1"],
    }


def _sample(function, t0: float, t1: float, count: int):
    out = []
    for index in range(count + 1):
        point = function(t0 + (t1 - t0) * index / count)
        if point is None or not all(math.isfinite(c) for c in point):
            return None
        out.append(tuple(float(c) for c in point))
    return out


def planarity_deviation(samples) -> float:
    """Largest out-of-plane deviation of profile samples from one plane."""
    if len(samples) < 3:
        return 0.0
    p0 = samples[0]
    p1 = max(samples, key=lambda point: math.dist(point, p0))
    span = _sub(p1, p0)
    length = _norm(span)
    if length <= 1e-12:
        return 0.0
    axis = (span[0] / length, span[1] / length, span[2] / length)
    best_perp = None
    best_norm = -1.0
    for point in samples:
        delta = _sub(point, p0)
        along = _dot(delta, axis)
        perp = (
            delta[0] - along * axis[0],
            delta[1] - along * axis[1],
            delta[2] - along * axis[2],
        )
        norm = _norm(perp)
        if norm > best_norm:
            best_norm = norm
            best_perp = perp
    if best_perp is None or best_norm <= 1e-12:
        return 0.0
    normal = _cross(axis, best_perp)
    normal_norm = _norm(normal)
    if normal_norm <= 1e-12:
        return 0.0
    normal = (
        normal[0] / normal_norm,
        normal[1] / normal_norm,
        normal[2] / normal_norm,
    )
    return max(abs(_dot(_sub(point, p0), normal)) for point in samples)


def _perpendicular_basis(direction):
    ref = (1.0, 0.0, 0.0) if abs(direction[0]) < 0.9 else (0.0, 1.0, 0.0)
    u1 = _cross(ref, direction)
    n1 = _norm(u1)
    u1 = (u1[0] / n1, u1[1] / n1, u1[2] / n1)
    u2 = _cross(direction, u1)
    return u1, u2


def extrusion_support_indices(
    vertices,
    samples,
    direction,
    v_min: float,
    v_max: float,
):
    """Vertices on ``profile(t) + v * direction`` inside ``[v_min, v_max]``.

    Returns ``(on_surface, in_v_window, h_values)`` index sets and a
    per-vertex count; distance is the perpendicular distance from the vertex
    to the sampled profile polyline in the plane perpendicular to the unit
    direction, bounded by ``SUPPORT_TOL`` (1e-3 mm).
    """
    u1, u2 = _perpendicular_basis(direction)

    def project(point):
        return (
            _dot(point, u1),
            _dot(point, u2),
            _dot(point, direction),
        )

    poly = [project(point) for point in samples]
    us = [point[0] for point in poly]
    vs = [point[1] for point in poly]
    lo_u, hi_u = min(us) - SUPPORT_TOL, max(us) + SUPPORT_TOL
    lo_v, hi_v = min(vs) - SUPPORT_TOL, max(vs) + SUPPORT_TOL
    on, inside = set(), set()
    for index, vertex in enumerate(vertices):
        pu, pv, ph = project(vertex)
        if not (lo_u <= pu <= hi_u and lo_v <= pv <= hi_v):
            continue
        best = math.inf
        best_h = 0.0
        for seg in range(len(poly) - 1):
            au, av, ah = poly[seg]
            bu, bv, bh = poly[seg + 1]
            du, dv = bu - au, bv - av
            length2 = du * du + dv * dv
            if length2 == 0.0:
                s = 0.0
            else:
                s = max(0.0, min(1.0, ((pu - au) * du + (pv - av) * dv) / length2))
            dist = math.hypot(pu - au - s * du, pv - av - s * dv)
            if dist < best:
                best = dist
                best_h = ah + s * (bh - ah)
        if best > SUPPORT_TOL:
            continue
        on.add(index)
        v_parameter = ph - best_h
        slack = V_WINDOW_SLACK * max(1.0, abs(v_min), abs(v_max))
        if v_min - slack <= v_parameter <= v_max + slack:
            inside.add(index)
    return on, inside


# --- census -----------------------------------------------------------------


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _face_surfaces(E, records) -> dict[int, int]:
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


def _mesh_vertices(data):
    from catpart.geometry.export import export_mesh_with_faces

    try:
        _summary, vertices, _triangles, _groups = export_mesh_with_faces(data)
    except Exception:  # noqa: BLE001 - a failed export is a zero-vertex row
        return []
    return sorted({tuple(float(c) for c in vertex) for vertex in vertices})


def _scan_work(item):
    sha, l2_status, local = item
    E, grid, curve_index, SG = _modules()
    d820 = _load_module("dyn820_crv06_bspline_curves")
    d826 = _load_module("dyn826_srf06_revolution_store")
    data = local.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        return sha, l2_status, "sha-mismatch", None
    store_records = sum(
        len(grid._records(data, lo, hi)) for lo, hi in curve_index._store_spans(data)
    )
    try:
        records = E._record_index(data)
    except (IndexError, ValueError, struct.error):
        records = None
    measured = {"store_records": store_records, "index": records is not None}
    if not records:
        return sha, l2_status, "ok", measured

    faces = _face_surfaces(E, records)
    d2_ids = sorted(rid for rid, (cls, _payload) in records.items() if cls == EXTRUSION)
    rows = []
    vertices = None
    for rid in d2_ids:
        payload = records[rid][1]
        refs = E._references(payload)
        row = {column: "" for column in RECORD_COLUMNS}
        row.update(
            sha256=sha,
            sha12=sha[:12],
            record_id=rid,
            face_referenced=int(rid in faces),
            payload_len=len(payload),
        )
        if refs is not None:
            row["profile_chain"] = _chain_label(records, refs[0][0], E)
        parsed = (
            None if refs is None or len(refs[0]) != 1 else parse_d2(payload[refs[1] :])
        )
        row["layout_ok"] = int(parsed is not None)
        if parsed is not None:
            direction = parsed["direction"]
            v_min = parsed["v_min"]
            v_max = parsed["v_max"]
            row.update(
                direction_norm=f"{parsed['direction_norm']:.12g}",
                direction_unit=int(abs(parsed["direction_norm"] - 1.0) <= UNIT_TOL),
                v_min=f"{v_min:.12g}",
                v_max=f"{v_max:.12g}",
                v_span=f"{v_max - v_min:.12g}",
                slot_a=f"{parsed['slot_a']:.12g}",
                slot_b=f"{parsed['slot_b']:.12g}",
                slot_b_zero=int(parsed["slot_b"] == 0.0),
                u_limit=f"{parsed['u_limit']:.12g}",
                slot_b_le_limit=int(parsed["slot_b"] <= parsed["u_limit"]),
                tail_a=parsed["tail_a"],
                tail_k=parsed["tail_k"],
            )
            row["shipped_basis_ok"] = int(E._d2_basis(records, rid) is not None)
        profile = (
            profile_eval(records, refs[0][0], E, SG, d820, d826)
            if refs is not None and len(refs[0]) == 1
            else {
                "chain": row["profile_chain"],
                "evaluable": False,
                "variant": "",
                "refused": "missing-target",
                "function": None,
                "t0": None,
                "t1": None,
            }
        )
        row["profile_chain"] = profile["chain"]
        row["profile_evaluable"] = int(profile["evaluable"])
        row["profile_variant"] = profile["variant"]
        row["profile_refused"] = profile["refused"]
        if parsed is not None and profile["evaluable"]:
            samples = _sample(
                profile["function"],
                profile["t0"],
                profile["t1"],
                PLANARITY_SAMPLES,
            )
            if samples is not None:
                deviation = planarity_deviation(samples)
                row["planarity_dev_mm"] = f"{deviation:.3e}"
                row["planarity_ok"] = int(deviation <= PLANAR_TOL)
                support_samples = _sample(
                    profile["function"],
                    profile["t0"],
                    profile["t1"],
                    PROFILE_SAMPLES,
                )
                if vertices is None:
                    vertices = _mesh_vertices(data)
                if support_samples is not None:
                    on, inside = extrusion_support_indices(
                        vertices,
                        support_samples,
                        parsed["direction"],
                        parsed["v_min"],
                        parsed["v_max"],
                    )
                    row.update(
                        mesh_vertices=len(vertices),
                        on_surface=len(on),
                        on_surface_vwindow=len(inside),
                    )
        rows.append(row)
    measured["records"] = rows
    measured["faces"] = len(faces)
    measured["n_0xd2_face"] = sum(1 for kind in faces.values() if kind == EXTRUSION)
    measured["n_0xd2_class"] = len(d2_ids)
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


def _run(worker, items, jobs: int, chunksize: int = 4):
    if jobs > 1:
        from multiprocessing import Pool

        with Pool(jobs) as pool:
            return pool.map(worker, items, chunksize=chunksize)
    return [worker(item) for item in items]


def _chain_rows(rows: list[dict]) -> list[dict]:
    grouped = collections.defaultdict(list)
    for row in rows:
        grouped[row["profile_chain"]].append(row)

    out = []
    for chain in sorted(grouped):
        group = grouped[chain]
        variants = collections.Counter(
            row["profile_variant"] for row in group if row["profile_variant"]
        )
        refused = collections.Counter(
            row["profile_refused"] for row in group if row["profile_refused"]
        )
        other = sum(
            number
            for reason, number in refused.items()
            if reason
            not in (
                "plane-basis-refused",
                "a0-shape",
                "missing-target",
                "unsupported-chain",
            )
        )
        out.append(
            {
                "chain": chain,
                "records": len(group),
                "files": len({row["sha256"] for row in group}),
                "face_referenced": sum(int(row["face_referenced"]) for row in group),
                "layout_ok": sum(int(row["layout_ok"]) for row in group),
                "evaluable": sum(int(row["profile_evaluable"]) for row in group),
                "a0_subrange_variant": variants.get("a0-trailer-subrange", 0),
                "ellipse_partial_variant": variants.get("ellipse-partial", 0),
                "refused_plane_basis": refused.get("plane-basis-refused", 0),
                "refused_a0_shape": refused.get("a0-shape", 0),
                "refused_missing": refused.get("missing-target", 0),
                "refused_unsupported": refused.get("unsupported-chain", 0),
                "refused_other": other,
            }
        )
    return out


def aggregate(results):
    scan = collections.Counter()
    records = []
    files = []
    for sha, l2_status, status, measured in results:
        scan[status] += 1
        if measured is None:
            continue
        scan["store_records"] += measured["store_records"]
        scan["store_record_files"] += int(measured["store_records"] > 0)
        scan["index"] += int(measured["index"])
        records.extend(measured.get("records", []))
        files.append(
            {
                "sha256": sha,
                "l2_status": l2_status,
                "e5_index": int(measured["index"]),
                "store_records": measured["store_records"],
                "face_surfaces": measured.get("faces", 0),
                "n_0xd2_face": measured.get("n_0xd2_face", 0),
                "n_0xd2_class": measured.get("n_0xd2_class", 0),
            }
        )
    records.sort(key=lambda row: (row["sha256"], int(row["record_id"])))
    files.sort(key=lambda row: row["sha256"])
    return scan, records, files, _chain_rows(records)


# --- exact path cross-check ---------------------------------------------------


class _Timeout(Exception):
    pass


def _alarm(_signum, _frame):
    raise _Timeout


def _exact_work(item):
    sha, l2_status, local = item
    from catpart.brep.surface_fit import refine_face_groups
    from catpart.geometry.export import export_mesh_with_faces

    row = {column: "" for column in EXACT_COLUMNS}
    row.update(sha256=sha, l2_status=l2_status, carries_0xd2=1)
    data = local.read_bytes()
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
    surfaces = [surface for surface in fitted.values() if surface is not None]
    entities = collections.Counter(surface.entity for surface in surfaces)
    row.update(
        exact_status="ok",
        groups=len(refined),
        fitted=len(surfaces),
        fitted_extrusion=entities.get("SURFACE_OF_LINEAR_EXTRUSION", 0),
        fitted_entities=";".join(
            f"{name}:{number}" for name, number in sorted(entities.items())
        ),
    )
    return row


# --- claims -------------------------------------------------------------------


def make_claims(scan, missing, chain_rows, records, files, exact):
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
        "DYN852_files_read",
        "Dev CATParts read with a matching sha256",
        "dev parts",
        read + scan["sha-mismatch"] + missing,
        read,
        f"missing locally: {missing}; sha mismatch: {scan['sha-mismatch']}",
        label="fact",
    )
    add(
        "DYN852_e5_index_dev",
        "parts whose E5 record index builds (CATPrtCont admitted runs)",
        "dev parts read",
        read,
        scan["index"],
        "e5_planar._record_index, unchanged",
        label="fact",
    )
    add(
        "DYN852_e5_in_store_spans",
        "admitted e5 0d records inside the located store spans",
        "dev parts read",
        read,
        scan["store_record_files"],
        f"records: {scan['store_records']}; the surface records live in CATPrtCont, not in the locate_store bodies",
    )
    add(
        "DYN852_d2_layout",
        "0xd2 records that close on the 80-byte layout law (one reference, unit direction, ordered v limits, slot_a=0, 0<=slot_b<=u_limit, tail (1,k))",
        "0xd2 class records",
        len(records),
        sum(int(row["layout_ok"]) for row in records),
        "one reference + direction |vmin,vmax,1.0| + (0,slot_b,u_limit) + (1,k)",
    )
    add(
        "DYN852_d2_face_referenced",
        "0xd2 class records referenced by a face",
        "0xd2 class records",
        len(records),
        sum(int(row["face_referenced"]) for row in records),
        "face surface record first reference; see files CSV",
        label="fact",
    )
    layout_rows = [row for row in records if int(row["layout_ok"])]
    add(
        "DYN852_d2_slot_b_zero",
        "0xd2 layout records whose third f64 slot (slot_b) is zero",
        "0xd2 layout records",
        len(layout_rows),
        sum(int(row["slot_b_zero"]) for row in layout_rows),
        "nonzero slot_b records carry 0<slot_b<=u_limit; writer variant",
    )
    add(
        "DYN852_d2_shipped_basis",
        "0xd2 records the shipped e5_planar._d2_basis accepts",
        "0xd2 class records",
        len(records),
        sum(int(row["shipped_basis_ok"]) for row in records),
        "accepts only slot_b=0 and the 0xc0>0x98 full-ellipse-on-plane profile",
        label="fact",
    )
    evaluable_rows = [row for row in layout_rows if row["profile_evaluable"] != ""]
    add(
        "DYN852_d2_profile_evaluable",
        "0xd2 layout records whose profile reference evaluates (0x82/0x78 3D, 0xaa/0xa0/0x98 2D on plane, behind one 0xc0)",
        "0xd2 layout records",
        len(evaluable_rows),
        sum(int(row["profile_evaluable"]) for row in evaluable_rows),
        "chains: "
        + ";".join(
            f"{row['chain']}:{row['evaluable']}/{row['records']}" for row in chain_rows
        ),
    )
    planar_rows = [row for row in records if row["planarity_ok"] != ""]
    add(
        "DYN852_d2_profile_planar",
        "evaluable profiles whose samples lie in one plane within 1e-6 mm",
        "evaluable 0xd2 profiles",
        len(planar_rows),
        sum(int(row["planarity_ok"]) for row in planar_rows),
        "2D profiles on a plane are trivial; 0x82/0x78 3D chains are independently checked",
    )
    support_rows = [row for row in records if row["on_surface"] != ""]
    add(
        "DYN852_d2_vertex_support",
        "0xd2 records with >= 1 L2 mesh vertex within 1e-3 mm of the extruded surface inside [v_min, v_max]",
        "evaluable 0xd2 records with a profile window",
        len(support_rows),
        sum(1 for row in support_rows if int(row["on_surface_vwindow"]) > 0),
        "vertices: on_surface="
        + str(sum(int(row["on_surface"]) for row in support_rows))
        + ", v_window="
        + str(sum(int(row["on_surface_vwindow"]) for row in support_rows)),
    )
    present = [row for row in files if int(row["n_0xd2_face"])]
    add(
        "DYN852_d2_presence_dev",
        "Dev parts with a face whose surface record is 0xd2",
        "dev parts read",
        read,
        len(present),
        "label follows the 0xd2 census; files CSV covers every part read",
        label="candidate" if present else "negative",
    )
    add(
        "DYN852_d2_presence_l2pass_dev",
        "Dev L2-pass parts with a face whose surface record is 0xd2",
        "dev L2-pass parts read",
        sum(1 for row in files if row["l2_status"] == "pass"),
        sum(1 for row in present if row["l2_status"] == "pass"),
        "files CSV covers every part read",
        label="candidate" if present else "negative",
    )
    if exact:
        ran = [row for row in exact if row["exact_status"] == "ok"]
        add(
            "DYN852_exact_ran",
            "0xd2 parts the exact path (export + refine_face_groups) finished within 300 s",
            "0xd2 face parts",
            len(exact),
            len(ran),
            "statuses: "
            + ";".join(
                f"{name}:{number}"
                for name, number in sorted(
                    collections.Counter(row["exact_status"] for row in exact).items()
                )
            ),
            label="fact",
        )
        add(
            "DYN852_exact_extrusion_emitted",
            "exact-ran 0xd2 parts with >= 1 fitted SURFACE_OF_LINEAR_EXTRUSION group",
            "exact-ran 0xd2 parts",
            len(ran),
            sum(1 for row in ran if int(row["fitted_extrusion"] or 0) > 0),
            "surface_fit has no extrusion fitter and ALLOWED_ENTITIES lacks SURFACE_OF_LINEAR_EXTRUSION; tracked by #861",
        )
    return claims


def _scan_from_claims(claims):
    by_claim = {row["claim"]: row for row in claims}
    scan = collections.Counter()
    read_claim = by_claim["DYN852_files_read"]
    scan["ok"] = int(read_claim["passes"])
    note = dict(part.split(": ") for part in read_claim["note"].split("; "))
    scan["sha-mismatch"] = int(note["sha mismatch"])
    scan["index"] = int(by_claim["DYN852_e5_index_dev"]["passes"])
    store = by_claim["DYN852_e5_in_store_spans"]
    scan["store_record_files"] = int(store["passes"])
    scan["store_records"] = int(store["note"].split(";")[0].split(": ")[1])
    return scan, int(note["missing locally"])


# --- output and checks ---------------------------------------------------------


def render_csv(rows: list[dict], columns) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def write_csv(path: Path, columns, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_csv(rows, columns), encoding="utf-8")


def _read(out_dir: Path, name: str, columns):
    path = out_dir / name
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != tuple(columns):
            raise SystemExit(f"{path}: header mismatch")
        return list(reader)


def _render_note_table(chain_rows, claims):
    def cell(value) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = [
        "### Profile chains",
        "| " + " | ".join(CHAIN_COLUMNS) + " |",
        "|" + "---|" * len(CHAIN_COLUMNS),
    ]
    for row in chain_rows:
        lines.append(
            "| " + " | ".join(cell(row[column]) for column in CHAIN_COLUMNS) + " |"
        )
    lines += [
        "",
        "### Claims",
        "| claim | observations | passes | rate | label |",
        "|---|---:|---:|---:|---|",
    ]
    for row in claims:
        lines.append(
            "| "
            + " | ".join(
                cell(root)
                for root in (
                    row["claim"],
                    row["observations"],
                    row["passes"],
                    row["rate"],
                    row["label"],
                )
            )
            + " |"
        )
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def _validate_committed(
    records: list[dict],
    files: list[dict],
    chain_rows: list[dict],
    exact: list[dict],
    claims: list[dict],
) -> list[str]:
    problems: list[str] = []

    def expect(label, got, want):
        if str(got) != str(want):
            problems.append(f"{label}: {got} != {want}")

    by_claim = {row["claim"]: row for row in claims}
    expect("claims unique", len(by_claim), len(claims))
    expect(
        "files sorted unique",
        [row["sha256"] for row in files],
        sorted({row["sha256"] for row in files}),
    )
    expect(
        "records sorted unique",
        [(row["sha256"], int(row["record_id"])) for row in records],
        sorted({(row["sha256"], int(row["record_id"])) for row in records}),
    )
    expect(
        "chains sorted unique",
        [row["chain"] for row in chain_rows],
        sorted({row["chain"] for row in chain_rows}),
    )
    file_by_sha = {row["sha256"]: row for row in files}
    for row in records:
        sha = row["sha256"]
        if sha not in file_by_sha:
            problems.append(f"record {sha[:12]}/{row['record_id']}: unknown file")
        if row["sha12"] != sha[:12]:
            problems.append(f"record {sha[:12]}/{row['record_id']}: sha12 mismatch")
        if row["layout_ok"] == "1":
            if row["direction_unit"] != "1" or row["slot_b_le_limit"] != "1":
                problems.append(f"record {sha[:12]}/{row['record_id']}: layout flags")
            if row["slot_b_zero"] != str(int(float(row["slot_b"]) == 0.0)):
                problems.append(f"record {sha[:12]}/{row['record_id']}: slot_b_zero")
        if row["profile_evaluable"] == "1" and row["profile_refused"]:
            problems.append(
                f"record {sha[:12]}/{row['record_id']}: evaluable has refused reason"
            )
        if row["profile_evaluable"] == "0" and not row["profile_refused"]:
            problems.append(
                f"record {sha[:12]}/{row['record_id']}: non-evaluable lacks reason"
            )
        if row["planarity_ok"] != "":
            expect(
                f"record {sha[:12]}/{row['record_id']} planarity flag",
                row["planarity_ok"],
                int(float(row["planarity_dev_mm"]) <= PLANAR_TOL),
            )
        if row["on_surface_vwindow"] != "":
            if int(row["on_surface_vwindow"]) > int(row["on_surface"]):
                problems.append(f"record {sha[:12]}/{row['record_id']}: window > on")
            if int(row["on_surface"]) > int(row["mesh_vertices"]):
                problems.append(f"record {sha[:12]}/{row['record_id']}: on > vertices")
    for row in files:
        part_records = [r for r in records if r["sha256"] == row["sha256"]]
        expect(
            f"file {row['sha256'][:12]} d2 face count",
            sum(int(r["face_referenced"]) for r in part_records),
            row["n_0xd2_face"],
        )
        expect(
            f"file {row['sha256'][:12]} d2 class count",
            len(part_records),
            row["n_0xd2_class"],
        )
        if int(row["n_0xd2_face"]) > int(row["face_surfaces"]):
            problems.append(f"file {row['sha256'][:12]}: d2 face > all faces")
        if int(row["e5_index"]) == 0 and part_records:
            problems.append(f"file {row['sha256'][:12]}: records without e5 index")
    expect(
        "chain records total",
        sum(int(row["records"]) for row in chain_rows),
        len(records),
    )
    rebuilt_chains = _chain_rows(records)
    expect("chain row count", len(chain_rows), len(rebuilt_chains))
    for got, want in zip(chain_rows, rebuilt_chains, strict=False):
        for column in CHAIN_COLUMNS:
            expect(f"chain {want['chain']} {column}", got[column], want[column])

    d2_parts = {row["sha256"] for row in files if int(row["n_0xd2_face"])}
    expect(
        "exact rows",
        [row["sha256"] for row in exact],
        sorted(d2_parts),
    )
    for row in exact:
        expect(f"exact {row['sha256'][:12]} carries", row["carries_0xd2"], 1)
        if row["exact_status"] == "ok":
            entities = {}
            for item in row["fitted_entities"].split(";"):
                if ":" in item:
                    name, number = item.rsplit(":", 1)
                    entities[name] = int(number)
            expect(
                f"exact {row['sha256'][:12]} fitted sum",
                sum(entities.values()),
                int(row["fitted"]),
            )
            expect(
                f"exact {row['sha256'][:12]} extrusion flag",
                row["fitted_extrusion"],
                entities.get("SURFACE_OF_LINEAR_EXTRUSION", 0),
            )
            if int(row["fitted"]) > int(row["groups"]):
                problems.append(f"exact {row['sha256'][:12]}: fitted > groups")
        elif row["fitted"]:
            problems.append(f"exact {row['sha256'][:12]}: failed row has fitted")
    if len(exact) != len(d2_parts):
        problems.append("exact row count differs from 0xd2 face parts")

    try:
        scan, missing = _scan_from_claims(claims)
    except (KeyError, ValueError, IndexError) as error:
        problems.append(f"scan counters from claims: {error!r}")
        scan, missing = collections.Counter(), 0
    expect("files rows", len(files), scan["ok"])
    expect("e5 index files", sum(int(row["e5_index"]) for row in files), scan["index"])
    expect(
        "store record files",
        sum(int(int(row["store_records"]) > 0) for row in files),
        scan["store_record_files"],
    )
    rebuilt_claims = make_claims(scan, missing, chain_rows, records, files, exact)
    expect(
        "claim ids",
        [row["claim"] for row in claims],
        [row["claim"] for row in rebuilt_claims],
    )
    for got, want in zip(claims, rebuilt_claims, strict=False):
        for column in CLAIM_COLUMNS:
            expect(f"claim {want['claim']} {column}", got[column], want[column])
    return problems


def check(out_dir: Path) -> int:
    try:
        records = _read(out_dir, RECORDS_CSV, RECORD_COLUMNS)
        files = _read(out_dir, FILES_CSV, FILE_COLUMNS)
        chain_rows = _read(out_dir, CHAINS_CSV, CHAIN_COLUMNS)
        exact = _read(out_dir, EXACT_CSV, EXACT_COLUMNS)
        claims = _read(out_dir, CLAIMS_CSV, CLAIM_COLUMNS)
    except (OSError, SystemExit) as error:
        print(f"FAIL {error}", file=sys.stderr)
        return 1
    problems = _validate_committed(records, files, chain_rows, exact, claims)
    for path, rows, columns in (
        (out_dir / RECORDS_CSV, records, RECORD_COLUMNS),
        (out_dir / FILES_CSV, files, FILE_COLUMNS),
        (out_dir / CHAINS_CSV, chain_rows, CHAIN_COLUMNS),
        (out_dir / EXACT_CSV, exact, EXACT_COLUMNS),
        (out_dir / CLAIMS_CSV, claims, CLAIM_COLUMNS),
    ):
        if path.read_text(encoding="utf-8") != render_csv(rows, columns):
            problems.append(f"{path.name} is not in canonical form")
    try:
        table = _render_note_table(chain_rows, claims)
        note_path = NOTE if out_dir == DATA else out_dir / NOTE.name
        note = note_path.read_text(encoding="utf-8")
        if splice(note, table) != note:
            problems.append("note Result tables are out of date")
    except (OSError, SystemExit) as error:
        problems.append(str(error))
    if problems:
        for problem in problems:
            print(f"FAIL {problem}", file=sys.stderr)
        return 1
    print(
        f"ok: {len(chain_rows)} chains, {len(records)} 0xd2 records, "
        f"{len(files)} files, {len(exact)} exact rows, {len(claims)} claims"
    )
    return 0


# --- --selftest ----------------------------------------------------------------


def _d2_bytes(
    direction=(0.0, 0.0, 1.0),
    v_limits=(0.0, 2.0, 1.0),
    slots=(0.0, 0.0, 5.0),
    tail=(1, 1),
) -> bytes:
    return struct.pack("<9d", *direction, *v_limits, *slots) + struct.pack("<2I", *tail)


def selftest() -> int:
    problems = []
    good = _d2_bytes()
    parsed = parse_d2(good)
    if parsed is None or parsed["tail_k"] != 1 or parsed["u_limit"] != 5.0:
        problems.append("d2 layout parse")
    if parse_d2(good[:-1]) is not None:
        problems.append("short d2 remainder accepted")
    if parse_d2(_d2_bytes(direction=(0.0, 0.0, 2.0))) is not None:
        problems.append("non-unit direction accepted")
    if parse_d2(_d2_bytes(v_limits=(2.0, 2.0, 1.0))) is not None:
        problems.append("reversed v limits accepted")
    if parse_d2(_d2_bytes(slots=(0.1, 0.0, 5.0))) is not None:
        problems.append("nonzero slot_a accepted")
    if parse_d2(_d2_bytes(slots=(0.0, 6.0, 5.0))) is not None:
        problems.append("slot_b above u_limit accepted")
    if parse_d2(_d2_bytes(tail=(2, 1))) is not None:
        problems.append("bad tail accepted")
    if parse_d2(_d2_bytes(slots=(0.0, 2.5, 5.0))) is None:
        problems.append("positive slot_b variant rejected")
    if (
        label_for(16, 16) != "candidate"
        or label_for(30, 30) != "confirmed"
        or label_for(0, 5) != "negative"
    ):
        problems.append("labels")
    planar = [(math.cos(a / 10.0), math.sin(a / 10.0), 0.0) for a in range(12)]
    if planarity_deviation(planar) > 1e-9:
        problems.append("planar circle deviation")
    if planarity_deviation(planar + [(0.0, 0.0, 1.0)]) <= PLANAR_TOL:
        problems.append("non-planar profile accepted")
    circle = [(math.cos(a / 10.0), math.sin(a / 10.0), 0.0) for a in range(63)]
    ring = [(math.cos(a / 10.0), math.sin(a / 10.0), 0.5) for a in range(63)]
    on, inside = extrusion_support_indices(ring, circle, (0.0, 0.0, 1.0), 0.0, 1.0)
    if len(on) != 63 or len(inside) != 63:
        problems.append(f"extrusion support {len(on)}/{len(inside)}")
    on, inside = extrusion_support_indices(
        [(1.0, 0.0, 2.0)], circle, (0.0, 0.0, 1.0), 0.0, 1.0
    )
    if len(on) != 1 or inside:
        problems.append("outside v window accepted")
    if problems:
        for problem in problems:
            print(f"FAIL {problem}", file=sys.stderr)
        return 1
    print("selftest ok")
    return 0


# --- main ---------------------------------------------------------------------


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--scan",
        action="store_true",
        help="walk the Dev corpus and write the census CSVs",
    )
    parser.add_argument(
        "--exact", action="store_true", help="run the exact-path cross-check"
    )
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
    if args.scan:
        if args.corpus_root is None:
            parser.error("--scan needs --corpus-root")
        items, missing = dev_items(args.corpus_root)
        scan, records, files, chain_rows = aggregate(_run(_scan_work, items, args.jobs))
        exact_path = args.out_dir / EXACT_CSV
        exact = (
            _read(args.out_dir, EXACT_CSV, EXACT_COLUMNS)
            if exact_path.is_file()
            else []
        )
        write_csv(args.out_dir / RECORDS_CSV, RECORD_COLUMNS, records)
        write_csv(args.out_dir / FILES_CSV, FILE_COLUMNS, files)
        write_csv(args.out_dir / CHAINS_CSV, CHAIN_COLUMNS, chain_rows)
        claims = make_claims(scan, missing, chain_rows, records, files, exact)
        write_csv(args.out_dir / CLAIMS_CSV, CLAIM_COLUMNS, claims)
        note_path = NOTE if args.out_dir == DATA else args.out_dir / NOTE.name
        if note_path.is_file():
            note_path.write_text(
                splice(
                    note_path.read_text(encoding="utf-8"),
                    _render_note_table(chain_rows, claims),
                ),
                encoding="utf-8",
            )
        print(
            f"wrote {len(chain_rows)} chains, {len(records)} 0xd2 records, "
            f"{len(files)} files, {len(claims)} claims"
        )
        return 0
    if args.exact:
        if args.corpus_root is None:
            parser.error("--exact needs --corpus-root")
        files = _read(args.out_dir, FILES_CSV, FILE_COLUMNS)
        records = _read(args.out_dir, RECORDS_CSV, RECORD_COLUMNS)
        chain_rows = _read(args.out_dir, CHAINS_CSV, CHAIN_COLUMNS)
        previous = _read(args.out_dir, CLAIMS_CSV, CLAIM_COLUMNS)
        wanted = {row["sha256"] for row in files if int(row["n_0xd2_face"])}
        items, _missing = dev_items(args.corpus_root)
        selected = [item for item in items if item[0] in wanted]
        rows = _run(_exact_work, selected, args.jobs, chunksize=1)
        rows.sort(key=lambda row: row["sha256"])
        write_csv(args.out_dir / EXACT_CSV, EXACT_COLUMNS, rows)
        scan, missing = _scan_from_claims(previous)
        claims = make_claims(scan, missing, chain_rows, records, files, rows)
        write_csv(args.out_dir / CLAIMS_CSV, CLAIM_COLUMNS, claims)
        note_path = NOTE if args.out_dir == DATA else args.out_dir / NOTE.name
        if note_path.is_file():
            note_path.write_text(
                splice(
                    note_path.read_text(encoding="utf-8"),
                    _render_note_table(chain_rows, claims),
                ),
                encoding="utf-8",
            )
        print(f"wrote {len(rows)} exact rows, {len(claims)} claims")
        return 0
    parser.error("choose --scan, --exact, --check or --selftest")
    return 2


if __name__ == "__main__":
    sys.exit(main())
