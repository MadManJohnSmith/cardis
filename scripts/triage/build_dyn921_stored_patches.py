#!/usr/bin/env python3
"""What the stored B-spline patches do to the refused parts (#1238, dyn-921).

    python scripts/triage/build_dyn921_stored_patches.py --emit out.jsonl \\
        --corpus-root DIR [--tree CHECKOUT] [--timeout SECONDS] [PART ...]
    python scripts/triage/build_dyn921_stored_patches.py --build before.jsonl after.jsonl
    python scripts/triage/build_dyn921_stored_patches.py --check

``--emit`` runs the emitter of a checkout, this one by default, on some Dev
parts.  With no PART it takes the ones that the official run of dyn-930 refused
with ``unfitted-faces`` or ``edge-spline-exceeded`` and that store a B-spline
surface.  OCCT does not run, so ``emitted`` is not ``exact_ok``.

``--build`` puts the run on the checkout without the change next to the one with
it, and writes the CSV and the table of the note.  ``--check`` reads only the repository.
"""

from __future__ import annotations

import argparse
import csv
import functools
import json
import signal
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
OFFICIAL = DATA / "dyn930-dev-parts.csv"
CSV = DATA / "dyn-921-stored-patches.csv"
NOTE = ROOT / "docs/evidence/2026-12-23-dyn-921-stored-patches.md"
BEGIN = "<!-- dyn-921:result-table:begin (written by the script from the CSV; do not edit) -->"
END = "<!-- dyn-921:result-table:end -->"
FIELDS = ("sha12", "path", "before", "after", "stored_faces")
RETRY = ("unfitted-faces", "edge-spline-exceeded")


class Late(BaseException):
    """The part is over its time.  No ``except Exception`` can hide it."""


def emit(job: tuple[str, str, str], timeout: int) -> dict[str, object]:
    """How the emitter ends on one part."""
    from exact_step_emitter import emit_exact_step

    def late(*_args: object) -> None:
        raise Late

    signal.signal(signal.SIGALRM, late)
    signal.alarm(timeout)
    row: dict[str, object] = {"sha12": job[0], "path": job[1]}
    try:
        export = emit_exact_step(Path(job[2]))[0]
    except Late:
        return row | {"result": "timeout", "stored_faces": ""}
    finally:
        signal.signal(signal.SIGALRM, signal.SIG_IGN)
        signal.alarm(0)
    # The second try gives its own reason, and it is the one that counts here.
    retry = export.metadata.get("stored_surface_retry")
    return row | {
        "result": retry or export.refusal or "emitted",
        "stored_faces": export.metadata.get("stored_surface_groups", ""),
    }


def has_patch(path: Path) -> bool:
    from catpart.geometry.surface import decode_exact_surfaces

    return bool(decode_exact_surfaces(path.read_bytes()))


def run(out: Path, args: argparse.Namespace) -> None:
    csv.field_size_limit(1 << 30)
    sys.path[:0] = [str(args.tree / "src"), str(args.tree / "scripts/triage")]
    jobs = []
    for row in csv.DictReader(OFFICIAL.open(newline="", encoding="utf-8")):
        sha12, path = row["sha256"][:12], args.corpus_root / row["local_path"]
        wanted = sha12 in args.parts if args.parts else row["refusal"] in RETRY
        if wanted and path.is_file() and (args.parts or has_patch(path)):
            jobs.append((sha12, row["local_path"].removeprefix("corpus/"), str(path)))
    one = functools.partial(emit, timeout=args.timeout)
    with Pool(args.jobs, maxtasksperchild=1) as pool, out.open("w") as fh:
        for result in pool.imap_unordered(one, jobs):
            fh.write(json.dumps(result, ensure_ascii=False) + "\n")
            fh.flush()
    print(f"dyn-921: {len(jobs)} part(s) emitted")


def read_run(path: Path) -> dict[str, dict[str, object]]:
    rows = map(json.loads, path.read_text(encoding="utf-8").splitlines())
    return {row["sha12"]: row for row in rows}


def build(before: Path, after: Path) -> list[dict[str, str]]:
    old, new = read_run(before), read_run(after)
    if old.keys() != new.keys():
        raise SystemExit("dyn-921: the two runs do not have the same parts")
    rows = []
    for sha12, row in sorted(new.items()):
        row |= {"before": old[sha12]["result"], "after": row["result"]}
        rows.append({name: str(row[name]) for name in FIELDS})
    return rows


def table(rows: list[dict[str, str]]) -> str:
    lines = ["| before | after | parts |", "|---|---|---:|"]
    pairs = Counter((row["before"], row["after"]) for row in rows)
    for (before, after), count in sorted(
        pairs.items(), key=lambda item: (-item[1], item[0])
    ):
        lines.append(f"| `{before}` | `{after}` | {count} |")
    new, lost = (
        [f"`{row['sha12']}`" for row in rows if row[last] == "emitted" != row[first]]
        for first, last in (("before", "after"), ("after", "before"))
    )
    lines += ["", f"Parts that write a STEP file only without it: {len(lost)}."]
    lines += ["", f"Parts that write a STEP file only with the change: {len(new)}."]
    lines += ["", "\n".join(" ".join(new[i : i + 6]) for i in range(0, len(new), 6))]
    return "\n".join(lines)


def splice(note: str, text: str) -> str:
    head, begin, rest = note.partition(BEGIN + "\n")
    _, end, tail = rest.partition(END)
    if not begin or not end:
        raise SystemExit("dyn-921: the note has no result-table markers")
    return f"{head}{BEGIN}\n{text}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--emit", type=Path, metavar="OUT")
    mode.add_argument("--build", type=Path, nargs=2, metavar=("BEFORE", "AFTER"))
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--corpus-root", type=Path, default=ROOT)
    parser.add_argument("--tree", type=Path, default=ROOT)
    parser.add_argument("--timeout", type=int, default=200)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("parts", nargs="*", metavar="PART")
    args = parser.parse_args(argv)
    if args.emit:
        run(args.emit, args)
        return 0
    if args.build:
        rows = build(*args.build)
        with CSV.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        note = NOTE.read_text(encoding="utf-8")
        NOTE.write_text(splice(note, table(rows)), encoding="utf-8")
    rows = list(csv.DictReader(CSV.open(newline="", encoding="utf-8")))
    note = NOTE.read_text(encoding="utf-8")
    if splice(note, table(rows)) != note:
        print("dyn-921: FAIL, the table of the note is not the CSV", file=sys.stderr)
        return 1
    print(f"dyn-921: ok, {len(rows)} part(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
