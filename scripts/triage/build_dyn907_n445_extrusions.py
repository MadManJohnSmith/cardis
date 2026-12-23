#!/usr/bin/env python3
"""Census of the stored extrusions, classes 0xd2 and 0x2c (#861, dyn-907).

    python scripts/triage/build_dyn907_n445_extrusions.py --census OUT --corpus-root DIR
    python scripts/triage/build_dyn907_n445_extrusions.py --build OUT --exact BEFORE AFTER
    python scripts/triage/build_dyn907_n445_extrusions.py --check

``--census`` reads every Dev part under ``--corpus-root``.  It counts the
extrusion records of each form and the ones that are read, and then it looks at
the mesh, which the reader does not use: how many faces have every vertex on
one of the extrusions, within the 1e-3 mm of the writer.  Two controls go with
it: a reference that counts records moved by one record, and the ellipses with
their three angles in the order of ``e5_planar._ellipse98``.

``--build`` writes the CSV and the tables of the note.  ``--exact`` takes the
folders of two runs of ``exact_step_corpus_run.py`` on the same parts.
``--check`` reads only the repository.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import struct
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CSV = ROOT / "docs/evidence/data/dyn-907-stored-extrusions.csv"
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-907-stored-extrusions.md"
BEGIN = "<!-- dyn-907:result-table:begin (written by the script from the CSV; do not edit) -->"
END = "<!-- dyn-907:result-table:end -->"
FORMS = {
    "e5": "`0xd2`, E5 store, ids",
    "ids": "`0x2c`, framed, ids",
    "counted": "`0x2c`, framed, references that count records",
}
COUNTS = (
    *(f"{form}_{what}" for form in FORMS for what in ("records", "read")),
    "names_curve",
    "next_record",
    "faces",
    "ellipse_faces",
    "ellipse_control",
)
FIELDS = ("sha12", "path", *COUNTS, "faces_max_mm", "before", "after")
TOLERANCE_MM = 1e-3


def _records(data: bytes) -> tuple[Counter, list]:
    """Records and surfaces of each form, and the control of the references."""
    from catpart.brep import stored_extrusions as reader
    from catpart.geometry import e5_planar

    counts: Counter = Counter()
    records = e5_planar._record_index(data) or {}
    counts["e5_records"] = sum(
        record_class == e5_planar.EXTRUSION for record_class, _ in records.values()
    )
    found = [item for item in reader._e5_extrusions(data) if item is not None]
    counts["e5_read"] = len(found)
    for frames in reader._runs(data):
        run = reader._Run(data, frames)
        for index, (_token, record_class, start, end) in enumerate(frames):
            if record_class != reader._EXTRUSION:
                continue
            form = "ids" if data[start] == reader._ONE_ID else "counted"
            counts[f"{form}_records"] += 1
            trimmed = run.follow(index, (reader._TRIMMED,))
            if form == "counted":
                step = reader._step(run.payload(index), 0)
                follower = index + step[0] + 1 if step else -1
                counts["names_curve"] += trimmed is not None
                if 0 <= follower < len(frames):
                    counts["next_record"] += frames[follower][1] == reader._TRIMMED
            if trimmed is None:
                continue
            target, after, by_id = trimmed
            if end - start != after + (74 if by_id else 80):
                continue
            values = struct.unpack_from("<9d", run.payload(index), after)
            item = reader._swept(values, reader._framed_profile(run, target))
            if item is not None:
                counts[f"{form}_read"] += 1
                found.append(item)
    return counts, list(dict.fromkeys(found))


def _with_shipped_angles(data: bytes) -> list:
    """The extrusions of ellipses when the tilt is read as the first angle."""
    from catpart.brep import stored_extrusions as reader
    from catpart.geometry import e5_planar

    own = reader._ON_A_PLANE[e5_planar.ELLIPSE_PCURVE]

    def shipped(body: bytes):
        if len(body) < 64:
            return None
        a, b, tilt, first, last = struct.unpack_from("<5d", body, 24)
        shift = tilt * math.hypot(a, b)
        angles = struct.pack("<3d", 0.0, first + shift, last + shift)
        return own(body[:40] + angles + body[64:])

    reader._ON_A_PLANE[e5_planar.ELLIPSE_PCURVE] = shipped
    try:
        found = list(reader._e5_extrusions(data))
    finally:
        reader._ON_A_PLANE[e5_planar.ELLIPSE_PCURVE] = own
    return [item for item in found if item is not None and item.profile.weights]


def measure(job: tuple[str, str, str]) -> dict[str, Any]:
    from catpart.brep.stored_surfaces import match_stored_surface
    from catpart.geometry.export import export_mesh_with_faces
    from catpart.stream_pieces import in_one_piece

    sha12, name, path = job
    data = bytes(in_one_piece(Path(path).read_bytes()))
    counts, found = _records(data)
    row = {"sha12": sha12, "path": name, **{key: counts[key] for key in COUNTS}}
    worst = 0.0
    if found:
        control = _with_shipped_angles(data)
        ellipses = [item for item in found if item.profile.weights]
        _summary, vertices, _triangles, groups = export_mesh_with_faces(data)
        for group in groups:

            def on(surfaces: list, group: Any = group) -> Any:
                return match_stored_surface(vertices, group, surfaces, tol_mm=TOLERANCE_MM)

            surface = on(found)
            if surface is not None:
                row["faces"] += 1
                worst = max(worst, surface.max_mm)
            row["ellipse_faces"] += on(ellipses) is not None
            row["ellipse_control"] += on(control) is not None
    row["faces_max_mm"] = f"{worst:.1e}" if row["faces"] else ""
    return row


def census(out: Path, corpus_root: Path, jobs: int) -> None:
    csv.field_size_limit(1 << 30)
    work = []
    for row in csv.DictReader(MANIFEST.open(newline="", encoding="utf-8")):
        path = corpus_root / row["local_path"]
        if row["split"] == "dev" and row["kind"] == "part" and path.is_file():
            name = row["local_path"].removeprefix("corpus/")
            work.append((row["sha256"][:12], name, str(path)))
    with Pool(jobs) as pool, out.open("w", encoding="utf-8") as fh:
        for row in pool.imap_unordered(measure, work):
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"dyn-907: {len(work)} part(s) read")


def _outcomes(folder: Path) -> dict[str, str]:
    """What the official runner says of each part, without its long details."""
    out = {}
    for path in sorted(folder.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            reason = (row["refusal"] or "").split(":")[0]
            passed = row["status"] == "exact_ok"
            out[row["part_id"][:12]] = "exact_ok" if passed else reason or row["status"]
    return out


def build(source: Path, before: Path, after: Path) -> list[dict[str, str]]:
    first, second = _outcomes(before), _outcomes(after)
    rows = []
    for line in source.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if any(row[f"{form}_records"] for form in FORMS):
            sha12 = row["sha12"]
            row |= {"before": first.get(sha12, ""), "after": second.get(sha12, "")}
            rows.append({name: str(row[name]) for name in FIELDS})
    return sorted(rows, key=lambda row: row["sha12"])


def table(rows: list[dict[str, str]]) -> str:
    def total(name: str) -> int:
        return sum(int(row[name]) for row in rows)

    lines = ["| form of the record | parts | records | read |", "|---|---:|---:|---:|"]
    for form, text in FORMS.items():
        parts = sum(row[f"{form}_records"] != "0" for row in rows)
        counts = f"{total(f'{form}_records')} | {total(f'{form}_read')}"
        lines.append(f"| {text} | {parts} | {counts} |")
    on_mesh = [row for row in rows if row["faces"] != "0"]
    worst = max((float(row["faces_max_mm"]), row["sha12"]) for row in on_mesh)
    lines += [
        "",
        "| check | right | control |",
        "|---|---:|---:|",
        "| references that count records and name a curve record, "
        f"and the record after it | {total('names_curve')} | {total('next_record')} |",
        "| mesh faces on an extruded ellipse, and with the angles of `_ellipse98` "
        f"| {total('ellipse_faces')} | {total('ellipse_control')} |",
        "",
        f"{total('faces')} mesh faces of {len(on_mesh)} [derived: rows with faces over 0] "
        "parts have every vertex on an extrusion. "
        f"The worst vertex is at {worst[0]:.1e} mm, in `{worst[1]}`.",
        "",
        "| exact STEP of the parts with an extrusion | before | after |",
        "|---|---:|---:|",
    ]
    ran = [row for row in rows if row["before"] and row["after"]]
    before = Counter(row["before"] for row in ran)
    after = Counter(row["after"] for row in ran)
    for name in sorted(before | after, key=lambda n: (n != "exact_ok", -after[n], n)):
        lines.append(f"| `{name}` | {before[name]} | {after[name]} |")
    gained = [r["sha12"] for r in ran if r["after"] == "exact_ok" != r["before"]]
    lost = [r["sha12"] for r in ran if r["before"] == "exact_ok" != r["after"]]
    for word, parts in (("Gained", gained), ("Lost", lost)):
        names = ", ".join(f"`{part}`" for part in parts) or "none"
        lines += ["", f"{word}, {len(parts)}: {names}."]
    return "\n".join(lines)


def splice(note: str, text: str) -> str:
    head, begin, rest = note.partition(BEGIN + "\n")
    _, end, tail = rest.partition(END)
    if not begin or not end:
        raise SystemExit("dyn-907: the note has no result-table markers")
    return f"{head}{BEGIN}\n{text}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--census", type=Path, metavar="OUT")
    mode.add_argument("--build", type=Path, metavar="JSONL")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--exact", type=Path, nargs=2, metavar=("BEFORE", "AFTER"))
    parser.add_argument("--corpus-root", type=Path, default=ROOT)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)
    if args.census:
        census(args.census, args.corpus_root, args.jobs)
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
        print("dyn-907: FAIL, the tables are not the ones of the CSV", file=sys.stderr)
        return 1
    print(f"dyn-907: ok, {len(rows)} part(s) with an extrusion")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
