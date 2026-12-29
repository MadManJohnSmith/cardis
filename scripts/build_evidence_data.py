#!/usr/bin/env python3
"""Build compact per-tab evidence JSON files and manifest from committed CSVs.

Generates:
  - site/evidence-data/manifest.json
  - site/evidence-data/<id>.json (one per table, rows encoded as positional arrays)

Usage:
  python3 scripts/build_evidence_data.py          # write files
  python3 scripts/build_evidence_data.py --check  # verify committed files match
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE_DIR = ROOT / "site"
OUT_DIR = SITE_DIR / "evidence-data"
GENERATED_FROM = "committed docs/evidence/data CSVs"

TABLES: tuple[dict[str, str], ...] = (
    {
        "id": "composite-space-claims",
        "title": "Composite-space claims",
        "note": "Per-release pass rates for the composite decode claims (stage-2c/3d era).",
        "source": "docs/evidence/data/composite-space-claims.csv",
    },
    {
        "id": "container-payloads-claims",
        "title": "Container payload claims",
        "note": "The B4 payload-block claims with per-release observation counts.",
        "source": "docs/evidence/data/container-payloads-claims.csv",
    },
    {
        "id": "facet-semantics-claims",
        "title": "Facet semantics claims",
        "note": "G3 triangle-semantics claims and their measured rates (#35 tiling lineage).",
        "source": "docs/evidence/data/facet-semantics-claims.csv",
    },
    {
        "id": "curve-entries-claims",
        "title": "Curve-entry claims",
        "note": "U4 curve-entry statements: what exports, what stays fail-closed.",
        "source": "docs/evidence/data/curve-entries-claims.csv",
    },
    {
        "id": "curve-entries-validation",
        "title": "Curve-entry validation",
        "note": "Per-part A/B validation: export row identity and drift fields.",
        "source": "docs/evidence/data/curve-entries-validation.csv",
    },
    {
        "id": "differential-r19-r21",
        "title": "R19 vs R21 differential",
        "note": "Structure-by-structure verdicts across three CATIA releases.",
        "source": "docs/evidence/data/differential-r19-r21.csv",
    },
    {
        "id": "geometry-payloads-blocks",
        "title": "Geometry payload blocks",
        "note": "Per-part nested-store blocks: regions, boundaries, nesting verdicts.",
        "source": "docs/evidence/data/geometry-payloads-blocks.csv",
    },
    {
        "id": "mixedwrite-reps-claims",
        "title": "Mixed-write claims (stages 8-13)",
        "note": "The mixed-write float-stream claims: decode laws, per-rep absorption, the subnode-index lever death (MW16) and the stage-11 population.",
        "source": "docs/evidence/data/mixedwrite-reps-claims.csv",
    },
    {
        "id": "stage11-subnode-population",
        "title": "Stage-11 subnode population",
        "note": "Corpus-wide subnode-only-blocked population at the stage-10 baseline: 0 pinnable.",
        "source": "docs/evidence/data/stage11-subnode-population.csv",
    },
    {
        "id": "stage12-noncomposite-claims",
        "title": "Stage-12 non-composite claims",
        "note": "The 310 non-composite fail-closed stores: taxonomy, locator extension (+12), ceiling.",
        "source": "docs/evidence/data/stage12-noncomposite-claims.csv",
    },
    {
        "id": "stage13-elementspace-claims",
        "title": "Stage-13 element-space claims",
        "note": "The refs-beyond law (point-region 0-based indices) and the no-pool collapse (128/131 zero facet records); the second-chance route's declared/observed A/B.",
        "source": "docs/evidence/data/stage13-elementspace-claims.csv",
    },
    {
        "id": "w26-seebody-census-claims",
        "title": "W26 compact see-body census",
        "note": "The 189 empty-mesh rows of the 2026-11-24 accepted run through the shipped chain after the compact see-body face-GP route: 80 now pass L2, 109 remain empty-mesh, 0 errors. The accepted 2026-11-25 run measures dev 1,247/1,381 (90.30%).",
        "source": "docs/evidence/data/w26-seebody-census-claims.csv",
    },
)


def _compact_json(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def build_payloads(root: Path = ROOT) -> tuple[str, dict[str, str]]:
    """Build manifest JSON text and a mapping of filename -> per-tab JSON text."""
    manifest_tables: list[dict[str, object]] = []
    tab_files: dict[str, str] = {}

    for meta in TABLES:
        csv_path = root / meta["source"]
        with csv_path.open(newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            columns = list(reader.fieldnames or [])
            rows = [["" if row[c] is None else str(row[c]) for c in columns] for row in reader]

        filename = f"{meta['id']}.json"
        tab_payload = {"columns": columns, "rows": rows}
        tab_files[filename] = _compact_json(tab_payload)

        manifest_tables.append(
            {
                "id": meta["id"],
                "title": meta["title"],
                "note": meta["note"],
                "source": meta["source"],
                "columns": columns,
                "row_count": len(rows),
                "data": f"evidence-data/{filename}",
            }
        )

    manifest = {
        "generated_from": GENERATED_FROM,
        "tables": manifest_tables,
    }
    return _compact_json(manifest), tab_files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build site/evidence-data/ from committed CSVs.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify committed site/evidence-data/ files match CSV sources without writing.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=OUT_DIR,
        help="Output directory (default: site/evidence-data).",
    )
    args = parser.parse_args(argv)

    manifest_text, tab_files = build_payloads(ROOT)
    expected: dict[str, str] = {"manifest.json": manifest_text, **tab_files}

    if args.check:
        mismatches: list[str] = []
        for name, want in expected.items():
            path = args.out_dir / name
            if not path.exists():
                mismatches.append(f"missing: {path}")
                continue
            got = path.read_text(encoding="utf-8")
            if got != want:
                mismatches.append(f"out of date: {path}")
        if args.out_dir.exists():
            extras = sorted(p.name for p in args.out_dir.glob("*.json") if p.name not in expected)
            for extra in extras:
                mismatches.append(f"unexpected file: {args.out_dir / extra}")
        if mismatches:
            for msg in mismatches:
                print(msg, file=sys.stderr)
            return 1
        print(f"OK: {len(expected)} files in {args.out_dir} match committed CSVs.")
        return 0

    args.out_dir.mkdir(parents=True, exist_ok=True)
    for name, content in expected.items():
        (args.out_dir / name).write_text(content, encoding="utf-8")

    manifest_bytes = len(manifest_text.encode("utf-8"))
    tab_bytes = sum(len(v.encode("utf-8")) for v in tab_files.values())
    tab0_bytes = len(tab_files[f"{TABLES[0]['id']}.json"].encode("utf-8"))
    print(
        f"Wrote {len(expected)} files to {args.out_dir}: "
        f"manifest={manifest_bytes} B, tab0={tab0_bytes} B "
        f"(initial={manifest_bytes + tab0_bytes} B), "
        f"all 12 tabs={tab_bytes} B (total={manifest_bytes + tab_bytes} B)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
