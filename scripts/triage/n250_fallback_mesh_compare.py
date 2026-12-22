#!/usr/bin/env python3
"""Old-vs-new export identity on the parts that enter the bridging fallback.

The fallback is only reached when the previous planar path returned no
accepted triangulation, so a part whose export succeeded on the base must
keep byte-identical PLY.  This reads the fallback census, exports each listed
part with the base source tree and with this one in separate processes, and
compares the PLY bytes.

    PYTHONPATH=src python3 scripts/triage/n250_fallback_mesh_compare.py \
        --corpus-root /path/to/corpus --base-src /path/to/base/src
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CENSUS = ROOT / "docs/evidence/data/n250-bridge-fallback-census.csv"
OUT = ROOT / "docs/evidence/data/n250-bridge-fallback-mesh.csv"

COLUMNS = ("sha12", "base_ply_sha", "head_ply_sha", "same", "base_vertices", "head_vertices")

WORKER = """
import json, sys
from catpart.geometry import build_export
summary = build_export(sys.argv[1], sys.argv[2])
print(json.dumps({"vertex_count": summary["vertex_count"], "triangle_count": summary["triangle_count"]}))
"""


def _export(source: Path, part: Path, ply: Path) -> tuple[str, dict]:
    environment = {"PYTHONPATH": str(source)}
    import os

    merged = {**os.environ, **environment}
    result = subprocess.run(
        [sys.executable, "-c", WORKER, str(part), str(ply)],
        capture_output=True,
        text=True,
        env=merged,
        check=False,
    )
    if result.returncode != 0:
        return "", {}
    summary = json.loads(result.stdout)
    digest = hashlib.sha256(ply.read_bytes()).hexdigest() if ply.is_file() else ""
    return digest, summary


def build(corpus_root: Path, base_src: Path) -> list[dict[str, str]]:
    manifest = {}
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            manifest[row["sha256"][:12]] = row
    with CENSUS.open(newline="", encoding="utf-8") as handle:
        census = list(csv.DictReader(handle))
    rows: list[dict[str, str]] = []
    with tempfile.TemporaryDirectory() as directory:
        for entry in census:
            part = corpus_root / manifest[entry["sha12"]]["local_path"]
            if not part.is_file():
                continue
            base_ply = Path(directory) / f"{entry['sha12']}-base.ply"
            head_ply = Path(directory) / f"{entry['sha12']}-head.ply"
            base_sha, base_summary = _export(base_src, part, base_ply)
            head_sha, head_summary = _export(ROOT / "src", part, head_ply)
            rows.append(
                {
                    "sha12": entry["sha12"],
                    "base_ply_sha": base_sha,
                    "head_ply_sha": head_sha,
                    "same": str(base_sha == head_sha),
                    "base_vertices": str(base_summary.get("vertex_count", "")),
                    "head_vertices": str(head_summary.get("vertex_count", "")),
                }
            )
    rows.sort(key=lambda row: row["sha12"])
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--base-src", type=Path)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        with args.out.open(newline="", encoding="utf-8") as handle:
            reader = csv.reader(handle)
            if tuple(next(reader)) != COLUMNS:
                raise SystemExit("header mismatch")
            for line_no, row in enumerate(reader, 2):
                if len(row) != len(COLUMNS):
                    raise SystemExit(f"{args.out}:{line_no}: width {len(row)}")
        return 0
    if args.corpus_root is None or args.base_src is None:
        raise SystemExit("--corpus-root and --base-src are required to rebuild")
    rows = build(args.corpus_root, args.base_src)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    for row in rows:
        print(row)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
