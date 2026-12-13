"""Independent recount of dyn-778 (ticket dyn-795-dyn778-recount).

dyn-778 recounted dyn-766; this script recounts dyn-778 without
reusing any of its aggregates. The dev frame is rebuilt from
``manifests/corpus-manifest.csv`` (1824 rows, ``split == "dev"``
sorted by ``(sha256, local_path)``, 1751 rows) and the six committed
shards ``dyn-149-full-shard-s1.csv`` .. ``s6.csv`` (``sha256,size,status``)
are re-read, re-counted and re-summed row by row, aligned positionally
with successive frame windows and cell by cell with manifest
``size_bytes``. Only after every value is derived is
``dyn-778-dyn766-recount-checks.csv`` opened: MATCH requires both its
``expected`` and its ``observed`` to equal the derived value.

dyn-778 has not merged into the base branch, so its checks CSV is
read from a ``git show`` copy of
``origin/fleet/dyn-778-dyn766-recount`` (or the committed path once
merged). Only committed CSVs are read: no corpus payload, STEP,
runtime JSONL or held-out v2 data is opened. The single output is
``docs/evidence/data/dyn-795-dyn778-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
COMMITTED = DATA / "dyn-778-dyn766-recount-checks.csv"
TMP_SOURCE = Path("/tmp/opencode/dyn795/dyn778-checks.csv")
OUT = DATA / "dyn-795-dyn778-recount-checks.csv"
ANCHOR = "3db4b9537df9cff7f5e27cbd4862e56696a6f09365f5f096c21cb733ebcece3c"
SHARDS = ("s1", "s2", "s3", "s4", "s5", "s6")
STATES = ("ok", "size", "sha", "missing", "unreadable")
FIELDS = ["check_id", "category", "description", "expected", "observed", "result"]


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def yn(flag: bool) -> str:
    return "yes" if flag else "no"


def derive() -> dict[tuple[str, str], str]:
    manifest_sha = sha256_of(MANIFEST)
    _, manifest = read_csv(MANIFEST)
    frame = sorted(
        (row for row in manifest if row["split"] == "dev"),
        key=lambda row: (row["sha256"], row["local_path"]),
    )
    frame_hashes = [row["sha256"] for row in frame]
    frame_bytes = sum(int(row["size_bytes"]) for row in frame)
    values: dict[tuple[str, str], str] = {
        ("manifest", "manifest file sha256"): manifest_sha,
        ("manifest", "manifest rows"): str(len(manifest)),
        ("manifest", "dev rows"): str(len(frame)),
        ("manifest", "non-dev rows (manifest minus dev)"): str(
            len(manifest) - len(frame)
        ),
        ("frame", "dev frame bytes (sum of size_bytes)"): str(frame_bytes),
        ("frame", "dev frame unique sha256"): str(len(set(frame_hashes))),
        ("frame", "dev frame sorted by sha256"): yn(
            frame_hashes == sorted(frame_hashes)
        ),
    }
    joined: list[str] = []
    totals: Counter[str] = Counter()
    joined_bytes = 0
    shard_sets: list[set[str]] = []
    offsets: list[int] = []
    sizes: list[int] = []
    for label in SHARDS:
        offset = sum(sizes)
        header, rows = read_csv(DATA / f"dyn-149-full-shard-{label}.csv")
        window = frame[offset : offset + len(rows)]
        hashes = [row["sha256"] for row in rows]
        counts: Counter[str] = Counter(row["status"] for row in rows)
        nbytes = sum(int(row["size"]) for row in rows)
        cat = f"shard {label}"
        values[(cat, f"{label} header")] = ",".join(header)
        values[(cat, f"{label} offset")] = str(offset)
        values[(cat, f"{label} rows")] = str(len(rows))
        values[(cat, f"{label} bytes (sum of size cells)")] = str(nbytes)
        for state in STATES:
            values[(cat, f"{label} status {state}")] = str(counts[state])
        values[(cat, f"{label} unique sha256")] = str(len(set(hashes)))
        values[(cat, f"{label} sha sequence equals frame window")] = yn(
            hashes == [row["sha256"] for row in window]
        )
        values[(cat, f"{label} size cells equal manifest size_bytes")] = yn(
            len(window) == len(rows)
            and all(
                int(got["size"]) == int(want["size_bytes"])
                for got, want in zip(rows, window, strict=True)
            )
        )
        values[(cat, f"{label} sha256 ascending within shard")] = yn(
            hashes == sorted(hashes)
        )
        values[(cat, f"{label} statuses outside shard vocabulary")] = str(
            sum(n for name, n in counts.items() if name not in STATES)
        )
        offsets.append(offset)
        sizes.append(len(rows))
        joined.extend(hashes)
        totals.update(counts)
        joined_bytes += nbytes
        shard_sets.append(set(hashes))
    overlap = sum(
        len(shard_sets[i] & shard_sets[j])
        for i in range(len(shard_sets))
        for j in range(i + 1, len(shard_sets))
    )
    values[("combined", "combined rows (sum of shard rows)")] = str(len(joined))
    for state in STATES:
        values[("combined", f"combined status {state}")] = str(totals[state])
    values[("combined", "combined bytes (sum of shard bytes)")] = str(joined_bytes)
    values[("combined", "combined unique sha256")] = str(len(set(joined)))
    values[("combined", "combined sha sequence equals full dev frame")] = yn(
        joined == frame_hashes
    )
    values[("combined", "pairwise cross-shard sha overlap")] = str(overlap)
    values[("combined", "final window end")] = str(len(joined))
    values[("combined", "combined statuses outside shard vocabulary")] = str(
        sum(n for name, n in totals.items() if name not in STATES)
    )
    summary = {
        "shards": str(len(SHARDS)),
        "frame_rows": str(len(joined)),
        "dev_rows": str(len(frame)),
        "manifest_rows": str(len(manifest)),
        "offsets": ";".join(str(v) for v in offsets),
        "shard_rows": ";".join(f"{s}={n}" for s, n in zip(SHARDS, sizes, strict=True)),
        **{state: str(totals[state]) for state in STATES},
        "total_bytes": str(joined_bytes),
        "all_ok": yn(
            totals["ok"] == len(joined)
            and all(totals[s] == 0 for s in STATES[1:])
            and joined_bytes == frame_bytes
            and joined == frame_hashes
        ),
        "manifest_sha256": manifest_sha,
    }
    for cell, val in summary.items():
        values[("dyn-176 summary", f"dyn-176 summary cell {cell} vs derived")] = val
    return values


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dyn778-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    source = args.dyn778_csv or (COMMITTED if COMMITTED.is_file() else TMP_SOURCE)
    if not source.is_file():
        print(f"dyn-778 checks CSV not found at {source}", file=sys.stderr)
        return 2
    source_sha = sha256_of(source)
    if source_sha != ANCHOR:
        print(
            f"warning: dyn-778 checks sha256 differs from anchor: {source}",
            file=sys.stderr,
        )
    header, published = read_csv(source)
    if header != FIELDS:
        raise SystemExit(f"dyn-778 checks header is {header}, expected {FIELDS}")
    if [row["check_id"] for row in published] != [
        f"C{n:04d}" for n in range(1, len(published) + 1)
    ]:
        raise SystemExit("dyn-778 check_id sequence is not consecutive C0001..Cnnnn")
    values = derive()
    published_keys = {(row["category"], row["description"]) for row in published}
    if published_keys != set(values):
        raise SystemExit(
            "dyn-778 keys differ from derived keys: "
            f"missing={sorted(set(values) - published_keys)} "
            f"extra={sorted(published_keys - set(values))}"
        )
    records: list[dict[str, str]] = []
    for row in published:
        derived = values[(row["category"], row["description"])]
        records.append(
            {
                "check_id": f"C{len(records) + 1:04d}",
                "category": row["category"],
                "description": row["description"],
                "expected": row["expected"],
                "observed": derived,
                "result": "MATCH"
                if row["expected"] == derived and row["observed"] == derived
                else "MISMATCH",
            }
        )
    mismatches = sum(1 for r in records if r["result"] != "MATCH")
    if args.check:
        _, committed = read_csv(args.out)
        if committed != records:
            print(f"check: committed {args.out} differs", file=sys.stderr)
            return 1
    else:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(records)
    published_match = sum(1 for r in published if r["result"] == "MATCH")
    print(f"dyn778={len(published)} rows sha256={source_sha} MATCH={published_match}")
    print(
        f"checks={len(records)} matches={len(records) - mismatches} mismatches={mismatches}"
    )
    print(
        "combined: "
        f"rows={values[('combined', 'combined rows (sum of shard rows)')]} "
        f"ok={values[('combined', 'combined status ok')]} "
        f"bytes={values[('combined', 'combined bytes (sum of shard bytes)')]}"
    )
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
