#!/usr/bin/env python3
"""Find the parts that the rules of dyn-934 touch, and build its CSV (#1282).

``--touched OUT.csv`` renders each Dev part that writes a STEP file, or stops
at one of the refusals of #1282, and writes the parts where a rule acts, as a
manifest for ``exact_step_corpus_run.py``, with the rules in ``rules``.

``--from-run TOUCHED.csv RUN.jsonl`` joins that list and the official runner's
output with the official run before (dyn-936) into ``PARTS``.

Run::

    python scripts/triage/build_dyn934_face_bounds.py --corpus-root DIR --touched OUT.csv
    python scripts/triage/exact_step_corpus_run.py --manifest OUT.csv --corpus-root DIR \
        --emitter exact_step_emitter:emit_exact_step --out-jsonl RUN.jsonl
    python scripts/triage/build_dyn934_face_bounds.py --from-run OUT.csv RUN.jsonl
    python scripts/triage/build_dyn934_face_bounds.py          # write the note's table
    python scripts/triage/build_dyn934_face_bounds.py --check  # compare, write nothing
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import multiprocessing
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2026-12-23-dyn-934-face-bounds.md"
PARTS = DATA / "dyn-934-parts.csv"
OFFICIAL = DATA / "dyn936-dev-parts.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
BEGIN = "<!-- dyn-934:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-934:result-table:end -->"
FIELDS = ("sha12", "rules", "before_status", "before_cause", "after_status", "after_cause", "change")
RULES = {
    "holes": "a sphere with only holes",
    "rings": "a tube with a ring at each end",
    "touch": "a circle that touches a border",
    "seam": "a cylinder with a rim in two halves",
    "flat": "a corner of one flat side in pieces",
}
CAUSES = ("exact_ok", "rule3", "worker", "loop-role", "corner-refit", "shell-wire", "BRepCheck")


def _read(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _text(fields: tuple[str, ...], rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def rules_used(path: Path) -> str:
    """The rules that act while the writer renders one part."""
    sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts/triage")]
    import exact_step_emitter
    from catpart.brep import exact_solid as writer

    used = set()

    def watch(name: str, acted) -> None:
        plain = getattr(writer, name)

        def call(*args, **kwargs):
            result = plain(*args, **kwargs)
            rule = acted(args, result)
            if rule:
                used.add(rule)
            return result

        setattr(writer, name, call)
        restore.append((name, plain))

    def halves(args, seam) -> str:
        sizes = [len(loop.edge_uses) for loop in args[0].loops]
        return "seam" if seam and 1 not in sizes else ""

    def only_holes(args, _loops) -> str:
        try:
            dict(restore)["_classify_periodic_uv_loops"](*args)  # without the sign of a hole
        except writer.ExactSolidError:
            return "holes"
        return ""

    restore: list = []
    watch("_seam_reference", halves)
    watch("_rings_of_a_tube", lambda _args, rings: rings and "rings")
    watch(
        "_rims_through_touching_vertices",
        lambda args, rims: any(a is not b for a, b in zip(args[1], rims)) and "touch",
    )
    watch("_least_squares_planes", lambda _args, corner: corner is None and "flat")
    watch("_classify_periodic_uv_loops", only_holes)
    try:
        exact_step_emitter.emit_exact_step(path)
    finally:
        for name, plain in restore:
            setattr(writer, name, plain)
    return " ".join(rule for rule in RULES if rule in used)


def _rules_of(job: tuple[str, Path]) -> tuple[str, str]:
    return job[0], rules_used(job[1])


def touched(out: Path, corpus: Path, jobs: int) -> None:
    causes = {row["sha256"]: row["primary_cause"] for row in _read(OFFICIAL)}
    rows = {
        row["sha256"]: row
        for row in _read(MANIFEST)
        if causes.get(row["sha256"], "").startswith(CAUSES)
        and (corpus / row["local_path"]).exists()
    }
    work = [(sha, corpus / row["local_path"]) for sha, row in rows.items()]
    with multiprocessing.Pool(jobs) as pool:
        used = {sha: rules for sha, rules in pool.imap_unordered(_rules_of, work) if rules}
    fields = (*next(iter(rows.values())), "rules")
    out.write_text(
        _text(fields, [{**row, "rules": used[sha]} for sha, row in rows.items() if sha in used]),
        encoding="utf-8",
    )
    print(f"dyn-934: {len(rows)} parts rendered, a rule acts in {len(used)}")


def _cause(status: str, text: str) -> str:
    return "" if status == "exact_ok" else text.split(":", 1)[0]


def _change(before: str, after: str) -> str:
    if (before == "exact_ok") == (after == "exact_ok"):
        return "same"
    return "gained" if after == "exact_ok" else "lost"


def from_run(manifest: Path, run: Path) -> None:
    official = {row["sha256"]: row for row in _read(OFFICIAL)}
    rules = {row["sha256"]: row["rules"] for row in _read(manifest)}
    parts = []
    for row in sorted(
        map(json.loads, run.read_text(encoding="utf-8").splitlines()), key=lambda row: row["part_id"]
    ):
        sha, status = row["part_id"], row["status"]
        old = official[sha]
        was = _cause(old["status"], old["refusal"] or old["primary_cause"])
        now = _cause(status, row["refusal"] or "")
        change = _change(old["status"], status)
        parts.append(
            dict(zip(FIELDS, (sha[:12], rules[sha], old["status"], was, status, now, change)))
        )
    PARTS.write_text(_text(FIELDS, parts), encoding="utf-8")


def note_text(note: str) -> str:
    parts = _read(PARTS)
    lines = ["| Rule | Parts where it acts | Exact before | Exact after | Lost |", "|---|---|---|---|---|"]
    for rule, words in {**RULES, "": "**all**"}.items():
        rows = [part for part in parts if not rule or rule in part["rules"].split()]
        before = sum(part["before_status"] == "exact_ok" for part in rows)
        after = sum(part["after_status"] == "exact_ok" for part in rows)
        lost = sum(part["change"] == "lost" for part in rows)
        lines.append(f"| {words} | {len(rows)} | {before} | {after} | {lost} |")
    head, rest = note.split(BEGIN, 1)
    return "\n".join((f"{head}{BEGIN}", *lines, f"{END}{rest.split(END, 1)[1]}"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Parts and table of dyn-934")
    parser.add_argument("--corpus-root", type=Path, help="root of the manifest's local_path")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--touched", type=Path, help="write the parts where a rule acts")
    parser.add_argument("--from-run", type=Path, nargs=2, metavar=("TOUCHED", "RUN"))
    parser.add_argument("--check", action="store_true", help="compare the note, write nothing")
    args = parser.parse_args(argv)
    if args.touched:
        touched(args.touched, args.corpus_root, args.jobs)
        return 0
    if args.from_run:
        from_run(*args.from_run)
    note = NOTE.read_text(encoding="utf-8")
    want = note_text(note)
    if args.check:
        print(f"dyn-934: {'ok' if note == want else 'stale: ' + NOTE.name}")
        return int(note != want)
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-934: wrote the table of {NOTE.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
