#!/usr/bin/env python3
"""dyn-777: independent recount of dyn-768's kind2/kind3 seam tally (2026-12-13).

Single-pass streaming over ``docs/evidence/data/dyn-140-f1-shadow-seams.csv``:
each seam row is folded once into per-kind aggregates (seams, distinct
``sha256``/``face_id``/``surface_id``/``(sha256, edge_id)`` sets, evaluable,
exact, rows with residual, max ``n_candidates`` and blockers). Only after that
aggregation is dyn-768's checklist read, and each of its 24 published
``(category, description, expected, observed)`` rows is compared with the value
recomputed here: ``MATCH`` requires both published cells to equal it.

This script shares no code with
``scripts/triage/recount_dyn741_kind23_seams_dyn768.py``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SEAMS_CSV = ROOT / "docs/evidence/data/dyn-140-f1-shadow-seams.csv"
OUT_CSV = ROOT / "docs/evidence/data/dyn-777-dyn768-recount-checks.csv"
DEFAULT_PRIOR = Path("/tmp/opencode/dyn777/dyn-768-dyn741-recount-checks.csv")

SEAMS_SHA256 = "7655495b70aad938af2e1ab7cdd7dd38a9372c39a35ea95b6a4feaf93a0a2448"
PRIOR_SHA256 = "d6c753b153c0913c899f9f1fe8860d2071135d4cb79b6a67ae3a4cfce983e28b"

KINDS = ("2", "3")
FIELDS = (
    "kind",
    "seams",
    "files",
    "faces",
    "surfaces",
    "edges",
    "evaluable",
    "exact",
    "rows_with_residual",
    "max_n_candidates",
    "blocker",
    "verdict",
)
HEADER = ("check_id", "category", "description", "expected", "observed", "result")


@dataclass
class KindStats:
    """Aggregates for one ``f1_kind``, filled in a single pass."""

    seams: int = 0
    shas: set[str] = field(default_factory=set)
    faces: set[str] = field(default_factory=set)
    surfaces: set[str] = field(default_factory=set)
    edges: set[tuple[str, str]] = field(default_factory=set)
    evaluable: int = 0
    exact: int = 0
    residual_rows: int = 0
    max_candidates: int = 0
    blockers: Counter[str] = field(default_factory=Counter)


class _HashingLines:
    """Yield text lines while hashing the exact bytes consumed."""

    def __init__(self, handle: io.TextIOBase) -> None:
        self._handle = handle
        self.digest = hashlib.sha256()

    def __iter__(self):
        for line in self._handle:
            self.digest.update(line.encode("utf-8"))
            yield line


def stream_seams(path: Path) -> tuple[dict[str, KindStats], str]:
    """Fold every kind2/kind3 seam row once; return the stats and file sha256."""
    stats = {kind: KindStats() for kind in KINDS}
    with path.open("r", encoding="utf-8", newline="") as handle:
        lines = _HashingLines(handle)
        for row in csv.DictReader(lines):
            item = stats.get(row["f1_kind"])
            if item is None:
                continue
            item.seams += 1
            item.shas.add(row["sha256"])
            item.faces.add(row["face_id"])
            item.surfaces.add(row["surface_id"])
            item.edges.add((row["sha256"], row["edge_id"]))
            item.evaluable += int(row["evaluable"] == "1")
            item.exact += int(row["exact"] == "1")
            item.residual_rows += int(bool(row["residual"]))
            item.max_candidates = max(
                item.max_candidates, int(row["n_candidates"] or 0)
            )
            item.blockers[row["blocker"]] += 1
    return stats, lines.digest.hexdigest()


def verdict(item: KindStats) -> str:
    """Classify the law evidence: none evaluable -> neither proven nor refuted."""
    if item.evaluable == 0:
        return "UNPROVEN-UNREFUTED"
    if item.exact == item.evaluable:
        return "CONFIRMED"
    return "REFUTED"


def observed_values(kind: str, item: KindStats) -> dict[str, str]:
    """Render the 12 checklist values for one kind as strings."""
    return {
        "kind": kind,
        "seams": str(item.seams),
        "files": str(len(item.shas)),
        "faces": str(len(item.faces)),
        "surfaces": str(len(item.surfaces)),
        "edges": str(len(item.edges)),
        "evaluable": str(item.evaluable),
        "exact": str(item.exact),
        "rows_with_residual": str(item.residual_rows),
        "max_n_candidates": str(item.max_candidates),
        "blocker": ",".join(sorted(item.blockers)),
        "verdict": verdict(item),
    }


def read_prior(path: Path) -> dict[tuple[str, str], tuple[str, str]]:
    """Read a checklist CSV after checking it against the ``PRIOR_SHA256`` anchor."""
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != PRIOR_SHA256:
        raise SystemExit(f"prior checklist sha256 {digest} != anchor {PRIOR_SHA256}")
    expected: dict[tuple[str, str], tuple[str, str]] = {}
    for row in csv.DictReader(io.StringIO(raw.decode("utf-8"))):
        expected[(row["category"].split()[-1], row["description"])] = (
            row["expected"],
            row["observed"],
        )
    return expected


def build_checks(
    expected: dict[tuple[str, str], tuple[str, str]], stats: dict[str, KindStats]
) -> list[tuple[str, ...]]:
    """Compare every published checklist cell with the value recomputed here."""
    checks: list[tuple[str, ...]] = []
    for kind in KINDS:
        values = observed_values(kind, stats[kind])
        for name in FIELDS:
            prior_expected, prior_observed = expected[(kind, name)]
            observed = values[name]
            result = (
                "MATCH"
                if prior_expected == observed and prior_observed == observed
                else "MISMATCH"
            )
            checks.append(
                (
                    f"C{len(checks) + 1:04d}",
                    f"kind {kind}",
                    name,
                    prior_expected,
                    observed,
                    result,
                )
            )
    return checks


def render(checks: list[tuple[str, ...]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(HEADER)
    writer.writerows(checks)
    return buffer.getvalue()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--prior",
        type=Path,
        default=DEFAULT_PRIOR,
        help="dyn-768 checklist CSV under audit (default: %(default)s)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=OUT_CSV,
        help="checklist CSV to write or, with --check, to compare against",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="re-derive and compare with --out instead of writing it",
    )
    args = parser.parse_args(argv)

    stats, seams_digest = stream_seams(SEAMS_CSV)
    if seams_digest != SEAMS_SHA256:
        raise SystemExit(f"seams sha256 {seams_digest} != anchor {SEAMS_SHA256}")

    if args.check:
        checks = build_checks(read_prior(args.out), stats)
        if render(checks) != args.out.read_text(encoding="utf-8"):
            print(f"--check: regenerated checklist differs from {args.out}")
            return 1
        matches = sum(check[5] == "MATCH" for check in checks)
        print(
            f"checks={len(checks)} matches={matches} mismatches={len(checks) - matches}"
        )
        return 0

    if not args.prior.is_file():
        raise SystemExit(
            f"prior checklist not found: {args.prior} "
            "(extract it with git show ab633ed0:"
            "docs/evidence/data/dyn-768-dyn741-recount-checks.csv)"
        )
    checks = build_checks(read_prior(args.prior), stats)
    args.out.write_text(render(checks), encoding="utf-8")
    for check in checks:
        if check[5] != "MATCH":
            print(
                f"{check[0]} {check[1]} / {check[2]}: "
                f"expected {check[3]!r}, recomputed {check[4]!r}",
                file=sys.stderr,
            )
    matches = sum(check[5] == "MATCH" for check in checks)
    print(f"checks={len(checks)} matches={matches} mismatches={len(checks) - matches}")
    return 0 if matches == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
