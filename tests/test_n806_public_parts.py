"""N-806 (#929): the pinned list of public parts and the script that fetches them."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from catpart.fitness.runner import run_fitness
from fixtures_gen import build_catpart, build_fixture
from test_fitness_runner import write_mini_corpus

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "n806_public_parts", ROOT / "scripts" / "triage" / "n806_public_parts.py"
)
assert _spec and _spec.loader
n806 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(n806)


def _pin(data: bytes, path: str = "A part.CATPart", decision: str = "admit") -> dict[str, str]:
    return {
        "repo": "someone/parts",
        "path": path,
        "blob_sha": n806.git_blob_sha(data),
        "decision": decision,
        "source_url": f"https://raw.githubusercontent.com/someone/parts/main/{path}",
    }


def test_the_list_pins_each_file_and_no_held_out_repository() -> None:
    pins = n806.read_manifest(n806.PINS)
    corpus, held_out = (n806.read_manifest(path) for path in (n806.CORPUS, n806.HELD_OUT))
    taken = {row["repo"].split("/")[0].lower() for row in corpus + held_out}
    for pin in pins:
        assert len(pin["commit"]) == len(pin["blob_sha"]) == 40
        assert f"/{pin['repo']}/{pin['commit']}/" in pin["source_url"]
        assert pin["repo"].split("/")[0].lower() not in taken
        assert pin["decision"] == "admit" or pin["reason"]
    assert not {pin["blob_sha"] for pin in pins} & {row["blob_sha"] for row in held_out}


def test_the_fitness_runner_reads_the_corpus_plus_the_new_parts(tmp_path: Path) -> None:
    corpus_manifest, _ = write_mini_corpus(tmp_path, build_catpart)
    corpus = n806.read_manifest(corpus_manifest)
    part = build_fixture()
    pins = [_pin(part), _pin(b"text", "note.CATPart", decision="exclude")]
    new = n806.fetch(pins, tmp_path, known=set(), get=lambda url: part)
    assert [row["local_path"] for row in new] == ["corpus/someone/parts/A part.CATPart"]
    assert set(new[0]) == set(corpus[0])

    manifest = corpus_manifest.with_name("corpus-v2-manifest.csv")
    n806.write_manifest(manifest, corpus, new)
    scalars = [
        run_fitness(path, fitness_dir=tmp_path / path.stem, include_exact_step=False)["scalars"]
        for path in (corpus_manifest, manifest)
    ]
    assert [s["L1"]["dev"]["total"] for s in scalars] == [3, 4]
    assert scalars[0]["L1"]["held-out"] == scalars[1]["L1"]["held-out"]


def test_fetch_skips_a_part_that_a_manifest_already_has(tmp_path: Path) -> None:
    part = build_fixture()
    known = {n806.hashlib.sha256(part).hexdigest()}
    assert n806.fetch([_pin(part)], tmp_path, known, get=lambda url: part) == []
    assert not (tmp_path / "corpus").exists()


def test_fetch_refuses_other_bytes_and_files_that_are_not_catia(tmp_path: Path) -> None:
    part = build_fixture()
    with pytest.raises(SystemExit, match="not the pinned blob"):
        n806.fetch([_pin(part)], tmp_path, set(), get=lambda url: part + b"x")
    with pytest.raises(SystemExit, match="no CATIA magic"):
        n806.fetch([_pin(b"text")], tmp_path, set(), get=lambda url: b"text")


@pytest.mark.parametrize(
    "bad", [{"path": "../../x.CATPart"}, {"source_url": "https://example.invalid/x.CATPart"}]
)
def test_a_pin_outside_github_or_the_corpus_folder_stops(tmp_path: Path, bad: dict) -> None:
    data = build_catpart()
    with pytest.raises(SystemExit, match="not a path and URL"):
        n806.fetch([_pin(data) | bad], tmp_path, set(), lambda url: data)
