"""The fitness runner: one run = one report plus one history row.

Implements the fitness protocol of ADR-0001 for ticket #14. Per run,
``catpart-fitness``:

1. reads the corpus manifest — the corpus registry, one row per unique
   file with its SHA-256 (``manifests/corpus-manifest.csv``);
2. runs ``catpart-inspect`` in-process (:func:`catpart.cli.build_inspect_report`,
   not a subprocess) over the files available on disk and classifies
   each file: ``clean`` / ``schema-invalid`` (validated against the
   committed inspect schema — ``v1.json``, additively extended by
   ticket #25 — through :mod:`catpart.schema.validate`, the single
   validation authority, not a fork) / ``not-catia-container`` (inspect
   refused a file too short to hold a CATIA header) / ``crash`` (inspect
   raised an unexpected exception) / ``missing-invariant`` (output valid but a minimal
   invariant fails, :mod:`catpart.fitness.invariants`). Manifest rows
   whose file is not on disk are ``unavailable``: never parsed, and
   counted as not clean;
3. aggregates the clean-parse scalar per split — L1's fitness is "the
   share of the Corpus that is a Clean parse" (GLOSSARY), so the
   denominator is the manifest rows of the split. The manifest's
   ``split`` column encodes the ADR-0001 author-grouped split (dev =
   all repos except Motor-V6, held-out = Motor-V6); the runner consumes
   it as-is and fails closed on any other value, keeping the grouping in
   one place (the manifest) instead of forking it into code. The same
   rows carry the reported, NON-GATING round-trip rate (#891,
   :mod:`catpart.fitness.roundtrip`): ``splits.<split>.roundtrip``
   counts the files ``catpart-rewrite`` gives back byte for byte
   (``roundtrip_identical``) and classes the rest by structure;
4. measures the L2 geometry-sanity scalar per split over the manifest's
   ``kind=part`` rows (ticket #33; products are excluded — the
   documented negative, 0/37 sampled products carry any geometry store)
   through the G4 export seam (:func:`catpart.geometry.build_export`,
   in-process): L2 pass = export success plus the sanity gate (non-empty
   mesh, manifold, finite plausible bounding box, degenerate triangles
   at or below the G3 F7 threshold). Failures carry the exporter's
   machine-readable ``error_class``; the per-part ``l2`` records and the
   per-split component signals (closed-volume-where-expected, degenerate
   counts, open shells) go into the run report, never collapsed into
   the headline scalar. Each exported part also carries the reported,
   NON-GATING L2 coverage field (#78, :mod:`catpart.fitness.coverage`):
   emitted area over the squared bounding-box diagonal and the
   used-vertex fraction, with a per-split aggregate; no scalar, verdict
   or no-regret input reads it;
5. scores the L3 construct-coverage scalar (ticket #58) from the
   committed evidence artifacts of the repository that holds
   ``docs/evidence`` — derived from the manifest location, never from
   the working directory — through :func:`catpart.fitness.l3.score_l3`.
   L3 has no Dev/Held-out split: coverage is corpus-split independent,
   so the row and the report carry one ``{rate, resolved, total,
   by_outcome}`` block. A scorer failure aborts the run before anything
   is written: the runner never records a null L3 over a broken evidence
   tree;
6. writes the full report to ``fitness/reports/<run_id>.json`` — per
   ADR-0001 the committed history is ``fitness/history.jsonl`` plus a
   report per run;
7. appends exactly one row — accepted or rejected — to the committed
   append-only ``fitness/history.jsonl``, including the corpus digest:
   the SHA-256 of the manifest file bytes (the manifest binds the
   corpus: per-file digests included; re-verifying every binary on each
   run would re-hash ~3.4 GB per run for no extra protection the
   manifest does not already record);
8. decides acceptance with the no-regret rule against the last accepted
   row (ADR-0001, extended by ticket #33: L1 Dev rises AND Held-out
   does not fall; L2 does not fall on either split; at least one
   comparable level's Dev rises. Ticket #58 adds L3: recording it for
   the first time accepts with L1/L2 intact, a higher coverage rate
   accepts, a lower one rejects). A first run, a run whose baseline row
   carries a different corpus digest, or a run whose baseline predates
   the L2 scalar, has no valid baseline and is accepted as the new
   baseline with the comparison recorded as void.

The corpus itself is measured only on the machine holding ``corpus/``
(ADR-0003); the test suite runs on synthetic fixtures without it.
"""

from __future__ import annotations

import contextlib
import csv
import hashlib
import json
import math
import mmap
import os
import re
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path

from catpart.brep.exact_solid import ExactStepExport, render_exact_solid_step
from catpart.brep.surface_fit import refine_face_groups
from catpart.cli import build_inspect_report, build_inspect_report_from_bytes
from catpart.header import NotACatiaContainerError
from catpart.fitness import FitnessError
from catpart.fitness.history import (
    LEVELS,
    REASON_BASELINE_CORPUS_CHANGED,
    REASON_BASELINE_FIRST,
    REASON_BASELINE_NO_L2,
    REASON_REJECTED_BOTH,
    REASON_REJECTED_HELD_OUT,
    REASON_REJECTED_L1_DEV,
    REASON_REJECTED_UNMEASURED,
    CoverageScore,
    LevelScore,
    NoRegret,
    PartScore,
    SplitScore,
    append_row,
    coverage_from_scalars,
    evaluate_no_regret,
    level_scores_from_json,
    level_scores_to_json,
    load_last_accepted_row,
)
from catpart.fitness.coverage import measure_ply, measure_quantized_mesh
from catpart.fitness.coverage import split_block as coverage_split_block
from catpart.fitness.invariants import check_invariants
from catpart.fitness.l3 import OUTCOME_ORDER, score_l3
from catpart.fitness.roundtrip import io_error as roundtrip_io_error
from catpart.fitness.roundtrip import measure_buffer as measure_roundtrip_buffer
from catpart.fitness.roundtrip import split_block as roundtrip_split_block
from catpart.fitness.roundtrip import unavailable as roundtrip_unavailable
from catpart.geometry import ExportError, build_export
from catpart.geometry.export import (
    WARN_NO_FACETS,
    WARN_OPEN_SHELL,
    _export_data,
    export_mesh_with_faces,
)
from catpart.schema import load_schema
from catpart.schema.validate import SchemaError, ValidationError, validate

#: Manifest split values (ADR-0001 author-grouped split as encoded by
#: the Phase 0 manifest: held-out is the Motor-V6 repo).
SPLITS: tuple[str, str] = ("dev", "held-out")

#: Manifest kind values (container kind law K1). The L2 population is
#: the kind=part rows; products are excluded — the documented negative
#: (docs/evidence/2026-11-08-geometry-payloads.md): 0/37 sampled products
#: carry any geometry store, so an export share over products would
#: measure nothing.
MANIFEST_KINDS: tuple[str, str] = ("part", "product")
L2_POPULATION_KIND = "part"

#: Per-file classification vocabulary (ticket #14; ``unavailable`` marks
#: manifest rows whose file is not on disk and is therefore never parsed).
CLASS_CLEAN = "clean"
CLASS_SCHEMA_INVALID = "schema-invalid"
CLASS_CRASH = "crash"
CLASS_NOT_CATIA_CONTAINER = "not-catia-container"
CLASS_MISSING_INVARIANT = "missing-invariant"
CLASS_UNAVAILABLE = "unavailable"
CLASSIFICATIONS: tuple[str, ...] = (
    CLASS_CLEAN,
    CLASS_SCHEMA_INVALID,
    CLASS_NOT_CATIA_CONTAINER,
    CLASS_CRASH,
    CLASS_MISSING_INVARIANT,
    CLASS_UNAVAILABLE,
)

#: Manifest columns the runner consumes; extra columns are ignored.
#: ``kind`` gates the L2 population (ticket #33).
REQUIRED_COLUMNS = ("sha256", "kind", "split", "path", "local_path")

INSPECT_SCHEMA = load_schema("v1")
REPORT_SCHEMA = load_schema("fitness-report-v0")
ROW_SCHEMA = load_schema("fitness-history-row-v0")

#: The catpart-inspect contract version the run validates against, taken
#: from the committed schema itself (single authority). It rides on every
#: report and history row additively (Spec C: "the schema version is part
#: of every output document and every history row"); the artifacts' own
#: ``schema_version`` keeps naming their shape (fitness-*-v0).
INSPECT_SCHEMA_VERSION = INSPECT_SCHEMA["properties"]["schema_version"]["const"]

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

#: Aggregation counters: the classification vocabulary itself, in order.
_COUNTERS = CLASSIFICATIONS


def _corpus_digest(manifest_path: Path) -> str:
    """SHA-256 of the manifest bytes — the recorded corpus digest."""
    digest = hashlib.sha256()
    with manifest_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_manifest(manifest_path: Path) -> list[dict[str, str]]:
    """Read and validate the manifest, returning the rows the runner needs.

    Fails closed on: unreadable file, missing required columns, a
    malformed SHA-256, an unknown split value, an unknown kind value
    (the L2 population is defined by the kind column, so an unexpected
    value must stop the run instead of silently leaving the population),
    empty path fields, or a duplicated SHA-256 (a duplicated row would
    double-count in the rate denominator).
    """
    try:
        with manifest_path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            fieldnames = reader.fieldnames
            if fieldnames is None:
                raise FitnessError(f"{manifest_path}: manifest has no header row")
            missing = [name for name in REQUIRED_COLUMNS if name not in fieldnames]
            if missing:
                raise FitnessError(
                    f"{manifest_path}: manifest is missing required columns: "
                    + ", ".join(missing)
                )
            rows: list[dict[str, str]] = []
            seen: dict[str, int] = {}
            for index, row in enumerate(reader, start=2):
                where = f"{manifest_path}: row {index}"
                sha256 = (row.get("sha256") or "").strip()
                kind = (row.get("kind") or "").strip()
                split = (row.get("split") or "").strip()
                path = (row.get("path") or "").strip()
                local_path = (row.get("local_path") or "").strip()
                if not _SHA256_RE.fullmatch(sha256):
                    raise FitnessError(f"{where}: sha256 {sha256!r} is not 64 lowercase hex digits")
                if kind not in MANIFEST_KINDS:
                    raise FitnessError(
                        f"{where}: unknown kind {kind!r} (expected one of "
                        f"{', '.join(MANIFEST_KINDS)})"
                    )
                if split not in SPLITS:
                    raise FitnessError(
                        f"{where}: unknown split {split!r} (expected one of {', '.join(SPLITS)})"
                    )
                if not path or not local_path:
                    raise FitnessError(f"{where}: empty 'path' or 'local_path'")
                if sha256 in seen:
                    raise FitnessError(
                        f"{where}: duplicate sha256 (first seen on row {seen[sha256]})"
                    )
                seen[sha256] = index
                rows.append(
                    {
                        "sha256": sha256,
                        "kind": kind,
                        "split": split,
                        "path": path,
                        "local_path": local_path,
                    }
                )
    except csv.Error as exc:
        raise FitnessError(f"{manifest_path}: malformed CSV: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise FitnessError(f"{manifest_path}: manifest is not valid UTF-8: {exc}") from exc
    except OSError as exc:
        raise FitnessError(f"cannot read corpus manifest: {exc}") from exc
    if not rows:
        raise FitnessError(f"{manifest_path}: manifest has no data rows")
    return rows


@contextlib.contextmanager
def _open_mapped(file_path: Path) -> Iterator[mmap.mmap | bytes]:
    """Open and memory-map ``file_path`` once (yielding ``b""`` for empty files)."""
    file_size = file_path.stat().st_size
    if file_size == 0:
        yield b""
        return
    with open(file_path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as data:
        yield data


def _classify_report(report: dict) -> tuple[str, str | None, dict | None]:
    try:
        validate(report, INSPECT_SCHEMA)
    except ValidationError as exc:
        return CLASS_SCHEMA_INVALID, str(exc), report
    except SchemaError as exc:
        raise FitnessError(f"the committed inspect schema is invalid: {exc}") from exc
    failure = check_invariants(report)
    if failure is not None:
        return CLASS_MISSING_INVARIANT, failure, report
    return CLASS_CLEAN, None, report


def _classify_buffer(data, *, file_size: int | None = None) -> tuple[str, str | None, dict | None]:
    """Run the in-process ``catpart-inspect`` seam on an already-mapped buffer."""
    try:
        report = build_inspect_report_from_bytes(data, file_size=file_size)
    except NotACatiaContainerError as exc:
        return CLASS_NOT_CATIA_CONTAINER, f"{type(exc).__name__}: {exc}", None
    except Exception as exc:  # classification boundary, see _classify_file
        return CLASS_CRASH, f"{type(exc).__name__}: {exc}", None
    return _classify_report(report)


def _classify_file(file_path: Path) -> tuple[str, str | None, dict | None]:
    """Run the in-process ``catpart-inspect`` seam and classify the outcome.

    Returns ``(classification, error, inspect_output)``. The documented
    non-container refusal gets its own class; ``crash`` covers other
    exceptions raised while producing the output. The exception type
    name is preserved in the error string so a parser bug is
    distinguishable from a bad file. One broken file must never abort
    the run over the corpus.
    """
    try:
        report = build_inspect_report(file_path)
    except NotACatiaContainerError as exc:
        return CLASS_NOT_CATIA_CONTAINER, f"{type(exc).__name__}: {exc}", None
    except Exception as exc:  # classification boundary, see docstring
        return CLASS_CRASH, f"{type(exc).__name__}: {exc}", None
    return _classify_report(report)


def _empty_counters() -> dict[str, int]:
    return {name: 0 for name in _COUNTERS}


#: L2 per-part statuses (ticket #33). ``unavailable`` marks part rows
#: whose file is not on disk: never exported, counted as not pass.
L2_PASS = "pass"
L2_FAIL = "fail"
L2_UNAVAILABLE = "unavailable"

#: The L2 sanity gate's failed-check vocabulary (ticket #33): the post-
#: export checks, in gate order. ``MAX_DEGENERATE_TRIANGLES`` pins the
#: degenerate threshold at the G3 F7 rate (0 on every clean-store soup),
#: so any skipped degenerate triangle is anomalous.
MAX_DEGENERATE_TRIANGLES = 0
CHECK_EMPTY_MESH = "empty-mesh"
CHECK_NOT_MANIFOLD = "not-manifold"
CHECK_NONFINITE_BBOX = "nonfinite-bbox"
CHECK_DEGENERATE = "degenerate-triangles"

#: error_class recorded when the export seam raises outside its
#: :class:`ExportError` contract (an exporter bug); the exception type
#: is preserved in the error string, mirroring the L1 crash
#: classification.
L2_EXPORT_CRASH = "export-crash"


def _l2_failure(error_class: str | None, error: str | None) -> dict:
    """A failed (or unmeasurable) part's ``l2`` record: no summary data."""
    return {
        "status": L2_FAIL,
        "error_class": error_class,
        "error": error,
        "failed_check": None,
        "vertex_count": None,
        "triangle_count": None,
        "degenerate_triangle_count": None,
        "mesh": None,
        "bounding_box": None,
        "warnings": None,
        "quality": None,
    }


def _l2_unavailable(detail: str) -> dict:
    record = _l2_failure(None, detail)
    record["status"] = L2_UNAVAILABLE
    return record


def _bbox_plausible(bbox: dict) -> bool:
    """Finite bounds with min <= max on every axis (the "plausible" part
    of the L2 bounding-box check)."""
    lo, hi = bbox["min"], bbox["max"]
    return all(math.isfinite(v) for v in (*lo, *hi)) and all(
        lo[axis] <= hi[axis] for axis in range(3)
    )


def _score_export(summary: dict) -> dict:
    """Score a successful export against the L2 sanity gate (ticket #33).

    The gate: non-empty mesh, manifold, finite plausible bounding box,
    degenerate triangles at or below :data:`MAX_DEGENERATE_TRIANGLES`.
    The first failed check is recorded as ``failed_check``; every
    summary component is reported either way (mesh invariants including
    closed-volume-where-expected, degenerate counts, open shells) and
    never collapses into the pass/fail headline. A bounding box that
    fails the plausibility check is recorded as null: non-finite floats
    must not reach the committed report.
    """
    mesh = summary["mesh"]
    bbox = summary["bounding_box"]
    if summary["vertex_count"] < 1 or summary["triangle_count"] < 1:
        failed_check = CHECK_EMPTY_MESH
    elif not mesh["manifold"]:
        failed_check = CHECK_NOT_MANIFOLD
    elif not _bbox_plausible(bbox):
        failed_check = CHECK_NONFINITE_BBOX
    elif summary["degenerate_triangle_count"] > MAX_DEGENERATE_TRIANGLES:
        failed_check = CHECK_DEGENERATE
    else:
        failed_check = None
    return {
        "status": L2_PASS if failed_check is None else L2_FAIL,
        "error_class": None,
        "error": None,
        "failed_check": failed_check,
        "vertex_count": summary["vertex_count"],
        "triangle_count": summary["triangle_count"],
        "degenerate_triangle_count": summary["degenerate_triangle_count"],
        "mesh": {
            "manifold": mesh["manifold"],
            "closed": mesh["closed"],
            "oriented": mesh["oriented"],
            "boundary_edge_count": mesh["boundary_edge_count"],
        },
        "bounding_box": bbox if _bbox_plausible(bbox) else None,
        "warnings": summary["warnings"],
        "quality": summary.get("quality"),
    }


def _measure_l2(file_path: Path, out_path: Path) -> dict:
    """Export one part through the G4 seam and score the L2 sanity gate.

    Returns the per-part ``l2`` record of the run report. Export failures
    carry the exporter's machine-readable ``error_class`` (ticket #32);
    an exception outside that contract is recorded as
    :data:`L2_EXPORT_CRASH` with the type preserved, mirroring the L1
    crash classification — one broken file must never abort the run. A
    returned summary is consumed as-is: the exporter self-checks it
    against the committed export-summary-v1 schema before returning, so
    a shape violation there is an exporter bug, not a per-file
    classification.
    """
    try:
        summary = build_export(file_path, out_path)
    except ExportError as exc:
        return _l2_failure(exc.error_class, exc.detail)
    except Exception as exc:  # classification boundary, see docstring
        return _l2_failure(L2_EXPORT_CRASH, f"{type(exc).__name__}: {exc}")
    return _score_export(summary)


def _l2_coverage(l2: dict, ply_path: Path) -> dict | None:
    """The reported, NON-GATING coverage field of one part (#78).

    Read back from the PLY the engine just wrote, so every engine feeds
    it the same bytes; ``None`` when the export failed (no mesh) or the
    PLY cannot be read. It is computed after the gate scored the export
    and no scalar, verdict or no-regret input reads it.
    """
    return measure_ply(ply_path) if l2["mesh"] is not None else None


def _l2_split_block(l2_records: list[dict]) -> dict:
    """The ``l2`` detail block of one split's aggregate (ticket #33).

    Population, verdict counts, failure histograms, component signals
    (closed-volume-where-expected, open shells, degenerate-triangle
    totals, vertices-only exports) and the coverage aggregate of the
    pass parts (#78, :func:`catpart.fitness.coverage.split_block`) —
    reported per split, never collapsed into the headline scalar.
    ``rate`` is null when the split has no part rows: nothing measurable
    (the headline ``scalars.L2`` is null with it).
    """
    total = len(l2_records)
    passed = sum(1 for record in l2_records if record["status"] == L2_PASS)
    unavailable = sum(1 for record in l2_records if record["status"] == L2_UNAVAILABLE)
    failed = [record for record in l2_records if record["status"] == L2_FAIL]
    error_classes: dict[str, int] = {}
    failed_checks: dict[str, int] = {}
    for record in failed:
        if record["error_class"] is not None:
            error_classes[record["error_class"]] = (
                error_classes.get(record["error_class"], 0) + 1
            )
        if record["failed_check"] is not None:
            failed_checks[record["failed_check"]] = (
                failed_checks.get(record["failed_check"], 0) + 1
            )
    summaries = [record for record in l2_records if record["mesh"] is not None]
    return {
        "parts": total,
        "pass": passed,
        "fail": len(failed),
        "unavailable": unavailable,
        "rate": passed / total if total else None,
        "error_classes": error_classes,
        "failed_checks": failed_checks,
        "components": {
            "closed": sum(1 for record in summaries if record["mesh"]["closed"]),
            "open_shell": sum(
                1
                for record in summaries
                if any(w["class"] == WARN_OPEN_SHELL for w in record["warnings"])
            ),
            "degenerate_triangles": sum(
                record["degenerate_triangle_count"] or 0 for record in l2_records
            ),
            "vertices_only": sum(
                1
                for record in summaries
                if any(w["class"] == WARN_NO_FACETS for w in record["warnings"])
            ),
        },
        # Reported, never gated (#78): no scalar, verdict or no-regret
        # input reads this block.
        "coverage": coverage_split_block(l2_records),
    }


def _aggregate(
    results: list[tuple[dict[str, str], str, str | None, dict | None, dict | None]],
) -> tuple[dict, dict, dict[str, LevelScore | None]]:
    """Aggregate classifications into per-split counters, totals and scalars.

    The rate denominator per split is its manifest row count ("share of
    the Corpus", GLOSSARY), so ``unavailable`` rows count as not clean.
    A split with no manifest rows fails closed: without it the no-regret
    comparison is meaningless. The L2 detail blocks aggregate the
    kind=part population of each split (ticket #33); the L2 headline
    scalar exists only when both splits have part rows.
    """
    splits: dict[str, dict] = {}
    for split in SPLITS:
        rows = [row for row, _, _, _, _ in results if row["split"] == split]
        if not rows:
            raise FitnessError(f"split {split!r} has no manifest rows; cannot compute a rate")
        counters = _empty_counters()
        for row, classification, _, _, _ in results:
            if row["split"] == split:
                counters[classification] += 1
        splits[split] = {
            "files": len(rows),
            "available": len(rows) - counters[CLASS_UNAVAILABLE],
            "unavailable": counters[CLASS_UNAVAILABLE],
            "clean": counters[CLASS_CLEAN],
            "schema-invalid": counters[CLASS_SCHEMA_INVALID],
            CLASS_NOT_CATIA_CONTAINER: counters[CLASS_NOT_CATIA_CONTAINER],
            "crash": counters[CLASS_CRASH],
            "missing-invariant": counters[CLASS_MISSING_INVARIANT],
            "rate": counters[CLASS_CLEAN] / len(rows),
            "l2": _l2_split_block(
                [
                    l2
                    for row, _, _, _, l2 in results
                    if row["split"] == split and row["kind"] == L2_POPULATION_KIND
                ]
            ),
        }
    totals = _empty_counters()
    totals["files"] = sum(splits[split]["files"] for split in SPLITS)
    totals["available"] = sum(splits[split]["available"] for split in SPLITS)
    for split in SPLITS:
        for name in _COUNTERS:
            totals[name] += splits[split][name]
    for split in SPLITS:
        counted = sum(splits[split][name] for name in _COUNTERS)
        if counted != splits[split]["files"]:  # pragma: no cover - internal bug guard
            raise RuntimeError(f"internal error: split {split!r} counters do not sum to files")
    level_scores: dict[str, LevelScore | None] = {level: None for level in LEVELS}
    level_scores["L1"] = LevelScore(
        dev=SplitScore(clean=splits["dev"]["clean"], total=splits["dev"]["files"]),
        held_out=SplitScore(
            clean=splits["held-out"]["clean"], total=splits["held-out"]["files"]
        ),
    )
    dev_l2, ho_l2 = splits["dev"]["l2"], splits["held-out"]["l2"]
    if dev_l2["parts"] > 0 and ho_l2["parts"] > 0:
        level_scores["L2"] = LevelScore(
            dev=PartScore(passed=dev_l2["pass"], total=dev_l2["parts"]),
            held_out=PartScore(passed=ho_l2["pass"], total=ho_l2["parts"]),
        )
    return splits, totals, level_scores


_SHA12_RE = re.compile(r"^[0-9a-f]{12}$")


def _read_evidence_csv(
    path: Path, required: tuple[str, ...], *, sha_column: str = "sha256"
) -> list[dict[str, str]]:
    """Read a committed evidence CSV, failing closed on a malformed file."""
    pattern = _SHA12_RE if sha_column == "sha12" else _SHA256_RE
    digits = 12 if sha_column == "sha12" else 64
    try:
        with path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            fieldnames = reader.fieldnames
            if fieldnames is None:
                raise FitnessError(f"{path}: evidence CSV has no header row")
            missing = [name for name in required if name not in fieldnames]
            if missing:
                raise FitnessError(
                    f"{path}: evidence CSV is missing required columns: "
                    + ", ".join(missing)
                )
            rows = []
            for index, row in enumerate(reader, start=2):
                sha = (row.get(sha_column) or "").strip()
                if not pattern.fullmatch(sha):
                    raise FitnessError(
                        f"{path}: row {index}: {sha_column} {sha!r} is not {digits} lowercase hex digits"
                    )
                rows.append(row)
    except csv.Error as exc:
        raise FitnessError(f"{path}: malformed CSV: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise FitnessError(f"{path}: evidence CSV is not valid UTF-8: {exc}") from exc
    except OSError as exc:
        raise FitnessError(f"cannot read evidence CSV {path}: {exc}") from exc
    return rows


def _manifest_sha12_index(repo_root: Path) -> dict[str, str]:
    """Map unique 12-hex SHA prefixes in ``manifests/corpus-manifest.csv`` to full SHA-256."""
    manifest_path = repo_root / "manifests" / "corpus-manifest.csv"
    if not manifest_path.is_file():
        raise FitnessError(
            f"cannot resolve dyn-910 sha12 prefixes: missing manifest {manifest_path}"
        )
    by_sha12: dict[str, str] = {}
    for row in _read_evidence_csv(manifest_path, ("sha256",)):
        sha256 = row["sha256"].strip()
        prefix = sha256[:12]
        if prefix in by_sha12 and by_sha12[prefix] != sha256:
            raise FitnessError(
                f"{manifest_path}: ambiguous sha12 prefix {prefix!r}"
            )
        by_sha12[prefix] = sha256
    return by_sha12


def _documented_negative_shas(
    repo_root: Path | None,
) -> tuple[frozenset[str], frozenset[str]] | None:
    """The committed documented-negative SHA sets, or ``None`` without evidence CSVs.

    The L1 set is every census ``stub`` row (the non-CATPart files).  The
    L2 set is the union of:

    * the reference-plane-only verdict rows from ``reference-plane-only-parts.csv``
      and ``dyn-129-census.csv`` (44 on Dev),
    * the L2-failing census ``stub`` rows (4 on Dev), and
    * the proven no-bounded-face ``verdict == "negative"`` rows from
      ``dyn-910-l2-parts-left.csv`` (27 additional Dev parts, 75 total),
      resolved from ``sha12`` through ``manifests/corpus-manifest.csv``.

    A manifest-only fixture repository carries no evidence CSVs and records
    ``adjusted: null``, mirroring the L3 null path.
    """
    if repo_root is None:
        return None
    data_dir = repo_root / "docs" / "evidence" / "data"
    census_path = data_dir / "dyn-129-census.csv"
    reference_path = data_dir / "reference-plane-only-parts.csv"
    dyn910_path = data_dir / "dyn-910-l2-parts-left.csv"
    if (
        not census_path.is_file()
        and not reference_path.is_file()
        and not dyn910_path.is_file()
    ):
        return None
    l1: set[str] = set()
    l2: set[str] = set()
    if census_path.is_file():
        for row in _read_evidence_csv(
            census_path, ("sha256", "disposition", "l2_status")
        ):
            sha256 = row["sha256"].strip()
            disposition = (row.get("disposition") or "").strip()
            if disposition == "stub":
                l1.add(sha256)
                if (row.get("l2_status") or "").strip() == L2_FAIL:
                    l2.add(sha256)
            elif disposition == "reference-plane-only":
                l2.add(sha256)
    if reference_path.is_file():
        for row in _read_evidence_csv(reference_path, ("sha256", "verdict")):
            if (row.get("verdict") or "").strip() == "reference-plane-only":
                l2.add(row["sha256"].strip())
    if dyn910_path.is_file():
        by_sha12 = _manifest_sha12_index(repo_root)
        for row in _read_evidence_csv(
            dyn910_path, ("sha12", "verdict"), sha_column="sha12"
        ):
            if (row.get("verdict") or "").strip() != "negative":
                continue
            sha12 = row["sha12"].strip()
            full_sha = by_sha12.get(sha12)
            if full_sha is None:
                raise FitnessError(
                    f"{dyn910_path}: sha12 {sha12!r} not found in corpus manifest"
                )
            l2.add(full_sha)
    return frozenset(l1), frozenset(l2)


def _adjusted_scalars(
    results: list[tuple[dict[str, str], str, str | None, dict | None, dict | None]],
    documented_negatives: tuple[frozenset[str], frozenset[str]] | None,
) -> dict | None:
    """The reported, NON-GATING adjusted scalars (#801, N-102).

    Credits documented negatives that the raw run did not pass (already
    passing rows are not double-counted) while keeping the raw denominator
    and the raw L1/L2 scalars untouched.  Nothing here feeds ``scalars``,
    ``accepted`` or ``no_regret``.  Returns ``None`` when no committed
    evidence CSV exists.
    """
    if documented_negatives is None:
        return None
    l1_negatives, l2_negatives = documented_negatives
    l1_blocks: dict[str, dict] = {}
    l2_blocks: dict[str, dict] = {}
    for split in SPLITS:
        split_results = [
            (row, classification, l2)
            for row, classification, _error, _output, l2 in results
            if row["split"] == split
        ]
        total = len(split_results)
        clean = sum(
            1 for _row, classification, _l2 in split_results
            if classification == CLASS_CLEAN
        )
        credited_l1 = sum(
            1
            for row, classification, _l2 in split_results
            if row["sha256"] in l1_negatives and classification != CLASS_CLEAN
        )
        l1_blocks[split] = {
            "rate": (clean + credited_l1) / total,
            "clean": clean + credited_l1,
            "total": total,
            "credited": credited_l1,
        }
        l2_rows = [
            (row, l2)
            for row, _classification, l2 in split_results
            if row["kind"] == L2_POPULATION_KIND
        ]
        l2_total = len(l2_rows)
        if l2_total:
            passed = sum(1 for _row, l2 in l2_rows if l2["status"] == L2_PASS)
            credited_l2 = sum(
                1
                for row, l2 in l2_rows
                if row["sha256"] in l2_negatives and l2["status"] != L2_PASS
            )
            l2_blocks[split] = {
                "rate": (passed + credited_l2) / l2_total,
                "pass": passed + credited_l2,
                "total": l2_total,
                "credited": credited_l2,
            }
    return {
        "L1": l1_blocks,
        "L2": l2_blocks if all(split in l2_blocks for split in SPLITS) else None,
    }


def _l3_repo_root(manifest_path: Path) -> Path | None:
    """The repository root carrying the L3 evidence, or ``None``.

    The L3 headline is scored from the committed evidence artifacts, so
    its root is the directory that holds ``docs/evidence`` — derived by
    walking up from the manifest, never assumed to be the working
    directory. ``None`` means this checkout carries no evidence tree at
    all (a manifest-only fixture repository); the run then records
    ``L3: null`` because there is nothing to score, and any failure
    *inside* a repo that does carry the evidence aborts the run instead.
    """
    start = manifest_path.resolve().parent
    for candidate in (start, *start.parents):
        if (candidate / "docs" / "evidence").is_dir():
            return candidate
    return None


def _l3_scalar(repo_root: Path) -> CoverageScore:
    """Score the L3 construct coverage from ``repo_root``'s committed evidence.

    ``score_l3`` fails closed (:class:`catpart.fitness.l3.L3Error`) on a
    changed denominator, a dead citation or an unreadable artifact; the
    error is deliberately not caught here — a run must never write a null
    L3 over a broken evidence tree.
    """
    score = score_l3(repo_root)
    return CoverageScore(
        resolved=score.resolved,
        total=score.total,
        by_outcome={outcome: score.by_outcome[outcome] for outcome in OUTCOME_ORDER},
    )


#: Wall-clock cap for the single exact-STEP validator subprocess of a run.
#: The validator keeps one OCCT worker alive across the whole batch, so
#: this bounds a pathological part, not the per-part cold start.
EXACT_STEP_TIMEOUT_S = 600.0


def _default_occ_python() -> Path:
    """The dedicated OCCT interpreter: ``$CATPART_OCC_PYTHON`` or the cp-00 default."""
    configured = os.environ.get("CATPART_OCC_PYTHON")
    if configured:
        return Path(configured)
    return Path.home() / ".local" / "share" / "catpart-occ" / "bin" / "python"


def _default_validator_script(manifest_path: Path) -> Path | None:
    """Find ``scripts/triage/exact_step_validate.py`` walking up from the manifest.

    The same root derivation as :func:`_l3_repo_root`: the repository that
    holds the manifest, never the working directory. ``None`` means this
    checkout carries no validator (a manifest-only fixture repository).
    """
    start = Path(manifest_path).resolve().parent
    for candidate in (start, *start.parents):
        script = candidate / "scripts" / "triage" / "exact_step_validate.py"
        if script.is_file():
            return script
    return None


def _refusal_key(refusal: object) -> str:
    """A short, stable histogram key from a validator refusal string."""
    if not isinstance(refusal, str) or not refusal.strip():
        return "unknown"
    head = refusal.split(":", 1)[0].strip()
    return head or "unknown"


def _emit_exact_step_from_mesh(vertices, groups) -> ExactStepExport:
    """Fit analytic surfaces and render exact STEP from a live decoded mesh."""
    refined, fitted = refine_face_groups(vertices, groups)
    surfaces: dict[int, object] = {}
    for group in refined:
        surface = fitted.get((group.face_id, group.component_id))
        if surface is not None:
            surfaces[group.face_id] = surface
    return render_exact_solid_step(vertices, refined, surfaces)


def _exact_step_export(file_path: Path) -> tuple[ExactStepExport, list, list]:
    """Emit one exact STEP through the mesh -> fit -> render pipeline.

    The decoded mesh comes from the same G4 export seam as L2 (the face
    side channel included), the analytic surfaces from the face-group
    refiner, and the STEP text from the topology writer. A per-face
    surface map keyed by ``face_id`` is what the writer consumes; when a
    face id has several components the last fitted surface wins (the
    writer's own lookup is face-id based).
    """
    data = file_path.read_bytes()
    _summary, vertices, triangles, groups = export_mesh_with_faces(data)
    export = _emit_exact_step_from_mesh(vertices, groups)
    return export, vertices, triangles


def _run_exact_batch(
    items: list[dict] | None,
    scratch_dir: Path,
    occ_python: Path,
    validator_script: Path,
    refuse: Callable[[str], None],
    *,
    batch_path: Path | None = None,
    item_count: int | None = None,
) -> list[dict]:
    """One validator subprocess for every emitted part; never raises.

    Mirrors ``exact_step_validate.py::_run_batch``: a JSONL of
    ``{id, step, vertices, triangles}`` items in, one result JSONL out,
    with the OCCT worker spawned once by the validator itself. Any
    process-level failure is recorded through ``refuse`` and returns the
    results parsed so far (possibly none), so ``run_fitness`` never
    aborts on the exact-STEP side channel.
    """
    out_path = scratch_dir / "exact-out.jsonl"
    if batch_path is None:
        if not items:
            return []
        batch_path = scratch_dir / "exact-batch.jsonl"
        with batch_path.open("w", encoding="utf-8") as fh:
            for item in items:
                fh.write(json.dumps(item) + "\n")
    elif item_count == 0:
        return []
    command = [
        sys.executable,
        str(validator_script),
        "--batch-jsonl",
        str(batch_path),
        "--out-jsonl",
        str(out_path),
        "--occ-python",
        str(occ_python),
    ]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=EXACT_STEP_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        refuse("validator-timeout")
        return []
    except OSError as exc:
        refuse(f"validator-spawn:{type(exc).__name__}")
        return []
    if completed.returncode != 0:
        refuse(f"validator-exit:{completed.returncode}")
    if not out_path.is_file():
        refuse("validator-no-output")
        return []
    outcomes: list[dict] = []
    with out_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError:
                refuse("validator-malformed")
                continue
            if not isinstance(parsed, dict):
                refuse("validator-malformed")
                continue
            outcomes.append(parsed)
    return outcomes


def _aggregate_exact_step_outcomes(
    by_split: dict[str, dict[str, int]],
    owners: dict[int, str],
    outcomes: list[dict],
    refusals: dict[str, int],
    refuse: Callable[[str], None],
) -> dict:
    by_surface: dict[str, int] = {}
    by_provenance: dict[str, int] = {}
    solids = 0
    for outcome in outcomes:
        split = owners.get(outcome.get("id"))
        if split is None:
            refuse("validator-malformed")
            continue
        if not bool(outcome.get("ok")):
            refuse(_refusal_key(outcome.get("refusal")))
            continue
        n_solids = int(outcome.get("n_solids") or 0)
        by_split[split]["parts_exact"] += 1
        by_split[split]["solids"] += n_solids
        solids += n_solids
        for key, target in (
            ("by_surface", by_surface),
            ("by_provenance", by_provenance),
        ):
            for name, count in (outcome.get(key) or {}).items():
                target[str(name)] = target.get(str(name), 0) + int(count)

    return {
        "solids": solids,
        "parts": sum(block["parts"] for block in by_split.values()),
        "parts_eligible": sum(block["parts_eligible"] for block in by_split.values()),
        "parts_exact": sum(block["parts_exact"] for block in by_split.values()),
        "by_split": by_split,
        "by_surface": by_surface,
        "by_provenance": by_provenance,
        "refusals": refusals,
    }


def _exact_step_block(
    results: list[tuple[dict[str, str], str, str | None, dict | None, dict | None]],
    corpus_root: Path,
    *,
    occ_python: Path,
    validator_script: Path | None,
    include_exact_step: bool,
) -> dict | None:
    """The additive, non-gating ``exact_step`` report block (ticket cp-12).

    Returns ``None`` (no subprocess at all) when the measurement is
    disabled, the OCCT interpreter is absent, or the validator script is
    absent. Otherwise it emits exact STEP for every eligible part
    (``kind=part`` on disk, ``L2_PASS`` with a non-null mesh), batches all
    accepted texts through ONE validator subprocess, and aggregates the
    outcome. Nothing here feeds ``scalars``, ``accepted`` or
    ``no_regret``: exact-STEP coverage is measured, never gated.
    """
    if not include_exact_step:
        return None
    if validator_script is None or not validator_script.is_file():
        return None
    if occ_python is None or not occ_python.is_file():
        return None

    by_split = {
        split: {
            "parts": sum(
                1
                for row, *_rest in results
                if row["split"] == split and row["kind"] == L2_POPULATION_KIND
            ),
            "parts_eligible": 0,
            "parts_exact": 0,
            "solids": 0,
        }
        for split in SPLITS
    }
    refusals: dict[str, int] = {}

    def refuse(reason: str) -> None:
        refusals[reason] = refusals.get(reason, 0) + 1

    with tempfile.TemporaryDirectory(prefix="catpart-fitness-exact-") as scratch:
        scratch_dir = Path(scratch)
        items: list[dict] = []
        owners: dict[int, str] = {}
        for row, _classification, _error, _output, l2 in results:
            if row["kind"] != L2_POPULATION_KIND:
                continue
            if l2 is None or l2["status"] != L2_PASS or l2["mesh"] is None:
                continue
            file_path = corpus_root / row["local_path"]
            if not file_path.is_file():
                continue
            by_split[row["split"]]["parts_eligible"] += 1
            try:
                export, vertices, triangles = _exact_step_export(file_path)
            except Exception as exc:  # per-file boundary, never aborts the run
                refuse(f"emit-crash:{type(exc).__name__}")
                continue
            if export.refusal is not None:
                refuse(f"emit:{export.refusal}")
                continue
            item_id = len(items)
            step_path = scratch_dir / f"{item_id:06d}.stp"
            step_path.write_text(export.step_text, encoding="utf-8")
            owners[item_id] = row["split"]
            items.append(
                {
                    "id": item_id,
                    "step": str(step_path),
                    "vertices": vertices,
                    "triangles": triangles,
                }
            )
        outcomes = _run_exact_batch(
            items, scratch_dir, occ_python, validator_script, refuse
        )

    return _aggregate_exact_step_outcomes(by_split, owners, outcomes, refusals, refuse)


def _per_file_record(
    row: dict[str, str],
    classification: str,
    error: str | None,
    output: dict | None,
    l2: dict | None,
    roundtrip: dict,
) -> dict:
    # Schema-invalid output may be missing any field, so inspect-derived
    # values use .get() and report whatever the parser actually emitted.
    # container_names carries the names at container level: the parsed
    # container-name table records (schema v1 dropped the v0 whole-file
    # string scan), unique, in first-occurrence order.
    containers = None if output is None else output.get("containers")
    container_names: list[str] | None = None
    if containers is not None:
        container_names = []
        for record in containers:
            name = record.get("name") if isinstance(record, dict) else None
            if name is not None and name not in container_names:
                container_names.append(name)
    return {
        "sha256": row["sha256"],
        "path": row["path"],
        "split": row["split"],
        "classification": classification,
        "detected_version": None if output is None else output.get("detected_version"),
        "kind": None if output is None else output.get("kind"),
        "container_names": container_names,
        "l2": l2,
        "roundtrip": roundtrip,
        "error": error,
    }


def _tool_version() -> str:
    try:
        return metadata.version("cardis")
    except metadata.PackageNotFoundError:
        return "0+unknown"


def _run_id(instant: datetime) -> str:
    """UTC timestamp plus six hex characters — unique per run, sortable."""
    return instant.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]


def _timestamp(instant: datetime) -> str:
    return instant.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_artifact(artifact: dict, schema: dict, name: str) -> None:
    """Self-check an artifact against its committed schema before writing."""
    try:
        validate(artifact, schema)
    except (ValidationError, SchemaError) as exc:
        raise FitnessError(f"internal error: emitted {name} violates its schema: {exc}") from exc


def _write_report(path: Path, report: dict) -> None:
    """Write the report JSON: indented head, one compact line per file.

    Keeping every per-file record on its own line makes the committed
    reports greppable by digest and diffable between runs; the file as a
    whole is ordinary JSON and round-trips to the in-memory report.
    """
    files = report["files"]
    head = {key: value for key, value in report.items() if key != "files"}
    head_text = json.dumps(head, indent=2)
    assert head_text.endswith("}")
    if files:
        items = ",\n".join(
            "    " + json.dumps(record, separators=(",", ": ")) for record in files
        )
        body = head_text[:-1] + ',\n  "files": [\n' + items + "\n  ]\n}\n"
    else:
        body = head_text[:-1] + ',\n  "files": []\n}\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    # newline="\n" keeps the committed artifacts at LF endings on every platform.
    path.write_text(body, encoding="utf-8", newline="\n")


def _decode_part_buffer(
    file_path: Path, data, *, with_faces: bool
) -> tuple[dict, list | None, list | None, list | None]:
    """Decode one mapped part buffer into ``(summary, vertices, triangles, groups)``.

    ``file_path`` is accepted alongside the mapped buffer so callers and tests
    patching this production seam can inspect or key on the source path.
    An empty buffer raises the same :class:`ExportError` as
    :func:`build_export`, so both seams give the same L2 record.
    """
    if len(data) == 0:
        raise ExportError("missing-geometry-store", f"empty file (0 bytes): {file_path}")
    if with_faces:
        return export_mesh_with_faces(data)
    summary, vertices, triangles = _export_data(data)
    return summary, vertices, triangles, None


def run_fitness(
    manifest_path: Path,
    *,
    corpus_root: Path | None = None,
    fitness_dir: Path | None = None,
    now: Callable[[], datetime] | None = None,
    engine: str = "python",
    occ_python: Path | None = None,
    validator_script: Path | None = None,
    include_exact_step: bool = True,
) -> dict:
    """Run the fitness protocol over ``manifest_path`` and return the history row.

    Paths: the manifest lives in ``<repo>/manifests/``, so the repository
    root is the manifest's grandparent directory; ``corpus_root`` (where
    the manifest's ``local_path`` entries resolve against) defaults to
    it, and ``fitness_dir`` (holding ``history.jsonl`` and ``reports/``)
    defaults to ``<repo>/fitness``. ``corpus_root`` can point elsewhere
    for a corpus stored off-repository; the history stays in the repo.

    ``now`` injects the clock for tests; it defaults to
    :func:`datetime.now`. Returns the appended history row (also the
    console script's stdout JSON). Raises :class:`FitnessError` on every
    operator-facing failure; the run's acceptance verdict is data on the
    row, never a raised error.

    ``engine`` selects the classification seams (marathon W7's speed
    oracle, :mod:`catpart.fitness.speed`): ``python`` (the default) is
    the historical in-process behavior, byte-for-byte; ``rust`` and
    ``fast`` drive the port's shipped ``fidelity-cli`` binary for the
    L2 export (the measured ~22x phase) — or both phases for ``rust``
    — while every gate stays in this module: schema validation, the
    minimal invariants and the L2 sanity gate run on the engine's
    outputs exactly as on Python's, so the classification vocabulary
    and the report shape are identical across engines (pinned by
    ``tests/test_fitness_speed.py``'s same-manifest, both-engine
    equality). The speed oracle's incremental cache is a sweep-level
    artifact and is deliberately NOT consumed here: it stores the
    reduced per-file record, and this runner's report carries the full
    inspect document (``container_names`` and all) — a cache hit here
    would silently thin the committed report.

    ``occ_python``/``validator_script``/``include_exact_step`` control
    the additive, non-gating ``exact_step`` block of the report (ticket
    cp-12): the dedicated OCCT interpreter (default
    ``$CATPART_OCC_PYTHON`` or ``~/.local/share/catpart-occ/bin/python``),
    the independent validator script (default: found by walking up from
    the manifest), and the on/off switch. When either interpreter or
    script is absent the block is ``None`` and no subprocess runs; it
    never feeds the scalars, ``accepted`` or ``no_regret``.
    """
    manifest_path = Path(manifest_path)
    repo_root = manifest_path.resolve().parent.parent
    corpus_root = Path(corpus_root) if corpus_root is not None else repo_root
    fitness_dir = Path(fitness_dir) if fitness_dir is not None else repo_root / "fitness"
    clock = now if now is not None else datetime.now
    occ_python = Path(occ_python) if occ_python is not None else _default_occ_python()
    validator_script = (
        Path(validator_script)
        if validator_script is not None
        else _default_validator_script(manifest_path)
    )

    rows = _read_manifest(manifest_path)
    corpus_digest = _corpus_digest(manifest_path)
    # The speed-oracle engine seams (lazy: the module must stay importable
    # as a plain ``python -m`` target without importing the runner back).
    from catpart.fitness.speed import ENGINES, engine_seams

    if engine not in ENGINES:
        raise FitnessError(f"unknown engine {engine!r} (expected one of {', '.join(ENGINES)})")
    # Resolve the native seams for ``fast`` / ``rust`` (a missing port binary
    # is an operator-facing FitnessError with the build instruction).
    try:
        classify_file, measure_l2 = engine_seams(engine)
    except FileNotFoundError as exc:
        raise FitnessError(str(exc)) from exc

    results: list[tuple[dict[str, str], str, str | None, dict | None, dict | None]] = []
    # The round-trip records (#891) stay out of ``results``: what the
    # scalars are computed from never carries them.
    roundtrips: list[dict] = []

    exact_step_active = (
        include_exact_step
        and validator_script is not None
        and validator_script.is_file()
        and occ_python is not None
        and occ_python.is_file()
    )
    use_buffer_l1 = engine != "rust"
    use_in_memory_l2 = engine == "python"
    in_loop_exact_step = exact_step_active and use_in_memory_l2

    exact_by_split: dict[str, dict[str, int]] = {}
    exact_refusals: dict[str, int] = {}
    exact_owners: dict[int, str] = {}
    exact_item_count = 0

    def exact_refuse(reason: str) -> None:
        exact_refusals[reason] = exact_refusals.get(reason, 0) + 1

    def not_measured(row: dict[str, str], detail: str) -> None:
        """Record a row whose file this run cannot score (it stays in the denominator)."""
        l2 = None
        if row["kind"] == L2_POPULATION_KIND:
            l2 = _l2_unavailable(detail)
            l2["coverage"] = None
        results.append((row, CLASS_UNAVAILABLE, detail, None, l2))
        roundtrips.append(roundtrip_unavailable(detail))

    with contextlib.ExitStack() as stack:
        scratch_dir: Path | None = None
        if not use_in_memory_l2:
            # Native L2 engines write a scratch PLY whose coverage is read back
            # and discarded with the run-scoped temporary directory.
            scratch_dir = Path(
                stack.enter_context(tempfile.TemporaryDirectory(prefix="catpart-fitness-l2-"))
            )

        exact_scratch_dir: Path | None = None
        exact_batch_path: Path | None = None
        exact_batch_fh = None
        if in_loop_exact_step:
            exact_by_split = {
                split: {
                    "parts": sum(
                        1
                        for row in rows
                        if row["split"] == split and row["kind"] == L2_POPULATION_KIND
                    ),
                    "parts_eligible": 0,
                    "parts_exact": 0,
                    "solids": 0,
                }
                for split in SPLITS
            }
            exact_scratch_dir = Path(
                stack.enter_context(tempfile.TemporaryDirectory(prefix="catpart-fitness-exact-"))
            )
            exact_batch_path = exact_scratch_dir / "exact-batch.jsonl"
            exact_batch_fh = exact_batch_path.open("w", encoding="utf-8")

        try:
            for row in rows:
                file_path = corpus_root / row["local_path"]
                ply_path = (
                    scratch_dir / f"{row['sha256'][:16]}.ply"
                    if scratch_dir is not None
                    else None
                )
                if not file_path.is_file():
                    not_measured(row, f"missing on disk: {row['local_path']}")
                    continue

                with contextlib.ExitStack() as file_stack:
                    try:
                        data = file_stack.enter_context(_open_mapped(file_path))
                    except OSError as exc:
                        if use_buffer_l1:
                            classification, error, output = (
                                CLASS_CRASH,
                                f"{type(exc).__name__}: {exc}",
                                None,
                            )
                        else:
                            classification, error, output = classify_file(file_path)
                        if row["kind"] == L2_POPULATION_KIND:
                            if use_in_memory_l2:
                                l2 = _l2_failure("unreadable-file", str(exc))
                                l2["coverage"] = None
                            else:
                                assert ply_path is not None
                                l2 = measure_l2(file_path, ply_path)
                                l2["coverage"] = _l2_coverage(l2, ply_path)
                        else:
                            l2 = None
                        roundtrip = roundtrip_io_error(str(exc))
                    else:
                        # Other bytes under this row's digest are not the
                        # corpus: scoring them would measure something else.
                        if hashlib.sha256(data).hexdigest() != row["sha256"]:
                            not_measured(
                                row, f"sha256 differs from the manifest: {row['local_path']}"
                            )
                            continue
                        if use_buffer_l1:
                            classification, error, output = _classify_buffer(data)
                        else:
                            classification, error, output = classify_file(file_path)

                        vertices = triangles = groups = None
                        if row["kind"] == L2_POPULATION_KIND:
                            if use_in_memory_l2:
                                # Face tracking serves exact-STEP only: when it
                                # fails, L2 is decided by the plain decode and
                                # the error becomes an exact-STEP refusal.
                                face_error: str | None = None
                                try:
                                    decoded = None
                                    if in_loop_exact_step:
                                        try:
                                            decoded = _decode_part_buffer(
                                                file_path, data, with_faces=True
                                            )
                                        except Exception as exc:  # classification boundary
                                            face_error = type(exc).__name__
                                    if decoded is None:
                                        decoded = _decode_part_buffer(
                                            file_path, data, with_faces=False
                                        )
                                    summary, vertices, triangles, groups = decoded
                                    decoded = None
                                except ExportError as exc:
                                    l2 = _l2_failure(exc.error_class, exc.detail)
                                except Exception as exc:  # classification boundary
                                    l2 = _l2_failure(
                                        L2_EXPORT_CRASH, f"{type(exc).__name__}: {exc}"
                                    )
                                else:
                                    l2 = _score_export(summary)
                                if l2["mesh"] is not None and vertices is not None:
                                    l2["coverage"] = measure_quantized_mesh(vertices, triangles)
                                else:
                                    l2["coverage"] = None

                                if (
                                    in_loop_exact_step
                                    and l2["status"] == L2_PASS
                                    and l2["mesh"] is not None
                                ):
                                    exact_by_split[row["split"]]["parts_eligible"] += 1
                                    export = None
                                    if face_error is not None:
                                        exact_refuse(f"emit-crash:{face_error}")
                                    else:
                                        try:
                                            export = _emit_exact_step_from_mesh(vertices, groups)
                                        except Exception as exc:  # per-file boundary
                                            exact_refuse(f"emit-crash:{type(exc).__name__}")
                                    if export is not None:
                                        if export.refusal is not None:
                                            exact_refuse(f"emit:{export.refusal}")
                                        else:
                                            item_id = exact_item_count
                                            exact_item_count += 1
                                            assert exact_scratch_dir is not None
                                            assert exact_batch_fh is not None
                                            step_path = exact_scratch_dir / f"{item_id:06d}.stp"
                                            step_path.write_text(
                                                export.step_text, encoding="utf-8"
                                            )
                                            exact_owners[item_id] = row["split"]
                                            exact_batch_fh.write(
                                                json.dumps(
                                                    {
                                                        "id": item_id,
                                                        "step": str(step_path),
                                                        "vertices": vertices,
                                                        "triangles": triangles,
                                                    }
                                                )
                                                + "\n"
                                            )
                                # Release decoded mesh and face groups before the next part.
                                vertices = triangles = groups = None
                            else:
                                assert ply_path is not None
                                l2 = measure_l2(file_path, ply_path)
                                l2["coverage"] = _l2_coverage(l2, ply_path)
                        else:
                            l2 = None

                        roundtrip = measure_roundtrip_buffer(data)

                results.append((row, classification, error, output, l2))
                roundtrips.append(roundtrip)
        finally:
            if exact_batch_fh is not None:
                exact_batch_fh.close()

        splits, totals, level_scores = _aggregate(results)

        l3_root = _l3_repo_root(manifest_path)
        l3_score = _l3_scalar(l3_root) if l3_root is not None else None
        # The adjusted scalar is reported only: it never enters level_scores,
        # so it cannot move accepted or no_regret (#801).
        adjusted = _adjusted_scalars(results, _documented_negative_shas(l3_root))

        # The exact-STEP block is an additive measurement: it is computed
        # after every gate scalar and never read by the no-regret rule.
        if in_loop_exact_step:
            assert exact_scratch_dir is not None and exact_batch_path is not None
            outcomes = _run_exact_batch(
                None,
                exact_scratch_dir,
                occ_python,
                validator_script,
                exact_refuse,
                batch_path=exact_batch_path,
                item_count=exact_item_count,
            )
            exact_step = _aggregate_exact_step_outcomes(
                exact_by_split, exact_owners, outcomes, exact_refusals, exact_refuse
            )
        elif exact_step_active:
            exact_step = _exact_step_block(
                results,
                corpus_root,
                occ_python=occ_python,
                validator_script=validator_script,
                include_exact_step=include_exact_step,
            )
        else:
            exact_step = None

    # Reported, never gated (#891): the gate reads level_scores and l3_score.
    for split in SPLITS:
        splits[split]["roundtrip"] = roundtrip_split_block(
            [record for (row, *_), record in zip(results, roundtrips) if row["split"] == split]
        )

    baseline = load_last_accepted_row(fitness_dir / "history.jsonl")
    # A run with no comparable baseline becomes the new one without a
    # comparison, so it must have measured every manifest file: a lower
    # rate from absent or different files would hide later regressions.
    unmeasured = any(splits[split]["unavailable"] for split in SPLITS)
    if unmeasured and (baseline is None or baseline["corpus_digest"] != corpus_digest):
        accepted = False
        baseline_run_id = None if baseline is None else baseline["run_id"]
        no_regret = NoRegret(False, None, None, REASON_REJECTED_UNMEASURED)
    elif baseline is None:
        accepted = True
        baseline_run_id = None
        no_regret = NoRegret(True, None, None, REASON_BASELINE_FIRST)
    elif baseline["corpus_digest"] != corpus_digest:
        accepted = True
        baseline_run_id = baseline["run_id"]
        no_regret = NoRegret(True, None, None, REASON_BASELINE_CORPUS_CHANGED)
    else:
        baseline_scores = level_scores_from_json(baseline["scalars"], "baseline row scalars")
        if baseline_scores.get("L2") is None and level_scores.get("L2") is not None:
            # The first L2-bearing run against a pre-G5 baseline has no L2
            # baseline: L2 is ungated, but L1 IS comparable (same corpus
            # digest, same scalar) and stays protected — an L1 regression
            # must not ride the L2 baseline transition into the append-only
            # accepted history. This is NOT the corpus-change precedent:
            # there the digest itself differs and no level is comparable.
            # Flat L1 + the first L2 scalar is the expected transition and
            # is accepted (review of #33, 2026-11-10). L3 is not evaluated
            # here either: the baseline predates both later scalars, so the
            # whole comparison is the L1 transition (ticket #58).
            l1_base, l1_cur = baseline_scores["L1"], level_scores["L1"]
            if l1_base is None or l1_cur is None:  # defensive; L1 always exists
                raise FitnessError("cannot evaluate the no-regret rule: L1 scalar missing")
            dev_fell = l1_cur.dev.fraction() < l1_base.dev.fraction()
            ho_fell = l1_cur.held_out.fraction() < l1_base.held_out.fraction()
            accepted = not dev_fell and not ho_fell
            if dev_fell and ho_fell:
                reason = REASON_REJECTED_BOTH
            elif ho_fell:
                reason = REASON_REJECTED_HELD_OUT
            elif dev_fell:
                reason = REASON_REJECTED_L1_DEV
            else:
                reason = REASON_BASELINE_NO_L2
            baseline_run_id = baseline["run_id"]
            no_regret = NoRegret(
                accepted=accepted,
                dev_rose=l1_cur.dev.fraction() > l1_base.dev.fraction(),
                held_out_fell=ho_fell,
                reason=reason,
                # l2_* stay None: L2 was not comparable.
            )
        else:
            try:
                verdict = evaluate_no_regret(
                    baseline_scores,
                    level_scores,
                    baseline_l3=coverage_from_scalars(
                        baseline["scalars"], "baseline row scalars"
                    ),
                    current_l3=l3_score,
                )
            except ValueError as exc:
                raise FitnessError(f"cannot evaluate the no-regret rule: {exc}") from exc
            accepted = verdict.accepted
            baseline_run_id = baseline["run_id"]
            no_regret = verdict

    instant = clock()
    scalars_json = level_scores_to_json(level_scores, l3_score)
    report = {
        "schema_version": 0,
        "inspect_schema_version": INSPECT_SCHEMA_VERSION,
        "run_id": _run_id(instant),
        "timestamp": _timestamp(instant),
        "tool_version": _tool_version(),
        "manifest_path": str(manifest_path),
        "corpus_digest": corpus_digest,
        "splits": splits,
        "totals": totals,
        "scalars": scalars_json,
        "adjusted": adjusted,
        "accepted": accepted,
        "baseline_run_id": baseline_run_id,
        "no_regret": no_regret.to_json(),
        "exact_step": exact_step,
        "files": [
            _per_file_record(*result, roundtrip)
            for result, roundtrip in zip(results, roundtrips)
        ],
    }
    history_row = {
        "schema_version": 0,
        "inspect_schema_version": INSPECT_SCHEMA_VERSION,
        "run_id": report["run_id"],
        "timestamp": report["timestamp"],
        "tool_version": report["tool_version"],
        "corpus_digest": corpus_digest,
        "accepted": accepted,
        "baseline_run_id": baseline_run_id,
        "no_regret": no_regret.to_json(),
        "scalars": scalars_json,
        "adjusted": adjusted,
        "report": f"reports/{report['run_id']}.json",
    }

    _validate_artifact(report, REPORT_SCHEMA, "fitness-report-v0 report")
    _validate_artifact(history_row, ROW_SCHEMA, "history row")
    try:
        _write_report(fitness_dir / "reports" / f"{report['run_id']}.json", report)
        append_row(fitness_dir / "history.jsonl", history_row)
    except OSError as exc:
        raise FitnessError(f"cannot write fitness artifacts: {exc}") from exc
    return history_row
