#!/usr/bin/env python3
"""Re-measure #60's display-route counts on today's Dev frame (dyn-804, N-630).

Issue #910 (parent #60).  #60's table (2026-11-20, 279 no-mesh files over
1,442 parts, Dev and held-out mixed) counted, per file: whether the B-rep
store is locatable, and which files carry decodable ``33 37`` circles,
``33 32`` lines, ``01 01`` polyline lists and ``33 38`` conics.  The probe
that produced it was never committed, so this builder restates every count
as an explicit, shipped-code definition and measures it again on two
populations:

* the 101 L2 Dev failures of the dyn-129 census
  (``docs/evidence/data/dyn-129-census.csv``, ``l2_status=fail``);
* all Dev parts (manifest ``split=dev``, ``kind=part``: 1,381 rows), with
  the like-for-like subset of today's no-mesh Dev parts.

Per file (one row of ``dyn-804-display-files.csv``):

* ``open_kind`` -- ``MESH`` / ``DISPLAY`` / ``BLANK`` from the shipped
  export seam (:func:`catpart.geometry.export.build_export`), with the
  ``probe_open_rate.py`` classifier: triangles > 0 is MESH, else a
  ``no_surface_display`` block with points or segments is DISPLAY, else
  BLANK (an ``ExportError`` is BLANK and its class is kept);
* ``store_located`` -- the container-probing law of
  ``display._located_store_regions`` finds at least one store body;
* the curve census over ``display._regions(data, ())`` -- the regions the
  display route walks (located store bodies + the ``CATPrtCont`` regions):
  ``33 32`` records and how many give a display segment (``display._line``:
  both G2 laws, model-scale endpoints, non-zero length); ``33 37`` records,
  how many decode (``curves.decode_circle``) and how many have the 18-B
  payload; ``33 38`` records and how many decode; ``33 33`` and ``33 36``
  record counts;
* ``01 01`` polyline lists (``curves.scan_polyline_lists`` over the same
  regions) and how many of them hold a strip record (``n > 2`` references,
  the CRV-07 strip reading).

Dev only: the population is filtered to ``split=dev`` before any file is
opened (ADR-0005); no held-out file is read.  The local corpus may differ
from the manifest's bytes; ``sha_ok`` says whether the file read matches
the manifest sha256.  Local counts never replace the owner's fitness run
(ADR-0003).

Run from the repository root::

    python scripts/triage/build_dyn804_n630_display_recount.py \\
        --corpus-root /path/to/corpus --workers 2
    python scripts/triage/build_dyn804_n630_display_recount.py --check

``--check`` is corpus-free: it re-derives the summary from the per-file
CSV, checks the frame (the 1,381 manifest Dev parts, the 101 dyn-129 rows,
the pinned report's L2 class) and compares with the committed summary.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import mmap
import resource
import signal
import sys
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CENSUS = ROOT / "docs/evidence/data/dyn-129-census.csv"
REPORT = ROOT / "fitness/reports/20261212T020324Z-9a461f.json"
FILES_CSV = ROOT / "docs/evidence/data/dyn-804-display-files.csv"
SUMMARY_CSV = ROOT / "docs/evidence/data/dyn-804-display-summary.csv"

FILE_COLUMNS = (
    "sha256",
    "path",
    "dyn129",
    "report_l2",
    "sha_ok",
    "open_kind",
    "export_class",
    "triangles",
    "display_points",
    "display_segments",
    "store_located",
    "rec_3332",
    "line_segments",
    "rec_3337",
    "circles_decoded",
    "circles_18b",
    "rec_3338",
    "conics_decoded",
    "rec_3333",
    "rec_3336",
    "lists_0101",
    "strip_lists_0101",
)
SUMMARY_COLUMNS = ("population", "metric", "value")
POPULATIONS = ("dyn129-l2-fail", "dev-no-mesh", "dev-all")
OPEN_KINDS = ("MESH", "DISPLAY", "BLANK")
#: Per-file count columns: a file "carries" the family when its count > 0.
CARRY = (
    ("store_located", "store_located"),
    ("files_3332_any", "rec_3332"),
    ("files_3332_segment", "line_segments"),
    ("files_3337_any", "rec_3337"),
    ("files_3337_decoded", "circles_decoded"),
    ("files_3338_any", "rec_3338"),
    ("files_3338_decoded", "conics_decoded"),
    ("files_0101_list", "lists_0101"),
    ("files_0101_strip", "strip_lists_0101"),
)
#: Record totals summed over the population.
TOTALS = (
    "rec_3332",
    "line_segments",
    "rec_3337",
    "circles_decoded",
    "circles_18b",
    "rec_3338",
    "conics_decoded",
    "lists_0101",
    "strip_lists_0101",
)
#: Per-worker address-space cap (the machine is shared).
ADDRESS_CAP = 8 * 1024**3


class _Timeout(Exception):
    pass


def _alarm(_signum, _frame):
    raise _Timeout


def _worker_init() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (ADDRESS_CAP, ADDRESS_CAP))
    signal.signal(signal.SIGALRM, _alarm)


def report_class(entry: dict | None) -> str:
    """The pinned report's L2 class: pass, the error class, or the failed check."""
    if entry is None:
        return "not-in-report"
    l2 = entry.get("l2")
    if not l2:
        return "no-l2"
    if l2.get("status") == "pass":
        return "pass"
    return l2.get("error_class") or l2.get("failed_check") or "unknown"


def dev_parts() -> list[dict]:
    """The manifest's Dev parts, sorted by sha256 (held-out never enters)."""
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        rows = [
            r for r in csv.DictReader(fh) if r["split"] == "dev" and r["kind"] == "part"
        ]
    return sorted(rows, key=lambda r: (r["sha256"], r["path"]))


def dyn129_fail_shas() -> set[str]:
    with CENSUS.open(newline="", encoding="utf-8") as fh:
        return {r["sha256"] for r in csv.DictReader(fh) if r["l2_status"] == "fail"}


def report_classes() -> dict[str, str]:
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    return {
        e["sha256"]: report_class(e) for e in report["files"] if e.get("split") == "dev"
    }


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


def curve_census(data) -> dict[str, int]:
    """The display-region curve census of one file (see the module doc)."""
    from catpart.brep import curves
    from catpart.geometry import ExportError, display

    out = dict.fromkeys(FILE_COLUMNS[FILE_COLUMNS.index("rec_3332") :], 0)
    out["store_located"] = 1 if display._located_store_regions(data) else 0
    regions = display._regions(data, ())
    records: dict[int, object] = {}
    for lo, hi in regions:
        for record in curves.iter_curve_records(data, lo, hi):
            records.setdefault(record.offset, record)
    for offset in sorted(records):
        record = records[offset]
        family = record.family
        if family == curves.FAMILY_LINE:
            out["rec_3332"] += 1
            if display._line(record, curves, data, []) is not None:
                out["line_segments"] += 1
        elif family == curves.FAMILY_CIRCLE:
            out["rec_3337"] += 1
            out["circles_18b"] += record.length == 18
            try:
                curves.decode_circle(record)
            except ExportError:
                continue
            out["circles_decoded"] += 1
        elif family == curves.FAMILY_CONIC:
            out["rec_3338"] += 1
            try:
                curves.decode_conic(record)
            except ExportError:
                continue
            out["conics_decoded"] += 1
        elif family == curves.FAMILY_MIDRING:
            out["rec_3333"] += 1
        else:
            out["rec_3336"] += 1
    lists: dict[int, object] = {}
    for lo, hi in regions:
        for poly in curves.scan_polyline_lists(data, lo, hi):
            lists.setdefault(poly.offset, poly)
    out["lists_0101"] = len(lists)
    out["strip_lists_0101"] = sum(
        1 for poly in lists.values() if any(n > 2 for n, _refs in poly.records)
    )
    return out


def measure(task: tuple[str, str, str, int]) -> dict[str, str]:
    """One file's row (runs in a worker)."""
    from catpart.geometry import ExportError
    from catpart.geometry.export import build_export

    sha, rel, local_path, timeout_s = task
    row = {"sha256": sha, "path": rel}
    path = Path(local_path)
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    row["sha_ok"] = "yes" if digest.hexdigest() == sha else "no"
    signal.alarm(timeout_s)
    try:
        with tempfile.TemporaryDirectory(prefix="dyn804-") as tmp:
            try:
                summary = build_export(path, Path(tmp) / "part.ply")
            except ExportError as exc:
                row.update(open_kind="BLANK", export_class=exc.error_class)
                row.update(triangles=0, display_points=0, display_segments=0)
            else:
                kind, tri, pts, seg = open_kind(summary)
                row.update(open_kind=kind, export_class="")
                row.update(triangles=tri, display_points=pts, display_segments=seg)
        with path.open("rb") as fh:
            data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            row.update(curve_census(data))
        finally:
            data.close()
    except _Timeout:
        row = {
            "sha256": sha,
            "path": rel,
            "sha_ok": row["sha_ok"],
            "open_kind": "timeout",
        }
    except MemoryError:
        row = {
            "sha256": sha,
            "path": rel,
            "sha_ok": row["sha_ok"],
            "open_kind": "memory",
        }
    finally:
        signal.alarm(0)
    return {
        c: str(row.get(c, "")) for c in FILE_COLUMNS if c not in ("dyn129", "report_l2")
    }


def summarise(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """The summary table: per population, open kinds, carriers and totals."""
    populations = {
        "dyn129-l2-fail": [r for r in rows if r["dyn129"] == "yes"],
        "dev-no-mesh": [r for r in rows if r["open_kind"] in ("DISPLAY", "BLANK")],
        "dev-all": rows,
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
        add(
            pop,
            "open_unmeasured",
            sum(v for k, v in kinds.items() if k not in OPEN_KINDS),
        )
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
    fails = dyn129_fail_shas()
    classes = report_classes()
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
    rows = []
    for part in parts:
        row = results[part["sha256"]]
        row["dyn129"] = "yes" if part["sha256"] in fails else "no"
        row["report_l2"] = classes.get(part["sha256"], "not-in-report")
        rows.append({c: row.get(c, "") for c in FILE_COLUMNS})
    return rows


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
    fails = dyn129_fail_shas()
    flagged = {r["sha256"] for r in rows if r["dyn129"] == "yes"}
    if flagged != fails or len(fails) != 101:
        errors.append(
            f"dyn129 flags: {len(flagged)} rows vs {len(fails)} census failures"
        )
    classes = report_classes()
    bad = [
        r["sha256"][:12]
        for r in rows
        if r["report_l2"] != classes.get(r["sha256"], "not-in-report")
    ]
    if bad:
        errors.append(
            f"report_l2 differs from the pinned report on {len(bad)} rows: {bad[:5]}"
        )
    for r in rows:
        if r["open_kind"] not in OPEN_KINDS:
            continue
        if r["open_kind"] == "MESH" and int(r["triangles"]) <= 0:
            errors.append(f"{r['sha256'][:12]}: MESH with no triangle")
        for small, big in (
            ("line_segments", "rec_3332"),
            ("circles_decoded", "rec_3337"),
            ("circles_18b", "rec_3337"),
            ("conics_decoded", "rec_3338"),
            ("strip_lists_0101", "lists_0101"),
        ):
            if int(r[small]) > int(r[big]):
                errors.append(f"{r['sha256'][:12]}: {small} > {big}")
    summary_header, summary = read_csv(SUMMARY_CSV)
    if tuple(summary_header) != SUMMARY_COLUMNS:
        errors.append(f"{SUMMARY_CSV.name}: header {summary_header}")
    expected = summarise(rows)
    if summary != expected:
        diff = [
            (e["population"], e["metric"], e["value"], s.get("value"))
            for e, s in zip(expected, summary + [{}] * len(expected))
            if e != s
        ]
        errors.append(f"summary differs from the per-file CSV: {diff[:5]}")
    for error in errors:
        print(f"FAIL: {error}")
    if errors:
        return 1
    print(f"ok: {len(rows)} file rows, {len(summary)} summary rows")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--timeout-s", type=int, default=1800)
    parser.add_argument(
        "--check", action="store_true", help="corpus-free consistency check"
    )
    args = parser.parse_args()
    if args.check:
        return check()
    if args.corpus_root is None:
        parser.error("--corpus-root is required unless --check is set")
    rows = build(args.corpus_root, args.workers, args.timeout_s)
    write_csv(FILES_CSV, FILE_COLUMNS, rows)
    write_csv(SUMMARY_CSV, SUMMARY_COLUMNS, summarise(rows))
    print(f"wrote {FILES_CSV.relative_to(ROOT)} ({len(rows)} rows)")
    print(f"wrote {SUMMARY_CSV.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
