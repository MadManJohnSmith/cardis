#!/usr/bin/env python3
"""The solids that the framed records of ``CATPrtCont`` store (dyn-935, issue #1283).

``--measure ROOT`` writes the solid of each Dev part that has such records, and
keeps how it ends: ``step`` or the refusal.  ``--batch DIR`` also leaves the
STEP files there with four lists for ``exact_step_validate.py --batch-jsonl``.
The validator needs OCCT, so ``--verdicts DIR`` adds its answers from the
``res-*.jsonl`` files of that folder.  ``--check`` needs no corpus: it builds
the tables of the note again from the CSV.

Run::

    python scripts/triage/build_dyn935_framed_solids.py --measure CORPUS_ROOT --batch DIR
    python scripts/triage/build_dyn935_framed_solids.py --verdicts DIR
    python scripts/triage/build_dyn935_framed_solids.py          # the tables of the note
    python scripts/triage/build_dyn935_framed_solids.py --check  # compare, write nothing
"""

from __future__ import annotations

import argparse
import collections
import csv
import functools
import io
import json
import signal
import sys
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.brep.framed_solid import framed_solid_step  # noqa: E402
from catpart.geometry.export import ExportError, export_mesh_with_faces  # noqa: E402

MANIFEST = ROOT / "manifests/corpus-manifest.csv"
OFFICIAL = ROOT / "docs/evidence/data/dyn938-dev-parts.csv"
FORMS = ROOT / "docs/evidence/data/dyn-902-framed-brep-parts.csv"
NOTE = ROOT / "docs/evidence/2026-12-23-dyn-935-framed-solids.md"
CSV = ROOT / "docs/evidence/data/dyn-935-framed-solids.csv"
BEGIN = "<!-- dyn-935:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-935:result-table:end -->"
FIELDS = ("sha12", "form", "dyn938", "outcome", "faces", "verdict")
#: The limit of the official runner (``--part-timeout-s``).
PART_LIMIT_S = 300
LISTS = 4


def _measure_part(batch: Path | None, job: tuple[str, str, str, Path]) -> dict[str, str]:
    sha12, form, official, path = job
    row = dict.fromkeys(FIELDS, "") | {"sha12": sha12, "form": form, "dyn938": official}

    def stop(*_args: object) -> None:
        raise TimeoutError

    signal.signal(signal.SIGALRM, stop)
    signal.alarm(PART_LIMIT_S)
    try:
        data = path.read_bytes()
        _summary, vertices, triangles, groups = export_mesh_with_faces(data)
        export = framed_solid_step(data, vertices, groups)
    except TimeoutError:
        return row | {"outcome": "timeout"}
    except ExportError:
        return row | {"outcome": "no-mesh"}
    finally:
        signal.alarm(0)
    if export.refusal is not None:
        return row | {"outcome": export.refusal.removeprefix("stored-solid: ").split(":")[0]}
    if batch is not None:
        step = batch / "step" / f"{sha12}.stp"
        step.write_text(export.step_text, encoding="utf-8")
        item = {
            "id": sha12,
            "step": str(step),
            "vertices": [list(map(float, vertex)) for vertex in vertices],
            "triangles": [list(map(int, triangle)) for triangle in triangles],
            "chord_tol": export.chord_vol_tol_rel,
        }
        (batch / "step" / f"{sha12}.json").write_text(json.dumps(item), encoding="utf-8")
    return row | {"outcome": "step", "faces": str(len(export.faces))}


def measure(corpus: Path, batch: Path | None, only: set[str]) -> None:
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        paths = {
            row["sha256"][:12]: corpus / row["local_path"]
            for row in csv.DictReader(fh)
            if row["split"] == "dev"
        }
    with OFFICIAL.open(newline="", encoding="utf-8") as fh:
        official = {row["sha256"][:12]: row["status"] for row in csv.DictReader(fh)}
    with FORMS.open(newline="", encoding="utf-8") as fh:
        forms = {row["sha12"]: row["form"] for row in csv.DictReader(fh)}
    jobs = [
        (part, form, official[part], paths[part])
        for part, form in forms.items()
        if form in ("ids", "no ids") and part in official and paths[part].exists()
        if not only or part in only
    ]
    if batch is not None:
        (batch / "step").mkdir(parents=True, exist_ok=True)
    rows = {row["sha12"]: row for row in _read()} if CSV.exists() and only else {}
    with Pool() as pool:
        for row in pool.imap_unordered(functools.partial(_measure_part, batch), jobs):
            print(*(row[name] or "-" for name in FIELDS), flush=True)
            rows[row["sha12"]] = row
    CSV.write_text(render_csv([rows[key] for key in sorted(rows)]), encoding="utf-8")
    if batch is not None:
        _lists(batch, [part for part, *_rest in jobs if rows[part]["outcome"] == "step"])


def _lists(batch: Path, parts: list[str]) -> None:
    """Four lists of about the same size, each one from the smallest part."""
    items = {part: batch / "step" / f"{part}.json" for part in parts}
    lists: list[list[str]] = [[] for _ in range(LISTS)]
    sizes = [0] * LISTS
    for part in sorted(parts, key=lambda p: -items[p].stat().st_size):
        least = sizes.index(min(sizes))
        lists[least].insert(0, part)
        sizes[least] += items[part].stat().st_size
    for index, names in enumerate(lists):
        with (batch / f"lote-{index}.jsonl").open("w", encoding="utf-8") as fh:
            for part in names:
                fh.write(items[part].read_text(encoding="utf-8") + "\n")
    for item in items.values():
        item.unlink()


def add_verdicts(batch: Path) -> None:
    """``exact``, or which rule fails, from the results of the validator."""
    found = {}
    for path in sorted(batch.glob("res-*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            result = json.loads(line)
            found[result["id"]] = _verdict(result)
    rows = _read()
    for row in rows:
        if row["outcome"] == "step":
            row["verdict"] = found.get(row["sha12"], row["verdict"])
    CSV.write_text(render_csv(rows), encoding="utf-8")


def _verdict(result: dict) -> str:
    if result["ok"]:
        return "exact"
    if str(result.get("refusal", "")).startswith("worker"):
        return "validator-timeout"
    if not result.get("is_valid"):
        return "not-valid"
    for rule in (1, 2, 3):
        if not result.get(f"rule{rule}_ok"):
            return f"rule-{rule}"
    return "refused"


def _read() -> list[dict[str, str]]:
    with CSV.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if not rows or tuple(rows[0]) != FIELDS:
        raise SystemExit(f"dyn-935: {CSV.name} has other columns")
    return rows


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _count(number: int) -> str:
    """A count of rows, with the tag that ``check_note_figures.py`` asks for."""
    return f"{number} [derived: rows]" if number > 9 else str(number)


def build() -> str:
    """How each group of parts ends, what the validator says, and the refusals."""
    rows = _read()
    verdicts = sorted({row["verdict"] or "not run" for row in rows if row["outcome"] == "step"})
    lines = [
        "| in dyn-938 | records | parts | STEP written | " + " | ".join(verdicts) + " |",
        "|---|---|---:|---:|" + "---:|" * len(verdicts),
    ]
    for official, form in sorted({(row["dyn938"], row["form"]) for row in rows}):
        group = [row for row in rows if (row["dyn938"], row["form"]) == (official, form)]
        written = [row["verdict"] or "not run" for row in group if row["outcome"] == "step"]
        counts = " | ".join(_count(written.count(verdict)) for verdict in verdicts)
        lines.append(
            f"| {official} | {form.replace('no ids', 'positions')} "
            f"| {_count(len(group))} | {_count(len(written))} | {counts} |"
        )
    kinds = ("exact_ok", "other")
    refused = collections.Counter(
        (row["outcome"], kinds[row["dyn938"] != "exact_ok"])
        for row in rows
        if row["outcome"] != "step"
    )
    lines += [
        "",
        "| why no STEP | exact in dyn-938 | not exact |",
        "|---|---:|---:|",
    ]
    lines += [
        f"| `{reason}` | " + " | ".join(_count(refused[reason, kind]) for kind in kinds) + " |"
        for reason in sorted({reason for reason, _kind in refused})
    ]
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    """The note with the text between BEGIN and END replaced by the tables."""
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--measure", type=Path, metavar="ROOT", help="write the solids")
    parser.add_argument("--parts", type=Path, metavar="FILE", help="measure only these sha12")
    parser.add_argument("--batch", type=Path, metavar="DIR", help="leave the STEP files there")
    parser.add_argument("--verdicts", type=Path, metavar="DIR", help="add the validator's answers")
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.measure:
        only = set(args.parts.read_text(encoding="utf-8").split()) if args.parts else set()
        measure(args.measure, args.batch, only)
        return 0
    if args.verdicts:
        add_verdicts(args.verdicts)
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note, build())
    if args.check:
        if note != want:
            print("dyn-935: FAIL, the tables of the note are out of date", file=sys.stderr)
            return 1
        print("dyn-935: ok")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-935: wrote the tables of {NOTE.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
