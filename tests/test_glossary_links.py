"""CI-safe link check for the domain, agent, design and spec docs.

Every repo-relative Markdown link must resolve to a path that exists in the
checkout, so a glossary term or an ADR can never point at a note that was
renamed or never committed. External URLs and pure anchors are out of scope.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
#: Inline links, reference definitions and HTML anchors that target a file URI.
_LOCAL_URI_LINK_RE = re.compile(r"""(\]\(\s*<?|(?m:^\s*\[[^\]]+\]:\s*<?)|href=["'])file://""")
EXTERNAL_PREFIXES = ("http://", "https://", "mailto:", "#")


def _domain_docs() -> list[Path]:
    return [
        ROOT / "GLOSSARY.md",
        ROOT / "docs" / "ROADMAP.md",
        *sorted((ROOT / "docs" / "adr").glob("*.md")),
    ]


def _repo_relative_links(text: str) -> list[tuple[str, str]]:
    """Return (raw target, path without anchor) for repo-relative links."""
    links = []
    for target in LINK_RE.findall(text):
        if target.startswith(EXTERNAL_PREFIXES):
            continue
        path = target.split("#", 1)[0]
        if path:
            links.append((target, path))
    return links


def _resolves_in_repo(doc: Path, path: str) -> bool:
    """A target outside the checkout is broken even if this machine has it."""
    target = (doc.parent / path).resolve()
    return target.is_relative_to(ROOT) and target.exists()


def test_glossary_and_adr_links_exist() -> None:
    broken = []
    for doc in _domain_docs():
        for target, path in _repo_relative_links(doc.read_text(encoding="utf-8")):
            if not _resolves_in_repo(doc, path):
                broken.append(f"{doc.relative_to(ROOT)} -> {target}")
    assert not broken, "broken repo-relative links:\n" + "\n".join(broken)


def test_every_glossary_term_has_a_source_link() -> None:
    text = (ROOT / "GLOSSARY.md").read_text(encoding="utf-8")
    entries = re.split(r"(?m)^\*\*", text)[1:]
    missing = [
        entry.split("**", 1)[0]
        for entry in entries
        if not LINK_RE.search(entry)
    ]
    assert not missing, "glossary terms without a source link: " + ", ".join(missing)


def test_agent_design_and_spec_doc_links_exist() -> None:
    """Code spans are skipped: they quote link syntax, they are not links."""
    broken = []
    for folder in ("agents", "design", "specs"):
        for doc in sorted((ROOT / "docs" / folder).rglob("*.md")):
            text = doc.read_text(encoding="utf-8")
            text = re.sub(r"(?s)```.*?```|`[^`\n]*`", "x", text)
            for target, path in _repo_relative_links(text):
                if not _resolves_in_repo(doc, path):
                    broken.append(f"{doc.relative_to(ROOT)} -> {target}")
    assert not broken, "broken repo-relative links:\n" + "\n".join(broken)


def test_no_doc_links_to_a_local_home_directory() -> None:
    local = [
        str(doc.relative_to(ROOT))
        for doc in sorted((ROOT / "docs").rglob("*.md"))
        if _LOCAL_URI_LINK_RE.search(doc.read_text(encoding="utf-8"))
    ]
    assert not local, "links to one machine's files: " + ", ".join(local)
