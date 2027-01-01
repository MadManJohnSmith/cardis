#!/usr/bin/env python3
"""Read the 77 dyn-948 parts again and measure what model faces each one holds.

dyn-948 recorded its verdicts from scripts that were never committed.  This
scanner measures the same question with the committed readers, and derives a
verdict from the measurement alone.  It needs the Dev corpus.

Run from the repo root::

    PYTHONPATH=src python scripts/triage/scan_dyn983_l2_no_face.py --corpus-root <dir>
    PYTHONPATH=src python scripts/triage/scan_dyn983_l2_no_face.py --corpus-root <dir> --check

A face is **not** a model face when it is a plane bounded by four straight
p-curves and its edges are all at least 2e6 mm long (a reference plane), or all
1e5 or 1e6 mm long (a square of an axis system, which come three to a system).
Every other face counts as a model face, and so does a face that does not read.
Only the sha12 list is taken from dyn-948; its verdicts are not read here.
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import struct
import sys
import zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from catpart.brep import framed_solid, stored_topology
from catpart.brep.stored_extrusions import _runs
from catpart.geometry import early_brep, export, grid
from catpart.stream_pieces import in_one_piece

ROOT = Path(__file__).resolve().parents[2]
PARTS = ROOT / "docs/evidence/data/dyn-948-l2-no-face-census.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
OUT = ROOT / "docs/evidence/data/dyn-983-l2-no-face-scan.csv"

FIELDS = (
    "sha12", "magic", "record_layout", "faces", "reference_planes", "axis_squares",
    "model_faces", "lumps", "wires", "points", "unused_sweeps", "inflated_record_blocks",
    "export", "verdict",
)

# E5 record classes; the framed translation and the early chain use the same.
FACE, LOOP, EDGE, LUMP, WIRE, POINT = 0x200, 0x209, 0x1FF, 0x20D, 0x1F6, 0x20C
PLANE, LINE = 0xC8, 0x96
#: Extrusion and revolution supports: a surface that a curve can name.
SWEEPS = (0xD2, 0xD3)
#: The framed classes of a wire and of a point, which the framed translation drops.
FRAMED_WIRE, FRAMED_POINT = 0x5C, 0x64

Records = dict[int, tuple[int, tuple[int, ...], bytes]]


def _compact_records(found) -> Records:
    out: Records = {}
    for rid, (cls, payload) in (found or {}).items():
        parsed = stored_topology.references(payload)
        ids, end = parsed if parsed else ((), 0)
        out[rid] = (cls, ids, payload[end:])
    return out


def _early_records(data) -> Records:
    """The early chain without its translation, which refuses some whole files."""
    out: Records = {}
    for offset, rid, cls, end in early_brep._longest_chain(data):
        split = early_brep._split(data[offset + 16 : end])
        if split is not None:
            out[rid] = (cls, tuple(split[0]), split[1])
    return out


def _layouts(data):
    yield "e5", _compact_records(stored_topology.read_records(data))
    yield "framed", _compact_records(framed_solid.read_framed_records(data))
    yield "early", _early_records(data)


def _parameter(records: Records, record_id: int, curve: int) -> float | None:
    """The place of an edge end on ``curve``."""
    _cls, ids, tail = records.get(record_id, (None, (), b""))
    for head in (1, 4):  # a compact count (E5), or a u32 count (framed, early)
        if ids and len(tail) == head + 12 * len(ids):
            index = ids.index(curve) if curve in ids else 0
            return struct.unpack_from("<d", tail, head + 12 * index)[0]
    return None


def face_kind(records: Records, face_id: int) -> str:
    """``reference-plane``, ``axis-square`` or ``model``."""
    _cls, ids, _tail = records[face_id]
    if not ids or records.get(ids[0], (None,))[0] != PLANE:
        return "model"
    lengths = []
    for loop_id in ids[1:]:
        cls, uses, _ = records.get(loop_id, (None, (), b""))
        if cls != LOOP:
            return "model"
        for pcurve, edge_id in zip(uses[0::2], uses[1::2]):
            edge_cls, edge, _ = records.get(edge_id, (None, (), b""))
            if records.get(pcurve, (None,))[0] != LINE or edge_cls != EDGE or len(edge) < 4:
                return "model"
            ends = [_parameter(records, end, edge[0]) for end in edge[-2:]]
            if None in ends:
                return "model"
            lengths.append(abs(ends[1] - ends[0]))
    if len(lengths) != 4:
        return "model"
    if all(length >= 2e6 - 1 for length in lengths):
        return "reference-plane"
    if any(all(abs(length - side) < 1e-3 for length in lengths) for side in (1e5, 1e6)):
        return "axis-square"
    return "model"


def measure_records(records: Records) -> dict[str, int]:
    kinds = collections.Counter(
        face_kind(records, i) for i, (cls, _, _) in records.items() if cls == FACE
    )
    named = {r for cls, ids, _ in records.values() if cls == FACE for r in ids}
    squares, model = kinds["axis-square"], kinds["model"]
    if squares % 3:  # not whole axis systems: count them as model faces
        squares, model = 0, model + squares
    count = collections.Counter(cls for cls, _, _ in records.values())
    return {
        "faces": sum(kinds.values()),
        "reference_planes": kinds["reference-plane"],
        "axis_squares": squares,
        "model_faces": model,
        "lumps": count[LUMP],
        "wires": count[WIRE],
        "points": count[POINT],
        "unused_sweeps": sum(
            1 for i, (cls, _, _) in records.items() if cls in SWEEPS and i not in named
        ),
    }


def verdict(row: dict) -> str:
    """The verdict that the measurement supports, with dyn-948's five words."""
    if not row["magic"]:
        return "not a CATIA file"
    if int(row["model_faces"]):
        return "model solid" if int(row["lumps"]) else "model face"
    if not int(row["faces"]):
        return "no face record read"
    if int(row["unused_sweeps"]):
        return "unused construction surfaces only"
    if int(row["wires"]) or int(row["points"]):
        return "points or curves, with reference planes"
    return "reference planes only"


def _inflated_record_blocks(data: bytes) -> int:
    """zlib blocks whose content holds an E5 or early-chain record mark."""
    found = 0
    for head in (b"\x78\x01", b"\x78\x9c", b"\x78\xda"):
        at = data.find(head)
        while at >= 0:
            try:
                out = zlib.decompressobj().decompress(data[at:], 1 << 24)
            except zlib.error:
                out = b""
            if grid.E5_MARKER in out or early_brep.CHAIN_MARK in out:
                found += 1
            at = data.find(head, at + 1)
    return found


def measure(data: bytes) -> dict:
    row: dict = dict.fromkeys(FIELDS[1:-1], "")
    row["magic"] = int(data.startswith(b"V5_CFV2\0"))
    if not row["magic"]:
        return row
    joined = in_one_piece(data)
    # The layout that reads the most faces is the store of the part.
    layout, records = max(
        _layouts(joined),
        key=lambda found: sum(cls == FACE for cls, _, _ in found[1].values()),
    )
    row.update(measure_records(records), record_layout=layout)
    if layout == "framed":
        raw = collections.Counter(record[1] for run in _runs(joined) for record in run)
        row["wires"], row["points"] = raw[FRAMED_WIRE], raw[FRAMED_POINT]
    row["inflated_record_blocks"] = _inflated_record_blocks(joined)
    try:
        row["export"] = f"{len(export._export_data(data)[2])} triangles"
    except export.ExportError as exc:
        row["export"] = str(exc).split(":", 1)[0]
    return row


def _one(job: tuple[str, str]) -> dict:
    sha12, path = job
    row = measure(Path(path).read_bytes())
    row["sha12"] = sha12
    row["verdict"] = verdict(row)
    return row


def scan(corpus_root: Path, workers: int) -> str:
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        manifest = {r["sha256"][:12]: r for r in csv.DictReader(handle)}
    with PARTS.open(newline="", encoding="utf-8") as handle:
        wanted = [r["sha12"] for r in csv.DictReader(handle)]
    jobs = []
    for sha12 in wanted:
        if manifest[sha12]["split"] != "dev":
            raise SystemExit(f"{sha12} is not a Dev part")
        jobs.append((sha12, str(corpus_root / manifest[sha12]["local_path"])))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(_one, jobs))
    out = io.StringIO()
    writer = csv.DictWriter(out, FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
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
