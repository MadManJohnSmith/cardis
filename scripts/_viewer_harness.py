"""Shared read-only static server and A2 fixture loader for viewer harnesses.

Private helper module imported by the standalone verification scripts under
``scripts/``. Stdlib-only so scripts remain runnable without package installs.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE = REPO_ROOT / "site"


def load_fixtures_gen(module_name: str = "cardis_fixtures_gen"):
    """Import ``tests/fixtures_gen.py`` by file path as a standalone module."""
    path = REPO_ROOT / "tests" / "fixtures_gen.py"
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StaticServer:
    """``python3 -m http.server`` over site/ — GET-only static files,
    the read-only serving the viewer acceptance and reproduction harnesses
    name. No server component exists in the deliverable; this is the check's
    harness."""

    ready_error: type[Exception] = RuntimeError

    def __init__(self, port: int):
        self.port = port
        self.proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "http.server",
                str(port),
                "--bind",
                "127.0.0.1",
                "--directory",
                str(SITE),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.base = f"http://127.0.0.1:{port}"
        self.command = (
            f"python3 -m http.server {port} --bind 127.0.0.1 "
            f"--directory {SITE} (read-only static)"
        )

    def wait_ready(self, timeout: float = 10.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"{self.base}/index.html", timeout=1) as resp:
                    if resp.status == 200:
                        return
            except OSError:
                time.sleep(0.1)
        raise self.ready_error("the static server never became ready")

    def stop(self) -> None:
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
