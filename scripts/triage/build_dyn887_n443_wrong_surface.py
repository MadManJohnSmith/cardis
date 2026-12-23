#!/usr/bin/env python3
"""Build the dyn-887 CSVs and the Result table of its note (N-443, #860).

Committed inputs, which ``--from-run DIR`` writes from the raw runs:

* ``docs/evidence/data/dyn-887-n443-parts.csv``: one row per part of the two
  samples, with ``exact_step_corpus_run.py`` before and after the change;
* ``docs/evidence/data/dyn-887-n443-refused-edges.csv``: one row per edge that
  the exporter refused before the change (``n443_refused_edges.py``);
* ``docs/evidence/data/dyn-887-n443-whole-faces.csv``: one row per part and
  entity that the whole-face attempt gave after the change, compared with the
  surfaces stored in the file (``n443_whole_faces_in_file.py``).

``DIR`` holds ``beforeN`` and ``afterN`` for each N of :data:`SAMPLES` (runner
JSONL files), and ``edges`` and ``whole`` (one JSON file per part).

Outputs: ``docs/evidence/data/dyn-887-n443-wrong-surface.csv`` and the table
between the markers under Result in the note.

Run::

    python scripts/triage/build_dyn887_n443_wrong_surface.py --from-run DIR
    python scripts/triage/build_dyn887_n443_wrong_surface.py          # write both outputs
    python scripts/triage/build_dyn887_n443_wrong_surface.py --check  # compare, write nothing
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from n443_refused_edges import FIELDS as EDGE_FIELDS  # noqa: E402
from n443_whole_faces_in_file import FIELDS as WHOLE_FIELDS  # noqa: E402

NOTE = ROOT / "docs/evidence/2026-12-22-dyn-887-n443-wrong-surface.md"
DATA = ROOT / "docs/evidence/data"
CSV = DATA / "dyn-887-n443-wrong-surface.csv"
PARTS = DATA / "dyn-887-n443-parts.csv"
EDGES = DATA / "dyn-887-n443-refused-edges.csv"
WHOLE = DATA / "dyn-887-n443-whole-faces.csv"
BEGIN = "<!-- dyn-887:result-table:begin (written by the builder from the CSVs; do not edit) -->"
END = "<!-- dyn-887:result-table:end -->"
SAMPLES = {
    "94": "edge-spline-exceeded",
    "20": "unfitted-faces, wrong split",
    "200": "dyn126-regression-200",
    "739": "exact in dyn-890",
}
#: The run before the change for the last sample: the official one.
OFFICIAL = DATA / "dyn890-dev-parts.csv"
PART_FIELDS = ("sha12", "sample", "before_status", "before_cause", "after_status", "after_cause", "change")
#: The rule-3 vertex budget (ADR-0006), only to count edges in the table.
BUDGET_MM = 1e-3


def _read(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _text(fields: tuple[str, ...], rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _arm(directory: Path) -> dict[str, tuple[str, str]]:
    out = {}
    for path in sorted(directory.glob("p*.jsonl")):
        for row in map(json.loads, path.read_text(encoding="utf-8").splitlines()):
            cause = (row["refusal"] or "").split(":", 1)[0]
            out[row["part_id"][:12]] = (row["status"], cause)
    return out


def _official() -> dict[str, tuple[str, str]]:
    return {r["sha256"][:12]: ("exact_ok", "") for r in _read(OFFICIAL) if r["status"] == "exact_ok"}


def _change(before: tuple[str, str], after: tuple[str, str]) -> str:
    if before == after:
        return "same"
    if after[0] == "exact_ok":
        return "gained"
    return "lost" if before[0] == "exact_ok" else "changed"


def from_run(run: Path) -> None:
    parts = []
    for size, sample in SAMPLES.items():
        after = _arm(run / f"after{size}")
        before = _official() if size == "739" else _arm(run / f"before{size}")
        if before.keys() != after.keys():
            raise SystemExit(f"dyn-887: the two arms of {sample} do not have the same parts")
        for sha in sorted(before):
            if after[sha][1] == "export-failed":
                continue  # the public file changed, so this machine does not have the part
            values = (sha, sample, *before[sha], *after[sha], _change(before[sha], after[sha]))
            parts.append(dict(zip(PART_FIELDS, values)))

    def listed(name: str) -> list[dict[str, str]]:
        paths = sorted((run / name).glob("*.json"))
        return [row for path in paths for row in json.loads(path.read_text(encoding="utf-8"))]

    PARTS.write_text(_text(PART_FIELDS, parts), encoding="utf-8")
    EDGES.write_text(_text(EDGE_FIELDS, listed("edges")), encoding="utf-8")
    WHOLE.write_text(_text(WHOLE_FIELDS, listed("whole")), encoding="utf-8")


def build() -> list[dict[str, str]]:
    parts, edges = _read(PARTS), _read(EDGES)
    out: list[tuple[str, object]] = []
    for sample in SAMPLES.values():
        rows = [p for p in parts if p["sample"] == sample]
        out += [
            (f"parts, {sample}", len(rows)),
            (f"exact_ok before, {sample}", sum(p["before_status"] == "exact_ok" for p in rows)),
            (f"exact_ok after, {sample}", sum(p["after_status"] == "exact_ok" for p in rows)),
            (f"lost, {sample}", sum(p["change"] == "lost" for p in rows)),
        ]
    left = [p for p in parts if p["sample"] == SAMPLES["94"] and p["after_status"] != "exact_ok"]
    causes = sorted({p["after_cause"] for p in left})
    out += [(f"after, {cause}", sum(p["after_cause"] == cause for p in left)) for cause in causes]

    def within(edge: dict[str, str], field: str) -> bool:
        return bool(edge[field]) and float(edge[field]) <= BUDGET_MM

    apart = [e for e in edges if not within(e, "curve_to_surfaces_mm")]
    out += [
        ("refused edges before", len(edges)),
        ("parts with a refused edge", len({e["sha12"] for e in edges})),
        ("with the whole mesh chain on both surfaces", sum(within(e, "chain_to_surfaces_mm") for e in edges)),
        ("with a curve through that chain on both surfaces", len(edges) - len(apart)),
        ("without one, and with two vertices only", sum(e["chain_points"] == "2" for e in apart)),
    ]
    stored = [w for w in _read(WHOLE) if w["stored_records"] != "0"]
    for entity in sorted({w["entity"] for w in stored}):
        rows = [w for w in stored if w["entity"] == entity]
        out += [
            (f"whole faces read as {entity}, where the file stores them", sum(int(w["whole_faces"]) for w in rows)),
            (f"of those, in the file, {entity}", sum(int(w["in_file"]) for w in rows)),
        ]
    return [{"key": key, "value": str(value)} for key, value in out]


def splice(note: str, rows: list[dict[str, str]]) -> str:
    """The note with the text between BEGIN and END replaced by the table."""
    table = "\n".join(["| key | value |", "|---|---|", *(f"| {r['key']} | {r['value']} |" for r in rows)])
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    parser.add_argument("--from-run", type=Path, metavar="DIR", help="write the input CSVs first")
    args = parser.parse_args(argv)
    if args.from_run:
        from_run(args.from_run)
    rows = build()
    want = {
        CSV: _text(("key", "value"), rows),
        NOTE: splice(NOTE.read_text(encoding="utf-8"), rows),
    }
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(f"dyn-887: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-887: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-887: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
