#!/usr/bin/env python3
"""Build the dyn-969 CSV and the Result table of its note (issue #798).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* docs/evidence/data/dyn-969-rust-export-memory.csv
* the table between the markers under Result in
  docs/evidence/2027-01-01-dyn-969-rust-export-memory.md

Run::

    python scripts/triage/build_dyn969_rust_export_memory.py          # write both
    python scripts/triage/build_dyn969_rust_export_memory.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn969_rust_export_memory.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-969-rust-export-memory.md"
CSV = ROOT / "docs/evidence/data/dyn-969-rust-export-memory.csv"
BEGIN = "<!-- dyn-969:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-969:result-table:end -->"

RUNS = ROOT / "docs/evidence/data/dyn-969-runs.csv"
FIELDS = (
    "group",
    "parts",
    "size_bytes",
    "native_bytes",
    "wasm_bytes",
    "python_bytes",
    "native_over_size",
    "max_native_seconds",
)


def build() -> list[dict[str, str]]:
    """One row per part run on all three builds, largest file first, then all native runs."""
    with RUNS.open(newline="") as handle:
        runs = list(csv.DictReader(handle))
    peaks: dict[str, dict[str, str]] = {}
    for run in runs:
        peaks.setdefault(run["sha12"], {"size": run["size_bytes"]})[run["build"]] = run[
            "peak_bytes"
        ]
    seconds = {r["sha12"]: r["seconds"] for r in runs if r["build"] == "native"}
    rows = [
        {
            "group": sha,
            "parts": "1",
            "size_bytes": got["size"],
            "native_bytes": got["native"],
            "wasm_bytes": got["wasm"],
            "python_bytes": got["python"],
            "native_over_size": f"{int(got['native']) / int(got['size']):.2f}",
            "max_native_seconds": seconds[sha],
        }
        for sha, got in sorted(peaks.items(), key=lambda item: -int(item[1]["size"]))
        if "wasm" in got
    ]
    native = [r for r in runs if r["build"] == "native"]
    top = max(native, key=lambda r: int(r["peak_bytes"]))
    rows.append(
        {
            "group": "all native runs",
            "parts": str(len(native)),
            "size_bytes": str(sum(int(r["size_bytes"]) for r in native)),
            "native_bytes": top["peak_bytes"],
            "wasm_bytes": "",
            "python_bytes": "",
            "native_over_size": "",
            "max_native_seconds": max((r["seconds"] for r in native), key=float),
        }
    )
    return rows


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
            print(
                f"dyn-969: FAIL, out of date (rerun without --check): {', '.join(stale)}",
                file=sys.stderr,
            )
            return 1
        print(f"dyn-969: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(
        f"dyn-969: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
