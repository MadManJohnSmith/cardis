#!/usr/bin/env python3
"""Per-file census for dyn-976: Dev rows whose manifest version is ``unknown``.

Opens Dev files only, looked up by sha256[:12] under ``--files``. Run::

    PYTHONPATH=src python scripts/triage/version_census_dyn976.py --files <dir>
"""
import argparse
import csv
import hashlib
from pathlib import Path

from catpart import version

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/evidence/data/dyn-976-version-census-parts.csv"


def whole_file(data: bytes) -> tuple[str, str]:
    """Both detector laws with no window; returns (version, token offset)."""
    for m in version._VERSION_RE.finditer(data):
        start = max(0, m.start() - version._ANCHOR_SPAN)
        if version._ANCHOR in data[start : m.start()]:
            return m.group(0).decode("ascii"), str(m.start())
    for start, release in version.prer15_candidates(data):
        return f"V5R{release}", str(start)
    return version.UNKNOWN, ""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--files", required=True, type=Path)
    args = parser.parse_args()
    with (ROOT / "manifests/corpus-manifest.csv").open(newline="") as fh:
        rows = [
            r
            for r in csv.DictReader(fh)
            if r["split"] == "dev" and r["magic_ok"] == "yes"
            and r["detected_version"] == version.UNKNOWN
        ]
    with OUT.open("w", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(["sha12", "kind", "head_64k", "whole_file", "token_offset"])
        for row in sorted(rows, key=lambda r: r["sha256"]):
            data = (args.files / row["sha256"][:12]).read_bytes()
            if hashlib.sha256(data).hexdigest() != row["sha256"]:
                raise SystemExit(f"digest mismatch: {row['sha256'][:12]}")
            found, offset = whole_file(data)
            writer.writerow(
                [row["sha256"][:12], row["kind"], version.detect_version(data), found, offset]
            )


if __name__ == "__main__":
    main()
