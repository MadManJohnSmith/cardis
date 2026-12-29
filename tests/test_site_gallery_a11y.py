"""Accessibility regression tests for ``site/gallery.html``.

Verifies WCAG 2.2 SC 2.2.2 (reduced-motion default and pause/resume toggle),
SC 1.1.1 (``role="img"`` and dynamic ``aria-label`` on ``canvas#stage``), and
SC 2.1.1 (focusable canvas with keyboard orbit/zoom controls) without needing
a browser in CI.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
GALLERY_HTML = REPO_ROOT / "site" / "gallery.html"
GALLERY_DATA = REPO_ROOT / "site" / "gallery-data.js"
STYLE_CSS = REPO_ROOT / "site" / "style.css"


def _extract_gallery_scripts(html: str) -> str:
    scripts = re.findall(r"<script>([\s\S]*?)</script>", html)
    # Skip the first inline <script> (theme head snippet); include GALLERY_PLAIN,
    # INSPECT_SAMPLE, and the gallery controller IIFE.
    assert len(scripts) >= 4, "Expected gallery inline scripts"
    return "\n".join(scripts[1:])


def test_gallery_markup_and_focus_styles() -> None:
    html = GALLERY_HTML.read_text(encoding="utf-8")
    canvas_match = re.search(r'<canvas\b[^>]*\bid="stage"[^>]*>', html)
    assert canvas_match, "canvas#stage not found"
    canvas_tag = canvas_match.group(0)
    assert 'role="img"' in canvas_tag
    assert 'tabindex="0"' in canvas_tag
    label_match = re.search(r'aria-label="([^"]+)"', canvas_tag)
    assert label_match and label_match.group(1).strip()

    hint_match = re.search(r'<div class="mesh-hint" id="mesh-hint">([\s\S]*?)</div>', html)
    assert hint_match, ".mesh-hint bar not found"
    hint_html = hint_match.group(1)
    assert "arrow keys" in hint_html.lower()
    assert re.search(r'<button\b[^>]*\bid="toggle-rotation"[^>]*\btype="button"[^>]*\baria-pressed="false"[^>]*>', hint_html)
    assert re.search(r'<button\b[^>]*\bid="reset-view"[^>]*\btype="button"[^>]*>Reset view</button>', hint_html)

    css = STYLE_CSS.read_text(encoding="utf-8")
    assert ".mesh-stage canvas:focus-visible" in css
    assert "outline:" in css.split(".mesh-stage canvas:focus-visible", 1)[1].split("}", 1)[0]
    assert ".mesh-meta pre" in css
    meta_pre_rule = css.split(".mesh-meta pre", 1)[1].split("}", 1)[0]
    assert "word-break: break-all" not in meta_pre_rule

    pick_match = re.search(r'<div\b[^>]*\bid="mesh-pick"[^>]*>', html)
    assert pick_match, "#mesh-pick container not found"
    pick_tag = pick_match.group(0)
    assert 'role="group"' in pick_tag
    pick_label = re.search(r'aria-label="([^"]+)"', pick_tag)
    assert pick_label and pick_label.group(1).strip()


def test_gallery_mesh_pick_aria_pressed_and_announcements() -> None:
    html = GALLERY_HTML.read_text(encoding="utf-8")
    data_js = GALLERY_DATA.read_text(encoding="utf-8")
    app_js = _extract_gallery_scripts(html)

    harness = f"""
const listeners = new Map();
const announcements = [];
function makeBtn(attrs = {{}}) {{
  const map = new Map(Object.entries(attrs));
  const classes = new Set();
  return {{
    getAttribute(k) {{ return map.has(k) ? map.get(k) : null; }},
    setAttribute(k, v) {{ map.set(k, String(v)); }},
    classList: {{
      toggle(c, on) {{ if (on) classes.add(c); else classes.delete(c); }},
      contains(c) {{ return classes.has(c); }},
    }},
  }};
}}
function makeEl(id, attrs = {{}}) {{
  const map = new Map(Object.entries(attrs));
  let _innerHTML = "";
  let _buttons = [];
  const el = {{
    id,
    textContent: "",
    clientWidth: 640,
    clientHeight: 460,
    width: 640,
    height: 460,
    get innerHTML() {{ return _innerHTML; }},
    set innerHTML(v) {{
      _innerHTML = String(v);
      if (id === "mesh-pick") {{
        _buttons = [];
        const re = /<button\\b([^>]*)>/g;
        let m;
        while ((m = re.exec(_innerHTML)) !== null) {{
          const raw = m[1];
          const bAttrs = {{}};
          const are = /([a-z-]+)="([^"]*)"/g;
          let am;
          while ((am = are.exec(raw)) !== null) bAttrs[am[1]] = am[2];
          _buttons.push(makeBtn(bAttrs));
        }}
      }}
    }},
    getAttribute(k) {{ return map.has(k) ? map.get(k) : null; }},
    setAttribute(k, v) {{ map.set(k, String(v)); }},
    addEventListener(type, fn) {{
      if (!listeners.has(id)) listeners.set(id, {{}});
      listeners.get(id)[type] = fn;
    }},
    querySelectorAll(sel) {{ return id === "mesh-pick" && sel === "button" ? _buttons : []; }},
    setPointerCapture() {{}},
    getContext() {{
      return {{
        setTransform() {{}}, clearRect() {{}}, fillRect() {{}}, beginPath() {{}},
        moveTo() {{}}, lineTo() {{}}, closePath() {{}}, fill() {{}}, stroke() {{}},
      }};
    }},
  }};
  return el;
}}

const els = {{
  "mesh-pick": makeEl("mesh-pick", {{ role: "group", "aria-label": "Exported models" }}),
  "mesh-meta": makeEl("mesh-meta"),
  "stage": makeEl("stage", {{ role: "img", tabindex: "0", "aria-label": "Interactive 3D mesh preview" }}),
  "toggle-rotation": makeEl("toggle-rotation", {{ "aria-pressed": "false" }}),
  "inspect-json": makeEl("inspect-json"),
}};

global.requestAnimationFrame = () => 1;
global.cancelAnimationFrame = () => {{}};
global.window = {{
  devicePixelRatio: 1,
  matchMedia: () => ({{ matches: true }}),
  addEventListener() {{}},
  cardisAnnounce(msg) {{ announcements.push(msg); }},
}};
global.document = {{
  getElementById: (id) => els[id] || null,
}};

{data_js}
{app_js}

const snapshot = () => els["mesh-pick"].querySelectorAll("button").map((b) => ({{
  type: b.getAttribute("type"),
  pressed: b.getAttribute("aria-pressed"),
  active: b.classList.contains("active"),
}}));

const initialButtons = snapshot();
const initialAnnouncements = [...announcements];

listeners.get("mesh-pick").click({{
  target: {{ closest: () => ({{ getAttribute: () => "2" }}) }},
}});
const afterClick2Buttons = snapshot();
const afterClick2Announcements = [...announcements];

process.stdout.write(JSON.stringify({{
  initialButtons,
  initialAnnouncements,
  afterClick2Buttons,
  afterClick2Announcements,
}}));
"""
    done = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    res = json.loads(done.stdout)

    assert len(res["initialButtons"]) == 5
    assert all(b["type"] == "button" for b in res["initialButtons"])
    assert [b["pressed"] for b in res["initialButtons"]] == ["true", "false", "false", "false", "false"]
    assert res["initialAnnouncements"] == []

    assert [b["pressed"] for b in res["afterClick2Buttons"]] == ["false", "false", "true", "false", "false"]
    assert len(res["afterClick2Announcements"]) == 1
    assert "Several shapes in one file" in res["afterClick2Announcements"][0]
    assert "points" in res["afterClick2Announcements"][0]
    assert "triangles" in res["afterClick2Announcements"][0]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("reduced_motion", [True, False])
def test_gallery_script_reduced_motion_toggle_and_keyboard(reduced_motion: bool) -> None:
    html = GALLERY_HTML.read_text(encoding="utf-8")
    data_js = GALLERY_DATA.read_text(encoding="utf-8")
    app_js = _extract_gallery_scripts(html)

    harness = f"""
const listeners = new Map();
function makeEl(id, attrs = {{}}) {{
  const map = new Map(Object.entries(attrs));
  const el = {{
    id,
    innerHTML: "",
    textContent: "",
    clientWidth: 640,
    clientHeight: 460,
    width: 640,
    height: 460,
    getAttribute(k) {{ return map.has(k) ? map.get(k) : null; }},
    setAttribute(k, v) {{ map.set(k, String(v)); }},
    addEventListener(type, fn) {{
      if (!listeners.has(id)) listeners.set(id, {{}});
      listeners.get(id)[type] = fn;
    }},
    querySelectorAll() {{ return []; }},
    setPointerCapture() {{}},
    getContext() {{
      return {{
        setTransform() {{}},
        clearRect() {{}},
        fillRect() {{}},
        beginPath() {{}},
        moveTo() {{}},
        lineTo() {{}},
        closePath() {{}},
        fill() {{}},
        stroke() {{}},
      }};
    }},
  }};
  return el;
}}

const els = {{
  "mesh-pick": makeEl("mesh-pick"),
  "mesh-meta": makeEl("mesh-meta"),
  "stage": makeEl("stage", {{ role: "img", tabindex: "0", "aria-label": "Interactive 3D mesh preview" }}),
  "toggle-rotation": makeEl("toggle-rotation", {{ "aria-pressed": "false" }}),
  "inspect-json": makeEl("inspect-json"),
}};

let rafSeq = 0;
const activeRafs = new Map();
global.requestAnimationFrame = (fn) => {{
  const id = ++rafSeq;
  activeRafs.set(id, fn);
  return id;
}};
global.cancelAnimationFrame = (id) => {{
  activeRafs.delete(id);
}};

global.window = {{
  devicePixelRatio: 1,
  matchMedia: (q) => ({{ matches: q.includes("prefers-reduced-motion") ? {str(reduced_motion).lower()} : false }}),
  addEventListener() {{}},
}};
global.document = {{
  getElementById: (id) => els[id] || null,
}};

{data_js}
{app_js}

const initial = {{
  ariaLabel: els.stage.getAttribute("aria-label"),
  btnText: els["toggle-rotation"].textContent,
  btnPressed: els["toggle-rotation"].getAttribute("aria-pressed"),
  rafCount: activeRafs.size,
}};

// Toggle once
listeners.get("toggle-rotation").click();
const afterToggle1 = {{
  btnText: els["toggle-rotation"].textContent,
  btnPressed: els["toggle-rotation"].getAttribute("aria-pressed"),
  rafCount: activeRafs.size,
}};

// Toggle back
listeners.get("toggle-rotation").click();
const afterToggle2 = {{
  btnText: els["toggle-rotation"].textContent,
  btnPressed: els["toggle-rotation"].getAttribute("aria-pressed"),
  rafCount: activeRafs.size,
}};

// Switch to mesh 4 via pick click
listeners.get("mesh-pick").click({{
  target: {{
    closest: () => ({{ getAttribute: () => "4" }}),
  }},
}});
const afterSelect4 = {{
  ariaLabel: els.stage.getAttribute("aria-label"),
  btnText: els["toggle-rotation"].textContent,
  btnPressed: els["toggle-rotation"].getAttribute("aria-pressed"),
  rafCount: activeRafs.size,
}};

// Ensure keydown on canvas pauses rotation and calls preventDefault for handled keys
let prevented = 0;
for (const key of ["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "+", "=", "-", "_"]) {{
  listeners.get("stage").keydown({{
    key,
    ctrlKey: false,
    metaKey: false,
    altKey: false,
    preventDefault() {{ prevented++; }},
  }});
}}
// Modified shortcut must be ignored
let ctrlPrevented = 0;
listeners.get("stage").keydown({{
  key: "+",
  ctrlKey: true,
  metaKey: false,
  altKey: false,
  preventDefault() {{ ctrlPrevented++; }},
}});

const afterKeys = {{
  prevented,
  ctrlPrevented,
  btnText: els["toggle-rotation"].textContent,
  btnPressed: els["toggle-rotation"].getAttribute("aria-pressed"),
  rafCount: activeRafs.size,
}};

process.stdout.write(JSON.stringify({{ initial, afterToggle1, afterToggle2, afterSelect4, afterKeys }}));
"""
    done = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    res = json.loads(done.stdout)

    assert "Box" in res["initial"]["ariaLabel"]
    assert "8 points, 12 triangles" in res["initial"]["ariaLabel"]
    if reduced_motion:
        assert res["initial"]["btnText"] == "Play rotation"
        assert res["initial"]["btnPressed"] == "true"
        assert res["initial"]["rafCount"] == 0
        assert res["afterToggle1"]["btnText"] == "Pause rotation"
        assert res["afterToggle1"]["btnPressed"] == "false"
        assert res["afterToggle1"]["rafCount"] == 1
        assert res["afterToggle2"]["btnText"] == "Play rotation"
        assert res["afterToggle2"]["btnPressed"] == "true"
        assert res["afterToggle2"]["rafCount"] == 0
        # Switching mesh keeps paused state
        assert res["afterSelect4"]["btnPressed"] == "true"
        assert res["afterSelect4"]["rafCount"] == 0
    else:
        assert res["initial"]["btnText"] == "Pause rotation"
        assert res["initial"]["btnPressed"] == "false"
        assert res["initial"]["rafCount"] == 1
        assert res["afterToggle1"]["btnText"] == "Play rotation"
        assert res["afterToggle1"]["btnPressed"] == "true"
        assert res["afterToggle1"]["rafCount"] == 0
        assert res["afterToggle2"]["btnText"] == "Pause rotation"
        assert res["afterToggle2"]["btnPressed"] == "false"
        assert res["afterToggle2"]["rafCount"] == 1
        # Switching mesh keeps playing state
        assert res["afterSelect4"]["btnPressed"] == "false"
        assert res["afterSelect4"]["rafCount"] == 1

    assert "A real part" in res["afterSelect4"]["ariaLabel"]
    assert "80 points, 140 triangles" in res["afterSelect4"]["ariaLabel"]
    assert res["afterKeys"]["prevented"] == 8
    assert res["afterKeys"]["ctrlPrevented"] == 0
    assert res["afterKeys"]["btnText"] == "Play rotation"
    assert res["afterKeys"]["btnPressed"] == "true"
    assert res["afterKeys"]["rafCount"] == 0


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_gallery_metadata_disclosure_observer_and_inspect_once() -> None:
    html = GALLERY_HTML.read_text(encoding="utf-8")
    data_js = GALLERY_DATA.read_text(encoding="utf-8")
    app_js = _extract_gallery_scripts(html)

    harness = f"""
const listeners = new Map();
let inspectWrites = 0;
function makeEl(id, attrs = {{}}) {{
  const map = new Map(Object.entries(attrs));
  let _text = "";
  return {{
    id,
    innerHTML: "",
    get textContent() {{ return _text; }},
    set textContent(v) {{
      _text = String(v);
      if (id === "inspect-json") inspectWrites++;
    }},
    clientWidth: 640,
    clientHeight: 460,
    width: 640,
    height: 460,
    getAttribute(k) {{ return map.has(k) ? map.get(k) : null; }},
    setAttribute(k, v) {{ map.set(k, String(v)); }},
    addEventListener(type, fn) {{
      if (!listeners.has(id)) listeners.set(id, {{}});
      listeners.get(id)[type] = fn;
    }},
    querySelectorAll() {{ return []; }},
    setPointerCapture() {{}},
    getContext() {{
      return {{
        setTransform() {{}}, clearRect() {{}}, fillRect() {{}},
        beginPath() {{}}, moveTo() {{}}, lineTo() {{}}, closePath() {{}},
        fill() {{}}, stroke() {{}},
      }};
    }},
  }};
}}

const els = {{
  "mesh-pick": makeEl("mesh-pick"),
  "mesh-meta": makeEl("mesh-meta"),
  "stage": makeEl("stage", {{ role: "img", tabindex: "0", "aria-label": "Interactive 3D mesh preview" }}),
  "toggle-rotation": makeEl("toggle-rotation", {{ "aria-pressed": "false" }}),
  "reset-view": makeEl("reset-view"),
  "inspect-json": makeEl("inspect-json"),
}};

let rafSeq = 0;
const activeRafs = new Map();
global.requestAnimationFrame = (fn) => {{
  const id = ++rafSeq;
  activeRafs.set(id, fn);
  return id;
}};
global.cancelAnimationFrame = (id) => {{ activeRafs.delete(id); }};

let ioCallback = null;
global.IntersectionObserver = class {{
  constructor(cb) {{ ioCallback = cb; }}
  observe() {{}}
}};

global.window = {{
  devicePixelRatio: 1,
  matchMedia: () => ({{ matches: false }}),
  addEventListener() {{}},
}};
global.document = {{
  getElementById: (id) => els[id] || null,
  addEventListener() {{}},
}};

{data_js}
{app_js}

const metaByIndex = [];
for (let i = 0; i < 5; i++) {{
  listeners.get("mesh-pick").click({{ target: {{ closest: () => ({{ getAttribute: () => String(i) }}) }} }});
  metaByIndex.push(els["mesh-meta"].innerHTML);
}}

// Off-screen stops rAF; back on-screen resumes rAF
ioCallback([{{ isIntersecting: false }}]);
const rafWhenHidden = activeRafs.size;
ioCallback([{{ isIntersecting: true }}]);
const rafWhenVisible = activeRafs.size;

// Space toggles rotation; R resets view without toggling paused state
let spacePrevented = 0;
listeners.get("stage").keydown({{
  key: " ", ctrlKey: false, metaKey: false, altKey: false,
  preventDefault() {{ spacePrevented++; }},
}});
const afterSpacePause = {{
  btnText: els["toggle-rotation"].textContent,
  btnPressed: els["toggle-rotation"].getAttribute("aria-pressed"),
  rafCount: activeRafs.size,
}};

let rPrevented = 0;
listeners.get("stage").keydown({{
  key: "r", ctrlKey: false, metaKey: false, altKey: false,
  preventDefault() {{ rPrevented++; }},
}});
const afterR = {{
  btnText: els["toggle-rotation"].textContent,
  btnPressed: els["toggle-rotation"].getAttribute("aria-pressed"),
  rafCount: activeRafs.size,
}};

listeners.get("reset-view").click();
const afterResetBtn = {{
  btnText: els["toggle-rotation"].textContent,
  btnPressed: els["toggle-rotation"].getAttribute("aria-pressed"),
}};

process.stdout.write(JSON.stringify({{
  inspectWrites,
  inspectHasDoc: els["inspect-json"].textContent.includes("big-grid-demo.CATPart"),
  metaByIndex,
  rafWhenHidden,
  rafWhenVisible,
  spacePrevented,
  rPrevented,
  afterSpacePause,
  afterR,
  afterResetBtn,
}}));
"""
    done = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    res = json.loads(done.stdout)

    assert res["inspectWrites"] == 1
    assert res["inspectHasDoc"] is True

    # Box (index 0)
    box_html = res["metaByIndex"][0]
    assert "20 × 100 × 60" in box_html
    assert "X 0..20" in box_html and "Y 0..100" in box_html and "Z 0..60" in box_html
    assert "<dt>Warnings</dt><dd>None</dd>" in box_html
    assert "Export summary JSON" in box_html
    assert '{\n  &quot;schema_version&quot;: 1,' in box_html
    assert '"-"' not in box_html

    # Slanted face (index 1) has readable warning text
    slanted_html = res["metaByIndex"][1]
    assert "20 × 102 × 60" in slanted_html
    assert "4 of 12 element-space vertices" in slanted_html

    # facet-soup (index 4) computes bounds from vertices and omits empty {} <pre>
    soup_html = res["metaByIndex"][4]
    assert "22.4 × 30 × 1.9" in soup_html
    assert "X -1.2..21.2" in soup_html and "Y 0..30" in soup_html and "Z -0.95..0.95" in soup_html
    assert "Not recorded" in soup_html
    assert "<pre>" not in soup_html
    assert '"-"' not in soup_html

    # IntersectionObserver pauses and resumes rAF
    assert res["rafWhenHidden"] == 0
    assert res["rafWhenVisible"] == 1

    # Space pauses, R and Reset view keep paused state
    assert res["spacePrevented"] == 1
    assert res["rPrevented"] == 1
    assert res["afterSpacePause"] == {"btnText": "Play rotation", "btnPressed": "true", "rafCount": 0}
    assert res["afterR"] == {"btnText": "Play rotation", "btnPressed": "true", "rafCount": 0}
    assert res["afterResetBtn"] == {"btnText": "Play rotation", "btnPressed": "true"}
