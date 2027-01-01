#!/usr/bin/env python3
"""dyn-962 (SRF-05): the dyn-856 torus sweep again, on whole streams.

dyn-856 left SRF-05 open on three ``0xcc`` records.  This script runs
``measure_part`` of dyn-856 with two changes: the file is first rebuilt with
every stream in one piece (``in_one_piece``, what the exporter does), and a
201-byte record whose frame is left-handed (``W = -(U x V)``) is read too.
``src/`` is not changed.

    --run OUT --corpus-root DIR   measure the Dev parts present under DIR
    --check                       corpus-free: claims follow from the CSVs
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import hashlib
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
RECORDS = DATA / "dyn-962-srf05-records.csv"
PARTS = DATA / "dyn-962-srf05-parts.csv"
RECORD_COLUMNS = (
    "sha256", "torus_id", "frame", "raw_decoded", "edges", "points", "points_exact",
    "max_residual", "map_points", "map_points_exact", "status",
)
PART_COLUMNS = ("sha256", "status", "records", "other_class_decoded", "mismatch_points", "mismatch_exact")


def _measure(job):
    row, corpus_root = job
    sys.path.insert(0, str(ROOT / "src"))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import build_dyn856_srf05_torus_0xcc_dev as base
    from catpart.geometry import e5_planar
    from catpart.stream_pieces import in_one_piece

    strict = getattr(e5_planar, "_strict_torus_basis", e5_planar._torus_basis)
    e5_planar._strict_torus_basis = strict

    def either_hand(payload):
        found = strict(payload)
        if found is not None or len(payload) != 201 or payload[0] != 0x80:
            return found
        w_axis = struct.unpack_from("<3d", payload, 73)
        flipped = bytearray(payload)
        struct.pack_into("<3d", flipped, 73, *(-value for value in w_axis))
        found = strict(bytes(flipped))
        return found and (*found[:3], w_axis, *found[4:])

    e5_planar._torus_basis = either_hand
    sha = row["sha256"]
    local = Path(corpus_root) / row["local_path"]
    raw = local.read_bytes()
    part = {"sha256": sha, "status": "sha-mismatch", "records": 0, "other_class_decoded": 0,
            "mismatch_points": 0, "mismatch_exact": 0}
    if hashlib.sha256(raw).hexdigest() != sha:
        return part, []
    try:
        whole = in_one_piece(raw)
        raw_index = e5_planar._record_index(raw) or {}
    except (IndexError, ValueError, struct.error) as error:
        part["status"] = f"unread:{type(error).__name__}"
        return part, []
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "part"
        path.write_bytes(whole)
        out = base.measure_part(
            dict(row, local_path=str(path), sha256=hashlib.sha256(whole).hexdigest()), "/"
        )
        index = e5_planar._record_index(whole) or {}
    part["status"] = out["status"]
    part["records"] = len(out["records"])
    part["other_class_decoded"] = sum(entry["decoded"] for entry in out["control_class"])
    if out["control_mismatch"]:
        part["mismatch_points"] = out["control_mismatch"]["points"]
        part["mismatch_exact"] = out["control_mismatch"]["exact"]
    records = []
    for entry in out["records"]:
        torus_id = entry["torus_id"]
        payload = index[torus_id][1]
        raw_record = raw_index.get(torus_id)
        residual = entry["max_residual"]
        records.append({
            "sha256": sha,
            "torus_id": torus_id,
            "frame": "none" if not entry["decoded"] else "direct" if strict(payload) else "indirect",
            "raw_decoded": int(bool(raw_record and strict(raw_record[1]))),
            "edges": entry["edges"],
            "points": entry["points"],
            "points_exact": int(entry["points_exact"]),
            "max_residual": "" if residual is None else f"{residual:.6g}",
            "map_points": entry["map_points"],
            "map_points_exact": int(entry["map_points_exact"]),
            "status": entry["status"],
        })
    return part, records


def _write(path, columns, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _read(path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def run(corpus_root, jobs):
    with (ROOT / "manifests" / "corpus-manifest.csv").open(newline="", encoding="utf-8") as handle:
        rows = [
            row for row in csv.DictReader(handle)
            if row["split"] == "dev" and row["kind"] == "part"
            and (Path(corpus_root) / row["local_path"]).is_file()
        ]
    rows.sort(key=lambda row: row["sha256"])
    parts, records = [], []
    with concurrent.futures.ProcessPoolExecutor(jobs) as pool:
        for part, found in pool.map(_measure, [(row, corpus_root) for row in rows]):
            parts.append(part)
            records.extend(found)
    _write(PARTS, PART_COLUMNS, parts)
    _write(RECORDS, RECORD_COLUMNS, sorted(records, key=lambda r: (r["sha256"], int(r["torus_id"]))))


def totals():
    parts, records = _read(PARTS), _read(RECORDS)
    return {
        "parts": len(parts),
        "parts_read": sum(p["status"] in ("ok", "no-index") for p in parts),
        "parts_with_record": len({r["sha256"] for r in records}),
        "parts_with_exact_record": len({r["sha256"] for r in records if r["status"] == "exact"}),
        "records": len(records),
        "records_indirect": sum(r["frame"] == "indirect" for r in records),
        "records_undecoded": sum(r["status"] == "undecoded" for r in records),
        "records_only_whole": sum(r["frame"] == "direct" and r["raw_decoded"] == "0" for r in records),
        "records_inexact": sum(r["status"] == "inexact" for r in records),
        "points": sum(int(r["points"]) for r in records),
        "points_exact": sum(int(r["points_exact"]) for r in records),
        "map_points": sum(int(r["map_points"]) for r in records),
        "map_points_exact": sum(int(r["map_points_exact"]) for r in records),
        "other_class_decoded": sum(int(p["other_class_decoded"]) for p in parts),
        "mismatch_points": sum(int(p["mismatch_points"]) for p in parts),
        "mismatch_exact": sum(int(p["mismatch_exact"]) for p in parts),
    }


def check():
    note = next((ROOT / "docs" / "evidence").glob("*dyn-962-*.md")).read_text(encoding="utf-8")
    bad = [f"| {key} | {value} |" for key, value in totals().items() if f"| {key} | {value} |" not in note]
    for row in bad:
        print("missing in note:", row)
    print("dyn-962:", "FAIL" if bad else "ok")
    return 1 if bad else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--corpus-root")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.run:
        run(args.corpus_root, args.jobs)
        for key, value in totals().items():
            print(f"| {key} | {value} |")
        return 0
    return check()


if __name__ == "__main__":
    sys.exit(main())
