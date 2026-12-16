#!/usr/bin/env python3
"""Build the dyn-805 CSV and the Result table of its note (issue #892).

Scaffolded by scripts/agents/new_note.py.  build() reads only the two
committed raw CSVs written by scripts/triage/n530_rename_integrity_fields.py
(the corpus run) and reduces them to one row per edited file:

* how many field instances of each family the edit makes stale (fields CSV);
* the L1 class of the edit-only copy and of the fully patched copy;
* for each check (L1 clean, the reader reports the new name, the tail
  catalog and trailer still name the moved bytes), the families whose
  omission alone breaks it (variants CSV, ``full-minus-<family>`` rows).

Outputs:

* docs/evidence/data/dyn-805-rename-integrity-fields.csv
* the table between the markers under Result in
  docs/evidence/2026-12-14-dyn-805-rename-integrity-fields.md

Run::

    python scripts/triage/build_dyn805_rename_integrity_fields.py          # write both
    python scripts/triage/build_dyn805_rename_integrity_fields.py --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn805_rename_integrity_fields.py
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-14-dyn-805-rename-integrity-fields.md"
CSV = ROOT / "docs/evidence/data/dyn-805-rename-integrity-fields.csv"
BEGIN = "<!-- dyn-805:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-805:result-table:end -->"

RAW_FIELDS = ROOT / "docs/evidence/data/dyn-805-rename-fields-raw.csv"
RAW_VARIANTS = ROOT / "docs/evidence/data/dyn-805-rename-variants-raw.csv"

#: Field families, in the order of the note (see the corpus script).
FAMILIES = (
    "identity-name2-len", "header-dword8", "trailer-B", "catalog-X", "catalog-Y",
    "trailer-C-D", "endblock-Y",
)
FIELDS = (
    "sha12", "release", "size_bytes", "edit_region", "delta",
    *FAMILIES, "fields_total",
    "l1_edit_only", "l1_full", "name_full", "catalog_full",
    "l1_needs", "name_needs", "catalog_needs",
)


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _l1(row: dict[str, str]) -> str:
    """The L1 class, with the failing invariant's name when there is one."""
    failure = row["l1_failure"].split(":", 1)[0]
    return f"{row['l1_class']} ({failure})" if failure else row["l1_class"]


def _catalog_ok(row: dict[str, str]) -> bool:
    return all(row[k] == "True" for k in ("catalog_maps", "catalog_y_copies_agree", "registration_at_b"))


def _needs(variants: dict[str, dict[str, str]], ok) -> str:
    """The families whose omission alone (``full-minus-<family>``) breaks ``ok``."""
    names = [
        family for family in FAMILIES
        if f"full-minus-{family}" in variants and not ok(variants[f"full-minus-{family}"])
    ]
    return " ".join(names) if names else "-"


def build() -> list[dict[str, str]]:
    """One row per edited file, in the corpus script's selection order."""
    counts: dict[str, dict[str, int]] = {}
    for row in _read(RAW_FIELDS):
        per_file = counts.setdefault(row["sha12"], dict.fromkeys(FAMILIES, 0))
        per_file[row["family"]] += 1
    by_file: dict[str, dict[str, dict[str, str]]] = {}
    for row in _read(RAW_VARIANTS):
        by_file.setdefault(row["sha12"], {})[row["variant"]] = row
    rows = []
    for sha12, variants in by_file.items():
        full, none = variants["full"], variants["none"]
        n = counts.get(sha12, dict.fromkeys(FAMILIES, 0))
        rows.append({
            "sha12": sha12,
            "release": full["release"],
            "size_bytes": full["size_bytes"],
            "edit_region": full["edit_region"],
            "delta": full["delta"],
            **{family: str(n[family]) for family in FAMILIES},
            "fields_total": str(sum(n.values())),
            "l1_edit_only": _l1(none),
            "l1_full": _l1(full),
            "name_full": "yes" if full["name_ok"] == "True" else "no",
            "catalog_full": "yes" if _catalog_ok(full) else "no",
            "l1_needs": _needs(variants, lambda r: r["l1_class"] == "clean"),
            "name_needs": _needs(variants, lambda r: r["name_ok"] == "True"),
            "catalog_needs": _needs(variants, _catalog_ok),
        })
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
    want = {CSV: render_csv(rows), NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows))}
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(f"dyn-805: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-805: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-805: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
