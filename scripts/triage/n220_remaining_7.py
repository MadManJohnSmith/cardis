#!/usr/bin/env python3
"""ADR-0008 triage of the 7 remaining #810 Dev parts (issue #810 / #1203).

Synthesizes `docs/evidence/data/n220-remaining-7.csv` strictly from the
committed corpus-free evidence CSVs:
- docs/evidence/data/dyn-151-store-probes.csv
- docs/evidence/data/early-brep-outcome.csv
- docs/evidence/data/early-brep-census.csv
- docs/evidence/data/ab-861e934-8fa5728-all-dev.csv

Usage:
    python scripts/triage/n220_remaining_7.py --write
    python scripts/triage/n220_remaining_7.py --check
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "docs" / "evidence" / "data"

DYN151_CSV = DATA_DIR / "dyn-151-store-probes.csv"
OUTCOME_CSV = DATA_DIR / "early-brep-outcome.csv"
CENSUS_CSV = DATA_DIR / "early-brep-census.csv"
AB_CSV = DATA_DIR / "ab-861e934-8fa5728-all-dev.csv"
OUT_CSV = DATA_DIR / "n220-remaining-7.csv"

# The 7 remaining unrecovered #810 parts in deterministic sha12 order.
TARGET_SPECS: tuple[tuple[str, str, str, str], ...] = (
    (
        "6f71ac5eba3f",
        "framed-candidate",
        "e5_planar multi-loop CYLINDER (0xC9) support added; 124 faces / 128 loops / 15 cylinders",
        "re-run Dev A/B on corpus machine; reopen as blocker if L2 still fails after multi-loop CYLINDER support",
    ),
    (
        "740a5d6654eb",
        "framed-candidate",
        "e5_planar top-level SPHERE (0xCB) support added; 88 faces / 88 loops / 0x0cb:1",
        "re-run Dev A/B on corpus machine; reopen as blocker if L2 still fails after top-level SPHERE support",
    ),
    (
        "ca047ae9ad9e",
        "framed-candidate",
        "framed early-brep (9 faces / 4 bodies / 14 planes) plus self-named:CATIA@59882 with pool_groups=0",
        "re-run Dev A/B on corpus machine with e5_planar + PR #1418; reopen with failing record trace if L2 still fails",
    ),
    (
        "cab3b6f2e49a",
        "documented-negative",
        "ADR-0008 negative: dual-catalog, self-named:CATIA@13506 has pool_groups=0/vrec_hits=0/node_records=0/bag_tokens=0, no b3 00 chain",
        "reopen only if a new geometry payload law decodes the self-named CATIA span or another container exposes B-rep/tessellation records",
    ),
    (
        "d796a8d724e5",
        "framed-candidate",
        "e5_planar unlinked body (0 LINK 0x201) and <4-face body support added; 3 faces / 3 bodies / 3 loops",
        "re-run Dev A/B on corpus machine; reopen as blocker if L2 still fails after unlinked/<4-face support",
    ),
    (
        "e0bacb7ff69e",
        "documented-negative",
        "ADR-0008 negative: ff8, self_named_spans=0, early-brep framed=False (1181 records in CATTTRSCont ending in bad-record), pool_groups=0",
        "reopen only if a framing law recovers the partial CATTTRSCont b3 00 chain or another container exposes valid B-rep/tessellation",
    ),
    (
        "e2e24efd2331",
        "documented-negative",
        "ADR-0008 negative: ff8, self_named_spans=0, pool_groups=0/vrec_hits=0/node_records=0/bag_tokens=0, no b3 00 chain",
        "reopen only if a new container locator bounds a geometry store with a pinned payload law",
    ),
)

FIELDNAMES = [
    "sha12",
    "path",
    "header_family",
    "l2_status",
    "l2_detail",
    "self_named_spans",
    "located_sources",
    "pool_groups",
    "point_run",
    "early_brep_framed",
    "early_brep_decoded",
    "early_brep_container",
    "early_brep_faces",
    "early_brep_bodies",
    "early_brep_loops",
    "early_brep_planes",
    "early_brep_cylinders",
    "pr1418_applies",
    "classification",
    "rationale",
    "reopen_criterion",
]


def _load_by_sha12(path: Path, col: str) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            key = row[col][:12]
            rows[key] = row
    return rows


def _load_ab_l2(path: Path) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row.get("level") == "l2":
                rows[row["sha256"][:12]] = row
    return rows


def build_rows() -> list[dict[str, str]]:
    dyn151 = _load_by_sha12(DYN151_CSV, "sha256")
    outcome = _load_by_sha12(OUTCOME_CSV, "sha12")
    census = _load_by_sha12(CENSUS_CSV, "sha12")
    ab_l2 = _load_ab_l2(AB_CSV)

    out: list[dict[str, str]] = []
    for sha12, classification, rationale, reopen in TARGET_SPECS:
        probe = dyn151[sha12]
        ab = ab_l2[sha12]
        oc = outcome.get(sha12, {})
        cn = census.get(sha12, {})
        self_named = int(probe["self_named_spans"])
        pool_groups = int(probe["pool_groups"])
        pr1418_applies = (
            "yes-no-pool"
            if self_named > 0 and pool_groups == 0
            else ("yes" if self_named > 0 else "no")
        )
        out.append(
            {
                "sha12": sha12,
                "path": probe["path"],
                "header_family": probe["header_family"],
                "l2_status": ab["head_status"],
                "l2_detail": ab["head_detail"],
                "self_named_spans": probe["self_named_spans"],
                "located_sources": probe["located_sources"],
                "pool_groups": probe["pool_groups"],
                "point_run": probe["point_run"],
                "early_brep_framed": oc.get("framed", "False"),
                "early_brep_decoded": oc.get("decoded", "False"),
                "early_brep_container": cn.get("container", ""),
                "early_brep_faces": cn.get("faces", "0"),
                "early_brep_bodies": cn.get("bodies", "0"),
                "early_brep_loops": cn.get("loops", "0"),
                "early_brep_planes": cn.get("planes", "0"),
                "early_brep_cylinders": cn.get("cylinders", "0"),
                "pr1418_applies": pr1418_applies,
                "classification": classification,
                "rationale": rationale,
                "reopen_criterion": reopen,
            }
        )
    return out


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDNAMES, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="Write the triage CSV.")
    mode.add_argument(
        "--check",
        action="store_true",
        help="Verify the committed CSV matches the derived rows.",
    )
    args = parser.parse_args(argv)

    rendered = render_csv(build_rows())
    if args.write:
        OUT_CSV.write_text(rendered, encoding="utf-8")
        print(f"wrote {OUT_CSV.relative_to(ROOT)} ({len(TARGET_SPECS)} rows)")
        return 0

    if not OUT_CSV.exists():
        print(f"FAIL: {OUT_CSV.relative_to(ROOT)} does not exist", file=sys.stderr)
        return 1
    actual = OUT_CSV.read_text(encoding="utf-8")
    if actual != rendered:
        print(
            f"FAIL: {OUT_CSV.relative_to(ROOT)} is out of sync; run --write",
            file=sys.stderr,
        )
        return 1
    print(f"ok: {OUT_CSV.relative_to(ROOT)} matches ({len(TARGET_SPECS)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
