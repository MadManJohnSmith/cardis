"""N-705: the three issue forms exist, ask for the N-issue fields and are documented."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / ".github" / "ISSUE_TEMPLATE"
COMMON = ("plan-id", "parent", "context", "done-when", "blocked-by")
EXPECTED = {
    "lever.yml": COMMON + ("size", "metric", "parts", "reproduce", "do", "agent-spec"),
    "census-shard.yml": COMMON + ("shard", "parts", "reproduce", "agent-spec"),
    "owner-decision.yml": COMMON + ("options", "recommendation", "unblocks"),
}


def _ids(text: str) -> list[str]:
    return re.findall(r"^    id: ([a-z-]+)$", text, flags=re.MULTILINE)


def test_each_form_asks_for_its_fields():
    assert sorted(path.name for path in TEMPLATES.glob("*.yml")) == sorted(EXPECTED)
    for name, fields in EXPECTED.items():
        text = (TEMPLATES / name).read_text(encoding="utf-8")
        ids = _ids(text)
        assert len(ids) == len(set(ids)), name
        assert set(fields) <= set(ids), (name, set(fields) - set(ids))
        assert re.search(r"^name: \S", text, flags=re.MULTILINE), name
        assert re.search(r"^description: \S", text, flags=re.MULTILINE), name
        assert '"needs-triage"' in text, name
        assert "\t" not in text, name


def test_forms_are_referenced_in_the_tracker_doc():
    doc = (ROOT / "docs" / "agents" / "issue-tracker.md").read_text(encoding="utf-8")
    for name in EXPECTED:
        assert f"`{name}`" in doc
