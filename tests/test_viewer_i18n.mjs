/* Unit tests for site/viewer/i18n.js attribute translation, MutationObserver,
   and Spanish rules. Zero npm dependencies. Run via: node --test tests/test_viewer_i18n.mjs
*/

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const I18N_PATH = path.resolve(__dirname, "../site/viewer/i18n.js");
const I18N_SOURCE = fs.readFileSync(I18N_PATH, "utf8");

function makeDom(lang = "es") {
  const observers = [];

  function notify(record) {
    for (const obs of observers) {
      if (!obs.active) continue;
      if (record.type === "attributes") {
        if (!obs.opts.attributes) continue;
        if (obs.opts.attributeFilter && !obs.opts.attributeFilter.includes(record.attributeName)) {
          continue;
        }
      } else if (record.type === "childList" && !obs.opts.childList) {
        continue;
      } else if (record.type === "characterData" && !obs.opts.characterData) {
        continue;
      }
      obs.cb([record]);
    }
  }

  function createTextNode(value) {
    const node = {
      nodeType: 3,
      _val: String(value),
      parentNode: null,
      nextSibling: null,
      get nodeValue() {
        return this._val;
      },
      set nodeValue(v) {
        this._val = String(v);
        notify({ type: "characterData", target: this });
      },
    };
    return node;
  }

  function createElement(tag, attrs = {}, children = []) {
    const attrMap = new Map();
    const childList = [];
    let setAttrCount = 0;

    const el = {
      nodeType: 1,
      tagName: tag.toUpperCase(),
      parentNode: null,
      nextSibling: null,
      get firstChild() {
        return childList[0] || null;
      },
      get childNodes() {
        return childList;
      },
      get setAttributeCalls() {
        return setAttrCount;
      },
      getAttribute(k) {
        return attrMap.has(k) ? attrMap.get(k) : null;
      },
      setAttribute(k, v) {
        setAttrCount += 1;
        attrMap.set(k, String(v));
        notify({ type: "attributes", target: el, attributeName: k });
      },
      appendChild(child) {
        if (childList.length > 0) {
          childList[childList.length - 1].nextSibling = child;
        }
        child.parentNode = el;
        child.nextSibling = null;
        childList.push(child);
        notify({ type: "childList", target: el, addedNodes: [child] });
        return child;
      },
    };

    for (const [k, v] of Object.entries(attrs)) {
      attrMap.set(k, String(v));
    }
    for (const ch of children) {
      const node = typeof ch === "string" ? createTextNode(ch) : ch;
      if (childList.length > 0) {
        childList[childList.length - 1].nextSibling = node;
      }
      node.parentNode = el;
      childList.push(node);
    }
    return el;
  }

  const root = createElement("div", { class: "viewer-grid" });

  class MockMutationObserver {
    constructor(cb) {
      this.cb = cb;
      this.active = false;
      this.opts = {};
      observers.push(this);
    }
    observe(_target, opts) {
      this.active = true;
      this.opts = opts || {};
    }
    disconnect() {
      this.active = false;
    }
  }

  const document = {
    documentElement: { lang },
    body: root,
    querySelector(sel) {
      return sel === ".viewer-grid" ? root : null;
    },
  };

  function runI18n() {
    vm.runInNewContext(I18N_SOURCE, {
      document,
      MutationObserver: MockMutationObserver,
    });
  }

  return { root, observers, createElement, createTextNode, runI18n };
}

test("i18n.js is a no-op when document language is English", () => {
  const { root, observers, createElement, runI18n } = makeDom("en");
  const btn = createElement("button", {
    "aria-label": "Toggle visibility for Arm_Placed.1",
    title: "Hide instance",
  });
  root.appendChild(btn);
  runI18n();

  assert.equal(observers.length, 0);
  assert.equal(btn.getAttribute("aria-label"), "Toggle visibility for Arm_Placed.1");
  assert.equal(btn.getAttribute("title"), "Hide instance");
});

test("i18n.js translates aria-label, title, and assembly badge/chip/inspector text on walk()", () => {
  const { root, createElement, runI18n } = makeDom("es");

  const visBtn = createElement("button", {
    "aria-label": "Toggle visibility for Arm_Placed.1",
    title: "Hide instance",
  });
  const isoBtn = createElement("button", {
    "aria-label": "Isolate Arm_Placed.1",
    title: "Isolate instance",
  });
  const select = createElement("select", {
    "aria-label": "Select root assembly product",
  });
  const spatialTable = createElement("table", {
    "aria-label": "Spatial coordinates table",
  });
  const identityTable = createElement("table", {
    "aria-label": "Identity coordinates table",
  });
  const placedBadge = createElement(
    "span",
    { title: "Instance placed at spatial 3D transform" },
    ["Placed"],
  );
  const identityBadge = createElement(
    "span",
    { title: "Default identity placement at origin" },
    ["Identity"],
  );
  const unresolvedBadge = createElement(
    "span",
    { title: "Part missing from catalog — not rendered in 3D scene (never omitted from tree)" },
    ["Unresolved Part"],
  );
  const undecodableBadge = createElement(
    "span",
    { title: "Transform unresolvable — anti-masking: never falls back to identity origin" },
    ["Undecodable Placement"],
  );
  const unresolvedChip = createElement(
    "div",
    { title: "Component parts missing from catalog (never omitted)" },
    [createElement("span", {}, ["Unresolved"])],
  );
  const undecodableChip = createElement(
    "div",
    { title: "Undecodable placements (anti-masking enforced)" },
    [createElement("span", {}, ["Undecodable"])],
  );
  const classificationKey = createElement("span", {}, ["Classification"]);
  const objectTagKey = createElement("span", {}, ["Object Tag"]);
  const breakdown = createElement("span", {}, [
    "(2 placed, 1 identity, 1 unresolved, 0 undecodable)",
  ]);
  const codeEl = createElement("code", { title: "Hide instance" }, ["Placed"]);
  const qualityBadge = createElement(
    "span",
    { title: "curve-entry-loops-exported-dup-pin" },
    ["Inferred welds (dup-pin) · 4 loops"],
  );
  const qualityNote = createElement("span", {}, [
    "the sanity gate passes on any non-empty manifold mesh — this export is not complete",
  ]);

  for (const el of [
    visBtn,
    isoBtn,
    select,
    spatialTable,
    identityTable,
    placedBadge,
    identityBadge,
    unresolvedBadge,
    undecodableBadge,
    unresolvedChip,
    undecodableChip,
    classificationKey,
    objectTagKey,
    breakdown,
    codeEl,
    qualityBadge,
    qualityNote,
  ]) {
    root.appendChild(el);
  }

  runI18n();

  assert.equal(visBtn.getAttribute("aria-label"), "Alternar visibilidad de Arm_Placed.1");
  assert.equal(visBtn.getAttribute("title"), "Ocultar instancia");
  assert.equal(isoBtn.getAttribute("aria-label"), "Aislar Arm_Placed.1");
  assert.equal(isoBtn.getAttribute("title"), "Aislar instancia");
  assert.equal(select.getAttribute("aria-label"), "Seleccionar producto raíz del ensamble");
  assert.equal(spatialTable.getAttribute("aria-label"), "Tabla de coordenadas espaciales");
  assert.equal(identityTable.getAttribute("aria-label"), "Tabla de coordenadas de identidad");

  assert.equal(placedBadge.firstChild.nodeValue, "Colocada");
  assert.equal(placedBadge.getAttribute("title"), "Instancia colocada con transformación espacial 3D");
  assert.equal(identityBadge.firstChild.nodeValue, "Identidad");
  assert.equal(identityBadge.getAttribute("title"), "Posición de identidad predeterminada en el origen");
  assert.equal(unresolvedBadge.firstChild.nodeValue, "Pieza sin resolver");
  assert.equal(
    unresolvedBadge.getAttribute("title"),
    "Pieza que falta en el catálogo — no se dibuja en la escena 3D (nunca se omite del árbol)",
  );
  assert.equal(undecodableBadge.firstChild.nodeValue, "Posición sin decodificar");
  assert.equal(
    undecodableBadge.getAttribute("title"),
    "Transformación sin resolver — antienmascaramiento: nunca vuelve al origen de identidad",
  );

  assert.equal(unresolvedChip.firstChild.firstChild.nodeValue, "Sin resolver");
  assert.equal(
    unresolvedChip.getAttribute("title"),
    "Piezas de componente que faltan en el catálogo (nunca se omiten)",
  );
  assert.equal(undecodableChip.firstChild.firstChild.nodeValue, "Sin decodificar");
  assert.equal(
    undecodableChip.getAttribute("title"),
    "Posiciones sin decodificar (nunca se inventan)",
  );

  assert.equal(classificationKey.firstChild.nodeValue, "Clasificación");
  assert.equal(objectTagKey.firstChild.nodeValue, "Etiqueta de objeto");
  assert.equal(
    breakdown.firstChild.nodeValue,
    "(2 colocadas, 1 identidad, 1 sin resolver, 0 sin decodificar)",
  );

  // Technical identifiers and <code> elements remain verbatim.
  assert.equal(codeEl.firstChild.nodeValue, "Placed");
  assert.equal(codeEl.getAttribute("title"), "Hide instance");
  assert.equal(qualityBadge.getAttribute("title"), "curve-entry-loops-exported-dup-pin");
  assert.equal(qualityBadge.firstChild.nodeValue, "Uniones deducidas (dup-pin) · 4 lazos");
  assert.equal(
    qualityNote.firstChild.nodeValue,
    "la revisión aprueba cualquier malla manifold no vacía: esta exportación no está completa",
  );
});

test("MutationObserver re-translates dynamic title updates without feedback loops", () => {
  const { root, observers, createElement, runI18n } = makeDom("es");
  runI18n();

  assert.equal(observers.length, 1);
  assert.equal(observers[0].opts.attributes, true);
  assert.deepEqual(Array.from(observers[0].opts.attributeFilter), ["aria-label", "title"]);

  const visBtn = createElement("button", {
    "aria-label": "Toggle visibility for Bolt.1",
    title: "Hide instance",
  });
  root.appendChild(visBtn);

  assert.equal(visBtn.getAttribute("aria-label"), "Alternar visibilidad de Bolt.1");
  assert.equal(visBtn.getAttribute("title"), "Ocultar instancia");
  const callsAfterInsert = visBtn.setAttributeCalls;
  assert.equal(callsAfterInsert, 2, "Should write aria-label and title once on insert");

  // Simulate dynamic toggle in assembly_ui.js
  visBtn.setAttribute("title", "Show instance");
  assert.equal(visBtn.getAttribute("title"), "Mostrar instancia");
  assert.equal(
    visBtn.setAttributeCalls,
    callsAfterInsert + 2,
    "Caller write + single i18n rewrite with zero feedback loop",
  );

  // Simulate isolate toggle
  visBtn.setAttribute("title", "Restore all instances");
  assert.equal(visBtn.getAttribute("title"), "Mostrar todas las instancias");
  assert.equal(visBtn.setAttributeCalls, callsAfterInsert + 4);
});
