"""Console-script entry points for CARDIS (``cardis-*``, with the
``catpart-*`` names kept as aliases).

The two seams of Spec A (#8): ``catpart-inspect`` emits
schema-versioned JSON; ``catpart-fitness`` (ticket #14) runs the
fitness protocol of ADR-0001 over the corpus manifest — classify every
file through :func:`build_inspect_report`, write the full report, and
append exactly one row (accepted or rejected) to the committed
append-only ``fitness/history.jsonl``.

catpart-inspect output is schema v1 (ticket #23): the v0 metadata
(magic, header dword8, file size, detected CNEXTINFOS version — tickets
#11/#13) plus the remaining header dwords, the part/product kind, the
parsed container-name table records (docs/evidence/2026-11-07-
container-table-and-trailer.md) and the trailer. v0 replaced its
whole-file container-name string scan with the record parse and dropped
the ``container_names`` field; that breaking change is why the schema
version moved to v1. Ticket #25 adds ``document_name`` additively (the
CATIA identity block's save-time document name, docs/evidence/
2026-11-08-units-names-probe.md; the probe's unit-system side is a
documented negative, so no units field exists). File-level failures
(missing file, unreadable, smaller than the 32-byte header) print a
``catpart-inspect: error: ...`` line to stderr and exit 1; usage errors
exit 2 via argparse convention.
catpart-fitness follows the same convention: exit 0 for a completed run
(the acceptance verdict is data on the history row, not a process
status), 1 on runtime failures, 2 on usage errors.
catpart-export (ticket #32, the Phase 4 vertical build slice) writes a
binary little-endian PLY of the CATStdCont nested store's decoded
geometry (G1/G2/G3 model, :mod:`catpart.geometry`) and emits a
schema-versioned JSON summary (``export-summary-v1``) to stdout. Every
failure exits 1 with one machine-readable JSON line on stderr —
``{"error_class": ..., "detail": ...}`` — whose classes follow the
fitness classification convention (kebab-case classes, evidence-citing
detail): ``missing-geometry-store``, ``undecoded-variant``,
``malformed-store-header`` / ``malformed-pool-group`` /
``malformed-pool-vertex``, ``no-evaluable-surface`` (the exact-surface
fallback: ``a5 03 34`` frames present but no surface tessellates),
``untriangulable-grid`` (the structured-point-grid fallback: ``>=3x3``
grid candidates present but none triangulates — retained in the
vocabulary; since 2026-11-19 a part that carries decoded points renders
them instead, see ``docs/evidence/2026-11-19-no-surface-fallback.md``),
plus
``unreadable-file`` / ``io-error`` for path-level failures; usage errors
exit 2.
catpart-rewrite (N-520, #889) is the round-trip writer v0
(:mod:`catpart.rewrite`): it re-serialises the parsed header, container
table and trailer, carries every other byte as an opaque span tagged with
its ``docs/format/`` page, prints a ``rewrite-summary`` JSON (schema 0) to
stdout and exits 0 when the output is byte-identical to the input. Failures
exit 1 with one ``{"error_class", "structure", "detail"}`` JSON line on
stderr (``uncovered-bytes`` writes nothing; ``round-trip-mismatch`` keeps
the written output for inspection); usage errors exit 2.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import mmap
import sys
from pathlib import Path

from catpart.containers import KIND_NOT_A_CATPART, detect_kind, parse_container_table
from catpart.geometry import ExportError, build_export
from catpart.header import HEADER_SIZE, NotACatiaContainerError, parse_header
from catpart.identity import parse_document_name
from catpart.trailer import parse_trailer
from catpart.version import detect_version
from catpart._prog import prog_name

SCHEMA_VERSION = 1
_CAD_EXTENSIONS = frozenset({".catpart", ".catproduct"})


def _positive_int(value: str) -> int:
    """Argparse type validator for positive integers (>= 1)."""
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"invalid positive integer value: {value!r}"
        ) from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError(f"must be a positive integer, got {parsed}")
    return parsed


def _discover_export_tasks(
    paths: list[Path],
    *,
    recursive: bool,
    out_dir: Path | None,
) -> list[tuple[Path, Path]]:
    """Expand file/directory inputs into ``(input_path, output_path)`` pairs.

    Directory inputs are expanded case-insensitively for ``.CATPart`` and
    ``.CATProduct`` files in sorted order (descending into subdirectories
    only when ``recursive`` is True). Raises :class:`ExportError` if no
    matching CAD files are discovered or if two inputs resolve to the same
    output PLY path.
    """
    if out_dir is not None and out_dir.exists() and not out_dir.is_dir():
        raise ExportError(
            "io-error",
            f"--out-dir path exists and is not a directory: {out_dir}",
        )

    tasks: list[tuple[Path, Path]] = []
    for raw_path in paths:
        if raw_path.is_dir():
            candidates = raw_path.rglob("*") if recursive else raw_path.iterdir()
            discovered = sorted(
                (
                    p
                    for p in candidates
                    if p.is_file() and p.suffix.lower() in _CAD_EXTENSIONS
                ),
                key=lambda p: p.as_posix(),
            )
            for item in discovered:
                if out_dir is None:
                    target = item.with_suffix(".ply")
                else:
                    rel = item.relative_to(raw_path)
                    target = out_dir / rel.with_suffix(".ply")
                tasks.append((item, target))
        else:
            if out_dir is None:
                target = raw_path.with_suffix(".ply")
            else:
                target = out_dir / raw_path.with_suffix(".ply").name
            tasks.append((raw_path, target))

    if not tasks:
        raise ExportError(
            "no-input-files",
            "no matching .CATPart or .CATProduct files found in the provided paths",
        )

    seen_outputs: dict[Path, Path] = {}
    for inp, out in tasks:
        key = out.resolve(strict=False)
        if key in seen_outputs:
            raise ExportError(
                "output-collision",
                f"duplicate output path {out} for inputs {seen_outputs[key]} and {inp}",
            )
        seen_outputs[key] = inp

    return tasks


def _export_one_worker(
    input_path_str: str,
    output_path_str: str,
    create_parents: bool = False,
) -> dict:
    """Top-level worker helper for batch and parallel export."""
    input_path = Path(input_path_str)
    output_path = Path(output_path_str)
    if create_parents:
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return {
                "input": input_path_str,
                "output": output_path_str,
                "status": "error",
                "error_class": "io-error",
                "detail": f"cannot create directory {output_path.parent}: {exc}",
            }
    try:
        summary = build_export(input_path, output_path)
    except ExportError as exc:
        return {
            "input": input_path_str,
            "output": output_path_str,
            "status": "error",
            "error_class": exc.error_class,
            "detail": exc.detail,
        }
    return {
        "input": input_path_str,
        "output": output_path_str,
        "status": "ok",
        "summary": summary,
    }


def build_inspect_report(path: Path) -> dict:
    """Build the schema-v1 report dict for ``path``.

    The file is memory-mapped so the whole-file scans (the container-name
    table over the evidence-validated first 2 MB window; corpus maximum:
    a 375 MB part) never load the payload into RAM. Raises
    :class:`OSError` for unreadable paths and
    :class:`NotACatiaContainerError` (a :class:`ValueError` subtype) for
    files smaller than the 32-byte header.
    """
    file_size = path.stat().st_size
    if file_size < HEADER_SIZE:
        raise NotACatiaContainerError(
            f"not a CATIA V5 container: header needs {HEADER_SIZE} bytes, got {file_size}"
        )
    with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as data:
        info = parse_header(data[:HEADER_SIZE])
        version = detect_version(data)
        records = parse_container_table(data)
        document_name = parse_document_name(data)
        trailer = parse_trailer(data)
    return {
        "schema_version": SCHEMA_VERSION,
        "magic": info.magic,
        "header_dword": info.header_dword,
        "header_dword12": info.header_dword12,
        "ff8_at_16_24": info.ff8_at_16_24,
        "header_dword16": info.header_dword16,
        "header_dword20": info.header_dword20,
        "file_size": file_size,
        "detected_version": version,
        "kind": (
            KIND_NOT_A_CATPART
            if info.magic != "V5_CFV2"
            else detect_kind(records)
        ),
        "document_name": document_name,
        "containers": [record.to_json() for record in records],
        "trailer": None if trailer is None else trailer.to_json(),
    }


def main_inspect(argv: list[str] | None = None) -> int:
    """Entry point of the ``catpart-inspect`` console script.

    Returns the process exit code: 0 on success, 1 on file-level
    errors, 2 on usage errors (raised as :class:`SystemExit` by
    argparse).
    """
    parser = argparse.ArgumentParser(
        prog=prog_name("catpart-inspect"),
        description=(
            "Inspect a CATIA V5 .CATPart/.CATProduct file and emit a "
            "schema-versioned JSON report (schema v1: magic, header dwords, "
            "file size, detected CNEXTINFOS version, part/product kind, the "
            "save-time document_name from the CATIA identity block, the "
            "parsed container-name table records and the trailer)."
        ),
    )
    parser.add_argument("file", type=Path, help="path to a .CATPart/.CATProduct file")
    args = parser.parse_args(argv)
    try:
        report = build_inspect_report(args.file)
    except (OSError, ValueError) as exc:
        print(f"catpart-inspect: error: {exc}", file=sys.stderr)
        return 1
    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


def main_fitness(argv: list[str] | None = None) -> int:
    """Entry point of the ``catpart-fitness`` console script (ticket #14).

    Measures fitness per ADR-0001 over the corpus manifest, writes the
    full report to ``fitness/reports/<run_id>.json`` and appends exactly
    one history row — accepted or rejected — to the committed
    ``fitness/history.jsonl``; the row JSON is printed to stdout. Exit
    codes: 0 for a completed run (acceptance is data, not process
    status), 1 on runtime failures (unreadable or malformed manifest,
    corrupt committed history, unwritable artifacts), 2 on usage errors
    (argparse).

    The runner import is deferred because the runner consumes
    :func:`build_inspect_report` from this module; a module-level import
    would form an import cycle.
    """
    parser = argparse.ArgumentParser(
        prog=prog_name("catpart-fitness"),
        description=(
            "Run the fitness protocol (ADR-0001) over the corpus manifest: "
            "classify every file through catpart-inspect, write the full "
            "report JSON, and append one row - accepted or rejected - to "
            "the committed fitness/history.jsonl. Defaults assume the "
            "repository layout; run from the repository root."
        ),
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("manifests/corpus-manifest.csv"),
        help="corpus manifest CSV (default: manifests/corpus-manifest.csv "
        "relative to the working directory)",
    )
    parser.add_argument(
        "--corpus-root",
        type=Path,
        default=None,
        help="root the manifest's local_path entries resolve against "
        "(default: the repository root derived from the manifest location)",
    )
    parser.add_argument(
        "--fitness-dir",
        type=Path,
        default=None,
        help="directory holding history.jsonl and reports/ "
        "(default: <repository root>/fitness)",
    )
    args = parser.parse_args(argv)
    try:
        from catpart.fitness.runner import FitnessError, run_fitness

        row = run_fitness(
            args.manifest, corpus_root=args.corpus_root, fitness_dir=args.fitness_dir
        )
    except FitnessError as exc:
        print(f"catpart-fitness: error: {exc}", file=sys.stderr)
        return 1
    json.dump(row, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


def main_export(argv: list[str] | None = None) -> int:
    """Entry point of the ``catpart-export`` console script (ticket #32).

    Exports the CATStdCont nested store's geometry as a binary
    little-endian PLY (default output path: the input file with the
    ``.ply`` suffix, overridable with ``-o`` for single-file runs or
    ``--out-dir`` for batch runs).

    Single-file mode (one non-directory path with no ``--out-dir``,
    ``--recursive``, or ``--jobs``) preserves the ``export-summary-v1``
    stdout JSON and single-line stderr ``{"error_class": ...,
    "detail": ...}`` contract. Batch mode (multiple paths, directories,
    or batch flags) runs sequentially (``--jobs 1``) or in parallel via
    :class:`concurrent.futures.ProcessPoolExecutor` (``--jobs > 1``) and
    emits an aggregate JSON report to stdout. Exit codes: 0 on success,
    1 on export or discovery failures, 2 on usage errors (argparse).
    """
    parser = argparse.ArgumentParser(
        prog=prog_name("catpart-export"),
        description=(
            "Export the CATStdCont nested store's decoded geometry of one or "
            "more CATIA V5 .CATPart/.CATProduct files (or directories) as "
            "binary little-endian PLY meshes (vertex pool + triangles, "
            "G1/G2/G3 decode model). Single-file runs emit export-summary-v1 "
            "JSON to stdout and a classified error_class JSON line to stderr "
            "on failure; batch runs emit an aggregate JSON report to stdout."
        ),
    )
    parser.add_argument(
        "paths",
        nargs="+",
        type=Path,
        help="one or more .CATPart/.CATProduct files or directories",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="output PLY path for single-file mode (default: the input file "
        "with the .ply suffix)",
    )
    parser.add_argument(
        "-r",
        "--recursive",
        action="store_true",
        help="recursively search directories for .CATPart/.CATProduct files",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="destination directory for batch PLY outputs (preserves relative "
        "paths for directory inputs)",
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=_positive_int,
        default=None,
        help="number of parallel worker processes for batch export (default: 1)",
    )
    args = parser.parse_args(argv)

    is_single_file = (
        len(args.paths) == 1
        and not args.paths[0].is_dir()
        and args.out_dir is None
        and not args.recursive
        and args.jobs is None
    )

    if args.output is not None and not is_single_file:
        parser.error(
            "-o/--output cannot be used with multiple paths, directories, "
            "--out-dir, --recursive, or --jobs"
        )

    if is_single_file:
        input_path = args.paths[0]
        out_path = (
            args.output if args.output is not None else input_path.with_suffix(".ply")
        )
        try:
            summary = build_export(input_path, out_path)
        except ExportError as exc:
            json.dump(
                {"error_class": exc.error_class, "detail": exc.detail},
                sys.stderr,
            )
            sys.stderr.write("\n")
            return 1
        json.dump(summary, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    try:
        tasks = _discover_export_tasks(
            args.paths,
            recursive=args.recursive,
            out_dir=args.out_dir,
        )
    except ExportError as exc:
        json.dump(
            {"error_class": exc.error_class, "detail": exc.detail},
            sys.stderr,
        )
        sys.stderr.write("\n")
        return 1

    jobs = 1 if args.jobs is None else args.jobs
    create_parents = args.out_dir is not None
    if jobs == 1:
        results = [
            _export_one_worker(str(inp), str(out), create_parents)
            for inp, out in tasks
        ]
    else:
        with concurrent.futures.ProcessPoolExecutor(
            max_workers=min(jobs, len(tasks))
        ) as executor:
            futures = [
                executor.submit(
                    _export_one_worker, str(inp), str(out), create_parents
                )
                for inp, out in tasks
            ]
            results = [future.result() for future in futures]

    results.sort(key=lambda item: item["input"])
    succeeded = sum(1 for item in results if item["status"] == "ok")
    failed = len(results) - succeeded
    report = {
        "schema_version": SCHEMA_VERSION,
        "total": len(results),
        "succeeded": succeeded,
        "failed": failed,
        "results": results,
    }
    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 1 if failed > 0 else 0


def main_rewrite(argv: list[str] | None = None) -> int:
    """Entry point of the ``catpart-rewrite`` console script (N-520, #889).

    Exit codes: 0 when the rewritten file is byte-identical to the input,
    1 on a classified refusal or mismatch (one JSON line on stderr), 2 on
    usage errors (argparse). The output path is required, so the writer
    never writes next to the input by default.
    """
    from catpart.rewrite import RewriteError, rewrite_file

    parser = argparse.ArgumentParser(
        prog=prog_name("catpart-rewrite"),
        description=(
            "Round-trip writer v0: re-serialise the parsed header, "
            "container-name table records and trailer of a CATIA V5 "
            ".CATPart/.CATProduct file, carry every other byte as an opaque "
            "span tagged with its docs/format/ page, and refuse (exit 1, "
            "nothing written) when any byte is not covered by a documented "
            "span. Prints a rewrite-summary JSON to stdout."
        ),
    )
    parser.add_argument("file", type=Path, help="path to a .CATPart/.CATProduct file")
    parser.add_argument(
        "-o", "--output", type=Path, required=True, help="path of the rewritten file"
    )
    args = parser.parse_args(argv)
    try:
        summary = rewrite_file(args.file, args.output)
    except RewriteError as exc:
        json.dump(exc.to_json(), sys.stderr)
        sys.stderr.write("\n")
        return 1
    json.dump(summary, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0
