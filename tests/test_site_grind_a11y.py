"""Accessibility and reflow regression tests for ``site/grind.html``.

Verifies WCAG 2.2 SC 1.3.1 (semantic ``<thead>``, ``<th scope="col">``, and
``<th scope="row">`` headers), SC 1.4.10 (``.table-wrap`` scroll container and
constrained ``.cls-grid``/``.cls-card`` sizing), and SC 2.1.1 (focusable
scrollable regions with ``:focus-visible`` styling) without needing a browser
in CI.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
GRIND_HTML = REPO_ROOT / "site" / "grind.html"
GRIND_DATA = REPO_ROOT / "site" / "grind-data.js"
STYLE_CSS = REPO_ROOT / "site" / "style.css"


def _extract_grind_table_script(html: str) -> str:
    scripts = re.findall(r"<script>([\s\S]*?)</script>", html)
    # scripts[0] is the theme snippet, scripts[1] renders timeline & cards.
    assert len(scripts) >= 3, "Expected grind inline scripts"
    return scripts[1]


def test_grind_css_reflow_and_focus_rules() -> None:
    css = STYLE_CSS.read_text(encoding="utf-8")
    assert ".table-wrap:focus-visible" in css
    assert "repeat(auto-fit, minmax(min(100%, 280px), 1fr))" in css
    cls_card_block = css.split(".cls-card {", 1)[1].split("}", 1)[0]
    assert "min-width: 0" in cls_card_block
    assert ".cls-card .table-wrap" in css
    wrap_block = css.split(".cls-card .table-wrap {", 1)[1].split("}", 1)[0]
    for prop in ("margin-top:", "border:", "border-radius:", "background:"):
        assert prop in wrap_block
    assert ".cls-card thead th" in css
    assert ".cls-card thead th.n" in css
    assert ".cls-card tbody th" in css


def test_grind_tables_emit_scroll_wrappers_and_semantic_headers() -> None:
    html = GRIND_HTML.read_text(encoding="utf-8")
    data_js = GRIND_DATA.read_text(encoding="utf-8")
    app_js = _extract_grind_table_script(html)

    harness = f"""
const els = {{
  tl: {{ innerHTML: "" }},
  "cls-sub": {{ textContent: "" }},
  "cls-grid": {{ innerHTML: "" }},
}};
global.window = {{}};
global.document = {{
  getElementById: (id) => els[id] || null,
}};
{data_js}
{app_js}
process.stdout.write(JSON.stringify({{ clsGrid: els["cls-grid"].innerHTML }}));
"""
    done = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    cls_grid = json.loads(done.stdout)["clsGrid"]

    cards = re.findall(r'<div class="cls-card">([\s\S]*?)</table></div></div>', cls_grid)
    assert len(cards) == 4

    expected_specs = [
        ("cls-w26", ["Metric", "Value", "Notes"]),
        ("cls-marathon", ["Metric", "Value", "Notes"]),
        ("cls-baseline", ["Class", "Count", "Notes"]),
        ("cls-fail-closed", ["Family", "Count", "Notes"]),
    ]

    for card_html, (expected_id, expected_headers) in zip(cards, expected_specs, strict=True):
        h3 = re.search(r'<h3 id="([^"]+)">([^<]+)</h3>', card_html)
        assert h3 is not None, f"Missing heading with id in card: {card_html[:120]}"
        assert h3.group(1) == expected_id

        wrap = re.search(
            r'<div class="table-wrap" role="region" tabindex="0" aria-labelledby="([^"]+)">',
            card_html,
        )
        assert wrap is not None, f"Missing accessible .table-wrap in {expected_id}"
        assert wrap.group(1) == expected_id

        thead = re.search(r"<thead><tr>([\s\S]*?)</tr></thead>", card_html)
        assert thead is not None, f"Missing <thead> in {expected_id}"
        col_headers = re.findall(r'<th scope="col"(?: class="n")?>([^<]+)</th>', thead.group(1))
        assert col_headers == expected_headers
        assert '<th scope="col" class="n">' in thead.group(1)

        tbody = re.search(r"<tbody>([\s\S]*?)</tbody>", card_html)
        assert tbody is not None, f"Missing <tbody> in {expected_id}"
        rows = re.findall(r"<tr>([\s\S]*?)</tr>", tbody.group(1))
        assert rows, f"No tbody rows in {expected_id}"
        for row in rows:
            assert re.match(r'^<th scope="row">[^<]+</th><td class="n">[^<]+</td><td>.*</td>$', row)


def test_grind_chart_thins_date_ticks_and_clears_baseline_label() -> None:
    html = GRIND_HTML.read_text(encoding="utf-8")
    scripts = re.findall(r"<script>([\s\S]*?)</script>", html)
    assert len(scripts) >= 3, "Expected grind chart inline script"
    chart_js = scripts[2]

    history_path = REPO_ROOT / "fitness" / "history.jsonl"
    runs = []
    for line in history_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        if not row.get("accepted"):
            continue
        l2 = row.get("scalars", {}).get("L2")
        if l2 is None:
            continue
        runs.append(
            {
                "timestamp": row["timestamp"],
                "l2": {
                    "dev": {"pct": round(l2["dev"]["rate"] * 100, 2)},
                    "held-out": {"pct": round(l2["held-out"]["rate"] * 100, 2)},
                },
            }
        )
    assert len(runs) == 38

    harness = f"""
const chartEl = {{ innerHTML: "" }};
global.window = {{ FITNESS_HISTORY: {{ runs: {json.dumps(runs)} }} }};
global.document = {{
  getElementById: (id) => (id === "chart" ? chartEl : null),
}};
{chart_js}
process.stdout.write(JSON.stringify({{ svg: chartEl.innerHTML }}));
"""
    done = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    svg = json.loads(done.stdout)["svg"]

    # All 38 accepted L2 points remain plotted on both Dev and Held-out series.
    circles = re.findall(r"<circle\b", svg)
    assert len(circles) == 76

    # X-axis date ticks (at y="310") are thinned to 6..8 non-overlapping MM-DD labels.
    tick_matches = re.findall(
        r'<text x="([0-9.]+)" y="310" text-anchor="(start|middle|end)"[^>]*>(\d\d-\d\d)</text>',
        svg,
    )
    assert 6 <= len(tick_matches) <= 8, f"Expected 6-8 date ticks, got {len(tick_matches)}: {tick_matches}"
    dates = [m[2] for m in tick_matches]
    xs = [float(m[0]) for m in tick_matches]
    assert dates[0] == "11-10"
    assert dates[-1] == "12-26"
    assert tick_matches[0][1] == "start"
    assert tick_matches[-1][1] == "end"
    for prev_d, cur_d in zip(dates, dates[1:]):
        assert prev_d != cur_d, f"Consecutive duplicate date label: {dates}"
    for prev_x, cur_x in zip(xs, xs[1:]):
        assert cur_x - prev_x >= 110.0, f"Date labels too close: {cur_x - prev_x:.1f} < 110"

    # Baseline label sits above the starting point and clear of the 0% grid line (y=286).
    baseline_match = re.search(
        r'<text x="([0-9.]+)" y="([0-9.]+)" text-anchor="start"[^>]*>baseline 5\.50%</text>',
        svg,
    )
    assert baseline_match is not None, "Missing repositioned baseline 5.50% label"
    bx, by = float(baseline_match.group(1)), float(baseline_match.group(2))
    first_y = 18 + (320 - 18 - 34) * (1 - 5.50 / 100)
    assert bx == 52.0
    assert by < first_y
    assert by < 286.0 - 10.0

