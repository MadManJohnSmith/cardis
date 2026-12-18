#!/usr/bin/env python3
"""dyn-817: evaluate the composite UV elements on the part's decoded surfaces (#922).

#50 closed 12 Dev composite parts at the Phase-4 close, among them the "UV
family": composite stores whose list node carries, after the two counts,
the field ``01 00 01 0k`` and ``element_count * k`` f32 values per element
(the dyn-30 attribute header; ``docs/evidence/2026-12-07-mesh-gap-fix.md``).
#50's reading was that those values are surface parameters, so "a surface
evaluation would be required".  ``catpart.geometry.surface.evaluate`` now
evaluates decoded B-spline surfaces.  This probe asks, per part:

1. Does the part carry UV elements (an attribute-header list node) and
   decoded exact surfaces (``surface.decode_exact_surfaces``)?
2. For every WRITTEN element (a table slot with stored coordinates), is
   there a decoded surface ``S`` with ``|S(u, v) - p| <= 1e-3 * diag(S)``
   (the tessellator's chord tolerance, ``surface.TOLERANCE_FRACTION``)?
   Four readings of the pair are tried: raw ``(u, v)``, swapped
   ``(v, u)``, and both mapped from ``[0, 1]`` onto the surface's knot
   domain.  Candidate surfaces are those whose control-point bounding box
   contains ``p`` within the same tolerance (convex-hull property).
3. A loop "binds" to a surface when every written element of the loop
   matches that surface under one reading; its skip slots (curve entries,
   no stored coordinates) are then placed at ``S(u, v)``.  The loops whose
   every reference is placed (written, or a skip slot of a bound loop) are
   triangulated under the shipped strip/fan law
   (``composite._loop_triangles``) and tested with ``mesh.mesh_stats``.
   The written-only loops give the reference mesh.
4. Diagnostic (not a surface evaluation): per facet record, is the UV
   attribute an exact affine function of the written coordinates (max
   residual <= 1e-6 over at least 4 written references)?  The positive
   control of step 2 is ``surfaces_corner_ok``: the evaluator, wired as
   here, reproduces each surface's first control point at its domain
   corner.

Inputs: the 12 Dev rows of ``docs/evidence/data/stage13-membership.csv``
with ``family == composite-failclosed`` (the Phase-4 composite class;
#50's other 4 rows are held-out and are filtered out before anything is
read), the manifest's ``local_path`` and sha256, and the L2 status of
today's frame (``dyn-129-census.csv`` lists the frame's failures; a part
absent from it passed).  Each file is sha256-verified
before it is parsed.  No held-out file is opened (ADR-0005).

Output: ``docs/evidence/data/dyn-817-uv-surface-eval.csv``.

Run::

    PYTHONPATH=src python scripts/triage/probe_dyn817_uv_surface_eval.py \\
        --corpus-root DIR            # write the CSV
    PYTHONPATH=src python scripts/triage/probe_dyn817_uv_surface_eval.py \\
        --corpus-root DIR --check    # recompute, compare, write nothing

``--corpus-root`` defaults to ``$CATPART_CORPUS_ROOT``; the directory holds
the manifest's ``local_path`` (``corpus/...``).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import math
import os
import statistics
import struct
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.geometry import composite, export, mesh, surface  # noqa: E402
from catpart.geometry.errors import ExportError  # noqa: E402

DATA = ROOT / "docs/evidence/data"
MEMBERSHIP = DATA / "stage13-membership.csv"
CENSUS = DATA / "dyn-129-census.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
OUT = DATA / "dyn-817-uv-surface-eval.csv"

#: Match tolerance: a fraction of the surface's control-net bbox diagonal.
MATCH_REL = surface.TOLERANCE_FRACTION
#: Affine-fit residual bound (f32 values near 0.5 carry ~6e-8 of noise).
AFFINE_TOL = 1e-6
#: Fewest distinct written references a record needs for the affine fit.
AFFINE_MIN_REFS = 4
READINGS = ("raw", "swap", "norm", "norm_swap")
#: Short facet markers the exporter emits (composite.EXPORTED_SHORT_MARKERS).
SHORT_MARKERS = composite.EXPORTED_SHORT_MARKERS

FIELDS = (
    "sha256",
    "local_path",
    "p50_subfamily",
    "l2_today",
    "token_nodes",
    "attr_nodes",
    "attr_components",
    "elements",
    "written",
    "skip_slots",
    "surfaces_a5",
    "surfaces_e5",
    "surfaces_corner_ok",
    "surfaces_in_store_span",
    "written_with_candidate",
    "matched_raw",
    "matched_swap",
    "matched_norm",
    "matched_norm_swap",
    "median_rel_dist_best",
    "loops",
    "loops_with_skip",
    "loops_bound",
    "skip_slots_placed",
    "eval_triangles",
    "eval_manifold",
    "eval_closed",
    "written_only_triangles",
    "written_only_manifold",
    "records_affine_testable",
    "records_affine_fit",
    "records_attr_constant",
    "affine_fit_written_refs",
    "affine_scale_median",
    "skip_slots_in_affine_records",
    "verdict",
)


def _read_rows(path: Path) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def population() -> list[dict[str, str]]:
    """The 12 Dev composite rows of #50, joined to the manifest and today's L2."""
    manifest = {row["sha256"]: row for row in _read_rows(MANIFEST)}
    census = {row["sha256"]: row for row in _read_rows(CENSUS)}
    rows = []
    for row in _read_rows(MEMBERSHIP):
        if row["family"] != "composite-failclosed" or row["split"] != "dev":
            continue
        entry = manifest[row["sha256"]]
        if entry["split"] != "dev":
            raise SystemExit(f"{row['sha256'][:12]}: manifest split is not dev")
        rows.append(
            {
                "sha256": row["sha256"],
                "local_path": entry["local_path"],
                # dyn-129 lists only the failures of the frame's run.
                "l2_today": census.get(row["sha256"], {}).get("l2_status") or "pass",
            }
        )
    if len(rows) != 12:
        raise SystemExit(f"expected #50's 12 Dev composite parts, found {len(rows)}")
    return sorted(rows, key=lambda r: r["sha256"])


def _store_spans(data) -> list[tuple[int, int]]:
    """The nested-store spans the exporter visits (its own locator)."""
    spans: list[tuple[int, int]] = []
    try:
        export._export_store_data(data, spans)
    except ExportError:
        pass
    return spans


def _attribute_nodes(data):
    """Every token node carrying the ``01 00 01 0k`` attribute header."""
    nodes = composite._scan_token_nodes(data, 0, len(data))
    found = []
    for pos, payload, c1, _c2 in nodes:
        counts_end = composite._token_counts_end(payload)
        if counts_end is None:
            continue
        head = payload[counts_end : counts_end + 4]
        if len(head) < 4 or head[:3] != composite.ATTRIBUTE_HEADER or head[3] not in (1, 2):
            continue
        k = head[3]
        decoded = composite._attribute_table_decode(payload, c1, ())
        if decoded is None:
            continue
        values = struct.unpack_from(f"<{c1 * k}f", payload, counts_end + 4)
        attrs = [values[i * k : (i + 1) * k] for i in range(c1)]
        found.append((pos, c1, k, decoded[0], attrs))
    return len(nodes), found


class _Surf:
    """One decoded surface, prepared for repeated evaluation."""

    def __init__(self, s: surface.DecodedBSplineSurface):
        self.poles = [list(row) for row in s.control_points]
        self.ku = s.u_knot_vector
        self.kv = s.v_knot_vector
        self.du = s.u_degree
        self.dv = s.v_degree
        self.weights = None if s.weights is None else [list(r) for r in s.weights]
        self.udom = s.u_domain
        self.vdom = s.v_domain
        self.diag = surface._diagonal(s.bbox)
        self.tol = MATCH_REL * self.diag

    def params(self, pair, reading):
        u, v = (pair[0], pair[-1]) if reading in ("raw", "norm") else (pair[-1], pair[0])
        if reading.startswith("norm"):
            u = self.udom[0] + u * (self.udom[1] - self.udom[0])
            v = self.vdom[0] + v * (self.vdom[1] - self.vdom[0])
        su = 1e-9 * max(1.0, abs(self.udom[1] - self.udom[0]))
        sv = 1e-9 * max(1.0, abs(self.vdom[1] - self.vdom[0]))
        if not (self.udom[0] - su <= u <= self.udom[1] + su):
            return None
        if not (self.vdom[0] - sv <= v <= self.vdom[1] + sv):
            return None
        return min(max(u, self.udom[0]), self.udom[1]), min(max(v, self.vdom[0]), self.vdom[1])

    def at(self, uv):
        return surface.evaluate(
            self.poles, self.ku, self.kv, uv[0], uv[1], self.du, self.dv, self.weights
        )


def _corner_ok(s: surface.DecodedBSplineSurface) -> bool:
    """Positive control: the evaluator reproduces the first control point at
    the domain's first corner (clamped lanes interpolate their corners)."""
    prepared = _Surf(s)
    q = prepared.at((prepared.udom[0], prepared.vdom[0]))
    p = s.control_points[0][0]
    return math.dist(q, p) <= 1e-9 * max(prepared.diag, 1.0)


def _loops(data, spans, element_count, elements):
    """``(record_id, kind, refs)`` per loop, short and extended records."""
    loops = []
    record_refs = []
    for lo, hi in spans:
        records = composite.parse_strip_records(data, lo, hi, element_count, elements)[0]
        for off, mk, _normal, counts, refs, _w in records:
            if mk not in SHORT_MARKERS:
                continue
            o = 0
            for c in counts:
                loops.append((off, mk, tuple(refs[o : o + c])))
                o += c
            record_refs.append(tuple(refs))
        extended = composite.parse_extended_facet_records(
            data, lo, hi, element_count, elements
        )[0]
        for rec in extended:
            for j in range(0, 3 * rec.triangles, 3):
                loops.append((rec.offset, 0x42, tuple(rec.refs[j : j + 3])))
            o = 3 * rec.triangles
            for index, c in enumerate(rec.counts):
                kind = 0x42 if index < rec.strips else 0x4C
                loops.append((rec.offset, kind, tuple(rec.refs[o : o + c])))
                o += c
            record_refs.append(tuple(rec.refs))
    return loops, record_refs


def _mesh(loops, positions):
    """Triangulate every loop whose references are all placed."""
    triangles = []
    for _rid, kind, refs in loops:
        if len(refs) < 3 or any(positions.get(r) is None for r in refs):
            continue
        points = {r: positions[r] for r in refs}
        tris, _deg = composite._loop_triangles(kind, list(refs), points)
        triangles.extend(tris)
    stats = mesh.mesh_stats(triangles)
    return len(triangles), stats.manifold, stats.closed and bool(triangles)


def _affine(record_refs, elements, attrs):
    """Records whose UV attribute is an exact affine map of the written xyz."""
    testable = fit = constant = refs_in_fit = 0
    scales = []
    skips_in_fit: set[int] = set()
    for refs in record_refs:
        written = sorted({r for r in refs if r < len(elements) and elements[r][1] is not None})
        if len(written) < AFFINE_MIN_REFS:
            continue
        pts = np.array([elements[r][1] for r in written], dtype=float)
        if np.linalg.matrix_rank(pts - pts.mean(axis=0), tol=1e-9) < 2:
            continue
        testable += 1
        design = np.c_[pts, np.ones(len(written))]
        ok = True
        scale = None
        for comp in range(len(attrs[0])):
            y = np.array([attrs[r][comp] for r in written], dtype=float)
            coef, *_ = np.linalg.lstsq(design, y, rcond=None)
            if float(np.abs(design @ coef - y).max()) > AFFINE_TOL:
                ok = False
                break
            scale = max(scale or 0.0, float(np.linalg.norm(coef[:3])))
        if ok and scale < 1e-9:
            # Every component constant over the record: a trivial fit.
            constant += 1
        elif ok:
            fit += 1
            refs_in_fit += len(written)
            scales.append(scale)
            skips_in_fit.update(
                r for r in refs if r < len(elements) and elements[r][1] is None
            )
    median = f"{statistics.median(scales):.4g}" if scales else ""
    return testable, fit, constant, refs_in_fit, median, len(skips_in_fit)


def probe_part(row, data) -> dict:
    out = {key: "" for key in FIELDS}
    out.update(sha256=row["sha256"], local_path=row["local_path"], l2_today=row["l2_today"])
    token_nodes, attr_nodes = _attribute_nodes(data)
    surfaces = surface.decode_exact_surfaces(data)
    out["token_nodes"] = token_nodes
    out["attr_nodes"] = len(attr_nodes)
    out["surfaces_a5"] = sum(1 for s in surfaces if s.source_family == "a5-03-34")
    out["surfaces_e5"] = sum(1 for s in surfaces if s.source_family == "e5-0xe7")
    out["surfaces_corner_ok"] = sum(1 for s in surfaces if _corner_ok(s))
    if row["sha256"].startswith("bad44bdf"):
        out["p50_subfamily"] = "bad44bdf-residue"
    elif attr_nodes:
        out["p50_subfamily"] = "uv-attribute"
    else:
        out["p50_subfamily"] = "stage12-recovered"
    if len(attr_nodes) != 1:
        out["verdict"] = "no-uv-elements" if not attr_nodes else "multi-node-not-probed"
        return out
    _pos, c1, k, elements, attrs = attr_nodes[0]
    written = [i for i, (_v, p) in enumerate(elements) if p is not None]
    out.update(
        attr_components=k,
        elements=c1,
        written=len(written),
        skip_slots=c1 - len(written),
    )
    spans = _store_spans(data)
    out["surfaces_in_store_span"] = sum(
        1 for s in surfaces if any(lo <= s.source_offset < hi for lo, hi in spans)
    )
    loops, record_refs = _loops(data, spans, c1, elements)
    positions = {i: elements[i][1] for i in written}
    base = _mesh(loops, positions)
    out["loops"] = len(loops)
    out["loops_with_skip"] = sum(
        1 for _r, _k, refs in loops if any(elements[r][1] is None for r in refs if r < c1)
    )
    out["written_only_triangles"], out["written_only_manifold"], _ = base
    testable, fit, constant, refs_in_fit, scale, skips_in_fit = _affine(
        record_refs, elements, attrs
    )
    out["records_affine_testable"] = testable
    out["records_affine_fit"] = fit
    out["records_attr_constant"] = constant
    out["affine_fit_written_refs"] = refs_in_fit
    out["affine_scale_median"] = scale
    out["skip_slots_in_affine_records"] = skips_in_fit
    if not surfaces:
        out.update(
            written_with_candidate=0,
            loops_bound=0,
            skip_slots_placed=0,
            eval_triangles=base[0],
            eval_manifold=base[1],
            eval_closed=base[2],
            verdict="no-decoded-surface",
        )
        return out
    surfs = [_Surf(s) for s in surfaces]
    lo = np.array([[s.bbox[0], s.bbox[1], s.bbox[2]] for s in surfaces])
    hi = np.array([[s.bbox[3], s.bbox[4], s.bbox[5]] for s in surfaces])
    tol = np.array([s.tol for s in surfs])[:, None]
    matched = {reading: {} for reading in READINGS}
    best_rel = {reading: [] for reading in READINGS}
    with_candidate = 0
    for i in written:
        p = np.array(elements[i][1])
        cands = np.nonzero(np.all((lo - tol <= p) & (p <= hi + tol), axis=1))[0]
        if len(cands) == 0:
            continue
        with_candidate += 1
        for reading in READINGS:
            hits = set()
            best = None
            for j in cands:
                uv = surfs[j].params(attrs[i], reading)
                if uv is None:
                    continue
                q = surfs[j].at(uv)
                dist = float(np.linalg.norm(np.array(q) - p))
                rel = dist / surfs[j].diag if surfs[j].diag > 0 else float("inf")
                best = rel if best is None or rel < best else best
                if dist <= surfs[j].tol:
                    hits.add(int(j))
            if hits:
                matched[reading][i] = hits
            if best is not None:
                best_rel[reading].append(best)
    out["written_with_candidate"] = with_candidate
    for reading in READINGS:
        out[f"matched_{reading}"] = len(matched[reading])
    medians = [statistics.median(v) for v in best_rel.values() if v]
    out["median_rel_dist_best"] = f"{min(medians):.3g}" if medians else ""
    best_reading = max(READINGS, key=lambda r: len(matched[r]))
    hits = matched[best_reading]
    placed = dict(positions)
    bound = 0
    for _rid, _kind, refs in loops:
        refs_w = [r for r in refs if r < c1 and elements[r][1] is not None]
        refs_s = [r for r in refs if r < c1 and elements[r][1] is None]
        if not refs_s or not refs_w or any(r not in hits for r in refs_w):
            continue
        common = set.intersection(*(hits[r] for r in refs_w))
        if not common:
            continue
        j = min(common)
        bound += 1
        for r in refs_s:
            uv = surfs[j].params(attrs[r], best_reading)
            if uv is not None:
                placed[r] = surfs[j].at(uv)
    evaluated = _mesh(loops, placed)
    out["loops_bound"] = bound
    out["skip_slots_placed"] = len(placed) - len(positions)
    out["eval_triangles"], out["eval_manifold"], out["eval_closed"] = evaluated
    if hits and bound and evaluated[1] and evaluated[0] > base[0]:
        out["verdict"] = "positive"
    elif not hits:
        out["verdict"] = "uv-not-surface-parameters"
    else:
        out["verdict"] = "partial-match-no-mesh-gain"
    return out


def run(corpus_root: Path) -> str:
    rows = []
    for row in population():
        path = corpus_root / row["local_path"]
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise SystemExit(f"{row['sha256'][:12]}: sha256 mismatch at {path}")
        result = probe_part(row, data)
        print(
            f"{row['sha256'][:12]} {result['p50_subfamily']:18} {result['verdict']}",
            file=sys.stderr,
            flush=True,
        )
        rows.append(result)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def summary(text: str) -> list[str]:
    """The note's prose figures, recomputed from the CSV text."""
    rows = list(csv.DictReader(io.StringIO(text)))

    def total(field, subset):
        return sum(int(r[field]) for r in subset if r[field] != "")

    uv = [r for r in rows if r["p50_subfamily"] == "uv-attribute"]
    with_surf = [r for r in uv if int(r["surfaces_a5"]) + int(r["surfaces_e5"]) > 0]
    verdicts: dict[str, int] = {}
    for r in rows:
        verdicts[r["verdict"]] = verdicts.get(r["verdict"], 0) + 1
    matched = sum(total(f"matched_{reading}", with_surf) for reading in READINGS)
    return [
        f"parts {len(rows)}; L2 pass today {sum(r['l2_today'] == 'pass' for r in rows)}",
        "verdicts " + ", ".join(f"{k} {v}" for k, v in sorted(verdicts.items())),
        f"uv parts {len(uv)}; with decoded surfaces {len(with_surf)}",
        f"surfaces on uv parts {total('surfaces_a5', with_surf) + total('surfaces_e5', with_surf)}"
        f" (corner control ok {total('surfaces_corner_ok', with_surf)})",
        f"written elements on uv+surface parts {total('written', with_surf)};"
        f" with a bbox candidate {total('written_with_candidate', with_surf)};"
        f" matched (all four readings) {matched}",
        f"loops on uv+surface parts {total('loops', with_surf)};"
        f" with skip {total('loops_with_skip', with_surf)}; bound {total('loops_bound', with_surf)}",
        f"affine: testable {total('records_affine_testable', uv)},"
        f" fit {total('records_affine_fit', uv)}, constant {total('records_attr_constant', uv)},"
        f" skip slots in fit records {total('skip_slots_in_affine_records', uv)}"
        f" of {total('skip_slots', uv)}",
    ]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", default=os.environ.get("CATPART_CORPUS_ROOT"))
    parser.add_argument("--check", action="store_true", help="recompute and compare; write nothing")
    args = parser.parse_args(argv)
    if not args.corpus_root:
        print("dyn-817: needs --corpus-root or CATPART_CORPUS_ROOT (Dev corpus)", file=sys.stderr)
        return 2
    text = run(Path(args.corpus_root))
    if args.check:
        committed = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if committed != text:
            print(f"dyn-817: {OUT.relative_to(ROOT)} differs from the recomputation", file=sys.stderr)
            return 1
        print("\n".join(summary(text)))
        print("dyn-817: CSV reproduces")
        return 0
    print("\n".join(summary(text)))
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
