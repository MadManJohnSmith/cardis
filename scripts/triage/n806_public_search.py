#!/usr/bin/env python3
"""List the public GitHub repositories with ``.CATPart`` files (N-806, #929).

Reads names and git blob ids only.  Every clone is bare and without blobs, so no
CATIA file is downloaded::

    python scripts/triage/n806_public_search.py search --work DIR   # GitHub API, needs `gh`
    python scripts/triage/n806_public_search.py list --work DIR     # writes the CSV
    python scripts/triage/n806_public_search.py reserve --work DIR  # once: writes the reserve
    python scripts/triage/n806_public_search.py --check             # CSV against the manifests

``list`` leaves out every owner of the corpus, of held-out v2 and of the held-out
candidate pool before it clones.  It keeps the history of each found repository
in ``DIR/listing.jsonl``, the input of ``n504_public_pairs.py``.  Both steps
continue from what ``DIR`` already has.

``n806-reserved-repos.csv`` is the reserve that the owner set aside on 2026-12-22
for a future held-out set.  Do not open a file of those repositories.  The list is
frozen: ``reserve`` does not write over it, and ``list`` keeps the committed rows
of its owners and does not clone them again.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "evidence" / "data" / "n806-public-catpart-repos.csv"
RESERVE = ROOT / "docs" / "evidence" / "data" / "n806-reserved-repos.csv"
# Repositories with files that were already read.
OPENED = (
    ROOT / "docs" / "evidence" / "data" / "n504-public-pairs.csv",
    ROOT / "docs" / "evidence" / "data" / "n806-public-parts.csv",
)
HELD_OUT = ROOT / "manifests" / "heldout-v2-manifest.csv"
CORPUS = ROOT / "manifests" / "corpus-manifest.csv"
KNOWN = (
    HELD_OUT,
    CORPUS,
    ROOT / "docs" / "evidence" / "data" / "phase4-heldout-candidates-census.csv",
)
QUERIES = (
    "catia", "catia in:readme", "catpart", "catpart in:readme", "catproduct in:readme",
    '"catia v5" in:readme', "topic:catia", "topic:catia-v5", "topic:catiav5", "catia v5",
    "catproduct", "catia design", "catia model", '"catia" "formula student" in:readme',
    '"3dexperience" catia in:readme', "catia cao in:readme", "catia projet in:readme",
    "catia proyecto in:readme", "catia projekt in:readme", "catia dessin",
    "catia 3d print in:readme", "catia robot in:readme", "catia drone in:readme",
    "catia aircraft in:readme", "catia assembly in:readme", "CATDrawing in:readme",
)
COLUMNS = (
    "repo", "catpart_files", "distinct_blobs", "heldout_blobs", "revision_pairs",
    "license", "fork", "branch", "commit", "last_push",
)
TIMEOUT = 170
SUFFIX = ".catpart"

Row = dict[str, object]


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def column(path: Path, name: str) -> set[str]:
    return {row[name] for row in _read(path)}


def owner(repo: object) -> str:
    return str(repo).split("/")[0].lower()


def known_owners() -> set[str]:
    return {owner(repo) for path in KNOWN for repo in column(path, "repo")}


def search(work: Path) -> None:
    """The first 1,000 hits (the API limit) of each query, in ``repos.json``."""
    found: dict[str, Row] = {}
    for query in QUERIES:
        for page in range(1, 11):
            command = [
                "gh", "api", "-X", "GET", "search/repositories", "-f", f"q={query}",
                "-F", "per_page=100", "-F", f"page={page}",
            ]
            reply = json.loads(subprocess.check_output(command))
            for repo in reply["items"]:
                found[repo["full_name"]] = {
                    "repo": repo["full_name"],
                    "license": (repo["license"] or {}).get("spdx_id") or "none",
                    "pushed": repo["pushed_at"],
                    "fork": repo["fork"],
                }
            time.sleep(2.1)  # 30 searches per minute
            if len(reply["items"]) < 100:
                break
        print(f"{len(found):5d} repositories after {query!r}", flush=True)
    (work / "repos.json").write_text(json.dumps(found), encoding="utf-8")


def _git(clone: str, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "core.quotepath=off", "-C", clone, *args],
        capture_output=True, text=True, errors="replace", timeout=TIMEOUT, check=True,
    ).stdout


def _clone(repo: object, target: str, *options: str) -> None:
    subprocess.run(
        ["git", "clone", "-q", "--bare", "--filter=blob:none", *options,
         f"https://github.com/{repo}", target],
        capture_output=True, timeout=TIMEOUT, check=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )


def parse_tree(listing: str) -> list[tuple[str, str]]:
    """``(path, blob)`` of each part in the output of ``git ls-tree -r``."""
    rows = (line.split("\t", 1) for line in listing.splitlines())
    return [(path, meta.split()[2]) for meta, path in rows if path.lower().endswith(SUFFIX)]


def parse_log(log: str) -> list[list[str]]:
    """``[commit, parent, date, path, blob_a, blob_b]`` of each changed part."""
    out, head = [], ("", "", "")
    for line in log.splitlines():
        if line.startswith("@"):
            commits, date = line[1:].split("|")
            commit, *parents = commits.split()
            head = (commit, parents[0] if parents else "", date)
        elif line.startswith(":"):
            meta, path = line.split("\t", 1)
            _, _, blob_a, blob_b, _ = meta.split()
            out.append([*head, path, blob_a, blob_b])
    return out


def parse_seen(log: str) -> list[str]:
    """The blob ids on both sides of each change of a part, also added and deleted ones."""
    seen = set()
    for line in log.splitlines():
        if line.startswith(":"):
            _, _, blob_a, blob_b, _ = line.split("\t", 1)[0].split()
            seen |= {blob_a, blob_b}
    return sorted(seen - {"0" * 40})


def listing(repo: Row) -> Row:
    """The parts of the default branch and, if there are any, their history.

    ``seen`` has every blob that the branch ever had, also of deleted files.
    """
    row = dict(repo)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            _clone(repo["repo"], f"{tmp}/tip", "--depth", "1")
            empty = not _git(f"{tmp}/tip", "for-each-ref")
            tree = "" if empty else _git(f"{tmp}/tip", "ls-tree", "-r", "HEAD")
            row["parts"] = parse_tree(tree)
            if row["parts"]:
                clone = f"{tmp}/full"
                _clone(repo["repo"], clone)
                row["commit"] = _git(clone, "rev-parse", "HEAD").strip()
                row["branch"] = _git(clone, "symbolic-ref", "--short", "HEAD").strip()
                row["parts"] = parse_tree(_git(clone, "ls-tree", "-r", "HEAD"))
                row["rev"] = parse_log(_git(
                    clone, "log", "--no-renames", "--raw", "--no-abbrev", "--diff-filter=M",
                    "--format=@%H %P|%cI", "HEAD", "--", f":(icase)*{SUFFIX}",
                ))
                row["seen"] = parse_seen(_git(
                    clone, "log", "-m", "--no-renames", "--raw", "--no-abbrev", "--format=",
                    "HEAD", "--", f":(icase)*{SUFFIX}",
                ))
        except (subprocess.SubprocessError, ValueError) as exc:
            row = {**repo, "error": type(exc).__name__}
    return row


def read_listing(work: Path) -> list[Row]:
    path = work / "listing.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def blobs(row: Row) -> set[str]:
    history = {blob for pair in row["rev"] for blob in pair[4:6]}
    return {blob for _, blob in row["parts"]} | history | set(row["seen"])


def summary(row: Row, held_out: set[str]) -> Row:
    changes = {tuple(sorted(pair[4:6])) for pair in row["rev"] if pair[4] != pair[5]}
    return {
        "repo": row["repo"],
        "catpart_files": len(row["parts"]),
        "distinct_blobs": len({blob for _, blob in row["parts"]}),
        "heldout_blobs": len(blobs(row) & held_out),
        "revision_pairs": len(changes),
        "license": row["license"],
        "fork": "yes" if row["fork"] else "no",
        "branch": row["branch"],
        "commit": row["commit"],
        "last_push": row["pushed"],
    }


def list_repos(work: Path) -> None:
    repos = json.loads((work / "repos.json").read_text(encoding="utf-8")).values()
    done = {row["repo"] for row in read_listing(work)}
    owners = known_owners()
    reserved = {owner(repo) for repo in column(RESERVE, "repo")} if RESERVE.is_file() else set()
    kept = [row for row in _read(OUT) if owner(row["repo"]) in reserved] if reserved else []
    new = [repo for repo in repos if owner(repo["repo"]) not in owners | reserved]
    todo = [repo for repo in new if repo["repo"] not in done]
    print(f"{len(repos)} repositories, {len(repos) - len(new)} left out, {len(todo)} to list")
    with (work / "listing.jsonl").open("a", encoding="utf-8") as fh, ThreadPoolExecutor(12) as pool:
        for row in pool.map(listing, todo):
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    rows = read_listing(work)
    held_out = column(HELD_OUT, "blob_sha")
    found = [
        summary(row, held_out)
        for row in rows
        if row.get("parts") and owner(row["repo"]) not in reserved
    ]
    found += kept
    found.sort(key=lambda row: (-int(row["catpart_files"]), str(row["repo"]).lower()))
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(found)
    print(f"{len(found)} with parts, {sum('error' in row for row in rows)} not readable")


def reserve(listing: list[Row], opened: set[str], held_out: set[str]) -> list[Row]:
    """The repositories with no file read: not by owner, and not as a copy elsewhere."""
    found = [row for row in listing if row.get("parts")]
    every = {row["repo"]: blobs(row) for row in found}
    owners = {owner(repo) for repo in opened}
    out = {repo for repo in every if owner(repo) in owners or every[repo] & held_out}
    owners |= {owner(repo) for repo in out}
    read = held_out.union(*(every[repo] for repo in out))
    return [
        {"repo": row["repo"], "commit": row["commit"], "catpart_files": len(row["parts"])}
        for row in sorted(found, key=lambda row: str(row["repo"]).lower())
        if owner(row["repo"]) not in owners and not every[row["repo"]] & read
    ]


def write_reserve(work: Path) -> None:
    if RESERVE.is_file():
        raise SystemExit(f"{RESERVE.name} is frozen: it is not written again")
    opened = {repo for path in OPENED for repo in column(path, "repo")}
    rows = reserve(read_listing(work), opened, column(HELD_OUT, "blob_sha"))
    with RESERVE.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, ("repo", "commit", "catpart_files"), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} repositories in the reserve")


def check() -> int:
    """No row is of a known owner, and the reserve has no owner with a file already read."""
    rows = _read(OUT)
    owners = known_owners()
    problems = [
        f"{row['repo']}: owner of the corpus or of the held-out pool"
        for row in rows
        if owner(row["repo"]) in owners
    ]
    problems += [f"{row['repo']}: no parts" for row in rows if int(row["catpart_files"]) < 1]
    if len({row["repo"] for row in rows}) != len(rows):
        problems.append("a repository has two rows")
    clean = {row["repo"] for row in rows if row["heldout_blobs"] == "0"}
    opened = {owner(repo) for path in OPENED for repo in column(path, "repo")}
    reserved = column(RESERVE, "repo")
    problems += [f"{repo}: cannot be in the reserve" for repo in sorted(reserved - clean)]
    problems += [f"{r}: reserved, but read" for r in sorted(reserved) if owner(r) in opened]
    files = sum(int(row["catpart_files"]) for row in rows)
    print("\n".join(problems) or f"ok: {len(rows)} repositories, {files} files, {len(reserved)} reserved")
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", nargs="?", choices=("search", "list", "reserve"))
    parser.add_argument("--work", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.check:
        return check()
    if args.command is None or args.work is None:
        parser.error("give --check, or a command and --work")
    args.work.mkdir(parents=True, exist_ok=True)
    {"search": search, "list": list_repos, "reserve": write_reserve}[args.command](args.work)
    return 0


if __name__ == "__main__":
    sys.exit(main())
