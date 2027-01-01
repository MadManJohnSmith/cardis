#!/usr/bin/env python3
"""Build the dyn-981 CSV and the Result table of its note (issue #798).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* docs/evidence/data/dyn-981-dup-pin-oracle-dev.csv
* the table between the markers under Result in
  docs/evidence/2027-01-01-dyn-981-dup-pin-oracle-dev.md

Run::

    python scripts/triage/build_dyn981_dup_pin_oracle_dev.py          # write both
    python scripts/triage/build_dyn981_dup_pin_oracle_dev.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn981_dup_pin_oracle_dev.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-981-dup-pin-oracle-dev.md"
CSV = ROOT / "docs/evidence/data/dyn-981-dup-pin-oracle-dev.csv"
BEGIN = "<!-- dyn-981:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-981:result-table:end -->"

PARTS = ROOT / "docs/evidence/data/dyn-981-dup-pin-oracle-dev-parts.csv"
FIELDS = ("measure", "value")


def build() -> list[dict[str, str]]:
    """Sums over the committed per-part rows."""
    with PARTS.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    done = [r for r in rows if r["finished"] == "yes"]

    def total(field: str) -> int:
        return sum(int(r[field]) for r in done)

    out = [("parts", len(rows)), ("parts finished", len(done))]
    out += [
        ("parts with a rejected pin", sum(int(r["skips_violated"]) > 0 for r in done)),
        ("parts with no decidable pin",
         sum(int(r["skips_verified"]) + int(r["skips_corner"]) + int(r["skips_violated"]) == 0 for r in done)),
    ]
    out += [(f, total(f)) for f in done[0] if f not in ("sha12", "finished")]
    out.append(("pins with a verdict either way",
                total("skips_verified") + total("skips_corner") + total("skips_violated")))
    out.append(("pins",
                total("skips_verified") + total("skips_corner") + total("skips_violated")
                + total("skips_undecided")))
    return [{"measure": k, "value": str(v)} for k, v in out]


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
            print(f"dyn-981: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-981: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-981: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
