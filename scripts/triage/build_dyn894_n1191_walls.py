#!/usr/bin/env python3
"""Build the dyn-894 CSVs and the Result tables of its note (N-421, #1191).

Committed inputs, which ``--from-run DIR`` writes from the raw runs:

* ``docs/evidence/data/dyn-894-n1191-parts.csv``: one row per part of the three
  samples, with ``exact_step_corpus_run.py`` before and after the change;
* ``docs/evidence/data/dyn-894-n1191-faces.csv``: one row per face of the solid
  that ``main`` leaves without a surface, in the 66 parts of #1191
  (``diag_unfitted_faces_dyn127.py``).

``DIR`` holds ``before_*.jsonl`` and ``after_*.jsonl`` (the runner) and
``diag_main.jsonl`` (the face census).

Outputs: ``docs/evidence/data/dyn-894-n1191-causes.csv`` (one row per part of
#1191 with its cause), ``docs/evidence/data/dyn-894-n1191-walls.csv`` and the
two tables of the note.

Run::

    python scripts/triage/build_dyn894_n1191_walls.py --from-run DIR
    python scripts/triage/build_dyn894_n1191_walls.py          # write the outputs
    python scripts/triage/build_dyn894_n1191_walls.py --check  # compare, write nothing
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-894-n1191-walls.md"
DATA = ROOT / "docs/evidence/data"
SUMMARY = DATA / "dyn-894-n1191-walls.csv"
CAUSES = DATA / "dyn-894-n1191-causes.csv"
PARTS = DATA / "dyn-894-n1191-parts.csv"
FACES = DATA / "dyn-894-n1191-faces.csv"
SAMPLES = (
    "dyn126-regression-200",
    "edge-spline-exceeded",
    "three-faces-or-fewer",
    "other-unfitted-faces",
    "touched-exact-parts",
)
PART_FIELDS = (
    "sha12",
    "sample",
    "file",
    "before_status",
    "before_cause",
    "after_status",
    "after_cause",
    "change",
)
FACE_FIELDS = (
    "sha12",
    "face_id",
    "triangles",
    "vertices",
    "diagonal_mm",
    "best_family",
    "best_max_mm",
    "stored_bspline_max_mm",
)
CAUSE_FIELDS = (
    "sha12",
    "file",
    "faces",
    "best_max_mm",
    "stored_bspline_max_mm",
    "after_status",
    "after_cause",
    "cause",
)
#: The gate of the fit, only to name a cause.  Nothing here changes it.
TOL_MM = 1e-3


def _read(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _text(fields: tuple[str, ...], rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _arm(run: Path, arm: str) -> dict[str, tuple[str, str]]:
    out = {}
    for path in sorted(run.glob(f"{arm}_*.jsonl")):
        for row in map(json.loads, path.read_text(encoding="utf-8").splitlines()):
            cause = (row["refusal"] or "").split(":", 1)[0]
            out[row["part_id"][:12]] = (row["status"], cause)
    return out


def _change(before: tuple[str, str], after: tuple[str, str]) -> str:
    if before == after:
        return "same"
    if after[0] == "exact_ok":
        return "gained"
    return "lost" if before[0] == "exact_ok" else "changed"


def _number(value: float | None) -> str:
    return "" if value is None else f"{value:.6g}"


def from_run(run: Path) -> None:
    """``DIR/samples.csv`` has the columns ``sha12``, ``sample`` and ``file``."""
    before, after = _arm(run, "before"), _arm(run, "after")
    parts = []
    for row in _read(run / "samples.csv"):
        sha = row["sha12"]
        if sha in before and sha in after:
            values = (*before[sha], *after[sha], _change(before[sha], after[sha]))
        elif sha in before or sha in after:
            raise SystemExit(f"dyn-894: {sha} is in one arm only")
        else:
            values = ("not-here", "", "not-here", "", "")
        parts.append(dict(zip(PART_FIELDS, (sha, row["sample"], row["file"], *values))))
    faces = []
    text = (run / "diag_main.jsonl").read_text(encoding="utf-8")
    for part in map(json.loads, text.splitlines()):
        for group in part["groups"]:
            if not group["in_solid"]:
                continue
            values = (
                part["part_id"][:12],
                group["face_id"],
                group["n_triangles"],
                group["n_points"],
                _number(group["bbox_diag_mm"]),
                group["best_family"],
                _number(group["best_max_mm"]),
                _number(group["ext_bspline_max_mm"]),
            )
            faces.append(dict(zip(FACE_FIELDS, map(str, values))))
    PARTS.write_text(_text(PART_FIELDS, parts), encoding="utf-8")
    FACES.write_text(_text(FACE_FIELDS, faces), encoding="utf-8")


def _cause(part: dict[str, str], faces: list[dict[str, str]]) -> str:
    if part["after_status"] == "not-here":
        return "not measured"
    if part["after_status"] == "exact_ok":
        return "solved: walls"
    if part["after_cause"] != "unfitted-faces":
        return "every face has a surface now"
    worst = max((float(f["best_max_mm"] or "inf") for f in faces), default=None)
    if worst is None:
        return "not in the face census"
    if worst <= 5 * TOL_MM:
        return "near miss"
    if max(int(f["triangles"]) for f in faces) <= 14:
        return "few vertices"
    if any(float(f["stored_bspline_max_mm"] or "inf") <= 10 * TOL_MM for f in faces):
        return "a stored B-spline is close"
    if max(int(f["triangles"]) for f in faces) >= 1000:
        return "large swept or freeform face"
    return "freeform face"


def causes() -> list[dict[str, str]]:
    faces = _read(FACES)
    out = []
    for part in _read(PARTS):
        if part["sample"] != SAMPLES[2]:
            continue
        own = [f for f in faces if f["sha12"] == part["sha12"]]
        best = [float(f["best_max_mm"]) for f in own if f["best_max_mm"]]
        stored = [
            float(f["stored_bspline_max_mm"]) for f in own if f["stored_bspline_max_mm"]
        ]
        out.append(
            {
                "sha12": part["sha12"],
                "file": part["file"],
                "faces": str(len(own)) if own else "",
                "best_max_mm": _number(max(best))
                if len(best) == len(own) and own
                else "",
                "stored_bspline_max_mm": _number(min(stored)) if stored else "",
                "after_status": part["after_status"],
                "after_cause": part["after_cause"],
                "cause": _cause(part, own),
            }
        )
    return out


def build() -> list[dict[str, str]]:
    parts = _read(PARTS)
    out: list[tuple[str, object]] = []
    for sample in SAMPLES:
        rows = [p for p in parts if p["sample"] == sample]
        here = [p for p in rows if p["after_status"] != "not-here"]
        out += [
            (f"parts, {sample}", len(rows)),
            (f"measured, {sample}", len(here)),
            (
                f"exact_ok before, {sample}",
                sum(p["before_status"] == "exact_ok" for p in here),
            ),
            (
                f"exact_ok after, {sample}",
                sum(p["after_status"] == "exact_ok" for p in here),
            ),
            (f"lost, {sample}", sum(p["change"] == "lost" for p in here)),
        ]
    stopped = [
        p for p in parts if p["after_cause"] == "rule3" and p["before_cause"] != "rule3"
    ]
    out.append(("every edge closes now, and rule 3 refuses", len(stopped)))
    return [{"key": key, "value": str(value)} for key, value in out]


def _splice(note: str, name: str, header: tuple[str, str], rows) -> str:
    begin = f"<!-- dyn-894:{name}:begin (written by the builder from the CSVs; do not edit) -->"
    end = f"<!-- dyn-894:{name}:end -->"
    table = "\n".join(
        [
            f"| {header[0]} | {header[1]} |",
            "|---|---|",
            *(f"| {a} | {b} |" for a, b in rows),
        ]
    )
    head, sep, rest = note.partition(begin + "\n")
    _, sep2, tail = rest.partition(end)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: {name} markers not found")
    return f"{head}{begin}\n{table}\n{end}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    parser.add_argument(
        "--from-run", type=Path, metavar="DIR", help="write the input CSVs first"
    )
    args = parser.parse_args(argv)
    if args.from_run:
        from_run(args.from_run)
    rows, by_part = build(), causes()
    counts = sorted(
        Counter(r["cause"] for r in by_part).items(), key=lambda c: (-c[1], c[0])
    )
    note = NOTE.read_text(encoding="utf-8")
    note = _splice(
        note, "result-table", ("key", "value"), [(r["key"], r["value"]) for r in rows]
    )
    note = _splice(note, "cause-table", ("cause", "parts"), counts)
    want = {
        SUMMARY: _text(("key", "value"), rows),
        CAUSES: _text(CAUSE_FIELDS, by_part),
        NOTE: note,
    }
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(
                f"dyn-894: FAIL, out of date (rerun without --check): {', '.join(stale)}",
                file=sys.stderr,
            )
            return 1
        print(f"dyn-894: ok, {len(rows)} row(s), {len(by_part)} part(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-894: wrote the CSVs and the tables, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
