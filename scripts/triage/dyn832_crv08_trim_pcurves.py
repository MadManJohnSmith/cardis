#!/usr/bin/env python3
"""dyn-832 (N-307, #833): CRV-08 trim curves adjudicated from edge p-curves.

CRV-08 ("Trimmed Curve") is documented-open in the L3 registry: BR3 (§7,
2026-11-18) found no decoded field in the ``33 3X`` curve families that
separates a trimmed instance from an untrimmed one.  N-254 (#824) has since
measured the E5 edge p-curve records: a p-curve is a curve in its owning
surface's (u, v) plane, and the edge-use that lists it carries the start and
end parameter of the edge on that form.  A p-curve plus the edge-use's two
parameter values is a trimmed curve: a basis curve and a parameter range.

This script reads every *Dev* CATPart of ``manifests/corpus-manifest.csv``
that is present under ``--corpus-root`` and hashes to its manifest sha256.
A held-out row is skipped before its path is built, so no held-out file is
opened.  The record index, reference tokens, parameter records, p-curve
layouts and surface maps are the ones in ``catpart.geometry.e5_planar``;
this script only evaluates and compares, it never changes the decoder.

Per edge-use (class 0xff with five references: curve, two vertices, start
and end parameter records) the curve record's sibling p-curve forms are
evaluated at the edge's own trim parameters:

* 0x96 line forms: ``(u, v) = (u0, v0) + t (du, dv)`` with ``t`` from the
  marker-1 parameter map (``_parameter_map``), on a plane, cylinder, cone or
  0xd2 surface;
* 0xa0 quintic Hermite spline forms (``_spline_a0``) with ``t`` from the
  segment-keyed entries (``_parameter_entries``: left knot + local value),
  falling back to the marker-1 map, inside the knot range;
* any other form (0x97 arc, 0x98, 0x9b, ...) is counted, not evaluated.

A **verified trim** is an edge-use with two sibling forms whose start points
and end points agree within ``1e-6`` mm (the dyn-140 kind-1 seam tolerance,
unchanged) and that are *independent*: the two form records differ in bytes,
they reference two surface records that also differ in bytes, and their
(start, end) trim pairs differ.  Only such a pair checks both p-curve laws,
both surface maps and both trim parameters at once; a pair that shares one of
those inputs is counted under the first input it shares (``independence``)
and left out of every law and presence claim.

The null control pairs forms of *different* edges: each non-duplicate pair's
first form against the second form of the next ``NULL_SHIFTS`` pairs of its
file (different edge-use, different curve record, different form bytes).  The
swapped-end comparison (one form's start against the other's end) is kept as
a sanity check only: a pair that passes cannot pass swapped (triangle
inequality), so it measures orientation flips among the misses, not chance.

What this does NOT discriminate: a form that evaluates is not a verified
trim on its own; an edge with one evaluable form, or whose forms are keyed
by another form's parameter scale (0x97 arc-keyed rims), is not verified;
the 3D curve record (``0xc0``) itself is not evaluated.

Usage::

    PYTHONPATH=src python3 scripts/triage/dyn832_crv08_trim_pcurves.py \\
        --corpus-root /path/to/corpus-root          # writes the CSV family
    python3 scripts/triage/dyn832_crv08_trim_pcurves.py --check
    python3 scripts/triage/dyn832_crv08_trim_pcurves.py --selftest
"""

from __future__ import annotations

import argparse
import bisect
import collections
import csv
import hashlib
import itertools
import math
import struct
import sys
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CENSUS_FILES = ROOT / "docs/evidence/data/brep-census-files.csv"
DATA = ROOT / "docs/evidence/data"

PCURVE96 = 0x96
ARC97 = 0x97
SPLINE_A0 = 0xA0
RECORD_KINDS = (PCURVE96, ARC97, SPLINE_A0)
EVALUATED_KINDS = (PCURVE96, SPLINE_A0)
#: Sibling forms of these classes are p-curves (N-254, dyn-820, e5_planar)
#: that this script counts without evaluating; any other class listed by a
#: curve record is reported as ``other``.
COUNTED_KINDS = (ARC97, 0x98, 0x9B, 0xAA)
#: The dyn-140 kind-1 seam tolerance (mm), unchanged.
PAIR_TOLERANCE = 1e-6
#: Both ends of a form farther apart than this make the pair "open" (control).
OPEN_SPAN = 1e-3
BIN_EDGES = (1e-5, 1e-4, 1e-3)
#: Null control: each real pair's first form meets the second form of the next
#: ``NULL_SHIFTS`` real pairs of the same file (a different edge each time).
NULL_SHIFTS = 8
#: What two evaluated forms of one pair share, first match wins (``independence``).
INDEPENDENCE = ("duplicate-form", "same-surface", "same-surface-bytes", "same-trim", "independent")
#: Overlapping flags (``shared_flags``); ``none`` = independent.
FLAGS = ("duplicate-form", "same-surface", "same-surface-bytes", "same-trim", "none")
#: Sensitivity only, not an independence level: independent pairs whose trim
#: pairs differ but lie within this of each other at both ends.
NEAR_TRIM = 1e-9
UNBOUNDED = 1e6
#: ADR-0009 bar for a byte-measured law, and the population floor below which
#: a rate is reported as unknown.
LAW_BAR = 0.98
MIN_OBSERVATIONS = 30

FILES_CSV = "dyn-832-crv08-files.csv"
FORMS_CSV = "dyn-832-crv08-forms.csv"
PAIRS_CSV = "dyn-832-crv08-pairs.csv"
INDEPENDENCE_CSV = "dyn-832-crv08-independence.csv"
NULL_CSV = "dyn-832-crv08-null.csv"
CLAIMS_CSV = "dyn-832-crv08-claims.csv"

FILE_COLUMNS = (
    "sha256",
    "l2_status",
    "status",
    "n_0x96",
    "n_0x97",
    "n_0xa0",
    "edge_uses",
    "forms_evaluated",
    "pairs",
    "pairs_le_tol",
    "pairs_independent",
    "independent_le_tol",
    "independent_near_trim",
    "verified_edges_nondup",
    "verified_edges",
    "verified_edges_plane_plane",
    "verified_edges_trim_apart",
    "swap_open_pairs",
    "swap_le_tol",
    "null_pairs",
    "null_le_tol",
)
FORM_COLUMNS = ("form_kind", "surface_class", "status", "forms", "files")
PAIR_COLUMNS = (
    "form_pair",
    "surface_pair",
    "independence",
    "pairs",
    "files",
    "le_tol",
    "le_1e-5",
    "le_1e-4",
    "le_1e-3",
    "gt_1e-3",
    "rate_le_tol",
    "worst_mm",
    "swap_open_pairs",
    "swap_le_tol",
)
INDEPENDENCE_COLUMNS = ("shared", "pairs", "files", "le_tol", "rate_le_tol")
NULL_COLUMNS = ("form_pair", "surface_pair", "null_pairs", "files", "le_tol", "rate_le_tol")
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
#: Stop stages in evaluation order (``evaluate_form``), ``evaluated`` first.
FORM_STATUSES = (
    "evaluated",
    "ref-token",
    "layout",
    "unkeyed",
    "surface-missing",
    "surface-unparsed",
    "unbounded-parameter",
    "degenerate-range",
    "outside-domain",
    "surface-basis",
    "not-evaluated-kind",
)
BINS = ("le_tol", "le_1e-5", "le_1e-4", "le_1e-3", "gt_1e-3")


class Evaluated(NamedTuple):
    ends: tuple  # 3D points at the start and end trim parameter
    surface_id: int
    trim: tuple  # (t_start, t_end) as evaluated


class Form(NamedTuple):
    form_id: int
    kind: int
    surface: int
    value: Evaluated


def hexclass(value: int | str | None) -> str:
    if isinstance(value, str):
        return value
    return "none" if value is None else f"0x{value:02x}"


def residual_bin(distance: float) -> str:
    if distance <= PAIR_TOLERANCE:
        return "le_tol"
    for edge in BIN_EDGES:
        if distance <= edge:
            return f"le_{edge:.0e}".replace("e-0", "e-")
    return "gt_1e-3"


def pair_key(first: int, second: int) -> str:
    low, high = sorted((first, second))
    return f"{hexclass(low)}-{hexclass(high)}"


def fmt_rate(passes: int, observations: int) -> str:
    return f"{passes / observations:.6f}" if observations else ""


def law_label(passes: int, observations: int) -> str:
    """ADR-0009 label of a measured rate (bar 0.98, floor 30 observations)."""
    if observations < MIN_OBSERVATIONS:
        return "unknown"
    return "confirmed" if passes / observations >= LAW_BAR else "candidate"


def pair_distance(first: tuple, second: tuple) -> float:
    """Largest of the start-start and end-end distances; inf if not finite."""
    distance = max(math.dist(first[0], second[0]), math.dist(first[1], second[1]))
    return distance if math.isfinite(distance) else math.inf


def swapped_distance(first: tuple, second: tuple) -> float:
    """The control: one form's start against the other's end, both ways."""
    distance = max(math.dist(first[0], second[1]), math.dist(first[1], second[0]))
    return distance if math.isfinite(distance) else math.inf


def is_open(ends: tuple) -> bool:
    span = math.dist(ends[0], ends[1])
    return math.isfinite(span) and span > OPEN_SPAN


def spline_parameter(knots, entry) -> float | None:
    """Global ``t`` of a segment-keyed spline entry (decoder law), or None."""
    local, marker = entry
    if not 1 <= marker <= len(knots) - 1:
        return None
    tolerance = 1e-9 * max(1.0, knots[-1])
    if local < -tolerance or local > knots[marker] - knots[marker - 1] + tolerance:
        return None
    return knots[marker - 1] + local


def quintic_value(E, knots, values, slopes, accelerations, parameter) -> float:
    index = min(max(bisect.bisect_right(knots, parameter) - 1, 0), len(knots) - 2)
    h = knots[index + 1] - knots[index]
    coeffs = E._quintic_coeffs(
        values[index],
        values[index + 1],
        slopes[index],
        slopes[index + 1],
        accelerations[index],
        accelerations[index + 1],
        h,
    )
    fraction = (parameter - knots[index]) / h
    result = coeffs[5]
    for coeff in reversed(coeffs[:-1]):
        result = result * fraction + coeff
    return result


# --- corpus side -------------------------------------------------------------


def _decoder():
    sys.path.insert(0, str(ROOT / "src"))
    from catpart.geometry import e5_planar

    return e5_planar


def _sibling_groups(E, records, curve_id, depth=0):
    """The p-curve lists of one curve record, one list per terminal curve.

    Same rule as N-254: a composite lists sub-curves, each with its own
    forms, and only forms listed by one terminal curve describe one edge.
    """
    record = records.get(curve_id)
    if record is None or record[0] not in (E.CURVE, E.CIRCLE_CURVE, E.COMPOSITE_CURVE):
        return []
    refs = E._references(record[1])
    if refs is None:
        return []
    groups = []
    direct = []
    for ref_id in refs[0]:
        sub = records.get(ref_id)
        if sub is not None and sub[0] in (E.CURVE, E.CIRCLE_CURVE, E.COMPOSITE_CURVE) and depth < 3:
            groups.extend(_sibling_groups(E, records, ref_id, depth + 1))
        else:
            direct.append(ref_id)
    if direct:
        groups.append(direct)
    return groups


def evaluate_form(E, records, form_id, start_map, end_map, start_entries, end_entries):
    """``(status, form_kind, surface_class, evaluated)`` for one sibling form.

    ``evaluated`` is an :class:`Evaluated` (the 3D points at the start and end
    parameter, the surface record id and the trim pair) when the status is
    ``evaluated``, else None.
    """
    record = records.get(form_id)
    if record is None:
        return "not-evaluated-kind", None, None, None
    kind, payload = record
    if kind not in EVALUATED_KINDS:
        return "not-evaluated-kind", kind if kind in COUNTED_KINDS else "other", None, None
    refs = E._references(payload)
    if refs is None or len(refs[0]) != 1:
        return "ref-token", kind, None, None
    surface_id = refs[0][0]
    surface = records.get(surface_id)
    surface_class = surface[0] if surface is not None else None
    if kind == PCURVE96:
        coeffs = E._pcurve96_coeffs(payload)
        if coeffs is None or not all(math.isfinite(value) for value in coeffs[6]):
            return "layout", kind, surface_class, None
        t_start = (start_map or {}).get(form_id)
        t_end = (end_map or {}).get(form_id)
        if t_start is None or t_end is None:
            return "unkeyed", kind, surface_class, None
        evaluator = coeffs
    else:
        parsed = E._spline_a0(payload)
        if parsed is None:
            return "layout", kind, surface_class, None
        knots = parsed[0]
        t_start = t_end = None
        if start_entries and end_entries and form_id in start_entries and form_id in end_entries:
            t_start = spline_parameter(knots, start_entries[form_id])
            t_end = spline_parameter(knots, end_entries[form_id])
        if (t_start is None or t_end is None) and start_map and end_map:
            t_start = start_map.get(form_id)
            t_end = end_map.get(form_id)
        if t_start is None or t_end is None:
            return "unkeyed", kind, surface_class, None
        evaluator = parsed
    if surface is None:
        return "surface-missing", kind, surface_class, None
    if surface_class not in (E.PLANE, E.CYLINDER, E.CONE, E.EXTRUSION):
        return "surface-unparsed", kind, surface_class, None
    if not all(math.isfinite(t) and abs(t) < UNBOUNDED for t in (t_start, t_end)):
        return "unbounded-parameter", kind, surface_class, None
    if t_start == t_end:
        return "degenerate-range", kind, surface_class, None
    trim = (t_start, t_end)
    ends = []
    for t in trim:
        if kind == PCURVE96:
            u0, v0, du, dv = evaluator[:4]
            u, v = u0 + du * t, v0 + dv * t
        else:
            knots, us, vs, dus, dvs, acc_u, acc_v = evaluator
            tolerance = 1e-9 * max(1.0, knots[-1])
            if t < knots[0] - tolerance or t > knots[-1] + tolerance:
                return "outside-domain", kind, surface_class, None
            t = min(max(t, knots[0]), knots[-1])
            u = quintic_value(E, knots, us, dus, acc_u, t)
            v = quintic_value(E, knots, vs, dvs, acc_v, t)
        evaluated = E._surface_uv_point(surface, u, v, records, surface_id)
        if evaluated is None or not all(math.isfinite(value) for value in evaluated[0]):
            return "surface-basis", kind, surface_class, None
        ends.append(evaluated[0])
    return "evaluated", kind, surface_class, Evaluated(tuple(ends), surface_id, trim)


def independence(records, first, second) -> str:
    """The first input the two evaluated forms of one pair share, or ``independent``.

    Levels in order (``INDEPENDENCE``): the two form records are byte-identical
    (one form compared with its duplicate); both forms sit on one surface
    record; the two surface records are byte-identical; both forms are driven
    by the same (start, end) trim pair.  ``independent`` shares none of them.
    """
    if records[first.form_id][1] == records[second.form_id][1]:
        return "duplicate-form"
    if first.value.surface_id == second.value.surface_id:
        return "same-surface"
    if records[first.value.surface_id][1] == records[second.value.surface_id][1]:
        return "same-surface-bytes"
    if first.value.trim == second.value.trim:
        return "same-trim"
    return "independent"


def near_trim(first, second) -> bool:
    """Both trim ends of the two forms within ``NEAR_TRIM`` (sensitivity only)."""
    (a0, a1), (b0, b1) = first.value.trim, second.value.trim
    return max(abs(a0 - b0), abs(a1 - b1)) <= NEAR_TRIM


def shared_flags(records, first, second) -> tuple[str, ...]:
    """Every input the two forms share (overlapping, unlike ``independence``)."""
    flags = []
    if records[first.form_id][1] == records[second.form_id][1]:
        flags.append("duplicate-form")
    if first.value.surface_id == second.value.surface_id:
        flags.append("same-surface")
    if records[first.value.surface_id][1] == records[second.value.surface_id][1]:
        flags.append("same-surface-bytes")
    if first.value.trim == second.value.trim:
        flags.append("same-trim")
    return tuple(flags) or ("none",)


def null_pairs(records, real_pairs):
    """Null pairs: one form of a real pair against one form of another edge.

    ``real_pairs`` lists the file's non-duplicate pairs in record order as
    ``(edge_id, curve_id, first, second)``.  Pair ``i`` gives its first form to
    the second form of pair ``i + s`` (cyclic, ``s = 1 .. NULL_SHIFTS``).  A
    null pair is kept only when the two forms come from different edge-uses
    with different curve records and the two form records differ in bytes,
    so the null never compares two descriptions of one edge record.
    """
    count = len(real_pairs)
    for index, (edge_id, curve_id, first, _second) in enumerate(real_pairs):
        for shift in range(1, min(NULL_SHIFTS, count - 1) + 1):
            other_edge, other_curve, _first, other = real_pairs[(index + shift) % count]
            if other_edge == edge_id or other_curve == curve_id:
                continue
            if records[first.form_id][1] == records[other.form_id][1]:
                continue
            yield first, other


def census_records(E, records):
    """All per-file measurements for one record index."""
    counts = collections.Counter(record[0] for record in records.values() if record[0] in RECORD_KINDS)
    forms = collections.Counter()  # (form_kind, surface_class, status) -> n
    pairs = collections.Counter()  # (form_pair, surface_pair, independence, field) -> n
    flags = collections.Counter()  # (flag, field) -> n, overlapping
    null = collections.Counter()  # (form_pair, surface_pair, field) -> n
    worst = {}
    edge_uses = verified_any = verified_independent = verified_plane = verified_apart = 0
    independent_near = 0
    evaluated_forms = set()
    real_pairs = []
    for record_id in sorted(records):
        record_class, payload = records[record_id]
        if record_class != E.EDGE_USE:
            continue
        edge_refs = E._references(payload)
        if edge_refs is None or len(edge_refs[0]) != 5:
            continue
        curve_id, _v0, _v1, start_id, end_id = edge_refs[0]
        curve = records.get(curve_id)
        start = records.get(start_id)
        end = records.get(end_id)
        if (
            curve is None
            or curve[0] not in (E.CURVE, E.CIRCLE_CURVE, E.COMPOSITE_CURVE)
            or start is None
            or start[0] != E.PARAMETER
            or end is None
            or end[0] != E.PARAMETER
        ):
            continue
        edge_uses += 1
        start_map = E._parameter_map(start[1])
        end_map = E._parameter_map(end[1])
        start_entries = E._parameter_entries(start[1])
        end_entries = E._parameter_entries(end[1])
        edge_any = edge_strict = edge_plane = edge_apart = False
        for group in _sibling_groups(E, records, curve_id):
            evaluated = []
            for form_id in dict.fromkeys(group):
                status, kind, surface_class, value = evaluate_form(
                    E, records, form_id, start_map, end_map, start_entries, end_entries
                )
                if kind is None:
                    continue
                forms[(hexclass(kind), hexclass(surface_class), status)] += 1
                if status == "evaluated":
                    evaluated.append(Form(form_id, kind, surface_class, value))
                    evaluated_forms.add(form_id)
            for first, second in itertools.combinations(evaluated, 2):
                level = independence(records, first, second)
                distance = pair_distance(first.value.ends, second.value.ends)
                passed = distance <= PAIR_TOLERANCE
                key = (pair_key(first.kind, second.kind), pair_key(first.surface, second.surface), level)
                pairs[key + ("pairs",)] += 1
                pairs[key + (residual_bin(distance),)] += 1
                worst[key] = max(worst.get(key, 0.0), distance)
                for flag in shared_flags(records, first, second):
                    flags[(flag, "pairs")] += 1
                    flags[(flag, "le_tol")] += passed
                if level == "duplicate-form":
                    continue
                real_pairs.append((record_id, curve_id, first, second))
                near = level == "independent" and near_trim(first, second)
                independent_near += near
                if passed:
                    edge_any = True
                    if level == "independent":
                        edge_strict = True
                        edge_plane = edge_plane or key[1] == "0xc8-0xc8"
                        edge_apart = edge_apart or not near
                if is_open(first.value.ends) and is_open(second.value.ends):
                    pairs[key + ("swap_open_pairs",)] += 1
                    swapped = swapped_distance(first.value.ends, second.value.ends)
                    pairs[key + ("swap_le_tol",)] += swapped <= PAIR_TOLERANCE
        verified_any += edge_any
        verified_independent += edge_strict
        verified_plane += edge_plane
        verified_apart += edge_apart
    for first, other in null_pairs(records, real_pairs):
        key = (pair_key(first.kind, other.kind), pair_key(first.surface, other.surface))
        null[key + ("pairs",)] += 1
        null[key + ("le_tol",)] += pair_distance(first.value.ends, other.value.ends) <= PAIR_TOLERANCE
    return {
        "counts": counts,
        "forms": forms,
        "pairs": pairs,
        "flags": flags,
        "null": null,
        "worst": worst,
        "edge_uses": edge_uses,
        "verified_any": verified_any,
        "verified_independent": verified_independent,
        "verified_plane": verified_plane,
        "verified_apart": verified_apart,
        "independent_near": independent_near,
        "evaluated_forms": len(evaluated_forms),
    }


def _work(item):
    sha, l2_status, local = item
    E = _decoder()
    data = local.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        return sha, l2_status, "sha-mismatch", None
    try:
        records = E._record_index(data)
    except (IndexError, ValueError, struct.error):
        records = None
    if not records:
        return sha, l2_status, "no-index", None
    return sha, l2_status, "ok", census_records(E, records)


def build(corpus_root: Path, jobs: int):
    l2 = {}
    with CENSUS_FILES.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["split"] == "dev":
                l2[row["sha256"]] = row["l2_status"]
    items = []
    missing = []
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["split"] != "dev" or row["kind"] != "part":
                continue  # held-out rows never reach a path
            local = corpus_root / row["local_path"]
            if local.is_file():
                items.append((row["sha256"], l2.get(row["sha256"], ""), local))
            else:
                missing.append((row["sha256"], l2.get(row["sha256"], "")))
    items.sort()
    if jobs > 1:
        from multiprocessing import Pool

        with Pool(jobs) as pool:
            results = pool.map(_work, items, chunksize=8)
    else:
        results = [_work(item) for item in items]
    results.extend((sha, l2_status, "missing", None) for sha, l2_status in missing)
    return results


def _sum(counter, field, position=-1):
    return sum(n for key, n in counter.items() if key[position] == field)


def aggregate(results):
    file_rows = []
    forms = collections.Counter()
    form_files = collections.Counter()
    pairs = collections.Counter()
    pair_files = collections.Counter()
    flags = collections.Counter()
    flag_files = collections.Counter()
    null = collections.Counter()
    null_files = collections.Counter()
    worst = {}
    for sha, l2_status, state, measured in sorted(results, key=lambda r: r[0]):
        row = {column: 0 for column in FILE_COLUMNS}
        row.update({"sha256": sha, "l2_status": l2_status, "status": state})
        if measured is not None:
            counts = measured["counts"]
            file_pairs = measured["pairs"]
            independent = collections.Counter(
                {key: n for key, n in file_pairs.items() if key[2] == "independent"}
            )
            row.update(
                {
                    "n_0x96": counts[PCURVE96],
                    "n_0x97": counts[ARC97],
                    "n_0xa0": counts[SPLINE_A0],
                    "edge_uses": measured["edge_uses"],
                    "forms_evaluated": measured["evaluated_forms"],
                    "pairs": _sum(file_pairs, "pairs"),
                    "pairs_le_tol": _sum(file_pairs, "le_tol"),
                    "pairs_independent": _sum(independent, "pairs"),
                    "independent_le_tol": _sum(independent, "le_tol"),
                    "independent_near_trim": measured["independent_near"],
                    "verified_edges_nondup": measured["verified_any"],
                    "verified_edges": measured["verified_independent"],
                    "verified_edges_plane_plane": measured["verified_plane"],
                    "verified_edges_trim_apart": measured["verified_apart"],
                    "swap_open_pairs": _sum(file_pairs, "swap_open_pairs"),
                    "swap_le_tol": _sum(file_pairs, "swap_le_tol"),
                    "null_pairs": _sum(measured["null"], "pairs"),
                    "null_le_tol": _sum(measured["null"], "le_tol"),
                }
            )
            forms.update(measured["forms"])
            for key in measured["forms"]:
                form_files[key] += 1
            pairs.update(file_pairs)
            for key in {k[:3] for k in file_pairs if k[3] == "pairs"}:
                pair_files[key] += 1
            flags.update(measured["flags"])
            for key in {k[0] for k in measured["flags"] if k[1] == "pairs"}:
                flag_files[key] += 1
            null.update(measured["null"])
            for key in {k[:2] for k in measured["null"] if k[2] == "pairs"}:
                null_files[key] += 1
            for key, value in measured["worst"].items():
                worst[key] = max(worst.get(key, 0.0), value)
        file_rows.append(row)

    form_rows = [
        {
            "form_kind": kind,
            "surface_class": surface,
            "status": status,
            "forms": forms[(kind, surface, status)],
            "files": form_files[(kind, surface, status)],
        }
        for kind, surface, status in sorted(
            forms, key=lambda k: (k[0], FORM_STATUSES.index(k[2]), -forms[k], k[1])
        )
    ]
    pair_totals = collections.Counter()
    for key, n in pairs.items():
        if key[3] == "pairs":
            pair_totals[key[:2]] += n
    pair_rows = []
    for key in sorted(
        {k[:3] for k in pairs if k[3] == "pairs"},
        key=lambda k: (k[0], -pair_totals[k[:2]], k[1], INDEPENDENCE.index(k[2])),
    ):
        total = pairs[key + ("pairs",)]
        pair_rows.append(
            {
                "form_pair": key[0],
                "surface_pair": key[1],
                "independence": key[2],
                "pairs": total,
                "files": pair_files[key],
                **{name: pairs[key + (name,)] for name in BINS},
                "rate_le_tol": fmt_rate(pairs[key + ("le_tol",)], total),
                "worst_mm": f"{worst.get(key, 0.0):.6g}",
                "swap_open_pairs": pairs[key + ("swap_open_pairs",)],
                "swap_le_tol": pairs[key + ("swap_le_tol",)],
            }
        )
    independence_rows = [
        {
            "shared": flag,
            "pairs": flags[(flag, "pairs")],
            "files": flag_files[flag],
            "le_tol": flags[(flag, "le_tol")],
            "rate_le_tol": fmt_rate(flags[(flag, "le_tol")], flags[(flag, "pairs")]),
        }
        for flag in FLAGS
    ]
    null_rows = [
        {
            "form_pair": key[0],
            "surface_pair": key[1],
            "null_pairs": null[key + ("pairs",)],
            "files": null_files[key],
            "le_tol": null[key + ("le_tol",)],
            "rate_le_tol": fmt_rate(null[key + ("le_tol",)], null[key + ("pairs",)]),
        }
        for key in sorted(
            {k[:2] for k in null if k[2] == "pairs"}, key=lambda k: (k[0], -null[k + ("pairs",)], k[1])
        )
    ]
    claim_rows = build_claims(file_rows, pair_rows, independence_rows, null_rows)
    return file_rows, form_rows, pair_rows, independence_rows, null_rows, claim_rows


def null_label(passes: int, observations: int) -> str:
    """``negative`` when chance agreement stays at or below ``1 - LAW_BAR``."""
    if observations < MIN_OBSERVATIONS:
        return "unknown"
    return "negative" if passes / observations <= 1 - LAW_BAR else "candidate"


def build_claims(file_rows, pair_rows, independence_rows, null_rows):
    """Claims derived only from the committed CSVs (``--check`` redoes this)."""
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

    def total(rows_, column):
        return sum(int(r[column]) for r in rows_)

    status = collections.Counter(r["status"] for r in file_rows)
    add(
        "DYN832_files_read",
        "Dev CATParts read with a matching manifest sha256",
        "dev parts",
        len(file_rows),
        status["ok"] + status["no-index"],
        "confirmed",
        f"missing locally {status['missing']}; sha mismatch {status['sha-mismatch']}; "
        "held-out parts never opened",
    )
    add(
        "DYN832_e5_index_dev",
        "Dev CATParts whose bytes yield an E5 record index (e5_planar._record_index)",
        "dev parts",
        len(file_rows),
        status["ok"],
        "confirmed",
        "a part with no E5 index carries no p-curve statement in either direction",
    )
    with_pcurve = [
        r for r in file_rows if any(int(r[c]) for c in ("n_0x96", "n_0x97", "n_0xa0"))
    ]
    add(
        "DYN832_pcurve_files_dev",
        "Dev parts carrying >= 1 edge p-curve record (0x96, 0x97 or 0xa0)",
        "dev parts",
        len(file_rows),
        len(with_pcurve),
        "confirmed",
        "the p-curve ceiling of CRV-08 on Dev: a verified trim needs one of these records",
    )
    shared = {r["shared"]: r for r in independence_rows}
    all_pairs = total(pair_rows, "pairs")
    for flag, what in (
        ("duplicate-form", "the two form records are byte-identical (a form against its duplicate)"),
        ("same-surface", "both forms reference one surface record"),
        ("same-surface-bytes", "the two surface records are byte-identical"),
        ("same-trim", "both forms are evaluated at the same (start, end) trim pair"),
    ):
        add(
            f"DYN832_pairs_shared_{flag.replace('-', '_')}",
            f"sibling pairs where {what}",
            "dev parts",
            all_pairs,
            int(shared[flag]["pairs"]),
            "confirmed",
            "a count, not a law; flags overlap; such pairs do not test that input "
            "independently and are left out of every law and presence row",
        )
    add(
        "DYN832_pairs_independent_near_trim",
        f"independent sibling pairs whose (start, end) trim pairs differ but agree within "
        f"{NEAR_TRIM:g} at both ends",
        "dev parts, independent pairs",
        total(file_rows, "pairs_independent"),
        total(file_rows, "independent_near_trim"),
        "confirmed",
        "a count, not a law; sensitivity only, not an independence level (parameter units "
        "differ by form); DYN832_crv08_presence_trim_apart_dev leaves them out",
    )
    independent = [r for r in pair_rows if r["independence"] == "independent"]

    def law_row(claim, statement, subset, note):
        n = total(subset, "pairs")
        k = total(subset, "le_tol")
        add(claim, statement, "dev parts, independent pairs", n, k, law_label(k, n), note)

    law_row(
        "DYN832_trim_pair_law",
        "independent sibling p-curve pairs (distinct form bytes, distinct surface records and "
        "surface bytes, distinct trim pairs) whose start and end points agree within 1e-6 mm",
        independent,
        "all form and surface pairs; per-pair rates in dyn-832-crv08-pairs.csv",
    )
    for form_pair in sorted({r["form_pair"] for r in independent}):
        law_row(
            f"DYN832_trim_pair_{form_pair.replace('0x', '').replace('-', '_')}",
            f"independent {form_pair} sibling pairs agreeing at both trim ends within 1e-6 mm",
            [r for r in independent if r["form_pair"] == form_pair],
            "form pair " + form_pair,
        )
    law_row(
        "DYN832_trim_pair_plane_plane",
        "independent plane-plane sibling pairs (any form kinds) agreeing at both trim ends "
        "within 1e-6 mm",
        [r for r in independent if r["surface_pair"] == "0xc8-0xc8"],
        "the surface pair N-254 confirmed for 0x96 alone",
    )
    null_total = total(null_rows, "null_pairs")
    null_passes = total(null_rows, "le_tol")
    control = null_label(null_passes, null_total)
    add(
        "DYN832_trim_null_cross_edge",
        "null control: a form of one edge-use against a form of another edge-use (different "
        "curve record, different form bytes) agreeing at both trim ends within 1e-6 mm",
        "dev parts",
        null_total,
        null_passes,
        control,
        f"each non-duplicate pair's first form against the second form of the next "
        f"{NULL_SHIFTS} pairs of its file; negative = rate <= {1 - LAW_BAR:.2f}",
    )
    nondup = [r for r in pair_rows if r["independence"] != "duplicate-form"]
    swap_total = total(nondup, "swap_open_pairs")
    swap_passes = total(nondup, "swap_le_tol")
    add(
        "DYN832_sanity_swapped_ends",
        "sanity check, not a null control: open non-duplicate pairs (both forms' ends > 1e-3 "
        "mm apart) that agree within 1e-6 mm when one form's start is compared with the "
        "other's end",
        "dev parts",
        swap_total,
        swap_passes,
        null_label(swap_passes, swap_total),
        "a verified pair cannot pass swapped (triangle inequality); on the misses it rules "
        "out a reversed orientation; no row relies on it",
    )
    presence_label = "confirmed" if control == "negative" else "candidate"
    dev_l2 = [r for r in file_rows if r["l2_status"] == "pass"]
    presence_note = (
        "presence floor; each counted part has an edge-use whose two independent forms "
        "agree at both trim ends; null control DYN832_trim_null_cross_edge; held-out parts "
        "not measured (ADR-0005)"
    )
    for claim, statement, scope, population, column in (
        (
            "DYN832_crv08_presence_dev",
            "Dev parts carrying >= 1 decoded p-curve: an edge-use whose two independent sibling "
            "p-curve forms agree at both trim ends within 1e-6 mm",
            "dev parts",
            file_rows,
            "verified_edges",
        ),
        (
            "DYN832_crv08_presence_l2pass_dev",
            "Dev L2-pass parts carrying >= 1 decoded p-curve: an edge-use whose two independent "
            "sibling p-curve forms agree at both trim ends within 1e-6 mm",
            "dev L2-pass parts (brep-census-files.csv)",
            dev_l2,
            "verified_edges",
        ),
        (
            "DYN832_crv08_presence_plane_plane_dev",
            "Dev parts carrying >= 1 decoded p-curve on two planes: an edge-use whose two "
            "independent plane forms agree at both trim ends within 1e-6 mm",
            "dev parts",
            file_rows,
            "verified_edges_plane_plane",
        ),
        (
            "DYN832_crv08_presence_trim_apart_dev",
            "Dev parts carrying >= 1 decoded p-curve whose two independent sibling forms also "
            "have trim pairs more than 1e-9 apart and agree at both trim ends within 1e-6 mm",
            "dev parts",
            file_rows,
            "verified_edges_trim_apart",
        ),
    ):
        add(
            claim,
            statement,
            scope,
            len(population),
            sum(1 for r in population if int(r[column])),
            presence_label,
            presence_note,
        )
    add(
        "DYN832_crv08_evaluated_presence_dev",
        "Dev parts with >= 1 p-curve form that evaluates at its own trim parameters "
        "(no second form required)",
        "dev parts",
        len(file_rows),
        sum(1 for r in file_rows if int(r["forms_evaluated"])),
        "candidate",
        "wider reading: one evaluable form checks the layout and the surface map, not the trim",
    )
    edges = total(file_rows, "edge_uses")
    verified = total(file_rows, "verified_edges")
    add(
        "DYN832_verified_edge_uses",
        "edge-uses (curve record plus start and end parameter records) with >= 1 verified "
        "independent sibling pair",
        "dev parts",
        edges,
        verified,
        "candidate" if edges and verified / edges < LAW_BAR else "confirmed",
        "coverage figure, not a law: edges with one form, a 0x97-keyed form, an unparsed "
        "surface or only shared-input pairs cannot be verified here",
    )
    return rows


TABLES = (
    (FILES_CSV, FILE_COLUMNS),
    (FORMS_CSV, FORM_COLUMNS),
    (PAIRS_CSV, PAIR_COLUMNS),
    (INDEPENDENCE_CSV, INDEPENDENCE_COLUMNS),
    (NULL_CSV, NULL_COLUMNS),
    (CLAIMS_CSV, CLAIM_COLUMNS),
)


def write(out_dir: Path, tables):
    out_dir.mkdir(parents=True, exist_ok=True)
    for (name, columns), rows in zip(TABLES, tables, strict=True):
        with (out_dir / name).open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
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
    files, forms, pairs, independence_rows, null_rows, claims = (
        _read(out_dir, name, columns) for name, columns in TABLES
    )
    problems = []

    def expect(label, got, want):
        if got != want:
            problems.append(f"{label}: {got!r} != {want!r}")

    def total(rows_, column):
        return sum(int(r[column]) for r in rows_)

    shas = [row["sha256"] for row in files]
    expect("files: sha256 unique and sorted", shas, sorted(set(shas)))
    for row in files:
        tag = f"files {row['sha256'][:12]}"
        if row["status"] not in ("ok", "missing", "sha-mismatch", "no-index"):
            problems.append(f"files: unknown status {row['status']}")
        for small, large in (
            ("pairs_le_tol", "pairs"),
            ("pairs_independent", "pairs"),
            ("independent_le_tol", "pairs_independent"),
            ("independent_le_tol", "pairs_le_tol"),
            ("swap_le_tol", "swap_open_pairs"),
            ("null_le_tol", "null_pairs"),
            ("verified_edges_plane_plane", "verified_edges"),
            ("verified_edges_trim_apart", "verified_edges"),
            ("independent_near_trim", "pairs_independent"),
            ("verified_edges", "verified_edges_nondup"),
            ("verified_edges_nondup", "edge_uses"),
            ("verified_edges", "independent_le_tol"),
        ):
            if int(row[small]) > int(row[large]):
                problems.append(f"{tag}: {small} > {large}")
    independent = [r for r in pairs if r["independence"] == "independent"]
    for column, rows_, field in (
        ("pairs", pairs, "pairs"),
        ("pairs_le_tol", pairs, "le_tol"),
        ("pairs_independent", independent, "pairs"),
        ("independent_le_tol", independent, "le_tol"),
        ("swap_open_pairs", pairs, "swap_open_pairs"),
        ("swap_le_tol", pairs, "swap_le_tol"),
        ("null_pairs", null_rows, "null_pairs"),
        ("null_le_tol", null_rows, "le_tol"),
    ):
        expect(f"{column}: files total vs {field} total", total(files, column), total(rows_, field))
    for row in pairs:
        key = f"{row['form_pair']} {row['surface_pair']} {row['independence']}"
        if row["independence"] not in INDEPENDENCE:
            problems.append(f"pairs: unknown independence {row['independence']}")
        expect(f"{key} bins", sum(int(row[name]) for name in BINS), int(row["pairs"]))
        expect(f"{key} rate", row["rate_le_tol"], fmt_rate(int(row["le_tol"]), int(row["pairs"])))
        if int(row["swap_open_pairs"]) > int(row["pairs"]) or int(row["files"]) > int(row["pairs"]):
            problems.append(f"{key}: open pairs or files exceed pairs")
        if row["independence"] == "duplicate-form" and int(row["swap_open_pairs"]):
            problems.append(f"{key}: duplicate pairs reached the swapped-end sanity check")
    expect("independence rows", [r["shared"] for r in independence_rows], list(FLAGS))
    shared = {r["shared"]: r for r in independence_rows}
    for row in independence_rows:
        expect(
            f"independence {row['shared']} rate",
            row["rate_le_tol"],
            fmt_rate(int(row["le_tol"]), int(row["pairs"])),
        )
        if int(row["le_tol"]) > int(row["pairs"]) or int(row["pairs"]) > total(pairs, "pairs"):
            problems.append(f"independence {row['shared']}: counts out of range")
    for flag, level in (("none", "independent"), ("duplicate-form", "duplicate-form")):
        subset = [r for r in pairs if r["independence"] == level]
        expect(f"independence {flag} pairs", int(shared[flag]["pairs"]), total(subset, "pairs"))
        expect(f"independence {flag} le_tol", int(shared[flag]["le_tol"]), total(subset, "le_tol"))
    for row in null_rows:
        key = f"null {row['form_pair']} {row['surface_pair']}"
        expect(f"{key} rate", row["rate_le_tol"], fmt_rate(int(row["le_tol"]), int(row["null_pairs"])))
        if int(row["le_tol"]) > int(row["null_pairs"]) or int(row["files"]) > int(row["null_pairs"]):
            problems.append(f"{key}: counts out of range")
    for row in forms:
        if row["status"] not in FORM_STATUSES:
            problems.append(f"forms: unknown status {row['status']}")
        if int(row["files"]) > int(row["forms"]):
            problems.append(f"forms {row['form_kind']} {row['surface_class']}: files > forms")
    evaluated = sum(int(r["forms"]) for r in forms if r["status"] == "evaluated")
    if evaluated < total(files, "forms_evaluated"):
        problems.append("forms: evaluated sibling forms fewer than distinct evaluated forms")
    rebuilt = build_claims(files, pairs, independence_rows, null_rows)
    expect("claim ids", [r["claim"] for r in claims], [r["claim"] for r in rebuilt])
    for got, want in zip(claims, rebuilt, strict=False):
        for column in CLAIM_COLUMNS:
            expect(f"claim {want['claim']} {column}", got[column], str(want[column]))
    for problem in problems:
        print(f"CHECK FAIL {problem}", file=sys.stderr)
    if problems:
        return 1
    print(
        f"check ok: {len(files)} files, {len(forms)} form rows, {len(pairs)} pair rows, "
        f"{len(null_rows)} null rows, {len(claims)} claims"
    )
    return 0


def selftest() -> int:
    origin, unit_x = (0.0, 0.0, 0.0), (1.0, 0.0, 0.0)
    shifted = (2e-6, 0.0, 0.0)
    knots = (0.0, 2.0, 5.0)
    cases = [
        (residual_bin(1e-6), "le_tol"),
        (residual_bin(1.1e-6), "le_1e-5"),
        (residual_bin(5e-5), "le_1e-4"),
        (residual_bin(1e-3), "le_1e-3"),
        (residual_bin(2e-3), "gt_1e-3"),
        (residual_bin(math.inf), "gt_1e-3"),
        (pair_key(0xC9, 0xC8), "0xc8-0xc9"),
        (pair_key(0xA0, 0x96), "0x96-0xa0"),
        (fmt_rate(1, 3), "0.333333"),
        (fmt_rate(0, 0), ""),
        (law_label(98, 100), "confirmed"),
        (law_label(97, 100), "candidate"),
        (law_label(29, 29), "unknown"),
        (pair_distance((origin, unit_x), (origin, unit_x)), 0.0),
        (pair_distance((origin, unit_x), (shifted, unit_x)) > PAIR_TOLERANCE, True),
        (pair_distance((origin, unit_x), ((math.nan,) * 3, unit_x)), math.inf),
        (swapped_distance((origin, unit_x), (origin, unit_x)), 1.0),
        (swapped_distance((origin, unit_x), (unit_x, origin)), 0.0),
        (is_open((origin, unit_x)), True),
        (is_open((origin, (1e-4, 0.0, 0.0))), False),
        (spline_parameter(knots, (0.5, 1)), 0.5),
        (spline_parameter(knots, (3.0, 2)), 5.0),
        (spline_parameter(knots, (3.5, 2)), None),
        (spline_parameter(knots, (0.5, 3)), None),
        (spline_parameter(knots, (0.5, 0)), None),
        (null_label(0, 30), "negative"),
        (null_label(1, 30), "candidate"),
        (null_label(0, 29), "unknown"),
    ]
    # Independence levels and the null pairing on a toy record index: forms
    # 1-4 on surfaces 10 (plane), 11 (byte copy of 10) and 12 (other plane).
    records = {
        1: (PCURVE96, b"a"),
        2: (PCURVE96, b"a"),
        3: (PCURVE96, b"b"),
        4: (PCURVE96, b"c"),
        10: (0xC8, b"P"),
        11: (0xC8, b"P"),
        12: (0xC8, b"Q"),
    }

    def form(form_id, surface_id, trim):
        return Form(form_id, PCURVE96, 0xC8, Evaluated((origin, unit_x), surface_id, trim))

    levels = [
        independence(records, form(1, 10, (0, 1)), form(2, 12, (0, 2))),
        independence(records, form(1, 10, (0, 1)), form(3, 10, (0, 2))),
        independence(records, form(1, 10, (0, 1)), form(3, 11, (0, 2))),
        independence(records, form(1, 10, (0, 1)), form(3, 12, (0, 1))),
        independence(records, form(1, 10, (0, 1)), form(3, 12, (0, 2))),
    ]
    cases.append((levels, list(INDEPENDENCE)))
    cases.append((near_trim(form(1, 10, (0, 1)), form(3, 12, (5e-10, 1))), True))
    cases.append((near_trim(form(1, 10, (0, 1)), form(3, 12, (0, 1 + 2e-9))), False))
    cases.append(
        (shared_flags(records, form(1, 10, (0, 1)), form(3, 11, (0, 1))), ("same-surface-bytes", "same-trim"))
    )
    real = [
        (100, 50, form(1, 10, (0, 1)), form(3, 12, (0, 2))),
        (101, 50, form(3, 10, (0, 1)), form(4, 12, (0, 2))),  # same curve as 100
        (102, 51, form(4, 10, (0, 1)), form(1, 12, (0, 2))),
    ]
    pairing = [(a.form_id, b.form_id) for a, b in null_pairs(records, real)]
    # 100->101 shares the curve record and 100->102 compares two byte-identical
    # forms (1 against 1): both dropped.  101->102 and 102->100 are kept;
    # 101->100 shares the curve and 102->101 compares form 4 with itself.
    cases.append((pairing, [(3, 1), (4, 3)]))
    failures = [(index, got, want) for index, (got, want) in enumerate(cases) if got != want]
    for index, got, want in failures:
        print(f"FAIL case {index}: {got!r} != {want!r}", file=sys.stderr)
    try:
        E = _decoder()
    except ImportError:
        E = None
    if E is not None:
        # The single-point spline evaluation must match the decoder's own
        # quintic at the knots (values) and at an interior point.
        us, dus, acc = (0.0, 1.0, 4.0), (0.5, 0.5, 2.0), (0.0, 0.0, 0.0)
        for parameter, want in ((0.0, 0.0), (2.0, 1.0), (5.0, 4.0)):
            got = quintic_value(E, knots, us, dus, acc, parameter)
            if abs(got - want) > 1e-12:
                failures.append(("quintic", parameter, got))
        if (E.PCURVE, E.SPLINE_PCURVE, E.ARC_PCURVE) != (PCURVE96, SPLINE_A0, ARC97):
            failures.append(("decoder", "p-curve class bytes moved"))
    if failures:
        return 1
    print(f"selftest ok: {len(cases)} cases")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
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
    if args.corpus_root is None:
        parser.error("--corpus-root is required to build the family")
    tables = aggregate(build(args.corpus_root, args.jobs))
    write(args.out_dir, tables)
    print(f"wrote {len(tables[0])} file rows to {args.out_dir}")
    return check(args.out_dir)


if __name__ == "__main__":
    raise SystemExit(main())
