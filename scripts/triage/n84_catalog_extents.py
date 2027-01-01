#!/usr/bin/env python3
"""#84: the extent lists of the CB0001 catalog, and what they leave unnamed.

For each Dev file that is present under ``--corpus-root`` and whose sha256
matches the manifest (the split filter runs before any path is built), decode
the catalog with :func:`catpart.tail_catalog.decode_extent_catalog` and count
the bytes that the 64-byte header area, the catalog, its stream extents and
its free extents claim twice or not at all.  No other claim of the rewriter
takes part in that count.  ``covered`` is the rewriter's own plan.

``--check`` re-derives the result table from the committed CSV (no corpus)
and fails if the note does not carry it.

Run: python3 scripts/triage/n84_catalog_extents.py --corpus-root DIR
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart import header, rewrite, tail_catalog  # noqa: E402

CSV_PATH = ROOT / "docs" / "evidence" / "data" / "n84-catalog-extents.csv"
NOTE = ROOT / "docs" / "evidence" / "2027-01-01-n84-catalog-extents.md"
BEFORE = ROOT / "docs" / "evidence" / "data" / "dyn-940-embedded-catalogs.csv"
JPEG = b"\xff\xd8\xff"
FIELDS = [
    "sha12", "covered_before", "covered", "decoded", "dual", "zero_padded",
    "streams", "streams_empty", "streams_split", "free_extents", "free_bytes",
    "bytes_twice", "bytes_unnamed", "previous", "previous_decoded", "unnamed_with_previous",
    "jpeg_streams", "jpeg_named_catpreview", "jpeg_next_named_catpreview",
]
BEGIN = "<!-- n84:result-table:begin -->"
END = "<!-- n84:result-table:end -->"


def _tally(size: int, claims: list[tuple[int, int]]) -> tuple[int, int]:
    """``(bytes claimed twice, bytes of the file claimed by nothing)``."""
    twice = unnamed = position = 0
    for start, end in sorted(c for c in claims if c[1] > c[0]):
        twice += max(0, min(end, position) - start)
        unnamed += max(0, min(start, size) - position)
        position = max(position, end)
    return twice, unnamed + max(0, size - position)


def measure(data: bytes) -> dict:
    info = header.parse_header(data[:32])
    d8, d12 = info.header_dword, info.header_dword12
    out = dict.fromkeys(FIELDS[2:], 0)
    out["covered"] = int(rewrite.plan_rewrite(data).covered)
    out["dual"] = int(info.header_dword16 is not None)
    catalog = tail_catalog.decode_extent_catalog(data[d8 : d8 + d12])
    if catalog is None:
        return out
    streams = catalog.streams
    extents = [(e.start, e.start + e.length) for s in streams for e in s.extents]
    free = [(e.start, e.start + e.length) for e in catalog.free]
    claims = [(0, 64), (d8, d8 + d12), *extents, *free]
    twice, unnamed = _tally(len(data), claims)
    starts = [
        JPEG in b"".join(
            data[e.start : e.start + e.length] for e in sorted(s.extents, key=lambda e: e.logical)
        )[:64]
        for s in streams
    ]
    names = [s.name for s in streams]
    out.update(
        decoded=1,
        zero_padded=int(catalog.length < d12),
        streams=len(streams),
        streams_empty=sum(1 for s in streams if not s.extents),
        streams_split=sum(1 for s in streams if len(s.extents) > 1),
        free_extents=len(free),
        free_bytes=sum(end - start for start, end in free),
        bytes_twice=twice,
        bytes_unnamed=unnamed,
        unnamed_with_previous=unnamed,
        jpeg_streams=sum(starts),
        jpeg_named_catpreview=sum(j and n == "CATPreview" for j, n in zip(starts, names)),
        jpeg_next_named_catpreview=sum(j and n == "CATPreview" for j, n in zip(starts, names[1:])),
    )
    if info.header_dword16 is not None and info.header_dword16 < len(data):
        at, end = info.header_dword16, info.header_dword16 + info.header_dword20
        out["previous"] = 1
        previous = tail_catalog.decode_extent_catalog(data[at:end])
        if previous is not None:
            out["previous_decoded"] = 1
            claims += [(at, end)]
            claims += [(e.start, e.start + e.length) for s in previous.streams for e in s.extents]
            out["unnamed_with_previous"] = _tally(len(data), claims)[1]
    return out


def table(rows: list[dict]) -> str:
    def total(key: str) -> int:
        return sum(int(row[key]) for row in rows)

    def files(key: str, *, dual: str) -> int:
        return sum(1 for r in rows if r["decoded"] == "1" and r["dual"] == dual and r[key] == "0")

    return "\n".join([
        "| Quantity | Value |",
        "| :--- | ---: |",
        f"| Dev files measured | {len(rows)} |",
        f"| catalogs that decode to the last record | {total('decoded')} |",
        f"| of which zero-padded after their trailer | {total('zero_padded')} |",
        f"| streams listed | {total('streams')} |",
        f"| streams in more than one extent | {total('streams_split')} |",
        f"| streams with no extent | {total('streams_empty')} |",
        f"| free extents | {total('free_extents')} |",
        f"| bytes in free extents | {total('free_bytes')} |",
        f"| bytes claimed twice | {total('bytes_twice')} |",
        f"| ff x 8 files | {sum(1 for r in rows if r['dual'] == '0')} |",
        f"| ff x 8 files with no byte unnamed | {files('bytes_unnamed', dual='0')} |",
        f"| dual-region files | {total('dual')} |",
        f"| dual-region files whose previous catalog is inside the file | {total('previous')} |",
        f"| previous catalogs that decode | {total('previous_decoded')} |",
        f"| dual-region files with no byte unnamed, previous catalog counted | "
        f"{files('unnamed_with_previous', dual='1')} |",
        f"| streams that start as a JPEG | {total('jpeg_streams')} |",
        f"| of which the name before the record is `CATPreview` | {total('jpeg_named_catpreview')} |",
        f"| of which the name after the record is `CATPreview` | {total('jpeg_next_named_catpreview')} |",
        f"| files `catpart-rewrite` covered before (dyn-940) | {total('covered_before')} |",
        f"| files `catpart-rewrite` covers now | {total('covered')} |",
    ])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    if args.check:
        with CSV_PATH.open(newline="") as fh:
            rows = list(csv.DictReader(fh))
        if f"{BEGIN}\n{table(rows)}\n{END}" not in NOTE.read_text(encoding="utf-8"):
            print("n84: the note's table does not match the CSV")
            return 1
        print("n84: PASS")
        return 0
    if args.corpus_root is None:
        parser.error("--corpus-root is required unless --check")

    with BEFORE.open(newline="") as fh:
        before = {row["sha12"]: row["covered"] for row in csv.DictReader(fh)}
    with (ROOT / "manifests" / "corpus-manifest.csv").open(newline="") as fh:
        dev = [r for r in csv.DictReader(fh) if r["split"] == "dev" and r["magic_ok"] == "yes"]
    rows = []
    for entry in dev:
        path = args.corpus_root / entry["local_path"]
        if not path.is_file():
            continue
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            continue
        sha12 = entry["sha256"][:12]
        values = {"sha12": sha12, "covered_before": before[sha12], **measure(data)}
        rows.append({key: str(value) for key, value in values.items()})
    with CSV_PATH.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(table(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
