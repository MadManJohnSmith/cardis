#!/usr/bin/env python3
"""Build the dyn-972 CSV and the Result table of its note.

For the Dev parts that the exact-STEP runner at ``d52fdc4eb`` refused as
``empty-mesh-no-surface``, ``open-sheet-not-solid`` or with no geometry store:
does the file store a solid, and which committed evidence says so?  The run
rows need the corpus (``--measure`` reads the JSONL of the runner); the verdicts
and the table come from committed CSVs alone.

Run::

    python scripts/triage/build_dyn972_refused_census.py --measure \
        --base-jsonl <d52fdc4eb>/*.jsonl --head-jsonl <head>/*.jsonl
    python scripts/triage/build_dyn972_refused_census.py          # write both
    python scripts/triage/build_dyn972_refused_census.py --check  # compare, write nothing
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-972-refused-census.md"
RUN = DATA / "dyn-972-refused-census-run.csv"
CSV = DATA / "dyn-972-refused-census.csv"
BEGIN = "<!-- dyn-972:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-972:result-table:end -->"

RUN_FIELDS = ("sha12", "cohort", "status", "refusal")
FIELDS = ("sha12", "cohort", "verdict", "source")
COHORTS = (
    "empty-mesh-no-surface",
    "open-sheet-not-solid",
    "empty-geometry-store",
    "missing-geometry-store",
)
#: Parts that store a solid and are still refused, and why.
OPEN = {
    "8497f19a04c4": "dyn-949",
    "f3bf7fb88aa3": "dyn-941",
}


def _rows(name: str, key: str) -> dict[str, dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return {row[key][:12]: row for row in csv.DictReader(handle)}


def verdict(
    row: dict[str, str],
    lumps: dict[str, dict[str, str]],
    faces: dict[str, dict[str, str]],
    stores: dict[str, dict[str, str]],
) -> tuple[str, str]:
    """``(verdict, source)`` of one part; ``unproven`` when no evidence covers it."""
    sha = row["sha12"]
    if row["status"] == "exact_ok":
        return "exact-ok-now", "dyn-972-run"
    if sha in OPEN:
        return "open-stores-a-solid", OPEN[sha]
    if sha in faces:
        found = faces[sha]["verdict"]
        if found == "not a CATIA file":
            return "not-a-catia-file", "dyn-948"
        if found != "model solid":
            return "no-solid-stored", "dyn-948"
    if sha in lumps:
        part = lumps[sha]
        if part["store"] != "none" and part["lumps"] == "0":
            return "no-solid-stored", "dyn-941"
    if sha in stores and stores[sha]["catia_binary"] == "0":
        return "not-a-catia-file", "dyn-942"
    return "unproven", ""


def build() -> list[dict[str, str]]:
    lumps = _rows("dyn-941-no-closed-shell-census-parts.csv", "sha12")
    faces = _rows("dyn-948-l2-no-face-census.csv", "sha12")
    stores = _rows("dyn-942-no-mesh-census.csv", "sha256")
    out = []
    for row in _rows(RUN.name, "sha12").values():
        found, source = verdict(row, lumps, faces, stores)
        out.append(
            {
                "sha12": row["sha12"],
                "cohort": row["cohort"],
                "verdict": found,
                "source": source,
            }
        )
    return sorted(out, key=lambda r: r["sha12"])


def _read_jsonl(paths: list[Path]) -> dict[str, dict]:
    found = {}
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            found[row["part_id"]] = row
    return found


def measure(base: list[Path], head: list[Path]) -> None:
    after = _read_jsonl(head)
    with RUN.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=RUN_FIELDS, lineterminator="\n")
        writer.writeheader()
        for sha, row in sorted(_read_jsonl(base).items()):
            refusal = str(row.get("refusal"))
            cohort = next((c for c in COHORTS if c in refusal), None)
            if cohort is None or row["status"] != "emitter_refused":
                continue
            now = after[sha]
            writer.writerow(
                {
                    "sha12": sha[:12],
                    "cohort": cohort,
                    "status": now["status"],
                    # The class only; the long text of an export error is dropped.
                    "refusal": (now.get("refusal") or "").split(": the ")[0],
                }
            )


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render_table(rows: list[dict[str, str]]) -> str:
    count = collections.Counter((r["cohort"], r["verdict"], r["source"]) for r in rows)
    lines = ["| cohort | verdict | proof | parts |", "|---|---|---|---:|"]
    lines += [f"| {c} | {v} | {s} | {n} |" for (c, v, s), n in sorted(count.items())]
    lines.append(f"| **all** | | | {len(rows)} |")
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    parser.add_argument(
        "--measure", action="store_true", help="rewrite the run CSV first"
    )
    parser.add_argument("--base-jsonl", type=Path, nargs="+")
    parser.add_argument("--head-jsonl", type=Path, nargs="+")
    args = parser.parse_args(argv)
    if args.measure:
        if args.check or not (args.base_jsonl and args.head_jsonl):
            parser.error(
                "--measure needs --base-jsonl and --head-jsonl, and no --check"
            )
        measure(args.base_jsonl, args.head_jsonl)
    rows = build()
    unproven = [r["sha12"] for r in rows if r["verdict"] == "unproven"]
    if unproven:
        print(f"dyn-972: FAIL, no evidence for: {', '.join(unproven)}", file=sys.stderr)
        return 1
    want = {
        CSV: render_csv(rows),
        NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows)),
    }
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(f"dyn-972: FAIL, out of date: {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-972: ok, {len(rows)} part(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(
        f"dyn-972: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} part(s)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
