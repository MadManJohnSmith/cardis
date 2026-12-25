"""dyn-933: the STEP file of the solid that the E5 store describes (#1281).

Three steps, because the machine that has the parts can be one without OCCT:

1. ``--corpus-root C --out D`` writes each Dev part that dyn-938 does not have as
   exact with :func:`catpart.brep.stored_solid.stored_solid_step`.  ``D`` gets a
   STEP file for each part, and one line in ``jobs.jsonl`` with its mesh and its
   declared volume tolerance.
2. ``--validate D`` runs the official validator on those lines, with the Python
   that ``exact_step_validate`` finds for OCCT, and writes ``results.jsonl``.
3. ``--results D`` makes the table of the note.

``--check`` reads the table alone: it applies the rules of the metric to the
numbers of each row again.

Usage::

    python scripts/triage/build_dyn933_stored_solids.py --check
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts" / "triage")]

DATA = ROOT / "docs" / "evidence" / "data"
PARTS = DATA / "dyn938-dev-parts.csv"
OUT = DATA / "dyn-933-stored-solids.csv"
FIELDS = (
    "sha256",
    "local_path",
    "before",
    "store",
    "solids",
    "faces",
    "result",
    "rule2_ok",
    "max_vertex_dist_mm",
    "rel_volume_err",
    "volume_tol_rel",
)
MAX_DIST_MM = 1e-3


def _read(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _before(part: dict) -> str:
    """Why dyn-938 has no exact STEP: the first word of its refusal."""
    return part["refusal"].split(":")[0] or part["primary_cause"] or part["status"]


def write_part(job: tuple[str, str, dict]) -> dict:
    from catpart.brep.stored_solid import stored_solid_step
    from catpart.geometry.errors import ExportError
    from catpart.geometry.export import export_mesh_with_faces
    from catpart.stream_pieces import in_one_piece

    corpus, out, part = job
    row = {"sha256": part["sha256"], "store": "missing"}
    path = Path(corpus) / part["local_path"]
    if not path.is_file():
        return row
    data = in_one_piece(path.read_bytes())
    try:
        _summary, vertices, triangles, groups = export_mesh_with_faces(data)
    except ExportError:
        return {**row, "store": "no-mesh"}
    export = stored_solid_step(data, vertices, groups, part["sha256"][:12])
    if export.refusal is not None:
        return {**row, "store": export.refusal.removeprefix("stored-solid: ")}
    step = Path(out) / f"{part['sha256'][:12]}.stp"
    step.write_text(export.step_text, encoding="utf-8")
    return {
        **row,
        "store": "written",
        "step": step.name,
        "vertices": [list(map(float, vertex)) for vertex in vertices],
        "triangles": [list(map(int, triangle[:3])) for triangle in triangles],
        "chord_tol": export.chord_vol_tol_rel,
    }


def write(corpus: Path, out: Path, jobs: int) -> None:
    out.mkdir(parents=True, exist_ok=True)
    parts = [part for part in _read(PARTS) if part["status"] != "exact_ok"]
    with (
        Pool(jobs, maxtasksperchild=20) as pool,
        (out / "jobs.jsonl").open("w", encoding="utf-8") as handle,
    ):
        for row in pool.imap_unordered(write_part, [(str(corpus), str(out), p) for p in parts]):
            handle.write(json.dumps(row) + "\n")


def validate(out: Path) -> None:
    import dataclasses

    import exact_step_validate as esv

    with (
        esv.PersistentOCCTValidator() as validator,
        (out / "jobs.jsonl").open(encoding="utf-8") as jobs,
        (out / "results.jsonl").open("w", encoding="utf-8") as results,
    ):
        for line in jobs:
            job = json.loads(line)
            if job["store"] != "written":
                continue
            found = esv.validate_exact_step(
                validator,
                out / job["step"],
                vertices=job["vertices"],
                triangles=job["triangles"],
                chord_tol=job["chord_tol"],
            )
            row = {**dataclasses.asdict(found), "sha256": job["sha256"]}
            results.write(json.dumps(row, default=str) + "\n")
            results.flush()


def table(out: Path) -> None:
    stores, found = {}, {}
    with (out / "jobs.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            stores[row["sha256"]] = row["store"]
    with (out / "results.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            found[row["sha256"]] = row
    rows = []
    for part in _read(PARTS):
        if part["status"] == "exact_ok":
            continue
        row = found.get(part["sha256"], {})
        refusal = row.get("refusal") or ""
        rows.append(
            {
                "sha256": part["sha256"],
                "local_path": part["local_path"],
                "before": _before(part),
                "store": stores[part["sha256"]],
                "solids": row.get("n_solids"),
                "faces": row.get("n_faces"),
                "result": "ok" if row.get("ok") else refusal.split(":")[0],
                "rule2_ok": row.get("rule2_ok"),
                **{name: row.get(name) for name in FIELDS[-3:]},
            }
        )
    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, FIELDS, restval="", lineterminator="\n")
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda row: row["sha256"]))


def check() -> int:
    rows = _read(OUT)
    bad = []
    for row in rows:
        exact = (
            row["store"] == "written"
            and row["rule2_ok"] == "True"
            and bool(row["max_vertex_dist_mm"])
            and float(row["max_vertex_dist_mm"]) <= MAX_DIST_MM
            and float(row["rel_volume_err"]) <= float(row["volume_tol_rel"])
        )
        if exact != (row["result"] == "ok"):
            bad.append(f"{row['sha256'][:12]}: {row['result'] or 'no result'} does not follow")
        if (row["store"] == "written") != bool(row["result"]):
            bad.append(f"{row['sha256'][:12]}: a file and a result go together")
    print(f"{len(rows)} parts that dyn-938 does not have as exact")
    for name in ("store", "result"):
        print(f"{name}: {dict(Counter(row[name] for row in rows if row[name]).most_common())}")
    exact = Counter(row["before"] for row in rows if row["result"] == "ok")
    print(f"exact now, by the cause before: {dict(exact.most_common())}")
    print("\n".join(bad), end="\n" if bad else "")
    return 1 if bad else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--validate", type=Path)
    parser.add_argument("--results", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    if args.corpus_root and args.out:
        write(args.corpus_root, args.out, args.jobs)
        return 0
    if args.validate:
        validate(args.validate)
        return 0
    if args.results:
        table(args.results)
    elif not args.check:
        parser.error("one of --check, --results, --validate, or --corpus-root with --out")
    return check()


if __name__ == "__main__":
    raise SystemExit(main())
