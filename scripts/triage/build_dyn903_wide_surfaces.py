#!/usr/bin/env python3
"""The class-0x34 surface records at wide widths, and the exact STEP they give (#1212).

    python scripts/triage/build_dyn903_wide_surfaces.py --build --corpus-root DIR \\
        --before docs/evidence/data/dyn890-dev-parts.csv --after RUNS --shape SHAPE
    python scripts/triage/build_dyn903_wide_surfaces.py --check    # no corpus

``RUNS`` has one ``<sha12>/p.jsonl`` per part, from ``exact_step_corpus_run.py``
with ``--part-timeout-s 300``.  ``SHAPE`` has one ``<sha12>.json`` of
``n1206_shape_distance.py`` per gained part.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
OUT = ROOT / "docs/evidence/data/dyn-903-wide-surface-records.csv"
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-903-wide-surface-records.md"
OK = "exact_ok"
COUNTS = ("frames", "packed", "older", "unread", "decoded")
FIELDS = (
    "sha12", "local_path", *COUNTS,
    "before", "after", "max_vertex_dist_mm", "rel_volume_err", "volume_tol_rel",
)
#: Of ``n1206_shape_distance.py``, for the gained parts.
SHAPE = ("mesh_to_solid_mm", "solid_to_mesh_mm", "control_mm", "faces_without_mesh")
FIELDS += SHAPE


def _count(job: tuple[str, str, str]) -> dict | None:
    from catpart.geometry import surface

    sha, local_path, root = job
    data = (Path(root) / local_path).read_bytes()
    frames = surface.wide_surface_frames(data)
    if not frames:
        return None
    kinds = Counter(
        "packed" if surface.parse_packed_surface(data, payload, end)
        else "older" if surface.parse_surface_head(data, payload, end)
        else "unread"
        for _start, payload, end in frames
    )
    decoded = sum(s.source_family == "wide-34" for s in surface.decode_exact_surfaces(data))
    return {
        "sha12": sha[:12], "local_path": local_path, "frames": len(frames),
        "packed": kinds["packed"], "older": kinds["older"], "unread": kinds["unread"],
        "decoded": decoded,
    }


def _status(status: str, refusal: str | None) -> str:
    if status == "emitter_refused":
        return (refusal or status).split(":")[0]
    if status == "error":
        return "timeout" if "timeout" in (refusal or "") else "error"
    return status


def build(corpus: Path, before: Path, after: Path, shape: Path, jobs: int) -> list[dict]:
    with before.open(newline="", encoding="utf-8") as handle:
        official = list(csv.DictReader(handle))
    with Pool(jobs) as pool:
        counted = pool.map(
            _count, [(r["sha256"], r["local_path"], str(corpus)) for r in official], chunksize=4
        )
    rows = []
    for old, row in zip(official, counted):
        if row is None:
            continue
        row["before"] = _status(old["status"], old["refusal"] or old["primary_cause"])
        result = after / row["sha12"] / "p.jsonl"
        new = json.loads(result.read_text(encoding="utf-8")) if result.is_file() else None
        row["after"] = _status(new["status"], new["refusal"]) if new else ""
        for field in ("max_vertex_dist_mm", "rel_volume_err", "volume_tol_rel"):
            value = new and new["status"] == OK and new[field]
            row[field] = f"{value:.3g}" if value else ""
        measured = shape / f"{row['sha12']}.json"
        found = json.loads(measured.read_text(encoding="utf-8")) if measured.is_file() else {}
        for field in SHAPE:
            row[field] = f"{found[field]:.3g}" if field in found else ""
        rows.append(row)
    return rows


def summary(rows: list[dict]) -> dict[str, int]:
    out = {f"{name} records": sum(int(r[name]) for r in rows) for name in COUNTS}
    out |= {f"{name} parts": sum(int(r[name]) > 0 for r in rows) for name in COUNTS}
    ran = [r for r in rows if r["after"]]
    out["measured"] = len(ran)
    out["gained"] = sum(r["after"] == OK != r["before"] for r in ran)
    out["lost"] = sum(r["before"] == OK != r["after"] for r in ran)
    return out


def check() -> list[str]:
    with OUT.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    failures = []
    for row in rows:
        if int(row["frames"]) != sum(int(row[k]) for k in ("packed", "older", "unread")):
            failures.append(f"{row['sha12']}: the kinds do not add up to the frames")
        if row["after"] == OK != row["before"] and not row["mesh_to_solid_mm"]:
            failures.append(f"{row['sha12']}: a gained part with no shape distance")
    total = summary(rows)
    text = NOTE.read_text(encoding="utf-8")
    table = re.findall(r"^\| `([a-z]+)`[^|]*\| ([\d,]+) \| ([\d,]+)(?: \[derived: [^\]]+\])? \|$", text, re.M)
    if {name for name, _r, _p in table} != set(COUNTS):
        failures.append("note: the table does not have the five counts")
    for name, records, parts in table:
        have = (int(records.replace(",", "")), int(parts.replace(",", "")))
        want = (total[f"{name} records"], total[f"{name} parts"])
        if have != want:
            failures.append(f"note: {name} is {have}, the CSV has {want}")
    claim = f"**{total['gained']} of the {total['measured']} parts become exact, and {total['lost']} are lost.**"
    if claim not in " ".join(text.split()):
        failures.append(f"note: it does not say {claim}")
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--before", type=Path)
    parser.add_argument("--after", type=Path)
    parser.add_argument("--shape", type=Path)
    parser.add_argument("--jobs", type=int, default=6)
    args = parser.parse_args(argv)
    if args.check:
        failures = check()
        print("\n".join(failures) or "dyn-903 --check: ok")
        return bool(failures)
    rows = build(args.corpus_root, args.before, args.after, args.shape, args.jobs)
    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(summary(rows), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
