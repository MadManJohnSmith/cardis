"""The CARDIS names of the console tools (2026-12-21 rename).

Every tool is installed as ``cardis-<tool>`` and, for scripts written
before the rename, still as ``catpart-<tool>``: both names run the same
function, and the help text shows the name the user typed.
"""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

from catpart._prog import prog_name

ROOT = Path(__file__).resolve().parents[1]


def test_every_tool_has_a_cardis_name_and_keeps_its_old_one() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["name"] == "cardis"
    scripts = project["scripts"]
    old = {k: v for k, v in scripts.items() if k.startswith("catpart-")}
    new = {k: v for k, v in scripts.items() if k.startswith("cardis-")}
    assert old, "the catpart-* names stay installed"
    assert {k.replace("catpart-", "cardis-", 1): v for k, v in old.items()} == new


def test_help_shows_the_name_the_tool_was_started_with(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["/venv/bin/cardis-export"])
    assert prog_name("catpart-export") == "cardis-export"
    monkeypatch.setattr(sys, "argv", ["/venv/bin/catpart-export"])
    assert prog_name("catpart-export") == "catpart-export"
    monkeypatch.setattr(sys, "argv", ["C:\\\\venv\\\\Scripts\\\\cardis-export.exe".replace("\\\\", "/")])
    assert prog_name("catpart-export") == "cardis-export"
    monkeypatch.setattr(sys, "argv", ["pytest"])
    assert prog_name("catpart-export") == "catpart-export"


def _load_pypi_readme():
    import importlib.util

    spec = importlib.util.spec_from_file_location("pypi_readme", ROOT / "scripts" / "pypi_readme.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_pypi_readme_has_no_relative_link() -> None:
    import re

    mod = _load_pypi_readme()
    out = mod.absolutize((ROOT / "README.md").read_text(encoding="utf-8"))
    targets = re.findall(r"\]\(([^)\s]+)\)", out)
    assert targets
    assert all(re.match(r"^(https?:|#|mailto:)", t) for t in targets), [t for t in targets if not t.startswith("http")]
    assert "](https://github.com/MadManJohnSmith/cardis/blob/main/docs/results.md)" in out
    assert "](https://raw.githubusercontent.com/MadManJohnSmith/cardis/main/docs/readme-assets/viewer-demo.gif)" in out


def test_pypi_readme_absolutize_pins_explicit_ref() -> None:
    import re

    mod = _load_pypi_readme()
    raw = (ROOT / "README.md").read_text(encoding="utf-8")

    for ref in ("v2.0.0a1", "dae0c85586ca4200d62c75cfd695abac93a95c27"):
        out = mod.absolutize(raw, ref=ref)
        targets = re.findall(r"\]\(([^)\s]+)\)", out)
        assert targets
        assert all(re.match(r"^(https?:|#|mailto:)", t) for t in targets)
        assert f"](https://github.com/MadManJohnSmith/cardis/blob/{ref}/docs/results.md)" in out
        assert f"](https://raw.githubusercontent.com/MadManJohnSmith/cardis/{ref}/docs/readme-assets/viewer-demo.gif)" in out
        assert "](https://github.com/MadManJohnSmith/cardis/blob/main/docs/results.md)" not in out
        assert "](https://raw.githubusercontent.com/MadManJohnSmith/cardis/main/docs/readme-assets/viewer-demo.gif)" not in out


def test_pypi_readme_cli_ref_flag_and_default(tmp_path: Path) -> None:
    mod = _load_pypi_readme()
    raw = (ROOT / "README.md").read_text(encoding="utf-8")

    pinned_copy = tmp_path / "README-pinned.md"
    pinned_copy.write_text(raw, encoding="utf-8")
    assert mod.main(["pypi_readme.py", "--ref", "v2.0.0a1", str(pinned_copy)]) == 0
    pinned_out = pinned_copy.read_text(encoding="utf-8")
    assert "](https://github.com/MadManJohnSmith/cardis/blob/v2.0.0a1/docs/results.md)" in pinned_out
    assert "](https://raw.githubusercontent.com/MadManJohnSmith/cardis/v2.0.0a1/docs/readme-assets/viewer-demo.gif)" in pinned_out

    default_copy = tmp_path / "README-default.md"
    default_copy.write_text(raw, encoding="utf-8")
    assert mod.main(["pypi_readme.py", str(default_copy)]) == 0
    default_out = default_copy.read_text(encoding="utf-8")
    assert "](https://github.com/MadManJohnSmith/cardis/blob/main/docs/results.md)" in default_out
    assert "](https://raw.githubusercontent.com/MadManJohnSmith/cardis/main/docs/readme-assets/viewer-demo.gif)" in default_out
