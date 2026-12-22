#!/usr/bin/env python3
"""Census of the early-V5 B-rep record chain.

Early-V5 parts store the B-rep as a chain of records::

    u32le id | u16le class | b3 00 | u32le 0 | u32le len | body

The next record starts at ``start + len + 21``: the 16-byte header, the
``len``-byte body and 5 more body bytes the length field does not count
(the last 5 bytes of the body's final field, measured on
``1d1dfa2ab283``).  Classes are the CATIA object classes also used by
``src/catpart/geometry/e5_planar.py`` after masking to the low byte
(0x200 face, 0x208 body, 0x209 loop, 0x1ff edge use, 0xc8 plane,
0xc9 cylinder, ...).

For every Dev part the census scans the whole file in both byte orders
for the longest valid chain (a position already walked is not walked
again), records its container, start, record count, class histogram,
whether the chain closes on its own end, and what breaks it otherwise.

    python scripts/triage/early_brep_census.py --corpus-root <corpus> --jobs 12
    python scripts/triage/early_brep_census.py --check

The corpus run writes ``docs/evidence/data/early-brep-census.csv``, one row
per part and byte order that has a chain;
``--check`` validates the CSV's schema and internal sums without the
corpus.  Dev split only.
"""

from __future__ import annotations

import argparse
import csv
import multiprocessing
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "src"))

from catpart.geometry import store  # noqa: E402

#: Classes the chain carries (low byte is the e5_planar class).
KNOWN = {
    0x200, 0x208, 0x209, 0x1FF, 0x1FE, 0x0D, 0x0E, 0xC0, 0x96, 0x97, 0xC8,
    0xC9, 0xF1, 0xCB, 0xCC, 0xCA, 0xBF, 0xC1, 0x01, 0x08, 0x09, 0xFF, 0xD2,
    0x98, 0x9B, 0xA0, 0xE0, 0x0A, 0x64, 0x97, 0xF4, 0xF5, 0x1F4, 0x1F5,
}
MAX_PAYLOAD = 1_000_000
#: A chain is at least this many linked records and carries a body (0x208);
#: shorter matches are byte-pattern coincidences, not a B-rep.
MIN_CHAIN = 3
DEFAULT_OUT = "docs/evidence/data/early-brep-census.csv"
FIELDS = (
    "sha12", "path", "byte_order", "chain_start", "container", "records", "classes",
    "distinct_classes", "faces", "bodies", "loops", "planes", "cylinders", "fillets",
    "chain_end", "break_reason", "break_hex", "file_bytes",
)


def u16(buf, off, order):
    return int.from_bytes(buf[off : off + 2], order)


def u32(buf, off, order):
    return int.from_bytes(buf[off : off + 4], order)


def record_at(buf, pos, order="little", strict=False):
    """``(id, class, payload_len, end)`` or ``None``.

    ``strict`` requires the class to be one the E5 decoder knows; the
    chain itself also carries other CATIA classes (0x20c, 0x1f6, ...),
    so the walk does not restrict them.
    """
    if pos < 0 or pos + 21 > len(buf):
        return None
    cls = u16(buf, pos + 4, order)
    tag = b"\xb3\x00" if order == "little" else b"\x00\xb3"
    if buf[pos + 6 : pos + 8] != tag or u32(buf, pos + 8, order) != 0:
        return None
    if cls > 0x2FF or (strict and cls not in KNOWN):
        return None
    length = u32(buf, pos + 12, order)
    end = pos + 21 + length
    if length > MAX_PAYLOAD or end > len(buf):
        return None
    return u32(buf, pos, order), cls, length, end


def walk(buf, start, order, seen):
    """Records from ``start``; returns (records, break_pos, break_reason)."""
    records = []
    pos = start
    while True:
        rec = record_at(buf, pos, order)
        if rec is None:
            return records, pos, "bad-record"
        records.append((pos, rec[0], rec[1], rec[2]))
        seen.add(pos)
        pos = rec[3]
        if pos == len(buf):
            return records, pos, "eof"


def best_chain(buf, order):
    seen = set()
    best = ([], 0, 0, "none")
    tag = b"\xb3\x00" if order == "little" else b"\x00\xb3"
    occ = buf.find(tag)
    while occ >= 0:
        start = occ - 6
        if start not in seen and start >= 0 and record_at(buf, start, order, strict=True):
            records, brk, reason = walk(buf, start, order, seen)
            if (
                len(records) >= MIN_CHAIN
                and any(cls == 0x208 for _, _, cls, _ in records)
                and len(records) > len(best[0])
            ):
                best = (records, start, brk, reason)
        occ = buf.find(tag, occ + 1)
    return best


def container_of(blocks, pos):
    for start, name, end in blocks:
        if start <= pos < end:
            return name
    return "unnamed"


def process(spec):
    data = open(spec["file"], "rb").read()
    found = store.valid_blocks(data)
    d8 = int.from_bytes(data[8:12], "big") if len(data) >= 12 else 0
    blocks = [(b, n, store.probe_region(data, b, found, d8)) for b, n in found]
    rows = []
    for order in ("little", "big"):
        records, start, brk, reason = best_chain(data, order)
        if not records:
            continue
        classes = Counter(c for _, _, c, _ in records)
        rows.append(
            {
                "sha12": spec["sha12"],
                "path": spec["path"],
                "byte_order": order,
                "chain_start": start,
                "container": container_of(blocks, start),
                "records": len(records),
                "classes": ";".join(f"0x{k:03x}:{v}" for k, v in sorted(classes.items())),
                "distinct_classes": len(classes),
                "faces": classes.get(0x200, 0),
                "bodies": classes.get(0x208, 0),
                "loops": classes.get(0x209, 0),
                "planes": classes.get(0xC8, 0),
                "cylinders": classes.get(0xC9, 0),
                "fillets": classes.get(0xF1, 0),
                "chain_end": records[-1][0] + 21 + records[-1][3],
                "break_reason": reason,
                "break_hex": "" if reason == "eof" else data[brk : brk + 16].hex(" "),
                "file_bytes": len(data),
            }
        )
    return rows


def manifest(root):
    out = {}
    with open(os.path.join(root, "manifests/corpus-manifest.csv"), newline="") as fh:
        for row in csv.DictReader(fh):
            if row["split"] == "dev" and row["kind"] == "part":
                out[row["sha256"]] = row
    return out


def specs(root, corpus_root, limit=0):
    rows = sorted(manifest(root).items())
    if limit:
        rows = rows[:limit]
    return [
        {
            "sha12": sha[:12],
            "path": row["path"],
            "file": os.path.join(corpus_root, row["local_path"]),
        }
        for sha, row in rows
    ]


def check(path):
    rows = list(csv.DictReader(open(path, newline="")))
    bad = 0
    for row in rows:
        total = sum(int(x.split(":")[1]) for x in row["classes"].split(";") if x)
        if total != int(row["records"]):
            print(f"{row['sha12']}: class sum {total} != records {row['records']}")
            bad += 1
    print(f"check: {len(rows)} rows, {bad} mismatches")
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--corpus-root", default=".")
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--check", nargs="?", const=DEFAULT_OUT, default=None)
    args = ap.parse_args(argv)
    if args.check is not None:
        return check(args.check)
    todo = specs(ROOT, args.corpus_root, args.limit)
    if args.jobs > 1:
        with multiprocessing.Pool(args.jobs) as pool:
            nested = pool.map(process, todo)
    else:
        nested = [process(spec) for spec in todo]
    rows = [row for part in nested for row in part]
    with open(args.out, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} rows to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
