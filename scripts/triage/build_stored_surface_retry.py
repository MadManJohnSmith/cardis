#!/usr/bin/env python3
"""Build the CSV and the Result table of dyn-900 (#1202).

``--measure CORPUS_ROOT SHA12 ...`` emits Dev parts of the manifest and
replaces their rows in ``docs/evidence/data/dyn-900-stored-surface-retry.csv``.
It needs no OCCT: ``emitted`` means that the writer reached its end, not that
the part is exact.  ``--ab FILE`` copies the verdict of the official runner
into those rows, from a CSV of ``ab_run.py --level exact``.

Run::

    python scripts/triage/build_stored_surface_retry.py --measure ROOT SHA12 [SHA12 ...]
    python scripts/triage/build_stored_surface_retry.py --ab docs/evidence/data/ab-X-Y-L.csv
    python scripts/triage/build_stored_surface_retry.py          # the table of the note
    python scripts/triage/build_stored_surface_retry.py --check  # compare, write nothing
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import signal
import sys
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-900-stored-surface-retry.md"
CSV = ROOT / "docs/evidence/data/dyn-900-stored-surface-retry.csv"
BEGIN = "<!-- dyn-900:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-900:result-table:end -->"
FIELDS = (
    "sha12",
    "before",
    "after",
    "stored_faces",
    "worst_mm",
    "planar_caps",
    "exact_before",
    "exact_after",
)
#: The limit of the official runner (``--part-timeout-s``).
PART_LIMIT_S = 300
#: The default ``tol_mm`` of ``emit_exact_step``.
TOL_MM = 1e-3


def _cause(refusal: str | None) -> str:
    return "emitted" if refusal is None else refusal.split(":", 1)[0]


def _residuals(path: Path) -> list[float]:
    """The largest distance to its stored surface, for each face that has one."""
    from catpart.brep.stored_surfaces import match_stored_surface, read_stored_surfaces
    from catpart.geometry.export import export_mesh_with_faces

    data = path.read_bytes()
    _summary, vertices, _triangles, groups = export_mesh_with_faces(data)
    stored = read_stored_surfaces(data)
    found = (match_stored_surface(vertices, g, stored, tol_mm=TOL_MM) for g in groups)
    return [surface.max_mm for surface in found if surface is not None]


def _measure_part(job: tuple[str, Path]) -> dict[str, str]:
    for folder in (ROOT / "src", ROOT / "scripts" / "triage"):
        sys.path.insert(0, str(folder))
    from exact_step_emitter import emit_exact_step

    def stop(*_args: object) -> None:
        raise TimeoutError

    sha12, path = job
    row = dict.fromkeys(FIELDS, "") | {"sha12": sha12}
    signal.signal(signal.SIGALRM, stop)
    signal.alarm(PART_LIMIT_S)
    try:
        export = emit_exact_step(path)[0]
    except TimeoutError:
        return row | {"before": "timeout", "after": "timeout"}
    finally:
        signal.alarm(0)
    meta = export.metadata
    row["before"] = _cause(meta.get("first_refusal", export.refusal))
    row["after"] = _cause(export.refusal)
    if "first_refusal" in meta:
        residuals = _residuals(path)
        row["stored_faces"] = str(len(residuals))
        row["worst_mm"] = f"{max(residuals):.1e}"
        row["planar_caps"] = str(meta.get("shell_closure_planar_caps", 0))
    return row


def measure(corpus: Path, parts: list[str]) -> None:
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        paths = {
            row["sha256"][:12]: corpus / row["local_path"]
            for row in csv.DictReader(fh)
            if row["split"] == "dev"
        }
    rows = {row["sha12"]: row for row in _read()} if CSV.exists() else {}
    jobs = [(sha12, paths[sha12]) for sha12 in parts]
    with Pool() as pool:
        for row in pool.imap_unordered(_measure_part, jobs):
            print(*(row[name] or "-" for name in FIELDS), flush=True)
            rows[row["sha12"]] = row
            # After each part, so that a run that stops keeps what it has.
            text = render_csv([rows[key] for key in sorted(rows)])
            CSV.write_text(text, encoding="utf-8")


def add_ab(path: Path) -> None:
    with path.open(newline="", encoding="utf-8") as fh:
        verdicts = {
            row["sha256"][:12]: (row["base_status"], row["head_status"])
            for row in csv.DictReader(fh)
            if row["level"] == "exact"
        }
    rows = _read()
    for row in rows:
        if row["sha12"] in verdicts:
            row["exact_before"], row["exact_after"] = verdicts[row["sha12"]]
    CSV.write_text(render_csv(rows), encoding="utf-8")


def _read() -> list[dict[str, str]]:
    with CSV.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
    if tuple(reader.fieldnames or ()) != FIELDS:
        raise SystemExit(f"dyn-900: {CSV.name} has other columns")
    return rows


def build() -> list[tuple[str, str]]:
    """The lines of the table, one per count."""
    rows = _read()
    lines = [("parts", len(rows))]
    starts = collections.Counter(row["before"] for row in rows)
    for start in sorted(starts):
        lines.append((f"before: {start}", starts[start]))
        ends = collections.Counter(row["after"] for row in rows if row["before"] == start)
        lines += [(f"before: {start}, after: {end}", ends[end]) for end in sorted(ends)]
    second = [row for row in rows if row["stored_faces"]]
    lines += [
        ("parts that the second try emits", len(second)),
        ("faces of those parts on a stored surface", sum(int(r["stored_faces"]) for r in second)),
        (
            "largest distance from one of them to its surface (mm)",
            max((r["worst_mm"] for r in second), key=float, default="-"),
        ),
        ("parts of the second try with planar caps", sum(r["planar_caps"] != "0" for r in second)),
    ]
    judged = [row for row in rows if row["exact_after"]]
    if judged:
        gained = [r for r in judged if r["exact_before"] != r["exact_after"] == "exact_ok"]
        lost = [r for r in judged if r["exact_after"] != r["exact_before"] == "exact_ok"]
        lines += [
            ("parts with an official verdict", len(judged)),
            ("exact parts gained", len(gained)),
            ("exact parts lost", len(lost)),
        ]
    return [(name, str(value)) for name, value in lines]


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def splice(note: str, lines: list[tuple[str, str]]) -> str:
    """The note with the text between BEGIN and END replaced by the table."""
    table = "\n".join(["| key | value |", "|---|---:|", *(f"| {k} | {v} |" for k, v in lines)])
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--measure", nargs="+", metavar=("ROOT", "SHA12"), help="emit the parts")
    parser.add_argument("--ab", type=Path, metavar="FILE", help="add the official verdicts")
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.measure:
        measure(Path(args.measure[0]), args.measure[1:])
    if args.ab:
        add_ab(args.ab)
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note, build())
    if args.check:
        if note != want:
            print("dyn-900: FAIL, the table of the note is out of date", file=sys.stderr)
            return 1
        print("dyn-900: ok")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-900: wrote the table of {NOTE.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
