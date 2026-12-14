#!/usr/bin/env python3
"""N-602 (#899): ``detected_version`` Python ≡ Rust over the Dev split.

``catpart.version`` carries two laws (its docstring): law 1, the
CNEXTINFOS-anchored marker, and law 2, the pre-R15 forms
(``prer15_candidates``). ``port/src/version.rs`` now ports both. This
script answers the issue's two questions on the local Dev corpus:

1. how many Dev files law 2 decides (the Python reference returns a
   ``V5Rnn`` token with no SP/HF suffix: law-1 tokens always carry one);
2. whether ``detected_version`` is identical between the Python
   reference (``catpart.cli.build_inspect_report``, in process) and the
   port's shipped inspect seam (``fidelity-cli inspect``, subprocess),
   and whether the whole schema-v1 inspect document is parsed-equal
   (the L1 slice of ``scripts/fidelity_run.py``, §3.2).

Manifest rows are filtered to ``split == dev`` BEFORE any path is built;
held-out rows are never resolved, opened or read (ADR-0005). A Dev row
whose file is absent under ``--corpus-root`` is written with
``status = not-measured``. Local-only (ADR-0003): the corpus is not in
git, so there is no ``--check`` mode.

    PYTHONPATH=src python scripts/triage/version_parity_dev.py \\
        --corpus-root <dir holding corpus/...> \\
        --port-bin port/target/release/fidelity-cli \\
        --baseline-bin <fidelity-cli built from the base commit> \\
        --out docs/evidence/data/2026-12-14-n602-version-parity-dev.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from catpart.cli import build_inspect_report
from catpart.version import UNKNOWN

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
COLUMNS = (
    "sha256",
    "kind",
    "local_path",
    "status",
    "law",
    "python_version",
    "port_version",
    "version_equal",
    "document_equal",
    "baseline_port_version",
    "baseline_version_equal",
)


def law_of(version: str) -> str:
    """Which law produced ``version`` (law-1 tokens carry ``SP``)."""
    if version == UNKNOWN:
        return "none"
    return "marker" if "SP" in version else "prer15"


def python_side(path: Path) -> dict | None:
    try:
        return json.loads(json.dumps(build_inspect_report(path)))
    except (OSError, ValueError):
        return None


def port_side(port_bin: Path, path: Path) -> dict | None:
    proc = subprocess.run(
        [str(port_bin), "inspect", str(path)], capture_output=True, text=True, timeout=600
    )
    return json.loads(proc.stdout) if proc.returncode == 0 else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--corpus-root", type=Path, required=True, help="base of manifest local_path")
    ap.add_argument("--port-bin", type=Path, required=True, help="built fidelity-cli")
    ap.add_argument("--out", type=Path, required=True, help="per-file CSV")
    ap.add_argument(
        "--baseline-bin",
        type=Path,
        help="optional fidelity-cli built from the base commit (law 1 only): fills the baseline_* columns",
    )
    args = ap.parse_args()

    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["split"] == "dev"]

    out_rows = []
    for row in sorted(rows, key=lambda r: r["sha256"]):
        path = args.corpus_root / row["local_path"]
        base = {"sha256": row["sha256"], "kind": row["kind"], "local_path": row["local_path"]}
        if not path.is_file():
            out_rows.append({**base, "status": "not-measured"})
            continue
        py = python_side(path)
        port = port_side(args.port_bin, path)
        py_version = "" if py is None else py["detected_version"]
        port_version = "" if port is None else port["detected_version"]
        out_rows.append({
            **base,
            "status": "measured",
            "law": law_of(py_version) if py is not None else "refused",
            "python_version": py_version,
            "port_version": port_version,
            "version_equal": "yes" if (py is None) == (port is None) and py_version == port_version else "no",
            "document_equal": "yes" if py == port else "no",
        })
        if args.baseline_bin is not None:
            base_port = port_side(args.baseline_bin, path)
            base_version = "" if base_port is None else base_port["detected_version"]
            out_rows[-1]["baseline_port_version"] = base_version
            out_rows[-1]["baseline_version_equal"] = (
                "yes" if (py is None) == (base_port is None) and py_version == base_version else "no"
            )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(out_rows)

    measured = [r for r in out_rows if r["status"] == "measured"]
    summary = {
        "dev_rows": len(out_rows),
        "measured": len(measured),
        "not_measured": len(out_rows) - len(measured),
        "law": dict(Counter(r["law"] for r in measured)),
        "law_by_kind": dict(Counter(f"{r['law']}/{r['kind']}" for r in measured)),
        "version_equal": sum(r["version_equal"] == "yes" for r in measured),
        "document_equal": sum(r["document_equal"] == "yes" for r in measured),
        "baseline_version_equal": sum(r.get("baseline_version_equal") == "yes" for r in measured),
        "prer15_releases": dict(sorted(Counter(r["python_version"] for r in measured if r["law"] == "prer15").items())),
    }
    print(json.dumps(summary, indent=1))
    return 0 if summary["version_equal"] == len(measured) else 1


if __name__ == "__main__":
    sys.exit(main())
