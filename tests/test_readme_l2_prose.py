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
    assert figures["declined"] == "85"
    assert figures["dup_pin"] == "740"
    assert figures["nomarker"] == "188/240"
    assert len(seen) == 12


def test_stale_figure_is_reported(tmp_path, monkeypatch):
    module = _load()
    for name in ("README.md", "README.es.md"):
        text = (module.ROOT / name).read_text(encoding="utf-8")
        (tmp_path / name).write_text(
            text.replace("85 passing Dev", "84 passing Dev"), encoding="utf-8"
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
    assert any("README.md" in error and "declined 84" in error for error in errors)
