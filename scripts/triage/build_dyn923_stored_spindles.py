#!/usr/bin/env python3
"""The stored tori whose tube crosses their own axis (dyn-923, issue #1253).

``--measure ROOT SHA12 ...`` emits each Dev part twice, without and with these
tori, and writes one row for each part to
``docs/evidence/data/dyn-923-stored-spindles.csv``.  ``--ab FILE`` adds the
verdicts of the official runner.  ``--check`` needs no corpus: it builds the
table of the note again from the CSV.

Run::

    python scripts/triage/build_dyn923_stored_spindles.py --measure CORPUS SHA12 ...
    python scripts/triage/build_dyn923_stored_spindles.py          # the table of the note
    python scripts/triage/build_dyn923_stored_spindles.py --check  # compare, write nothing
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import signal
import sys
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts/triage")]

import exact_step_emitter as emitter  # noqa: E402

from catpart.stream_pieces import in_one_piece  # noqa: E402

MANIFEST = ROOT / "manifests/corpus-manifest.csv"
NOTE = ROOT / "docs/evidence/2026-12-23-dyn-923-stored-spindles.md"
CSV = ROOT / "docs/evidence/data/dyn-923-stored-spindles.csv"
BEGIN = "<!-- dyn-923:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-923:result-table:end -->"
FIELDS = ("sha12", "records", "before", "after", "faces", "worst_mm", "exact")
#: The limit of the official runner (``--part-timeout-s``).
PART_LIMIT_S = 300


def _measure_part(job: tuple[str, Path]) -> dict[str, str]:
    sha12, path = job
    row = dict.fromkeys(FIELDS, "") | {"sha12": sha12}
    row["records"] = str(len(emitter.read_stored_spindles(in_one_piece(path.read_bytes()))))
    row["before"] = _emit(path, spindles=False)[0]
    row["after"], faces = _emit(path, spindles=True)
    if row["after"] == "emitted":
        row["faces"] = str(len(faces))
        row["worst_mm"] = f"{max((face.max_mm for face in faces), default=0.0):.1e}"
    return row


def _emit(path: Path, *, spindles: bool) -> tuple[str, list]:
    """How the writer ends, and the faces that lie on a spindle."""

    def stop(*_args: object) -> None:
        raise TimeoutError

    reader = emitter.read_stored_spindles
    signal.signal(signal.SIGALRM, stop)
    signal.alarm(PART_LIMIT_S)
    try:
        if not spindles:
            emitter.read_stored_spindles = lambda _data: ()
        export = emitter.emit_exact_step(path)[0]
    except TimeoutError:
        return "timeout", []
    finally:
        signal.alarm(0)
        emitter.read_stored_spindles = reader
    faces = [
        face
        for face in export.faces
        if (face.params.get("u_degree"), face.params.get("v_degree")) == (4, 4)
    ]
    return "emitted" if export.refusal is None else export.refusal.split(":", 1)[0], faces


def measure(corpus: Path, parts: list[str]) -> None:
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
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
        raise SystemExit(f"dyn-923: {CSV.name} has other columns")
    return rows


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def build() -> str:
    """The table of the note: how the writer ends, and the parts that change."""
    rows = _read()
    changes = collections.Counter((row["before"], row["after"]) for row in rows)
    lines = ["| without them | with them | parts |", "|---|---|---:|"]
    lines += [
        f"| {before} | {after} | {count} |"
        for (before, after), count in sorted(changes.items(), key=lambda item: (-item[1], item[0]))
    ]
    lines.append(f"| **all** | | {len(rows)} |")
    gains = [row for row in rows if row["after"] == "emitted" != row["before"]]
    lines += [
        "",
        "| part that reaches the end now | faces that are such a torus | worst mm | official |",
        "|---|---:|---:|---|",
    ]
    lines += [
        f"| `{row['sha12']}` | {row['faces']} | {row['worst_mm']} | {row['exact'] or 'not run'} |"
        for row in gains
    ]
    lines.append(f"| **{len(gains)} parts** | {sum(int(row['faces']) for row in gains)} | | |")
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
            print("dyn-923: FAIL, the table of the note is out of date", file=sys.stderr)
            return 1
        print("dyn-923: ok")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-923: wrote the table of {NOTE.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
