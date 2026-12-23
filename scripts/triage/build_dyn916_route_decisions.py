#!/usr/bin/env python3
"""dyn-916 (#80): do the four routes that change no Dev export run anywhere?

Two committed tables feed the note:

* ``dyn-916-dev-routes.csv``: one row per Dev part, how often each route ran and
  whether it was adopted, from ``p4_route_firings.measure``;
* ``dyn-916-benchmark-routes.csv``: the same count for the external benchmarks
  (``F_ext``, never Dev), from the run that ``claude-tardis`` posted in #80.

Dev only (ADR-0005): the manifest rows are filtered to ``split == dev`` before a
path is built.  ``p4_route_firings.py`` itself reads every split, so its ``main``
is not used here.

Run::

    python scripts/triage/build_dyn916_route_decisions.py --measure --corpus-root DIR
    python scripts/triage/build_dyn916_route_decisions.py --check   # corpus-free
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).resolve().parent)]

import p4_route_firings as firings  # noqa: E402

DATA = ROOT / "docs/evidence/data"
DEV = DATA / "dyn-916-dev-routes.csv"
BENCHMARKS = DATA / "dyn-916-benchmark-routes.csv"
NOTE = ROOT / "docs/evidence/2026-12-23-dyn-916-route-decisions.md"
BEGIN = "<!-- dyn-916:table:begin (written by the builder from the CSVs; do not edit) -->"
END = "<!-- dyn-916:table:end -->"

ROUTES = {
    "dedup": ("unordered dedup", "dedup"),
    "relist": ("relist skip", "relist"),
    "multiregion": ("multi-region decode", "multiregion"),
    "grid": ("point-grid meshing", "grid-scan"),
}
FIELDS = ("sha12", "exported", *(f"{r}_{k}" for r in ROUTES for k in ("called", "adopted")))


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def dev_parts() -> list[dict[str, str]]:
    rows = [r for r in _read(firings.MANIFEST) if r["split"] == "dev" and r["kind"] == "part"]
    return sorted(rows, key=lambda r: r["sha256"])


def run(corpus_root: Path, workers: int) -> list[dict[str, str]]:
    jobs = [
        (r["sha256"], "dev", str(corpus_root / r["local_path"]))
        for r in dev_parts()
        if (corpus_root / r["local_path"]).is_file()
    ]
    rows = []
    with ProcessPoolExecutor(workers, initializer=firings._install) as pool:
        for rec in pool.map(firings.measure, jobs, chunksize=1):
            row = {"sha12": rec["sha256"][:12], "exported": str(int(rec["ok"]))}
            for route, (_label, call) in ROUTES.items():
                row[f"{route}_called"] = str(rec["calls"].get(call, 0))
                row[f"{route}_adopted"] = str(int(rec.get("adopted", {}).get(route, False)))
            rows.append(row)
    return rows


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render_table(dev: list[dict[str, str]], bench: list[dict[str, str]]) -> str:
    head = ["Corpus", "Parts", *(f"{label}, called / adopted" for label, _ in ROUTES.values())]
    lines = ["| " + " | ".join(head) + " |", "|---|" + "---:|" * (len(head) - 1)]
    cells = [
        f"{sum(r[f'{k}_called'] != '0' for r in dev):,} / {sum(r[f'{k}_adopted'] == '1' for r in dev):,}"
        for k in ROUTES
    ]
    lines.append(f"| Dev | {len(dev):,} | " + " | ".join(cells) + " |")
    for b in bench:
        cells = [f"{b[f'{k}_called'] or '-'} / {b[f'{k}_adopted']}" for k in ROUTES]
        lines.append(f"| {b['benchmark']} | {b['parts']} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _old, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.name}: table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def check() -> int:
    dev = _read(DEV)
    problems = []
    known = {r["sha256"][:12] for r in dev_parts()}
    if not {r["sha12"] for r in dev} <= known or len({r["sha12"] for r in dev}) != len(dev):
        problems.append("the Dev table has a part twice, or one that is not a Dev part")
    note = NOTE.read_text(encoding="utf-8")
    if splice(note, render_table(dev, _read(BENCHMARKS))) != note:
        problems.append("the note's table is not what the CSVs give")
    for problem in problems:
        print(f"dyn-916: {problem}", file=sys.stderr)
    print("dyn-916: FAIL" if problems else f"dyn-916: OK ({len(dev)} Dev parts)")
    return 1 if problems else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--measure", action="store_true")
    ap.add_argument("--corpus-root", type=Path)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    if args.check:
        return check()
    if args.measure:
        if args.corpus_root is None:
            ap.error("--measure needs --corpus-root")
        DEV.write_text(render_csv(run(args.corpus_root, args.workers)), encoding="utf-8")
    note = NOTE.read_text(encoding="utf-8")
    NOTE.write_text(splice(note, render_table(_read(DEV), _read(BENCHMARKS))), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
