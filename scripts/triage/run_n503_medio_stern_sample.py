#!/usr/bin/env python3
"""Sample the MD-Medio-Stern failure classes with the current emitter (#884).

The #882 join (``n501-tr1700-product-failure.csv``) attributes each
TR-1700 STEP product to a wave-6 exporter cause and an oracle face count.
This script lists one STEP's products by class and, in ``--one`` mode,
runs the shipped exact emitter on one CATPart of the W9 snapshot to record
where that part fails today (a refusal class and its detail are the
bytes/geometry evidence; a timeout or an emitted STEP are recorded as
such, never as a pass).

Modes::

    # class table from committed CSVs (no corpus)
    run_n503_medio_stern_sample.py --classes \
        --out-classes docs/evidence/data/n503-medio-stern-classes.csv

    # one part on the W9 snapshot (fan-out unit)
    run_n503_medio_stern_sample.py --one MD-battery-Bank-PosiT-Negat-02A \
        --w9-dir ~/.local/state/catpart-parser/w9-sub/<snapshot> \
        --out-dir .runtime/n503/sample --part-timeout-s 300

    # merge the worker JSONs into the committed sample CSV
    run_n503_medio_stern_sample.py --merge-dir .runtime/n503/sample \
        --out-sample docs/evidence/data/n503-medio-stern-sample.csv

The part selection is deterministic: the stems of the requested cause,
largest oracle-face product first, ties by stem.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[2]
TRIAGE = ROOT / "scripts" / "triage"
for entry in (str(ROOT / "src"), str(TRIAGE)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import exact_step_emitter  # noqa: E402
from exact_step_corpus_run import PartTimeout, _wall_clock_cap  # noqa: E402

DATA = ROOT / "docs" / "evidence" / "data"
JOIN = DATA / "n501-tr1700-product-failure.csv"
PARETO = DATA / "tr1700-pareto-blockers-parts.csv"
STEP = "MD-Medio-Stern"
CAUSE = "no-closed-shell"

CLASSES_COLUMNS = (
    "step_file",
    "failure_class",
    "products",
    "stems",
    "oracle_faces",
    "share_of_step",
    "diagnosed_stems",
    "root_cause_classes",
)
SAMPLE_COLUMNS = (
    "stem",
    "products",
    "oracle_faces",
    "status",
    "refusal",
    "detail",
    "n_faces",
    "solids",
    "seconds",
)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _stems(row: dict[str, str]) -> list[str]:
    return [stem for stem in (row.get("catpart_stem") or "").split(";") if stem]


def class_rows(step: str = STEP) -> list[dict[str, Any]]:
    """Products, stems and oracle faces of one STEP grouped by failure class."""
    rows = [row for row in read_csv(JOIN) if row["step_file"] == step]
    faces_total = sum(int(row["oracle_faces"] or 0) for row in rows)
    pareto = {
        row["catpart_stem"]: row
        for row in read_csv(PARETO)
        if row["step_file"] == step
    }
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        label = row["wave6_cause"] or row["wave6_status"] or "none"
        entry = grouped.setdefault(
            label,
            {"products": 0, "stems": set(), "faces": 0, "root": {}},
        )
        entry["products"] += 1
        entry["faces"] += int(row["oracle_faces"] or 0)
        for stem in _stems(row):
            entry["stems"].add(stem)
            diagnosed = pareto.get(stem)
            if diagnosed is not None:
                root = diagnosed["root_cause_class"] or "none"
                entry["root"][root] = entry["root"].get(root, 0) + 1
    out = []
    for label, entry in grouped.items():
        out.append(
            {
                "step_file": step,
                "failure_class": label,
                "products": entry["products"],
                "stems": len(entry["stems"]),
                "oracle_faces": entry["faces"],
                "share_of_step": entry["faces"] / faces_total if faces_total else 0.0,
                "diagnosed_stems": sum(entry["root"].values()),
                "root_cause_classes": ";".join(
                    f"{name}:{count}"
                    for name, count in sorted(entry["root"].items())
                ),
            }
        )
    out.sort(key=lambda row: (-int(row["oracle_faces"]), row["failure_class"]))
    return out


def sample_stems(cause: str = CAUSE, step: str = STEP) -> list[dict[str, Any]]:
    """The cause's stems, largest product's faces first (deterministic)."""
    rows = [
        row
        for row in read_csv(JOIN)
        if row["step_file"] == step
        and (row["wave6_cause"] or row["wave6_status"]) == cause
    ]
    stems: dict[str, dict[str, Any]] = {}
    for row in rows:
        for stem in _stems(row):
            entry = stems.setdefault(stem, {"products": 0, "faces": 0})
            entry["products"] += 1
            entry["faces"] += int(row["oracle_faces"] or 0)
    return [
        {"stem": stem, **entry}
        for stem, entry in sorted(
            stems.items(), key=lambda item: (-item[1]["faces"], item[0])
        )
    ]


def run_one(
    stem: str, w9_dir: Path, timeout_s: float, out_dir: Path
) -> dict[str, Any]:
    catparts = w9_dir / "Submarine-Tr-1700-S42-Catia"
    path = catparts / f"{stem}.CATPart"
    selection = {row["stem"]: row for row in sample_stems()}
    context = selection.get(stem, {"products": 0, "faces": 0})
    row: dict[str, Any] = {
        "stem": stem,
        "products": context["products"],
        "oracle_faces": context["faces"],
        "status": "",
        "refusal": "",
        "detail": "",
        "n_faces": "",
        "solids": "",
        "seconds": "",
    }
    started = time.monotonic()
    try:
        with _wall_clock_cap(timeout_s):
            export, _vertices, _triangles = exact_step_emitter.emit_exact_step(path)
    except PartTimeout as error:
        row["status"] = "timeout"
        row["detail"] = str(error)
    except Exception as error:  # noqa: BLE001 - a part defect is a sample row
        row["status"] = "error"
        row["detail"] = f"{type(error).__name__}: {error}"
    else:
        row["status"] = "emitted" if export.refusal is None else "refused"
        row["refusal"] = export.refusal or ""
        metadata = export.metadata or {}
        row["detail"] = str(
            metadata.get("detail")
            or "; ".join(str(value) for value in metadata.get("annotations", ()))
        )[:400]
        row["n_faces"] = len(export.faces)
        row["solids"] = export.shell_count
    row["seconds"] = f"{time.monotonic() - started:.1f}"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{stem}.json").write_text(json.dumps(row), encoding="utf-8")
    print(
        f"{stem}: {row['status']} {row['refusal']} ({row['seconds']}s) -> {out_dir}"
    )
    return row


def _cell(value: Any) -> Any:
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        return f"{value:.9g}"
    return value


def write_csv(path: Path, columns: Sequence[str], rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: _cell(row.get(column)) for column in columns})


def merge_samples(merge_dir: Path, out_sample: Path) -> int:
    rows = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(merge_dir.glob("*.json"))
    ]
    rows.sort(key=lambda row: (-int(row["oracle_faces"]), row["stem"]))
    write_csv(out_sample, SAMPLE_COLUMNS, rows)
    return len(rows)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--classes", action="store_true")
    parser.add_argument("--list-stems", action="store_true",
                        help="print the cause's stems, largest faces first")
    parser.add_argument("--out-classes", type=Path,
                        default=DATA / "n503-medio-stern-classes.csv")
    parser.add_argument("--one", default=None)
    parser.add_argument("--w9-dir", type=Path, default=None)
    parser.add_argument("--part-timeout-s", type=float, default=300.0)
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--merge-dir", type=Path, default=None)
    parser.add_argument("--out-sample", type=Path,
                        default=DATA / "n503-medio-stern-sample.csv")
    args = parser.parse_args(argv)
    if args.classes:
        rows = class_rows()
        write_csv(args.out_classes, CLASSES_COLUMNS, rows)
        print(f"wrote {args.out_classes}: {len(rows)} classes")
        return 0
    if args.list_stems:
        for row in sample_stems():
            print(row["stem"])
        return 0
    if args.one is not None:
        if args.w9_dir is None or args.out_dir is None:
            parser.error("--one needs --w9-dir and --out-dir")
        run_one(args.one, args.w9_dir, args.part_timeout_s, args.out_dir)
        return 0
    if args.merge_dir is not None:
        count = merge_samples(args.merge_dir, args.out_sample)
        print(f"wrote {args.out_sample}: {count} rows")
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
