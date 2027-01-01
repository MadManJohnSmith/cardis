#!/usr/bin/env python3
"""TR-1700 multi-body placement source diagnostic (dyn-76, Phase 0).

Resolves the dyn-75 ambiguity: do the 32 ``Nut-Z04`` placements (the
8x4 translation lattice seen in the CATIA STEP oracle for
``MD-Control-power-room``) exist in the source CATPart records, or only
in the oracle?  Read-only with respect to production behavior: nothing
under ``src/`` is touched and no evaluator path is run.

For each of three TR-1700 CATParts (``Nut-Z04`` primary; ``Nut-Z04B``
and ``MD-Div-nut-Midd`` secondary checks) the probe reports:

* the export summary's ``facet_record_count`` and composite
  ``node_points`` (:func:`catpart.geometry.export.export_mesh_with_faces`);
* the composite record-set census: pool groups (``01 06`` wrappers),
  token-bearing list nodes (``composite._scan_token_nodes``), and every
  record set decoded under the per-rep law ladder
  (:func:`composite._decode_rep_node`) with its centroid, facet-record
  count and stored-normal signature over its own territory
  (``[region_end, next token node)`` — the same territory law
  ``composite._decode_per_rep`` uses);
* the closed-component count BEFORE the manifold guard: edge-connected
  components whose every undirected edge has exactly two uses
  (orientation ignored), plus :func:`catpart.brep.exact_solid.
  extract_closed_components` for the post-guard solids/exclusions —
  computed on the shipped export mesh AND on each record set's own
  triangulation (:func:`composite._triangulate`);
* the oracle side: every ``oracle_solids.jsonl`` solid of the part in
  ``MD-Control-power-room``, anchored on its cylindrical face axis
  (origin + unit axis; ``bbox-center`` when a solid has no cylinder —
  the committed ``solid_bbox`` center is NOT used because plane-face
  origins are arbitrary points on their planes and bias it by metres),
  assigned to record sets by Hungarian matching on the
  record-set-centroid -> axis-line distance.

CATPart bodies and oracle placements stay distinct: a record set is a
decoded point/record region, an oracle solid is a CATIA B-rep; this
probe never claims a body count from a face count.

Runtime output (never committed)::

    ~/.local/state/catpart-parser/coding-plan/runs/dyn-76/
        parts.jsonl            one row per CATPart
        record-sets.jsonl      one row per (CATPart, record set)
        oracle-placements.jsonl one row per (CATPart, oracle solid)

The four committed CSVs are rebuilt deterministically from that
runtime by ``--build-csvs``::

    python scripts/triage/diag_tr1700_multibody_source.py --probe
    python scripts/triage/diag_tr1700_multibody_source.py --build-csvs
    python scripts/triage/diag_tr1700_multibody_source.py --summary
    python scripts/triage/diag_tr1700_multibody_source.py --selftest

Scope: dev split + the nine TR-1700 oracle STEPs only; held-out v1/v2
is never touched and no CATIA binary is committed.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))

from catpart.brep import exact_solid  # noqa: E402
from catpart.geometry import composite, export, pool, store  # noqa: E402

import probe_top10_mesh_gap_dump as probe  # noqa: E402 - locate_spans
import step_oracle_fidelity as sof  # noqa: E402

ORACLE_JSONL = (
    Path.home()
    / ".local/state/catpart-parser/coding-plan/runs/dyn-26/oracle_solids.jsonl"
)
W9_DIR = (
    Path.home() / ".local/state/catpart-parser/w9-sub/"
    "submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20"
)
CATPART_DIR = W9_DIR / "Submarine-Tr-1700-S42-Catia"
RUN_DIR = Path.home() / ".local/state/catpart-parser/coding-plan/runs/dyn-76"

PARTS_JSONL = RUN_DIR / "parts.jsonl"
RECORD_SETS_JSONL = RUN_DIR / "record-sets.jsonl"
ORACLE_JSONL_OUT = RUN_DIR / "oracle-placements.jsonl"

OUT_PARTS = DATA / "tr1700-multibody-source-parts.csv"
OUT_RECORD_SETS = DATA / "tr1700-multibody-source-record-sets.csv"
OUT_ORACLE = DATA / "tr1700-multibody-source-oracle.csv"
OUT_SUMMARY = DATA / "tr1700-multibody-source-summary.csv"

#: Primary subject first, then the two secondary checks (dyn-76 brief).
PARTS = ("Nut-Z04", "Nut-Z04B", "MD-Div-nut-Midd")
ORACLE_STEP = "MD-Control-power-room"

#: Lattice clustering tolerance (mm): f32 record-set centroids carry
#: ~3e-4 mm noise; oracle axis origins are f64 STEP values.
LATTICE_TOL_MM = 0.01

NO_PAIR = 1.0e9

PARTS_HEADER = [
    "catpart_stem",
    "catpart_sha256",
    "catpart_bytes",
    "n_valid_blocks",
    "n_located_spans",
    "span_containers",
    "pool_group_count",
    "record_set_count",
    "sets_decoded",
    "sets_decode_failed",
    "export_vertex_count",
    "export_triangle_count",
    "export_facet_record_count",
    "export_node_points",
    "export_composite_stage",
    "export_store_ordinal",
    "export_origin_kind",
    "mesh_components",
    "closed_before_guard",
    "manifold_solids",
    "excluded_open",
    "excluded_nonmanifold",
    "excluded_not_oriented",
    "record_set_lattice_full",
    "record_set_lattice_dims",
    "oracle_solid_count",
    "oracle_anchor_kind",
    "oracle_lattice_full",
    "oracle_matched_1mm",
    "oracle_matched_5mm",
    "oracle_match_min_mm",
    "oracle_match_median_mm",
    "oracle_match_p90_mm",
    "diagnostic_conclusion",
]

RECORD_SETS_HEADER = [
    "catpart_stem",
    "record_set",
    "node_offset",
    "decode_law",
    "element_count",
    "node_points",
    "skip_slots",
    "centroid_x_mm",
    "centroid_y_mm",
    "centroid_z_mm",
    "bbox_min_x_mm",
    "bbox_min_y_mm",
    "bbox_min_z_mm",
    "bbox_max_x_mm",
    "bbox_max_y_mm",
    "bbox_max_z_mm",
    "facet_records",
    "facet_records_extended",
    "facet_candidates",
    "distinct_normal_count",
    "normal_sig_sha12",
    "triangles",
    "degenerate_triangles",
    "mesh_components",
    "closed_before_guard",
    "manifold_solids",
    "excluded_reasons",
    "assigned_oracle_solid_eid",
    "match_distance_mm",
    "match_anchor_kind",
]

ORACLE_HEADER = [
    "step_file",
    "product_name",
    "solid_eid",
    "solid_name",
    "n_faces",
    "cyl_axis_origin_x_mm",
    "cyl_axis_origin_y_mm",
    "cyl_axis_origin_z_mm",
    "cyl_axis_dir_x",
    "cyl_axis_dir_y",
    "cyl_axis_dir_z",
    "anchor_kind",
    "assigned_catpart_stem",
    "assigned_record_set",
    "match_distance_mm",
]

SUMMARY_HEADER = ["section", "key", "metric", "value"]


# ---------------------------------------------------------------------------
# Small numeric helpers
# ---------------------------------------------------------------------------


def _f(value: float | None, digits: int = 6) -> str:
    if value is None or value == "":
        return ""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    if math.isnan(number):
        return ""
    return f"{number:.{digits}f}"


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(a) -> float:
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def point_line_distance(point, origin, axis) -> float:
    """Distance from ``point`` to the infinite line ``origin + t*axis``."""
    axis_norm = _norm(axis)
    if axis_norm == 0.0:
        return _norm(_sub(point, origin))
    return _norm(_cross(_sub(point, origin), axis)) / axis_norm


def quantile(values: list[float], q: float) -> float:
    """Nearest-rank quantile over sorted input."""
    if not values:
        return math.nan
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))
    return ordered[index]


def lattice_dims(
    points: list[tuple[float, float, float]], tol: float = LATTICE_TOL_MM
) -> tuple[int, int, int]:
    """Distinct coordinate counts per axis under ``tol`` clustering.

    Coordinates are sorted and greedily clustered: a value joins the
    open cluster while it stays within ``tol`` of the cluster's first
    member (centroids carry ~3e-4 mm f32 noise; lattice spacings are
    tens of mm, so the tolerance cannot merge real rows).
    """
    dims = []
    for axis in range(3):
        values = sorted(p[axis] for p in points)
        clusters = 0
        anchor: float | None = None
        for value in values:
            if anchor is None or value - anchor > tol:
                clusters += 1
                anchor = value
        dims.append(clusters)
    return dims[0], dims[1], dims[2]


def lattice_full(
    points: list[tuple[float, float, float]], tol: float = LATTICE_TOL_MM
) -> bool:
    """True when the points are the full Cartesian product of their
    per-axis coordinate sets (an ``nx x ny x nz`` translation lattice)."""
    if not points:
        return False
    dims = lattice_dims(points, tol)
    return dims[0] * dims[1] * dims[2] == len(points)


# ---------------------------------------------------------------------------
# Closed components before / after the manifold guard
# ---------------------------------------------------------------------------


def _edge_use_components(
    triangles: Iterable[tuple[int, int, int]],
) -> tuple[int, int, dict[str, int]]:
    """Edge-connected components and the pre-guard closed count.

    Mirrors the connectivity half of
    :func:`exact_solid.extract_closed_components` (undirected-edge union)
    WITHOUT the manifold refusal: a component is ``closed`` here when
    every undirected edge has exactly two triangle uses, whatever the
    use signs (orientation is the guard's job, not this count's).
    Returns ``(n_components, n_closed_before_guard, reason_histogram)``
    where the histogram names why each non-closed component fails the
    two-use law (``open`` = an edge with 1 use, ``non-manifold`` = an
    edge with >2 uses; a component can carry both).
    """
    tris = [tuple(int(v) for v in tri) for tri in triangles]
    if not tris:
        return 0, 0, {}
    edge_uses: dict[tuple[int, int], int] = defaultdict(int)
    parent = list(range(len(tris)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[ri] = rj

    edge_first: dict[tuple[int, int], int] = {}
    for ti, (a, b, c) in enumerate(tris):
        for start, end in ((a, b), (b, c), (c, a)):
            key = (min(start, end), max(start, end))
            edge_uses[key] += 1
            first = edge_first.get(key)
            if first is None:
                edge_first[key] = ti
            else:
                union(first, ti)
    members: dict[int, list[int]] = defaultdict(list)
    for ti in range(len(tris)):
        members[find(ti)].append(ti)
    closed = 0
    reasons: Counter[str] = Counter()
    for indices in members.values():
        comp_edges: dict[tuple[int, int], int] = defaultdict(int)
        for ti in indices:
            a, b, c = tris[ti]
            for start, end in ((a, b), (b, c), (c, a)):
                comp_edges[(min(start, end), max(start, end))] += 1
        bad = {e: n for e, n in comp_edges.items() if n != 2}
        if not bad:
            closed += 1
            continue
        if any(n == 1 for n in bad.values()):
            reasons["open"] += 1
        if any(n > 2 for n in bad.values()):
            reasons["non-manifold"] += 1
    return len(members), closed, dict(reasons)


def _guarded_components(vertices: list, triangles: list, groups) -> dict[str, Any]:
    """Post-guard view via the production extractor (read-only call)."""
    out: dict[str, Any] = {"manifold_solids": "", "excluded": ""}
    try:
        extraction = exact_solid.extract_closed_components(vertices, groups)
    except Exception as exc:  # ExactSolidError and friends: name it
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out
    out["manifold_solids"] = extraction.closed_count
    hist = Counter(e.reason for e in extraction.excluded)
    out["excluded"] = ";".join(f"{reason}={hist[reason]}" for reason in sorted(hist))
    out["excluded_open"] = hist.get("open", 0)
    out["excluded_nonmanifold"] = hist.get("non-manifold", 0)
    out["excluded_not_oriented"] = hist.get("not-oriented", 0)
    return out


# ---------------------------------------------------------------------------
# CATPart record-set decode
# ---------------------------------------------------------------------------


def _normals_signature(records, extended) -> tuple[int, str]:
    """Distinct stored normals of a record set's facet records.

    ``records`` are ``parse_strip_records`` tuples
    ``(offset, marker, normal, counts, refs, width)``; ``extended`` are
    ``ExtendedFacetRecord`` objects.  Normals are rounded to 4 decimals
    (the stored 12-B f32 payloads) and deduplicated; the signature is
    the first 12 hex of the sorted set's sha256.
    """
    normals = set()
    for _o, _mk, normal, _c, _r, _w in records:
        if normal is not None:
            normals.add(tuple(round(v, 4) for v in normal))
    for rec in extended:
        if rec.normal is not None:
            normals.add(tuple(round(v, 4) for v in rec.normal))
    if not normals:
        return 0, ""
    digest = hashlib.sha256(
        "\n".join(repr(sorted(n)) for n in normals).encode()
    ).hexdigest()[:12]
    return len(normals), digest


def decode_record_sets(data: bytes, span) -> dict[str, Any]:
    """Every token-bearing list node of one store span, decoded.

    Returns the census plus one row per record set.  The territory law
    is ``_decode_per_rep``'s: a set's facet records live in
    ``[region_end, next token node)`` where ``region_end`` is the
    absolute end of the node's point region.  Pool groups are reported
    but NOT required — Nut-Z04's store carries none (each record set
    owns a private element space).
    """
    lo, hi = span.body_lo, span.body_hi
    groups, kinds = pool.scan_pool_groups(data, lo, hi)
    scanned = composite._scan_token_nodes(data, lo, hi)
    positions = [npos for npos, _p, _c1, _c2 in scanned]
    rows: list[dict[str, Any]] = []
    decoded = 0
    for index, (npos, payload, c1, _c2) in enumerate(scanned):
        record, failure = composite._decode_rep_node(payload, c1, [])
        row: dict[str, Any] = {
            "record_set": index,
            "node_offset": npos,
            "element_count": c1,
        }
        if record is None:
            row["decode_law"] = ""
            row["decode_failure"] = failure[:160]
            rows.append(row)
            continue
        decoded += 1
        elements = record["elements"]
        points = [pt for _v, pt in elements if pt is not None]
        skip_slots = len(elements) - len(points)
        centroid = (
            (
                sum(p[0] for p in points) / len(points),
                sum(p[1] for p in points) / len(points),
                sum(p[2] for p in points) / len(points),
            )
            if points
            else (math.nan, math.nan, math.nan)
        )
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        zs = [p[2] for p in points]
        region_end = npos + 4 + record["region_end_rel"]
        nxt = min((p for p in positions if p > npos), default=hi)
        records, n_hdrs = composite.parse_strip_records(
            data, region_end, nxt, c1, elements=elements
        )
        extended, ext_cands = composite.parse_extended_facet_records(
            data,
            region_end,
            nxt,
            c1,
            elements=elements,
            shipped_spans=composite._short_record_spans(data, nxt, records),
        )
        n_normals, sig = _normals_signature(records, extended)
        triangles, degenerate, _stats = composite._triangulate(
            elements, records, extended=extended
        )
        n_comp, n_closed, _reasons = _edge_use_components(triangles)
        guarded = _guarded_components(
            points,
            [tuple(t) for t in triangles],
            [
                export.FaceGroup(
                    face_id=0,
                    component_id=0,
                    triangles=tuple(tuple(t) for t in triangles),
                    provenance="record",
                )
            ],
        )
        row.update(
            {
                "decode_law": record["law"],
                "node_points": len(points),
                "skip_slots": skip_slots,
                "centroid": centroid,
                "bbox_min": (min(xs), min(ys), min(zs)) if points else None,
                "bbox_max": (max(xs), max(ys), max(zs)) if points else None,
                "facet_records": len(records),
                "facet_records_extended": len(extended),
                "facet_candidates": n_hdrs + ext_cands,
                "distinct_normal_count": n_normals,
                "normal_sig_sha12": sig,
                "triangles": len(triangles),
                "degenerate_triangles": degenerate,
                "mesh_components": n_comp,
                "closed_before_guard": n_closed,
                "manifold_solids": guarded.get("manifold_solids", ""),
                "excluded_reasons": guarded.get("excluded", ""),
                "excluded_open": guarded.get("excluded_open", ""),
                "excluded_nonmanifold": guarded.get("excluded_nonmanifold", ""),
                "excluded_not_oriented": guarded.get("excluded_not_oriented", ""),
                "guard_error": guarded.get("error", ""),
            }
        )
        rows.append(row)
    return {
        "pool_group_count": len(groups),
        "pool_group_kinds": [k.hex() for k in kinds],
        "token_node_count": len(scanned),
        "sets_decoded": decoded,
        "sets": rows,
    }


def probe_part(stem: str) -> dict[str, Any]:
    """Full read-only probe of one CATPart plus its oracle placements."""
    path = CATPART_DIR / f"{stem}.CATPart"
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    blocks = store.valid_blocks(data)
    spans = probe.locate_spans(data)

    # The shipped export (read-only): summary + face groups.
    summary, vertices, triangles, groups = export.export_mesh_with_faces(data)
    mesh_triangles = [tuple(t) for g in groups for t in g.triangles]
    n_comp, n_closed, _ = _edge_use_components(mesh_triangles)
    guarded = _guarded_components(vertices, mesh_triangles, groups)
    excluded_hist = Counter()
    for key in ("excluded_open", "excluded_nonmanifold", "excluded_not_oriented"):
        excluded_hist[key] = guarded.get(key) or 0

    # Record sets across every located span (Nut-Z04 family: one span,
    # many nodes; the loop stays general).
    all_sets: list[dict[str, Any]] = []
    pool_groups = 0
    token_nodes = 0
    sets_decoded = 0
    span_containers = []
    for container, span in spans:
        span_containers.append(container)
        census = decode_record_sets(data, span)
        pool_groups += census["pool_group_count"]
        token_nodes += census["token_node_count"]
        sets_decoded += census["sets_decoded"]
        for row in census["sets"]:
            row["span_container"] = container
            all_sets.append(row)

    centroids = [
        r["centroid"]
        for r in all_sets
        if r.get("centroid") and not any(math.isnan(v) for v in r["centroid"])
    ]
    dims = lattice_dims(centroids) if centroids else (0, 0, 0)
    lattice = dims[0] * dims[1] * dims[2] == len(centroids) and bool(centroids)

    comp = summary.get("composite") or {}
    part_row = {
        "catpart_stem": stem,
        "catpart_sha256": digest,
        "catpart_bytes": len(data),
        "n_valid_blocks": len(blocks),
        "n_located_spans": len(spans),
        "span_containers": ";".join(span_containers),
        "pool_group_count": pool_groups,
        "record_set_count": token_nodes,
        "sets_decoded": sets_decoded,
        "sets_decode_failed": token_nodes - sets_decoded,
        "export_vertex_count": summary.get("vertex_count", ""),
        "export_triangle_count": summary.get("triangle_count", ""),
        "export_facet_record_count": summary.get("facet_record_count", ""),
        "export_node_points": comp.get("node_points", ""),
        "export_composite_stage": comp.get("stage", ""),
        "export_store_ordinal": summary.get("store_ordinal", ""),
        "export_origin_kind": summary.get("origin_kind", ""),
        "mesh_components": n_comp,
        "closed_before_guard": n_closed,
        "manifold_solids": guarded.get("manifold_solids", ""),
        "excluded_open": excluded_hist["excluded_open"],
        "excluded_nonmanifold": excluded_hist["excluded_nonmanifold"],
        "excluded_not_oriented": excluded_hist["excluded_not_oriented"],
        "record_set_lattice_full": int(lattice),
        "lattice_dims": dims,
        "sets": all_sets,
    }
    return part_row


# ---------------------------------------------------------------------------
# Oracle placements
# ---------------------------------------------------------------------------


def oracle_anchor(solid) -> dict[str, Any]:
    """Placement anchor of one oracle solid.

    A cylindrical face's axis is a line fixed by the solid's placement
    (translation AND rotation move it rigidly), so the
    record-set-centroid -> axis-line distance is a placement distance
    that does not depend on where along the axis the origin sits.
    ``solid_bbox`` centers are unusable here: plane-face origins are
    arbitrary points on their planes (measured: one Nut-Z04 plane origin
    sits ~340 mm off the body), which biases the committed bbox center
    by metres.  Solids without a cylinder fall back to that bbox center
    and are labelled ``bbox-center``.
    """
    cyl = next((f for f in solid.faces if f.entity == sof.CYLINDER), None)
    if cyl is not None:
        p = cyl.params
        axis = tuple(p["axis"])
        n = _norm(axis)
        if n > 0.0:
            axis = tuple(v / n for v in axis)
        return {
            "anchor_kind": "cyl-axis-line",
            "origin": tuple(p["origin"]),
            "axis": axis,
        }
    bbox = sof.solid_bbox(solid)
    if bbox is None:
        return {"anchor_kind": "none", "origin": None, "axis": None}
    center = tuple((bbox[0][i] + bbox[1][i]) / 2.0 for i in range(3))
    return {"anchor_kind": "bbox-center", "origin": center, "axis": None}


def oracle_placements(stem: str, solids: list) -> list[dict[str, Any]]:
    sel = [s for s in solids if s.step_file == ORACLE_STEP and s.product_name == stem]
    rows = []
    for solid in sel:
        anchor = oracle_anchor(solid)
        origin = anchor["origin"]
        row = {
            "step_file": solid.step_file,
            "product_name": solid.product_name,
            "solid_eid": solid.solid_eid,
            "solid_name": solid.solid_name,
            "n_faces": len(solid.faces),
            "anchor_kind": anchor["anchor_kind"],
            "origin": origin,
            "axis": anchor["axis"],
        }
        rows.append(row)
    return rows


def assign_oracle(
    sets: list[dict[str, Any]], oracle_rows: list[dict[str, Any]]
) -> None:
    """Hungarian record-set <-> oracle-solid assignment per CATPart.

    Cost is the record-set centroid's distance to the oracle anchor:
    point-to-line for ``cyl-axis-line``, point-to-point otherwise.
    Padded to a square with :data:`NO_PAIR`; pairs at the pad cost stay
    unassigned.  Mutates both row lists in place.
    """
    usable_sets = [s for s in sets if s.get("centroid")]
    usable_oracle = [o for o in oracle_rows if o["origin"] is not None]
    n, m = len(usable_sets), len(usable_oracle)
    if not n or not m:
        for o in oracle_rows:
            o["assigned_record_set"] = ""
            o["match_distance_mm"] = ""
        return
    width = max(n, m)
    costs = [[NO_PAIR] * width for _ in range(width)]
    for i, s in enumerate(usable_sets):
        c = s["centroid"]
        for j, o in enumerate(usable_oracle):
            if o["anchor_kind"] == "cyl-axis-line":
                costs[i][j] = point_line_distance(c, o["origin"], o["axis"])
            else:
                costs[i][j] = _norm(_sub(c, o["origin"]))
    assigned = sof._hungarian(costs)
    # set row -> oracle row, and the inverse, for accepted pairs only.
    partners: dict[int, dict[str, Any]] = {}
    for i, s in enumerate(usable_sets):
        j = assigned[i]
        if j >= m or costs[i][j] >= NO_PAIR / 2:
            s["assigned_oracle_solid_eid"] = ""
            s["match_distance_mm"] = ""
            s["match_anchor_kind"] = ""
            continue
        o = usable_oracle[j]
        partners[j] = s
        s["assigned_oracle_solid_eid"] = o["solid_eid"]
        s["match_distance_mm"] = costs[i][j]
        s["match_anchor_kind"] = o["anchor_kind"]
    for j, o in enumerate(usable_oracle):
        partner = partners.get(j)
        if partner is None:
            o["assigned_record_set"] = ""
            o["match_distance_mm"] = ""
            o["assigned_catpart_stem"] = ""
        else:
            o["assigned_record_set"] = partner["record_set"]
            o["match_distance_mm"] = partner["match_distance_mm"]
            o["assigned_catpart_stem"] = partner.get("catpart_stem", "")


# ---------------------------------------------------------------------------
# Probe driver
# ---------------------------------------------------------------------------


def run_probe() -> int:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    solids = sof.load_oracle_jsonl(ORACLE_JSONL)
    parts_rows: list[dict[str, Any]] = []
    set_rows: list[dict[str, Any]] = []
    oracle_rows: list[dict[str, Any]] = []
    for stem in PARTS:
        part = probe_part(stem)
        sets = part.pop("sets")
        lattice_dims_v = part.pop("lattice_dims")
        part["_lattice_dims"] = lattice_dims_v
        for row in sets:
            row["catpart_stem"] = stem
        oracle = oracle_placements(stem, solids)
        assign_oracle(sets, oracle)
        distances = [
            s["match_distance_mm"]
            for s in sets
            if s.get("match_distance_mm") not in ("", None)
        ]
        matched_1 = sum(1 for d in distances if d <= 1.0)
        matched_5 = sum(1 for d in distances if d <= 5.0)
        anchor_kinds = sorted({o["anchor_kind"] for o in oracle})
        part["oracle_solid_count"] = len(oracle)
        part["oracle_anchor_kind"] = ";".join(anchor_kinds)
        part["oracle_lattice_full"] = int(
            lattice_full([o["origin"] for o in oracle if o["origin"] is not None])
        )
        part["oracle_matched_1mm"] = matched_1
        part["oracle_matched_5mm"] = matched_5
        part["oracle_match_min_mm"] = min(distances) if distances else math.nan
        part["oracle_match_median_mm"] = (
            quantile(distances, 0.5) if distances else math.nan
        )
        part["oracle_match_p90_mm"] = (
            quantile(distances, 0.9) if distances else math.nan
        )
        parts_rows.append(part)
        set_rows.extend(sets)
        for o in oracle:
            o["catpart_stem"] = stem
        oracle_rows.extend(oracle)

    def _dump(path: Path, rows: list[dict[str, Any]]) -> None:
        with path.open("w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, default=str) + "\n")

    _dump(PARTS_JSONL, parts_rows)
    _dump(RECORD_SETS_JSONL, set_rows)
    _dump(ORACLE_JSONL_OUT, oracle_rows)
    print(
        f"probe: {len(parts_rows)} parts, {len(set_rows)} record sets, "
        f"{len(oracle_rows)} oracle solids -> {RUN_DIR}"
    )
    return 0


# ---------------------------------------------------------------------------
# CSV builders (deterministic from the runtime JSONL)
# ---------------------------------------------------------------------------


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def _part_csv_row(part: dict[str, Any]) -> dict[str, str]:
    dims = part.get("_lattice_dims") or part.get("lattice_dims") or [0, 0, 0]
    conclusion = (
        part["diagnostic_conclusion"]
        if "diagnostic_conclusion" in part
        else _conclusion(part)
    )
    return {
        "catpart_stem": part["catpart_stem"],
        "catpart_sha256": part["catpart_sha256"],
        "catpart_bytes": str(part["catpart_bytes"]),
        "n_valid_blocks": str(part["n_valid_blocks"]),
        "n_located_spans": str(part["n_located_spans"]),
        "span_containers": part["span_containers"],
        "pool_group_count": str(part["pool_group_count"]),
        "record_set_count": str(part["record_set_count"]),
        "sets_decoded": str(part["sets_decoded"]),
        "sets_decode_failed": str(part["sets_decode_failed"]),
        "export_vertex_count": str(part["export_vertex_count"]),
        "export_triangle_count": str(part["export_triangle_count"]),
        "export_facet_record_count": str(part["export_facet_record_count"]),
        "export_node_points": str(part["export_node_points"]),
        "export_composite_stage": part["export_composite_stage"],
        "export_store_ordinal": str(part["export_store_ordinal"]),
        "export_origin_kind": part["export_origin_kind"],
        "mesh_components": str(part["mesh_components"]),
        "closed_before_guard": str(part["closed_before_guard"]),
        "manifold_solids": str(part["manifold_solids"]),
        "excluded_open": str(part["excluded_open"]),
        "excluded_nonmanifold": str(part["excluded_nonmanifold"]),
        "excluded_not_oriented": str(part["excluded_not_oriented"]),
        "record_set_lattice_full": str(part["record_set_lattice_full"]),
        "record_set_lattice_dims": ";".join(str(d) for d in dims),
        "oracle_solid_count": str(part["oracle_solid_count"]),
        "oracle_anchor_kind": part["oracle_anchor_kind"],
        "oracle_lattice_full": str(part["oracle_lattice_full"]),
        "oracle_matched_1mm": str(part["oracle_matched_1mm"]),
        "oracle_matched_5mm": str(part["oracle_matched_5mm"]),
        "oracle_match_min_mm": _f(part["oracle_match_min_mm"], 4),
        "oracle_match_median_mm": _f(part["oracle_match_median_mm"], 4),
        "oracle_match_p90_mm": _f(part["oracle_match_p90_mm"], 4),
        "diagnostic_conclusion": conclusion,
    }


def _conclusion(part: dict[str, Any]) -> str:
    """The factual verdict for one part, derived only from its row."""
    sets = int(part.get("record_set_count") or 0)
    oracle = int(part.get("oracle_solid_count") or 0)
    matched = int(part.get("oracle_matched_5mm") or 0)
    if sets and sets == oracle and matched == oracle:
        return "record-sets-match-oracle-placements"
    if sets and sets != oracle:
        return "record-set-count-diverges-from-oracle"
    if oracle and matched < oracle:
        return "record-sets-present-but-unmatched"
    return "no-record-sets"


def _set_csv_row(row: dict[str, Any]) -> dict[str, str]:
    centroid = row.get("centroid") or (math.nan, math.nan, math.nan)
    bbox_min = row.get("bbox_min") or (math.nan, math.nan, math.nan)
    bbox_max = row.get("bbox_max") or (math.nan, math.nan, math.nan)
    return {
        "catpart_stem": row.get("catpart_stem", ""),
        "record_set": str(row.get("record_set", "")),
        "node_offset": str(row.get("node_offset", "")),
        "decode_law": row.get("decode_law", ""),
        "element_count": str(row.get("element_count", "")),
        "node_points": str(row.get("node_points", "")),
        "skip_slots": str(row.get("skip_slots", "")),
        "centroid_x_mm": _f(centroid[0], 4),
        "centroid_y_mm": _f(centroid[1], 4),
        "centroid_z_mm": _f(centroid[2], 4),
        "bbox_min_x_mm": _f(bbox_min[0], 4),
        "bbox_min_y_mm": _f(bbox_min[1], 4),
        "bbox_min_z_mm": _f(bbox_min[2], 4),
        "bbox_max_x_mm": _f(bbox_max[0], 4),
        "bbox_max_y_mm": _f(bbox_max[1], 4),
        "bbox_max_z_mm": _f(bbox_max[2], 4),
        "facet_records": str(row.get("facet_records", "")),
        "facet_records_extended": str(row.get("facet_records_extended", "")),
        "facet_candidates": str(row.get("facet_candidates", "")),
        "distinct_normal_count": str(row.get("distinct_normal_count", "")),
        "normal_sig_sha12": row.get("normal_sig_sha12", ""),
        "triangles": str(row.get("triangles", "")),
        "degenerate_triangles": str(row.get("degenerate_triangles", "")),
        "mesh_components": str(row.get("mesh_components", "")),
        "closed_before_guard": str(row.get("closed_before_guard", "")),
        "manifold_solids": str(row.get("manifold_solids", "")),
        "excluded_reasons": row.get("excluded_reasons", ""),
        "assigned_oracle_solid_eid": str(row.get("assigned_oracle_solid_eid", "")),
        "match_distance_mm": _f(row.get("match_distance_mm"), 4),
        "match_anchor_kind": row.get("match_anchor_kind", ""),
    }


def _oracle_csv_row(row: dict[str, Any]) -> dict[str, str]:
    origin = row.get("origin")
    axis = row.get("axis")
    return {
        "step_file": row["step_file"],
        "product_name": row["product_name"],
        "solid_eid": str(row["solid_eid"]),
        "solid_name": row["solid_name"],
        "n_faces": str(row["n_faces"]),
        "cyl_axis_origin_x_mm": _f(origin[0] if origin else None, 4),
        "cyl_axis_origin_y_mm": _f(origin[1] if origin else None, 4),
        "cyl_axis_origin_z_mm": _f(origin[2] if origin else None, 4),
        "cyl_axis_dir_x": _f(axis[0] if axis else None, 6),
        "cyl_axis_dir_y": _f(axis[1] if axis else None, 6),
        "cyl_axis_dir_z": _f(axis[2] if axis else None, 6),
        "anchor_kind": row["anchor_kind"],
        "assigned_catpart_stem": row.get("assigned_catpart_stem", ""),
        "assigned_record_set": str(row.get("assigned_record_set", "")),
        "match_distance_mm": _f(row.get("match_distance_mm"), 4),
    }


def _summary_rows(
    parts: list[dict[str, str]],
    sets: list[dict[str, str]],
    oracle: list[dict[str, str]],
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []

    def add(section: str, key: str, metric: str, value) -> None:
        rows.append(
            {
                "section": section,
                "key": key,
                "metric": metric,
                "value": str(value),
            }
        )

    add("totals", "all", "parts", len(parts))
    add("totals", "all", "record_sets", len(sets))
    add("totals", "all", "oracle_solids", len(oracle))
    add("totals", "all", "sets_decoded", sum(int(r["sets_decoded"]) for r in parts))
    add(
        "totals",
        "all",
        "oracle_matched_1mm",
        sum(int(r["oracle_matched_1mm"]) for r in parts),
    )
    add(
        "totals",
        "all",
        "oracle_matched_5mm",
        sum(int(r["oracle_matched_5mm"]) for r in parts),
    )
    for part in parts:
        stem = part["catpart_stem"]
        add("part", stem, "record_set_count", part["record_set_count"])
        add("part", stem, "pool_group_count", part["pool_group_count"])
        add(
            "part", stem, "export_facet_record_count", part["export_facet_record_count"]
        )
        add("part", stem, "export_node_points", part["export_node_points"])
        add("part", stem, "record_set_lattice_full", part["record_set_lattice_full"])
        add("part", stem, "oracle_solid_count", part["oracle_solid_count"])
        add("part", stem, "oracle_lattice_full", part["oracle_lattice_full"])
        add("part", stem, "oracle_matched_1mm", part["oracle_matched_1mm"])
        add("part", stem, "oracle_matched_5mm", part["oracle_matched_5mm"])
        add("part", stem, "oracle_match_min_mm", part["oracle_match_min_mm"])
        add("part", stem, "oracle_match_median_mm", part["oracle_match_median_mm"])
        add("part", stem, "oracle_match_p90_mm", part["oracle_match_p90_mm"])
        add("part", stem, "diagnostic_conclusion", part["diagnostic_conclusion"])
        part_sets = [s for s in sets if s["catpart_stem"] == stem]
        add(
            "part",
            stem,
            "record_sets_all_closed_before_guard",
            sum(
                1
                for s in part_sets
                if s.get("closed_before_guard") not in ("", None)
                and int(s["closed_before_guard"]) >= 1
            ),
        )
        add(
            "part",
            stem,
            "record_sets_manifold_solid",
            sum(
                1
                for s in part_sets
                if s.get("manifold_solids") not in ("", None)
                and int(s["manifold_solids"]) >= 1
            ),
        )
        sigs = {s["normal_sig_sha12"] for s in part_sets}
        add("part", stem, "distinct_normal_signatures", len(sigs))
    return rows


def build_csvs() -> int:
    parts = [_part_csv_row(r) for r in _load_jsonl(PARTS_JSONL)]
    sets = [_set_csv_row(r) for r in _load_jsonl(RECORD_SETS_JSONL)]
    oracle = [_oracle_csv_row(r) for r in _load_jsonl(ORACLE_JSONL_OUT)]
    summary = _summary_rows(parts, sets, oracle)

    def write(path: Path, header: list[str], rows: list[dict[str, str]]) -> None:
        with path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=header)
            writer.writeheader()
            for row in rows:
                writer.writerow({k: row.get(k, "") for k in header})

    write(OUT_PARTS, PARTS_HEADER, parts)
    write(OUT_RECORD_SETS, RECORD_SETS_HEADER, sets)
    write(OUT_ORACLE, ORACLE_HEADER, oracle)
    write(OUT_SUMMARY, SUMMARY_HEADER, summary)
    print(
        f"build-csvs: {len(parts)} parts, {len(sets)} record sets, "
        f"{len(oracle)} oracle solids, {len(summary)} summary rows"
    )
    return 0


def print_summary() -> int:
    parts = list(csv.DictReader(OUT_PARTS.open(newline="", encoding="utf-8")))
    sets = list(csv.DictReader(OUT_RECORD_SETS.open(newline="", encoding="utf-8")))
    oracle = list(csv.DictReader(OUT_ORACLE.open(newline="", encoding="utf-8")))
    for row in parts:
        print(
            f"{row['catpart_stem']}: sets={row['record_set_count']} "
            f"pool_groups={row['pool_group_count']} "
            f"export_faces={row['export_facet_record_count']} "
            f"lattice={row['record_set_lattice_full']} "
            f"oracle={row['oracle_solid_count']} "
            f"oracle_lattice={row['oracle_lattice_full']} "
            f"matched<=5mm={row['oracle_matched_5mm']}/"
            f"{row['oracle_solid_count']} "
            f"min={row['oracle_match_min_mm']}mm "
            f"p90={row['oracle_match_p90_mm']}mm "
            f"=> {row['diagnostic_conclusion']}"
        )
    sigs = defaultdict(set)
    for s in sets:
        sigs[s["catpart_stem"]].add(s["normal_sig_sha12"])
    print("distinct normal signatures:", {k: len(v) for k, v in sigs.items()})
    print(f"rows: parts={len(parts)} record_sets={len(sets)} oracle={len(oracle)}")
    return 0


# ---------------------------------------------------------------------------
# Selftest (synthetic; no corpus)
# ---------------------------------------------------------------------------


def _selftest() -> int:
    global PARTS_JSONL, RECORD_SETS_JSONL, ORACLE_JSONL_OUT
    global OUT_PARTS, OUT_RECORD_SETS, OUT_ORACLE, OUT_SUMMARY
    # point-line distance: point on the line -> 0; offset -> radius.
    o = (0.0, 0.0, 0.0)
    a = (1.0, 0.0, 0.0)
    assert abs(point_line_distance((5.0, 0.0, 0.0), o, a)) < 1e-12
    assert abs(point_line_distance((0.0, 3.0, 4.0), o, a) - 5.0) < 1e-9

    # lattice detection: full 2x3 grid vs a broken grid.
    grid = [(float(x), float(y), 0.0) for x in range(2) for y in range(3)]
    assert lattice_dims(grid) == (2, 3, 1)
    assert lattice_full(grid)
    assert not lattice_full(grid[:-1])
    # f32-scale noise stays inside the cluster tolerance.
    noisy = [(x + 3e-4, y, 0.0) for x, y, _z in grid]
    assert lattice_dims(noisy) == (2, 3, 1)

    # pre-guard counter: a tetrahedron soup is one closed component; an
    # open box (one face missing) is one component, not closed.
    tet = [(0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3)]
    n, closed, reasons = _edge_use_components(tet)
    assert (n, closed) == (1, 1) and not reasons
    box_open = [
        (0, 1, 2),
        (0, 1, 3),
        (0, 2, 3),
        (1, 2, 3),  # tetra + flap
        (4, 5, 6),
    ]
    n, closed, reasons = _edge_use_components(box_open)
    assert n == 2 and closed == 1 and reasons.get("open") == 1

    # Hungarian assignment pairs nearest anchors.
    sets = [
        {"record_set": 0, "centroid": (0.0, 0.0, 0.0)},
        {"record_set": 1, "centroid": (10.0, 0.0, 0.0)},
    ]
    oracle = [
        {
            "solid_eid": "A",
            "origin": (0.1, 0.0, 0.0),
            "axis": (1, 0, 0),
            "anchor_kind": "cyl-axis-line",
        },
        {
            "solid_eid": "B",
            "origin": (10.0, 0.2, 0.0),
            "axis": (1, 0, 0),
            "anchor_kind": "cyl-axis-line",
        },
    ]
    assign_oracle(sets, oracle)
    assert sets[0]["assigned_oracle_solid_eid"] == "A"
    assert sets[1]["assigned_oracle_solid_eid"] == "B"
    assert oracle[0]["assigned_record_set"] == 0
    assert oracle[1]["assigned_record_set"] == 1
    assert sets[0]["match_distance_mm"] < 0.2

    # CSV builders on synthetic rows produce header-width output.
    with tempfile.TemporaryDirectory(prefix="dyn76-selftest-") as tmp:
        run_dir = Path(tmp)
        part = {
            "catpart_stem": "X",
            "catpart_sha256": "0" * 64,
            "catpart_bytes": 1,
            "n_valid_blocks": 1,
            "n_located_spans": 1,
            "span_containers": "other",
            "pool_group_count": 0,
            "record_set_count": 2,
            "sets_decoded": 2,
            "sets_decode_failed": 0,
            "export_vertex_count": 4,
            "export_triangle_count": 4,
            "export_facet_record_count": 8,
            "export_node_points": 4,
            "export_composite_stage": "s",
            "export_store_ordinal": 0,
            "export_origin_kind": "v5header",
            "mesh_components": 1,
            "closed_before_guard": 1,
            "manifold_solids": 1,
            "excluded_open": 0,
            "excluded_nonmanifold": 0,
            "excluded_not_oriented": 0,
            "record_set_lattice_full": 0,
            "oracle_solid_count": 2,
            "oracle_anchor_kind": "cyl-axis-line",
            "oracle_lattice_full": 0,
            "oracle_matched_1mm": 2,
            "oracle_matched_5mm": 2,
            "oracle_match_min_mm": 0.01,
            "oracle_match_median_mm": 0.01,
            "oracle_match_p90_mm": 0.01,
            "_lattice_dims": [2, 1, 1],
        }
        srow = {
            "catpart_stem": "X",
            "record_set": 0,
            "node_offset": 10,
            "decode_law": "table",
            "element_count": 4,
            "node_points": 4,
            "skip_slots": 0,
            "centroid": (0.0, 0.0, 0.0),
            "bbox_min": (0, 0, 0),
            "bbox_max": (1, 1, 1),
            "facet_records": 4,
            "facet_records_extended": 0,
            "facet_candidates": 4,
            "distinct_normal_count": 3,
            "normal_sig_sha12": "abc123",
            "triangles": 4,
            "degenerate_triangles": 0,
            "mesh_components": 1,
            "closed_before_guard": 1,
            "manifold_solids": 1,
            "excluded_reasons": "",
            "assigned_oracle_solid_eid": "A",
            "match_distance_mm": 0.01,
            "match_anchor_kind": "cyl-axis-line",
        }
        orow = {
            "step_file": "MD-Control-power-room",
            "product_name": "X",
            "solid_eid": 1,
            "solid_name": "s",
            "n_faces": 2,
            "origin": (0.1, 0.0, 0.0),
            "axis": (1.0, 0.0, 0.0),
            "anchor_kind": "cyl-axis-line",
            "assigned_catpart_stem": "X",
            "assigned_record_set": 0,
            "match_distance_mm": 0.01,
        }
        saved = (
            PARTS_JSONL,
            RECORD_SETS_JSONL,
            ORACLE_JSONL_OUT,
            OUT_PARTS,
            OUT_RECORD_SETS,
            OUT_ORACLE,
            OUT_SUMMARY,
        )
        try:
            PARTS_JSONL = run_dir / "parts.jsonl"
            RECORD_SETS_JSONL = run_dir / "record-sets.jsonl"
            ORACLE_JSONL_OUT = run_dir / "oracle-placements.jsonl"
            OUT_PARTS = run_dir / "parts.csv"
            OUT_RECORD_SETS = run_dir / "sets.csv"
            OUT_ORACLE = run_dir / "oracle.csv"
            OUT_SUMMARY = run_dir / "summary.csv"
            for path, rows in (
                (PARTS_JSONL, [part]),
                (RECORD_SETS_JSONL, [srow]),
                (ORACLE_JSONL_OUT, [orow]),
            ):
                with path.open("w") as fh:
                    for r in rows:
                        fh.write(json.dumps(r) + "\n")
            assert build_csvs() == 0
            for path, header in (
                (OUT_PARTS, PARTS_HEADER),
                (OUT_RECORD_SETS, RECORD_SETS_HEADER),
                (OUT_ORACLE, ORACLE_HEADER),
                (OUT_SUMMARY, SUMMARY_HEADER),
            ):
                with path.open(newline="") as fh:
                    reader = csv.reader(fh)
                    assert tuple(next(reader)) == tuple(header)
            parts_csv = list(csv.DictReader(OUT_PARTS.open(newline="")))
            assert (
                parts_csv[0]["diagnostic_conclusion"]
                == "record-sets-match-oracle-placements"
            )
        finally:
            (
                PARTS_JSONL,
                RECORD_SETS_JSONL,
                ORACLE_JSONL_OUT,
                OUT_PARTS,
                OUT_RECORD_SETS,
                OUT_ORACLE,
                OUT_SUMMARY,
            ) = saved
    print(
        "selftest ok: point-line, lattice, pre-guard counter, assignment, csv builders"
    )
    return 0


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--probe",
        action="store_true",
        help="decode the three CATParts + oracle anchors into the dyn-76 runtime JSONL",
    )
    parser.add_argument(
        "--build-csvs",
        action="store_true",
        help="rebuild the committed CSVs from the runtime",
    )
    parser.add_argument(
        "--summary", action="store_true", help="print the committed CSVs' aggregates"
    )
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return _selftest()
    if args.probe:
        return run_probe()
    if args.build_csvs:
        return build_csvs()
    if args.summary:
        return print_summary()
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
