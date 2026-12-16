#!/usr/bin/env python3
"""Re-count the Dev files carrying ``01 01`` polyline lists, with the display wiring (dyn-829, N-603).

Issue #900 (parent #897).  N-603 feeds the unwrapped ``01 01`` polyline
lists (``catpart.brep.curves.scan_polyline_lists``) into
``display.scan_part`` as segments, in Python and in the Rust port: a list
record draws only where its region's pool is clean, so its references are
the pool's lexicographic ranks (F2/E2, the clean facet path's law).  This
builder measures, per Dev part, what that wiring changes:

* ``open_kind`` / ``export_class`` / ``triangles`` / ``display_points`` /
  ``display_segments`` -- the shipped export seam's decode
  (``catpart.geometry.export._export_data``, what ``build_export`` runs
  before it writes the PLY) with the
  ``probe_open_rate.py`` classifier (triangles > 0 is MESH; else a
  ``no_surface_display`` block with points or segments is DISPLAY; else
  BLANK, an ``ExportError`` keeping its class);
* ``route_polyline_segments`` -- the polyline segments the export route
  actually drew: the count in the ``no-surface-display`` warning's
  additive ``; plus N segments from M 01 01 polyline records`` sentence,
  which both twins emit exactly when a list record resolved (0 otherwise);
* ``lists_0101`` / ``list_records`` -- ``scan_polyline_lists`` over
  ``display._regions(data, ())`` (the regions the display route walks,
  the dyn-804 definition), de-duplicated by offset;
* ``clean_lists`` / ``resolved_records`` / ``polyline_segments`` /
  ``skipped_records`` -- the wiring itself (``display._polylines``) over
  the same regions, whether or not the display route runs on the file:
  the reach of the clean-pool law on the bytes.  A MESH part never reaches
  the display route, so these segments are drawn only on DISPLAY parts;
* ``mesh_edge_segments`` -- on a MESH part, how many of those segments
  join two coordinates that are an edge of the exported triangles (an
  unordered pair of vertex coordinates of one triangle): the corpus test
  of the lex-rank reading (E2 measured it on one box, 12/12 edges).

Dev only: the population is filtered to ``split=dev`` before any file is
opened (ADR-0005); no held-out file is read.  ``sha_ok`` says whether the
file read matches the manifest sha256.  Local counts never replace the
owner's fitness run (ADR-0003).

Run from the repository root::

    python scripts/triage/build_dyn829_n603_polyline_recount.py \\
        --corpus-root /path/to/corpus --workers 3
    python scripts/triage/build_dyn829_n603_polyline_recount.py --check

``--check`` is corpus-free: it checks that the per-file CSV holds the
manifest's Dev parts in order, the per-row invariants (a route segment
only on a DISPLAY row and never more than the row's display segments;
resolved and skipped records partition the list records), and rebuilds
the summary from the per-file rows.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import mmap
import re
import resource
import signal
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

MANIFEST = ROOT / "manifests/corpus-manifest.csv"
FILES_CSV = ROOT / "docs/evidence/data/dyn-829-polyline-files.csv"
SUMMARY_CSV = ROOT / "docs/evidence/data/dyn-829-polyline-summary.csv"

FILE_COLUMNS = (
    "sha256",
    "path",
    "sha_ok",
    "open_kind",
    "export_class",
    "triangles",
    "display_points",
    "display_segments",
    "route_polyline_segments",
    "lists_0101",
    "list_records",
    "clean_lists",
    "resolved_records",
    "polyline_segments",
    "skipped_records",
    "mesh_edge_segments",
)
COUNT_COLUMNS = FILE_COLUMNS[FILE_COLUMNS.index("triangles") :]
SUMMARY_COLUMNS = ("population", "metric", "value")
POPULATIONS = ("dev-all", "dev-no-mesh")
OPEN_KINDS = ("MESH", "DISPLAY", "BLANK")
#: A file "carries" the metric when the column is > 0.
CARRY = (
    ("files_0101_list", "lists_0101"),
    ("files_clean_list", "clean_lists"),
    ("files_polyline_segment", "polyline_segments"),
    ("files_route_polyline_segment", "route_polyline_segments"),
)
TOTALS = (
    "lists_0101",
    "list_records",
    "clean_lists",
    "resolved_records",
    "polyline_segments",
    "skipped_records",
    "mesh_edge_segments",
    "route_polyline_segments",
)
#: The additive warning sentence both twins append when a list resolved.
ROUTE_SENTENCE = re.compile(r"; plus (\d+) segments from \d+ 01 01 polyline records")
#: Per-worker address-space cap (the machine is shared).
ADDRESS_CAP = 8 * 1024**3


class _Timeout(Exception):
    pass


def _alarm(_signum, _frame):
    raise _Timeout


def _worker_init() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (ADDRESS_CAP, ADDRESS_CAP))
    signal.signal(signal.SIGALRM, _alarm)


def dev_parts() -> list[dict]:
    """The manifest's Dev parts, sorted by sha256 (held-out never enters)."""
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        rows = [
            r for r in csv.DictReader(fh) if r["split"] == "dev" and r["kind"] == "part"
        ]
    return sorted(rows, key=lambda r: (r["sha256"], r["path"]))


def open_kind(summary: dict) -> tuple[str, int, int, int]:
    """``probe_open_rate.classify``: (kind, triangles, points, segments)."""
    triangles = int(summary.get("triangle_count") or 0)
    block = summary.get("no_surface_display") or {}
    points = int(block.get("point_count") or 0)
    segments = int(block.get("curve_segment_count") or 0)
    if triangles > 0:
        return "MESH", triangles, points, segments
    if points > 0 or segments > 0:
        return "DISPLAY", triangles, points, segments
    return "BLANK", triangles, points, segments


def route_segments(summary: dict) -> int:
    """The route's polyline segments, from the additive warning sentence."""
    for warning in summary.get("warnings") or ():
        if warning.get("class") != "no-surface-display":
            continue
        match = ROUTE_SENTENCE.search(warning.get("detail") or "")
        if match:
            return int(match.group(1))
    return 0


def mesh_edges(vertices, triangles) -> set[frozenset]:
    """The exported mesh's edges as unordered coordinate pairs."""
    edges: set[frozenset] = set()
    for a, b, c in triangles:
        pa, pb, pc = (tuple(vertices[i]) for i in (a, b, c))
        edges.update((frozenset((pa, pb)), frozenset((pb, pc)), frozenset((pc, pa))))
    return edges


def list_census(data, edges: set[frozenset]) -> dict[str, int]:
    """The ``01 01`` census and the wiring's reach over the display regions."""
    from catpart.brep import curves
    from catpart.geometry import display

    regions = display._regions(data, ())
    lists: dict[int, tuple[object, int, int]] = {}
    for lo, hi in regions:
        for found in curves.scan_polyline_lists(data, lo, hi):
            lists.setdefault(found.offset, (found, lo, hi))
    clean: dict[tuple[int, int], bool] = {}
    clean_lists = 0
    for found, lo, hi in lists.values():
        key = (lo, hi)
        if key not in clean:
            clean[key] = display._clean_pool(data, lo, hi) is not None
        clean_lists += clean[key]
    points: list = []
    pairs: list = []
    _lists, records, segments, skipped = display._polylines(
        data, regions, curves, points, pairs
    )
    on_edge = sum(
        1 for a, b in pairs if frozenset((points[a], points[b])) in edges
    )
    return {
        "lists_0101": len(lists),
        "list_records": records,
        "clean_lists": clean_lists,
        "resolved_records": records - skipped,
        "polyline_segments": segments,
        "skipped_records": skipped,
        "mesh_edge_segments": on_edge,
    }


def measure(task: tuple[str, str, str, int]) -> dict[str, str]:
    """One file's row (runs in a worker)."""
    from catpart.geometry import ExportError
    from catpart.geometry.export import _export_data

    sha, rel, local_path, timeout_s = task
    row: dict[str, object] = {"sha256": sha, "path": rel}
    path = Path(local_path)
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    row["sha_ok"] = "yes" if digest.hexdigest() == sha else "no"
    signal.alarm(timeout_s)
    try:
        edges: set[frozenset] = set()
        with path.open("rb") as fh:
            data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            try:
                # build_export's decode (it then only writes the PLY).
                summary, vertices, triangles = _export_data(data)
            except ExportError as exc:
                row.update(open_kind="BLANK", export_class=exc.error_class)
                row.update(triangles=0, display_points=0, display_segments=0)
                row["route_polyline_segments"] = 0
            else:
                kind, tri, pts, seg = open_kind(summary)
                row.update(open_kind=kind, export_class="")
                row.update(triangles=tri, display_points=pts, display_segments=seg)
                row["route_polyline_segments"] = route_segments(summary)
                if kind == "MESH":
                    edges = mesh_edges(vertices, triangles)
            row.update(list_census(data, edges))
        finally:
            data.close()
    except _Timeout:
        row = {"sha256": sha, "path": rel, "sha_ok": row["sha_ok"], "open_kind": "timeout"}
    except MemoryError:
        row = {"sha256": sha, "path": rel, "sha_ok": row["sha_ok"], "open_kind": "memory"}
    finally:
        signal.alarm(0)
    return {c: str(row.get(c, "")) for c in FILE_COLUMNS}


def summarise(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Per population: open kinds, carrier files (split by kind), totals."""
    populations = {
        "dev-all": rows,
        "dev-no-mesh": [r for r in rows if r["open_kind"] in ("DISPLAY", "BLANK")],
    }
    out: list[dict[str, str]] = []

    def add(pop: str, metric: str, value: int) -> None:
        out.append({"population": pop, "metric": metric, "value": str(value)})

    for pop in POPULATIONS:
        members = populations[pop]
        add(pop, "files", len(members))
        kinds = Counter(r["open_kind"] for r in members)
        for kind in OPEN_KINDS:
            add(pop, f"open_{kind}", kinds[kind])
        add(pop, "open_unmeasured", sum(v for k, v in kinds.items() if k not in OPEN_KINDS))
        add(pop, "sha_mismatch", sum(1 for r in members if r["sha_ok"] != "yes"))
        measured = [r for r in members if r["open_kind"] in OPEN_KINDS]
        for metric, column in CARRY:
            carriers = [r for r in measured if int(r[column]) > 0]
            add(pop, metric, len(carriers))
            split = Counter(r["open_kind"] for r in carriers)
            for kind in OPEN_KINDS:
                add(pop, f"{metric}_{kind}", split[kind])
        for column in TOTALS:
            add(pop, f"total_{column}", sum(int(r[column]) for r in measured))
    return out


def write_csv(path: Path, columns, rows) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        return list(reader.fieldnames or []), list(reader)


def build(corpus_root: Path, workers: int, timeout_s: int) -> list[dict[str, str]]:
    parts = dev_parts()
    tasks = [
        (p["sha256"], p["path"], str(corpus_root / p["local_path"]), timeout_s)
        for p in parts
    ]
    # Largest files first, so the long exports overlap the small ones.
    order = sorted(range(len(tasks)), key=lambda i: -int(parts[i]["size_bytes"]))
    results: dict[str, dict[str, str]] = {}
    with ProcessPoolExecutor(max_workers=workers, initializer=_worker_init) as pool:
        for done, row in enumerate(
            pool.map(measure, [tasks[i] for i in order], chunksize=1), 1
        ):
            results[row["sha256"]] = row
            if done % 50 == 0 or done == len(tasks):
                print(f"{done}/{len(tasks)}", file=sys.stderr, flush=True)
    return [results[p["sha256"]] for p in parts]


def check() -> int:
    errors: list[str] = []
    header, rows = read_csv(FILES_CSV)
    if tuple(header) != FILE_COLUMNS:
        errors.append(f"{FILES_CSV.name}: header {header}")
    parts = dev_parts()
    if [r["sha256"] for r in rows] != [p["sha256"] for p in parts]:
        errors.append("file rows are not the manifest Dev parts in sha256 order")
    if [r["path"] for r in rows] != [p["path"] for p in parts]:
        errors.append("file paths differ from the manifest")
    for r in rows:
        if r["open_kind"] not in OPEN_KINDS:
            continue
        key = r["sha256"][:12]
        counts = {c: int(r[c]) for c in COUNT_COLUMNS}
        if r["open_kind"] == "MESH" and counts["triangles"] <= 0:
            errors.append(f"{key}: MESH with no triangle")
        if counts["route_polyline_segments"] and r["open_kind"] != "DISPLAY":
            errors.append(f"{key}: route polyline segments on a {r['open_kind']} row")
        if counts["route_polyline_segments"] > counts["display_segments"]:
            errors.append(f"{key}: more route polyline segments than display segments")
        if counts["resolved_records"] + counts["skipped_records"] != counts["list_records"]:
            errors.append(f"{key}: resolved + skipped != list records")
        if counts["clean_lists"] > counts["lists_0101"]:
            errors.append(f"{key}: more clean lists than lists")
        if counts["polyline_segments"] and not counts["resolved_records"]:
            errors.append(f"{key}: segments without a resolved record")
        if counts["mesh_edge_segments"] > counts["polyline_segments"]:
            errors.append(f"{key}: more mesh-edge segments than segments")
        if counts["mesh_edge_segments"] and r["open_kind"] != "MESH":
            errors.append(f"{key}: mesh-edge segments on a {r['open_kind']} row")
    s_header, s_rows = read_csv(SUMMARY_CSV)
    if tuple(s_header) != SUMMARY_COLUMNS:
        errors.append(f"{SUMMARY_CSV.name}: header {s_header}")
    if s_rows != summarise(rows):
        errors.append(f"{SUMMARY_CSV.name} differs from the rebuilt summary")
    for line in errors:
        print(f"FAIL {line}")
    if errors:
        return 1
    print(f"dyn-829 check: {len(rows)} Dev part rows and the summary are consistent")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--corpus-root", type=Path, help="the root that contains corpus/")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--timeout", type=int, default=900, help="seconds per file")
    ap.add_argument("--check", action="store_true", help="corpus-free consistency check")
    args = ap.parse_args(argv)
    if args.check:
        return check()
    if args.corpus_root is None:
        ap.error("--corpus-root is required to build")
    rows = build(args.corpus_root, args.workers, args.timeout)
    write_csv(FILES_CSV, FILE_COLUMNS, rows)
    write_csv(SUMMARY_CSV, SUMMARY_COLUMNS, summarise(rows))
    print(f"wrote {FILES_CSV.relative_to(ROOT)} and {SUMMARY_CSV.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
