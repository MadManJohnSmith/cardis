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
import json
import mmap
import sys
from pathlib import Path

from catpart._cli_contract import (
    ERROR_SAME_PATH,
    ERROR_UNREADABLE,
    build_parser,
    emit_error,
    is_same_path,
)
from catpart.containers import KIND_NOT_A_CATPART, detect_kind, parse_container_table
from catpart.export import (
    SUPPORTED_FORMATS,
    export_mesh,
    resolve_export_format,
)
from catpart.geometry import ExportError
from catpart.header import HEADER_SIZE, NotACatiaContainerError, parse_header
from catpart.identity import parse_document_name
from catpart.trailer import parse_trailer
from catpart.version import detect_version

SCHEMA_VERSION = 1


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


def main_export(argv: list[str] | None = None, *, prog: str | None = None) -> int:
    """Entry point of the ``catpart-export`` console script (ticket #32).

    Exports one or more CATIA V5 files' nested-store geometry as binary PLY
    (default), binary STL, ASCII OBJ, or binary glTF 2.0 (GLB) and prints
    schema-versioned summary JSON (``export-summary-v1``) to stdout.

    Single-file runs emit the schema-v1 summary object directly (unchanged
    from v1) and exit 1 with one ``{"error_class": ..., "detail": ...}``
    JSON line on stderr on failure. Multi-file runs emit a JSON array of
    per-file summary records (with ``path``, ``output_path``, and ``format``
    added), continue past individual file failures (writing one classified
    error JSON line per failed file on stderr), and exit 1 if any file
    failed. Usage errors exit 2 via argparse.
    """
    parser = build_parser(
        "catpart-export",
        prog=prog,
        description=(
            "Export the CATStdCont nested store's decoded geometry of one "
            "or more CATIA V5 .CATPart/.CATProduct files as binary PLY, "
            "binary STL, ASCII OBJ, or binary glTF 2.0 (GLB) (vertex pool "
            "+ triangles, G1/G2/G3 decode model) and emit a schema-versioned "
            "JSON summary (export-summary-v1) to stdout. Classified failures "
            "(missing-geometry-store, undecoded-variant, malformed-*) exit 1 "
            "with a machine-readable error_class JSON line on stderr."
        ),
    )
    parser.add_argument(
        "files",
        nargs="+",
        type=Path,
        metavar="file",
        help="path(s) to .CATPart/.CATProduct file(s)",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help=(
            "output mesh path for a single input file (default: the input "
            "file with the target format suffix; cannot be combined with "
            "multiple input files or --output-dir)"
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
        type=Path,
        default=None,
        help=(
            "directory where exported meshes are written (created if it does "
            "not exist; cannot be combined with -o/--output)"
        ),
    )
    args = parser.parse_args(argv)
    if args.output is not None and len(args.files) > 1:
        parser.error("-o/--output cannot be used with multiple input files; use --output-dir")
    if args.output is not None and args.output_dir is not None:
        parser.error("-o/--output and --output-dir cannot be used together")

    resolved_fmt = resolve_export_format(args.format, args.output)
    ext = f".{resolved_fmt}"

    if args.output is not None:
        pairs = [(args.files[0], args.output)]
    elif args.output_dir is not None:
        pairs = [(src, args.output_dir / f"{src.stem}{ext}") for src in args.files]
    else:
        pairs = [(src, src.with_suffix(ext)) for src in args.files]

    if len(pairs) > 1:
        seen_outputs: dict[Path, Path] = {}
        for src, dst in pairs:
            key = dst.resolve()
            if key in seen_outputs:
                parser.error(
                    f"output path collision: {seen_outputs[key]} and {src} both map to {dst}"
                )
            seen_outputs[key] = src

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

    if len(pairs) == 1:
        src, dst = pairs[0]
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
            summary = export_mesh(src, dst, fmt=resolved_fmt)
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

    results: list[dict] = []
    had_error = False
    for src, dst in pairs:
        if is_same_path(src, dst):
            json.dump(
                {"path": str(src), "error_class": ERROR_SAME_PATH, "detail": f"{dst} is the input file"},
                sys.stderr,
            )
            sys.stderr.write("\n")
            had_error = True
            continue
        try:
            file_size = src.stat().st_size
        except OSError as exc:
            json.dump(
                {"path": str(src), "error_class": ERROR_UNREADABLE, "detail": str(exc)},
                sys.stderr,
            )
            sys.stderr.write("\n")
            had_error = True
            continue
        if file_size == 0:
            json.dump(
                {
                    "path": str(src),
                    "error_class": "missing-geometry-store",
                    "detail": f"empty file (0 bytes): {src}",
                },
                sys.stderr,
            )
            sys.stderr.write("\n")
            had_error = True
            continue
        try:
            summary = export_mesh(src, dst, fmt=resolved_fmt)
        except ExportError as exc:
            json.dump(
                {
                    "path": str(src),
                    "error_class": exc.error_class,
                    "detail": exc.detail,
                },
                sys.stderr,
            )
            sys.stderr.write("\n")
            had_error = True
            continue
        results.append(
            {
                "path": str(src),
                "output_path": str(dst),
                "format": resolved_fmt,
                **summary,
            }
        )
    json.dump(results, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 1 if had_error else 0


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


_PUBLIC_SUBCOMMANDS: tuple[tuple[str, str], ...] = (
    ("inspect", "Inspect a .CATPart/.CATProduct file and emit schema-v1 JSON"),
    ("export", "Export decoded geometry as a binary PLY and emit a JSON summary"),
    ("describe", "Describe a .CATPart/.CATProduct as prompt text or describe-v1 JSON"),
    ("diff", "Compare two .CATPart/.CATProduct documents"),
    ("assembly", "Build the assembly graph of a .CATProduct"),
)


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
    "describe": _run_describe,
    "diff": _run_diff,
    "assembly": _run_assembly,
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
