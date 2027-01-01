"""CARDIS: reader for CATIA V5 ``.CATPart``/``.CATProduct`` binaries.

The distribution is ``cardis`` (first published as ``catpart-parser``);
the import name stays ``catpart``.

The package is Python-first, src-layout, with a stdlib-only core
(ADR-0002: docs/adr/0002-python-first-parser.md). Parser docstrings cite
the Phase 1 evidence note (docs/evidence/2026-11-07-container-triage.md)
and the byte ranges that justify each structure they parse.
"""

from catpart._cli_contract import package_version
from catpart.assembly import AssemblyGraphError, build_assembly_graph
from catpart.cli import build_inspect_report
from catpart.describe import DescribeError, describe as _describe, to_prompt
from catpart.diff import diff_versions
from catpart.errors import CatpartError
from catpart.export import SUPPORTED_FORMATS, export_mesh
from catpart.export.properties import compute_mass_properties_from_flags
from catpart.geometry import ExportError, build_export
from catpart.header import NotACatiaContainerError

# Not ``describe``: that name is the ``catpart.describe`` subpackage.
describe_file = _describe

__version__ = package_version()

__all__ = [
    "AssemblyGraphError",
    "CatpartError",
    "DescribeError",
    "ExportError",
    "NotACatiaContainerError",
    "SUPPORTED_FORMATS",
    "__version__",
    "build_assembly_graph",
    "build_export",
    "build_inspect_report",
    "compute_mass_properties_from_flags",
    "describe_file",
    "diff_versions",
    "export_mesh",
    "to_prompt",
]
