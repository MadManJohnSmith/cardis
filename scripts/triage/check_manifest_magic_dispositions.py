#!/usr/bin/env python3
"""Manifest ingest guard: no non-``V5_CFV2`` row without a disposition (N-106, #805).

``manifests/corpus-manifest.csv`` marks each file with ``magic_ok``: ``yes``
when its first bytes are the ``V5_CFV2`` container magic, ``no`` otherwise
(placeholders, HTML pages, empty templates).  A ``magic_ok=no`` row is a file
the parser rejects by design, so it must be written down as such before it
enters the corpus; otherwise corpus growth adds silent stubs to the L1
denominator.

Rule: every manifest row with ``magic_ok=no`` has a row with the same
``sha256`` and a non-empty ``disposition`` in one of ``DISPOSITION_SOURCES``,
committed CSVs under ``docs/evidence/data/``.  A ``magic_ok`` value other
than ``yes`` or ``no`` fails too, since it would skip the rule.

``DISPOSITION_SOURCES`` is an explicit list, not a scan of every CSV with a
``disposition`` column: ``dyn-129-census.csv`` has one for every Dev file
(its L2 disposition) and would make the guard pass for any row.  A new
non-CATIA file is admitted by adding its row to a new evidence CSV and that
CSV to the list.

Today the only source is ``dyn-142-l1-fails.csv`` (6 rows, all
``honest-limit``).  N-103 (#802) moved the first failing invariant of 5 of
those files to ``magic-v5-cfv2``, so that CSV's ``error`` and
``classification`` columns describe the pre-N-103 order; dyn-806 supersedes
only the recount-check CSVs of the dyn-142 chain (check rows, no
dispositions) and leaves ``dyn-142-l1-fails.csv`` as the current disposition
source.  The disposition itself did not change, and this guard reads only the
``sha256`` and ``disposition`` columns.

Only ``split == dev`` rows are gated: held-out rows are skipped before any
of their other columns is read (``docs/design/heldout-v2.md`` §5, ADR-0005),
since giving one a disposition would mean inspecting a held-out file.  A
``split`` value other than ``dev`` or ``held-out`` fails, since it would
skip the rule.  The guard
reads manifest metadata and committed CSVs only, never a corpus file.

Run::

    python scripts/triage/check_manifest_magic_dispositions.py          # table
    python scripts/triage/check_manifest_magic_dispositions.py --check  # gate

Both exit 1 when a row lacks a disposition.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = Path("manifests/corpus-manifest.csv")
DISPOSITION_SOURCES = (Path("docs/evidence/data/dyn-142-l1-fails.csv"),)
MAGIC_VALUES = ("yes", "no")
SPLITS = ("dev", "held-out")


def _rows(path: Path) -> list[dict[str, str]]:
    with (ROOT / path).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def load_dispositions(sources: tuple[Path, ...]) -> dict[str, tuple[str, Path]]:
    """sha256 -> (disposition, source) for every row with a disposition."""
    found: dict[str, tuple[str, Path]] = {}
    for source in sources:
        rows = _rows(source)
        if rows and not {"sha256", "disposition"} <= rows[0].keys():
            raise SystemExit(f"{source}: needs sha256 and disposition columns")
        for row in rows:
            disposition = row["disposition"].strip()
            if disposition:
                found.setdefault(row["sha256"], (disposition, source))
    return found


def problems(
    manifest: Path = MANIFEST, sources: tuple[Path, ...] = DISPOSITION_SOURCES
) -> tuple[list[str], list[tuple[str, str, Path]]]:
    """Return (failures, covered) where covered is (sha256, disposition, source)."""
    dispositions = load_dispositions(sources)
    failures: list[str] = []
    covered: list[tuple[str, str, Path]] = []
    for line, row in enumerate(_rows(manifest), start=2):
        split = row.get("split")
        if split == "held-out":
            continue
        sha = row.get("sha256", "")
        if split not in SPLITS:
            failures.append(
                f"{manifest}:{line}: {sha[:12]} split={split!r} (want dev or held-out)"
            )
            continue
        magic = row.get("magic_ok")
        if magic not in MAGIC_VALUES:
            failures.append(
                f"{manifest}:{line}: {sha[:12]} magic_ok={magic!r} (want yes or no)"
            )
        elif magic == "no":
            if sha in dispositions:
                covered.append((sha, *dispositions[sha]))
            else:
                failures.append(
                    f"{manifest}:{line}: {sha[:12]} magic_ok=no has no disposition in "
                    + ", ".join(str(s) for s in sources)
                )
    return failures, covered


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--check", action="store_true", help="gate mode: one line on success"
    )
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument(
        "--dispositions", type=Path, nargs="+", default=list(DISPOSITION_SOURCES)
    )
    args = parser.parse_args(argv)
    failures, covered = problems(args.manifest, tuple(args.dispositions))
    if not args.check:
        for sha, disposition, source in covered:
            print(f"{sha[:12]}  {disposition:14s}  {source}")
    for failure in failures:
        print(f"FAIL {failure}", file=sys.stderr)
    if failures:
        return 1
    print(f"ok: {len(covered)} magic_ok=no row(s), each with a disposition")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
