"""The parser fuzz harness's seed contract (N-803, #926).

``scripts/fuzz_parsers.py`` seeds every target with the synthetic
fixtures of ``tests/fixtures_gen.py``. Those fixtures, corrupted
variants included, must parse clean through all four targets: a seed
that raises is a parser bug, not fuzzing noise. The mutation engine is
deterministic per seed, so a reported crash replays.
"""

from __future__ import annotations

import importlib.util
import random
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "fuzz_parsers.py"
_spec = importlib.util.spec_from_file_location("fuzz_parsers", SCRIPT)
fuzz_parsers = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fuzz_parsers)

SEEDS = fuzz_parsers.seed_corpus()


def test_seed_corpus_covers_every_fixture_variant():
    import fixtures_gen

    names = {name for name, _ in SEEDS}
    for variant in fixtures_gen.VALID_VARIANTS + fixtures_gen.CORRUPTED_VARIANTS:
        assert f"part-{variant or 'valid'}" in names
    assert len(names) == len(SEEDS)


@pytest.mark.parametrize("target", sorted(fuzz_parsers.TARGETS))
def test_every_seed_parses_clean(target):
    fn = fuzz_parsers.TARGETS[target]
    for name, data in SEEDS:
        fn(data)  # raises (and names the seed in the traceback) on a finding


def test_mutation_is_deterministic_per_rng_seed():
    seeds = [data for _, data in SEEDS[:8]]

    def draw(seed):
        rng = random.Random(seed)
        return [fuzz_parsers.mutate(rng, seeds, rng.choice(seeds)) for _ in range(50)]

    assert draw("N-803:x:1") == draw("N-803:x:1")
    assert draw("N-803:x:1") != draw("N-803:x:2")
