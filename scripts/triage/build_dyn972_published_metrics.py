#!/usr/bin/env python3
"""Build the dyn-972 audit of published metrics (issue #798).

Reads committed files only; no part is opened.  Outputs:

* docs/evidence/data/dyn-972-published-metrics.csv: one row per published
  figure, copied by hand from the document that publishes it.
* docs/evidence/data/dyn-972-parts-summary.csv: the counts of the next file.
* docs/evidence/data/dyn-972-parts.csv: one row per Dev part that misses L1,
  L2 or exact STEP in the published run, with the record that explains it.
* the tables between the markers in
  docs/evidence/2027-01-01-dyn-972-published-metrics.md

Run::

    python scripts/triage/build_dyn972_published_metrics.py          # write
    python scripts/triage/build_dyn972_published_metrics.py --check  # compare
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-972-published-metrics.md"
METRICS = DATA / "dyn-972-published-metrics.csv"
PARTS = DATA / "dyn-972-parts.csv"
SUMMARY = DATA / "dyn-972-parts-summary.csv"
REPORT = ROOT / "fitness/reports/20261226T015858Z-7b6820.json"

FIT = "python -m catpart.fitness --manifest manifests/corpus-manifest.csv --corpus-root . --fitness-dir fitness"
EXACT_CMD = "python scripts/triage/run_exact_step_dyn939_dev.py --mode fresh"
R = "docs/results.md"

#: metric, value, denominator, published in, source, command, reason on record
METRIC_FIELDS = (
    "metric",
    "value",
    "denominator",
    "published_in",
    "source",
    "command",
    "reason_for_remainder",
)
METRIC_ROWS = (
    (
        "L1 clean-parse, Dev",
        1745,
        1751,
        "README*, results, ROADMAP, supported-formats, site",
        "fitness report 20261226T015858Z-7b6820",
        FIT,
        "yes, per file: parts CSV",
    ),
    (
        "L1 clean-parse, held-out v1",
        73,
        73,
        "results, ROADMAP",
        "same report",
        FIT,
        "at 100%",
    ),
    (
        "L2 mesh, Dev",
        1297,
        1381,
        "README*, results, supported-formats, site",
        "same report",
        FIT,
        "yes, per part: parts CSV",
    ),
    (
        "L2 mesh, held-out v1",
        61,
        61,
        "README*, results, ROADMAP, site",
        "same report",
        FIT,
        "at 100%",
    ),
    (
        "L2 mesh, held-out v2",
        292,
        319,
        "README*, results, site",
        "fitness/heldout-v2/history.jsonl",
        "one read-only run, never repeated (docs/design/heldout-v2.md)",
        "no, by rule ADR-0005: failure classes only",
    ),
    (
        "L2 adjusted, Dev",
        1345,
        1381,
        "site/grind.html",
        "same report, field adjusted",
        FIT,
        "yes, per part: parts CSV",
    ),
    (
        "L2 ceiling stated for Dev",
        1333,
        1381,
        "README*, results, ROADMAP, site/results",
        "docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md",
        "dyn-129 census",
        "bound not tight: dyn-948 finds more parts with no model face",
    ),
    (
        "L2 quality complete, Dev",
        556,
        1381,
        "results, site/results",
        "same report, per-file quality",
        "count files[].l2.quality in the report",
        "no: dup-pin and declined geometry have no per-part proof",
    ),
    (
        "dup-pin rule, share right on checkable loops (%)",
        95.6,
        100,
        "results",
        "docs/evidence/2026-11-12-curve-entry-analysis.md",
        "curve-entry analysis",
        "no",
    ),
    (
        "dup-pin welded loops that can be checked (%)",
        9.6,
        100,
        "results",
        "docs/evidence/2026-11-12-curve-entry-analysis.md",
        "curve-entry analysis",
        "no",
    ),
    (
        "Audi reference area covered (%)",
        99.98,
        100,
        "results, site",
        "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
        "reference comparison of that note",
        "no: the missing reference triangles are counted, not explained per triangle",
    ),
    (
        "L2 R18 pass, Dev",
        14,
        29,
        "README*, results, site",
        "same report",
        FIT,
        "yes, per part: parts CSV (L2)",
    ),
    (
        "TR-1700 submarine parts exported (2026-11 snapshot)",
        742,
        757,
        "site/grind.html",
        "docs/evidence/2026-11-25-unsynthesized-findings.md",
        "historical snapshot",
        "no: dated history, the two snapshots were never reconciled",
    ),
    (
        "L3 decoded constructs",
        20,
        23,
        "README, results, site",
        "same report",
        FIT,
        "CRV-04, CRV-05 yes (dyn-913); SRF-05 open, claim of claude-duet-2",
    ),
    (
        "L3 corpus rate",
        21659,
        33166,
        "ROADMAP",
        "docs/evidence/2026-11-18-phase7-close.md",
        "docs/agents/br6-vocabulary-provenance.md (some cells have no generator)",
        "no",
    ),
    (
        "Exact STEP, Dev",
        1028,
        1381,
        "README*, results, exact-step-progress, supported-formats, site",
        "docs/evidence/data/dyn939-dev-parts.csv",
        EXACT_CMD,
        "part of the parts only: parts CSV",
    ),
    (
        "Parity Python and Rust, full corpus",
        3266,
        3266,
        "README*, results, site",
        "fitness/baselines.json",
        "python scripts/fidelity_run.py",
        "at 100%, dated 2026-11-29",
    ),
    (
        "Parity Python and browser WASM, parts",
        1442,
        1442,
        "README*, results, site",
        "fitness/baselines.json",
        "python scripts/wasm_parity.py",
        "at 100%, dated 2026-11-29",
    ),
    (
        "Parity Python and WASM, Dev",
        1381,
        1381,
        "README*, results, site",
        "fitness/baselines.json",
        "python scripts/wasm_parity.py --split dev",
        "at 100%, dated 2026-12-25",
    ),
    (
        "Round-trip byte identity, Dev",
        1496,
        1751,
        "results",
        "same report, per-file roundtrip",
        FIT,
        "fixed on main: docs/evidence/2027-01-01-n84-full-dev-roundtrip.md",
    ),
    (
        "Round-trip byte identity, held-out v1",
        73,
        73,
        "results",
        "same report",
        FIT,
        "at 100%",
    ),
    (
        "TR-1700 files above half of faces matched",
        0,
        9,
        "results, exact-step-progress, site",
        "docs/evidence/data/n502-issue83-rerun-summary.csv",
        "python scripts/triage/step_oracle_fidelity.py (dyn-859 note)",
        "no: one of the files explained (dyn-868)",
    ),
    (
        "TR-1700 faces matched",
        16921,
        442668,
        "results, exact-step-progress, site",
        "docs/evidence/data/n502-issue83-rerun-summary.csv",
        "same run",
        "no, except MD-Medio-Stern (dyn-868)",
    ),
    (
        "TR-1700 STEP-part assignments that export",
        376,
        710,
        "results, exact-step-progress, site",
        "docs/evidence/2026-12-21-dyn-859-n502-issue83-rerun.md",
        "same run",
        "no: failure labels only (n501 CSVs)",
    ),
    (
        "Record-set probe",
        92,
        92,
        "results, exact-step-progress, site",
        "docs/evidence/data/dyn81-record-set-exact-summary.csv",
        "python scripts/triage/check_dyn81_csvs.py",
        "at 100%, not a corpus figure",
    ),
    (
        "Format claims established",
        121,
        159,
        "ROADMAP",
        "docs/format/*.md",
        "python scripts/triage/check_format_claims.py",
        "no: each row is labelled candidate or open, not proven out of reach",
    ),
    (
        "Files with a detected CATIA version",
        1480,
        1818,
        "corpus-report, ROADMAP",
        "manifests/corpus-manifest.csv",
        "python -I scripts/triage/backfill_version.py",
        "no: marker searched in the first 64 [derived: search window] KB only",
    ),
    (
        "Files with the V5_CFV2 magic",
        1818,
        1824,
        "corpus-report, ROADMAP",
        "manifests/corpus-manifest.csv",
        "corpus scan",
        "yes, per file: docs/corpus-report.md",
    ),
)


def read(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def parts_rows() -> list[dict[str, str]]:
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    dev = [f for f in report["files"] if f["split"] == "dev"]
    with (ROOT / "manifests/corpus-manifest.csv").open(
        newline="", encoding="utf-8"
    ) as fh:
        magic = {r["sha256"]: r["magic_ok"] for r in csv.DictReader(fh)}
    d948 = {r["sha12"]: r["verdict"] for r in read("dyn-948-l2-no-face-census.csv")}
    d945 = {r["sha12"]: r["verdict"] for r in read("dyn-945-l2-dev-left.csv")}
    rows: list[dict[str, str]] = []

    def add(metric: str, sha: str, label: str, state: str, record: str) -> None:
        rows.append(
            {
                "metric": metric,
                "sha12": sha,
                "label": label,
                "state": state,
                "record": record,
            }
        )

    for f in dev:
        sha = f["sha256"][:12]
        if f["classification"] != "clean":
            state = "proven" if magic[f["sha256"]] == "no" else "label only"
            add("L1", sha, f["classification"], state, "manifest magic_ok")
        l2 = f.get("l2")
        if not l2 or l2["status"] == "pass":
            continue
        label = l2["error_class"] or l2["failed_check"]
        if d948.get(sha, "model solid") != "model solid":
            add("L2", sha, label, "proven", "dyn-948: " + d948[sha])
        elif sha == "8497f19a04c4":
            add("L2", sha, label, "read since", "dyn-949 (Python)")
        elif d945.get(sha) == "fixed":
            add("L2", sha, label, "read since", "dyn-945")
        elif sha == "bad44bdf52f5":
            add("L2", sha, label, "proven", "dyn-910: a stored facet repeats an index")
        else:
            add("L2", sha, label, "label only", "")

    no_solid = {
        r["sha12"]
        for r in read("dyn-941-no-closed-shell-census-parts.csv")
        if r["set"] != "control-exact" and r["lumps"] == "0" and r["store"] != "none"
    }
    later: dict[str, str] = {}
    for name, column, record in (
        ("dyn-943-rule3-volume.csv", "head_status", "dyn-943"),
        ("dyn-953-rule3-shell-followup.csv", "status", "dyn-953"),
        ("dyn-967-n480-recheck.csv", "exact_status", "dyn-967"),
        ("step-timeouts-26.csv", "status_at_60s", "step-timeouts"),
    ):
        for r in read(name):
            if r[column] == "exact_ok":
                later[(r.get("sha12") or r["sha256"])[:12]] = record
    for r in read("dyn939-dev-parts.csv"):
        if r["status"] == "exact_ok":
            continue
        sha, label = r["sha256"][:12], r["primary_cause"]
        if label == "no-closed-shell" and sha in no_solid:
            add("exact", sha, label, "proven", "dyn-941: no lump record")
        elif (
            label.startswith("export-failed")
            and d948.get(sha, "model solid") != "model solid"
        ):
            add("exact", sha, label, "proven", "dyn-948: " + d948[sha])
        elif sha in later:
            add("exact", sha, label, "read since", later[sha] + ": exact_ok")
        else:
            add("exact", sha, label, "label only", "")
    return rows


def metric_rows() -> list[dict[str, str]]:
    return [dict(zip(METRIC_FIELDS, map(str, row))) for row in METRIC_ROWS]


def render_csv(rows: list[dict[str, str]]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def bucket(label: str) -> str:
    return "BRepCheck" if label.startswith("BRepCheck") else label.split(":")[0]


def summary_rows(parts: list[dict[str, str]]) -> list[dict[str, str]]:
    count = collections.Counter(
        (p["metric"], bucket(p["label"]), p["state"]) for p in parts
    )
    keys = sorted(
        {k[:2] for k in count},
        key=lambda k: (k[0], -sum(count[(*k, s)] for s in STATES), k[1]),
    )
    rows = []
    for metric, label in keys:
        n = [count[metric, label, s] for s in STATES]
        rows.append((metric, label, *n, sum(n)))
    for metric in ("L1", "L2", "exact"):
        n = [
            sum(v for k, v in count.items() if k[0] == metric and k[2] == s)
            for s in STATES
        ]
        rows.append((metric, "all", *n, sum(n)))
    fields = ("metric", "label", *STATES, "all")
    return [dict(zip(fields, map(str, row))) for row in rows]


def tables(
    metrics: list[dict[str, str]], summary: list[dict[str, str]]
) -> dict[str, str]:
    m = [
        "| metric | value | of | published in | source | command | reason for the rest |",
        "|---|---:|---:|---|---|---|---|",
    ]
    m += ["| " + " | ".join(r[k] for k in METRIC_FIELDS) + " |" for r in metrics]
    p = [
        "| metric | label in the published run | proven | read since | label only | all |",
        "|---|---|---:|---:|---:|---:|",
    ]
    p += ["| " + " | ".join(r.values()) + " |" for r in summary]
    return {"metrics": "\n".join(m), "parts": "\n".join(p)}


STATES = ("proven", "read since", "label only")


def render_note(blocks: dict[str, str]) -> str:
    text = NOTE.read_text(encoding="utf-8")
    for name, body in blocks.items():
        begin = f"<!-- dyn-972:{name}:begin (written by the builder; do not edit) -->"
        end = f"<!-- dyn-972:{name}:end -->"
        head, rest = text.split(begin)
        text = head + begin + "\n" + body + "\n" + end + rest.split(end)[1]
    return text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    metrics, parts = metric_rows(), parts_rows()
    summary = summary_rows(parts)
    outputs = {
        SUMMARY: render_csv(summary),
        METRICS: render_csv(metrics),
        PARTS: render_csv(parts),
        NOTE: render_note(tables(metrics, summary)),
    }
    if args.check:
        stale = [
            p
            for p, t in outputs.items()
            if not p.is_file() or p.read_text(encoding="utf-8") != t
        ]
        for path in stale:
            print(f"stale: {path.relative_to(ROOT)}")
        return 1 if stale else 0
    for path, text in outputs.items():
        path.write_text(text, encoding="utf-8", newline="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
