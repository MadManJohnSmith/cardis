"""Unit tests for ``scripts/_viewer_harness.py`` and its six script callers."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_harness():
    return _load_module("_viewer_harness_under_test", SCRIPTS_DIR / "_viewer_harness.py")


def test_static_server_attributes_and_popen_args(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = _load_harness()
    fake_proc = MagicMock()
    popen_mock = MagicMock(return_value=fake_proc)
    monkeypatch.setattr(harness.subprocess, "Popen", popen_mock)

    server = harness.StaticServer(18765)

    assert server.port == 18765
    assert server.proc is fake_proc
    assert server.base == "http://127.0.0.1:18765"
    assert server.command == (
        f"python3 -m http.server 18765 --bind 127.0.0.1 "
        f"--directory {harness.SITE} (read-only static)"
    )
    popen_mock.assert_called_once_with(
        [
            sys.executable,
            "-m",
            "http.server",
            "18765",
            "--bind",
            "127.0.0.1",
            "--directory",
            str(harness.SITE),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def test_static_server_stop_normal(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = _load_harness()
    fake_proc = MagicMock()
    monkeypatch.setattr(harness.subprocess, "Popen", MagicMock(return_value=fake_proc))

    server = harness.StaticServer(18766)
    server.stop()

    fake_proc.terminate.assert_called_once_with()
    fake_proc.wait.assert_called_once_with(timeout=5)
    fake_proc.kill.assert_not_called()


def test_static_server_stop_timeout_falls_back_to_kill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _load_harness()
    fake_proc = MagicMock()
    fake_proc.wait.side_effect = [
        subprocess.TimeoutExpired(cmd="http.server", timeout=5),
        0,
    ]
    monkeypatch.setattr(harness.subprocess, "Popen", MagicMock(return_value=fake_proc))

    server = harness.StaticServer(18767)
    server.stop()

    fake_proc.terminate.assert_called_once_with()
    fake_proc.kill.assert_called_once_with()
    assert fake_proc.wait.call_count == 2
    assert fake_proc.wait.call_args_list[0].kwargs == {"timeout": 5}
    assert fake_proc.wait.call_args_list[1].args == ()
    assert fake_proc.wait.call_args_list[1].kwargs == {}


def test_static_server_wait_ready_raises_runtime_error_on_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _load_harness()
    monkeypatch.setattr(harness.subprocess, "Popen", MagicMock())
    monkeypatch.setattr(
        harness.urllib.request,
        "urlopen",
        MagicMock(side_effect=OSError("connection refused")),
    )
    monkeypatch.setattr(harness.time, "sleep", MagicMock())

    server = harness.StaticServer(18768)
    with pytest.raises(RuntimeError, match="never became ready"):
        server.wait_ready(timeout=0.05)


def test_static_server_wait_ready_succeeds_on_http_200(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _load_harness()
    monkeypatch.setattr(harness.subprocess, "Popen", MagicMock())
    resp = MagicMock()
    resp.status = 200
    resp.__enter__.return_value = resp
    urlopen_mock = MagicMock(return_value=resp)
    monkeypatch.setattr(harness.urllib.request, "urlopen", urlopen_mock)

    server = harness.StaticServer(18769)
    server.wait_ready(timeout=1.0)

    urlopen_mock.assert_called_once_with("http://127.0.0.1:18769/index.html", timeout=1)


def test_reproduction_run_static_server_raises_run_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repro = _load_module("reproduction_run_under_test", SCRIPTS_DIR / "reproduction_run.py")
    harness_mod = sys.modules["_viewer_harness"]
    assert issubclass(repro.StaticServer, harness_mod.StaticServer)
    assert repro.StaticServer.ready_error is repro.RunError

    monkeypatch.setattr(harness_mod.subprocess, "Popen", MagicMock())
    monkeypatch.setattr(
        harness_mod.urllib.request,
        "urlopen",
        MagicMock(side_effect=OSError("connection refused")),
    )
    monkeypatch.setattr(harness_mod.time, "sleep", MagicMock())

    server = repro.StaticServer(18770)
    assert server.port == 18770
    assert server.command == (
        f"python3 -m http.server 18770 --bind 127.0.0.1 "
        f"--directory {repro.SITE} (read-only static)"
    )
    with pytest.raises(repro.RunError, match="never became ready"):
        server.wait_ready(timeout=0.05)


def test_load_fixtures_gen_default_and_custom_name() -> None:
    harness = _load_harness()

    default_mod = harness.load_fixtures_gen()
    assert default_mod.__name__ == "cardis_fixtures_gen"
    assert callable(default_mod.build_fixture)
    assert hasattr(default_mod, "VALID_VARIANTS")
    assert hasattr(default_mod, "CORRUPTED_VARIANTS")

    custom_mod = harness.load_fixtures_gen("custom_test_fixtures_gen")
    assert custom_mod.__name__ == "custom_test_fixtures_gen"
    assert callable(custom_mod.build_fixture)


@pytest.mark.parametrize(
    ("script_name", "expect_server", "expect_loader"),
    [
        ("assembly_viewer_acceptance.py", True, False),
        ("viewer_acceptance.py", True, True),
        ("w22_viewer_acceptance.py", True, True),
        ("reproduction_run.py", True, True),
        ("fidelity_run.py", False, True),
        ("gen_wasm_fixture_data.py", False, True),
    ],
)
def test_dynamic_spec_from_file_location_loads_all_six_scripts(
    monkeypatch: pytest.MonkeyPatch,
    script_name: str,
    expect_server: bool,
    expect_loader: bool,
) -> None:
    scripts_dir_str = str(SCRIPTS_DIR.resolve())
    cleaned_path = [p for p in sys.path if Path(p or ".").resolve() != SCRIPTS_DIR.resolve()]
    monkeypatch.setattr(sys, "path", cleaned_path)
    monkeypatch.delitem(sys.modules, "_viewer_harness", raising=False)

    assert scripts_dir_str not in sys.path

    module = _load_module(f"dynamic_{script_name.removesuffix('.py')}", SCRIPTS_DIR / script_name)
    harness_mod = sys.modules["_viewer_harness"]

    if expect_server:
        assert hasattr(module, "StaticServer")
        assert issubclass(module.StaticServer, harness_mod.StaticServer)
    if expect_loader:
        assert hasattr(module, "load_fixtures_gen")
        assert module.load_fixtures_gen is harness_mod.load_fixtures_gen
