#!/usr/bin/env python3
"""Build the dyn-844 empty-pool table (issue #844, N-416).

The frame is the 29 rows of the dyn-126 cohort whose rescue received no
triangles (``rescue_triangle_count == 0`` and ``rescue_vertex_count == 0`` in
``docs/evidence/data/dyn-126-sample-parts.csv``).  They are the
``no-closed-shell`` parts of ``X/ncs/dyn126-empty-pool`` that mean the
exporter gave the exact emitter an empty mesh.

``--scan --corpus-root DIR`` re-measures all 29 Dev parts under the current
tree: it calls the L2 exporter (``export_mesh_with_faces``) and the
production exact emitter (``scripts/triage/exact_step_emitter.py``) and
writes the committed CSV.  The ``--check`` path reads committed CSVs only:
it checks the frame against the manifest, dyn-126 and dyn-129 and rebuilds
the note's table.

Run::

    PYTHONPATH=scripts/triage python scripts/triage/build_dyn844_n416_empty_pool.py \\
        --scan --corpus-root /path/to/corpus/root
    python scripts/triage/build_dyn844_n416_empty_pool.py --check
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2026-12-17-dyn-844-n416-empty-pool.md"
CSV_PATH = DATA / "dyn-844-n416-empty-pool.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
SAMPLE = DATA / "dyn-126-sample-parts.csv"
CENSUS = DATA / "dyn-129-census.csv"
BEGIN = "<!-- dyn-844:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-844:result-table:end -->"

FIELDS = (
    "sha256",
    "path",
    "l2_status",
    "failed_check",
    "disposition",
    "dyn126_rescue_vertices",
    "dyn126_rescue_triangles",
    "current_export_vertices",
    "current_export_triangles",
    "current_export_groups",
    "current_warning_classes",
    "exact_emitter_refusal",
    "exact_emitter_vertices",
    "exact_emitter_triangles",
)


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def frame_rows() -> list[dict[str, str]]:
    """The 29 empty-pool rows, in sha256 order (committed CSVs only)."""
    sample = [
        row
        for row in _read(SAMPLE)
        if row["population"] == "cohort_no_closed_shell"
        and row["rescue_triangle_count"] == "0"
        and row["rescue_vertex_count"] == "0"
    ]
    sample.sort(key=lambda row: row["sha256"])
    census = {row["sha256"]: row for row in _read(CENSUS)}
    manifest = {row["sha256"]: row for row in _read(MANIFEST)}
    out = []
    for row in sample:
        sha = row["sha256"]
        if census[sha]["l2_status"] != "fail" or census[sha]["failed_check"] != "empty-mesh":
            raise SystemExit(f"dyn-844: {sha[:12]} is not an empty-mesh L2 failure in dyn-129")
        out.append(
            {
                "sha256": sha,
                "path": manifest[sha]["path"],
                "l2_status": census[sha]["l2_status"],
                "failed_check": census[sha]["failed_check"],
                "disposition": census[sha]["disposition"],
                "dyn126_rescue_vertices": row["rescue_vertex_count"],
                "dyn126_rescue_triangles": row["rescue_triangle_count"],
            }
        )
    return out


def scan(corpus_root: Path) -> None:
    from catpart.geometry.export import export_mesh_with_faces
    from exact_step_emitter import emit_exact_step

    manifest = {row["sha256"]: row for row in _read(MANIFEST)}
    rows = []
    for frame in frame_rows():
        sha = frame["sha256"]
        meta = manifest[sha]
        path = corpus_root / meta["local_path"]
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise SystemExit(f"dyn-844: {sha[:12]} does not match the manifest sha256")
        summary, vertices, triangles, groups = export_mesh_with_faces(data)
        export, exact_vertices, exact_triangles = emit_exact_step(path)
        rows.append(
            {
                **frame,
                "current_export_vertices": str(len(vertices)),
                "current_export_triangles": str(len(triangles)),
                "current_export_groups": str(len(groups)),
                "current_warning_classes": ";".join(
                    warning["class"] for warning in summary["warnings"]
                ),
                "exact_emitter_refusal": export.refusal or "",
                "exact_emitter_vertices": str(len(exact_vertices)),
                "exact_emitter_triangles": str(len(exact_triangles)),
            }
        )
    _write_csv(rows)


def check_rows(rows: list[dict[str, str]]) -> list[str]:
    problems = []
    frame = frame_rows()
    if len(rows) != 29:
        problems.append(f"row count {len(rows)} != 29")
    if [(r["sha256"], r["path"], r["disposition"]) for r in rows] != [
        (r["sha256"], r["path"], r["disposition"]) for r in frame
    ]:
        problems.append("rows are not the dyn-126 empty-pool frame in sha256 order")
    for row in rows:
        if (
            row["l2_status"] != "fail"
            or row["failed_check"] != "empty-mesh"
            or row["dyn126_rescue_vertices"] != "0"
            or row["dyn126_rescue_triangles"] != "0"
        ):
            problems.append(f"{row['sha256'][:12]}: frame cells moved")
        if (
            row["current_export_vertices"] != "0"
            or row["current_export_triangles"] != "0"
            or row["current_export_groups"] != "0"
            or row["current_warning_classes"] != "no-surface-display"
        ):
            problems.append(f"{row['sha256'][:12]}: current export is no longer empty")
        if (
            row["exact_emitter_refusal"] != "no-closed-shell"
            or row["exact_emitter_vertices"] != "0"
            or row["exact_emitter_triangles"] != "0"
        ):
            problems.append(f"{row['sha256'][:12]}: exact emitter no longer sees an empty mesh")
    return problems


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _table(rows: list[dict[str, str]]) -> str:
    def cell(value: object) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(FIELDS) + " |", "|" + "---|" * len(FIELDS)]
    lines += ["| " + " | ".join(cell(row[field]) for field in FIELDS) + " |" for row in rows]
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"dyn-844: result-table markers not found in {NOTE.relative_to(ROOT)}")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def _write_csv(rows: list[dict[str, str]]) -> None:
    CSV_PATH.write_text(render_csv(rows), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="validate committed rows, write nothing")
    parser.add_argument("--scan", action="store_true", help="re-measure the 29 parts (needs --corpus-root)")
    parser.add_argument("--corpus-root", type=Path)
    args = parser.parse_args(argv)
    if args.scan:
        if args.corpus_root is None:
            parser.error("--scan needs --corpus-root")
        sys.path.insert(0, str(ROOT / "scripts/triage"))
        scan(args.corpus_root)
    rows = _read(CSV_PATH)
    problems = check_rows(rows)
    note = NOTE.read_text(encoding="utf-8")
    want_note = splice(note, _table(rows))
    if args.check:
        if note != want_note:
            problems.append("note table is out of date")
        for problem in problems:
            print(f"dyn-844: FAIL {problem}", file=sys.stderr)
        if problems:
            return 1
        counts = Counter(row["disposition"] for row in rows)
        print(f"dyn-844: ok, {len(rows)} empty-pool parts, {len(counts)} dispositions")
        return 0
    NOTE.write_text(want_note, encoding="utf-8")
    for problem in problems:
        print(f"dyn-844: WARN {problem}", file=sys.stderr)
    print(f"dyn-844: wrote the note table from {len(rows)} rows")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
