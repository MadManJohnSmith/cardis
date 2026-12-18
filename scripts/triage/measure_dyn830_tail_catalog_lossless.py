#!/usr/bin/env python3
"""Measure the lossless tail-catalog parse on Dev (dyn-830, issue #890, N-521).

For every Dev file of ``manifests/corpus-manifest.csv`` (``split == dev``,
``magic_ok == yes``) whose ``dword8`` starts a ``CATIA_V5 CB0001\\0`` tail,
parses the tail image (bytes ``dword8..EOF``) with
:func:`catpart.tail_catalog.parse_tail_catalog`, serialises it back with
:func:`catpart.tail_catalog.serialise_tail_catalog` and records whether the
bytes are identical, plus what the parse read: the walk outcome, the entry
counts (primary / resync), the bytes carried opaque and the nonzero bytes in
the documented zero runs.  It also records whether the entry list equals the
one the round-trip writer's walk (:func:`catpart.rewrite.walk_catalog`,
N-520) reads, so the two readers of tail-catalog.md 2.3 cannot drift apart
unnoticed.

Every file is sha256-verified before it is read; a file absent from the
local corpus or with another sha is recorded as not measured, never
replaced.  Dev only: no held-out file is opened (ADR-0005).

Outputs:

* docs/evidence/data/dyn-830-tail-catalog-lossless.csv (one row per Dev
  ``magic_ok`` file);
* the table between the markers under Result in
  docs/evidence/2026-12-15-dyn-830-tail-catalog-lossless.md.

``--check`` reads the committed CSV only (no corpus): it re-derives the
note's table and fails when it is out of date or when a measured row does
not round-trip.

Run::

    PYTHONPATH=src python scripts/triage/measure_dyn830_tail_catalog_lossless.py --corpus-root DIR
    python scripts/triage/measure_dyn830_tail_catalog_lossless.py --check
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CSV = ROOT / "docs/evidence/data/dyn-830-tail-catalog-lossless.csv"
NOTE = ROOT / "docs/evidence/2026-12-15-dyn-830-tail-catalog-lossless.md"
BEGIN = "<!-- dyn-830:result-table:begin (written by the measurer from the CSV; do not edit) -->"
END = "<!-- dyn-830:result-table:end -->"

CB0001 = b"CATIA_V5 CB0001\x00"

STATUS_MEASURED = "measured"
STATUS_NO_TAIL = "no-tail"
STATUS_ABSENT = "absent-locally"
STATUS_SHA = "sha-mismatch"

FIELDS = [
    "sha256",
    "kind",
    "detected_version",
    "status",
    "tail_bytes",
    "round_trip",
    "walk_complete",
    "entries_primary",
    "entries_resync",
    "resync_skips",
    "end_block",
    "trailer",
    "opaque_bytes",
    "entry0_body_bytes",
    "trailing_bytes",
    "residue_nonzero",
    "entries_markers_ok",
    "space_next_pairs",
    "space_next_ok",
    "rewrite_walk_agrees",
]


def dev_rows() -> list[dict[str, str]]:
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["split"] == "dev" and r["magic_ok"] == "yes"]
    return sorted(rows, key=lambda r: r["sha256"])


def measure_one(row: dict[str, str], corpus_root: Path) -> dict[str, str]:
    from catpart import rewrite, tail_catalog

    out = {k: "" for k in FIELDS}
    out.update(sha256=row["sha256"], kind=row["kind"], detected_version=row["detected_version"] or "unknown")
    path = corpus_root / row["local_path"]
    if not path.is_file():
        out["status"] = STATUS_ABSENT
        return out
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != row["sha256"]:
        out["status"] = STATUS_SHA
        return out
    d8 = int.from_bytes(data[8:12], "big")
    tail = data[d8:]
    catalog = tail_catalog.parse_tail_catalog(tail)
    if catalog is None:
        out["status"] = STATUS_NO_TAIL
        out["tail_bytes"] = str(len(tail)) if tail[:16] == CB0001 else "0"
        return out
    summary = catalog.summary()
    walked, complete = rewrite.walk_catalog(tail)
    ours = [(e.name.text, e.x, e.y, e.resync) for e in catalog.entries]
    theirs = [(e.name, e.x, e.y, e.resync) for e in walked]
    body = len(catalog.entry0.body) if catalog.entry0 is not None else 0
    entries = catalog.entries
    markers_ok = sum(
        1
        for e in entries
        if (e.fixed["tag"], e.fixed["marker"], e.fixed["flag"], e.fixed["fil_marker"]) == (0x6A, 0x12, 0x01, 0x12)
    )
    # fil87's u8 at +112 against the next entry's hdr84 space u8 (+12),
    # over consecutive entries of the primary walk only.
    pairs = [(a, b) for a, b in zip(entries, entries[1:]) if not a.resync and not b.resync]

    def flag(value: bool) -> str:
        return "yes" if value else "no"

    out.update(
        status=STATUS_MEASURED,
        tail_bytes=str(len(tail)),
        round_trip=flag(tail_catalog.serialise_tail_catalog(catalog) == tail),
        walk_complete=flag(summary["walk_complete"]),
        entries_primary=str(summary["entries_primary"]),
        entries_resync=str(summary["entries_resync"]),
        resync_skips=str(summary["resync_skips"]),
        end_block=flag(summary["end_block"]),
        trailer=flag(summary["trailer"]),
        opaque_bytes=str(summary["opaque_bytes"]),
        entry0_body_bytes=str(body),
        trailing_bytes=str(summary["trailing_bytes"]),
        residue_nonzero=str(summary["residue_nonzero"]),
        entries_markers_ok=str(markers_ok),
        space_next_pairs=str(len(pairs)),
        space_next_ok=str(sum(1 for a, b in pairs if a.fixed["space_next"] == b.fixed["space_copy"])),
        rewrite_walk_agrees=flag(ours == theirs and complete == summary["walk_complete"]),
    )
    return out


def measure(corpus_root: Path) -> list[dict[str, str]]:
    return [measure_one(row, corpus_root) for row in dev_rows()]


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def read_csv() -> list[dict[str, str]]:
    with CSV.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def summary_rows(rows: list[dict[str, str]]) -> list[tuple[str, str]]:
    status = Counter(r["status"] for r in rows)
    measured = [r for r in rows if r["status"] == STATUS_MEASURED]

    def count(key: str) -> int:
        return sum(1 for r in measured if r[key] == "yes")

    def total(key: str) -> int:
        return sum(int(r[key]) for r in measured)

    tail_bytes = total("tail_bytes")
    opaque = total("opaque_bytes")
    n = len(measured)
    return [
        ("Dev `magic_ok` files in the manifest", str(len(rows))),
        ("absent from the local corpus (not measured)", str(status[STATUS_ABSENT])),
        ("sha mismatch (not measured)", str(status[STATUS_SHA])),
        ("no `CATIA_V5 CB0001\\0` tail at dword8", str(status[STATUS_NO_TAIL])),
        ("**tails measured**", f"**{n}**"),
        ("**parse -> serialise byte-identical**", f"**{count('round_trip')}/{n}**"),
        ("entry list == the N-520 rewrite walk", f"{count('rewrite_walk_agrees')}/{n}"),
        ("primary walk complete", f"{count('walk_complete')}/{n}"),
        ("tails with resync entries", str(sum(1 for r in measured if int(r["entries_resync"])))),
        ("end block parsed", f"{count('end_block')}/{n}"),
        ("trailer record parsed", f"{count('trailer')}/{n}"),
        ("catalog entries (primary + resync)", f"{total('entries_primary')} + {total('entries_resync')}"),
        ("tail bytes", str(tail_bytes)),
        (
            "bytes carried opaque (entry-0 body + resync skips + trailing)",
            f"{opaque} ({opaque / tail_bytes:.4f})" if tail_bytes else str(opaque),
        ),
        ("of which entry-0 M-quantum body", str(total("entry0_body_bytes"))),
        ("of which trailing", str(total("trailing_bytes"))),
        ("nonzero bytes in documented zero runs", str(total("residue_nonzero"))),
        (
            "entries with markers `6a`@+2, `12`@+48, `01`@+84, `12`@+148",
            f"{total('entries_markers_ok')}/{total('entries_primary') + total('entries_resync')}",
        ),
        ("fil87 u8@+112 == next entry's space u8 (primary pairs)", f"{total('space_next_ok')}/{total('space_next_pairs')}"),
    ]


def render_table(rows: list[dict[str, str]]) -> str:
    lines = ["| Quantity | Value |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in summary_rows(rows)]
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    head, sep, rest = note.partition(BEGIN)
    if not sep:
        raise SystemExit(f"dyn-830: marker missing in {NOTE.name}")
    _, sep, tail = rest.partition(END)
    if not sep:
        raise SystemExit(f"dyn-830: end marker missing in {NOTE.name}")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def failures(rows: list[dict[str, str]]) -> list[str]:
    return [r["sha256"][:12] for r in rows if r["status"] == STATUS_MEASURED and r["round_trip"] != "yes"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="re-derive the note table from the committed CSV")
    parser.add_argument("--corpus-root", type=Path, help="root holding the manifest's local_path")
    args = parser.parse_args(argv)
    if args.check:
        rows = read_csv()
        note = NOTE.read_text(encoding="utf-8")
        problems = []
        if note != splice(note, render_table(rows)):
            problems.append("note table out of date")
        bad = failures(rows)
        if bad:
            problems.append(f"round-trip failures: {', '.join(bad)}")
        if problems:
            print(f"dyn-830: FAIL, {'; '.join(problems)}", file=sys.stderr)
            return 1
        print("dyn-830: OK")
        return 0
    if args.corpus_root is None:
        parser.error("--corpus-root is required to measure")
    rows = measure(args.corpus_root)
    CSV.write_text(render_csv(rows), encoding="utf-8")
    NOTE.write_text(splice(NOTE.read_text(encoding="utf-8"), render_table(rows)), encoding="utf-8")
    for key, value in summary_rows(rows):
        print(f"{key}: {value}")
    return 1 if failures(rows) else 0


if __name__ == "__main__":
    sys.exit(main())
