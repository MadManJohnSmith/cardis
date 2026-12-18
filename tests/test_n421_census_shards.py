"""N-421..N-424 census shards: the shard rows and the coverage frame."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIAGE = ROOT / "scripts" / "triage"


def _load(name: str):
    if str(TRIAGE) not in sys.path:
        sys.path.insert(0, str(TRIAGE))
    spec = importlib.util.spec_from_file_location(name, TRIAGE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_shards_tile_the_uncensused_list():
    build = _load("build_n421_census_shards")
    listed = build.uncensused()
    assert len(listed) == 162
    covered = []
    for shard, (number, first, last) in enumerate(build.SHARDS, start=1):
        assert number == shard
        covered.extend(range(first, last + 1))
    assert covered == list(range(1, len(listed) + 1))
    assert listed[0]["sha256"].startswith("006395786be0")
    assert listed[40]["sha256"].startswith("44e63faa2d9a")


def test_coverage_is_every_unfitted_part_once():
    build = _load("build_n421_census_shards")
    rows = build.coverage()
    assert len(rows) == 244
    assert len({row["sha256"] for row in rows}) == 244
    censuses = [row["census"] for row in rows]
    assert censuses.count("dyn-127") == 82
    for shard, first, last in build.SHARDS:
        assert censuses.count(f"n421-shard-{shard}") == last - first + 1


def test_committed_shards_pass_the_checker():
    check = _load("check_n421_census_shards")
    errors, summaries = check.check()
    assert errors == []
    assert sum(int(row["parts"]) for row in summaries) == 162
