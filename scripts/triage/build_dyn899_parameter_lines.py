#!/usr/bin/env python3
"""Exact STEP of the parts that joined strips and parameter lines can reach (#1206).

Before is the official run of ``main`` (dyn-890); after is the official runner
on this change, one ``--batch-size 1`` run per part::

    python scripts/triage/exact_step_corpus_run.py --manifest one.csv --corpus-root DIR \\
        --batch-size 1 --part-timeout-s 300 --emitter exact_step_emitter:emit_exact_step \\
        --out-jsonl after/<sha12>.jsonl
    python scripts/triage/build_dyn899_parameter_lines.py --before dyn890-dev-parts.csv \\
        --after after/ --shape shape/
    python scripts/triage/build_dyn899_parameter_lines.py --check    # no corpus

``shape/`` has one file of ``n1206_shape_distance.py`` per gained part.
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/evidence/data/dyn-899-parameter-lines.csv"
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-899-parameter-lines.md"
BEGIN = "<!-- dyn-899:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-899:result-table:end -->"
OK = "exact_ok"
FIELDS = (
    "sha12",
    "local_path",
    "before",
    "after",
    "emit_s",
    "n_faces",
    "max_vertex_dist_mm",
    "rel_volume_err",
    "volume_tol_rel",
)
SHAPE = ("mesh_to_solid_mm", "solid_to_mesh_mm", "control_mm")


def _result(status: str, refusal: str | None) -> str:
    """The refusal, without the figures of its detail, or the status."""
    if status == "emitter_refused":
        return (refusal or status).split(":")[0]
    if (refusal or status).startswith(("timeout", "error")) or status == "error":
        return "timeout" if "timeout" in f"{status} {refusal}" else "error"
    return status


def _shape(folder: Path, sha12: str) -> dict:
    path = folder / f"{sha12}.json"
    if not path.is_file():
        return dict.fromkeys(SHAPE, "")
    measured = json.loads(path.read_text(encoding="utf-8"))
    if measured["faces_without_mesh"]:
        raise SystemExit(f"{sha12}: OCCT left a face of the solid without a mesh")
    return {field: f"{measured[field]:.3g}" for field in SHAPE}


def build(before: Path, after: Path, shape: Path) -> list[dict]:
    with before.open(newline="", encoding="utf-8") as handle:
        official = {row["sha256"]: row for row in csv.DictReader(handle)}
    rows = []
    for path in sorted(after.glob("*.jsonl")):
        (part,) = (json.loads(line) for line in path.read_text().splitlines())
        old = official[part["part_id"]]
        passed = part["status"] == OK
        rows.append(
            {
                "sha12": part["part_id"][:12],
                "local_path": old["local_path"],
                "before": _result(old["status"], old["refusal"] or old["primary_cause"]),
                "after": _result(part["status"], part["refusal"]),
                "emit_s": f"{(part['emit_ms'] or 0) / 1000:.1f}",
                "n_faces": part["n_faces"],
                **{
                    field: f"{part[field]:.3g}" if passed else ""
                    for field in FIELDS[-3:]
                },
                **_shape(shape, part["part_id"][:12]),
            }
        )
    return rows


def table(rows: list[dict]) -> str:
    gained = [row for row in rows if row["before"] != OK and row["after"] == OK]
    lines = [
        f"| {len(rows)} Dev parts | parts |",
        "|---|---:|",
        f"| `exact_ok` before | {sum(row['before'] == OK for row in rows)} |",
        f"| `exact_ok` after | {sum(row['after'] == OK for row in rows)} |",
        f"| gained | {len(gained)} |",
        f"| lost | {len(lost(rows))} |",
        "| gained, and the volume check of Rule 3 cannot refuse it (tolerance of 1 or more) | "
        f"{sum(float(row['volume_tol_rel']) >= 1.0 for row in gained)}"
        " [derived: gained rows with volume_tol_rel >= 1] |",
        "",
        "| Gained part | Before | Seconds | Faces | Largest vertex distance, mm"
        " | Volume against the mesh | Volume tolerance |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    lines += [
        f"| `{row['sha12']}` | `{row['before']}` | {row['emit_s']} | {row['n_faces']}"
        f" | {row['max_vertex_dist_mm']} | {row['rel_volume_err']} | {row['volume_tol_rel']} |"
        for row in gained
    ]
    lines += [
        "",
        "| Gained part | Mesh to solid, mm | Solid to mesh, mm | Control, mm |",
        "|---|---:|---:|---:|",
    ]
    lines += [
        f"| `{row['sha12']}` | " + " | ".join(row[field] or "not measured" for field in SHAPE) + " |"
        for row in gained
    ]
    lines += ["", "| Still not exact, after | Parts |", "|---|---:|"]
    still = collections.Counter(row["after"] for row in rows if row["after"] != OK)
    lines += [f"| `{name}` | {count} |" for name, count in sorted(still.items())]
    return "\n".join(lines)


def lost(rows: list[dict]) -> list[str]:
    return [row["sha12"] for row in rows if row["before"] == OK and row["after"] != OK]


def _splice(text: str, body: str) -> str:
    head, rest = text.split(BEGIN)
    return f"{head}{BEGIN}\n{body}\n{END}{rest.split(END)[1]}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--before", type=Path)
    parser.add_argument("--after", type=Path)
    parser.add_argument("--shape", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if not args.check:
        if not (args.before and args.after and args.shape):
            parser.error("--before, --after and --shape, or --check")
        rows = build(args.before, args.after, args.shape)
        with OUT.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, FIELDS + SHAPE, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        NOTE.write_text(_splice(NOTE.read_text(encoding="utf-8"), table(rows)), encoding="utf-8")
    with OUT.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    note = NOTE.read_text(encoding="utf-8")
    problems = [f"{sha12} was exact and is not any more" for sha12 in lost(rows)]
    problems += [
        f"{row['sha12']} is gained and its shape was not measured"
        for row in rows
        if row["before"] != OK and row["after"] == OK and not row["control_mm"]
    ]
    if _splice(note, table(rows)) != note:
        problems.append("the table of the note is not the one of the CSV")
    for problem in problems:
        print(problem, file=sys.stderr)
    if not problems:
        print(f"dyn-899: ok, {len(rows)} parts")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
