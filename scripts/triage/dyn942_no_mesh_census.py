#!/usr/bin/env python3
"""dyn-942: what the Dev parts that end in ``export-failed`` still hold.

Population: the parts of issue #881 (the committed 2026-12-19 CSV) and the
parts in :data:`ALSO`, which fail the same way and were not in that list.
Dev only.

``build --root DIR [--root DIR ...]`` reads each part under the first root
that has it (manifest ``local_path``, hash checked) and writes the CSV.  A
part that now has a mesh is emitted and validated, which needs OCCT.
``--check`` needs no part: it checks the committed CSV against the manifest
and the issue list.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
ISSUE_LIST = DATA / "dyn-881-n480-export-failed-l2-exact-side.csv"
OUT = DATA / "dyn-942-no-mesh-census.csv"
ALSO = (
    "01bd888df54c",
    "05fe6c233d50",
    "3b9452edecb4",
    "550e4e2673be",
    "ca047ae9ad9e",
    "cab3b6f2e49a",
    "d6aa6e71a25e",
    "e2e24efd2331",
)
CAUSES = ("missing-geometry-store", "empty-geometry-store")
OUTCOMES = (*CAUSES, "exact_ok", "validation_failed", "emitter_refused")
FIELDS = (
    "sha256",
    "in_issue_881",
    "outcome",
    "catia_binary",
    "store_body_bytes",
    "store_records",
    "store_solid_bodies",
    "framed_records",
    "framed_solid_bodies",
    "framed_curved_surfaces",
    "stored_curved_surfaces",
    "rel_volume_err",
)


def _listed() -> set[str]:
    with ISSUE_LIST.open(newline="") as handle:
        return {row["sha12"] for row in csv.DictReader(handle)}


def _manifest() -> dict[str, dict[str, str]]:
    with MANIFEST.open(newline="") as handle:
        return {row["sha256"][:12]: row for row in csv.DictReader(handle)}


def _emit(entry: dict[str, str], root: Path) -> tuple[str, str]:
    """The official runner's verdict, and the volume error of a Rule 3 failure.

    Not ``exact_step_emitter.py --validate``: it checks a curved part against
    the planar volume tolerance, so it fails parts that the runner passes.
    """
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
                "--manifest",
                str(manifest),
                "--corpus-root",
                str(root),
                "--split",
                "dev",
                "--out-jsonl",
                str(result),
                "--emitter",
                "exact_step_emitter:emit_exact_step",
                "--part-timeout-s",
                "300",
            ],
            check=True,
            capture_output=True,
            timeout=900,
        )
        report = json.loads(result.read_text())
    status = report["status"]
    if status == "exact_ok":
        return status, ""
    if status not in OUTCOMES:
        raise SystemExit(f"{entry['sha256'][:12]}: {status}: {report.get('refusal')}")
    if status == "emitter_refused":
        return status, ""
    return status, str(report.get("rel_volume_err") or "")


def _row(entry: dict[str, str], root: Path, listed: bool) -> dict[str, object]:
    from catpart.brep.facet_repair import read_e5_surfaces
    from catpart.brep.framed_solid import read_framed_records
    from catpart.brep.framed_sweeps import stored_sweep_surfaces
    from catpart.brep.stored_extrusions import read_stored_extrusions
    from catpart.brep.stored_revolutions import read_stored_revolutions
    from catpart.brep.stored_spindles import read_stored_spindles
    from catpart.brep.stored_solid import (
        CONE,
        CYLINDER,
        EXTRUSION,
        FILLET,
        NURBS,
        REVOLUTION,
        RULED,
        SPHERE,
        TORUS,
        Store,
    )
    from catpart.brep.stored_surfaces import read_stored_surfaces
    from catpart.brep.stored_topology import read_records
    from catpart.geometry.export import ExportError, export_mesh_with_faces
    from catpart.stream_pieces import in_one_piece

    data = (root / entry["local_path"]).read_bytes()
    whole = in_one_piece(data)
    row: dict[str, object] = dict.fromkeys(FIELDS, "")
    row.update(
        sha256=hashlib.sha256(data).hexdigest(),
        in_issue_881=int(listed),
        catia_binary=int(data.startswith(b"V5_CFV2")),
    )
    try:
        export_mesh_with_faces(whole)
    except ExportError as exc:
        row["outcome"] = str(exc).split(":", 1)[0]
        body = re.search(r"body=(\d+)", str(exc))
        records = read_records(data) or {}
        framed = read_framed_records(whole) or {}
        curved = {
            CYLINDER,
            CONE,
            SPHERE,
            TORUS,
            NURBS,
            FILLET,
            RULED,
            EXTRUSION,
            REVOLUTION,
        }
        readers = (
            read_stored_surfaces,
            stored_sweep_surfaces,
            read_stored_extrusions,
            read_stored_revolutions,
            read_stored_spindles,
        )
        row.update(
            store_body_bytes=body.group(1) if body else "",
            store_records=len(records),
            store_solid_bodies=len(Store(records).topology.bodies()) if records else 0,
            framed_records=len(framed),
            framed_solid_bodies=len(Store(framed).topology.bodies()) if framed else 0,
            framed_curved_surfaces=sum(
                (c & 0xFF) in curved for c, _ in framed.values()
            ),
            stored_curved_surfaces=len(read_e5_surfaces(whole)[0])
            + sum(len(read(whole)) for read in readers),
        )
    else:
        row["outcome"], row["rel_volume_err"] = _emit(entry, root)
    return row


def build(roots: list[Path]) -> int:
    listed = _listed()
    manifest = _manifest()
    rows = []
    for sha12 in sorted(listed | set(ALSO)):
        entry = manifest[sha12]
        if entry["split"] != "dev":
            raise SystemExit(f"{sha12}: not a Dev part")
        root = next((r for r in roots if (r / entry["local_path"]).is_file()), None)
        if root is None:
            raise SystemExit(f"{sha12}: not under any --root")
        row = _row(entry, root, sha12 in listed)
        if row["sha256"] != entry["sha256"]:
            raise SystemExit(f"{sha12}: hash differs from the manifest")
        rows.append(row)
    with OUT.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return 0


def check() -> int:
    listed = _listed()
    manifest = _manifest()
    with OUT.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    problems = []
    if [r["sha256"][:12] for r in rows] != sorted(listed | set(ALSO)):
        problems.append("the rows are not the issue list plus ALSO")
    for row in rows:
        sha12 = row["sha256"][:12]
        entry = manifest.get(sha12, {})
        if entry.get("sha256") != row["sha256"] or entry.get("split") != "dev":
            problems.append(f"{sha12}: not this Dev part in the manifest")
        if row["in_issue_881"] != str(int(sha12 in listed)):
            problems.append(f"{sha12}: wrong in_issue_881")
        if row["outcome"] not in OUTCOMES:
            problems.append(f"{sha12}: unknown outcome {row['outcome']!r}")
        # "No solid to write" holds only while every failed part has none.
        if row["outcome"] in CAUSES and (
            row["store_solid_bodies"] != "0"
            or row["framed_solid_bodies"] != "0"
            or row["stored_curved_surfaces"] != "0"
        ):
            problems.append(f"{sha12}: a failed part holds a solid or a curved surface")
    for problem in problems:
        print(f"FAIL {problem}")
    print(f"dyn942_no_mesh_census: {len(rows)} rows, {len(problems)} problems")
    return 1 if problems else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", choices=["build"])
    parser.add_argument("--root", action="append", type=Path, default=[])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        return check()
    if args.command != "build" or not args.root:
        parser.error("use --check, or build --root DIR")
    return build(args.root)


if __name__ == "__main__":
    raise SystemExit(main())
