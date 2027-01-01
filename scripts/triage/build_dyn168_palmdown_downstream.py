#!/usr/bin/env python3
"""dyn-168: stage-by-stage downstream probe for PalmDown5motors2.

dyn-151 located a CATStdCont store for this part (93,530 vertex records,
33 node records, a 9,305-point run) yet the part fails L2 empty-mesh.
This probe reruns the shipped import/mesh path stage by stage on that
single part and records, per stage, the counts the shipped code
actually produced, so the stage at which the geometry is lost is
pinned with file:line evidence instead of inferred from the verdict.

Stages, in pipeline order:

1. ``locator`` -- ``store.valid_blocks`` + ``store.locate_store`` over
   the CATStdCont blocks (the shipped law).
2. ``pool-decoder`` -- ``pool.scan_pool_groups`` on the located span.
3. ``facet-scan`` -- ``facets.scan_facets`` (clean path) when the pool
   is not composite-space, recording whether facet references run
   beyond the pool.
4. ``store-export`` -- ``export._export_store`` on the located span
   (the pool/facet or composite decode plus its mesh stats).
5. ``full-export`` -- ``export.export_mesh_with_faces`` (every route,
   fallbacks included) and the L2 gate scoring of
   ``catpart.fitness.runner._score_export``.

Read-only: no mesh is written. Deterministic: no timestamps, no
floats, fixed row order. Run from the repository root:

    PYTHONPATH=src python scripts/triage/build_dyn168_palmdown_downstream.py \
        --part "$HOME/dev/catpart-corpus/corpus/Dictor/HaneulMyo/model/PalmDown5motors2.CATPart" \
        --out docs/evidence/data/dyn-168-palmdown-downstream.csv
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import mmap
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from catpart.geometry import composite, export, facets, pool, store  # noqa: E402
from catpart.geometry.errors import ExportError  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PART = (
    "corpus/Dictor/HaneulMyo/model/PalmDown5motors2.CATPart"
)
DEFAULT_OUT = ROOT / "docs/evidence/data/dyn-168-palmdown-downstream.csv"

COLUMNS = ("stage", "metric", "value", "detail")


def _short(text: str, limit: int = 900) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit] + "..."


def probe(part: Path) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []

    def add(stage: str, metric: str, value: object, detail: str = "") -> None:
        rows.append(
            {
                "stage": stage,
                "metric": metric,
                "value": str(value),
                "detail": _short(detail),
            }
        )

    with part.open("rb") as fh:
        data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            add("file", "bytes", len(data), str(part))
            digest = hashlib.sha256()
            for off in range(0, len(data), 1 << 20):
                digest.update(data[off : off + (1 << 20)])
            add("file", "sha256", digest.hexdigest())

            # ---- 1 locator -------------------------------------------------
            blocks = store.valid_blocks(data)
            by_name = collections.Counter(nm for _, nm in blocks)
            add("locator", "valid_blocks", len(blocks),
                ";".join(f"{nm}:{by_name[nm]}" for nm in sorted(by_name)))
            d8_outer = int.from_bytes(data[8:12], "big") if len(data) >= 12 else 0
            add("locator", "d8_outer", d8_outer)
            stdcont = [b for b, nm in blocks if nm == "CATStdCont"]
            add("locator", "catstdcont_blocks", len(stdcont),
                ";".join(str(b) for b in stdcont))
            spans = []
            for ordinal, blk in enumerate(stdcont):
                try:
                    span = store.locate_store(data, blk, blocks, d8_outer)
                except ExportError as exc:
                    add("locator", f"stdcont_{ordinal}_error",
                        exc.error_class, exc.detail)
                    continue
                if span is None:
                    add("locator", f"stdcont_{ordinal}", "no-store")
                    continue
                spans.append((ordinal, span))
                add(
                    "locator",
                    f"stdcont_{ordinal}_span",
                    "located",
                    f"block_start={span.block_start} origin={span.origin} "
                    f"origin_kind={span.origin_kind} body_lo={span.body_lo} "
                    f"body_hi={span.body_hi} body_bytes={span.body_hi - span.body_lo} "
                    f"catalog_len={span.catalog_len} container={span.container} "
                    f"tail_law={span.tail_law}",
                )
            if not spans:
                add("locator", "verdict", "no-located-store")
                return rows

            ordinal, span = spans[0]

            # ---- 2 pool decoder --------------------------------------------
            try:
                groups, kinds = pool.scan_pool_groups(
                    data, span.body_lo, span.body_hi
                )
            except ExportError as exc:
                add("pool-decoder", "error", exc.error_class, exc.detail)
                groups, kinds = [], []
            kind_counts = collections.Counter(k.hex() for k in kinds)
            flat = [v for g in groups for v in g.vertices]
            add("pool-decoder", "wrapper_kinds", len(kinds),
                ";".join(f"{k}:{kind_counts[k]}" for k in sorted(kind_counts)))
            add("pool-decoder", "pool_groups", len(groups),
                ";".join(
                    f"@{g.offset}:count={g.count_field}" for g in groups
                ))
            add("pool-decoder", "pool_vertices", len(flat))
            add("pool-decoder", "has_composite_space",
                pool.has_composite_space(kinds))

            # ---- 3 facet scan (clean path only) ----------------------------
            is_composite = pool.has_composite_space(kinds)
            if not is_composite and flat:
                scan = facets.scan_facets(
                    data, span.body_lo, span.body_hi, clean_store=True
                )
                beyond = max(
                    (max(rec.refs, default=-1) for rec in scan.records),
                    default=-1,
                )
                add("facet-scan", "candidates", scan.candidates)
                add("facet-scan", "records", len(scan.records))
                add("facet-scan", "unresolved_candidates",
                    scan.unresolved_candidates)
                add("facet-scan", "skipped_markers",
                    ";".join(
                        f"0x{m:02x}:{n}"
                        for m, n in sorted(scan.skipped_markers.items())
                    ))
                add("facet-scan", "max_ref", beyond)
                add("facet-scan", "refs_beyond_pool", beyond >= len(flat),
                    f"max_ref {beyond} vs pool size {len(flat)}")
            elif is_composite:
                add("facet-scan", "skipped", "composite-space",
                    "clean facet scan not run; composite decode is the "
                    "store-export stage")
            else:
                add("facet-scan", "skipped", "no-pool-vertices")

            # Raw vertex-record census of the located body (dyn-151 law,
            # for the locator->decoder delta): every 05 08 01 record.
            vrec = len(
                store.find_all(data, pool.VREC, span.body_lo, span.body_hi)
            )
            add("pool-decoder", "vertex_records_in_body", vrec,
                "05 08 01 records in [body_lo, body_hi), located span only")

            # ---- 4 store export (decoder -> graph -> mesh stats) -----------
            try:
                summary, vertices, triangles = export._export_store(
                    data, span, ordinal
                )
            except ExportError as exc:
                add("store-export", "error_class", exc.error_class, exc.detail)
                add("store-export", "verdict", "raised")
            except Exception as exc:  # noqa: BLE001 - probe boundary
                add("store-export", "crash", type(exc).__name__, str(exc))
            else:
                add("store-export", "verdict", "exported")
                add("store-export", "vertex_count", summary["vertex_count"])
                add("store-export", "triangle_count",
                    summary["triangle_count"])
                add("store-export", "pool_group_count",
                    summary.get("pool_group_count", ""))
                add("store-export", "facet_candidate_count",
                    summary.get("facet_candidate_count", ""))
                add("store-export", "facet_record_count",
                    summary.get("facet_record_count", ""))
                mesh_block = summary.get("mesh") or {}
                add("graph", "mesh_stats",
                    ";".join(
                        f"{k}={mesh_block.get(k)}"
                        for k in ("edge_count", "manifold", "closed",
                                  "oriented", "boundary_edge_count")
                    ))
                add("graph", "warnings",
                    ";".join(w["class"] for w in summary.get("warnings") or []))
                comp = summary.get("composite") or {}
                if comp:
                    add("graph", "composite_block",
                        ";".join(f"{k}={comp[k]}" for k in sorted(comp)
                                 if isinstance(comp[k], (int, str, bool))))

            # Composite decode direct probe (only when routed there and
            # the grouped export raised) -- names the specific gap.
            if is_composite:
                try:
                    points, triangles, degenerate, info = (
                        composite.decode_composite_store(
                            data, span, groups, kinds
                        )
                    )
                except ExportError as exc:
                    add("composite-decode", "error_class",
                        exc.error_class, exc.detail)
                except Exception as exc:  # noqa: BLE001 - probe boundary
                    add("composite-decode", "crash", type(exc).__name__,
                        str(exc))
                else:
                    add("composite-decode", "points", len(points))
                    add("composite-decode", "triangles", len(triangles))
                    add("composite-decode", "degenerate", degenerate)
                    add("composite-decode", "info",
                        ";".join(f"{k}={info[k]}" for k in sorted(info)
                                 if isinstance(info[k], (int, str, bool))))

            # ---- 4b mixed-write absorption (the final composite gate) ----
            # Replicates the absorption precondition of
            # composite._decode_mixedwrite (composite.py:4606-4639) per
            # rep, naming any pool vertex no decoded rep region re-lists.
            if is_composite:
                import struct as _struct

                nodes = composite._scan_token_nodes(
                    data, span.body_lo, span.body_hi
                )
                rep_nodes = composite._rep_node_positions(nodes, groups)
                add("mixedwrite-absorption", "token_nodes", len(nodes))
                decoded: dict[int, dict] = {}
                pool_by_node = {}
                for k, node in enumerate(rep_nodes):
                    if node is not None and node not in pool_by_node:
                        pool_by_node[node] = k
                for npos, payload, c1, _c2 in nodes:
                    counts_end = composite._token_counts_end(payload)
                    if counts_end is None:
                        continue
                    k = pool_by_node.get(npos)
                    node_poolv = (
                        list(groups[k].vertices) if k is not None else []
                    )
                    law, elements, pts, region_end_rel, wc, failure = (
                        composite._decode_node_mixedwrite(
                            payload, c1, counts_end, node_poolv
                        )
                    )
                    if law is not None:
                        decoded[npos] = {
                            "law": law,
                            "pts": pts,
                            "elem": c1,
                            "elements": elements,
                            "region_end": npos + 4 + region_end_rel,
                            "write_count": wc,
                        }
                    else:
                        add("mixedwrite-absorption", f"node@{npos}",
                            "undecoded", failure)
                add("mixedwrite-absorption", "distinct_pool_vertices",
                    len(set(flat)),
                    f"flat pool vertices {len(flat)} (with duplicates)")
                all_pts = [set(d["pts"]) for d in decoded.values()]
                for k, g in enumerate(groups):
                    node = rep_nodes[k]
                    rep = decoded.get(node) if node is not None else None
                    distinct = set(g.vertices)
                    if rep is None:
                        add("mixedwrite-absorption", f"rep{k}",
                            "no-decoded-rep",
                            f"group@{g.offset} count={g.count_field} "
                            f"node={node} distinct={len(distinct)}")
                        continue
                    missing = sorted(distinct - set(rep["pts"]))
                    add(
                        "mixedwrite-absorption",
                        f"rep{k}",
                        f"law={rep['law']} elem={rep['elem']} "
                        f"pts={len(rep['pts'])} distinct={len(distinct)} "
                        f"missing={len(missing)}",
                        f"group@{g.offset} node={node} "
                        f"region_end={rep['region_end']} "
                        f"write_count={rep['write_count']}",
                    )
                    for v in missing:
                        walk_idx = [
                            i for i, pv in enumerate(g.vertices) if pv == v
                        ]
                        packed = pool.VREC + _struct.pack("<fff", *v)
                        occ = store.find_all(
                            data, packed, span.body_lo, span.body_hi
                        )
                        occ_file = store.find_all(
                            data, packed, 0, len(data)
                        )
                        tol = composite._tol_match(v, rep["pts"])
                        in_other_reps = sum(
                            1 for s in all_pts if v in s
                        )
                        in_other_groups = [
                            j
                            for j, og in enumerate(groups)
                            if j != k and v in set(og.vertices)
                        ]
                        add(
                            "mixedwrite-absorption",
                            f"rep{k}_missing_vertex",
                            f"pool_walk_indices={walk_idx}",
                            f"x={v[0]!r} y={v[1]!r} z={v[2]!r} "
                            f"tol_best_rel={tol!r} "
                            f"(NOISE_REL={composite.NOISE_REL}) "
                            f"vrec_occurrences_in_body={len(occ)} "
                            f"occ_offsets={occ[:10]} "
                            f"vrec_occurrences_in_file={len(occ_file)} "
                            f"in_decoded_reps={in_other_reps} "
                            f"in_other_pool_groups={in_other_groups}",
                        )

            # ---- 4b-shadow waiver shadow ---------------------------------
            # Shadow only (nothing exported): if the sole uncovered pool
            # vertex of a rep were excepted from absorption, would the
            # rep's own gates (M2b refs, triangulation) pass? Mirrors
            # composite.py:4688-4721 per rep on the decoded regions.
            if is_composite:
                from catpart.geometry import mesh as _mesh

                scanned_positions = [npos for npos, _p, _c1, _c2 in nodes]
                for k, g in enumerate(groups):
                    node = rep_nodes[k]
                    rep = decoded.get(node) if node is not None else None
                    if rep is None:
                        continue
                    missing = sorted(set(g.vertices) - set(rep["pts"]))
                    walk = list(g.vertices)
                    order_preserving = (
                        [v for v in walk if v not in set(missing)]
                        == list(rep["pts"])
                    )
                    add(
                        "shadow-waiver",
                        f"rep{k}_alignment",
                        f"pts_eq_pool_minus_missing={order_preserving}",
                        f"walk={len(walk)} pts={len(rep['pts'])} "
                        f"missing={len(missing)}",
                    )
                    nxt_candidates = [
                        p for p in scanned_positions if p > node
                    ]
                    nxt = min(nxt_candidates) if nxt_candidates else span.body_hi
                    records, n_hdrs = composite.parse_strip_records(
                        data, rep["region_end"], nxt, rep["elem"],
                        elements=rep["elements"],
                    )
                    ext_k, ext_cands = composite.parse_extended_facet_records(
                        data, rep["region_end"], nxt, rep["elem"],
                        elements=rep["elements"],
                        shipped_spans=composite._short_record_spans(
                            data, nxt, records
                        ),
                    )
                    grefs = [
                        r
                        for _o, mk, _n, _c, refs, _w in records
                        if mk in composite.GATED
                        for r in refs
                    ]
                    grefs += [r for rec in ext_k for r in rec.refs]
                    add(
                        "shadow-waiver",
                        f"rep{k}_refs",
                        f"gated_refs={len(grefs)} "
                        f"max_ref={max(grefs) if grefs else -1} "
                        f"elem={rep['elem']} "
                        f"distinct_refs={len(set(grefs))} "
                        f"records={len(records)} ext_records={len(ext_k)} "
                        f"candidates={n_hdrs + ext_cands}",
                        f"territory=[{rep['region_end']}, {nxt})",
                    )
                    tri_k, deg_k, stats_k = composite._triangulate(
                        rep["elements"], records, extended=ext_k
                    )
                    mstats = _mesh.mesh_stats(list(tri_k))
                    add(
                        "shadow-waiver",
                        f"rep{k}_triangulation",
                        f"triangles={len(tri_k)} degenerate={deg_k} "
                        f"manifold={mstats.manifold} closed={mstats.closed} "
                        f"boundary_edges={mstats.boundary_edges} "
                        f"loops_exported={stats_k.get('loops_exported')} "
                        f"loops_curve_entry={stats_k.get('loops_curve_entry')}",
                    )

            # ---- 4c surface fallback census ------------------------------
            from catpart.geometry import surface as _surface

            sres = _surface.scan_part(data)
            add(
                "fallback",
                "surface_scan",
                f"candidates={sres.candidates} decoded={sres.decoded} "
                f"evaluable={sres.evaluable} tessellated={sres.tessellated} "
                f"refused={sres.refused} e5_candidates={sres.e5_candidates} "
                f"e5_evaluable={sres.e5_evaluable} "
                f"points={sres.points} vertices={len(sres.vertices)} "
                f"triangles={len(sres.triangles)}",
            )

            # ---- 5 full export + L2 scoring --------------------------------
            try:
                summary, vertices, triangles, _groups = (
                    export.export_mesh_with_faces(data)
                )
            except ExportError as exc:
                add("full-export", "error_class", exc.error_class, exc.detail)
                add("full-export", "verdict", "raised")
                add("mesh", "l2_failed_check", "",
                    "export raised; L2 records error_class, no mesh")
            except Exception as exc:  # noqa: BLE001 - probe boundary
                add("full-export", "crash", type(exc).__name__, str(exc))
            else:
                add("full-export", "verdict", "exported")
                add("mesh", "vertex_count", summary["vertex_count"])
                add("mesh", "triangle_count", summary["triangle_count"])
                add("mesh", "len_vertices", len(vertices))
                add("mesh", "len_triangles", len(triangles))
                add("mesh", "warnings",
                    ";".join(w["class"] for w in summary.get("warnings") or []))
                from catpart.fitness.runner import _score_export

                scored = _score_export(summary)
                add("mesh", "l2_status", scored["status"])
                add("mesh", "l2_failed_check", scored["failed_check"] or "")
            return rows
        finally:
            data.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--part", type=Path, default=None,
                        help="path to PalmDown5motors2.CATPart")
    parser.add_argument("--corpus-root", type=Path, default=None,
                        help="corpus root (default: ~/dev/catpart-corpus)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    part = args.part
    if part is None:
        root = args.corpus_root or Path.home() / "dev" / "catpart-corpus"
        part = root / DEFAULT_PART
    rows = probe(part)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} rows to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
