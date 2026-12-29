/* Unit tests for site/viewer/i18n.js (attribute translation, MutationObserver,
   and Spanish rules) and site/viewer/i18n_dict.js (keyed dictionary, translateDom,
   and Spanish rendering in assembly_ui.js).
   Zero npm dependencies. Run via: node --test tests/test_viewer_i18n.mjs
*/

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";
import { DICTIONARY, getLang, t, translateDom } from "../site/viewer/i18n_dict.js";
import {
  createInspectorElement,
  createMinimalDocument,
  createRootRowElement,
  createSummaryBarElement,
  createTreeNodeElement,
} from "../site/viewer/assembly_ui.js";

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

test("en and es dictionaries have identical key sets", () => {
  const enKeys = Object.keys(DICTIONARY.en).sort();
  const esKeys = Object.keys(DICTIONARY.es).sort();
  assert.deepEqual(esKeys, enKeys);
  for (const key of enKeys) {
    assert.ok(DICTIONARY.es[key].length > 0, `empty es value for ${key}`);
  }
});

test("t() interpolates parameters in both en and es", () => {
  assert.equal(t("bodies.component", { index: 2 }, "en"), "Component 2");
  assert.equal(t("bodies.component", { index: 2 }, "es"), "Componente 2");
  assert.equal(t("word.loop_other", { count: 0 }, "es"), "0 lazos");
  assert.equal(
    t("assembly.breakdown", { placed: 3, identity: 1, unresolved: 2, undecodable: 0 }, "es"),
    "(3 colocadas, 1 identidad, 2 sin resolver, 0 sin decodificar)",
  );
});

test("translateDom translates text, html, title, aria-label, and placeholder", () => {
  const doc = createMinimalDocument();
  doc.documentElement = { lang: "es" };
  assert.equal(getLang(doc), "es");

  const label = doc.createElement("p");
  label.setAttribute("data-i18n-html", "drop.compact");
  doc.body.appendChild(label);

  const input = doc.createElement("input");
  input.setAttribute("data-i18n-placeholder", "assembly.search.placeholder");
  input.setAttribute("data-i18n-aria-label", "assembly.search.placeholder");
  input.setAttribute("data-i18n-title", "assembly.node.hide");
  doc.body.appendChild(input);

  const span = doc.createElement("span");
  span.setAttribute("data-i18n", "bodies.show_all");
  doc.body.appendChild(span);

  translateDom(doc.body, "es");

  assert.match(label.innerHTML, /\.CATPart.*\.CATProduct.*\.zip/);
  assert.match(label.innerHTML, /Cargar otro/);
  assert.equal(input.getAttribute("placeholder"), "Buscar una pieza por nombre");
  assert.equal(input.getAttribute("aria-label"), "Buscar una pieza por nombre");
  assert.equal(input.getAttribute("title"), "Ocultar instancia");
  assert.equal(span.textContent, "Mostrar todos");
});

test("assembly_ui renders Spanish badges, tooltips, summary chips, breakdown, and inspector", () => {
  const doc = createMinimalDocument();
  doc.documentElement = { lang: "es" };

  const bar = createSummaryBarElement({ total: 4, placed: 1, identity: 1, unresolved: 1, undecodable: 1 }, doc);
  assert.match(bar.textContent, /Total.*Colocadas.*Identidad.*Sin resolver.*Sin decodificar/);
  assert.equal(bar.children[1].title, "Piezas colocadas con posición 3D");

  const root = createRootRowElement({ name: "Sub.CATProduct" }, { total: 4, placed: 1, identity: 1, unresolved: 1, undecodable: 1 }, doc);
  assert.match(root.textContent, /4 instancias/);
  assert.match(root.textContent, /\(1 colocadas, 1 identidad, 1 sin resolver, 1 sin decodificar\)/);

  const node = createTreeNodeElement({ instance_name: "Part.1", part_number: "P1", placement_status: "placed" }, { visible: true }, doc);
  const visBtn = node.querySelector(".inst-vis-toggle");
  const isoBtn = node.querySelector(".inst-isolate-btn");
  const badge = node.querySelector(".status-badge");
  assert.equal(visBtn.title, "Ocultar instancia");
  assert.equal(visBtn.getAttribute("aria-label"), "Alternar visibilidad de Part.1");
  assert.equal(isoBtn.title, "Aislar instancia");
  assert.equal(isoBtn.getAttribute("aria-label"), "Aislar Part.1");
  assert.equal(badge.querySelector(".badge-label").textContent, "Colocada");
  assert.equal(badge.title, "Colocada en su posición 3D en el ensamble");

  const insp = createInspectorElement({ instance_name: "Bad.1", part_number: "P2", placement_status: "undecodable", pairing_rule: "triple" }, {}, doc);
  assert.match(insp.textContent, /Número de pieza/);
  assert.match(insp.textContent, /Regla de unión/);
  assert.match(insp.textContent, /Posición y orientación/);
  assert.match(insp.textContent, /Posición no disponible/);
  assert.match(insp.textContent, /No se pudo leer la posición de esta pieza/);
});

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
  const quatTable = createElement("table", {
    "aria-label": "Quaternion orientation table",
  });
  const placedBadge = createElement(
    "span",
    { title: "Placed at its 3D position in the assembly" },
    ["Placed"],
  );
  const identityBadge = createElement(
    "span",
    { title: "Placed at the assembly origin (0, 0, 0)" },
    ["At origin"],
  );
  const unresolvedBadge = createElement(
    "span",
    { title: "Part file not found — listed in the tree but not shown in 3D" },
    ["Missing part"],
  );
  const undecodableBadge = createElement(
    "span",
    { title: "Position could not be read — hidden instead of placed at the origin" },
    ["Placement unavailable"],
  );
  const unresolvedChip = createElement(
    "div",
    { title: "Part files missing from the loaded files" },
    [createElement("span", {}, ["Unresolved"])],
  );
  const undecodableChip = createElement(
    "div",
    { title: "Parts whose position could not be read (hidden instead of placed at origin)" },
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
    ["Estimated seams · 4 loops"],
  );
  const qualityNote = createElement("span", {}, [
    "Mesh is viewable, but some surfaces were skipped or estimated.",
  ]);

  for (const el of [
    visBtn,
    isoBtn,
    select,
    spatialTable,
    identityTable,
    quatTable,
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
  assert.equal(quatTable.getAttribute("aria-label"), "Tabla de orientación por cuaternión");

  assert.equal(placedBadge.firstChild.nodeValue, "Colocada");
  assert.equal(placedBadge.getAttribute("title"), "Colocada en su posición 3D en el ensamble");
  assert.equal(identityBadge.firstChild.nodeValue, "En el origen");
  assert.equal(identityBadge.getAttribute("title"), "Colocada en el origen del ensamble (0, 0, 0)");
  assert.equal(unresolvedBadge.firstChild.nodeValue, "Pieza faltante");
  assert.equal(
    unresolvedBadge.getAttribute("title"),
    "No se encontró el archivo de la pieza — aparece en el árbol pero no se muestra en 3D",
  );
  assert.equal(undecodableBadge.firstChild.nodeValue, "Posición no disponible");
  assert.equal(
    undecodableBadge.getAttribute("title"),
    "No se pudo leer la posición — se oculta en lugar de colocarse en el origen",
  );

  assert.equal(unresolvedChip.firstChild.firstChild.nodeValue, "Sin resolver");
  assert.equal(
    unresolvedChip.getAttribute("title"),
    "Archivos de pieza que faltan entre los archivos cargados",
  );
  assert.equal(undecodableChip.firstChild.firstChild.nodeValue, "Sin decodificar");
  assert.equal(
    undecodableChip.getAttribute("title"),
    "Piezas cuya posición no se pudo leer (se ocultan en lugar de colocarse en el origen)",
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
  assert.equal(qualityBadge.firstChild.nodeValue, "Uniones estimadas · 4 lazos");
  assert.equal(
    qualityNote.firstChild.nodeValue,
    "La malla se puede ver, pero algunas superficies se omitieron o se estimaron.",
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
