#!/usr/bin/env python3
"""Round-trip writer v0 over the Dev corpus (N-520, #889).

For every manifest row with ``split == dev`` (the split filter runs before
any path is built: held-out files are never opened), rewrite the file with
:func:`catpart.rewrite.rewrite_file` into a temporary directory and compare
the output's sha256 with the input's.  One CSV row per Dev row:

- ``equal``        output sha256 == input sha256;
- ``refused``      the writer refused (``uncovered-bytes`` or a planning
                   refusal), classified by structure (header, container-table,
                   tail-catalog, trailer-registration, geometry-stream);
- ``differs``      output written but sha256 differs (round-trip-mismatch),
                   classified by the first differing re-serialised structure;
- ``not-measured`` the file is not present under ``--corpus-root``.

The rate is reported like L1: equal / measured over the Dev rows present.
Outputs never go to the corpus directory: each one is written to a fresh
``tempfile.TemporaryDirectory`` and deleted after hashing.

Run: python3 -I scripts/triage/n520_rewrite_roundtrip.py --corpus-root DIR
(single process; under a minute on the 1,744 local Dev files).
"""

from __future__ import annotations

import argparse
import csv
import mmap
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart import rewrite  # noqa: E402

DEFAULT_OUT = ROOT / "docs" / "evidence" / "data" / "n520-rewrite-roundtrip.csv"
FIELDS = [
    "sha12",
    "local_path",
    "detected_version",
    "size_bytes",
    "status",
    "error_class",
    "structure",
    "uncovered_bytes",
    "uncovered_tail_catalog",
    "uncovered_geometry_stream",
    "uncovered_header",
    "walk_complete",
    "entries_primary",
    "entries_resync",
    "covered_without_resync",
    "reserialised_bytes",
    "carried_bytes",
    "detail",
]


def measure(path: Path, workdir: Path) -> dict:
    out = workdir / "rewrite.out"
    row: dict = {}
    summary = None
    try:
        summary = rewrite.rewrite_file(path, out)
        row.update(status="equal", error_class="", structure="", detail="")
    except rewrite.RewriteError as exc:
        summary = exc.summary
        status = "differs" if exc.error_class == rewrite.ERROR_MISMATCH else "refused"
        row.update(
            status=status,
            error_class=exc.error_class,
            structure=exc.structure or "",
            detail=exc.detail,
        )
    finally:
        out.unlink(missing_ok=True)
    if row["status"] == "equal":
        # Sensitivity: would the file still be covered by established
        # (primary-walk) catalog entries alone?
        with path.open("rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as data:
            row["covered_without_resync"] = rewrite.plan_rewrite(data, resync=False).covered
    if summary is not None:
        gaps = summary.get("uncovered_by_structure", {})
        modes = summary.get("bytes_by_mode", {})
        catalog = summary.get("catalog", {})
        row.update(
            uncovered_bytes=summary.get("uncovered_bytes", 0),
            uncovered_tail_catalog=gaps.get(rewrite.STRUCT_TAIL, 0),
            uncovered_geometry_stream=gaps.get(rewrite.STRUCT_GEOMETRY, 0),
            uncovered_header=gaps.get(rewrite.STRUCT_HEADER, 0),
            walk_complete=catalog.get("walk_complete", ""),
            entries_primary=catalog.get("entries_primary", ""),
            entries_resync=catalog.get("entries_resync", ""),
            reserialised_bytes=modes.get(rewrite.MODE_RESERIALISED, 0),
            carried_bytes=modes.get(rewrite.MODE_CARRIED, 0),
        )
    return row


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", type=Path, default=ROOT / "manifests" / "corpus-manifest.csv")
    parser.add_argument("--corpus-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    with args.manifest.open(newline="") as fh:
        dev = [row for row in csv.DictReader(fh) if row["split"] == "dev"]
    rows = []
    with tempfile.TemporaryDirectory(prefix="n520-rewrite-") as tmp:
        workdir = Path(tmp)
        for entry in dev:
            path = args.corpus_root / entry["local_path"]
            row = {
                "sha12": entry["sha256"][:12],
                "local_path": entry["local_path"],
                "detected_version": entry["detected_version"] or "unknown",
                "size_bytes": entry["size_bytes"],
            }
            if path.is_file():
                row.update(measure(path, workdir))
            else:
                row.update(status="not-measured", detail="file not present locally")
            rows.append(row)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in FIELDS})

    status = Counter(row["status"] for row in rows)
    measured = len(rows) - status["not-measured"]
    rate = status["equal"] / measured if measured else 0.0
    print(f"dev rows {len(rows)}; measured {measured}; not measured {status['not-measured']}")
    print(f"R0 dev: rate {rate:.4f} (equal {status['equal']} / measured {measured})")
    failing = [row for row in rows if row["status"] in ("refused", "differs")]
    by_structure = Counter((row["status"], row["structure"], row["error_class"]) for row in failing)
    for (state, structure, error_class), count in sorted(by_structure.items()):
        print(f"  {state:8s} {structure or '-':22s} {error_class:24s} {count}")
    for structure in (rewrite.STRUCT_TAIL, rewrite.STRUCT_GEOMETRY):
        column = "uncovered_" + structure.replace("-", "_")
        touched = sum(1 for row in failing if int(row.get(column) or 0) > 0)
        print(f"  files with any uncovered {structure} bytes: {touched}")
    equal = [row for row in rows if row["status"] == "equal"]
    strict = sum(1 for row in equal if row.get("covered_without_resync") is True)
    print(f"  equal files still covered without resync entries: {strict} / {len(equal)}")
    walk = Counter(
        (row["structure"], str(row.get("walk_complete", ""))) for row in failing
    )
    for (structure, complete), count in sorted(walk.items()):
        print(f"  {structure or '-':22s} walk_complete={complete:5s} {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
