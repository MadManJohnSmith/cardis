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

test("i18n.js translates mass-properties notices, inspector rows, and assembly rollup strings", () => {
  const { root, createElement, runI18n } = makeDom("es");

  const nodes = {
    openNotice: createElement("p", {}, [
      "Open shell — volume, center of gravity, and mass are withheld because the mesh is not closed.",
    ]),
    ambigNotice: createElement("p", {}, [
      "Ambiguous or overlapping shells — volume, center of gravity, and mass are withheld.",
    ]),
    inspTitle: createElement("div", {}, ["Geometric & mass properties"]),
    extents: createElement("span", {}, ["Extents"]),
    volume: createElement("span", {}, ["Volume"]),
    localCog: createElement("span", {}, ["Local CoG"]),
    worldCog: createElement("span", {}, ["World CoG"]),
    mass: createElement("span", {}, ["Mass"]),
    copiedBtn: createElement("button", {}, ["Copied"]),
    rollupTitle: createElement("span", {}, ["Assembly mass rollup"]),
    unitGroup: createElement("div", { "aria-label": "Assembly mass unit" }),
    matSelect: createElement("select", { "aria-label": "Assembly material preset" }, [
      createElement("option", {}, ["Aluminum 6061 (2.70 g/cm³)"]),
      createElement("option", {}, ["Steel 304 (8.00 g/cm³)"]),
      createElement("option", {}, ["Titanium Ti-6Al-4V (4.43 g/cm³)"]),
    ]),
    totalVol: createElement("dt", {}, ["Total volume"]),
    totalMass: createElement("dt", {}, ["Total mass"]),
    excluded: createElement("div", {}, [
      "Excluded from volume/mass: 2 unresolved, 1 undecodable, 3 open-shell, 4 without mass data",
    ]),
  };

  for (const el of Object.values(nodes)) {
    root.appendChild(el);
  }
  runI18n();

  assert.equal(
    nodes.openNotice.firstChild.nodeValue,
    "Cáscara abierta — el volumen, el centro de gravedad y la masa se omiten porque la malla no está cerrada.",
  );
  assert.equal(
    nodes.ambigNotice.firstChild.nodeValue,
    "Cáscaras ambiguas o superpuestas — el volumen, el centro de gravedad y la masa se omiten.",
  );
  assert.equal(nodes.inspTitle.firstChild.nodeValue, "Propiedades geométricas y de masa");
  assert.equal(nodes.extents.firstChild.nodeValue, "Dimensiones");
  assert.equal(nodes.volume.firstChild.nodeValue, "Volumen");
  assert.equal(nodes.localCog.firstChild.nodeValue, "CdG local");
  assert.equal(nodes.worldCog.firstChild.nodeValue, "CdG global");
  assert.equal(nodes.mass.firstChild.nodeValue, "Masa");
  assert.equal(nodes.copiedBtn.firstChild.nodeValue, "Copiado");
  assert.equal(nodes.rollupTitle.firstChild.nodeValue, "Resumen de masa del ensamble");
  assert.equal(nodes.unitGroup.getAttribute("aria-label"), "Unidad de masa del ensamble");
  assert.equal(nodes.matSelect.getAttribute("aria-label"), "Material predefinido del ensamble");
  assert.equal(nodes.matSelect.childNodes[0].firstChild.nodeValue, "Aluminio 6061 (2.70 g/cm³)");
  assert.equal(nodes.matSelect.childNodes[1].firstChild.nodeValue, "Acero 304 (8.00 g/cm³)");
  assert.equal(nodes.matSelect.childNodes[2].firstChild.nodeValue, "Titanio Ti-6Al-4V (4.43 g/cm³)");
  assert.equal(nodes.totalVol.firstChild.nodeValue, "Volumen total");
  assert.equal(nodes.totalMass.firstChild.nodeValue, "Masa total");
  assert.equal(
    nodes.excluded.firstChild.nodeValue,
    "Excluidas de volumen/masa: 2 sin resolver, 1 sin decodificar, 3 cáscara abierta, 4 sin datos de masa",
  );
});

test("i18n.js translates dynamic CAD mouse navigation hints", () => {
  const { root, createElement, runI18n } = makeDom("es");
  const hint = createElement("span", {}, [
    "CATIA V5: middle-drag to pan · middle+left or middle+right drag to orbit · wheel or middle-hold+click drag to zoom",
  ]);
  const summary = createElement("p", {}, [
    "Mouse (CATIA V5): middle-drag to pan, middle+left or middle+right drag to orbit, wheel / Ctrl+middle-drag / middle-hold+click drag to zoom. Touch: one finger orbits, two fingers pan and pinch to zoom, and a tap on a part of an assembly selects it.",
  ]);
  root.appendChild(hint);
  root.appendChild(summary);
  runI18n();

  assert.equal(
    hint.firstChild.nodeValue,
    "CATIA V5: arrastre central para desplazar · central+izquierdo o central+derecho para girar · rueda o central+clic y arrastre para acercar",
  );
  assert.equal(
    summary.firstChild.nodeValue,
    "Ratón (CATIA V5): arrastre central para desplazar, central+izquierdo o central+derecho para girar, rueda / Ctrl+arrastre central / central+clic y arrastre para acercar. Pantalla táctil: un dedo gira el modelo, dos dedos desplazan y pellizcan para acercar, y tocar una pieza de un ensamble la selecciona.",
  );
});

test("i18n.js translates keyboard-inclusive measurement prompts and remove aria-label", () => {
  const { root, createElement, runI18n } = makeDom("es");
  const prompts = [
    createElement("span", {}, [
      "Distance: click a first point on the model, or focus the 3D view and press Enter or Space",
    ]),
    createElement("span", {}, [
      "Distance: now click a second point, or press Enter or Space (Esc to cancel)",
    ]),
    createElement("span", {}, [
      "Face angle: click a first face on the model, or focus the 3D view and press Enter or Space",
    ]),
    createElement("span", {}, [
      "Face angle: now click a second face, or press Enter or Space (Esc to cancel)",
    ]),
    createElement("span", {}, [
      "Parallel faces: click a first face on the model, or focus the 3D view and press Enter or Space",
    ]),
    createElement("span", {}, [
      "Parallel faces: now click a second parallel face, or press Enter or Space (Esc to cancel)",
    ]),
  ];
  const removeBtn = createElement("button", { "aria-label": "Remove measurement" }, ["×"]);
  for (const el of prompts) root.appendChild(el);
  root.appendChild(removeBtn);

  runI18n();

  assert.equal(
    prompts[0].firstChild.nodeValue,
    "Distancia: haz clic en un primer punto del modelo, o enfoca la vista 3D y pulsa Intro o Espacio",
  );
  assert.equal(
    prompts[1].firstChild.nodeValue,
    "Distancia: ahora haz clic en un segundo punto, o pulsa Intro o Espacio (Esc para cancelar)",
  );
  assert.equal(
    prompts[2].firstChild.nodeValue,
    "Ángulo entre caras: haz clic en una primera cara del modelo, o enfoca la vista 3D y pulsa Intro o Espacio",
  );
  assert.equal(
    prompts[3].firstChild.nodeValue,
    "Ángulo entre caras: ahora haz clic en una segunda cara, o pulsa Intro o Espacio (Esc para cancelar)",
  );
  assert.equal(
    prompts[4].firstChild.nodeValue,
    "Caras paralelas: haz clic en una primera cara del modelo, o enfoca la vista 3D y pulsa Intro o Espacio",
  );
  assert.equal(
    prompts[5].firstChild.nodeValue,
    "Caras paralelas: ahora haz clic en una segunda cara paralela, o pulsa Intro o Espacio (Esc para cancelar)",
  );
  assert.equal(removeBtn.getAttribute("aria-label"), "Quitar medición");
});
