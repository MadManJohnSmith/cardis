"""Link/path check for docs/agents/START.md (N-901, #933)."""

from __future__ import annotations

import importlib
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
START = ROOT / "docs" / "agents" / "START.md"


def test_start_exists() -> None:
    assert START.is_file()


def test_entry_files_link_start_in_first_five_lines() -> None:
    for name in ("AGENTS.md", "CLAUDE.md"):
        lines = (ROOT / name).read_text(encoding="utf-8").splitlines()[:5]
        assert any("docs/agents/START.md" in ln for ln in lines), name


def _tokens() -> list[str]:
    return re.findall(r"`([^`]+)`", START.read_text(encoding="utf-8"))


def test_script_paths_in_start_exist() -> None:
    # Backtick tokens that look like repo-relative paths.
    missing = []
    for tok in _tokens():
        if "/" in tok and not tok.startswith("http") and " " not in tok:
            # strip trailing punctuation
            p = tok.strip().rstrip(".,")
            if (ROOT / p).exists():
                continue
            # only flag paths that look like files/scripts/docs
            if p.startswith(("scripts/", "docs/", "tests/", "src/", "port/", "manifests/")):
                missing.append(p)
    assert not missing, "missing paths in START.md:\n" + "\n".join(missing)


def test_bare_script_names_in_start_resolve_to_one_file() -> None:
    for tok in _tokens():
        if "/" in tok or not tok.endswith(".py") or " " in tok:
            continue
        matches = [
            path
            for path in ROOT.rglob(tok)
            if not {".git", ".venv", "node_modules"} & set(path.parts)
        ]
        assert len(matches) == 1, f"{tok}: {len(matches)} matches in the repo"


def test_module_paths_in_start_resolve() -> None:
    for tok in _tokens():
        if "/" in tok or " " in tok or tok.endswith((".md", ".py")) or "." not in tok:
            continue
        module, _, attribute = tok.rpartition(".")
        try:
            spec = importlib.util.find_spec(module)
        except ModuleNotFoundError:
            spec = None
        assert spec is not None, f"{tok}: module {module} does not import"
        if attribute:
            imported = importlib.import_module(module)
            assert hasattr(imported, attribute), f"{tok}: {module} has no {attribute}"
