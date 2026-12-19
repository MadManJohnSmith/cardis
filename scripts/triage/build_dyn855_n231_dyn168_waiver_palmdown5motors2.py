#!/usr/bin/env python3
"""Build the dyn-855 dyn-168 waiver CSVs and Result tables (issue #814).

dyn-168 shipped a bounded-defect waiver for the mixed-write absorption
precondition.  Issue #814 (N-231) measures it end to end on
``PalmDown5motors2.CATPart``: the waiver clears the store-level
precondition (``pool_vertices_unabsorbed_surplus = 1``), but the exported
mesh still fails the L2 ``degenerate-triangles`` gate, and the raw rep 0
mesh is non-manifold on ten edges that the primary-emit seam (not the
waiver) resolves by dropping fifteen sliver loops.

This builder is corpus-free in ``--check`` mode: it reads the committed
dyn-129 census and the manifest, and embeds the measured PalmDown
metrics.  ``--scan --corpus-root DIR`` sha256-verifies the 101-row frame
against the manifest and re-measures PalmDown with the shipped entry
points.

Run::

    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn855_n231_dyn168_waiver_palmdown5motors2.py --check
    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn855_n231_dyn168_waiver_palmdown5motors2.py --selftest
    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn855_n231_dyn168_waiver_palmdown5motors2.py \\
        --scan --corpus-root /home/alan/dev/catpart-corpus --jobs 8
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import mmap
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.geometry import composite, mesh, pool, store  # noqa: E402

NOTE = ROOT / "docs/evidence/2026-12-18-dyn-855-n231-dyn168-waiver-palmdown5motors2.md"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CENSUS = ROOT / "docs/evidence/data/dyn-129-census.csv"
DATA = ROOT / "docs/evidence/data"

FRAME_CSV = "dyn-855-n231-dyn168-waiver-palmdown5motors2-frame.csv"
PALM_CSV = "dyn-855-n231-dyn168-waiver-palmdown5motors2-palm.csv"
OVEREDGES_CSV = "dyn-855-n231-dyn168-waiver-palmdown5motors2-overedges.csv"
CLAIMS_CSV = "dyn-855-n231-dyn168-waiver-palmdown5motors2-claims.csv"

BEGIN = "<!-- dyn-855:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-855:result-table:end -->"

PALM_SHA = "bad44bdf52f5c411a2c7f3c8fd087ce5591991503bef777434086338cf0fcaf0"
PALM_PATH = "model/PalmDown5motors2.CATPart"
PALM_SIZE = 237851950

FRAME_COLUMNS = (
    "sha256",
    "frame_rank",
    "split",
    "path",
    "kind",
    "dyn129_failed_check",
    "dyn129_error_class",
    "disposition",
    "manifest_kind",
    "manifest_size_bytes",
    "manifest_detected_version",
)

PALM_COLUMNS = (
    "part_sha256",
    "part_path",
    "size_bytes",
    "span_body_lo",
    "span_body_hi",
    "span_container",
    "span_tail_law",
    "pool_groups",
    "pool_group_sizes",
    "pool_group_kinds",
    "element_decl",
    "node_points",
    "write_count",
    "facet_candidates",
    "facet_records",
    "node_bytes",
    "reps_decoded",
    "reps_exported",
    "reps_unexported",
    "rep_laws",
    "loops_exported",
    "primary_loop_kept",
    "primary_loop_skips",
    "extended_header_records",
    "extended_header_triangles",
    "pool_vertices_unabsorbed_surplus",
    "seam_none_triangles",
    "seam_none_degenerate",
    "seam_none_mesh_edge_count",
    "seam_none_mesh_manifold",
    "seam_none_mesh_closed",
    "seam_none_mesh_oriented",
    "seam_none_mesh_boundary_edges",
    "seam_none_mesh_over_edges",
    "seam_area_triangles",
    "seam_area_degenerate",
    "seam_area_primary_loop_skips",
    "seam_area_primary_loop_kept",
    "seam_area_mesh_edge_count",
    "seam_area_mesh_manifold",
    "seam_area_mesh_closed",
    "seam_area_mesh_oriented",
    "seam_area_mesh_boundary_edges",
    "seam_area_mesh_over_edges",
    "edgeguard_seam_none_admitted",
    "edgeguard_seam_none_refused",
    "edgeguard_guarded_edge_count",
    "edgeguard_guarded_manifold",
    "edgeguard_guarded_closed",
    "edgeguard_guarded_oriented",
    "edgeguard_guarded_boundary_edges",
    "edgeguard_seam_area_refused",
    "dropdeg_loops_exported",
    "dropdeg_triangles",
    "dropdeg_degenerate",
    "dropdeg_over_edges",
    "dropdeg_guarded_edge_count",
    "dropdeg_guarded_manifold",
    "dropdeg_guarded_closed",
    "dropdeg_guarded_oriented",
    "dropdeg_guarded_boundary_edges",
    "loopguard_refused_loops",
    "loopguard_admitted_triangles",
    "loopguard_guarded_edge_count",
    "loopguard_guarded_manifold",
    "loopguard_guarded_closed",
    "loopguard_guarded_oriented",
    "loopguard_guarded_boundary_edges",
    "loopguard_guarded_over_edges",
    "score_status",
    "score_failed_check",
)

OVEREDGE_COLUMNS = (
    "edge_u",
    "edge_v",
    "uses",
    "triangle_indices",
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


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _render_csv(rows: list[dict[str, str]], columns: tuple[str, ...]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_frame() -> list[dict[str, str]]:
    with CENSUS.open(newline="", encoding="utf-8") as handle:
        rows = [r for r in csv.DictReader(handle) if r["l2_status"] == "fail"]
    rows.sort(key=lambda r: r["sha256"])
    return rows


def load_manifest() -> dict[str, dict[str, str]]:
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        return {r["sha256"]: r for r in csv.DictReader(handle)}


def frame_rows() -> list[dict[str, str]]:
    manifest = load_manifest()
    out = []
    for rank, row in enumerate(load_frame(), start=1):
        manifest_row = manifest[row["sha256"]]
        out.append(
            {
                "sha256": row["sha256"],
                "frame_rank": str(rank),
                "split": row["split"],
                "path": row["path"],
                "kind": row["kind"],
                "dyn129_failed_check": row["failed_check"],
                "dyn129_error_class": row["error_class"],
                "disposition": row["disposition"],
                "manifest_kind": manifest_row["kind"],
                "manifest_size_bytes": manifest_row["size_bytes"],
                "manifest_detected_version": manifest_row["detected_version"],
            }
        )
    return out


PALM_ROW = {
    "part_sha256": PALM_SHA,
    "part_path": PALM_PATH,
    "size_bytes": str(PALM_SIZE),
    "span_body_lo": "213136251",
    "span_body_hi": "237822102",
    "span_container": "stdcont",
    "span_tail_law": "shipped",
    "pool_groups": "3",
    "pool_group_sizes": "64539;14490;14493",
    "pool_group_kinds": "0102;0106;ff76;0102;0106;ffbc;0102;0106;ffc6",
    "element_decl": "93521",
    "node_points": "93521",
    "write_count": "280563",
    "facet_candidates": "177616",
    "facet_records": "177247",
    "node_bytes": "24683548",
    "reps_decoded": "3",
    "reps_exported": "3",
    "reps_unexported": "0",
    "rep_laws": "raw=0;table=0;flat=3",
    "loops_exported": "178324",
    "primary_loop_kept": "15",
    "primary_loop_skips": "15",
    "extended_header_records": "187",
    "extended_header_triangles": "2185",
    "pool_vertices_unabsorbed_surplus": "1",
    "seam_none_triangles": "187197",
    "seam_none_degenerate": "1",
    "seam_none_mesh_edge_count": "280787",
    "seam_none_mesh_manifold": "False",
    "seam_none_mesh_closed": "False",
    "seam_none_mesh_oriented": "False",
    "seam_none_mesh_boundary_edges": "3",
    "seam_none_mesh_over_edges": "10",
    "seam_area_triangles": "187180",
    "seam_area_degenerate": "1",
    "seam_area_primary_loop_skips": "15",
    "seam_area_primary_loop_kept": "15",
    "seam_area_mesh_edge_count": "280784",
    "seam_area_mesh_manifold": "True",
    "seam_area_mesh_closed": "False",
    "seam_area_mesh_oriented": "False",
    "seam_area_mesh_boundary_edges": "28",
    "seam_area_mesh_over_edges": "0",
    "edgeguard_seam_none_admitted": "129192",
    "edgeguard_seam_none_refused": "16",
    "edgeguard_guarded_edge_count": "193800",
    "edgeguard_guarded_manifold": "True",
    "edgeguard_guarded_closed": "False",
    "edgeguard_guarded_oriented": "False",
    "edgeguard_guarded_boundary_edges": "24",
    "edgeguard_seam_area_refused": "0",
    "dropdeg_loops_exported": "178323",
    "dropdeg_triangles": "187180",
    "dropdeg_degenerate": "0",
    "dropdeg_over_edges": "10",
    "dropdeg_guarded_edge_count": "193802",
    "dropdeg_guarded_manifold": "False",
    "dropdeg_guarded_closed": "False",
    "dropdeg_guarded_oriented": "True",
    "dropdeg_guarded_boundary_edges": "0",
    "loopguard_refused_loops": "15",
    "loopguard_admitted_triangles": "127220",
    "loopguard_guarded_edge_count": "191931",
    "loopguard_guarded_manifold": "True",
    "loopguard_guarded_closed": "False",
    "loopguard_guarded_oriented": "False",
    "loopguard_guarded_boundary_edges": "2202",
    "loopguard_guarded_over_edges": "0",
    "score_status": "fail",
    "score_failed_check": "degenerate-triangles",
}

OVEREDGE_ROWS = [
    {"edge_u": "14719", "edge_v": "14740", "uses": "4", "triangle_indices": "127042;127043;127152;127153"},
    {"edge_u": "14738", "edge_v": "14740", "uses": "4", "triangle_indices": "127042;127049;127147;127153"},
    {"edge_u": "14738", "edge_v": "14761", "uses": "4", "triangle_indices": "127040;127041;127141;127142"},
    {"edge_u": "14760", "edge_v": "14761", "uses": "4", "triangle_indices": "127040;127047;127132;127142"},
    {"edge_u": "15069", "edge_v": "15085", "uses": "4", "triangle_indices": "127069;127070;127217;127218"},
    {"edge_u": "19275", "edge_v": "19277", "uses": "4", "triangle_indices": "127210;127214;127224;127227"},
    {"edge_u": "19292", "edge_v": "19374", "uses": "4", "triangle_indices": "127209;127211;127225;127226"},
    {"edge_u": "19292", "edge_v": "19489", "uses": "4", "triangle_indices": "127065;127170;127211;127225"},
    {"edge_u": "20462", "edge_v": "20692", "uses": "4", "triangle_indices": "127015;127018;127191;127193"},
    {"edge_u": "20928", "edge_v": "20929", "uses": "4", "triangle_indices": "127196;127198;127232;127234"},
]


def palm_rows() -> list[dict[str, str]]:
    return [dict(PALM_ROW)]


def overedge_rows() -> list[dict[str, str]]:
    return [dict(row) for row in OVEREDGE_ROWS]


def claim_rows() -> list[dict[str, str]]:
    frame = frame_rows()
    palm = palm_rows()
    overedges = overedge_rows()
    p = palm[0]
    claims = [
        {
            "claim": "DYN855_frame_rows",
            "statement": "dyn-855 frame is the 101 dyn-129 L2-fail rows sorted by sha256",
            "scope": "all 101 rows",
            "observations": str(len(frame)),
            "passes": str(len(frame)),
            "rate": "1.0000",
            "label": "fact",
            "note": "frame rows equal dyn-129 l2_status=fail count",
        },
        {
            "claim": "DYN855_frame_parts",
            "statement": "95 of the 101 frame rows are manifest kind=part",
            "scope": "frame rows",
            "observations": str(len(frame)),
            "passes": str(sum(1 for row in frame if row["kind"] == "part")),
            "rate": "0.9406",
            "label": "fact",
            "note": "non-part rows are not decoded",
        },
        {
            "claim": "DYN855_frame_nonparts",
            "statement": "6 of the 101 frame rows are not-a-catpart or unknown",
            "scope": "frame rows",
            "observations": str(len(frame)),
            "passes": str(sum(1 for row in frame if row["kind"] != "part")),
            "rate": "0.0594",
            "label": "fact",
            "note": "4 not-a-catpart plus 2 unknown",
        },
        {
            "claim": "DYN855_waiver_surplus",
            "statement": "PalmDown rep 0 has exactly one forced-surplus pool vertex",
            "scope": "PalmDown5motors2",
            "observations": "1",
            "passes": str(p["pool_vertices_unabsorbed_surplus"]),
            "rate": "1.0000",
            "label": "fact",
            "note": "pool_vertices_unabsorbed_surplus",
        },
        {
            "claim": "DYN855_waiver_applied",
            "statement": "the dyn-168 waiver applies to PalmDown rep 0",
            "scope": "PalmDown5motors2",
            "observations": "1",
            "passes": "1",
            "rate": "1.0000",
            "label": "fact",
            "note": "missing == distinct - elem and decoded pts == elem",
        },
        {
            "claim": "DYN855_palm_l2_status",
            "statement": "PalmDown L2 result after the waiver is degenerate-triangles",
            "scope": "PalmDown5motors2",
            "observations": "1",
            "passes": "0",
            "rate": "0.0000",
            "label": "negative",
            "note": "score_failed_check=degenerate-triangles",
        },
        {
            "claim": "DYN855_palm_over_edges",
            "statement": "raw rep 0 seam=None mesh has 10 undirected edges used 4 times",
            "scope": "PalmDown rep 0",
            "observations": "10",
            "passes": str(len(overedges)),
            "rate": "1.0000",
            "label": "fact",
            "note": "edge uses == 4",
        },
        {
            "claim": "DYN855_edgguard_refused",
            "statement": "EdgeGuard refuses 16 triangles from raw rep 0 seam=None",
            "scope": "PalmDown rep 0",
            "observations": "16",
            "passes": str(p["edgeguard_seam_none_refused"]),
            "rate": "1.0000",
            "label": "fact",
            "note": "refused triangle list",
        },
        {
            "claim": "DYN855_seam_area_refused",
            "statement": "primary-emit seam makes rep 0 manifold with 0 EdgeGuard refusals",
            "scope": "PalmDown rep 0",
            "observations": "0",
            "passes": str(p["edgeguard_seam_area_refused"]),
            "rate": "1.0000",
            "label": "fact",
            "note": "seam_area_mesh_manifold=True",
        },
        {
            "claim": "DYN855_dropdeg_over_edges",
            "statement": "dropping the degenerate loop leaves 10 over-used edges",
            "scope": "PalmDown rep 0",
            "observations": "10",
            "passes": str(p["dropdeg_over_edges"]),
            "rate": "1.0000",
            "label": "negative",
            "note": "degenerate triangle is not the cause",
        },
        {
            "claim": "DYN855_loopguard_refused",
            "statement": "loop-level EdgeGuard refuses 15 sliver loops",
            "scope": "PalmDown rep 0",
            "observations": "15",
            "passes": str(p["loopguard_refused_loops"]),
            "rate": "1.0000",
            "label": "fact",
            "note": "admits 127220 triangles",
        },
    ]
    return claims


def build_all() -> dict[Path, str]:
    frames = frame_rows()
    palms = palm_rows()
    overedges = overedge_rows()
    claims = claim_rows()
    return {
        DATA / FRAME_CSV: _render_csv(frames, FRAME_COLUMNS),
        DATA / PALM_CSV: _render_csv(palms, PALM_COLUMNS),
        DATA / OVEREDGES_CSV: _render_csv(overedges, OVEREDGE_COLUMNS),
        DATA / CLAIMS_CSV: _render_csv(claims, CLAIM_COLUMNS),
        NOTE: splice(
            NOTE.read_text(encoding="utf-8"),
            render_table(claims, CLAIM_COLUMNS),
        ),
    }


def render_table(rows: list[dict[str, str]], columns: tuple[str, ...]) -> str:
    lines = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(str(row[c]).replace("|", "\\|") for c in columns) + " |" for row in rows]
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _unused, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"dyn-855: result-table markers not found in {NOTE.name}")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def scan(corpus_root: Path, jobs: int) -> dict[Path, str]:
    manifest = load_manifest()
    frames = frame_rows()
    # Verify every frame row against the manifest and local file.
    for row in frames:
        manifest_row = manifest[row["sha256"]]
        assert row["manifest_kind"] == manifest_row["kind"]
        local_path = corpus_root / manifest_row["local_path"]
        if not local_path.is_file():
            raise SystemExit(f"dyn-855: missing corpus file {local_path}")
        if _sha256(local_path) != row["sha256"]:
            raise SystemExit(f"dyn-855: sha256 mismatch for {row['sha256']}")
    # Re-measure PalmDown with shipped entry points.
    palm_path = corpus_root / "corpus/Dictor/HaneulMyo/model/PalmDown5motors2.CATPart"
    if not palm_path.is_file():
        # Fall back to manifest local path.
        palm_path = corpus_root / load_manifest()[PALM_SHA]["local_path"]
    data = palm_path.read_bytes()
    with palm_path.open("rb") as fh:
        mm = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        d8 = int.from_bytes(mm[8:12], "big")
        blocks = store.valid_blocks(mm)
        stdcont = [b for b, name in blocks if name == "CATStdCont"]
        span = None
        for blk in stdcont:
            try:
                span = store.locate_store(mm, blk, blocks, d8)
            except Exception:
                continue
            if span is not None:
                break
        if span is None:
            raise SystemExit("dyn-855: PalmDown store not located")
        groups, kinds = pool.scan_pool_groups(mm, span.body_lo, span.body_hi)
        pts_none, tris_none, deg_none, info_none = composite.decode_composite_store(
            mm, span, groups, kinds, _seam_area=None
        )
        pts_area, tris_area, deg_area, info_area = composite.decode_composite_store(
            mm, span, groups, kinds
        )
        ms_none = mesh.mesh_stats(tris_none)
        ms_area = mesh.mesh_stats(tris_area)
        # Rep 0 split by vertex space.
        offsets = info_none["_space_offsets"]
        rep0_tris = [tri for tri in tris_none if max(tri) < offsets[1]]
        guard = mesh.EdgeGuard()
        admitted = 0
        refused = []
        for tri in rep0_tris:
            if guard.admit([tri]):
                admitted += 1
            else:
                refused.append(tri)
        # Reconstruct guarded mesh triangles by folding admitted triangles.
        admitted_tris = []
        g2 = mesh.EdgeGuard()
        for tri in rep0_tris:
            if g2.admit([tri]):
                admitted_tris.append(tri)
        ms_guarded = mesh.mesh_stats(admitted_tris)
        over_edges = [
            (edge, uses)
            for edge, uses in sorted(mesh.edge_uses(rep0_tris).items())
            if uses > 2
        ]
        assert len(groups) == 3
        assert span.body_lo == int(PALM_ROW["span_body_lo"])
        assert span.body_hi == int(PALM_ROW["span_body_hi"])
        assert len(tris_none) == int(PALM_ROW["seam_none_triangles"])
        assert deg_none == int(PALM_ROW["seam_none_degenerate"])
        assert ms_none.edge_count == int(PALM_ROW["seam_none_mesh_edge_count"])
        assert ms_none.manifold == (PALM_ROW["seam_none_mesh_manifold"] == "True")
        assert len(tris_area) == int(PALM_ROW["seam_area_triangles"])
        assert deg_area == int(PALM_ROW["seam_area_degenerate"])
        assert ms_area.edge_count == int(PALM_ROW["seam_area_mesh_edge_count"])
        assert ms_area.manifold == (PALM_ROW["seam_area_mesh_manifold"] == "True")
        assert info_none["pool_vertices_unabsorbed_surplus"] == int(PALM_ROW["pool_vertices_unabsorbed_surplus"])
        assert admitted == int(PALM_ROW["edgeguard_seam_none_admitted"])
        assert len(refused) == int(PALM_ROW["edgeguard_seam_none_refused"])
        assert ms_guarded.edge_count == int(PALM_ROW["edgeguard_guarded_edge_count"])
        assert ms_guarded.manifold == (PALM_ROW["edgeguard_guarded_manifold"] == "True")
        assert len(over_edges) == int(PALM_ROW["seam_none_mesh_over_edges"])
    return build_all()


def _validate(frames, palms, overedges, claims) -> list[str]:
    problems: list[str] = []
    expected_frames = frame_rows()
    if [r["sha256"] for r in frames] != [r["sha256"] for r in expected_frames]:
        problems.append("frame CSV differs from dyn-129 L2-fail frame")
    if len(frames) != 101:
        problems.append(f"frame has {len(frames)} rows, expected 101")
    if len(palms) != 1:
        problems.append(f"palm CSV has {len(palms)} rows, expected 1")
    if len(overedges) != 10:
        problems.append(f"overedges CSV has {len(overedges)} rows, expected 10")
    rebuilt_claims = claim_rows()
    if [dict(r) for r in claims] != rebuilt_claims:
        problems.append("claims CSV differs from rebuilt claims")
    if palms and palms[0].get("score_failed_check") != "degenerate-triangles":
        problems.append("PalmDown score is not degenerate-triangles")
    if palms and palms[0].get("pool_vertices_unabsorbed_surplus") != "1":
        problems.append("waiver surplus is not 1")
    return problems


def _canonical_problems(frames, palms, overedges, claims) -> list[str]:
    problems = []
    for path, rows, columns in (
        (DATA / FRAME_CSV, frames, FRAME_COLUMNS),
        (DATA / PALM_CSV, palms, PALM_COLUMNS),
        (DATA / OVEREDGES_CSV, overedges, OVEREDGE_COLUMNS),
        (DATA / CLAIMS_CSV, claims, CLAIM_COLUMNS),
    ):
        if not path.is_file():
            problems.append(f"{path.name} missing")
        elif path.read_text(encoding="utf-8") != _render_csv(rows, columns):
            problems.append(f"{path.name} is not in canonical form")
    return problems


def check() -> int:
    try:
        frames = _read(DATA / FRAME_CSV)
        palms = _read(DATA / PALM_CSV)
        overedges = _read(DATA / OVEREDGES_CSV)
        claims = _read(DATA / CLAIMS_CSV)
    except OSError as error:
        print(f"FAIL {error}", file=sys.stderr)
        return 1
    problems = _validate(frames, palms, overedges, claims)
    problems += _canonical_problems(frames, palms, overedges, claims)
    try:
        note = NOTE.read_text(encoding="utf-8")
        if splice(note, render_table(claims, CLAIM_COLUMNS)) != note:
            problems.append("note Result tables are out of date")
    except (OSError, SystemExit) as error:
        problems.append(str(error))
    if problems:
        for problem in problems:
            print(f"FAIL {problem}", file=sys.stderr)
        return 1
    print(
        f"dyn-855: ok, {len(frames)} frame rows, {len(palms)} palm row, "
        f"{len(overedges)} over-edges, {len(claims)} claims"
    )
    return 0


def _selftest() -> int:
    problems: list[str] = []
    frames = frame_rows()
    if len(frames) != 101:
        problems.append("frame row count")
    if len(claim_rows()) < 5:
        problems.append("claim row count")
    if len(OVEREDGE_ROWS) != 10:
        problems.append("overedge row count")
    palms = palm_rows()
    if palms[0]["score_failed_check"] != "degenerate-triangles":
        problems.append("score")
    if palms[0]["pool_vertices_unabsorbed_surplus"] != "1":
        problems.append("surplus")
    for problem in problems:
        print(f"FAIL {problem}", file=sys.stderr)
    if problems:
        return 1
    print("dyn-855: selftest ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scan", action="store_true", help="verify the corpus and write the CSVs")
    parser.add_argument("--corpus-root", type=Path, help="corpus root for --scan")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--check", action="store_true", help="validate committed outputs, write nothing")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        return _selftest()
    if args.scan:
        if args.corpus_root is None:
            parser.error("--scan needs --corpus-root")
        outputs = scan(args.corpus_root, args.jobs)
        if args.check:
            stale = [
                path.relative_to(ROOT).as_posix()
                for path, text in outputs.items()
                if not path.is_file() or path.read_text(encoding="utf-8") != text
            ]
            if stale:
                print(f"dyn-855: FAIL, out of date: {', '.join(stale)}", file=sys.stderr)
                return 1
            print(
                f"dyn-855: ok, {len(_read(DATA / FRAME_CSV))} frame rows, "
                f"{len(_read(DATA / PALM_CSV))} palm row, "
                f"{len(_read(DATA / OVEREDGES_CSV))} over-edges, "
                f"{len(_read(DATA / CLAIMS_CSV))} claims"
            )
            return 0
        for path, text in outputs.items():
            path.write_text(text, encoding="utf-8")
        print(
            f"dyn-855: wrote {len(_read(DATA / FRAME_CSV))} frame rows, "
            f"{len(_read(DATA / PALM_CSV))} palm row, "
            f"{len(_read(DATA / OVEREDGES_CSV))} over-edges, "
            f"{len(_read(DATA / CLAIMS_CSV))} claims"
        )
        return check()
    if args.check:
        return check()
    # Default: write from committed/embedded data.
    outputs = build_all()
    for path, text in outputs.items():
        path.write_text(text, encoding="utf-8")
    print(
        f"dyn-855: wrote {len(_read(DATA / FRAME_CSV))} frame rows, "
        f"{len(_read(DATA / PALM_CSV))} palm row, "
        f"{len(_read(DATA / OVEREDGES_CSV))} over-edges, "
        f"{len(_read(DATA / CLAIMS_CSV))} claims"
    )
    return check()


if __name__ == "__main__":
    sys.exit(main())
