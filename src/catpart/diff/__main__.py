"""``catpart-diff A B [--json] [--byte-attribution] [--sections]``.

The console script ``catpart-diff`` and ``python -m catpart.diff`` run the
same :func:`main`.

Follows the ``catpart-inspect`` conventions: schema-versioned JSON on
stdout with ``--json``, a one-paragraph deterministic summary otherwise;
file-level failures print ``catpart-diff: error: ...`` on stderr and exit
1; usage errors exit 2 (argparse).

``--byte-attribution`` is opt-in: it adds the semantic byte attribution of
the changed regions (``catpart.diff.byte_attribution``) to the output.  The
default output is unchanged, so ``version-diff-v1`` consumers keep the
exact document they had before.

``--sections`` is opt-in too: it adds the read-side sections of the D1
prototype (``catpart.diff.sections``, merged from
``scripts/triage/catpart_diff.py`` by N-533): document name, container
table changes and the mesh area, closure and approximate A<->B distance.
With either option, ``--json`` wraps the outputs as
``{"version_diff": ..., "byte_attribution": ..., "sections": ...}``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from catpart._cli_contract import (
    quiet_broken_pipe,
    ERROR_UNREADABLE,
    InputValidationError,
    build_parser,
    emit_error,
    validate_catia_file,
)
from catpart.diff.byte_attribution import ByteDiffAttribution, attribute_diff_regions
from catpart.diff.sections import diff_sections, sections_text
from catpart.diff.version_diff import diff_versions, summarize

_TOP_ENTRIES = 5


def _ranked(table: dict[str, int]) -> list[tuple[str, int]]:
    """Entries by descending byte count, ties broken by name (deterministic)."""
    return sorted(table.items(), key=lambda item: (-item[1], item[0]))


def _table_line(label: str, table: dict[str, int], top: int = _TOP_ENTRIES) -> str:
    entries = _ranked(table)
    if not entries:
        return f"  {label}: (none)"
    shown = ", ".join(f"{name} {count}" for name, count in entries[:top])
    if len(entries) > top:
        shown += f", +{len(entries) - top} more"
    return f"  {label}: {shown}"


def _attribution_text(attribution: ByteDiffAttribution) -> str:
    """Concise, deterministic byte-attribution breakdown for a diff summary."""
    lines = [
        (
            "byte attribution: "
            f"{attribution.attributed_bytes}/{attribution.changed_bytes} changed bytes "
            f"attributed ({attribution.explained_fraction:.1%}), "
            f"{attribution.unexplained_bytes} unexplained"
        ),
        _table_line("layers", attribution.by_layer),
        _table_line("containers", attribution.by_container),
        _table_line("confidence", attribution.by_confidence),
        (
            f"  regions: {len(attribution.regions)} listed/"
            f"{attribution.regions_total} total"
            + (" (truncated)" if attribution.truncated else "")
        ),
    ]
    return "\n".join(lines)


@quiet_broken_pipe
def main(argv: list[str] | None = None, *, prog: str | None = None) -> int:
    parser = build_parser(
        "catpart-diff",
        prog=prog,
        description=(
            "Compare two CATIA V5 .CATPart/.CATProduct documents and emit a "
            "schema-versioned structured diff (version-diff-v1): features, "
            "parameters, constraints, product instances and mesh-derived "
            "geometric deltas, each with a confidence label, plus the "
            "bounded unexplained-bytes regions."
        ),
    )
    parser.add_argument("a", type=Path, help="path to the first document")
    parser.add_argument("b", type=Path, help="path to the second document")
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit the full version-diff-v1 JSON document instead of the summary",
    )
    parser.add_argument(
        "--byte-attribution",
        action="store_true",
        help="also attribute the changed bytes to semantic layers "
        "(adds byte_attribution to --json output and a breakdown to the summary)",
    )
    parser.add_argument(
        "--sections",
        action="store_true",
        help="also report the document name, container table changes and the "
        "mesh area, closure and approximate A<->B distance "
        "(adds sections to --json output and lines to the summary)",
    )
    args = parser.parse_args(argv)
    try:
        validate_catia_file(args.a)
        validate_catia_file(args.b)
        a_bytes = args.a.read_bytes()
        b_bytes = args.b.read_bytes()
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
    diff = diff_versions(a_bytes, b_bytes)
    attribution = (
        attribute_diff_regions(a_bytes, b_bytes) if args.byte_attribution else None
    )
    sections = diff_sections(a_bytes, b_bytes) if args.sections else None
    if args.json:
        if attribution is None and sections is None:
            document = diff.to_dict()
        else:
            document = {"version_diff": diff.to_dict()}
            if attribution is not None:
                document["byte_attribution"] = attribution.to_dict()
            if sections is not None:
                document["sections"] = sections
        json.dump(document, sys.stdout, indent=2)
        sys.stdout.write("\n")
    else:
        print(summarize(diff))
        if attribution is not None:
            print(_attribution_text(attribution))
        if sections is not None:
            print(sections_text(sections))
    return 0


if __name__ == "__main__":
    sys.exit(main())
