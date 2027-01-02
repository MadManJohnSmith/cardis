#!/usr/bin/env python3
"""Time the phases of the exact-STEP validator on one Dev part (dyn-1004).

Usage: python scripts/triage/dyn1004_measure.py --sha <sha12> --work <dir>

Emits the part as the corpus runner does, keeps each STEP it would validate
and runs ``exact_step_validate._occt_facts`` on it with timers around the
OCCT calls.  Prints one CSV row per STEP.
"""

from __future__ import annotations

import argparse
import csv
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts/triage"), str(ROOT / "src")]

import exact_step_corpus_run as runner  # noqa: E402
import exact_step_validate as validate  # noqa: E402

PHASES = ("ReadFile", "TransferRoots", "analyzer", "volume", "probes", "distance")


def emit(sha: str, work: Path) -> list[tuple[Path, dict]]:
    with (ROOT / "manifests/corpus-manifest.csv").open(newline="") as fh:
        row = next(r for r in csv.DictReader(fh) if r["sha256"].startswith(sha))
    if row["split"] != "dev":
        raise SystemExit(f"{sha}: not a Dev part")
    steps: list[tuple[Path, dict]] = []

    def keep(
        export,
        validator,
        module,
        delegate,
        step_path,
        vertices,
        triangles,
        mesh_volume,
        chord_tol,
        *,
        allow_missing_rule3,
    ):
        copy = work / f"{sha}-{len(steps)}.stp"
        shutil.copy(step_path, copy)
        steps.append(
            (
                copy,
                {
                    "vertices": vertices,
                    "triangles": triangles,
                    "mesh_volume_mm3": mesh_volume,
                },
            )
        )
        return {"ok": False, "rule1_ok": True, "rule2_ok": False, "rule3_ok": False}

    runner._run_validation = keep
    emitter = runner._resolve_emitter("exact_step_emitter:emit_exact_step")
    item = {"part_id": sha, "rel_path": row["local_path"], **row}
    runner._process_part(
        item,
        0,
        emitter,
        None,
        None,
        True,
        ROOT,
        work,
        None,
        getattr(emitter, "stored_solid_fallback", None),
    )
    return steps


def timed(spent: dict, key: str, func):
    def call(*args, **kwargs):
        started = time.perf_counter()
        try:
            return func(*args, **kwargs)
        finally:
            spent[key] = spent.get(key, 0.0) + time.perf_counter() - started

    return call


def measure(step: Path, mesh: dict) -> tuple[dict, dict]:
    import OCP.BRepCheck
    import OCP.BRepGProp
    import OCP.STEPControl

    spent: dict[str, float] = {}
    real = (
        OCP.STEPControl.STEPControl_Reader,
        OCP.BRepCheck.BRepCheck_Analyzer,
        OCP.BRepGProp.BRepGProp.VolumeProperties_s,
        validate._prepare_face_probes,
        validate._max_vertex_face_distance,
    )

    class Reader:
        def __init__(self) -> None:
            self.reader = real[0]()

        def __getattr__(self, name: str):
            return timed(spent, name, getattr(self.reader, name))

    OCP.STEPControl.STEPControl_Reader = Reader
    OCP.BRepCheck.BRepCheck_Analyzer = timed(spent, "analyzer", real[1])
    OCP.BRepGProp.BRepGProp.VolumeProperties_s = timed(spent, "volume", real[2])
    validate._prepare_face_probes = timed(spent, "probes", real[3])
    validate._max_vertex_face_distance = timed(spent, "distance", real[4])
    try:
        started = time.perf_counter()
        facts = validate._occt_facts(
            str(step), mesh["vertices"], mesh["triangles"], mesh["mesh_volume_mm3"]
        )
        spent["total"] = time.perf_counter() - started
    finally:
        OCP.STEPControl.STEPControl_Reader, OCP.BRepCheck.BRepCheck_Analyzer = real[:2]
        OCP.BRepGProp.BRepGProp.VolumeProperties_s = real[2]
        validate._prepare_face_probes, validate._max_vertex_face_distance = real[3:]
    # ``distance`` includes the probe preparation it calls.
    spent["distance"] -= spent.get("probes", 0.0)
    return spent, facts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sha", required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(
        (
            "sha12",
            "step",
            "step_bytes",
            "pcurves",
            *(f"{p}_s" for p in PHASES),
            "total_s",
            "is_valid",
            "max_vertex_dist_mm",
        )
    )
    for index, (step, mesh) in enumerate(emit(args.sha, args.work)):
        spent, facts = measure(step, mesh)
        out.writerow(
            (
                args.sha,
                index,
                step.stat().st_size,
                step.read_text(encoding="utf-8").count("=PCURVE("),
                *(f"{spent.get(p, 0.0):.1f}" for p in PHASES),
                f"{spent['total']:.1f}",
                facts["is_valid"],
                facts["max_vertex_dist_mm"],
            )
        )
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
