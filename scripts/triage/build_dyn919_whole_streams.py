#!/usr/bin/env python3
"""The parts whose streams are in pieces, before and after the writer reads them whole (#1233).

    python scripts/triage/build_dyn919_whole_streams.py --build --corpus-root DIR --runs RUNS
    python scripts/triage/build_dyn919_whole_streams.py --check    # no corpus

``RUNS`` has ``base/<sha12>/p.jsonl`` and ``head/<sha12>/p.jsonl``, from
``exact_step_corpus_run.py`` with ``--part-timeout-s 300``.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
OUT = ROOT / "docs/evidence/data/dyn-919-whole-streams.csv"
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-919-whole-streams.md"
PARTS = ROOT / "docs/evidence/data/dyn890-dev-parts.csv"
OK = "exact_ok"
FIELDS = (
    "sha12", "local_path", "moved", "surfaces_raw", "surfaces_whole",
    "before", "after", "max_vertex_dist_mm", "rel_volume_err", "volume_tol_rel",
)


def _status(row: dict) -> str:
    refusal = row["refusal"] or ""
    if row["status"] == "emitter_refused":
        return refusal.split(":")[0]
    if row["status"] == "error":
        return "timeout" if "timeout" in refusal else "error"
    return row["status"]


def _read(runs: Path, side: str, sha12: str) -> dict:
    return json.loads((runs / side / sha12 / "p.jsonl").read_text(encoding="utf-8").splitlines()[0])


def build(corpus: Path, runs: Path) -> list[dict]:
    from catpart.geometry.surface import decode_exact_surfaces
    from catpart.stream_pieces import in_one_piece

    with PARTS.open(newline="", encoding="utf-8") as handle:
        paths = {r["sha256"][:12]: r["local_path"] for r in csv.DictReader(handle)}
    rows = []
    for folder in sorted((runs / "head").iterdir()):
        sha12 = folder.name
        raw = (corpus / paths[sha12]).read_bytes()
        whole = in_one_piece(raw)
        before, after = _read(runs, "base", sha12), _read(runs, "head", sha12)
        row = {
            "sha12": sha12, "local_path": paths[sha12],
            "moved": "yes" if whole is not raw else "no",
            "surfaces_raw": len(decode_exact_surfaces(raw)),
            "surfaces_whole": len(decode_exact_surfaces(whole)),
            "before": _status(before), "after": _status(after),
        }
        for field in ("max_vertex_dist_mm", "rel_volume_err", "volume_tol_rel"):
            value = after["status"] == OK and after[field]
            row[field] = f"{value:.3g}" if value else ""
        rows.append(row)
    return rows


def summary(rows: list[dict]) -> dict[str, int]:
    return {
        "measured": len(rows),
        "moved": sum(r["moved"] == "yes" for r in rows),
        "more": sum(int(r["surfaces_whole"]) > int(r["surfaces_raw"]) for r in rows),
        "fewer": sum(int(r["surfaces_whole"]) < int(r["surfaces_raw"]) for r in rows),
        "gained": sum(r["after"] == OK != r["before"] for r in rows),
        "lost": sum(r["before"] == OK != r["after"] for r in rows),
    }


def check() -> list[str]:
    with OUT.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    total = summary(rows)
    text = " ".join(NOTE.read_text(encoding="utf-8").split())
    failures = [
        f"{r['sha12']}: no stream moved, but the surfaces differ"
        for r in rows
        if r["moved"] == "no" and r["surfaces_raw"] != r["surfaces_whole"]
    ]
    for claim in (
        f"**{total['gained']} of the {total['measured']} parts become exact, and {total['lost']} are lost.**",
        f"{total['more']} parts give more surfaces and {total['fewer']} give fewer",
    ):
        if claim not in text:
            failures.append(f"note: it does not say {claim}")
    failures += [
        f"note: {r['sha12']} is gained and is not named"
        for r in rows
        if r["after"] == OK != r["before"] and r["sha12"] not in text
    ]
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--runs", type=Path)
    args = parser.parse_args(argv)
    if args.check:
        failures = check()
        print("\n".join(failures) or "dyn-919 --check: ok")
        return bool(failures)
    rows = build(args.corpus_root, args.runs)
    with OUT.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(summary(rows), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
