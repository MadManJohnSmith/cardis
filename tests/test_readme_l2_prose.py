"""N-704: the README L2 quality figures match the accepted run they name."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "triage"
    / "check_readme_l2_prose.py"
)


def _load():
    spec = importlib.util.spec_from_file_location("check_readme_l2_prose", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_readme_prose_matches_the_named_run():
    errors, figures, seen = _load().check()
    assert errors == []
    assert figures["declined"] == "48"
    assert figures["dup_pin"] == "740"
    assert figures["nomarker"] == "203/240"
    assert len(seen) == 15


def test_stale_figure_is_reported(tmp_path, monkeypatch):
    module = _load()
    (tmp_path / "docs").mkdir()
    for name in ("README.md", "README.es.md", "docs/results.md"):
        text = (module.ROOT / name).read_text(encoding="utf-8")
        (tmp_path / name).write_text(
            text.replace("48 passing Dev", "47 passing Dev"), encoding="utf-8"
        )
    (tmp_path / "fitness" / "reports").mkdir(parents=True)
    (tmp_path / "fitness" / "reports" / module.REPORT.name).write_bytes(
        module.REPORT.read_bytes()
    )
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(
        module, "REPORT", tmp_path / "fitness" / "reports" / module.REPORT.name
    )
    errors, _, _ = module.check()
    assert any("README.md" in error and "declined 47" in error for error in errors)
    assert any("docs/results.md" in error and "declined 47" in error for error in errors)


def test_readme_must_link_to_where_the_run_is_named(tmp_path, monkeypatch):
    module = _load()
    (tmp_path / "docs").mkdir()
    for name in ("README.md", "README.es.md", "docs/results.md"):
        text = (module.ROOT / name).read_text(encoding="utf-8")
        if name == "README.md":
            text = text.replace("](docs/results.md)", "](docs/other.md)")
        (tmp_path / name).write_text(text, encoding="utf-8")
    (tmp_path / "fitness" / "reports").mkdir(parents=True)
    (tmp_path / "fitness" / "reports" / module.REPORT.name).write_bytes(
        module.REPORT.read_bytes()
    )
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(
        module, "REPORT", tmp_path / "fitness" / "reports" / module.REPORT.name
    )
    errors, _, _ = module.check()
    assert any("README.md no longer links to docs/results.md" in e for e in errors)
