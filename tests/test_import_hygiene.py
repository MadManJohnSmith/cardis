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


_IMPORT_ERROR_NAMES = frozenset({"ImportError", "ModuleNotFoundError"})


def _catches_import_error(expr: ast.expr | None) -> bool:
    """Return True if an ``except`` type expression catches ImportError."""
    if expr is None:
        return False
    if isinstance(expr, ast.Name):
        return expr.id in _IMPORT_ERROR_NAMES
    if isinstance(expr, ast.Attribute):
        return expr.attr in _IMPORT_ERROR_NAMES
    if isinstance(expr, ast.Tuple):
        return any(_catches_import_error(elt) for elt in expr.elts)
    return False


def guarded_internal_imports(source: str) -> list[tuple[int, str]]:
    """Return ``(lineno, target)`` for intra-package imports under ``except ImportError``.

    Flags relative imports (``from .foo import bar``) and ``catpart`` imports
    inside ``try`` blocks that handle ``ImportError`` or ``ModuleNotFoundError``.
    Optional stdlib or third-party imports are ignored.
    """
    tree = ast.parse(source)
    findings: list[tuple[int, str]] = []
    seen: set[tuple[int, str]] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Try, ast.TryStar)):
            continue
        if not any(_catches_import_error(h.type) for h in node.handlers):
            continue
        for stmt in node.body:
            for inner in ast.walk(stmt):
                if isinstance(inner, ast.Import):
                    for alias in inner.names:
                        if alias.name.split(".")[0] == "catpart":
                            key = (inner.lineno, alias.name)
                            if key not in seen:
                                seen.add(key)
                                findings.append(key)
                elif isinstance(inner, ast.ImportFrom):
                    if inner.level > 0:
                        target = "." * inner.level + (inner.module or "")
                        key = (inner.lineno, target)
                        if key not in seen:
                            seen.add(key)
                            findings.append(key)
                    elif inner.module and inner.module.split(".")[0] == "catpart":
                        key = (inner.lineno, inner.module)
                        if key not in seen:
                            seen.add(key)
                            findings.append(key)
    return findings


def test_no_guarded_internal_imports() -> None:
    offenders = {
        f"{path.relative_to(SRC_CATPART)}: {hits}"
        for path in sorted(SRC_CATPART.rglob("*.py"))
        if (hits := guarded_internal_imports(path.read_text(encoding="utf-8")))
    }
    assert not offenders, (
        f"intra-package imports guarded by ImportError in core: {offenders}"
    )


def test_checker_flags_guarded_internal_import(tmp_path: Path) -> None:
    violating = tmp_path / "violating_shim.py"
    violating.write_text(
        "try:\n"
        "    from .exact_types import FaceGroup\n"
        "except ImportError:\n"
        "    FaceGroup = None\n"
        "\n"
        "try:\n"
        "    from catpart.brep.exact_types import FaceSurface\n"
        "except ModuleNotFoundError:\n"
        "    FaceSurface = None\n"
        "\n"
        "try:\n"
        "    import catpart.brep.exact_types\n"
        "except (ImportError, OSError):\n"
        "    pass\n"
        "\n"
        "try:\n"
        "    import tomllib\n"
        "except ImportError:\n"
        "    tomllib = None\n",
        encoding="utf-8",
    )
    assert guarded_internal_imports(violating.read_text(encoding="utf-8")) == [
        (2, ".exact_types"),
        (7, "catpart.brep.exact_types"),
        (12, "catpart.brep.exact_types"),
    ]

