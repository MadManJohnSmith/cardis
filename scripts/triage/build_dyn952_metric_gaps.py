#!/usr/bin/env python3
"""Build the dyn-952 inventory of published metrics under 100% (issue #798).

The exact-STEP buckets are counted from the committed dyn-939 per-part CSV.  The
other rows are copied by hand from the document named in ``evidence``; the
builder checks that their parts add up to the gap of the metric.  Outputs:

* docs/evidence/data/dyn-952-metric-gaps.csv
* the table between the markers in
  docs/evidence/2027-01-01-dyn-952-metric-gaps.md

Run::

    python scripts/triage/build_dyn952_metric_gaps.py          # write both
    python scripts/triage/build_dyn952_metric_gaps.py --check  # recompute, compare
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-952-metric-gaps.md"
CSV = ROOT / "docs/evidence/data/dyn-952-metric-gaps.csv"
DYN939 = ROOT / "docs/evidence/data/dyn939-dev-parts.csv"
BEGIN = "<!-- dyn-952:gap-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-952:gap-table:end -->"
FIELDS = ("metric", "passing", "total", "bucket", "parts", "state", "holder", "evidence")

RESULTS = "docs/results.md"
D941 = "docs/evidence/2026-12-31-dyn-941-no-closed-shell-census.md"
D942 = "docs/evidence/2026-12-31-dyn-942-n480-no-mesh-census.md"
D945 = "docs/evidence/2026-12-31-dyn-945-l2-dev-left.md"
D939 = "docs/evidence/data/dyn939-dev-parts.csv"
BOARD = "board #1175"

#: Exact STEP: bucket -> state, holder, evidence.
EXACT = {
    "no-closed-shell": ("mostly proven", "none (stored-solid parts: dyn-953, #1736)", D941),
    "timeout": ("open, held", "claude-duet (emitter time limit)", BOARD),
    "rule3": ("open, held", "claude-tardis (distance), claude (#1720, face sense)", BOARD),
    "worker": ("open, held", "claude-duet (validator time limit)", BOARD),
    "unfitted-faces": ("open, held", "claude-duet-2 (wave/duet2-unfitted)", BOARD),
    "no geometry store": ("mostly proven", "none (the parts that now export are exact_ok, dyn-953)", D942),
    "BRepCheck": ("open", "free (crank pcurves: claude-duet)", D939),
    "fit-budget-exceeded": ("open, held", "claude-tardis (#1736)", BOARD),
    "edge-spline-exceeded": ("open", "free", D939),
}

#: (metric, passing, total, bucket, parts, state, holder, evidence)
OTHER = (
    ("L1 Dev", 1745, 1751, "corpus files without the V5_CFV2 magic", 6, "proven", "none", "docs/ROADMAP.md"),
    ("L2 Dev", 1297, 1381, "negative, already credited (on ba374f64)", 75, "proven", "none", D945),
    ("L2 Dev", 1297, 1381, "negative, not yet credited", 1, "proven, credit not wired", "claude-duet (#810)", D945),
    ("L2 Dev", 1297, 1381, "read since the run", 2, "fixed on main, not counted", "next fitness run", D945),
    ("L2 Dev", 1297, 1381, "open", 6, "open, held", "claude (#1732), claude-duet (#1734, #810)", D945),
    ("L2 held-out v2", 292, 319, "failures of the one run", 27, "not to be investigated (ADR-0005)", "owner", RESULTS),
    ("L2 quality complete", 556, 1381, "no mesh (the L2 failures above)", 84, "see L2 Dev", "none", RESULTS),
    ("L2 quality complete", 556, 1381, "dup-pin welds or declined geometry", 741, "open, limit documented", "free", RESULTS),
    ("L3 decoded", 20, 23, "documented negative (CRV-04, CRV-05)", 2, "proven", "none", "src/catpart/fitness/l3.py"),
    ("L3 decoded", 20, 23, "documented open (SRF-05)", 1, "open", "free", "src/catpart/fitness/l3.py"),
    ("Round-trip bytes Dev", 1496, 1751, "refused: geometry-stream", 149, "open, held", "claude-duet (#84)", RESULTS),
    ("Round-trip bytes Dev", 1496, 1751, "refused: tail-catalog", 100, "open, held", "claude-duet (#84, #1669)", RESULTS),
    ("Round-trip bytes Dev", 1496, 1751, "refused: header", 6, "open, held", "claude-duet (#84)", RESULTS),
    ("TR-1700 files above 50% faces", 0, 9, "below the threshold", 9, "open, partly explained", "claude-duet (#83)",
     "docs/evidence/2026-12-21-dyn-868-n503-exported-unmatched.md"),
)


def bucket_of(row: dict[str, str]) -> str:
    cause = row["primary_cause"]
    if "geometry-store" in cause:
        return "no geometry store"
    if cause.startswith("BRepCheck"):
        return "BRepCheck"
    return cause


def build() -> list[dict[str, str]]:
    with DYN939.open(newline="", encoding="utf-8") as fh:
        parts = list(csv.DictReader(fh))
    counts = collections.Counter(bucket_of(p) for p in parts if p["status"] != "exact_ok")
    if set(counts) != set(EXACT):
        raise SystemExit(f"unexpected exact-STEP causes: {sorted(set(counts) ^ set(EXACT))}")
    exact_ok = len(parts) - sum(counts.values())
    rows = [dict(zip(FIELDS, map(str, row))) for row in OTHER]
    for bucket, n in counts.most_common():
        state, holder, evidence = EXACT[bucket]
        values = ("Exact STEP Dev", exact_ok, len(parts), bucket, n, state, holder, evidence)
        rows.append(dict(zip(FIELDS, map(str, values))))
    sums: collections.Counter[tuple[str, int]] = collections.Counter()
    for row in rows:
        sums[row["metric"], int(row["total"]) - int(row["passing"])] += int(row["parts"])
    for (metric, gap), total in sums.items():
        # L2 Dev: the buckets are the 83 failures on ba374f64 plus the one part
        # of the published 84 that already passed there.
        if total != gap:
            raise SystemExit(f"{metric}: buckets add to {total}, gap is {gap}")
    return rows


def render_csv(rows: list[dict[str, str]]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def render_note(rows: list[dict[str, str]]) -> str:
    lines = ["| metric | published | bucket | parts | state | holder |", "|---|---|---|---:|---|---|"]
    lines += [
        f"| {r['metric']} | {r['passing']}/{r['total']} | {r['bucket']} | {r['parts']} | {r['state']} | {r['holder']} |"
        for r in rows
    ]
    text = NOTE.read_text(encoding="utf-8")
    head, rest = text.split(BEGIN)
    tail = rest.split(END)[1]
    return head + BEGIN + "\n" + "\n".join(lines) + "\n" + END + tail


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    rows = build()
    outputs = {CSV: render_csv(rows), NOTE: render_note(rows)}
    if args.check:
        stale = [p for p, t in outputs.items() if not p.is_file() or p.read_text(encoding="utf-8") != t]
        for path in stale:
            print(f"stale: {path.relative_to(ROOT)}")
        return 1 if stale else 0
    for path, text in outputs.items():
        path.write_text(text, encoding="utf-8", newline="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
