#!/usr/bin/env python3
"""Build the dyn-1008 CSV and the Result table of its note (issue #798).

Reads the three sweeps written by ``dyn1008_diff_memory.py`` and writes
``docs/evidence/data/dyn-1008-diff-memory.csv`` and the note's table.
``--check`` recomputes and compares, writing nothing.
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-02-dyn-1008-diff-memory.md"
DATA = ROOT / "docs/evidence/data"
CSV = DATA / "dyn-1008-diff-memory.csv"
BEGIN = "<!-- dyn-1008:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-1008:result-table:end -->"
FIELDS = ("set", "diffs", "cpu_s_base", "cpu_s_head", "peak_mb_base", "peak_mb_head",
          "mean_peak_mb_base", "mean_peak_mb_head", "outputs_differ")


def _rows(name: str, flags: str) -> list[dict[str, str]]:
    with open(DATA / f"dyn-1008-{name}.csv", newline="") as fh:
        return [r for r in csv.DictReader(fh) if r["flags"] == flags]


def build() -> list[dict[str, str]]:
    """One row per set of diffs: CPU summed, peak RSS as maximum and mean."""
    extra = "--byte-attribution --sections"
    sets = (
        ("12 largest parts, each with itself and the next", "sweep", ""),
        ("consecutive revisions", "revisions", ""),
        ("consecutive revisions, both options", "revisions", extra),
        ("largest part, both options", "flags", extra),
    )
    out = []
    for label, name, flags in sets:
        rows = _rows(name, flags)
        arms = {tree: {r["pair"]: r for r in rows if r["tree"] == tree} for tree in ("base", "head")}
        row = {"set": label, "diffs": str(len(arms["base"]))}
        for tree, runs in arms.items():
            peaks = [int(r["rss_mb"]) for r in runs.values()]
            row[f"cpu_s_{tree}"] = f"{sum(float(r['cpu_s']) for r in runs.values()):.1f}"
            row[f"peak_mb_{tree}"] = str(max(peaks))
            row[f"mean_peak_mb_{tree}"] = str(round(sum(peaks) / len(peaks)))
        row["outputs_differ"] = str(sum(
            (r["rc"], r["output_sha16"])
            != (arms["head"][pair]["rc"], arms["head"][pair]["output_sha16"])
            for pair, r in arms["base"].items()
        ))
        out.append(row)
    return out


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render_table(rows: list[dict[str, str]]) -> str:
    lines = ["| " + " | ".join(FIELDS) + " |", "|" + "---|" * len(FIELDS)]
    lines += ["| " + " | ".join(row[f] for f in FIELDS) + " |" for row in rows]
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
    args = parser.parse_args(argv)
    rows = build()
    want = {CSV: render_csv(rows), NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows))}
    if args.check:
        stale = [p.relative_to(ROOT).as_posix() for p, text in want.items()
                 if not p.is_file() or p.read_text(encoding="utf-8") != text]
        if stale:
            print(f"dyn-1008: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-1008: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-1008: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
