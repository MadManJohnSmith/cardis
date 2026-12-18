#!/usr/bin/env python3
"""Build the dyn-806 superseding CSVs, their ledger and the note's table (issue #802).

N-103 (#802) moves ``magic-v5-cfv2`` before ``header-dword-below-file-size``
in ``catpart.fitness.invariants.INVARIANTS``.  The dyn-142 recount chain
(dyn-178, dyn-282, dyn-398 ... dyn-802) re-derives the old order from the
live module, so 34 of its committed checks CSVs no longer regenerate.  Those
CSVs live under ``docs/evidence/data/`` (add-only) and stay byte-identical.
This builder writes, next to them, one superseding copy per CSV in which
exactly the N-103 rows are rewritten:

* ``observed``: the value the live module gives after N-103 (``DELTAS``);
* ``result``: ``SUPERSEDED (N-103, #802)`` (the row was ``MATCH``).

Every other line is copied byte for byte.  The recount scripts now write and
``--check`` the superseding copy (``superseding_csv``), mark their own
regenerated N-103 rows with ``supersede`` (only a row that is exactly the
N-103 ``MISMATCH`` is relabelled; anything else still fails) and compare
against their predecessor's pre-N-103 publication through ``as_published``.

Outputs:

* docs/evidence/data/dyn-806-n103-supersedes-dyn142-recounts/<name>.csv
  (34 superseding CSVs, same file names as the CSVs they supersede);
* docs/evidence/data/dyn-806-n103-supersedes-dyn142-recounts.csv (ledger:
  one row per superseded CSV, with the sha256 of both files, so a byte
  change to a pre-N-103 CSV makes ``--check`` fail);
* the table between the markers under Result in
  docs/evidence/2026-12-14-dyn-806-n103-supersedes-dyn142-recounts.md

Run::

    python scripts/triage/build_dyn806_n103_supersedes_dyn142_recounts.py          # write all
    python scripts/triage/build_dyn806_n103_supersedes_dyn142_recounts.py --check  # recompute, compare, write nothing
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2026-12-14-dyn-806-n103-supersedes-dyn142-recounts.md"
CSV = DATA / "dyn-806-n103-supersedes-dyn142-recounts.csv"
SUPERSEDED_DIR = DATA / "dyn-806-n103-supersedes-dyn142-recounts"
BEGIN = "<!-- dyn-806:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-806:result-table:end -->"

TAG = "SUPERSEDED (N-103, #802)"

#: check_id -> (observed before N-103, observed after N-103).
Delta = Mapping[str, tuple[str, str]]

#: dyn-178 C139: line of the ``header-dword-below-file-size`` INVARIANTS
#: entry, cited by dyn-142 as 139; it is the second entry after N-103.
DYN178: Delta = {"C139": ("139", "140")}

#: K110: "header-dword check precedes magic check (defect candidate)".
ORDER: Delta = {"K110": ("True", "False")}

#: K031-K103: each non-CATIA file's first invariant failure, recomputed
#: from INVARIANTS; after N-103 it names the missing magic.
FIRST_FAILURES: Delta = {
    "K031": (
        "header-dword-below-file-size: header_dword 1881171320 is not below file_size 35",
        "magic-v5-cfv2: magic 'bootstra' is not 'V5_CFV2'",
    ),
    "K061": (
        "header-dword-below-file-size: header_dword 1446322256 is not below file_size 528",
        "magic-v5-cfv2: magic '# CATIA ' is not 'V5_CFV2'",
    ),
    "K075": (
        "header-dword-below-file-size: header_dword 1954051104 is not below file_size 40",
        "magic-v5-cfv2: magic 'It is a ' is not 'V5_CFV2'",
    ),
    "K089": (
        "header-dword-below-file-size: header_dword 1446322256 is not below file_size 464",
        "magic-v5-cfv2: magic '# CATIA ' is not 'V5_CFV2'",
    ),
    "K103": (
        "header-dword-below-file-size: header_dword 1146045268 is not below file_size 224643",
        r"magic-v5-cfv2: magic '\n\n\n\n\n\n<!' is not 'V5_CFV2'",
    ),
}

ORDER_AND_FIRST_FAILURES: Delta = {**FIRST_FAILURES, **ORDER}

#: Every superseded CSV (file name under docs/evidence/data/) and its delta.
#: The three recounts that rebuild the dword error by hand (dyn-398,
#: dyn-433, dyn-467) only change K110.
DELTAS: Mapping[str, Delta] = {
    "dyn-178-dyn142-recount-checks.csv": DYN178,
    "dyn-282-dyn142-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-398-dyn282-recount-checks.csv": ORDER,
    "dyn-417-dyn398-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-433-dyn417-recount-checks.csv": ORDER,
    "dyn-448-dyn433-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-467-dyn448-recount-checks.csv": ORDER,
    "dyn-482-dyn467-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-491-dyn482-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-499-dyn491-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-519-dyn499-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-536-dyn519-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-549-dyn536-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-557-dyn549-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-566-dyn557-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-578-dyn566-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-593-dyn578-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-602-dyn593-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-614-dyn602-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-625-dyn614-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-642-dyn625-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-657-dyn642-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-670-dyn657-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-684-dyn670-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-694-dyn684-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-706-dyn694-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-716-dyn706-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-726-dyn716-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-750-dyn726-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-759-dyn726-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-780-dyn759-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-790-dyn750-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-796-dyn780-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
    "dyn-802-dyn790-recount-checks.csv": ORDER_AND_FIRST_FAILURES,
}

FIELDS = (
    "recount_csv",
    "superseded_check_ids",
    "pre_n103_sha256",
    "superseding_csv",
    "superseding_sha256",
)

Rows = list[dict[str, str]]


def superseding_csv(pre_n103: Path) -> Path:
    """The dyn-806 copy that supersedes ``pre_n103`` (same file name)."""
    if pre_n103.name not in DELTAS:
        raise KeyError(f"{pre_n103.name} is not superseded by dyn-806")
    return SUPERSEDED_DIR / pre_n103.name


def supersede(rows: Iterable[dict[str, str]], path: Path) -> Rows:
    """Mark a recount's regenerated N-103 rows ``SUPERSEDED``.

    ``path`` is the recount's CSV (pre-N-103 or superseding: the file name
    picks the delta).  Only a row that is exactly the N-103 change (observed
    = the post-N-103 value, result ``MISMATCH``) is relabelled; any other
    row is returned unchanged, so a different drift still fails.
    """
    delta = DELTAS[path.name]
    out = []
    for row in rows:
        row = dict(row)
        change = delta.get(row["check_id"])
        if change is not None and (row["observed"], row["result"]) == (change[1], "MISMATCH"):
            row["result"] = TAG
        out.append(row)
    return out


def as_published(rows: Iterable[dict[str, str]], path: Path) -> Rows:
    """Undo the superseding rewrite, to compare with a pre-N-103 publication.

    A ``SUPERSEDED (N-103, #802)`` row holding the post-N-103 value goes
    back to its pre-N-103 value and ``MATCH``; every other row is returned
    unchanged.
    """
    delta = DELTAS[path.name]
    out = []
    for row in rows:
        row = dict(row)
        change = delta.get(row["check_id"])
        if change is not None and (row["observed"], row["result"]) == (change[1], TAG):
            row["observed"], row["result"] = change[0], "MATCH"
        out.append(row)
    return out


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def superseding_text(name: str) -> str:
    """The superseding copy of ``docs/evidence/data/<name>``.

    Lines whose check_id is not in the delta are copied verbatim; each
    delta row must be ``MATCH`` with the pre-N-103 value, exactly once.
    """
    delta = DELTAS[name]
    lines = (DATA / name).read_bytes().decode("utf-8").splitlines(keepends=True)
    header = next(csv.reader([lines[0]]))
    seen: list[str] = []
    out = [lines[0]]
    for line in lines[1:]:
        check_id = line.split(",", 1)[0]
        if check_id not in delta:
            out.append(line)
            continue
        row = dict(zip(header, next(csv.reader([line])), strict=True))
        before, after = delta[check_id]
        if (row["observed"], row["result"]) != (before, "MATCH"):
            raise SystemExit(f"dyn-806: {name} {check_id} is not the pre-N-103 MATCH row")
        row["observed"], row["result"] = after, TAG
        buf = io.StringIO()
        csv.DictWriter(buf, fieldnames=header, lineterminator="\n").writerow(row)
        out.append(buf.getvalue())
        seen.append(check_id)
    if sorted(seen) != sorted(delta):
        raise SystemExit(f"dyn-806: {name} rows {sorted(seen)} != delta {sorted(delta)}")
    return "".join(out)


def build() -> tuple[Rows, dict[Path, str]]:
    """The ledger rows and the superseding CSV texts, keyed by path."""
    rows: Rows = []
    copies: dict[Path, str] = {}
    for name in sorted(DELTAS):
        text = superseding_text(name)
        copies[SUPERSEDED_DIR / name] = text
        rows.append(
            {
                "recount_csv": (DATA / name).relative_to(ROOT).as_posix(),
                "superseded_check_ids": ";".join(sorted(DELTAS[name])),
                "pre_n103_sha256": _sha256((DATA / name).read_bytes()),
                "superseding_csv": (SUPERSEDED_DIR / name).relative_to(ROOT).as_posix(),
                "superseding_sha256": _sha256(text.encode("utf-8")),
            }
        )
    return rows, copies


def render_csv(rows: Rows) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render_table(rows: Rows) -> str:
    lines = [
        "| recount CSV (pre-N-103, unchanged) | superseded rows | pre-N-103 sha256 (12) | superseding sha256 (12) |",
        "|---|---|---|---|",
    ]
    lines += [
        f"| `{Path(row['recount_csv']).name}` | {row['superseded_check_ids'].replace(';', ', ')} "
        f"| `{row['pre_n103_sha256'][:12]}` | `{row['superseding_sha256'][:12]}` |"
        for row in rows
    ]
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
    rows, copies = build()
    want = {
        CSV: render_csv(rows),
        NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows)),
        **copies,
    }
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_bytes() != text.encode("utf-8")
        ]
        if stale:
            print(f"dyn-806: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-806: ok, {len(rows)} superseded CSVs, {sum(len(d) for d in DELTAS.values())} rows")
        return 0
    SUPERSEDED_DIR.mkdir(parents=True, exist_ok=True)
    for path, text in want.items():
        path.write_bytes(text.encode("utf-8"))
    print(f"dyn-806: wrote {CSV.relative_to(ROOT)}, {len(copies)} superseding CSVs and the note's table")
    return 0


if __name__ == "__main__":
    sys.exit(main())
