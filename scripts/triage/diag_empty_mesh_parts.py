#!/usr/bin/env python3
"""Structural triage of the ``decoder-empty-mesh`` population (dyn-29).

The dyn-28 diagnosis (``no-closed-shell-diag.csv``, PR #131) classified
104 parts as ``decoder-empty-mesh``: the export path ran to completion
and emitted zero triangles, zero vertices and zero face groups.  This
script answers the follow-up question before those are accepted as
honest negatives: *do the CATPart files contain geometry our decoder
does not read?*

For every part it measures, with the shipped decoders only (no new
parser):

* the container inventory (``catpart.containers``) and the storage
  blocks (``catpart.geometry.store``);
* the nested stream stores it can locate (same G1/N10 law the exporter
  uses) and their body/catalog extents;
* which known record families are present: vertex pool, facet/strip
  records, ``33 3X`` curve records, ``a5 03 34``/E5 surface frames,
  spec-tree feature names (``catpart.geometry.display``), W9 position
  matrices (``catpart.fixtures_assembly``) and compact see-body face
  records (``legacy_seebody_gp`` discovery laws);
* byte coverage: the union of the outer header, the trailer/tail
  region, the container-name table records, the nested stores and the
  storage-block preamble windows, versus the rest of the file
  ("unknown").

Populations (never held-out v1/v2):

* ``empty`` -- the 104 ``decoder-empty-mesh`` rows of the dyn-28 CSV
  (103 ``dev`` + 1 TR-1700);
* ``sheet_sample`` -- a seeded 40-part sample of the 183
  ``sheet-body-not-solid`` rows, measured the same way plus the
  dyn-28 boundary metrics, to decide whether they are sheets by
  nature or solids with unclosed faces.

Usage::

    # needs the dyn-28 diag CSV (docs/evidence/data/no-closed-shell-diag.csv
    # once PR #131 merges; --diag-csv until then) and the local corpus
    python scripts/triage/diag_empty_mesh_parts.py --run \
        --out-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-29/scan.jsonl

    python scripts/triage/diag_empty_mesh_parts.py --build-csvs \
        --out-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-29/scan.jsonl

    python scripts/triage/diag_empty_mesh_parts.py --selftest

The runtime JSONL stays under ``~/.local/state``; only the three derived
CSVs are committed.  CATIA binaries are never committed.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import mmap
import random
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _path in ("scripts/triage", "src"):
    if str(_REPO_ROOT / _path) not in sys.path:
        sys.path.insert(0, str(_REPO_ROOT / _path))

from catpart.containers import ANCHOR, _parse_record, detect_kind, parse_container_table  # noqa: E402
from catpart.fixtures_assembly import parse_position_matrix_records  # noqa: E402
from catpart.geometry import curves as geometry_curves  # noqa: E402
from catpart.geometry import facets, pool, store, surface  # noqa: E402

import legacy_seebody_gp as seebody_gp  # noqa: E402
from catpart.geometry import display  # noqa: E402
from catpart.header import parse_header  # noqa: E402
from catpart.version import detect_version  # noqa: E402

#: Dev corpus root (manifests/corpus-manifest.csv local_path prefix).
DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
#: TR-1700 snapshot: the CATParts of the W9 submarine snapshot.
DEFAULT_TR_ROOT = (
    Path.home()
    / ".local/state/catpart-parser/w9-sub/"
    "submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20/"
    "Submarine-Tr-1700-S42-Catia"
)
#: dyn-28's committed per-part diagnosis (PR #131; absent from main).
DEFAULT_DIAG_CSV = _REPO_ROOT / "docs/evidence/data/no-closed-shell-diag.csv"
DEFAULT_JSONL = (
    Path.home()
    / ".local/state/catpart-parser/coding-plan/runs/dyn-29/scan.jsonl"
)
DATA_DIR = _REPO_ROOT / "docs/evidence/data"
EMPTY_PARTS_CSV = DATA_DIR / "empty-mesh-parts.csv"
EMPTY_CLASSES_CSV = DATA_DIR / "empty-mesh-classes.csv"
SHEET_SAMPLE_CSV = DATA_DIR / "sheet-body-sample.csv"

HEADER_BYTES = 32
#: B1's evidence-validated container-table scan window.
CONTAINER_SCAN_BYTES = 2 * 1024 * 1024
#: Upper window for one storage block's property preamble (docs/format/
#: geometry.md: ~250 B preamble + ~126 B tail; the cap is an upper bound).
BLOCK_PREAMBLE_BYTES = 512
#: Curve-record walks are byte-wise Python loops; cap one store body.
CURVE_SCAN_CAP = 32 * 1024 * 1024
#: Entropy census window and the high-entropy threshold of the deep dive.
ENTROPY_WINDOW = 64 * 1024
HIGH_ENTROPY_BITS = 7.0
SHEET_SAMPLE_SIZE = 40
SHEET_SAMPLE_SEED = 29
#: Storage-block names with their own region columns.
NAMED_REGION_BLOCKS = (
    "CATPrtCont",
    "CGMGeom",
    "CATProdCont",
    "CATStdCont",
    "CATSeeBodyCont",
)
REGION_COLUMN = {
    "CATPrtCont": "catprtcont_region_bytes",
    "CGMGeom": "cgmgeom_region_bytes",
    "CATProdCont": "catprodcont_region_bytes",
    "CATStdCont": "stdcont_region_bytes",
    "CATSeeBodyCont": "seebody_region_bytes",
}

POPULATION_EMPTY = "empty"
POPULATION_SHEET = "sheet_sample"
SOURCE_DEV = "dev"
SOURCE_TR1700 = "tr1700"
SPLITS = (SOURCE_DEV, SOURCE_TR1700)

#: Mutually exclusive structural classes, in priority order.
CLASS_PRODUCT = "product-assembly-only"
CLASS_MESH = "mesh-records-undecoded"
CLASS_SEEBODY = "see-body-records-unanchored"
CLASS_CURVES = "curves-only"
CLASS_SPEC = "spec-tree-only"
CLASS_PLACEMENT = "placement-or-external-only"
CLASS_NONE = "no-geometry-markers"
CLASS_ORDER = (
    CLASS_PRODUCT,
    CLASS_MESH,
    CLASS_SEEBODY,
    CLASS_CURVES,
    CLASS_SPEC,
    CLASS_PLACEMENT,
    CLASS_NONE,
)
#: Does more geometry plausibly exist than the decoder reads?
GAP_SUSPECT = {
    CLASS_PRODUCT: "no-gap",
    CLASS_MESH: "gap",
    CLASS_SEEBODY: "gap",
    CLASS_CURVES: "uncertain",
    CLASS_SPEC: "no-gap",
    CLASS_PLACEMENT: "no-gap",
    CLASS_NONE: "no-gap",
}
GAP_RATIONALE = {
    CLASS_PRODUCT: "product/assembly document, no part geometry",
    CLASS_MESH: "pool/facet records exist yet no triangle was emitted",
    CLASS_SEEBODY: "see-body face records exist without a walk-exact LCP node",
    CLASS_CURVES: "curve records only; no surface or tessellation record",
    CLASS_SPEC: "parametric feature tree only; no stored body",
    CLASS_PLACEMENT: "placement/external-reference records only",
    CLASS_NONE: "no geometry record family found",
}

PART_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "file_size",
    "magic",
    "detected_version",
    "kind",
    "container_table_records",
    "container_names",
    "has_stdcont",
    "has_seebody",
    "has_brepmode",
    "has_cgmgeom",
    "has_xdoclink",
    "has_product_container",
    "n_storage_blocks",
    "v5cfv2_count",
    "cb0001_count",
    "cbend_count",
    "storage_property_count",
    "n_store_spans",
    "store_body_bytes",
    "store_catalog_bytes",
    "feature_names",
    "feature_types",
    "pool_groups",
    "pool_points",
    "pool_kinds",
    "facet_candidates",
    "facet_records",
    "facet_markers",
    "curve_records",
    "surface_frames",
    "e5_frames",
    "position_records",
    "seebody_nodes",
    "seebody_records",
    "header_bytes",
    "tail_bytes",
    "container_table_bytes",
    "block_preamble_bytes",
    "catprtcont_region_bytes",
    "cgmgeom_region_bytes",
    "catprodcont_region_bytes",
    "stdcont_region_bytes",
    "seebody_region_bytes",
    "other_block_region_bytes",
    "entropy_blocks",
    "high_entropy_bytes",
    "store_interval_bytes",
    "known_bytes",
    "unknown_bytes",
    "unknown_share",
    "store_marker_bytes",
    "store_undecoded_bytes",
    "population_class",
    "structural_class",
    "gap_suspect",
)

CLASS_COLUMNS = (
    "structural_class",
    "count",
    "dev_count",
    "tr1700_count",
    "fraction_of_population",
    "representative_part_id",
    "gap_suspect",
    "gap_rationale",
    "file_size_total",
    "unknown_bytes_total",
    "unknown_share_median",
    "store_body_bytes_total",
    "catprtcont_region_bytes_total",
    "cgmgeom_region_bytes_total",
    "high_entropy_bytes_total",
    "pool_points_total",
    "facet_records_total",
    "curve_records_total",
    "seebody_records_total",
    "feature_names_total",
)

SHEET_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "file_size",
    "sheet_class",
    "closed_components_before",
    "open_components",
    "n_components",
    "boundary_edges",
    "planar_loops",
    "nonplanar_loops",
    "n_vertices",
    "n_triangles",
    "pool_points",
    "facet_records",
    "curve_records",
    "surface_frames",
    "seebody_records",
    "feature_names",
    "has_cgmgeom",
    "unknown_share",
)

SHEET_SOLID_OPEN = "solid-with-open-faces"
SHEET_CAP_CANDIDATE = "sheet-with-planar-cap-candidates"
SHEET_OPEN = "open-sheet-no-caps"


# ---------------------------------------------------------------------------
# Bounded scans (existing decoders only)
# ---------------------------------------------------------------------------


def _count(data, needle: bytes) -> int:
    count = 0
    pos = data.find(needle)
    while pos >= 0:
        count += 1
        pos = data.find(needle, pos + 1)
    return count


def _union(intervals: Iterable[tuple[int, int]]) -> int:
    """Total length covered by the union of ``(start, end)`` intervals."""
    ordered = sorted((a, b) for a, b in intervals if b > a)
    if not ordered:
        return 0
    total = 0
    start, end = ordered[0]
    for a, b in ordered[1:]:
        if a <= end:
            end = max(end, b)
        else:
            total += end - start
            start, end = a, b
    return total + end - start


def _container_spans(data) -> list[tuple[int, int]]:
    """Byte spans of the validated container-name records (B1 model).

    The scan is :func:`catpart.containers.parse_container_table`'s own
    anchor walk; only the record extents are kept, which the public API
    does not report.
    """
    window = bytes(data[:CONTAINER_SCAN_BYTES])
    anchor = ANCHOR.to_bytes(4, "little")
    spans: list[tuple[int, int]] = []
    pos = window.find(anchor)
    while pos >= 0:
        if pos >= 32:
            parsed = _parse_record(window, pos - 32)
            if parsed is not None:
                _record, end = parsed
                spans.append((pos - 32, end))
                pos = window.find(anchor, end)
                continue
        pos = window.find(anchor, pos + 1)
    return spans


def _resolve_path(row: dict[str, str], corpus_root: Path, tr_root: Path) -> Path:
    if row["source"] == SOURCE_DEV:
        return corpus_root / row["rel_path"]
    # tr1700 rows are "tr1700/<name>.CATPart" under the snapshot root.
    return tr_root / row["rel_path"].split("/", 1)[1]


def _guard_population(
    rows: list[dict[str, str]],
    corpus_root: Path,
    tr_root: Path,
    heldout_ids: set[str],
) -> None:
    """Fail closed on anything that is not dev or TR-1700."""
    for row in rows:
        if row["source"] not in SPLITS:
            raise SystemExit(f"refusing non-dev/TR-1700 source: {row['source']}")
        if row["part_id"] in heldout_ids:
            raise SystemExit(f"refusing held-out part id: {row['part_id']}")
        path = str(_resolve_path(row, corpus_root, tr_root)).lower()
        if "heldout" in path or "held-out" in path:
            raise SystemExit(f"refusing held-out path: {path}")


def _heldout_ids() -> set[str]:
    manifest = _REPO_ROOT / "manifests/heldout-v2-manifest.csv"
    if not manifest.exists():
        return set()
    with manifest.open(newline="", encoding="utf-8") as handle:
        return {row["sha256"] for row in csv.DictReader(handle)}


def _block_regions(data, blocks, d8: int) -> list[tuple[int, int, str]]:
    return [
        (blk, store.probe_region(data, blk, blocks, d8), name)
        for blk, name in blocks
    ]


def _entropy_census(data) -> tuple[int, int]:
    """(64 KiB blocks, bytes in blocks whose Shannon entropy >= 7.0)."""
    blocks = 0
    high = 0
    size = len(data)
    for offset in range(0, size, ENTROPY_WINDOW):
        window = bytes(data[offset : offset + ENTROPY_WINDOW])
        blocks += 1
        counts = Counter(window)
        total = len(window)
        entropy = -sum(
            (count / total) * math.log2(count / total)
            for count in counts.values()
            if count
        )
        if entropy >= HIGH_ENTROPY_BITS:
            high += total
    return blocks, high


def _locate_stores(data, blocks, d8: int) -> list[dict[str, Any]]:
    """Every locateable nested store, one per storage block (G1/N10 law)."""
    spans: list[dict[str, Any]] = []
    for blk, name in blocks:
        for container in (
            store.CONTAINER_STDCONT,
            store.CONTAINER_XDOCLINK,
            store.CONTAINER_SEEBODY,
        ):
            try:
                span = store.locate_store(data, blk, blocks, d8, container)
            except Exception:  # noqa: BLE001 - a malformed header is a measured miss
                span = None
            if span is not None:
                spans.append(
                    {
                        "block": blk,
                        "block_name": name,
                        "container": span.container,
                        "tail_law": span.tail_law,
                        "origin": span.origin,
                        "body_lo": span.body_lo,
                        "body_hi": span.body_hi,
                        "catalog_len": span.catalog_len,
                    }
                )
                break
    return spans


def _seebody_discovery(data) -> tuple[int, int]:
    """(walk-exact LCP nodes, face-record candidates) under W26/W28 laws."""
    nodes = seebody_gp._find_cgr_nodes(data)
    records = sum(
        1
        for pattern in (
            seebody_gp._TAG_51_RE,
            seebody_gp._TAG_50_RE,
            seebody_gp._HDR_51_RE,
        )
        for _match in pattern.finditer(data)
    )
    return len(nodes), records


def _scan_part(
    path: Path,
    *,
    source: str,
    part_id: str,
    rel_path: str,
    population_class: str,
    boundary: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Measure one CATPart with the shipped decoders (bounded work)."""
    file_size = path.stat().st_size
    record: dict[str, Any] = {
        "source": source,
        "part_id": part_id,
        "rel_path": rel_path,
        "file_size": file_size,
        "population_class": population_class,
    }
    if boundary:
        record.update(boundary)
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
        header = parse_header(data[:HEADER_BYTES])
        records = parse_container_table(data)
        names = sorted({item.name for item in records})
        blocks = store.valid_blocks(data)
        regions = _block_regions(data, blocks, header.header_dword)
        stores = _locate_stores(data, blocks, header.header_dword)
        table_spans = _container_spans(data)

        record.update(
            {
                "magic": header.magic,
                "detected_version": detect_version(data),
                "kind": detect_kind(records),
                "container_table_records": len(records),
                "container_names": ";".join(names),
                "has_stdcont": int("CATStdCont" in names),
                "has_seebody": int("CATSeeBodyCont" in names),
                "has_brepmode": int("CATBRepModeContainer" in names),
                "has_cgmgeom": int("CGMGeom" in names),
                "has_xdoclink": int("CATXDocLinkCont" in names),
                "has_product_container": int(
                    bool({"CATProdCont", "CATProduct", "CATMechProdCont"} & set(names))
                ),
                "n_storage_blocks": len(blocks),
                "v5cfv2_count": _count(data, b"V5_CFV2\x00"),
                "cb0001_count": _count(data, b"CATIA_V5 CB0001\x00"),
                "cbend_count": _count(data, b"CB__END\x00"),
                "storage_property_count": _count(data, b"CATStorageProperty"),
                "n_store_spans": len(stores),
                "store_body_bytes": sum(
                    span["body_hi"] - span["body_lo"] for span in stores
                ),
                "store_catalog_bytes": sum(span["catalog_len"] for span in stores),
            }
        )

        feature_tree = display.scan_feature_tree(data)
        record.update(
            {
                "feature_names": feature_tree.feature_names,
                "feature_types": ";".join(
                    name for name, _count, _offset in feature_tree.features
                ),
                "position_records": len(parse_position_matrix_records(data)),
                "surface_frames": len(surface.candidate_frames(data)),
                "e5_frames": len(surface.e5_surface_frames(data)),
            }
        )
        seebody_nodes, seebody_records = _seebody_discovery(data)
        record["seebody_nodes"] = seebody_nodes
        record["seebody_records"] = seebody_records

        pool_groups = pool_points = facet_candidates = facet_records = 0
        curve_records = 0
        pool_kinds: set[str] = set()
        facet_markers: Counter[int] = Counter()
        marker_spans: list[tuple[int, int]] = []
        for span in stores:
            lo, hi = span["body_lo"], span["body_hi"]
            try:
                groups, kinds = pool.scan_pool_groups(data, lo, hi)
            except Exception:  # noqa: BLE001 - a malformed family is a measured miss
                groups, kinds = [], []
            pool_groups += len(groups)
            pool_points += sum(len(group.vertices) for group in groups)
            pool_kinds.update(bytes(kind).hex() for kind in kinds)
            for group in groups:
                start = group.offset + (
                    15 if data[group.offset + 10] == 0xFF else 11
                )
                marker_spans.append((group.offset, start + 15 * group.count_field))
            facet_scan = facets.scan_facets(data, lo, hi)
            facet_candidates += facet_scan.candidates
            facet_records += len(facet_scan.records)
            for item in facet_scan.records:
                facet_markers[item.marker] += 1
                marker_spans.append((item.offset, item.end))
            if hi - lo <= CURVE_SCAN_CAP:
                for item in geometry_curves.parse_curve_records(data, lo, hi):
                    curve_records += 1
                    marker_spans.append(
                        (item["off"] - 7, item["off"] + 2 + item["len"])
                    )
        record.update(
            {
                "pool_groups": pool_groups,
                "pool_points": pool_points,
                "pool_kinds": ";".join(sorted(pool_kinds)),
                "facet_candidates": facet_candidates,
                "facet_records": facet_records,
                "facet_markers": ";".join(
                    f"{marker:02x}:{count}"
                    for marker, count in sorted(facet_markers.items())
                ),
                "curve_records": curve_records,
            }
        )

        header_iv = [(0, min(HEADER_BYTES, file_size))]
        tail_iv: list[tuple[int, int]] = []
        if HEADER_BYTES <= header.header_dword <= file_size:
            tail_iv.append((header.header_dword, file_size))
        if (
            header.header_dword16 is not None
            and HEADER_BYTES <= header.header_dword16 < header.header_dword
        ):
            tail_iv.append((header.header_dword16, header.header_dword))
        store_iv: list[tuple[int, int]] = []
        for span in stores:
            store_iv.append((span["origin"], span["body_hi"]))
            store_iv.append(
                (span["body_hi"], span["body_hi"] + span["catalog_len"])
            )
        block_iv = [
            (start, min(start + BLOCK_PREAMBLE_BYTES, end))
            for start, end, _name in regions
        ]
        region_bytes = {
            REGION_COLUMN[name]: sum(
                end - start for start, end, block_name in regions if block_name == name
            )
            for name in NAMED_REGION_BLOCKS
        }
        region_bytes["other_block_region_bytes"] = sum(
            end - start
            for start, end, block_name in regions
            if block_name not in NAMED_REGION_BLOCKS
        )
        entropy_blocks, high_entropy_bytes = _entropy_census(data)
        known = _union(header_iv + tail_iv + table_spans + store_iv + block_iv)
        store_body = record["store_body_bytes"]
        record.update(region_bytes)
        record.update(
            {
                "entropy_blocks": entropy_blocks,
                "high_entropy_bytes": high_entropy_bytes,
                "header_bytes": _union(header_iv),
                "tail_bytes": _union(tail_iv),
                "container_table_bytes": _union(table_spans),
                "block_preamble_bytes": _union(block_iv),
                "store_interval_bytes": _union(store_iv),
                "known_bytes": known,
                "unknown_bytes": file_size - known,
                "unknown_share": round((file_size - known) / file_size, 6)
                if file_size
                else 0.0,
                "store_marker_bytes": _union(marker_spans),
                "store_undecoded_bytes": max(0, store_body - _union(marker_spans)),
            }
        )
    record["structural_class"] = classify(record)
    record["gap_suspect"] = GAP_SUSPECT[record["structural_class"]]
    if record["population_class"] == "sheet-body-not-solid":
        record["sheet_class"] = sheet_class(record)
    return record


def classify(record: dict[str, Any]) -> str:
    """The structural class of one scanned part (priority order)."""
    if record.get("kind") == "product":
        return CLASS_PRODUCT
    if record.get("pool_points", 0) or record.get("facet_records", 0):
        return CLASS_MESH
    if record.get("seebody_records", 0) or record.get("seebody_nodes", 0):
        return CLASS_SEEBODY
    if record.get("curve_records", 0):
        return CLASS_CURVES
    if record.get("feature_names", 0):
        return CLASS_SPEC
    if record.get("position_records", 0) or record.get("has_xdoclink", 0):
        return CLASS_PLACEMENT
    return CLASS_NONE


def sheet_class(record: dict[str, Any]) -> str:
    """Sheets by nature vs solids with unclosed faces (dyn-28 metrics)."""
    if record.get("closed_components_before", 0) > 0:
        return SHEET_SOLID_OPEN
    if record.get("planar_loops", 0) > 0:
        return SHEET_CAP_CANDIDATE
    return SHEET_OPEN


# ---------------------------------------------------------------------------
# Run / build
# ---------------------------------------------------------------------------


def _population_rows(diag_csv: Path, population_class: str) -> list[dict[str, str]]:
    with diag_csv.open(newline="", encoding="utf-8") as handle:
        rows = [row for row in csv.DictReader(handle) if row["root_cause_class"] == population_class]
    unique: dict[str, dict[str, str]] = {}
    for row in rows:
        unique.setdefault(row["part_id"], row)
    return list(unique.values())


def _sheet_sample(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    ids = sorted(row["part_id"] for row in rows)
    chosen = set(random.Random(SHEET_SAMPLE_SEED).sample(ids, SHEET_SAMPLE_SIZE))
    return [row for row in rows if row["part_id"] in chosen]


def run(
    *,
    diag_csv: Path,
    corpus_root: Path,
    tr_root: Path,
    out_jsonl: Path,
    resume: bool = False,
    limit: int = 0,
) -> int:
    empty = _population_rows(diag_csv, "decoder-empty-mesh")
    sheet = _sheet_sample(_population_rows(diag_csv, "sheet-body-not-solid"))
    _guard_population(empty + sheet, corpus_root, tr_root, _heldout_ids())
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    done: set[tuple[str, str]] = set()
    if resume and out_jsonl.exists():
        for line in out_jsonl.read_text(encoding="utf-8").splitlines():
            item = json.loads(line)
            done.add((item["population"], item["part_id"]))
    jobs = [(POPULATION_EMPTY, row) for row in empty]
    jobs += [(POPULATION_SHEET, row) for row in sheet]
    if limit:
        jobs = jobs[:limit]
    pending = [job for job in jobs if (job[0], job[1]["part_id"]) not in done]
    print(
        f"diag: {len(jobs)} parts, {len(jobs) - len(pending)} already recorded, "
        f"{len(pending)} pending",
        file=sys.stderr,
    )
    with out_jsonl.open("a", encoding="utf-8") as sink:
        for index, (population, row) in enumerate(pending, start=1):
            path = _resolve_path(row, corpus_root, tr_root)
            boundary = None
            if population == POPULATION_SHEET:
                boundary = {
                    "closed_components_before": int(row["closed_components_before"]),
                    "open_components": int(row["open_components"]),
                    "n_components": int(row["n_components"]),
                    "boundary_edges": int(row["boundary_edges"]),
                    "planar_loops": int(row["planar_loops"]),
                    "nonplanar_loops": int(row["nonplanar_loops"]),
                    "n_vertices": int(row["n_vertices"]),
                    "n_triangles": int(row["n_triangles"]),
                }
            try:
                record = _scan_part(
                    path,
                    source=row["source"],
                    part_id=row["part_id"],
                    rel_path=row["rel_path"],
                    population_class=row["root_cause_class"],
                    boundary=boundary,
                )
            except Exception as exc:  # noqa: BLE001 - a defect is a row
                record = {
                    "source": row["source"],
                    "part_id": row["part_id"],
                    "rel_path": row["rel_path"],
                    "population_class": row["root_cause_class"],
                    "scan_error": f"{type(exc).__name__}: {exc}",
                }
                if boundary:
                    record.update(boundary)
            record["population"] = population
            sink.write(json.dumps(record, sort_keys=True) + "\n")
            sink.flush()
            if index % 25 == 0:
                print(f"diag: {index}/{len(pending)}", file=sys.stderr)
    return 0


def _median(values: list[float]) -> float:
    return statistics.median(values) if values else 0.0


def build_csvs(
    out_jsonl: Path,
    *,
    parts_csv: Path = EMPTY_PARTS_CSV,
    classes_csv: Path = EMPTY_CLASSES_CSV,
    sheet_csv: Path = SHEET_SAMPLE_CSV,
) -> dict[str, int]:
    records = [json.loads(line) for line in out_jsonl.read_text(encoding="utf-8").splitlines()]
    empty = [item for item in records if item["population"] == POPULATION_EMPTY]
    sheet = [item for item in records if item["population"] == POPULATION_SHEET]
    if any("scan_error" in item for item in records):
        raise SystemExit("scan_error rows present; fix or rerun before building CSVs")
    empty.sort(key=lambda item: item["part_id"])
    sheet.sort(key=lambda item: item["part_id"])

    _write_csv(parts_csv, PART_COLUMNS, [{key: row[key] for key in PART_COLUMNS} for row in empty])

    classes = []
    for name in CLASS_ORDER:
        members = [row for row in empty if row["structural_class"] == name]
        if not members:
            continue
        classes.append(
            {
                "structural_class": name,
                "count": len(members),
                "dev_count": sum(1 for row in members if row["source"] == SOURCE_DEV),
                "tr1700_count": sum(1 for row in members if row["source"] == SOURCE_TR1700),
                "fraction_of_population": f"{len(members) / len(empty):.6f}",
                "representative_part_id": min(row["part_id"] for row in members),
                "gap_suspect": GAP_SUSPECT[name],
                "gap_rationale": GAP_RATIONALE[name],
                "file_size_total": sum(row["file_size"] for row in members),
                "unknown_bytes_total": sum(row["unknown_bytes"] for row in members),
                "unknown_share_median": f"{_median([row['unknown_share'] for row in members]):.6f}",
                "store_body_bytes_total": sum(row["store_body_bytes"] for row in members),
                "catprtcont_region_bytes_total": sum(
                    row["catprtcont_region_bytes"] for row in members
                ),
                "cgmgeom_region_bytes_total": sum(
                    row["cgmgeom_region_bytes"] for row in members
                ),
                "high_entropy_bytes_total": sum(
                    row["high_entropy_bytes"] for row in members
                ),
                "pool_points_total": sum(row["pool_points"] for row in members),
                "facet_records_total": sum(row["facet_records"] for row in members),
                "curve_records_total": sum(row["curve_records"] for row in members),
                "seebody_records_total": sum(row["seebody_records"] for row in members),
                "feature_names_total": sum(row["feature_names"] for row in members),
            }
        )
    classes.sort(key=lambda row: (-row["count"], row["structural_class"]))
    _write_csv(classes_csv, CLASS_COLUMNS, classes)
    _write_csv(sheet_csv, SHEET_COLUMNS, [{key: row[key] for key in SHEET_COLUMNS} for row in sheet])
    return {"parts": len(empty), "classes": len(classes), "sheet": len(sheet)}


def _write_csv(path: Path, columns: tuple[str, ...], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row[key] for key in columns})


# ---------------------------------------------------------------------------
# Selftest
# ---------------------------------------------------------------------------


def _selftest() -> None:
    assert _union([]) == 0
    assert _union([(10, 20), (5, 12), (30, 30), (18, 25)]) == 20
    assert _count(b"ababab", b"ab") == 3
    blocks, high = _entropy_census(bytes(range(256)) * 256)
    assert blocks == 1 and high == ENTROPY_WINDOW
    blocks, high = _entropy_census(b"\x00" * ENTROPY_WINDOW)
    assert blocks == 1 and high == 0
    base = {
        "kind": "part",
        "pool_points": 0,
        "facet_records": 0,
        "seebody_records": 0,
        "seebody_nodes": 0,
        "curve_records": 0,
        "feature_names": 0,
        "position_records": 0,
        "has_xdoclink": 0,
    }
    assert classify(base) == CLASS_NONE
    assert classify({**base, "feature_names": 3}) == CLASS_SPEC
    assert classify({**base, "feature_names": 3, "curve_records": 2}) == CLASS_CURVES
    assert classify({**base, "curve_records": 2, "seebody_records": 1}) == CLASS_SEEBODY
    assert classify({**base, "seebody_records": 1, "facet_records": 4}) == CLASS_MESH
    assert classify({**base, "facet_records": 4, "kind": "product"}) == CLASS_PRODUCT
    assert classify({**base, "has_xdoclink": 1}) == CLASS_PLACEMENT
    assert sheet_class({**base, "closed_components_before": 1}) == SHEET_SOLID_OPEN
    assert sheet_class({**base, "planar_loops": 2}) == SHEET_CAP_CANDIDATE
    assert sheet_class(base) == SHEET_OPEN
    assert set(GAP_SUSPECT) == set(CLASS_ORDER)
    print("selftest ok")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Structural triage of the dyn-28 decoder-empty-mesh parts."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", action="store_true", help="scan parts into the runtime JSONL")
    mode.add_argument("--build-csvs", action="store_true", help="rebuild the committed CSVs")
    mode.add_argument("--selftest", action="store_true", help="run the built-in checks")
    parser.add_argument("--diag-csv", type=Path, default=DEFAULT_DIAG_CSV)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument("--tr-root", type=Path, default=DEFAULT_TR_ROOT)
    parser.add_argument("--out-jsonl", type=Path, default=DEFAULT_JSONL)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args(argv)
    if args.selftest:
        _selftest()
        return 0
    if args.run:
        if not args.diag_csv.exists():
            parser.error(f"--diag-csv not found: {args.diag_csv}")
        return run(
            diag_csv=args.diag_csv,
            corpus_root=args.corpus_root,
            tr_root=args.tr_root,
            out_jsonl=args.out_jsonl,
            resume=args.resume,
            limit=args.limit,
        )
    counts = build_csvs(args.out_jsonl)
    print(
        f"built: {counts['parts']} parts, {counts['classes']} classes, "
        f"{counts['sheet']} sheet-sample rows"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
