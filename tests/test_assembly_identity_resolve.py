"""Corpus-free tests for the dyn-56 assembly identity resolution tier.

The tier is exercised on synthetic buffers only (never a corpus file):

- :func:`catpart.assembly.resolve.identity_sources` extracts the CATIA
  identity-block save-time document name, the root product name and the root
  PartNumber from the specification tree -- each only when uniquely present;
- :class:`catpart.assembly.resolve.Resolver` keeps the dyn-46 ladder
  bit-identical, consults the identity index lazily, resolves only a unique
  candidate, stops as ambiguous on several and never matches a path-shaped
  reference by identity;
- :class:`catpart.assembly.graph._FileIndex` wires the tier to sibling
  documents under one root.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import catia_identity_block

from catpart.assembly.graph import _FileIndex
from catpart.assembly.resolve import (
    ABSENT,
    AMBIGUOUS,
    EXACT,
    IDENTITY,
    NORMALISED,
    SOURCE_IDENTITY_BLOCK,
    SOURCE_ROOT_PART_NUMBER,
    SOURCE_ROOT_PRODUCT,
    Resolver,
    identity_key,
    identity_names,
    identity_sources,
)


def frame(text: str) -> bytes:
    """One length-framed specification-tree name (the dyn-14 framing law)."""
    run = text.encode("ascii")
    return bytes([len(run) + 1]) + run


def tree(*names: str) -> bytes:
    return b"".join(frame(name) for name in names)


# ---------------------------------------------------------------------------
# identity sources


def test_identity_block_document_name_is_a_source() -> None:
    data = catia_identity_block(b"Saved_Name.CATPart")
    assert identity_sources(data) == [("Saved_Name", SOURCE_IDENTITY_BLOCK)]
    assert identity_names(data) == ["Saved_Name"]


def test_root_product_and_part_number_are_sources() -> None:
    data = tree("ASMPRODUCT", "RootDoc", "_PartNumber", "_Definition", "PN123")
    assert identity_sources(data) == [
        ("RootDoc", SOURCE_ROOT_PRODUCT),
        ("PN123", SOURCE_ROOT_PART_NUMBER),
    ]


def test_part_number_without_definition_attribute() -> None:
    data = tree("ASMPRODUCT", "RootDoc", "_PartNumber", "PN9")
    assert identity_sources(data) == [
        ("RootDoc", SOURCE_ROOT_PRODUCT),
        ("PN9", SOURCE_ROOT_PART_NUMBER),
    ]


def test_repeated_root_records_claim_nothing() -> None:
    data = tree(
        "ASMPRODUCT", "RootA", "ASMPRODUCT", "RootB",
        "_PartNumber", "_Definition", "PN1", "_PartNumber", "_Definition", "PN2",
    )
    # Two ASMPRODUCT and two _PartNumber records: the root is not identified.
    assert identity_sources(data) == []


def test_token_and_empty_names_are_not_identity_names() -> None:
    data = tree("ASMPRODUCT", "_Component", "_PartNumber", "_BagRepsList")
    assert identity_sources(data) == []


def test_identity_sources_are_deduplicated() -> None:
    data = (
        catia_identity_block(b"Same.CATPart")
        + tree("ASMPRODUCT", "Same", "_PartNumber", "Same")
    )
    assert identity_sources(data) == [("Same", SOURCE_IDENTITY_BLOCK)]


def test_identity_key_strips_extension_and_case() -> None:
    assert identity_key("Saved_Name.CATPart") == "saved_name"
    assert identity_key(" saved_name ") == "saved_name"


# ---------------------------------------------------------------------------
# Resolver identity tier


def loader(mapping: dict[str, list[str]]):
    calls: list[int] = []

    def load() -> dict[str, list[str]]:
        calls.append(1)
        return mapping

    return load, calls


def test_identity_resolves_a_unique_candidate() -> None:
    load, calls = loader({"sub/Plate.CATPart": ["PN123"]})
    resolver = Resolver(["sub/Plate.CATPart"], identity_loader=load)
    resolution = resolver.resolve("pn123")
    assert (resolution.status, resolution.rule) == (NORMALISED, IDENTITY)
    assert resolution.candidate == "sub/Plate.CATPart"
    assert resolution.resolved
    assert calls == [1]


def test_identity_is_lazy_and_cached() -> None:
    load, calls = loader({"Plate.CATPart": ["PN123"]})
    resolver = Resolver(["Plate.CATPart"], identity_loader=load)
    assert calls == []
    resolver.resolve("PN123")
    resolver.resolve("PN123")
    resolver.resolve("Other")
    assert calls == [1]


def test_identity_ambiguity_never_guesses() -> None:
    load, _calls = loader({
        "a/Plate.CATPart": ["PN123"],
        "b/Plate.CATPart": ["PN123"],
    })
    resolver = Resolver(["a/Plate.CATPart", "b/Plate.CATPart"],
                        identity_loader=load)
    resolution = resolver.resolve("PN123")
    assert resolution.status == AMBIGUOUS
    assert resolution.candidate is None
    assert resolution.rule == IDENTITY
    assert "2 identity candidates" in resolution.detail


def test_identity_never_matches_a_path_shaped_reference() -> None:
    load, calls = loader({"Plate.CATPart": ["PN123"]})
    resolver = Resolver(["Plate.CATPart"], identity_loader=load)
    resolution = resolver.resolve("sub/PN123")
    assert resolution.status == ABSENT
    assert resolution.candidate is None
    assert calls == []  # the identity index is never consulted for a path


def test_ladder_wins_before_identity() -> None:
    load, calls = loader({"Plate.CATPart": ["Plate"]})
    resolver = Resolver(["Plate.CATPart"], identity_loader=load)
    resolution = resolver.resolve("Plate")
    assert (resolution.status, resolution.rule) == (EXACT, "")
    assert calls == []


def test_identity_only_indexes_known_paths() -> None:
    load, _calls = loader({
        "Plate.CATPart": ["PN123"],
        "elsewhere/Ghost.CATPart": ["PN123"],
    })
    resolver = Resolver(["Plate.CATPart"], identity_loader=load)
    assert resolver.resolve("PN123").candidate == "Plate.CATPart"


def test_identity_absent_when_no_source_claims_the_name() -> None:
    load, _calls = loader({"Plate.CATPart": ["PN123"]})
    resolver = Resolver(["Plate.CATPart"], identity_loader=load)
    resolution = resolver.resolve("Unknown")
    assert resolution.status == ABSENT
    assert resolution.detail == "no file named 'Unknown'"


def test_without_a_loader_the_ladder_is_unchanged() -> None:
    resolver = Resolver(["Bague centrale .CATPart"])
    assert resolver.resolve("Bague centrale").rule == "whitespace"
    assert resolver.resolve("PN123").status == ABSENT
    assert Resolver(["Plate.CATPart"], max_stage=0).resolve("plate").status == EXACT


def test_empty_reference_is_absent_before_identity() -> None:
    load, calls = loader({"Plate.CATPart": ["PN123"]})
    resolver = Resolver(["Plate.CATPart"], identity_loader=load)
    assert resolver.resolve("").status == ABSENT
    assert calls == []


# ---------------------------------------------------------------------------
# graph wiring


def _write_part(path: Path, data: bytes) -> None:
    path.write_bytes(data)


def test_file_index_identity_mode_resolves_a_root_part_number(tmp_path: Path) -> None:
    _write_part(tmp_path / "Widget.CATPart",
                tree("ASMPRODUCT", "Widget", "_PartNumber", "PN42"))
    plain = _FileIndex(tmp_path)
    assert plain.resolve("PN42").status == "missing-file"
    identity = _FileIndex(tmp_path, identity=True)
    resolution = identity.resolve("PN42")
    assert resolution.status == "resolved"
    assert resolution.candidate is not None
    assert resolution.candidate.path == tmp_path / "Widget.CATPart"
    assert resolution.detail.startswith("normalised by identity")


def test_file_index_identity_mode_resolves_an_identity_block(tmp_path: Path) -> None:
    _write_part(tmp_path / "Saved.CATPart",
                catia_identity_block(b"Historical_Name.CATPart"))
    identity = _FileIndex(tmp_path, identity=True)
    resolution = identity.resolve("Historical_Name")
    assert resolution.status == "resolved"
    assert resolution.candidate.path == tmp_path / "Saved.CATPart"


def test_file_index_identity_ambiguity_is_explicit(tmp_path: Path) -> None:
    _write_part(tmp_path / "A.CATPart", tree("ASMPRODUCT", "A", "_PartNumber", "PN1"))
    _write_part(tmp_path / "B.CATPart", tree("ASMPRODUCT", "B", "_PartNumber", "PN1"))
    resolution = _FileIndex(tmp_path, identity=True).resolve("PN1")
    assert resolution.status == "ambiguous-file"


@pytest.mark.parametrize("mode", ["exact", "normalised", "identity"])
def test_build_assembly_graph_accepts_the_modes(mode: str, tmp_path: Path) -> None:
    from catpart.assembly.graph import build_assembly_graph

    product = tmp_path / "Empty.CATProduct"
    product.write_bytes(b"V5_CFV2\x00" + b"\x00" * 24)
    graph = build_assembly_graph(product, resolve_parts=False, resolution=mode)
    assert graph.root.startswith("product:")


def test_build_assembly_graph_rejects_an_unknown_mode(tmp_path: Path) -> None:
    from catpart.assembly.graph import build_assembly_graph

    product = tmp_path / "Empty.CATProduct"
    product.write_bytes(b"not a product")
    with pytest.raises(ValueError, match="resolution must be"):
        build_assembly_graph(product, resolution="magic")
