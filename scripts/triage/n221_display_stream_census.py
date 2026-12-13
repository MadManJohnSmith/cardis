#!/usr/bin/env python3
"""N-221 (#811): do the 16 no-geometry parts carry a display stream?

CATIA can keep a tessellated display representation apart from the exact
B-rep. This census lists, for each of the 16 Dev parts that L2 classes as
"probado-sin-geometria", every container-name-table record and every
storage block (``CATStorageProperty`` region) with its byte size, and
answers yes/no per part on "has a candidate display stream".

The table and the storage blocks are read with the shipped triage decoder
``scripts/triage/decode_container_payloads.py`` (``scan_file``); this script
only lists and counts. A held-out manifest row is skipped before its path
is built, so no held-out file is opened.

Rules, fixed before the run:

* ``display_name``: a record or block whose name contains ``CGR``, ``Vis``
  or ``Graphic`` (case-insensitive), the three markers named in the issue.
* ``rare_over_1kb``: a storage block larger than 1,024 bytes whose name is
  carried by fewer than 5% of all Dev parts (frequencies from the whole Dev
  part population, written to ``n221-dev-block-names.csv``).
* A part has a candidate display stream when any of its blocks or records
  is ``display_name``, or any of its blocks is ``rare_over_1kb``.

What it does NOT show: a candidate is a name and a size, not a decoded
mesh. "no" means no block or record meets the rules above, not that the
file holds no tessellation anywhere (bytes outside storage blocks are not
inspected).

Usage::

    PYTHONPATH=src python3 scripts/triage/n221_display_stream_census.py \\
        --corpus-root /path/to/catpart-corpus    # writes the CSV family
    python3 scripts/triage/n221_display_stream_census.py --check
    python3 scripts/triage/n221_display_stream_census.py --selftest
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import importlib.util
import re
import statistics
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
DATA = ROOT / "docs/evidence/data"
DECODER = ROOT / "scripts/triage/decode_container_payloads.py"

CONTAINERS_CSV = "n221-display-containers.csv"
PARTS_CSV = "n221-display-parts.csv"
NAMES_CSV = "n221-dev-block-names.csv"

DISPLAY_NAME = re.compile(r"cgr|vis|graphic", re.I)
SIZE_FLOOR = 1024
RARE_SHARE = 0.05
MAX_BLOCKS = 4096

# The 16 parts of #811, by L2 bucket (sha256 prefix, 12 hex).
GROUPS = {
    "store-ausente|none": (
        "1d1dfa2ab283", "24173b9c1a4a", "5983e0b638d3", "9628d3293ba1",
        "c807a7adb074", "cd4ffbd08ab8", "d796a8d724e5", "e0bacb7ff69e",
        "f826165a255c", "fb489a7efbfd", "fe8985b04d27",
    ),
    "store-ausente|point-run": ("6f71ac5eba3f", "740a5d6654eb"),
    "no-e5-geometry|point-run": ("ca047ae9ad9e", "cab3b6f2e49a", "e2e24efd2331"),
}

CONTAINER_COLUMNS = (
    "sha12", "source", "ordinal", "name", "parent_name", "stream_id",
    "region_start", "region_size", "boundary_kind", "jpeg_preview",
    "display_name", "rare_over_1kb",
)
PART_COLUMNS = (
    "sha12", "group", "path", "file_size", "n_records", "n_blocks",
    "largest_block", "largest_block_size", "display_names", "rare_blocks",
    "candidate_display_stream",
)
NAME_COLUMNS = ("block_name", "dev_parts", "share", "blocks", "unbounded_blocks", "size_min", "size_median", "size_max")


def _decoder():
    spec = importlib.util.spec_from_file_location("decode_container_payloads", DECODER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _dev_parts(manifest: Path) -> list[dict]:
    rows = []
    with manifest.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["split"] != "dev":
                continue  # held-out: never build its path
            if row["kind"] == "part":
                rows.append(row)
    return rows


def _verified(root: Path, row: dict) -> Path | None:
    path = root / row["local_path"]
    if not path.is_file():
        return None
    if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
        return None
    return path


def _block_name(name: str) -> str:
    return name if name else "(unnamed)"


def _size_stats(values: list[int]) -> dict:
    if not values:
        return {"size_min": "", "size_median": "", "size_max": ""}
    return {"size_min": min(values), "size_median": statistics.median_low(values), "size_max": max(values)}


def census(rows: list[dict], root: Path, scan, groups=GROUPS) -> tuple[list[dict], list[dict], list[dict]]:
    """Return (container rows, part rows, block-name rows)."""
    target = {sha: group for group, shas in groups.items() for sha in shas}
    names_by_part: dict[str, set[str]] = {}
    sizes: dict[str, list[int]] = collections.defaultdict(list)
    scanned: dict[str, tuple[dict, Path, list, dict]] = {}
    for row in rows:
        path = _verified(root, row)
        if path is None:
            continue
        blocks, _strings, stats = scan(path, MAX_BLOCKS, 0)
        names_by_part[row["sha256"]] = {_block_name(b["block_name"]) for b in blocks}
        for block in blocks:
            sizes[_block_name(block["block_name"])].append(int(block["region_size"]))
        if row["sha256"][:12] in target:
            scanned[row["sha256"][:12]] = (row, path, blocks, stats)
    missing = sorted(set(target) - set(scanned))
    if missing:
        raise SystemExit(f"n221: target parts missing or sha256 mismatch: {missing}")

    total = len(names_by_part)
    counts = collections.Counter(n for names in names_by_part.values() for n in names)
    share = {name: counts[name] / total for name in counts}
    name_rows = [
        {"block_name": name, "dev_parts": counts[name], "share": f"{share[name]:.6f}",
         "blocks": len(sizes[name]), "unbounded_blocks": sum(1 for v in sizes[name] if v < 0),
         **_size_stats([v for v in sizes[name] if v >= 0])}
        for name in sorted(counts, key=lambda n: (-counts[n], n))
    ]

    container_rows, part_rows = [], []
    for sha12 in sorted(scanned):
        row, path, blocks, stats = scanned[sha12]
        display, rare = [], []
        for ordinal, rec in enumerate(stats["records"]):
            name = rec["name1"]
            hit = bool(DISPLAY_NAME.search(name))
            if hit:
                display.append(name)
            container_rows.append({
                "sha12": sha12, "source": "table", "ordinal": ordinal, "name": name,
                "parent_name": rec["name2"], "stream_id": rec["f1"],
                "region_start": "", "region_size": "", "boundary_kind": "",
                "jpeg_preview": "", "display_name": int(hit), "rare_over_1kb": 0,
            })
        largest = ("", 0)
        for block in blocks:
            name = _block_name(block["block_name"])
            size = int(block["region_size"])
            hit = bool(DISPLAY_NAME.search(block["block_name"]))
            is_rare = size > SIZE_FLOOR and share[name] < RARE_SHARE
            if hit:
                display.append(name)
            if is_rare:
                rare.append(name)
            if size > largest[1]:
                largest = (name, size)
            container_rows.append({
                "sha12": sha12, "source": "block", "ordinal": block["block_ordinal"],
                "name": name, "parent_name": "", "stream_id": "",
                "region_start": block["region_start"], "region_size": size,
                "boundary_kind": block["boundary_kind"],
                "jpeg_preview": int(bool(block["jpeg_preview"])),
                "display_name": int(hit), "rare_over_1kb": int(is_rare),
            })
        part_rows.append({
            "sha12": sha12, "group": target[sha12], "path": row["path"],
            "file_size": path.stat().st_size, "n_records": len(stats["records"]),
            "n_blocks": len(blocks), "largest_block": largest[0],
            "largest_block_size": largest[1],
            "display_names": ";".join(sorted(set(display))),
            "rare_blocks": ";".join(sorted(set(rare))),
            "candidate_display_stream": "yes" if display or rare else "no",
        })
    return container_rows, part_rows, name_rows


def _write(path: Path, columns, rows) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _read(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def check(data: Path = DATA, groups=GROUPS) -> list[str]:
    """Corpus-free consistency check of the committed CSV family."""
    problems = []
    containers = _read(data / CONTAINERS_CSV)
    parts = _read(data / PARTS_CSV)
    names = _read(data / NAMES_CSV)
    share = {row["block_name"]: float(row["share"]) for row in names}
    expected = {sha: group for group, shas in groups.items() for sha in shas}
    if {row["sha12"]: row["group"] for row in parts} != expected:
        problems.append("parts CSV does not list exactly the 16 parts of #811 with their groups")
    by_part = collections.defaultdict(list)
    for row in containers:
        by_part[row["sha12"]].append(row)
        hit = bool(DISPLAY_NAME.search(row["name"])) and row["name"] != "(unnamed)"
        if int(row["display_name"]) != int(hit):
            problems.append(f"{row['sha12']} {row['name']}: display_name flag disagrees with the rule")
        if row["source"] == "block":
            rare = int(row["region_size"]) > SIZE_FLOOR and share.get(row["name"], 0.0) < RARE_SHARE
            if int(row["rare_over_1kb"]) != int(rare):
                problems.append(f"{row['sha12']} {row['name']}: rare_over_1kb flag disagrees with the rule")
    for part in parts:
        rows = by_part[part["sha12"]]
        blocks = [r for r in rows if r["source"] == "block"]
        records = [r for r in rows if r["source"] == "table"]
        if int(part["n_blocks"]) != len(blocks) or int(part["n_records"]) != len(records):
            problems.append(f"{part['sha12']}: block/record counts disagree with the containers CSV")
        flagged = any(int(r["display_name"]) or int(r["rare_over_1kb"]) for r in rows)
        if (part["candidate_display_stream"] == "yes") != flagged:
            problems.append(f"{part['sha12']}: candidate_display_stream disagrees with its rows")
        size = max((int(r["region_size"]) for r in blocks if int(r["region_size"]) >= 0), default=0)
        if int(part["largest_block_size"]) != size:
            problems.append(f"{part['sha12']}: largest_block_size disagrees with its blocks")
    return problems


def _selftest() -> None:
    def fake_scan(path, _max_blocks, _max_strings):
        blocks = []
        for ordinal, item in enumerate(path.read_text().split(",")):
            name, size = item.split(":")
            blocks.append({"block_name": name, "block_ordinal": ordinal, "region_start": ordinal * 10,
                           "region_size": int(size), "boundary_kind": "nxtblk", "jpeg_preview": False})
        return blocks, [], {"records": [{"name1": "CATPrtCont", "name2": "CATProdCont", "f1": 20}]}

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "c").mkdir()
        rows = []
        for index in range(40):
            body = f"CATPrtCont:{500 + index}"
            if index == 0:
                body += ",CATVisuCont:200"  # display name, small: counts
            if index == 1:
                body += ",OddCont:5000"  # rare (1 of 40 < 5%) and > 1 KB
            if index == 2:
                body += ",OddSmall:900"  # rare but <= 1 KB: does not count
            local = f"c/{index}.CATPart"
            (root / local).write_text(body)
            rows.append({"sha256": hashlib.sha256(body.encode()).hexdigest(),
                         "local_path": local, "path": local})
        rows.append({"sha256": "f" * 64, "local_path": "c/absent.CATPart", "path": "absent"})
        groups = {"a": tuple(r["sha256"][:12] for r in rows[:2]),
                  "b": tuple(r["sha256"][:12] for r in rows[2:4])}
        containers, parts, names = census(rows, root, fake_scan, groups)
        verdict = {p["sha12"]: p["candidate_display_stream"] for p in parts}
        expected = {rows[0]["sha256"][:12]: "yes", rows[1]["sha256"][:12]: "yes",
                    rows[2]["sha256"][:12]: "no", rows[3]["sha256"][:12]: "no"}
        if verdict != expected:
            raise SystemExit(f"n221 selftest: verdicts {verdict}, want {expected}")
        out = root / "out"
        out.mkdir()
        _write(out / CONTAINERS_CSV, CONTAINER_COLUMNS, containers)
        _write(out / PARTS_CSV, PART_COLUMNS, parts)
        _write(out / NAMES_CSV, NAME_COLUMNS, names)
        if check(out, groups):
            raise SystemExit(f"n221 selftest: check failed on its own output: {check(out, groups)}")
        parts[0]["candidate_display_stream"] = "no"
        _write(out / PARTS_CSV, PART_COLUMNS, parts)
        if not check(out, groups):
            raise SystemExit("n221 selftest: check missed a flipped verdict")
    print("n221 selftest: ok")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--out-dir", type=Path, default=DATA)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        _selftest()
        return 0
    if args.check:
        problems = check(args.out_dir)
        for problem in problems:
            print(f"n221 check: {problem}")
        if not problems:
            print("n221 check: ok")
        return 1 if problems else 0
    if args.corpus_root is None:
        parser.error("--corpus-root, --check or --selftest is required")
    decoder = _decoder()
    containers, parts, names = census(_dev_parts(args.manifest), args.corpus_root, decoder.scan_file)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    _write(args.out_dir / CONTAINERS_CSV, CONTAINER_COLUMNS, containers)
    _write(args.out_dir / PARTS_CSV, PART_COLUMNS, parts)
    _write(args.out_dir / NAMES_CSV, NAME_COLUMNS, names)
    yes = sum(p["candidate_display_stream"] == "yes" for p in parts)
    print(f"n221: {len(parts)} parts, {yes} with a candidate display stream; "
          f"{len(names)} block names over the Dev parts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
