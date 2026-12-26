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

from catpart.containers import KIND_NOT_A_CATPART, detect_kind, parse_container_table
from catpart.geometry import ExportError, build_export
from catpart.header import HEADER_SIZE, NotACatiaContainerError, parse_header
from catpart.identity import parse_document_name
from catpart.trailer import parse_trailer
from catpart.version import detect_version
from catpart._prog import add_version_argument, emit_deprecation_if_legacy, prog_name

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


def _format_inspect_text(path: Path, report: dict) -> str:
    """Render a compact, readable text summary of an inspect report."""
    doc_name = report["document_name"] or "(none)"
    containers = [c["name"] for c in report["containers"]]
    container_text = ", ".join(containers) if containers else "(none)"
    trailer = report["trailer"]
    trailer_text = (
        "none"
        if trailer is None
        else f"present (tail_region_length={trailer['tail_region_length']})"
    )
    lines = [
        f"file: {path} ({report['file_size']} bytes)",
        (
            f"magic: {report['magic']}  kind: {report['kind']}  "
            f"version: {report['detected_version']}"
        ),
        f"document_name: {doc_name}",
        f"containers ({len(containers)}): {container_text}",
        f"trailer: {trailer_text}",
    ]
    return "\n".join(lines) + "\n"


def _format_export_text(out_path: Path, summary: dict) -> str:
    """Render a compact, readable text summary of an export-summary-v1 dict."""
    bbox = summary["bounding_box"]
    bmin = ", ".join(f"{v:.3g}" for v in bbox["min"])
    bmax = ", ".join(f"{v:.3g}" for v in bbox["max"])
    mesh = summary["mesh"]
    lines = [
        f"exported: {out_path}",
        (
            f"  vertices: {summary['vertex_count']}  "
            f"triangles: {summary['triangle_count']}"
        ),
        f"  bbox: min=({bmin}) max=({bmax})",
        (
            f"  mesh: manifold={'yes' if mesh['manifold'] else 'no'}  "
            f"closed={'yes' if mesh['closed'] else 'no'}  "
            f"oriented={'yes' if mesh['oriented'] else 'no'}"
        ),
    ]
    quality = summary.get("quality")
    if isinstance(quality, dict) and "status" in quality:
        lines.append(f"  quality: {quality['status']}")
    warnings = summary.get("warnings") or []
    if warnings:
        classes = ", ".join(w["class"] for w in warnings)
        lines.append(f"  warnings ({len(warnings)}): {classes}")
    else:
        lines.append("  warnings: none")
    return "\n".join(lines) + "\n"


def _run_inspect(
    path: Path, *, as_json: bool, prog: str = "catpart-inspect"
) -> int:
    try:
        report = build_inspect_report(path)
    except (OSError, ValueError) as exc:
        print(f"{prog}: error: {exc}", file=sys.stderr)
        return 1
    if as_json:
        json.dump(report, sys.stdout, indent=2)
        sys.stdout.write("\n")
    else:
        sys.stdout.write(_format_inspect_text(path, report))
    return 0


def _run_export(path: Path, output: Path | None, *, as_json: bool) -> int:
    out_path = output if output is not None else path.with_suffix(".ply")
    try:
        summary = build_export(path, out_path)
    except ExportError as exc:
        json.dump(
            {"error_class": exc.error_class, "detail": exc.detail},
            sys.stderr,
        )
        sys.stderr.write("\n")
        return 1
    if as_json:
        json.dump(summary, sys.stdout, indent=2)
        sys.stdout.write("\n")
    else:
        sys.stdout.write(_format_export_text(out_path, summary))
    return 0


def _run_fitness(
    manifest: Path,
    corpus_root: Path | None,
    fitness_dir: Path | None,
    *,
    prog: str = "catpart-fitness",
) -> int:
    try:
        from catpart.fitness.runner import FitnessError, run_fitness

        row = run_fitness(
            manifest, corpus_root=corpus_root, fitness_dir=fitness_dir
        )
    except FitnessError as exc:
        print(f"{prog}: error: {exc}", file=sys.stderr)
        return 1
    json.dump(row, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


def _run_rewrite(path: Path, output: Path) -> int:
    from catpart.rewrite import RewriteError, rewrite_file

    try:
        summary = rewrite_file(path, output)
    except RewriteError as exc:
        json.dump(exc.to_json(), sys.stderr)
        sys.stderr.write("\n")
        return 1
    json.dump(summary, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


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
    add_version_argument(parser)
    parser.add_argument("file", type=Path, help="path to a .CATPart/.CATProduct file")
    args = parser.parse_args(argv)
    code = _run_inspect(args.file, as_json=True, prog="catpart-inspect")
    if code == 0:
        emit_deprecation_if_legacy("inspect")
    return code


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
    add_version_argument(parser)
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
    code = _run_fitness(
        args.manifest,
        args.corpus_root,
        args.fitness_dir,
        prog="catpart-fitness",
    )
    if code == 0:
        emit_deprecation_if_legacy("dev fitness")
    return code


def main_export(argv: list[str] | None = None) -> int:
    """Entry point of the ``catpart-export`` console script (ticket #32).

    Exports the CATStdCont nested store's geometry as a binary
    little-endian PLY (default output path: the input file with the
    ``.ply`` suffix, overridable with ``-o``) and prints the
    schema-versioned summary JSON to stdout. Exit codes: 0 on success,
    1 on classified export failures (one JSON ``{"error_class": ...,
    "detail": ...}`` line on stderr), 2 on usage errors (argparse).
    """
    parser = argparse.ArgumentParser(
        prog=prog_name("catpart-export"),
        description=(
            "Export the CATStdCont nested store's decoded geometry of a "
            "CATIA V5 .CATPart/.CATProduct file as a binary little-endian "
            "PLY (vertex pool + triangles, G1/G2/G3 decode model) and emit "
            "a schema-versioned JSON summary (export-summary-v1) to "
            "stdout. Classified failures (missing-geometry-store, "
            "undecoded-variant, malformed-*) exit 1 with a machine-"
            "readable error_class JSON line on stderr."
        ),
    )
    add_version_argument(parser)
    parser.add_argument(
        "file", type=Path, help="path to a .CATPart/.CATProduct file"
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="output PLY path (default: the input file with the .ply suffix)",
    )
    args = parser.parse_args(argv)
    code = _run_export(args.file, args.output, as_json=True)
    if code == 0:
        emit_deprecation_if_legacy("export")
    return code


def main_rewrite(argv: list[str] | None = None) -> int:
    """Entry point of the ``catpart-rewrite`` console script (N-520, #889).

    Exit codes: 0 when the rewritten file is byte-identical to the input,
    1 on a classified refusal or mismatch (one JSON line on stderr), 2 on
    usage errors (argparse). The output path is required, so the writer
    never writes next to the input by default.
    """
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
    add_version_argument(parser)
    parser.add_argument("file", type=Path, help="path to a .CATPart/.CATProduct file")
    parser.add_argument(
        "-o", "--output", type=Path, required=True, help="path of the rewritten file"
    )
    args = parser.parse_args(argv)
    code = _run_rewrite(args.file, args.output)
    if code == 0:
        emit_deprecation_if_legacy("dev rewrite")
    return code


def main(argv: list[str] | None = None) -> int:
    """Entry point of the unified ``cardis`` CLI (and ``python -m catpart``).

    Provides five user subcommands (``inspect``, ``export``, ``describe``,
    ``diff``, ``assembly``) that print compact text by default and emit
    schema-versioned JSON with ``--json``, plus a ``dev`` subcommand group
    for internal research tools (``fitness``, ``rewrite``).
    """
    from catpart.assembly import cli as assembly_cli
    from catpart.describe.cli import (
        add_arguments as describe_add_arguments,
        run as describe_run,
    )
    from catpart.diff import __main__ as diff_cli

    parser = argparse.ArgumentParser(
        prog="cardis",
        description=(
            "CARDIS: inspect, export, describe, diff, and analyze CATIA V5 "
            ".CATPart and .CATProduct files without CATIA."
        ),
    )
    add_version_argument(parser)
    subparsers = parser.add_subparsers(
        dest="command",
        metavar="COMMAND",
        required=True,
    )

    # 1. inspect
    p_inspect = subparsers.add_parser(
        "inspect",
        help="inspect file header, version, containers, and trailer",
        description=(
            "Inspect a CATIA V5 .CATPart/.CATProduct file. Prints a compact "
            "text summary by default, or schema-v1 JSON with --json."
        ),
    )
    p_inspect.add_argument(
        "file", type=Path, help="path to a .CATPart/.CATProduct file"
    )
    p_inspect.add_argument(
        "--json",
        action="store_true",
        help="emit the schema-v1 JSON report instead of compact text",
    )

    # 2. export
    p_export = subparsers.add_parser(
        "export",
        help="export decoded 3D geometry to a binary PLY mesh",
        description=(
            "Export decoded geometry of a CATIA V5 .CATPart/.CATProduct file "
            "as a binary little-endian PLY mesh. Prints a compact summary by "
            "default, or export-summary-v1 JSON with --json."
        ),
    )
    p_export.add_argument(
        "file", type=Path, help="path to a .CATPart/.CATProduct file"
    )
    p_export.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="output PLY path (default: the input file with the .ply suffix)",
    )
    p_export.add_argument(
        "--json",
        action="store_true",
        help="emit the export-summary-v1 JSON document instead of compact text",
    )

    # 3. describe
    p_describe = subparsers.add_parser(
        "describe",
        help="describe units, size, features, parameters, and assemblies",
        description=(
            "Describe a CATIA V5 .CATPart/.CATProduct file. Prints compact "
            "prompt text by default, or describe-v1 JSON with --json."
        ),
    )
    describe_add_arguments(p_describe)

    # 4. diff
    p_diff = subparsers.add_parser(
        "diff",
        help="compare two versions of a .CATPart/.CATProduct file",
        description=(
            "Compare two CATIA V5 .CATPart/.CATProduct files. Prints a "
            "compact summary by default, or version-diff-v1 JSON with --json."
        ),
    )
    diff_cli.add_arguments(p_diff)

    # 5. assembly
    p_assembly = subparsers.add_parser(
        "assembly",
        help="build and summarize the assembly graph of a .CATProduct",
        description=(
            "Build the assembly graph of a .CATProduct file. Prints a "
            "compact summary by default, or assembly-graph-v1 JSON with --json."
        ),
    )
    assembly_cli.add_arguments(p_assembly)

    # 6. dev (internal research tools)
    p_dev = subparsers.add_parser(
        "dev",
        help="internal research and developer tools (fitness, rewrite)",
        description="Internal research and developer commands.",
    )
    dev_subparsers = p_dev.add_subparsers(
        dest="dev_command",
        metavar="DEV_COMMAND",
        required=True,
    )

    p_fitness = dev_subparsers.add_parser(
        "fitness",
        help="run the ADR-0001 fitness protocol over the corpus manifest",
        description=(
            "Run the fitness protocol (ADR-0001) over the corpus manifest. "
            "Defaults assume the repository layout."
        ),
    )
    p_fitness.add_argument(
        "--manifest",
        type=Path,
        default=Path("manifests/corpus-manifest.csv"),
        help="corpus manifest CSV (default: manifests/corpus-manifest.csv "
        "relative to the working directory)",
    )
    p_fitness.add_argument(
        "--corpus-root",
        type=Path,
        default=None,
        help="root the manifest's local_path entries resolve against "
        "(default: the repository root derived from the manifest location)",
    )
    p_fitness.add_argument(
        "--fitness-dir",
        type=Path,
        default=None,
        help="directory holding history.jsonl and reports/ "
        "(default: <repository root>/fitness)",
    )

    p_rewrite = dev_subparsers.add_parser(
        "rewrite",
        help="round-trip writer v0 for .CATPart/.CATProduct files",
        description=(
            "Round-trip writer v0: re-serialise parsed structures and emit "
            "a rewrite-summary JSON document."
        ),
    )
    p_rewrite.add_argument(
        "file", type=Path, help="path to a .CATPart/.CATProduct file"
    )
    p_rewrite.add_argument(
        "-o", "--output", type=Path, required=True, help="path of the rewritten file"
    )

    args = parser.parse_args(argv)

    if args.command == "inspect":
        return _run_inspect(args.file, as_json=args.json, prog="cardis inspect")
    if args.command == "export":
        return _run_export(args.file, args.output, as_json=args.json)
    if args.command == "describe":
        return describe_run(args, p_describe)
    if args.command == "diff":
        return diff_cli.run(args, prog="cardis diff")
    if args.command == "assembly":
        return assembly_cli.run(args, prog="cardis assembly")
    if args.command == "dev":
        if args.dev_command == "fitness":
            return _run_fitness(
                args.manifest,
                args.corpus_root,
                args.fitness_dir,
                prog="cardis dev fitness",
            )
        if args.dev_command == "rewrite":
            return _run_rewrite(args.file, args.output)
    parser.error("unknown command")
    return 2
