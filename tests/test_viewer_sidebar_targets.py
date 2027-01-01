"""Playwright accessibility regression tests for the loaded assembly sidebar.

Verifies WCAG 2.2 SC 2.5.8 Target Size (Minimum) (Level AA) on:
- ``.status-legend > summary`` (collapsed and expanded)
- visible ``.node-select-btn`` and ``.icon-btn`` rows inside ``#assembly-tree``
  at top, snapped mid-list, and bottom scroll positions
- ``.inst-browse-btn`` on unresolved rows

Headless browser tests run when Playwright is available locally (skipped via
``pytest.importorskip("playwright")`` in CI environments without browsers).
"""

from __future__ import annotations

import functools
import http.server
import json
import os
import threading
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE_DIR = REPO_ROOT / "site"
S42_ASSEMBLY_JSON = SITE_DIR / "viewer" / "assets" / "s42" / "assembly.json"

_MINI_ROW_COUNT = 25


def _build_mini_s42_bytes() -> bytes:
    """Build a lightweight 25-row flatAssembly manifest from the committed S42 asset."""
    data = json.loads(S42_ASSEMBLY_JSON.read_text(encoding="utf-8"))
    instances = data["instances"][:_MINI_ROW_COUNT]
    used_packs = {inst["mesh_url"] for inst in instances if "mesh_url" in inst}
    mini = {
        **data,
        "title": "S42 Mini (25 rows)",
        "mesh_packs": [p for p in data.get("mesh_packs", []) if p.get("url") in used_packs],
        "instances": instances,
    }
    return json.dumps(mini).encode("utf-8")


class _SidebarTestHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args: object, mini_payload: bytes, **kwargs: object) -> None:
        self._mini_payload = mini_payload
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        path_only = self.path.split("?", 1)[0]
        if path_only == "/viewer/assets/s42/mini.json":
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(self._mini_payload)))
            self.end_headers()
            self.wfile.write(self._mini_payload)
            return
        super().do_GET()


class _SiteServer:
    def __init__(self, directory: Path) -> None:
        mini_payload = _build_mini_s42_bytes()
        handler = functools.partial(
            _SidebarTestHandler,
            directory=str(directory),
            mini_payload=mini_payload,
        )
        self._httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self._httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def __enter__(self) -> _SiteServer:
        self._thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


_MEASURE_TARGETS_JS = """() => {
  const container = document.getElementById("assembly-tree-container");
  const tree = document.getElementById("assembly-tree");
  const summary = container.querySelector(".status-legend > summary");
  const containerStyle = getComputedStyle(container);
  const treeStyle = getComputedStyle(tree);
  const summaryRect = summary.getBoundingClientRect();
  const treeRect = tree.getBoundingClientRect();

  const clippedRect = (rect) => {
    const top = Math.max(rect.top, treeRect.top);
    const bottom = Math.min(rect.bottom, treeRect.bottom);
    const left = Math.max(rect.left, treeRect.left);
    const right = Math.min(rect.right, treeRect.right);
    return {
      width: Math.max(0, right - left),
      height: Math.max(0, bottom - top),
    };
  };

  const visibleButtons = [];
  const partiallyClipped = [];
  for (const btn of tree.querySelectorAll(".node-select-btn")) {
    const rect = btn.getBoundingClientRect();
    const vis = clippedRect(rect);
    if (vis.height > 0.5 && vis.width > 0.5) {
      const entry = {
        id: btn.getAttribute("data-instance-id"),
        rawWidth: rect.width,
        rawHeight: rect.height,
        visWidth: vis.width,
        visHeight: vis.height,
      };
      visibleButtons.push(entry);
      if (vis.height < 23.9 || vis.width < 23.9) {
        partiallyClipped.push(entry);
      }
    }
  }

  return {
    containerOverflowY: containerStyle.overflowY,
    treeOverflowY: treeStyle.overflowY,
    treeScrollHeight: tree.scrollHeight,
    treeClientHeight: tree.clientHeight,
    summaryWidth: summaryRect.width,
    summaryHeight: summaryRect.height,
    visibleCount: visibleButtons.length,
    partiallyClipped,
  };
}"""


@pytest.mark.parametrize(
    "viewer_url",
    [
        "viewer/viewer.html?flatAssembly=assets/s42/mini.json",
        "es/viewer.html?flatAssembly=../viewer/assets/s42/mini.json",
    ],
)
@pytest.mark.parametrize("theme", ["dark", "light"])
def test_assembly_sidebar_targets_and_row_aligned_scroll(viewer_url: str, theme: str) -> None:
    """Verify >=24px pointer targets for .status-legend > summary and visible tree rows."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    with _SiteServer(SITE_DIR) as server, sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        try:
            context = browser.new_context(
                viewport={"width": 1280, "height": 900},
                color_scheme=theme,
            )
            page = context.new_page()
            page_errors: list[str] = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.add_init_script(f'localStorage.setItem("cardis-theme", "{theme}");')

            page.goto(f"{server.base_url}/{viewer_url}", wait_until="domcontentloaded")
            page.wait_for_function(
                f"document.querySelectorAll('#assembly-tree .tree-node').length === {_MINI_ROW_COUNT}",
                timeout=30000,
            )

            # Check collapsed and expanded status legend at top, snapped middle, and bottom scroll.
            for legend_open in (False, True):
                if legend_open:
                    page.locator(".status-legend > summary").click()
                    page.wait_for_function(
                        "document.querySelector('.status-legend').hasAttribute('open')"
                    )

                for scroll_pos in ("top", "mid", "bottom"):
                    page.evaluate(
                        """(pos) => {
                          const tree = document.getElementById("assembly-tree");
                          if (pos === "top") tree.scrollTop = 0;
                          else if (pos === "mid") tree.scrollTop = 200;
                          else tree.scrollTop = tree.scrollHeight - tree.clientHeight;
                        }""",
                        scroll_pos,
                    )
                    metrics = page.evaluate(_MEASURE_TARGETS_JS)

                    assert metrics["containerOverflowY"] == "visible", (
                        f".tree-container should not scroll/clip ({viewer_url}, {theme})"
                    )
                    assert metrics["treeOverflowY"] in ("auto", "scroll")
                    assert metrics["treeScrollHeight"] > metrics["treeClientHeight"]
                    assert metrics["summaryWidth"] >= 24.0
                    assert metrics["summaryHeight"] >= 24.0, (
                        f".status-legend > summary height {metrics['summaryHeight']}px < 24px"
                    )
                    assert metrics["visibleCount"] == 9, (
                        f"expected 9 full visible rows at {scroll_pos}, got {metrics['visibleCount']}"
                    )
                    assert metrics["partiallyClipped"] == [], (
                        f"clipped .node-select-btn at legend_open={legend_open}, "
                        f"scroll={scroll_pos}: {metrics['partiallyClipped']}"
                    )

            # Verify unresolved row with .inst-browse-btn keeps >=24px button and 36px row height.
            browse_metrics = page.evaluate(
                """() => {
                  const first = document.querySelector("#assembly-tree .tree-node");
                  first.classList.add("status-unresolved");
                  const statusCell = first.querySelector(".node-cell-status");
                  const btn = document.createElement("button");
                  btn.type = "button";
                  btn.className = "inst-browse-btn";
                  btn.textContent = "Browse";
                  statusCell.appendChild(btn);
                  const btnRect = btn.getBoundingClientRect();
                  const rowRect = first.getBoundingClientRect();
                  btn.remove();
                  first.classList.remove("status-unresolved");
                  return {
                    btnWidth: btnRect.width,
                    btnHeight: btnRect.height,
                    rowHeight: rowRect.height,
                  };
                }"""
            )
            assert browse_metrics["btnWidth"] >= 24.0
            assert browse_metrics["btnHeight"] >= 24.0
            assert browse_metrics["rowHeight"] >= 36.0

            # Optionally run axe-core target-size rule if a local axe.min.js path is provided.
            axe_path = os.environ.get("AXE_CORE_JS")
            if axe_path and Path(axe_path).is_file():
                page.add_script_tag(path=axe_path)
                violations = page.evaluate(
                    """async () => {
                      const res = await axe.run(document.getElementById("assembly-panel"), {
                        runOnly: { type: "rule", values: ["target-size"] },
                      });
                      return res.violations;
                    }"""
                )
                assert violations == [], f"axe target-size violations: {violations}"

            assert page_errors == []
        finally:
            browser.close()
