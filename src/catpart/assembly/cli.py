"""CLI of the assembly graph: ``python -m catpart.assembly FILE [--json]``.

Exit codes follow the repository convention (``catpart-inspect``):
0 on success, 1 on file-level failures (missing/unreadable file, a graph
that fails its schema), 2 on usage errors (argparse).  ``--json`` prints
the full schema-validated graph document; without it a compact human
summary is printed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from catpart._cli_contract import (
    ERROR_UNREADABLE,
    InputValidationError,
    build_parser,
    emit_error,
    quiet_broken_pipe,
)
from catpart.assembly.graph import (
    DEFAULT_MAX_DEPTH,
    AssemblyGraphError,
    build_assembly_graph,
    summarize,
)


@quiet_broken_pipe
def main(argv: list[str] | None = None, *, prog: str | None = None) -> int:
    parser = build_parser(
        "python -m catpart.assembly",
        prog=prog,
        description=(
            "Build the assembly graph of one .CATProduct: product/part "
            "nodes, instance edges with 4x4 transforms in mm, typed "
            "constraints, cycles, unresolved references and instance "
            "counts (schema assembly-graph-v1)."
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
    args = parser.parse_args(argv)
    try:
        graph = build_assembly_graph(
            args.file, resolve_parts=not args.no_parts, max_depth=args.max_depth
        )
    except InputValidationError as exc:
        emit_error(
            parser.prog,
            exc.detail,
            error_class=exc.error_class,
            json_mode=args.json,
        )
        return 1
    except OSError as exc:
        emit_error(
            parser.prog,
            str(exc),
            error_class=ERROR_UNREADABLE,
            json_mode=args.json,
        )
        return 1
    except AssemblyGraphError as exc:
        emit_error(
            parser.prog,
            str(exc),
            error_class="assembly-graph-error",
            json_mode=args.json,
        )
        return 1
    except ValueError as exc:
        emit_error(
            parser.prog,
            str(exc),
            error_class="invalid-input",
            json_mode=args.json,
        )
        return 1
    if args.json:
        sys.stdout.write(graph.to_json())
        return 0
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
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through __main__
    sys.exit(main())
