#!/usr/bin/env python3
"""Measure, on Dev, the format claims labelled ``candidate`` or ``open``.

Each row of the output is one count: ``claim, measure, passed, of``.  Where a
committed decoder already defines the measure, its per-file function is run
unchanged, on Dev files only (the scripts' own ``main`` also reads held-out
rows and rewrites their committed CSVs).

Run from the repo root::

    PYTHONPATH=src python scripts/triage/scan_dyn984_format_claims.py --corpus-root <dir>
    PYTHONPATH=src python scripts/triage/scan_dyn984_format_claims.py --corpus-root <dir> --check
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import mmap
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/triage"))

import decode_composite_space  # noqa: E402
import decode_container_payloads  # noqa: E402
import decode_nested_store  # noqa: E402
import decode_vertex_pool  # noqa: E402

from catpart import tail_catalog, trailer  # noqa: E402

MANIFEST = ROOT / "manifests/corpus-manifest.csv"
OUT = ROOT / "docs/evidence/data/dyn-984-format-claim-rates.csv"

MAGIC = b"V5_CFV2\x00"
REGISTRATION = b"\x11\x00\x00\x00DASSAULT-SYSTEMES"
#: The names that the space-flag claim lists beside ``Cont_*``.
SPACE_NAMES = {"CATIA1", "Format", "CATPreview"}


class Tally(collections.Counter):
    """``(claim, measure, "passed" | "of") -> count``."""

    def add(self, claim: str, measure: str, passed: bool, count: int = 1) -> None:
        self[claim, measure, "of"] += count
        self[claim, measure, "passed"] += count if passed else 0


def _space_named(name: str) -> bool:
    return name.startswith("Cont_") or name in SPACE_NAMES


def _tail(data, row: dict, out: Tally) -> None:
    size = len(data)
    d8 = int.from_bytes(data[8:12], "big")
    tail = bytes(data[d8:]) if 32 <= d8 < size else b""
    if tail[:16] != tail_catalog.CB0001:
        return
    primary = tail_catalog.parse_tail_catalog(tail, resync=False)
    if primary is None:
        return
    decoded = tail_catalog.decode_extent_catalog(tail)
    out.add("TL-walk-ok", "primary walk completes", primary.walk_complete)
    out.add("TL-walk-ok", "extent decoder reads every record", decoded is not None)
    out.add("UT-e0-M-driver", "catalogs that keep the M law of tail-catalog.md 2.7", decoded is not None)
    out.add("UT-tag-0x55", "tail tag is 0x4e", tail[16] == 0x4E)
    if tail[16] == 0x55:
        out.add("UT-tag-0x55", "tag 0x55 files that have no trailer", not data[size - 8 : size] == trailer.MARKER)
        out.add("UT-tag-0x55", "tag 0x55 files of unknown version", row["detected_version"] in ("", "unknown"))
    high = primary.preamble["cnt_b"] >> 8
    out.add("UT-cnt-high-byte", "cntB high byte is zero", not high)
    if high:
        out.add("UT-cnt-high-byte", "files with a high byte that are over 8.9 MB", size > 8_900_000)
    if decode_nested_store.release_of(row["detected_version"]) == "R19":
        out.add("UT-cnt-high-byte", "R19 files that are over 18.6 MB", size >= 18_600_000)
    full = tail_catalog.parse_tail_catalog(tail)
    entries = full.entries
    if not entries:
        return
    own = [(e.name.text, e.fixed["space"]) for e in entries]
    # tail-catalog.md 2.7: the name before a record names it.
    shifted = [(a.name.text, b.fixed["space"]) for a, b in zip(entries, entries[1:])]
    for label, pairs in (("name after the record", own), ("name before the record (2.7)", shifted)):
        if not pairs:
            continue
        out.add("TL-space-flag", f"files where every space-1 entry has a listed name, {label}",
                all(_space_named(name) for name, space in pairs if space == 1))
        out.add("TL-space-flag", f"files where every Cont_ entry has space 1, {label}",
                all(space == 1 for name, space in pairs if name.startswith("Cont_")))


def _embedded(data, out: Tally) -> None:
    d8 = int.from_bytes(data[8:12], "big")
    for found in tail_catalog.find_embedded_catalogs(data, min(d8, len(data))):
        out.add("TL-emb-padding", "embedded catalogs followed by a zero byte",
                data[found.end : found.end + 1] == b"\x00")
        if found.nested:
            continue
        spans = [(e.x, e.x + e.y) for e in found.catalog.entries if e.y]
        if not spans:
            continue
        out.add("TL-emb-before", "bare catalogs: every entry region ends before it",
                all(end <= found.start for _, end in spans))
        out.add("TL-emb-before", "bare catalogs: the last region ends at it",
                max(end for _, end in spans) == found.start)


def _header_and_trailer(data, row: dict, out: Tally) -> None:
    out.add("UT-header-28-32", "header bytes 28-31 are zero", data[28:32] == b"\0\0\0\0")
    if data[16:24] != b"\xff" * 8:
        release = decode_nested_store.release_of(row["detected_version"])
        out.add("UT-dual-dwords", "dual-region headers that are not R19 or R21", release not in ("R19", "R21"))
    parsed = trailer.parse_trailer(data)
    if parsed is None:
        return
    out.add("UT-F-nonzero", "trailer F is 0", parsed.f == 0)
    if parsed.registration is None:
        return
    out.add("UT-reg-tag-meaning", "registration tag is M", parsed.registration.tag == "M")
    at, hits = data.find(REGISTRATION), []
    while at >= 0:
        if at and trailer.parse_registration(data, at - 1) is not None:
            hits.append(at - 1)
        at = data.find(REGISTRATION, at + 1)
    target = parsed.registration_offset
    out.add("UT-reg-others", "the trailer's B target is the last registration block", target == max(hits))
    out.add("UT-reg-others", "the trailer's B target is the first registration block", target == min(hits))
    out.add("UT-reg-others", "the file has one registration block only", len(hits) == 1)


def _payloads(path: Path, out: Tally) -> None:
    _blocks, _strings, stats = decode_container_payloads.scan_file(path, 4096, 3000)
    names = {
        "C1b": ("PL-C1b-join", "non-identity blocks whose GUID joins a name record"),
        "C4": ("C4", "non-tag34 ASCII runs that are length-prefixed"),
        "C4b": ("PL-C4b-u16le", "framed ASCII runs that are u16le"),
        "C5": ("C5", "UTF-16 runs that match a formula"),
    }
    for key, (claim, measure) in names.items():
        of, passed = stats["tallies"][key]
        out[claim, measure, "of"] += of
        out[claim, measure, "passed"] += passed


def _geometry(path: Path, data, row: dict, out: Tally) -> None:
    _frow, pools = decode_vertex_pool.scan_file(path, row)
    for pool in pools:
        out.add("GE-P4-scale", "pool groups with all components at most 1e5",
                str(pool["vertex_plausible"]) == "True")
    if pools:
        out.add("GE-P4-scale", "parts with all pool groups at most 1e5",
                all(str(p["vertex_plausible"]) == "True" for p in pools))
    if _frow.get("n_strip_candidates"):
        out.add("GE-P5-facet", "parts with strip candidates where a facet parses strictly",
                _frow["n_facets_strict"] > 0)

    _file, stores, _streams = decode_nested_store.scan_file(path, row)
    for store in stores:
        a, e = store.get("trailer_A"), store.get("trailer_E")
        if a in ("", None) or e in ("", None):
            continue
        out.add("GE-N6a-AE", "stores where A = 0 exactly when E != 0", (int(a) == 0) == (int(e) != 0))
        out.add("GE-N6a-AE", "stores with A = 1", int(a) == 1)

    audit = decode_composite_space.audit_part(data, row)
    kinds = audit["kinds"]
    if kinds and ("0102" in kinds or kinds.startswith("ff") or ";ff" in kinds):
        if int(audit["edge_groups"] or 0):
            out.add("GE-E1-edge", "edge-carrying stores whose edge walk lands exactly",
                    str(audit["edge_walk_ok"]) == "True")
        out.add("GE-E3-unwrapped", "composite stores with un-wrapped edge lists",
                bool(int(audit["unwrapped_lists"] or 0)))
    # ponytail: whole-file search, not limited to CGMGeom regions
    out.add("GE-V7", "parts with a 2-0 or 2X-0 tag",
            data.find(b"\x03\x00\x00\x002-0") >= 0 or data.find(b"\x04\x00\x00\x002X-0") >= 0)


def measure(job: tuple[dict, str]) -> Tally:
    row, name = job
    path, out = Path(name), Tally()
    with path.open("rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
        if data[:8] != MAGIC:
            return out
        _header_and_trailer(data, row, out)
        _tail(data, row, out)
        _embedded(data, out)
        _payloads(path, out)
        if row["kind"] == "part":
            _geometry(path, data, row, out)
    return out


def scan(corpus_root: Path, workers: int) -> str:
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        rows = [r for r in csv.DictReader(handle) if r["split"] == "dev" and r["magic_ok"] == "yes"]
    jobs = [(r, str(corpus_root / r["local_path"])) for r in rows]
    total = Tally()
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for part in pool.map(measure, jobs, chunksize=4):
            total.update(part)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(("claim", "measure", "passed", "of"))
    writer.writerow(("(corpus)", "Dev files with the V5_CFV2 magic", len(rows), len(rows)))
    for claim, measured, kind in sorted(total):
        if kind == "of":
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
