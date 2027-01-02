#!/usr/bin/env python3
"""Build the dyn-980 full-Dev exact STEP tables and the Result block of the note.

The per-part table comes from the runner JSONL of the run (``--jsonl-dir``,
the six shards of ``main`` e814a16d).  Everything else is derived from that
committed table, so ``--check`` needs no corpus and no OCCT: it checks the
per-part rows against the manifest (the N-401 checks), rebuilds each derived
table and the Result block, and compares.

Run::

    python scripts/triage/build_dyn980_exact_dev.py --jsonl-dir <run dir>
    python scripts/triage/build_dyn980_exact_dev.py          # derived files
    python scripts/triage/build_dyn980_exact_dev.py --check  # write nothing
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import io
import sys
from collections import Counter
from pathlib import Path

TRIAGE = Path(__file__).resolve().parent
ROOT = TRIAGE.parents[1]
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2027-01-01-dyn-980-exact-dev.md"
PARTS = DATA / "dyn980-dev-parts.csv"
PREVIOUS = DATA / "dyn939-dev-parts.csv"
BEGIN = "<!-- dyn-980:result:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-980:result:end -->"
VS_HEADER = (
    "sha256",
    "census_band",
    "pilot_slice",
    "dyn939_status",
    "dyn939_primary_cause",
    "dyn980_status",
    "dyn980_primary_cause",
    "movement",
    "cause_changed",
    "local_path",
)


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, TRIAGE / filename)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


n401 = _load("check_exact_step_n401_csvs_for_dyn980", "check_exact_step_n401_csvs.py")
base = _load("build_exact_step_dyn125_csvs_for_dyn980", "build_exact_step_dyn125_csvs.py")


def parts_from_jsonl(run_dir: Path) -> list[dict[str, str]]:
    runs = {}
    for shard in sorted(run_dir.glob("shard*.jsonl")):
        for run in base.read_jsonl(shard):
            if run["part_id"] in runs:
                raise SystemExit(f"duplicate runner row for {run['part_id']}")
            runs[run["part_id"]] = run
    _h, manifest = base.read_csv_rows(base.DEFAULT_MANIFEST)
    items = [r for r in manifest if r["split"] == "dev" and r["kind"] == "part"]
    if set(runs) != {r["sha256"] for r in items}:
        raise SystemExit("runner population differs from the Dev manifest")
    _h, wave5 = base.read_csv_rows(base.DEFAULT_BASELINE)
    baseline = {r["sha256"]: r for r in wave5}
    return [base.part_row(i, baseline[i["sha256"]], runs[i["sha256"]]) for i in items]


def render(header: tuple[str, ...], rows: list[dict[str, str]]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=header, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def versus(parts: list[dict[str, str]]) -> list[dict[str, str]]:
    _h, previous = base.read_csv_rows(PREVIOUS)
    old = {r["sha256"]: r for r in previous}
    out = []
    for row in parts:
        prior = old[row["sha256"]]
        before, after = prior["status"] == "exact_ok", row["status"] == "exact_ok"
        if before:
            movement = "retained_exact" if after else "lost"
        else:
            movement = "gained" if after else "still_failing"
        out.append(
            {
                "sha256": row["sha256"],
                "census_band": row["census_band"],
                "pilot_slice": row["pilot_slice"],
                "dyn939_status": prior["status"],
                "dyn939_primary_cause": prior["primary_cause"],
                "dyn980_status": row["status"],
                "dyn980_primary_cause": row["primary_cause"],
                "movement": movement,
                "cause_changed": "1" if prior["primary_cause"] != row["primary_cause"] else "0",
                "local_path": row["local_path"],
            }
        )
    return out


def result_block(parts: list[dict[str, str]], vs: list[dict[str, str]]) -> str:
    total = len(parts)
    exact = [r for r in parts if r["status"] == "exact_ok"]
    before = sum(r["dyn939_status"] == "exact_ok" for r in vs)
    moved = Counter(r["movement"] for r in vs)
    lost = ", ".join(f"`{r['sha256'][:12]}`" for r in vs if r["movement"] == "lost")
    summary = {r["row"]: r for r in base.summary_rows(parts)}
    _h, previous = base.read_csv_rows(PREVIOUS)
    old_summary = {r["row"]: r for r in base.summary_rows(previous)}
    lines = [
        f"**Result: {len(exact):,} of {total:,} Dev parts are exact "
        f"({len(exact) / total * 100:.2f}%).** dyn-939 measured {before:,} "
        f"({before / total * 100:.2f}%). {moved['gained']} parts were gained and "
        f"{moved['lost']} lost ({lost}).",
        "",
        "| Population | dyn-939 | dyn-980 |",
        "|---|---:|---:|",
    ]
    for key, label in (
        ("all_dev_parts", "All Dev parts"),
        ("census_closed_shell_population", "Closed-shell census population"),
        ("pilot_planar_ceiling_slice", "Planar pilot slice"),
        ("band_planar_only", "planar_only"),
        ("band_planar_cyl", "planar_cyl"),
        ("band_unfit_with_bspline_bytes", "unfit_with_bspline_bytes"),
        ("band_unfit_other", "unfit_other"),
        ("band_no_closed_shell_decoded_ok", "decoded, no closed shell"),
        ("census_export_errors", "census export errors"),
    ):
        now = summary[key]
        lines.append(
            f"| {label} ({int(now['attempted']):,}) | {int(old_summary[key]['exact_ok']):,} "
            f"| {int(now['exact_ok']):,} |"
        )
    causes = Counter()
    for row in parts:
        if row["status"] != "exact_ok":
            # Export errors carry their whole message; the CSVs keep it.
            key = row["primary_cause"]
            causes["export-failed" if key.startswith("export-failed") else key] += 1
    tol = [float(r["volume_tol_rel"]) for r in exact]
    err = sum(float(r["rel_volume_err"]) > 1e-4 for r in exact)
    lines += [
        "",
        f"Of the {len(exact):,} exact rows, {err:,} [derived: exact rows of dyn980-dev-parts.csv with rel_volume_err above 1e-4] have a relative volume error above 1e-4, "
        f"{sum(t > 0.1 for t in tol)} have an applied tolerance above 0.1 and "
        f"{sum(t >= 1 for t in tol)} a tolerance of 1 or more (there the volume check says "
        f"nothing); the largest is {max(tol):.6f}. "
        f"{sum(int(r['n_solids']) > 1 for r in exact)} exact parts have more than one solid.",
        "",
        f"The other {total - len(exact)} parts, by cause: "
        + ", ".join(f"`{cause}` {count}" for cause, count in causes.most_common())
        + ".",
    ]
    return "\n".join(lines)


def outputs(parts: list[dict[str, str]]) -> dict[Path, str]:
    vs = versus(parts)
    note = NOTE.read_text(encoding="utf-8")
    head, rest = note.split(BEGIN)
    _old, tail = rest.split(END)
    return {
        DATA / "dyn980-dev-taxonomy.csv": render(base.TAXONOMY_HEADER, base.taxonomy_rows(parts)),
        DATA / "dyn980-dev-summary.csv": render(base.SUMMARY_HEADER, base.summary_rows(parts)),
        DATA / "dyn980-volume-strata.csv": render(
            base.VOLUME_STRATA_HEADER, base.volume_strata_rows(parts)
        ),
        DATA / "dyn980-vs-dyn939.csv": render(VS_HEADER, vs),
        NOTE: f"{head}{BEGIN}\n{result_block(parts, vs)}\n{END}{tail}",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jsonl-dir", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.jsonl_dir and not args.check:
        PARTS.write_text(render(base.PARTS_HEADER, parts_from_jsonl(args.jsonl_dir)), encoding="utf-8")
    header, parts = base.read_csv_rows(PARTS)
    failures = n401.check_parts(parts)
    if header != base.PARTS_HEADER:
        failures.append("parts header differs")
    wanted = outputs(parts)
    if args.check:
        failures += [
            f"{path.relative_to(ROOT)} is stale"
            for path, text in wanted.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
    else:
        for path, text in wanted.items():
            path.write_text(text, encoding="utf-8")
    for failure in failures:
        print(f"FAIL {failure}")
    if failures:
        return 1
    exact = sum(r["status"] == "exact_ok" for r in parts)
    print(f"dyn-980 ok: {exact}/{len(parts)} exact_ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
