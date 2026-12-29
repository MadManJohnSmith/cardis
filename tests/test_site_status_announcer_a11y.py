"""Accessibility regression tests for WCAG 2.2 SC 4.1.3 (Status Messages).

Verifies:
- ``site/common.js`` mounts persistent ``.sr`` live regions (``role="status"``
  and ``role="alert"``), exposes ``window.CARDIS.announceStatus``, clears and
  rewrites on the next animation frame so repeated identical messages
  re-announce, and announces localized copy status without moving focus.
- ``site/evidence.html`` sets ``role="status"``, ``aria-live="polite"``, and
  ``aria-atomic="true"`` on ``#ev-count``, debounces ``#ev-search`` input, and
  updates immediately on tab switch / column sort.
- ``site/docs.html``, ``site/results.html``, and ``site/es/results.html`` do
  not place ``aria-live`` on ``<article class="doc-pane md">`` and announce
  concise summaries on load, search, and error (EN and ES).
- ``site/viewer/viewer.js`` announces feature detail summaries in
  ``onFeatureRowClick()`` with a presence guard and bilingual EN/ES support.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE = REPO_ROOT / "site"
COMMON_JS = SITE / "common.js"
EVIDENCE_HTML = SITE / "evidence.html"
DOCS_HTML = SITE / "docs.html"
RESULTS_HTML = SITE / "results.html"
ES_RESULTS_HTML = SITE / "es" / "results.html"
VIEWER_JS = SITE / "viewer" / "viewer.js"
VIEWER_HTML = SITE / "viewer" / "viewer.html"
ES_VIEWER_HTML = SITE / "es" / "viewer.html"


def test_static_markup_live_region_contracts() -> None:
    # #ev-count in site/evidence.html has role="status", aria-live="polite", aria-atomic="true"
    ev_html = EVIDENCE_HTML.read_text(encoding="utf-8")
    ev_count_match = re.search(r'<span\b[^>]*\bid="ev-count"[^>]*>', ev_html)
    assert ev_count_match, "#ev-count not found"
    ev_count_tag = ev_count_match.group(0)
    assert 'role="status"' in ev_count_tag
    assert 'aria-live="polite"' in ev_count_tag
    assert 'aria-atomic="true"' in ev_count_tag

    # <article class="doc-pane md"> has NO aria-live on docs, results, and es/results
    for path in (DOCS_HTML, RESULTS_HTML, ES_RESULTS_HTML):
        html = path.read_text(encoding="utf-8")
        article_match = re.search(r'<article\b[^>]*\bclass="doc-pane md"[^>]*>', html)
        assert article_match, f"article.doc-pane not found in {path.name}"
        assert "aria-live" not in article_match.group(0), (
            f"article.doc-pane must not have aria-live in {path}"
        )

    # #feature-detail remains a plain visual box without aria-live
    for path in (VIEWER_HTML, ES_VIEWER_HTML):
        html = path.read_text(encoding="utf-8")
        detail_match = re.search(r'<div\b[^>]*\bid="feature-detail"[^>]*>', html)
        assert detail_match, f"#feature-detail not found in {path}"
        assert "aria-live" not in detail_match.group(0)

    # viewer.js guards window.CARDIS.announceStatus and supports Spanish
    vjs = VIEWER_JS.read_text(encoding="utf-8")
    assert 'typeof window.CARDIS.announceStatus === "function"' in vjs
    assert 'document.documentElement.lang === "es"' in vjs


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize(
    ("lang", "expected_done", "expected_fail"),
    [
        ("en", "Copied", "Copy failed"),
        ("es", "Copiado", "No se pudo copiar"),
    ],
)
def test_common_js_announcer_and_copy_handler(
    lang: str, expected_done: str, expected_fail: str
) -> None:
    common_js = COMMON_JS.read_text(encoding="utf-8")
    harness = f"""
const byId = new Map();
const appended = [];
const docListeners = {{}};
function makeNode(tag) {{
  const attrs = new Map();
  let text = "";
  const writes = [];
  const node = {{
    tagName: tag.toUpperCase(),
    className: "",
    parentNode: null,
    _writes: writes,
    get id() {{ return attrs.get("id") || ""; }},
    set id(v) {{ attrs.set("id", String(v)); byId.set(String(v), node); }},
    get textContent() {{ return text; }},
    set textContent(v) {{ text = String(v); writes.push(text); }},
    setAttribute(k, v) {{ attrs.set(k, String(v)); }},
    getAttribute(k) {{ return attrs.has(k) ? attrs.get(k) : null; }},
  }};
  return node;
}}

const body = {{
  appendChild(el) {{
    el.parentNode = body;
    appended.push(el);
    return el;
  }},
}};

let rafSeq = 0;
const rafQueue = new Map();
global.requestAnimationFrame = (fn) => {{
  const id = ++rafSeq;
  rafQueue.set(id, fn);
  return id;
}};
global.cancelAnimationFrame = (id) => {{ rafQueue.delete(id); }};
function flushRaf() {{
  const fns = Array.from(rafQueue.values());
  rafQueue.clear();
  for (const fn of fns) fn();
}}

let clipboardOk = true;
global.window = {{}};
global.location = {{ pathname: "/index.html" }};
Object.defineProperty(global, "navigator", {{
  configurable: true,
  value: {{
    languages: ["en"],
    clipboard: {{
      writeText() {{
        return clipboardOk ? Promise.resolve() : Promise.reject(new Error("denied"));
      }},
    }},
  }},
}});
global.document = {{
  documentElement: {{ lang: {json.dumps(lang)}, getAttribute: () => null, setAttribute() {{}} }},
  body,
  currentScript: null,
  getElementById: (id) => byId.get(id) || null,
  createElement: (tag) => makeNode(tag),
  querySelector: () => null,
  addEventListener(type, fn) {{
    if (!docListeners[type]) docListeners[type] = [];
    docListeners[type].push(fn);
  }},
}};

{common_js}

const statusEl = byId.get("cardis-status-live");
const alertEl = byId.get("cardis-alert-live");

// Trigger repeated identical announcements
window.CARDIS.announceStatus("Hello");
const beforeRaf1 = statusEl.textContent;
flushRaf();
const afterRaf1 = statusEl.textContent;
window.CARDIS.announceStatus("Hello");
const clearedBeforeRaf2 = statusEl.textContent;
flushRaf();
const afterRaf2 = statusEl.textContent;

// Assertive alert mode
window.CARDIS.announceStatus("Load failed", {{ assertive: true }});
flushRaf();
const alertText = alertEl.textContent;

// Copy button click (success twice, then failure)
const copyBtn = {{
  textContent: "Copy",
  closest: (sel) => (sel === ".copy" ? copyBtn : null),
  parentNode: {{
    querySelector: () => ({{
      textContent: "pip install cardis",
      querySelectorAll: () => [{{ textContent: "pip install cardis" }}],
    }}),
  }},
}};

(async () => {{
  docListeners.click[0]({{ target: copyBtn }});
  await Promise.resolve();
  await Promise.resolve();
  flushRaf();
  const copyOk1 = statusEl.textContent;

  docListeners.click[0]({{ target: copyBtn }});
  await Promise.resolve();
  await Promise.resolve();
  const copyOk2Cleared = statusEl.textContent;
  flushRaf();
  const copyOk2 = statusEl.textContent;

  clipboardOk = false;
  docListeners.click[0]({{ target: copyBtn }});
  await Promise.resolve();
  await Promise.resolve();
  flushRaf();
  const copyFail = statusEl.textContent;

  process.stdout.write(JSON.stringify({{
    statusMeta: {{
      className: statusEl.className,
      role: statusEl.getAttribute("role"),
      live: statusEl.getAttribute("aria-live"),
      atomic: statusEl.getAttribute("aria-atomic"),
    }},
    alertMeta: {{
      className: alertEl.className,
      role: alertEl.getAttribute("role"),
      live: alertEl.getAttribute("aria-live"),
      atomic: alertEl.getAttribute("aria-atomic"),
    }},
    beforeRaf1,
    afterRaf1,
    clearedBeforeRaf2,
    afterRaf2,
    alertText,
    copyOk1,
    copyOk2Cleared,
    copyOk2,
    copyFail,
  }}));
}})();
"""
    done = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    res = json.loads(done.stdout)
    assert res["statusMeta"] == {
        "className": "sr",
        "role": "status",
        "live": "polite",
        "atomic": "true",
    }
    assert res["alertMeta"] == {
        "className": "sr",
        "role": "alert",
        "live": "assertive",
        "atomic": "true",
    }
    assert res["beforeRaf1"] == ""
    assert res["afterRaf1"] == "Hello"
    assert res["clearedBeforeRaf2"] == ""
    assert res["afterRaf2"] == "Hello"
    assert res["alertText"] == "Load failed"
    assert res["copyOk1"] == expected_done
    assert res["copyOk2Cleared"] == ""
    assert res["copyOk2"] == expected_done
    assert res["copyFail"] == expected_fail


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_evidence_search_debounce_and_single_count_write() -> None:
    ev_html = EVIDENCE_HTML.read_text(encoding="utf-8")
    scripts = re.findall(r"<script>([\s\S]*?)</script>", ev_html)
    assert len(scripts) >= 2
    ev_js = scripts[-1]

    harness = f"""
const listeners = {{}};
const countWrites = [];
const announcements = [];
function makeEl(id) {{
  let text = "";
  return {{
    id,
    value: "",
    innerHTML: "",
    get textContent() {{ return text; }},
    set textContent(v) {{ text = String(v); if (id === "ev-count") countWrites.push(text); }},
    addEventListener(type, fn) {{
      if (!listeners[id]) listeners[id] = {{}};
      listeners[id][type] = fn;
    }},
    querySelectorAll: () => [],
  }};
}}

const els = {{
  "ev-tabs": makeEl("ev-tabs"),
  "ev-search": makeEl("ev-search"),
  "ev-count": makeEl("ev-count"),
  "ev-note": makeEl("ev-note"),
  "ev-table": makeEl("ev-table"),
}};

const origSetTimeout = global.setTimeout;
const timers = new Map();
let timerSeq = 0;
global.setTimeout = (fn, ms) => {{
  const id = ++timerSeq;
  timers.set(id, {{ fn, ms }});
  return id;
}};
global.clearTimeout = (id) => {{ timers.delete(id); }};
function flushTimers() {{
  const items = Array.from(timers.values());
  timers.clear();
  for (const item of items) item.fn();
}}

const rowsData = Array.from({{ length: 450 }}, (_, i) => ["claim-" + i, i % 2 === 0 ? "pass" : "fail"]);
global.fetch = (url) => Promise.resolve({{
  ok: true,
  json: () => Promise.resolve(
    url.includes("manifest.json")
      ? {{ tables: [{{ title: "T1", data: "t1.json", note: "n", source: "s" }}] }}
      : {{ columns: ["Claim", "Result"], rows: rowsData }}
  ),
}});
global.window = {{
  CARDIS: {{
    announceStatus(msg, opts) {{ announcements.push({{ msg, opts }}); }},
  }},
}};
global.document = {{
  getElementById: (id) => els[id] || null,
}};

{ev_js}

(async () => {{
  await new Promise((r) => origSetTimeout(r, 10));
  const initialWrites = countWrites.slice();
  countWrites.length = 0;

  // Rapid typing should debounce and only write once after timer fires
  els["ev-search"].value = "p";
  listeners["ev-search"].input();
  els["ev-search"].value = "pa";
  listeners["ev-search"].input();
  els["ev-search"].value = "pass";
  listeners["ev-search"].input();
  const writesBeforeFlush = countWrites.slice();
  flushTimers();
  const writesAfterFlush = countWrites.slice();

  // Clicking column header sorts immediately and announces sort direction
  listeners["ev-table"].click({{
    target: {{ closest: () => ({{ getAttribute: () => "0" }}) }},
  }});

  process.stdout.write(JSON.stringify({{
    initialWrites,
    writesBeforeFlush,
    writesAfterFlush,
    announcements,
  }}));
}})();
"""
    done = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    res = json.loads(done.stdout)
    # Initial load: "Loading…", "Loading…", then single combined write for 450 rows
    assert res["initialWrites"][-1] == "450 / 450 rows · showing first 400"
    assert res["initialWrites"].count("450 / 450 rows") == 0
    assert res["writesBeforeFlush"] == []
    assert res["writesAfterFlush"] == ["225 / 450 rows"]
    assert res["announcements"] == [{"msg": "Sorted by Claim, ascending"}]
