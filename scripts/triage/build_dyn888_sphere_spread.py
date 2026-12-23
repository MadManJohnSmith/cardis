#!/usr/bin/env python3
"""Build the dyn-888 CSVs and the Result table of its note (N-252, issue #822).

``dyn-888-exact.csv`` has one row per Dev part where a sphere fit passes the
spread gate now and did not before, or the reverse, with the exact STEP result
before and after. ``dyn-888-store-seeds.csv`` has one row per Dev part of the
``unfitted-faces`` family with E5 records: how many face groups stay without a
surface, which class of store record explains them, and the exact STEP result
when that record is used.

Both come from ``exact_step_corpus_run.py`` with the emitters of
``n252_sphere_probe_emitters.py``; the note has the commands. Run::

    build_dyn888_sphere_spread.py --exact LOG BEFORE.jsonl AFTER.jsonl
    build_dyn888_sphere_spread.py --seeds LOG FIXED.jsonl SEEDED.jsonl
    build_dyn888_sphere_spread.py --check    # the table is the CSVs; no corpus
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-888-sphere-spread.md"
EXACT = ROOT / "docs/evidence/data/dyn-888-exact.csv"
SEEDS = ROOT / "docs/evidence/data/dyn-888-store-seeds.csv"
BEGIN = "<!-- dyn-888:result-table:begin (written by the builder from the CSVs; do not edit) -->"
END = "<!-- dyn-888:result-table:end -->"

CLASSES = ("sphere", "torus", "cone", "cylinder", "plane", "none")
EXACT_FIELDS = ("sha12", "path", "accepted_now", "refused_now", "before", "after")
SEED_FIELDS = ("sha12", "path", *CLASSES, "fixed", "seeded")


def _lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _outcomes(path: Path) -> dict[str, dict]:
    """``rel_path`` -> row of one run of the corpus runner."""
    return {row["rel_path"]: row for row in _lines(path)}


def _cause(row: dict) -> str:
    if row["status"] == "exact_ok":
        return "exact_ok"
    return str(row["refusal"] or row["status"]).partition(":")[0]


def _logged(log: Path, field: str, rel_paths) -> dict[str, list]:
    """The last log row of each part; the log has the path on the run's disk."""
    by_name: dict[str, list] = {}
    known = set(rel_paths)
    for row in _lines(log):
        steps = row["path"].split("/")
        for start in range(len(steps)):
            if (rel := "/".join(steps[start:])) in known:
                by_name[rel] = row[field]
                break
    return by_name


def exact_rows(log: Path, before: Path, after: Path) -> list[dict[str, str]]:
    old, new = _outcomes(before), _outcomes(after)
    rows = []
    for rel, gates in _logged(log, "spread", new).items():
        accepted = sum(now > then for then, now in gates)
        refused = sum(now < then for then, now in gates)
        if accepted or refused:
            sha12 = new[rel]["part_id"][:12]
            values = (sha12, rel, accepted, refused, _cause(old[rel]), _cause(new[rel]))
            rows.append(dict(zip(EXACT_FIELDS, map(str, values), strict=True)))
    return sorted(rows, key=lambda row: row["sha12"])


def seed_rows(log: Path, fixed: Path, seeded: Path) -> list[dict[str, str]]:
    old, new = _outcomes(fixed), _outcomes(seeded)
    rows = []
    for rel, groups in _logged(log, "groups", new).items():
        count = Counter(groups)
        values = (
            new[rel]["part_id"][:12],
            rel,
            *(count[name] for name in CLASSES),
            _cause(old[rel]),
            _cause(new[rel]),
        )
        rows.append(dict(zip(SEED_FIELDS, map(str, values), strict=True)))
    return sorted(rows, key=lambda row: row["sha12"])


def summary(exact: list[dict[str, str]], seeds: list[dict[str, str]]) -> str:
    def exact_ok(rows, field: str) -> int:
        return sum(row[field] == "exact_ok" for row in rows)

    lost = sum(row["before"] == "exact_ok" != row["after"] for row in exact)
    lines = [
        ("parts where the spread gate of a sphere fit changes", len(exact)),
        ("of those, exact STEP before", exact_ok(exact, "before")),
        ("of those, exact STEP after", exact_ok(exact, "after")),
        ("exact before and not after", lost),
        ("`unfitted-faces` parts with E5 records", len(seeds)),
        ("of those, exact STEP with the fixed fit", exact_ok(seeds, "fixed")),
        ("of those, exact STEP with the fixed fit and the store records", exact_ok(seeds, "seeded")),
    ]
    for name in CLASSES:
        label = "with no store record" if name == "none" else f"on a store {name}"
        lines.append((f"face groups without a surface, {label}", sum(int(r[name]) for r in seeds)))
    return "\n".join(["| | |", "|---|---|", *(f"| {name} | {value} |" for name, value in lines)])


def render_csv(rows: list[dict[str, str]], fields) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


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
    mode.add_argument("--exact", type=Path, nargs=3, help="write the exact CSV from a log and two runs")
    mode.add_argument("--seeds", type=Path, nargs=3, help="write the seed CSV from a log and two runs")
    mode.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.exact:
        EXACT.write_text(render_csv(exact_rows(*args.exact), EXACT_FIELDS), encoding="utf-8")
    if args.seeds:
        SEEDS.write_text(render_csv(seed_rows(*args.seeds), SEED_FIELDS), encoding="utf-8")
    exact, seeds = read_csv(EXACT), read_csv(SEEDS)
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note, summary(exact, seeds))
    if args.check:
        if want != note:
            print("dyn-888: FAIL, the table of the note is not the CSVs", file=sys.stderr)
            return 1
        print(f"dyn-888: ok, {len(exact)} + {len(seeds)} row(s)")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-888: {len(exact)} + {len(seeds)} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
