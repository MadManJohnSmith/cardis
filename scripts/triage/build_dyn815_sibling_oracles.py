#!/usr/bin/env python3
"""Build the dyn-815 list of free sibling oracles next to Dev CATParts (#924).

For each source repository of the Dev rows of
``manifests/corpus-manifest.csv``, list the files with extension ``.stp
.step .stl .igs .iges .obj .3mf .wrl .x_t`` whose base name (the file name
without its last suffix, compared case-insensitively) equals the base name
of a Dev CATPart of the same repository.  Such a file is a candidate
exact or mesh reference for that part (ADR-0010); dyn-815 only lists the
pairs, it opens none of them.

Held-out safety (ADR-0005, ``docs/design/heldout-v2.md`` §5): the manifest
is filtered to ``split == dev`` before any other column is read, only Dev
CATParts are matched, and a tree entry is written only when it pairs with a
Dev CATPart.  Nothing about any other file of a tree is written.

Network, read-only, one repository per second, at the branch named in the
manifest's ``source_url``; no blob is downloaded.  Two sources of the same
git tree objects:

* ``--source git`` (default) -- an anonymous blobless, depth-1, bare clone
  (``git clone --filter=blob:none --depth 1 --no-checkout``) cached under
  ``--cache``; lazy blob fetching is switched off before ``git ls-tree -r``
  reads the tree.  It carries commit and tree objects only, so blob sizes
  are unknown and ``size_bytes`` is left empty;
* ``--source api`` -- ``gh api repos/<repo>/git/trees/<branch>?recursive=1``
  (needs a token that may read the repository), cached as JSON under
  ``--cache``; it adds ``size_bytes``.  A tree the API truncates is walked
  one sub-tree per call.

Which bytes the tree holds at a Dev part's manifest path
(``catpart_tree_status``):

* ``same-bytes`` -- the tree's blob id equals the git blob id of the Dev
  bytes: of the Git LFS pointer computed from the manifest's sha256 and
  size, or, with ``--corpus-root``, of the local Dev file (used only when
  its sha256 equals the manifest's);
* ``differs``    -- a blob is there and neither id matches (with
  ``--corpus-root``; the source changed after the harvest);
* ``unverified`` -- a blob is there and no local bytes were given;
* ``absent``     -- no blob at that path in today's tree.

For a ``same-bytes`` part, every other ``.CATPart`` of the tree with the
same blob id is the same Dev bytes (the manifest keeps one path per sha256
and counts the rest in ``copies``); their base names are matched too
(``catpart_via = blob-copy``).

Outputs:

* ``docs/evidence/data/dyn-815-sibling-oracles.csv`` -- one row per
  (Dev part, sibling) pair;
* ``docs/evidence/data/dyn-815-repo-trees.csv`` -- one row per repository:
  branch, tree id, tree-status counts and pair counts;
* the tables between the markers under Result in
  ``docs/evidence/2026-12-14-dyn-815-sibling-oracles.md``.

``--check`` needs neither network nor corpus: it re-reads the two committed
CSVs, checks every pair against the Dev manifest (Dev sha256, same
repository, base names equal, listed extension), recomputes the per-repo
pair counts and the note's tables, and writes nothing.  Re-listing the
trees is the build itself (no ``--check``), which needs the network.

Run::

    python scripts/triage/build_dyn815_sibling_oracles.py --corpus-root DIR  # list trees, write all three
    python scripts/triage/build_dyn815_sibling_oracles.py --source api --corpus-root DIR  # same, with sizes
    python scripts/triage/build_dyn815_sibling_oracles.py --check            # offline, write nothing
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path, PurePosixPath
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
PAIRS_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-815-sibling-oracles.csv"
REPOS_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-815-repo-trees.csv"
NOTE = ROOT / "docs" / "evidence" / "2026-12-14-dyn-815-sibling-oracles.md"
BEGIN = "<!-- dyn-815:result-table:begin (written by the builder from the CSVs; do not edit) -->"
END = "<!-- dyn-815:result-table:end -->"

EXTENSIONS = (".stp", ".step", ".stl", ".igs", ".iges", ".obj", ".3mf", ".wrl", ".x_t")
TREE_STATUSES = ("same-bytes", "differs", "unverified", "absent")
PAIR_COLUMNS = [
    "catpart_sha256",
    "repo",
    "catpart_path",
    "catpart_via",
    "catpart_tree_status",
    "sibling_path",
    "extension",
    "size_bytes",
    "same_dir",
]
REPO_COLUMNS = [
    "repo",
    "branch",
    "source",
    "tree_sha",
    "truncated",
    "dev_parts",
    *[f"tree_{s.replace('-', '_')}" for s in TREE_STATUSES],
    "blob_copy_paths",
    "parts_with_sibling",
    "parts_with_same_dir_sibling",
    "pairs",
]
API_PAUSE_S = 1.0


# --- Dev manifest -----------------------------------------------------------


def dev_rows(manifest: Path = MANIFEST) -> list[dict[str, str]]:
    """Manifest rows with ``split == dev``; filtered before anything else."""
    with manifest.open(newline="", encoding="utf-8") as fh:
        return [row for row in csv.DictReader(fh) if row["split"] == "dev"]


def branch_of(source_url: str) -> str:
    """The branch in a raw.githubusercontent or media.githubusercontent URL."""
    parts = source_url.split("/")
    if parts[2] == "raw.githubusercontent.com":
        return parts[5]
    if parts[2] == "media.githubusercontent.com" and parts[3] == "media":
        return parts[6]
    raise ValueError(f"unknown source_url host: {source_url}")


def base_name(path: str) -> str:
    """File name without its last suffix, case-folded."""
    name = PurePosixPath(path).name
    return (name.rsplit(".", 1)[0] if "." in name else name).casefold()


def extension(path: str) -> str:
    name = PurePosixPath(path).name
    return "." + name.rsplit(".", 1)[1].lower() if "." in name else ""


def parent(path: str) -> str:
    return str(PurePosixPath(path).parent)


# --- git blob ids ------------------------------------------------------------


def git_blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def lfs_pointer_blob_id(sha256: str, size: int) -> str:
    pointer = f"version https://git-lfs.github.com/spec/v1\noid sha256:{sha256}\nsize {size}\n"
    return git_blob_id(pointer.encode("ascii"))


def local_blob_id(corpus_root: Path, row: dict[str, str]) -> str | None:
    path = corpus_root / row["local_path"]
    if not path.is_file():
        return None
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != row["sha256"]:
        return None
    return git_blob_id(data)


# --- trees (network, cached) -------------------------------------------------


def _gh_api(endpoint: str) -> dict:
    out = subprocess.run(
        ["gh", "api", endpoint], check=True, capture_output=True, text=True
    )
    time.sleep(API_PAUSE_S)
    return json.loads(out.stdout)


def _cached(cache: Path, key: str, endpoint: str) -> dict:
    path = cache / (key.replace("/", "__") + ".json")
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    data = _gh_api(endpoint)
    path.write_text(json.dumps(data), encoding="utf-8")
    return data


def _git(*args: str, cwd: Path | None = None) -> str:
    out = subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    )
    return out.stdout


def fetch_tree_git(repo: str, branch: str, cache: Path) -> tuple[str, bool, list[dict]]:
    """Tree of ``repo@branch`` from a blobless depth-1 clone; no sizes."""
    cache.mkdir(parents=True, exist_ok=True)
    dest = cache / (repo.replace("/", "__") + f"@{branch}.git")
    if not (dest / "HEAD").is_file():
        _git(
            "clone",
            "--quiet",
            "--bare",
            "--filter=blob:none",
            "--depth",
            "1",
            "--single-branch",
            "--branch",
            branch,
            f"https://github.com/{repo}",
            str(dest),
        )
        time.sleep(API_PAUSE_S)
    # no lazy blob fetch: a missing blob is an error, never a download
    _git("config", "remote.origin.promisor", "false", cwd=dest)
    if _has_partialclone(dest):
        _git("config", "--unset-all", "extensions.partialclone", cwd=dest)
    tree_sha = _git("rev-parse", "HEAD^{tree}", cwd=dest).strip()
    blobs = []
    for line in _git(
        "-c", "core.quotepath=false", "ls-tree", "-r", "-z", "HEAD", cwd=dest
    ).split("\0"):
        if not line:
            continue
        meta, path = line.split("\t", 1)
        _mode, kind, sha = meta.split()
        if kind == "blob":
            blobs.append({"path": path, "sha": sha, "type": "blob"})
    return tree_sha, False, blobs


def _has_partialclone(dest: Path) -> bool:
    out = subprocess.run(
        ["git", "config", "--get", "extensions.partialclone"],
        cwd=dest,
        capture_output=True,
        text=True,
    )
    return out.returncode == 0


def fetch_tree(repo: str, branch: str, cache: Path) -> tuple[str, bool, list[dict]]:
    """(tree sha, truncated, blob entries with full paths) for ``repo@branch``."""
    cache.mkdir(parents=True, exist_ok=True)
    top = _cached(
        cache,
        f"{repo}@{branch}@recursive",
        f"repos/{repo}/git/trees/{quote(branch, safe='')}?recursive=1",
    )
    if not top.get("truncated"):
        return top["sha"], False, [e for e in top["tree"] if e["type"] == "blob"]
    blobs: list[dict] = []
    stack = [("", top["sha"])]
    while stack:
        prefix, sha = stack.pop()
        node = _cached(cache, f"{repo}@tree@{sha}", f"repos/{repo}/git/trees/{sha}")
        for e in node["tree"]:
            full = f"{prefix}{e['path']}"
            if e["type"] == "tree":
                stack.append((full + "/", e["sha"]))
            elif e["type"] == "blob":
                blobs.append({**e, "path": full})
    return top["sha"], True, blobs


# --- build -------------------------------------------------------------------


def pair_repo(
    repo: str,
    parts: list[dict[str, str]],
    blobs: list[dict],
    corpus_root: Path | None,
) -> tuple[list[dict[str, str]], dict[str, int]]:
    """Pairs and tree-status counts for the Dev ``parts`` of one repository."""
    by_path = {e["path"]: e for e in blobs}
    catparts_by_blob: dict[str, list[str]] = defaultdict(list)
    candidates: dict[str, list[dict]] = defaultdict(list)
    for e in blobs:
        ext = extension(e["path"])
        if ext == ".catpart":
            catparts_by_blob[e["sha"]].append(e["path"])
        elif ext in EXTENSIONS:
            candidates[base_name(e["path"])].append(e)

    counts = {s: 0 for s in TREE_STATUSES}
    counts["blob_copy_paths"] = 0
    pairs: list[dict[str, str]] = []
    for row in parts:
        entry = by_path.get(row["path"])
        if entry is None:
            status = "absent"
        else:
            expected = {lfs_pointer_blob_id(row["sha256"], int(row["size_bytes"]))}
            local = local_blob_id(corpus_root, row) if corpus_root else None
            if local:
                expected.add(local)
            if entry["sha"] in expected:
                status = "same-bytes"
            elif local:
                status = "differs"
            else:
                status = "unverified"
        counts[status] += 1
        names = [(row["path"], "manifest")]
        if status == "same-bytes":
            copies = sorted(
                p for p in catparts_by_blob[entry["sha"]] if p != row["path"]
            )
            counts["blob_copy_paths"] += len(copies)
            names += [(p, "blob-copy") for p in copies]
        for name, via in names:
            for sib in candidates.get(base_name(name), []):
                pairs.append(
                    {
                        "catpart_sha256": row["sha256"],
                        "repo": repo,
                        "catpart_path": name,
                        "catpart_via": via,
                        "catpart_tree_status": status,
                        "sibling_path": sib["path"],
                        "extension": extension(sib["path"]),
                        "size_bytes": str(sib.get("size", "")),
                        "same_dir": "yes"
                        if parent(sib["path"]) == parent(name)
                        else "no",
                    }
                )
    return pairs, counts


def build(
    cache: Path, corpus_root: Path | None, source: str = "git"
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    dev = dev_rows()
    by_repo: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in dev:
        by_repo[row["repo"]].append(row)
    all_pairs: list[dict[str, str]] = []
    repo_rows: list[dict[str, str]] = []
    for repo in sorted(by_repo):
        rows = by_repo[repo]
        branches = {branch_of(r["source_url"]) for r in rows}
        if len(branches) != 1:
            raise SystemExit(
                f"dyn-815: {repo} has Dev rows on several branches: {sorted(branches)}"
            )
        branch = branches.pop()
        parts = [r for r in rows if r["kind"] == "part"]
        fetch = fetch_tree_git if source == "git" else fetch_tree
        tree_sha, truncated, blobs = fetch(repo, branch, cache / source)
        pairs, counts = pair_repo(repo, parts, blobs, corpus_root)
        all_pairs += pairs
        repo_rows.append(
            {
                "repo": repo,
                "branch": branch,
                "source": source,
                "tree_sha": tree_sha,
                "truncated": "yes" if truncated else "no",
                "dev_parts": str(len(parts)),
                **{
                    f"tree_{s.replace('-', '_')}": str(counts[s]) for s in TREE_STATUSES
                },
                "blob_copy_paths": str(counts["blob_copy_paths"]),
                **pair_counts(pairs),
            }
        )
    all_pairs.sort(
        key=lambda p: (
            p["repo"],
            p["catpart_sha256"],
            p["catpart_path"],
            p["sibling_path"],
        )
    )
    return all_pairs, repo_rows


def pair_counts(pairs: list[dict[str, str]]) -> dict[str, str]:
    return {
        "parts_with_sibling": str(len({p["catpart_sha256"] for p in pairs})),
        "parts_with_same_dir_sibling": str(
            len({p["catpart_sha256"] for p in pairs if p["same_dir"] == "yes"})
        ),
        "pairs": str(len(pairs)),
    }


# --- check (offline) -----------------------------------------------------------


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def validate(pairs: list[dict[str, str]], repo_rows: list[dict[str, str]]) -> list[str]:
    """Problems with the committed CSVs, judged against the Dev manifest only."""
    dev = dev_rows()
    dev_parts = {r["sha256"]: r for r in dev if r["kind"] == "part"}
    problems: list[str] = []
    seen = set()
    for i, p in enumerate(pairs, start=2):
        row = dev_parts.get(p["catpart_sha256"])
        key = (p["catpart_sha256"], p["catpart_path"], p["sibling_path"])
        if row is None:
            problems.append(
                f"pairs line {i}: sha256 is not a Dev CATPart of the manifest"
            )
            continue
        if key in seen:
            problems.append(f"pairs line {i}: duplicate pair")
        seen.add(key)
        if p["repo"] != row["repo"]:
            problems.append(
                f"pairs line {i}: repo {p['repo']} is not the part's repo {row['repo']}"
            )
        if p["catpart_via"] == "manifest" and p["catpart_path"] != row["path"]:
            problems.append(f"pairs line {i}: catpart_path is not the manifest path")
        if p["catpart_via"] == "blob-copy" and p["catpart_tree_status"] != "same-bytes":
            problems.append(f"pairs line {i}: blob-copy without same-bytes")
        if p["catpart_via"] not in ("manifest", "blob-copy"):
            problems.append(f"pairs line {i}: unknown catpart_via {p['catpart_via']}")
        if p["catpart_tree_status"] not in TREE_STATUSES:
            problems.append(
                f"pairs line {i}: unknown catpart_tree_status {p['catpart_tree_status']}"
            )
        if base_name(p["sibling_path"]) != base_name(p["catpart_path"]):
            problems.append(f"pairs line {i}: base names differ")
        if (
            p["extension"] not in EXTENSIONS
            or extension(p["sibling_path"]) != p["extension"]
        ):
            problems.append(
                f"pairs line {i}: extension {p['extension']} not listed or not the sibling's"
            )
        want_same = (
            "yes" if parent(p["sibling_path"]) == parent(p["catpart_path"]) else "no"
        )
        if p["same_dir"] != want_same:
            problems.append(f"pairs line {i}: same_dir should be {want_same}")
    if pairs != sorted(
        pairs,
        key=lambda p: (
            p["repo"],
            p["catpart_sha256"],
            p["catpart_path"],
            p["sibling_path"],
        ),
    ):
        problems.append("pairs CSV is not sorted")

    dev_repos = sorted({r["repo"] for r in dev})
    if [r["repo"] for r in repo_rows] != dev_repos:
        problems.append("repo CSV does not list exactly the Dev repositories, in order")
    by_repo: dict[str, list[dict[str, str]]] = defaultdict(list)
    for p in pairs:
        by_repo[p["repo"]].append(p)
    for r in repo_rows:
        n_parts = sum(1 for x in dev_parts.values() if x["repo"] == r["repo"])
        if r["dev_parts"] != str(n_parts):
            problems.append(
                f"{r['repo']}: dev_parts {r['dev_parts']} != manifest {n_parts}"
            )
        if sum(int(r[f"tree_{s.replace('-', '_')}"]) for s in TREE_STATUSES) != n_parts:
            problems.append(
                f"{r['repo']}: tree-status counts do not add up to dev_parts"
            )
        for k, v in pair_counts(by_repo[r["repo"]]).items():
            if r[k] != v:
                problems.append(
                    f"{r['repo']}: {k} {r[k]} != {v} recomputed from the pairs"
                )
    return problems


# --- render --------------------------------------------------------------------


def render_csv(rows: list[dict[str, str]], columns: list[str]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def render_tables(pairs: list[dict[str, str]], repo_rows: list[dict[str, str]]) -> str:
    total_parts = sum(int(r["dev_parts"]) for r in repo_rows)
    with_sib = {p["catpart_sha256"] for p in pairs}
    same_dir = {p["catpart_sha256"] for p in pairs if p["same_dir"] == "yes"}
    same_bytes_same_dir = {
        p["catpart_sha256"]
        for p in pairs
        if p["same_dir"] == "yes" and p["catpart_tree_status"] == "same-bytes"
    }
    lines = [
        BEGIN,
        "",
        f"Dev parts with at least one sibling: **{len(with_sib)} of {total_parts:,}**; "
        f"with a sibling in the same directory: **{len(same_dir)}**; of those, with the "
        f"Dev bytes verified at the manifest path (`same-bytes`): **{len(same_bytes_same_dir)}**. "
        f"Pairs: {len(pairs)}.",
        "",
        "| Repository | Branch | Tree | Dev parts | same-bytes | differs | unverified | absent "
        "| Blob copies | Parts with sibling | same dir | Pairs |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in repo_rows:
        trunc = " (walked)" if r["truncated"] == "yes" else ""
        lines.append(
            f"| `{r['repo']}` | `{r['branch']}` | `{r['tree_sha'][:12]}`{trunc} | {r['dev_parts']} "
            f"| {r['tree_same_bytes']} | {r['tree_differs']} | {r['tree_unverified']} | {r['tree_absent']} "
            f"| {r['blob_copy_paths']} | {r['parts_with_sibling']} | {r['parts_with_same_dir_sibling']} "
            f"| {r['pairs']} |"
        )
    sized = any(p["size_bytes"] for p in pairs)
    lines += ["", "Pairs by sibling extension (parts = distinct Dev sha256):", ""]
    if sized:
        lines += [
            "| Extension | Pairs | Parts | same-dir pairs | same-dir parts | Pairs < 200 B |"
        ]
        lines += ["|---|---:|---:|---:|---:|---:|"]
    else:
        lines += [
            "| Extension | Pairs | Parts | same-dir pairs | same-dir parts |",
            "|---|---:|---:|---:|---:|",
        ]
    for ext in EXTENSIONS:
        sub = [p for p in pairs if p["extension"] == ext]
        if not sub:
            continue
        near = [p for p in sub if p["same_dir"] == "yes"]
        cells = [
            f"`{ext}`",
            str(len(sub)),
            str(len({p["catpart_sha256"] for p in sub})),
        ]
        cells += [str(len(near)), str(len({p["catpart_sha256"] for p in near}))]
        if sized:
            cells.append(
                str(
                    sum(
                        1 for p in sub if p["size_bytes"] and int(p["size_bytes"]) < 200
                    )
                )
            )
        lines.append("| " + " | ".join(cells) + " |")
    if not sized:
        lines += [
            "",
            "`size_bytes` is empty: the trees came from blobless clones (`--source git`).",
        ]
    absent = [e for e in EXTENSIONS if not any(p["extension"] == e for p in pairs)]
    if absent:
        lines += ["", "No pair for: " + ", ".join(f"`{e}`" for e in absent) + "."]
    lines += ["", END]
    return "\n".join(lines)


def splice(note: str, tables: str) -> str:
    head, sep, rest = note.partition(BEGIN)
    if not sep:
        raise SystemExit(f"dyn-815: marker missing in {NOTE.relative_to(ROOT)}")
    _, sep2, tail = rest.partition(END)
    if not sep2:
        raise SystemExit(f"dyn-815: end marker missing in {NOTE.relative_to(ROOT)}")
    return head + tables + tail


# --- main ------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check",
        action="store_true",
        help="offline: validate the committed CSVs and tables",
    )
    parser.add_argument(
        "--source",
        choices=("git", "api"),
        default="git",
        help="where the trees come from",
    )
    parser.add_argument(
        "--cache",
        type=Path,
        default=Path("/tmp/dyn815-trees"),
        help="tree cache (outside the repo)",
    )
    parser.add_argument(
        "--corpus-root", type=Path, help="Dev corpus root, to verify non-LFS bytes"
    )
    args = parser.parse_args(argv)

    if args.check:
        pairs, repo_rows = read_csv(PAIRS_CSV), read_csv(REPOS_CSV)
        problems = validate(pairs, repo_rows)
        if NOTE.read_text(encoding="utf-8") != splice(
            NOTE.read_text(encoding="utf-8"), render_tables(pairs, repo_rows)
        ):
            problems.append(
                f"{NOTE.relative_to(ROOT)}: tables out of date (rerun without --check)"
            )
        if problems:
            for p in problems:
                print(f"dyn-815: FAIL {p}", file=sys.stderr)
            return 1
        print(f"dyn-815: ok, {len(pairs)} pair(s) over {len(repo_rows)} repositories")
        return 0

    pairs, repo_rows = build(args.cache, args.corpus_root, args.source)
    problems = validate(pairs, repo_rows)
    if problems:
        for p in problems:
            print(f"dyn-815: FAIL {p}", file=sys.stderr)
        return 1
    PAIRS_CSV.write_text(render_csv(pairs, PAIR_COLUMNS), encoding="utf-8")
    REPOS_CSV.write_text(render_csv(repo_rows, REPO_COLUMNS), encoding="utf-8")
    NOTE.write_text(
        splice(NOTE.read_text(encoding="utf-8"), render_tables(pairs, repo_rows)),
        encoding="utf-8",
    )
    print(f"dyn-815: wrote {len(pairs)} pair(s) over {len(repo_rows)} repositories")
    return 0


if __name__ == "__main__":
    sys.exit(main())
