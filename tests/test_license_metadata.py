"""The dual license (AGPL-3.0-only + commercial) is declared everywhere it ships.

Corpus-free. Guards against any package manifest drifting back to the
Apache-2.0 of v1.0, and against the legal files losing their holder/contact.
"""

import json
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPDX = "AGPL-3.0-only"
HOLDER = "Alan Daniel Salas Parada"
CONTACT = "alandanielsalas@gmail.com"
COMMERCIAL_CONTACT = "licensing@cardis.dev"
LICENSING_URL = "https://madmanjohnsmith.github.io/cardis/licensing.html"


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_license_file_is_gnu_agpl_v3():
    head = read("LICENSE").splitlines()[:2]
    assert head[0].strip() == "GNU AFFERO GENERAL PUBLIC LICENSE"
    assert head[1].strip() == "Version 3, 19 November 2007"


@pytest.mark.parametrize(
    ("rel", "needles"),
    [
        ("COMMERCIAL.md", (HOLDER, COMMERCIAL_CONTACT, LICENSING_URL, SPDX, "Apache")),
        ("CLA.md", (HOLDER, CONTACT, SPDX)),
        ("THIRD_PARTY_NOTICES.md", (HOLDER, CONTACT)),
    ],
)
def test_legal_files_name_holder_and_contact(rel, needles):
    text = read(rel)
    for needle in needles:
        assert needle in text, f"{rel} does not mention {needle!r}"


def test_commercial_md_omits_personal_gmail():
    assert CONTACT not in read("COMMERCIAL.md")


def test_pyproject_declares_dual_license():
    project = tomllib.loads(read("pyproject.toml"))["project"]
    assert project["license"] == SPDX
    assert project["license-files"] == ["LICENSE", "COMMERCIAL.md", "THIRD_PARTY_NOTICES.md"]
    assert {"name": HOLDER, "email": CONTACT} in project["authors"]


@pytest.mark.parametrize("rel", ["port/Cargo.toml", "port/fuzz/Cargo.toml"])
def test_cargo_manifests_declare_agpl(rel):
    assert tomllib.loads(read(rel))["package"]["license"] == SPDX


@pytest.mark.parametrize("rel", ["port/pkg/package.json", "site/viewer/pkg/package.json"])
def test_shipped_wasm_packages_declare_agpl(rel):
    assert json.loads(read(rel))["license"] == SPDX
