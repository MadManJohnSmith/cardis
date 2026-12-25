#!/usr/bin/env python3
"""The stored surfaces that the first laws of #1202 drop (dyn-911, issue #1235).

``--measure ROOT SHA12 ...`` emits each Dev part twice, with the laws of #1202
and with the ones of now, and writes one row for each part to
``docs/evidence/data/dyn-911-left-handed-frames.csv``.  ``--ab FILE`` adds the
verdicts of the official runner.  ``--check`` needs no corpus: it builds the
table of the note again from the CSV.

Run::

    python scripts/triage/build_dyn911_left_handed_frames.py --measure CORPUS SHA12 ...
    python scripts/triage/build_dyn911_left_handed_frames.py          # the table of the note
    python scripts/triage/build_dyn911_left_handed_frames.py --check  # compare, write nothing
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import math
import signal
import struct
import sys
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts/triage")]

import build_stored_surface_retry as retry  # noqa: E402

from catpart.brep import stored_surfaces  # noqa: E402
from catpart.geometry import e5_planar  # noqa: E402

NOTE = ROOT / "docs/evidence/2026-12-22-dyn-911-left-handed-frames.md"
CSV = ROOT / "docs/evidence/data/dyn-911-left-handed-frames.csv"
BEGIN = "<!-- dyn-911:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-911:result-table:end -->"
KINDS = {e5_planar.CYLINDER: "cylinders", e5_planar.CONE: "cones", e5_planar.TORUS: "tori"}
FIELDS = (
    "sha12",
    *(f"new_{kind}" for kind in KINDS.values()),
    "before",
    "after",
    "stored_faces",
    "rival_faces",
    "worst_mm",
    "exact",
)


def _was_read(record_class: int, payload: bytes) -> bool:
    """Did the laws of #1202 take this record?"""
    if record_class == e5_planar.CYLINDER:
        return e5_planar._cylinder_basis(payload) is not None
    if record_class == e5_planar.TORUS:
        return e5_planar._torus_basis(payload) is not None
    if record_class == e5_planar.CONE:
        u_axis, v_axis, axis = (struct.unpack_from("<3d", payload, 1 + 8 * i) for i in (3, 6, 9))
        cross = stored_surfaces._cross(u_axis, v_axis)
        return math.dist(cross, axis) <= 1e-6
    return True


def _emit(path: Path) -> str:
    from exact_step_emitter import emit_exact_step

    def stop(*_args: object) -> None:
        raise TimeoutError

    signal.signal(signal.SIGALRM, stop)
    signal.alarm(retry.PART_LIMIT_S)
    try:
        return retry._cause(emit_exact_step(path)[0].refusal)
    except TimeoutError:
        return "timeout"
    finally:
        signal.alarm(0)


def _measure_part(job: tuple[str, Path]) -> dict[str, str]:
    sha12, path = job
    data = path.read_bytes()
    law = stored_surfaces._stored_surface
    new: dict[int, set[str]] = collections.defaultdict(set)
    records = [
        *(e5_planar._record_index(data) or {}).values(),
        *stored_surfaces._framed_records(data),
    ]
    for record in records:
        surface = law(*record)
        if surface is not None and not _was_read(*record):
            new[record[0]].add(str(surface))
    row = dict.fromkeys(FIELDS, "") | {"sha12": sha12}
    row |= {f"new_{kind}": str(len(new[key])) for key, kind in KINDS.items()}
    try:
        stored_surfaces._stored_surface = lambda *record: (
            law(*record) if _was_read(*record) else None
        )
        row["before"] = _emit(path)
    finally:
        stored_surfaces._stored_surface = law
    row["after"] = _emit(path)
    if row["after"] == "emitted":
        faces = retry._faces_on_a_stored_surface(path)
        row["stored_faces"] = str(len(faces))
        row["rival_faces"] = str(sum(rival for _distance, rival in faces))
        row["worst_mm"] = f"{max((distance for distance, _rival in faces), default=0.0):.1e}"
    return row


def measure(corpus: Path, parts: list[str]) -> None:
    with retry.MANIFEST.open(newline="", encoding="utf-8") as fh:
        paths = {
            row["sha256"][:12]: corpus / row["local_path"]
            for row in csv.DictReader(fh)
            if row["split"] == "dev"
        }
    rows = {row["sha12"]: row for row in _read()} if CSV.exists() else {}
    with Pool() as pool:
        for row in pool.imap_unordered(_measure_part, [(part, paths[part]) for part in parts]):
            print(*(row[name] or "-" for name in FIELDS), flush=True)
            rows[row["sha12"]] = row
            text = render_csv([rows[key] for key in sorted(rows)])
            CSV.write_text(text, encoding="utf-8")


def add_ab(path: Path) -> None:
    with path.open(newline="", encoding="utf-8") as fh:
        verdicts = {
            row["sha256"][:12]: row["head_status"]
            for row in csv.DictReader(fh)
            if row["level"] == "exact"
        }
    rows = _read()
    for row in rows:
        row["exact"] = verdicts.get(row["sha12"], row["exact"])
    CSV.write_text(render_csv(rows), encoding="utf-8")


def _read() -> list[dict[str, str]]:
    with CSV.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if not rows or tuple(rows[0]) != FIELDS:
        raise SystemExit(f"dyn-911: {CSV.name} has other columns")
    return rows


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def build() -> str:
    """The table of the note: one line for each change of the end of the writer."""
    rows = _read()
    changes = collections.Counter((row["before"], row["after"]) for row in rows)
    lines = ["| with the laws of #1202 | now | parts |", "|---|---|---:|"]
    lines += [
        f"| {before} | {after} | {count} |"
        for (before, after), count in sorted(changes.items(), key=lambda item: (-item[1], item[0]))
    ]
    lines.append(f"| **all** | | {len(rows)} |")
    lines += ["", "| part that reaches the end now | new surfaces | worst mm | official |"]
    lines.append("|---|---|---:|---|")
    for row in rows:
        if row["after"] == "emitted" != row["before"]:
            new = ", ".join(
                f"{kind}: {row[f'new_{kind}']}" for kind in KINDS.values() if row[f"new_{kind}"] != "0"
            )
            cells = (f"`{row['sha12']}`", new, row["worst_mm"], row["exact"] or "not run")
            lines.append("| " + " | ".join(cells) + " |")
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
    parser.add_argument("--measure", nargs="+", metavar=("ROOT", "SHA12"), help="emit the parts")
    parser.add_argument("--ab", type=Path, metavar="FILE", help="add the official verdicts")
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.measure:
        measure(Path(args.measure[0]), args.measure[1:])
        return 0
    if args.ab:
        add_ab(args.ab)
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note, build())
    if args.check:
        if note != want:
            print("dyn-911: FAIL, the table of the note is out of date", file=sys.stderr)
            return 1
        print("dyn-911: ok")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-911: wrote the table of {NOTE.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
