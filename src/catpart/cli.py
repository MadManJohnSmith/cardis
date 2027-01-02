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
import math
import mmap
import sys
import time
from pathlib import Path

from catpart._cli_contract import (
    ERROR_SAME_PATH,
    ERROR_UNREADABLE,
    InputValidationError,
    build_parser,
    emit_error,
    is_same_path,
    validate_catia_file,
    quiet_broken_pipe,
    quiet_broken_pipe_json,
)
from catpart._cli_metadata import PUBLIC_SUBCOMMANDS
from catpart.containers import KIND_NOT_A_CATPART, detect_kind, parse_container_table
from catpart.export import (
    SUPPORTED_FORMATS,
    compute_mass_properties_from_flags,
    export_mesh,
    resolve_export_format,
)
from catpart.export.writer import EXPORT_UNITS
from catpart.geometry import ExportError
from catpart.geometry.export import _export_data
from catpart.render import (
    DEFAULT_HEIGHT,
    DEFAULT_WIDTH,
    PROJECTION_NAMES,
    VIEW_NAMES,
    parse_background,
    parse_resolution,
    parse_vec3,
    render_part,
    resolve_camera_vectors,
)
from catpart.header import HEADER_SIZE, NotACatiaContainerError, parse_header
from catpart.identity import parse_document_name
from catpart.trailer import parse_trailer
from catpart.version import detect_version

SCHEMA_VERSION = 1
_EXPORTABLE_EXTENSIONS = frozenset({".catpart"})
_PRODUCT_EXTENSION = ".catproduct"
_ERROR_UNSUPPORTED_PRODUCT = "unsupported-product-file"


def _is_catproduct_path(path: Path) -> bool:
    """Return True if ``path`` has a ``.CATProduct`` suffix (case-insensitive)."""
    return path.suffix.lower() == _PRODUCT_EXTENSION


def _catproduct_export_error_detail(path: Path) -> str:
    """Return plain-language guidance for direct ``.CATProduct`` export attempts."""
    return (
        f"{path.name} is a .CATProduct assembly file, which contains assembly "
        "structure rather than part geometry; run `cardis assembly` to inspect "
        "the assembly or export the referenced .CATPart files instead"
    )


def _positive_float(value: str) -> float:
    """Argparse type validator for strictly positive finite floats."""
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"invalid positive float value: {value!r}"
        ) from exc
    if not math.isfinite(parsed) or parsed <= 0.0:
        raise argparse.ArgumentTypeError(
            f"value must be a positive finite number, got {value!r}"
        )
    return parsed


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
    ext: str = ".ply",
) -> tuple[list[tuple[Path, Path]], list[Path]]:
    """Expand file/directory inputs into ``(input_path, output_path)`` pairs.

    Directory inputs are expanded case-insensitively for ``.CATPart`` files
    in sorted order (descending into subdirectories only when ``recursive``
    is True), while skipping ``.CATProduct`` assembly files and returning
    them separately. Raises :class:`ExportError` if no matching ``.CATPart``
    files are discovered.
    """
    tasks: list[tuple[Path, Path]] = []
    skipped_products: list[Path] = []
    for raw_path in paths:
        if raw_path.is_dir():
            candidates = raw_path.rglob("*") if recursive else raw_path.iterdir()
            discovered_parts: list[Path] = []
            discovered_products: list[Path] = []
            for candidate in candidates:
                if not candidate.is_file():
                    continue
                suffix = candidate.suffix.lower()
                if suffix in _EXPORTABLE_EXTENSIONS:
                    discovered_parts.append(candidate)
                elif suffix == _PRODUCT_EXTENSION:
                    discovered_products.append(candidate)
            discovered_parts.sort(key=lambda p: p.as_posix())
            discovered_products.sort(key=lambda p: p.as_posix())
            skipped_products.extend(discovered_products)
            for item in discovered_parts:
                if out_dir is None:
                    target = item.with_suffix(ext)
                else:
                    rel = item.relative_to(raw_path)
                    target = out_dir / rel.with_suffix(ext)
                tasks.append((item, target))
        else:
            if out_dir is None:
                target = raw_path.with_suffix(ext)
            else:
                target = out_dir / f"{raw_path.stem}{ext}"
            tasks.append((raw_path, target))

    if not tasks:
        if skipped_products:
            count = len(skipped_products)
            noun = "file" if count == 1 else "files"
            raise ExportError(
                "no-input-files",
                f"no matching .CATPart files found (only .CATProduct assembly "
                f"files were found; skipped {count} .CATProduct {noun}) — "
                ".CATProduct files contain assembly structure rather than part "
                "geometry; run `cardis assembly` or target .CATPart files",
            )
        raise ExportError(
            "no-input-files",
            "no matching .CATPart files found in the provided paths",
        )

    return tasks, skipped_products


def _export_one_worker(
    input_path_str: str,
    output_path_str: str,
    fmt: str = "ply",
    create_parents: bool = False,
    unit: str | None = None,
    scale: float | None = None,
) -> dict:
    """Top-level worker helper for batch and parallel export."""
    input_path = Path(input_path_str)
    output_path = Path(output_path_str)
    if is_same_path(input_path, output_path):
        return {
            "status": "error",
            "error": {
                "path": input_path_str,
                "error_class": ERROR_SAME_PATH,
                "detail": f"{output_path} is the input file",
            },
        }
    try:
        file_size = input_path.stat().st_size
    except OSError as exc:
        return {
            "status": "error",
            "error": {
                "path": input_path_str,
                "error_class": ERROR_UNREADABLE,
                "detail": str(exc),
            },
        }
    if _is_catproduct_path(input_path):
        return {
            "status": "error",
            "error": {
                "path": input_path_str,
                "error_class": _ERROR_UNSUPPORTED_PRODUCT,
                "detail": _catproduct_export_error_detail(input_path),
            },
        }
    if file_size == 0:
        return {
            "status": "error",
            "error": {
                "path": input_path_str,
                "error_class": "missing-geometry-store",
                "detail": f"empty file (0 bytes): {input_path}",
            },
        }
    if create_parents:
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return {
                "status": "error",
                "error": {
                    "path": input_path_str,
                    "error_class": "io-error",
                    "detail": f"cannot create directory {output_path.parent}: {exc}",
                },
            }
    try:
        summary = export_mesh(input_path, output_path, fmt=fmt, unit=unit, scale=scale)
    except ExportError as exc:
        return {
            "status": "error",
            "error": {
                "path": input_path_str,
                "error_class": exc.error_class,
                "detail": exc.detail,
            },
        }
    return {
        "status": "ok",
        "record": {
            "path": input_path_str,
            "output_path": output_path_str,
            "format": fmt,
            **summary,
        },
    }


def _render_one_worker(
    input_path_str: str,
    output_path_str: str,
    width: int,
    height: int,
    view: str,
    camera_direction: tuple[float, float, float] | None,
    up: tuple[float, float, float] | None,
    projection: str,
    background: str,
    transparent: bool,
    create_parents: bool = False,
) -> dict:
    """Top-level worker helper for batch and parallel PNG rendering."""
    input_path = Path(input_path_str)
    output_path = Path(output_path_str)
    if is_same_path(input_path, output_path):
        return {
            "status": "error",
            "error": {
                "path": input_path_str,
                "error_class": ERROR_SAME_PATH,
                "detail": f"{output_path} is the input file",
            },
        }
    try:
        file_size = input_path.stat().st_size
    except OSError as exc:
        return {
            "status": "error",
            "error": {
                "path": input_path_str,
                "error_class": ERROR_UNREADABLE,
                "detail": str(exc),
            },
        }
    if file_size == 0:
        return {
            "status": "error",
            "error": {
                "path": input_path_str,
                "error_class": "missing-geometry-store",
                "detail": f"empty file (0 bytes): {input_path}",
            },
        }
    if create_parents:
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return {
                "status": "error",
                "error": {
                    "path": input_path_str,
                    "error_class": "io-error",
                    "detail": f"cannot create directory {output_path.parent}: {exc}",
                },
            }
    try:
        summary = render_part(
            input_path,
            output_path,
            width=width,
            height=height,
            view=view,
            camera_direction=camera_direction,
            up=up,
            projection=projection,
            background=background,
            transparent=transparent,
        )
    except ExportError as exc:
        return {
            "status": "error",
            "error": {
                "path": input_path_str,
                "error_class": exc.error_class,
                "detail": exc.detail,
            },
        }
    return {
        "status": "ok",
        "record": {
            "path": input_path_str,
            "output_path": output_path_str,
            **summary,
        },
    }


def build_inspect_report_from_bytes(data, *, file_size: int | None = None) -> dict:
    """Build the schema-v1 report dict from an already-mapped byte buffer.

    Accepts any bytes-like buffer (such as an :class:`mmap.mmap` or
    :class:`bytes`) so callers like the fitness runner can reuse a single
    memory map across inspect, geometry export, and round-trip checks.
    Raises :class:`NotACatiaContainerError` for buffers smaller than the
    32-byte header.
    """
    if file_size is None:
        file_size = len(data)
    if file_size < HEADER_SIZE:
        raise NotACatiaContainerError(
            f"not a CATIA V5 container: header needs {HEADER_SIZE} bytes, got {file_size}"
        )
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


def build_inspect_report(path: Path) -> dict:
    """Build the schema-v1 report dict for ``path``.

    The file is memory-mapped so the whole-file scans (the container-name
    table over the evidence-validated first 2 MB window; corpus maximum:
    a 375 MB part) never load the payload into RAM. Raises
    :class:`OSError` for unreadable paths and
    :class:`NotACatiaContainerError` (a :class:`ValueError` subtype) for
    files smaller than the 32-byte header.
    """
    path = Path(path)
    file_size = path.stat().st_size
    if file_size < HEADER_SIZE:
        raise NotACatiaContainerError(
            f"not a CATIA V5 container: header needs {HEADER_SIZE} bytes, got {file_size}"
        )
    with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as data:
        return build_inspect_report_from_bytes(data, file_size=file_size)


@quiet_broken_pipe
def main_inspect(argv: list[str] | None = None, *, prog: str | None = None) -> int:
    """Entry point of the ``catpart-inspect`` console script.

    Accepts one or more ``.CATPart``/``.CATProduct`` files. A single-file
    invocation prints the schema-v1 report object directly to stdout; a
    multi-file invocation inspects every file in order, prints a JSON array
    of per-file schema-v1 records (each tagged with ``path``) to stdout,
    reports any per-file failures on stderr without aborting remaining files,
    and exits 1 if any file failed.

    Returns the process exit code: 0 on success, 1 on file-level
    errors, 2 on usage errors (raised as :class:`SystemExit` by
    argparse).
    """
    parser = build_parser(
        "catpart-inspect",
        prog=prog,
        description=(
            "Inspect one or more CATIA V5 .CATPart/.CATProduct files and "
            "emit schema-versioned JSON (schema v1: magic, header dwords, "
            "file size, detected CNEXTINFOS version, part/product kind, the "
            "save-time document_name from the CATIA identity block, the "
            "parsed container-name table records and the trailer)."
        ),
    )
    parser.add_argument(
        "files",
        nargs="+",
        type=Path,
        metavar="file",
        help="path(s) to .CATPart/.CATProduct file(s)",
    )
    args = parser.parse_args(argv)
    if len(args.files) == 1:
        try:
            report = build_inspect_report(args.files[0])
        except (OSError, ValueError) as exc:
            emit_error(parser.prog, str(exc), json_mode=False)
            return 1
        json.dump(report, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    results: list[dict] = []
    had_error = False
    for file_path in args.files:
        try:
            report = build_inspect_report(file_path)
        except (OSError, ValueError) as exc:
            emit_error(parser.prog, f"{file_path}: {exc}", json_mode=False)
            had_error = True
            continue
        results.append({"path": str(file_path), **report})
    json.dump(results, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 1 if had_error else 0


@quiet_broken_pipe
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
    parser = build_parser(
        "catpart-fitness",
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
        emit_error(parser.prog, str(exc), json_mode=False)
        return 1
    json.dump(row, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


def _format_export_summary(
    *,
    succeeded: int,
    failed: int,
    total_triangles: int,
    elapsed_seconds: float,
) -> str:
    """Format a concise human-readable export summary line."""
    total = succeeded + failed
    noun = "file" if total == 1 else "files"
    return (
        f"Exported {succeeded}/{total} {noun} "
        f"({failed} failed, {total_triangles} triangles) "
        f"in {elapsed_seconds:.2f}s"
    )


@quiet_broken_pipe_json
def main_export(argv: list[str] | None = None, *, prog: str | None = None) -> int:
    """Entry point of the ``catpart-export`` console script (ticket #32).

    Exports one or more CATIA V5 ``.CATPart`` files (or directories of
    ``.CATPart`` files; ``.CATProduct`` assembly files are skipped during
    directory scans) as binary PLY (default), binary STL, ASCII OBJ, or
    binary glTF 2.0 (GLB) and prints schema-versioned summary JSON
    (``export-summary-v1``) to stdout (or a concise text summary with
    ``--summary``).

    Single-file runs (one non-directory path with no ``--recursive`` or
    ``--jobs > 1``) emit the schema-v1 summary object directly (with
    ``format`` and ``output_path`` added) and exit 1 with one
    ``{"error_class": ..., "detail": ...}`` JSON line on stderr on failure.
    Batch runs (multiple paths, directories, or batch flags) run sequentially
    (``--jobs 1``) or in parallel via
    :class:`concurrent.futures.ProcessPoolExecutor` (``--jobs > 1``), emit
    optional per-file progress lines on stderr when stderr is a TTY or
    ``--progress`` is set (suppressed by ``-q``/``--quiet``), emit a
    deterministically ordered JSON array of per-file summary records (with
    ``path``, ``output_path``, and ``format`` added), continue past individual
    file failures (writing one classified error JSON line per failed file on
    stderr), and exit 1 if any file failed. Usage errors exit 2 via argparse.
    """
    parser = build_parser(
        "catpart-export",
        prog=prog,
        description=(
            "Export the CATStdCont nested store's decoded geometry of one "
            "or more CATIA V5 .CATPart files (or directories; directory scans "
            "target .CATPart files and skip .CATProduct assembly files) as "
            "binary PLY, binary STL, ASCII OBJ, or binary glTF 2.0 (GLB) "
            "(vertex pool + triangles, G1/G2/G3 decode model) and emit a "
            "schema-versioned JSON summary (export-summary-v1) to stdout. "
            "Classified failures (missing-geometry-store, undecoded-variant, "
            "malformed-*) exit 1 with a machine-readable error_class JSON "
            "line on stderr."
        ),
    )
    parser.add_argument(
        "files",
        nargs="+",
        type=Path,
        metavar="file",
        help="path(s) to .CATPart file(s) or directories (directory scans target .CATPart files)",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help=(
            "output mesh path for a single input file (default: the input "
            "file with the target format suffix; cannot be combined with "
            "multiple input files, directories, --output-dir, --recursive, "
            "or --jobs > 1)"
        ),
    )
    parser.add_argument(
        "--format",
        dest="format",
        choices=SUPPORTED_FORMATS,
        default=None,
        help=(
            "output mesh format: ply, stl, obj, or glb (default: inferred "
            "from -o/--output suffix when given, otherwise ply)"
        ),
    )
    parser.add_argument(
        "--output-dir",
        "--out-dir",
        dest="output_dir",
        type=Path,
        default=None,
        help=(
            "directory where exported meshes are written (created if it does "
            "not exist; preserves relative paths for directory inputs; cannot "
            "be combined with -o/--output)"
        ),
    )
    parser.add_argument(
        "-r",
        "--recursive",
        action="store_true",
        help="recursively search directories for .CATPart files",
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=_positive_int,
        default=None,
        help="number of parallel worker processes for batch export (default: 1)",
    )
    scale_group = parser.add_mutually_exclusive_group()
    scale_group.add_argument(
        "--unit",
        dest="unit",
        choices=tuple(EXPORT_UNITS),
        default=None,
        help=(
            "target coordinate unit scaled from assumed mm: mm, cm, m, or in "
            "(default: mm; mutually exclusive with --scale)"
        ),
    )
    scale_group.add_argument(
        "--scale",
        dest="scale",
        type=_positive_float,
        default=None,
        help=(
            "positive multiplicative coordinate scale factor applied to "
            "exported vertices (mutually exclusive with --unit)"
        ),
    )
    parser.add_argument(
        "--progress",
        action="store_true",
        help="emit per-file progress lines to stderr even when stderr is not a TTY",
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="suppress per-file progress lines on stderr (error JSON lines are still emitted)",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="print a concise human-readable summary to stdout instead of JSON",
    )
    args = parser.parse_args(argv)

    is_single_file = (
        len(args.files) == 1
        and not args.files[0].is_dir()
        and not args.recursive
        and args.jobs in (None, 1)
    )

    if args.output is not None and not is_single_file:
        parser.error(
            "-o/--output cannot be used with multiple input files, directories, "
            "--output-dir/--out-dir, --recursive, or --jobs > 1"
        )

    if args.output is not None and args.output_dir is not None:
        parser.error("-o/--output and --output-dir cannot be used together")

    if is_single_file and args.output is not None and is_same_path(args.files[0], args.output):
        emit_error(
            parser.prog,
            f"{args.output} is the input file",
            error_class=ERROR_SAME_PATH,
            json_mode=True,
        )
        return 1

    try:
        resolved_fmt = resolve_export_format(args.format, args.output)
    except ValueError as exc:
        parser.error(str(exc))
    ext = f".{resolved_fmt}"

    if is_single_file:
        src = args.files[0]
        if args.output is not None:
            dst = args.output
        elif args.output_dir is not None:
            dst = args.output_dir / f"{src.stem}{ext}"
        else:
            dst = src.with_suffix(ext)
        if is_same_path(src, dst):
            emit_error(
                parser.prog,
                f"{dst} is the input file",
                error_class=ERROR_SAME_PATH,
                json_mode=True,
            )
            return 1
        try:
            file_size = src.stat().st_size
        except OSError as exc:
            emit_error(
                parser.prog,
                str(exc),
                error_class=ERROR_UNREADABLE,
                json_mode=True,
            )
            return 1
        if _is_catproduct_path(src):
            emit_error(
                parser.prog,
                _catproduct_export_error_detail(src),
                error_class=_ERROR_UNSUPPORTED_PRODUCT,
                json_mode=True,
            )
            return 1
        if file_size == 0:
            emit_error(
                parser.prog,
                f"empty file (0 bytes): {src}",
                error_class="missing-geometry-store",
                json_mode=True,
            )
            return 1
        if args.output_dir is not None:
            try:
                args.output_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                emit_error(
                    parser.prog,
                    f"cannot create output directory {args.output_dir}: {exc}",
                    error_class="io-error",
                    json_mode=True,
                )
                return 1
        start_time = time.monotonic()
        try:
            summary = export_mesh(
                src, dst, fmt=resolved_fmt, unit=args.unit, scale=args.scale
            )
        except ExportError as exc:
            emit_error(
                parser.prog,
                exc.detail,
                error_class=exc.error_class,
                json_mode=True,
            )
            return 1
        if args.format is not None and args.output is not None:
            raw_suffix = args.output.suffix
            out_suffix = raw_suffix.lower().lstrip(".")
            if out_suffix in SUPPORTED_FORMATS and out_suffix != resolved_fmt:
                print(
                    f"{parser.prog}: warning: --format {resolved_fmt} overrides "
                    f"output suffix {raw_suffix!r} for {args.output}",
                    file=sys.stderr,
                )
        single_summary = {
            **summary,
            "format": resolved_fmt,
            "output_path": str(dst),
        }
        if args.summary:
            elapsed = time.monotonic() - start_time
            sys.stdout.write(
                _format_export_summary(
                    succeeded=1,
                    failed=0,
                    total_triangles=summary["triangle_count"],
                    elapsed_seconds=elapsed,
                )
                + "\n"
            )
        else:
            json.dump(single_summary, sys.stdout, indent=2)
            sys.stdout.write("\n")
        return 0

    try:
        tasks, skipped_products = _discover_export_tasks(
            args.files,
            recursive=args.recursive,
            out_dir=args.output_dir,
            ext=ext,
        )
    except ExportError as exc:
        emit_error(
            parser.prog,
            exc.detail,
            error_class=exc.error_class,
            json_mode=True,
        )
        return 1

    if len(tasks) > 1:
        seen_outputs: dict[Path, Path] = {}
        for src, dst in tasks:
            key = dst.resolve(strict=False)
            if key in seen_outputs:
                parser.error(
                    f"output path collision: {seen_outputs[key]} and {src} both map to {dst}"
                )
            seen_outputs[key] = src

    if args.output_dir is not None:
        if args.output_dir.exists() and not args.output_dir.is_dir():
            emit_error(
                parser.prog,
                f"--output-dir path exists and is not a directory: {args.output_dir}",
                error_class="io-error",
                json_mode=True,
            )
            return 1
        try:
            args.output_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            emit_error(
                parser.prog,
                f"cannot create output directory {args.output_dir}: {exc}",
                error_class="io-error",
                json_mode=True,
            )
            return 1

    jobs = 1 if args.jobs is None else args.jobs
    create_parents = args.output_dir is not None
    show_progress = not args.quiet and (args.progress or sys.stderr.isatty())
    total = len(tasks)
    completed = 0
    failed_count = 0
    indexed_records: list[dict | None] = [None] * total
    start_time = time.monotonic()

    def _handle_result(idx: int, src: Path, item: dict) -> None:
        nonlocal completed, failed_count
        completed += 1
        if item["status"] == "ok":
            indexed_records[idx] = item["record"]
            if show_progress:
                sys.stderr.write(f"[{completed}/{total}] ok {src.name}\n")
                sys.stderr.flush()
        else:
            failed_count += 1
            if show_progress:
                sys.stderr.write(f"[{completed}/{total}] error {src.name}\n")
                sys.stderr.flush()
            json.dump(item["error"], sys.stderr)
            sys.stderr.write("\n")
            sys.stderr.flush()

    if jobs == 1:
        for idx, (src, dst) in enumerate(tasks):
            item = _export_one_worker(
                str(src), str(dst), resolved_fmt, create_parents, args.unit, args.scale
            )
            _handle_result(idx, src, item)
    else:
        with concurrent.futures.ProcessPoolExecutor(
            max_workers=min(jobs, total)
        ) as executor:
            future_to_task = {
                executor.submit(
                    _export_one_worker,
                    str(src),
                    str(dst),
                    resolved_fmt,
                    create_parents,
                    args.unit,
                    args.scale,
                ): (idx, src)
                for idx, (src, dst) in enumerate(tasks)
            }
            for future in concurrent.futures.as_completed(future_to_task):
                idx, src = future_to_task[future]
                item = future.result()
                _handle_result(idx, src, item)

    if skipped_products:
        count = len(skipped_products)
        noun = "file" if count == 1 else "files"
        sys.stderr.write(
            f"{parser.prog}: note: skipped {count} .CATProduct assembly {noun} "
            "(use `cardis assembly` for assembly structure)\n"
        )
    results = [record for record in indexed_records if record is not None]
    elapsed = time.monotonic() - start_time
    if args.summary:
        sys.stdout.write(
            _format_export_summary(
                succeeded=len(results),
                failed=failed_count,
                total_triangles=sum(r["triangle_count"] for r in results),
                elapsed_seconds=elapsed,
            )
            + "\n"
        )
    else:
        json.dump(results, sys.stdout, indent=2)
        sys.stdout.write("\n")
    return 1 if failed_count > 0 else 0


def _resolution_arg(value: str) -> tuple[int, int]:
    try:
        return parse_resolution(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _vec3_arg(label: str):
    def _parse(value: str) -> tuple[float, float, float]:
        try:
            return parse_vec3(value, label=label)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(str(exc)) from exc

    return _parse


def _background_arg(value: str) -> str:
    try:
        parse_background(value, transparent=False)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    return value


@quiet_broken_pipe_json
def main_render(argv: list[str] | None = None, *, prog: str | None = None) -> int:
    """Entry point of ``cardis render`` / ``cardis-render`` / ``catpart-render``.

    Renders one or more CATIA V5 ``.CATPart``/``.CATProduct`` files (or
    directories) to 2D RGBA PNG images using the stdlib-only software
    rasterizer and prints a schema-versioned JSON summary
    (``render-summary-v1``) to stdout.
    """
    parser = build_parser(
        "catpart-render",
        prog=prog,
        description=(
            "Render decoded CATIA V5 .CATPart/.CATProduct geometry headlessly "
            "to 2D RGBA PNG images using the stdlib-only software rasterizer "
            "and emit a schema-versioned JSON summary (render-summary-v1) to "
            "stdout. Classified failures exit 1 with a machine-readable "
            "error_class JSON line on stderr."
        ),
    )
    parser.add_argument(
        "files",
        nargs="+",
        type=Path,
        metavar="file",
        help="path(s) to .CATPart/.CATProduct file(s) or directories",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help=(
            "output PNG path for a single input file (default: the input "
            "file with .png suffix; cannot be combined with multiple input "
            "files, directories, --output-dir, --recursive, or --jobs)"
        ),
    )
    parser.add_argument(
        "--output-dir",
        "--out-dir",
        dest="output_dir",
        type=Path,
        default=None,
        help=(
            "directory where rendered PNGs are written (created if it does "
            "not exist; preserves relative paths for directory inputs; cannot "
            "be combined with -o/--output)"
        ),
    )
    parser.add_argument(
        "-r",
        "--recursive",
        action="store_true",
        help="recursively search directories for .CATPart files",
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=_positive_int,
        default=None,
        help="number of parallel worker processes for batch render (default: 1)",
    )
    parser.add_argument(
        "--resolution",
        type=_resolution_arg,
        default=(DEFAULT_WIDTH, DEFAULT_HEIGHT),
        metavar="<width>x<height>",
        help=(
            f"output image dimensions as <width>x<height> "
            f"(default: {DEFAULT_WIDTH}x{DEFAULT_HEIGHT}, max: 4096x4096)"
        ),
    )
    parser.add_argument(
        "--view",
        choices=VIEW_NAMES,
        default="iso",
        help="CATIA standard camera preset (default: iso)",
    )
    parser.add_argument(
        "--camera-direction",
        type=_vec3_arg("camera-direction"),
        default=None,
        metavar="X,Y,Z",
        help=(
            "custom camera direction vector from model center toward the "
            "camera in CATIA axes (overrides --view direction)"
        ),
    )
    parser.add_argument(
        "--up",
        type=_vec3_arg("up"),
        default=None,
        metavar="X,Y,Z",
        help="custom screen-up vector in CATIA axes (overrides --view up)",
    )
    parser.add_argument(
        "--projection",
        choices=PROJECTION_NAMES,
        default="perspective",
        help="camera projection mode: perspective or ortho (default: perspective)",
    )
    parser.add_argument(
        "--background",
        type=_background_arg,
        default="dark",
        help=(
            "background color preset (dark, light, white) or 6-digit hex "
            "color (#rrggbb) (default: dark)"
        ),
    )
    parser.add_argument(
        "--no-background",
        action="store_true",
        help="render with a transparent background (RGBA alpha = 0)",
    )
    args = parser.parse_args(argv)

    try:
        resolve_camera_vectors(
            view=args.view,
            camera_direction=args.camera_direction,
            up=args.up,
        )
    except ValueError as exc:
        parser.error(str(exc))

    width, height = args.resolution

    is_single_file = (
        len(args.files) == 1
        and not args.files[0].is_dir()
        and not args.recursive
        and args.jobs is None
    )

    if args.output is not None and not is_single_file:
        parser.error(
            "-o/--output cannot be used with multiple input files, directories, "
            "--output-dir/--out-dir, --recursive, or --jobs"
        )

    if args.output is not None and args.output_dir is not None:
        parser.error("-o/--output and --output-dir cannot be used together")

    if is_single_file:
        src = args.files[0]
        if args.output is not None:
            dst = args.output
        elif args.output_dir is not None:
            dst = args.output_dir / f"{src.stem}.png"
            try:
                args.output_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                emit_error(
                    parser.prog,
                    f"cannot create output directory {args.output_dir}: {exc}",
                    error_class="io-error",
                    json_mode=True,
                )
                return 1
        else:
            dst = src.with_suffix(".png")
        if is_same_path(src, dst):
            emit_error(
                parser.prog,
                f"{dst} is the input file",
                error_class=ERROR_SAME_PATH,
                json_mode=True,
            )
            return 1
        try:
            file_size = src.stat().st_size
        except OSError as exc:
            emit_error(
                parser.prog,
                str(exc),
                error_class=ERROR_UNREADABLE,
                json_mode=True,
            )
            return 1
        if file_size == 0:
            emit_error(
                parser.prog,
                f"empty file (0 bytes): {src}",
                error_class="missing-geometry-store",
                json_mode=True,
            )
            return 1
        try:
            summary = render_part(
                src,
                dst,
                width=width,
                height=height,
                view=args.view,
                camera_direction=args.camera_direction,
                up=args.up,
                projection=args.projection,
                background=args.background,
                transparent=args.no_background,
            )
        except ExportError as exc:
            emit_error(
                parser.prog,
                exc.detail,
                error_class=exc.error_class,
                json_mode=True,
            )
            return 1
        json.dump(summary, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    try:
        tasks, skipped_products = _discover_export_tasks(
            args.files,
            recursive=args.recursive,
            out_dir=args.output_dir,
            ext=".png",
        )
    except ExportError as exc:
        emit_error(
            parser.prog,
            exc.detail,
            error_class=exc.error_class,
            json_mode=True,
        )
        return 1

    if len(tasks) > 1:
        seen_outputs: dict[Path, Path] = {}
        for src, dst in tasks:
            key = dst.resolve(strict=False)
            if key in seen_outputs:
                parser.error(
                    f"output path collision: {seen_outputs[key]} and {src} both map to {dst}"
                )
            seen_outputs[key] = src

    if args.output_dir is not None:
        if args.output_dir.exists() and not args.output_dir.is_dir():
            emit_error(
                parser.prog,
                f"--output-dir path exists and is not a directory: {args.output_dir}",
                error_class="io-error",
                json_mode=True,
            )
            return 1
        try:
            args.output_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            emit_error(
                parser.prog,
                f"cannot create output directory {args.output_dir}: {exc}",
                error_class="io-error",
                json_mode=True,
            )
            return 1

    jobs = 1 if args.jobs is None else args.jobs
    create_parents = args.output_dir is not None
    if jobs == 1:
        worker_results = [
            _render_one_worker(
                str(src),
                str(dst),
                width,
                height,
                args.view,
                args.camera_direction,
                args.up,
                args.projection,
                args.background,
                args.no_background,
                create_parents,
            )
            for src, dst in tasks
        ]
    else:
        with concurrent.futures.ProcessPoolExecutor(
            max_workers=min(jobs, len(tasks))
        ) as executor:
            futures = [
                executor.submit(
                    _render_one_worker,
                    str(src),
                    str(dst),
                    width,
                    height,
                    args.view,
                    args.camera_direction,
                    args.up,
                    args.projection,
                    args.background,
                    args.no_background,
                    create_parents,
                )
                for src, dst in tasks
            ]
            worker_results = [future.result() for future in futures]

    results: list[dict] = []
    had_error = False
    for item in worker_results:
        if item["status"] == "ok":
            results.append(item["record"])
        else:
            json.dump(item["error"], sys.stderr)
            sys.stderr.write("\n")
            had_error = True
    if skipped_products:
        count = len(skipped_products)
        noun = "file" if count == 1 else "files"
        sys.stderr.write(
            f"{parser.prog}: note: skipped {count} .CATProduct assembly {noun} "
            "(use `cardis assembly` for assembly structure)\n"
        )
    json.dump(results, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 1 if had_error else 0


@quiet_broken_pipe
@quiet_broken_pipe_json
def main_rewrite(argv: list[str] | None = None) -> int:
    """Entry point of the ``catpart-rewrite`` console script (N-520, #889).

    Exit codes: 0 when the rewritten file is byte-identical to the input,
    1 on a classified refusal or mismatch (one JSON line on stderr), 2 on
    usage errors (argparse). The output path is required, so the writer
    never writes next to the input by default.
    """
    from catpart.rewrite import RewriteError, rewrite_file

    parser = build_parser(
        "catpart-rewrite",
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
        emit_error(
            parser.prog,
            exc.detail,
            error_class=exc.error_class,
            structure=exc.structure,
            json_mode=True,
        )
        return 1
    json.dump(summary, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


@quiet_broken_pipe_json
def main_properties(argv: list[str] | None = None, *, prog: str | None = None) -> int:
    """Entry point for ``cardis properties`` / ``cardis-properties``.

    Exports the decoded mesh and prints guarded mass properties JSON
    (``surface_area``, ``volume``, ``centroid``, ``volume_valid``,
    ``volume_invalid_reason``) matching the browser viewer contract.

    Exit codes: 0 on success, 1 on classified file or export errors (one JSON
    line on stderr), 2 on usage errors (argparse).
    """
    parser = build_parser(
        "catpart-properties",
        prog=prog,
        description=(
            "Compute guarded mass properties (surface area, volume, centroid) "
            "for a CATIA V5 .CATPart/.CATProduct mesh and emit JSON."
        ),
    )
    parser.add_argument("file", type=Path, help="path to a .CATPart/.CATProduct file")
    args = parser.parse_args(argv)

    try:
        validate_catia_file(args.file)
    except InputValidationError as exc:
        emit_error(
            parser.prog,
            exc.detail,
            error_class=exc.error_class,
            json_mode=True,
        )
        return 1

    try:
        with open(args.file, "rb") as fh:
            data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
    except OSError as exc:
        emit_error(
            parser.prog,
            f"{args.file}: {exc}",
            error_class=ERROR_UNREADABLE,
            json_mode=True,
        )
        return 1

    try:
        summary, vertices, triangles = _export_data(data)
    except ExportError as exc:
        emit_error(
            parser.prog,
            exc.detail,
            error_class=exc.error_class,
            json_mode=True,
        )
        return 1
    finally:
        data.close()

    mesh_flags = summary.get("mesh") or {}
    props = compute_mass_properties_from_flags(
        vertices,
        triangles,
        manifold=bool(mesh_flags.get("manifold")),
        closed=bool(mesh_flags.get("closed")),
        oriented=bool(mesh_flags.get("oriented")),
    )
    json.dump(props, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


_PUBLIC_SUBCOMMANDS: tuple[tuple[str, str], ...] = PUBLIC_SUBCOMMANDS


def _run_describe(argv: list[str], *, prog: str) -> int:
    from catpart.describe.cli import main as describe_main

    return describe_main(argv, prog=prog)


def _run_diff(argv: list[str], *, prog: str) -> int:
    from catpart.diff.__main__ import main as diff_main

    return diff_main(argv, prog=prog)


def _run_assembly(argv: list[str], *, prog: str) -> int:
    from catpart.assembly.cli import main as assembly_main

    return assembly_main(argv, prog=prog)


_SUBCOMMAND_HANDLERS = {
    "inspect": main_inspect,
    "export": main_export,
    "render": main_render,
    "describe": _run_describe,
    "diff": _run_diff,
    "assembly": _run_assembly,
    "properties": main_properties,
}


def _build_main_parser(prog: str) -> argparse.ArgumentParser:
    parser = build_parser(
        prog,
        description="CARDIS: reader for CATIA V5 .CATPart/.CATProduct binaries.",
    )
    subparsers = parser.add_subparsers(
        dest="command",
        metavar="<command>",
        title="commands",
    )
    subparsers.required = True
    for name, help_text in _PUBLIC_SUBCOMMANDS:
        subparsers.add_parser(name, help=help_text, add_help=False)
    return parser


@quiet_broken_pipe
def main(argv: list[str] | None = None, *, prog: str | None = None) -> int:
    """Unified entry point for ``cardis <subcommand>`` and ``python -m catpart``."""
    args_list = list(sys.argv[1:] if argv is None else argv)
    resolved_prog = prog or "cardis"
    if args_list and args_list[0] in _SUBCOMMAND_HANDLERS:
        cmd = args_list[0]
        return _SUBCOMMAND_HANDLERS[cmd](args_list[1:], prog=f"{resolved_prog} {cmd}")
    parser = _build_main_parser(resolved_prog)
    parser.parse_args(args_list)
    return 2  # pragma: no cover - parse_args exits on help/error
