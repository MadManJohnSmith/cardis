#!/usr/bin/env python3
"""Census of planar caps that turn a hole into a solid (#1204, dyn-898).

    python scripts/triage/n1204_capped_holes.py --census base.jsonl --source-root BASE --corpus-root DIR
    python scripts/triage/n1204_capped_holes.py --census head.jsonl --source-root . --corpus-root DIR
    python scripts/triage/n1204_capped_holes.py --build base.jsonl head.jsonl
    python scripts/triage/n1204_capped_holes.py --check

``--census`` closes the mesh of each Dev part with the code of
``--source-root``, first without caps and then with them, as the emitter does.
For each part that gets caps it writes the number of closed shells, how many of
them lie inside another one, and the sum of the volumes. A part whose file is
not under ``--corpus-root`` is skipped, and one that takes more than 300 s is an
error. ``--build`` writes the CSV, with one row for each part read, and the
tables of the note. ``--check`` reads only the repository.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import signal
import sys
from multiprocessing import Pool
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CSV = ROOT / "docs/evidence/data/dyn-898-n1182-lost-part.csv"
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-898-n1182-lost-part.md"
BEGIN = "<!-- dyn-898:result-table:begin (written by the script from the CSV; do not edit) -->"
END = "<!-- dyn-898:result-table:end -->"
LIMIT_S = 300
MEASURES = ("caps", "shells", "inside", "volume_mm3")
FIELDS = (
    "sha12",
    "path",
    *(f"{arm}_{name}" for arm in ("base", "head") for name in (*MEASURES, "error")),
)


def winding(vertices: Any, triangles: Any, point: Any) -> float:
    """Winding number of a closed shell about ``point``."""
    import math

    total = 0.0
    for triangle in triangles:
        a, b, c = ([vertices[i][k] - point[k] for k in range(3)] for i in triangle)
        la, lb, lc = math.hypot(*a), math.hypot(*b), math.hypot(*c)
        triple = (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            + a[1] * (b[2] * c[0] - b[0] * c[2])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        )

        def dot(p: list[float], q: list[float]) -> float:
            return p[0] * q[0] + p[1] * q[1] + p[2] * q[2]

        total += 2.0 * math.atan2(
            triple, la * lb * lc + dot(a, b) * lc + dot(b, c) * la + dot(c, a) * lb
        )
    return total / (4.0 * math.pi)


def solids_inside(vertices: Any, shells: list[tuple[Any, float, bool]]) -> int:
    """How many shells with a cap and a positive volume lie inside another shell.

    The box of the shell has to be in the other one too, so two bodies that only
    overlap do not count.  A body that the file stores closed does not count either.
    """
    from catpart.brep.exact_solid import _interior_probe

    boxes = [
        [
            (min(vertices[i][k] for t in shell for i in t), max(vertices[i][k] for t in shell for i in t))
            for k in range(3)
        ]
        for shell, _volume, _capped in shells
    ]
    count = 0
    for slot, (shell, volume, capped) in enumerate(shells):
        if not capped or volume <= 0.0:
            continue
        probe = _interior_probe(vertices, shell, volume)
        count += any(
            other != slot
            and all(
                low >= around_low - 1e-3 and high <= around_high + 1e-3
                for (low, high), (around_low, around_high) in zip(boxes[slot], boxes[other])
            )
            and abs(winding(vertices, around, probe)) > 0.5
            for other, (around, _volume, _capped) in enumerate(shells)
        )
    return count


def measure(job: tuple[str, str, str]) -> dict[str, Any]:
    sha12, name, path = job
    from catpart.brep.shell_closure import (
        _component_reports,
        _flat_triangles,
        close_shells,
    )
    from catpart.geometry.export import export_mesh_with_faces

    def stop(*_: object) -> None:
        raise TimeoutError

    row: dict[str, Any] = {"sha12": sha12, "path": name}
    signal.signal(signal.SIGALRM, stop)
    signal.alarm(LIMIT_S)
    try:
        _summary, vertices, _triangles, groups = export_mesh_with_faces(
            Path(path).read_bytes()
        )
        points = [tuple(float(c) for c in vertex) for vertex in vertices]
        first = close_shells(points, groups)
        result = close_shells(first.vertices, first.face_groups, allow_planar_caps=True)
        row["caps"] = len(result.planar_caps)
        if not row["caps"]:
            return row
        flat = _flat_triangles(result.face_groups)
        stored = {group.face_id for group in first.face_groups}
        shells = [
            (
                [flat[position][1] for position in report.positions],
                report.signed_volume,
                any(
                    result.face_groups[flat[position][0]].face_id not in stored
                    for position in report.positions
                ),
            )
            for report in _component_reports(result.vertices, flat)
        ]
        row |= {
            "shells": len(shells),
            "inside": solids_inside(result.vertices, shells),
            "volume_mm3": f"{sum(volume for _shell, volume, _capped in shells):.6g}",
        }
    except Exception as exc:  # noqa: BLE001 - a part that does not export has no caps
        row["error"] = f"{type(exc).__name__}: {exc}"[:120]
    finally:
        signal.alarm(0)
    return row


def census(out: Path, corpus_root: Path, jobs: int) -> None:
    csv.field_size_limit(1 << 30)
    work = []
    for row in csv.DictReader(MANIFEST.open(newline="", encoding="utf-8")):
        if row["split"] == "dev" and row["kind"] == "part":
            path = corpus_root / row["local_path"]
            if path.is_file():
                work.append(
                    (
                        row["sha256"][:12],
                        row["local_path"].removeprefix("corpus/"),
                        str(path),
                    )
                )
    with Pool(jobs) as pool, out.open("w", encoding="utf-8") as fh:
        for row in pool.imap(measure, work):
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"dyn-898: {len(work)} part(s) read")


def build(base: Path, head: Path) -> list[dict[str, str]]:
    arms = []
    for path in (base, head):
        rows = [
            json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
        ]
        arms.append({row["sha12"]: row for row in rows})
    if arms[0].keys() != arms[1].keys():
        raise SystemExit("dyn-898: the two runs do not have the same parts")
    out = []
    for sha12, before in arms[0].items():
        after = arms[1][sha12]
        row = {"sha12": sha12, "path": before["path"]}
        for arm, source in (("base", before), ("head", after)):
            row |= {f"{arm}_{name}": str(source.get(name, "")) for name in MEASURES}
            row[f"{arm}_error"] = source.get("error", "").split(":")[0]
        out.append(row)
    return out


def table(rows: list[dict[str, str]]) -> str:
    def count(arm: str, name: str) -> int:
        return sum(row[f"{arm}_{name}"] not in ("", "0") for row in rows)

    lines = ["| | before | after |", "|---|---:|---:|"]
    for label, name in (
        ("parts with no result (no mesh, or out of time)", "error"),
        ("parts that get planar caps", "caps"),
        ("of them, with a capped solid inside another one", "inside"),
    ):
        lines.append(f"| {label} | {count('base', name)} | {count('head', name)} |")
    lines.insert(2, f"| Dev parts read | {len(rows)} | {len(rows)} |")
    changed = [
        row
        for row in rows
        if any(row[f"base_{n}"] != row[f"head_{n}"] for n in (*MEASURES, "error"))
    ]

    def cell(row: dict[str, str], arm: str, name: str) -> str:
        return row[f"{arm}_{name}"] or row[f"{arm}_error"] or "none"

    lines += [
        "",
        "| part | caps | solids | solids inside another | volume, mm³ |",
        "|---|---|---|---|---|",
    ]
    for row in changed:
        cells = [
            f"{cell(row, 'base', name)} → {cell(row, 'head', name)}"
            for name in ("caps", "shells", "inside", "volume_mm3")
        ]
        lines.append(
            f"| `{row['sha12']}` {Path(row['path']).stem} | " + " | ".join(cells) + " |"
        )
    return "\n".join(lines)


def splice(note: str, text: str) -> str:
    head, begin, rest = note.partition(BEGIN + "\n")
    _, end, tail = rest.partition(END)
    if not begin or not end:
        raise SystemExit("dyn-898: the note has no result-table markers")
    return f"{head}{BEGIN}\n{text}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--census", type=Path, metavar="OUT")
    mode.add_argument("--build", type=Path, nargs=2, metavar=("BASE", "HEAD"))
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--source-root", type=Path, default=ROOT)
    parser.add_argument("--corpus-root", type=Path, default=ROOT)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)
    if args.census:
        sys.path.insert(0, str(args.source_root.resolve() / "src"))
        census(args.census, args.corpus_root, args.jobs)
        return 0
    if args.build:
        rows = build(*args.build)
        text = io.StringIO()
        writer = csv.DictWriter(text, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        CSV.write_text(text.getvalue(), encoding="utf-8")
        NOTE.write_text(
            splice(NOTE.read_text(encoding="utf-8"), table(rows)), encoding="utf-8"
        )
    rows = list(csv.DictReader(CSV.open(newline="", encoding="utf-8")))
    note = NOTE.read_text(encoding="utf-8")
    if splice(note, table(rows)) != note:
        print(
            "dyn-898: FAIL, the table of the note is not the one of the CSV",
            file=sys.stderr,
        )
        return 1
    print(f"dyn-898: ok, {len(rows)} part(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
