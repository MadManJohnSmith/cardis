"""AST guard against unreferenced module-level private definitions in ``src/catpart``.

Ruff in ``pyproject.toml`` intentionally selects only ``E4``, ``E7``, ``E9``,
and ``F`` rules, which do not report unused top-level private functions or
constants.  This guard parses ``src/catpart/**/*.py`` with Python's
standard-library ``ast`` module and checks every module-level private function
and constant (single leading underscore, excluding dunder names and ``_``)
against references across ``src/``, ``tests/``, and ``scripts/``.

The second test feeds the checker synthetic modules with unreferenced private
functions and constants, proving the guard fails when dead private code is
introduced.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_CATPART = REPO_ROOT / "src" / "catpart"
SEARCH_ROOTS = (
    REPO_ROOT / "src",
    REPO_ROOT / "tests",
    REPO_ROOT / "scripts",
)

# Intentionally retained private symbols that have documented references
# outside Python source trees.
_ALLOWLIST: frozenset[tuple[str, str]] = frozenset(
    {
        # Documented twin of port/src/identity.rs::NAME_LIMIT
        # (port/src/identity.rs explicitly cites catpart.identity._NAME_LIMIT).
        ("identity.py", "_NAME_LIMIT"),
        # Unused private constant deferred because editing src/catpart/geometry/**
        # requires a corpus-backed A/B CSV (scripts/agents/check_ab_file.py).
        ("geometry/curves.py", "_F32"),
    }
)


def _is_private_name(name: str) -> bool:
    return (
        name.startswith("_")
        and name != "_"
        and not (name.startswith("__") and name.endswith("__"))
    )


def _extract_target_names(target: ast.AST) -> list[str]:
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        names: list[str] = []
        for elt in target.elts:
            names.extend(_extract_target_names(elt))
        return names
    return []


def _top_level_private_defs(tree: ast.Module) -> list[tuple[int, str]]:
    """Return ``(body_index, symbol_name)`` for top-level private functions/constants."""
    defs: list[tuple[int, str]] = []
    for idx, node in enumerate(tree.body):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if _is_private_name(node.name):
                defs.append((idx, node.name))
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for name in _extract_target_names(target):
                    if _is_private_name(name):
                        defs.append((idx, name))
        elif isinstance(node, ast.AnnAssign):
            for name in _extract_target_names(node.target):
                if _is_private_name(name):
                    defs.append((idx, name))
    return defs


def _node_references(node: ast.AST) -> set[str]:
    """Symbol names referenced within a single AST subtree."""
    refs: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
            refs.add(sub.id)
        elif isinstance(sub, ast.Attribute):
            refs.add(sub.attr)
        elif isinstance(sub, ast.ImportFrom):
            for alias in sub.names:
                refs.add(alias.name)
    return refs


def _external_references(tree: ast.Module) -> set[str]:
    """Symbol names referenced across module boundaries (imports / attributes)."""
    refs: set[str] = set()
    for sub in ast.walk(tree):
        if isinstance(sub, ast.Attribute):
            refs.add(sub.attr)
        elif isinstance(sub, ast.ImportFrom):
            for alias in sub.names:
                refs.add(alias.name)
    return refs


def find_unreferenced_private_symbols(
    src_root: Path,
    search_roots: Sequence[Path],
    allowlist: frozenset[tuple[str, str]] = frozenset(),
) -> list[tuple[str, str]]:
    """Return sorted ``(rel_path, symbol_name)`` pairs with zero external references.

    A top-level private function or constant in ``src_root`` is considered
    referenced if it is loaded or accessed anywhere in its own module outside
    its defining top-level statement, or imported / accessed as an attribute
    from any other Python file under ``search_roots``.
    """
    candidates: list[tuple[Path, str, str]] = []
    for path in sorted(src_root.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        defs = _top_level_private_defs(tree)
        if not defs:
            continue
        stmt_refs = [_node_references(stmt) for stmt in tree.body]
        rel = path.relative_to(src_root).as_posix()
        resolved = path.resolve()
        for idx, name in defs:
            if (rel, name) in allowlist:
                continue
            if any(name in refs for j, refs in enumerate(stmt_refs) if j != idx):
                continue
            candidates.append((resolved, rel, name))

    if not candidates:
        return []

    candidate_names = {name for _, _, name in candidates}
    pattern = re.compile(
        r"\b(?:" + "|".join(re.escape(name) for name in sorted(candidate_names)) + r")\b"
    )

    external_files_by_name: dict[str, set[Path]] = {}
    seen_files: set[Path] = set()
    for root in search_roots:
        if not root.exists():
            continue
        for path in sorted(root.rglob("*.py")):
            resolved = path.resolve()
            if resolved in seen_files:
                continue
            seen_files.add(resolved)
            text = path.read_text(encoding="utf-8")
            if not pattern.search(text):
                continue
            try:
                tree = ast.parse(text, filename=str(path))
            except SyntaxError:
                continue
            for name in _external_references(tree) & candidate_names:
                external_files_by_name.setdefault(name, set()).add(resolved)

    unreferenced = [
        (rel, name)
        for resolved, rel, name in candidates
        if not any(
            other != resolved for other in external_files_by_name.get(name, ())
        )
    ]
    return sorted(set(unreferenced))


def test_no_unreferenced_private_symbols_in_catpart() -> None:
    offenders = find_unreferenced_private_symbols(
        SRC_CATPART,
        SEARCH_ROOTS,
        allowlist=_ALLOWLIST,
    )
    formatted = "\n".join(f"  src/catpart/{rel}: {name}" for rel, name in offenders)
    assert not offenders, (
        "Unreferenced top-level private definitions in src/catpart/:\n" + formatted
    )


def test_checker_flags_unreferenced_private_function_and_constant(
    tmp_path: Path,
) -> None:
    src_pkg = tmp_path / "src" / "pkg"
    tests_dir = tmp_path / "tests"
    scripts_dir = tmp_path / "scripts"
    src_pkg.mkdir(parents=True)
    tests_dir.mkdir(parents=True)
    scripts_dir.mkdir(parents=True)

    (src_pkg / "mod.py").write_text(
        """
__all__ = ["public"]
_ = 0
_USED_CONST = 1
_DEAD_CONST = 2
_DEAD_ANN_CONST: int = 3
_USED_IN_SCRIPTS = 4


def _used_locally() -> int:
    return _USED_CONST


def _used_in_tests() -> int:
    return 10


def _dead_func() -> int:
    return 42


def _dead_recursive(n: int) -> int:
    return 0 if n <= 0 else _dead_recursive(n - 1)


def public() -> int:
    return _used_locally()
""".lstrip(),
        encoding="utf-8",
    )
    (tests_dir / "test_mod.py").write_text(
        "from pkg.mod import _used_in_tests\nassert _used_in_tests() == 10\n",
        encoding="utf-8",
    )
    (scripts_dir / "helper.py").write_text(
        "from pkg import mod\nprint(mod._USED_IN_SCRIPTS)\n",
        encoding="utf-8",
    )

    offenders = find_unreferenced_private_symbols(
        src_pkg,
        (tmp_path / "src", tests_dir, scripts_dir),
    )
    assert offenders == [
        ("mod.py", "_DEAD_ANN_CONST"),
        ("mod.py", "_DEAD_CONST"),
        ("mod.py", "_dead_func"),
        ("mod.py", "_dead_recursive"),
    ]
