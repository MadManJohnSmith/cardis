"""Canonical CLI, export format, top-level API, and legacy alias metadata.

Single source of truth consumed by:
- :mod:`catpart.cli` for ``cardis --help`` and ``python -m catpart --help``;
- the corpus-free documentation drift gate (``tests/test_cli_docs_drift.py``),
  which checks ``src/catpart/__init__.py``, ``pyproject.toml``, ``README.md``,
  ``README.es.md``, ``site/`` pages, and ``docs/architecture.md`` against these
  definitions.
"""

from __future__ import annotations

from catpart.export.writer import SUPPORTED_FORMATS

#: Canonical mesh export formats (sourced directly from :mod:`catpart.export`).
SUPPORTED_EXPORT_FORMATS: tuple[str, ...] = SUPPORTED_FORMATS

#: Human-readable uppercase format list, e.g. ``"PLY, STL, OBJ, GLB"``.
EXPORT_FORMAT_LIST: str = ", ".join(fmt.upper() for fmt in SUPPORTED_EXPORT_FORMATS)

#: Canonical public subcommands for ``cardis <subcommand>`` and ``python -m catpart``.
PUBLIC_SUBCOMMANDS: tuple[tuple[str, str], ...] = (
    ("inspect", "Inspect a .CATPart/.CATProduct file and emit schema-v1 JSON"),
    (
        "export",
        f"Export decoded geometry as {EXPORT_FORMAT_LIST} "
        "(single file or batch directory export) and emit a JSON summary",
    ),
    ("render", "Render decoded geometry to a 2D PNG image and emit a JSON summary"),
    ("describe", "Describe a .CATPart/.CATProduct as prompt text or describe-v1 JSON"),
    ("diff", "Compare two .CATPart/.CATProduct documents"),
    ("assembly", "Build the assembly graph of a .CATProduct"),
    ("properties", "Compute guarded mass properties (surface area, volume, centroid) as JSON"),
)

#: Ordered names of the public ``cardis`` subcommands.
PUBLIC_SUBCOMMAND_NAMES: tuple[str, ...] = tuple(name for name, _ in PUBLIC_SUBCOMMANDS)

#: Subcommands that retain ``cardis-*`` / ``catpart-*`` aliases.
LEGACY_ALIAS_SUBCOMMANDS: tuple[str, ...] = (
    "inspect",
    "export",
    "render",
    "describe",
    "diff",
    "properties",
)

#: Prefixes used for legacy hyphenated console script aliases in ``pyproject.toml``.
LEGACY_ALIAS_PREFIXES: tuple[str, ...] = ("cardis-", "catpart-")

#: Exact legacy console script names installed in ``pyproject.toml``.
LEGACY_ALIAS_SCRIPTS: tuple[str, ...] = tuple(
    f"{prefix}{cmd}"
    for prefix in LEGACY_ALIAS_PREFIXES
    for cmd in LEGACY_ALIAS_SUBCOMMANDS
)

#: Curated top-level callables exposed by :mod:`catpart`.
TOP_LEVEL_API_CALLABLES: tuple[str, ...] = (
    "build_assembly_graph",
    "build_export",
    "build_inspect_report",
    "compute_mass_properties_from_flags",
    "describe_file",
    "diff_versions",
    "export_mesh",
    "to_prompt",
)

#: Curated top-level non-callable constants exposed by :mod:`catpart`.
TOP_LEVEL_API_CONSTANTS: tuple[str, ...] = ("SUPPORTED_FORMATS", "__version__")

#: Public exception hierarchy exposed by :mod:`catpart`.
TOP_LEVEL_API_EXCEPTIONS: tuple[str, ...] = (
    "AssemblyGraphError",
    "CatpartError",
    "DescribeError",
    "ExportError",
    "NotACatiaContainerError",
)

#: Complete sorted ``__all__`` contract for :mod:`catpart`.
TOP_LEVEL_API_EXPORTS: tuple[str, ...] = tuple(
    sorted((*TOP_LEVEL_API_CALLABLES, *TOP_LEVEL_API_CONSTANTS, *TOP_LEVEL_API_EXCEPTIONS))
)
