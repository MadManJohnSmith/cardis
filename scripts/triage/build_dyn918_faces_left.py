#!/usr/bin/env python3
"""The faces that still have no exact surface, and the stored one next to them (#1254, dyn-918).

    python scripts/triage/build_dyn918_faces_left.py --measure OUT --parts LIST --corpus-root DIR
    python scripts/triage/build_dyn918_faces_left.py --build OUT --exact BEFORE AFTER
    python scripts/triage/build_dyn918_faces_left.py --check

``--measure`` runs the writer on the parts of LIST, one sha12 a line.  For each
part that ends in ``unfitted-faces`` it takes the faces with no surface, the
``FACES`` largest ones, and says how far their worst vertex is from the closest
surface that the file stores: a quadric, a fillet, an extrusion, a revolution or
a B-spline.  That is three groups:

* ``on``: within the 1e-3 mm of the writer, so the writer missed it;
* ``near``: within ``NEAR_MM``, so the mesh of the file is not on its surface;
* ``far``: no surface that a reader knows.

A part goes in the worst group of its faces.  ``--build`` writes the CSV and the
tables of the note.  ``--exact`` takes the folders of two runs of
``exact_step_corpus_run.py``.  ``--check`` reads only the repository.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from collections import Counter
from collections.abc import Callable, Iterator
from multiprocessing import Pool
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts/triage")]

MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CSV = ROOT / "docs/evidence/data/dyn-918-faces-left.csv"
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-918-faces-left.md"
BEGIN = "<!-- dyn-918:result-table:begin (written by the script from the CSV; do not edit) -->"
END = "<!-- dyn-918:result-table:end -->"
TOLERANCE_MM, NEAR_MM, FACES = 1e-3, 0.02, 12
GROUPS = {
    "on": "every face is on a stored surface within 1e-3 mm",
    "near": "the mesh is up to 0.02 mm away from its stored surface",
    "far": "no stored surface that a reader knows",
}
ROWS = "[derived: rows of the CSV]"
CAUSES = {
    "unfitted-faces": "a face has no exact surface",
    "timeout": "the writer passes its time limit",
    "edge-spline-exceeded": "an edge of two exact faces does not close",
    "unsupported-surface": "a vertex is not on the surface of its face",
    "rule2": "OCCT says that the solid is not valid",
    "rule3-distance": "a vertex of the mesh is more than 1e-3 mm from the solid",
    "rule3-volume": "the volume is not the one of the mesh",
    "loop-role-undecided": "nothing says which border of a face is the outer one",
    "corner-refit-degenerate": "a corner of two exact faces has no point",
    "fit-budget-exceeded": "the part has too many triangles for the fits",
    "shell-wire-unclosed": "the border of a face does not close",
    "worker": "OCCT passes its time limit",
}
FIELDS = ("sha12", "path", "before", "after", "faces", "on", "near", "far", "worst_mm")


def _distances(data: bytes, points: list) -> Iterator[Callable]:
    """One function a stored surface that can be the one of these points."""
    from catpart.brep import framed_sweeps, stored_extrusions, stored_revolutions
    from catpart.brep import stored_surfaces as quadrics
    from catpart.brep import surface_fit
    from catpart.brep.spline_geometry import surface_nearest
    from catpart.geometry.surface import decode_exact_surfaces

    for read in (
        quadrics.read_stored_surfaces,
        framed_sweeps.stored_sweep_surfaces,
        stored_extrusions.read_stored_extrusions,
        stored_revolutions.read_stored_revolutions,
    ):
        for surface in read(data):
            yield surface.distance
    for decoded in decode_exact_surfaces(data):
        if surface_fit._bspline_bbox_hit(points, decoded.bbox, NEAR_MM):
            params = surface_fit._bspline_params(decoded)
            yield lambda point, params=params: surface_nearest(
                params, point, span_seeds=True, descend=True
            )[3]


def _gap(data: bytes, points: list) -> float:
    """Distance of the worst point from the closest surface, or more than NEAR_MM."""
    best = float("inf")
    for distance in _distances(data, points):
        limit, worst = min(best, NEAR_MM), 0.0
        for point in points:
            worst = max(worst, distance(point))
            if not worst < limit:
                break
        else:
            best = worst
            if best <= TOLERANCE_MM:
                break
    return best


def measure(job: tuple[str, str, str]) -> dict[str, Any]:
    import exact_step_emitter as emitter

    from catpart.stream_pieces import in_one_piece

    sha12, name, path = job
    seen: dict[str, Any] = {}
    refine = emitter.refine_face_groups
    stored = emitter.refine_with_stored_surfaces

    def keep(vertices: Any, result: tuple) -> tuple:
        seen.update(vertices=vertices, groups=result[0], fitted=result[1])
        return result

    emitter.refine_face_groups = lambda v, *a, **k: keep(v, refine(v, *a, **k))
    emitter.refine_with_stored_surfaces = lambda v, *a, **k: keep(v, stored(v, *a, **k))
    try:
        export = emitter.emit_exact_step(Path(path))[0]
    finally:
        emitter.refine_face_groups = refine
        emitter.refine_with_stored_surfaces = stored
    row = {"sha12": sha12, "path": name, "refusal": export.refusal or "", "gaps": []}
    if export.refusal != "unfitted-faces" or not seen:
        return row
    data = bytes(in_one_piece(Path(path).read_bytes()))
    vertices = seen["vertices"]
    left = [
        group
        for group in seen["groups"]
        if seen["fitted"].get((group.face_id, group.component_id)) is None
    ]
    left.sort(key=lambda group: -len(group.triangles))
    row["faces"] = len(left)
    for group in left[:FACES]:
        corners = sorted({index for triangle in group.triangles for index in triangle})
        gap = _gap(data, [tuple(vertices[index]) for index in corners])
        row["gaps"].append(None if gap > NEAR_MM else gap)
    return row


def run(out: Path, parts: Path, corpus_root: Path, jobs: int) -> None:
    csv.field_size_limit(1 << 30)
    wanted = set(parts.read_text(encoding="utf-8").split())
    work = []
    for row in csv.DictReader(MANIFEST.open(newline="", encoding="utf-8")):
        path = corpus_root / row["local_path"]
        sha12 = row["sha256"][:12]
        if row["split"] == "dev" and sha12 in wanted and path.is_file():
            wanted.discard(sha12)
            work.append((sha12, row["local_path"].removeprefix("corpus/"), str(path)))
    with Pool(jobs, maxtasksperchild=1) as pool, out.open("a", encoding="utf-8") as fh:
        for row in pool.imap_unordered(measure, work):
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
            fh.flush()


def _outcome(row: dict[str, Any]) -> str:
    """The cause that the official runner gives, in one or two words."""
    if row["status"] == "exact_ok":
        return "exact_ok"
    cause = (row["refusal"] or row["status"]).split(":")[0]
    if row["status"] != "validation_failed" or cause != "rule3":
        return cause
    far = row["max_vertex_dist_mm"] > TOLERANCE_MM
    return "rule3-distance" if far else "rule3-volume"


def _outcomes(folder: Path) -> dict[str, tuple[str, str]]:
    """The path and the cause of each part of a run."""
    return {
        row["part_id"][:12]: (row["rel_path"].removeprefix("corpus/"), _outcome(row))
        for path in sorted(folder.glob("*.jsonl"))
        for row in map(json.loads, path.read_text(encoding="utf-8").splitlines())
    }


def build(source: Path, before: Path, after: Path) -> list[dict[str, str]]:
    first, second = _outcomes(before), _outcomes(after)
    lines = map(json.loads, source.read_text(encoding="utf-8").splitlines())
    measured = {row["sha12"]: row for row in lines}
    rows = []
    for sha12, (path, cause) in sorted(second.items()):
        faces = measured.get(sha12, {}) if cause == "unfitted-faces" else {}
        gaps = faces.get("gaps", [])
        known = [gap for gap in gaps if gap is not None]
        rows.append(
            {
                "sha12": sha12,
                "path": path,
                "before": first.get(sha12, ("", ""))[1],
                "after": cause,
                "faces": str(faces.get("faces", 0)),
                "on": str(sum(gap <= TOLERANCE_MM for gap in known)),
                "near": str(sum(gap > TOLERANCE_MM for gap in known)),
                "far": str(len(gaps) - len(known)),
                "worst_mm": f"{max(known):.1e}" if known else "",
            }
        )
    return rows


def group_of(row: dict[str, str]) -> str | None:
    """The worst group of the faces of a part, or None with no face to look at."""
    return next((name for name in ("far", "near", "on") if row[name] != "0"), None)


def table(rows: list[dict[str, str]]) -> str:
    left = [row for row in rows if row["after"] != "exact_ok"]
    causes = Counter(row["after"] for row in left)
    groups = Counter(group_of(row) for row in left if row["after"] == "unfitted-faces")
    lines = ["| what stops the part | parts |", "|---|---:|"]
    for cause, count in sorted(causes.items(), key=lambda item: (-item[1], item[0])):
        lines.append(f"| {CAUSES.get(cause, '')} (`{cause}`) | {count} {ROWS} |")
        if cause == "unfitted-faces":
            lines += [
                f"| … {text} | {groups[name]} {ROWS} |" for name, text in GROUPS.items()
            ]
            lines.append(f"| … no face to measure | {groups[None]} {ROWS} |")
    lines.append(f"| **parts left** | {len(left)} {ROWS} |")
    gained = [r["sha12"] for r in rows if r["after"] == "exact_ok" and _failed(r)]
    lost = [r["sha12"] for r in rows if r["before"] == "exact_ok" != r["after"]]
    for word, parts in (("Gained", gained), ("Lost", lost)):
        names = ", ".join(f"`{part}`" for part in parts) or "none"
        lines += ["", f"{word}, {len(parts)}: {names}."]
    return "\n".join(lines)


def _failed(row: dict[str, str]) -> bool:
    return row["before"] not in ("", "exact_ok")


def splice(note: str, text: str) -> str:
    head, begin, rest = note.partition(BEGIN + "\n")
    _, end, tail = rest.partition(END)
    if not begin or not end:
        raise SystemExit("dyn-918: the note has no result-table markers")
    return f"{head}{BEGIN}\n{text}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--measure", type=Path, metavar="OUT")
    mode.add_argument("--build", type=Path, metavar="JSONL")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--parts", type=Path, metavar="LIST")
    parser.add_argument("--exact", type=Path, nargs=2, metavar=("BEFORE", "AFTER"))
    parser.add_argument("--corpus-root", type=Path, default=ROOT)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)
    if args.measure:
        if args.parts is None:
            parser.error("--measure needs --parts")
        run(args.measure, args.parts, args.corpus_root, args.jobs)
        return 0
    if args.build:
        if args.exact is None:
            parser.error("--build needs --exact")
        text = io.StringIO()
        writer = csv.DictWriter(text, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(build(args.build, *args.exact))
        CSV.write_text(text.getvalue(), encoding="utf-8")
    rows = list(csv.DictReader(CSV.open(newline="", encoding="utf-8")))
    note = NOTE.read_text(encoding="utf-8")
    if args.build:
        note = splice(note, table(rows))
        NOTE.write_text(note, encoding="utf-8")
    if splice(note, table(rows)) != note:
        print("dyn-918: FAIL, the tables are not the ones of the CSV", file=sys.stderr)
        return 1
    print(f"dyn-918: ok, {len(rows)} part(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
