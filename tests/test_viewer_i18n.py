"""Regression tests for Spanish localization and WCAG 3.1.2 / 4.1.2 markup.

Verifies:
- `site/es/index.html` marks the English acronym expansion with `lang="en"`.
- `site/es/results.html` wraps `No CNEXTINFOS marker` in `<span lang="en">`,
  marks `#doc-body` and `#toc` with `lang="en"`, and keeps Spanish loading/error
  states in `lang="es"` via `site/results.js`.
- `site/viewer/viewer.css` has no hardcoded English `::before` content on
  `.drop.compact` and toggles `.drop-compact-label` instead.
- `site/viewer/viewer.html` and `site/es/viewer.html` carry English and Spanish
  `.drop-compact-label` elements respectively.
- `site/viewer/i18n.js` translates text nodes and `aria-label` / `title`
  attributes on initial walk and on `MutationObserver` attribute and child-list
  mutations without redundant writes.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE = REPO_ROOT / "site"


def test_es_index_marks_english_acronym() -> None:
    html = (SITE / "es" / "index.html").read_text(encoding="utf-8")
    assert '<p class="kicker" lang="en"><b>C</b>AD <b>A</b>nd <b>R</b>elative <b>D</b>imensions <b>I</b>n <b>S</b>olids</p>' in html


def test_es_results_marks_english_phrase_and_dynamic_report() -> None:
    html = (SITE / "es" / "results.html").read_text(encoding="utf-8")
    results_js = (SITE / "results.js").read_text(encoding="utf-8")
    assert '<span lang="en">No CNEXTINFOS marker</span>' in html
    assert '<div id="toc" lang="en"></div>' in html
    assert '<div id="doc-body" lang="en"><p class="status" lang="es">' in html
    assert '<script src="../results.js"></script>' in html
    assert '<div class="doc-error" role="alert" lang="es">' in results_js


def test_compact_drop_zone_uses_localized_dom_labels_not_css_content() -> None:
    css = (SITE / "viewer" / "viewer.css").read_text(encoding="utf-8")
    en_html = (SITE / "viewer" / "viewer.html").read_text(encoding="utf-8")
    es_html = (SITE / "es" / "viewer.html").read_text(encoding="utf-8")

    assert ".drop.compact .drop-inner::before" not in css
    assert "Load another .CATPart" not in css
    assert ".drop.compact .drop-compact-label" in css
    assert '<span class="drop-compact-label">Load another .CATPart, .CATProduct, or .zip — click or drop here.</span>' in en_html
    assert '<span class="drop-compact-label">Cargar otro .CATPart, .CATProduct o .zip — haz clic o suelta aquí.</span>' in es_html


def test_viewer_i18n_translates_attributes_and_dynamic_mutations() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js runtime not found on PATH")

    script = r"""
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");

class FakeNode {
  constructor(nodeType, tagName = null) {
    this.nodeType = nodeType;
    this.tagName = tagName;
    this.attrs = new Map();
    this.children = [];
    this.setAttributeCalls = 0;
    this.nodeValue = "";
  }
  get firstChild() { return this.children[0] || null; }
  appendChild(child) {
    if (this.children.length) this.children[this.children.length - 1].nextSibling = child;
    child.nextSibling = null;
    this.children.push(child);
    return child;
  }
  getAttribute(name) { return this.attrs.has(name) ? this.attrs.get(name) : null; }
  setAttribute(name, val) {
    this.setAttributeCalls += 1;
    this.attrs.set(name, String(val));
  }
}

const el = (tag, attrs = {}, text = null) => {
  const n = new FakeNode(1, tag.toUpperCase());
  for (const [k, v] of Object.entries(attrs)) n.attrs.set(k, v);
  if (text !== null) {
    const t = new FakeNode(3);
    t.nodeValue = text;
    n.appendChild(t);
  }
  return n;
};

const root = el("div");
const visBtn = el("button", { "aria-label": "Toggle visibility for Bracket.1", title: "Hide instance" });
const isoBtn = el("button", { "aria-label": "Isolate Bracket.1", title: "Isolate instance" });
const select = el("select", { "aria-label": "Select root assembly product" });
const spatialTable = el("table", { "aria-label": "Spatial coordinates table" });
const identityTable = el("table", { "aria-label": "Identity coordinates table" });
const chip = el("div", { title: "Part files missing from the loaded files" }, "Unresolved");
const badge = el("span", { title: "Position could not be read — hidden instead of placed at the origin" }, "Placement unavailable");
const qBadge = el("span", { title: "curve-entry-loops-exported-dup-pin" }, "Estimated seams · 3 loops");
const qNote = el("span", {}, "Mesh is viewable, but some surfaces were skipped or estimated.");

for (const c of [visBtn, isoBtn, select, spatialTable, identityTable, chip, badge, qBadge, qNote]) {
  root.appendChild(c);
}

let observerCb = null;
let observeOpts = null;
class FakeMutationObserver {
  constructor(cb) { observerCb = cb; }
  observe(target, opts) { observeOpts = opts; }
}

const code = fs.readFileSync("site/viewer/i18n.js", "utf8");
vm.runInNewContext(code, {
  document: {
    documentElement: { lang: "es" },
    querySelector: (sel) => (sel === ".viewer-grid" ? root : null),
    body: root,
  },
  MutationObserver: FakeMutationObserver,
});

assert.equal(observeOpts.attributes, true);
assert.deepEqual(Array.from(observeOpts.attributeFilter), ["aria-label", "title"]);

assert.equal(visBtn.getAttribute("aria-label"), "Alternar visibilidad de Bracket.1");
assert.equal(visBtn.getAttribute("title"), "Ocultar instancia");
assert.equal(isoBtn.getAttribute("aria-label"), "Aislar Bracket.1");
assert.equal(isoBtn.getAttribute("title"), "Aislar instancia");
assert.equal(select.getAttribute("aria-label"), "Seleccionar producto raíz del ensamble");
assert.equal(spatialTable.getAttribute("aria-label"), "Tabla de coordenadas espaciales");
assert.equal(identityTable.getAttribute("aria-label"), "Tabla de coordenadas de identidad");
assert.equal(chip.getAttribute("title"), "Archivos de pieza que faltan entre los archivos cargados");
assert.equal(chip.firstChild.nodeValue, "Sin resolver");
assert.equal(badge.firstChild.nodeValue, "Posición no disponible");
assert.equal(
  badge.getAttribute("title"),
  "No se pudo leer la posición — se oculta en lugar de colocarse en el origen",
);
assert.equal(qBadge.getAttribute("title"), "curve-entry-loops-exported-dup-pin");
assert.equal(qBadge.firstChild.nodeValue, "Uniones estimadas · 3 lazos");
assert.equal(
  qNote.firstChild.nodeValue,
  "La malla se puede ver, pero algunas superficies se omitieron o se estimaron.",
);

// Attribute mutation loop-avoidance check
const callsBefore = visBtn.setAttributeCalls;
observerCb([{ type: "attributes", target: visBtn, attributeName: "title" }]);
assert.equal(visBtn.setAttributeCalls, callsBefore, "must skip setAttribute when already translated");

// Attribute toggle mutation check
visBtn.attrs.set("title", "Show instance");
isoBtn.attrs.set("title", "Restore all instances");
observerCb([
  { type: "attributes", target: visBtn, attributeName: "title" },
  { type: "attributes", target: isoBtn, attributeName: "title" },
]);
assert.equal(visBtn.getAttribute("title"), "Mostrar instancia");
assert.equal(isoBtn.getAttribute("title"), "Mostrar todas las instancias");

console.log(JSON.stringify({ ok: true }));
"""
    proc = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    assert proc.returncode == 0, f"Node i18n test failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
    assert json.loads(proc.stdout)["ok"] is True


def test_shared_i18n_helper_prefetched_and_used_without_adhoc_lang_checks() -> None:
    common_js = (SITE / "common.js").read_text(encoding="utf-8")
    viewer_js = (SITE / "viewer" / "viewer.js").read_text(encoding="utf-8")
    assembly_ui_js = (SITE / "viewer" / "assembly_ui.js").read_text(encoding="utf-8")
    helper_js = (SITE / "viewer" / "i18n_helper.js").read_text(encoding="utf-8")

    assert '"i18n_helper.js"' in common_js
    assert 'from "./i18n_helper.js"' in viewer_js
    assert 'from "./i18n_helper.js"' in assembly_ui_js
    assert 'document.documentElement.lang === "es"' not in viewer_js
    assert "export function t(" in helper_js
    assert "export function isSpanish(" in helper_js
    assert "setEnglishLang(els.errorDetail" in viewer_js
    assert "enLangAttr()" in viewer_js
