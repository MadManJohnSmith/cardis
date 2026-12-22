#!/usr/bin/env python3
"""Measure how local the change is between two saves of one Dev part (N-504, #885).

The pairs are the consecutive ``.CATPart`` revisions of one path in the Dev
rows of ``manifests/revision-manifest.csv``.  For each pair the script writes the
size of the smallest edit between the two files, and the design parameters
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
EXACT_BYTES = 2048  # a change that is surely larger is not measured exactly
WINDOW = 8
VIEW = {"viewAngle", "focus", "zoom"}  # the camera of the saved view, not the design
KEY = ("repo", "path", "commit_a", "commit_b", "sha256_a", "sha256_b", "size_a", "size_b")
COLUMNS = (
    *KEY, "status", "at_least", "only_in_a", "only_in_b", "localised_1kb",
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


def common_bytes(a: bytes, b: bytes, band: int) -> int:
    """Length of the longest common subsequence that matches no bytes over ``band`` apart.

    Bit-parallel: a zero bit of ``row`` is a matched byte of ``a``.  An edit with
    fewer than ``band`` bytes on each side never leaves the band.
    """
    row = (1 << len(a)) - 1
    for start in range(0, len(b), band):
        block = b[start : start + band]
        low, high = max(0, start - band), min(len(a), start + 2 * band)
        if low >= high:
            break
        near = a[low:high][::-1]
        where = {
            value: int(near.translate(bytes(49 if x == value else 48 for x in range(256))), 2)
            for value in set(block)
        }
        full = (1 << (high - low)) - 1
        before = part = (row >> low) & full
        for value in block:
            hits = part & where[value]
            part = ((part + hits) | (part - hits)) & full
        row ^= (before ^ part) << low
    return len(a) - row.bit_count()


def missing_windows(b: bytes, a: bytes) -> int:
    """Disjoint windows of ``b`` that ``a`` has nowhere: each one needs an edit of its own."""
    known = {a[i : i + WINDOW] for i in range(len(a) - WINDOW + 1)}
    count = at = 0
    while at + WINDOW <= len(b):
        if b[at : at + WINDOW] in known:
            at += 1
        else:
            count, at = count + 1, at + WINDOW
    return count


def change(a: bytes, b: bytes) -> tuple[int, tuple[int, int] | None]:
    """``(at_least, (only_in_a, only_in_b))`` of the smallest edit from ``a`` to ``b``.

    The edit deletes and inserts bytes at any place, and a moved block counts as
    both.  ``at_least`` is a bound that the larger side cannot go under.  From
    ``EXACT_BYTES`` on it is all there is; below, the two counts are exact.
    """
    start = _common_prefix(a, 0, b, 0)
    a, b = a[start:], b[start:]
    end = _common_prefix(a[::-1], 0, b[::-1], 0)
    a, b = a[: len(a) - end], b[: len(b) - end]
    shift = abs(len(a) - len(b))
    if shift < EXACT_BYTES:
        edits = max(missing_windows(a, b), missing_windows(b, a))
        shift = max(shift, (edits + shift + 1) // 2)
    if shift >= EXACT_BYTES:
        return shift, None
    common = common_bytes(a, b, EXACT_BYTES)
    exact = len(a) - common, len(b) - common
    return (max(exact), exact) if max(exact) < EXACT_BYTES else (EXACT_BYTES, None)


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
    at_least, exact = change(a, b)
    only_a, only_b = exact or ("", "")
    values_a, values_b = parameters(a), parameters(b)
    return {
        "status": "measured",
        "at_least": at_least,
        "only_in_a": only_a,
        "only_in_b": only_b,
        "localised_1kb": "yes" if at_least < LOCAL_BYTES else "no",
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
    """Other names of the file, newest first: the manifest has only the last one."""
    log = subprocess.run(
        ["git", "-c", "core.quotepath=off", "-C", str(clones / row["repo"].replace("/", "__")),
         "log", "--follow", "--format=", "--name-only", "HEAD", "--", row["path"]],
        capture_output=True, text=True, errors="replace",
    )
    return [path for path in dict.fromkeys(log.stdout.splitlines()) if path and path != row["path"]]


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
        and (row["localised_1kb"] == "yes") != (int(row["at_least"]) < LOCAL_BYTES)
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
