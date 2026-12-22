#!/usr/bin/env python3
"""Keep the measured .CATPart rows of the revision-pair harvest.

Reads docs/evidence/data/n504-revision-pairs-raw.csv (written by
harvest_revision_pairs.py) and writes docs/evidence/data/n504-revision-pairs.csv
with only the rows whose path ends in .CATPart and whose download verified.
"""
import csv

SRC = "docs/evidence/data/n504-revision-pairs-raw.csv"
DST = "docs/evidence/data/n504-revision-pairs.csv"
COLS = ["repo", "path", "commit_a", "commit_b", "date_a", "date_b", "size_a",
        "size_b", "sha256_a", "sha256_b", "diff_bytes", "pct_of_bytes",
        "first_diff", "last_diff", "changed_span", "diff_runs",
        "localised_1kb", "localised_5pct"]

rows = list(csv.DictReader(open(SRC)))
keep = [r for r in rows if r["download_ok"] == "yes" and r["path"].lower().endswith(".catpart")]
with open(DST, "w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(COLS + ["status"])
    for r in sorted(keep, key=lambda r: int(r["diff_bytes"])):
        w.writerow([r[c] for c in COLS] + ["measured"])
