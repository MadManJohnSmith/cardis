"""N-411..N-415: the shard builder's row classification (corpus-free)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

import build_n411_ncs_shards as build  # noqa: E402


def test_shards_cover_the_population_once() -> None:
    covered = [i for _, first, last in build.SHARDS for i in range(first, last + 1)]
    assert covered == list(range(1, 174))


def test_outcome_classes() -> None:
    cause = "no-closed-shell"
    assert build.outcome(cause, "exact_ok", "exact_ok") == "gained_exact"
    assert build.outcome(cause, "emitter_refused", cause) == "still_no_closed_shell"
    assert build.outcome(cause, "emitter_refused", "unfitted-faces") == "moved_cause"
    assert build.outcome(cause, "validation_failed", "rule1") == "moved_cause"
    assert build.outcome(cause, "error", "timeout") == "runner_error"


def test_pool_classes() -> None:
    ok = {"probe_status": "ok", "refusal": "no-closed-shell"}
    assert build.pool({**ok, "triangle_count": 0}) == "empty"
    assert build.pool({**ok, "triangle_count": 12}) == "non-empty"
    assert build.pool({**ok, "triangle_count": None}) == "unknown"
    assert build.pool({"probe_status": "timeout"}) == "unknown"
    assert (
        build.pool(
            {"probe_status": "ok", "refusal": "unfitted-faces", "triangle_count": 9}
        )
        == "not-refused-no-closed-shell"
    )
