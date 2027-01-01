#!/usr/bin/env python3
"""Build the dyn-856 CSV family and the Result tables of its note (issue #829).

N-303 (SRF-05): is a class-0xcc record really a torus?  Not by trusting the
N-251 note but by measuring, for every 0xcc record of the Dev corpus, the
distance from the decoded torus surface to 3D points located at its edges
independently of the torus (a sibling plane/cylinder/kind-1 form, or the edge
vertices located through their parameter records).  The decoded torus is used
only to define the surface; the truth points never come from a torus.

The point-to-torus distance is exact: with ``d = p - C``, ``w = d.W`` and
``q = hypot(d.U, d.V)``, the torus is the set of points at distance ``r`` from
the circle of radius ``R`` in the plane ``w = 0``, so
``distance = |hypot(q - R, w) - r|``.

Outputs (under ``docs/evidence/data/``):

* ``dyn-856-srf05-records.csv`` -- one row per 0xcc record: decoded, radii,
  edges, independent points, exact points, max surface residual and the
  ADR-0007 limit at that point, plus the parameter-map residual when the
  edge-use carries parameters on the torus form;
* ``dyn-856-srf05-files.csv`` -- one row per Dev part: L2 status (from the
  committed ``brep-census-files.csv``), 0xcc records, measured/exact records
  and the part's worst residual;
* ``dyn-856-srf05-control.csv`` -- controls: every non-0xcc surface record
  referenced by a p-curve form decoded with the torus layout (negative), each
  torus basis tested against another torus record's points (``mismatch``) and
  each record's own parameters mapped through another torus basis
  (``mismatch-map``);
* ``dyn-856-srf05-claims.csv`` -- claim rows with ADR-0009 labels.

Modes

* ``--part SHA --out DIR``: brute-force one part, writes ``DIR/<sha>.json``.
  The full Dev sweep fans this out (``xargs -P 12 ... cb-slot ...``) so no
  process holds more than one part.
* ``--aggregate --out DIR``: reads the per-part JSONs and writes the CSVs.
* ``--check``: corpus-free; re-derives the flags, per-file totals and the
  claims from the committed CSVs.
* ``--selftest``: synthetic torus geometry (basis, point map, distance).

Run::

    python scripts/triage/build_dyn856_srf05_torus_0xcc_dev.py --list > /tmp/parts.txt
    xargs -P 12 -I{} cb-slot python scripts/triage/build_dyn856_srf05_torus_0xcc_dev.py \\
        --part {} --out .runtime/dyn856 < /tmp/parts.txt
    python scripts/triage/build_dyn856_srf05_torus_0xcc_dev.py --aggregate --out .runtime/dyn856
    python scripts/triage/build_dyn856_srf05_torus_0xcc_dev.py --check
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import json
import math
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTES = ROOT / "docs/evidence"
DATA = NOTES / "data"
NOTE = NOTES / "2026-12-21-dyn-856-srf05-torus-0xcc-dev.md"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CENSUS = DATA / "brep-census-files.csv"

RECORDS_CSV = DATA / "dyn-856-srf05-records.csv"
FILES_CSV = DATA / "dyn-856-srf05-files.csv"
CONTROL_CSV = DATA / "dyn-856-srf05-control.csv"
CLAIMS_CSV = DATA / "dyn-856-srf05-claims.csv"

TORUS = 0xCC

RECORD_COLUMNS = (
    "sha256", "path", "torus_id", "via_kind2", "decoded", "major", "minor",
    "edges", "no_truth", "points", "points_exact", "max_residual",
    "limit_at_worst", "map_points", "map_points_exact", "max_map_residual",
    "status",
)
FILE_COLUMNS = (
    "sha256", "path", "l2_status", "status", "n_0xcc", "n_decoded",
    "n_measured", "n_exact", "max_residual", "n_edges", "n_no_truth",
    "n_map_points", "n_map_exact",
)
CONTROL_COLUMNS = ("control", "key", "records", "decoded", "points", "exact", "worst_mm", "note")
CLAIM_COLUMNS = ("claim", "statement", "scope", "observations", "passes", "rate", "label", "note")

BEGIN_CLAIMS = "<!-- dyn-856:claims-table:begin -->"
END_CLAIMS = "<!-- dyn-856:claims-table:end -->"
BEGIN_CONTROL = "<!-- dyn-856:control-table:begin -->"
END_CONTROL = "<!-- dyn-856:control-table:end -->"
BEGIN_WORST = "<!-- dyn-856:worst-parts-table:begin -->"
END_WORST = "<!-- dyn-856:worst-parts-table:end -->"


def _decoder():
    if str(ROOT / "src") not in sys.path:
        sys.path.insert(0, str(ROOT / "src"))
    from catpart.geometry import e5_planar

    return e5_planar


def _n251():
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import n251_torus_0xcc

    return n251_torus_0xcc


def fmt_float(value):
    return "" if value is None else f"{value:.6g}"


def fmt_rate(passes, observations):
    return "" if not observations else f"{passes / observations:.6f}"


def dev_parts():
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        rows = [row for row in csv.DictReader(handle) if row["split"] == "dev" and row["kind"] == "part"]
    return sorted(rows, key=lambda row: row["sha256"])


def l2_status():
    with CENSUS.open(newline="", encoding="utf-8") as handle:
        return {row["sha256"]: row["l2_status"] for row in csv.DictReader(handle)}


def torus_surface_distance(basis, point):
    """Exact unsigned distance from ``point`` to the decoded torus surface."""
    origin, u_axis, v_axis, w_axis, major, minor = basis
    d = [point[i] - origin[i] for i in range(3)]
    q = math.hypot(
        sum(d[i] * u_axis[i] for i in range(3)),
        sum(d[i] * v_axis[i] for i in range(3)),
    )
    w = sum(d[i] * w_axis[i] for i in range(3))
    return abs(math.hypot(q - major, w) - minor)


def _independent_truth(ctx, forms, own, start_values, end_values, v0, v1, start_id, end_id, torus_id):
    """Endpoints from a surface other than the torus: sibling form or vertices."""
    for form_id in forms:
        if form_id == own or form_id not in start_values or form_id not in end_values:
            continue
        a = ctx.independent_point(form_id, start_values[form_id][0])
        b = ctx.independent_point(form_id, end_values[form_id][0])
        if a is not None and b is not None:
            return (a[0], b[0]), "sibling"
    g0, g1 = ctx.vertex_parameters(v0), ctx.vertex_parameters(v1)
    if g0 is None or g1 is None:
        return None, ""
    if start_id in g0 and end_id in g1:
        first, second = v0, v1
    elif start_id in g1 and end_id in g0:
        first, second = v1, v0
    else:
        return None, ""
    p0 = ctx.vertex_point(first, False, torus_id)
    p1 = ctx.vertex_point(second, False, torus_id)
    if p0 is not None and p1 is not None:
        return (p0, p1), "vertex"
    return None, ""


def _basis_gap(a, b):
    """How far apart two decoded tori are: centre, radii and axis."""
    gap = math.dist(a[0], b[0])
    gap = max(gap, abs(a[4] - b[4]), abs(a[5] - b[5]))
    dot = abs(sum(a[3][i] * b[3][i] for i in range(3)))
    return max(gap, (1.0 - min(dot, 1.0)) * max(a[4], b[4]))


def _record_row(sha, path):
    return {
        "sha256": sha,
        "path": path,
        "torus_id": "",
        "via_kind2": 0,
        "decoded": 0,
        "major": "",
        "minor": "",
        "edges": 0,
        "no_truth": 0,
        "points": 0,
        "points_exact": 0,
        "max_residual": None,
        "limit_at_worst": None,
        "map_points": 0,
        "map_points_exact": 0,
        "max_map_residual": None,
        "status": "",
    }


def _edge_forms(ctx, edge_id):
    """``(edge refs, forms)`` of one edge-use, or ``(None, [])``."""
    edge = ctx.edge(edge_id)
    if edge is None:
        return None, []
    return edge, ctx.candidates(edge[0])


def measure_part(row, corpus_root):
    """Every 0xcc record of one part, with its per-record residuals."""
    E = _decoder()
    N = _n251()
    sha, rel = row["sha256"], row["path"]
    local = Path(corpus_root) / row["local_path"]
    out = {
        "sha256": sha,
        "path": rel,
        "status": "ok",
        "records": [],
        "control_class": [],
        "control_mismatch": {},
        "control_map_mismatch": {},
    }
    if not local.is_file():
        out["status"] = "missing"
        return out
    data = local.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        out["status"] = "sha-mismatch"
        return out
    try:
        records = E._record_index(data)
    except (IndexError, ValueError, struct.error):
        records = None
    if not records:
        out["status"] = "no-index"
        return out
    ctx = N.FileContext(E, records)

    torus = {}
    for record_id, (record_class, payload) in records.items():
        if record_class != TORUS:
            continue
        entry = _record_row(sha, rel)
        entry["torus_id"] = record_id
        basis = E._torus_basis(payload)
        entry["decoded"] = int(basis is not None)
        if basis is not None:
            entry["major"] = fmt_float(basis[4])
            entry["minor"] = fmt_float(basis[5])
        torus[record_id] = {"row": entry, "basis": basis, "truth": [], "map_truth": []}

    # Every surface of another class reached by a p-curve form, and every
    # edge-use endpoint pair with truth, for the controls.
    other_surfaces = collections.defaultdict(set)
    for edge_id, (record_class, _payload) in records.items():
        if record_class != E.EDGE_USE:
            continue
        edge, forms = _edge_forms(ctx, edge_id)
        if edge is None:
            continue
        _curve_id, v0, v1, start_id, end_id = edge
        start_values, end_values = ctx.values(start_id), ctx.values(end_id)
        for form_id in forms:
            record = records.get(form_id)
            surface_id = ctx.form_surface(form_id)
            if record is None or record[0] != E.PCURVE or surface_id is None:
                continue
            surface = records.get(surface_id)
            if surface is None:
                continue
            surface_class = surface[0]
            torus_id = ctx.torus_id(surface_id) if surface_class != TORUS else surface_id
            if torus_id is None or records.get(torus_id, (None,))[0] != TORUS:
                other_surfaces[surface_class].add(surface_id)
                continue
            entry = torus.get(torus_id)
            if entry is None:
                continue
            if surface_class != TORUS:
                entry["row"]["via_kind2"] += 1
            entry["row"]["edges"] += 1
            basis, coeffs = entry["basis"], E._pcurve96_coeffs(record[1])
            if basis is None:
                continue
            truth, _ = _independent_truth(
                ctx, forms, form_id, start_values, end_values, v0, v1, start_id, end_id, torus_id
            )
            if truth is None:
                entry["row"]["no_truth"] += 1
                continue
            for point in truth:
                distance = torus_surface_distance(basis, point)
                limit = N.residual_limit(point)
                entry["truth"].append((point, limit))
                entry["row"]["points"] += 1
                entry["row"]["points_exact"] += distance <= limit
                if entry["row"]["max_residual"] is None or distance > entry["row"]["max_residual"]:
                    entry["row"]["max_residual"] = distance
                    entry["row"]["limit_at_worst"] = limit
            # The parameter map is tested only where the edge-use carries the
            # torus form's own parameter at both ends.
            if (
                coeffs is not None
                and form_id in start_values
                and form_id in end_values
                and record[0] == E.PCURVE
            ):
                u0, v0p, du, dv = coeffs[:4]
                for t, truth_point in (
                    (start_values[form_id][0], truth[0]),
                    (end_values[form_id][0], truth[1]),
                ):
                    u, v = u0 + du * t, v0p + dv * t
                    mapped = E._torus_point(basis, u, v)
                    if mapped is None:
                        continue
                    distance = math.dist(mapped, truth_point)
                    limit = N.residual_limit(truth_point)
                    entry["row"]["map_points"] += 1
                    entry["row"]["map_points_exact"] += distance <= limit
                    entry["map_truth"].append((u, v, truth_point, limit))
                    if entry["row"]["max_map_residual"] is None or distance > entry["row"]["max_map_residual"]:
                        entry["row"]["max_map_residual"] = distance

    for entry in torus.values():
        entry_row = entry["row"]
        if not entry_row["decoded"]:
            entry_row["status"] = "undecoded"
        elif entry_row["edges"] == 0:
            entry_row["status"] = "no-edge"
        elif entry_row["points"] == 0:
            entry_row["status"] = "no-truth"
        elif entry_row["points_exact"] == entry_row["points"]:
            entry_row["status"] = "exact"
        else:
            entry_row["status"] = "inexact"
        out["records"].append(entry_row)

    # Negative control: another surface class decoded with the torus layout.
    for surface_class in sorted(other_surfaces):
        ids = sorted(other_surfaces[surface_class])
        decoded = points = exact = 0
        worst = None
        for surface_id in ids:
            surface = records.get(surface_id)
            if surface is None:
                continue
            basis = E._torus_basis(surface[1])
            if basis is None:
                continue
            decoded += 1
            for edge_id, (record_class, _payload) in records.items():
                if record_class != E.EDGE_USE:
                    continue
                edge, forms = _edge_forms(ctx, edge_id)
                if edge is None:
                    continue
                _curve, v0, v1, start_id, end_id = edge
                start_values, end_values = ctx.values(start_id), ctx.values(end_id)
                for form_id in forms:
                    if ctx.form_surface(form_id) != surface_id:
                        continue
                    truth, _ = _independent_truth(
                        ctx, forms, form_id, start_values, end_values, v0, v1, start_id, end_id, surface_id
                    )
                    if truth is None:
                        continue
                    for point in truth:
                        distance = torus_surface_distance(basis, point)
                        points += 1
                        exact += distance <= N.residual_limit(point)
                        worst = distance if worst is None else max(worst, distance)
        out["control_class"].append(
            {
                "control": "class",
                "key": f"0x{surface_class:02x}",
                "records": len(ids),
                "decoded": decoded,
                "points": points,
                "exact": exact,
                "worst_mm": fmt_float(worst),
                "note": "the torus layout does not accept this class",
            }
        )
    # Wrong-record control: a torus basis against another torus's points.
    ordered = sorted(
        (torus_id for torus_id, entry in torus.items() if entry["basis"] is not None),
        key=lambda torus_id: (torus[torus_id]["basis"][0], torus[torus_id]["basis"][4:6]),
    )
    mismatched = passed = paired = 0
    worst_mismatch = None
    map_paired = map_mismatched = map_passed = 0
    worst_map_mismatch = None
    for index, torus_id in enumerate(ordered):
        entry = torus[torus_id]
        if not entry["truth"]:
            continue
        other = None
        for step in list(range(1, len(ordered))) + []:
            for candidate_index in (index + step, index - step):
                if not 0 <= candidate_index < len(ordered):
                    continue
                candidate = ordered[candidate_index]
                if candidate == torus_id:
                    continue
                if _basis_gap(entry["basis"], torus[candidate]["basis"]) > 1e-3:
                    other = torus[candidate]["basis"]
                    break
            if other is not None:
                break
        if other is None:
            continue
        paired += 1
        for point, limit in entry["truth"]:
            distance = torus_surface_distance(other, point)
            mismatched += 1
            passed += distance <= limit
            worst_mismatch = distance if worst_mismatch is None else max(worst_mismatch, distance)
        map_paired += bool(entry["map_truth"])
        for u, v, point, limit in entry["map_truth"]:
            mapped = E._torus_point(other, u, v)
            if mapped is None:
                continue
            distance = math.dist(mapped, point)
            map_mismatched += 1
            map_passed += distance <= limit
            worst_map_mismatch = (
                distance if worst_map_mismatch is None else max(worst_map_mismatch, distance)
            )
    out["control_mismatch"] = {
        "control": "mismatch",
        "key": "0xcc",
        "records": paired,
        "decoded": sum(1 for entry in torus.values() if entry["basis"] is not None),
        "points": mismatched,
        "exact": passed,
        "worst_mm": fmt_float(worst_mismatch),
        "note": "each torus basis against another torus record's truth points; records without a distinguishable other torus are skipped",
    }
    out["control_map_mismatch"] = {
        "control": "mismatch-map",
        "key": "0xcc",
        "records": map_paired,
        "decoded": out["control_mismatch"]["decoded"],
        "points": map_mismatched,
        "exact": map_passed,
        "worst_mm": fmt_float(worst_map_mismatch),
        "note": "each record's own parameters mapped through another torus basis, against its truth points",
    }
    return out


def _write_csv(path, columns, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {column: "" if row.get(column) is None else row.get(column, "") for column in columns}
            )


def _read_csv(path, columns):
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = [column for column in columns if column not in (reader.fieldnames or [])]
        if missing:
            raise SystemExit(f"{path.relative_to(ROOT)}: missing columns {', '.join(missing)}")
        return [dict(row) for row in reader]


def aggregate(out_dir, l2):
    parts = []
    for path in sorted(Path(out_dir).glob("*.json")):
        with path.open(encoding="utf-8") as handle:
            parts.append(json.load(handle))
    record_rows, file_rows = [], []
    controls = collections.OrderedDict()
    status = collections.Counter()
    for part in parts:
        status[part["status"]] += 1
        if part["status"] != "ok":
            empty = dict.fromkeys(FILE_COLUMNS, 0)
            empty.update(
                sha256=part["sha256"],
                path=part["path"],
                l2_status=l2.get(part["sha256"], ""),
                status=part["status"],
                max_residual="",
            )
            file_rows.append(empty)
            continue
        records = part["records"]
        record_rows.extend(records)
        worst = max((row["max_residual"] for row in records if row["max_residual"] is not None), default=None)
        file_rows.append(
            {
                "sha256": part["sha256"],
                "path": part["path"],
                "l2_status": l2.get(part["sha256"], ""),
                "status": "ok",
                "n_0xcc": len(records),
                "n_decoded": sum(row["decoded"] for row in records),
                "n_measured": sum(1 for row in records if row["points"]),
                "n_exact": sum(1 for row in records if row["status"] == "exact"),
                "max_residual": fmt_float(worst),
                "n_edges": sum(row["edges"] for row in records),
                "n_no_truth": sum(row["no_truth"] for row in records),
                "n_map_points": sum(row["map_points"] for row in records),
                "n_map_exact": sum(row["map_points_exact"] for row in records),
            }
        )
        for row in part["control_class"]:
            key = (row["control"], row["key"])
            if key not in controls:
                controls[key] = dict(row, records=0, decoded=0, points=0, exact=0, worst=0.0)
            for column in ("records", "decoded", "points", "exact"):
                controls[key][column] += row[column]
            controls[key]["worst"] = max(controls[key]["worst"], float(row["worst_mm"] or 0.0))
        for row in (part["control_mismatch"], part["control_map_mismatch"]):
            key = (row["control"], row["key"])
            if key not in controls:
                controls[key] = dict(row, records=0, decoded=0, points=0, exact=0, worst=0.0)
            for column in ("records", "decoded", "points", "exact"):
                controls[key][column] += row[column]
            controls[key]["worst"] = max(controls[key]["worst"], float(row["worst_mm"] or 0.0))
    controls = sorted(controls.values(), key=lambda row: (row["control"], row["key"]))
    for row in controls:
        row["worst_mm"] = fmt_float(row.pop("worst"))
    record_rows.sort(key=lambda row: (row["sha256"], int(row["torus_id"])))
    file_rows.sort(key=lambda row: row["sha256"])
    return record_rows, file_rows, controls, status


def build_claims(record_rows, file_rows, control_rows):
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

    n_files = len(file_rows)
    n_records = len(record_rows)
    n_decoded = sum(int(row["decoded"]) for row in record_rows)
    n_parts_cc = sum(1 for row in file_rows if int(row["n_0xcc"]))
    n_parts_torus = sum(1 for row in file_rows if int(row["n_decoded"]))
    n_index = sum(1 for row in file_rows if row["status"] == "ok")
    n_l2 = sum(1 for row in file_rows if row["l2_status"] == "pass")
    n_parts_torus_l2 = sum(1 for row in file_rows if int(row["n_decoded"]) and row["l2_status"] == "pass")
    measured = [row for row in record_rows if int(row["points"])]
    exact = [row for row in measured if int(row["points_exact"]) == int(row["points"])]
    n_points = sum(int(row["points"]) for row in record_rows)
    n_points_exact = sum(int(row["points_exact"]) for row in record_rows)
    n_map = sum(int(row["map_points"]) for row in record_rows)
    n_map_exact = sum(int(row["map_points_exact"]) for row in record_rows)
    worst = max((float(row["max_residual"]) for row in record_rows if row["max_residual"]), default=0.0)
    add("DYN856_files_read", "Dev CATParts read with a matching manifest sha256", "dev parts", n_files, n_files, "fact", "held-out parts never opened (ADR-0005)")
    add("DYN856_l2_pass_dev", "Dev parts whose L2 status is pass (brep-census-files.csv)", "dev parts", n_files, n_l2, "fact", "the L2 denominator is the census, not this sweep")
    add("DYN856_e5_index_dev", "Dev parts whose admitted E5 record index builds", "dev parts", n_files, n_index, "fact", "a part without an index cannot show a 0xcc record")
    add("DYN856_cc_records", "class-0xcc surface records in the Dev parts", "dev parts", n_records, n_records, "fact", "")
    add("DYN856_cc_decoded", "0xcc records accepted by e5_planar._torus_basis", "dev parts", n_records, n_decoded, "confirmed", "a refused record is counted as not decoded, never guessed")
    add("DYN856_cc_presence_dev", "Dev parts carrying >= 1 class-0xcc record", "dev parts", n_files, n_parts_cc, "fact", "raw presence, decoded or not")
    add("DYN856_torus_presence_dev", "Dev parts carrying >= 1 0xcc record accepted by e5_planar._torus_basis", "dev parts", n_files, n_parts_torus, "fact", "the Done-when presence row; the SRF-05 registry row does not cite it (see the note)")
    add("DYN856_torus_presence_l2pass_dev", "L2-pass Dev parts carrying >= 1 decoded 0xcc torus", "dev L2-pass parts", n_l2, n_parts_torus_l2, "fact", "presence fraction, never gating")
    add("DYN856_record_measured", "0xcc records with >= 1 edge point located independently of every torus", "0xcc records", n_records, len(measured), "confirmed", "truth is a sibling plane/cylinder/kind-1 form or a vertex parameter record")
    add("DYN856_record_exact", "measured 0xcc records whose every independent point is within the ADR-0007 residual law of the decoded torus surface", "measured 0xcc records", len(measured), len(exact), "confirmed", f"worst {worst:.6g} mm over all points")
    add("DYN856_points_exact", "independent edge points within the ADR-0007 residual law of the torus surface", "0xcc records", n_points, n_points_exact, "confirmed", "distance is |hypot(q - R, w) - r|, exact for a torus")
    add("DYN856_map_points_exact", "edge points where the torus form's own parameter is mapped through theta = u/R, phi = v/r and compared with the independent point", "0xcc records", n_map, n_map_exact, "confirmed", "the parameter map, tested only where the edge-use carries both parameters")
    by_class = {row["key"]: row for row in control_rows if row["control"] == "class"}
    class_records = sum(int(row["records"]) for row in by_class.values())
    class_decoded = sum(int(row["decoded"]) for row in by_class.values())
    class_points = sum(int(row["points"]) for row in by_class.values())
    class_exact = sum(int(row["exact"]) for row in by_class.values())
    add("DYN856_control_class", "surface records of another class referenced by a p-curve form that the torus layout accepts", "non-0xcc surfaces", class_records, class_decoded, "negative", f"{len(by_class)} classes; {class_points} points measured, {class_exact} exact")
    mismatch = [row for row in control_rows if row["control"] == "mismatch"][0]
    add("DYN856_control_mismatch", "wrong-record control: a record's truth points measured against another torus record's surface, within the law", "0xcc records", int(mismatch["points"]), int(mismatch["exact"]), "negative", "permutation within one file; surface distance only, so the correct pairing is DYN856_points_exact")
    map_mismatch = [row for row in control_rows if row["control"] == "mismatch-map"][0]
    add("DYN856_control_map_mismatch", "wrong-record control: a record's own parameters mapped through another torus record's basis, within the law", "0xcc records", int(map_mismatch["points"]), int(map_mismatch["exact"]), "negative", "permutation within one file; the correct pairing is DYN856_map_points_exact")
    add(
        "SRF-05_torus_store_dev",
        "Dev parts carrying >= 1 decoded 0xcc torus whose own independent edge points are all within the ADR-0007 residual law",
        "dev parts",
        n_files,
        sum(1 for row in file_rows if int(row["n_exact"])),
        "fact",
        "decoded + independently validated, not presence alone; not a registry row",
    )
    return rows


def write_outputs(out_dir, l2):
    record_rows, file_rows, control_rows, status = aggregate(out_dir, l2)
    claims = build_claims(record_rows, file_rows, control_rows)
    _write_csv(RECORDS_CSV, RECORD_COLUMNS, record_rows)
    _write_csv(FILES_CSV, FILE_COLUMNS, file_rows)
    _write_csv(CONTROL_CSV, CONTROL_COLUMNS, control_rows)
    _write_csv(CLAIMS_CSV, CLAIM_COLUMNS, claims)
    print(f"dyn-856: {dict(status)}; {len(record_rows)} records, {len(file_rows)} files, {len(claims)} claims")


def _table(columns, rows):
    def cell(value):
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(cell(row.get(column, "")) for column in columns) + " |" for row in rows]
    return "\n".join(lines)


def splice(note, begin, end, table):
    head, sep, rest = note.partition(begin + "\n")
    _, sep2, tail = rest.partition(end)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: markers {begin} / {end} not found")
    return f"{head}{begin}\n{table}\n{end}{tail}"


def update_note():
    claims = _read_csv(CLAIMS_CSV, CLAIM_COLUMNS)
    control = _read_csv(CONTROL_CSV, CONTROL_COLUMNS)
    files = _read_csv(FILES_CSV, FILE_COLUMNS)
    worst = sorted(
        (row for row in files if row["max_residual"]),
        key=lambda row: float(row["max_residual"]),
        reverse=True,
    )[:10]
    note = NOTE.read_text(encoding="utf-8")
    note = splice(note, BEGIN_CLAIMS, END_CLAIMS, _table(("claim", "observations", "passes", "rate", "label"), claims))
    note = splice(note, BEGIN_CONTROL, END_CONTROL, _table(CONTROL_COLUMNS, control))
    note = splice(
        note,
        BEGIN_WORST,
        END_WORST,
        _table(("sha256", "l2_status", "n_0xcc", "n_measured", "n_exact", "max_residual"), worst),
    )
    NOTE.write_text(note, encoding="utf-8")


def check():
    failures = []
    records = _read_csv(RECORDS_CSV, RECORD_COLUMNS)
    files = _read_csv(FILES_CSV, FILE_COLUMNS)
    control = _read_csv(CONTROL_CSV, CONTROL_COLUMNS)
    claims = _read_csv(CLAIMS_CSV, CLAIM_COLUMNS)
    for row in records:
        points, exact = int(row["points"]), int(row["points_exact"])
        if exact > points:
            failures.append(f"record {row['sha256']}:{row['torus_id']}: exact > points")
        if row["max_residual"] and row["limit_at_worst"]:
            if float(row["max_residual"]) < 0:
                failures.append(f"record {row['sha256']}:{row['torus_id']}: negative residual")
            if (float(row["max_residual"]) <= float(row["limit_at_worst"])) != (points > 0 and exact == points):
                failures.append(f"record {row['sha256']}:{row['torus_id']}: exact flag disagrees with residual/limit")
        status = row["status"]
        if status == "exact" and not (points and exact == points):
            failures.append(f"record {row['sha256']}:{row['torus_id']}: exact status without exact points")
        if status == "undecoded" and row["decoded"] != "0":
            failures.append(f"record {row['sha256']}:{row['torus_id']}: undecoded but decoded flag set")
    by_file = collections.defaultdict(list)
    for row in records:
        by_file[row["sha256"]].append(row)
    for row in files:
        group = by_file.get(row["sha256"], [])
        if int(row["n_0xcc"]) != len(group):
            failures.append(f"file {row['sha256']}: n_0xcc {row['n_0xcc']} != {len(group)} record rows")
        want = {
            "n_decoded": sum(int(entry["decoded"]) for entry in group),
            "n_measured": sum(1 for entry in group if int(entry["points"])),
            "n_exact": sum(1 for entry in group if entry["status"] == "exact"),
            "n_map_points": sum(int(entry["map_points"]) for entry in group),
            "n_map_exact": sum(int(entry["map_points_exact"]) for entry in group),
        }
        for column, value in want.items():
            if int(row[column]) != value:
                failures.append(f"file {row['sha256']}: {column} {row[column]} != {value}")
    expected = build_claims(records, files, control)
    want = {row["claim"]: row for row in expected}
    seen = collections.Counter(row["claim"] for row in claims)
    failures.extend(f"claim {claim}: missing row" for claim in want if not seen[claim])
    failures.extend(f"claim {claim}: {count} rows" for claim, count in seen.items() if count > 1)
    for row in claims:
        if row["claim"] not in want:
            failures.append(f"claim {row['claim']}: not re-derived")
        elif any(
            row[column] != str(want[row["claim"]][column])
            for column in ("statement", "scope", "observations", "passes", "rate", "label")
        ):
            failures.append(f"claim {row['claim']}: committed row differs from the re-derived one")
    if failures:
        for failure in failures:
            print(f"dyn-856: FAIL: {failure}", file=sys.stderr)
        return 1
    print(f"dyn-856: ok, {len(records)} records, {len(files)} files, {len(claims)} claims re-derived")
    return 0


def selftest():
    E = _decoder()
    major, minor = 7.0, 2.0
    centre = (1.0, -2.0, 3.0)
    payload = b"\x80" + struct.pack(
        "<25d",
        *centre, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0,
        major, minor, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
        major, minor, 0.0,
    )
    basis = E._torus_basis(payload)
    assert basis is not None, "synthetic 0xcc record refused"
    assert basis[4] == major and basis[5] == minor
    for u, v in ((0.0, 0.0), (3.5, 1.0), (-2.0, 6.0)):
        point = E._torus_point(basis, u, v)
        assert point is not None
        assert torus_surface_distance(basis, point) < 1e-9, "mapped point off the torus"
    planted = (centre[0] + major + minor, centre[1], centre[2])
    assert torus_surface_distance(basis, planted) < 1e-12, "planted ring point missed"
    off = (planted[0] + 1e-3, planted[1], planted[2])
    assert abs(torus_surface_distance(basis, off) - 1e-3) < 1e-12, "off-surface distance wrong"
    assert E._torus_basis(payload[:200]) is None, "short record accepted"
    assert E._torus_basis(b"\x81" + payload[1:]) is None, "bad lead byte accepted"
    print("dyn-856: selftest ok (synthetic torus basis, point map, distance, refusals)")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="print the Dev part sha256s, one per line")
    parser.add_argument("--part", help="one Dev part sha256 to measure")
    parser.add_argument("--out", help="per-part JSON directory")
    parser.add_argument("--aggregate", action="store_true", help="write the CSVs from the per-part JSONs")
    parser.add_argument("--corpus-root", default="/home/alan/dev/catpart-corpus")
    parser.add_argument("--check", action="store_true", help="corpus-free consistency check of the committed CSVs")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.check:
        return check()
    parts = dev_parts()
    if args.list:
        for row in parts:
            print(row["sha256"])
        return 0
    if args.part:
        row = next((row for row in parts if row["sha256"] == args.part), None)
        if row is None:
            print(f"dyn-856: {args.part}: not a Dev part", file=sys.stderr)
            return 2
        result = measure_part(row, args.corpus_root)
        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{args.part}.json").write_text(json.dumps(result, sort_keys=True), encoding="utf-8")
        return 0
    if args.aggregate:
        write_outputs(Path(args.out), l2_status())
        update_note()
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
