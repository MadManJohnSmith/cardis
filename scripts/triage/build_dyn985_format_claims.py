#!/usr/bin/env python3
"""The tables of the dyn-985 note, from its committed CSVs (no corpus).

Run::

    python scripts/triage/build_dyn985_format_claims.py          # write the tables
    python scripts/triage/build_dyn985_format_claims.py --check  # compare, write nothing

``--check`` also asks that every claim dyn-984 left ``not-checked`` or
``no-oracle`` has one outcome row here, and that a ``meets-bar`` row names a
measure with a rate of at least 0.98.  The scan is
``scan_dyn985_format_claims.py``.
"""

from __future__ import annotations

import argparse
import collections
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-985-claims-left-unmeasured.md"
RATES = ROOT / "docs/evidence/data/dyn-985-format-claim-rates.csv"
OUTCOMES = ROOT / "docs/evidence/data/dyn-985-format-claim-outcomes.csv"
EARLIER = ROOT / "docs/evidence/data/dyn-984-format-claim-outcomes.csv"
BAR = 0.98


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _rate(row: dict) -> float:
    return int(row["passed"]) / int(row["of"])


def problems(outcomes: list[dict], rates: list[dict], earlier: list[dict]) -> list[str]:
    wanted = {(r["page"], r["claim_id"]) for r in earlier if r["outcome"] in ("not-checked", "no-oracle")}
    listed = [(r["page"], r["claim_id"]) for r in outcomes]
    out = [f"no outcome row: {c}" for c in sorted(wanted - set(listed))]
    out += [f"outcome row for no such claim: {c}" for c in sorted(set(listed) - wanted)]
    out += [f"two outcome rows: {c}" for c, n in collections.Counter(listed).items() if n > 1]
    measures = {(r["claim"], r["measure"]): _rate(r) for r in rates}
    claims = {claim for claim, _ in measures}
    for r in outcomes:
        if r["rates"] and r["rates"] not in claims:
            out.append(f"{r['claim_id']}: no measure for {r['rates']}")
        if r["outcome"] == "meets-bar" and measures.get((r["rates"], r["bar_measure"]), 0) < BAR:
            out.append(f"{r['claim_id']}: says meets-bar without a measure at the bar")
    return out


def tables(outcomes: list[dict], rates: list[dict]) -> dict[str, str]:
    result = {}
    for name, before in (("unchecked", "not-checked"), ("meaning", "no-oracle")):
        table = ["| page | claim | outcome | reason |", "|---|---|---|---|"]
        table += [
            f"| {r['page']} | {r['claim_id']} | {r['outcome']} | {r['reason']} |"
            for r in outcomes
            if r["before"] == before
        ]
        result[name] = "\n".join(table) + "\n"
    measured = ["| claim | measure | passed | of | rate |", "|---|---|---:|---:|---:|"]
    measured += [f"| {r['claim']} | {r['measure']} | {r['passed']} | {r['of']} | {_rate(r):.3f} |" for r in rates]
    result["rates"] = "\n".join(measured) + "\n"
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    outcomes, rates = _read(OUTCOMES), _read(RATES)
    if wrong := problems(outcomes, rates, _read(EARLIER)):
        print("\n".join(wrong), file=sys.stderr)
        return 1
    text = new = NOTE.read_text(encoding="utf-8")
    for name, table in tables(outcomes, rates).items():
        block = re.compile(rf"(<!-- dyn-985:{name}:begin[^\n]*-->\n).*?(<!-- dyn-985:{name}:end -->)", re.S)
        new, found = block.subn(lambda m: m.group(1) + table + m.group(2), new)
        if not found:
            print(f"markers of table {name} missing", file=sys.stderr)
            return 1
    if args.check:
        if new != text:
            print("dyn-985 tables are stale", file=sys.stderr)
            return 1
        return 0
    NOTE.write_text(new, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
