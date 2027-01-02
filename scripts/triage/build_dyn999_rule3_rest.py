#!/usr/bin/env python3
"""Build the dyn-999 CSV and the Result table of its note (issue #871).

    python scripts/triage/build_dyn999_rule3_rest.py          # write both
    python scripts/triage/build_dyn999_rule3_rest.py --check  # compare only
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "docs/evidence/data/dyn-999-rule3-rest-runs.csv"
NOTE = ROOT / "docs/evidence/2027-01-02-dyn-999-rule3-rest.md"
CSV = ROOT / "docs/evidence/data/dyn-999-rule3-rest-classes.csv"
BEGIN = "<!-- dyn-999:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-999:result-table:end -->"
FIELDS = ("sha12", "class", "boundary_edges", "rel_to_closed_mesh", "rel_to_full_mesh",
          "volume_tol_rel", "bad_vertices", "bad_within_rounding", "max_dist_mm")


def rel(a: float, b: float) -> float:
    return abs(a - b) / abs(b)


def classify(r: dict[str, str]) -> str:
    step, closed = float(r["step_volume"]), float(r["closed_mesh_volume"])
    fails_volume = rel(step, closed) > float(r["volume_tol_rel"])
    if r["group"] == "open":
        assert int(r["boundary_edges"]) > 0 and fails_volume, r["sha12"]
        assert float(r["max_dist_mm"]) <= 1e-3, r["sha12"]
        return "mesh-has-holes"
    if r["group"] == "closed":
        assert r["bad_vertices"] == "1" and r["bad_within_rounding"] == "0", r["sha12"]
        return "stored-node-off-surface"
    assert r["bad_vertices"] == r["bad_within_rounding"], r["sha12"]
    return "float32-far-and-volume" if fails_volume else "float32-far"


def rows() -> list[dict[str, str]]:
    out = []
    for r in csv.DictReader(RUNS.open()):
        step = float(r["step_volume"])
        out.append({
            "sha12": r["sha12"],
            "class": classify(r),
            "boundary_edges": r["boundary_edges"],
            "rel_to_closed_mesh": f"{rel(step, float(r['closed_mesh_volume'])):.3g}",
            "rel_to_full_mesh": f"{rel(step, float(r['full_mesh_volume'])):.3g}",
            "volume_tol_rel": f"{float(r['volume_tol_rel']):.3g}",
            "bad_vertices": r["bad_vertices"],
            "bad_within_rounding": r["bad_within_rounding"],
            "max_dist_mm": f"{float(r['max_dist_mm']):.4g}" if r["max_dist_mm"] else "",
        })
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    data = rows()
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(data)
    table = ["| " + " | ".join(FIELDS) + " |", "|" + "---|" * len(FIELDS)]
    table += ["| " + " | ".join(r[f] for f in FIELDS) + " |" for r in data]
    head, rest = NOTE.read_text().split(BEGIN)
    tail = rest.split(END)[1]
    note = head + BEGIN + "\n" + "\n".join(table) + "\n" + END + tail
    wanted = {CSV: buffer.getvalue(), NOTE: note}
    if args.check:
        stale = [p.name for p, text in wanted.items() if not p.is_file() or p.read_text() != text]
        if stale:
            print(f"dyn-999: FAIL, out of date: {', '.join(stale)}", file=sys.stderr)
            return 1
    else:
        for path, text in wanted.items():
            path.write_text(text)
    print(f"dyn-999: ok, {len(data)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
