#!/usr/bin/env python3
"""dyn-917 (#50): open rate and coverage of each family that failed L2 in #50.

#50 closes again on "a measured open rate and coverage per family".  For every
Dev part this script records what ``build_export`` gives today:

* the open kind of ``probe_open_rate.py``: ``mesh`` (triangles), ``display``
  (no triangle, but points or curve segments) or ``blank`` (neither);
* the L2 verdict of the fitness gate (``runner._score_export``);
* the reference-free coverage of #78 (``catpart.fitness.coverage``).

The family of a part is its #50 class at the Phase-4 close, from the committed
censuses that ``build_dyn810_p50_negative_map.py`` reads.  ``passed`` is every
part that already passed L2 there.  The documented negatives come from the CSV
of dyn-810.

Dev only (ADR-0005): every manifest row is filtered to ``split == dev`` before a
path is built.

Run::

    python scripts/triage/build_dyn917_open_rate_by_family.py --measure --corpus-root DIR
    python scripts/triage/build_dyn917_open_rate_by_family.py           # the note's tables
    python scripts/triage/build_dyn917_open_rate_by_family.py --check   # corpus-free

``--measure`` skips the rows that the CSV already has as measured, unless
``--all`` is given, so a second machine can add the parts that the first lacks.
"""

from __future__ import annotations

import argparse
import csv
import io
import statistics
import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).resolve().parent)]

import build_dyn810_p50_negative_map as p50  # noqa: E402

DATA = ROOT / "docs/evidence/data"
CSV = DATA / "dyn-917-open-rate-by-family.csv"
NOTE = ROOT / "docs/evidence/2026-12-23-dyn-917-open-rate-by-family.md"
BEGIN = "<!-- dyn-917:tables:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-917:tables:end -->"

FIELDS = (
    "sha12", "path", "family", "documented_negative", "open_kind", "l2", "l2_class",
    "triangles", "points", "segments", "area_density", "used_vertex_fraction",
)
PASSED = "passed"
FAMILIES = (*[c for c in p50.CLASSES if c != "new-since-50"], PASSED)
NOT_MEASURED = "not-measured"


def open_kind(triangles: int, points: int, segments: int) -> str:
    if triangles > 0:
        return "mesh"
    return "display" if points > 0 or segments > 0 else "blank"


def measure(job: tuple[str, str]) -> dict[str, str]:
    """The measured columns of one part, through the shipped export seam."""
    sha, path = job
    from catpart.fitness import runner
    from catpart.fitness.coverage import measure_ply
    from catpart.geometry.errors import ExportError
    from catpart.geometry.export import build_export

    row = dict.fromkeys(FIELDS[4:], "")
    with tempfile.TemporaryDirectory(prefix="dyn917-") as scratch:
        ply = Path(scratch) / "part.ply"
        try:
            summary = build_export(Path(path), ply)
        except ExportError as exc:
            return row | {
                "sha256": sha, "open_kind": "blank", "l2": "fail", "l2_class": exc.error_class,
                "triangles": "0", "points": "0", "segments": "0",
            }
        l2 = runner._score_export(summary)
        block = summary.get("no_surface_display") or {}
        triangles = summary["triangle_count"]
        points = block.get("point_count") or 0
        segments = block.get("curve_segment_count") or 0
        row |= {
            "sha256": sha,
            "open_kind": open_kind(triangles, points, segments),
            "l2": l2["status"],
            "l2_class": l2["failed_check"] or "",
            "triangles": str(triangles),
            "points": str(points),
            "segments": str(segments),
        }
        coverage = measure_ply(ply) if triangles else None
    if coverage:
        for key in ("area_density", "used_vertex_fraction"):
            value = coverage[key]
            row[key] = "" if value is None else f"{value:.6f}"
    return row


def frame() -> list[dict[str, str]]:
    """The 1,381 Dev parts with their family, before any measurement."""
    phase4 = p50._by_sha(p50.PHASE4)
    membership = p50._by_sha(p50.MEMBERSHIP)
    negative = {
        r["sha256"]: r["documented_negative"]
        for r in p50._read(p50.CSV)
        if r["documented_negative"] != "open"
    }
    rows = []
    for m in p50._read(p50.MANIFEST):
        if m["split"] != "dev" or m["kind"] != "part":
            continue
        sha = m["sha256"]
        family, _l2 = p50.p50_class(phase4.get(sha), membership.get(sha))
        rows.append({
            "sha256": sha,
            "local_path": m["local_path"],
            "sha12": sha[:12],
            "path": f"{m['repo']}/{m['path']}",
            "family": PASSED if family == "new-since-50" else family,
            "documented_negative": negative.get(sha, ""),
        })
    return sorted(rows, key=lambda r: r["sha256"])


def run(corpus_root: Path, workers: int, everything: bool) -> list[dict[str, str]]:
    old = {} if everything or not CSV.is_file() else {
        r["sha12"]: r for r in read_csv() if r["open_kind"] != NOT_MEASURED
    }
    rows = frame()
    jobs = [
        (r["sha256"], str(corpus_root / r["local_path"]))
        for r in rows
        if r["sha12"] not in old and (corpus_root / r["local_path"]).is_file()
    ]
    with ProcessPoolExecutor(workers) as pool:
        new = {r.pop("sha256"): r for r in pool.map(measure, jobs, chunksize=1)}
    empty = dict.fromkeys(FIELDS[4:], "") | {"open_kind": NOT_MEASURED}
    return [
        {k: (r | (new.get(r["sha256"]) or old.get(r["sha12"]) or empty))[k] for k in FIELDS}
        for r in rows
    ]


def read_csv() -> list[dict[str, str]]:
    return p50._read(CSV)


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _median(rows: list[dict[str, str]], key: str) -> str:
    values = [float(r[key]) for r in rows if r[key]]
    return f"{statistics.median(values):.3f}" if values else "-"


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.2f}%" if whole else "-"


def render_tables(rows: list[dict[str, str]]) -> str:
    lines = [
        "| Family of #50 | Parts | Measured | Mesh | Display | Blank | Open rate | Pass L2 "
        "| Median area density | Median used vertices |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in (*FAMILIES, "all"):
        mine = [r for r in rows if name in (r["family"], "all")]
        seen = [r for r in mine if r["open_kind"] != NOT_MEASURED]
        kinds = Counter(r["open_kind"] for r in seen)
        meshes = [r for r in seen if r["open_kind"] == "mesh"]
        label = "**all**" if name == "all" else name
        lines.append(
            f"| {label} | {len(mine):,} | {len(seen):,} | {kinds['mesh']:,} | "
            f"{kinds['display']:,} | {kinds['blank']:,} | "
            f"{_pct(kinds['mesh'] + kinds['display'], len(seen))} | "
            f"{sum(r['l2'] == 'pass' for r in seen):,} | {_median(meshes, 'area_density')} | "
            f"{_median(meshes, 'used_vertex_fraction')} |"
        )
    fails = [r for r in rows if r["l2"] == "fail"]
    pairs = Counter(
        (r["family"], r["l2_class"], r["documented_negative"] or "open", r["open_kind"])
        for r in fails
    )
    lines += [
        "",
        f"The {len(fails)} measured parts that fail L2:",
        "",
        "| Family of #50 | L2 class | dyn-810 | Opens as | Parts |",
        "|---|---|---|---|---:|",
    ]
    order = {c: i for i, c in enumerate(FAMILIES)}
    lines += [
        f"| {f} | `{c}` | {n} | {k} | {count} |"
        for (f, c, n, k), count in sorted(pairs.items(), key=lambda kv: (order[kv[0][0]], kv[0]))
    ]
    return "\n".join(lines)


def splice(note: str, tables: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _old, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.name}: table markers not found")
    return f"{head}{BEGIN}\n{tables}\n{END}{tail}"


def check() -> int:
    rows = read_csv()
    problems = []
    want = [(r["sha12"], r["path"], r["family"], r["documented_negative"]) for r in frame()]
    if [(r["sha12"], r["path"], r["family"], r["documented_negative"]) for r in rows] != want:
        problems.append("the CSV's parts or families are not the committed censuses' ones")
    for r in rows:
        if r["open_kind"] == NOT_MEASURED:
            continue
        if open_kind(int(r["triangles"]), int(r["points"]), int(r["segments"])) != r["open_kind"]:
            problems.append(f"{r['sha12']}: open kind {r['open_kind']} against its counts")
        if r["l2"] == "pass" and r["open_kind"] != "mesh":
            problems.append(f"{r['sha12']}: passes L2 with no mesh")
    note = NOTE.read_text(encoding="utf-8")
    if splice(note, render_tables(rows)) != note:
        problems.append("the note's tables are not what the CSV gives")
    for problem in problems:
        print(f"dyn-917: {problem}", file=sys.stderr)
    print("dyn-917: FAIL" if problems else f"dyn-917: OK ({len(rows)} rows)")
    return 1 if problems else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--measure", action="store_true")
    ap.add_argument("--corpus-root", type=Path)
    ap.add_argument("--all", action="store_true", help="measure again the rows that the CSV has")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    if args.check:
        return check()
    if args.measure:
        if args.corpus_root is None:
            ap.error("--measure needs --corpus-root")
        CSV.write_text(
            render_csv(run(args.corpus_root, args.workers, args.all)), encoding="utf-8"
        )
    tables = render_tables(read_csv())
    if NOTE.is_file():
        NOTE.write_text(splice(NOTE.read_text(encoding="utf-8"), tables), encoding="utf-8")
    print(tables)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
