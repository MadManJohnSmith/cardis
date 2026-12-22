#!/usr/bin/env python3
"""Probe the contents API of each Dev CATPart path to tell real blobs from LFS pointers."""
import csv
import collections
import subprocess
import urllib.parse
import os
import sys

ROOT = "/home/alan/.t3/worktrees/catpart-parser/t3-da33fc8d-8dc2a81ff5f3dcc7"


def gh_size(repo, path, commit):
    enc = urllib.parse.quote(path, safe="/")
    p = subprocess.run(
        ["gh", "api", f"repos/{repo}/contents/{enc}?ref={commit}", "--jq", ".size"],
        capture_output=True, text=True)
    if p.returncode != 0:
        return None, p.stderr.strip()[:120]
    return int(p.stdout.strip()), ""


rows = [r for r in csv.DictReader(open(os.path.join(ROOT, "manifests", "revision-manifest.csv")))
        if r["split"] == "dev" and r["path"].lower().endswith(".catpart")]
groups = collections.defaultdict(list)
for r in rows:
    groups[(r["repo"], r["path"])].append(r)
w = csv.writer(sys.stdout)
w.writerow(["repo", "path", "commit", "manifest_size", "api_size", "status"])
for (repo, path), revs in sorted(groups.items()):
    revs.sort(key=lambda r: r["commit_date"])
    r = revs[0]
    size, err = gh_size(repo, path, r["commit"])
    if size is None:
        status = "error:" + err.replace(",", ";")
    elif size == int(r["size_bytes"]):
        status = "real"
    elif size < 1024:
        status = "lfs-pointer"
    else:
        status = f"size-mismatch:{size}"
    w.writerow([repo, path, r["commit"], r["size_bytes"], size if size is not None else "", status])
