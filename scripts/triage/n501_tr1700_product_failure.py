#!/usr/bin/env python3
"""N-501 (#882): the TR-1700 product -> exporter-failure join, from committed CSVs.

dyn-144 found that 420,361 of the 442,668 TR-1700 oracle faces sit in
oracle solids with no paired exported solid (``missing_solid_export``) and
that no committed table says which part, or which exporter failure class,
owns them.  This builder writes that join, one row per STEP product of the
committed oracle join, with two kinds of cause column:

* **Dev frame** (the issue's request): the product's CATPart stem is looked
  up among the Dev parts of the current frame (``n401-dev-parts.csv``, N-401,
  #1045) and of the dyn-125 frame (``dyn-125-dev-parts.csv``) by file stem,
  case-folded.  The match gives ``dev_sha256`` and each frame's
  ``primary_cause``.
* **Wave-6 export status** (what the 420,361 faces were measured on): the
  dyn-51 wave-6 run's per-stem refusal, as committed for the dyn-67 Pareto
  population (``tr1700-pareto-blockers-parts.csv``).  That population holds
  every failing stem of the five target STEPs and the top-25 failing stems of
  the other four.  The run keys a part's status by stem, so a stem listed as
  failing in one STEP is failing wherever it appears, and a stem of a target
  STEP that is not listed there exported (its STEP's failing list is
  complete: the builder asserts that its size equals wave-6
  ``parts_failed``).  A stem that owns a paired-solid mismatch row of the
  same run (``tr1700-pareto-blockers-mismatches.csv``, keyed by the exported
  solid's stem) also exported.

Attribution rule: a product whose every stem was refused in wave-6 exported
no solid, so all its oracle faces are ``missing_solid_export`` faces owned by
that part and that refusal cause.  Faces of exported parts split between
paired and unpaired solids per solid, which no committed CSV records, and
faces of products with no CATPart have no part to name.

Outputs (``docs/evidence/data/``):

* ``n501-tr1700-product-failure.csv``        -- one row per STEP product;
* ``n501-tr1700-product-failure-steps.csv``  -- per STEP and TOTAL;
* ``n501-tr1700-product-failure-causes.csv`` -- faces per attribution class.

Usage::

    python3 scripts/triage/n501_tr1700_product_failure.py            # write
    python3 scripts/triage/n501_tr1700_product_failure.py --check    # compare
    python3 scripts/triage/n501_tr1700_product_failure.py --selftest

No corpus, CATPart, STEP or runtime file is read; no held-out data is used.
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"

JOIN_CSV = "catia-step-oracle-join.csv"
PARETO_PARTS_CSV = "tr1700-pareto-blockers-parts.csv"
PARETO_SUMMARY_CSV = "tr1700-pareto-blockers-summary.csv"
PARETO_MISMATCH_CSV = "tr1700-pareto-blockers-mismatches.csv"
SNAPSHOT_HASH_CSV = "w7-parity-claims-python-sub757.csv"
WAVE6_STEP_CSV = "issue83-wave6-per-step.csv"
WAVE6_SUMMARY_CSV = "issue83-wave6-summary.csv"
N401_CSV = "n401-dev-parts.csv"
DYN125_CSV = "dyn-125-dev-parts.csv"

PRODUCTS_OUT = "n501-tr1700-product-failure.csv"
STEPS_OUT = "n501-tr1700-product-failure-steps.csv"
CAUSES_OUT = "n501-tr1700-product-failure-causes.csv"

#: Done-when bar of #882: share of missing-export faces owned by a part + cause.
DONE_WHEN_SHARE = 0.90

PRODUCT_COLUMNS = (
    "step_file", "product_name", "catpart_stem", "catpart_sha256", "oracle_solids",
    "oracle_faces", "dev_sha256", "n401_primary_cause", "dyn125_primary_cause",
    "wave6_status", "wave6_cause", "status_source", "attribution",
)
STEP_COLUMNS = (
    "step_file", "products", "assignments", "parts_exported_wave6",
    "parts_failed_wave6", "assignments_refused_known",
    "assignments_exported_known", "assignments_status_unknown",
    "failed_assignments_unresolved", "residual_failed_causes",
    "dev_join_products", "oracle_faces", "faces_unmatched_wave6",
    "faces_mismatch_angle_offset", "missing_export_faces",
    "missing_export_basis", "faces_refused_part", "faces_exported_part",
    "faces_status_unknown", "faces_no_catpart", "exported_part_unpaired_faces",
)
CAUSE_COLUMNS = (
    "attribution", "cause", "products", "oracle_faces",
    "share_of_missing_export", "basis",
)

ATTR_PART_CAUSE = "part_and_cause"
ATTR_EXPORTED = "exported_part"
ATTR_UNKNOWN = "part_status_unknown"
ATTR_NO_CATPART = "no_catpart"


def read_csv(name: str, data: Path = DATA) -> list[dict[str, str]]:
    with (data / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def render(columns, rows) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def fmt(value: float) -> str:
    return f"{value:.10f}"


def stems_of(row: dict[str, str]) -> list[str]:
    return [s for s in row["catpart_stem"].split(";") if s]


def dev_index(rows: list[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    """Dev frame rows keyed by the case-folded file stem of ``local_path``."""
    index: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        index[PurePosixPath(row["local_path"]).stem.casefold()].append(row)
    return index


def dev_match(product: dict[str, str], index) -> list[dict[str, str]]:
    keys = stems_of(product) or [product["product_name"]]
    hits: list[dict[str, str]] = []
    for key in keys:
        hits.extend(index.get(key.casefold(), []))
    return sorted(hits, key=lambda r: r["sha256"])


def mismatch_by_step(summary: list[dict[str, str]]) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for row in summary:
        if row["section"] == "mismatch_step" and row["metric"] == "faces":
            out[row["key"].split("|", 1)[0]] += int(row["value"])
    return out


def parse_causes(text: str) -> Counter:
    counts: Counter = Counter()
    for item in filter(None, text.split(";")):
        cause, _, n = item.rpartition(":")
        counts[cause] += int(n)
    return counts


def build(data: Path = DATA) -> dict[str, str]:
    join = read_csv(JOIN_CSV, data)
    pareto = read_csv(PARETO_PARTS_CSV, data)
    pareto_summary = read_csv(PARETO_SUMMARY_CSV, data)
    mismatch_stems = {r["catpart_stem"] for r in read_csv(PARETO_MISMATCH_CSV, data)}
    snapshot_sha = {PurePosixPath(r["path"]).stem: r["sha256"]
                    for r in read_csv(SNAPSHOT_HASH_CSV, data)}
    wave6_steps = {r["step_file"]: r for r in read_csv(WAVE6_STEP_CSV, data)}
    wave6_summary = {(r["section"], r["key"]): r for r in read_csv(WAVE6_SUMMARY_CSV, data)}
    n401 = dev_index(read_csv(N401_CSV, data))
    dyn125 = dev_index(read_csv(DYN125_CSV, data))

    oracle_total = int(wave6_summary[("faces", "oracle_total")]["wave6_count"])
    missing_total = int(wave6_summary[("unmatched_reason", "missing_solid_export")]["wave6_count"])
    assert sum(int(r["n_faces"]) for r in join) == oracle_total

    # Wave-6 refusal per stem (dyn-51 keys status by stem).
    refusal: dict[str, str] = {}
    for row in pareto:
        assert row["status"] == "refused", row
        prior = refusal.setdefault(row["catpart_stem"], row["refusal"])
        assert prior == row["refusal"], row
    listed = {(r["step_file"], r["catpart_stem"]) for r in pareto}
    target_steps = sorted({r["step_file"] for r in pareto if r["population"] == "target_step"})

    # Target STEPs: the failing list is complete, so the rest exported.
    exported: set[str] = set()
    for step in target_steps:
        stems = {s for r in join if r["step_file"] == step for s in stems_of(r)}
        failing = {s for s in stems if (step, s) in listed}
        assert len(failing) == int(wave6_steps[step]["parts_failed"]), step
        assert len(stems - failing) == int(wave6_steps[step]["parts_exported"]), step
        exported |= stems - failing
    complement = set(exported)
    exported |= mismatch_stems
    assert not exported & set(refusal)

    product_rows = []
    for row in sorted(join, key=lambda r: (r["step_file"], r["product_name"])):
        step, stems = row["step_file"], stems_of(row)
        hits_n401, hits_125 = dev_match(row, n401), dev_match(row, dyn125)
        if not stems:
            status, cause, source, attr = "no_catpart", "", "none", ATTR_NO_CATPART
        else:
            states = []
            for s in stems:
                if s in refusal:
                    states.append(("refused", "dyn67_failing_row" if (step, s) in listed
                                   else "dyn67_failing_stem"))
                elif s in complement:
                    states.append(("exported", "wave6_target_complement"))
                elif s in exported:
                    states.append(("exported", "dyn67_paired_mismatch"))
                else:
                    states.append(("unknown", "none"))
            kinds = {k for k, _ in states}
            source = ";".join(sorted({src for _, src in states}))
            if kinds == {"refused"}:
                status, attr = "refused", ATTR_PART_CAUSE
                cause = ";".join(sorted({refusal[s] for s in stems}))
            elif kinds == {"exported"}:
                status, cause, attr = "exported", "", ATTR_EXPORTED
            else:
                status, cause, attr = "unknown", "", ATTR_UNKNOWN
        product_rows.append({
            "step_file": step,
            "product_name": row["product_name"],
            "catpart_stem": row["catpart_stem"],
            "catpart_sha256": ";".join(snapshot_sha[s] for s in stems),
            "oracle_solids": row["n_solids"],
            "oracle_faces": row["n_faces"],
            "dev_sha256": ";".join(h["sha256"] for h in hits_n401),
            "n401_primary_cause": ";".join(h["primary_cause"] for h in hits_n401),
            "dyn125_primary_cause": ";".join(h["primary_cause"] for h in hits_125),
            "wave6_status": status,
            "wave6_cause": cause,
            "status_source": source,
            "attribution": attr,
        })

    # Per STEP.
    mismatch = mismatch_by_step(pareto_summary)
    step_rows = []
    totals: Counter = Counter()
    for step in sorted(wave6_steps):
        rows = [r for r in product_rows if r["step_file"] == step]
        w6 = wave6_steps[step]
        stems = [s for r in rows for s in stems_of(r)]
        assert len(stems) == int(w6["parts_total"]), step
        refused_known = [s for s in stems if s in refusal]
        exported_known = [s for s in stems if s in exported]
        unknown = len(stems) - len(refused_known) - len(exported_known)
        assert len(exported_known) <= int(w6["parts_exported"]), step
        residual = parse_causes(w6["part_failure_causes"]) - Counter(refusal[s] for s in refused_known)
        assert not (Counter(refusal[s] for s in refused_known)
                    - parse_causes(w6["part_failure_causes"])), step
        unresolved = int(w6["parts_failed"]) - len(refused_known)
        assert 0 <= unresolved <= unknown, step

        def faces(attr: str, rows=rows) -> int:
            return sum(int(r["oracle_faces"]) for r in rows if r["attribution"] == attr)

        f_ref, f_exp = faces(ATTR_PART_CAUSE), faces(ATTR_EXPORTED)
        f_unk, f_none = faces(ATTR_UNKNOWN), faces(ATTR_NO_CATPART)
        oracle = sum(int(r["oracle_faces"]) for r in rows)
        assert oracle == int(w6["oracle_faces_total"]), step
        unmatched = oracle - int(w6["faces_matched_halfcyl"])
        missing_ub = unmatched - mismatch[step]
        assert f_ref + f_none <= missing_ub, step
        unpaired = ""
        if f_unk == 0:
            value = missing_ub - f_ref - f_none
            assert 0 <= value <= f_exp, step
            unpaired = str(value)
        step_rows.append({
            "step_file": step,
            "products": len(rows),
            "assignments": len(stems),
            "parts_exported_wave6": w6["parts_exported"],
            "parts_failed_wave6": w6["parts_failed"],
            "assignments_refused_known": len(refused_known),
            "assignments_exported_known": len(exported_known),
            "assignments_status_unknown": unknown,
            "failed_assignments_unresolved": unresolved,
            "residual_failed_causes": ";".join(
                f"{c}:{n}" for c, n in sorted(residual.items(), key=lambda kv: (-kv[1], kv[0]))),
            "dev_join_products": sum(1 for r in rows if r["dev_sha256"]),
            "oracle_faces": oracle,
            "faces_unmatched_wave6": unmatched,
            "faces_mismatch_angle_offset": mismatch[step],
            "missing_export_faces": missing_ub,
            "missing_export_basis": "upper_bound_unmatched_minus_angle_offset",
            "faces_refused_part": f_ref,
            "faces_exported_part": f_exp,
            "faces_status_unknown": f_unk,
            "faces_no_catpart": f_none,
            "exported_part_unpaired_faces": unpaired,
        })
        for key in ("products", "assignments", "parts_exported_wave6", "parts_failed_wave6",
                    "assignments_refused_known", "assignments_exported_known",
                    "assignments_status_unknown", "failed_assignments_unresolved",
                    "dev_join_products", "oracle_faces", "faces_unmatched_wave6",
                    "faces_mismatch_angle_offset", "faces_refused_part",
                    "faces_exported_part", "faces_status_unknown", "faces_no_catpart"):
            totals[key] += int(step_rows[-1][key])
        for cause, n in residual.items():
            totals["residual:" + cause] += n
    assert totals["oracle_faces"] == oracle_total
    unmatched_total = int(wave6_summary[("faces", "unmatched_total")]["wave6_count"])
    assert totals["faces_unmatched_wave6"] == unmatched_total
    residual_total = {k.split(":", 1)[1]: v for k, v in totals.items() if k.startswith("residual:")}
    step_rows.append({
        **{k: totals[k] for k in STEP_COLUMNS if k in totals},
        "step_file": "TOTAL",
        "residual_failed_causes": ";".join(
            f"{c}:{n}" for c, n in sorted(residual_total.items(), key=lambda kv: (-kv[1], kv[0]))),
        "missing_export_faces": missing_total,
        "missing_export_basis": "exact_wave6_summary",
        "exported_part_unpaired_faces": "",
    })

    # Attribution classes.
    cause_rows = []
    by_cause: Counter = Counter()
    by_cause_products: Counter = Counter()
    for r in product_rows:
        if r["attribution"] == ATTR_PART_CAUSE:
            by_cause[r["wave6_cause"]] += int(r["oracle_faces"])
            by_cause_products[r["wave6_cause"]] += 1
    for cause in sorted(by_cause, key=lambda c: (-by_cause[c], c)):
        cause_rows.append({
            "attribution": ATTR_PART_CAUSE, "cause": cause,
            "products": by_cause_products[cause], "oracle_faces": by_cause[cause],
            "share_of_missing_export": fmt(by_cause[cause] / missing_total),
            "basis": "refused part exports no solid: all its oracle faces are missing-export",
        })
    attributed = sum(by_cause.values())
    remaining = missing_total - attributed
    cause_rows.append({
        "attribution": ATTR_PART_CAUSE, "cause": "ALL",
        "products": sum(by_cause_products.values()), "oracle_faces": attributed,
        "share_of_missing_export": fmt(attributed / missing_total),
        "basis": f"done-when bar {DONE_WHEN_SHARE:.2f}: "
                 + ("met" if attributed / missing_total >= DONE_WHEN_SHARE else "not met"),
    })
    cause_rows.append({
        "attribution": "remaining", "cause": "",
        "products": "", "oracle_faces": remaining,
        "share_of_missing_export": fmt(remaining / missing_total),
        "basis": "missing-export faces not owned by a refused part; held inside the three "
                 "classes below, split per solid unknown",
    })
    for attr, basis in (
        (ATTR_UNKNOWN, "no committed wave-6 status for the stem: failing or exported-unpaired"),
        (ATTR_EXPORTED, "exported part: faces split between paired and unpaired solids"),
        (ATTR_NO_CATPART, "product with no CATPart stem in the oracle join"),
    ):
        rows = [r for r in product_rows if r["attribution"] == attr]
        n = sum(int(r["oracle_faces"]) for r in rows)
        cause_rows.append({
            "attribution": attr, "cause": "", "products": len(rows), "oracle_faces": n,
            "share_of_missing_export": fmt(n / missing_total),
            "basis": basis + " (upper bound of its missing-export share)",
        })
    unknown_faces = sum(int(r["oracle_faces"]) for r in product_rows
                        if r["attribution"] == ATTR_UNKNOWN)
    reachable = (attributed + unknown_faces) / missing_total
    cause_rows.append({
        "attribution": "reachable_bound", "cause": "",
        "products": sum(by_cause_products.values()) + sum(
            1 for r in product_rows if r["attribution"] == ATTR_UNKNOWN),
        "oracle_faces": attributed + unknown_faces,
        "share_of_missing_export": fmt(reachable),
        "basis": f"if every {ATTR_UNKNOWN} product were refused; done-when bar "
                 f"{DONE_WHEN_SHARE:.2f}: "
                 + ("reachable" if reachable >= DONE_WHEN_SHARE else "not reachable"),
    })
    dev_rows = [r for r in product_rows if r["dev_sha256"]]
    cause_rows.append({
        "attribution": "dev_frame_join", "cause": "n401/dyn-125 primary_cause",
        "products": len(dev_rows),
        "oracle_faces": sum(int(r["oracle_faces"]) for r in dev_rows),
        "share_of_missing_export": fmt(
            sum(int(r["oracle_faces"]) for r in dev_rows if r["attribution"] == ATTR_PART_CAUSE)
            / missing_total),
        "basis": "CATPart stem matched to a Dev part file stem (case-folded)",
    })
    assert attributed + sum(
        int(r["oracle_faces"]) for r in product_rows if r["attribution"] != ATTR_PART_CAUSE
    ) == oracle_total
    assert remaining >= 0

    return {
        PRODUCTS_OUT: render(PRODUCT_COLUMNS, product_rows),
        STEPS_OUT: render(STEP_COLUMNS, step_rows),
        CAUSES_OUT: render(CAUSE_COLUMNS, cause_rows),
    }


def write(outputs: dict[str, str], data: Path = DATA) -> None:
    for name, text in outputs.items():
        (data / name).write_text(text, encoding="utf-8")


def check(data: Path = DATA) -> int:
    problems = []
    for name, text in build(data).items():
        path = data / name
        if not path.is_file():
            problems.append(f"{name}: missing")
        elif path.read_text(encoding="utf-8") != text:
            problems.append(f"{name}: does not re-derive from its committed inputs")
    for line in problems:
        print(line, file=sys.stderr)
    if not problems:
        print("n501: 3 CSVs re-derive byte for byte")
    return 1 if problems else 0


def selftest() -> int:
    first = build()
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        write(first, out)
        for name, text in first.items():
            assert (out / name).read_text(encoding="utf-8") == text
    assert build() == first, "build is not deterministic"
    print("n501 selftest: ok")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true",
                      help="rebuild and compare with the committed CSVs")
    mode.add_argument("--selftest", action="store_true",
                      help="build twice and round-trip through a temporary directory")
    args = parser.parse_args(argv)
    if args.check:
        return check()
    if args.selftest:
        return selftest()
    write(build())
    return 0


if __name__ == "__main__":
    sys.exit(main())
