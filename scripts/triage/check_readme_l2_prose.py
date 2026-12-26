#!/usr/bin/env python3
"""Check the L2 quality figures in the README prose (N-704, issue #919).

dyn-277 found four stale figures in ``README.md`` and ``README.es.md``
(``docs/evidence/2026-12-13-dyn-277-site-reaudit.md``).  This checker keeps
them from drifting again.  It recomputes, over the Dev L2 population of the
accepted run named in ``docs/results.md`` and ``README.es.md`` (``RUN_ID``;
the English README links to ``docs/results.md`` for its runs and evidence):

* passing parts with ``quality.declined_total > 0``;
* passing parts with ``quality.dup_pin_loops > 0``;
* the pass rate of the parts with no ``V5R<n>SP`` version marker (the
  dyn-175 band), to one decimal;

and compares every prose occurrence of those figures in both READMEs and in
``docs/results.md`` with the recomputed value.  It also fails when an expected phrase disappears,
so a reworded sentence is reported instead of silently skipped.

The report is committed (``fitness/reports/``), so this check needs no
corpus.  ``--summary`` prints the recomputed figures and each occurrence.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN_ID = "20261226T015858Z-7b6820"
REPORT = ROOT / "fitness" / "reports" / f"{RUN_ID}.json"

RESULTS = "docs/results.md"

# Files that must name RUN_ID.  README.md quotes the figures but leaves run
# names to docs/results.md; it must link there instead (RUN_LINKS).
RUN_NAMED_IN = ("README.es.md", RESULTS)
RUN_LINKS = (("README.md", "](docs/results.md)"),)

# (file, figure, pattern, minimum number of occurrences)
PATTERNS = (
    ("README.md", "declined", r"(\d+) passing(?:\s+Dev)?\s+parts declined geometry", 1),
    ("README.md", "dup_pin", r"(\d+) depend on the `dup-pin`", 1),
    ("README.md", "nomarker_pct", r"tokens\) pass (\d+\.\d+)%", 1),
    (RESULTS, "declined", r"(\d+) passing(?:\s+Dev)?\s+parts declined geometry", 3),
    (RESULTS, "dup_pin", r"(\d+) depend on the `dup-pin`", 2),
    (RESULTS, "nomarker_pct", r"tokens\) pass (\d+\.\d+)%", 1),
    ("README.es.md", "declined", r"(\d+) piezas(?:\s+Dev)?\s+que pasan declinaron", 3),
    ("README.es.md", "dup_pin", r"(\d+) dependen de la inferencia\s+`dup-pin`", 2),
    (
        "README.es.md",
        "nomarker_pct",
        r"sin\s+marcador de versión[\s\S]*?pasan el (\d+\.\d+)%",
        1,
    ),
)


def _nomarker(version: str | None) -> bool:
    return re.match(r"V5R(\d+)SP", version or "") is None


def recompute(report: dict) -> dict[str, str]:
    dev_l2 = [f for f in report["files"] if f["split"] == "dev" and f.get("l2")]
    passing = [f for f in dev_l2 if f["l2"]["status"] == "pass"]
    nomarker = [f for f in dev_l2 if _nomarker(f.get("detected_version"))]
    nomarker_pass = sum(1 for f in nomarker if f["l2"]["status"] == "pass")
    return {
        "dev_l2": str(len(dev_l2)),
        "declined": str(sum(f["l2"]["quality"]["declined_total"] > 0 for f in passing)),
        "dup_pin": str(sum(f["l2"]["quality"]["dup_pin_loops"] > 0 for f in passing)),
        "nomarker_pct": f"{100.0 * nomarker_pass / len(nomarker):.1f}",
        "nomarker": f"{nomarker_pass}/{len(nomarker)}",
    }


def _line(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def check() -> tuple[list[str], dict[str, str], list[str]]:
    errors: list[str] = []
    figures = recompute(json.loads(REPORT.read_text(encoding="utf-8")))
    seen: list[str] = []
    for name in RUN_NAMED_IN:
        if RUN_ID not in (ROOT / name).read_text(encoding="utf-8"):
            errors.append(f"{name} no longer names run {RUN_ID}; update RUN_ID")
    for name, link in RUN_LINKS:
        if link not in (ROOT / name).read_text(encoding="utf-8"):
            errors.append(f"{name} no longer links to {RESULTS}, where its run is named")
    for name, figure, pattern, minimum in PATTERNS:
        text = (ROOT / name).read_text(encoding="utf-8")
        matches = list(re.finditer(pattern, text))
        if len(matches) < minimum:
            errors.append(
                f"{name}: {len(matches)} {figure} phrase(s), expected at least {minimum}"
            )
        for match in matches:
            where = f"{name}:{_line(text, match.start())}"
            seen.append(f"{where} {figure}={match.group(1)}")
            if match.group(1) != figures[figure]:
                errors.append(
                    f"{where} says {figure} {match.group(1)}, run {RUN_ID} gives {figures[figure]}"
                )
    return errors, figures, seen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)
    errors, figures, seen = check()
    for error in errors:
        print(f"FAIL {error}", file=sys.stderr)
    if args.summary:
        for key, value in figures.items():
            print(f"{key}={value}")
        for item in seen:
            print(item)
    if not errors:
        print("readme L2 prose figures OK")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
