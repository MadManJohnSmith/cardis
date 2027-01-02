#!/usr/bin/env python3
"""Build the dyn-998 CSV and the Result table of its note (issue #872).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* docs/evidence/data/dyn-998-seed-scan-speed.csv
* the table between the markers under Result in
  docs/evidence/2027-01-02-dyn-998-seed-scan-speed.md

Run::

    python scripts/triage/build_dyn998_seed_scan_speed.py          # write both
    python scripts/triage/build_dyn998_seed_scan_speed.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn998_seed_scan_speed.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-02-dyn-998-seed-scan-speed.md"
CSV = ROOT / "docs/evidence/data/dyn-998-seed-scan-speed.csv"
BEGIN = "<!-- dyn-998:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-998:result-table:end -->"

# TODO: the CSV columns.
TIMING = ROOT / "docs/evidence/data/dyn-998-timing.csv"
PROFILE = ROOT / "docs/evidence/data/dyn-998-profile.csv"
SYNTHETIC = ROOT / "docs/evidence/data/dyn-998-synthetic.csv"
FIELDS = ("key", "value")


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def build() -> list[dict[str, str]]:
    """Totals of the timing pairs, the profile shares and the synthetic run."""
    timing = _rows(TIMING)
    base = sum(float(r["cpu_s"]) for r in timing if r["side"] == "base")
    head = sum(float(r["cpu_s"]) for r in timing if r["side"] == "head")
    outputs = {}
    for r in timing:
        outputs.setdefault(r["sha12"], set()).add((r["step_data_sha16"], r["summary_sha16"]))
    share = {
        r["function"]: 100 * float(r["cumulative_s"]) / float(r["total_profiled_s"])
        for r in _rows(PROFILE)
    }
    synthetic = _rows(SYNTHETIC)[0]
    gain = 100 * (1 - float(synthetic["lever_s"]) / float(synthetic["base_s"]))
    counts = {
        "real_base_cpu_s": f"{base:.1f}",
        "real_lever_cpu_s": f"{head:.1f}",
        "real_parts_with_differing_output": str(sum(len(v) > 1 for v in outputs.values())),
        "share_span_seed_nearest_pct": f"{share['_span_seed_nearest']:.1f}",
        "share_descend_pct": f"{share['_descend']:.1f}",
        "synthetic_calls": synthetic["calls"],
        "synthetic_differences": synthetic["differences"],
        "synthetic_gain_pct": f"{gain:.1f}",
    }
    return [{"key": k, "value": v} for k, v in counts.items()]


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
    args = parser.parse_args(argv)
    rows = build()
    want = {CSV: render_csv(rows), NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows))}
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(f"dyn-998: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-998: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-998: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
