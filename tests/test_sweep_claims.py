"""Tests for the expired-claim sweeper (N-911, #939)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "agents" / "sweep_claims.py"

EXPIRED = {"claimed": True, "agent": "alice", "until": "2000-01-01T00:00:00Z"}
RENEWED = {"claimed": True, "agent": "alice", "until": "2999-01-01T00:00:00Z"}


def _load():
    spec = importlib.util.spec_from_file_location("sweep_claims_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["sweep_claims_under_test"] = module
    spec.loader.exec_module(module)
    return module


def _gh(*args):
    if args[:2] == ("issue", "list"):
        return json.dumps([{"number": 123}])
    return ""


def _run(monkeypatch, statuses: list[dict]) -> tuple[int, list[list[str]]]:
    sweep = _load()
    queue = iter(statuses)
    monkeypatch.setattr(sweep, "gh", _gh)
    monkeypatch.setattr(sweep, "claim_status", lambda issue: next(queue))
    monkeypatch.setattr(sweep, "open_prs_for_issue", lambda issue, repo: [])
    released: list[list[str]] = []
    monkeypatch.setattr(sweep.subprocess, "run", lambda cmd, **kw: released.append(cmd))
    code = sweep.main(["--apply"])
    return code, released


def test_a_claim_renewed_after_the_scan_is_not_released(monkeypatch) -> None:
    # The scan saw an expired claim, but it was renewed before --apply acted.
    code, released = _run(monkeypatch, [EXPIRED, RENEWED])
    assert code == 0
    assert not [cmd for cmd in released if "release" in cmd]


def test_an_expired_claim_is_released_with_the_expiry_guard(monkeypatch) -> None:
    code, released = _run(monkeypatch, [EXPIRED, EXPIRED])
    assert code == 0
    release = [cmd for cmd in released if "release" in cmd]
    assert release and "--if-expired" in release[0]
