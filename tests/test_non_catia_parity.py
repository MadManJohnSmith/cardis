"""N-104 (#803): Python, the native port and the shipped WASM agree on the
kind and the L1 classification of the 6 ``magic_ok=no`` Dev files.

The expected labels live in ``tests/fixtures/non-catia-labels.csv`` (one
row per file, keyed by sha256; rows from
``docs/evidence/data/dyn-142-l1-fails.csv``): five files of 32 bytes or
more describe with kind ``not-a-catpart`` and classify
``missing-invariant``; the 11-byte ``templates/AssemblyTemplate.CATProduct``
placeholder is refused as ``not-catia-container`` (dyn-154, PR #244).
Which invariant fails first is deliberately not pinned here (N-103, #802,
reorders the invariants); every engine must report the same one.

The three engines:

- Python: :func:`catpart.fitness.runner._classify_file` (in-process).
- Native port: :func:`catpart.fitness.speed.classify_file_rust` over the
  release ``fidelity-cli`` (built on demand, or a LOUD skip).
- WASM: ``decode_inspect`` of the shipped bundle (``site/viewer/pkg``)
  under node, its document post-processed by
  :func:`catpart.fitness.speed.classify_port_document` (a LOUD skip when
  node is missing).

The corpus-free pins run the placeholder (its bytes are the committed
word itself, as in ``tests/test_dyn154_l1_crash_repro.py``) through all
three. The corpus pin reads the 6 real files from ``$CATPART_CORPUS``
(the root holding ``corpus/...``) and skips when it is unset; it is
local-only (ADR-0003) and never opens a held-out file — the table holds
Dev rows only, and each file's sha256 is checked before it is decoded.
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from catpart.cli import build_inspect_report
from catpart.fitness.runner import (
    CLASS_CRASH,
    CLASS_NOT_CATIA_CONTAINER,
    _classify_file,
)
from catpart.fitness.speed import (
    PORT_INSPECT_REFUSAL_CLASSES,
    classify_file_rust,
    classify_port_document,
    resolve_port_binary,
)

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "tests" / "fixtures" / "non-catia-labels.csv"
DYN142_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-142-l1-fails.csv"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
SHIPPED_PKG = ROOT / "site" / "viewer" / "pkg"
STUB = b"placeholder"
STUB_SHA256 = "4097889236a2af26c293033feb964c4cf118c0224e0d063fec0a89e9d0569ef2"

#: One node process decodes every path in argv with the bundle's
#: ``decode_inspect`` and prints one JSON line per path. The boundary
#: hands a Rust ``None`` over as a present key holding ``undefined``
#: (``serde_wasm_bindgen``), which ``JSON.stringify`` would drop; the
#: replacer writes it as ``null``, the schema's spelling, so the key
#: set survives the transport.
NODE_INSPECT = """
import { readFileSync } from "node:fs";
import { join } from "node:path";
const [pkgDir, ...paths] = process.argv.slice(1);
const { initSync, decode_inspect } = await import(join(pkgDir, "port.js"));
initSync({ module: readFileSync(join(pkgDir, "port_bg.wasm")) });
for (const path of paths) {
  let row;
  try {
    row = { ok: true, document: decode_inspect(readFileSync(path)) };
  } catch (err) {
    const cls = err && typeof err === "object" && "error_class" in err ? err.error_class : null;
    row = { ok: false, error_class: cls, raw: cls ? null : String(err) };
  }
  process.stdout.write(JSON.stringify(row, (_, v) => (v === undefined ? null : v)) + "\\n");
}
"""


def _labels() -> list[dict[str, str]]:
    with LABELS.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _port_bin_or_skip() -> Path:
    try:
        return resolve_port_binary(build_if_missing=True)
    except FileNotFoundError as exc:
        pytest.skip(
            "port release binary unavailable (build it with "
            "`cargo build --release --locked` in port/): " + str(exc)
        )


def _wasm_classify(paths: list[Path]) -> list[tuple[str, dict | None]]:
    """(classification, document) per path through the shipped bundle."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not on PATH: the shipped-WASM leg needs node >= 18")
    proc = subprocess.run(
        [node, "--input-type=module", "-e", NODE_INSPECT, str(SHIPPED_PKG), *map(str, paths)],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    out: list[tuple[str, dict | None]] = []
    for line in proc.stdout.splitlines():
        row = json.loads(line)
        if row["ok"]:
            classification, _, document = classify_port_document(row["document"])
            out.append((classification, document))
        else:
            assert row["error_class"] in PORT_INSPECT_REFUSAL_CLASSES, row
            out.append((row["error_class"], None))
    assert len(out) == len(paths)
    return out


def _load_fidelity_harness():
    spec = importlib.util.spec_from_file_location(
        "fidelity_run", ROOT / "scripts" / "fidelity_run.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- the committed table -------------------------------------------------


def test_labels_cover_exactly_the_six_magic_less_dev_files() -> None:
    labels = _labels()
    with DYN142_CSV.open(newline="", encoding="utf-8") as fh:
        dyn142 = {row["sha256"]: row for row in csv.DictReader(fh)}
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        magic_less = {row["sha256"]: row for row in csv.DictReader(fh) if row["magic_ok"] == "no"}
    assert len(labels) == 6
    assert {row["sha256"] for row in labels} == set(dyn142) == set(magic_less)
    for row in labels:
        manifest_row = magic_less[row["sha256"]]
        assert manifest_row["split"] == "dev"
        assert (row["path"], row["local_path"], row["size_bytes"]) == (
            manifest_row["path"],
            manifest_row["local_path"],
            manifest_row["size_bytes"],
        )
    refused = [row for row in labels if int(row["size_bytes"]) < 32]
    assert [(row["sha256"], row["kind"], row["classification"]) for row in refused] == [
        (STUB_SHA256, "", CLASS_NOT_CATIA_CONTAINER)
    ]
    described = [row for row in labels if int(row["size_bytes"]) >= 32]
    assert {(row["kind"], row["classification"]) for row in described} == {
        ("not-a-catpart", "missing-invariant")
    }


def test_port_refusal_classes_are_the_runner_classes() -> None:
    assert set(PORT_INSPECT_REFUSAL_CLASSES) == {CLASS_CRASH, CLASS_NOT_CATIA_CONTAINER}


def test_fidelity_l1_double_refusal_needs_equal_classes() -> None:
    """The native harness no longer counts a ``crash`` port refusal as a
    match for the Python side's ``not-catia-container`` (N-104)."""
    harness = _load_fidelity_harness()
    python = harness.SeamResult(
        "python", 1, b"", b"catpart-inspect: error: not a CATIA V5 container: header needs 32 bytes, got 11\n", 0.0, False
    )

    def port(error_class: str):
        line = json.dumps({"error_class": error_class, "detail": "x"}).encode()
        return harness.SeamResult("port", 1, b"", line, 0.0, False)

    assert harness.compare_row(python, port("not-catia-container"), 1.0) == (harness.OUTCOME_MATCH, "")
    outcome, detail = harness.compare_row(python, port("crash"), 1.0)
    assert outcome == harness.OUTCOME_CLASS_MISMATCH
    assert detail == "error_class python=not-catia-container port=crash"


# --- the placeholder, corpus-free ---------------------------------------------


def test_placeholder_same_label_on_python_port_and_wasm(tmp_path: Path) -> None:
    assert hashlib.sha256(STUB).hexdigest() == STUB_SHA256
    path = tmp_path / "AssemblyTemplate.CATProduct"
    path.write_bytes(STUB)
    assert _classify_file(path)[0] == CLASS_NOT_CATIA_CONTAINER
    port_bin = _port_bin_or_skip()
    assert classify_file_rust(path, port_bin) == (
        CLASS_NOT_CATIA_CONTAINER,
        "not a CATIA V5 container: header needs 32 bytes, got 11",
        None,
    )
    assert _wasm_classify([path]) == [(CLASS_NOT_CATIA_CONTAINER, None)]


# --- the 6 corpus files (local-only) ------------------------------------------


def test_six_corpus_files_same_kind_and_classification_on_all_engines() -> None:
    root = os.environ.get("CATPART_CORPUS")
    if not root:
        pytest.skip("CATPART_CORPUS unset: the 6 Dev files are local-only (ADR-0003)")
    labels = _labels()
    paths = [Path(root) / row["local_path"] for row in labels]
    missing = [str(p) for p in paths if not p.is_file()]
    if missing:
        pytest.skip(f"{len(missing)} of the 6 files are not under CATPART_CORPUS, e.g. {missing[0]}")
    for row, path in zip(labels, paths, strict=True):
        assert hashlib.sha256(path.read_bytes()).hexdigest() == row["sha256"], path
    port_bin = _port_bin_or_skip()
    wasm = _wasm_classify(paths)
    for row, path, (wasm_class, wasm_doc) in zip(labels, paths, wasm, strict=True):
        py_class, py_error, py_doc = _classify_file(path)
        port_class, port_error, port_doc = classify_file_rust(path, port_bin)
        expected_kind = row["kind"] or None
        observed = {
            "python": (py_class, (py_doc or {}).get("kind")),
            "port": (port_class, (port_doc or {}).get("kind")),
            "wasm": (wasm_class, (wasm_doc or {}).get("kind")),
        }
        assert set(observed.values()) == {(row["classification"], expected_kind)}, (row["path"], observed)
        if py_doc is not None:
            # The described files: one document, one first failing invariant.
            assert port_doc == py_doc == build_inspect_report(path), row["path"]
            assert wasm_doc == py_doc, row["path"]
            assert port_error == py_error, row["path"]
