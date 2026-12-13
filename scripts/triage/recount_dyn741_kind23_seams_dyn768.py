"""dyn-768: independent recount of dyn-741's 24-check verdict.

Re-derives every observed value in a single streaming pass over the
committed dyn-140 seams CSV. The dyn-741 script was neither read nor
reused; the only dyn-741 material transcribed here is the ``expected``
column of its checks CSV (plus ids/categories/descriptions labelling
each check), read after the independent derivation.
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
SOURCE = ROOT / "docs" / "evidence" / "data" / "dyn-140-f1-shadow-seams.csv"
OUT = ROOT / "docs" / "evidence" / "data" / "dyn-768-dyn741-recount-checks.csv"
SOURCE_SHA256 = "7655495b70aad938af2e1ab7cdd7dd38a9372c39a35ea95b6a4feaf93a0a2448"
PRIOR_SHA256 = "d6c753b153c0913c899f9f1fe8860d2071135d4cb79b6a67ae3a4cfce983e28b"

SKELETON: list[tuple[str, str, str, str]] = [
    ("C0001", "kind 2", "kind", "2"),
    ("C0002", "kind 2", "seams", "652"),
    ("C0003", "kind 2", "files", "33"),
    ("C0004", "kind 2", "faces", "149"),
    ("C0005", "kind 2", "surfaces", "141"),
    ("C0006", "kind 2", "edges", "546"),
    ("C0007", "kind 2", "evaluable", "0"),
    ("C0008", "kind 2", "exact", "0"),
    ("C0009", "kind 2", "rows_with_residual", "0"),
    ("C0010", "kind 2", "max_n_candidates", "0"),
    ("C0011", "kind 2", "blocker", "torus-path-kind2"),
    ("C0012", "kind 2", "verdict", "UNPROVEN-UNREFUTED"),
    ("C0013", "kind 3", "kind", "3"),
    ("C0014", "kind 3", "seams", "321"),
    ("C0015", "kind 3", "files", "23"),
    ("C0016", "kind 3", "faces", "67"),
    ("C0017", "kind 3", "surfaces", "67"),
    ("C0018", "kind 3", "edges", "271"),
    ("C0019", "kind 3", "evaluable", "0"),
    ("C0020", "kind 3", "exact", "0"),
    ("C0021", "kind 3", "rows_with_residual", "0"),
    ("C0022", "kind 3", "max_n_candidates", "0"),
    ("C0023", "kind 3", "blocker", "corner-patch-kind3"),
    ("C0024", "kind 3", "verdict", "UNPROVEN-UNREFUTED"),
]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def derive(source: Path) -> tuple[list[str], Counter[str]]:
    totals: Counter[str] = Counter()
    agg: dict[str, dict] = {}
    for kind in ("2", "3"):
        agg[kind] = {
            "seams": 0,
            "files": set(),
            "faces": set(),
            "surfaces": set(),
            "edges": set(),
            "evaluable": 0,
            "exact": 0,
            "residual_rows": 0,
            "max_candidates": 0,
            "blockers": set(),
        }
    with source.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            kind = row["f1_kind"]
            totals[kind] += 1
            entry = agg.get(kind)
            if entry is None:
                continue
            entry["seams"] += 1
            entry["files"].add(row["sha256"])
            entry["faces"].add(row["face_id"])
            entry["surfaces"].add(row["surface_id"])
            entry["edges"].add((row["sha256"], row["edge_id"]))
            entry["evaluable"] += row["evaluable"] == "1"
            entry["exact"] += row["exact"] == "1"
            entry["residual_rows"] += row["residual"].strip() != ""
            entry["max_candidates"] = max(
                entry["max_candidates"], int(row["n_candidates"] or 0)
            )
            entry["blockers"].add(row["blocker"])
    observed: list[str] = []
    for kind in ("2", "3"):
        entry = agg[kind]
        if entry["evaluable"] == 0:
            verdict = "UNPROVEN-UNREFUTED"
        elif entry["exact"] == entry["evaluable"]:
            verdict = "PROVEN"
        else:
            verdict = "REFUTED"
        observed.extend(
            [
                kind,
                str(entry["seams"]),
                str(len(entry["files"])),
                str(len(entry["faces"])),
                str(len(entry["surfaces"])),
                str(len(entry["edges"])),
                str(entry["evaluable"]),
                str(entry["exact"]),
                str(entry["residual_rows"]),
                str(entry["max_candidates"]),
                ";".join(sorted(entry["blockers"])),
                verdict,
            ]
        )
    return observed, totals


def _render(observed: list[str]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        ["check_id", "category", "description", "expected", "observed", "result"]
    )
    for (check_id, category, description, expected), obs in zip(SKELETON, observed):
        result = "MATCH" if obs == expected else "MISMATCH"
        writer.writerow([check_id, category, description, expected, obs, result])
    return buffer.getvalue().encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--prior", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    source_sha = _sha256(args.source)
    if source_sha != SOURCE_SHA256:
        print(f"source sha256 mismatch: {source_sha} != {SOURCE_SHA256}")
        return 1
    if args.prior is not None:
        prior_sha = _sha256(args.prior)
        if prior_sha != PRIOR_SHA256:
            print(f"prior sha256 mismatch: {prior_sha} != {PRIOR_SHA256}")
            return 1
    observed, totals = derive(args.source)
    if len(observed) != len(SKELETON):
        print(f"derived {len(observed)} values, skeleton has {len(SKELETON)}")
        return 1
    if args.prior is not None:
        with args.prior.open(newline="", encoding="utf-8") as handle:
            prior_rows = list(csv.DictReader(handle))
        prior_pairs = [(row["expected"], row["observed"]) for row in prior_rows]
        expected_pairs = [
            (expected, obs) for (_, _, _, expected), obs in zip(SKELETON, observed)
        ]
        if prior_pairs != expected_pairs:
            print("prior (expected, observed) pairs mismatch")
            return 1
    rendered = _render(observed)
    matches = sum(
        obs == expected for (_, _, _, expected), obs in zip(SKELETON, observed)
    )
    total = sum(totals.values())
    print(
        "seam kinds: "
        + ", ".join(f"{kind}={totals[kind]}" for kind in ("1", "2", "3", "4"))
        + f" total={total}"
    )
    if args.check:
        if not args.out.exists() or args.out.read_bytes() != rendered:
            print(f"check failed: {args.out} differs from regenerated checks")
            return 1
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes(rendered)
    print(
        f"checks={len(SKELETON)} matches={matches} mismatches={len(SKELETON) - matches}"
    )
    return 0 if matches == len(SKELETON) else 1


if __name__ == "__main__":
    sys.exit(main())
