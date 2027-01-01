"""Tests for single-pass mmap and mesh-decode reuse in ``catpart.fitness.runner``.

Verifies:
- float32-quantized in-memory coverage matches ``measure_ply`` bit-for-bit
  (including rounding and non-finite guards);
- end-to-end equivalence between the single-pass ``python`` engine path and
  the baseline multi-pass fallback path on L1 classifications, L2 verdicts,
  coverage metrics, round-trip records, and exact-STEP text/batch payloads;
- regression guards ensuring each on-disk corpus file maps once, each part
  decodes once (again without face tracking only when the tracked decode raises), ``export_mesh_with_faces`` is skipped when exact-STEP
  is inactive, and ``read_export_ply`` is never called on the ``python`` engine;
- error isolation boundaries (0-byte file, unreadable file, in-loop emitter crash).
"""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path

from catpart.fitness import runner as runner_mod
from catpart.fitness.coverage import measure_ply, measure_quantized_mesh
from catpart.fitness.runner import run_fitness
from catpart.geometry import ply
from catpart.schema import load_schema
from catpart.schema.validate import validate
from fixtures_gen import build_e5_filleted_box, build_fixture
from test_fitness_exact_step import fake_tools
from test_fitness_runner import clean_bytes, manifest_row, write_manifest

REPORT_SCHEMA = load_schema("fitness-report-v0")


def _write_corpus(root: Path, build_catpart) -> Path:
    """Build a diverse synthetic corpus exercising parts, products, and failures."""
    filleted = build_e5_filleted_box()
    golden_dev = build_fixture("part", seed=11, variant="geometry")
    golden_ho = build_fixture("part", seed=12, variant="geometry")
    product = clean_bytes(build_catpart, records=(("CATProdCont", "CATFeatCont"),))
    short_bad = b"V5_CFV2"  # < 32 bytes -> not-catia-container

    entries = [
        ("filleted-dev", "dev", "part", filleted, True),
        ("golden-dev", "dev", "part", golden_dev, True),
        ("prod-dev", "dev", "product", product, True),
        ("short-dev", "dev", "part", short_bad, True),
        ("missing-dev", "dev", "part", b"absent-dev-fixture-bytes", False),
        ("golden-ho", "held-out", "part", golden_ho, True),
    ]
    rows = []
    for name, split, kind, data, on_disk in entries:
        row = manifest_row(name, split, data, kind=kind)
        rows.append(row)
        if on_disk:
            target = root / row["local_path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    return write_manifest(root, rows)


def _capturing_validator(captured_batches: list[list[dict]], captured_steps: list[str]):
    """A fake ``subprocess.run`` that captures exact-STEP batch items and STEP text."""

    def fake_run(command, **kwargs):
        batch_path = Path(command[command.index("--batch-jsonl") + 1])
        out_path = Path(command[command.index("--out-jsonl") + 1])
        items = [
            json.loads(line)
            for line in batch_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        captured_batches.append(items)
        out_rows = []
        for item in items:
            step_text = Path(item["step"]).read_text(encoding="utf-8")
            captured_steps.append(step_text)
            out_rows.append(
                {
                    "id": item["id"],
                    "ok": True,
                    "n_solids": 1,
                    "by_surface": {"PLANE": 6},
                    "by_provenance": {"decoded": 6},
                    "refusal": None,
                }
            )
        out_path.write_text(
            "\n".join(json.dumps(row) for row in out_rows) + "\n", encoding="utf-8"
        )
        return subprocess.CompletedProcess(command, 0, "", "")

    return fake_run


# --- float32 quantization parity --------------------------------------------


def test_measure_quantized_mesh_matches_measure_ply_bit_for_bit(tmp_path: Path) -> None:
    # Non-dyadic float64 coordinates that change when quantized to IEEE-754 float32.
    vertices = [
        (0.0, 0.0, 0.0),
        (1.0 / 3.0, math.pi, 0.1),
        (math.sqrt(2.0), -0.7, 1e-5),
        (123.4567890123, -98.7654321098, 42.123456789),
    ]
    triangles = [(0, 1, 2), (1, 2, 3)]
    ply_path = tmp_path / "mesh.ply"
    with ply_path.open("wb") as fh:
        ply.write_binary_little_endian_ply(fh, vertices, triangles)

    assert measure_quantized_mesh(vertices, triangles) == measure_ply(ply_path)


def test_measure_quantized_mesh_guards_non_finite_and_overflow() -> None:
    assert measure_quantized_mesh([(float("nan"), 0.0, 0.0)], []) is None
    assert measure_quantized_mesh([(float("inf"), 0.0, 0.0)], []) is None
    assert measure_quantized_mesh([(1e300, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)], [(0, 1, 2)]) is None


# --- end-to-end equivalence vs baseline path --------------------------------


def test_single_pass_matches_baseline_path_bit_for_bit(
    tmp_path: Path, build_catpart, monkeypatch
) -> None:
    import tempfile

    from catpart.fitness.roundtrip import measure_file as measure_roundtrip_file
    from catpart.fitness.roundtrip import split_block as roundtrip_split_block
    from catpart.fitness.roundtrip import unavailable as roundtrip_unavailable

    single_root = tmp_path / "single"
    base_root = tmp_path / "baseline"
    single_manifest = _write_corpus(single_root, build_catpart)
    base_manifest = _write_corpus(base_root, build_catpart)
    occ, script = fake_tools(tmp_path)

    # 1. Run the single-pass production path (only the OCCT validator subprocess is faked).
    single_batches: list[list[dict]] = []
    single_steps: list[str] = []
    monkeypatch.setattr(
        "catpart.fitness.runner.subprocess.run",
        _capturing_validator(single_batches, single_steps),
    )
    single_row = run_fitness(single_manifest, occ_python=occ, validator_script=script)
    single_report = json.loads(
        (single_root / "fitness" / single_row["report"]).read_text(encoding="utf-8")
    )
    validate(single_report, REPORT_SCHEMA)

    # 2. Run the path-based reference seams directly on an identical corpus
    #    (separate opens/mmaps, scratch PLY write + read-back, second decode in
    #    ``_exact_step_block``) and compare every deterministic section bit-for-bit.
    base_rows = runner_mod._read_manifest(base_manifest)
    base_results = []
    base_roundtrips = []
    with tempfile.TemporaryDirectory(prefix="catpart-ref-l2-") as scratch:
        scratch_dir = Path(scratch)
        for row in base_rows:
            file_path = base_root / row["local_path"]
            ply_path = scratch_dir / f"{row['sha256'][:16]}.ply"
            if file_path.is_file():
                classification, error, output = runner_mod._classify_file(file_path)
                l2 = (
                    runner_mod._measure_l2(file_path, ply_path)
                    if row["kind"] == runner_mod.L2_POPULATION_KIND
                    else None
                )
                roundtrip = measure_roundtrip_file(file_path)
            else:
                classification, error, output = (
                    runner_mod.CLASS_UNAVAILABLE,
                    f"missing on disk: {row['local_path']}",
                    None,
                )
                l2 = (
                    runner_mod._l2_unavailable(f"missing on disk: {row['local_path']}")
                    if row["kind"] == runner_mod.L2_POPULATION_KIND
                    else None
                )
                roundtrip = roundtrip_unavailable(f"missing on disk: {row['local_path']}")
            if l2 is not None:
                l2["coverage"] = runner_mod._l2_coverage(l2, ply_path)
            base_results.append((row, classification, error, output, l2))
            base_roundtrips.append(roundtrip)

    base_splits, base_totals, base_level_scores = runner_mod._aggregate(base_results)
    for split in runner_mod.SPLITS:
        base_splits[split]["roundtrip"] = roundtrip_split_block(
            [
                record
                for (row, *_), record in zip(base_results, base_roundtrips)
                if row["split"] == split
            ]
        )

    base_batches: list[list[dict]] = []
    base_steps: list[str] = []
    monkeypatch.setattr(
        "catpart.fitness.runner.subprocess.run",
        _capturing_validator(base_batches, base_steps),
    )
    base_exact_step = runner_mod._exact_step_block(
        base_results,
        base_root,
        occ_python=occ,
        validator_script=script,
        include_exact_step=True,
    )
    base_files = [
        runner_mod._per_file_record(row, classification, error, output, l2, roundtrip)
        for (row, classification, error, output, l2), roundtrip in zip(
            base_results, base_roundtrips
        )
    ]

    # Compare every deterministic report section bit-for-bit.
    assert single_report["splits"] == base_splits
    assert single_report["totals"] == base_totals
    assert single_report["scalars"] == {
        **runner_mod.level_scores_to_json(base_level_scores),
        "L3": None,
    }
    assert single_report["exact_step"] == base_exact_step
    assert single_report["files"] == base_files

    # Exact-STEP emitted STEP texts and validator payloads must match identically.
    assert len(single_batches) == 1 and len(base_batches) == 1
    assert single_steps == base_steps and len(single_steps) >= 2
    assert [
        (item["id"], item["vertices"], item["triangles"]) for item in single_batches[0]
    ] == [
        (item["id"], item["vertices"], item["triangles"]) for item in base_batches[0]
    ]


# --- regression guards: single map, single decode, zero PLY reads -----------


def test_single_pass_decodes_once_maps_once_and_never_reads_ply(
    tmp_path: Path, build_catpart, monkeypatch
) -> None:
    manifest = _write_corpus(tmp_path, build_catpart)
    occ, script = fake_tools(tmp_path)

    counts = {
        "open_mapped": 0,
        "export_with_faces": 0,
        "export_data": 0,
        "read_ply": 0,
    }
    orig_open_mapped = runner_mod._open_mapped
    orig_export_with_faces = runner_mod.export_mesh_with_faces
    orig_export_data = runner_mod._export_data

    def counted_open(path):
        counts["open_mapped"] += 1
        return orig_open_mapped(path)

    def counted_export_with_faces(data):
        counts["export_with_faces"] += 1
        return orig_export_with_faces(data)

    def counted_export_data(data, **kwargs):
        counts["export_data"] += 1
        return orig_export_data(data, **kwargs)

    def forbidden_read_ply(path):  # pragma: no cover - must never run
        counts["read_ply"] += 1
        raise AssertionError("python engine must not read a scratch PLY")

    monkeypatch.setattr("catpart.fitness.runner._open_mapped", counted_open)
    monkeypatch.setattr(
        "catpart.fitness.runner.export_mesh_with_faces", counted_export_with_faces
    )
    monkeypatch.setattr("catpart.fitness.runner._export_data", counted_export_data)
    monkeypatch.setattr("catpart.fitness.coverage.read_export_ply", forbidden_read_ply)
    monkeypatch.setattr(
        "catpart.fitness.runner.subprocess.run",
        _capturing_validator([], []),
    )

    # Active exact-STEP: 5 on-disk files (4 parts + 1 product), 4 parts decoded
    # with faces; only the part whose decode fails (short-dev) is decoded again
    # without them, so a face-tracking error cannot decide its L2 record.
    run_fitness(manifest, engine="python", occ_python=occ, validator_script=script)
    assert counts["open_mapped"] == 5
    assert counts["export_with_faces"] == 4
    assert counts["export_data"] == 1
    assert counts["read_ply"] == 0

    # Inactive exact-STEP: skips export_mesh_with_faces and uses _export_data once per part.
    for key in counts:
        counts[key] = 0
    run_fitness(
        manifest,
        engine="python",
        include_exact_step=False,
        occ_python=occ,
        validator_script=script,
    )
    assert counts["open_mapped"] == 5
    assert counts["export_with_faces"] == 0
    assert counts["export_data"] == 4
    assert counts["read_ply"] == 0


# --- error boundaries in single-pass mode -----------------------------------


def test_single_pass_handles_empty_unreadable_and_emit_crash(
    tmp_path: Path, build_catpart, monkeypatch
) -> None:
    empty_data = b""
    unreadable_data = build_fixture("part", seed=21, variant="geometry")
    good_dev = build_fixture("part", seed=22, variant="geometry")
    good_ho = build_fixture("part", seed=23, variant="geometry")

    entries = [
        ("empty-dev", "dev", "part", empty_data),
        ("unreadable-dev", "dev", "part", unreadable_data),
        ("good-dev", "dev", "part", good_dev),
        ("good-ho", "held-out", "part", good_ho),
    ]
    rows = []
    for name, split, kind, data in entries:
        row = manifest_row(name, split, data, kind=kind)
        rows.append(row)
        target = tmp_path / row["local_path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    manifest = write_manifest(tmp_path, rows)
    occ, script = fake_tools(tmp_path)

    orig_open_mapped = runner_mod._open_mapped

    def flaky_open(path: Path):
        if path.name == "unreadable-dev.CATPart":
            raise PermissionError("simulated EACCES")
        return orig_open_mapped(path)

    orig_emit = runner_mod._emit_exact_step_from_mesh
    emit_calls = {"n": 0}

    def flaky_emit(vertices, groups):
        emit_calls["n"] += 1
        if emit_calls["n"] == 1:
            raise RuntimeError("simulated single-pass emitter crash")
        return orig_emit(vertices, groups)

    monkeypatch.setattr("catpart.fitness.runner._open_mapped", flaky_open)
    monkeypatch.setattr("catpart.fitness.runner._emit_exact_step_from_mesh", flaky_emit)
    monkeypatch.setattr(
        "catpart.fitness.runner.subprocess.run",
        _capturing_validator([], []),
    )

    row = run_fitness(manifest, occ_python=occ, validator_script=script)
    report = json.loads((tmp_path / "fitness" / row["report"]).read_text(encoding="utf-8"))
    validate(report, REPORT_SCHEMA)

    by_path = {record["path"]: record for record in report["files"]}
    assert by_path["parts/empty-dev.CATPart"]["classification"] == "not-catia-container"
    assert by_path["parts/empty-dev.CATPart"]["l2"]["error_class"] == "missing-geometry-store"
    assert by_path["parts/empty-dev.CATPart"]["roundtrip"]["status"] == "refused"

    assert by_path["parts/unreadable-dev.CATPart"]["classification"] == "crash"
    assert by_path["parts/unreadable-dev.CATPart"]["l2"]["error_class"] == "unreadable-file"
    assert by_path["parts/unreadable-dev.CATPart"]["l2"]["coverage"] is None
    assert by_path["parts/unreadable-dev.CATPart"]["roundtrip"]["error_class"] == "io-error"

    assert by_path["parts/good-dev.CATPart"]["l2"]["status"] == "pass"
    assert by_path["parts/good-ho.CATPart"]["l2"]["status"] == "pass"

    block = report["exact_step"]
    assert block["parts_eligible"] == 2
    assert block["parts_exact"] == 1
    assert block["refusals"] == {"emit-crash:RuntimeError": 1}


def test_exact_step_scratch_write_enospc_aborts_run(
    tmp_path: Path, monkeypatch
) -> None:
    import errno
    import pytest

    good_dev = build_fixture("part", seed=31, variant="geometry")
    good_ho = build_fixture("part", seed=32, variant="geometry")
    rows = []
    for name, split, data in (("dev-a", "dev", good_dev), ("ho-a", "held-out", good_ho)):
        row = manifest_row(name, split, data, kind="part")
        rows.append(row)
        target = tmp_path / row["local_path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    manifest = write_manifest(tmp_path, rows)
    occ, script = fake_tools(tmp_path)

    # 1. ENOSPC during step_path.write_text must propagate and abort the run.
    orig_write_text = Path.write_text

    def enospc_step_write(self: Path, data: str, *args, **kwargs):
        if self.suffix == ".stp":
            raise OSError(errno.ENOSPC, "No space left on device")
        return orig_write_text(self, data, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", enospc_step_write)
    with pytest.raises(OSError) as exc_info:
        run_fitness(manifest, occ_python=occ, validator_script=script)
    assert exc_info.value.errno == errno.ENOSPC
    assert not (tmp_path / "fitness" / "history.jsonl").exists()
    monkeypatch.undo()

    # 2. ENOSPC during exact_batch_fh.write must also propagate and abort the run.
    orig_open = Path.open

    class _EnospcBatchFile:
        def write(self, _text: str) -> int:
            raise OSError(errno.ENOSPC, "No space left on device")

        def close(self) -> None:
            pass

    def enospc_batch_open(self: Path, *args, **kwargs):
        if self.name == "exact-batch.jsonl" and args and "w" in args[0]:
            return _EnospcBatchFile()
        return orig_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", enospc_batch_open)
    with pytest.raises(OSError) as exc_info:
        run_fitness(manifest, occ_python=occ, validator_script=script)
    assert exc_info.value.errno == errno.ENOSPC
    assert not (tmp_path / "fitness" / "history.jsonl").exists()


# --- L2 records must not differ from the path-based seam ---------------------


def _run_parts(root: Path, parts: list[tuple[str, bytes]]) -> dict:
    """Run fitness with exact-STEP active over dev ``parts``; return the report.

    One product is added on the held-out split, which needs a manifest row.
    """
    rows = []
    entries = [(name, "dev", "part", data) for name, data in parts]
    entries.append(("other-ho", "held-out", "product", b"V5_CFV2"))
    for name, split, kind, data in entries:
        row = manifest_row(name, split, data, kind=kind)
        rows.append(row)
        target = root / row["local_path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    manifest = write_manifest(root, rows)
    occ, script = fake_tools(root)
    result = run_fitness(manifest, occ_python=occ, validator_script=script)
    return json.loads((root / "fitness" / result["report"]).read_text(encoding="utf-8"))


def test_empty_part_keeps_the_path_seam_l2_error(tmp_path: Path) -> None:
    report = _run_parts(tmp_path, [("empty-dev", b"")])

    reference = runner_mod._measure_l2(
        tmp_path / "corpus" / "fixture" / "parts" / "empty-dev.CATPart", tmp_path / "empty.ply"
    )
    l2 = {r["path"]: r for r in report["files"]}["parts/empty-dev.CATPart"]["l2"]
    assert reference["error_class"] == "missing-geometry-store"
    assert {key: l2[key] for key in reference} == reference


def test_face_tracking_error_does_not_fail_an_l2_pass(tmp_path: Path, monkeypatch) -> None:
    def broken_face_tracking(_data):
        raise RuntimeError("simulated face-tracking error")

    monkeypatch.setattr(
        "catpart.fitness.runner.export_mesh_with_faces", broken_face_tracking
    )

    report = _run_parts(
        tmp_path, [("good-dev", build_fixture("part", seed=41, variant="geometry"))]
    )

    l2 = {r["path"]: r for r in report["files"]}["parts/good-dev.CATPart"]["l2"]
    assert l2["status"] == "pass"
    assert l2["error_class"] is None
    assert l2["coverage"] is not None
    assert report["exact_step"]["parts_eligible"] == 1
    assert report["exact_step"]["parts_exact"] == 0
    assert report["exact_step"]["refusals"] == {"emit-crash:RuntimeError": 1}
