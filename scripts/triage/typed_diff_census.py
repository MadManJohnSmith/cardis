#!/usr/bin/env python3
"""What ``cardis diff`` reports as typed-value changes between real saves (#81, #83).

Two sets of revision pairs: the consecutive Dev revisions of
``manifests/revision-manifest.csv`` and the 18 public pairs of
``n504-parameter-changes.csv`` with one known design change each::

    python scripts/triage/typed_diff_census.py measure --dev-cache DIR --public-cache DIR
    python scripts/triage/typed_diff_census.py --check

``--dev-cache`` is the cache of ``n504_revision_pairs.py fetch`` (files named
by sha256); ``--public-cache`` holds the public blobs named ``<blob id>.bin``.
Both stay outside the repository.
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).resolve().parent)]

import n504_public_pairs as public  # noqa: E402
import n504_revision_pairs as revision  # noqa: E402

from catpart.diff import diff_versions  # noqa: E402

OUT = public.DATA / "typed-diff-pairs.csv"
NOTE = ROOT / "docs" / "evidence" / "2027-01-01-typed-value-diff.md"
BEGIN = "<!-- typed-diff:result-table:begin -->"
END = "<!-- typed-diff:result-table:end -->"
COLUMNS = (
    "set", "repo", "path", "commit_a", "commit_b", "status", "changed", "added",
    "removed", "literals_changed", "kinds_changed", "known_found",
)


def row(data_a: bytes, data_b: bytes, known: dict | None) -> dict:
    typed = diff_versions(data_a, data_b, mesh=False)["typed_values"]
    kinds = collections.Counter(entry["kind"] for entry in typed["changed"])
    found = ""
    if known is not None:
        values = (float(known["value_a"]), float(known["value_b"]))
        found = "yes" if any((e["old"], e["new"]) == values for e in typed["changed"]) else "no"
    return {
        "status": typed["status"],
        **typed["totals"],
        "literals_changed": sum(e["source"] == "literal" for e in typed["changed"]),
        "kinds_changed": " ".join(f"{kind}:{count}" for kind, count in sorted(kinds.items())),
        "known_found": found,
    }


def measure(job: tuple[dict, Path, str, Path, str, dict | None]) -> dict:
    head, path_a, digest_a, path_b, digest_b, known = job
    if not (path_a.is_file() and path_b.is_file()):
        return {**head, "status": "not-available"}
    files = []
    for path, digest in ((path_a, digest_a), (path_b, digest_b)):
        data = path.read_bytes()
        actual = (
            hashlib.sha256(data).hexdigest()
            if len(digest) == 64
            else hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
        )
        if actual != digest:
            return {**head, "status": "not-available"}
        files.append(data)
    return {**head, **row(*files, known)}


def jobs(dev_cache: Path, public_cache: Path) -> list[tuple]:
    out = []
    for a, b in revision.pairs():
        head = {
            "set": "dev", "repo": a["repo"], "path": a["path"],
            "commit_a": a["commit"], "commit_b": b["commit"],
        }
        out.append((
            head, dev_cache / a["blob_sha256"], a["blob_sha256"],
            dev_cache / b["blob_sha256"], b["blob_sha256"], None,
        ))
    key = ("repo", "path", "commit_a", "commit_b")
    with public.PAIRS.open(newline="", encoding="utf-8") as fh:
        pairs = {tuple(r[k] for k in key): r for r in csv.DictReader(fh)}
    with public.CHANGES.open(newline="", encoding="utf-8") as fh:
        for change in csv.DictReader(fh):
            pair = pairs[tuple(change[k] for k in key)]
            head = {"set": "public", **{k: change[k] for k in key}}
            out.append((
                head, public_cache / f"{pair['blob_a']}.bin", pair["blob_a"],
                public_cache / f"{pair['blob_b']}.bin", pair["blob_b"], change,
            ))
    return out


def table(rows: list[dict]) -> str:
    out = ["| Quantity | Dev revisions | Known public changes |", "| :--- | ---: | ---: |"]
    sets = [[r for r in rows if r["set"] == name] for name in ("dev", "public")]

    def line(label, count):
        out.append(f"| {label} | {count(sets[0])} | {count(sets[1])} |")

    def compared(group):
        return [r for r in group if r["status"] == "ok"]

    line("pairs", len)
    line("file not fetched (over 3 MB or not public)", lambda g: sum(r["status"] == "not-available" for r in g))
    line("no framed stream on one side", lambda g: sum(r["status"] == "negative" for r in g))
    line("compared", lambda g: len(compared(g)))
    line(
        "compared pairs with no typed change",
        lambda g: sum(not any(int(r[k]) for k in ("changed", "added", "removed")) for r in compared(g)),
    )
    for key in ("changed", "added", "removed"):
        line(
            f"pairs with values {key}",
            lambda g, k=key: f"{sum(int(r[k]) > 0 for r in compared(g))} [derived: rows with {k} > 0]",
        )
        line(f"values {key}", lambda g, k=key: sum(int(r[k]) for r in compared(g)))
    line(
        "pairs with a stored literal changed",
        lambda g: sum(int(r["literals_changed"]) > 0 for r in compared(g)),
    )
    line("stored literals changed", lambda g: sum(int(r["literals_changed"]) for r in compared(g)))
    line("known change found", lambda g: sum(r.get("known_found") == "yes" for r in g))
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", nargs="?", choices=("measure",))
    parser.add_argument("--dev-cache", type=Path)
    parser.add_argument("--public-cache", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.check:
        with OUT.open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        if f"{BEGIN}\n{table(rows)}\n{END}" not in NOTE.read_text(encoding="utf-8"):
            print("typed-diff: the note's table does not match the CSV")
            return 1
        print("typed-diff: PASS")
        return 0
    if args.command is None or args.dev_cache is None or args.public_cache is None:
        parser.error("give --check, or measure with --dev-cache and --public-cache")
    with ProcessPoolExecutor(4) as pool:
        rows = list(pool.map(measure, jobs(args.dev_cache, args.public_cache)))
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(table(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
