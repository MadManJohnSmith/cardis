#!/usr/bin/env python3
"""Census of the stored sweeps, classes 0x32 and 0x39 (#1216, dyn-904).

    python scripts/triage/build_framed_fillets.py --census census.jsonl --corpus-root DIR
    python scripts/triage/build_framed_fillets.py --build census.jsonl [emitted.jsonl]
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
RESULTS = ("official", "without_sweeps", "with_sweeps")
FIELDS = ("sha12", "path", *COUNTS, "between_knots_mm", *RESULTS)


def between_knots(sweep: Any) -> float:
    """How far the contact points leave the ball in the middle of the spaces."""
    worst = 0.0
    for a, b in zip(sweep.knots, sweep.knots[1:]):
        jets = sweep.at(0.5 * (a + b), range(9))
        first, second, centre = ([jets[k + j][0] for k in range(3)] for j in (0, 3, 6))
        for point in (first, second):
            worst = max(worst, abs(math.dist(point, centre) - sweep.radius))
    return worst


def moved(payload: bytes, columns: int) -> bytes:
    """The same record with the values of the knots moved by one place."""
    count = struct.unpack_from("<I", payload)[0]
    at = (13 if payload[12] == 4 else 17) + 8 * count
    start = at + 1 + (4 * count if payload[at : at + 1] == b"\0" else 0)
    size = 24 * columns * count
    values = payload[start : start + size]
    return payload[:start] + values[8:] + values[:8] + payload[start + size :]


def measure(job: tuple[str, str, str]) -> dict[str, Any]:
    from catpart.brep import framed_sweeps

    sha12, name, path = job
    row: dict[str, Any] = {"sha12": sha12, "path": name, **dict.fromkeys(COUNTS, 0)}
    worst = 0.0
    for record_class, payload in framed_sweeps._payloads(Path(path).read_bytes()):
        head = struct.unpack_from("<3I", payload) if len(payload) >= 200 else (0, 0, 1)
        if head[1] != 5 or head[0] != head[2] or 240 * head[0] > 2 * len(payload):
            continue
        name = CLASSES[record_class]
        row[f"{name}_records"] += 1
        sweep = framed_sweeps._read(record_class, payload)
        if sweep is None:
            continue
        row[f"{name}_read"] += 1
        columns = 10 if name == "fillet" else 6
        row[f"{name}_control"] += (
            framed_sweeps._read(record_class, moved(payload, columns)) is not None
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


def build(source: Path, emitted: Path | None) -> list[dict[str, str]]:
    results = {}
    if emitted is not None:
        for line in emitted.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            results[row["sha12"]] = row
    rows = []
    for line in source.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["fillet_read"] or row["ruled_read"]:
            found = results.get(row["sha12"], {})
            row |= {name: found.get(name, "") for name in RESULTS}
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
            f"| `{value:#x}` {name} | {parts} | " + " | ".join(map(str, counts)) + " |"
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
        f"and under 1e-4 mm in {under} parts.",
        "",
        "| official run on `main` | with the sweeps | parts |",
        "|---|---|---:|",
    ]
    pairs: dict[tuple[str, str], int] = {}
    for row in rows:
        pair = (row["official"], row["with_sweeps"] or "not run")
        pairs[pair] = pairs.get(pair, 0) + 1
    for (official, after), number in sorted(
        pairs.items(), key=lambda item: (-item[1], item[0])
    ):
        lines.append(f"| `{official}` | `{after}` | {number} |")
    gained = [
        f"`{row['sha12']}`"
        for row in rows
        if row["with_sweeps"] == "emitted"
        and row["without_sweeps"] not in ("", "emitted")
    ]
    lines += [
        "",
        f"Emitted with the sweeps and not without them, in the same tree: {len(gained)} parts"
        + (f", {', '.join(gained)}." if gained else "."),
    ]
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
    mode.add_argument("--build", type=Path, nargs="+", metavar="JSONL")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--corpus-root", type=Path, default=ROOT)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)
    if args.census:
        census(args.census, args.corpus_root, args.jobs)
        return 0
    if args.build:
        rows = build(args.build[0], args.build[1] if len(args.build) > 1 else None)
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
