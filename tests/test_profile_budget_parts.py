"""#870: the part-list reader of the budget profiler driver.

The driver runs on the build VM with a committed list file, so its parsing
is pinned here: a header or a comment is not a part, a sha256 is cut to its
sha12, duplicates collapse, and the manifest join keeps the list's order.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "triage" / "profile_budget_parts.py"


def _load():
    spec = importlib.util.spec_from_file_location("profile_budget_parts", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


driver = _load()


def test_read_part_ids_skips_headers_and_dedupes(tmp_path):
    listing = tmp_path / "parts.csv"
    listing.write_text(
        "sha12,subcluster\n"
        "ab1c7b09f52a,over-fit-budget\n"
        "AB1C7B09F52AFF,over-fit-budget\n"
        "ccbb7862d8b280b5781a3365d430ee8140595b81f2e61312e04e913af516c64e,over-fit-budget\n"
        "# a comment\n"
        "\n",
        encoding="utf-8",
    )
    assert driver.read_part_ids(listing) == ["ab1c7b09f52a", "ccbb7862d8b2"]


def test_resolve_keeps_the_list_order_and_rejects_unknown(tmp_path):
    manifest = tmp_path / "manifest.csv"
    manifest.write_text(
        "sha256,local_path\n"
        + "bb" * 32
        + ",corpus/b.CATPart\n"
        + "aa" * 32
        + ",corpus/a.CATPart\n",
        encoding="utf-8",
    )
    rows = driver.resolve(manifest, ["aaaaaaaaaaaa", "bbbbbbbbbbbb"])
    assert [row["local_path"] for row in rows] == [
        "corpus/a.CATPart",
        "corpus/b.CATPart",
    ]
    try:
        driver.resolve(manifest, ["cccccccccccc"])
    except SystemExit as exc:
        assert "cccccccccccc" in str(exc)
    else:  # pragma: no cover - resolve must stop on an unknown part
        raise AssertionError("an unknown part must not be silently dropped")
