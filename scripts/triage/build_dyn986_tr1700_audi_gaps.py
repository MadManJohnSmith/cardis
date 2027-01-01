#!/usr/bin/env python3
"""dyn-986: per TR-1700 product, unmatched faces and the reason on record; the Audi gap.

Reads committed files only. ``--check`` recomputes the outputs and writes nothing.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "docs/evidence/data"
PRODUCTS_OUT = "dyn-986-tr1700-products.csv"
SUMMARY_OUT = "dyn-986-summary.csv"
STERN = "MD-Medio-Stern"

PRODUCT_HEADER = [
    "step_file", "product_name", "catpart_stem", "oracle_faces", "matched_faces",
    "unmatched_faces", "wave6_status", "wave6_cause", "record", "evidence", "detail",
]


def rows(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def products() -> list[dict[str, object]]:
    matched = Counter(
        (r["step_file"], r["product_name"]) for r in rows("n502-issue83-rerun-matched-faces.csv")
    )
    measured = {r["product_name"]: r for r in rows("n503-exported-unmatched-products.csv")}
    refused = {r["stem"]: r for r in rows("n503-medio-stern-sample.csv") if r["status"] == "refused"}
    out = []
    for r in rows("n501-tr1700-product-failure.csv"):
        faces = int(r["oracle_faces"])
        got = matched[(r["step_file"], r["product_name"])]
        stems = [s for s in r["catpart_stem"].split(";") if s]
        stern = r["step_file"] == STERN
        named = [refused[s] for s in stems if s in refused] if stern else []
        detail = ""
        if got == faces:
            record, evidence = "all faces matched", "measured"
        elif r["wave6_status"] == "no_catpart":
            record, evidence = "no CATPart stem for the product", "proven-by-name-join"
        elif stern and r["product_name"] in measured:
            row = measured[r["product_name"]]
            record, evidence = f"dyn-868: {row['top_cause']}", "measured-2026-12-21"
            detail = f"{row['top_cause_faces']} faces in the top cause"
        elif named and len(named) == len(stems):
            record, evidence = f"dyn-860: refused {named[0]['refusal']}", "measured-2026-12-21"
            detail = " | ".join(n["detail"] for n in named)
        elif r["wave6_status"] == "refused" and got:
            record, evidence = "wave-6 refusal no longer holds: faces match today", "no-reason"
        elif r["wave6_status"] == "refused":
            record, evidence = f"wave-6: refused {r['wave6_cause']}", "old-label"
        else:
            record, evidence = f"{r['wave6_status']} in wave-6, no later record", "no-reason"
        out.append({
            "step_file": r["step_file"], "product_name": r["product_name"],
            "catpart_stem": r["catpart_stem"], "oracle_faces": faces, "matched_faces": got,
            "unmatched_faces": faces - got, "wave6_status": r["wave6_status"],
            "wave6_cause": r["wave6_cause"], "record": record, "evidence": evidence,
            "detail": detail,
        })
    return out


def summary(table: list[dict[str, object]]) -> list[dict[str, object]]:
    out = []

    def add(section: str, key: str, count: object, faces: object = "") -> None:
        out.append({"section": section, "key": key, "count": count, "faces": faces})

    add("tr1700", "products", len(table), sum(r["oracle_faces"] for r in table))
    for evidence in ("proven-by-name-join", "measured-2026-12-21", "old-label", "no-reason"):
        hit = [r for r in table if r["evidence"] == evidence and r["unmatched_faces"]]
        add("unmatched_products", evidence, len(hit), sum(r["unmatched_faces"] for r in hit))
    short = [r for r in table if r["unmatched_faces"]]
    add("unmatched_products", "all", len(short), sum(r["unmatched_faces"] for r in short))

    totals = {(r["section"], r["key"]): r["count"] for r in rows("n502-issue83-rerun-summary.csv")}
    add("assignments", "all", totals[("part", "parts_total")])
    add("assignments", "failing", totals[("part", "parts_failed")])
    sample = [r for r in rows("n503-medio-stern-sample.csv") if r["status"] == "refused"]
    add("assignments", "failing_named_with_refusal", len(sample))
    add("assignments", "failing_not_named", int(totals[("part", "parts_failed")]) - len(sample))

    audi = json.loads((DATA / "phase4-weld-diagnosis-audi.json").read_text(encoding="utf-8"))
    add("audi", "reference_triangles", audi["ref_triangles"])
    add("audi", "exported_triangles", audi["ours_triangles"])
    add("audi", "missing_triangles", audi["ref_triangles"] - audi["ours_triangles"])
    add("audi", "missing_area_mm2", round(audi["area_ref_mm2"] - audi["area_ours_mm2"]))
    add("audi", "missing_triangles_identified", 0)
    return out


def render(header: list[str], table: list[dict[str, object]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, header, lineterminator="\n")
    writer.writeheader()
    writer.writerows(table)
    return buffer.getvalue()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    table = products()
    outputs = {
        PRODUCTS_OUT: render(PRODUCT_HEADER, table),
        SUMMARY_OUT: render(["section", "key", "count", "faces"], summary(table)),
    }
    if not args.check:
        for name, text in outputs.items():
            (DATA / name).write_text(text, encoding="utf-8")
        return 0
    stale = [
        name for name, text in outputs.items()
        if not (DATA / name).is_file() or (DATA / name).read_text(encoding="utf-8") != text
    ]
    for name in stale:
        print(f"FAIL {name} differs from a rebuild")
    if not stale:
        print("PASS dyn-986")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
