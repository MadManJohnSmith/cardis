#!/usr/bin/env python3
"""Build the dyn-842 per-part verdicts for the 8 no-E5 topology parts (issue #816, N-233).

The frame is the #816 part list ``L2/no-e5-geometry|topology|store-recuperable-con-evidencia``:
the 8 Dev parts whose dyn-129 disposition is ``no-e5-geometry`` and whose
strongest dyn-151 store evidence is ``topology`` (``04 04 fd ff`` node
records, no pool, no vertex record, no bag-rep token).

``--scan --corpus-root DIR`` reads the 8 parts and the Dev ``CAASfd*`` /
``CAASdd*`` use-case samples the plate pair is checked against (sha-verified,
Dev only; no held-out file is opened, ADR-0005) and writes four CSVs:

* ``dyn-842-no-e5-topology-verdicts.csv`` -- one row per part: every node
  record inside the dyn-151 candidate spans (same union of intervals),
  classified; the facet records of the shipped scan; the compact see-body
  face-record candidates; the ``02 00 33 3x`` GP tags; the see-body vertex
  count law; today's export triangles; then the verdict.
* ``dyn-842-sfd-createplate-nodes.csv`` -- the 506 node records of
  ``3b9452edecb4`` (``CAASfdCreatePlate``) one per row: offset, size,
  class, the five header floats, the node id and, for a list node, its
  counts.
* ``dyn-842-plate-revision-pairs.csv`` -- the ADR-0010 revision-pair test:
  each ``CreatePlate`` against its ``EditPlate`` sibling, and the two
  ``CreatePlate`` parts against each other (spec-tree name sets, export
  triangles, L2 status in the dyn-129 frame, shared lattice placements,
  spec-tree names containing ``Plate``).
* ``dyn-842-plate-sibling-control.csv`` -- the control for that test: each
  ``CreatePlate`` against every other Dev ``CAASfd*`` / ``CAASdd*`` sample
  part (spec-tree names shared, and 64-byte chunks of the create part found
  verbatim in the sibling), so name containment is read against the whole
  sample set and not against one chosen sibling.

Node classes (first match wins):

* ``vertex`` -- a tessellated carrier: the ``a5 d4 68 53`` header
  signature, or the f32 sag ``0.2``, in the first 80 payload bytes;
* ``directory`` -- the payload carries UTF-16LE ``SceneGraph`` (the
  stage-13 scene-graph directory node);
* ``list-walk-exact`` / ``list-template`` / ``list-other`` -- the list
  token ``ff ff 02 00 01`` in the first 64 bytes: the shipped table walk
  (``composite.decode_node_points``) is exact, or it is not and the payload
  is at most 100 B (the stage-13 70-97 B template), or larger;
* ``attribute`` -- no token, payload at most 60 B;
* ``other`` -- anything else.

The verdict is a judgement per part (``JUDGEMENT``); ``--check`` holds each
judgement to the measured columns (``judgement_problems``), so a CSV that
moves under a verdict fails.

Default (no flag) and ``--check`` read committed CSVs only: they rebuild the
note's Result tables and check the frame against dyn-129, dyn-151, dyn-810
and dyn-822.

Run::

    PYTHONPATH=src python scripts/triage/build_dyn842_no_e5_topology_verdicts.py \\
        --scan --corpus-root DIR       # measure, write the CSVs and the tables
    python scripts/triage/build_dyn842_no_e5_topology_verdicts.py           # tables only
    python scripts/triage/build_dyn842_no_e5_topology_verdicts.py --check   # compare, write nothing
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import io
import re
import struct
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/triage"))
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2026-12-15-dyn-842-no-e5-topology-verdicts.md"
VERDICTS = DATA / "dyn-842-no-e5-topology-verdicts.csv"
NODES = DATA / "dyn-842-sfd-createplate-nodes.csv"
PAIRS = DATA / "dyn-842-plate-revision-pairs.csv"
CONTROL = DATA / "dyn-842-plate-sibling-control.csv"
BEGIN = "<!-- dyn-842:result-table:begin (written by the builder from the CSVs; do not edit) -->"
END = "<!-- dyn-842:result-table:end -->"

MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CENSUS = DATA / "dyn-129-census.csv"
STORE_PROBES = DATA / "dyn-151-store-probes.csv"
NEGATIVE_MAP = DATA / "dyn-810-p50-negative-map.csv"
RENDER_CHECK = DATA / "dyn-822-render-check.csv"

#: The #816 part list, in the issue's order.
PARTS = (
    "01bd888df54c",
    "05fe6c233d50",
    "314092359a7c",
    "3b9452edecb4",
    "8497f19a04c4",
    "89fad3db7102",
    "989d0dbbdf54",
    "d6aa6e71a25e",
)
ANCHOR = "3b9452edecb4"
#: (before, after, relation): the ADR-0010 revision-pair test.
PAIR_SPECS = (
    ("3b9452edecb4", "149f191ecf64", "create-vs-edit"),
    ("01bd888df54c", "50c37f72816f", "create-vs-edit"),
    ("01bd888df54c", "3b9452edecb4", "sdd-create-vs-sfd-create"),
)

#: The use-case sample sets the plate pair belongs to (Dev part rows only).
SIBLING_PREFIXES = (
    "online/CAAScdSfdUseCases/samples/CAASfd",
    "online/CAAScdSddUseCases/samples/CAASdd",
)
PLATE_NAME = "Plate"
CHUNK = 64
CHUNK_MIN_DISTINCT = 24

NEGATIVE = "documented-negative"
OPEN = "open"
REASON_TEXT = {
    "input-state": (
        "a CAA use-case input with no plate yet: no spec-tree name of the part contains "
        "Plate, while its EditPlate sibling adds the plate features, exports a mesh and "
        "passes L2; the store carries no face carrier. That the two files are saves of "
        "one model is not shown (the sibling control)"
    ),
    "no-face-carrier": (
        "no face carrier in the bytes probed: 0 facet records, 0 compact see-body face "
        "records, 0 face GP tags, no list node walks exact; the tessellated nodes are "
        "curve or point reps"
    ),
    "seebody-variant": (
        "CATSeeBodyCont carries compact face-record candidates and a vertex node whose "
        "declared float count equals its clean f32 run, but the shipped see-body walk "
        "accepts no node (other framing), so no record is read"
    ),
    "no-rep-in-store": (
        "the located store holds a scene-graph directory and attribute nodes only, no rep; "
        "the bytes outside the store (CGMGeom, CATPrtCont) are not probed here"
    ),
}
REOPEN = {
    "input-state": (
        "a plate or body feature found in the part's spec tree, or a face carrier in its "
        "bytes outside the probed spans; or the owner counts input-state parts in the L2 "
        "denominator differently (dyn-129 options)"
    ),
    "no-face-carrier": (
        "a face carrier found outside the probed spans, or a 02 00 33 3x record shown to "
        "bound a face; the curve reps are display, not mesh (#818)"
    ),
    "seebody-variant": (
        "a node law for this framing (P1g or count-first float count, xyz words right after "
        "the header) plus a record walk that closes byte-exact and gives a manifold mesh on "
        "2 or more of the 3 parts, with a synthetic fixture and Rust parity"
    ),
    "no-rep-in-store": (
        "a decode of the CGMGeom or CATXDocLinkCont bytes that yields a bounded face, or a "
        "tessellated rep found outside the dyn-151 spans"
    ),
}
#: sha12 -> reason class (the verdict follows from the class).
JUDGEMENT = {
    "01bd888df54c": "input-state",
    "05fe6c233d50": "no-face-carrier",
    "314092359a7c": "seebody-variant",
    "3b9452edecb4": "input-state",
    "8497f19a04c4": "no-rep-in-store",
    "89fad3db7102": "seebody-variant",
    "989d0dbbdf54": "seebody-variant",
    "d6aa6e71a25e": "no-face-carrier",
}
VERDICT_OF = {
    "input-state": NEGATIVE,
    "no-face-carrier": NEGATIVE,
    "seebody-variant": OPEN,
    "no-rep-in-store": OPEN,
}

NODE_CLASSES = (
    "vertex",
    "directory",
    "list-walk-exact",
    "list-template",
    "list-other",
    "attribute",
    "other",
)
VERDICT_FIELDS = (
    "sha256",
    "path",
    "dyn129_disposition",
    "dyn151_node_records",
    "node_records",
    *(f"nodes_{c.replace('-', '_')}" for c in NODE_CLASSES),
    "vertex_count_law",
    "facet_records",
    "seebody_face_candidates",
    "seebody_scan",
    "gp_face_tags",
    "gp_other_tags",
    "cgmgeom_bytes",
    "export_triangles",
    "dyn822_shape_visible",
    "reason_class",
    "verdict",
    "reason",
    "reopen_criterion",
)
NODE_FIELDS = (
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
    "lattice_axis",
)
PAIR_FIELDS = (
    "before_sha12",
    "before_path",
    "after_sha12",
    "after_path",
    "relation",
    "names_before",
    "names_after",
    "names_shared",
    "names_before_only",
    "names_after_only",
    "before_only_names",
    "triangles_before",
    "triangles_after",
    "l2_before",
    "l2_after",
    "lattice_reps_before",
    "lattice_reps_after",
    "lattice_reps_shared",
    "plate_names_before",
    "plate_names_after",
)
CONTROL_FIELDS = (
    "before_sha12",
    "sibling_sha12",
    "sibling_path",
    "names_before",
    "names_shared",
    "names_before_only",
    "chunks_before",
    "chunks_shared",
    "plate_names_sibling",
)

NODE_MAGIC = b"\x04\x04\xfd\xff"
LIST_TOKEN = b"\xff\xff\x02\x00\x01"
COUNT_FIRST_TOKEN = b"\xff\xff\x00\xff"
HEADER_SIG = b"\xa5\xd4\x68\x53"
SAG = struct.pack("<f", 0.2)
SCENE_GRAPH = "SceneGraph".encode("utf-16-le")
GP_TAG = re.compile(rb"\x02\x00\x33[\x30-\x3f]")
SEEBODY_BLOCKS = ("CATSeeBodyCont", "CATBRepModeContainer")


# ---------------------------------------------------------------------------
# committed inputs


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _by_sha12(rows: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    return {r["sha256"][:12]: r for r in rows}


def dev_manifest() -> dict[str, dict[str, str]]:
    return _by_sha12([r for r in _read(MANIFEST) if r["split"] == "dev"])


# ---------------------------------------------------------------------------
# measurement (corpus, --scan only)


def _load_dyn151():
    spec = importlib.util.spec_from_file_location(
        "build_dyn151_store_probes", ROOT / "scripts/triage/build_dyn151_store_probes.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fmt(value: float) -> str:
    return f"{value:.9g}"


def _float_ok(value: float) -> bool:
    return value == 0.0 or 1e-30 < abs(value) < 1e5


def vertex_count_law(data: bytes, npos: int) -> bool:
    """Does the node's declared float count equal its clean f32 run?

    The count is the count-first token's u32le, or the P1g count after the
    zero byte at payload+25; the words start after the header signature,
    or after the sag where the signature is absent.
    """
    head = npos + 4
    sag = data.find(SAG, head, head + 80)
    if sag < 0:
        return False
    cf = data.find(COUNT_FIRST_TOKEN, head, sag)
    if cf >= 0:
        declared = int.from_bytes(data[cf + 4 : cf + 8], "little")
    elif data[head + 25] == 0:
        p = head + 26
        declared = int.from_bytes(data[p + 1 : p + 5], "little") if data[p] == 0xFF else data[p]
    else:
        return False
    sig = data.find(HEADER_SIG, sag, sag + 16)
    start = sig + 4 if sig >= 0 else sag + 4
    run = 0
    while start + 4 * run + 4 <= len(data) and _float_ok(
        struct.unpack_from("<f", data, start + 4 * run)[0]
    ):
        run += 1
    return declared > 0 and declared % 3 == 0 and run == declared


def classify(payload: bytes) -> tuple[str, int | None, int | None]:
    from catpart.geometry import composite
    from catpart.geometry.errors import ExportError

    if HEADER_SIG in payload[:80] or SAG in payload[:80]:
        return "vertex", None, None
    if SCENE_GRAPH in payload:
        return "directory", None, None
    tok = payload.find(LIST_TOKEN)
    if 0 <= tok <= 64:
        try:
            c1, p = composite.read_count(payload, tok + 5)
            c2, _ = composite.read_count(payload, p)
        except (IndexError, struct.error):
            return "other", None, None
        try:
            composite.decode_node_points(payload, c1)
        except (ExportError, IndexError, struct.error):
            return ("list-template" if len(payload) <= 100 else "list-other"), c1, c2
        return "list-walk-exact", c1, c2
    if len(payload) <= 60:
        return "attribute", None, None
    return "other", None, None


def lattice_axis(node_class: str, floats: tuple[float, ...]) -> str:
    """For a template rep or attribute node with f1 == 11.0: the axis its offset is on."""
    if node_class not in ("list-template", "attribute") or floats[1] != 11.0:
        return ""
    nonzero = [axis for axis, v in zip("xyz", floats[2:]) if v != 0.0]
    if not nonzero:
        return "origin"
    return nonzero[0] if len(nonzero) == 1 else "mixed"


def probe_spans(data: bytes, dyn151) -> list[tuple[int, int]]:
    """The dyn-151 union of candidate store spans (located, self-named, outer)."""
    from catpart.geometry import store

    d = [int.from_bytes(data[k : k + 4], "big") for k in range(0, 32, 4)]
    blocks = store.valid_blocks(data)
    intervals = []
    for blk, _name in blocks:
        try:
            span = store.locate_store(data, blk, blocks, d[2], container=store.CONTAINER_OTHER)
        except Exception:  # an ExportError is a classification, as in dyn-151
            span = None
        if span is not None:
            intervals.append((span.body_lo, span.body_hi))
    for span in dyn151.self_named_spans(data, blocks, d[2]):
        intervals.extend(span["intervals"])
    outer = dyn151.outer_wrapper(data, d[2], d[3])
    if outer is not None:
        intervals.append(outer["interval"])
    return dyn151.merge_intervals(intervals)


def node_rows(data: bytes, spans: list[tuple[int, int]]) -> list[dict[str, str]]:
    rows = []
    for lo, hi in spans:
        pos = data.find(NODE_MAGIC, lo, hi)
        while pos >= 0:
            end = data.find(NODE_MAGIC, pos + 4, hi)
            end = hi if end < 0 else end
            payload = bytes(data[pos + 4 : end])
            node_class, c1, c2 = classify(payload)
            floats = struct.unpack_from("<5f", payload, 5) if len(payload) >= 29 else (0.0,) * 5
            rows.append(
                {
                    "offset": str(pos),
                    "bytes": str(end - pos),
                    "node_class": node_class,
                    **{f"f{i}": _fmt(v) for i, v in enumerate(floats)},
                    "node_id": str(int.from_bytes(payload[25:29], "little")) if len(payload) >= 29 else "",
                    "list_c1": "" if c1 is None else str(c1),
                    "list_c2": "" if c2 is None else str(c2),
                    "lattice_axis": lattice_axis(node_class, floats) if len(payload) >= 29 else "",
                    "_vertex_law": node_class == "vertex" and vertex_count_law(data, pos),
                }
            )
            pos = data.find(NODE_MAGIC, pos + 1, hi)
    return rows


def lattice_reps(rows: list[dict[str, str]]) -> Counter:
    """Multiset of (f2, f3, f4) offsets of the template reps with f1 == 11."""
    return Counter(
        (r["f2"], r["f3"], r["f4"])
        for r in rows
        if r["node_class"] == "list-template" and r["f1"] == "11"
    )


def plate_names(names: set[str]) -> int:
    return sum(1 for name in names if PLATE_NAME in name)


def chunks(data: bytes) -> list[bytes]:
    """Aligned 64-byte chunks with at least 24 distinct byte values (no padding runs)."""
    out = []
    for i in range(0, len(data) - CHUNK + 1, CHUNK):
        chunk = data[i : i + CHUNK]
        if len(set(chunk)) >= CHUNK_MIN_DISTINCT:
            out.append(chunk)
    return out


def siblings(manifest: dict[str, dict[str, str]]) -> list[str]:
    return sorted(
        (sha12 for sha12, r in manifest.items() if r["kind"] == "part" and r["path"].startswith(SIBLING_PREFIXES)),
        key=lambda sha12: manifest[sha12]["path"],
    )


def export_triangles(data: bytes) -> int:
    from catpart.geometry.export import _export_data

    return int(_export_data(data)[0]["triangle_count"])


def measure_part(data: bytes, dyn151) -> tuple[dict[str, str], list[dict[str, str]]]:
    from catpart.geometry import store

    import legacy_seebody_gp as seebody_gp
    from catpart.geometry.facets import scan_facets

    spans = probe_spans(data, dyn151)
    nodes = node_rows(data, spans)
    blocks = store.valid_blocks(data)
    ends = [b for b, _ in blocks[1:]] + [len(data)]
    sizes = {name: end - blk for (blk, name), end in zip(blocks, ends)}
    face_candidates = 0
    for (blk, name), end in zip(blocks, ends):
        if name in SEEBODY_BLOCKS:
            for regex in (seebody_gp._TAG_51_RE, seebody_gp._TAG_50_RE, seebody_gp._HDR_51_RE):
                face_candidates += sum(1 for _ in regex.finditer(data, blk, end))
    tags = Counter(m.group()[3] for m in GP_TAG.finditer(data))
    by_class = Counter(r["node_class"] for r in nodes)
    row = {
        "node_records": str(len(nodes)),
        **{f"nodes_{c.replace('-', '_')}": str(by_class.get(c, 0)) for c in NODE_CLASSES},
        "vertex_count_law": str(sum(1 for r in nodes if r["_vertex_law"])),
        "facet_records": str(sum(len(scan_facets(data, lo, hi).records) for lo, hi in spans)),
        "seebody_face_candidates": str(face_candidates),
        "seebody_scan": "none" if seebody_gp.scan_part(data) is None else "mesh",
        "gp_face_tags": str(tags.get(0x32, 0)),
        "gp_other_tags": str(sum(n for k, n in tags.items() if k != 0x32)),
        "cgmgeom_bytes": str(sizes.get("CGMGeom", 0)),
        "export_triangles": str(export_triangles(data)),
    }
    for r in nodes:
        del r["_vertex_law"]
    return row, nodes


def scan(corpus_root: Path) -> None:
    from catpart.parametric.spec_tree import scan_spec_tree

    dyn151 = _load_dyn151()
    manifest = dev_manifest()
    census = _by_sha12(_read(CENSUS))
    probes = _by_sha12(_read(STORE_PROBES))
    cache: dict[str, bytes] = {}

    def load(sha12: str) -> bytes:
        if sha12 not in cache:
            meta = manifest[sha12]  # KeyError: not a Dev part, never opened
            data = (corpus_root / meta["local_path"]).read_bytes()
            if hashlib.sha256(data).hexdigest() != meta["sha256"]:
                raise SystemExit(f"dyn-842: {sha12} does not match the manifest sha256")
            cache[sha12] = data
        return cache[sha12]

    verdict_rows, anchor_nodes = [], []
    for sha12 in PARTS:
        meta = manifest[sha12]
        measured, nodes = measure_part(load(sha12), dyn151)
        if sha12 == ANCHOR:
            anchor_nodes = nodes
        verdict_rows.append(
            {
                "sha256": meta["sha256"],
                "path": meta["path"],
                "dyn129_disposition": census[sha12]["disposition"],
                "dyn151_node_records": probes[sha12]["node_records"],
                **measured,
            }
        )
    names: dict[str, set[str]] = {}

    def spec_names(sha12: str) -> set[str]:
        if sha12 not in names:
            names[sha12] = {item.name for item in scan_spec_tree(load(sha12)).items}
        return names[sha12]

    pair_rows = []
    for before, after, relation in PAIR_SPECS:
        tris = {}
        reps = {}
        for sha12 in (before, after):
            data = load(sha12)
            spec_names(sha12)
            tris[sha12] = export_triangles(data)
            reps[sha12] = lattice_reps(node_rows(data, probe_spans(data, dyn151)))
        nb, na = names[before], names[after]
        pair_rows.append(
            {
                "before_sha12": before,
                "before_path": manifest[before]["path"],
                "after_sha12": after,
                "after_path": manifest[after]["path"],
                "relation": relation,
                "names_before": str(len(nb)),
                "names_after": str(len(na)),
                "names_shared": str(len(nb & na)),
                "names_before_only": str(len(nb - na)),
                "names_after_only": str(len(na - nb)),
                "before_only_names": ";".join(sorted(nb - na)),
                "triangles_before": str(tris[before]),
                "triangles_after": str(tris[after]),
                "l2_before": "fail" if before in census else "pass",
                "l2_after": "fail" if after in census else "pass",
                "lattice_reps_before": str(sum(reps[before].values())),
                "lattice_reps_after": str(sum(reps[after].values())),
                "lattice_reps_shared": str(sum((reps[before] & reps[after]).values())),
                "plate_names_before": str(plate_names(nb)),
                "plate_names_after": str(plate_names(na)),
            }
        )
    control_rows = []
    for before in sorted({b for b, _a, rel in PAIR_SPECS if rel == "create-vs-edit"}):
        nb = spec_names(before)
        mine = chunks(load(before))
        for sib in siblings(manifest):
            if sib == before:
                continue
            ns = spec_names(sib)
            data = load(sib)
            control_rows.append(
                {
                    "before_sha12": before,
                    "sibling_sha12": sib,
                    "sibling_path": manifest[sib]["path"],
                    "names_before": str(len(nb)),
                    "names_shared": str(len(nb & ns)),
                    "names_before_only": str(len(nb - ns)),
                    "chunks_before": str(len(mine)),
                    "chunks_shared": str(sum(1 for c in mine if c in data)),
                    "plate_names_sibling": str(plate_names(ns)),
                }
            )
    render = _by_sha12(_read(RENDER_CHECK))
    for row in verdict_rows:
        row.update(judge(row, render))
    _write(VERDICTS, VERDICT_FIELDS, verdict_rows)
    _write(NODES, NODE_FIELDS, anchor_nodes)
    _write(PAIRS, PAIR_FIELDS, pair_rows)
    _write(CONTROL, CONTROL_FIELDS, control_rows)


# ---------------------------------------------------------------------------
# verdicts and checks (committed CSVs only)


def judge(row: dict[str, str], render: dict[str, dict[str, str]]) -> dict[str, str]:
    sha12 = row["sha256"][:12]
    klass = JUDGEMENT[sha12]
    return {
        "dyn822_shape_visible": render[sha12]["shape_visible"],
        "reason_class": klass,
        "verdict": VERDICT_OF[klass],
        "reason": REASON_TEXT[klass],
        "reopen_criterion": REOPEN[klass],
    }


def judgement_problems(row: dict[str, str], pairs: list[dict[str, str]]) -> list[str]:
    """Measured columns a row's reason class requires; one message per failure."""
    sha12 = row["sha256"][:12]
    n = {k: int(v) for k, v in row.items() if v.lstrip("-").isdigit()}
    lists = n["nodes_list_walk_exact"] + n["nodes_list_template"] + n["nodes_list_other"]
    klass = row["reason_class"]
    rules: dict[str, bool] = {"face records 0": n["facet_records"] == 0 and n["gp_face_tags"] == 0}
    rules["export triangles 0"] = n["export_triangles"] == 0
    if klass == "input-state":
        mine = [
            p for p in pairs if p["before_sha12"] == sha12 and p["relation"] == "create-vs-edit"
        ]
        rules["one create-vs-edit pair"] = len(mine) == 1
        if len(mine) == 1:
            p = mine[0]
            rules["no plate name in the part"] = p["plate_names_before"] == "0"
            rules["sibling adds plate names"] = int(p["plate_names_after"]) > 0
            rules["sibling has a mesh and passes"] = (
                int(p["triangles_after"]) > 0 and p["l2_after"] == "pass"
            )
        rules["no list node walks"] = n["nodes_list_walk_exact"] == 0
        rules["no see-body face record"] = n["seebody_face_candidates"] == 0
    elif klass == "no-face-carrier":
        rules["no see-body face record"] = n["seebody_face_candidates"] == 0
        rules["no list node walks"] = n["nodes_list_walk_exact"] == 0
        rules["no shape in dyn-822"] = row["dyn822_shape_visible"] == "no"
    elif klass == "seebody-variant":
        rules["see-body face candidates"] = n["seebody_face_candidates"] > 0
        rules["shipped see-body scan empty"] = row["seebody_scan"] == "none"
        rules["vertex count law holds"] = n["vertex_count_law"] > 0
    elif klass == "no-rep-in-store":
        rules["no rep node"] = n["nodes_vertex"] == 0 and lists == 0
        rules["no see-body face record"] = n["seebody_face_candidates"] == 0
    else:
        rules["known reason class"] = False
    return [f"{sha12} {klass}: {name}" for name, ok in rules.items() if not ok]


def check_frame(rows, nodes, pairs, control) -> list[str]:
    problems = []
    manifest = dev_manifest()
    census = _by_sha12(_read(CENSUS))
    probes = _by_sha12(_read(STORE_PROBES))
    negmap = _by_sha12(_read(NEGATIVE_MAP))
    if tuple(r["sha256"][:12] for r in rows) != PARTS:
        problems.append("verdict CSV rows are not the #816 part list")
    for r in rows:
        sha12 = r["sha256"][:12]
        if manifest.get(sha12, {}).get("sha256") != r["sha256"]:
            problems.append(f"{sha12}: not a Dev manifest row")
        if not census[sha12]["disposition"] == r["dyn129_disposition"] == "no-e5-geometry":
            problems.append(f"{sha12}: dyn-129 disposition moved")
        if probes[sha12]["evidence_class"] != "topology":
            problems.append(f"{sha12}: dyn-151 evidence class is not topology")
        if negmap[sha12]["owner_issue"] != "#813":
            problems.append(f"{sha12}: dyn-810 owner is not #813")
        if r["node_records"] != probes[sha12]["node_records"]:
            problems.append(f"{sha12}: node records {r['node_records']} != dyn-151")
        total = sum(int(r[f"nodes_{c.replace('-', '_')}"]) for c in NODE_CLASSES)
        if total != int(r["node_records"]):
            problems.append(f"{sha12}: node classes do not sum to node records")
        problems += judgement_problems(r, pairs)
    anchor = _by_sha12(rows)[ANCHOR]
    if str(len(nodes)) != anchor["node_records"]:
        problems.append("anchor node CSV row count != anchor node records")
    by_class = Counter(r["node_class"] for r in nodes)
    for c in NODE_CLASSES:
        if str(by_class.get(c, 0)) != anchor[f"nodes_{c.replace('-', '_')}"]:
            problems.append(f"anchor node CSV class {c} disagrees with the verdict row")
    if tuple((p["before_sha12"], p["after_sha12"], p["relation"]) for p in pairs) != PAIR_SPECS:
        problems.append("pair CSV rows are not PAIR_SPECS")
    creates = sorted({b for b, _a, rel in PAIR_SPECS if rel == "create-vs-edit"})
    want = [(b, s) for b in creates for s in siblings(manifest) if s != b]
    if [(c["before_sha12"], c["sibling_sha12"]) for c in control] != want:
        problems.append("sibling control rows are not every create part x every other sample part")
    for c in control:
        if manifest.get(c["sibling_sha12"], {}).get("path") != c["sibling_path"]:
            problems.append(f"{c['sibling_sha12']}: control sibling is not a Dev manifest row")
    return problems


# ---------------------------------------------------------------------------
# rendering


def _write(path: Path, fields, rows) -> None:
    path.write_text(render_csv(fields, rows), encoding="utf-8")


def render_csv(fields, rows) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(fields), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _table(rows: list[dict[str, str]]) -> str:
    def cell(value: object) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    keys = list(rows[0])
    lines = ["| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
    lines += ["| " + " | ".join(cell(row[k]) for k in keys) + " |" for row in rows]
    return "\n".join(lines)


def _short(path: str) -> str:
    return path.rsplit("/", 1)[-1].removesuffix(".CATPart")


def verdict_table(rows) -> list[dict[str, str]]:
    return [
        {
            "sha12": r["sha256"][:12],
            "part": f"`{_short(r['path'])}`",
            "nodes": r["node_records"],
            "vertex / dir / list (exact, template, other) / attr / other": (
                f"{r['nodes_vertex']} / {r['nodes_directory']} / {r['nodes_list_walk_exact']}, "
                f"{r['nodes_list_template']}, {r['nodes_list_other']} / {r['nodes_attribute']} / "
                f"{r['nodes_other']}"
            ),
            "facet rec.": r["facet_records"],
            "see-body face cand.": r["seebody_face_candidates"],
            "33 32 / other 33 3x": f"{r['gp_face_tags']} / {r['gp_other_tags']}",
            "dyn-822 shape": r["dyn822_shape_visible"],
            "verdict": r["verdict"],
            "reason class": r["reason_class"],
        }
        for r in rows
    ]


def anchor_tables(nodes) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    by = Counter((r["node_class"], r["bytes"]) for r in nodes)
    classes = [
        {"node class": c, "bytes": b, "nodes": str(n)}
        for (c, b), n in sorted(by.items(), key=lambda kv: (NODE_CLASSES.index(kv[0][0]), int(kv[0][1])))
    ]
    lattice = []
    for kind in ("list-template",):
        for axis in ("x", "y", "z", "origin"):
            slot = {"x": "f2", "y": "f3", "z": "f4"}.get(axis)
            vals = sorted(
                float(r[slot]) if slot else 0.0
                for r in nodes
                if r["node_class"] == kind and r["lattice_axis"] == axis
            )
            if not vals:
                continue
            steps = sorted({round(b - a, 3) for a, b in zip(vals, vals[1:])})
            lattice.append(
                {
                    "node class": kind,
                    "axis": axis,
                    "nodes": str(len(vals)),
                    "min": _fmt(vals[0]),
                    "max": _fmt(vals[-1]),
                    "steps": ", ".join(_fmt(s) for s in steps) or "-",
                }
            )
    return classes, lattice


def pair_table(pairs) -> list[dict[str, str]]:
    return [
        {
            "before": f"{p['before_sha12']} `{_short(p['before_path'])}`",
            "after": f"{p['after_sha12']} `{_short(p['after_path'])}`",
            "relation": p["relation"],
            "names before / after / shared": (
                f"{p['names_before']} / {p['names_after']} / {p['names_shared']}"
            ),
            "before-only names": p["before_only_names"] or "-",
            "triangles before / after": f"{p['triangles_before']} / {p['triangles_after']}",
            "L2 before / after": f"{p['l2_before']} / {p['l2_after']}",
            "lattice reps before / after / shared": (
                f"{p['lattice_reps_before']} / {p['lattice_reps_after']} / "
                f"{p['lattice_reps_shared']}"
            ),
        }
        for p in pairs
    ]


def control_table(pairs, control) -> list[dict[str, str]]:
    out = []
    for p in pairs:
        if p["relation"] != "create-vs-edit":
            continue
        mine = [c for c in control if c["before_sha12"] == p["before_sha12"]]
        edit = next(c for c in mine if c["sibling_sha12"] == p["after_sha12"])
        others = [c for c in mine if c["sibling_sha12"] != p["after_sha12"]]
        names = [int(c["names_shared"]) for c in others]
        chunk = [int(c["chunks_shared"]) for c in others]
        best = max(others, key=lambda c: int(c["chunks_shared"]))
        out.append(
            {
                "create part": f"{p['before_sha12']} `{_short(p['before_path'])}`",
                "siblings": str(len(mine)),
                "holding all names": str(sum(1 for c in mine if c["names_before_only"] == "0")),
                "with a Plate name": str(sum(1 for c in mine if c["plate_names_sibling"] != "0")),
                "names shared: EditPlate / others (min-max)": (
                    f"{edit['names_shared']} / {min(names)}-{max(names)} of {edit['names_before']}"
                ),
                "chunks shared: EditPlate / others (min-max)": (
                    f"{edit['chunks_shared']} / {min(chunk)}-{max(chunk)} of {edit['chunks_before']}"
                ),
                "most chunks shared": f"{best['sibling_sha12']} `{_short(best['sibling_path'])}`",
            }
        )
    return out


def render_tables(rows, nodes, pairs, control) -> str:
    classes, lattice = anchor_tables(nodes)
    reopen = [
        {"reason class": k, "verdict": VERDICT_OF[k], "reopen criterion (CSV column `reopen_criterion`)": v}
        for k, v in REOPEN.items()
    ]
    return "\n\n".join(
        (
            _table(verdict_table(rows)),
            _table(classes),
            _table(lattice),
            _table(pair_table(pairs)),
            _table(control_table(pairs, control)),
            _table(reopen),
        )
    )


def splice(note: str, table: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def load_committed():
    return _read(VERDICTS), _read(NODES), _read(PAIRS), _read(CONTROL)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    parser.add_argument("--scan", action="store_true", help="measure the parts (needs --corpus-root)")
    parser.add_argument("--corpus-root", type=Path, help="directory holding the manifest's local_path")
    args = parser.parse_args(argv)
    if args.scan:
        if args.corpus_root is None:
            parser.error("--scan needs --corpus-root")
        sys.path.insert(0, str(ROOT / "src"))
        scan(args.corpus_root)
    rows, nodes, pairs, control = load_committed()
    problems = check_frame(rows, nodes, pairs, control)
    render = _by_sha12(_read(RENDER_CHECK))
    for r in rows:
        want = judge(r, render)
        problems += [f"{r['sha256'][:12]}: column {k} is stale" for k, v in want.items() if r[k] != v]
    note_text = NOTE.read_text(encoding="utf-8")
    want_note = splice(note_text, render_tables(rows, nodes, pairs, control))
    if args.check:
        if note_text != want_note:
            problems.append(f"{NOTE.relative_to(ROOT).as_posix()} tables are out of date")
        if problems:
            for p in problems:
                print(f"dyn-842: FAIL {p}", file=sys.stderr)
            return 1
        print(f"dyn-842: ok, {len(rows)} parts, {len(nodes)} anchor nodes, {len(pairs)} pairs")
        return 0
    NOTE.write_text(want_note, encoding="utf-8")
    for p in problems:
        print(f"dyn-842: WARN {p}", file=sys.stderr)
    print(f"dyn-842: wrote the note's tables, {len(rows)} parts")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
