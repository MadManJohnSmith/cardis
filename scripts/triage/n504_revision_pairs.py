#!/usr/bin/env python3
"""Measure how local the change is between two saves of one Dev part (N-504, #885).

The pairs are the consecutive ``.CATPart`` revisions of one path in the Dev
rows of ``manifests/revision-manifest.csv``.  For each pair the script writes the
bytes of each side that the other side does not have, and the design parameters
with a value that ``scan_spec_tree`` reads on both::

    python scripts/triage/n504_revision_pairs.py fetch --cache DIR    # public GitHub, no login
    python scripts/triage/n504_revision_pairs.py measure --cache DIR  # writes the CSV
    python scripts/triage/n504_revision_pairs.py --check              # CSV against the manifest

The cache holds CATIA files: keep it outside the repository.  Revisions over
``MAX_BYTES`` are not fetched.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).resolve().parent)]

from catpart.parametric.spec_tree import KIND_PARAMETER, scan_spec_tree  # noqa: E402
from harvest_git_revisions import read_manifest  # noqa: E402

MANIFEST = ROOT / "manifests" / "revision-manifest.csv"
OUT = ROOT / "docs" / "evidence" / "data" / "n504-revision-pairs.csv"
MAX_BYTES = 3_000_000
LOCAL_BYTES = 1024
SEED = 16  # a shorter common run does not count as shared bytes
VIEW = {"viewAngle", "focus", "zoom"}  # the camera of the saved view, not the design
KEY = ("repo", "path", "commit_a", "commit_b", "sha256_a", "sha256_b", "size_a", "size_b")
COLUMNS = (
    *KEY, "status", "only_in_a", "only_in_b", "runs_b", "localised_1kb",
    "parameters_a", "parameters_b", "parameters_changed",
)

Row = dict[str, str]


def pairs() -> list[tuple[Row, Row]]:
    revisions: dict[tuple[str, str], list[Row]] = defaultdict(list)
    for row in read_manifest(MANIFEST):
        if row["split"] == "dev" and row["path"].lower().endswith(".catpart"):
            revisions[row["repo"], row["path"]].append(row)
    out = []
    for _, rows in sorted(revisions.items()):
        rows.sort(key=lambda row: (row["commit_date"], row["commit"]))
        out += itertools.pairwise(rows)
    return out


def _common_prefix(x: bytes, i: int, y: bytes, j: int) -> int:
    """Length of the common run of ``x[i:]`` and ``y[j:]``."""
    length, step = 0, 1 << 16
    while step:
        block = x[i + length : i + length + step]
        if len(block) == step and block == y[j + length : j + length + step]:
            length += step
        else:
            step //= 2
    return length


def only_in(b: bytes, a: bytes) -> tuple[int, int]:
    """``(bytes, runs)`` of ``b`` outside every common run with ``a``.

    A common run starts at a ``SEED``-byte block of ``a`` (at any offset of ``b``)
    and grows both ways, so inserted bytes do not shift the rest of the file.
    Moved and repeated bytes count as shared: the result is a lower bound.
    """
    index: dict[bytes, int] = {}
    for i in range(0, len(a) - SEED + 1, SEED):
        index.setdefault(a[i : i + SEED], i)
    total = runs = at = 0
    gap = 0  # start of the bytes not matched yet
    while at + SEED <= len(b):
        hit = index.get(b[at : at + SEED])
        if hit is None:
            at += 1
            continue
        start, back = at, hit
        while start > gap and back > 0 and a[back - 1] == b[start - 1]:
            start, back = start - 1, back - 1
        if start > gap:
            total, runs = total + start - gap, runs + 1
        at = gap = at + _common_prefix(b, at, a, hit)
    if len(b) > gap:
        total, runs = total + len(b) - gap, runs + 1
    return total, runs


def parameters(data: bytes) -> list[tuple[str, float]]:
    """Design parameters with a value, to 9 digits: a save also moves the last bits."""
    return sorted(
        (item.name, float(f"{item.value:.9g}"))
        for item in scan_spec_tree(data).items
        if item.kind == KIND_PARAMETER and item.name not in VIEW
    )


def changed(a: list[tuple[str, float]], b: list[tuple[str, float]]) -> set[str]:
    """Names that both saves have, with other values."""
    return {name for name, _ in set(a) ^ set(b)} & {n for n, _ in a} & {n for n, _ in b}


def compare(a: bytes, b: bytes) -> dict[str, object]:
    only_a, _ = only_in(a, b)
    only_b, runs = only_in(b, a)
    values_a, values_b = parameters(a), parameters(b)
    return {
        "status": "measured",
        "only_in_a": only_a,
        "only_in_b": only_b,
        "runs_b": runs,
        "localised_1kb": "yes" if max(only_a, only_b) < LOCAL_BYTES else "no",
        "parameters_a": len(values_a),
        "parameters_b": len(values_b),
        "parameters_changed": len(changed(values_a, values_b)),
    }


def key(a: Row, b: Row) -> dict[str, str]:
    return dict(zip(KEY, (
        a["repo"], a["path"], a["commit"], b["commit"],
        a["blob_sha256"], b["blob_sha256"], a["size_bytes"], b["size_bytes"],
    )))


def measure(job: tuple[Row, Row, Path]) -> dict[str, object]:
    a, b, cache = job
    if max(int(a["size_bytes"]), int(b["size_bytes"])) > MAX_BYTES:
        return {**key(a, b), "status": "too-large"}
    files = [cache / row["blob_sha256"] for row in (a, b)]
    if not all(path.is_file() for path in files):
        return {**key(a, b), "status": "not-public"}
    return {**key(a, b), **compare(*(path.read_bytes() for path in files))}


# --- fetching ----------------------------------------------------------------


def _get(repo: str, commit: str, path: str, sha256: str) -> bytes | None:
    """The file at one commit, through Git LFS or not, or ``None``."""
    quoted = urllib.parse.quote(path)
    for base in ("https://media.githubusercontent.com/media", "https://raw.githubusercontent.com"):
        try:
            with urllib.request.urlopen(f"{base}/{repo}/{commit}/{quoted}", timeout=60) as reply:
                data = reply.read()
        except urllib.error.HTTPError:
            continue
        if hashlib.sha256(data).hexdigest() == sha256:
            return data
    return None


def _older_paths(clones: Path, row: Row) -> list[str]:
    """Paths of the commit with the same file name: the manifest has the newest path."""
    clone = clones / row["repo"].replace("/", "__")
    tree = subprocess.run(
        ["git", "-C", str(clone), "ls-tree", "-r", "-z", "--name-only", row["commit"]],
        capture_output=True, text=True, errors="replace",
    )
    name = row["path"].rsplit("/", 1)[-1]
    return [path for path in tree.stdout.split("\0") if path.rsplit("/", 1)[-1] == name]


def fetch(cache: Path) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    wanted = {
        row["blob_sha256"]: row
        for pair in pairs()
        for row in pair
        if int(row["size_bytes"]) <= MAX_BYTES and not (cache / row["blob_sha256"]).is_file()
    }
    with tempfile.TemporaryDirectory() as tmp:
        for repo in sorted({row["repo"] for row in wanted.values()}):
            subprocess.run(
                ["git", "clone", "-q", "--bare", "--filter=blob:none",
                 f"https://github.com/{repo}", str(Path(tmp) / repo.replace("/", "__"))],
                check=True,
            )

        def one(row: Row) -> bool:
            for path in (row["path"], *_older_paths(Path(tmp), row)):
                data = _get(row["repo"], row["commit"], path, row["blob_sha256"])
                if data is not None:
                    (cache / row["blob_sha256"]).write_bytes(data)
                    return True
            return False

        with ThreadPoolExecutor(8) as pool:
            found = sum(pool.map(one, wanted.values()))
    print(f"fetched {found} of {len(wanted)} missing revisions")


# --- command line ------------------------------------------------------------


def wrong_flags(rows: list[Row]) -> list[str]:
    return [
        f"{row['path']} {row['commit_b'][:12]}: wrong localised_1kb"
        for row in rows
        if row["status"] == "measured"
        and (row["localised_1kb"] == "yes")
        != (max(int(row["only_in_a"]), int(row["only_in_b"])) < LOCAL_BYTES)
    ]


def check() -> int:
    """The CSV has every pair of the manifest once, and its flags follow its counts."""
    with OUT.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    problems = []
    if [{name: row[name] for name in KEY} for row in rows] != [key(a, b) for a, b in pairs()]:
        problems.append("the pairs are not those of the revision manifest")
    problems += wrong_flags(rows)
    print("\n".join(problems) or f"ok: {len(rows)} pairs")
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", nargs="?", choices=("fetch", "measure"))
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.check:
        return check()
    if args.command is None or args.cache is None:
        parser.error("give --check, or a command and --cache")
    if args.command == "fetch":
        fetch(args.cache)
        return 0
    with ProcessPoolExecutor(os.cpu_count()) as pool:
        rows = list(pool.map(measure, [(a, b, args.cache) for a, b in pairs()], chunksize=4))
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, COLUMNS, restval="", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} pairs to {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
