#!/usr/bin/env python3
"""dyn-1008: peak memory and time of ``cardis diff``, base tree against this one.

``sweep BASE_SRC OUT.csv`` diffs the largest Dev parts (each with itself and
with the next one) under both trees.  ``revisions BASE_SRC OUT.csv CACHE N``
does it for N pairs of consecutive Dev revisions of the same file (downloaded
into CACHE and checked against the manifest), with and without the opt-in
sections.  Every row holds CPU seconds, peak RSS and a hash of the output.
"""
import csv
import hashlib
import http.client
import os
import pathlib
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
FIELDS = ["pair", "a_size", "b_size", "flags", "tree", "rc", "cpu_s", "rss_mb", "output_sha16"]


def run(src, a, b, flags):
    env = dict(os.environ, PYTHONPATH=str(src))
    with tempfile.TemporaryFile() as out:
        proc = subprocess.Popen(
            [sys.executable, "-m", "catpart.diff", str(a), str(b), "--json", *flags],
            stdout=out, stderr=out, env=env, cwd=tempfile.gettempdir(),
        )
        _, status, usage = os.wait4(proc.pid, 0)
        out.seek(0)
        return (
            os.waitstatus_to_exitcode(status),
            f"{usage.ru_utime + usage.ru_stime:.2f}",
            round(usage.ru_maxrss / 1024),
            hashlib.sha256(out.read()).hexdigest()[:16],
        )


def compare(writer, base, pair, a, b, flags=()):
    for tree, src in (("base", base), ("head", ROOT / "src")):
        writer.writerow([pair, a.stat().st_size, b.stat().st_size, " ".join(flags), tree,
                         *run(src, a, b, flags)])


def largest(writer, base):
    with open(ROOT / "manifests" / "corpus-manifest.csv", newline="") as fh:
        rows = [r for r in csv.DictReader(fh)
                if r["split"] == "dev" and (ROOT / r["local_path"]).is_file()]
    rows.sort(key=lambda r: (-int(r["size_bytes"]), r["sha256"]))
    for index in range(12):
        one, two = rows[index], rows[index + 1]
        for other in (one, two):
            pair = f"{one['sha256'][:12]}:{other['sha256'][:12]}"
            compare(writer, base, pair, ROOT / one["local_path"], ROOT / other["local_path"])


def fetch(row, cache):
    target = cache / row["blob_sha256"]
    if not target.is_file():
        url = "https://raw.githubusercontent.com/" + urllib.parse.quote(
            f"{row['repo']}/{row['commit']}/{row['path']}")
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                data = response.read()
        except (OSError, http.client.HTTPException):
            return None
        if hashlib.sha256(data).hexdigest() != row["blob_sha256"]:
            return None
        target.write_bytes(data)
    return target


def revisions(writer, base, cache, count):
    cache.mkdir(parents=True, exist_ok=True)
    with open(ROOT / "manifests" / "revision-manifest.csv", newline="") as fh:
        rows = [r for r in csv.DictReader(fh) if r["split"] == "dev"]
    files = {}
    for row in rows:
        files.setdefault((row["repo"], row["path"]), []).append(row)
    done = 0
    for key in sorted(files):
        history = sorted(files[key], key=lambda r: r["commit_date"])
        if len(history) < 2 or done >= count:
            continue
        a, b = fetch(history[0], cache), fetch(history[1], cache)
        if a is None or b is None:
            continue
        done += 1
        pair = f"{history[0]['blob_sha256'][:12]}:{history[1]['blob_sha256'][:12]}"
        compare(writer, base, pair, a, b)
        compare(writer, base, pair, a, b, ("--byte-attribution", "--sections"))


def main(argv):
    mode, base, out = argv[0], pathlib.Path(argv[1]).resolve(), argv[2]
    with open(out, "w", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(FIELDS)
        if mode == "sweep":
            largest(writer, base)
        else:
            revisions(writer, base, pathlib.Path(argv[3]), int(argv[4]))


if __name__ == "__main__":
    main(sys.argv[1:])
