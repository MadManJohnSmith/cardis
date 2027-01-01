#!/usr/bin/env python3
"""Measure, on Dev, the claims that dyn-984 left ``not-checked`` or ``no-oracle``.

Each row of the output is one count: ``claim, measure, passed, of``.  The
laws are the committed decoders' own functions, run per file on Dev files.

Run from the repo root::

    PYTHONPATH=src python scripts/triage/scan_dyn985_format_claims.py --corpus-root <dir>
    PYTHONPATH=src python scripts/triage/scan_dyn985_format_claims.py --corpus-root <dir> --check
"""

from __future__ import annotations

import argparse
import bisect
import collections
import csv
import datetime
import io
import mmap
import struct
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/triage"))

import decode_big_form_points as big  # noqa: E402
import decode_composite_space  # noqa: E402
import decode_container_payloads as payloads  # noqa: E402
import decode_nested_store  # noqa: E402

from catpart import tail_catalog, trailer  # noqa: E402
from catpart.geometry import composite, facets, pool, seebody_gp, store  # noqa: E402
from catpart.geometry.errors import ExportError  # noqa: E402
from catpart.parametric import typed_values  # noqa: E402

MANIFEST = ROOT / "manifests/corpus-manifest.csv"
OUT = ROOT / "docs/evidence/data/dyn-985-format-claim-rates.csv"

MAGIC = b"V5_CFV2\x00"
REGISTRATION = b"\x11\x00\x00\x00DASSAULT-SYSTEMES"
#: d0..d9 of a directory record (container-table.md 3.3).
DIRECTORY = struct.Struct("<10I")
COS_TOL = 0.999


class Tally(collections.Counter):
    """``(claim, measure, "passed" | "of") -> count``."""

    def add(self, claim: str, measure: str, passed: bool, count: int = 1) -> None:
        self[claim, measure, "of"] += count
        self[claim, measure, "passed"] += count if passed else 0


# --- container table ------------------------------------------------------


def _directory(data, out: Tally, facts: dict) -> None:
    window = data[: payloads.SCAN_WINDOW]
    records = payloads.parse_table(window)
    if not records:
        return
    for rec in records:
        facts["f7"].append((rec["name1"], rec["f7"]))
    # Rows are located by d4 == 0x01000000 | k for k = 1, 2, ... in order.
    rows, at, k = [], 0, 1
    while k <= len(records):
        at_k = window.find(struct.pack("<I", 0x01000000 | k), at)
        if at_k < 16:
            break
        rows.append(DIRECTORY.unpack_from(window, at_k - 16) if at_k + 24 <= len(window) else None)
        at, k = at_k + 4, k + 1
    rows = [r for r in rows if r is not None]
    claim = "TB-field-sketch"
    out.add(claim, "tables: one row found for each record, k = 1..N", len(rows) == len(records))
    for row in rows:
        d0, d1, d2, d3, _d4, _d5, d6, d7, _d8, d9 = row
        out.add(claim, "rows: d0 high u16 is 0x00bf", d0 >> 16 == 0x00BF)
        out.add(claim, "rows: d1 is 0x2e", d1 == 0x2E)
        out.add(claim, "rows: d2 is 0", d2 == 0)
        out.add(claim, "rows: d3 is 0xe7000200 (the sketch says usually)", d3 == 0xE7000200)
        out.add(claim, "rows: d7 equals d6", d7 == d6)
        out.add(claim, "rows: d9 is 0", d9 == 0)
        out.add(claim, "rows: d0, d1, d2, d7, d9 all as sketched",
                (d0 >> 16, d1, d2, d9) == (0x00BF, 0x2E, 0, 0) and d7 == d6)


# --- streams, tail catalog, trailer ---------------------------------------


def _pool_spans(data, facts: dict) -> list[tuple[int, int]]:
    """The byte spans of the string pools of the OSMX streams that parse."""
    spans: list[tuple[int, int]] = []
    original = typed_values._pool

    def record(buf, pos, end):
        items = original(buf, pos, end)
        spans.append((pos, end))
        return items

    typed_values._pool = record
    try:
        at = data.find(b"OSMX")
        while at >= 0:
            try:
                typed_values._stream(data, at)
            except (typed_values._Malformed, IndexError):
                pass
            at = data.find(b"OSMX", at + 1)
    finally:
        typed_values._pool = original
    return sorted(spans)


def _osmx_parses(data, at: int) -> bool:
    try:
        typed_values._stream(data, at)
    except (typed_values._Malformed, IndexError):
        return False
    return True


def _osmx_has_header(data, at: int) -> bool:
    window = data[at : at + typed_values._HEADER_WINDOW]
    return window[4:5] >= b"\x81" and (b"\x7c\x03" in window or b"\x7c\x0c" in window)


def _regions_and_strings(path: Path, data, out: Tally, facts: dict) -> None:
    blocks, strings, _stats = payloads.scan_file(path, 4096, 3000)
    embedded = {c.start for c in tail_catalog.find_embedded_catalogs(data, len(data))}
    d8 = int.from_bytes(data[8:12], "big")
    for row in blocks:
        end = row["region_end"]
        if row["boundary_kind"] == "OSMX":
            out.add("UT-osmx-cb0001", "OSMX region ends: a whole stream parses there", _osmx_parses(data, end))
            out.add("UT-osmx-cb0001", "OSMX region ends: a version byte and a header chunk follow",
                    _osmx_has_header(data, end))
        elif row["boundary_kind"] == "CB0001":
            real = end in embedded or (end == d8 and tail_catalog.parse_tail_catalog(bytes(data[end:])) is not None)
            out.add("UT-osmx-cb0001", "CB0001 region ends: a catalog with its own end marker starts there", real)
    spans = _pool_spans(data, facts)
    starts = [s for s, _ in spans]
    for row in strings:
        framing, text, at = row["framing"], row["text"], int(row["string_offset"])
        if framing not in ("u32le-ascii", "u16le-ascii"):
            continue
        facts["framing"].append((text, framing))
        if framing == "u32le-ascii":
            i = bisect.bisect_right(starts, at) - 1
            out.add("UT-u32le-subformat", "u32le ASCII runs inside an OSMX string pool",
                    i >= 0 and at < spans[i][1])


def _filetime(raw: bytes) -> int:
    low, high = struct.unpack(">II", raw)
    return (high << 32) | low


def _year(ticks: int) -> int:
    try:
        return (datetime.datetime(1601, 1, 1) + datetime.timedelta(microseconds=ticks // 10)).year
    except OverflowError:
        return 0


def _tail(data, row: dict, out: Tally) -> None:
    size = len(data)
    d8 = int.from_bytes(data[8:12], "big")
    tail = bytes(data[d8:]) if 32 <= d8 < size else b""
    if tail[:16] != tail_catalog.CB0001 or len(tail) < 35:
        return
    first, second = struct.unpack_from(">II", tail, 27)
    out.add("UT-tail-var8", "catalogs: the second u32be of the 8 bytes is the file size", second == size)
    out.add("UT-tail-var8", "catalogs: the first u32be is under dword8", first < d8)
    decoded = tail_catalog.decode_extent_catalog(tail)
    # The same bytes read one earlier: two u16be counts, then the two u32be.
    count_a, count_b = struct.unpack_from(">HH", tail, 23)
    out.add("UT-cnt-high-byte", "catalogs: u16be at T+25 equals u16be at T+23 plus 1", count_b == count_a + 1)
    if tail[27]:
        out.add("UT-cnt-high-byte", "nonzero byte at T+27: dword8 is 2^24 or more", d8 >= 1 << 24)
    if d8 >= 1 << 24:
        out.add("UT-cnt-high-byte", "files with dword8 of 2^24 or more: the byte at T+27 is nonzero", tail[27] != 0)
    if decoded is not None:
        edges = {x for s in decoded.streams for e in s.extents for x in (e.start, e.start + e.length)}
        out.add("UT-tail-var8", "catalogs: the first u32be is a stream extent boundary", first in edges)
    if tail[16] == 0x55:
        out.add("UT-tag-0x55", "tag 0x55 files: the second u32be is the file size", second == size)
        out.add("UT-tag-0x55", "tag 0x55 files: the catalog decodes to its end (2.7)", decoded is not None)
    parsed = tail_catalog.parse_tail_catalog(tail)
    if parsed is None:
        return
    release = decode_nested_store.release_of(row["detected_version"])
    released = 1998 + int(release[1:]) - 1 if release.startswith("R") else None
    latest = 0
    for entry in parsed.entries:
        stamps = []
        for name, raw in entry.fixed.values.items():
            if "ts" not in name or not any(raw):
                continue
            ticks = _filetime(raw)
            year = _year(ticks)
            out.add("TL-ts8", "nonzero ts8 values: a FILETIME (low, high as u32be) in 1998-2027",
                    1998 <= year <= 2027)
            latest = max(latest, ticks)
            stamps.append(name)
        values = entry.fixed.values
        ts = [_filetime(values[n]) for n in ("ts1", "ts2", "ts3") if n in values and any(values[n])]
        if len(ts) == 3:
            out.add("TL-ts8", "entries with three values: ts1 is not older than ts2", ts[0] >= ts[1])
            out.add("TL-ts8", "entries with three values: ts3 is not older than ts2", ts[2] >= ts[1])
    # R1 shipped in 1998 and R(n) about a year after R(n-1): a loose lower bound.
    if latest and released:
        out.add("TL-ts8", "files: the latest ts8 year is not before 1998 + release - 1",
                _year(latest) >= released)


def _trailer(data, out: Tally, facts: dict) -> None:
    parsed = trailer.parse_trailer(data)
    at = data.find(REGISTRATION)
    tags = set()
    while at >= 0:
        block = trailer.parse_registration(data, at - 1) if at else None
        if block is not None:
            facts["codes"].append(block.code)
            tags.add(block.tag)
        at = data.find(REGISTRATION, at + 1)
    if tags:
        out.add("UT-reg-tag-meaning", "files: every registration block has the same tag", len(tags) == 1)
    if parsed is None:
        return
    dual = data[16:24] != b"\xff" * 8
    out.add("UT-F-nonzero", "F is nonzero exactly on dual-region files", (parsed.f != 0) == dual)
    if parsed.registration is not None:
        tag_m = parsed.registration.tag == "M"
        out.add("UT-reg-tag-meaning", "files: the tag is M exactly when F is nonzero", tag_m == (parsed.f != 0))
        out.add("UT-reg-tag-meaning", "files: the tag is M exactly on dual-region files", tag_m == dual)


# --- geometry --------------------------------------------------------------


def _spans(data):
    d8 = int.from_bytes(data[8:12], "big")
    blocks = store.valid_blocks(data)
    for blk, _name in blocks:
        try:
            span = store.locate_store(data, blk, blocks, d8)
        except Exception:  # noqa: BLE001 - a block without a store
            continue
        if span is not None:
            yield span


def _list_nodes(data, out: Tally) -> None:
    seen = set()
    for span in _spans(data):
        lo, hi = span.body_lo, span.body_hi
        try:
            groups, _kinds = pool.scan_pool_groups(data, lo, hi)
        except Exception:  # noqa: BLE001 - recorded by the exporter
            groups = []
        poolsets = [set(g.vertices) for g in groups if g.vertices]
        for pos, payload, count, _bound in composite._scan_token_nodes(data, lo, hi):
            if pos in seen:
                continue
            seen.add(pos)
            _list_node(payload, count, poolsets, out)


def _list_node(payload: bytes, count: int, poolsets: list[set], out: Tally) -> None:
    counts_end = composite._token_counts_end(payload)
    if counts_end is None or (count + 3) // 4 > composite.MAX_TABLE_BYTES:
        return
    header = payload[counts_end : counts_end + 4]
    if len(header) == 4 and header[:3] == composite.ATTRIBUTE_HEADER and header[3] in (1, 2):
        got = composite._attribute_table_decode(payload, count, [])
        out.add("GE-N6c-attr", "nodes with the 01 00 01 0k header: the walk after the array is exact",
                got is not None)
        if got is not None and poolsets:
            points = {pt for _v, pt in got[0] if pt is not None}
            out.add("GE-N6c-attr", "exact walks in a store with a pool: a pool group is re-listed",
                    any(p <= points for p in poolsets))
        return
    if header != b"\0\0\0\0":
        return
    try:
        composite.decode_region(payload, count)
        return
    except ExportError:
        pass
    found = composite._table_decode_extents(payload, count, counts_end)
    failed = "nodes with a zero block where the greedy skip fails"
    out.add("GE-N6b-extent", f"{failed}: some extent walks exact", found is not None)
    if found is None:
        return
    unique = found[0] != "ambiguous"
    out.add("GE-N6b-extent", "nodes where some extent walks exact: only one does", unique)
    if unique and poolsets:
        points = {pt for _v, pt in found[1] if pt is not None}
        out.add("GE-N6b-extent", "one-extent walks in a store with a pool: a pool group is re-listed",
                any(p <= points for p in poolsets))


def _seebody(data, out: Tally) -> None:
    pos = 0
    while (start := data.find(seebody_gp.NODE_MAGIC, pos)) >= 0:
        pos = start + len(seebody_gp.NODE_MAGIC)
        head = seebody_gp._try(seebody_gp._head_at, data, start)
        if head is None:
            continue
        at = start + seebody_gp.COUNTS_AT
        form = "04 04 fd ff .. ff ff 00" if data[at + 2] == 0 else "ff ff 02 00"
        node = seebody_gp._node_at(data, head)
        claim = "GE-SB1-countfirst"
        out.add(claim, f"see-body nodes of the form {form}: the points fit their counts", node.elems is not None)
        if data[at + 2] == 0:
            out.add(claim, "nodes of the form ff ff 00: the float count is escaped u32le", data[at + 3] == 0xFF)
        if node.elems is not None:
            _leading_keeps(data, head, node, out)
            pos = max(pos, node.end)


def _leading_keeps(data, head, node, out: Tally) -> None:
    """Planar faces that use a leading keep: is the origin where they need it?"""
    lead = 0
    while lead < len(node.elems) and node.elems[lead][1] is None:
        lead += 1
    if not lead:
        return
    points: list = []
    resolver = seebody_gp._KeepResolver(node.elems, points)
    cur = node.first_face
    for _ in range(head.n_faces if cur is not None else 0):
        face, _reached = seebody_gp._face_at(data, cur, seebody_gp._width(head.n_verts))
        if face is None:
            return
        cur = face.body.end
        body = face.body
        refs = [*body.corners, *(r for loop in body.strips + body.fans for r in loop)]
        if face.normal is None or any(r >= resolver.size for r in refs) or not any(r < lead for r in refs):
            continue
        found = seebody_gp._face_triangles(face, resolver, points)
        if found is None:
            continue
        origin = resolver.resolve(0)
        for tri in found[0]:
            if origin not in tri:
                continue
            cos = _cos(big._unit_normal(*(points[i] for i in tri)), face.normal)
            if cos is not None:
                out.add("GE-SB2-leadingkeep", "planar triangles that use the origin: parallel to the stored normal",
                        abs(cos) >= COS_TOL)
                out.add("GE-SB2-leadingkeep", "planar triangles that use the origin: same sense as the normal",
                        cos >= COS_TOL)


def _cos(unit, normal) -> float | None:
    size = sum(n * n for n in normal) ** 0.5
    if unit is None or not size:
        return None
    return sum(a * b for a, b in zip(unit, normal)) / size


def _composite_store(data, row: dict, out: Tally) -> None:
    audit = decode_composite_space.audit_part(data, row)
    kinds = audit["kinds"]
    if not kinds:
        return
    is_composite = pool.has_composite_space([bytes.fromhex(k) for k in kinds.split(";")])
    out.add("GE-F8-composite", "parts with a store: it is composite (edge group or ff opener)", is_composite)
    if not is_composite:
        return
    beyond = int(audit["facet_max_ref"] or -1) >= int(audit["pool_size"] or 0)
    out.add("GE-F8-composite", "composite stores: facet references exceed the pool", beyond)
    bat, records, elements = big.audit_part(data, row, with_internals=True)
    if bat["elem_decl"] in ("", None):
        return
    count = int(bat["elem_decl"])
    top = int(audit["max_ref_all"])
    if top >= 0:
        out.add("GE-N2N3-countlaw", "stores with references: element_count >= max ref + 1", count >= top + 1)
        out.add("GE-N2N3-countlaw", "stores with references: element_count == max ref + 1", count == top + 1)
    if str(bat["walk_end_ok"]) != "True" or str(bat["nice_ok"]) != "True":
        out.add("GE-M1-numbering", "composite stores with a list node: the table walk is exact", False)
        return
    out.add("GE-M1-numbering", "composite stores with a list node: the table walk is exact", True)
    written = [pt for _v, pt in elements if pt is not None]
    out.add("GE-M1-numbering", "walk-exact stores: the written points are in (x, y, z) order",
            written == sorted(written))
    out.add("GE-M1-numbering", "walk-exact stores: every pool vertex is re-listed", bool(bat["pool_absorbed"]))
    skips = {i for i, (_v, pt) in enumerate(elements) if pt is None}
    for mk, normal, loop, _o, _j in big.normal_loops(records):
        status, _res = big.loop_plane_status(loop, normal, elements, skips, count)
        committed = status in ("coplanar", "skipref") or (
            status == "nonplanar" and big.classify_loop_planes(loop, mk, elements, normal)[2] == "multi-plane"
        )
        out.add("GE-M1-numbering", "loops: coplanar, skip-ref or multi-plane (the row's criterion)", committed)
        if status in ("coplanar", "nonplanar"):
            out.add("GE-M1-numbering", "loops with all points written: coplanar with the stored normal",
                    status == "coplanar")
    _strip_semantics(data, row, elements, count, out)


def _strip_semantics(data, row: dict, elements, count: int, out: Tally) -> None:
    """Each normal-carrying loop, triangulated by the shipped reading."""
    for span in _spans(data):
        lo, hi = span.body_lo, span.body_hi
        try:
            _groups, kinds = pool.scan_pool_groups(data, lo, hi)
        except Exception:  # noqa: BLE001 - recorded by the exporter
            continue
        if not pool.has_composite_space(kinds):
            continue
        records, _n = composite.parse_strip_records(data, lo, hi, count, elements)
        for _o, mk, normal, counts, refs, _w in records:
            if mk not in facets.NORMAL_MARKERS_ALL:
                continue
            at = 0
            for size in counts:
                loop = refs[at : at + size]
                at += size
                if any(r >= len(elements) or elements[r][1] is None for r in loop):
                    continue
                for tri in big.loop_triangles(loop, mk):
                    cos = _cos(big._unit_normal(*(elements[r][1] for r in tri)), normal)
                    if cos is not None:
                        out.add("UT-strip-semantics", f"composite 0x{mk:02x} triangles: face the stored normal",
                                cos >= COS_TOL)
        return


def _nested_trailer(path: Path, row: dict, out: Tally) -> None:
    _file, stores, streams = decode_nested_store.scan_file(path, row)
    for number, item in enumerate(stores):
        a, e = item.get("trailer_A"), item.get("trailer_E")
        if a in ("", None) or e in ("", None) or int(e) == 0:
            continue
        edges = set()
        for s in (row_ for group in streams for row_ in group):
            if s["store_ordinal"] == item["store_ordinal"] and s["X"] not in ("", None):
                edges |= {int(s["X"]), int(s["X"]) + int(s["Y"]), int(s["Y"])}
        out.add("GE-N6a-AE", "stores with E != 0: E is a stream start, end or length of the store", int(e) in edges)
        out.add("GE-N6a-AE", "stores with E != 0: E equals the trailer length C", int(e) == int(item["trailer_C"]))


def measure(job: tuple[dict, str]) -> tuple[Tally, dict]:
    row, name = job
    path, out = Path(name), Tally()
    facts: dict = {"f7": [], "framing": [], "codes": []}
    with path.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
        if data[:8] != MAGIC:
            return out, facts
        _directory(data, out, facts)
        _tail(data, row, out)
        _trailer(data, out, facts)
        _regions_and_strings(path, data, out, facts)
        if row["kind"] == "part":
            _list_nodes(data, out)
            _seebody(data, out)
            _composite_store(data, row, out)
            _nested_trailer(path, row, out)
    return out, facts


def corpus_wide(facts: list[dict], out: Tally) -> None:
    """The measures that need every file at once."""
    f7: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    framings: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    files: collections.Counter = collections.Counter()
    codes: collections.Counter = collections.Counter()
    for found in facts:
        for name, value in found["f7"]:
            f7[name][value] += 1
        for text, framing in found["framing"]:
            framings[text][framing] += 1
        files.update({text for text, _ in found["framing"]})
        codes.update(found["codes"])
    for values in f7.values():
        out.add("TB-f7", "records: f7 is the commonest value of their container name", True,
                values.most_common(1)[0][1])
        out["TB-f7", "records: f7 is the commonest value of their container name", "of"] += (
            values.total() - values.most_common(1)[0][1]
        )
    for text, n in files.items():
        if n >= 2:
            out.add("PL-C4b-u16le", "strings framed in two or more files: always the same width",
                    len(framings[text]) == 1)
    out.add("TR-041803", "registration blocks whose code is 041803", True, codes["041803"])
    out["TR-041803", "registration blocks whose code is 041803", "of"] += codes.total() - codes["041803"]


def scan(corpus_root: Path, workers: int) -> str:
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        rows = [r for r in csv.DictReader(handle) if r["split"] == "dev" and r["magic_ok"] == "yes"]
    jobs = [(r, str(corpus_root / r["local_path"])) for r in rows]
    total, facts = Tally(), []
    with ProcessPoolExecutor(max_workers=workers) as pool_:
        for part, found in pool_.map(measure, jobs, chunksize=2):
            total.update(part)
            facts.append(found)
    corpus_wide(facts, total)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(("claim", "measure", "passed", "of"))
    writer.writerow(("(corpus)", "Dev files with the V5_CFV2 magic", len(rows), len(rows)))
    for claim, measured, kind in sorted(total):
        if kind == "of" and total[claim, measured, "of"]:
            writer.writerow((claim, measured, total[claim, measured, "passed"], total[claim, measured, "of"]))
    return out.getvalue()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path, default=ROOT)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--check", action="store_true", help="scan and compare; write nothing")
    args = parser.parse_args(argv)
    text = scan(args.corpus_root, min(args.workers, 4))
    if args.check:
        if not OUT.is_file() or OUT.read_text(encoding="utf-8") != text:
            print(f"{OUT.name} is stale", file=sys.stderr)
            return 1
        return 0
    OUT.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
