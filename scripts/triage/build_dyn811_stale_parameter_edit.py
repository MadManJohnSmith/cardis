#!/usr/bin/env python3
"""Build the dyn-811 CSV and the Result tables of its note (issue #893).

build() reads only the committed raw CSV written by
scripts/triage/n531_stale_parameter_edit.py (the corpus run) and reduces it
to one row per edited copy: the one-byte edit, whether the reader still
passes L1/L2 and reports the new value, whether the exported tessellation is
byte-identical to the original's, and which checks flag the copy
(``flagged_by``).  A second table counts, per check and per edit variant,
how many copies it flags.

A check flags a copy when its result differs from the original's pass:

* ``patch``    -- ``catpart.patch.apply_patches`` refused or failed to verify;
* ``L1``       -- the copy is not an L1 clean parse;
* ``L2``       -- the copy is not an L2 pass;
* ``inspect``  -- some ``catpart-inspect`` report key differs;
* ``plan``     -- the round-trip writer's plan coverage changed;
* ``bound``    -- the dyn-21 oracle bound check (``check_value``) of the new
  value on the copy's own mesh says ``no``;
* ``strict``   -- the dyn-14 naive suffix rule (``strict_check``) says ``no``;
* ``pair``     -- the dyn-21 revision-pair verdict of (original, copy) is not
  ``inert`` (the verdict for "value changed, mesh unchanged").

Outputs:

* docs/evidence/data/dyn-811-stale-parameter-edit.csv
* the tables between the markers under Result in
  docs/evidence/2026-12-14-dyn-811-stale-parameter-edit.md

Run::

    python scripts/triage/build_dyn811_stale_parameter_edit.py          # write both
    python scripts/triage/build_dyn811_stale_parameter_edit.py --check  # recompute, compare, write nothing
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-14-dyn-811-stale-parameter-edit.md"
CSV = ROOT / "docs/evidence/data/dyn-811-stale-parameter-edit.csv"
RAW = ROOT / "docs/evidence/data/dyn-811-stale-parameter-edit-raw.csv"
BEGIN = "<!-- dyn-811:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-811:result-table:end -->"

CHECKS = ("patch", "L1", "L2", "inspect", "plan", "bound", "strict", "pair")
FIELDS = (
    "sha12", "release", "param_name", "variant", "old_value", "new_value",
    "bytes_changed", "l1", "l2", "value_read", "ply_identical", "bound",
    "pair_verdict", "flagged_by",
)


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _flags(row: dict[str, str]) -> list[str]:
    """The checks that flag this copy, in CHECKS order."""
    failed = {
        "patch": row["patch_verified"] != "True",
        "L1": row["l1_class"] != "clean",
        "L2": row["l2_status"] != "pass",
        "inspect": row["inspect_diff_keys"] != "",
        "plan": row["plan_covered"] != row["plan_covered_original"],
        "bound": row["bbox_ok"] == "no",
        "strict": row["strict_ok"] == "no",
        "pair": row["pair_verdict"] != "inert",
    }
    return [check for check in CHECKS if failed[check]]


def _value_read(row: dict[str, str]) -> str:
    """yes when scan_spec_tree and catpart-describe both report the new value
    and every other spec-tree item reads as in the original."""
    ok = (
        row["spec_value_ok"] == "True"
        and row["describe_value_ok"] == "True"
        and row["spec_others_same"] == "True"
    )
    return "yes" if ok else "no"


def build() -> list[dict[str, str]]:
    """One row per edited copy, in the corpus script's order."""
    rows = []
    for row in _read(RAW):
        l1 = row["l1_class"] + (f" ({row['l1_failure']})" if row["l1_failure"] else "")
        l2 = row["l2_status"] + (f" ({row['l2_failed_check']})" if row["l2_failed_check"] else "")
        rows.append({
            "sha12": row["sha12"],
            "release": row["release"],
            "param_name": row["param_name"],
            "variant": row["variant"],
            "old_value": row["old_value"],
            "new_value": row["new_value"],
            "bytes_changed": row["bytes_changed"],
            "l1": l1,
            "l2": l2,
            "value_read": _value_read(row),
            "ply_identical": "yes" if row["ply_identical"] == "True" else "no",
            "bound": row["bound"],
            "pair_verdict": row["pair_verdict"],
            "flagged_by": " ".join(_flags(row)) or "-",
        })
    return rows


def summary(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Per check: copies it flags, per variant and in all."""
    variants = sorted({row["variant"] for row in rows})
    out = []
    for check in CHECKS:
        cells = {"check": check}
        for variant in variants:
            mine = [row for row in rows if row["variant"] == variant]
            hit = sum(check in row["flagged_by"].split() for row in mine)
            cells[variant] = f"{hit}/{len(mine)}"
        hit = sum(check in row["flagged_by"].split() for row in rows)
        cells["all"] = f"{hit}/{len(rows)}"
        out.append(cells)
    return out


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _table(fields, rows) -> list[str]:
    def cell(value: object) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(fields) + " |", "|" + "---|" * len(fields)]
    lines += ["| " + " | ".join(cell(row[f]) for f in fields) + " |" for row in rows]
    return lines


def render_table(rows: list[dict[str, str]]) -> str:
    counts = summary(rows)
    fields = list(counts[0]) if counts else ["check"]
    return "\n".join([*_table(FIELDS, rows), "", "Copies flagged per check:", "", *_table(fields, counts)])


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
            print(f"dyn-811: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-811: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-811: wrote {CSV.relative_to(ROOT)} and the note's tables, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
