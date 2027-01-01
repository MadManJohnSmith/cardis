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
    assert "chart-scroll" not in rendered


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

        # Chart SVG uses role="group" inside .chart-scroll with min-width >= 980px
        # and marks decorative layers aria-hidden="true".
        assert '<div class="chart-scroll">' in svg
        assert 'role="group"' in svg
        assert 'role="img"' not in svg
        min_w = re.search(r'<svg[^>]*style="min-width:(\d+)px"', svg)
        assert min_w is not None and int(min_w.group(1)) >= 980
        assert '<g class="chart-decor" aria-hidden="true">' in svg
        assert '<g class="chart-x-ticks" id="chart-x-ticks" aria-hidden="true">' in svg

        # All 38 L2 runs use roving tabindex (1 tabindex="0", 37 tabindex="-1")
        # and r="11" hit targets with Dev + Held-out aria-labels.
        pts = re.findall(
            r'<g class="chart-pt" tabindex="(0|-1)" role="button" data-index="(\d+)" aria-label="([^"]+)">'
            r'<circle class="chart-pt-hit"[^>]*r="11"/>',
            svg,
        )
        assert len(pts) == 38
        assert sum(1 for tab, _, _ in pts if tab == "0") == 1
        assert sum(1 for tab, _, _ in pts if tab == "-1") == 37
        assert pts[0][0] == "0"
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
    getAttribute: (k) => (k in attrs ? attrs[k] : null),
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
  "tl-sort-status": makeEl(),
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
  sortAriaLabel: els["tl-sort"].getAttribute("aria-label"),
  sortAriaPressed: els["tl-sort"].getAttribute("aria-pressed"),
  sortStatus: els["tl-sort-status"].textContent,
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
  sortAriaLabel: els["tl-sort"].getAttribute("aria-label"),
  sortAriaPressed: els["tl-sort"].getAttribute("aria-pressed"),
  sortStatus: els["tl-sort-status"].textContent,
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

    assert 'id="tl-sort" type="button" aria-label="Sort order: Newest first"' in html
    assert 'id="tl-sort" type="button" aria-pressed' not in html
    assert res["initial"]["summary"] == "Showing 12 of 60 entries"
    assert res["initial"]["sortLabel"] == "Newest first"
    assert res["initial"]["sortAriaLabel"] == "Sort order: Newest first"
    assert res["initial"]["sortAriaPressed"] is None
    assert res["initial"]["sortStatus"] == ""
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
    assert res["afterOldest"] == {
        "sortLabel": "Oldest first",
        "sortAriaLabel": "Sort order: Oldest first",
        "sortAriaPressed": None,
        "sortStatus": "Working log sorted: Oldest first",
        "firstDate": "2026-11-12",
    }
    assert res["afterNoMatch"] == {
        "summary": "Showing 0 of 0 entries",
        "hasEmpty": True,
        "hasReset": True,
    }
    assert res["afterReset"] == {"summary": "Showing 12 of 60 entries", "searchVal": ""}


def test_chart_roving_tabindex_escape_and_tooltip_hover_persistence() -> None:
    html = GRIND_HTML.read_text(encoding="utf-8")
    chart_js = _extract_scripts(html)[2]
    history_json = _published_history_json()

    harness = f"""
function makeClassList() {{
  const set = new Set();
  return {{
    add: (c) => set.add(c),
    remove: (c) => set.delete(c),
    toggle: (c, force) => (force ? set.add(c) : set.delete(c)),
    contains: (c) => set.has(c),
  }};
}}
function makeNode(extra) {{
  const listeners = {{}};
  const attrs = {{}};
  return Object.assign({{
    innerHTML: "",
    style: {{}},
    classList: makeClassList(),
    setAttribute: (k, v) => {{ attrs[k] = String(v); }},
    getAttribute: (k) => attrs[k],
    addEventListener: (ev, fn) => {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
    trigger: (ev, payload) => {{ (listeners[ev] || []).forEach((fn) => fn(payload || {{}})); }},
    querySelector: () => null,
    querySelectorAll: () => [],
  }}, extra || {{}});
}}

const ptNodes = Array.from({{ length: 38 }}, (_, i) => {{
  const node = makeNode({{
    focused: 0,
    scrolled: 0,
    focus() {{ this.focused += 1; }},
    scrollIntoView() {{ this.scrolled += 1; }},
  }});
  node.setAttribute("tabindex", i === 0 ? "0" : "-1");
  return node;
}});

const wrapEl = makeNode({{
  getBoundingClientRect: () => ({{ width: 320, height: 320 }}),
  contains: () => false,
}});
const scrollEl = makeNode({{ scrollLeft: 200 }});
const svgEl = makeNode({{
  getBoundingClientRect: () => ({{ left: 0, width: 980, height: 348 }}),
}});
const ticksGroup = makeNode();
const crosshair = makeNode();
const halo = makeNode();
const tooltip = makeNode({{ offsetWidth: 215, offsetHeight: 72 }});
const docListeners = {{}};

const chartEl = {{
  innerHTML: "",
  querySelector: (sel) => {{
    if (sel === ".chart-wrap") return wrapEl;
    if (sel === ".chart-scroll") return scrollEl;
    if (sel === "svg") return svgEl;
    if (sel === "#chart-x-ticks") return ticksGroup;
    if (sel === "#chart-crosshair") return crosshair;
    if (sel === "#chart-halo") return halo;
    if (sel === "#chart-tooltip") return tooltip;
    return null;
  }},
  querySelectorAll: (sel) => (sel === ".chart-pt" ? ptNodes : []),
}};

let nextTimerId = 1;
const timers = new Map();
global.setTimeout = (fn) => {{
  const id = nextTimerId++;
  timers.set(id, fn);
  return id;
}};
global.clearTimeout = (id) => {{ timers.delete(id); }};
global.window = {{ FITNESS_HISTORY: {history_json}, addEventListener: () => {{}} }};
global.document = {{
  activeElement: null,
  getElementById: (id) => (id === "chart" ? chartEl : null),
  addEventListener: (ev, fn) => {{ (docListeners[ev] = docListeners[ev] || []).push(fn); }},
}};

{chart_js}

function fireDoc(ev, payload) {{
  (docListeners[ev] || []).forEach((fn) => fn(payload || {{}}));
}}
function flushTimers() {{
  const pending = Array.from(timers.values());
  timers.clear();
  pending.forEach((fn) => fn());
}}

// 1. Roving tabindex: ArrowRight -> End -> Home -> ArrowLeft
ptNodes[0].trigger("keydown", {{ key: "ArrowRight", preventDefault: () => {{}} }});
const afterRight = {{
  t0: ptNodes[0].getAttribute("tabindex"),
  t1: ptNodes[1].getAttribute("tabindex"),
  f1: ptNodes[1].focused,
  s1: ptNodes[1].scrolled,
  tipVisible: tooltip.classList.contains("is-visible"),
}};

ptNodes[1].trigger("keydown", {{ key: "End", preventDefault: () => {{}} }});
const afterEnd = {{
  t1: ptNodes[1].getAttribute("tabindex"),
  t37: ptNodes[37].getAttribute("tabindex"),
  f37: ptNodes[37].focused,
  s37: ptNodes[37].scrolled,
  leftPx: parseInt(tooltip.style.left, 10),
}};

ptNodes[37].trigger("keydown", {{ key: "Home", preventDefault: () => {{}} }});
const afterHome = {{
  t0: ptNodes[0].getAttribute("tabindex"),
  t37: ptNodes[37].getAttribute("tabindex"),
}};

// 2. Document-level Escape dismisses tooltip when activeIndex >= 0
fireDoc("keydown", {{ key: "Escape" }});
const afterDocEsc = {{ tipVisible: tooltip.classList.contains("is-visible") }};

// 3. Tooltip hover persistence: hover point -> leave SVG -> enter tooltip -> flush timers -> still visible
ptNodes[5].trigger("pointerenter");
svgEl.trigger("pointerleave");
tooltip.trigger("pointerenter");
flushTimers();
const whileOverTooltip = {{ tipVisible: tooltip.classList.contains("is-visible") }};

// Leave tooltip -> flush timers -> hides
tooltip.trigger("pointerleave");
flushTimers();
const afterLeaveTooltip = {{ tipVisible: tooltip.classList.contains("is-visible") }};

process.stdout.write(JSON.stringify({{
  afterRight, afterEnd, afterHome, afterDocEsc, whileOverTooltip, afterLeaveTooltip,
}}));
"""
    done = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    res = json.loads(done.stdout)

    assert res["afterRight"] == {
        "t0": "-1",
        "t1": "0",
        "f1": 1,
        "s1": 1,
        "tipVisible": True,
    }
    assert res["afterEnd"]["t1"] == "-1"
    assert res["afterEnd"]["t37"] == "0"
    assert res["afterEnd"]["f37"] == 1
    assert res["afterEnd"]["s37"] == 1
    assert 8 <= res["afterEnd"]["leftPx"] <= 320 - 215 - 8
    assert res["afterHome"] == {"t0": "0", "t37": "-1"}
    assert res["afterDocEsc"] == {"tipVisible": False}
    assert res["whileOverTooltip"] == {"tipVisible": True}
    assert res["afterLeaveTooltip"] == {"tipVisible": False}
