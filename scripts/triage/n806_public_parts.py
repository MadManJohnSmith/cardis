#!/usr/bin/env python3
"""Fetch the public parts that the owner admitted on 2026-12-22 (N-806, #929).

``docs/evidence/data/n806-public-parts.csv`` pins each candidate file to a
commit and a git blob sha.  Run this on the corpus machine only: the files stay
under the corpus root and are never committed (``docs/design/heldout-v2.md``
section 4, owner decision of 2026-11-29)::

    python scripts/triage/n806_public_parts.py --corpus-root ~/dev/catpart-corpus

It downloads the ``admit`` rows to ``corpus/<repo>/<path>``, checks each blob
sha and the CATIA magic, skips a file that the corpus or the held-out manifest
already has, and writes ``manifests/corpus-v2-manifest.csv``: every row of
``corpus-manifest.csv`` plus the new Dev parts.  ``corpus-manifest.csv`` stays as
it is, because the committed evidence counts its rows.  The first run of the
fitness on the new manifest is a baseline of its own::

    cardis-fitness --manifest manifests/corpus-v2-manifest.csv \\
        --corpus-root ~/dev/catpart-corpus --fitness-dir fitness/corpus-v2
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).resolve().parent)]

from harvest_git_revisions import detect_version_head, git_blob_sha, is_catia, read_manifest  # noqa: E402

PINS = ROOT / "docs" / "evidence" / "data" / "n806-public-parts.csv"
CORPUS = ROOT / "manifests" / "corpus-manifest.csv"
HELD_OUT = ROOT / "manifests" / "heldout-v2-manifest.csv"
MANIFEST = ROOT / "manifests" / "corpus-v2-manifest.csv"
SOURCE = "https://raw.githubusercontent.com/"


def download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as response:
        return response.read()


def fetch(
    pins: list[dict[str, str]],
    corpus_root: Path,
    known: set[str],
    get: Callable[[str], bytes] = download,
) -> list[dict[str, str]]:
    """Store and check every ``admit`` pin; return the new manifest rows."""
    rows: dict[str, dict[str, str]] = {}
    for pin in pins:
        if pin["decision"] != "admit":
            continue
        name = f"{pin['repo']}/{pin['path']}"
        if ".." in name.split("/") or not pin["source_url"].startswith(SOURCE):
            raise SystemExit(f"{name}: not a path and URL of a public GitHub file")
        local = f"corpus/{name}"
        target = corpus_root / local
        data = target.read_bytes() if target.is_file() else get(pin["source_url"])
        if git_blob_sha(data) != pin["blob_sha"]:
            raise SystemExit(f"{name}: the bytes are not the pinned blob {pin['blob_sha']}")
        if not is_catia(data):
            raise SystemExit(f"{name}: no CATIA magic")
        sha256 = hashlib.sha256(data).hexdigest()
        if sha256 in known or sha256 in rows:
            print(f"{name}: skipped, {sha256[:12]} is already in a manifest")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        rows[sha256] = {
            "sha256": sha256,
            "kind": "part",
            "size_bytes": str(len(data)),
            "split": "dev",
            "reported_version": "",
            "detected_version": detect_version_head(data),
            "repo": pin["repo"],
            "path": pin["path"],
            "local_path": local,
            "source_url": pin["source_url"],
            "copies": "1",
            "magic_ok": "yes",
        }
    return list(rows.values())


def write_manifest(path: Path, corpus: list[dict[str, str]], new: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, list(corpus[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(sorted(corpus + new, key=lambda row: row["sha256"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", type=Path, required=True)
    args = parser.parse_args(argv)
    corpus = read_manifest(CORPUS)
    known = {row["sha256"] for row in corpus + read_manifest(HELD_OUT)}
    new = fetch(read_manifest(PINS), args.corpus_root, known)
    write_manifest(MANIFEST, corpus, new)
    print(f"{len(new)} new parts checked; wrote {MANIFEST.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
