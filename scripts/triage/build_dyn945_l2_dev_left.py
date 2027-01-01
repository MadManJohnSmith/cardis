#!/usr/bin/env python3
"""Build the dyn-945 CSV and the Result table of its note (issue #806).

The parts are the rows of the committed all-Dev A/B that fail L2 on its base.
The documented negatives come from the CSVs that the fitness runner credits.
The face counts of the other parts are measured with ``--scan``, which needs
the corpus; the other modes keep them from the CSV.  Outputs:

* docs/evidence/data/dyn-945-l2-dev-left.csv
* the table between the markers under Result in
  docs/evidence/2026-12-31-dyn-945-l2-dev-left.md

Run::

    python scripts/triage/build_dyn945_l2_dev_left.py          # write both
    python scripts/triage/build_dyn945_l2_dev_left.py --check  # recompute, compare, write nothing
    python scripts/triage/build_dyn945_l2_dev_left.py --scan --corpus-root DIR

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn945_l2_dev_left.py
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts/triage")]

import build_dyn910_l2_parts_left as dyn910  # noqa: E402

from catpart.fitness.runner import _documented_negative_shas  # noqa: E402
from catpart.brep import framed_solid  # noqa: E402
from catpart.geometry import e5_planar, early_brep, framed_brep  # noqa: E402
from catpart.stream_pieces import in_one_piece  # noqa: E402

NOTE = ROOT / "docs/evidence/2026-12-31-dyn-945-l2-dev-left.md"
CSV = ROOT / "docs/evidence/data/dyn-945-l2-dev-left.csv"
AB = ROOT / "docs/evidence/data/ab-6496098-9af22c3-all-dev.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
BEGIN = "<!-- dyn-945:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-945:result-table:end -->"

FACE_FIELDS = ("faces", "reference_planes", "other_faces", "body_faces", "failing_faces")
FIELDS = ("sha12", "name", "base_detail", "after", "verdict", *FACE_FIELDS, "stops_at")

CREDITED = "negative, already credited"
#: The parts that no earlier CSV credits: verdict and where the reader stops.
LOOKED = {
    "ca047ae9ad9e": ("fixed", "a chain with back-references; read now"),
    "6f71ac5eba3f": ("fixed", "a cosine form whose u range was rounded by 4e-16"),
    "740a5d6654eb": ("fixed", "conic rims, sphere faces and notched torus and cone faces"),
    "e0bacb7ff69e": ("fixed", "one plane record with the flag 0x81"),
    "cab3b6f2e49a": ("fixed", "the E5 stream is big-endian; drill point on a cone"),
    "e2e24efd2331": ("fixed", "the E5 stream is big-endian; drill point on a cone"),
    "d796a8d724e5": ("negative, new here", "every face is a reference plane"),
    "8497f19a04c4": ("open", "framed B-rep; 206 faces of the largest body do not decode"),
}


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def build(faces: dict[str, dict[str, str]]) -> list[dict[str, str]]:
    """One row for each part that fails L2 on the base of the A/B."""
    credited = _documented_negative_shas(ROOT)[1]
    names = {row["sha256"]: row["path"].rsplit("/", 1)[-1] for row in _rows(MANIFEST)}
    rows = []
    for part in _rows(AB):
        if part["base_status"] == "pass":
            continue
        sha = part["sha256"]
        verdict, stops_at = (CREDITED, "") if sha in credited else LOOKED[sha[:12]]
        gained = part["head_status"] == "pass"
        if gained != (verdict == "fixed"):
            raise SystemExit(f"dyn-945: {sha[:12]} is {verdict} but the A/B says {part['head_status']}")
        row = dict.fromkeys(FIELDS, "") | faces.get(sha[:12], {})
        row |= {
            "sha12": sha[:12], "name": names[sha], "base_detail": part["base_detail"],
            "after": part["head_status"], "verdict": verdict, "stops_at": stops_at,
        }  # fmt: skip
        if verdict == "negative, new here" and not (
            int(row["faces"] or 0) >= 3 and row["reference_planes"] == row["faces"]
        ):
            raise SystemExit(f"dyn-945: {sha[:12]} has a face with an end")
        rows.append(row)
    if not set(LOOKED) <= {row["sha12"] for row in rows}:
        raise SystemExit("dyn-945: a looked-at part is not among the failures")
    return sorted(rows, key=lambda row: (row["verdict"], row["sha12"]))


def _largest_body(path: Path) -> dict[str, str]:
    """The faces of the largest body, and how many do not decode.

    The early chain is read, and the framed records when there is none.
    """
    data = path.read_bytes()
    records = early_brep.frame_records(data)
    if records is None:
        framed = framed_solid.read_framed_records(in_one_piece(data))
        records = framed_brep.adapt_records(framed) if framed else None
    bodies = [] if records is None else e5_planar._linked_bodies(records)
    if not bodies:
        return {"body_faces": "", "failing_faces": ""}
    faces = max((face_ids for _, face_ids in bodies), key=len)
    failing = sum(e5_planar._decode_face(face, records) is None for face in faces)
    return {"body_faces": str(len(faces)), "failing_faces": str(failing)}


def scan(corpus_root: Path) -> dict[str, dict[str, str]]:
    manifest = {row["sha256"][:12]: row for row in _rows(MANIFEST) if row["split"] == "dev"}
    faces = {}
    for sha in LOOKED:
        found = dyn910.measure_faces(str(corpus_root / manifest[sha]["local_path"]))
        faces[sha] = {name: found.get(name, "") for name in FACE_FIELDS}
        faces[sha] |= _largest_body(corpus_root / manifest[sha]["local_path"])
    return faces


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render_table(rows: list[dict[str, str]]) -> str:
    counts = collections.Counter(row["verdict"] for row in rows)
    lines = ["| verdict | parts |", "|---|---:|"]
    lines += [f"| {verdict} | {count} |" for verdict, count in sorted(counts.items())]
    lines += [f"| **all** | {len(rows)} |", ""]
    shown = [row for row in rows if row["verdict"] != CREDITED]
    columns = ("sha12", "name", "verdict", *FACE_FIELDS, "stops_at")
    lines += ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(row[name] for name in columns) + " |" for row in shown]
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    """The note with the text between BEGIN and END replaced by the table."""
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    parser.add_argument("--scan", action="store_true", help="measure the faces again")
    parser.add_argument("--corpus-root", type=Path, help="with --scan")
    args = parser.parse_args(argv)
    if args.scan:
        faces = scan(args.corpus_root)
    else:
        faces = {
            row["sha12"]: {name: row[name] for name in FACE_FIELDS}
            for row in _rows(CSV) if row.get("verdict") != CREDITED and "faces" in row
        }  # fmt: skip
    rows = build(faces)
    want = {CSV: render_csv(rows), NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows))}
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(f"dyn-945: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-945: ok, {len(rows)} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-945: wrote {CSV.relative_to(ROOT)} and the note's table, {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
