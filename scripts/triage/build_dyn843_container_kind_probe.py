#!/usr/bin/env python3
"""Probe ``CATSeeBodyCont`` / ``CATXDocLinkCont`` blocks for pinned kinds (dyn-843, N-211, #809).

dyn-151 found ``CATSeeBodyCont`` among the blocks of 43 of its 46 parts and
``CATXDocLinkCont`` in 3, "but neither located a store in this frame": the
shipped locator (:func:`catpart.geometry.store.locate_store`) needs a
``V5_CFV2`` header or a header-less ``CATIA_V5 CB0001`` catalog whose tail
passes the N6 trailer laws, and none of these 46 blocks has one.

This probe drops that framing requirement.  It scans the whole B3 block region
(:func:`catpart.geometry.store.probe_region`, the same region dyn-151
measured) for every pinned geometry kind, each accepted only under the gate
its committed decoder already applies, with no store header, catalog or body
bounds:

- ``pool-group``: a ``10 24 04 ff ff 00 00 00`` wrapper + ``01 06`` whose
  walked ``05 08 01`` vertex records equal the count field
  (:func:`catpart.geometry.pool.scan_pool_groups`, G2 P2g/P3);
- ``edge-group`` / ``trailer-opener`` / ``wrapper-other``: the same wrapper
  with sub-kind ``01 02``, ``ff ..`` or any other value (the W8 wrapper
  markers of ``unclassified.py``);
- ``facet-record``: a facet record with ``n > 0`` accepted by
  :func:`catpart.geometry.facets.scan_facets` whose references all fall
  inside the vertex pool decoded from the same region (G3: refs are ranks
  into the pool).  Records with no pool to index are counted in
  ``facet_records_unanchored`` and never decide the result: the 4-byte
  header pattern and the n = 0 tiling case accept chance bytes;
- ``seebody-node``: a ``04 04 fd ff`` node whose declared vertex region
  walks exact under the compact see-body law
  (``legacy_seebody_gp._node_at``: LCP table + write count, or the
  candidate full-XYZ framing);
- ``face-gp-subrecord``: a ``[20|30] 04 04 ff ff <BGR> [50|51]`` sub-record
  inside a file-wide ``CATSurfacicRep`` class record that passes the strict
  per-sub-record gate against that record's declared array
  (``legacy_face_gp``, the reader before #1119);
- ``surface-head``: an ``a5 03 34`` frame (class ``0x34``) whose payload head
  parses under :func:`catpart.geometry.surface.parse_surface_head`.

Report only, fail-closed: a candidate whose gate raises or rejects is not a
found kind (``pool_rejected`` counts wrappers whose walk refused).  The output
is one row per (part, block): ``<kind> found at offset <X>`` (the first
accepted kind by absolute file offset) or ``no pinned kind``.  Nothing is
decoded into a mesh, written or exported.

The frame is the ``CATSeeBodyCont``/``CATXDocLinkCont`` rows of
``dyn-151-store-probes-blocks.csv`` (46 blocks over 43 of the 46 parts).
Dev split only: a part whose manifest split is not ``dev`` is refused before
it is opened.

Run from the repository root::

    python scripts/triage/build_dyn843_container_kind_probe.py \
        --corpus-root /path/to/corpus-root          # the frame rows + summary
    python scripts/triage/build_dyn843_container_kind_probe.py \
        --corpus-root /path/to/corpus-root --control  # Dev-wide liveness control
    python scripts/triage/build_dyn843_container_kind_probe.py --check  # CI-safe

The control runs the same probe over the same two container families of every
Dev part present under the corpus root, so a kind that fires elsewhere but not
in the frame shows that the frame's result is not a dead detector.
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts/triage")]

import legacy_face_gp  # noqa: E402
import legacy_seebody_gp as seebody_gp  # noqa: E402
from catpart.geometry import face_gp, facets, pool, store, surface  # noqa: E402

DATA = ROOT / "docs/evidence/data"
DYN151_BLOCKS = DATA / "dyn-151-store-probes-blocks.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"

ROWS_NAME = "dyn-843-container-kind-probe.csv"
SUMMARY_NAME = "dyn-843-container-kind-probe-summary.csv"
CONTROL_NAME = "dyn-843-container-kind-probe-control.csv"

PROBED_CONTAINERS = ("CATSeeBodyCont", "CATXDocLinkCont")
NODE_RECORD = b"\x04\x04\xfd\xff"
BAG_TOKENS = (b"CAT3DBagRep", b"CATSurfacicRep")

KINDS = (
    "pool-group",
    "edge-group",
    "trailer-opener",
    "wrapper-other",
    "facet-record",
    "seebody-node",
    "face-gp-subrecord",
    "surface-head",
)

NO_KIND = "no pinned kind"

ROW_COLUMNS = (
    "sha256",
    "path",
    "disposition",
    "block_start",
    "block_name",
    "region_end",
    "region_bytes",
    "shipped_outcome",
    "pool_groups",
    "pool_vertices",
    "pool_rejected",
    "edge_groups",
    "trailer_openers",
    "wrapper_other",
    "facet_candidates",
    "facet_records_anchored",
    "facet_records_unanchored",
    "seebody_nodes",
    "seebody_node_vertices",
    "face_gp_subrecords",
    "face_gp_gated",
    "surface_frames",
    "surface_heads",
    "raw_node_magic",
    "raw_bag_tokens",
    "raw_v5_cfv2",
    "raw_cb0001",
    "kinds_found",
    "first_kind",
    "first_offset",
    "first_offset_in_block",
    "result",
)

SUMMARY_COLUMNS = ("section", "key", "count", "note")

CONTROL_COLUMNS = (
    "container",
    "kind",
    "blocks",
    "parts",
    "frame_blocks",
    "first_sha12",
)


def _wrapper_kind(sub_kind: bytes) -> str:
    if sub_kind == pool.POOL_SUBKIND:
        return "pool-group"
    if sub_kind == pool.EDGE_SUBKIND:
        return "edge-group"
    if sub_kind[:1] == b"\xff":
        return "trailer-opener"
    return "wrapper-other"


def probe_wrappers(data: bytes, lo: int, hi: int) -> dict[str, object]:
    """Every wrapper in ``[lo, hi)``; pool groups only when they walk exact."""
    wraps = store.find_all(data, pool.FULL_WRAP, lo, hi)
    found: list[tuple[int, str]] = []
    pool_vertices = 0
    rejected = 0
    for i, offset in enumerate(wraps):
        kind = _wrapper_kind(bytes(data[offset + 8 : offset + 10]))
        if kind != "pool-group":
            found.append((offset, kind))
            continue
        nxt = wraps[i + 1] if i + 1 < len(wraps) else hi
        try:
            groups, _ = pool.scan_pool_groups(data, offset, nxt)
        except Exception:  # ExportError: the P2g/P3 gate refused
            groups = []
        if groups:
            found.append((offset, kind))
            pool_vertices += sum(group.count_field for group in groups)
        else:
            rejected += 1
    return {"found": found, "pool_vertices": pool_vertices, "pool_rejected": rejected}


def probe_facets(data: bytes, lo: int, hi: int, pool_vertices: int) -> dict[str, object]:
    """Facet records with ``n > 0``; anchored only when the region's pool covers the refs."""
    try:
        scan = facets.scan_facets(data, lo, hi, clean_store=False)
    except Exception:
        return {"candidates": 0, "anchored": [], "unanchored": 0}
    anchored: list[int] = []
    unanchored = 0
    for record in scan.records:
        if record.n <= 0:
            continue
        if pool_vertices and max(record.refs) < pool_vertices:
            anchored.append(record.offset)
        else:
            unanchored += 1
    return {"candidates": scan.candidates, "anchored": anchored, "unanchored": unanchored}


def probe_seebody_nodes(data: bytes, lo: int, hi: int) -> list[tuple[int, int]]:
    """``(offset, n_verts)`` of every node whose declared vertex region walks exact."""
    out = []
    for offset in store.find_all(data, NODE_RECORD, lo, hi):
        try:
            node = seebody_gp._node_at(data, offset, len(data))
        except (IndexError, struct.error, ValueError):
            node = None
        if node is not None:
            out.append((offset, node[1]))
    return out


def probe_face_gp(data: bytes, lo: int, hi: int, spans) -> dict[str, object]:
    """Sub-records in ``[lo, hi)`` that pass the strict gate of their class record."""
    total = 0
    gated: list[int] = []
    for start, end, name in spans:
        if name != "CATSurfacicRep" or end <= lo or start >= hi:
            continue
        subs = legacy_face_gp._subrecord_positions(data, start, end)
        inside = [s for s in subs if lo <= s < hi]
        total += len(inside)
        if not inside:
            continue
        arrays = legacy_face_gp._declared_arrays(data, start, end)
        if not arrays:
            continue
        points = max(arrays, key=lambda item: item[3])[3]
        for j, sub_start in enumerate(subs):
            if not lo <= sub_start < hi:
                continue
            sub_end = subs[j + 1] if j + 1 < len(subs) else end
            try:
                ok = legacy_face_gp._gate_sub_record(
                    legacy_face_gp.decode_sub_record(data, sub_start, sub_end), points
                )
            except (IndexError, struct.error, ValueError):
                ok = False
            if ok:
                gated.append(sub_start)
    return {"total": total, "gated": gated}


def probe_surface(data: bytes, lo: int, hi: int) -> dict[str, object]:
    """``a5 03 34`` class-0x34 frames bounded by the block region, and their parsed heads."""
    frames = 0
    heads: list[int] = []
    pos = lo
    while True:
        hit = data.find(surface.SURFACE_MARKER, pos, hi)
        if hit < 0 or hit + 8 > hi:
            break
        pos = hit + 1
        record = surface._parse_frame(data, hit, hi)
        if record is None or record[2] != surface.SURFACE_CLASS:
            continue
        frames += 1
        try:
            head = surface.parse_surface_head(data, record[0], record[1])
        except (IndexError, struct.error, ValueError, OverflowError):
            head = None
        if head is not None:
            heads.append(hit)
    return {"frames": frames, "heads": heads}


def probe_block(data: bytes, blk: int, blocks, d8: int, spans) -> dict[str, object]:
    rend = store.probe_region(data, blk, blocks, d8)
    wrappers = probe_wrappers(data, blk, rend)
    fac = probe_facets(data, blk, rend, wrappers["pool_vertices"])
    nodes = probe_seebody_nodes(data, blk, rend)
    fgp = probe_face_gp(data, blk, rend, spans)
    surf = probe_surface(data, blk, rend)

    found: list[tuple[int, str]] = list(wrappers["found"])
    found += [(offset, "facet-record") for offset in fac["anchored"]]
    found += [(offset, "seebody-node") for offset, _ in nodes]
    found += [(offset, "face-gp-subrecord") for offset in fgp["gated"]]
    found += [(offset, "surface-head") for offset in surf["heads"]]
    found.sort()

    first_by_kind: dict[str, int] = {}
    count_by_kind: collections.Counter = collections.Counter()
    for offset, kind in found:
        first_by_kind.setdefault(kind, offset)
        count_by_kind[kind] += 1
    kinds_found = ";".join(
        f"{kind}:{count_by_kind[kind]}@{first_by_kind[kind]}"
        for kind in KINDS
        if kind in first_by_kind
    )
    wrap_counts = collections.Counter(kind for _, kind in wrappers["found"])
    row = {
        "region_end": rend,
        "region_bytes": rend - blk,
        "pool_groups": wrap_counts["pool-group"],
        "pool_vertices": wrappers["pool_vertices"],
        "pool_rejected": wrappers["pool_rejected"],
        "edge_groups": wrap_counts["edge-group"],
        "trailer_openers": wrap_counts["trailer-opener"],
        "wrapper_other": wrap_counts["wrapper-other"],
        "facet_candidates": fac["candidates"],
        "facet_records_anchored": len(fac["anchored"]),
        "facet_records_unanchored": fac["unanchored"],
        "seebody_nodes": len(nodes),
        "seebody_node_vertices": sum(n for _, n in nodes),
        "face_gp_subrecords": fgp["total"],
        "face_gp_gated": len(fgp["gated"]),
        "surface_frames": surf["frames"],
        "surface_heads": len(surf["heads"]),
        "raw_node_magic": len(store.find_all(data, NODE_RECORD, blk, rend)),
        "raw_bag_tokens": sum(
            len(store.find_all(data, token, blk, rend)) for token in BAG_TOKENS
        ),
        "raw_v5_cfv2": len(store.find_all(data, store.V5_CFV2, blk, rend)),
        "raw_cb0001": len(store.find_all(data, store.CB0001, blk, rend)),
        "kinds_found": kinds_found,
    }
    if found:
        offset, kind = found[0]
        row.update(
            first_kind=kind,
            first_offset=offset,
            first_offset_in_block=offset - blk,
            result=f"{kind} found at offset {offset}",
        )
    else:
        row.update(first_kind="", first_offset="", first_offset_in_block="", result=NO_KIND)
    return row


def load_frame() -> list[dict[str, str]]:
    with DYN151_BLOCKS.open(newline="", encoding="utf-8") as handle:
        rows = [r for r in csv.DictReader(handle) if r["block_name"] in PROBED_CONTAINERS]
    rows.sort(key=lambda r: (r["sha256"], int(r["block_start"])))
    return rows


def load_manifest() -> dict[str, dict[str, str]]:
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        return {row["sha256"]: row for row in csv.DictReader(handle)}


def measure_part(path: Path, frame_rows: list[dict[str, str]]) -> list[dict[str, object]]:
    data = path.read_bytes()
    sha = frame_rows[0]["sha256"]
    if hashlib.sha256(data).hexdigest() != sha:
        raise SystemExit(f"{path}: sha256 differs from the manifest row {sha}")
    d8 = int.from_bytes(data[8:12], "big") if len(data) >= 12 else 0
    blocks = store.valid_blocks(data)
    spans = face_gp._class_record_spans(data)
    out = []
    for frame in frame_rows:
        blk = int(frame["block_start"])
        if (blk, frame["block_name"]) not in blocks:
            raise SystemExit(f"{path}: block {blk} {frame['block_name']} not found")
        measured = probe_block(data, blk, blocks, d8, spans)
        if measured["region_bytes"] != int(frame["region_bytes"]):
            raise SystemExit(f"{path}: block {blk} region differs from dyn-151")
        out.append(
            {
                "sha256": sha,
                "path": frame["path"],
                "disposition": frame["disposition"],
                "block_start": blk,
                "block_name": frame["block_name"],
                "shipped_outcome": frame["outcome"],
                **measured,
            }
        )
    return out


def build_summary(rows) -> list[dict[str, str]]:
    out = []

    def add(section, key, count, note=""):
        out.append({"section": section, "key": key, "count": str(count), "note": note})

    parts = {r["sha256"] for r in rows}
    add("frame", "blocks", len(rows), "CATSeeBodyCont/CATXDocLinkCont rows of dyn-151 blocks CSV")
    add("frame", "parts", len(parts))
    for name, count in sorted(collections.Counter(r["block_name"] for r in rows).items()):
        add("frame_container", name, count)
    for name, count in sorted(collections.Counter(r["shipped_outcome"] for r in rows).items()):
        add("shipped_outcome", name, count, "dyn-151 locate_store outcome")
    found = [r for r in rows if r["result"] != NO_KIND]
    add("result", "kind-found", len(found))
    add("result", "no-pinned-kind", len(rows) - len(found))
    for name, count in sorted(collections.Counter(r["first_kind"] for r in found).items()):
        add("first_kind", name, count, "first accepted kind by offset, per block")
    for kind in KINDS:
        blocks_with = [r for r in rows if f"{kind}:" in r["kinds_found"]]
        add("kind_blocks", kind, len(blocks_with), "blocks where the kind was accepted")
        add(
            "kind_parts",
            kind,
            len({r["sha256"] for r in blocks_with}),
            "parts where the kind was accepted (src/ change needs >= 2)",
        )
    for column in (
        "pool_rejected",
        "facet_candidates",
        "facet_records_unanchored",
        "face_gp_subrecords",
        "surface_frames",
        "raw_node_magic",
        "raw_bag_tokens",
        "raw_v5_cfv2",
        "raw_cb0001",
    ):
        add("total", column, sum(int(r[column]) for r in rows), "reported, never decides")
        add(
            "blocks_nonzero",
            column,
            sum(1 for r in rows if int(r[column])),
            "reported, never decides",
        )
    return out


def cmd_control(args) -> int:
    """Liveness control: the same probe over every Dev part's two container families.

    Every Dev ``kind == part`` manifest row present under the corpus root is
    probed; the CSV counts, per (container, kind), the blocks and parts where
    the kind was accepted and how many of those blocks belong to the dyn-151
    frame.  A kind that fires elsewhere and not in the frame shows the
    negative is not a dead detector.
    """
    manifest = load_manifest()
    frame_keys = {(r["sha256"], int(r["block_start"])) for r in load_frame()}
    blocks_hit: collections.Counter = collections.Counter()
    parts_hit: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
    frame_hit: collections.Counter = collections.Counter()
    container_blocks: collections.Counter = collections.Counter()
    container_parts: dict[str, set[str]] = collections.defaultdict(set)
    probed = missing = 0
    for sha in sorted(manifest):
        meta = manifest[sha]
        if meta["split"] != "dev" or meta["kind"] != "part":
            continue
        path = Path(args.corpus_root) / meta["local_path"]
        if not path.exists():
            missing += 1
            continue
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            missing += 1
            continue
        probed += 1
        d8 = int.from_bytes(data[8:12], "big") if len(data) >= 12 else 0
        blocks = store.valid_blocks(data)
        spans = face_gp._class_record_spans(data)
        for blk, name in blocks:
            if name not in PROBED_CONTAINERS:
                continue
            container_blocks[name] += 1
            container_parts[name].add(sha)
            row = probe_block(data, blk, blocks, d8, spans)
            for kind in KINDS:
                if f"{kind}:" in row["kinds_found"]:
                    blocks_hit[(name, kind)] += 1
                    parts_hit[(name, kind)].add(sha)
                    if (sha, blk) in frame_keys:
                        frame_hit[(name, kind)] += 1
    rows = [
        {
            "container": "*",
            "kind": "dev-parts-probed",
            "blocks": "",
            "parts": str(probed),
            "frame_blocks": "",
            "first_sha12": "",
        },
        {
            "container": "*",
            "kind": "dev-parts-absent",
            "blocks": "",
            "parts": str(missing),
            "frame_blocks": "",
            "first_sha12": "",
        },
    ]
    for name in PROBED_CONTAINERS:
        rows.append(
            {
                "container": name,
                "kind": "all-blocks",
                "blocks": str(container_blocks[name]),
                "parts": str(len(container_parts[name])),
                "frame_blocks": "",
                "first_sha12": "",
            }
        )
        for kind in KINDS:
            shas = sorted(parts_hit[(name, kind)])
            rows.append(
                {
                    "container": name,
                    "kind": kind,
                    "blocks": str(blocks_hit[(name, kind)]),
                    "parts": str(len(shas)),
                    "frame_blocks": str(frame_hit[(name, kind)]),
                    "first_sha12": shas[0][:12] if shas else "",
                }
            )
    write_csv(args.out_dir / CONTROL_NAME, CONTROL_COLUMNS, rows)
    print(f"control: {probed} Dev parts probed, {missing} absent")
    return 0


def write_csv(path: Path, columns, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def cmd_build(args) -> int:
    frame = load_frame()
    manifest = load_manifest()
    by_part: dict[str, list[dict[str, str]]] = collections.defaultdict(list)
    for row in frame:
        by_part[row["sha256"]].append(row)
    rows = []
    for sha in sorted(by_part):
        meta = manifest[sha]
        if meta["split"] != "dev":
            raise SystemExit(f"{sha}: split {meta['split']} is not dev; refusing to open it")
        rows.extend(measure_part(Path(args.corpus_root) / meta["local_path"], by_part[sha]))
    rows = [{k: str(v) for k, v in row.items()} for row in rows]
    write_csv(args.out_dir / ROWS_NAME, ROW_COLUMNS, rows)
    write_csv(args.out_dir / SUMMARY_NAME, SUMMARY_COLUMNS, build_summary(rows))
    found = sum(1 for r in rows if r["result"] != NO_KIND)
    print(f"{len(rows)} blocks over {len(by_part)} parts: {found} with a pinned kind")
    return 0


def cmd_check(args) -> int:
    rows = read_csv(args.out_dir / ROWS_NAME)
    summary = read_csv(args.out_dir / SUMMARY_NAME)
    errors = []
    if not rows or tuple(rows[0].keys()) != ROW_COLUMNS:
        errors.append("rows header mismatch")
    if not summary or tuple(summary[0].keys()) != SUMMARY_COLUMNS:
        errors.append("summary header mismatch")
    frame = load_frame()
    keys = [(r["sha256"], r["block_start"], r["block_name"]) for r in rows]
    want = [(r["sha256"], r["block_start"], r["block_name"]) for r in frame]
    if keys != want:
        errors.append("rows are not exactly the dyn-151 CATSeeBodyCont/CATXDocLinkCont blocks")
    by_key = {(r["sha256"], r["block_start"]): r for r in frame}
    for row in rows:
        ref = by_key.get((row["sha256"], row["block_start"]))
        if ref is not None and row["region_bytes"] != ref["region_bytes"]:
            errors.append(f"region mismatch {row['sha256'][:12]}@{row['block_start']}")
        if row["result"] == NO_KIND:
            if row["kinds_found"] or row["first_kind"] or row["first_offset"]:
                errors.append(f"no-kind row carries a kind {row['sha256'][:12]}")
        else:
            expected = f"{row['first_kind']} found at offset {row['first_offset']}"
            if row["result"] != expected or row["first_kind"] not in KINDS:
                errors.append(f"result text mismatch {row['sha256'][:12]}@{row['block_start']}")
            first = int(row["first_offset"])
            if not int(row["block_start"]) <= first < int(row["region_end"]):
                errors.append(f"first offset outside region {row['sha256'][:12]}")
            if int(row["first_offset_in_block"]) != first - int(row["block_start"]):
                errors.append(f"relative offset mismatch {row['sha256'][:12]}")
    if summary != build_summary(rows):
        errors.append("summary does not reproduce from the rows")
    control = read_csv(args.out_dir / CONTROL_NAME)
    if not control or tuple(control[0].keys()) != CONTROL_COLUMNS:
        errors.append("control header mismatch")
    for crow in control:
        if crow["kind"] not in KINDS:
            continue
        frame_blocks = sum(
            1
            for r in rows
            if r["block_name"] == crow["container"] and f"{crow['kind']}:" in r["kinds_found"]
        )
        if int(crow["frame_blocks"]) != frame_blocks:
            errors.append(f"control frame_blocks mismatch {crow['container']}/{crow['kind']}")
        if int(crow["frame_blocks"]) > int(crow["blocks"]):
            errors.append(f"control frame exceeds total {crow['container']}/{crow['kind']}")
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    found = sum(1 for r in rows if r["result"] != NO_KIND)
    print(f"ok: {len(rows)} blocks, {found} with a pinned kind, {len(summary)} summary rows")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--out-dir", type=Path, default=DATA)
    parser.add_argument("--check", action="store_true")
    parser.add_argument(
        "--control", action="store_true", help="write the Dev-wide liveness control CSV"
    )
    args = parser.parse_args()
    if args.check:
        return cmd_check(args)
    if args.corpus_root is None:
        parser.error("--corpus-root is required unless --check")
    if args.control:
        return cmd_control(args)
    return cmd_build(args)


if __name__ == "__main__":
    raise SystemExit(main())
