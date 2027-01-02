#!/usr/bin/env python3
"""Preflight and launch a dyn-125 full-Dev corpus run or continuation.

This wrapper is the supported entry point for long dyn-125 jobs. It acquires
the corpus lock, validates the Dev-only manifest population and any resume
JSONL, proves the authoritative validator and tuple emitter are available,
runs the runner/checker selftests, records preflight provenance, then launches
the runner with the fixed metric settings. It never opens CATPart payloads.

``--source-hashes`` prints the current sha256 of every file pinned in
``EXPECTED_SOURCE_HASHES``; after an intended metric-source change, run it and
update the pins per #837, recording why.
"""

from __future__ import annotations

import argparse
import csv
import fcntl
import hashlib
import inspect
import json
import math
import os
import re
import resource
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, get_origin, get_type_hints

ROOT = Path(__file__).resolve().parents[2]
TRIAGE = ROOT / "scripts" / "triage"
RUNNER = TRIAGE / "exact_step_corpus_run.py"
CHECKER = TRIAGE / "check_exact_step_dyn125_csvs.py"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
DEFAULT_RUN_DIR = Path.home() / ".local/state/catpart-parser/coding-plan/runs/dyn-125-current-rule1-dev-r2"
DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
DEFAULT_OCC_PYTHON = Path.home() / ".local/share/catpart-occ/bin/python"
DEFAULT_LOCK = Path("/tmp/catpart-corpus-run.lock")
EXPECTED_MANIFEST_SHA256 = "dc75f8fe9156dd69b26f2a44ff642c396c7c484d4049a831b88cf6b91d11b164"
# Re-pinned for PR #1416 (per #837): exact_step_validate.py adds BVH indexing
# (adaptive threshold + clipped/volume-gated B-spline sub-boxes, O(1) probe
# lower_bound, analytic-first tie-breaking, no slow B-spline untrimmed accel),
# cone/B-spline lower bounds, regex Rule 1 parsing, and distinct worker_timeout/
# worker_crash reporting (ADR-0006 tolerances and Rules 1-3 unchanged);
# exact_step_corpus_run.py adds --validator-timeout-s and timeout/crash cause split.
# Re-pinned for owner decision D2 (2026-12-26): Rule 3 compares the STEP volume
# with the closed shells of the mesh only; loose open sheets are counted in the
# row (open_sheets_omitted) and every vertex is still measured. Rules, tolerances
# and the emitter are unchanged.
# Re-pinned for #846 (2026-12-31): the emitter gets a last try, after the
# stored-solid roads, that joins the faces of one stored cylinder. Rules and
# tolerances are unchanged.
# Re-pinned for #1436 (2026-12-31): after every road of main the emitter tries an
# adaptive re-split, with stored curves offered to stalled edges. Rules and
# tolerances are unchanged.
# Re-pinned for D1 (2026-12-26): the vertex distance skips vertices already within
# the running maximum (docs/evidence/2027-01-01-vertex-upper-bound.md).
# Re-pinned for dyn-959 (2027-01-01): in the vertex distance, lower bounds up to
# the running maximum tie, so the cheap face is tried first. Same facts
# (docs/evidence/2027-01-01-dyn-959-rule3-face-order.md).
# Re-pinned for PR #1374 (ADR-0006 validator hardening & per-solid cap metadata,
# merged with main / PR #1421 emitter retry cache & PR #1416 BVH/timeout split):
# - exact_types.py: add MAX_CHORD_VOLUME_TOL_REL = 0.25 and reject chord_vol_tol_rel >= 1.0 / non-finite.
# - exact_step_validate.py & exact_step_corpus_run.py: fail Rule 2 on BRepCheck_UnorientableShape and
#   enforce fail-closed Rule 3 ceiling MAX_CHORD_VOLUME_TOL_REL = 0.25 (plus PR #1421 fallback runner
#   and PR #1416 BVH indexing, cone/B-spline lower bounds, regex Rule 1 parsing, and timeout/crash split).
# - exact_step_emitter.py: emit per-solid shell_closure_planar_cap_solids metadata (plus PR #1421 retry cache).
# Re-pinned for wave claude-an: wave/split-1379 (#837 refusal codes and seam
# bridging side attempt) merged with wave/gates-1374 in the emitter.
# Re-pinned for the emitter speed wave (2027-01-01): the tries of a part share
# what the store circles gave each face, with the same STEP text and metadata.
# Re-pinned for step-timeouts (2027-01-01): a corner, a trim edge or a perpendicular
# foot of any near face now bounds a vertex from above; one solid is integrated once.
# Rules and tolerances are unchanged (docs/evidence/2027-01-01-step-timeouts.md).
# Re-pinned for b4367e2d05b1 (2027-01-01): a stored-surface run that needed a
# balanced tangent corner also runs patches first. Rules and tolerances are
# unchanged.
# Re-pinned for 65329ee154d0 (2027-01-01): the emitter takes curve-entry loops
# whole or not at all. Rules and tolerances are unchanged.
# Re-pinned for dyn-975 (2027-01-01): the stored-solid fallback has a last road,
# the mesh road with patch border lines. The first attempt is unchanged, and so
# are the rules and tolerances.
# Re-pinned for dyn-1001 (2027-01-02, #1895): an edge that left its stored patch is
# built again on the patch, and the runner tries the stored solid of such a part.
# The stored solid counts only when it passes the same Rules 1-3; rules and
# tolerances are unchanged.
# Re-pinned for dyn-1010 (2027-01-02, #1853): the runner also tries the stored solid of
# a part whose mesh solid has edges that touch or cross.  It counts only when it passes
# the same Rules 1-3 and has no more of them; rules and tolerances are unchanged.
EXPECTED_SOURCE_HASHES = {
    "scripts/triage/exact_step_corpus_run.py": "178ad3719926b7aa0998891d48eeea2977708b59bd130c0a2c4d957723c4d391",
    "scripts/triage/exact_step_emitter.py": "88d339ea93a25bf832c04b72fb826238ab20717bee47a7f1458a3991e084bd8b",
    "scripts/triage/exact_step_validate.py": "34e1cded51d85472d1ff7b9e824eca4e0403603dd459a051223d03335242b316",
    "src/catpart/brep/exact_types.py": "58ebbbe62c0880cad4fc906f2de181c354742482267929180e3576ce2bfcbf4c",
}
EXPECTED_PARTS = 1381
EXPECTED_EMITTER = "exact_step_emitter:emit_exact_step"
EXPECTED_OCC_VERSION = "8.0.1.1"


class PreflightError(RuntimeError):
    """A required preflight invariant failed."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_dev_manifest(path: Path = MANIFEST) -> list[dict[str, str]]:
    expected_hash = sha256_file(path)
    if expected_hash != EXPECTED_MANIFEST_SHA256:
        raise PreflightError(
            f"manifest SHA-256 drift: {expected_hash}; expected {EXPECTED_MANIFEST_SHA256}"
        )
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"sha256", "kind", "split", "local_path", "size_bytes"}
        if not required.issubset(reader.fieldnames or ()):
            raise PreflightError("manifest is missing required selector columns")
        selected = [
            row for row in reader if row["split"] == "dev" and row["kind"] == "part"
        ]
    ids = [row["sha256"] for row in selected]
    paths = [row["local_path"] for row in selected]
    if len(selected) != EXPECTED_PARTS or len(set(ids)) != EXPECTED_PARTS:
        raise PreflightError(
            f"manifest Dev/part population must be {EXPECTED_PARTS} unique rows"
        )
    if len(set(paths)) != EXPECTED_PARTS:
        raise PreflightError("manifest Dev/part local_path values are not unique")
    for row in selected:
        rel = Path(row["local_path"])
        lowered = row["local_path"].lower()
        if rel.is_absolute() or ".." in rel.parts or not lowered.startswith("corpus/"):
            raise PreflightError(f"unsafe Dev/part manifest path: {row['local_path']!r}")
        if "heldout" in lowered or "held-out" in lowered or ".catproduct" in lowered:
            raise PreflightError(f"out-of-scope manifest path: {row['local_path']!r}")
    return selected


def verify_payloads(corpus_root: Path, manifest_rows: list[dict[str, str]]) -> None:
    """Verify every selected Dev payload by size and SHA-256 before resume."""
    root = corpus_root.resolve()
    for index, row in enumerate(manifest_rows, 1):
        relative = Path(row["local_path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise PreflightError(f"unsafe Dev payload path: {row['local_path']}")
        path = (root / relative).resolve()
        try:
            path.relative_to(root)
        except ValueError as exc:
            raise PreflightError(f"Dev payload escapes corpus root: {row['local_path']}") from exc
        if not path.is_file():
            raise PreflightError(f"missing Dev payload {index}/{EXPECTED_PARTS}: {row['local_path']}")
        if path.stat().st_size != int(row["size_bytes"]):
            raise PreflightError(f"Dev payload size differs from manifest: {row['local_path']}")
        if sha256_file(path) != row["sha256"]:
            raise PreflightError(f"Dev payload sha256 differs from manifest: {row['local_path']}")


def _finite_positive(value: Any) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return number > 0 and number < float("inf")


def validate_resume_jsonl(path: Path, manifest_rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    if not path.is_file():
        raise PreflightError(f"continuation JSONL does not exist: {path}")
    data = path.read_bytes()
    if data and not data.endswith(b"\n"):
        raise PreflightError("resume JSONL has a partial final line")
    records: list[dict[str, Any]] = []
    expected_by_id = {row["sha256"]: row for row in manifest_rows}
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, 1):
            if not line.strip():
                raise PreflightError(f"resume JSONL has a blank line at {line_no}")
            try:
                row = json.loads(
                    line,
                    parse_constant=lambda token: (_ for _ in ()).throw(
                        ValueError(f"non-finite JSON number {token}")
                    ),
                )
            except (json.JSONDecodeError, ValueError) as exc:
                raise PreflightError(f"resume JSONL line {line_no} is invalid JSON: {exc}") from exc
            if not isinstance(row, dict):
                raise PreflightError(f"resume JSONL line {line_no} is not an object")
            if line_no > EXPECTED_PARTS:
                raise PreflightError(f"resume JSONL has more than {EXPECTED_PARTS} rows")
            if "volume_tol_rel" not in row:
                raise PreflightError(f"resume JSONL line {line_no} lacks Rule 3 tolerance field")
            part_id = row.get("part_id")
            if part_id != manifest_rows[line_no - 1]["sha256"]:
                raise PreflightError(
                    f"resume JSONL line {line_no} is not the next Dev/part manifest row"
                )
            manifest_row = expected_by_id[part_id]
            if row.get("split") != "dev" or row.get("rel_path") != manifest_row["local_path"]:
                raise PreflightError(f"resume JSONL line {line_no} split/path differs from manifest")
            if row.get("status") not in {"exact_ok", "emitter_refused", "validation_failed", "error"}:
                raise PreflightError(f"resume JSONL line {line_no} has an unknown status")
            r1, r2, r3 = row.get("rule1_ok"), row.get("rule2_ok"), row.get("rule3_ok")
            tol = row.get("volume_tol_rel")
            if r1 is True and r3 in (True, False) and not _finite_positive(tol):
                raise PreflightError(f"resume JSONL line {line_no} reached Rule 3 without a tolerance")
            if r1 is False and tol is not None:
                raise PreflightError(f"resume JSONL line {line_no} records a tolerance before Rule 1 passed")
            if row["status"] == "exact_ok":
                if (r1, r2, r3) != (True, True, True) or row.get("refusal") is not None:
                    raise PreflightError(f"resume JSONL line {line_no} has inconsistent exact_ok flags")
                relerr = row.get("rel_volume_err")
                distance = row.get("max_vertex_dist_mm")
                if not _finite_positive(row.get("mesh_volume_mm3")) or not _finite_positive(row.get("volume_mm3")):
                    raise PreflightError(f"resume JSONL line {line_no} exact_ok lacks positive volumes")
                if (
                    relerr is None
                    or not math.isfinite(float(relerr))
                    or float(relerr) < 0
                    or float(relerr) > float(tol) + 1e-12
                ):
                    raise PreflightError(f"resume JSONL line {line_no} exact_ok exceeds its volume tolerance")
                if (
                    distance is None
                    or not math.isfinite(float(distance))
                    or float(distance) < 0
                    or float(distance) > 1e-3
                ):
                    raise PreflightError(f"resume JSONL line {line_no} exact_ok exceeds the distance gate")
            for field in ("emit_ms", "validate_ms", "rss_mb"):
                value = row.get(field)
                if value is not None:
                    try:
                        number = float(value)
                    except (TypeError, ValueError) as exc:
                        raise PreflightError(
                            f"resume JSONL line {line_no} has invalid {field}"
                        ) from exc
                    if not math.isfinite(number) or number < 0:
                        raise PreflightError(f"resume JSONL line {line_no} has invalid {field}")
            records.append(row)
    if len(records) > EXPECTED_PARTS:
        raise PreflightError(f"resume JSONL has {len(records)} rows, above the manifest population")
    return records


def validate_progress_log(path: Path, rows: list[dict[str, Any]]) -> None:
    """Require every JSONL row to have a matching logged ID/status in order."""
    if not path.is_file():
        raise PreflightError(f"continuation progress log is missing: {path}")
    pattern = re.compile(
        r"^\[(\d+)/(\d+)\] batch (\d+) ([0-9a-f]{12}) "
        r"(exact_ok|emitter_refused|validation_failed|error)(?:\s|$)"
    )
    progress: list[tuple[str, str]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            match = pattern.match(line.rstrip("\n"))
            if match:
                progress.append((match.group(4), match.group(5)))
    expected = [(row["part_id"][:12], row["status"]) for row in rows]
    if progress != expected:
        mismatch = next(
            (index for index, pair in enumerate(zip(progress, expected), 1) if pair[0] != pair[1]),
            min(len(progress), len(expected)) + 1,
        )
        raise PreflightError(
            f"progress log does not map 1:1 to resume JSONL at row {mismatch} "
            f"(log={len(progress)}, JSONL={len(expected)})"
        )


def runtime_checks(occ_python: Path) -> tuple[dict[str, str], list[str]]:
    sys.path.insert(0, str(TRIAGE))
    import exact_step_corpus_run as runner
    import exact_step_emitter

    validator, delegated = runner._resolve_validate_mode(runner._UNSET)
    if not delegated or validator is None:
        raise PreflightError("authoritative delegated validator is unavailable; refusing fallback")
    if Path(validator.__file__).resolve() != (TRIAGE / "exact_step_validate.py").resolve():
        raise PreflightError("validator resolved outside the checked-in authoritative module")
    if not callable(getattr(validator, "validate_exact_step", None)):
        raise PreflightError("authoritative validator lacks validate_exact_step")
    emitter = runner._resolve_emitter(EXPECTED_EMITTER)
    if emitter is not exact_step_emitter.emit_exact_step:
        raise PreflightError("emitter resolution differs from the registered tuple emitter")
    annotation = inspect.signature(emitter).return_annotation
    try:
        annotation = get_type_hints(emitter).get("return", annotation)
    except (NameError, TypeError):
        pass
    if get_origin(annotation) is not tuple and not str(annotation).startswith("tuple["):
        raise PreflightError("the selected emitter return annotation does not declare a tuple")
    if not occ_python.is_file():
        raise PreflightError(f"OCCT Python interpreter is missing: {occ_python}")
    probe = subprocess.run(
        [
            str(occ_python),
            "-c",
            "import OCP; print(OCP.__version__)",
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if probe.returncode != 0 or EXPECTED_OCC_VERSION not in probe.stdout:
        raise PreflightError(
            f"OCCT interpreter probe failed or changed: {probe.stdout.strip()} {probe.stderr.strip()}"
        )
    hashes = {name: sha256_file(ROOT / name) for name in EXPECTED_SOURCE_HASHES}
    drift = [name for name, expected in EXPECTED_SOURCE_HASHES.items() if hashes[name] != expected]
    if drift:
        raise PreflightError(f"metric source changed: re-pin per #837 and record why: {drift}")
    return hashes, [
        f"validator=delegated:{validator.__name__}",
        f"emitter={EXPECTED_EMITTER} (tuple return annotation)",
        f"ocp={probe.stdout.strip()}",
    ]


def run_light_selftests() -> None:
    for command in (
        [sys.executable, str(RUNNER), "--selftest"],
        [sys.executable, str(CHECKER), "--selftest"],
    ):
        result = subprocess.run(command, cwd=ROOT, check=False, capture_output=True, text=True, timeout=120)
        if result.returncode != 0:
            raise PreflightError(
                f"light selftest failed ({Path(command[1]).name}): {result.stdout}{result.stderr}"
            )


def _command(args: argparse.Namespace) -> list[str]:
    cmd = [
        sys.executable,
        str(RUNNER),
        "--split",
        "dev",
        "--manifest",
        str(args.manifest),
        "--corpus-root",
        str(args.corpus_root),
        "--batch-size",
        "25",
        "--part-timeout-s",
        "300",
        "--out-jsonl",
        str(args.out_jsonl),
        "--taxonomy-csv",
        str(args.run_dir / "dev-taxonomy-raw.csv"),
        "--summary-json",
        str(args.run_dir / "dev-summary.json"),
        "--emitter",
        EXPECTED_EMITTER,
        "--occ-python",
        str(args.occ_python),
    ]
    if args.mode == "continue":
        cmd.append("--resume")
    return cmd


def _limit_address_space() -> None:
    cap = 8 * 1024 * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (cap, cap))


def _record(args: argparse.Namespace, records: list[dict[str, Any]], source_hashes: dict[str, str], checks: list[str], cmd: list[str]) -> None:
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()
    record = {
        "preflight_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": args.mode,
        "status": "passed",
        "head": head,
        "manifest_sha256": sha256_file(args.manifest),
        "jsonl_sha256_before": sha256_file(args.out_jsonl) if args.out_jsonl.exists() else None,
        "rows_before": len(records),
        "resume_mode": "continued_instrumented" if records else "fresh_instrumented",
        "rule3_tolerance_reconstructable": "yes: persisted per row",
        "rule3_tolerance_source": "validator-applied effective tolerance in runner JSONL",
        "step_retained_per_part": "no: STEP temp files are deleted by runner",
        "source_hashes": source_hashes,
        "checks": checks,
        "argv": cmd,
    }
    path = args.run_dir / "preflight-invocations.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("fresh", "continue"))
    parser.add_argument(
        "--source-hashes",
        action="store_true",
        help="print the sha256 of each pinned metric source and exit (for re-pinning, #837)",
    )
    parser.add_argument("--run-dir", type=Path, default=DEFAULT_RUN_DIR)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument("--occ-python", type=Path, default=DEFAULT_OCC_PYTHON)
    parser.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    parser.add_argument("--check-only", action="store_true", help="run gates and record them without launching")
    return parser.parse_args(argv)


def _validate_output_mode(args: argparse.Namespace) -> None:
    if args.mode == "continue":
        if not args.out_jsonl.is_file():
            raise PreflightError("continue mode requires the existing run JSONL")
        return
    existing = [
        name
        for name in (
            "dev-parts.jsonl",
            "dev-taxonomy-raw.csv",
            "dev-summary.json",
            "run.log",
            "preflight-invocations.jsonl",
        )
        if (args.run_dir / name).exists()
    ]
    if existing:
        raise PreflightError(
            f"fresh mode requires a clean run directory; existing artifacts: {existing}"
        )


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.source_hashes:
        for name in EXPECTED_SOURCE_HASHES:
            print(f"{name}  {sha256_file(ROOT / name)}")
        return 0
    if args.mode is None:
        print(
            "run_exact_step_dyn125_dev: --mode is required unless --source-hashes is given",
            file=sys.stderr,
        )
        return 2
    args.run_dir = args.run_dir.expanduser().resolve()
    args.out_jsonl = args.run_dir / "dev-parts.jsonl"
    args.manifest = args.manifest.expanduser().resolve()
    args.corpus_root = args.corpus_root.expanduser().resolve()
    # Keep the venv path itself: resolving its python symlink points at the
    # base interpreter and drops the venv's site-packages (including OCP).
    args.occ_python = Path(os.path.abspath(args.occ_python.expanduser()))
    if not args.corpus_root.is_dir():
        raise PreflightError(f"corpus root does not exist: {args.corpus_root}")
    _validate_output_mode(args)

    args.lock.parent.mkdir(parents=True, exist_ok=True)
    with args.lock.open("a+") as lock_handle:
        try:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise PreflightError(f"corpus lock is held: {args.lock}") from exc
        manifest_rows = read_dev_manifest(args.manifest)
        verify_payloads(args.corpus_root, manifest_rows)
        records = (
            validate_resume_jsonl(args.out_jsonl, manifest_rows)
            if args.mode == "continue"
            else []
        )
        if args.mode == "continue":
            validate_progress_log(args.run_dir / "run.log", records)
        source_hashes, checks = runtime_checks(args.occ_python)
        run_light_selftests()
        checks.extend(("runner --selftest=passed", "dyn125 checker --selftest=passed"))
        if args.mode == "continue":
            checks.append("resume JSONL and progress log map 1:1 in manifest order")
        cmd = _command(args)
        _record(args, records, source_hashes, checks, cmd)
        print(
            f"dyn-125 preflight passed: mode={args.mode}, existing_rows={len(records)}, "
            f"manifest_dev_parts={len(manifest_rows)}, validator=delegated, emitter=tuple, "
            f"OCP={EXPECTED_OCC_VERSION}",
            flush=True,
        )
        if args.check_only:
            return 0
        env = os.environ.copy()
        env["CARGO_BUILD_JOBS"] = "2"
        existing_pythonpath = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = str(TRIAGE) + (os.pathsep + existing_pythonpath if existing_pythonpath else "")
        with (args.run_dir / "run.log").open("a", encoding="utf-8") as log:
            log.write(f"dyn-125 preflight passed; launching {args.mode} at {datetime.now(timezone.utc).isoformat()}\n")
            log.flush()
            child = subprocess.Popen(
                cmd,
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                preexec_fn=_limit_address_space,
            )
            assert child.stdout is not None
            for line in child.stdout:
                sys.stdout.write(line)
                sys.stdout.flush()
                log.write(line)
                log.flush()
            return child.wait()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except PreflightError as exc:
        print(f"dyn-125 preflight refused: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
