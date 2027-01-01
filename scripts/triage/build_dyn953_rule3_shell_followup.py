#!/usr/bin/env python3
"""dyn-953: the dyn-942 Rule 3 parts and the dyn-941 parts with a stored solid.

``build --root DIR [--part SHA12 ...]`` runs the official exact runner and the
emitter on each part found under ``DIR`` (manifest ``local_path``, hash
checked) with the code of this checkout, and replaces the rows of that part and
commit in the CSV.  It needs the parts and OCCT.  ``--check`` needs neither.
Dev only.
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
OUT = ROOT / "docs" / "evidence" / "data" / "dyn-953-rule3-shell-followup.csv"
COHORTS = {
    "dyn-942": (
        "1d1dfa2ab283",
        "24173b9c1a4a",
        "5983e0b638d3",
        "c807a7adb074",
        "f826165a255c",
        "fb489a7efbfd",
    ),
    "dyn-941": ("c7697f19d643", "f2096cf22029", "f3bf7fb88aa3", "4e6b486b9e25"),
}
FIELDS = (
    "sha12",
    "cohort",
    "commit",
    "status",
    "refusal",
    "rel_volume_err",
    "volume_tol_rel",
    "stored_solid",
    "mesh_triangles",
    "mesh_boundary_edges",
    "mesh_z_extent_mm",
)


def _manifest() -> dict[str, dict[str, str]]:
    with MANIFEST.open(newline="") as handle:
        return {row["sha256"][:12]: row for row in csv.DictReader(handle)}


def _read() -> list[dict[str, str]]:
    if not OUT.is_file():
        return []
    with OUT.open(newline="") as handle:
        return list(csv.DictReader(handle))


def _run(entry: dict[str, str], root: Path) -> dict[str, object]:
    with tempfile.TemporaryDirectory() as out:
        manifest, result = Path(out) / "one.csv", Path(out) / "one.jsonl"
        with manifest.open("w", newline="") as handle:
            writer = csv.DictWriter(handle, list(entry), lineterminator="\n")
            writer.writeheader()
            writer.writerow(entry)
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "scripts/triage/exact_step_corpus_run.py"),
                *("--manifest", str(manifest), "--corpus-root", str(root)),
                *("--split", "dev", "--out-jsonl", str(result)),
                *("--emitter", "exact_step_emitter:emit_exact_step"),
                *("--part-timeout-s", "300"),
            ],
            check=True,
            capture_output=True,
        )
        return json.loads(result.read_text())


def _row(sha12: str, cohort: str, commit: str, root: Path) -> dict[str, object]:
    sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts" / "triage")]
    from exact_step_emitter import emit_exact_step

    entry = _manifest()[sha12]
    path = root / entry["local_path"]
    if entry["split"] != "dev":
        raise SystemExit(f"{sha12}: not a Dev part")
    if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
        raise SystemExit(f"{sha12}: hash differs from the manifest")
    report = _run(entry, root)
    export, vertices, triangles = emit_exact_step(path)
    edges = collections.Counter(
        tuple(sorted((t[i], t[(i + 1) % 3]))) for t in triangles for i in range(3)
    )
    heights = [v[2] for v in vertices]
    stored = (export.metadata.get(key) for key in ("stored_solids", "framed_solids"))
    return {
        "sha12": sha12,
        "cohort": cohort,
        "commit": commit,
        "status": report["status"],
        "refusal": report.get("refusal") or "",
        "rel_volume_err": report.get("rel_volume_err") or "",
        "volume_tol_rel": report.get("volume_tol_rel") or "",
        "stored_solid": "; ".join(str(s) for s in stored if s),
        "mesh_triangles": len(triangles),
        "mesh_boundary_edges": sum(n == 1 for n in edges.values()),
        "mesh_z_extent_mm": f"{max(heights) - min(heights):.6g}",
    }


def build(root: Path, parts: list[str]) -> int:
    commit = subprocess.run(
        ["git", "rev-parse", "--short=8", "HEAD"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    cohort = {sha12: name for name, ids in COHORTS.items() for sha12 in ids}
    rows = _read()
    for sha12 in parts or list(cohort):
        row = _row(sha12, cohort[sha12], commit, root)
        rows = [r for r in rows if (r["sha12"], r["commit"]) != (sha12, commit)]
        rows.append(row)
    rows.sort(key=lambda r: (r["cohort"], r["sha12"], r["commit"]))
    with OUT.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return 0


def check() -> int:
    manifest = _manifest()
    rows = _read()
    problems = []
    cohort = {sha12: name for name, ids in COHORTS.items() for sha12 in ids}
    missing = set(cohort) - {r["sha12"] for r in rows}
    if missing:
        problems.append(f"no row for {sorted(missing)}")
    for row in rows:
        sha12 = row["sha12"]
        if cohort.get(sha12) != row["cohort"] or manifest[sha12]["split"] != "dev":
            problems.append(f"{sha12}: not a Dev part of {row['cohort']}")
        if row["status"] == "exact_ok":
            if not float(row["rel_volume_err"]) <= float(row["volume_tol_rel"]):
                problems.append(f"{sha12}: exact_ok outside its volume tolerance")
        elif not row["refusal"]:
            problems.append(f"{sha12}: not exact and no refusal")
    for problem in problems:
        print(f"FAIL {problem}")
    print(f"build_dyn953_rule3_shell_followup: {len(rows)} rows, {len(problems)} problems")
    return 1 if problems else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", choices=["build"])
    parser.add_argument("--root", type=Path)
    parser.add_argument("--part", action="append", default=[])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        return check()
    if args.command != "build" or not args.root:
        parser.error("use --check, or build --root DIR")
    return build(args.root, args.part)


if __name__ == "__main__":
    raise SystemExit(main())
