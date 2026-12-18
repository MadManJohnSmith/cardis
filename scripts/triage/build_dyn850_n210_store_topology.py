#!/usr/bin/env python3
"""Build the dyn-850 store-present topology CSVs and Result table (issue #808).

The frame is the seven Dev parts of the #808 list: the five
``empty-geometry-store`` rows and two ``missing-geometry-store`` rows whose
``dyn-129-census.csv`` disposition is ``store-ausente`` and whose strongest
dyn-151 evidence is ``topology`` (``04 04 fd ff`` node records, no pool, no
vertex record).

``--scan --corpus-root DIR`` sha256-verifies each part against the manifest
and:

* recomputes the dyn-151 candidate spans (located store bodies, self-named
  catalogs, outer wrapper), lists the node-record offsets and classes, and
  writes one row per node record to ``dyn-850-n210-nodes.csv``;
* counts valid ``01 06`` pool groups over the candidate spans, the
  ``CATSeeBodyCont`` block and the whole file, tests whether any
  ``CATSeeBodyCont`` block locates a store or yields a see-body mesh, and
  runs the shipped exporter to record its L2 error and triangle count;
* writes the per-part verdict/reason/reopen row to
  ``dyn-850-n210-store-topology.csv`` and fills the Result table.

``--check`` reads the three committed CSVs only and validates the frame,
the per-part counts against dyn-129/dyn-151, the node rows, and the table.

Run::

    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn850_n210_store_topology.py \\
        --scan --corpus-root /home/alan/dev/catpart-corpus
    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn850_n210_store_topology.py --check
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import importlib.util
import io
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.geometry import face_gp, facets, seebody_gp, store  # noqa: E402
from catpart.geometry.errors import ExportError  # noqa: E402
from catpart.geometry.export import build_export  # noqa: E402

NOTE = ROOT / "docs/evidence/2026-12-17-dyn-850-n210-store-topology.md"
CSV = ROOT / "docs/evidence/data/dyn-850-n210-store-topology.csv"
NODES_CSV = ROOT / "docs/evidence/data/dyn-850-n210-nodes.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CENSUS = ROOT / "docs/evidence/data/dyn-129-census.csv"
PROBES = ROOT / "docs/evidence/data/dyn-151-store-probes.csv"
BEGIN = "<!-- dyn-850:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-850:result-table:end -->"

PARTS = (
    "3590d6f9f029e8f81d9fdf9cd4ea9790a36e4bedd54fd0137ed4c79af841b8b7",
    "540d2d33d9e9a3c70a74fd9af8d6051ab6f6fad1b1f8606060465a77d1d57c20",
    "67b37d06c40d6eed5800b9b44b78d42f11555bc15639edd1e383008d6c7785a6",
    "7bd0eeed0006c2723203a67127b7787a69aa49af1847192b8c6306eac79160ab",
    "b859a61d1ab6c00d92da56a85e39f15227909bb1568d16726ef7772db94c49b7",
    "e87d1693be7068f9e090aa8509b9a7632bbd1104d043f131e9944aaa74f7c6b4",
    "ed72c188c83a14dfe501a85258aa6a4d50b1f80cbb6566149265aee2ef1be67e",
)
REASON_TEXT = {
    "empty-store-topology-only": (
        "the located store body carries only node records and no valid 01 06 pool group, "
        "vertex record or facet/face-GP/see-body mesh; no pool group exists anywhere in the file"
    ),
    "missing-store-see-body-no-pool": (
        "no store locates in any container; the CATSeeBodyCont block carries node records "
        "without a valid 01 06 pool group anywhere in the file and see-body scanning emits no mesh"
    ),
}
REOPEN = {
    "empty-store-topology-only": (
        "a documented node-record law that turns these nodes into faces or vertices, or a valid "
        "01 06 pool group/facet/face-GP carrier found outside the checked spans; re-run the builder "
        "against the updated manifest and compare with --check"
    ),
    "missing-store-see-body-no-pool": (
        "a valid store locator hit in CATSeeBodyCont/CGMGeom/other blocks, a valid 01 06 pool group, "
        "or a see-body compact face-GP record walk that emits a mesh; re-run the builder against the "
        "updated manifest and compare with --check"
    ),
}
FIELDS = (
    "sha256",
    "sha12",
    "path",
    "size_bytes",
    "detected_version",
    "census_error_class",
    "disposition",
    "n_blocks",
    "located_sources",
    "spans_located",
    "spans_checked",
    "spans_checked_bytes",
    "located_pool_groups",
    "located_vrec_hits",
    "located_node_records",
    "located_bag_tokens",
    "file_pool_groups",
    "file_vrec_hits",
    "file_node_records",
    "file_bag_tokens",
    "node_records",
    "node_classes",
    "node_payload_bytes",
    "node_pool_token_hits",
    "see_body_blocks",
    "see_body_bytes",
    "see_body_nodes",
    "see_body_pool_groups",
    "see_body_bag_tokens",
    "see_body_store_located",
    "facet_records",
    "face_gp_scan",
    "seebody_scan",
    "export_error_class",
    "export_triangles",
    "verdict",
    "reason_class",
    "reason",
    "reopen_criterion",
)
NODE_FIELDS = (
    "sha256",
    "sha12",
    "path",
    "offset",
    "bytes",
    "node_class",
    "f0",
    "f1",
    "f2",
    "f3",
    "f4",
    "node_id",
    "list_c1",
    "list_c2",
    "pool_token_hits",
)
TABLE_FIELDS = (
    "sha12",
    "path",
    "census_error_class",
    "spans_located",
    "node_records",
    "located_pool_groups",
    "file_pool_groups",
    "see_body_nodes",
    "see_body_pool_groups",
    "seebody_scan",
    "export_error_class",
    "verdict",
    "reason_class",
)


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "scripts/triage" / f"{name}.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _manifest() -> dict[str, dict[str, str]]:
    return {row["sha256"]: row for row in _read(MANIFEST)}


def _frame(manifest: dict[str, dict[str, str]], d151, d842) -> list[dict[str, str]]:
    census = {row["sha256"]: row for row in _read(CENSUS)}
    probes = {row["sha256"]: row for row in _read(PROBES)}
    out = []
    for sha in PARTS:
        meta = manifest.get(sha)
        c = census.get(sha)
        p = probes.get(sha)
        if meta is None or c is None or p is None:
            raise SystemExit(f"dyn-850: {sha[:12]} missing from manifest/census/probes")
        if meta["split"] != "dev" or meta["kind"] != "part":
            raise SystemExit(f"dyn-850: {sha[:12]} is not a Dev part")
        if c["disposition"] != "store-ausente":
            raise SystemExit(f"dyn-850: {sha[:12]} disposition is {c['disposition']}")
        if c["error_class"] not in ("empty-geometry-store", "missing-geometry-store"):
            raise SystemExit(f"dyn-850: {sha[:12]} error class is {c['error_class']}")
        if p["evidence_class"] != "topology":
            raise SystemExit(f"dyn-850: {sha[:12]} evidence class is {p['evidence_class']}")
        out.append({"meta": meta, "census": c, "probe": p})
    return out


def _checked_spans(data: bytes, d151) -> tuple[list[tuple[int, int]], list[str], str]:
    size = len(data)
    d8 = int.from_bytes(data[8:12], "big") if size >= 12 else 0
    d12 = int.from_bytes(data[12:16], "big") if size >= 16 else 0
    blocks = store.valid_blocks(data)
    located = []
    for blk, name in blocks:
        try:
            span = store.locate_store(
                data, blk, blocks, d8, container=store.CONTAINER_OTHER
            )
        except Exception:  # ExportError is a classification, as in dyn-151
            span = None
        if span is not None:
            located.append((d151.container_family(name), blk, span))
    self_named = d151.self_named_spans(data, blocks, d8)
    outer = d151.outer_wrapper(data, d8, d12)
    intervals = [(span.body_lo, span.body_hi) for _family, _blk, span in located]
    for span in self_named:
        intervals.extend(span["intervals"])
    if outer is not None:
        intervals.append(outer["interval"])
    merged = d151.merge_intervals(intervals)
    sources = []
    if located:
        sources.append(
            ";".join(
                f"{family}:{blk}:{span.tail_law}" for family, blk, span in located
            )
        )
    if self_named:
        sources.append(
            ";".join(
                f"self-named:{span['owner']}@{span['catalog']}" for span in self_named
            )
        )
    if outer is not None:
        sources.append(f"outer:{'shipped' if outer['shipped'] else 'trimmed'}")
    span_text = ";".join(f"{lo}:{hi}" for lo, hi in merged)
    return merged, sources, span_text


def _export_result(path: Path) -> tuple[str, int]:
    try:
        with tempfile.TemporaryDirectory(prefix="dyn-850-") as temp_dir:
            summary = build_export(path, Path(temp_dir) / "out.ply")
    except ExportError as exc:
        return exc.error_class, 0
    return "", int(summary["triangle_count"])


def _node_rows(
    data: bytes,
    spans: list[tuple[int, int]],
    meta: dict[str, str],
    d842,
) -> list[dict[str, str]]:
    rows = []
    for row in d842.node_rows(data, spans):
        offset = int(row["offset"])
        byte_count = int(row["bytes"])
        payload = data[offset + 4 : offset + byte_count]
        rows.append(
            {
                "sha256": meta["sha256"],
                "sha12": meta["sha256"][:12],
                "path": meta["path"],
                "offset": row["offset"],
                "bytes": row["bytes"],
                "node_class": row["node_class"],
                "f0": row["f0"],
                "f1": row["f1"],
                "f2": row["f2"],
                "f3": row["f3"],
                "f4": row["f4"],
                "node_id": row["node_id"],
                "list_c1": row["list_c1"],
                "list_c2": row["list_c2"],
                "pool_token_hits": str(payload.count(b"\x01\x06")),
            }
        )
    return rows


def _decode_part(
    item: dict[str, dict[str, str]],
    corpus_root: Path,
    d151,
    d842,
) -> tuple[dict[str, str], list[dict[str, str]]]:
    meta = item["meta"]
    census = item["census"]
    probe = item["probe"]
    sha = meta["sha256"]
    source = corpus_root / meta["local_path"]
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        raise SystemExit(f"dyn-850: {sha[:12]} sha256 mismatch at {source}")

    spans, sources, span_text = _checked_spans(data, d151)
    span_bytes = sum(hi - lo for lo, hi in spans)
    located_evs = [d151.body_evidence(data, lo, hi) for lo, hi in spans]
    located = {
        "pool_groups": sum(ev["pool_groups"] for ev in located_evs),
        "vrec_hits": sum(ev["vrec_hits"] for ev in located_evs),
        "node_records": sum(ev["node_records"] for ev in located_evs),
        "bag_tokens": sum(ev["bag_tokens"] for ev in located_evs),
    }
    file_ev = d151.body_evidence(data, 0, len(data))
    nodes = _node_rows(data, spans, meta, d842)
    node_classes = collections.Counter(row["node_class"] for row in nodes)
    node_payload_bytes = sum(int(row["bytes"]) for row in nodes)
    node_pool_tokens = sum(int(row["pool_token_hits"]) for row in nodes)

    blocks = store.valid_blocks(data)
    ends = [b for b, _ in blocks[1:]] + [len(data)]
    seebody_bytes = 0
    seebody_nodes = 0
    seebody_pools = 0
    seebody_bags = 0
    seebody_located = False
    d8 = int.from_bytes(data[8:12], "big") if len(data) >= 12 else 0
    for (blk, name), end in zip(blocks, ends):
        if name != "CATSeeBodyCont":
            continue
        seg = data[blk:end]
        seebody_bytes += len(seg)
        seebody_nodes += len(store.find_all(seg, d842.NODE_MAGIC, 0, len(seg)))
        seebody_pools += d151.body_evidence(data, blk, end)["pool_groups"]
        seebody_bags += sum(seg.count(t) for t in d151.BAG_TOKENS)
        try:
            span = store.locate_store(
                data, blk, blocks, d8, container=store.CONTAINER_SEEBODY
            )
        except Exception:
            span = None
        if span is not None:
            seebody_located = True

    expected_sources = probe["located_sources"]
    actual_sources = ";".join(sources)
    if actual_sources != expected_sources:
        raise SystemExit(
            f"dyn-850: {sha[:12]} located_sources {actual_sources!r} != dyn-151 {expected_sources!r}"
        )
    if located["node_records"] != int(probe["node_records"]) or len(nodes) != int(
        probe["node_records"]
    ):
        raise SystemExit(f"dyn-850: {sha[:12]} node count differs from dyn-151")
    if located["pool_groups"] != int(probe["pool_groups"]):
        raise SystemExit(f"dyn-850: {sha[:12]} pool count differs from dyn-151")
    if located["vrec_hits"] != int(probe["vrec_hits"]):
        raise SystemExit(f"dyn-850: {sha[:12]} vrec count differs from dyn-151")
    if located["bag_tokens"] != int(probe["bag_tokens"]):
        raise SystemExit(f"dyn-850: {sha[:12]} bag count differs from dyn-151")

    facet_records = sum(
        len(facets.scan_facets(data, lo, hi).records) for lo, hi in spans
    )
    face_gp_scan = "mesh" if face_gp.scan_part(data) is not None else "none"
    seebody_scan = "mesh" if seebody_gp.scan_part(data) is not None else "none"
    export_error, export_triangles = _export_result(source)
    if export_error != census["error_class"]:
        raise SystemExit(
            f"dyn-850: {sha[:12]} export error {export_error!r} != census {census['error_class']!r}"
        )
    reason_class = (
        "empty-store-topology-only"
        if census["error_class"] == "empty-geometry-store"
        else "missing-store-see-body-no-pool"
    )
    row = {
        "sha256": sha,
        "sha12": sha[:12],
        "path": meta["path"],
        "size_bytes": meta["size_bytes"],
        "detected_version": meta["detected_version"] or "unknown",
        "census_error_class": census["error_class"],
        "disposition": census["disposition"],
        "n_blocks": str(len(blocks)),
        "located_sources": actual_sources,
        "spans_located": probe["spans_located"],
        "spans_checked": span_text,
        "spans_checked_bytes": str(span_bytes),
        "located_pool_groups": str(located["pool_groups"]),
        "located_vrec_hits": str(located["vrec_hits"]),
        "located_node_records": str(located["node_records"]),
        "located_bag_tokens": str(located["bag_tokens"]),
        "file_pool_groups": str(file_ev["pool_groups"]),
        "file_vrec_hits": str(file_ev["vrec_hits"]),
        "file_node_records": str(file_ev["node_records"]),
        "file_bag_tokens": str(file_ev["bag_tokens"]),
        "node_records": str(len(nodes)),
        "node_classes": ";".join(
            f"{name}:{count}" for name, count in sorted(node_classes.items())
        ),
        "node_payload_bytes": str(node_payload_bytes),
        "node_pool_token_hits": str(node_pool_tokens),
        "see_body_blocks": str(sum(1 for _, name in blocks if name == "CATSeeBodyCont")),
        "see_body_bytes": str(seebody_bytes),
        "see_body_nodes": str(seebody_nodes),
        "see_body_pool_groups": str(seebody_pools),
        "see_body_bag_tokens": str(seebody_bags),
        "see_body_store_located": "yes" if seebody_located else "no",
        "facet_records": str(facet_records),
        "face_gp_scan": face_gp_scan,
        "seebody_scan": seebody_scan,
        "export_error_class": export_error,
        "export_triangles": str(export_triangles),
        "verdict": "documented-negative",
        "reason_class": reason_class,
        "reason": REASON_TEXT[reason_class],
        "reopen_criterion": REOPEN[reason_class],
    }
    return row, nodes


def scan(corpus_root: Path) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    d151 = _load("build_dyn151_store_probes")
    d842 = _load("build_dyn842_no_e5_topology_verdicts")
    manifest = _manifest()
    rows: list[dict[str, str]] = []
    nodes: list[dict[str, str]] = []
    for item in _frame(manifest, d151, d842):
        row, part_nodes = _decode_part(item, corpus_root, d151, d842)
        rows.append(row)
        nodes.extend(part_nodes)
    return rows, nodes


def render_csv(rows: list[dict[str, str]], fields: tuple[str, ...]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(fields), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render_table(rows: list[dict[str, str]]) -> str:
    def cell(value: object) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = [
        "| " + " | ".join(TABLE_FIELDS) + " |",
        "|" + "---|" * len(TABLE_FIELDS),
    ]
    lines += ["| " + " | ".join(cell(row[f]) for f in TABLE_FIELDS) + " |" for row in rows]
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _unused, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def _parse_spans(text: str) -> list[tuple[int, int]] | None:
    spans: list[tuple[int, int]] = []
    for item in text.split(";"):
        lo_text, sep, hi_text = item.partition(":")
        if not sep:
            return None
        try:
            lo, hi = int(lo_text), int(hi_text)
        except ValueError:
            return None
        if lo < 0 or hi < lo:
            return None
        spans.append((lo, hi))
    return spans or None


def _validate(rows: list[dict[str, str]], nodes: list[dict[str, str]]) -> list[str]:
    problems: list[str] = []
    if [row["sha256"] for row in rows] != list(PARTS):
        problems.append("primary CSV frame differs from the #808 list")
        return problems
    manifest = _manifest()
    d151 = _load("build_dyn151_store_probes")
    d842 = _load("build_dyn842_no_e5_topology_verdicts")
    frame = _frame(manifest, d151, d842)
    for row, item in zip(rows, frame):
        sha = row["sha256"]
        meta = item["meta"]
        census = item["census"]
        probe = item["probe"]
        if row["path"] != meta["path"] or row["size_bytes"] != meta["size_bytes"]:
            problems.append(f"{row['sha12']}: manifest fields mismatch")
        if row["census_error_class"] != census["error_class"]:
            problems.append(f"{row['sha12']}: census error class mismatch")
        if row["located_sources"] != probe["located_sources"]:
            problems.append(f"{row['sha12']}: located_sources differs from dyn-151")
        for key in (
            "located_pool_groups",
            "located_vrec_hits",
            "located_node_records",
            "located_bag_tokens",
        ):
            probe_key = key.removeprefix("located_")
            if row[key] != probe[probe_key]:
                problems.append(f"{row['sha12']}: {key} differs from dyn-151")
        if row["file_pool_groups"] != "0":
            problems.append(f"{row['sha12']}: file has a pool group")
        if row["located_pool_groups"] != "0":
            problems.append(f"{row['sha12']}: located span has a pool group")
        if row["see_body_pool_groups"] != "0":
            problems.append(f"{row['sha12']}: CATSeeBodyCont has a pool group")
        if row["see_body_store_located"] != "no":
            problems.append(f"{row['sha12']}: CATSeeBodyCont unexpectedly locates a store")
        if row["seebody_scan"] != "none" or row["face_gp_scan"] != "none":
            problems.append(f"{row['sha12']}: fallback scan unexpectedly emitted a mesh")
        if row["export_triangles"] != "0":
            problems.append(f"{row['sha12']}: export emitted triangles")
        if row["export_error_class"] != census["error_class"]:
            problems.append(f"{row['sha12']}: export error differs from census")
        if row["verdict"] != "documented-negative":
            problems.append(f"{row['sha12']}: unexpected verdict")
        expected_class = (
            "empty-store-topology-only"
            if census["error_class"] == "empty-geometry-store"
            else "missing-store-see-body-no-pool"
        )
        if row["reason_class"] != expected_class:
            problems.append(f"{row['sha12']}: reason class mismatch")
        if row["reason"] != REASON_TEXT[expected_class]:
            problems.append(f"{row['sha12']}: reason text mismatch")
        if row["reopen_criterion"] != REOPEN[expected_class]:
            problems.append(f"{row['sha12']}: reopen criterion mismatch")
        part_nodes = [node for node in nodes if node["sha256"] == sha]
        if len(part_nodes) != int(row["node_records"]):
            problems.append(f"{row['sha12']}: node row count mismatch")
        if (
            row["node_records"] != probe["node_records"]
            or str(len(part_nodes)) != probe["node_records"]
        ):
            problems.append(f"{row['sha12']}: node count differs from dyn-151")
        spans = _parse_spans(row["spans_checked"])
        if spans is None:
            problems.append(f"{row['sha12']}: malformed spans_checked")
        for node in part_nodes:
            try:
                offset = int(node["offset"])
                length = int(node["bytes"])
            except ValueError:
                problems.append(f"{row['sha12']}: node offset/length is not an integer")
                continue
            if offset < 0 or length < 4 or offset + length > int(row["size_bytes"]):
                problems.append(
                    f"{row['sha12']}: node extent {offset}+{length} is outside the file"
                )
                continue
            if spans is not None and not any(
                lo <= offset and offset + length <= hi for lo, hi in spans
            ):
                problems.append(
                    f"{row['sha12']}: node extent {offset}+{length} is outside the checked spans"
                )
        if sum(int(node["bytes"]) for node in part_nodes) != int(
            row["node_payload_bytes"]
        ):
            problems.append(f"{row['sha12']}: node payload byte sum mismatch")
        if sum(int(node["pool_token_hits"]) for node in part_nodes) != int(
            row["node_pool_token_hits"]
        ):
            problems.append(f"{row['sha12']}: node pool token sum mismatch")
    if len(nodes) != sum(int(row["node_records"]) for row in rows):
        problems.append("node CSV row count differs from primary node_records sum")
    if CSV.read_text(encoding="utf-8") != render_csv(rows, FIELDS):
        problems.append("primary CSV is not in canonical form")
    if NODES_CSV.read_text(encoding="utf-8") != render_csv(nodes, NODE_FIELDS):
        problems.append("nodes CSV is not in canonical form")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scan", action="store_true", help="read the corpus and write the CSVs")
    parser.add_argument("--corpus-root", type=Path, help="corpus root for --scan")
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.scan:
        if args.corpus_root is None:
            parser.error("--scan needs --corpus-root")
        rows, nodes = scan(args.corpus_root)
        table = render_table(rows)
        outputs = {
            CSV: render_csv(rows, FIELDS),
            NODES_CSV: render_csv(nodes, NODE_FIELDS),
            NOTE: splice(NOTE.read_text(encoding="utf-8"), table),
        }
        if args.check:
            stale = [
                path.relative_to(ROOT).as_posix()
                for path, text in outputs.items()
                if not path.is_file() or path.read_text(encoding="utf-8") != text
            ]
            if stale:
                print(f"dyn-850: FAIL, out of date: {', '.join(stale)}", file=sys.stderr)
                return 1
            print(f"dyn-850: ok, {len(rows)} part row(s), {len(nodes)} node row(s)")
            return 0
        for path, text in outputs.items():
            path.write_text(text, encoding="utf-8")
        print(
            f"dyn-850: wrote {CSV.relative_to(ROOT)}, {NODES_CSV.relative_to(ROOT)} and the note table, "
            f"{len(rows)} part row(s), {len(nodes)} node row(s)"
        )
        return 0
    rows = _read(CSV)
    nodes = _read(NODES_CSV)
    problems = _validate(rows, nodes)
    if problems:
        raise SystemExit("dyn-850: " + "; ".join(problems))
    outputs = {NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows))}
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in outputs.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(f"dyn-850: FAIL, out of date: {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-850: ok, {len(rows)} part row(s), {len(nodes)} node row(s)")
        return 0
    for path, text in outputs.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-850: wrote the note table, {len(rows)} part row(s), {len(nodes)} node row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
