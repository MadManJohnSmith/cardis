#!/usr/bin/env python3
"""Fail on prohibited CATIA V5 binaries in staged or tracked files (ADR-0003).

Single source of truth for the repository binary guard shared by
``scripts/hooks/pre-commit`` (local commits) and
``tests/test_fixturegen.py::test_no_real_catia_binaries_staged`` (CI).

Rejects:
* any path ending in one of the six CATIA suffixes (case-insensitive):
  ``.catpart``, ``.catproduct``, ``.catshape``, ``.catdrawing``, ``.cgr``,
  ``.model``;
* any regular file whose first 8 bytes match the CATIA V5 container magic
  ``V5_CFV2\\x00`` (catching renamed binaries regardless of extension).

In ``--staged`` mode, paths come from
``git diff --cached --name-only --diff-filter=ACMRT -z`` and only the first
8 bytes of staged regular blobs are read from the Git index (never the
working tree), skipping deleted files, symlinks, and gitlinks when reading
blob bytes while still checking all staged names against forbidden suffixes.

In ``--tracked`` mode, paths come from ``git ls-files -z`` and non-symlink
regular files on disk are checked for the 8-byte magic header.

Usage:
    check_catia_binaries.py --staged [--repo PATH]
    check_catia_binaries.py --tracked [--repo PATH]

Exit 0 when clean, 1 on any finding, 2 on a usage or Git error.
Standard library only.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

FORBIDDEN_SUFFIXES: frozenset[str] = frozenset(
    {
        ".catpart",
        ".catproduct",
        ".catshape",
        ".catdrawing",
        ".cgr",
        ".model",
    }
)
MAGIC: bytes = b"V5_CFV2\x00"
_REGULAR_FILE_MODES: frozenset[str] = frozenset({"100644", "100755"})


@dataclass(frozen=True)
class Finding:
    path: str
    reason: str


def has_forbidden_suffix(path: str | Path) -> bool:
    """Return True if *path* ends with a prohibited CATIA suffix (case-insensitive)."""
    return str(path).lower().endswith(tuple(FORBIDDEN_SUFFIXES))


def _git_output(repo: Path, *args: str) -> bytes:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
    )
    return proc.stdout


def _staged_paths(repo: Path) -> list[str]:
    out = _git_output(
        repo,
        "diff",
        "--cached",
        "--name-only",
        # T: a symlink or gitlink that becomes a regular file.
        "--diff-filter=ACMRT",
        "-z",
    )
    return [p for p in out.decode("utf-8", errors="surrogateescape").split("\0") if p]


def _staged_index_entries(repo: Path) -> dict[str, tuple[str, str]]:
    """Return mapping of index path -> (mode, blob_oid) from the Git index."""
    out = _git_output(repo, "ls-files", "--stage", "-z")
    entries: dict[str, tuple[str, str]] = {}
    for raw in out.decode("utf-8", errors="surrogateescape").split("\0"):
        if not raw:
            continue
        meta, _, rel_path = raw.partition("\t")
        if not rel_path:
            continue
        parts = meta.split()
        if len(parts) < 3:
            continue
        mode, oid, stage = parts[0], parts[1], parts[2]
        if stage == "0" or rel_path not in entries:
            entries[rel_path] = (mode, oid)
    return entries


def _read_blob_prefix(repo: Path, oid: str, size: int = len(MAGIC)) -> bytes:
    """Read at most *size* bytes of a Git blob object without buffering the full blob."""
    proc = subprocess.Popen(
        ["git", "-C", str(repo), "cat-file", "blob", oid],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdout is not None and proc.stderr is not None
    try:
        data = proc.stdout.read(size)
    finally:
        proc.stdout.close()
    if len(data) == size:
        if proc.poll() is None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
        proc.stderr.close()
        proc.wait()
        return data
    stderr = proc.stderr.read()
    proc.stderr.close()
    rc = proc.wait()
    if rc != 0:
        raise subprocess.CalledProcessError(rc, proc.args, stderr=stderr)
    return data


def check_staged(repo: Path = ROOT) -> list[Finding]:
    """Check staged paths and staged regular blobs in the Git index."""
    paths = _staged_paths(repo)
    if not paths:
        return []
    index_entries = _staged_index_entries(repo)
    findings: list[Finding] = []
    for rel_path in paths:
        if has_forbidden_suffix(rel_path):
            findings.append(
                Finding(
                    rel_path,
                    f"forbidden CATIA suffix ({Path(rel_path).suffix})",
                )
            )
        entry = index_entries.get(rel_path)
        if entry is None:
            continue
        mode, oid = entry
        if mode not in _REGULAR_FILE_MODES:
            continue
        if _read_blob_prefix(repo, oid) == MAGIC:
            findings.append(Finding(rel_path, "staged CATIA V5_CFV2 magic header"))
    return findings


def check_tracked(repo: Path = ROOT) -> list[Finding]:
    """Check all Git-tracked files for forbidden suffixes or CATIA V5_CFV2 magic."""
    out = _git_output(repo, "ls-files", "-z")
    paths = [p for p in out.decode("utf-8", errors="surrogateescape").split("\0") if p]
    findings: list[Finding] = []
    for rel_path in paths:
        if has_forbidden_suffix(rel_path):
            findings.append(
                Finding(
                    rel_path,
                    f"forbidden CATIA suffix ({Path(rel_path).suffix})",
                )
            )
        full_path = repo / rel_path
        if full_path.is_symlink() or not full_path.is_file():
            continue
        with full_path.open("rb") as fh:
            if fh.read(len(MAGIC)) == MAGIC:
                findings.append(Finding(rel_path, "CATIA V5_CFV2 magic header"))
    return findings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument(
        "--staged",
        action="store_true",
        help="check staged paths and Git index blobs (used by pre-commit)",
    )
    mode.add_argument(
        "--tracked",
        action="store_true",
        help="check all Git-tracked files (default; used by CI binary-guard)",
    )
    ap.add_argument(
        "--repo",
        type=Path,
        default=ROOT,
        help="git repository root (default: repo holding this script)",
    )
    args = ap.parse_args(argv)
    try:
        findings = check_staged(args.repo) if args.staged else check_tracked(args.repo)
    except subprocess.CalledProcessError as exc:
        err = exc.stderr.decode("utf-8", errors="replace").strip() if exc.stderr else str(exc)
        print(f"check_catia_binaries: git error: {err}", file=sys.stderr)
        return 2
    for finding in findings:
        print(f"{finding.path}: {finding.reason}", file=sys.stderr)
    if findings:
        print(
            f"check_catia_binaries: FAIL ({len(findings)} finding(s); ADR-0003 prohibits CATIA binaries)",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
