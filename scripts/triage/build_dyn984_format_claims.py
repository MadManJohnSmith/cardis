#!/usr/bin/env python3
"""The tables of the dyn-984 note, from its committed CSVs (no corpus).

Run::

    python scripts/triage/build_dyn984_format_claims.py          # write the tables
    python scripts/triage/build_dyn984_format_claims.py --check  # compare, write nothing

``--check`` also asks that the outcome file has one row for each claim of
``docs/format/`` that is labelled candidate or open, and that every row that
says ``meets-bar`` is backed by a measured rate of at least 0.98.  The scan
is ``scan_dyn984_format_claims.py``.
"""

from __future__ import annotations

import argparse
import collections
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/triage"))

from check_format_claims import PARAGRAPH_CLAIM, table_cells  # noqa: E402

NOTE = ROOT / "docs/evidence/2027-01-01-dyn-984-format-claims.md"
RATES = ROOT / "docs/evidence/data/dyn-984-format-claim-rates.csv"
OUTCOMES = ROOT / "docs/evidence/data/dyn-984-format-claim-outcomes.csv"
BAR = 0.98
#: Paragraph claims have no id; each is named by words of its own.
PARAGRAPHS = {"unnamed bulk": "unnamed-bulk", "Space flag": "Space flag", "041803": "041803"}


def open_claims(root: Path = ROOT) -> set[tuple[str, str]]:
    """``(page, id)`` of every candidate or open claim of docs/format."""
    found = set()
    for page in sorted((root / "docs/format").glob("*.md")):
        header = None
        lines = page.read_text(encoding="utf-8").splitlines()
        for number, line in enumerate(lines):
            cells = table_cells(line)
            if cells is None:
                header = None
                marker = PARAGRAPH_CLAIM.search(line)
                if marker and re.search("candidate|open", marker.group(0)):
                    text = " ".join(lines[number : number + 2])
                    named = [v for k, v in PARAGRAPHS.items() if k in text]
                    found.add((page.name, named[0] if named else f"line {number + 1}"))
            elif "Label" in cells and "Scope" in cells:
                header = cells
            elif header and len(cells) == len(header):
                if cells[header.index("Label")].strip("* ").startswith(("candidate", "open")):
                    found.add((page.name, cells[0].strip()))
    return found


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def problems(outcomes: list[dict], rates: list[dict], claims: set) -> list[str]:
    listed = [(r["page"], r["claim_id"]) for r in outcomes]
    out = [f"no outcome row: {c}" for c in sorted(claims - set(listed))]
    out += [f"outcome row for no open claim: {c}" for c in sorted(set(listed) - claims)]
    out += [f"two outcome rows: {c}" for c, n in collections.Counter(listed).items() if n > 1]
    best = collections.defaultdict(float)
    for r in rates:
        best[r["claim"]] = max(best[r["claim"]], int(r["passed"]) / int(r["of"]))
    for r in outcomes:
        if r["rates"] and r["rates"] not in best:
            out.append(f"{r['claim_id']}: no measure named {r['rates']}")
        elif r["outcome"] == "meets-bar" and best[r["rates"]] < BAR:
            out.append(f"{r['claim_id']}: says meets-bar, best rate {best[r['rates']]:.3f}")
    return out


def tables(outcomes: list[dict], rates: list[dict]) -> dict[str, str]:
    counts = collections.Counter(r["outcome"] for r in outcomes)
    summary = ["| outcome | claims |", "|---|---:|"]
    summary += [f"| {name} | {n} |" for name, n in counts.most_common()]
    summary.append(f"| **all** | {len(outcomes)} |")
    claims = ["| page | claim | outcome | reason |", "|---|---|---|---|"]
    claims += [f"| {r['page']} | {r['claim_id']} | {r['outcome']} | {r['reason']} |" for r in outcomes]
    measured = ["| claim | measure | passed | of | rate |", "|---|---|---:|---:|---:|"]
    measured += [
        f"| {r['claim']} | {r['measure'].replace('|', chr(92) + '|')} | {r['passed']} | {r['of']} | "
        f"{int(r['passed']) / int(r['of']):.3f} |"
        for r in rates
    ]
    return {name: "\n".join(t) + "\n" for name, t in (("summary", summary), ("claims", claims), ("rates", measured))}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    outcomes, rates = _read(OUTCOMES), _read(RATES)
    if wrong := problems(outcomes, rates, open_claims()):
        print("\n".join(wrong), file=sys.stderr)
        return 1
    text = new = NOTE.read_text(encoding="utf-8")
    for name, table in tables(outcomes, rates).items():
        block = re.compile(rf"(<!-- dyn-984:{name}:begin[^\n]*-->\n).*?(<!-- dyn-984:{name}:end -->)", re.S)
        new, found = block.subn(lambda m: m.group(1) + table + m.group(2), new)
        if not found:
            print(f"markers of table {name} missing", file=sys.stderr)
            return 1
    if args.check:
        if new != text:
            print("dyn-984 tables are stale", file=sys.stderr)
            return 1
        return 0
    NOTE.write_text(new, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
