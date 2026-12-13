#!/usr/bin/env python3
"""dyn-741: independent recount of dyn-732 (kind-2/kind-3 seam evidence).

Recomputes every published value in one streaming pass over
``docs/evidence/data/dyn-140-f1-shadow-seams.csv``: for ``f1_kind`` in
{"2", "3"} it tallies rows, distinct ``sha256`` files, ``face_id``,
``surface_id`` and ``(sha256, edge_id)`` pairs, evaluable/exact/residual
rows, the sole blocker and the maximum ``n_candidates``. All values are
derived before the dyn-732 checklist is read; no aggregate published by
dyn-732 feeds any derivation. Its checks CSV is read only as a checklist
of ``(category, description, expected, observed)`` rows, after its
sha256 matches the anchor ``d6c753b1...983e28b``, and MATCH requires
both of its published cells to equal the recomputed value. dyn-732 is
not yet merged into the base branch, so its checks CSV is read from its
committed path when present, otherwise from a copy materialized with
``git show`` from ``origin/fleet/dyn-732-dyn722-recount`` into
``/tmp/opencode/dyn741/``. CSV-only and light: no corpus payload, STEP
file, runtime JSONL or held-out v2 data is opened, and no dyn-732
artifact is written. The single output is
``docs/evidence/data/dyn-741-dyn732-recount-checks.csv``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
SEAMS = DATA / "dyn-140-f1-shadow-seams.csv"
COMMITTED_PRIOR = DATA / "dyn-732-dyn722-recount-checks.csv"
TMP_PRIOR = Path("/tmp/opencode/dyn741/dyn-732-dyn722-recount-checks.csv")
OUT = DATA / "dyn-741-dyn732-recount-checks.csv"
ANCHOR_SHA = "d6c753b153c0913c899f9f1fe8860d2071135d4cb79b6a67ae3a4cfce983e28b"
HEADER = ["check_id", "category", "description", "expected", "observed", "result"]
SEAM_HEADER = [
    "sha256",
    "split",
    "path",
    "face_id",
    "surface_id",
    "f1_kind",
    "edge_id",
    "evaluable",
    "exact",
    "residual",
    "n_candidates",
    "blocker",
]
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
TARGET_KINDS = ("2", "3")


def derive() -> tuple[dict[tuple[str, str], str], Counter]:
    census: Counter = Counter()
    acc: dict[str, dict] = {
        kind: {
            "seams": 0,
            "files": set(),
            "faces": set(),
            "surfaces": set(),
            "edges": set(),
            "evaluable": 0,
            "exact": 0,
            "rows_with_residual": 0,
            "max_n_candidates": 0,
            "blockers": set(),
        }
        for kind in TARGET_KINDS
    }
    with SEAMS.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != SEAM_HEADER:
            raise SystemExit(
                f"seams header is {reader.fieldnames}, expected {SEAM_HEADER}"
            )
        for row in reader:
            kind = row["f1_kind"]
            census[kind] += 1
            if kind not in acc:
                continue
            a = acc[kind]
            a["seams"] += 1
            a["files"].add(row["sha256"])
            a["faces"].add(row["face_id"])
            a["surfaces"].add(row["surface_id"])
            a["edges"].add((row["sha256"], row["edge_id"]))
            a["evaluable"] += row["evaluable"] == "1"
            a["exact"] += row["exact"] == "1"
            a["rows_with_residual"] += bool(row["residual"])
            a["max_n_candidates"] = max(a["max_n_candidates"], int(row["n_candidates"]))
            a["blockers"].add(row["blocker"])
    values: dict[tuple[str, str], str] = {}
    for kind in TARGET_KINDS:
        a = acc[kind]
        if len(a["blockers"]) != 1:
            raise SystemExit(
                f"kind {kind}: expected one blocker, got {sorted(a['blockers'])}"
            )
        recomputed = {
            "kind": kind,
            "seams": str(a["seams"]),
            "files": str(len(a["files"])),
            "faces": str(len(a["faces"])),
            "surfaces": str(len(a["surfaces"])),
            "edges": str(len(a["edges"])),
            "evaluable": str(a["evaluable"]),
            "exact": str(a["exact"]),
            "rows_with_residual": str(a["rows_with_residual"]),
            "max_n_candidates": str(a["max_n_candidates"]),
            "blocker": next(iter(a["blockers"])),
            "verdict": "UNPROVEN-UNREFUTED" if a["evaluable"] == 0 else "TESTABLE",
        }
        for field in FIELDS:
            values[(f"kind {kind}", field)] = recomputed[field]
    return values, census


def load_checklist(path: Path) -> list[dict[str, str]]:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != ANCHOR_SHA:
        raise SystemExit(f"dyn-732 checks anchor sha256 mismatch: {path} is {digest}")
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != HEADER:
            raise SystemExit(
                f"dyn-732 checks header is {reader.fieldnames}, expected {HEADER}"
            )
        rows = list(reader)
    if [r["check_id"] for r in rows] != [f"C{i:04d}" for i in range(1, len(rows) + 1)]:
        raise SystemExit("dyn-732 check_id sequence is not contiguous from C0001")
    keys = [(r["category"], r["description"]) for r in rows]
    if len(set(keys)) != len(keys):
        raise SystemExit("dyn-732 checklist has duplicate (category, description) keys")
    return rows


def render(records: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=HEADER, lineterminator="\n")
    writer.writeheader()
    writer.writerows(records)
    return buf.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prior-csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="recompute in memory and compare with the committed --out file",
    )
    args = parser.parse_args()
    derived, census = derive()
    source = args.prior_csv or (
        COMMITTED_PRIOR if COMMITTED_PRIOR.is_file() else TMP_PRIOR
    )
    if not source.is_file():
        print(
            f"dyn-732 checks CSV not found at {source} (materialize it with git show from origin/fleet/dyn-732-dyn722-recount)"
        )
        return 2
    checklist = load_checklist(source)
    if {(r["category"], r["description"]) for r in checklist} != set(derived):
        raise SystemExit(
            "dyn-732 checklist keys do not exactly cover the derived kind-2/kind-3 fields"
        )
    records: list[dict[str, str]] = []
    for entry in checklist:
        mine = derived[(entry["category"], entry["description"])]
        records.append(
            {
                "check_id": f"C{len(records) + 1:04d}",
                "category": entry["category"],
                "description": entry["description"],
                "expected": entry["expected"],
                "observed": mine,
                "result": "MATCH"
                if entry["expected"] == mine == entry["observed"]
                else "MISMATCH",
            }
        )
    text = render(records)
    if args.check:
        if not args.out.is_file() or args.out.read_text(encoding="utf-8") != text:
            print(f"check: committed {args.out} differs from recomputation")
            return 1
    else:
        args.out.write_text(text, encoding="utf-8")
    mismatches = sum(r["result"] != "MATCH" for r in records)
    print(
        "seam kinds: "
        + ", ".join(f"{k}={census[k]}" for k in sorted(census))
        + f" total={sum(census.values())}"
    )
    for kind in TARGET_KINDS:
        print(
            f"kind {kind}: seams={derived[(f'kind {kind}', 'seams')]} evaluable={derived[(f'kind {kind}', 'evaluable')]} exact={derived[(f'kind {kind}', 'exact')]} blocker={derived[(f'kind {kind}', 'blocker')]} verdict={derived[(f'kind {kind}', 'verdict')]}"
        )
    prior = Counter(r["result"] for r in checklist)
    print(
        f"dyn732 checklist: rows={len(checklist)} MATCH={prior['MATCH']} MISMATCH={prior['MISMATCH']}"
    )
    print(
        f"checks={len(records)} matches={len(records) - mismatches} mismatches={mismatches}"
    )
    for r in records:
        if r["result"] != "MATCH":
            print(
                f"  {r['check_id']} {r['category']}: {r['description']} expected={r['expected']} observed={r['observed']}"
            )
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())
