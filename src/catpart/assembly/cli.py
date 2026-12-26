"""CLI of the assembly graph: ``python -m catpart.assembly FILE [--json]``.

Exit codes follow the repository convention (``catpart-inspect``):
0 on success, 1 on file-level failures (missing/unreadable file, a graph
that fails its schema), 2 on usage errors (argparse).  ``--json`` prints
the full schema-validated graph document; without it a compact human
summary is printed.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from catpart._errors import (
    ERROR_ASSEMBLY,
    ERROR_NOT_CATIA,
    ERROR_UNREADABLE_FILE,
    EXIT_OK,
    emit_error,
    validate_catia_file,
)
from catpart._prog import prog_name
from catpart.assembly.graph import (
    DEFAULT_MAX_DEPTH,
    AssemblyGraphError,
    build_assembly_graph,
    summarize,
)
from catpart.header import NotACatiaContainerError


def main(argv: list[str] | None = None) -> int:
    prog = prog_name("python -m catpart.assembly")
    parser = argparse.ArgumentParser(
        prog=prog,
        description=(
            "Build the assembly graph of a CATIA V5 .CATProduct file, "
            "including product and part nodes, instance transforms, "
            "constraints, cycles, and unresolved references."
        ),
    )
    parser.add_argument("file", type=Path, help="path to a .CATProduct file")
    parser.add_argument(
        "--json", action="store_true",
        help="print the full graph document as JSON instead of the summary",
    )
    parser.add_argument(
        "--no-parts", action="store_true",
        help="do not decode part meshes (structure only: no part bbox)",
    )
    parser.add_argument(
        "--max-depth", type=int, default=DEFAULT_MAX_DEPTH,
        help=f"product-tree depth bound (default: {DEFAULT_MAX_DEPTH})",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="include internal diagnostic details in error messages",
    )
    args = parser.parse_args(argv)
    try:
        validate_catia_file(args.file)
    except OSError as exc:
        return emit_error(prog, ERROR_UNREADABLE_FILE, str(exc), debug=args.debug)
    except NotACatiaContainerError as exc:
        return emit_error(
            prog,
            ERROR_NOT_CATIA,
            str(exc),
            debug=args.debug,
            debug_detail=getattr(exc, "debug_detail", None),
        )
    try:
        graph = build_assembly_graph(
            args.file, resolve_parts=not args.no_parts, max_depth=args.max_depth
        )
    except OSError as exc:
        return emit_error(prog, ERROR_UNREADABLE_FILE, str(exc), debug=args.debug)
    except (AssemblyGraphError, ValueError) as exc:
        return emit_error(prog, ERROR_ASSEMBLY, str(exc), debug=args.debug)
    if args.json:
        sys.stdout.write(graph.to_json())
        return EXIT_OK
    summary = summarize(graph)
    print(f"root {summary['root']}")
    print(
        f"  nodes {summary['nodes']} "
        f"(products {summary['products']}, parts {summary['parts']}) "
        f"edges {summary['edges']} leaves {summary['leaves']} "
        f"(with bbox {summary['leaves_with_bbox']}) "
        f"instances {summary['instance_total']}"
    )
    print(f"  constraints {summary['constraints']} cycles {summary['cycles']}")
    if summary["unresolved"]:
        print("  unresolved " + json.dumps(summary["unresolved"], sort_keys=True))
    else:
        print("  unresolved none")
    return EXIT_OK


if __name__ == "__main__":  # pragma: no cover - exercised through __main__
    sys.exit(main())
