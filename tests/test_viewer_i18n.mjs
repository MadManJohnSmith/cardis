// Unit tests for site/viewer/i18n.js and Spanish rendering in assembly_ui.js.
import test from "node:test";
import assert from "node:assert/strict";
import { DICTIONARY, getLang, t, translateDom } from "../site/viewer/i18n.js";
import {
  createInspectorElement,
  createMinimalDocument,
  createRootRowElement,
  createSummaryBarElement,
  createTreeNodeElement,
} from "../site/viewer/assembly_ui.js";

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
  assert.equal(bar.children[1].title, "Instancias colocadas con transformación 3D");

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
  assert.equal(badge.textContent, "Colocada");
  assert.equal(badge.title, "Instancia colocada con transformación espacial 3D");

  const insp = createInspectorElement({ instance_name: "Bad.1", part_number: "P2", placement_status: "undecodable", pairing_rule: "triple" }, {}, doc);
  assert.match(insp.textContent, /Número de pieza/);
  assert.match(insp.textContent, /Regla de unión/);
  assert.match(insp.textContent, /Transformación de coordenadas/);
  assert.match(insp.textContent, /Posición sin decodificar/);
  assert.match(insp.textContent, /antienmascaramiento/);
});
