import test from "node:test";
import assert from "node:assert/strict";

import { formatNumber, getLang, getLocale, t } from "../site/viewer/i18n.js";
import { qualityBadges } from "../site/viewer/gate.js";
import { formatInvalidVolumeNotice } from "../site/viewer/mass_properties.js";
import {
  STATUS_IDENTITY,
  STATUS_PLACED,
  STATUS_UNDECODABLE,
  STATUS_UNRESOLVED,
  createAssemblyMassRollupElement,
  createBadgeElement,
  createInspectorElement,
  createStatusDescriptionsElement,
  createSummaryBarElement,
  renderInspectorHtml,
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
      pairing_rule: "triple",
      object_tag: 0x2a,
      classification_detail: "RAW_CODE_ERR",
    },
    {},
    esDoc,
  );
  const inspectorText = collectText(inspector);
  assert.match(inspectorText, /Posición no disponible/);
  assert.match(inspectorText, /Detalles técnicos/);
  assert.match(inspectorText, /Regla de unión/);
  assert.match(inspectorText, /Clasificación/);
  assert.match(inspectorText, /Etiqueta de objeto/);
  assert.match(
    inspectorText,
    /No se puede resolver la transformación desde los registros binarios\. No se oculta ni se sustituye por la identidad\./,
  );
  assert.doesNotMatch(inspectorText, /Technical details|Pairing Rule|Classification|Object Tag|Transform unresolvable/);
  // Technical detail code remains untranslated
  assert.match(inspectorText, /RAW_CODE_ERR/);
  assert.match(inspectorText, /triple/);
  assert.match(inspectorText, /0x2a \(42\)/);

  const identityInspector = createInspectorElement(
    {
      instance_name: "Base_1",
      part_number: "base.CATPart",
      placement_status: STATUS_IDENTITY,
      pairing_rule: "desc_block",
      object_tag: 0x10,
    },
    {},
    esDoc,
  );
  const identityText = collectText(identityInspector);
  assert.match(identityText, /Detalles técnicos/);
  assert.match(identityText, /Regla de unión/);
  assert.match(identityText, /Clasificación/);
  assert.match(identityText, /Etiqueta de objeto/);
  assert.match(
    identityText,
    /El CATProduct no declara una transformación _Position\. Se coloca en el origen identidad\./,
  );
  assert.doesNotMatch(identityText, /Technical details|Pairing Rule|Classification|Object Tag|No _Position transform/);

  const statusDescs = createStatusDescriptionsElement(esDoc);
  const statusDescText = collectText(statusDescs);
  assert.match(statusDescText, /Colocada en su posición 3D dentro del ensamble/);
  assert.match(statusDescText, /Colocada en el origen del ensamble \(0, 0, 0\)/);
  assert.match(statusDescText, /No se encontró el archivo de la pieza/);
  assert.match(statusDescText, /No se pudo leer la posición/);
  assert.doesNotMatch(
    statusDescText,
    /Placed at its 3D position|Placed at the assembly origin|Part file not found|Position could not be read/,
  );

  const prevDoc = globalThis.document;
  globalThis.document = esDoc;
  try {
    const html = renderInspectorHtml({
      instance_name: "Plate_1",
      part_number: "plate.CATPart",
      placement_status: STATUS_PLACED,
      pairing_rule: "triple",
      object_tag: 0x33,
      transform: [1, 2, 3, 1, 0, 0, 0],
    });
    assert.match(html, /Detalles técnicos/);
    assert.match(html, /Regla de unión/);
    assert.match(html, /Clasificación/);
    assert.match(html, /Etiqueta de objeto/);
    assert.doesNotMatch(html, /Technical details|Pairing Rule|Classification|Object Tag/);
  } finally {
    if (prevDoc === undefined) delete globalThis.document;
    else globalThis.document = prevDoc;
  }
});

test("i18n translates file kind, framed feature-name note, and incomplete assembly errors", () => {
  const enDoc = makeMockDoc("en");
  const esDoc = makeMockDoc("es");

  assert.equal(t("meta.fileType.part", null, enDoc), "Part");
  assert.equal(t("meta.fileType.assembly", null, enDoc), "Assembly");
  assert.equal(t("meta.fileType.part", null, esDoc), "Pieza");
  assert.equal(t("meta.fileType.assembly", null, esDoc), "Ensamble");

  assert.equal(
    t("feature.framedNote", { count: 12 }, enDoc),
    "12 framed feature-name record(s), byte order — a name census of the parametric records.",
  );
  assert.equal(
    t("feature.framedNote", { count: 12 }, esDoc),
    "12 registros de nombres de operaciones, en orden de bytes: un censo de nombres de los registros paramétricos.",
  );

  assert.equal(
    t(
      "status.flatAssemblyIncomplete",
      { totalInstances: 2, expectedInstances: 3, uniqueGeometries: 2, unresolved: 1, undecodable: 0 },
      enDoc,
    ),
    "flat assembly is incomplete: 2/3 instances, 2/3 meshes, 1 unresolved, 0 undecodable",
  );
  assert.equal(
    t(
      "status.flatAssemblyIncomplete",
      { totalInstances: 2, expectedInstances: 3, uniqueGeometries: 2, unresolved: 1, undecodable: 0 },
      esDoc,
    ),
    "el ensamble plano está incompleto: 2/3 instancias, 2/3 mallas, 1 sin resolver, 0 sin decodificar",
  );

  assert.equal(
    t("status.s42Incomplete", { decoded: 10, total: 12, unresolved: 1, undecodable: 1 }, enDoc),
    "S42 mesh view is incomplete: 10/12 meshes decoded; 1 unresolved and 1 undecodable.",
  );
  assert.equal(
    t("status.s42Incomplete", { decoded: 10, total: 12, unresolved: 1, undecodable: 1 }, esDoc),
    "La vista de malla S42 está incompleta: 10/12 mallas decodificadas; 1 sin resolver y 1 sin decodificar.",
  );
});

test("i18n.js translates mass-properties notices, inspector rows, and assembly rollup strings", () => {
  const esDoc = makeMockDoc("es");

  assert.equal(
    formatInvalidVolumeNotice("open-shell", esDoc),
    "Cáscara abierta — el volumen, el centro de gravedad y la masa se omiten porque la malla no está cerrada.",
  );
  assert.equal(
    formatInvalidVolumeNotice("ambiguous-shells", esDoc),
    "Cáscaras ambiguas o superpuestas — el volumen, el centro de gravedad y la masa se omiten.",
  );
  assert.equal(t("mass.copied", null, esDoc), "Copiado");

  const solidInspector = createInspectorElement(
    {
      instance_name: "Block.1",
      part_number: "SolidBlock",
      placement_status: STATUS_PLACED,
      transform: [10, 0, 0, 1, 0, 0, 0],
    },
    {
      summary: {
        bounding_box: { min: [0, 0, 0], max: [10, 10, 10] },
        mass_properties: {
          surface_area: 600,
          volume: 1000,
          centroid: [5, 5, 5],
          volume_valid: true,
          volume_invalid_reason: null,
        },
      },
      unit: "mm",
      densityGcm3: 2.7,
    },
    esDoc,
  );
  const solidText = collectText(solidInspector);
  assert.match(solidText, /Propiedades geométricas y de masa/);
  assert.match(solidText, /Dimensiones/);
  assert.match(solidText, /Área superficial/);
  assert.match(solidText, /Volumen/);
  assert.match(solidText, /CdG local/);
  assert.match(solidText, /CdG global/);
  assert.match(solidText, /Masa/);
  assert.doesNotMatch(solidText, /Geometric & mass properties|Extents|Surface area|Local CoG|World CoG/);

  const openInspector = createInspectorElement(
    {
      instance_name: "Sheet.1",
      part_number: "OpenSheet",
      placement_status: STATUS_PLACED,
      transform: [0, 0, 0, 1, 0, 0, 0],
    },
    {
      summary: {
        bounding_box: { min: [0, 0, 0], max: [10, 10, 0] },
        mass_properties: {
          surface_area: 100,
          volume: null,
          centroid: null,
          volume_valid: false,
          volume_invalid_reason: "open-shell",
        },
      },
      unit: "mm",
      densityGcm3: 2.7,
    },
    esDoc,
  );
  const openText = collectText(openInspector);
  assert.match(
    openText,
    /Cáscara abierta — el volumen, el centro de gravedad y la masa se omiten porque la malla no está cerrada\./,
  );
  assert.doesNotMatch(openText, /Open shell —/);

  const rollupEl = createAssemblyMassRollupElement(
    {
      totalSurfaceArea: 18400,
      totalVolume: 120000,
      worldCentroid: [10, 50, 30],
      includedSolidCount: 1,
      excludedUnresolved: 2,
      excludedUndecodable: 1,
      excludedOpenShell: 3,
      excludedUnavailable: 4,
    },
    { unit: "mm", materialId: "aluminum-6061", densityGcm3: 2.7 },
    esDoc,
  );
  const rollupText = collectText(rollupEl);
  assert.match(rollupText, /Resumen de masa del ensamble/);
  assert.match(rollupText, /Aluminio 6061 \(2\.70 g\/cm³\)/);
  assert.match(rollupText, /Acero 304 \(8\.00 g\/cm³\)/);
  assert.match(rollupText, /Titanio Ti-6Al-4V \(4\.43 g\/cm³\)/);
  assert.match(rollupText, /Área superficial/);
  assert.match(rollupText, /Volumen total/);
  assert.match(rollupText, /CdG global/);
  assert.match(rollupText, /Masa total/);
  assert.match(
    rollupText,
    /Excluidas de volumen\/masa: 2 sin resolver, 1 sin decodificar, 3 cáscara abierta, 4 sin datos de masa/,
  );
  assert.doesNotMatch(
    rollupText,
    /Assembly mass rollup|Total volume|Total mass|Excluded from volume\/mass|Aluminum 6061|Steel 304|Titanium Ti-6Al-4V/,
  );

  // Check aria-labels on rollup controls
  const head = rollupEl.children[0];
  const controls = head.children[1];
  assert.equal(controls.children[0].getAttribute("aria-label"), "Unidad de masa del ensamble");
  assert.equal(controls.children[1].getAttribute("aria-label"), "Material predefinido del ensamble");
});
