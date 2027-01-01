#!/usr/bin/env python3
"""dyn-954: what is left of #60 item 2 on today's frame.

Re-measures the 101 Dev parts that had no mesh in dyn-804 with today's export
and display census, and asks of every decoded ``33 37`` circle on a part that
still has no mesh whether any displayed point lies on it (distance ``r`` from
the centre within 1e-3 mm): the one thing on such a part that could check a
plane for it.

    python scripts/triage/build_dyn954_issue60_display_close.py --corpus-root <dir containing corpus/>
    python scripts/triage/build_dyn954_issue60_display_close.py --check
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "triage"))
BEFORE = ROOT / "docs/evidence/data/dyn-804-display-files.csv"
OUT = ROOT / "docs/evidence/data/dyn-954-issue60-display.csv"
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-954-issue60-display-close.md"
COLUMNS = (
    "sha256", "present", "open_kind", "triangles", "display_points",
    "display_segments", "circles_decoded", "circles_with_a_point_on_them",
    "rec_3332", "line_segments", "conics_decoded", "lists_0101",
)


def no_mesh_before() -> list[str]:
    with BEFORE.open(newline="", encoding="utf-8") as fh:
        return sorted(r["sha256"] for r in csv.DictReader(fh) if r["open_kind"] != "MESH")


def circles_on_points(data) -> int:
    """Decoded ``33 37`` circles with at least one displayed point on them."""
    from catpart.brep import curves
    from catpart.geometry import ExportError, display

    xyz = list(display.scan_part(data, ()).points)
    if xyz and not isinstance(xyz[0], (tuple, list)):
        xyz = [tuple(xyz[i : i + 3]) for i in range(0, len(xyz), 3)]
    records = {}
    for lo, hi in display._regions(data, ()):
        for record in curves.iter_curve_records(data, lo, hi):
            records.setdefault(record.offset, record)
    hit = 0
    for record in records.values():
        if record.family != curves.FAMILY_CIRCLE:
            continue
        try:
            circle = curves.decode_circle(record)
        except ExportError:
            continue
        radius = abs(circle.radius)
        hit += any(abs(math.dist(p, circle.center) - radius) <= 1e-3 for p in xyz)
    return hit


def measure(corpus_root: Path) -> list[dict[str, str]]:
    import build_dyn804_n630_display_recount as dyn804

    parts = {p["sha256"]: p for p in dyn804.dev_parts()}
    rows = []
    for sha in no_mesh_before():
        part = parts[sha]
        path = corpus_root / part["local_path"]
        row = dict.fromkeys(COLUMNS, "")
        row.update(sha256=sha, present="no")
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == sha:
            got = dyn804.measure((sha, part["path"], str(path), 1800))
            row.update({c: got[c] for c in COLUMNS if c in got}, present="yes")
            if got["open_kind"] == "DISPLAY" and int(got["circles_decoded"] or 0):
                row["circles_with_a_point_on_them"] = str(circles_on_points(path.read_bytes()))
        rows.append(row)
    return rows


def table(rows: list[dict[str, str]]) -> str:
    have = [r for r in rows if r["present"] == "yes"]
    left = [r for r in have if r["open_kind"] != "MESH"]

    def count(key: str, pop=left) -> str:
        files = [r for r in pop if int(r[key] or 0) > 0]
        return f"{len(files)} [{sum(int(r[key]) for r in files)}]"

    lines = [
        "| Count | Value |",
        "| --- | ---: |",
        f"| No-mesh Dev parts in dyn-804 | {len(rows)} |",
        f"| of them on disk with the manifest's sha256 | {len(have)} |",
        f"| meshed today | {len(have) - len(left)} |",
        f"| still without a mesh | {len(left)} |",
        f"| of those, DISPLAY / BLANK | {sum(r['open_kind'] == 'DISPLAY' for r in left)} / {sum(r['open_kind'] == 'BLANK' for r in left)} |",
        f"| files [records] with a `33 37` circle | {count('circles_decoded')} |",
        f"| files [circles] with a displayed point on the circle | {count('circles_with_a_point_on_them')} |",
        f"| files [records] with a `33 32` line | {count('rec_3332')} |",
        f"| files [segments] already drawn from `33 32` | {count('line_segments')} |",
        f"| files [records] with a `33 38` conic | {count('conics_decoded')} |",
        f"| files [lists] with a `01 01` polyline list | {count('lists_0101')} |",
    ]
    return "\n".join(lines) + "\n"


def render(rows) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def check() -> int:
    with OUT.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if [r["sha256"] for r in rows] != no_mesh_before():
        print("dyn-954: rows are not dyn-804's no-mesh parts", file=sys.stderr)
        return 1
    if table(rows) not in NOTE.read_text(encoding="utf-8"):
        print("dyn-954: the note's table differs from the CSV", file=sys.stderr)
        return 1
    print("dyn-954: ok")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--check", action="store_true", help="corpus-free")
    args = parser.parse_args()
    if args.check:
        return check()
    if args.corpus_root is None:
        parser.error("--corpus-root is required unless --check is set")
    rows = measure(args.corpus_root)
    OUT.write_text(render(rows), encoding="utf-8")
    print(table(rows), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
