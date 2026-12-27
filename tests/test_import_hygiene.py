"""The stdlib-only constraint on the package core (ADR-0002, ticket #11).

Acceptance criterion: "Core modules import nothing outside the standard
library." This is a packaging constraint, not one of Spec A's two behavior
seams, so it is pinned statically: every ``src/catpart`` module's AST may
only import standard-library modules or the package itself. A
byte-compiled check (as opposed to importing and introspecting
``sys.modules``) sees the declared imports of every module, including
ones a test run never executes.

The second test feeds the checker a violating synthetic module, proving
the guard can fail (it is not a check that passes by construction).
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

SRC_CATPART = Path(__file__).resolve().parents[1] / "src" / "catpart"

_ALLOWED_ROOTS = frozenset(sys.stdlib_module_names) | {"catpart"}


def nonstdlib_roots(source: str) -> set[str]:
    """Root modules of absolute imports outside :data:`_ALLOWED_ROOTS`.

    Relative imports (``from . import x``) are intra-package by
    definition and never reported.
    """
    roots: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            roots.update(
                alias.name.split(".")[0]
                for alias in node.names
                if alias.name.split(".")[0] not in _ALLOWED_ROOTS
            )
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            root = node.module.split(".")[0]
            if root not in _ALLOWED_ROOTS:
                roots.add(root)
    return roots


_IMPORT_ERROR_NAMES = frozenset({"ImportError", "ModuleNotFoundError"})


def _catches_import_error(handler: ast.ExceptHandler) -> bool:
    """Return True if *handler* catches ``ImportError`` or ``ModuleNotFoundError``."""
    exc_type = handler.type
    if exc_type is None:
        return False
    nodes = exc_type.elts if isinstance(exc_type, ast.Tuple) else [exc_type]
    for node in nodes:
        if isinstance(node, ast.Name) and node.id in _IMPORT_ERROR_NAMES:
            return True
        if isinstance(node, ast.Attribute) and node.attr in _IMPORT_ERROR_NAMES:
            return True
    return False


def _intrapackage_import_targets(statements: list[ast.stmt]) -> list[str]:
    """Return descriptions of intra-package ``catpart`` or relative imports in *statements*."""
    targets: list[str] = []
    for stmt in statements:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] == "catpart":
                        targets.append(f"L{node.lineno}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    prefix = "." * node.level
                    mod = node.module or ""
                    targets.append(f"L{node.lineno}: from {prefix}{mod} import ...")
                elif node.module and node.module.split(".")[0] == "catpart":
                    targets.append(f"L{node.lineno}: from {node.module} import ...")
    return targets


def intrapackage_import_error_shims(source: str) -> list[str]:
    """Find ``try/except ImportError|ModuleNotFoundError`` blocks wrapping intra-package imports."""
    violations: list[str] = []
    try_types = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, try_types) and any(
            _catches_import_error(handler) for handler in node.handlers
        ):
            violations.extend(_intrapackage_import_targets(node.body))
    return violations


def test_core_imports_are_stdlib_only() -> None:
    offenders = {
        f"{path.relative_to(SRC_CATPART)}: {sorted(roots)}"
        for path in sorted(SRC_CATPART.rglob("*.py"))
        if (roots := nonstdlib_roots(path.read_text(encoding="utf-8")))
    }
    assert not offenders, f"non-stdlib imports in core: {offenders}"


def test_checker_flags_nonstdlib_import(tmp_path: Path) -> None:
    violating = tmp_path / "violating.py"
    violating.write_text("import requests\nfrom os.path import join\n", encoding="utf-8")
    assert nonstdlib_roots(violating.read_text(encoding="utf-8")) == {"requests"}


def test_no_intrapackage_import_error_shims() -> None:
    offenders = {
        f"{path.relative_to(SRC_CATPART)}: {violations}"
        for path in sorted(SRC_CATPART.rglob("*.py"))
        if (
            violations := intrapackage_import_error_shims(
                path.read_text(encoding="utf-8")
            )
        )
    }
    assert not offenders, (
        f"intra-package ImportError shims are forbidden in src/catpart/: {offenders}"
    )


def test_checker_flags_intrapackage_import_error_shim(tmp_path: Path) -> None:
    violating = tmp_path / "violating_shim.py"
    violating.write_text(
        "try:\n"
        "    from .exact_types import FaceGroup\n"
        "except ImportError:\n"
        "    FaceGroup = None\n"
        "try:\n"
        "    from catpart.brep.quadric_intersections import signed_distance\n"
        "except (ModuleNotFoundError, AttributeError):\n"
        "    signed_distance = None\n"
        "try:\n"
        "    import tomllib\n"
        "except ImportError:\n"
        "    tomllib = None\n",
        encoding="utf-8",
    )
    violations = intrapackage_import_error_shims(violating.read_text(encoding="utf-8"))
    assert len(violations) == 2
    assert any(".exact_types" in item for item in violations)
    assert any("catpart.brep.quadric_intersections" in item for item in violations)
    assert not any("tomllib" in item for item in violations)
