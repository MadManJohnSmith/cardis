"""Regression tests for interactive SVG chart and filterable working log on ``site/grind.html``.

Runs the inline scripts under Node with lightweight DOM stubs so CI verifies
responsive tick thinning, collision-free callout badges, keyboard-focusable
chart points, plain-language empty state, and working log filtering, search,
sorting, pagination, and reset without requiring a browser in CI.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
GRIND_HTML = REPO_ROOT / "site" / "grind.html"
GRIND_DATA = REPO_ROOT / "site" / "grind-data.js"
HISTORY_JSONL = REPO_ROOT / "fitness" / "history.jsonl"


def _extract_scripts(html: str) -> list[str]:
    scripts = re.findall(r"<script>([\s\S]*?)</script>", html)
    assert len(scripts) >= 3, "Expected theme, timeline, and chart inline scripts"
    return scripts


def _published_history_json() -> str:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    import publish_fitness as pf

    runs = pf._accepted_runs(pf.read_history(HISTORY_JSONL))
    return json.dumps(pf._history_document(runs))


def test_chart_empty_state_omits_internal_script_path() -> None:
    html = GRIND_HTML.read_text(encoding="utf-8")
    chart_js = _extract_scripts(html)[2]

    harness = f"""
const chartEl = {{ innerHTML: "" }};
global.window = {{ FITNESS_HISTORY: null }};
global.document = {{ getElementById: (id) => (id === "chart" ? chartEl : null) }};
{chart_js}
process.stdout.write(JSON.stringify({{ html: chartEl.innerHTML }}));
"""
    done = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    rendered = json.loads(done.stdout)["html"]
    assert "scripts/publish_fitness.py" not in rendered
    assert "not loaded in this preview" in rendered


def test_chart_ticks_badges_and_focusable_points_across_widths() -> None:
    html = GRIND_HTML.read_text(encoding="utf-8")
    chart_js = _extract_scripts(html)[2]
    history_json = _published_history_json()

    for width in (1072, 900, 302):
        harness = f"""
const ticksGroup = {{ innerHTML: "", querySelectorAll: () => [] }};
const wrapEl = {{
  getBoundingClientRect: () => ({{ width: {width}, height: Math.round({width} * 320 / 900) }}),
  contains: () => false,
}};
const chartEl = {{
  innerHTML: "",
  querySelector: (sel) => {{
    if (sel === ".chart-wrap") return wrapEl;
    if (sel === "#chart-x-ticks") return ticksGroup;
    if (sel === "svg") return {{ addEventListener: () => {{}} }};
    return null;
  }},
  querySelectorAll: () => [],
}};
global.window = {{ FITNESS_HISTORY: {history_json}, addEventListener: () => {{}} }};
global.document = {{
  getElementById: (id) => (id === "chart" ? chartEl : null),
  addEventListener: () => {{}},
}};
{chart_js}
process.stdout.write(JSON.stringify({{ svg: chartEl.innerHTML, ticks: ticksGroup.innerHTML }}));
"""
        done = subprocess.run(
            ["node", "-e", harness], capture_output=True, text=True, timeout=30, check=False
        )
        assert done.returncode == 0, done.stderr
        out = json.loads(done.stdout)
        svg = out["svg"]
        ticks_html = out["ticks"]

        # Tick thinning: always includes first & last, bounded count, generous spacing.
        ticks = re.findall(
            r'data-tick-index="(\d+)" x="([0-9.]+)"[^>]*>([^<]+)</text>',
            ticks_html,
        )
        assert 2 <= len(ticks) <= 7, f"Unexpected tick count at width={width}: {ticks}"
        assert ticks[0][2] == "11-10"
        assert ticks[-1][2] == "12-26"
        xs = [float(t[1]) for t in ticks]
        min_gap = max(66.0, (68.0 / max(width, 240)) * 900.0)
        for a, b in zip(xs, xs[1:], strict=False):
            assert b - a >= min_gap - 0.5, f"Ticks too close ({b - a}) at width={width}"

        # Chart SVG exposes group semantics with line chart roledescription (not role="img").
        assert 'role="group" aria-roledescription="line chart"' in svg
        assert '<svg viewBox="0 0 900 320" role="img"' not in svg
        assert 'id="chart-tooltip" role="status" aria-live="polite" hidden>' in svg

        # All 38 L2 runs are role="button" with roving tabindex (1 at 0, 37 at -1).
        pts = re.findall(
            r'<g class="chart-pt" tabindex="(-?\d+)" role="button" data-index="(\d+)" aria-label="([^"]+)">',
            svg,
        )
        assert len(pts) == 38
        tab_zero = [p for p in pts if p[0] == "0"]
        tab_neg = [p for p in pts if p[0] == "-1"]
        assert len(tab_zero) == 1
        assert tab_zero[0][1] == "37"
        assert len(tab_neg) == 37
        assert "1,297 of 1,381 (93.92%)" in pts[-1][2]
        assert "61 of 61 (100.00%)" in pts[-1][2]

        # Both pill badges exist and do not collide with Dev or Held-out paths/dots.
        badges = re.findall(
            r'data-badge="(baseline|latest)"><rect[^>]*x="([0-9.]+)" y="([0-9.]+)" width="([0-9.]+)" height="([0-9.]+)"',
            svg,
        )
        assert len(badges) == 2
        dots = [
            (float(cx), float(cy), float(r))
            for cx, cy, r in re.findall(
                r'class="chart-dot-(?:dev|ho)"[^>]*cx="([0-9.]+)" cy="([0-9.]+)" r="([0-9.]+)"',
                svg,
            )
        ]
        assert len(dots) == 76
        for name, bx, by, bw, bh in badges:
            x0, y0, w0, h0 = float(bx), float(by), float(bw), float(bh)
            for cx, cy, r in dots:
                overlaps = (
                    cx + r >= x0 and cx - r <= x0 + w0 and cy + r >= y0 and cy - r <= y0 + h0
                )
                assert not overlaps, f"Badge {name} overlaps dot ({cx}, {cy}) at width={width}"


def test_chart_roving_tabindex_keyboard_activation_escape_and_reflow() -> None:
    html = GRIND_HTML.read_text(encoding="utf-8")
    css = (REPO_ROOT / "site" / "style.css").read_text(encoding="utf-8")
    chart_js = _extract_scripts(html)[2]
    history_json = _published_history_json()

    # Verify CSS rules for hoverable tooltip and 320px reflow.
    tip_block = css.split(".chart-tooltip {", 1)[1].split("}", 1)[0]
    assert "pointer-events: auto;" in tip_block
    assert "display: none;" in tip_block
    assert "min-width: min(210px, calc(100% - 16px));" in tip_block
    assert ".chart-tooltip.is-visible { display: block; }" in css
    assert ".chart-tooltip[hidden] { display: none; }" in css
    assert "min-width: min(188px, calc(100% - 16px));" in css
    assert ".chart-tooltip-row { white-space: normal;" in css

    # Empty state must not register document keydown listeners.
    empty_harness = f"""
let docKeydownCount = 0;
const chartEl = {{ innerHTML: "" }};
global.window = {{ FITNESS_HISTORY: {{ runs: [] }} }};
global.document = {{
  getElementById: (id) => (id === "chart" ? chartEl : null),
  addEventListener: (ev) => {{ if (ev === "keydown") docKeydownCount++; }},
}};
{chart_js}
process.stdout.write(JSON.stringify({{ docKeydownCount }}));
"""
    done_empty = subprocess.run(
        ["node", "-e", empty_harness], capture_output=True, text=True, timeout=30, check=False
    )
    assert done_empty.returncode == 0, done_empty.stderr
    assert json.loads(done_empty.stdout)["docKeydownCount"] == 0

    # Full interactive DOM stub exercising roving tabindex, Enter/Space, Escape, hover, and hidePoint cleanup.
    harness = f"""
function makeClassList() {{
  const s = new Set();
  return {{
    add: (c) => s.add(c),
    remove: (c) => s.delete(c),
    toggle: (c, force) => (force === undefined ? (s.has(c) ? s.delete(c) : s.add(c)) : (force ? s.add(c) : s.delete(c))),
    contains: (c) => s.has(c),
  }};
}}
function makeNode(initialAttrs) {{
  const listeners = {{}};
  const attrs = Object.assign({{}}, initialAttrs || {{}});
  const node = {{
    innerHTML: "",
    hidden: false,
    style: {{ left: "", top: "" }},
    offsetWidth: 210,
    offsetHeight: 72,
    classList: makeClassList(),
    focused: false,
    setAttribute: (k, v) => {{ attrs[k] = String(v); }},
    getAttribute: (k) => attrs[k],
    addEventListener: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
    trigger: (ev, payload) => {{ (listeners[ev] || []).forEach((fn) => fn(payload || {{}})); }},
    querySelector: () => null,
    querySelectorAll: () => [],
    contains: (other) => other === node,
    focus: () => {{ node.focused = true; global.document.activeElement = node; }},
  }};
  return node;
}}

const docListeners = {{}};
const ticksGroup = makeNode();
const crosshair = makeNode();
const halo = makeNode();
const tooltip = makeNode();
tooltip.hidden = true;
tooltip.getBoundingClientRect = () => ({{ left: 70, top: 120, right: 280, bottom: 192, width: 210, height: 72 }});
const ptEls = Array.from({{ length: 38 }}, (_, i) => makeNode({{ tabindex: i === 37 ? "0" : "-1" }}));
const wrapEl = makeNode();
wrapEl.getBoundingClientRect = () => ({{ left: 0, top: 0, width: 302, height: 108 }});
wrapEl.contains = (t) => t === wrapEl || t === tooltip || ptEls.includes(t);
const svgEl = makeNode();
svgEl.getBoundingClientRect = () => ({{ left: 0, top: 0, width: 900, height: 320 }});

const chartEl = {{
  innerHTML: "",
  querySelector: (sel) => {{
    if (sel === ".chart-wrap") return wrapEl;
    if (sel === "svg") return svgEl;
    if (sel === "#chart-x-ticks") return ticksGroup;
    if (sel === "#chart-crosshair") return crosshair;
    if (sel === "#chart-halo") return halo;
    if (sel === "#chart-tooltip") return tooltip;
    return null;
  }},
  querySelectorAll: (sel) => (sel === ".chart-pt" ? ptEls : []),
}};

global.window = {{ FITNESS_HISTORY: {history_json}, addEventListener: () => {{}} }};
global.document = {{
  activeElement: null,
  getElementById: (id) => (id === "chart" ? chartEl : null),
  addEventListener: (ev, fn) => {{ (docListeners[ev] = docListeners[ev] || []).push(fn); }},
}};
{chart_js}

function tabZeroIndices() {{
  return ptEls.map((g, i) => (g.getAttribute("tabindex") === "0" ? i : -1)).filter((i) => i >= 0);
}}

// 1. Focus on latest point (37), then ArrowLeft -> 36, Home -> 0, End -> 37.
ptEls[37].focus();
ptEls[37].trigger("focus");
const afterFocus = {{
  tabZero: tabZeroIndices(),
  visible: tooltip.classList.contains("is-visible"),
  hidden: tooltip.hidden,
  left: tooltip.style.left,
}};

let prevented = 0;
ptEls[37].trigger("keydown", {{ key: "ArrowLeft", preventDefault: () => {{ prevented++; }} }});
const afterLeft = {{ tabZero: tabZeroIndices(), activeEl: ptEls.indexOf(global.document.activeElement) }};

ptEls[36].trigger("keydown", {{ key: "Home", preventDefault: () => {{ prevented++; }} }});
const afterHome = {{ tabZero: tabZeroIndices(), activeEl: ptEls.indexOf(global.document.activeElement) }};

ptEls[0].trigger("keydown", {{ key: "End", preventDefault: () => {{ prevented++; }} }});
const afterEnd = {{ tabZero: tabZeroIndices(), activeEl: ptEls.indexOf(global.document.activeElement) }};

// 2. Enter toggles tooltip off then on; Space toggles off then on.
ptEls[37].trigger("keydown", {{ key: "Enter", preventDefault: () => {{ prevented++; }} }});
const afterEnterHide = {{
  visible: tooltip.classList.contains("is-visible"),
  hidden: tooltip.hidden,
  left: tooltip.style.left,
  top: tooltip.style.top,
}};
ptEls[37].trigger("keydown", {{ key: "Enter", preventDefault: () => {{ prevented++; }} }});
const afterEnterShow = {{
  visible: tooltip.classList.contains("is-visible"),
  hidden: tooltip.hidden,
}};
ptEls[37].trigger("keydown", {{ key: " ", preventDefault: () => {{ prevented++; }} }});
const afterSpaceHide = {{
  visible: tooltip.classList.contains("is-visible"),
  hidden: tooltip.hidden,
}};
ptEls[37].trigger("keydown", {{ key: " ", preventDefault: () => {{ prevented++; }} }});
const afterSpaceShow = {{
  visible: tooltip.classList.contains("is-visible"),
  hidden: tooltip.hidden,
}};

// 3. Hover point 0 -> hover tooltip -> svg pointermove does not switch run.
global.document.activeElement = null;
ptEls[0].trigger("pointerenter", {{ clientX: 56, clientY: 107 }});
const dateBeforeHover = tooltip.innerHTML;
tooltip.trigger("pointerenter");
svgEl.trigger("pointermove", {{ clientX: 200, clientY: 150 }});
const dateDuringHover = tooltip.innerHTML;

// 4. Document Escape dismisses tooltip while hovered without changing activeElement.
(docListeners.keydown || []).forEach((fn) => fn({{ key: "Escape" }}));
const afterDocEscape = {{
  visible: tooltip.classList.contains("is-visible"),
  hidden: tooltip.hidden,
  left: tooltip.style.left,
  top: tooltip.style.top,
  activeElement: global.document.activeElement,
}};

// 5. Click updates roving tabindex.
ptEls[5].trigger("click", {{ stopPropagation: () => {{}} }});
const afterClick = {{ tabZero: tabZeroIndices(), visible: tooltip.classList.contains("is-visible") }};

process.stdout.write(JSON.stringify({{
  prevented,
  afterFocus,
  afterLeft,
  afterHome,
  afterEnd,
  afterEnterHide,
  afterEnterShow,
  afterSpaceHide,
  afterSpaceShow,
  hoverPreservedRun: dateBeforeHover === dateDuringHover && dateBeforeHover.includes("2026-11-10"),
  afterDocEscape,
  afterClick,
}}));
"""
    done = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    res = json.loads(done.stdout)

    assert res["prevented"] == 7
    assert res["afterFocus"]["tabZero"] == [37]
    assert res["afterFocus"]["visible"] is True
    assert res["afterFocus"]["hidden"] is False
    left_px = int(res["afterFocus"]["left"].removesuffix("px"))
    assert 8 <= left_px <= 302 - 210 - 8
    assert res["afterLeft"] == {"tabZero": [36], "activeEl": 36}
    assert res["afterHome"] == {"tabZero": [0], "activeEl": 0}
    assert res["afterEnd"] == {"tabZero": [37], "activeEl": 37}
    assert res["afterEnterHide"] == {"visible": False, "hidden": True, "left": "", "top": ""}
    assert res["afterEnterShow"] == {"visible": True, "hidden": False}
    assert res["afterSpaceHide"] == {"visible": False, "hidden": True}
    assert res["afterSpaceShow"] == {"visible": True, "hidden": False}
    assert res["hoverPreservedRun"] is True
    assert res["afterDocEscape"] == {
        "visible": False,
        "hidden": True,
        "left": "",
        "top": "",
        "activeElement": None,
    }
    assert res["afterClick"] == {"tabZero": [5], "visible": True}


def test_working_log_defaults_filters_search_sort_and_pagination() -> None:
    html = GRIND_HTML.read_text(encoding="utf-8")
    data_js = GRIND_DATA.read_text(encoding="utf-8")
    log_js = _extract_scripts(html)[1]

    harness = f"""
function makeEl() {{
  const listeners = {{}};
  const attrs = {{}};
  return {{
    innerHTML: "",
    textContent: "",
    value: "",
    hidden: false,
    setAttribute: (k, v) => {{ attrs[k] = String(v); }},
    getAttribute: (k) => attrs[k],
    addEventListener: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
    trigger: (ev, payload) => {{ (listeners[ev] || []).forEach((fn) => fn(payload || {{}})); }},
    focus: () => {{}},
  }};
}}
const els = {{
  tl: makeEl(),
  "tl-chips": makeEl(),
  "tl-search": makeEl(),
  "tl-search-clear": makeEl(),
  "tl-sort": makeEl(),
  "tl-sort-label": makeEl(),
  "tl-summary": makeEl(),
  "tl-more-wrap": makeEl(),
  "tl-more": makeEl(),
  "cls-sub": makeEl(),
  "cls-grid": makeEl(),
}};
global.window = {{}};
global.document = {{ getElementById: (id) => els[id] || null }};
{data_js}
{log_js}

const initial = {{
  summary: els["tl-summary"].textContent,
  sortLabel: els["tl-sort-label"].textContent,
  chips: els["tl-chips"].innerHTML,
  tl: els.tl.innerHTML,
  moreHidden: els["tl-more-wrap"].hidden,
}};

// Click Show more
els["tl-more"].trigger("click");
const afterMore = {{
  summary: els["tl-summary"].textContent,
  count: (els.tl.innerHTML.match(/<article class="tl-entry/g) || []).length,
}};

// Filter by census (Analysis / ruled out)
els["tl-chips"].trigger("click", {{
  target: {{ closest: () => ({{ getAttribute: () => "census" }}) }},
}});
const afterCensus = {{
  summary: els["tl-summary"].textContent,
  moreHidden: els["tl-more-wrap"].hidden,
  count: (els.tl.innerHTML.match(/<article class="tl-entry/g) || []).length,
}};

// Toggle sort to oldest first
els["tl-sort"].trigger("click");
const afterOldest = {{
  sortLabel: els["tl-sort-label"].textContent,
  firstDate: (els.tl.innerHTML.match(/<time class="tl-date">([^<]+)<\\/time>/) || [])[1],
}};

// Search with no match -> empty state -> Reset filters
els["tl-search"].value = "nonexistent-needle-xyz";
els["tl-search"].trigger("input");
const afterNoMatch = {{
  summary: els["tl-summary"].textContent,
  hasEmpty: els.tl.innerHTML.includes('class="tl-empty"'),
  hasReset: els.tl.innerHTML.includes('id="tl-reset"'),
}};

els.tl.trigger("click", {{
  target: {{ closest: (sel) => (sel === "#tl-reset" ? {{}} : null) }},
}});
const afterReset = {{
  summary: els["tl-summary"].textContent,
  searchVal: els["tl-search"].value,
}};

process.stdout.write(JSON.stringify({{
  initial, afterMore, afterCensus, afterOldest, afterNoMatch, afterReset,
}}));
"""
    done = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    res = json.loads(done.stdout)

    assert res["initial"]["summary"] == "Showing 12 of 60 entries"
    assert res["initial"]["sortLabel"] == "Newest first"
    assert not res["initial"]["moreHidden"]
    assert "All (60)" in res["initial"]["chips"]
    assert "Measurement accepted (26)" in res["initial"]["chips"]
    assert "Decoder update (18)" in res["initial"]["chips"]
    assert "Analysis / ruled out (9)" in res["initial"]["chips"]
    assert "Tooling update (6)" in res["initial"]["chips"]
    assert "Queued (1)" in res["initial"]["chips"]
    first_date = re.search(r'<time class="tl-date">([^<]+)</time>', res["initial"]["tl"])
    assert first_date is not None and first_date.group(1) == "2026-12-26"
    assert "https://github.com/MadManJohnSmith/cardis/commit/17a83881" in res["initial"]["tl"]
    assert "run 20261226T015858Z-7b6820" in res["initial"]["tl"]

    assert res["afterMore"] == {"summary": "Showing 24 of 60 entries", "count": 24}
    assert res["afterCensus"] == {
        "summary": "Showing 9 of 9 entries",
        "moreHidden": True,
        "count": 9,
    }
    assert res["afterOldest"] == {"sortLabel": "Oldest first", "firstDate": "2026-11-12"}
    assert res["afterNoMatch"] == {
        "summary": "Showing 0 of 0 entries",
        "hasEmpty": True,
        "hasReset": True,
    }
    assert res["afterReset"] == {"summary": "Showing 12 of 60 entries", "searchVal": ""}
