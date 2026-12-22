#!/usr/bin/env python3
"""Build the dyn-882 CSVs and the Result table of its note (N-429, #855).

Two inputs:

* ``docs/evidence/data/dyn-882-n429-parts.csv``: one row per Dev part, both
  arms of ``scripts/triage/probe_n429_generic_fit.py``.  ``--from-run DIR``
  writes it from the output of ``exact_step_vm_swarm.sh``;
* the committed rows are then the only input of the summary.

Outputs:

* ``docs/evidence/data/dyn-882-n429-generic-bspline-fit.csv`` (summary);
* the table between the markers under Result in
  ``docs/evidence/2026-12-22-dyn-882-n429-generic-bspline-fit.md``.

Run::

    python scripts/triage/build_dyn882_n429_generic_bspline_fit.py --from-run .runtime/n429
    python scripts/triage/build_dyn882_n429_generic_bspline_fit.py          # write both
    python scripts/triage/build_dyn882_n429_generic_bspline_fit.py --check  # recompute, compare, write nothing
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-882-n429-generic-bspline-fit.md"
CSV = ROOT / "docs/evidence/data/dyn-882-n429-generic-bspline-fit.csv"
PARTS = ROOT / "docs/evidence/data/dyn-882-n429-parts.csv"
BEGIN = "<!-- dyn-882:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-882:result-table:end -->"

FIELDS = ("key", "value")
FITS = ("revolution", "bspline")
PART_FIELDS = (
    "sha12",
    "base_status",
    "base_cause",
    "after_status",
    "after_cause",
    "change",
    *(f"{fit}_{field}" for fit in FITS for field in ("calls", "hits", "s")),
    "base_emit_s",
    "after_emit_s",
)


def _cause(row: dict) -> str:
    """The refusal class of a runner row, without its per-part detail."""
    refusal = row["refusal"] or ""
    if refusal.startswith("rule1: surface entity 'SURFACE_OF_REVOLUTION'"):
        return "rule1:revolution"
    if refusal.startswith("rule1: B_SPLINE_SURFACE_WITH_KNOTS face"):
        return "rule1:bspline"
    return refusal.split(":", 1)[0]


def _change(base: tuple[str, str], after: tuple[str, str]) -> str:
    if base == after:
        return "same"
    if after[0] == "exact_ok":
        return "gained"
    return "lost" if base[0] == "exact_ok" else "changed"


def parts_from_run(run: Path) -> list[dict[str, str]]:
    """One row per part of the two arms, in the order of the base arm."""

    def arm(name: str) -> dict[str, dict]:
        lines = (run / name / "dev-parts.jsonl").read_text(encoding="utf-8").splitlines()
        return {row["part_id"]: row for row in map(json.loads, lines)}

    stats: dict[str, dict] = {}
    for path in sorted((run / "stats").glob("*.jsonl")):
        for row in map(json.loads, path.read_text(encoding="utf-8").splitlines()):
            stats[row["path"]] = row
    base, after = arm("base"), arm("after")
    if base.keys() != after.keys():
        raise SystemExit("dyn-882: the two arms do not have the same parts")
    rows = []
    for part, b in base.items():
        a = after[part]
        found = [row for path, row in stats.items() if path.endswith("/" + b["rel_path"])]
        if len(found) != 1:
            raise SystemExit(f"dyn-882: {len(found)} counter rows for {part[:12]}")
        fits: dict[str, str] = {}
        for fit in FITS:
            fits[f"{fit}_calls"] = str(found[0][f"{fit}_calls"])
            fits[f"{fit}_hits"] = str(found[0][f"{fit}_hits"])
            fits[f"{fit}_s"] = f"{found[0][f'{fit}_seconds']:.3f}"
        rows.append(
            {
                "sha12": part[:12],
                "base_status": b["status"],
                "base_cause": _cause(b),
                "after_status": a["status"],
                "after_cause": _cause(a),
                "change": _change((b["status"], _cause(b)), (a["status"], _cause(a))),
                **fits,
                "base_emit_s": f"{(b['emit_ms'] or 0) / 1000:.3f}",
                "after_emit_s": f"{(a['emit_ms'] or 0) / 1000:.3f}",
            }
        )
    return rows


def write_parts(rows: list[dict[str, str]]) -> None:
    with open(PARTS, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=PART_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def build() -> list[dict[str, str]]:
    """The summary rows, computed from the committed parts CSV only."""
    with open(PARTS, encoding="utf-8", newline="") as handle:
        parts = list(csv.DictReader(handle))
    hit = {fit: [p for p in parts if int(p[f"{fit}_hits"])] for fit in FITS}
    either = [p for p in parts if any(int(p[f"{fit}_hits"]) for fit in FITS)]
    no_timeout = [p for p in parts if "timeout" not in (p["base_cause"], p["after_cause"])]

    def exact(rows: list[dict[str, str]], arm: str) -> int:
        return sum(p[f"{arm}_status"] == "exact_ok" for p in rows)

    def cause(name: str, arm: str) -> int:
        return sum(p[f"{arm}_cause"] == name for p in parts)

    def seconds(rows: list[dict[str, str]], field: str) -> str:
        return f"{sum(float(p[field]) for p in rows):.0f}"

    out: list[tuple[str, object]] = [
        ("Dev parts", len(parts)),
        ("parts with a surface of revolution fit, base", len(hit["revolution"])),
        ("parts with a generic B-spline fit, base", len(hit["bspline"])),
        ("parts with either fit, base", len(either)),
        ("exact_ok among them, base", exact(either, "base")),
        ("exact_ok among them, after", exact(either, "after")),
        ("exact_ok, base", exact(parts, "base")),
        ("exact_ok, after", exact(parts, "after")),
    ]
    out += [(f"parts {kind}", sum(p["change"] == kind for p in parts)) for kind in ("gained", "lost", "changed")]
    for name in ("rule1:revolution", "rule1:bspline", "unfitted-faces", "edge-spline-exceeded", "timeout"):
        out += [(f"{name}, {arm}", cause(name, arm)) for arm in ("base", "after")]
    out += [(f"seconds in the {fit} fit, base", seconds(parts, f"{fit}_s")) for fit in FITS]
    out += [(f"emit seconds, {arm}", seconds(parts, f"{arm}_emit_s")) for arm in ("base", "after")]
    out += [("parts without a timeout in either arm", len(no_timeout))]
    out += [(f"their emit seconds, {arm}", seconds(no_timeout, f"{arm}_emit_s")) for arm in ("base", "after")]
    return [{"key": key, "value": str(value)} for key, value in out]


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render_table(rows: list[dict[str, str]]) -> str:
    def cell(value: object) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(FIELDS) + " |", "|" + "---|" * len(FIELDS)]
    lines += ["| " + " | ".join(cell(row[f]) for f in FIELDS) + " |" for row in rows]
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    """The note with the text between BEGIN and END replaced by the table."""
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    parser.add_argument("--from-run", type=Path, metavar="DIR", help="write the parts CSV first")
    args = parser.parse_args(argv)
    if args.from_run:
        write_parts(parts_from_run(args.from_run))
    rows = build()
    want = {CSV: render_csv(rows), NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows))}
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(f"dyn-882: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-882: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-882: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
