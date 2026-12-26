"""CARDIS: reader for CATIA V5 ``.CATPart``/``.CATProduct`` binaries.

The distribution is ``cardis`` (first published as ``catpart-parser``);
the import name stays ``catpart``.

The package is Python-first, src-layout, with a stdlib-only core
(ADR-0002: docs/adr/0002-python-first-parser.md). Parser docstrings cite
the Phase 1 evidence note (docs/evidence/2026-11-07-container-triage.md)
and the byte ranges that justify each structure they parse.
"""

from __future__ import annotations

import importlib
from typing import Any

from catpart._prog import get_version
from catpart.describe.describe import describe

__version__ = get_version()

__all__ = [
    "__version__",
    "build_assembly_graph",
    "build_export",
    "build_inspect_report",
    "describe",
    "diff_versions",
]

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "build_assembly_graph": ("catpart.assembly", "build_assembly_graph"),
    "build_export": ("catpart.geometry", "build_export"),
    "build_inspect_report": ("catpart.cli", "build_inspect_report"),
    "diff_versions": ("catpart.diff", "diff_versions"),
}


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    value = getattr(importlib.import_module(module_name), attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
