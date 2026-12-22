#!/usr/bin/env python3
"""Verify the three non-CATIA corpus downloads (issue #804, N-105).

``manifests/corpus-manifest.csv`` has six Dev rows whose bytes do not start
with the CATIA ``V5_CFV2`` magic. Three are stubs of 11 to 40 bytes; the other
three are text or HTML documents that could have been a failed download.

* ``--scan --corpus-root DIR`` re-hashes the local copies against the manifest;
* ``--fetch`` downloads each ``source_url`` again and classifies the new bytes:
  CATIA binary, Git LFS pointer, changed, or the same non-CATIA document;
* ``--check`` (default) validates the committed CSV against the manifest,
  without corpus or network.

Only hashes, sizes and the first 8 bytes are recorded.

Run::

    .venv/bin/python scripts/triage/check_n105_catia_downloads.py \\
        --scan --corpus-root /home/alan/dev/catpart-corpus --fetch
    .venv/bin/python scripts/triage/check_n105_catia_downloads.py --check
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CSV_PATH = ROOT / "docs/evidence/data/n-105-refetch-catia-downloads.csv"

FIELDS = (
    "sha256",
    "repo",
    "path",
    "local_path",
    "source_url",
    "size_bytes",
    "first_8_bytes_hex",
    "first_8_bytes_text",
    "is_lfs_pointer",
    "sha256_verified",
    "fetch_date",
    "upstream_result",
    "recheck_date",
    "refetch_date",
    "refetch_sha256",
    "refetch_size_bytes",
    "refetch_matches_manifest",
)
MAGIC = b"V5_CFV2"
LFS_POINTER = b"version https://git-lfs"
NOT_CATIA = "upstream is not a CATIA file"
DATE = re.compile(r"20\d\d-[01]\d-[0-3]\d")
PREFIX_HEX = re.compile(r"[0-9a-f]{16}")
#: The three smaller non-CATIA rows are stubs of 11 to 40 bytes.
STUB_MAX_BYTES = 64


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _render(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _manifest() -> dict[str, dict[str, str]]:
    """The Dev rows only (ADR-0005)."""
    return {row["sha256"]: row for row in _read(MANIFEST) if row["split"] == "dev"}


def _text(prefix: bytes) -> str:
    out = []
    for byte in prefix:
        if byte == 0x0A:
            out.append("\\n")
        elif 32 <= byte < 127:
            out.append(chr(byte))
        else:
            out.append(f"\\x{byte:02x}")
    return "".join(out)


def _measure(data: bytes) -> dict[str, str]:
    prefix = data[:8]
    return {
        "size_bytes": str(len(data)),
        "first_8_bytes_hex": prefix.hex(),
        "first_8_bytes_text": _text(prefix),
        "is_lfs_pointer": "yes" if data.startswith(LFS_POINTER) else "no",
    }


def scan(corpus_root: Path) -> list[dict[str, str]]:
    rows = _read(CSV_PATH)
    manifest = _manifest()
    for row in rows:
        meta = manifest[row["sha256"]]
        data = (corpus_root / meta["local_path"]).read_bytes()
        measured = _measure(data)
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise SystemExit(f"n-105: {row['sha256'][:12]} local file does not match the manifest")
        for field, value in measured.items():
            if row[field] != value:
                raise SystemExit(f"n-105: {row['sha256'][:12]} {field} moved: {row[field]} -> {value}")
        row["sha256_verified"] = "yes"
        row["recheck_date"] = dt.date.today().isoformat()
    return rows


def fetch(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    for row in rows:
        with urllib.request.urlopen(row["source_url"], timeout=60) as response:
            data = response.read()
        digest = hashlib.sha256(data).hexdigest()
        row["refetch_date"] = dt.date.today().isoformat()
        row["refetch_sha256"] = digest
        row["refetch_size_bytes"] = str(len(data))
        row["refetch_matches_manifest"] = "yes" if digest == row["sha256"] else "no"
        if data.startswith(MAGIC):
            row["upstream_result"] = "real binary found"
        elif data.startswith(LFS_POINTER):
            row["upstream_result"] = "upstream is a Git LFS pointer"
        elif digest != row["sha256"]:
            row["upstream_result"] = "upstream changed and is not a CATIA file"
        else:
            row["upstream_result"] = NOT_CATIA
    return rows


def check() -> int:
    rows = _read(CSV_PATH)
    expected = {
        sha: meta
        for sha, meta in _manifest().items()
        if meta["magic_ok"] == "no" and int(meta["size_bytes"]) > STUB_MAX_BYTES
    }
    if any(tuple(row) != FIELDS or None in row.values() for row in rows):
        print(f"n-105: FAIL the columns are not {', '.join(FIELDS)}", file=sys.stderr)
        return 1
    problems = []
    if sorted(row["sha256"] for row in rows) != sorted(expected):
        problems.append("the rows are not the manifest's non-CATIA files above the stub size")
    for row in rows:
        name = row["sha256"][:12]
        problems += [
            f"{name}: {field} is {row[field]!r}, not a date"
            for field in ("fetch_date", "recheck_date", "refetch_date")
            if not DATE.fullmatch(row[field])
        ]
        if not PREFIX_HEX.fullmatch(row["first_8_bytes_hex"]):
            problems.append(f"{name}: first_8_bytes_hex is not 8 bytes in hex")
            continue
        prefix = bytes.fromhex(row["first_8_bytes_hex"])
        want = {
            **{
                field: expected.get(row["sha256"], {}).get(field)
                for field in ("repo", "path", "local_path", "source_url", "size_bytes")
            },
            "first_8_bytes_text": _text(prefix),
            "is_lfs_pointer": "no",
            "sha256_verified": "yes",
            "upstream_result": NOT_CATIA,
            "refetch_sha256": row["sha256"],
            "refetch_size_bytes": row["size_bytes"],
            "refetch_matches_manifest": "yes",
        }
        problems += [
            f"{name}: {field} is {row[field]!r}, expected {value!r}"
            for field, value in want.items()
            if row[field] != value
        ]
        if prefix.startswith(MAGIC):
            problems.append(f"{name}: first_8_bytes_hex is the CATIA magic")
    for problem in problems:
        print(f"n-105: FAIL {problem}", file=sys.stderr)
    if problems:
        return 1
    print(f"n-105: ok, {len(rows)} non-CATIA rows, all without the V5_CFV2 magic")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="validate the committed CSV (default)")
    parser.add_argument("--scan", action="store_true", help="re-hash the local corpus copies")
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--fetch", action="store_true", help="re-download each source_url")
    args = parser.parse_args(argv)
    if args.scan and args.corpus_root is None:
        parser.error("--scan needs --corpus-root")
    if args.scan or args.fetch:
        rows = scan(args.corpus_root) if args.scan else _read(CSV_PATH)
        if args.fetch:
            rows = fetch(rows)
        CSV_PATH.write_text(_render(rows), encoding="utf-8")
        print(f"n-105: wrote {CSV_PATH.relative_to(ROOT)}")
    return check()


if __name__ == "__main__":
    sys.exit(main())
