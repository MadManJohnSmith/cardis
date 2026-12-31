"""Determinism canary: the export is a pure function of its input bytes (N-943, #955).

Every A/B comparison of export outputs (N-940, #952) assumes that the same
input exported twice gives the same bytes. This canary checks it on every
synthetic fixture of :mod:`fixtures_gen`: each one is exported through the
``catpart-export`` seam (:func:`catpart.cli.main_export`) twice in this
process and once in each of two fresh interpreters started with different
``PYTHONHASHSEED`` values (so set/dict iteration that leaks into the output
shows up), and the PLY bytes, the summary JSON on stdout, the classified
error line on stderr and the exit code must all match byte for byte.

The fixture list is derived from ``VALID_VARIANTS + CORRUPTED_VARIANTS``,
so a variant added to the generator is covered without editing this file.
Run as a script (``python test_determinism_canary.py OUTDIR``) it is the
worker of the two-process half.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path

from fixtures_gen import (
    COMPOSITE_VARIANTS,
    CORRUPTED_VARIANTS,
    GEOMETRY_VARIANTS,
    VALID_VARIANTS,
    build_fixture,
    build_seebody_crease_fixture,
)

SEED = 7
MANIFEST = "manifest.json"
HASH_SEEDS = ("1", "2")


def all_fixtures() -> dict[str, bytes]:
    """Every fixture the generator can build, by a stable file stem.

    ``kind`` only changes the record table of the non-geometry variants
    (geometry and composite variants ignore it), so ``product`` is added
    for those alone.
    """
    fixtures: dict[str, bytes] = {}
    for variant in VALID_VARIANTS + CORRUPTED_VARIANTS:
        kinds = ("part",)
        if variant not in GEOMETRY_VARIANTS + COMPOSITE_VARIANTS:
            kinds = ("part", "product")
        for kind in kinds:
            stem = f"{kind}-{variant or 'base'}"
            fixtures[stem] = build_fixture(kind, seed=SEED, variant=variant)
    fixtures["seebody-crease"] = build_seebody_crease_fixture()
    return fixtures


def export_all(outdir: Path) -> dict[str, dict]:
    """Export every fixture into ``outdir``; return what each run produced.

    Per stem: exit code, stdout (summary JSON), stderr (error line) and the
    PLY bytes (``None`` when the export failed and wrote none).
    """
    from catpart.cli import main_export

    outdir.mkdir(parents=True, exist_ok=True)
    results: dict[str, dict] = {}
    for stem, data in all_fixtures().items():
        path = outdir / f"{stem}.CATPart"
        path.write_bytes(data)
        ply_path = outdir / f"{stem}.ply"
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main_export([str(path), "-o", str(ply_path)])
        results[stem] = {
            "code": code,
            "stdout": out.getvalue().replace(json.dumps(str(outdir))[1:-1], "<outdir>"),
            "stderr": err.getvalue(),
            "ply": ply_path.read_bytes() if ply_path.exists() else None,
        }
    return results


def _write_manifest(outdir: Path, results: dict[str, dict]) -> None:
    manifest = {
        stem: {key: value for key, value in result.items() if key != "ply"}
        for stem, result in results.items()
    }
    (outdir / MANIFEST).write_text(json.dumps(manifest, sort_keys=True))


def _read_worker(outdir: Path) -> dict[str, dict]:
    manifest = json.loads((outdir / MANIFEST).read_text())
    for stem, result in manifest.items():
        ply_path = outdir / f"{stem}.ply"
        result["ply"] = ply_path.read_bytes() if ply_path.exists() else None
    return manifest


def _run_worker(outdir: Path, hash_seed: str) -> dict[str, dict]:
    import catpart

    # Both interpreters import the same catpart and fixtures_gen as this one.
    paths = [str(Path(__file__).parent), str(Path(catpart.__file__).parents[1])]
    env = dict(os.environ)
    env["PYTHONHASHSEED"] = hash_seed
    env["PYTHONPATH"] = os.pathsep.join(paths + [env.get("PYTHONPATH", "")])
    proc = subprocess.run(
        [sys.executable, __file__, str(outdir)],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return _read_worker(outdir)


def _differences(reference: dict[str, dict], other: dict[str, dict]) -> list[str]:
    diffs = []
    if reference.keys() != other.keys():
        diffs.append(f"fixture sets differ: {sorted(reference.keys() ^ other.keys())}")
    for stem in sorted(reference.keys() & other.keys()):
        for key in ("code", "stdout", "stderr", "ply"):
            if reference[stem][key] != other[stem][key]:
                diffs.append(f"{stem}: {key}")
    return diffs


def test_fixture_list_covers_every_variant():
    stems = all_fixtures().keys()
    for variant in VALID_VARIANTS + CORRUPTED_VARIANTS:
        assert f"part-{variant or 'base'}" in stems


def test_export_is_byte_identical_in_one_process_and_across_processes(tmp_path):
    first = export_all(tmp_path / "in-process-1")
    second = export_all(tmp_path / "in-process-2")

    # Not vacuous: most fixtures export a mesh, some fail with a class.
    assert sum(1 for r in first.values() if r["code"] == 0 and r["ply"]) >= 40
    assert any(r["code"] == 1 and r["stderr"] for r in first.values())

    assert _differences(first, second) == []
    for hash_seed in HASH_SEEDS:
        worker = _run_worker(tmp_path / f"process-hashseed-{hash_seed}", hash_seed)
        assert _differences(first, worker) == [], f"PYTHONHASHSEED={hash_seed}"


if __name__ == "__main__":
    target = Path(sys.argv[1])
    _write_manifest(target, export_all(target))
