#!/usr/bin/env python3
"""N-251 (#821): class-0xcc torus surface records and the 0xf1 kind-2 seams.

Reads every *Dev* file of ``manifests/corpus-manifest.csv`` that is present
under ``--corpus-root`` and whose bytes hash to the manifest sha256.  A
held-out row is skipped before its path is built, so no held-out file is
opened.  The torus parser is ``catpart.geometry.e5_planar._torus_basis`` /
``_torus_point`` (centre, orthonormal U/V/W frame, major R, minor r;
``theta = u / R``, ``phi = v / r``); the record index, reference tokens,
parameter maps, plane/cylinder maps and the 0x96/0xa0 p-curve layouts are
the decoder's own.  This script only measures; it never changes the decoder.

Measurements:

* layout: every 0xcc record is checked word by word (length, lead byte,
  finite words, orthonormal frame, ``W = U x V``, positive radii) and the
  unconsumed words are described (repeated R/r, last word);
* direct pairs (the validation set): every edge-use whose curve lists
  (composite levels flattened, as ``_decode_edge`` collects them) a 0x96
  form on a 0xcc surface and a second form on an independent surface
  (plane, cylinder, the ref0 cylinder of a kind-1 0xf1, or a 0x97 arc on
  a plane), both with parameter values at both ends: the 3D distance
  between the torus-evaluated and the independent endpoints;
* kind-2 seams (the issue's test set): the 652 kind-2 rows of
  ``dyn-276-f1-kind23-seams.csv``.  The face's own form references the 0xf1
  record; its ref0 is the 0xcc torus.  The edge's two endpoints come from an
  independent source -- a sibling form with parameter values, or both edge
  vertices located through the parameter records the vertex lists -- and
  the own form is evaluated on the torus at its own parameters when the
  edge-use carries them (``param``), otherwise its closest point over the
  form's native range is taken (``pass-through``: the torus-mapped p-curve
  passes through the endpoint).  A second, weaker tier allows the endpoints
  to come from another 0xcc torus (``*-torus``: consistency of two tori, not
  an independent surface);
* the first-form law the parameter step relies on: a value keyed by a curve
  record equals the value keyed by that curve's first listed form.

A seam is exact when its residual is within the ADR-0007 residual law
``max(1e-8, 32 eps |p|, 1 float32 ULP(|p|))`` evaluated at the endpoint
(``catpart.brep.exact_solid._corner_residual_limit`` with no fitted
surface: both surfaces are decoded analytically, so there is no fit
envelope term).  The dyn-140 seam tolerance ``1e-6`` mm is reported beside.

What this does NOT discriminate: ``pass-through`` checks that the endpoint
lies on the torus-mapped p-curve, not which parameter the edge-use would
carry; cones and 0xd2 extrusions are never used as independent truth
(N-254 measured cylinder-cone pairs missing by up to 23 mm); the angle
limits in words 14-21 are not interpreted.

Usage::

    PYTHONPATH=src python3 scripts/triage/n251_torus_0xcc.py \\
        --corpus-root /path/to/catpart-corpus      # writes the CSV family
    python3 scripts/triage/n251_torus_0xcc.py --check
    python3 scripts/triage/n251_torus_0xcc.py --selftest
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
DATA = ROOT / "docs/evidence/data"
SEAMS_SOURCE = DATA / "dyn-276-f1-kind23-seams.csv"

TORUS = 0xCC
F1 = 0xF1
VERTEX = 0xFE
VERTEX_GROUP = 0x0D
# dyn-140 kind-1 seam tolerance (mm), reported beside the ADR-0007 law.
SEAM_TOLERANCE = 1e-6
BIN_EDGES = (1e-5, 1e-4, 1e-3)
CLOSEST_SAMPLES = 400
CLOSEST_ITERATIONS = 100
ISSUE_BAR = 0.95

RECORDS_CSV = "n251-torus-records.csv"
FILES_CSV = "n251-torus-files.csv"
PAIRS_CSV = "n251-torus-direct-pairs.csv"
SEAMS_CSV = "n251-torus-kind2-seams.csv"
CLAIMS_CSV = "n251-torus-claims.csv"

RECORD_CHECKS = (
    ("layout", "payload is 201 bytes with lead byte 0x80 (25 f64 words)"),
    ("finite", "all 25 words finite"),
    ("frame_orthonormal", "U, V, W (words 3-11) unit and pairwise orthogonal within 1e-9"),
    ("w_is_u_cross_v", "W = U x V within 1e-9 (right-handed frame)"),
    ("major_positive", "word 12 (major radius R) > 0"),
    ("minor_positive", "word 13 (minor radius r) > 0"),
    ("decoded", "accepted by e5_planar._torus_basis"),
    ("minor_below_major", "r < R (ring torus; r >= R is a spindle torus)"),
    ("repeat_major_minor", "words 22-23 repeat R and r"),
    ("last_word_zero", "word 24 is 0.0"),
)
RECORD_COLUMNS = ("check", "statement", "records", "passes", "rate")
FILE_COLUMNS = (
    "sha256",
    "path",
    "n_0xcc",
    "n_decoded",
    "direct_pairs",
    "direct_le_limit",
    "direct_le_1e-6",
    "kind2_seams",
    "kind2_evaluable",
    "kind2_exact",
)
PAIR_COLUMNS = (
    "truth_class",
    "pairs",
    "files",
    "le_limit",
    "le_1e-6",
    "le_1e-5",
    "le_1e-4",
    "le_1e-3",
    "gt_1e-3",
    "worst_mm",
    "torus_first_form",
)
SEAM_COLUMNS = (
    "sha256",
    "path",
    "face_id",
    "surface_id",
    "edge_id",
    "torus_id",
    "own_form",
    "own_params",
    "mode",
    "truth",
    "residual",
    "limit",
    "exact",
    "le_1e-6",
    "t_start",
    "t_end",
    "blocker",
    "truth_gap",
    "vertex_spread",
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
MODES = ("param", "pass-through")
TRUTHS = ("sibling", "vertex", "sibling-torus", "vertex-torus")
BLOCKERS = (
    "loop-entry-missing",
    "torus-undecoded",
    "edge-ref-shape",
    "own-form-unparsed",
    "no-truth",
    "closest-failed",
)


# --- pure helpers (exercised by --selftest) ---------------------------------


def hexclass(value: int | None) -> str:
    return "none" if value is None else f"0x{value:02x}"


def fmt_rate(passes: int, observations: int) -> str:
    return f"{passes / observations:.6f}" if observations else ""


def fmt_float(value: float | None) -> str:
    return "" if value is None else f"{value:.6g}"


def residual_bin(distance: float) -> str:
    if distance <= SEAM_TOLERANCE:
        return "le_1e-6"
    for edge in BIN_EDGES:
        if distance <= edge:
            return f"le_{edge:.0e}".replace("e-0", "e-")
    return "gt_1e-3"


def float32_ulp(magnitude: float) -> float:
    magnitude = abs(magnitude)
    if magnitude == 0.0:
        return 2.0**-149
    return math.ldexp(1.0, math.frexp(magnitude)[1] - 24)


def residual_limit(point) -> float:
    """ADR-0007 residual law with no fit envelope (pure twin of the decoder's).

    ``--selftest`` checks it against ``exact_solid._corner_residual_limit``.
    """
    magnitude = max(1.0, *(abs(value) for value in point))
    return max(1e-8, 32.0 * math.ulp(1.0) * magnitude, float32_ulp(magnitude))


def duplicate_curve_value(refs: list[int], payload: bytes, offset: int) -> tuple[int, float] | None:
    """A parameter record keyed twice by the same curve: ``(curve, value)``.

    The decoder's ``_parameter_layouts`` refuses duplicate references; the
    record otherwise has the measured layout (count byte or u32 count, two
    ``(f64 value, u32 marker)`` entries, optional three zero bytes).  Only
    two equal finite values with marker 1 are accepted.
    """
    if len(refs) != 2 or refs[0] != refs[1] or offset >= len(payload):
        return None
    starts = []
    tag = payload[offset]
    if tag >= 0x80:
        if tag - 0x80 == 2:
            starts.append(offset + 1)
    else:
        if tag == 2:
            starts.append(offset + 1)
        if offset + 4 <= len(payload) and struct.unpack_from("<I", payload, offset)[0] == 2:
            starts.append(offset + 4)
    for start in starts:
        if payload[start + 24 :] not in (b"", b"\x00\x00\x00") or start + 24 > len(payload):
            continue
        first, first_marker = struct.unpack_from("<dI", payload, start)
        second, second_marker = struct.unpack_from("<dI", payload, start + 12)
        if first_marker == second_marker == 1 and first == second and math.isfinite(first):
            return refs[0], first
    return None


def closest_parameter(evaluate, low: float, high: float, target) -> tuple[float, float] | None:
    """``(distance, t)`` of the closest point of ``evaluate`` on [low, high].

    Deterministic: a uniform scan of ``CLOSEST_SAMPLES`` steps, then golden
    section inside the best step's neighbours.
    """
    if not (math.isfinite(low) and math.isfinite(high)) or low >= high:
        return None
    best = None
    for index in range(CLOSEST_SAMPLES + 1):
        t = low + (high - low) * index / CLOSEST_SAMPLES
        point = evaluate(t)
        if point is None:
            return None
        distance = math.dist(point, target)
        if best is None or distance < best[0]:
            best = (distance, t)
    step = (high - low) / CLOSEST_SAMPLES
    a, b = max(low, best[1] - step), min(high, best[1] + step)
    ratio = (math.sqrt(5.0) - 1.0) / 2.0
    for _ in range(CLOSEST_ITERATIONS):
        c, d = b - ratio * (b - a), a + ratio * (b - a)
        pc, pd = evaluate(c), evaluate(d)
        if pc is None or pd is None:
            return None
        if math.dist(pc, target) < math.dist(pd, target):
            b = d
        else:
            a = c
    t = (a + b) / 2.0
    point = evaluate(t)
    if point is None:
        return None
    distance = math.dist(point, target)
    return (distance, t) if distance <= best[0] else best


def label_for(observations: int, passes: int) -> str:
    if observations < 30:
        return "unknown"
    return "confirmed" if passes / observations >= 0.98 else "candidate"


# --- corpus side -------------------------------------------------------------


def _decoder():
    sys.path.insert(0, str(ROOT / "src"))
    from catpart.geometry import e5_planar

    return e5_planar


class FileContext:
    """One file's record index plus the evaluators the measurements share."""

    def __init__(self, E, records):
        self.E = E
        self.records = records
        self.curve_classes = (E.CURVE, E.CIRCLE_CURVE, E.COMPOSITE_CURVE)
        self._values_cache: dict[int, dict[int, tuple[float, str]]] = {}
        self.first_form = collections.Counter()

    def refs(self, record_id):
        record = self.records.get(record_id)
        if record is None:
            return None
        return self.E._references(record[1])

    def f1_ref0(self, surface_id, kind):
        record = self.records.get(surface_id)
        if record is None or record[0] != F1:
            return None
        refs = self.E._references(record[1])
        if refs is None or not refs[0] or len(record[1]) - refs[1] < 2:
            return None
        if struct.unpack_from("<H", record[1], refs[1])[0] != kind:
            return None
        return refs[0][0]

    def torus_id(self, surface_id):
        """The 0xcc record behind a surface: itself, or a kind-2 0xf1's ref0."""
        record = self.records.get(surface_id)
        if record is not None and record[0] == TORUS:
            return surface_id
        ref0 = self.f1_ref0(surface_id, 2)
        if ref0 is not None and self.records.get(ref0, (None,))[0] == TORUS:
            return ref0
        return None

    def torus_basis(self, torus_id):
        record = self.records.get(torus_id)
        return None if record is None else self.E._torus_basis(record[1])

    def form_surface(self, form_id):
        refs = self.refs(form_id)
        if refs is None or len(refs[0]) != 1:
            return None
        return refs[0][0]

    def independent_point(self, form_id, t):
        """``(point, truth class)`` of a form on an independent surface."""
        E = self.E
        record = self.records.get(form_id)
        if record is None:
            return None
        surface_id = self.form_surface(form_id)
        if surface_id is None:
            return None
        if record[0] == E.ARC_PCURVE:
            return self._arc_point(record, surface_id, t)
        if record[0] != E.PCURVE:
            return None
        coeffs = E._pcurve96_coeffs(record[1])
        if coeffs is None or not all(math.isfinite(value) for value in coeffs[6]):
            return None
        u, v = coeffs[0] + coeffs[2] * t, coeffs[1] + coeffs[3] * t
        surface = self.records.get(surface_id)
        label = None
        if surface is not None and surface[0] == E.PLANE:
            point, label = E._plane_point(surface[1], u, v), "0xc8"
        else:
            cylinder = surface
            label = "0xc9"
            if surface is None or surface[0] != E.CYLINDER:
                ref0 = self.f1_ref0(surface_id, 1)
                cylinder = self.records.get(ref0) if ref0 is not None else None
                label = "0xf1-kind1"
            if cylinder is None or cylinder[0] != E.CYLINDER:
                return None
            basis = E._cylinder_basis(cylinder[1])
            point = None if basis is None else E._cylinder_point(basis, u, v)
        return None if point is None else (point, label)

    def _arc_point(self, record, surface_id, s):
        """A 0x97 arc on a plane at arc length s (the decoder's 0x97 law)."""
        E = self.E
        plane = self.records.get(surface_id)
        if plane is None or plane[0] != E.PLANE:
            return None
        basis = E._plane_basis(plane[1])
        refs = E._references(record[1])
        if basis is None or refs is None or len(record[1]) - refs[1] not in (56, 64):
            return None
        centre_u, centre_v, _unused, radius, _s0, _s1, marker = struct.unpack_from("<7d", record[1], refs[1])
        if not (radius > 0.0 and abs(marker - 1.0) <= 1e-9 and math.isfinite(s)):
            return None
        origin, u_axis, v_axis = basis
        angle = s / radius
        point = tuple(
            origin[i]
            + (centre_u + radius * math.cos(angle)) * u_axis[i]
            + (centre_v + radius * math.sin(angle)) * v_axis[i]
            for i in range(3)
        )
        return (point, "0xc8-arc") if all(math.isfinite(value) for value in point) else None

    def torus_form_point(self, form_id, t, exclude_torus):
        """A 0x96 form on a torus other than ``exclude_torus`` (weaker tier)."""
        E = self.E
        record = self.records.get(form_id)
        if record is None or record[0] != E.PCURVE:
            return None
        surface_id = self.form_surface(form_id)
        torus_id = None if surface_id is None else self.torus_id(surface_id)
        if torus_id is None or torus_id == exclude_torus:
            return None
        basis = self.torus_basis(torus_id)
        coeffs = E._pcurve96_coeffs(record[1])
        if basis is None or coeffs is None:
            return None
        point = E._torus_point(basis, coeffs[0] + coeffs[2] * t, coeffs[1] + coeffs[3] * t)
        return None if point is None else (point, "0xcc")

    def values(self, parameter_id):
        """Parameter values of one record, with the first-form law applied.

        ``{form: (t, "keyed" | "first-form")}``: a value keyed by a curve
        record is given to the curve's first listed form when that form
        has no value of its own.
        """
        if parameter_id in self._values_cache:
            return self._values_cache[parameter_id]
        E = self.E
        result: dict[int, tuple[float, str]] = {}
        record = self.records.get(parameter_id)
        if record is not None and record[0] == E.PARAMETER:
            keyed = E._parameter_map(record[1])
            if keyed is None:
                refs = E._references(record[1])
                pair = None if refs is None else duplicate_curve_value(refs[0], record[1], refs[1])
                keyed = {} if pair is None else {pair[0]: pair[1]}
            for key, value in keyed.items():
                result[key] = (value, "keyed")
            for key, value in keyed.items():
                curve = self.records.get(key)
                if curve is None or curve[0] not in self.curve_classes:
                    continue
                curve_refs = E._references(curve[1])
                if not curve_refs or not curve_refs[0]:
                    continue
                first = curve_refs[0][0]
                if self.records.get(first, (None,))[0] in self.curve_classes:
                    continue
                if first not in result:
                    result[first] = (value, "first-form")
        self._values_cache[parameter_id] = result
        return result

    def measure_first_form_law(self):
        """Records with a curve key whose first form is keyed too: equal?"""
        E = self.E
        for record_id, (record_class, payload) in self.records.items():
            if record_class != E.PARAMETER:
                continue
            keyed = E._parameter_map(payload)
            if not keyed:
                continue
            curves = [k for k in keyed if self.records.get(k, (None,))[0] in self.curve_classes]
            if len(curves) != 1:
                continue
            curve_refs = self.refs(curves[0])
            if not curve_refs or not curve_refs[0] or curve_refs[0][0] not in keyed:
                continue
            a, b = keyed[curves[0]], keyed[curve_refs[0][0]]
            self.first_form["observations"] += 1
            if abs(a - b) <= 1e-9 * max(1.0, abs(a)):
                self.first_form["passes"] += 1

    def candidates(self, curve_id, depth=0):
        """Every p-curve form a curve record lists, composites flattened.

        The decoder's own view (``_decode_edge``): an edge-use may be
        evaluated from any listed form, sub-curves of a 0xc1 included.
        """
        record = self.records.get(curve_id)
        if record is None or record[0] not in self.curve_classes:
            return []
        refs = self.E._references(record[1])
        if refs is None:
            return []
        forms = []
        for ref_id in refs[0]:
            sub = self.records.get(ref_id)
            if sub is not None and sub[0] in self.curve_classes and depth < 3:
                forms.extend(self.candidates(ref_id, depth + 1))
            else:
                forms.append(ref_id)
        return forms

    def edge(self, edge_id):
        record = self.records.get(edge_id)
        if record is None or record[0] != self.E.EDGE_USE:
            return None
        refs = self.E._references(record[1])
        if refs is None or len(refs[0]) != 5:
            return None
        return refs[0]

    def vertex_parameters(self, vertex_id):
        record = self.records.get(vertex_id)
        if record is None or record[0] != VERTEX:
            return None
        refs = self.E._references(record[1])
        if refs is None or len(refs[0]) != 1:
            return None
        group = self.records.get(refs[0][0])
        if group is None or group[0] != VERTEX_GROUP:
            return None
        group_refs = self.E._references(group[1])
        return None if group_refs is None else set(group_refs[0])

    def vertex_point(self, vertex_id, allow_torus, exclude_torus):
        """One vertex located by every evaluable form keyed at it.

        Returns the first point when every point agrees within the
        ADR-0007 limit, else None.
        """
        parameters = self.vertex_parameters(vertex_id)
        if not parameters:
            return None
        points = []
        for parameter_id in sorted(parameters):
            for form_id, (t, _how) in sorted(self.values(parameter_id).items()):
                found = self.independent_point(form_id, t)
                if found is None and allow_torus:
                    found = self.torus_form_point(form_id, t, exclude_torus)
                if found is not None:
                    points.append(found[0])
        if not points:
            return None
        anchor = points[0]
        if any(math.dist(anchor, point) > residual_limit(anchor) for point in points):
            return None
        return anchor

    def own_curve(self, form_id):
        """``(t -> (u, v), t_low, t_high)`` of a 0x96 or 0xa0 form."""
        E = self.E
        record = self.records.get(form_id)
        if record is None:
            return None
        if record[0] == E.PCURVE:
            coeffs = E._pcurve96_coeffs(record[1])
            if coeffs is None or not all(math.isfinite(value) for value in coeffs[6]):
                return None
            u0, v0, du, dv, low, high, _values = coeffs
            return (lambda t: (u0 + du * t, v0 + dv * t)), low, high
        if record[0] == E.SPLINE_PCURVE:
            parsed = E._spline_a0(record[1])
            if parsed is None:
                return None
            knots, us, vs, dus, dvs, acc_u, acc_v = parsed

            def uv(t):
                index = min(max(bisect.bisect_right(knots, t) - 1, 0), len(knots) - 2)
                h = knots[index + 1] - knots[index]
                fraction = (t - knots[index]) / h
                out = []
                for values, slopes, accelerations in ((us, dus, acc_u), (vs, dvs, acc_v)):
                    coeffs = E._quintic_coeffs(
                        values[index],
                        values[index + 1],
                        slopes[index],
                        slopes[index + 1],
                        accelerations[index],
                        accelerations[index + 1],
                        h,
                    )
                    value = coeffs[5]
                    for coeff in reversed(coeffs[:-1]):
                        value = value * fraction + coeff
                    out.append(value)
                return out[0], out[1]

            return uv, knots[0], knots[-1]
        return None


def _truth_endpoints(ctx, forms, own, start_values, end_values, v0, v1, start_id, end_id, torus_id):
    for allow_torus in (False, True):
        suffix = "-torus" if allow_torus else ""
        for form_id in forms:
            if form_id == own or form_id not in start_values or form_id not in end_values:
                continue
            a = ctx.independent_point(form_id, start_values[form_id][0])
            b = ctx.independent_point(form_id, end_values[form_id][0])
            if allow_torus:
                a = a or ctx.torus_form_point(form_id, start_values[form_id][0], torus_id)
                b = b or ctx.torus_form_point(form_id, end_values[form_id][0], torus_id)
            if a is not None and b is not None:
                return (a[0], b[0]), "sibling" + suffix
        g0, g1 = ctx.vertex_parameters(v0), ctx.vertex_parameters(v1)
        if g0 is None or g1 is None:
            continue
        if start_id in g0 and end_id in g1:
            first, second = v0, v1
        elif start_id in g1 and end_id in g0:
            first, second = v1, v0
        else:
            continue
        p0 = ctx.vertex_point(first, allow_torus, torus_id)
        p1 = ctx.vertex_point(second, allow_torus, torus_id)
        if p0 is not None and p1 is not None:
            return (p0, p1), "vertex" + suffix
    return None, ""


def vertex_spread(ctx, vertices) -> float | None:
    """Largest disagreement between independent points located at a vertex."""
    worst = None
    for vertex_id in vertices:
        points = []
        for parameter_id in sorted(ctx.vertex_parameters(vertex_id) or ()):
            for form_id, (t, _how) in sorted(ctx.values(parameter_id).items()):
                found = ctx.independent_point(form_id, t)
                if found is not None:
                    points.append(found[0])
        for index, first in enumerate(points):
            for second in points[index + 1 :]:
                distance = math.dist(first, second)
                worst = distance if worst is None else max(worst, distance)
    return worst


def vertex_gap(ctx, vertices, torus_id) -> str:
    """Why no endpoint truth: the surfaces of the forms keyed at the vertices.

    ``conflict`` marks a vertex whose located points disagree beyond the
    ADR-0007 law; ``0xf1k<n>`` names a 0xf1 surface of kind n.
    """
    labels = set()
    for vertex_id in vertices:
        parameters = ctx.vertex_parameters(vertex_id)
        if parameters is None:
            labels.add("no-vertex-group")
            continue
        located = 0
        for parameter_id in sorted(parameters):
            for form_id, (t, _how) in sorted(ctx.values(parameter_id).items()):
                if ctx.records.get(form_id, (None,))[0] in ctx.curve_classes:
                    continue
                if ctx.independent_point(form_id, t) is not None:
                    located += 1
                    continue
                surface_id = ctx.form_surface(form_id)
                surface = ctx.records.get(surface_id) if surface_id is not None else None
                if surface is None:
                    labels.add("no-surface")
                    continue
                label = hexclass(surface[0])
                if surface[0] == F1:
                    for kind in (1, 2, 3, 4):
                        if ctx.f1_ref0(surface_id, kind) is not None:
                            label = f"0xf1k{kind}"
                labels.add(label)
        if located and ctx.vertex_point(vertex_id, False, torus_id) is None:
            labels.add("conflict")
    return ";".join(sorted(labels))


def measure_seam(ctx, face_id, surface_id, edge_id):
    E = ctx.E
    row = {
        "torus_id": "",
        "own_form": "",
        "own_params": "",
        "mode": "",
        "truth": "",
        "residual": "",
        "limit": "",
        "exact": "0",
        "le_1e-6": "0",
        "t_start": "",
        "t_end": "",
        "blocker": "",
        "truth_gap": "",
        "vertex_spread": "",
    }
    face_refs = ctx.refs(face_id)
    own = None
    if face_refs:
        for loop_id in face_refs[0][1:]:
            loop = ctx.records.get(loop_id)
            if loop is None or loop[0] != E.LOOP:
                continue
            loop_refs = E._references(loop[1])
            if loop_refs is None:
                continue
            entries = list(loop_refs[0])
            if len(entries) % 2 == 1 and entries[-1] == surface_id:
                entries = entries[:-1]
            for pcurve_id, entry_edge in zip(entries[::2], entries[1::2]):
                if entry_edge == edge_id and own is None:
                    own = pcurve_id
    if own is None:
        row["blocker"] = "loop-entry-missing"
        return row
    row["own_form"] = hexclass(ctx.records.get(own, (None,))[0])
    torus_id = ctx.torus_id(surface_id)
    basis = None if torus_id is None else ctx.torus_basis(torus_id)
    if basis is None:
        row["blocker"] = "torus-undecoded"
        return row
    row["torus_id"] = str(torus_id)
    edge = ctx.edge(edge_id)
    if edge is None:
        row["blocker"] = "edge-ref-shape"
        return row
    curve_id, v0, v1, start_id, end_id = edge
    start_values, end_values = ctx.values(start_id), ctx.values(end_id)
    if own in start_values and own in end_values:
        hows = {start_values[own][1], end_values[own][1]}
        row["own_params"] = "keyed" if hows == {"keyed"} else "first-form"
    else:
        row["own_params"] = "none"
    curve = ctx.own_curve(own)
    if curve is None:
        row["blocker"] = "own-form-unparsed"
        return row
    uv, low, high = curve
    forms = ctx.candidates(curve_id)
    truth, source = _truth_endpoints(ctx, forms, own, start_values, end_values, v0, v1, start_id, end_id, torus_id)
    if truth is None:
        row["blocker"] = "no-truth"
        row["truth_gap"] = vertex_gap(ctx, (v0, v1), torus_id)
        return row
    row["truth"] = source

    def evaluate(t):
        u, v = uv(t)
        return E._torus_point(basis, u, v)

    if row["own_params"] != "none" and ctx.records[own][0] == E.PCURVE:
        row["mode"] = "param"
        t0, t1 = start_values[own][0], end_values[own][0]
        a, b = evaluate(t0), evaluate(t1)
        if a is None or b is None:
            row["blocker"] = "closest-failed"
            return row
        distance = max(math.dist(a, truth[0]), math.dist(b, truth[1]))
    else:
        row["mode"] = "pass-through"
        first = closest_parameter(evaluate, low, high, truth[0])
        second = closest_parameter(evaluate, low, high, truth[1])
        if first is None or second is None:
            row["blocker"] = "closest-failed"
            return row
        distance = max(first[0], second[0])
        t0, t1 = first[1], second[1]
    limit = min(residual_limit(truth[0]), residual_limit(truth[1]))
    row["vertex_spread"] = fmt_float(vertex_spread(ctx, (v0, v1)))
    row.update(
        residual=f"{distance:.6g}",
        limit=f"{limit:.6g}",
        exact="1" if distance <= limit else "0",
        **{"le_1e-6": "1" if distance <= SEAM_TOLERANCE else "0"},
        t_start=f"{t0:.12g}",
        t_end=f"{t1:.12g}",
    )
    return row


def measure_direct_pairs(ctx):
    """Edge-uses pairing a 0x96 on a direct 0xcc with an independent form."""
    E = ctx.E
    pairs = []
    cone_only = 0
    for edge_id, (record_class, _payload) in ctx.records.items():
        if record_class != E.EDGE_USE:
            continue
        edge = ctx.edge(edge_id)
        if edge is None:
            continue
        curve_id, _v0, _v1, start_id, end_id = edge
        start_values, end_values = ctx.values(start_id), ctx.values(end_id)
        forms = ctx.candidates(curve_id)
        for form_id in forms:
            record = ctx.records.get(form_id)
            surface_id = ctx.form_surface(form_id)
            if record is None or record[0] != E.PCURVE or surface_id is None:
                continue
            if ctx.records.get(surface_id, (None,))[0] != TORUS:
                continue
            basis = ctx.torus_basis(surface_id)
            coeffs = E._pcurve96_coeffs(record[1])
            if basis is None or coeffs is None or form_id not in start_values or form_id not in end_values:
                continue
            truth = None
            saw_cone = False
            for other in forms:
                if other == form_id or other not in start_values or other not in end_values:
                    continue
                a = ctx.independent_point(other, start_values[other][0])
                b = ctx.independent_point(other, end_values[other][0])
                if a is not None and b is not None:
                    truth = (a[0], b[0], a[1])
                    break
                other_surface = ctx.form_surface(other)
                if other_surface is not None and ctx.records.get(other_surface, (None,))[0] == E.CONE:
                    saw_cone = True
            if truth is None:
                cone_only += saw_cone
                continue
            points = []
            for values in (start_values, end_values):
                t = values[form_id][0]
                points.append(E._torus_point(basis, coeffs[0] + coeffs[2] * t, coeffs[1] + coeffs[3] * t))
            if None in points:
                continue
            distance = max(math.dist(points[0], truth[0]), math.dist(points[1], truth[1]))
            limit = min(residual_limit(truth[0]), residual_limit(truth[1]))
            first_form = "first-form" in (start_values[form_id][1], end_values[form_id][1])
            pairs.append((truth[2], distance, distance <= limit, first_form))
    return pairs, cone_only


def record_checks(E, payload) -> dict[str, bool]:
    checks = dict.fromkeys((name for name, _ in RECORD_CHECKS), False)
    if len(payload) != 201 or payload[0] != 0x80:
        return checks
    checks["layout"] = True
    values = struct.unpack_from("<25d", payload, 1)
    checks["finite"] = all(math.isfinite(value) for value in values)
    if not checks["finite"]:
        return checks
    u_axis, v_axis, w_axis = values[3:6], values[6:9], values[9:12]

    def dot(a, b):
        return sum(a[i] * b[i] for i in range(3))

    checks["frame_orthonormal"] = all(abs(dot(a, a) - 1.0) <= 1e-9 for a in (u_axis, v_axis, w_axis)) and all(
        abs(dot(a, b)) <= 1e-9 for a, b in ((u_axis, v_axis), (u_axis, w_axis), (v_axis, w_axis))
    )
    cross = (
        u_axis[1] * v_axis[2] - u_axis[2] * v_axis[1],
        u_axis[2] * v_axis[0] - u_axis[0] * v_axis[2],
        u_axis[0] * v_axis[1] - u_axis[1] * v_axis[0],
    )
    checks["w_is_u_cross_v"] = all(abs(cross[i] - w_axis[i]) <= 1e-9 for i in range(3))
    checks["major_positive"] = values[12] > 0.0
    checks["minor_positive"] = values[13] > 0.0
    checks["decoded"] = E._torus_basis(payload) is not None
    checks["minor_below_major"] = 0.0 < values[13] < values[12]
    checks["repeat_major_minor"] = values[22] == values[12] and values[23] == values[13]
    checks["last_word_zero"] = values[24] == 0.0
    return checks


def _work(item):
    sha, path, local, seams = item
    E = _decoder()
    data = local.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        return sha, path, "sha-mismatch", None
    try:
        records = E._record_index(data)
    except (IndexError, ValueError, struct.error):
        records = None
    if not records:
        return sha, path, "no-index", None
    ctx = FileContext(E, records)
    ctx.measure_first_form_law()
    checks = collections.Counter()
    n_torus = 0
    for _record_id, (record_class, payload) in records.items():
        if record_class != TORUS:
            continue
        n_torus += 1
        for name, passed in record_checks(E, payload).items():
            checks[name] += passed
    result = {
        "n_torus": n_torus,
        "checks": checks,
        "first_form": ctx.first_form,
        "pairs": [],
        "cone_only": 0,
        "seams": [],
    }
    if n_torus:
        result["pairs"], result["cone_only"] = measure_direct_pairs(ctx)
    for seam in seams:
        row = measure_seam(ctx, int(seam["face_id"]), int(seam["surface_id"]), int(seam["edge_id"]))
        result["seams"].append({**seam, **row})
    return sha, path, "ok", result


def load_seams():
    seams = collections.defaultdict(list)
    with SEAMS_SOURCE.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["kind"] == "2":
                seams[row["sha256"]].append(
                    {k: row[k] for k in ("sha256", "path", "face_id", "surface_id", "edge_id")}
                )
    return seams


def build(corpus_root: Path, jobs: int):
    seams = load_seams()
    items = []
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["split"] != "dev":
                continue  # held-out rows never reach a path
            local = corpus_root / row["local_path"]
            if local.is_file():
                items.append((row["sha256"], row["path"], local, seams.get(row["sha256"], [])))
    items.sort(key=lambda item: item[0])
    missing_seam_files = sorted(set(seams) - {item[0] for item in items})
    if jobs > 1:
        from multiprocessing import Pool

        with Pool(jobs) as pool:
            results = pool.map(_work, items, chunksize=8)
    else:
        results = [_work(item) for item in items]
    return results, seams, missing_seam_files


def aggregate(results, seams, missing_seam_files):
    scan = collections.Counter()
    checks = collections.Counter()
    first_form = collections.Counter()
    file_rows, seam_rows = [], []
    pair_groups = collections.defaultdict(list)
    pair_files = collections.defaultdict(set)
    total_torus = 0
    cone_only = 0
    for sha, path, status, result in results:
        scan[status] += 1
        if result is None:
            continue
        total_torus += result["n_torus"]
        checks.update(result["checks"])
        first_form.update(result["first_form"])
        cone_only += result["cone_only"]
        for truth_class, distance, exact, first in result["pairs"]:
            pair_groups[truth_class].append((distance, exact, first))
            pair_files[truth_class].add(sha)
        seam_rows.extend(result["seams"])
        if result["n_torus"] or result["seams"]:
            file_rows.append(
                {
                    "sha256": sha,
                    "path": path,
                    "n_0xcc": result["n_torus"],
                    "n_decoded": result["checks"]["decoded"],
                    "direct_pairs": len(result["pairs"]),
                    "direct_le_limit": sum(1 for p in result["pairs"] if p[2]),
                    "direct_le_1e-6": sum(1 for p in result["pairs"] if p[1] <= SEAM_TOLERANCE),
                    "kind2_seams": len(result["seams"]),
                    "kind2_evaluable": sum(1 for s in result["seams"] if s["mode"]),
                    "kind2_exact": sum(1 for s in result["seams"] if s["exact"] == "1"),
                }
            )
    for sha in missing_seam_files:
        for seam in seams[sha]:
            seam_rows.append({**seam, **dict.fromkeys(SEAM_COLUMNS[5:], ""), "exact": "0", "le_1e-6": "0", "blocker": "file-missing"})
    seam_rows.sort(key=lambda r: (r["sha256"], int(r["face_id"]), int(r["edge_id"])))
    record_rows = [
        {
            "check": name,
            "statement": statement,
            "records": total_torus,
            "passes": checks[name],
            "rate": fmt_rate(checks[name], total_torus),
        }
        for name, statement in RECORD_CHECKS
    ]
    pair_rows = []
    for truth_class in sorted(pair_groups):
        entries = pair_groups[truth_class]
        bins = collections.Counter(residual_bin(d) for d, _e, _f in entries)
        pair_rows.append(
            {
                "truth_class": truth_class,
                "pairs": len(entries),
                "files": len(pair_files[truth_class]),
                "le_limit": sum(1 for _d, e, _f in entries if e),
                "le_1e-6": bins["le_1e-6"],
                "le_1e-5": bins["le_1e-5"],
                "le_1e-4": bins["le_1e-4"],
                "le_1e-3": bins["le_1e-3"],
                "gt_1e-3": bins["gt_1e-3"],
                "worst_mm": fmt_float(max(d for d, _e, _f in entries)),
                "torus_first_form": sum(1 for _d, _e, f in entries if f),
            }
        )
    claim_rows = build_claims(scan, record_rows, pair_rows, seam_rows, first_form, cone_only)
    return record_rows, file_rows, pair_rows, seam_rows, claim_rows


def build_claims(scan, record_rows, pair_rows, seam_rows, first_form, cone_only):
    rows = []

    def add(claim, statement, scope, observations, passes, label, note):
        rows.append(
            {
                "claim": claim,
                "statement": statement,
                "scope": scope,
                "observations": observations,
                "passes": passes,
                "rate": fmt_rate(passes, observations),
                "label": label,
                "note": note,
            }
        )

    scanned = sum(scan.values())
    add(
        "N251_files_read",
        "local Dev files read whose bytes hash to the manifest sha256",
        "dev-local",
        scanned,
        scanned - scan["sha-mismatch"],
        "confirmed",
        f"{scan['no-index']} of them carry no E5 record index",
    )
    by_check = {row["check"]: row for row in record_rows}
    total = int(by_check["layout"]["records"])
    for name, label, note in (
        ("layout", "confirmed", "every 0xcc record has the one 201-byte size"),
        ("decoded", "confirmed", "the refusals fail the frame or radius checks (a degenerate writer form)"),
        ("repeat_major_minor", "candidate", "not consumed by the parser"),
        ("last_word_zero", "candidate", "not consumed by the parser"),
    ):
        row = by_check[name]
        add(f"N251_cc_{name}", row["statement"], "dev-local", total, int(row["passes"]), label, note)
    pairs = sum(int(r["pairs"]) for r in pair_rows)
    le_limit = sum(int(r["le_limit"]) for r in pair_rows)
    le_tol = sum(int(r["le_1e-6"]) for r in pair_rows)
    add(
        "N251_direct_pairs_limit",
        "edge-uses pairing a 0x96 on a 0xcc torus (theta = u/R, phi = v/r) with an independent "
        "plane/cylinder/kind-1/0x97 form: both endpoints within the ADR-0007 residual law",
        "dev-local",
        pairs,
        le_limit,
        label_for(pairs, le_limit),
        f"worst {max((float(r['worst_mm']) for r in pair_rows), default=0.0):.6g} mm; "
        f"{cone_only} torus forms whose only keyed sibling is a cone are not scored",
    )
    add(
        "N251_direct_pairs_1e-6",
        "the same pairs within the dyn-140 seam tolerance 1e-6 mm",
        "dev-local",
        pairs,
        le_tol,
        label_for(pairs, le_tol),
        "stricter than the ADR-0007 law where |p| >= 16 mm, looser where |p| < 8 mm",
    )
    add(
        "N251_first_form_law",
        "parameter records keyed by one curve record and by that curve's first listed form: "
        "the two values agree within 1e-9 relative",
        "dev-local",
        first_form["observations"],
        first_form["passes"],
        label_for(first_form["observations"], first_form["passes"]),
        "used to give a curve-keyed value to the first form; never applied in src",
    )
    seams = len(seam_rows)
    independent = [r for r in seam_rows if r["mode"] and not r["truth"].endswith("-torus")]
    evaluable = [r for r in seam_rows if r["mode"]]
    add(
        "N251_kind2_evaluable_independent",
        "dyn-276 kind-2 seams evaluable against an independent surface (sibling or vertex truth)",
        "dyn-276 kind-2",
        seams,
        len(independent),
        "candidate",
        f"issue bar {ISSUE_BAR:.0%}: {'met' if seams and len(independent) / seams >= ISSUE_BAR else 'NOT met'}",
    )
    add(
        "N251_kind2_evaluable_all",
        "dyn-276 kind-2 seams evaluable when endpoints may also come from another 0xcc torus",
        "dyn-276 kind-2",
        seams,
        len(evaluable),
        "candidate",
        f"issue bar {ISSUE_BAR:.0%}: {'met' if seams and len(evaluable) / seams >= ISSUE_BAR else 'NOT met'}; "
        "the torus tier is a consistency check, not an independent surface",
    )
    for mode in MODES:
        subset = [r for r in independent if r["mode"] == mode]
        exact = sum(1 for r in subset if r["exact"] == "1")
        add(
            f"N251_kind2_exact_{mode}",
            f"independent-truth kind-2 seams in {mode} mode within the ADR-0007 residual law",
            "dyn-276 kind-2",
            len(subset),
            exact,
            label_for(len(subset), exact),
            f"worst {max((float(r['residual']) for r in subset), default=0.0):.6g} mm",
        )
    torus_tier = [r for r in evaluable if r["truth"].endswith("-torus")]
    exact_torus = sum(1 for r in torus_tier if r["exact"] == "1")
    add(
        "N251_kind2_exact_torus_tier",
        "torus-to-torus kind-2 seams within the ADR-0007 residual law",
        "dyn-276 kind-2",
        len(torus_tier),
        exact_torus,
        label_for(len(torus_tier), exact_torus),
        "consistency of two decoded tori at a shared edge",
    )
    add(
        "N251_cc_bounds_words",
        "words 14-21 (two angle-limit pairs per direction) carry the face's angular extent",
        "dev-local",
        0,
        0,
        "unknown",
        "not interpreted: the point map needs only centre, frame and radii",
    )
    return rows


def write(out_dir: Path, tables):
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, columns, rows in zip(
        (RECORDS_CSV, FILES_CSV, PAIRS_CSV, SEAMS_CSV, CLAIMS_CSV),
        (RECORD_COLUMNS, FILE_COLUMNS, PAIR_COLUMNS, SEAM_COLUMNS, CLAIM_COLUMNS),
        tables,
        strict=True,
    ):
        with (out_dir / name).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)


# --- committed-family check (no corpus needed) -------------------------------


def _read(out_dir: Path, name: str, columns):
    path = out_dir / name
    if not path.is_file():
        raise SystemExit(f"missing {path}")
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
    records = _read(out_dir, RECORDS_CSV, RECORD_COLUMNS)
    files = _read(out_dir, FILES_CSV, FILE_COLUMNS)
    pairs = _read(out_dir, PAIRS_CSV, PAIR_COLUMNS)
    seams = _read(out_dir, SEAMS_CSV, SEAM_COLUMNS)
    claims = _read(out_dir, CLAIMS_CSV, CLAIM_COLUMNS)
    problems = []

    def expect(label, got, want):
        if got != want:
            problems.append(f"{label}: {got} != {want}")

    expect("record checks", [r["check"] for r in records], [name for name, _ in RECORD_CHECKS])
    total = sum(int(r["n_0xcc"]) for r in files)
    for row in records:
        expect(f"check {row['check']} records", int(row["records"]), total)
        expect(f"check {row['check']} rate", row["rate"], fmt_rate(int(row["passes"]), int(row["records"])))
    by_check = {r["check"]: r for r in records}
    expect("decoded (files)", sum(int(r["n_decoded"]) for r in files), int(by_check["decoded"]["passes"]))
    if [r["sha256"] for r in files] != sorted({r["sha256"] for r in files}):
        problems.append("files: sha256 not unique and sorted")
    expect("direct pairs (files vs pairs)", sum(int(r["direct_pairs"]) for r in files), sum(int(r["pairs"]) for r in pairs))
    expect("direct le_limit", sum(int(r["direct_le_limit"]) for r in files), sum(int(r["le_limit"]) for r in pairs))
    expect("direct le_1e-6", sum(int(r["direct_le_1e-6"]) for r in files), sum(int(r["le_1e-6"]) for r in pairs))
    for row in pairs:
        bins = sum(int(row[c]) for c in ("le_1e-6", "le_1e-5", "le_1e-4", "le_1e-3", "gt_1e-3"))
        expect(f"pair {row['truth_class']} bins", bins, int(row["pairs"]))
    with SEAMS_SOURCE.open(newline="", encoding="utf-8") as handle:
        source = sorted(
            (r["sha256"], int(r["face_id"]), int(r["edge_id"]))
            for r in csv.DictReader(handle)
            if r["kind"] == "2"
        )
    expect("seam rows (vs dyn-276 kind 2)", sorted((r["sha256"], int(r["face_id"]), int(r["edge_id"])) for r in seams), source)
    for row in seams:
        evaluable = bool(row["mode"])
        if evaluable == bool(row["blocker"]):
            problems.append(f"seam {row['sha256'][:12]}/{row['edge_id']}: needs exactly one of mode or blocker")
        if row["mode"] and (row["mode"] not in MODES or row["truth"] not in TRUTHS):
            problems.append(f"seam {row['edge_id']}: unknown mode/truth {row['mode']}/{row['truth']}")
        if row["blocker"] and row["blocker"] not in (*BLOCKERS, "file-missing"):
            problems.append(f"seam {row['edge_id']}: unknown blocker {row['blocker']}")
        if evaluable:
            expect(f"seam {row['edge_id']} exact", row["exact"], "1" if float(row["residual"]) <= float(row["limit"]) else "0")
            expect(f"seam {row['edge_id']} le_1e-6", row["le_1e-6"], "1" if float(row["residual"]) <= SEAM_TOLERANCE else "0")
        elif row["exact"] != "0":
            problems.append(f"seam {row['edge_id']}: exact without evaluation")
    expect("kind2 seams (files)", sum(int(r["kind2_seams"]) for r in files), sum(1 for r in seams if r["blocker"] != "file-missing"))
    expect("kind2 evaluable (files)", sum(int(r["kind2_evaluable"]) for r in files), sum(1 for r in seams if r["mode"]))
    expect("kind2 exact (files)", sum(int(r["kind2_exact"]) for r in files), sum(1 for r in seams if r["exact"] == "1"))
    claim_by_id = {r["claim"]: r for r in claims}
    expect("claims unique", len(claim_by_id), len(claims))
    for row in claims:
        expect(f"claim {row['claim']} rate", row["rate"], fmt_rate(int(row["passes"]), int(row["observations"])))
    independent = [r for r in seams if r["mode"] and not r["truth"].endswith("-torus")]
    expected_claims = {
        "N251_cc_layout": (total, int(by_check["layout"]["passes"])),
        "N251_cc_decoded": (total, int(by_check["decoded"]["passes"])),
        "N251_direct_pairs_limit": (sum(int(r["pairs"]) for r in pairs), sum(int(r["le_limit"]) for r in pairs)),
        "N251_direct_pairs_1e-6": (sum(int(r["pairs"]) for r in pairs), sum(int(r["le_1e-6"]) for r in pairs)),
        "N251_kind2_evaluable_independent": (len(seams), len(independent)),
        "N251_kind2_evaluable_all": (len(seams), sum(1 for r in seams if r["mode"])),
    }
    for mode in MODES:
        subset = [r for r in independent if r["mode"] == mode]
        expected_claims[f"N251_kind2_exact_{mode}"] = (len(subset), sum(1 for r in subset if r["exact"] == "1"))
    for claim, want in expected_claims.items():
        row = claim_by_id.get(claim)
        if row is None:
            problems.append(f"claim {claim} missing")
            continue
        expect(f"claim {claim}", (int(row["observations"]), int(row["passes"])), want)
    if problems:
        for problem in problems:
            print(f"FAIL {problem}", file=sys.stderr)
        return 1
    print(
        f"ok: {len(records)} record checks, {len(files)} files, {len(pairs)} pair rows, "
        f"{len(seams)} seams, {len(claims)} claims"
    )
    return 0


def selftest() -> int:
    curve = 0x1234
    one_byte = struct.pack("<dIdI", 6.5, 1, 6.5, 1)
    cases = [
        (residual_bin(1e-6), "le_1e-6"),
        (residual_bin(1.1e-6), "le_1e-5"),
        (residual_bin(2e-3), "gt_1e-3"),
        (residual_limit((0.1, 0.2, 0.3)), 2.0**-23),
        (residual_limit((70.0, 1.0, 2.0)), 2.0**-17),
        (duplicate_curve_value([curve, curve], b"\x82" + one_byte, 0), (curve, 6.5)),
        (duplicate_curve_value([curve, curve], b"\x02\x00\x00\x00" + one_byte, 0), (curve, 6.5)),
        (duplicate_curve_value([curve, curve], b"\x82" + one_byte + b"\x00\x00\x00", 0), (curve, 6.5)),
        (duplicate_curve_value([curve, curve], b"\x82" + struct.pack("<dIdI", 6.5, 1, 6.0, 1), 0), None),
        (duplicate_curve_value([curve, curve], b"\x82" + struct.pack("<dIdI", 6.5, 2, 6.5, 2), 0), None),
        (duplicate_curve_value([curve, curve + 1], b"\x82" + one_byte, 0), None),
        (label_for(29, 29), "unknown"),
        (label_for(100, 98), "confirmed"),
        (label_for(100, 97), "candidate"),
        (fmt_rate(1, 3), "0.333333"),
    ]
    line = closest_parameter(lambda t: (t, 0.0, 0.0), -1.0, 3.0, (2.0, 0.5, 0.0))
    cases.append((line is not None and abs(line[1] - 2.0) < 1e-6 and abs(line[0] - 0.5) < 1e-12, True))
    cases.append((closest_parameter(lambda t: (t, 0.0, 0.0), 1.0, 1.0, (0.0, 0.0, 0.0)), None))
    failures = [(index, got, want) for index, (got, want) in enumerate(cases) if got != want]
    try:
        E = _decoder()
        from catpart.brep.exact_solid import _corner_residual_limit
    except ImportError:
        E = None
    if E is not None:
        for point in ((0.1, 0.2, 0.3), (70.0, -1.0, 2.0), (1e4, 3.0, -7.0)):
            if residual_limit(point) != _corner_residual_limit((), point):
                failures.append(("adr0007", point, "pure twin drifted from exact_solid"))
        words = (1.5, -2.0, 3.25, 0.6, 0.8, 0.0, 0.0, 0.0, 1.0, 0.8, -0.6, 0.0, 38.0, 2.0) + (0.0,) * 8 + (38.0, 2.0, 0.0)
        payload = b"\x80" + struct.pack("<25d", *words)
        checks = record_checks(E, payload)
        if not all(checks.values()):
            failures.append(("record_checks", checks, "fixture passes every check"))
        basis = E._torus_basis(payload)
        point = E._torus_point(basis, 38.0 * math.pi / 2.0, 0.0) if basis else None
        if point is None or math.dist(point, (1.5, -2.0, 43.25)) > 1e-12:
            failures.append(("torus", point, "quarter turn toward V"))
    for index, got, want in failures:
        print(f"FAIL case {index}: {got!r} != {want!r}", file=sys.stderr)
    if failures:
        return 1
    print(f"selftest ok: {len(cases)} cases")
    return 0


def summarize(out_dir: Path) -> int:
    for row in _read(out_dir, CLAIMS_CSV, CLAIM_COLUMNS):
        print(",".join(row[c] for c in ("claim", "observations", "passes", "rate", "label")))
    for row in _read(out_dir, PAIRS_CSV, PAIR_COLUMNS):
        print(",".join(row[c] for c in PAIR_COLUMNS))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--out-dir", type=Path, default=DATA)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.check:
        return check(args.out_dir)
    if args.summary:
        return summarize(args.out_dir)
    if args.corpus_root is None:
        parser.error("--corpus-root is required to build the family")
    tables = aggregate(*build(args.corpus_root, args.jobs))
    write(args.out_dir, tables)
    print(f"wrote {len(tables[1])} file rows, {len(tables[3])} seam rows to {args.out_dir}")
    return check(args.out_dir)


if __name__ == "__main__":
    raise SystemExit(main())
