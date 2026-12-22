#!/usr/bin/env python3
"""N-504/N-806 harvest, download and byte-diff of consecutive CATPart revisions.

Reads the committed revision manifest (Dev split only), picks consecutive
revisions of one (repo, path) whose blob sizes are close, downloads both blobs
with `gh api` into a temporary directory under /tmp, verifies each against the
manifest sha256, and measures the byte diff.  Nothing is written into the repo
except the CSV this script prints to stdout.
"""
import csv
import collections
import hashlib
import json
import os
import subprocess
import sys

ROOT = "/home/alan/.t3/worktrees/catpart-parser/t3-da33fc8d-8dc2a81ff5f3dcc7"
DL = "/tmp/opencode/h885-929/dl"
MAX_SIZE = 900_000
REL_CAP = 0.05
ABS_CAP = 64_000


def gh_raw(repo, path, commit, dest):
    enc = path.replace("%", "%25").replace("#", "%23").replace("?", "%3F")
    enc = "/".join(
        seg.replace(" ", "%20") for seg in enc.split("/")
    )
    cmd = [
        "gh", "api", "-H", "Accept: application/vnd.github.raw",
        f"repos/{repo}/contents/{enc}?ref={commit}",
    ]
    with open(dest, "wb") as fh:
        p = subprocess.run(cmd, stdout=fh, stderr=subprocess.PIPE)
    if p.returncode != 0:
        return False, p.stderr.decode("utf-8", "replace").strip()[:200]
    return True, ""


def diffstats(x, y):
    n = min(len(x), len(y))
    nd = 0
    first = None
    last = None
    runs = 0
    prev = None
    CH = 65536
    for off in range(0, n, CH):
        cx = x[off:off + CH]
        cy = y[off:off + CH]
        if cx == cy:
            continue
        for i, (a, b) in enumerate(zip(cx, cy)):
            if a != b:
                nd += 1
                pos = off + i
                if first is None:
                    first = pos
                if prev is None or pos != prev + 1:
                    runs += 1
                prev = pos
                last = pos
    if len(x) != len(y):
        nd += abs(len(x) - len(y))
        lo = min(len(x), len(y))
        hi = max(len(x), len(y)) - 1
        if first is None:
            first = lo
            runs = 1
        last = hi
    span = 0 if first is None else last - first + 1
    return nd, first, last, span, runs


def main():
    rows = [r for r in csv.DictReader(open(os.path.join(ROOT, "manifests", "revision-manifest.csv"))) if r["split"] == "dev"]
    groups = collections.defaultdict(list)
    for r in rows:
        groups[(r["repo"], r["path"])].append(r)
    pairs = []
    for (repo, path), revs in groups.items():
        revs.sort(key=lambda r: r["commit_date"])
        for a, b in zip(revs, revs[1:]):
            sa, sb = int(a["size_bytes"]), int(b["size_bytes"])
            d = abs(sb - sa)
            if max(sa, sb) > MAX_SIZE or d / max(1, sa) >= REL_CAP or d > ABS_CAP:
                continue
            pairs.append((repo, path, a, b, d / max(1, sa)))
    pairs.sort(key=lambda p: p[4])
    out = csv.writer(sys.stdout)
    out.writerow([
        "repo", "path", "commit_a", "commit_b", "date_a", "date_b",
        "size_a", "size_b", "sha256_a", "sha256_b",
        "diff_bytes", "pct_of_bytes", "first_diff", "last_diff",
        "changed_span", "diff_runs", "localised_1kb", "localised_5pct",
        "download_ok",
    ])
    ok_pairs = 0
    for idx, (repo, path, a, b, rel) in enumerate(pairs):
        d = os.path.join(DL, repo.replace("/", "__"), f"{idx:04d}")
        os.makedirs(d, exist_ok=True)
        fa = os.path.join(d, "a.bin")
        fb = os.path.join(d, "b.bin")
        oka, ea = gh_raw(repo, path, a["commit"], fa)
        okb, eb = gh_raw(repo, path, b["commit"], fb)
        ok = oka and okb
        status = "yes"
        if ok:
            da = open(fa, "rb").read()
            db = open(fb, "rb").read()
            ha = hashlib.sha256(da).hexdigest()
            hb = hashlib.sha256(db).hexdigest()
            if ha != a["blob_sha256"] or hb != b["blob_sha256"]:
                ok = False
                status = "sha-mismatch"
            else:
                nd, first, last, span, runs = diffstats(da, db)
                total = max(len(da), len(db))
                pct = nd / total if total else 0.0
                out.writerow([
                    repo, path, a["commit"], b["commit"], a["commit_date"], b["commit_date"],
                    len(da), len(db), ha, hb, nd, f"{pct:.6f}", first, last, span, runs,
                    "yes" if nd < 1024 else "no",
                    "yes" if pct < 0.05 else "no",
                    status,
                ])
                ok_pairs += 1
                os.remove(fa)
                os.remove(fb)
                os.rmdir(d)
                continue
        else:
            status = (ea or eb).replace(",", ";")[:120]
        out.writerow([
            repo, path, a["commit"], b["commit"], a["commit_date"], b["commit_date"],
            a["size_bytes"], b["size_bytes"], a["blob_sha256"], b["blob_sha256"],
            "", "", "", "", "", "", "", "", status,
        ])
    print(f"# measured pairs: {ok_pairs} of {len(pairs)} selected", file=sys.stderr)


if __name__ == "__main__":
    main()
