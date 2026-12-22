#!/usr/bin/env python3
"""Census of the stored sweeps, classes 0x32 and 0x39 (#1216, dyn-904).

    python scripts/triage/build_framed_fillets.py --census census.jsonl --corpus-root DIR
    python scripts/triage/build_framed_fillets.py --build census.jsonl
    python scripts/triage/build_framed_fillets.py --check

``--census`` reads every Dev part under ``--corpus-root``.  For each class it
counts the records with the head of a sweep, the ones that follow the law, and
the ones that follow it with the numbers moved by one place, which is the
control.  For the fillets it also measures the radius in the middle of each
space between two knots.  The record has no value there, so this checks the
derivatives and the quintic polynomials.

``--build`` writes the CSV, with one row for each part that has a record, and
the tables of the note.  ``--check`` reads only the repository.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import struct
import sys
from multiprocessing import Pool
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CSV = ROOT / "docs/evidence/data/dyn-904-framed-sweeps.csv"
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-904-framed-sweeps.md"
BEGIN = "<!-- dyn-904:result-table:begin (written by the script from the CSV; do not edit) -->"
END = "<!-- dyn-904:result-table:end -->"
CLASSES = {0x32: "fillet", 0x39: "ruled"}
COUNTS = tuple(
    f"{name}_{what}"
    for name in CLASSES.values()
    for what in ("records", "read", "control")
)
FORMS = {
    "plain": "framed, integers of four bytes",
    "short": "framed, packed integers",
    "lane": "framed, as the B-spline surfaces",
    "e5": "E5 store",
}
FIELDS = ("sha12", "path", *COUNTS, *FORMS, "between_knots_mm")


def between_knots(sweep: Any) -> float:
    """How far the contact points leave the ball in the middle of the spaces."""
    worst = 0.0
    for a, b in zip(sweep.knots, sweep.knots[1:]):
        jets = sweep.at(0.5 * (a + b), range(9))
        first, second, centre = ([jets[k + j][0] for k in range(3)] for j in (0, 3, 6))
        for point in (first, second):
            worst = max(worst, abs(math.dist(point, centre) - sweep.radius))
    return worst


def moved(payload: bytes, start: int, size: int) -> bytes:
    """The same record with the values of the knots moved by one place."""
    values = payload[start : start + size]
    return payload[:start] + values[8:] + values[:8] + payload[start + size :]


def measure(job: tuple[str, str, str]) -> dict[str, Any]:
    from catpart.brep import framed_sweeps

    sha12, path_name, path = job
    row: dict[str, Any] = {
        "sha12": sha12,
        "path": path_name,
        **dict.fromkeys((*COUNTS, *FORMS), 0),
    }
    worst = 0.0
    data = Path(path).read_bytes()
    framed = [(False, *record) for record in framed_sweeps._payloads(data)]
    records = [*framed, *((True, *r) for r in framed_sweeps._e5_records(data))]
    for old, record_class, payload in records:
        head = framed_sweeps._head(payload)
        columns = 10 if record_class == 0x32 else 6
        if head is None or not head[0]:
            continue
        size = 24 * columns * len(head[0])
        if head[1] + size > len(payload):
            continue
        name = CLASSES[record_class]
        row[f"{name}_records"] += 1
        sweep = framed_sweeps._read(record_class, payload)
        if sweep is None:
            continue
        row[f"{name}_read"] += 1
        if old:
            form = "e5"
        elif struct.unpack_from("<I", payload, 4)[0] == 5:
            form = "plain"
        else:
            form = "lane" if payload[0] == 0x80 else "short"
        row[form] += 1
        row[f"{name}_control"] += (
            framed_sweeps._read(record_class, moved(payload, head[1], size)) is not None
        )
        if name == "fillet":
            worst = max(worst, between_knots(sweep))
    row["between_knots_mm"] = f"{worst:.1e}" if row["fillet_read"] else ""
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
        for row in pool.imap(measure, work):
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"dyn-904: {len(work)} part(s) read")


def build(source: Path) -> list[dict[str, str]]:
    rows = []
    for line in source.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["fillet_read"] or row["ruled_read"]:
            rows.append({name: str(row[name]) for name in FIELDS})
    return rows


def table(rows: list[dict[str, str]]) -> str:
    lines = [
        "| class | parts | records | follow the law | control |",
        "|---|---:|---:|---:|---:|",
    ]
    for value, name in CLASSES.items():
        parts = sum(row[f"{name}_read"] != "0" for row in rows)
        counts = (
            sum(int(row[f"{name}_{what}"]) for row in rows)
            for what in ("records", "read", "control")
        )
        lines.append(
            f"| `{value:#x}` {name} | {parts} [derived: rows with {name}_read over 0] | "
            + " | ".join(map(str, counts))
            + " |"
        )
    worst = max(
        (float(row["between_knots_mm"]), row["sha12"])
        for row in rows
        if row["between_knots_mm"]
    )
    under = sum(float(row["between_knots_mm"] or 1) < 1e-4 for row in rows)
    lines += [
        "",
        f"Largest error of the radius between two knots: {worst[0]:.1e} mm in `{worst[1]}`, "
        f"and under 1e-4 mm in {under} [derived: rows of between_knots_mm] parts.",
        "",
        "| form of the record | parts | records that follow the law |",
        "|---|---:|---:|",
    ]
    for name, text in FORMS.items():
        counts = [int(row[name]) for row in rows]
        lines.append(f"| {text} | {sum(map(bool, counts))} | {sum(counts)} |")
    return "\n".join(lines)


def splice(note: str, text: str) -> str:
    head, begin, rest = note.partition(BEGIN + "\n")
    _, end, tail = rest.partition(END)
    if not begin or not end:
        raise SystemExit("dyn-904: the note has no result-table markers")
    return f"{head}{BEGIN}\n{text}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--census", type=Path, metavar="OUT")
    mode.add_argument("--build", type=Path, metavar="JSONL")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--corpus-root", type=Path, default=ROOT)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)
    if args.census:
        census(args.census, args.corpus_root, args.jobs)
        return 0
    if args.build:
        rows = build(args.build)
        text = io.StringIO()
        writer = csv.DictWriter(text, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        CSV.write_text(text.getvalue(), encoding="utf-8")
        note = NOTE.read_text(encoding="utf-8")
        NOTE.write_text(splice(note, table(rows)), encoding="utf-8")
    rows = list(csv.DictReader(CSV.open(newline="", encoding="utf-8")))
    note = NOTE.read_text(encoding="utf-8")
    if splice(note, table(rows)) != note:
        print(
            "dyn-904: FAIL, the tables of the note are not the ones of the CSV",
            file=sys.stderr,
        )
        return 1
    print(f"dyn-904: ok, {len(rows)} part(s) with a sweep")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
