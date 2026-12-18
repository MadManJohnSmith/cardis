#!/usr/bin/env python3
"""Build the dyn-814 template library index (issue #894, prep for #87).

Picks 20 small Dev CATParts that carry a pad, a pocket or a hole, as seen
by the typed spec-tree decoder (``catpart.parametric.scan_spec_tree``), and
writes one CSV row per part: sha256, manifest path, size, feature-name
items per type, decoded parameter names and a generated description.  No
binary is written or committed: the CSV names each part by its sha256, and the bytes
stay in the corpus (resolve a row with ``grep ^<sha256>
manifests/corpus-manifest.csv``).

Selection rule (deterministic; the note gives the reasons):

1. Manifest rows are filtered to ``split == dev`` and ``kind == part``
   before any path is built; no held-out file is opened (ADR-0005).
2. A part is known-good when the last accepted fitness run
   (``fitness/reports/20261212T020324Z-9a461f.json``) classifies it L1
   ``clean`` with L2 ``pass``.
3. The file's sha256 must equal the manifest's (a changed file is skipped).
4. A part covers a feature type when both hold: a decoded feature item has
   that type by name (``Pad``, ``Pad.1``, ``Pad1``), and a decoded parameter
   name of the type's family is present (``Prism_`` for pad and pocket,
   ``Hole_`` for hole).
5. Round-robin over the types in the order pad, pocket, hole: each turn
   takes the smallest (``size_bytes``, then ``sha256``) covering part not
   yet chosen, until 20 parts are chosen.

Run::

    python scripts/triage/build_dyn814_template_library_index.py --corpus-root DIR

``DIR`` is the corpus root that contains ``corpus/...`` (the manifest's
``local_path``).  The script prints the eligible count per type.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.parametric import KIND_FEATURE, scan_spec_tree  # noqa: E402

MANIFEST = ROOT / "manifests/corpus-manifest.csv"
FITNESS_RUN = "20261212T020324Z-9a461f"
FITNESS_REPORT = ROOT / "fitness/reports" / f"{FITNESS_RUN}.json"
CSV_PATH = ROOT / "docs/evidence/data/dyn-814-template-library-index.csv"

TARGET = 20
#: Feature type (by decoded feature name) -> decoded parameter-name prefix
#: of its family.  Pad and pocket share the prism family.
FAMILIES = {"Pad": "Prism_", "Pocket": "Prism_", "Hole": "Hole_"}
ORDER = ("Pad", "Pocket", "Hole")

COLUMNS = (
    "rank",
    "sha256",
    "repo",
    "path",
    "size_bytes",
    "detected_version",
    "picked_for",
    "feature_types",
    "feature_items",
    "parameter_names",
    "fitness_run",
    "l1_classification",
    "l2_status",
    "description",
)


def feature_type(name: str) -> str:
    """``Pad.1`` / ``Pad1`` / ``Pad`` -> ``Pad`` (the decoder's feature law)."""
    return name.split(".")[0].rstrip("0123456789")


def known_good() -> dict[str, tuple[str, str]]:
    """Dev CATPart sha256 -> (L1 classification, L2 status) for clean + pass."""
    report = json.loads(FITNESS_REPORT.read_text(encoding="utf-8"))
    assert report["run_id"] == FITNESS_RUN and report["accepted"] is True
    good: dict[str, tuple[str, str]] = {}
    for row in report["files"]:
        if row["split"] != "dev" or row["kind"] != "part":
            continue
        l2 = (row.get("l2") or {}).get("status")
        if row["classification"] == "clean" and l2 == "pass":
            good[row["sha256"]] = (row["classification"], l2)
    return good


def dev_parts() -> list[dict[str, str]]:
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["split"] == "dev" and r["kind"] == "part"]
    return sorted(rows, key=lambda r: (int(r["size_bytes"]), r["sha256"]))


def describe(row: dict[str, str], counts: Counter, params: list[str], covers: list[str]) -> str:
    kb = int(row["size_bytes"]) / 1024
    release = row["detected_version"]
    version = release[:5] if release.startswith("V5R") else "release-unknown"
    feats = ", ".join(f"{t} x{counts[t]}" for t in sorted(counts))
    family = sorted({p for p in params if any(p.startswith(FAMILIES[t]) for t in covers)})
    return (
        f"{version} part, {kb:.0f} KiB, {Path(row['path']).name}: "
        f"feature names {feats}; covers {'/'.join(t.lower() for t in covers)} "
        f"by name and by decoded {', '.join(family)}"
    )


def scan(corpus_root: Path, good: dict[str, tuple[str, str]], by_name: Counter) -> list[dict]:
    """Every known-good Dev part with its coverage, smallest first.

    ``by_name`` receives, per type, the known-good parts that carry the
    feature name whether or not a family parameter was decoded.
    """
    out: list[dict] = []
    for row in dev_parts():
        if row["sha256"] not in good:
            continue
        data = (corpus_root / row["local_path"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            print(f"skip {row['sha256'][:12]}: sha256 differs from the manifest", file=sys.stderr)
            continue
        tree = scan_spec_tree(data)
        del data
        counts = Counter(feature_type(i.name) for i in tree if i.kind == KIND_FEATURE)
        params = sorted({i.name for i in tree.parameters()})
        by_name.update(t for t in ORDER if counts[t])
        covers = [
            t for t in ORDER
            if counts[t] and any(p.startswith(FAMILIES[t]) for p in params)
        ]
        if covers:
            out.append({"row": row, "counts": counts, "params": params, "covers": covers})
    return out


def select(candidates: list[dict]) -> list[tuple[str, dict]]:
    chosen: list[tuple[str, dict]] = []
    taken: set[str] = set()
    pools = {t: [c for c in candidates if t in c["covers"]] for t in ORDER}
    while len(chosen) < TARGET:
        progressed = False
        for t in ORDER:
            if len(chosen) == TARGET:
                break
            pick = next((c for c in pools[t] if c["row"]["sha256"] not in taken), None)
            if pick is None:
                continue
            taken.add(pick["row"]["sha256"])
            chosen.append((t, pick))
            progressed = True
        if not progressed:
            raise SystemExit(f"only {len(chosen)} eligible parts")
    return chosen


def render(chosen: list[tuple[str, dict]], good: dict[str, tuple[str, str]]) -> list[dict[str, str]]:
    rows = []
    for rank, (picked_for, c) in enumerate(chosen, 1):
        row = c["row"]
        l1, l2 = good[row["sha256"]]
        rows.append({
            "rank": str(rank),
            "sha256": row["sha256"],
            "repo": row["repo"],
            "path": row["path"],
            "size_bytes": row["size_bytes"],
            "detected_version": row["detected_version"],
            "picked_for": picked_for.lower(),
            "feature_types": ";".join(t.lower() for t in c["covers"]),
            "feature_items": ";".join(f"{t}:{c['counts'][t]}" for t in sorted(c["counts"])),
            "parameter_names": ";".join(c["params"]),
            "fitness_run": FITNESS_RUN,
            "l1_classification": l1,
            "l2_status": l2,
            "description": describe(row, c["counts"], c["params"], c["covers"]),
        })
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=CSV_PATH)
    args = parser.parse_args(argv)

    good = known_good()
    print(f"known-good dev parts (L1 clean, L2 pass in {FITNESS_RUN}): {len(good)}")
    by_name: Counter = Counter()
    candidates = scan(args.corpus_root, good, by_name)
    for t in ORDER:
        eligible = sum(t in c["covers"] for c in candidates)
        print(f"{t.lower()}: {by_name[t]} by name, {eligible} by name and family parameter")
    rows = render(select(candidates), good)
    with args.out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    covered = Counter(t for r in rows for t in r["feature_types"].split(";"))
    print(f"wrote {len(rows)} rows to {args.out.relative_to(ROOT) if args.out.is_relative_to(ROOT) else args.out}")
    print("rows covering each type: " + ", ".join(f"{t.lower()} {covered[t.lower()]}" for t in ORDER))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
