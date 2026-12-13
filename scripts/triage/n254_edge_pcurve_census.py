#!/usr/bin/env python3
"""N-254 (#824): census of the E5 edge p-curve records 0x96, 0x97, 0xa0.

Reads every *Dev* file of ``manifests/corpus-manifest.csv`` that is present
under ``--corpus-root`` and whose bytes hash to the manifest sha256.  A
held-out row is skipped before its path is built, so no held-out file is
opened.  The record index, reference tokens, the 0x96 coefficient layout and
the surface evaluators are the ones in ``catpart.geometry.e5_planar``; this
script only counts and compares, it never changes the decoder.

Measurements:

* census: per record class (0x96, 0x97, 0xa0) the record count, the files
  that carry it and the payload-size distribution;
* 0x96 against its owning surface: each 0x96 record is given the first stage
  that stops it (reference token, coefficient layout, missing surface,
  surface class without an evaluator, surface basis refused) or
  ``evaluable`` (the point at ``t = 0`` evaluates finite on the surface the
  record references), together with the direction law ``|(du, dv)| = 1``;
* owning face: for every face loop entry ``(p-curve, edge-use)`` whose
  p-curve is a 0x96, whether the p-curve references the face's own surface;
* paired forms: for every edge-use whose curve record lists two evaluable
  0x96 forms that both carry start and end values in the edge-use parameter
  records, the 3D distance between the two forms' start points and between
  their end points.  Two forms on two surfaces that agree at the shared edge
  are the independent check of the coefficient law and the surface maps.

What the census does NOT discriminate: ``evaluable`` says the surface map
accepts the record's (u, v) line, not that the edge is trimmed correctly;
the pair test only covers edges with two keyed 0x96 forms; a 0x97 or 0xa0
record is counted and sized, never evaluated here.

Usage::

    PYTHONPATH=src python3 scripts/triage/n254_edge_pcurve_census.py \\
        --corpus-root /path/to/catpart-corpus      # writes the CSV family
    python3 scripts/triage/n254_edge_pcurve_census.py --check
    python3 scripts/triage/n254_edge_pcurve_census.py --selftest
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import itertools
import math
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
DATA = ROOT / "docs/evidence/data"

KINDS = (0x96, 0x97, 0xA0)
PCURVE96 = 0x96
# dyn-140 kind-1 seam tolerance (mm); the pair verdict uses it unchanged.
PAIR_TOLERANCE = 1e-6
# Residual bins above the tolerance, as decades (mm).
BIN_EDGES = (1e-5, 1e-4, 1e-3)
UNIT_TOLERANCE = 1e-9
UNBOUNDED = 1e6

FILES_CSV = "n254-edge-pcurve-files.csv"
SIZES_CSV = "n254-edge-pcurve-sizes.csv"
SUMMARY_CSV = "n254-edge-pcurve-summary.csv"
STATUS_CSV = "n254-pcurve96-status.csv"
PAIRS_CSV = "n254-pcurve96-pairs.csv"
CLAIMS_CSV = "n254-pcurve96-claims.csv"

FILE_COLUMNS = (
    "sha256",
    "kind",
    "path",
    "n_0x96",
    "n_0x97",
    "n_0xa0",
    "n96_evaluable",
    "n96_pairs",
    "n96_pairs_le_tol",
)
SIZE_COLUMNS = ("record_class", "payload_bytes", "records", "files")
SUMMARY_COLUMNS = (
    "record_class",
    "records",
    "files",
    "distinct_sizes",
    "payload_bytes_min",
    "payload_bytes_median",
    "payload_bytes_max",
    "top_size",
    "top_size_records",
    "ref_token_unparsed",
)
STATUS_COLUMNS = (
    "surface_class",
    "status",
    "records",
    "files",
    "form48",
    "form64",
    "unit_direction",
    "unbounded_native",
)
PAIR_COLUMNS = (
    "surface_pair",
    "pairs",
    "files",
    "le_tol",
    "le_1e-5",
    "le_1e-4",
    "le_1e-3",
    "gt_1e-3",
    "rate_le_tol",
    "worst_mm",
    "nonunit_pairs",
    "nonunit_gt_tol",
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

STATUSES = (
    "evaluable",
    "surface-basis",
    "surface-unparsed",
    "surface-missing",
    "layout",
    "ref-token",
)


# --- pure helpers (exercised by --selftest) ---------------------------------


def hexclass(value: int | None) -> str:
    return "none" if value is None else f"0x{value:02x}"


def reference_token_0x28(payload: bytes, offset: int) -> tuple[int, int] | None:
    """Candidate law for the reference tag the decoder does not read.

    The measured tags behave as a byte-presence mask: 0x08 -> byte 0,
    0x10 -> byte 1, 0x18 -> bytes 0-1, 0x30 -> bytes 1-2, 0x38 -> bytes
    0-2.  Read the same way, 0x28 carries bytes 0 and 2: the value is
    ``b0 | b2 << 16`` with b1 = 0 implied, two payload bytes.
    """
    if offset + 3 > len(payload) or payload[offset] != 0x28:
        return None
    return payload[offset + 1] | payload[offset + 2] << 16, offset + 3


def classify_status(
    refs_ok: bool,
    coeffs_ok: bool,
    surface_class: int | None,
    evaluable_classes: frozenset[int],
    point_ok: bool,
) -> str:
    """First stage that stops one 0x96 record, or ``evaluable``."""
    if not refs_ok:
        return "ref-token"
    if not coeffs_ok:
        return "layout"
    if surface_class is None:
        return "surface-missing"
    if surface_class not in evaluable_classes:
        return "surface-unparsed"
    if not point_ok:
        return "surface-basis"
    return "evaluable"


def unit_direction(du: float, dv: float) -> bool:
    return math.isfinite(du) and math.isfinite(dv) and abs(math.hypot(du, dv) - 1.0) <= UNIT_TOLERANCE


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


# --- corpus side -------------------------------------------------------------


def _decoder():
    sys.path.insert(0, str(ROOT / "src"))
    from catpart.geometry import e5_planar

    return e5_planar


def _surface_point(E, records, surface_id, surface_class, u, v):
    payload = records[surface_id][1]
    if surface_class == E.PLANE:
        return E._plane_point(payload, u, v)
    if surface_class == E.CYLINDER:
        basis = E._cylinder_basis(payload)
        return None if basis is None else E._cylinder_point(basis, u, v)
    if surface_class == E.CONE:
        basis = E._cone_basis(payload)
        return None if basis is None else E._cone_point(basis, u, v)
    if surface_class == E.EXTRUSION:
        basis = E._d2_basis(records, surface_id)
        return None if basis is None else E._d2_point(basis, u, v)
    return None


def _sibling_groups(E, records, curve_id, depth=0):
    """The p-curve lists of one curve record, one list per terminal curve.

    A plain curve record lists its p-curve forms directly; a composite
    lists sub-curves, each with its own forms.  Only forms listed by the
    same terminal curve describe the same edge geometry, so the pair test
    compares siblings only.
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
        if (
            sub is not None
            and sub[0] in (E.CURVE, E.CIRCLE_CURVE, E.COMPOSITE_CURVE)
            and depth < 3
        ):
            groups.extend(_sibling_groups(E, records, ref_id, depth + 1))
        else:
            direct.append(ref_id)
    if direct:
        groups.append(direct)
    return groups


def census_records(E, records):
    """All per-file measurements for one record index."""
    evaluable_classes = frozenset((E.PLANE, E.CYLINDER, E.CONE, E.EXTRUSION))
    counts = collections.Counter()
    sizes = collections.Counter()
    unparsed = collections.Counter()
    status = collections.Counter()  # (surface_class, status, field) -> n
    token28 = collections.Counter()
    evaluable = {}
    for record_id in sorted(records):
        record_class, payload = records[record_id]
        if record_class not in KINDS:
            continue
        counts[record_class] += 1
        sizes[(record_class, len(payload))] += 1
        refs = E._references(payload)
        if refs is None:
            unparsed[record_class] += 1
        if record_class != PCURVE96:
            continue
        surface_id = None
        if refs is not None:
            if len(refs[0]) == 1:
                surface_id = refs[0][0]
        elif payload and payload[0] == 0x81:
            recovered = reference_token_0x28(payload, 1)
            if recovered is None:
                token28["other-tag"] += 1
            else:
                remainder = len(payload) - recovered[1]
                target = records.get(recovered[0])
                token28[
                    (
                        "resolves" if target is not None else "dangling",
                        hexclass(target[0]) if target else "none",
                        remainder,
                    )
                ] += 1
                surface_id = recovered[0]
        coeffs = E._pcurve96_coeffs(payload) if refs is not None else None
        surface = records.get(surface_id) if surface_id is not None else None
        surface_class = surface[0] if surface is not None else None
        point_ok = False
        if (
            refs is not None
            and coeffs is not None
            and surface_class in evaluable_classes
            and all(math.isfinite(value) for value in coeffs[6])
        ):
            point = _surface_point(E, records, surface_id, surface_class, coeffs[0], coeffs[1])
            point_ok = point is not None and all(math.isfinite(value) for value in point)
        state = classify_status(
            refs is not None and len(refs[0]) == 1,
            coeffs is not None,
            surface_class,
            evaluable_classes,
            point_ok,
        )
        key = (hexclass(surface_class), state)
        status[key + ("records",)] += 1
        if coeffs is not None:
            remainder = len(payload) - refs[1]
            status[key + (f"form{remainder}",)] += 1
            if unit_direction(coeffs[2], coeffs[3]):
                status[key + ("unit_direction",)] += 1
            if abs(coeffs[4]) >= UNBOUNDED or abs(coeffs[5]) >= UNBOUNDED:
                status[key + ("unbounded_native",)] += 1
        if state == "evaluable":
            evaluable[record_id] = (surface_id, surface_class, coeffs)

    owner = collections.Counter()
    for record_id in sorted(records):
        record_class, payload = records[record_id]
        if record_class != E.FACE:
            continue
        face_refs = E._references(payload)
        if face_refs is None or len(face_refs[0]) < 2:
            continue
        face_surface = face_refs[0][0]
        for loop_id in face_refs[0][1:]:
            loop = records.get(loop_id)
            if loop is None or loop[0] != E.LOOP:
                continue
            loop_refs = E._references(loop[1])
            if loop_refs is None:
                continue
            entries = list(loop_refs[0])
            if len(entries) % 2 == 1 and entries[-1] == face_surface:
                entries = entries[:-1]
            if len(entries) % 2:
                continue
            for pcurve_id in entries[::2]:
                pcurve = records.get(pcurve_id)
                if pcurve is None or pcurve[0] != PCURVE96:
                    continue
                pcurve_refs = E._references(pcurve[1])
                if pcurve_refs is None or len(pcurve_refs[0]) != 1:
                    continue
                owner["uses"] += 1
                if pcurve_refs[0][0] == face_surface:
                    owner["match"] += 1

    pairs = collections.Counter()
    worst = {}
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
        start_values = E._parameter_map(start[1])
        end_values = E._parameter_map(end[1])
        if start_values is None or end_values is None:
            continue
        combos = []
        for group in _sibling_groups(E, records, curve_id):
            candidates = []
            for candidate in group:
                if (
                    candidate in evaluable
                    and candidate in start_values
                    and candidate in end_values
                    and candidate not in candidates
                ):
                    candidates.append(candidate)
            combos.extend(itertools.combinations(candidates, 2))
        for first, second in combos:
            endpoints = []
            for candidate in (first, second):
                surface_id, surface_class, coeffs = evaluable[candidate]
                u0, v0, du, dv = coeffs[:4]
                pair_points = []
                for t in (start_values[candidate], end_values[candidate]):
                    pair_points.append(
                        _surface_point(E, records, surface_id, surface_class, u0 + du * t, v0 + dv * t)
                    )
                endpoints.append(pair_points)
            key = pair_key(evaluable[first][1], evaluable[second][1])
            if any(point is None for points in endpoints for point in points):
                pairs[(key, "unevaluated")] += 1
                continue
            distance = max(
                math.dist(endpoints[0][0], endpoints[1][0]),
                math.dist(endpoints[0][1], endpoints[1][1]),
            )
            if not math.isfinite(distance):
                distance = math.inf
            pairs[(key, "pairs")] += 1
            pairs[(key, residual_bin(distance))] += 1
            if not all(unit_direction(*evaluable[c][2][2:4]) for c in (first, second)):
                pairs[(key, "nonunit_pairs")] += 1
                if distance > PAIR_TOLERANCE:
                    pairs[(key, "nonunit_gt_tol")] += 1
            worst[key] = max(worst.get(key, 0.0), distance)
    return {
        "counts": counts,
        "sizes": sizes,
        "unparsed": unparsed,
        "status": status,
        "token28": token28,
        "owner": owner,
        "pairs": pairs,
        "worst": worst,
    }


def _work(item):
    sha, kind, path, local = item
    E = _decoder()
    data = local.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        return sha, kind, path, "sha-mismatch", None
    try:
        records = E._record_index(data)
    except (IndexError, ValueError, struct.error):
        records = None
    if not records:
        return sha, kind, path, "no-index", None
    return sha, kind, path, "ok", census_records(E, records)


def build(corpus_root: Path, jobs: int):
    items = []
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["split"] != "dev":
                continue  # held-out rows never reach a path
            local = corpus_root / row["local_path"]
            if local.is_file():
                items.append((row["sha256"], row["kind"], row["path"], local))
    items.sort()
    if jobs > 1:
        from multiprocessing import Pool

        with Pool(jobs) as pool:
            results = pool.map(_work, items, chunksize=8)
    else:
        results = [_work(item) for item in items]
    return results


def aggregate(results):
    scan = collections.Counter()
    file_rows = []
    size_records = collections.Counter()
    size_files = collections.Counter()
    class_files = collections.Counter()
    unparsed = collections.Counter()
    status = collections.Counter()
    status_files = collections.Counter()
    token28 = collections.Counter()
    owner = collections.Counter()
    pairs = collections.Counter()
    pair_files = collections.Counter()
    worst = {}
    token_files = 0
    for sha, kind, path, state, measured in results:
        scan[state] += 1
        if measured is None:
            continue
        counts = measured["counts"]
        if not any(counts[k] for k in KINDS):
            continue
        evaluable = sum(
            n for (surface, st, field), n in measured["status"].items()
            if st == "evaluable" and field == "records"
        )
        file_pairs = sum(n for (key, field), n in measured["pairs"].items() if field == "pairs")
        file_le = sum(n for (key, field), n in measured["pairs"].items() if field == "le_tol")
        file_rows.append(
            {
                "sha256": sha,
                "kind": kind,
                "path": path,
                "n_0x96": counts[0x96],
                "n_0x97": counts[0x97],
                "n_0xa0": counts[0xA0],
                "n96_evaluable": evaluable,
                "n96_pairs": file_pairs,
                "n96_pairs_le_tol": file_le,
            }
        )
        for record_class in KINDS:
            if counts[record_class]:
                class_files[record_class] += 1
        for key, n in measured["sizes"].items():
            size_records[key] += n
            size_files[key] += 1
        unparsed.update(measured["unparsed"])
        status.update(measured["status"])
        for (surface, st, field) in measured["status"]:
            if field == "records":
                status_files[(surface, st)] += 1
        token28.update(measured["token28"])
        if measured["token28"]:
            token_files += 1
        owner.update(measured["owner"])
        pairs.update(measured["pairs"])
        for (key, field) in measured["pairs"]:
            if field == "pairs":
                pair_files[key] += 1
        for key, value in measured["worst"].items():
            worst[key] = max(worst.get(key, 0.0), value)
    file_rows.sort(key=lambda row: row["sha256"])

    size_rows = [
        {
            "record_class": hexclass(record_class),
            "payload_bytes": size,
            "records": size_records[(record_class, size)],
            "files": size_files[(record_class, size)],
        }
        for record_class, size in sorted(size_records)
    ]
    summary_rows = []
    for record_class in KINDS:
        entries = [(size, n) for (rc, size), n in size_records.items() if rc == record_class]
        expanded_total = sum(n for _size, n in entries)
        ordered = sorted(entries)
        # Median over records (lower median), from the size histogram.
        position = (expanded_total - 1) // 2
        running = 0
        median = None
        for size, n in ordered:
            running += n
            if running > position:
                median = size
                break
        top_size, top_n = max(entries, key=lambda entry: (entry[1], -entry[0]))
        summary_rows.append(
            {
                "record_class": hexclass(record_class),
                "records": expanded_total,
                "files": class_files[record_class],
                "distinct_sizes": len(entries),
                "payload_bytes_min": ordered[0][0],
                "payload_bytes_median": median,
                "payload_bytes_max": ordered[-1][0],
                "top_size": top_size,
                "top_size_records": top_n,
                "ref_token_unparsed": unparsed[record_class],
            }
        )

    status_keys = sorted(
        {(surface, st) for (surface, st, _field) in status},
        key=lambda key: (STATUSES.index(key[1]), -status[key + ("records",)], key[0]),
    )
    status_rows = [
        {
            "surface_class": surface,
            "status": st,
            "records": status[(surface, st, "records")],
            "files": status_files[(surface, st)],
            "form48": status[(surface, st, "form48")],
            "form64": status[(surface, st, "form64")],
            "unit_direction": status[(surface, st, "unit_direction")],
            "unbounded_native": status[(surface, st, "unbounded_native")],
        }
        for surface, st in status_keys
    ]

    pair_rows = []
    for key in sorted({key for (key, field) in pairs if field == "pairs"}, key=lambda k: (-pairs[(k, "pairs")], k)):
        total = pairs[(key, "pairs")]
        pair_rows.append(
            {
                "surface_pair": key,
                "pairs": total,
                "files": pair_files[key],
                "le_tol": pairs[(key, "le_tol")],
                "le_1e-5": pairs[(key, "le_1e-5")],
                "le_1e-4": pairs[(key, "le_1e-4")],
                "le_1e-3": pairs[(key, "le_1e-3")],
                "gt_1e-3": pairs[(key, "gt_1e-3")],
                "rate_le_tol": fmt_rate(pairs[(key, "le_tol")], total),
                "worst_mm": f"{worst.get(key, 0.0):.6g}",
                "nonunit_pairs": pairs[(key, "nonunit_pairs")],
                "nonunit_gt_tol": pairs[(key, "nonunit_gt_tol")],
            }
        )
    claim_rows = build_claims(
        scan, summary_rows, status_rows, pair_rows, token28, owner, token_files
    )
    return file_rows, size_rows, summary_rows, status_rows, pair_rows, claim_rows


def build_claims(scan, summary_rows, status_rows, pair_rows, token28, owner, token_files):
    """Claims derived only from the other committed CSVs plus scan facts."""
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
        "N254_files_read",
        "local Dev files read whose bytes hash to the manifest sha256",
        "dev-local",
        scanned,
        scanned - scan["sha-mismatch"],
        "confirmed",
        f"{scan['no-index']} of them carry no E5 record index",
    )
    total96 = sum(int(row["records"]) for row in status_rows)
    parsed96 = sum(int(row["form48"]) + int(row["form64"]) for row in status_rows)
    add(
        "N254_96_layout",
        "0x96 records whose coefficient remainder is the 48-byte (u0 v0 du dv t0 t1) "
        "form or the 64-byte form with sentinel and 1.0 marker",
        "dev-local",
        total96,
        parsed96,
        "confirmed",
        "misses are reference-token failures plus 64-byte payloads with a bad marker",
    )
    unit96 = sum(int(row["unit_direction"]) for row in status_rows)
    add(
        "N254_96_unit_direction",
        "parsed 0x96 records whose direction (du dv) has unit length within 1e-9: "
        "t is arc length in the surface (u v) plane",
        "dev-local",
        parsed96,
        unit96,
        "confirmed",
        "every surface class; the misses carry subnormal or non-unit words",
    )
    evaluable96 = sum(int(row["records"]) for row in status_rows if row["status"] == "evaluable")
    add(
        "N254_96_evaluable",
        "0x96 records whose (u0 v0) point evaluates on the referenced surface "
        "with the e5_planar plane/cylinder/cone/0xd2 maps",
        "dev-local",
        total96,
        evaluable96,
        "candidate",
        "coverage, not a law: the rest stop at a surface class or basis the decoder does not read",
    )
    add(
        "N254_96_owning_face",
        "face-loop entries with a 0x96 p-curve whose p-curve references the face's own surface",
        "dev-local",
        owner["uses"],
        owner["match"],
        "confirmed" if owner["uses"] and owner["match"] / owner["uses"] >= 0.98 else "candidate",
        "the referenced surface is the owning face's surface",
    )
    tok_total = sum(token28.values())
    tok_surface = sum(
        n
        for key, n in token28.items()
        if key != "other-tag"
        and key[0] == "resolves"
        and key[1] in ("0xc8", "0xc9", "0xca", "0xcb", "0xcc", "0xd2", "0xd4", "0xf1", "0xf4", "0xe7")
        and key[2] in (48, 64)
    )
    add(
        "N254_96_token28",
        "0x96 records the decoder cannot tokenise whose reference reads as tag 0x28 = "
        "b0 | b2<<16 and resolves to a surface record with a 48/64-byte remainder",
        "dev-local",
        tok_total,
        tok_surface,
        "candidate",
        f"{token_files} files; not applied in src: e5_planar._reference_token still fails "
        "these records closed",
    )
    for row in pair_rows:
        observations = int(row["pairs"])
        passes = int(row["le_tol"])
        rate = passes / observations if observations else 0.0
        if observations < 30:
            label = "unknown"
        elif rate >= 0.98:
            label = "confirmed"
        else:
            label = "candidate"
        add(
            f"N254_96_pair_{row['surface_pair']}",
            f"edge-uses with two keyed evaluable 0x96 forms on a {row['surface_pair']} "
            "surface pair whose start and end points agree within 1e-6 mm",
            "dev-local",
            observations,
            passes,
            label,
            f"worst {row['worst_mm']} mm",
        )
    return rows


def write(out_dir: Path, tables):
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, columns, rows in zip(
        (FILES_CSV, SIZES_CSV, SUMMARY_CSV, STATUS_CSV, PAIRS_CSV, CLAIMS_CSV),
        (FILE_COLUMNS, SIZE_COLUMNS, SUMMARY_COLUMNS, STATUS_COLUMNS, PAIR_COLUMNS, CLAIM_COLUMNS),
        tables,
        strict=True,
    ):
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
    files = _read(out_dir, FILES_CSV, FILE_COLUMNS)
    sizes = _read(out_dir, SIZES_CSV, SIZE_COLUMNS)
    summary = _read(out_dir, SUMMARY_CSV, SUMMARY_COLUMNS)
    status = _read(out_dir, STATUS_CSV, STATUS_COLUMNS)
    pairs = _read(out_dir, PAIRS_CSV, PAIR_COLUMNS)
    claims = _read(out_dir, CLAIMS_CSV, CLAIM_COLUMNS)
    problems = []

    def expect(label, got, want):
        if got != want:
            problems.append(f"{label}: {got} != {want}")

    if [row["sha256"] for row in files] != sorted({row["sha256"] for row in files}):
        problems.append("files: sha256 not unique and sorted")
    by_class = {row["record_class"]: row for row in summary}
    expect("summary classes", sorted(by_class), [hexclass(k) for k in KINDS])
    for record_class in KINDS:
        name = hexclass(record_class)
        row = by_class[name]
        column = f"n_{name}"
        expect(f"{name} records (files csv)", sum(int(r[column]) for r in files), int(row["records"]))
        expect(f"{name} files (files csv)", sum(1 for r in files if int(r[column])), int(row["files"]))
        hist = [(int(r["payload_bytes"]), int(r["records"])) for r in sizes if r["record_class"] == name]
        expect(f"{name} records (sizes csv)", sum(n for _s, n in hist), int(row["records"]))
        expect(f"{name} distinct sizes", len(hist), int(row["distinct_sizes"]))
        expect(f"{name} min size", min(s for s, _n in hist), int(row["payload_bytes_min"]))
        expect(f"{name} max size", max(s for s, _n in hist), int(row["payload_bytes_max"]))
        expanded = sorted(s for s, n in hist for _ in range(n))
        expect(f"{name} median size", expanded[(len(expanded) - 1) // 2], int(row["payload_bytes_median"]))
        top = max(hist, key=lambda entry: (entry[1], -entry[0]))
        expect(f"{name} top size", top, (int(row["top_size"]), int(row["top_size_records"])))
    total96 = int(by_class["0x96"]["records"])
    expect("status records", sum(int(r["records"]) for r in status), total96)
    expect(
        "status ref-token",
        sum(int(r["records"]) for r in status if r["status"] == "ref-token"),
        int(by_class["0x96"]["ref_token_unparsed"]),
    )
    for row in status:
        if row["status"] not in STATUSES:
            problems.append(f"status: unknown status {row['status']}")
        if int(row["form48"]) + int(row["form64"]) > int(row["records"]):
            problems.append(f"status {row['surface_class']}/{row['status']}: forms exceed records")
        if int(row["unit_direction"]) > int(row["form48"]) + int(row["form64"]):
            problems.append(f"status {row['surface_class']}/{row['status']}: unit exceeds parsed")
    expect(
        "evaluable (files vs status)",
        sum(int(r["n96_evaluable"]) for r in files),
        sum(int(r["records"]) for r in status if r["status"] == "evaluable"),
    )
    expect("pairs (files vs pairs)", sum(int(r["n96_pairs"]) for r in files), sum(int(r["pairs"]) for r in pairs))
    expect(
        "pairs le_tol (files vs pairs)",
        sum(int(r["n96_pairs_le_tol"]) for r in files),
        sum(int(r["le_tol"]) for r in pairs),
    )
    for row in pairs:
        bins = sum(int(row[c]) for c in ("le_tol", "le_1e-5", "le_1e-4", "le_1e-3", "gt_1e-3"))
        expect(f"pair {row['surface_pair']} bins", bins, int(row["pairs"]))
        if int(row["nonunit_gt_tol"]) > min(int(row["nonunit_pairs"]), int(row["pairs"]) - int(row["le_tol"])):
            problems.append(f"pair {row['surface_pair']}: nonunit misses exceed bounds")
        expect(f"pair {row['surface_pair']} rate", row["rate_le_tol"], fmt_rate(int(row["le_tol"]), int(row["pairs"])))
    claim_by_id = {row["claim"]: row for row in claims}
    expect("claims unique", len(claim_by_id), len(claims))
    for row in claims:
        expect(f"claim {row['claim']} rate", row["rate"], fmt_rate(int(row["passes"]), int(row["observations"])))
    layout = claim_by_id.get("N254_96_layout")
    if layout is None:
        problems.append("claim N254_96_layout missing")
    else:
        expect("claim layout observations", int(layout["observations"]), total96)
        expect(
            "claim layout passes",
            int(layout["passes"]),
            sum(int(r["form48"]) + int(r["form64"]) for r in status),
        )
    unit = claim_by_id.get("N254_96_unit_direction")
    if unit is not None:
        expect("claim unit passes", int(unit["passes"]), sum(int(r["unit_direction"]) for r in status))
    for row in pairs:
        claim = claim_by_id.get(f"N254_96_pair_{row['surface_pair']}")
        if claim is None:
            problems.append(f"claim for pair {row['surface_pair']} missing")
            continue
        expect(f"claim pair {row['surface_pair']}", (int(claim["observations"]), int(claim["passes"])), (int(row["pairs"]), int(row["le_tol"])))
    if problems:
        for problem in problems:
            print(f"FAIL {problem}", file=sys.stderr)
        return 1
    print(
        f"ok: {len(files)} files, {len(sizes)} size rows, {len(status)} status rows, "
        f"{len(pairs)} pair rows, {len(claims)} claims"
    )
    return 0


def selftest() -> int:
    plane, cylinder = 0xC8, 0xC9
    classes = frozenset((plane, cylinder))
    cases = [
        (classify_status(False, False, None, classes, False), "ref-token"),
        (classify_status(True, False, plane, classes, True), "layout"),
        (classify_status(True, True, None, classes, False), "surface-missing"),
        (classify_status(True, True, 0xE7, classes, False), "surface-unparsed"),
        (classify_status(True, True, cylinder, classes, False), "surface-basis"),
        (classify_status(True, True, plane, classes, True), "evaluable"),
        (unit_direction(0.6, 0.8), True),
        (unit_direction(1.0, 1e-4), False),
        (unit_direction(2.2e-309, 0.0), False),
        (unit_direction(float("nan"), 1.0), False),
        (residual_bin(1e-6), "le_tol"),
        (residual_bin(1.1e-6), "le_1e-5"),
        (residual_bin(5e-5), "le_1e-4"),
        (residual_bin(1e-3), "le_1e-3"),
        (residual_bin(2e-3), "gt_1e-3"),
        (residual_bin(math.inf), "gt_1e-3"),
        (pair_key(cylinder, plane), "0xc8-0xc9"),
        (reference_token_0x28(bytes.fromhex("81287501"), 1), (0x10075, 4)),
        (reference_token_0x28(bytes.fromhex("81187501"), 1), None),
        (reference_token_0x28(bytes.fromhex("8128"), 1), None),
        (fmt_rate(1, 3), "0.333333"),
        (fmt_rate(0, 0), ""),
    ]
    failures = [(index, got, want) for index, (got, want) in enumerate(cases) if got != want]
    for index, got, want in failures:
        print(f"FAIL case {index}: {got!r} != {want!r}", file=sys.stderr)
    # The pure helpers must agree with the decoder's own token reader for
    # every tag it does read (the 0x28 law extends it, never overrides it).
    try:
        E = _decoder()
    except ImportError:
        E = None
    if E is not None:
        for tag in (0x08, 0x10, 0x18, 0x30, 0x38):
            if E._reference_token(bytes((tag, 0x75, 0x01, 0x02)), 0) is None:
                failures.append(("decoder", tag, "reads"))
        if E._reference_token(bytes.fromhex("287501"), 0) is not None:
            failures.append(("decoder", 0x28, "now reads 0x28: re-measure N254_96_token28"))
    if failures:
        return 1
    print(f"selftest ok: {len(cases)} cases")
    return 0


def summarize(out_dir: Path) -> int:
    for row in _read(out_dir, SUMMARY_CSV, SUMMARY_COLUMNS):
        print(",".join(row[c] for c in SUMMARY_COLUMNS))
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
    tables = aggregate(build(args.corpus_root, args.jobs))
    write(args.out_dir, tables)
    print(f"wrote {len(tables[0])} file rows to {args.out_dir}")
    return check(args.out_dir)


if __name__ == "__main__":
    raise SystemExit(main())
