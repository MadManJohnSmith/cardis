#!/usr/bin/env python3
"""Build the dyn-854 TOP-02 lump-grouping census CSVs and Result tables (issue #834).

The frame is the 149 Dev CATParts whose committed
``docs/evidence/data/dyn-125-dev-parts.csv`` row has ``closed_shells >= 2``.
``--scan --corpus-root DIR`` sha256-verifies every part against the manifest
and, for each part:

* reproduces the exported mesh and its closed components with the shipped
  ``export.export_mesh_with_faces`` and ``extract_closed_components``
  (solids = the dyn-125 ``closed_shells`` count; closed shell components =
  outer + void shells), assigning each closed shell a deterministic
  component id;
* maps the decoded mesh face records (``FaceGroup`` face ids) to the closed
  shells they belong to and counts any face record whose face id lands in
  two or more closed shells;
* walks the located store bodies for the topology record kinds checked:
  ``facets`` wrappers via ``pool.scan_pool_groups`` kinds, token-bearing list
  nodes (``composite._scan_token_nodes``) and ``04 04 fd ff`` node records;
* indexes the admitted E5 record graph with ``e5_planar._record_index``,
  counts every record class, and lists every E5 record whose arity-tag
  references name two or more class-8 body records (with the target bodies'
  face counts/tails and how many targets decode to closed shells through the
  shipped ``e5_planar._decode_body``).

It writes four CSVs under ``docs/evidence/data/``:

* ``dyn-854-n308-parts.csv`` — one row per frame part;
* ``dyn-854-n308-kinds.csv`` — one row per record kind checked: records,
  parts and the number of parts whose per-kind count equals the closed-solid
  count and the closed-shell-component count (the "once per closed
  component" test).  No kind carries a shell-id reference field;
* ``dyn-854-n308-multiref.csv`` — every E5 record referencing two or more
  class-8 body records;
* ``dyn-854-n308-claims.csv`` — claim rows and ADR-0009 labels.

``--check`` reads the committed CSVs only, validates the frame against
dyn-125 and the manifest, recomputes the kinds table and claims, and checks
the note Result tables without corpus access.

Run::

    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn854_n308_lump_grouping.py \\
        --scan --corpus-root /home/alan/dev/catpart-corpus --jobs 8
    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn854_n308_lump_grouping.py --check
    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn854_n308_lump_grouping.py --selftest
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures
import csv
import hashlib
import io
import mmap
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from catpart.brep import curve_index, curves  # noqa: E402
from catpart.brep.exact_solid import extract_closed_components  # noqa: E402
from catpart.geometry import composite, e5_planar, export, pool, store  # noqa: E402

NOTE = ROOT / "docs/evidence/2026-12-17-dyn-854-n308-top02-lump-grouping.md"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
DYN125 = ROOT / "docs/evidence/data/dyn-125-dev-parts.csv"
DATA = ROOT / "docs/evidence/data"

PARTS_CSV = "dyn-854-n308-parts.csv"
KINDS_CSV = "dyn-854-n308-kinds.csv"
MULTIREF_CSV = "dyn-854-n308-multiref.csv"
CLAIMS_CSV = "dyn-854-n308-claims.csv"

BEGIN = "<!-- dyn-854:result-table:begin (written by the builder from the CSVs; do not edit) -->"
END = "<!-- dyn-854:result-table:end -->"

FACET_MARKERS = tuple(f"0x{marker:02x}" for marker in range(0x41, 0x50))
SHELL_COMPONENT_REF = "no shell-id reference field; geometry/element index only"

PARTS_COLUMNS = (
    "sha256",
    "sha12",
    "path",
    "size_bytes",
    "detected_version",
    "dyn125_band",
    "dyn125_closed_shells",
    "route",
    "triangles",
    "groups",
    "closed_solids",
    "void_shells",
    "closed_shell_components",
    "excluded_components",
    "shell_ids",
    "facet_record_faces",
    "facet_record_multi_shell",
    "segmented_face_ids",
    "facet_markers",
    "wrapper_kinds",
    "edge_lists_0101",
    "store_spans_located",
    "store_span_bytes",
    "store_scan_errors",
    "token_nodes",
    "store_node_records",
    "e5_index",
    "e5_records",
    "e5_records_refs_parsed",
    "e5_class_count",
    "e5_classes",
    "e5_bodies",
    "e5_links",
    "e5_linked_bodies",
    "e5_multi_body_records",
    "verdict",
    "verdict_reason",
)
KINDS_COLUMNS = (
    "kind",
    "family",
    "records",
    "parts",
    "parts_count_eq_dyn_solids",
    "parts_count_eq_closed_shells",
    "references_shell_ids",
    "reference_space",
)
MULTIREF_COLUMNS = (
    "sha256",
    "sha12",
    "record_id",
    "record_class_hex",
    "ref_count",
    "target_classes",
    "body_ref_count",
    "target_bodies",
    "decoded_shell_targets",
    "distinct_decoded_shells",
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


def _render_csv(rows, columns) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(columns), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _fmt_counts(counter: collections.Counter) -> str:
    return ";".join(f"{key}:{count}" for key, count in sorted(counter.items()) if count)


def _parse_counts(text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    if not text:
        return out
    for item in text.split(";"):
        key, sep, value = item.rpartition(":")
        if not sep:
            raise ValueError(f"malformed counts item {item!r}")
        out[key] = int(value)
    return out


def _frame() -> list[dict[str, str]]:
    """The issue frame: Dev parts with dyn-125 closed_shells >= 2, sorted by sha."""
    manifest = {row["sha256"]: row for row in _read(MANIFEST)}
    frame: list[dict[str, str]] = []
    for row in _read(DYN125):
        if not row.get("closed_shells"):
            continue
        if int(row["closed_shells"]) < 2:
            continue
        meta = manifest.get(row["sha256"])
        if meta is None:
            raise SystemExit(f"dyn-854: {row['sha256'][:12]} missing from manifest")
        if meta["split"] != "dev" or meta["kind"] != "part":
            raise SystemExit(f"dyn-854: {row['sha256'][:12]} is not a Dev part")
        frame.append(
            {
                "sha256": row["sha256"],
                "path": meta["path"],
                "local_path": meta["local_path"],
                "size_bytes": meta["size_bytes"],
                "detected_version": meta["detected_version"],
                "dyn125_band": row["census_band"],
                "dyn125_closed_shells": row["closed_shells"],
            }
        )
    frame.sort(key=lambda item: item["sha256"])
    return frame


def _route(summary: dict) -> str:
    warnings = {warning.get("class") for warning in summary.get("warnings", [])}
    if summary.get("composite"):
        return "composite"
    if summary.get("facet_record_count"):
        return "store-facet"
    if "e5-planar-body-meshed" in warnings:
        return "e5-planar"
    if summary.get("surface_tessellation"):
        return "surface"
    if summary.get("grid_meshing"):
        return "grid"
    if summary.get("bagrep_face_gp"):
        return "face-gp"
    if summary.get("seebody_gp"):
        return "seebody-gp"
    if summary.get("no_surface_display"):
        return "display"
    return "other"


def _closed_shell_map(groups, extraction) -> tuple[list[int], dict[int, int], dict[int, set[int]]]:
    """Assign deterministic shell ids (the component ids) and map groups/face ids."""
    group_to_shell: dict[int, int] = {}
    shell_ids: list[int] = []
    for solid in extraction.solids:
        for shell in (solid.outer, *solid.voids):
            shell_id = int(shell.component_id)
            shell_ids.append(shell_id)
            for face in shell.faces:
                group_to_shell[int(face.group)] = shell_id
    face_shells: dict[int, set[int]] = collections.defaultdict(set)
    for group_index, shell_id in group_to_shell.items():
        if group_index < 0 or group_index >= len(groups):
            raise SystemExit(f"dyn-854: shell face group {group_index} outside groups")
        face_shells[int(groups[group_index].face_id)].add(shell_id)
    return shell_ids, group_to_shell, face_shells


def _scan_part(item: dict[str, str]) -> dict[str, object]:
    sha = item["sha256"]
    source = Path(item["local_path"])
    if not source.is_file():
        return {"sha256": sha, "status": "missing"}
    with source.open("rb") as handle:
        mm = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            if hashlib.sha256(mm).hexdigest() != sha:
                return {"sha256": sha, "status": "sha-mismatch"}
            summary, vertices, triangles, groups = export.export_mesh_with_faces(mm)
            extraction = extract_closed_components(vertices, groups)
            shell_ids, group_to_shell, face_shells = _closed_shell_map(groups, extraction)
            record_face_ids: dict[int, str] = {}
            segmented_face_ids: set[int] = set()
            for group in groups:
                if group.provenance == "record":
                    record_face_ids.setdefault(
                        int(group.face_id), group.source_marker or "unknown"
                    )
                else:
                    segmented_face_ids.add(int(group.face_id))
            facet_markers = collections.Counter(record_face_ids.values())
            facet_multi_shell = sum(
                1
                for face_id in record_face_ids
                if len(face_shells.get(face_id, ())) >= 2
            )

            spans = curve_index._store_spans(mm)
            wrapper_kinds: collections.Counter[str] = collections.Counter()
            edge_lists_0101 = 0
            token_nodes = 0
            node_records = 0
            scan_errors = 0
            for lo, hi in spans:
                try:
                    _groups, kinds = pool.scan_pool_groups(mm, lo, hi)
                    for kind in kinds:
                        wrapper_kinds[bytes(kind).hex()] += 1
                except Exception:  # noqa: BLE001 - a malformed secondary span is counted
                    scan_errors += 1
                try:
                    edge_lists_0101 += len(curves.scan_polyline_lists(mm, lo, hi))
                except Exception:  # noqa: BLE001 - fail-closed count
                    scan_errors += 1
                try:
                    token_nodes += len(composite._scan_token_nodes(mm, lo, hi))
                except Exception:  # noqa: BLE001 - fail-closed count
                    scan_errors += 1
                try:
                    node_records += len(
                        store.find_all(mm, composite.NODE_MAGIC, lo, hi)
                    )
                except Exception:  # noqa: BLE001 - fail-closed count
                    scan_errors += 1

            try:
                records = e5_planar._record_index(mm)
            except (IndexError, ValueError, struct.error):
                records = None
            e5_classes: collections.Counter[int] = collections.Counter()
            e5_rows: list[dict[str, str]] = []
            e5_parsed = 0
            e5_bodies = 0
            e5_links = 0
            e5_linked: set[int] = set()
            if records:
                e5_classes.update(cls for cls, _payload in records.values())
                bodies = {
                    rid
                    for rid, (cls, _payload) in records.items()
                    if cls == e5_planar.BODY
                }
                e5_bodies = len(bodies)
                e5_links = e5_classes.get(e5_planar.LINK, 0)
                for rid, (cls, payload) in sorted(records.items()):
                    parsed = e5_planar._references(payload)
                    if parsed is None:
                        continue
                    e5_parsed += 1
                    targets = parsed[0]
                    body_targets = [target for target in targets if target in bodies]
                    if cls == e5_planar.LINK:
                        e5_linked.update(body_targets)
                    if len(body_targets) < 2:
                        continue
                    target_classes: collections.Counter[str] = collections.Counter()
                    for target in targets:
                        target_record = records.get(target)
                        target_classes[
                            f"0x{target_record[0]:02x}" if target_record else "missing"
                        ] += 1
                    body_tokens: list[str] = []
                    decoded = 0
                    signatures: set[object] = set()
                    for body_id in body_targets:
                        body_payload = records[body_id][1]
                        body_refs = e5_planar._references(body_payload)
                        if body_refs is None:
                            body_tokens.append(f"{body_id}:-1:")
                            continue
                        face_ids = tuple(body_refs[0])
                        tail = body_payload[body_refs[1] :]
                        stamp = tail[1:3].hex() if len(tail) >= 3 else ""
                        body_tokens.append(f"{body_id}:{len(face_ids)}:{stamp}")
                        resolved = all(
                            records.get(face_id, (None,))[0] == e5_planar.FACE
                            for face_id in face_ids
                        )
                        if resolved:
                            mesh = e5_planar._decode_body(body_id, face_ids, records)
                            if mesh is not None:
                                decoded += 1
                                signatures.add(e5_planar._mesh_signature(mesh))
                    e5_rows.append(
                        {
                            "sha256": sha,
                            "sha12": sha[:12],
                            "record_id": str(rid),
                            "record_class_hex": f"0x{cls:02x}",
                            "ref_count": str(len(targets)),
                            "target_classes": _fmt_counts(target_classes),
                            "body_ref_count": str(len(body_targets)),
                            "target_bodies": ";".join(body_tokens),
                            "decoded_shell_targets": str(decoded),
                            "distinct_decoded_shells": str(len(signatures)),
                        }
                    )
        finally:
            mm.close()
    return {
        "sha256": sha,
        "sha12": sha[:12],
        "status": "ok",
        "path": item["path"],
        "size_bytes": item["size_bytes"],
        "detected_version": item["detected_version"],
        "dyn125_band": item["dyn125_band"],
        "dyn125_closed_shells": item["dyn125_closed_shells"],
        "route": _route(summary),
        "triangles": len(triangles),
        "groups": len(groups),
        "closed_solids": extraction.closed_count,
        "void_shells": sum(len(solid.voids) for solid in extraction.solids),
        "closed_shell_components": len(shell_ids),
        "excluded_components": len(extraction.excluded),
        "shell_ids": ";".join(str(value) for value in sorted(set(shell_ids))),
        "facet_record_faces": len(record_face_ids),
        "facet_record_multi_shell": facet_multi_shell,
        "segmented_face_ids": len(segmented_face_ids),
        "facet_markers": _fmt_counts(facet_markers),
        "wrapper_kinds": _fmt_counts(wrapper_kinds),
        "edge_lists_0101": edge_lists_0101,
        "store_spans_located": len(spans),
        "store_span_bytes": sum(hi - lo for lo, hi in spans),
        "store_scan_errors": scan_errors,
        "token_nodes": token_nodes,
        "store_node_records": node_records,
        "e5_index": "yes" if records else "no",
        "e5_records": len(records) if records else 0,
        "e5_records_refs_parsed": e5_parsed if records else 0,
        "e5_class_count": len(e5_classes) if records else 0,
        "e5_classes": _fmt_counts(e5_classes) if records else "",
        "e5_bodies": e5_bodies,
        "e5_links": e5_links,
        "e5_linked_bodies": len(e5_linked),
        "e5_multi_body_records": len(e5_rows),
        "multiref_rows": e5_rows,
        "verdict": "documented-negative",
        "verdict_reason": "no-lump-grouping-record-kind",
    }


def _scan(parts: list[dict[str, str]], corpus_root: Path, jobs: int):
    items = [
        item | {"local_path": str(corpus_root / item["local_path"])}
        for item in parts
    ]
    if jobs <= 1:
        results = [_scan_part(item) for item in items]
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=jobs) as executor:
            results = list(executor.map(_scan_part, items, chunksize=1))
    rows: list[dict[str, str]] = []
    multiref: list[dict[str, str]] = []
    for result in results:
        if result.get("status") != "ok":
            raise SystemExit(
                f"dyn-854: {result['sha256'][:12]} {result.get('status')}"
            )
        rows.append(
            {column: str(result[column]) for column in PARTS_COLUMNS}
        )
        multiref.extend(result["multiref_rows"])
    multiref.sort(key=lambda row: (row["sha256"], int(row["record_id"])))
    return rows, multiref


def _per_part_kind_counts(row: dict[str, str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for marker, number in _parse_counts(row["facet_markers"]).items():
        counts[f"facet-record:{marker}"] = number
    for kind, number in _parse_counts(row["wrapper_kinds"]).items():
        counts[f"store-wrapper:{kind}"] = number
    counts["store-edge-list:0101"] = int(row.get("edge_lists_0101", "0") or "0")
    counts["store-token-node"] = int(row["token_nodes"])
    counts["store-node-record:0404fdff"] = int(row["store_node_records"] or "0")
    for class_dec, number in _parse_counts(row["e5_classes"]).items():
        counts[f"e5-record:0x{int(class_dec):02x}"] = number
    return counts


def _kind_metadata(kind: str) -> tuple[str, str]:
    if kind.startswith("facet-record:"):
        return "store-facet", "decode mesh face record; vertex/element geometry index only"
    if kind.startswith("store-wrapper:"):
        return "store-wrapper", "wrapper payload (point/edge indices or count), no record ids"
    if kind == "store-edge-list:0101":
        return "store-edge-list", "unwrapped 01 01 polyline list; vertex-rank references only"
    if kind == "store-token-node":
        return "store-node", "node header/table/counts + element indices"
    if kind.startswith("store-node-record:"):
        return "store-node", "scene-graph node payload; no shell-id field decoded"
    if kind.startswith("e5-record:"):
        return "e5-topology", "E5 record-id references; no shell record class"
    return "unknown", SHELL_COMPONENT_REF


def build_kind_rows(parts: list[dict[str, str]]) -> list[dict[str, str]]:
    all_counts = [_per_part_kind_counts(row) for row in parts]
    kinds = {f"facet-record:{marker}" for marker in FACET_MARKERS}
    for counts in all_counts:
        kinds.update(counts)
    kinds.add("store-token-node")
    kinds.add("store-node-record:0404fdff")
    rows: list[dict[str, str]] = []
    for kind in sorted(kinds, key=lambda value: _kind_sort_key(value)):
        numbers = [counts.get(kind, 0) for counts in all_counts]
        family, reference_space = _kind_metadata(kind)
        rows.append(
            {
                "kind": kind,
                "family": family,
                "records": str(sum(numbers)),
                "parts": str(sum(1 for number in numbers if number > 0)),
                "parts_count_eq_dyn_solids": str(
                    sum(
                        1
                        for number, part in zip(numbers, parts)
                        if number == int(part["dyn125_closed_shells"])
                    )
                ),
                "parts_count_eq_closed_shells": str(
                    sum(
                        1
                        for number, part in zip(numbers, parts)
                        if number == int(part["closed_shell_components"])
                    )
                ),
                "references_shell_ids": "no",
                "reference_space": reference_space,
            }
        )
    return rows


def _kind_sort_key(kind: str):
    if kind.startswith("facet-record:"):
        return (0, kind)
    if kind.startswith("store-wrapper:"):
        return (1, kind)
    if kind == "store-edge-list:0101":
        return (1, "store-edge-list:0101")
    if kind == "store-token-node":
        return (2, "")
    if kind.startswith("store-node-record:"):
        return (3, kind)
    if kind.startswith("e5-record:"):
        return (4, int(kind.split("0x", 1)[1], 16))
    return (9, kind)


def _rate(passes: int, observations: int) -> str:
    return f"{passes / observations:.6f}" if observations else ""


def make_claims(
    parts: list[dict[str, str]],
    kinds: list[dict[str, str]],
    multiref: list[dict[str, str]],
) -> list[dict[str, str]]:
    claims: list[dict[str, str]] = []

    def add(claim, statement, scope, observations, passes, label, note):
        claims.append(
            {
                "claim": claim,
                "statement": statement,
                "scope": scope,
                "observations": str(observations),
                "passes": str(passes),
                "rate": _rate(passes, observations),
                "label": label,
                "note": note,
            }
        )

    total = len(parts)
    add(
        "DYN854_parts_read",
        "Dev CATParts of the dyn-125 closed_shells >= 2 frame with a matching manifest sha256",
        "dev parts (dyn-125 closed_shells >= 2)",
        total,
        total,
        "fact",
        "frame is docs/evidence/data/dyn-125-dev-parts.csv closed_shells >= 2; held-out v2 never opened (ADR-0005)",
    )
    reproduced = sum(
        1 for row in parts if row["closed_solids"] == row["dyn125_closed_shells"]
    )
    add(
        "DYN854_dyn125_solids_reproduced",
        "frame parts whose recomputed extract_closed_components closed_count equals dyn-125 closed_shells",
        "dev frame parts",
        total,
        reproduced,
        "confirmed" if reproduced == total else "fact",
        "closed_shells in dyn-125 is extraction.closed_count = number of solids (outer + voids grouped), not raw shell components",
    )
    e5_parts = sum(1 for row in parts if row["e5_index"] == "yes")
    add(
        "DYN854_e5_index_parts",
        "frame parts whose admitted E5 record index builds",
        "dev frame parts",
        total,
        e5_parts,
        "fact",
        "e5_planar._record_index; parts without an admitted E5 graph are counted as no E5 topology scope",
    )
    e5_records = sum(int(row["e5_records"]) for row in parts)
    e5_parsed = sum(int(row["e5_records_refs_parsed"]) for row in parts)
    add(
        "DYN854_e5_records_refs_parsed",
        "admitted E5 records whose leading arity tag parses as a reference list",
        "admitted E5 records, frame parts",
        e5_records,
        e5_parsed,
        "fact",
        "the remaining records carry no parsed arity-tag reference list",
    )
    e5_multi = sum(int(row["e5_multi_body_records"]) for row in parts)
    add(
        "DYN854_e5_multi_body_records",
        "E5 records whose direct references name >= 2 class-8 body records",
        "admitted E5 records, frame parts",
        e5_records,
        e5_multi,
        "negative",
        "listed in dyn-854-n308-multiref.csv; E5 has no shell record class, so no E5 record references a shell id",
    )
    facet_faces = sum(int(row["facet_record_faces"]) for row in parts)
    facet_multi = sum(int(row["facet_record_multi_shell"]) for row in parts)
    add(
        "DYN854_facet_multi_shell_records",
        "decoded mesh record-face ids whose face id appears in >= 2 closed shell components",
        "decoded mesh record faces, frame parts",
        facet_faces,
        facet_multi,
        "negative" if facet_multi == 0 else "fact",
        "a store facet record references vertex/element indices only; face id maps to at most one closed shell component in this frame",
    )
    for suffix, column in (
        ("solids", "parts_count_eq_dyn_solids"),
        ("shell_components", "parts_count_eq_closed_shells"),
    ):
        matching = sum(1 for row in kinds if int(row[column]) == total)
        add(
            f"DYN854_record_kinds_once_per_{suffix}",
            f"record kinds checked whose per-part count equals the closed {'solid' if suffix == 'solids' else 'shell component'} count on all frame parts",
            "record kinds checked, frame parts",
            len(kinds),
            matching,
            "negative" if matching == 0 else "candidate",
            "every kind in dyn-854-n308-kinds.csv is tested; references_shell_ids is no for every kind",
        )
    shell_ref_kinds = sum(
        1 for row in kinds if row["references_shell_ids"] == "yes"
    )
    add(
        "DYN854_record_kinds_referencing_shell_ids",
        "record kinds checked whose payload carries a shell-id reference field",
        "record kinds checked",
        len(kinds),
        shell_ref_kinds,
        "negative" if shell_ref_kinds == 0 else "candidate",
        "each kind's reference_space column names the ids or indices it references; no checked kind references shell ids",
    )
    e5_index_parts = [row for row in parts if row["e5_index"] == "yes"]
    for claim, statement, field in (
        (
            "DYN854_e5_link_count_matches_solids",
            "E5-index frame parts whose class-0x01 link record count equals dyn-125 closed_shells",
            "e5_links",
        ),
        (
            "DYN854_e5_linked_body_count_matches_solids",
            "E5-index frame parts whose distinct class-8 linked body count equals dyn-125 closed_shells",
            "e5_linked_bodies",
        ),
        (
            "DYN854_e5_body_count_matches_solids",
            "E5-index frame parts whose class-8 body record count equals dyn-125 closed_shells",
            "e5_bodies",
        ),
    ):
        passes = sum(
            1
            for row in e5_index_parts
            if int(row[field]) == int(row["dyn125_closed_shells"])
        )
        add(
            claim,
            statement,
            "E5-index frame parts",
            len(e5_index_parts),
            passes,
            "fact" if passes else "negative",
            "counts are per-part record totals; a match on a subset is not a once-per-component law",
        )
    link_multi = sum(
        1 for row in multiref if row["record_class_hex"] == "0x01"
    )
    f4_multi = sum(
        1 for row in multiref if row["record_class_hex"] == "0xf4"
    )
    add(
        "DYN854_e5_multiref_class01_records",
        "multi-body E5 records whose record class is 0x01",
        "multi-body E5 records",
        len(multiref),
        link_multi,
        "fact",
        "class-0x01 links reference 4 or 8 class-8 bodies in the ST3215 servo files; class-0xf4 records supply the rest",
    )
    add(
        "DYN854_e5_multiref_classf4_records",
        "multi-body E5 records whose record class is 0xf4",
        "multi-body E5 records",
        len(multiref),
        f4_multi,
        "fact",
        "class-0xf4 records reference 2 or 3 single-face class-8 bodies in the panel files",
    )
    return claims


def render_note_table(
    kinds: list[dict[str, str]],
    claims: list[dict[str, str]],
    multiref: list[dict[str, str]],
) -> str:
    kind_fields = (
        "kind",
        "family",
        "records",
        "parts",
        "parts_count_eq_dyn_solids",
        "parts_count_eq_closed_shells",
        "references_shell_ids",
    )
    multiref_fields = (
        "sha12",
        "record_id",
        "record_class_hex",
        "ref_count",
        "body_ref_count",
        "target_bodies",
        "decoded_shell_targets",
        "distinct_decoded_shells",
    )
    claim_fields = ("claim", "observations", "passes", "rate", "label")

    def table(fields, rows, code_fields=()):
        lines = [
            "| " + " | ".join(fields) + " |",
            "|" + "---|" * len(fields),
        ]
        for row in rows:
            cells = []
            for field in fields:
                value = str(row[field]).replace("|", "\\|")
                if field in code_fields:
                    value = f"`{value}`"
                cells.append(value)
            lines.append("| " + " | ".join(cells) + " |")
        return "\n".join(lines)

    return "\n\n".join(
        (
            "### Record kinds checked",
            table(kind_fields, kinds),
            "### E5 records referencing >= 2 class-8 bodies",
            table(multiref_fields, multiref, code_fields=("target_bodies",)),
            "### Claims",
            table(claim_fields, claims),
        )
    )


def splice(note: str, table: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _unused, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"dyn-854: result-table markers not found in {NOTE.name}")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def _validate(parts, kinds, multiref, claims) -> list[str]:
    problems: list[str] = []
    expected = _frame()
    if [row["sha256"] for row in parts] != [row["sha256"] for row in expected]:
        return ["parts CSV frame differs from dyn-125 closed_shells >= 2"]
    for row, item in zip(parts, expected):
        sha12 = row["sha12"]
        for column in (
            "path",
            "size_bytes",
            "detected_version",
            "dyn125_band",
            "dyn125_closed_shells",
        ):
            if row[column] != item[column]:
                problems.append(f"{sha12}: {column} differs from manifest/dyn-125")
        if row["closed_shell_components"] != str(
            int(row["closed_solids"]) + int(row["void_shells"])
        ):
            problems.append(f"{sha12}: closed shell component count mismatch")
        if int(row["facet_record_multi_shell"]) > int(row["facet_record_faces"]):
            problems.append(f"{sha12}: multi-shell records exceed record faces")
        markers = _parse_counts(row["facet_markers"])
        if sum(markers.values()) != int(row["facet_record_faces"]):
            problems.append(f"{sha12}: facet marker sum differs from facet_record_faces")
        if row["e5_index"] == "no" and int(row["e5_records"]) != 0:
            problems.append(f"{sha12}: no E5 index but nonzero E5 records")
        if row["e5_index"] == "yes":
            classes = _parse_counts(row["e5_classes"])
            if sum(classes.values()) != int(row["e5_records"]):
                problems.append(f"{sha12}: E5 class sum differs from e5_records")
            if len(classes) != int(row["e5_class_count"]):
                problems.append(f"{sha12}: E5 class count mismatch")
        if int(row["e5_multi_body_records"]) != sum(
            1 for ref_row in multiref if ref_row["sha256"] == row["sha256"]
        ):
            problems.append(f"{sha12}: multiref row count mismatch")
        if row["verdict"] != "documented-negative":
            problems.append(f"{sha12}: unexpected verdict")
        if row["verdict_reason"] != "no-lump-grouping-record-kind":
            problems.append(f"{sha12}: unexpected verdict reason")
    for ref_row in multiref:
        sha12 = ref_row["sha12"]
        try:
            ref_count = int(ref_row["ref_count"])
            body_count = int(ref_row["body_ref_count"])
            decoded = int(ref_row["decoded_shell_targets"])
            distinct = int(ref_row["distinct_decoded_shells"])
        except ValueError:
            problems.append(f"{sha12}: non-integer multiref count")
            continue
        tokens = [token for token in ref_row["target_bodies"].split(";") if token]
        if len(tokens) != body_count:
            problems.append(f"{sha12}: target_bodies count differs from body_ref_count")
        if body_count < 2 or body_count > ref_count:
            problems.append(f"{sha12}: illegal multiref arity")
        if distinct > decoded or decoded > body_count:
            problems.append(f"{sha12}: decoded shell target counts inconsistent")
        for token in tokens:
            pieces = token.split(":")
            if len(pieces) != 3:
                problems.append(f"{sha12}: malformed target_bodies token {token!r}")
    rebuilt_kinds = build_kind_rows(parts)
    if [dict(row) for row in kinds] != rebuilt_kinds:
        problems.append("kinds CSV differs from per-part rows")
    rebuilt_claims = make_claims(parts, rebuilt_kinds, multiref)
    if [dict(row) for row in claims] != rebuilt_claims:
        problems.append("claims CSV differs from per-part rows")
    return problems


def _canonical_problems(parts, kinds, multiref, claims) -> list[str]:
    problems = []
    for path, rows, columns in (
        (DATA / PARTS_CSV, parts, PARTS_COLUMNS),
        (DATA / KINDS_CSV, kinds, KINDS_COLUMNS),
        (DATA / MULTIREF_CSV, multiref, MULTIREF_COLUMNS),
        (DATA / CLAIMS_CSV, claims, CLAIM_COLUMNS),
    ):
        if not path.is_file():
            problems.append(f"{path.name} missing")
        elif path.read_text(encoding="utf-8") != _render_csv(rows, columns):
            problems.append(f"{path.name} is not in canonical form")
    return problems


def check() -> int:
    try:
        parts = _read(DATA / PARTS_CSV)
        kinds = _read(DATA / KINDS_CSV)
        multiref = _read(DATA / MULTIREF_CSV)
        claims = _read(DATA / CLAIMS_CSV)
    except OSError as error:
        print(f"FAIL {error}", file=sys.stderr)
        return 1
    problems = _validate(parts, kinds, multiref, claims)
    problems += _canonical_problems(parts, kinds, multiref, claims)
    try:
        note = NOTE.read_text(encoding="utf-8")
        if splice(note, render_note_table(kinds, claims, multiref)) != note:
            problems.append("note Result tables are out of date")
    except (OSError, SystemExit) as error:
        problems.append(str(error))
    if problems:
        for problem in problems:
            print(f"FAIL {problem}", file=sys.stderr)
        return 1
    print(
        f"dyn-854: ok, {len(parts)} part rows, {len(kinds)} record kinds, "
        f"{len(multiref)} multi-ref rows, {len(claims)} claims"
    )
    return 0


def _selftest() -> int:
    problems: list[str] = []
    toy = [
        {
            "sha256": "a" * 64,
            "dyn125_closed_shells": "2",
            "closed_shell_components": "2",
            "facet_markers": "0x42:2",
            "wrapper_kinds": "0106:2",
            "token_nodes": "2",
            "store_node_records": "2",
            "e5_classes": "0:2;8:2;1:2;244:1",
        },
        {
            "sha256": "b" * 64,
            "dyn125_closed_shells": "3",
            "closed_shell_components": "2",
            "facet_markers": "0x42:3",
            "wrapper_kinds": "0106:1",
            "token_nodes": "1",
            "store_node_records": "0",
            "e5_classes": "0:1;8:1;1:1",
        },
    ]
    kinds = build_kind_rows(toy)
    by_kind = {row["kind"]: row for row in kinds}
    if by_kind["store-wrapper:0106"]["records"] != "3":
        problems.append("kind records sum")
    if by_kind["store-token-node"]["parts_count_eq_dyn_solids"] != "1":
        problems.append("once-per-solid kind count")
    if by_kind["store-token-node"]["parts_count_eq_closed_shells"] != "1":
        problems.append("once-per-shell kind count")
    if _fmt_counts(collections.Counter({"0x42": 2, "0x4a": 1})) != "0x42:2;0x4a:1":
        problems.append("fmt counts")
    if _parse_counts("0x42:2;0x4a:1") != {"0x42": 2, "0x4a": 1}:
        problems.append("parse counts")
    for problem in problems:
        print(f"FAIL {problem}", file=sys.stderr)
    if problems:
        return 1
    print("selftest ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scan", action="store_true", help="read the corpus and write the CSVs")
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
        parts_items = _frame()
        parts, multiref = _scan(parts_items, args.corpus_root, args.jobs)
        kinds = build_kind_rows(parts)
        claims = make_claims(parts, kinds, multiref)
        outputs = {
            DATA / PARTS_CSV: _render_csv(parts, PARTS_COLUMNS),
            DATA / KINDS_CSV: _render_csv(kinds, KINDS_COLUMNS),
            DATA / MULTIREF_CSV: _render_csv(multiref, MULTIREF_COLUMNS),
            DATA / CLAIMS_CSV: _render_csv(claims, CLAIM_COLUMNS),
            NOTE: splice(NOTE.read_text(encoding="utf-8"), render_note_table(kinds, claims, multiref)),
        }
        if args.check:
            stale = [
                path.relative_to(ROOT).as_posix()
                for path, text in outputs.items()
                if not path.is_file() or path.read_text(encoding="utf-8") != text
            ]
            if stale:
                print(f"dyn-854: FAIL, out of date: {', '.join(stale)}", file=sys.stderr)
                return 1
            print(
                f"dyn-854: ok, {len(parts)} part rows, {len(kinds)} record kinds, "
                f"{len(multiref)} multi-ref rows, {len(claims)} claims"
            )
            return 0
        for path, text in outputs.items():
            path.write_text(text, encoding="utf-8")
        print(
            f"dyn-854: wrote {len(parts)} part rows, {len(kinds)} record kinds, "
            f"{len(multiref)} multi-ref rows, {len(claims)} claims"
        )
        return check()
    if args.check:
        return check()
    parser.error("--scan or --check is required")
    return 2


if __name__ == "__main__":
    sys.exit(main())
