"""Accessibility regression tests for the shared status announcer and ARIA toggles.

Covers WCAG 2.2 SC 4.1.2 (Name, Role, Value) and SC 4.1.3 (Status Messages)
across all 12 site pages, ``site/common.js``, ``site/viewer/i18n.js``, and both
viewer HTML pages without requiring a browser in CI.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE = REPO_ROOT / "site"
COMMON_JS = SITE / "common.js"
I18N_JS = SITE / "viewer" / "i18n.js"
CHROME_SCRIPT = REPO_ROOT / "scripts" / "site_chrome.py"


def _chrome_module():
    spec = importlib.util.spec_from_file_location("site_chrome", CHROME_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_all_12_pages_expose_explicit_theme_toggle_label() -> None:
    chrome = _chrome_module()
    assert len(chrome.PAGES) == 12
    for path, (lang, _, _, _) in chrome.PAGES.items():
        html = (SITE / path).read_text(encoding="utf-8")
        m = re.search(r'<button class="theme"[^>]*>', html)
        assert m is not None, f"missing theme button in {path}"
        tag = m.group(0)
        want = "Tema claro" if lang == "es" else "Light theme"
        assert f'aria-label="{want}"' in tag, f"{path}: {tag}"
        assert 'type="button"' in tag, f"{path}: {tag}"


def test_viewer_hidden_status_banners_do_not_act_as_hidden_live_regions() -> None:
    for rel in ("viewer/viewer.html", "es/viewer.html"):
        html = (SITE / rel).read_text(encoding="utf-8")
        for elem_id in ("quality-badge", "measure-readout", "share-msg", "feature-detail"):
            m = re.search(rf'<[a-z]+\b[^>]*\bid="{elem_id}"[^>]*>', html)
            assert m is not None, f"{rel}: missing #{elem_id}"
            tag = m.group(0)
            assert "hidden" in tag, f"{rel}: #{elem_id} should keep hidden attribute"
            assert 'role="status"' not in tag, f"{rel}: #{elem_id} must not be a hidden live region"
            assert "aria-live=" not in tag, f"{rel}: #{elem_id} must not be a hidden live region"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("lang", ["en", "es"])
def test_common_js_announcer_copy_and_theme_toggle(lang: str) -> None:
    common_src = COMMON_JS.read_text(encoding="utf-8")
    harness = f"""
const docListeners = {{}};
const themeListeners = {{}};
const bodyChildren = [];
const textHistory = [];

function makeNode(tag) {{
  const attrs = new Map();
  let _text = "";
  return {{
    tagName: tag.toUpperCase(),
    id: "",
    className: "",
    hidden: false,
    isConnected: false,
    get textContent() {{ return _text; }},
    set textContent(v) {{
      _text = String(v);
      if (this.id === "cardis-announcer") textHistory.push(_text);
    }},
    getAttribute(k) {{ return attrs.has(k) ? attrs.get(k) : null; }},
    setAttribute(k, v) {{ attrs.set(k, String(v)); }},
    addEventListener(type, fn) {{
      if (this === themeBtn) themeListeners[type] = fn;
    }},
  }};
}}

const themeBtn = makeNode("button");
themeBtn.hidden = true;
const docAttrs = new Map([["data-theme", "dark"]]);

global.window = {{
  matchMedia: () => ({{ matches: false }}),
}};
global.CustomEvent = function (name) {{ this.type = name; }};
global.localStorage = {{
  getItem: () => null,
  setItem() {{}},
}};
global.location = {{ pathname: "/cardis/" }};
Object.defineProperty(global, "navigator", {{
  configurable: true,
  value: {{
    languages: ["en-US"],
    clipboard: {{
      writeText: () => Promise.resolve(),
    }},
  }},
}});
global.document = {{
  documentElement: {{
    lang: "{lang}",
    getAttribute: (k) => docAttrs.get(k) || null,
    setAttribute: (k, v) => docAttrs.set(k, String(v)),
  }},
  body: {{
    appendChild(n) {{
      n.isConnected = true;
      bodyChildren.push(n);
      return n;
    }},
  }},
  createElement: (tag) => makeNode(tag),
  getElementById: (id) => bodyChildren.find((n) => n.id === id) || null,
  querySelector: (sel) => (sel === "nav.top .theme" ? themeBtn : null),
  addEventListener(type, fn) {{ docListeners[type] = fn; }},
  dispatchEvent() {{}},
  currentScript: null,
}};

{common_src}

const announcer = document.getElementById("cardis-announcer");
const initial = {{
  exists: Boolean(announcer),
  className: announcer && announcer.className,
  role: announcer && announcer.getAttribute("role"),
  ariaLive: announcer && announcer.getAttribute("aria-live"),
  ariaAtomic: announcer && announcer.getAttribute("aria-atomic"),
  themePressed: themeBtn.getAttribute("aria-pressed"),
  historyLen: textHistory.length,
}};

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {{
  // 1. Theme toggle to light
  themeListeners.click();
  await wait(50);
  const afterTheme1 = {{
    pressed: themeBtn.getAttribute("aria-pressed"),
    text: announcer.textContent,
  }};

  // 2. Theme toggle back to dark
  themeListeners.click();
  await wait(50);
  const afterTheme2 = {{
    pressed: themeBtn.getAttribute("aria-pressed"),
    text: announcer.textContent,
  }};

  // 3. Copy button click (success) twice to verify repeated identical announcement
  const copyBtn = {{
    textContent: "Copy",
    closest: (sel) => (sel === ".copy" ? copyBtn : null),
    parentNode: {{
      querySelector: () => ({{
        querySelectorAll: () => [{{ textContent: "pip install cardis" }}],
        textContent: "pip install cardis",
      }}),
    }},
  }};
  docListeners.click({{ target: copyBtn }});
  await wait(50);
  const afterCopy1 = {{ btn: copyBtn.textContent, text: announcer.textContent, history: [...textHistory] }};

  docListeners.click({{ target: copyBtn }});
  await wait(50);
  const afterCopy2 = {{ btn: copyBtn.textContent, text: announcer.textContent, history: [...textHistory] }};

  process.stdout.write(JSON.stringify({{ initial, afterTheme1, afterTheme2, afterCopy1, afterCopy2 }}));
}})();
"""
    done = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    res = json.loads(done.stdout)

    assert res["initial"]["exists"] is True
    assert res["initial"]["className"] == "sr"
    assert res["initial"]["role"] == "status"
    assert res["initial"]["ariaLive"] == "polite"
    assert res["initial"]["ariaAtomic"] == "true"
    assert res["initial"]["themePressed"] == "false"
    assert res["initial"]["historyLen"] == 0

    if lang == "es":
        assert res["afterTheme1"] == {"pressed": "true", "text": "Tema claro activado"}
        assert res["afterTheme2"] == {"pressed": "false", "text": "Tema oscuro activado"}
        assert res["afterCopy1"]["btn"] == "Copiado"
        assert res["afterCopy1"]["text"] == "Copiado"
        assert res["afterCopy2"]["text"] == "Copiado"
        assert res["afterCopy2"]["history"][-2:] == ["", "Copiado"]
    else:
        assert res["afterTheme1"] == {"pressed": "true", "text": "Light theme active"}
        assert res["afterTheme2"] == {"pressed": "false", "text": "Dark theme active"}
        assert res["afterCopy1"]["btn"] == "Copied"
        assert res["afterCopy1"]["text"] == "Copied"
        assert res["afterCopy2"]["text"] == "Copied"
        assert res["afterCopy2"]["history"][-2:] == ["", "Copied"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize("lang", ["en", "es"])
def test_viewer_i18n_exposes_cardis_translate(lang: str) -> None:
    i18n_src = I18N_JS.read_text(encoding="utf-8")
    harness = f"""
global.window = {{}};
global.MutationObserver = function () {{
  this.observe = () => {{}};
}};
global.document = {{
  documentElement: {{ lang: "{lang}" }},
  body: {{ nodeType: 1, tagName: "BODY", firstChild: null }},
  querySelector: () => null,
}};
{i18n_src}
const samples = [
  "Partial mesh · 3 skipped",
  "Mesh is viewable, but some surfaces were skipped or estimated.",
  "Pad: 2 feature record(s) in this part (name list only, not 3D geometry).",
  "Pad deselected.",
  "first offset",
  "Measure: tap a first point on the model",
  "Link copied. It opens this part with this angle and cut.",
];
process.stdout.write(JSON.stringify(samples.map((s) => window.cardisTranslate(s))));
"""
    done = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    if lang == "en":
        assert out[0] == "Partial mesh · 3 skipped"
        assert out[1] == "Mesh is viewable, but some surfaces were skipped or estimated."
        assert out[2] == "Pad: 2 feature record(s) in this part (name list only, not 3D geometry)."
        assert out[3] == "Pad deselected."
        assert out[4] == "first offset"
    else:
        assert out[0] == "Malla parcial · 3 omitidos"
        assert out[1] == "La malla se puede ver, pero algunas superficies se omitieron o se estimaron."
        assert out[2] == "Pad: 2 registro(s) de operación en esta pieza (solo lista de nombres, no geometría 3D)."
        assert out[3] == "Pad deseleccionado."
        assert out[4] == "primer desplazamiento"
        assert out[5] == "Medir: toca un primer punto del modelo"
        assert out[6] == "Enlace copiado. Abre esta pieza con este ángulo y este corte."
