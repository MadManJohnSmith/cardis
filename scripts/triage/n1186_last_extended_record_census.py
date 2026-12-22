#!/usr/bin/env python3
"""Which Dev parts have a long facet record that ends on no header (dyn-889, #1186).

For every ``split=dev``, ``kind=part`` row of the manifest whose file is
under ``--corpus-root`` with the manifest's sha256, export the mesh and list
the multi-primitive records that only the content rule of
``composite.parse_extended_facet_records`` accepts.  When there is one,
export again with that rule off and score both meshes with the L2 gate of
the fitness runner.

Writes ``dyn-889-last-extended-record.csv`` (one row per Dev part).  A part
that is missing or whose bytes differ from the manifest is listed with
status ``missing`` / ``other-bytes`` and is not read further.

Usage::

    PYTHONPATH=src python3 scripts/triage/n1186_last_extended_record_census.py \\
        --corpus-root <root> [--out <csv>] [--jobs 4]
    python3 scripts/triage/n1186_last_extended_record_census.py --check

``--check`` needs no corpus: it counts the committed rows and refuses a part
that stops passing L2, gains open edges or loses triangles.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.fitness.runner import _score_export  # noqa: E402
from catpart.geometry import composite, export  # noqa: E402
from catpart.geometry.errors import ExportError  # noqa: E402

MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
OUT = ROOT / "docs" / "evidence" / "data" / "dyn-889-last-extended-record.csv"
ARM = ("l2", "error_class", "vertices", "triangles", "open_edges")
FIELDS = (
    "sha256",
    "local_path",
    "status",
    "records",
    "marker",
    "refs",
    "without_rule",
    "next_bytes",
    *(f"before_{name}" for name in ARM),
    *(f"after_{name}" for name in ARM),
)


def measure(data) -> dict:
    """The L2 score of one export."""
    try:
        summary = export._export_data(data)[0]
    except ExportError as exc:
        return {"l2": "fail", "error_class": exc.error_class}
    except Exception as exc:  # noqa: BLE001 - one part must not stop the census
        return {"l2": "fail", "error_class": f"crash:{type(exc).__name__}"}
    score = _score_export(summary)
    return {
        "l2": score["status"],
        "vertices": score["vertex_count"],
        "triangles": score["triangle_count"],
        "open_edges": score["mesh"]["boundary_edge_count"],
    }


def rule_off():
    """Without the content rule: no reading keeps its loops on the plane.

    ``composite`` calls ``loop_plane_penalty`` only from that rule; the width
    vote calls its own.
    """
    return mock.patch.object(composite, "loop_plane_penalty", lambda *args: 1)


def census_row(job: tuple[str, dict]) -> dict:
    root, part = job
    row = {"sha256": part["sha256"], "local_path": part["local_path"]}
    path = Path(root) / part["local_path"]
    if not path.is_file():
        return {**row, "status": "missing"}
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != part["sha256"]:
        return {**row, "status": "other-bytes"}
    found = {}
    read = composite.parse_extended_facet_records

    def spy(store, lo, hi, *args, **kwargs):
        records, candidates = read(store, lo, hi, *args, **kwargs)
        with rule_off():
            before = read(store, lo, hi, *args, **kwargs)[0]
        known = {tuple(r.refs) for r in before}
        width = {r.offset: r.width for r in before}
        # The refs name a record: two routes can try one store, and without
        # the rule the same header can still be read with other refs.
        for r in records:
            if tuple(r.refs) not in known:
                found[tuple(r.refs)] = (
                    r.marker,
                    len(r.refs),
                    f"read-at-{width[r.offset]}-byte"
                    if r.offset in width
                    else "dropped",
                    bytes(store[r.end : r.end + 8]),
                )
        return records, candidates

    with mock.patch.object(composite, "parse_extended_facet_records", spy):
        after = measure(data)
    if not found:
        return {**row, "status": "no-such-record"}
    with rule_off():
        before = measure(data)
    return {
        **row,
        "status": "read" if before != after else "read-same-mesh",
        "records": len(found),
        "marker": " ".join(f"{marker:#04x}" for marker, *_ in found.values()),
        "refs": " ".join(str(refs) for _, refs, *_ in found.values()),
        "without_rule": " ".join(was for _, _, was, _ in found.values()),
        "next_bytes": " ".join(after_it.hex() for *_, after_it in found.values()),
        **{f"before_{name}": before.get(name, "") for name in ARM},
        **{f"after_{name}": after.get(name, "") for name in ARM},
    }


def check(path: Path = OUT) -> int:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    bad = [
        f"{row['sha256'][:12]}: worse with the rule"
        for row in rows
        if row["records"]
        and (
            (row["before_l2"] == "pass" and row["after_l2"] != "pass")
            or int(row["before_open_edges"]) < int(row["after_open_edges"])
            or int(row["before_triangles"]) > int(row["after_triangles"])
        )
    ]
    print(
        f"{len(rows)} parts: {dict(sorted(Counter(row['status'] for row in rows).items()))}"
    )
    print("\n".join(bad), end="\n" if bad else "")
    return 1 if bad else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    if args.check:
        return check()
    if args.corpus_root is None:
        parser.error("--corpus-root is needed without --check")
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        parts = [
            row
            for row in csv.DictReader(handle)
            if row["split"] == "dev" and row["kind"] == "part"
        ]
    parts.sort(key=lambda row: int(row["size_bytes"]))
    rows = []
    with ProcessPoolExecutor(args.jobs) as pool:
        jobs = [(str(args.corpus_root), part) for part in parts]
        for done, row in enumerate(pool.map(census_row, jobs), 1):
            rows.append(row)
            if done % 100 == 0:
                print(f"{done}/{len(parts)}", file=sys.stderr, flush=True)
    rows.sort(key=lambda row: row["sha256"])
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, FIELDS, restval="", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return check(args.out)


if __name__ == "__main__":
    raise SystemExit(main())
