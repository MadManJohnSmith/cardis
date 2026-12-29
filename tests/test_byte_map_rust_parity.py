"""Python<->Rust parity for the semantic byte map (dyn-71).

The Rust twin of ``catpart.byte_map.map_document_bytes`` lives in
``port/src/byte_map.rs``. Its integration test
``port/tests/byte_map_parity.rs`` carries a JSON bridge
(``dump_documents_for_parity``): when ``BYTE_MAP_PARITY_DIR`` names a
directory, every ``*.bin`` fixture in it is mapped and the Rust
``to_dict()`` document is written as the sibling ``*.json``.

This test builds the corpus-free synthetic corpus (the same
``fixtures_gen`` shapes the Python byte-map suite uses, plus the
canonical assembly fixture), drives that bridge once per session, and
asserts the Rust document is exactly the Python
``map_document_bytes(data).to_dict()`` document. The bridge is skipped —
never silently passed — when the pinned Rust toolchain is not installed,
unless ``BYTE_MAP_PARITY_REQUIRE=1`` is set (as in the CI ``port`` job),
in which case an unavailable harness fails loudly via ``pytest.fail``.

The bridge is a test-harness file exchange only: no fixture is committed,
no generated artifact leaves the pytest temporary directory, and a bare
``cargo test`` never writes anything (the bridge is inert without the
environment variable).
"""

from __future__ import annotations

import json
import os
import random
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from catpart.byte_map import map_document_bytes
from catpart.fixtures_assembly import fixture_assembly_canonical
from fixtures_gen import build_catpart, build_fixture

REPO_ROOT = Path(__file__).resolve().parents[1]
PORT_DIR = REPO_ROOT / "port"
TOOLCHAIN_FILE = PORT_DIR / "rust-toolchain.toml"
PARITY_TEST = "dump_documents_for_parity"


# ---------------------------------------------------------------------------
# harness discovery


def _pinned_channel() -> str | None:
    """The `channel` pinned by port/rust-toolchain.toml, or None."""
    if not TOOLCHAIN_FILE.is_file():
        return None
    for line in TOOLCHAIN_FILE.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped.startswith("channel"):
            continue
        _, _, value = stripped.partition("=")
        return value.strip().strip('"')
    return None


def _harness_unavailable() -> str | None:
    """Why the Rust bridge cannot run here, or None when it can."""
    if shutil.which("cargo") is None:
        return "cargo is not on PATH (the Rust port is a dev dependency)"
    pinned = _pinned_channel()
    rustup = shutil.which("rustup")
    if rustup is None:
        # A non-rustup cargo: only the pinned channel can compile the
        # crate (edition 2024 plus the pinned lint/toolchain policy).
        if pinned is None:
            return None
        proc = subprocess.run(
            ["cargo", "--version"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0 or pinned not in proc.stdout:
            return (
                f"cargo is not the pinned Rust toolchain {pinned} "
                "(run `rustup toolchain install` inside port/)"
            )
        return None
    if pinned is None:
        return None
    proc = subprocess.run(
        [rustup, "toolchain", "list"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return f"rustup toolchain list failed: {proc.stderr.strip()}"
    installed = {
        line.split()[0].split("-")[0]
        for line in proc.stdout.splitlines()
        if line.strip()
    }
    if pinned not in installed:
        return (
            f"the pinned Rust toolchain {pinned} is not installed "
            "(run `rustup toolchain install` inside port/)"
        )
    return None


# ---------------------------------------------------------------------------
# synthetic corpus (mirrors tests/test_byte_map.py)


def _framed(name: str) -> bytes:
    raw = name.encode("ascii")
    return bytes((len(raw) + 1,)) + raw


def _samples() -> list[tuple[str, bytes]]:
    assembly = fixture_assembly_canonical(seed=42)
    return [
        ("empty", b""),
        ("one-byte", b"\x01"),
        ("short", b"\x00" * 31),
        ("header-only", b"\x00" * 32),
        ("zeros", b"\x00" * 500),
        ("garbage", bytes(range(256)) * 3),
        ("random", random.Random(7).randbytes(4096)),
        ("part", build_fixture("part", seed=1)),
        ("product", build_fixture("product", seed=2)),
        ("dual-region", build_fixture("part", seed=4, variant="dual-region")),
        ("geometry", build_fixture("part", seed=3, variant="geometry")),
        (
            "truncated-table",
            build_fixture("part", seed=5, variant="truncated-table"),
        ),
        (
            "missing-trailer",
            build_fixture("part", seed=6, variant="missing-trailer"),
        ),
        (
            "spec-tree",
            build_catpart(
                payload=b"\xfe"
                + _framed("Length")
                + b"\xe6"
                + struct.pack("<d", 12.5)
            ),
        ),
        ("assembly", assembly.product_bytes),
        ("part-prefix", build_fixture("part", seed=1)[:1013]),
    ]


@pytest.fixture(scope="module")
def samples() -> list[tuple[str, bytes]]:
    return _samples()


def _require_parity() -> bool:
    return os.environ.get("BYTE_MAP_PARITY_REQUIRE") == "1"


@pytest.fixture(scope="module")
def rust_documents(
    tmp_path_factory: pytest.TempPathFactory,
    samples: list[tuple[str, bytes]],
) -> dict[str, dict]:
    reason = _harness_unavailable()
    if reason is not None:
        if _require_parity():
            pytest.fail(
                f"BYTE_MAP_PARITY_REQUIRE=1 but native Rust unavailable: {reason}"
            )
        pytest.skip(reason)
    work = tmp_path_factory.mktemp("byte_map_parity")
    for name, data in samples:
        (work / f"{name}.bin").write_bytes(data)
    env = dict(os.environ)
    env["BYTE_MAP_PARITY_DIR"] = str(work)
    proc = subprocess.run(
        [
            "cargo",
            "test",
            "--locked",
            "--test",
            "byte_map_parity",
            PARITY_TEST,
            "--",
            "--exact",
            "--nocapture",
        ],
        cwd=PORT_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=900,
    )
    assert proc.returncode == 0, (
        "the Rust byte-map parity bridge failed\n"
        f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    )
    documents: dict[str, dict] = {}
    for name, _ in samples:
        path = work / f"{name}.json"
        assert path.is_file(), f"the bridge did not write {path.name}"
        documents[name] = json.loads(path.read_text(encoding="utf-8"))
    return documents


# ---------------------------------------------------------------------------
# tests


def test_samples_cover_the_required_shapes(samples: list[tuple[str, bytes]]) -> None:
    names = {name for name, _ in samples}
    assert {
        "empty",
        "one-byte",
        "short",
        "header-only",
        "garbage",
        "random",
        "part",
        "product",
        "geometry",
        "assembly",
    } <= names
    assert len(samples) >= 14


def test_rust_matches_python_exactly(
    samples: list[tuple[str, bytes]],
    rust_documents: dict[str, dict],
) -> None:
    failures = []
    for name, data in samples:
        expected = map_document_bytes(data).to_dict()
        if rust_documents[name] != expected:
            failures.append(name)
    assert not failures, f"Python<->Rust byte maps diverged: {failures}"


def test_rust_partitions_are_exact_and_account_for_every_byte(
    samples: list[tuple[str, bytes]],
    rust_documents: dict[str, dict],
) -> None:
    for name, data in samples:
        document = rust_documents[name]
        assert document["size"] == len(data), name
        spans = document["spans"]
        summary = document["summary"]
        assert summary["size"] == len(data), name
        assert summary["covered_bytes"] == len(data), name
        assert summary["spans"] == len(spans), name
        assert (
            summary["mapped_bytes"] + summary["unmapped_bytes"] == len(data)
        ), name
        assert sum(summary["by_layer"].values()) == len(data), name
        assert sum(summary["by_kind"].values()) == len(data), name
        assert sum(summary["by_confidence"].values()) == len(data), name
        if not data:
            assert spans == [], name
            assert summary["coverage"] == 0.0, name
            continue
        position = 0
        for span in spans:
            assert span["start"] == position, name
            assert span["end"] > span["start"], name
            assert span["length"] == span["end"] - span["start"], name
            position = span["end"]
        assert position == len(data), name
        assert sum(span["length"] for span in spans) == len(data), name


def test_children_stay_inside_their_parent(
    rust_documents: dict[str, dict],
) -> None:
    seen = 0
    for document in rust_documents.values():
        for span in document["spans"]:
            for child in span["children"]:
                seen += 1
                assert span["start"] <= child["start"] < child["end"] <= span["end"]
    assert seen > 0, "the synthetic corpus must exercise nested children"


def _iter_spans(spans: list[dict]):
    for span in spans:
        yield span
        yield from _iter_spans(span["children"])


def test_known_semantic_labels_are_present(
    rust_documents: dict[str, dict],
) -> None:
    layers = {
        span["semantic_layer"]
        for document in rust_documents.values()
        for span in _iter_spans(document["spans"])
    }
    assert {
        "header",
        "container_table",
        "storage_block",
        "geometry_store",
        "spec_tree",
        "assembly",
        "trailer",
    } <= layers
    kinds = {
        span["kind"]
        for document in rust_documents.values()
        for span in _iter_spans(document["spans"])
    }
    assert {
        "outer_header",
        "container_record",
        "container_names",
        "storage_block",
        "store_body",
        "store_catalog_tail",
        "spec_name",
        "parameter_value",
        "transform_129b",
        "structure_pool",
        "pool_item",
        "registration_block",
        "trailer",
        "unmapped_gap",
    } <= kinds
    confidences = {
        span["confidence"]
        for document in rust_documents.values()
        for span in _iter_spans(document["spans"])
    }
    assert confidences <= {
        "confirmed",
        "candidate",
        "inference",
        "negative",
        "unknown",
    }
    assert {"confirmed", "candidate", "unknown"} <= confidences


def test_python_side_is_deterministic(samples: list[tuple[str, bytes]]) -> None:
    for name, data in samples:
        assert map_document_bytes(data).to_dict() == map_document_bytes(
            bytearray(data)
        ).to_dict(), name
