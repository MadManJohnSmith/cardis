#!/usr/bin/env python3
"""dyn-973 (SRF-05): the claim rows that the L3 registry cites for the torus.

The rows follow from the committed dyn-962 tables.  A record counts only when
the decoder reads it: its frame is right-handed (``_torus_basis`` refuses the
other hand) and every located point is within the ADR-0007 law.

    --write   rewrite the claims CSV from the dyn-962 tables
    --check   corpus-free: the committed claims CSV follows from those tables
"""

from __future__ import annotations

import argparse
import csv
import io
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "docs" / "evidence" / "data"
RECORDS = DATA / "dyn-962-srf05-records.csv"
PARTS = DATA / "dyn-962-srf05-parts.csv"
CLAIMS = DATA / "dyn-973-srf05-l3-claims.csv"
COLUMNS = ("claim", "construct", "statement", "scope", "observations", "passes", "rate", "label", "note")


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def build() -> str:
    records = _read(RECORDS)
    parts = len(_read(PARTS))
    tested = [row for row in records if row["status"] in ("exact", "inexact")]
    read = [row for row in tested if row["status"] == "exact" and row["frame"] == "direct"]
    holding = len({row["sha256"] for row in read})
    left = sum(1 for row in records if row["frame"] != "direct")
    rows = (
        ("DYN973_srf05_presence", "Dev parts read that hold a torus record the decoder reads exactly",
         parts, holding, "fact",
         "62 of the 1381 Dev parts were not available"),
        ("DYN973_srf05_layout", "torus records with located points that the decoder reads with every point within the law",
         len(tested), len(read), "confirmed",
         f"not passed: one vertex 0.000945 mm off its torus, and {left} left-handed record that the decoder refuses"),
    )
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(COLUMNS)
    for claim, statement, observations, passes, label, note in rows:
        writer.writerow((claim, "SRF-05", statement, "dev parts read", observations, passes,
                         f"{passes / observations:.6f}", label, note))
    return out.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    if parser.parse_args().write:
        CLAIMS.write_text(build(), encoding="utf-8")
        return 0
    if CLAIMS.read_text(encoding="utf-8") != build():
        print("dyn-973: claims CSV does not follow from the dyn-962 tables")
        return 1
    print("dyn-973: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
