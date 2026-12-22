#!/usr/bin/env python3
"""Census of the corner refits of the 18 parts of issue #866 (N-451, dyn-892).

The exact emitter stops at the first corner that it refuses, so a plain run
shows one vertex. This script puts a counter around
``exact_solid._accept_corner_refit`` and lets the emitter go on after a
refusal. It decides every corner twice: with the limit of today, and with the
limit that N-401 had, before #1099 added the rounding term to the fit envelope.
It edits no decoder and opens only the 18 Dev parts of the list.

    python scripts/triage/n451_corner_census.py --corpus-root DIR --part 28a7585a1d91 --out rows/
    python scripts/triage/n451_corner_census.py --merge rows/ --earlier old-rows/
    python scripts/triage/n451_corner_census.py --check         # the table is the CSV; no corpus

``--merge`` writes the CSV and the table of the note. Some parts stop today
before their corners are read. ``--earlier`` has their rows from a checkout that
still reached them, and ``refits_code`` says which one.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
N401 = ROOT / "docs/evidence/data/n401-dev-parts.csv"
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-892-corner-refit-census.md"
CSV = ROOT / "docs/evidence/data/dyn-892-corner-refit-census.csv"
BEGIN = "<!-- dyn-892:result-table:begin (written by the script from the CSV; do not edit) -->"
END = "<!-- dyn-892:result-table:end -->"
PARTS = (
    "28a7585a1d91 2d59ff1957b9 346091a9dfba 5e5e9258eeb6 688f51d2935d 7b8d01281074 "
    "82acf24bf9ed 86205bfb91f1 89f6f5ec67dd 93ee5c7633eb a10ce6d497d4 a20ea428e8f3 "
    "a7aef50eedd7 b6a5ecc5f1a0 c0b2614649da d1dae6aa80a0 e1e7f5f056ee e7fe38a146ee"
).split()
# n401: the result of N-401. now: the refusal of the emitter today, or
# ``step`` when it writes one (not validated here). refits_code: the last commit
# in ``src/catpart`` of the checkout that gave the columns after it. refits:
# every corner and edge anchor. refused / refused_n401: with each limit. kept_seed: the corner
# stays where the file has it, because the refit would move it too far.
# worst_kept_shift_mm: the largest move so avoided. worst_excess_mm: how far
# the refused_n401 corners were over that limit.
FIELDS = (
    "sha12",
    "path",
    "n401",
    "now",
    "refits_code",
    "refits",
    "refused_n401",
    "worst_excess_mm",
    "refused",
    "kept_seed",
    "worst_kept_shift_mm",
)


def dev_part(sha12: str, corpus_root: Path) -> tuple[str, Path]:
    if sha12 not in PARTS:
        raise SystemExit(f"n451: {sha12} is not in the list of the issue")
    for row in read_csv(MANIFEST):
        if (
            row["split"] == "dev"
            and row["kind"] == "part"
            and row["sha256"][:12] == sha12
        ):
            path = corpus_root / row["local_path"]
            if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
                raise SystemExit(f"n451: {path} is not the file of the manifest")
            return row["local_path"].removeprefix("corpus/"), path
    raise SystemExit(f"n451: {sha12} is not a Dev part")


def measure(sha12: str, corpus_root: Path) -> dict[str, str]:
    sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts/triage")]
    from exact_step_emitter import emit_exact_step

    from catpart.brep import exact_solid

    name, path = dev_part(sha12, corpus_root)
    accept, limit_of = (
        exact_solid._accept_corner_refit,
        exact_solid._corner_residual_limit,
    )
    old_limits: list[float] = []
    excess: list[float] = []
    kept: list[float] = []
    refits = refused = 0

    def both_limits(surfaces: Any, seed: Any) -> float:
        exact_solid.CORNER_FIT_ENVELOPE_ROUNDING = False
        old_limits.append(limit_of(surfaces, seed))
        exact_solid.CORNER_FIT_ENVELOPE_ROUNDING = True
        return limit_of(surfaces, seed)

    def counted(
        solved: Any, seed: Any, shift_limit: float, residual_limit: float
    ) -> Any:
        nonlocal refits, refused
        refits += 1
        old_limit = old_limits.pop()
        if accept(solved, seed, shift_limit, old_limit)[1] is not None:
            excess.append(solved.seed_residual_mm - old_limit)
        point, refusal, action = accept(solved, seed, shift_limit, residual_limit)
        if action == "seed":
            kept.append(solved.shift_mm)
        if refusal is not None:
            refused += 1
            return seed, None, "seed"
        return point, refusal, action

    exact_solid._corner_residual_limit = both_limits
    exact_solid._accept_corner_refit = counted
    export = emit_exact_step(path)[0]
    before = {row["sha256"][:12]: row for row in read_csv(N401)}[sha12]
    return {
        "sha12": sha12,
        "path": name,
        "n401": before["refusal"] or before["status"],
        "now": (export.refusal or "step").split(":")[0],
        "refits_code": subprocess.run(
            ["git", "log", "-1", "--format=%h", "--abbrev=8", "--", "src/catpart"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip(),
        "refits": str(refits),
        "refused_n401": str(len(excess)),
        "worst_excess_mm": f"{max(excess):.3g}" if excess else "",
        "refused": str(refused),
        "kept_seed": str(len(kept)),
        "worst_kept_shift_mm": f"{max(kept):.3g}" if kept else "",
    }


def load(directory: Path, sha12: str) -> dict[str, str]:
    return json.loads((directory / f"{sha12}.json").read_text(encoding="utf-8"))


def summary(rows: list[dict[str, str]]) -> str:
    names = ("refits", "refused_n401", "refused", "kept_seed")

    def line(label: str, some: list[dict[str, str]]) -> str:
        counts = (sum(int(row[name]) for row in some) for name in names)
        return f"| {label} | {len(some)} | " + " | ".join(map(str, counts)) + " |"

    out = [
        "| emitter today | parts | corner refits | refused by the N-401 limit "
        "| refused by the limit of today | corner kept |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for now in sorted({row["now"] for row in rows}):
        out.append(line(f"`{now}`", [row for row in rows if row["now"] == now]))
    out.append(line("all", rows))
    out += [
        "",
        "| code that read the corners (`refits_code`) | parts | corner refits "
        "| refused by the N-401 limit | refused by the limit of today | corner kept |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for code in sorted({row["refits_code"] for row in rows}):
        out.append(line(f"`{code}`", [row for row in rows if row["refits_code"] == code]))
    excess = max(float(row["worst_excess_mm"]) for row in rows if row["worst_excess_mm"])
    shifts = sorted(
        (float(row["worst_kept_shift_mm"]), row["sha12"])
        for row in rows
        if row["worst_kept_shift_mm"]
    )
    out += [
        "",
        f"* Largest `worst_excess_mm`: {excess:.2g} mm.",
        f"* `worst_kept_shift_mm`: {shifts[-1][0]:g} mm in `{shifts[-1][1]}`, and from "
        f"{shifts[0][0]:g} to {shifts[-2][0]:g} mm in the other {len(shifts) - 1} parts that have one.",
    ]
    for row in rows:
        if not row["worst_kept_shift_mm"]:
            out.append(
                f"* `{row['sha12']}`: {row['refits']} refits, all of them taken. "
                f"N-401 has it as `{row['n401']}`."
            )
    return "\n".join(out)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def splice(note: str, table: str) -> str:
    """The note with the text between BEGIN and END replaced by the table."""
    head, begin, rest = note.partition(BEGIN + "\n")
    _, end, tail = rest.partition(END)
    if not begin or not end:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--part", help="measure one part (sha12)")
    mode.add_argument("--merge", type=Path, help="join the rows of --part")
    mode.add_argument("--check", action="store_true", help="compare, write nothing")
    parser.add_argument(
        "--earlier", type=Path, help="with --merge: rows of an earlier checkout"
    )
    parser.add_argument("--corpus-root", type=Path, default=ROOT)
    parser.add_argument("--out", type=Path, help="with --part: directory of the row")
    args = parser.parse_args(argv)
    if args.part:
        if not args.out:
            parser.error("--part needs --out")
        row = measure(args.part, args.corpus_root)
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / f"{args.part}.json").write_text(json.dumps(row), encoding="utf-8")
        print(json.dumps(row))
        return 0
    if args.merge:
        rows = [load(args.merge, sha) for sha in PARTS]
        for row in rows:
            if (
                row["refits"] == "0"
                and args.earlier
                and (args.earlier / f"{row['sha12']}.json").is_file()
            ):
                row |= load(args.earlier, row["sha12"]) | {"now": row["now"]}
        CSV.write_text(render_csv(rows), encoding="utf-8")
    rows = read_csv(CSV)
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note, summary(rows))
    if args.check:
        if [row["sha12"] for row in rows] != PARTS or want != note:
            print(
                "dyn-892: FAIL, the CSV or the table of the note is not right",
                file=sys.stderr,
            )
            return 1
        print(f"dyn-892: ok, {len(rows)} row(s)")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-892: {len(rows)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
