#!/usr/bin/env python3
"""dyn-940: catalogs embedded in the body and what they add to the round trip (#84).

For each Dev file that is present under ``--corpus-root`` and whose sha256
matches the manifest (the split filter runs before any path is built), record
the embedded ``CB0001`` catalogs, which tail laws each one obeys from its
base, and whether :func:`catpart.rewrite.plan_rewrite` covers the file with
all embedded claims and with none of the ``candidate`` ones.  The status
before the change is read from the N-520 CSV.

``--check`` re-derives the result table from the committed CSV (no corpus)
and fails if the note does not carry it.

Run: python3 scripts/triage/dyn940_embedded_catalogs.py --corpus-root DIR
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart import header, rewrite, tail_catalog  # noqa: E402

CSV_PATH = ROOT / "docs" / "evidence" / "data" / "dyn-940-embedded-catalogs.csv"
NOTE = ROOT / "docs" / "evidence" / "2026-12-31-dyn-940-embedded-catalogs.md"
BEFORE = ROOT / "docs" / "evidence" / "data" / "n520-rewrite-roundtrip.csv"
FIELDS = [
    "sha12", "before", "covered", "covered_established", "nested", "bare",
    "nested_all_before", "nested_r2", "bare_all_before", "bare_r2",
]
BEGIN = "<!-- dyn-940:result-table:begin -->"
END = "<!-- dyn-940:result-table:end -->"


def _established_only(data) -> bool:
    """Would the file be covered without the candidate embedded claims?"""
    original = rewrite._embedded_claims  # noqa: SLF001
    rewrite._embedded_claims = lambda d, d8, resync: [  # noqa: SLF001
        claim for claim in original(d, d8, resync=resync)
        if claim[0].confidence == rewrite.CONFIDENCE_ESTABLISHED
    ]
    try:
        return rewrite.plan_rewrite(data).covered
    finally:
        rewrite._embedded_claims = original  # noqa: SLF001


def measure(data: bytes) -> dict:
    d8 = header.parse_header(data[:32]).header_dword
    counts = dict.fromkeys(FIELDS[4:], 0)
    for found in tail_catalog.find_embedded_catalogs(data, d8):
        kind = "nested" if found.nested else "bare"
        counts[kind] += 1
        ends = [found.base + e.x + e.y for e in found.catalog.entries if e.y]
        counts[f"{kind}_all_before"] += int(all(end <= found.start for end in ends))
        counts[f"{kind}_r2"] += int(bool(ends) and max(ends) == found.start)
    return {
        "covered": int(rewrite.plan_rewrite(data).covered),
        "covered_established": int(_established_only(data)),
        **counts,
    }


def table(rows: list[dict]) -> str:
    def total(key: str) -> int:
        return sum(int(row[key]) for row in rows)

    n = len(rows)
    before = sum(1 for row in rows if row["before"] == "equal")
    out = [
        "| Quantity | Value |",
        "| :--- | ---: |",
        f"| Dev files measured | {n} |",
        f"| covered before this change (N-520) | {before} |",
        f"| covered with established claims only | {total('covered_established')} |",
        f"| covered with established and candidate claims | {total('covered')} |",
        f"| files with an embedded catalog | "
        f"{sum(1 for r in rows if int(r['nested']) + int(r['bare']))} "
        "[derived: rows with nested + bare > 0] |",
    ]
    for kind, name in (("nested", "nested-document"), ("bare", "bare")):
        out += [
            f"| {name} catalogs | {total(kind)} |",
            f"| {name}: every region ends before the catalog | {total(kind + '_all_before')} |",
            f"| {name}: last region ends where the catalog starts | {total(kind + '_r2')} |",
        ]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    if args.check:
        with CSV_PATH.open(newline="") as fh:
            rows = list(csv.DictReader(fh))
        note = NOTE.read_text(encoding="utf-8")
        if f"{BEGIN}\n{table(rows)}\n{END}" not in note:
            print("dyn-940: the note's table does not match the CSV")
            return 1
        print("dyn-940: PASS")
        return 0
    if args.corpus_root is None:
        parser.error("--corpus-root is required unless --check")

    with BEFORE.open(newline="") as fh:
        before = {row["sha12"]: row["status"] for row in csv.DictReader(fh)}
    with (ROOT / "manifests" / "corpus-manifest.csv").open(newline="") as fh:
        dev = [r for r in csv.DictReader(fh) if r["split"] == "dev" and r["magic_ok"] == "yes"]
    rows = []
    for entry in dev:
        path = args.corpus_root / entry["local_path"]
        if not path.is_file():
            continue
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            continue
        sha12 = entry["sha256"][:12]
        rows.append({"sha12": sha12, "before": before.get(sha12, "not-measured"), **measure(data)})
    with CSV_PATH.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(table(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
