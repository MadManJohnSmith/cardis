"""``catpart-describe`` / ``python -m catpart.describe`` CLI (dyn-35).

Follows the repository's CLI conventions (:mod:`catpart.cli`): argparse
with a ``prog`` name and a ``file`` positional; exit 0 on success, 1 on
classified file-level failures (one machine-readable JSON
``{"error_class": ..., "detail": ...}`` line on stderr), 2 on usage
errors.  The default output is the compact prompt text; ``--json`` emits
the full schema-validated description.

``--byte-map`` is an opt-in alternative view: it partitions the file's
bytes into the semantic byte map of :mod:`catpart.byte_map` instead of
describing the document.  Without the flag the output is unchanged.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from catpart.byte_map import LAYER_STORAGE, DocumentByteMap, map_document_bytes
from catpart.describe.describe import DescribeError, describe, to_prompt
from catpart._prog import add_version_argument, emit_deprecation_if_legacy, prog_name

_TOP_ENTRIES = 5
_TOP_BLOCKS = 5


def _ranked(table: dict[str, int]) -> list[tuple[str, int]]:
    """Entries by descending byte count, ties broken by name (deterministic)."""
    return sorted(table.items(), key=lambda item: (-item[1], item[0]))


def _byte_map_document(byte_map: DocumentByteMap) -> dict:
    """The deterministic JSON document of one byte map."""
    summary = byte_map.summary()
    return {
        "total_bytes": byte_map.size,
        "mapped_bytes": summary["mapped_bytes"],
        "unmapped_bytes": summary["unmapped_bytes"],
        "coverage_fraction": summary["coverage"],
        "summary": summary,
        "spans": [span.to_dict() for span in byte_map.spans],
    }


def _storage_blocks(byte_map: DocumentByteMap, top: int = _TOP_BLOCKS) -> list:
    blocks = [span for span in byte_map.spans if span.semantic_layer == LAYER_STORAGE]
    blocks.sort(key=lambda span: (-span.length, span.start))
    return blocks[:top]


def _byte_map_text(byte_map: DocumentByteMap, *, max_tokens: int) -> str:
    """Compact, deterministic byte-map summary bounded by ``max_tokens``."""
    summary = byte_map.summary()
    lines = [
        (
            f"byte map: {summary['size']} bytes, "
            f"{summary['mapped_bytes']} mapped ({summary['coverage']:.1%}), "
            f"{summary['unmapped_bytes']} unmapped, "
            f"{summary['spans']} top-level spans"
        )
    ]
    layers = _ranked(summary["by_layer"])
    layer_text = ", ".join(f"{name} {count}" for name, count in layers) or "(none)"
    lines.append(f"  layers: {layer_text}")
    blocks = _storage_blocks(byte_map)
    if blocks:
        block_text = ", ".join(
            f"{span.label or span.kind} [{span.start},{span.end}) {span.length}"
            for span in blocks
        )
    else:
        block_text = "(none)"
    lines.append(f"  storage blocks: {block_text}")
    lines.append(f"  unmapped: {summary['unmapped_bytes']}")
    text = "\n".join(lines) + "\n"
    budget = max_tokens * 4
    if len(text) > budget:
        text = text[: max(0, budget - 16)].rstrip() + "\n[truncated]\n"
    return text


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """Register describe arguments on ``parser``."""
    parser.add_argument("file", type=Path, help="path to a .CATPart/.CATProduct file")
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit the full describe-v1 JSON document instead of the prompt text",
    )
    parser.add_argument(
        "--no-mesh",
        action="store_true",
        help="skip the tessellation/geometry sections (fast; bbox, area, volume "
        "and face groups stay null with a reason)",
    )
    parser.add_argument(
        "--exact",
        action="store_true",
        help="also attempt the exact STEP export and record valid/refusal (slow)",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=1024,
        help="token budget of the default prompt text (default: 1024)",
    )
    parser.add_argument(
        "--byte-map",
        action="store_true",
        help="emit the semantic byte map of the file instead of the description "
        "(with --json: the full spans document; otherwise a compact summary)",
    )


def run(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Execute the describe CLI given parsed ``args``."""
    if args.max_tokens < 1:
        parser.error("--max-tokens must be a positive integer")
    if args.byte_map:
        try:
            data = args.file.read_bytes()
        except OSError as exc:
            error = DescribeError("unreadable-file", f"{args.file}: {exc}")
            json.dump(
                {"error_class": error.error_class, "detail": error.detail}, sys.stderr
            )
            sys.stderr.write("\n")
            return 1
        byte_map = map_document_bytes(data)
        if args.json:
            json.dump(_byte_map_document(byte_map), sys.stdout, indent=2)
            sys.stdout.write("\n")
        else:
            sys.stdout.write(_byte_map_text(byte_map, max_tokens=args.max_tokens))
        return 0
    try:
        description = describe(args.file, mesh=not args.no_mesh, exact=args.exact)
        if args.json:
            json.dump(description.to_dict(), sys.stdout, indent=2)
            sys.stdout.write("\n")
        else:
            sys.stdout.write(to_prompt(description, max_tokens=args.max_tokens))
    except DescribeError as exc:
        json.dump({"error_class": exc.error_class, "detail": exc.detail}, sys.stderr)
        sys.stderr.write("\n")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point of the describer.  Returns the process exit code."""
    parser = argparse.ArgumentParser(
        prog=prog_name("catpart-describe"),
        description=(
            "Describe a CATIA V5 .CATPart/.CATProduct as one structured, "
            "honest document: file facts, units, bbox/area/volume, feature "
            "and parameter inventory, constraints, assembly instances with "
            "poses, face-group surface families with fit residuals, exact "
            "STEP status (with --exact) and the known unknowns of the format "
            "with byte fractions. Default output is compact prompt text; "
            "--json emits the full schema-validated description."
        ),
    )
    add_version_argument(parser)
    add_arguments(parser)
    args = parser.parse_args(argv)
    code = run(args, parser)
    if code == 0:
        emit_deprecation_if_legacy("describe")
    return code
