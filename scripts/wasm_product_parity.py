#!/usr/bin/env python3
"""Python reference ≡ shipped WASM for CATProduct structure decoding (#1302).

Modeled on ``scripts/wasm_parity.py``. For every ``kind=product`` row in
``manifests/corpus-manifest.csv`` with ``split == "dev"`` (ADR-0005: held-out
rows are structurally refused), decodes the file in-process with the Python
reference (:func:`catpart.fixtures_assembly.read_product_structure`) and in
Node with the shipped WASM ``decode_product_structure``
(``scripts/wasm_product_parity_worker.mjs``) and compares the decoded product
structures.

Local-only (ADR-0003): the corpus is not in git. Use ``--files`` to run
against explicit synthetic fixtures.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from catpart.fixtures_assembly import read_product_structure  # noqa: E402

MANIFEST = REPO_ROOT / "manifests" / "corpus-manifest.csv"
WORKER = REPO_ROOT / "scripts" / "wasm_product_parity_worker.mjs"

# Warning classes shared between Python read_product_structure and Rust
# parse_product. Rust also emits `undecodable-placement` on BindingMode::Undecodable
# where Python does not; ignore that extra Rust-only diagnostic when comparing.
SHARED_WARNING_CLASSES = frozenset({
    "name-table-v5r26",
    "position-binding-open-v5r26",
    "position-stream-8d81",
    "r15-legacy-reference-form",
    "unframed-pool",
})


def _transforms_equal(a: list[float] | None, b: list[float] | None, tol: float = 1e-12) -> bool:
    if a is None or b is None:
        return a is b
    if len(a) != len(b):
        return False
    return all(math.isclose(float(x), float(y), rel_tol=0.0, abs_tol=tol) for x, y in zip(a, b, strict=True))


def normalize_product_doc(doc: dict[str, Any]) -> dict[str, Any]:
    """Extract the canonical structural & placement fields for parity comparison."""
    identity_tf = [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]
    instances = []
    for inst in doc["instances"]:
        status = inst["placement_status"]
        tf = inst.get("transform")
        # Python leaves `transform: None` on unplaced identity and zero-record
        # IdentityDefault paths where Rust materializes IDENTITY_TRANSFORM.
        # Anti-masking: never normalize `undecodable` — its transform must be None.
        if tf is None and status in ("identity", "placed"):
            tf = identity_tf
        instances.append({
            "instance_name": inst["instance_name"],
            "part_number": inst["part_number"],
            "pairing_rule": inst["pairing_rule"],
            "has_position_attr": bool(inst["has_position_attr"]),
            "placement_status": status,
            "transform": tf,
            "object_tag": inst.get("object_tag"),
        })
    warnings = sorted(
        w["class"]
        for w in doc.get("warnings", [])
        if w["class"] in SHARED_WARNING_CLASSES
    )
    return {
        "schema_version": int(doc["schema_version"]),
        "pool_form": doc["pool_form"],
        "total_instances": int(doc["total_instances"]),
        "placed_instances": int(doc["placed_instances"]),
        "identity_instances": int(doc["identity_instances"]),
        "instances": instances,
        "warnings": warnings,
    }


def compare_docs(py_doc: dict[str, Any], wa_doc: dict[str, Any]) -> str | None:
    """Return None when normalized documents match, or a short mismatch label."""
    py_n = normalize_product_doc(py_doc)
    wa_n = normalize_product_doc(wa_doc)
    for key in (
        "schema_version",
        "pool_form",
        "total_instances",
        "placed_instances",
        "identity_instances",
        "warnings",
    ):
        if py_n[key] != wa_n[key]:
            return f"{key}-mismatch"
    if len(py_n["instances"]) != len(wa_n["instances"]):
        return "instances-len-mismatch"
    for py_i, wa_i in zip(py_n["instances"], wa_n["instances"], strict=True):
        for field in (
            "instance_name",
            "part_number",
            "pairing_rule",
            "has_position_attr",
            "placement_status",
            "object_tag",
        ):
            if py_i[field] != wa_i[field]:
                return f"instance-{field}-mismatch"
        if not _transforms_equal(py_i["transform"], wa_i["transform"]):
            return "instance-transform-mismatch"
    return None


def python_row(path: Path) -> dict[str, Any]:
    raw = path.read_bytes()
    try:
        doc = read_product_structure(raw)
    except ValueError as exc:
        msg = str(exc)
        if "empty buffer" in msg:
            err_cls = "empty-buffer"
        elif "too short" in msg:
            err_cls = "truncated-file"
        else:
            err_cls = "value-error"
        return {"ok": False, "error_class": err_cls, "detail": msg}
    return {"ok": True, "doc": doc}


def compare(py: dict[str, Any], wa: dict[str, Any]) -> str:
    if not py["ok"] or not wa["ok"]:
        if py["ok"] != wa["ok"]:
            return "outcome-mismatch"
        return "match" if py.get("error_class") == wa.get("error_class") else "error-class-mismatch"
    mismatch = compare_docs(py["doc"], wa["doc"])
    return "match" if mismatch is None else mismatch


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--corpus-root", type=Path, default=REPO_ROOT, help="base of manifest local_path")
    ap.add_argument(
        "--split",
        default="dev",
        help="manifest split to check (ADR-0005: only 'dev' is allowed)",
    )
    ap.add_argument("--out", type=Path, required=True, help="JSON report path")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--files", type=Path, nargs="*", help="explicit products instead of the manifest")
    args = ap.parse_args()

    if not args.files and args.split != "dev":
        print(
            f"ADR-0005 refusal: split={args.split!r} is forbidden; only split='dev' may be opened",
            file=sys.stderr,
        )
        return 2

    pkg_a = (REPO_ROOT / "port" / "pkg" / "port_bg.wasm").read_bytes()
    pkg_b = (REPO_ROOT / "site" / "viewer" / "pkg" / "port_bg.wasm").read_bytes()
    if pkg_a != pkg_b:
        print("port/pkg and site/viewer/pkg differ: the shipped bundle is stale", file=sys.stderr)
        return 2

    if args.files:
        rows = [{"sha256": "", "split": "explicit", "local_path": str(p.resolve())} for p in args.files]
    else:
        with MANIFEST.open(newline="", encoding="utf-8") as fh:
            rows = [
                r
                for r in csv.DictReader(fh)
                if r["kind"] == "product" and r["split"] == "dev"
            ]
    if args.limit:
        rows = rows[: args.limit]
    paths = [args.corpus_root / r["local_path"] for r in rows]
    missing = [str(p) for p in paths if not p.is_file()]
    if missing:
        print(f"{len(missing)} manifest products are not on disk, e.g. {missing[0]}", file=sys.stderr)
        return 2

    worker = subprocess.Popen(
        ["node", str(WORKER)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    assert worker.stdin is not None and worker.stdout is not None
    outcomes: Counter[str] = Counter()
    records = []
    started = time.time()
    for row, path in zip(rows, paths, strict=True):
        py = python_row(path)
        worker.stdin.write(str(path) + "\n")
        worker.stdin.flush()
        line = worker.stdout.readline()
        if not line:
            outcome, wa = "harness-worker-died", None
        else:
            wa = json.loads(line)
            outcome = compare(py, wa)
        outcomes[outcome] += 1
        rec: dict[str, Any] = {
            "sha256": row["sha256"] or str(path),
            "split": row["split"],
            "outcome": outcome,
        }
        if outcome != "match":
            rec["python"] = normalize_product_doc(py["doc"]) if py["ok"] else py
            rec["wasm"] = (
                None
                if wa is None
                else (normalize_product_doc(wa["doc"]) if wa["ok"] else wa)
            )
        records.append(rec)
        if outcome == "harness-worker-died":
            break
    worker.stdin.close()
    worker.wait(timeout=60)

    report = {
        "tool": "scripts/wasm_product_parity.py",
        "split": "explicit" if args.files else args.split,
        "products": len(rows),
        "compared": len(records),
        "outcomes": dict(outcomes),
        "seconds": round(time.time() - started, 1),
        "records": records,
    }
    args.out.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "records"}))
    return 0 if outcomes and set(outcomes) == {"match"} and len(records) == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
