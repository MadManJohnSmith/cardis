import test from "node:test";
import assert from "node:assert/strict";

import { formatNumber, getLang, getLocale, t } from "../site/viewer/i18n.js";
import { qualityBadges } from "../site/viewer/gate.js";
import {
  STATUS_IDENTITY,
  STATUS_PLACED,
  STATUS_UNDECODABLE,
  STATUS_UNRESOLVED,
  createBadgeElement,
  createInspectorElement,
  createSummaryBarElement,
} from "../site/viewer/assembly_ui.js";

function makeMockDoc(lang) {
  function makeEl(tag) {
    const el = {
      tagName: String(tag).toUpperCase(),
      className: "",
      textContent: "",
      attrs: Object.create(null),
      children: [],
      setAttribute(k, v) {
        this.attrs[k] = String(v);
      },
      getAttribute(k) {
        return this.attrs[k] ?? null;
      },
      appendChild(child) {
        this.children.push(child);
        return child;
      },
    };
    return el;
  }
  return {
    documentElement: { lang },
    createElement: makeEl,
    createTextNode(text) {
      return { nodeType: 3, textContent: String(text) };
    },
  };
}

function collectText(node) {
  if (!node) return "";
  let out = node.textContent || "";
  if (Array.isArray(node.children)) {
    for (const c of node.children) out += " " + collectText(c);
  }
  return out;
}

test("i18n resolves language, interpolates params, and falls back cleanly", () => {
  const enDoc = makeMockDoc("en");
  const esDoc = makeMockDoc("es");
  const esMxDoc = makeMockDoc("es-MX");

  assert.equal(getLang(enDoc), "en");
  assert.equal(getLang(esDoc), "es");
  assert.equal(getLang(esMxDoc), "es");
  assert.equal(getLocale(enDoc), "en-US");
  assert.equal(getLocale(esDoc), "es");

  assert.equal(t("fullscreen.enter", null, enDoc), "Full screen");
  assert.equal(t("fullscreen.enter", null, esDoc), "Pantalla completa");
  assert.equal(t("search.count", { shown: 3, total: 10 }, esDoc), "3 de 10");
  assert.equal(t("nonexistent.key", null, esDoc), "nonexistent.key");

  assert.equal(formatNumber(12345, undefined, enDoc), (12345).toLocaleString("en-US"));
  assert.equal(formatNumber(12345, undefined, esDoc), (12345).toLocaleString("es"));
});

test("qualityBadges localizes badge text and tooltips in Spanish when document lang is es", () => {
  const prevDoc = globalThis.document;
  globalThis.document = makeMockDoc("es");
  try {
    const badges = qualityBadges({
      status: "partial+inferred",
      declined: { "primary-loop-manifold-skip": 1 },
      declined_total: 1,
      dup_pin_loops: 2,
      inferred_grid_meshes: 1,
      untrimmed_bspline_surfaces: 3,
    });
    assert.equal(badges.length, 4);
    assert.match(badges[0].text, /Malla parcial/);
    assert.match(badges[1].text, /Uniones estimadas/);
    assert.match(badges[2].text, /Rejillas de superficie estimadas/);
    assert.match(badges[3].text, /Superficies curvas sin recortar/);
    for (const b of badges) {
      assert.ok(b.title && !/[a-z]+-[a-z]+-[a-z]+/.test(b.title), `tooltip must not expose internal codes: ${b.title}`);
    }
  } finally {
    if (prevDoc === undefined) delete globalThis.document;
    else globalThis.document = prevDoc;
  }
});

test("assembly_ui DOM builders localize badges, summary bar, and inspector in Spanish", () => {
  const esDoc = makeMockDoc("es");

  const placedBadge = createBadgeElement(STATUS_PLACED, {}, esDoc);
  assert.equal(placedBadge.textContent, "Colocada");
  const placedTitle = placedBadge.title || placedBadge.getAttribute("title");
  assert.ok(placedTitle && placedTitle.length > 0);

  const unresolvedBadge = createBadgeElement(STATUS_UNRESOLVED, {}, esDoc);
  assert.equal(unresolvedBadge.textContent, "Pieza faltante");

  const undecodableBadge = createBadgeElement(STATUS_UNDECODABLE, {}, esDoc);
  assert.equal(undecodableBadge.textContent, "Posición no disponible");

  const identityBadge = createBadgeElement(STATUS_IDENTITY, {}, esDoc);
  assert.equal(identityBadge.textContent, "En origen");

  const bar = createSummaryBarElement(
    { total: 4, placed: 1, identity: 1, unresolved: 1, undecodable: 1 },
    esDoc,
  );
  const barText = collectText(bar);
  assert.match(barText, /Total/);
  assert.match(barText, /Colocadas/);
  assert.match(barText, /En origen/);
  assert.match(barText, /Faltantes/);
  assert.match(barText, /Sin posición/);

  const inspector = createInspectorElement(
    {
      instance_name: "Bolt_1",
      part_number: "bolt.CATPart",
      placement_status: STATUS_UNDECODABLE,
      classification_detail: "RAW_CODE_ERR",
    },
    {},
    esDoc,
  );
  const inspectorText = collectText(inspector);
  assert.match(inspectorText, /Posición no disponible/);
  // Technical detail code remains untranslated
  assert.match(inspectorText, /RAW_CODE_ERR/);
});
