#!/usr/bin/env python3
"""dyn-974: why each Dev part is not ``quality`` complete in L2.

Without options, rewrite the table of the note from the committed CSV;
``--check`` fails when they differ.  ``--measure ROOT`` rebuilds the CSV from
the corpus under ROOT (run with the tree's ``src`` on ``PYTHONPATH``); a part
whose file is not there keeps its row of the accepted fitness run.
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import multiprocessing
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CSV = ROOT / "docs/evidence/data/dyn-974-l2-quality-reasons.csv"
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-974-l2-quality-reasons.md"
REPORT = ROOT / "fitness/reports/20261226T015858Z-7b6820.json"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
FIELDS = ["sha12", "source", "status", "dup_pin_loops", "grid_meshes", "declined", "error_class"]
BEGIN, END = "<!-- dyn-974:table:begin -->", "<!-- dyn-974:table:end -->"


def row_of(sha12, source, quality, error=""):
    quality = quality or {}
    declined = quality.get("declined") or {}
    return {
        "sha12": sha12,
        "source": source,
        "status": quality.get("status") or "no-mesh",
        "dup_pin_loops": quality.get("dup_pin_loops", 0),
        "grid_meshes": quality.get("inferred_grid_meshes", 0),
        "declined": ";".join(f"{k}={v}" for k, v in sorted(declined.items())),
        "error_class": error,
    }


def measure_one(job):
    from catpart.geometry.export import ExportError, build_export

    sha12, path = job
    with tempfile.TemporaryDirectory() as tmp:
        try:
            summary = build_export(path, Path(tmp) / "out.ply")
        except ExportError as exc:
            return row_of(sha12, "measured", None, exc.error_class)
    return row_of(sha12, "measured", summary["quality"])


def measure(corpus_root: Path) -> None:
    with MANIFEST.open(newline="") as handle:
        parts = [r for r in csv.DictReader(handle) if r["split"] == "dev" and r["kind"] == "part"]
    old = {f["sha256"]: f.get("l2") or {} for f in json.loads(REPORT.read_text())["files"]}
    jobs, rows = [], []
    for part in parts:
        sha12, path = part["sha256"][:12], corpus_root / part["local_path"]
        if path.is_file():
            jobs.append((sha12, path))
        else:
            l2 = old[part["sha256"]]
            passed = l2.get("status") == "pass"
            rows.append(row_of(sha12, "run-20261226", l2.get("quality") if passed else None,
                               "" if passed else l2.get("error_class") or "failed-check"))
    with multiprocessing.Pool(3, maxtasksperchild=4) as pool:
        rows += pool.map(measure_one, jobs, chunksize=1)
    with CSV.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda r: r["sha12"]))


def reason(row) -> str:
    if row["status"] == "no-mesh":
        return "no mesh (an L2 failure)"
    if row["status"] == "complete":
        return "complete"
    inferred = int(row["dup_pin_loops"]) or int(row["grid_meshes"])
    if row["declined"]:
        return "declined geometry and inferred welds" if inferred else "declined geometry only"
    return "inferred welds only"


def table() -> str:
    with CSV.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    sources = ["measured", "run-20261226"]
    counts = collections.Counter((reason(r), r["source"]) for r in rows)
    order = ["complete", "inferred welds only", "declined geometry and inferred welds",
             "declined geometry only", "no mesh (an L2 failure)"]
    out = ["| class | measured here | not fetched, from the accepted run | all |", "|---|---:|---:|---:|"]
    for name in order:
        a, b = (counts[(name, s)] for s in sources)
        out.append(f"| {name} | {a} | {b} | {a + b} |")
    a, b = (sum(counts[(n, s)] for n in order) for s in sources)
    out.append(f"| **total** | **{a}** | **{b}** | **{a + b}** |")
    declined = collections.Counter()
    for r in rows:
        if r["source"] == "measured":
            declined.update(item.split("=")[0] for item in r["declined"].split(";") if item)
    out += ["", "Declined classes on the measured parts (a part can have several):", "",
            "| warning class | parts |", "|---|---:|"]
    out += [f"| `{k}` | {v} |" for k, v in sorted(declined.items(), key=lambda kv: (-kv[1], kv[0]))]
    loops = sum(int(r["dup_pin_loops"]) for r in rows if r["source"] == "measured")
    out += ["", f"Welded loops on the measured parts: {loops}."]
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--measure", type=Path)
    args = parser.parse_args()
    if args.measure:
        measure(args.measure)
    text = NOTE.read_text()
    head, rest = text.split(BEGIN)
    new = f"{head}{BEGIN}\n{table()}\n{END}{rest.split(END)[1]}"
    if args.check:
        if new != text:
            print("dyn-974: note differs from the CSV", file=sys.stderr)
            return 1
        print("dyn-974: ok")
        return 0
    NOTE.write_text(new)
    return 0


if __name__ == "__main__":
    sys.exit(main())
