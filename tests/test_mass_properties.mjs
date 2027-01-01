import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

import {
  DEFAULT_DENSITY_GCM3,
  MATERIAL_PRESETS,
  buildMassPropertiesSnapshot,
  computeAssemblyMassRollup,
  computeMassGrams,
  formatArea,
  formatExtents,
  formatInvalidVolumeNotice,
  formatMass,
  formatPoint,
  formatVolume,
  transformPointByCatiaTuple,
} from "../site/viewer/mass_properties.js";
import { GeometryPool } from "../site/viewer/assembly_scene.js";
import {
  AssemblyUI,
  createAssemblyMassRollupElement,
  createInspectorElement,
} from "../site/viewer/assembly_ui.js";
import { createMinimalDocument } from "./helpers/mock_dom.mjs";
import { t } from "../site/viewer/i18n_helper.js";

test("unit conversions and material mass formatting", () => {
  const bbox = { min: [0, 0, 0], max: [20, 100, 60] };
  assert.equal(formatExtents(bbox, "mm"), "20.0 × 100.0 × 60.0 mm");
  assert.equal(formatExtents(bbox, "cm"), "2.00 × 10.00 × 6.00 cm");
  assert.equal(formatExtents(bbox, "in"), "0.79 × 3.94 × 2.36 in");

  assert.equal(formatArea(18400, "mm"), "18,400.0 mm²");
  assert.equal(formatArea(18400, "cm"), "184.00 cm²");

  assert.equal(formatVolume(120000, "mm"), "120,000.0 mm³");
  assert.equal(formatVolume(120000, "cm"), "120.00 cm³");

  assert.equal(formatPoint([10, 50, 30], "mm"), "(10.0, 50.0, 30.0) mm");
  assert.equal(formatPoint([10, 50, 30], "cm"), "(1.00, 5.00, 3.00) cm");

  // 120,000 mm^3 = 120 cm^3; Aluminum 6061 (2.70 g/cm^3) -> 324.0 g
  const aluMass = computeMassGrams(120000, 2.7);
  assert.ok(Math.abs(aluMass - 324.0) < 1e-9);
  assert.equal(formatMass(aluMass), "324.0 g");

  // Steel 304 (8.00 g/cm^3) -> 960.0 g; 2x volume -> 1.92 kg
  assert.equal(formatMass(computeMassGrams(120000, 8.0)), "960.0 g");
  assert.equal(formatMass(computeMassGrams(240000, 8.0)), "1.92 kg");

  // All required material presets present
  const ids = MATERIAL_PRESETS.map((p) => p.id);
  for (const id of ["aluminum-6061", "steel-304", "titanium-ti6al4v", "abs", "custom"]) {
    assert.ok(ids.includes(id), `missing preset ${id}`);
  }
});

test("transformPointByCatiaTuple applies quaternion rotation then translation", () => {
  // 90 deg rotation around Z: qw = cos(45deg), qz = sin(45deg), plus translation (10, 20, 30)
  const s = Math.SQRT1_2;
  const world = transformPointByCatiaTuple([10, 0, 0], [10, 20, 30, s, 0, 0, s]);
  assert.ok(Math.abs(world[0] - 10) < 1e-9);
  assert.ok(Math.abs(world[1] - 30) < 1e-9);
  assert.ok(Math.abs(world[2] - 30) < 1e-9);
});

test("buildMassPropertiesSnapshot respects anti-masking on open shells", () => {
  const openSnap = buildMassPropertiesSnapshot({
    fileName: "sheet.CATPart",
    bbox: { min: [0, 0, 0], max: [10, 10, 0] },
    massProperties: {
      surface_area: 100.0,
      volume: null,
      centroid: null,
      volume_valid: false,
      volume_invalid_reason: "open-shell",
    },
    unit: "mm",
    materialId: "aluminum-6061",
    densityGcm3: 2.7,
  });
  assert.equal(openSnap.surface_area, 100.0);
  assert.equal(openSnap.volume_valid, false);
  assert.equal(openSnap.volume_invalid_reason, "open-shell");
  assert.equal(openSnap.volume, null);
  assert.equal(openSnap.center_of_gravity, null);
  assert.equal(openSnap.mass_g, null);
});

test("GeometryPool retains summary.mass_properties per PartNumber", () => {
  const pool = new GeometryPool();
  const fakeGeom = { dispose() {} };
  const mp = {
    surface_area: 600,
    volume: 1000,
    centroid: [5, 5, 5],
    volume_valid: true,
    volume_invalid_reason: null,
  };
  pool.set("Bracket_A.CATPart", {
    geometry: fakeGeom,
    summary: { bounding_box: { min: [0, 0, 0], max: [10, 10, 10] }, mass_properties: mp },
  });
  assert.deepEqual(pool.getMassProperties("Bracket_A"), mp);
  assert.deepEqual(pool.get("bracket_a").massProperties, mp);
});

test("computeAssemblyMassRollup aggregates solids and counts excluded instances", () => {
  const pool = new GeometryPool();
  const fakeGeom = { dispose() {} };

  pool.set("SolidBlock", {
    geometry: fakeGeom,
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
  });
  pool.set("OpenSheet", {
    geometry: fakeGeom,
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
  });

  const instances = [
    // Identity solid at origin -> world CoG = (5, 5, 5), vol = 1000
    { instance_name: "Solid.1", part_number: "SolidBlock", placement_status: "identity", transform: null },
    // Placed solid shifted +20 along X -> world CoG = (25, 5, 5), vol = 1000
    { instance_name: "Solid.2", part_number: "SolidBlock", placement_status: "placed", transform: [20, 0, 0, 1, 0, 0, 0] },
    // Open shell -> contributes 100 area, excluded from solid volume/CoG
    { instance_name: "Sheet.1", part_number: "OpenSheet", placement_status: "placed", transform: [0, 0, 0, 1, 0, 0, 0] },
    // Unresolved missing part
    { instance_name: "Missing.1", part_number: "GhostPart", placement_status: "unresolved", transform: null },
    // Undecodable placement
    { instance_name: "BadPos.1", part_number: "SolidBlock", placement_status: "undecodable", transform: null },
  ];

  const rollup = computeAssemblyMassRollup(instances, pool, DEFAULT_DENSITY_GCM3);
  assert.equal(rollup.includedSolidCount, 2);
  assert.equal(rollup.includedSurfaceCount, 3);
  assert.equal(rollup.totalSurfaceArea, 1300);
  assert.equal(rollup.totalVolume, 2000);
  assert.ok(Math.abs(rollup.totalMassGrams - 5.4) < 1e-9);
  // Composite CoG = average of (5,5,5) and (25,5,5) = (15, 5, 5)
  assert.ok(Math.abs(rollup.worldCentroid[0] - 15) < 1e-9);
  assert.ok(Math.abs(rollup.worldCentroid[1] - 5) < 1e-9);
  assert.ok(Math.abs(rollup.worldCentroid[2] - 5) < 1e-9);
  assert.equal(rollup.excludedUnresolved, 1);
  assert.equal(rollup.excludedUndecodable, 1);
  assert.equal(rollup.excludedOpenShell, 1);
  assert.equal(rollup.excludedTotal, 3);
});

function collectText(node) {
  if (!node) return "";
  let out = node.textContent || "";
  if (Array.isArray(node.children)) {
    for (const c of node.children) {
      out += " " + collectText(c);
    }
  }
  return out;
}

test("createInspectorElement renders per-instance properties and anti-masking notice", () => {
  const doc = createMinimalDocument();
  const solidEl = createInspectorElement(
    {
      instance_name: "Block.1",
      part_number: "SolidBlock",
      placement_status: "placed",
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
    doc,
  );
  const solidText = collectText(solidEl);
  assert.match(solidText, /Geometric & mass properties/);
  assert.match(solidText, /10\.0 × 10\.0 × 10\.0 mm/);
  assert.match(solidText, /600\.0 mm²/);
  assert.match(solidText, /1,000\.0 mm³/);
  assert.match(solidText, /\(5\.0, 5\.0, 5\.0\) mm/);
  assert.match(solidText, /\(15\.0, 5\.0, 5\.0\) mm/);
  assert.match(solidText, /2\.7 g/);

  const openEl = createInspectorElement(
    {
      instance_name: "Sheet.1",
      part_number: "OpenSheet",
      placement_status: "placed",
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
    doc,
  );
  const openText = collectText(openEl);
  assert.match(openText, /100\.0 mm²/);
  assert.match(openText, /Open shell/);
  assert.doesNotMatch(openText, /mm³/);
});

test("createAssemblyMassRollupElement and AssemblyUI render rollup with exclusion counts", () => {
  const pool = new GeometryPool();
  pool.set("Box", {
    geometry: { dispose() {} },
    summary: {
      bounding_box: { min: [0, 0, 0], max: [20, 100, 60] },
      mass_properties: {
        surface_area: 18400,
        volume: 120000,
        centroid: [10, 50, 30],
        volume_valid: true,
        volume_invalid_reason: null,
      },
    },
  });

  const rollup = computeAssemblyMassRollup(
    [
      { instance_name: "Box.1", part_number: "Box", placement_status: "identity", transform: null },
      { instance_name: "Missing.1", part_number: "None", placement_status: "unresolved", transform: null },
    ],
    pool,
    2.7,
  );
  const doc = createMinimalDocument();
  const el = createAssemblyMassRollupElement(rollup, { unit: "mm", densityGcm3: 2.7 }, doc);
  const text = collectText(el);
  assert.match(text, /Assembly mass rollup/);
  assert.match(text, /18,400\.0 mm²/);
  assert.match(text, /120,000\.0 mm³/);
  assert.match(text, /324\.0 g/);
  assert.match(text, /1 unresolved/);

  // Integration through AssemblyUI
  const ui = new AssemblyUI({ scene: { geometryPool: pool }, document: doc });
  ui.setAssembly({
    product_name: "DemoAsm",
    instances: [
      { instance_name: "Box.1", part_number: "Box", placement_status: "identity", transform: null },
    ],
  });
  assert.equal(ui.lastMassRollup.totalVolume, 120000);
  assert.equal(ui.lastMassRollup.excludedTotal, 0);
});

test("formatInvalidVolumeNotice describes ambiguous-shells clearly", () => {
  const notice = formatInvalidVolumeNotice("ambiguous-shells");
  assert.match(notice, /Ambiguous or overlapping shells/);
});

test("computeAssemblyMassRollup does not count loaded predecoded meshes without mass_properties as unresolved", () => {
  const pool = new GeometryPool();
  pool.set("LoadedFlatPart", {
    geometry: { dispose() {} },
    summary: { vertex_count: 100, triangle_count: 50 },
  });

  const rollup = computeAssemblyMassRollup(
    [
      { instance_name: "LoadedFlatPart", part_number: "LoadedFlatPart", placement_status: "identity", transform: null },
    ],
    pool,
    2.7,
  );
  assert.equal(rollup.excludedUnresolved, 0);
  assert.equal(rollup.excludedUnavailable, 1);
  assert.equal(rollup.excludedTotal, 1);

  const doc = createMinimalDocument();
  const el = createAssemblyMassRollupElement(rollup, { unit: "mm", densityGcm3: 2.7 }, doc);
  const text = collectText(el);
  assert.doesNotMatch(text, /unresolved/);
  assert.match(text, /1 without mass data/);

  // Flat-preview documents (e.g. S42 assembly.json) hide the CATProduct mass rollup strip.
  const rollupHost = {
    hidden: false,
    children: [],
    replaceChildren(...nodes) {
      this.children = nodes;
    },
  };
  const ui = new AssemblyUI({
    scene: { geometryPool: pool },
    massRollupContainer: rollupHost,
    document: doc,
  });
  ui.setAssembly({
    product_name: "S42 Submarine",
    flat_preview: true,
    instances: [
      { instance_name: "LoadedFlatPart", part_number: "LoadedFlatPart", placement_status: "identity", transform: null },
    ],
  });
  assert.equal(ui.lastMassRollup, null);
  assert.equal(rollupHost.hidden, true);
  assert.equal(rollupHost.children.length, 0);
});

test("renderMassRollup patches controls and metrics in place without detaching focused elements", () => {
  const doc = createMinimalDocument();
  const massRollupContainer = doc.createElement("div");
  doc.body.appendChild(massRollupContainer);

  const pool = new GeometryPool();
  pool.set("Box", {
    geometry: { dispose() {} },
    summary: {
      bounding_box: { min: [0, 0, 0], max: [20, 100, 60] },
      mass_properties: {
        surface_area: 18400,
        volume: 120000,
        centroid: [10, 50, 30],
        volume_valid: true,
        volume_invalid_reason: null,
      },
    },
  });

  const ui = new AssemblyUI({
    document: doc,
    scene: { geometryPool: pool },
    massRollupContainer,
  });
  ui.setAssembly({
    product_name: "DemoAsm",
    instances: [
      { instance_name: "Box.1", part_number: "Box", placement_status: "identity", transform: null },
    ],
  });

  const strip = massRollupContainer.querySelector(".assembly-mass-rollup");
  const mmBtn = massRollupContainer.querySelector('.unit-btn[data-unit="mm"]');
  const cmBtn = massRollupContainer.querySelector('.unit-btn[data-unit="cm"]');
  const matSelect = massRollupContainer.querySelector("select.assembly-mass-select");
  assert.ok(strip && mmBtn && cmBtn && matSelect);

  // Focus cm button and activate it: DOM node must stay mounted and focused
  cmBtn.focus();
  assert.equal(doc.activeElement, cmBtn);
  cmBtn.click();

  assert.equal(massRollupContainer.querySelector(".assembly-mass-rollup"), strip);
  assert.equal(massRollupContainer.querySelector('.unit-btn[data-unit="cm"]'), cmBtn);
  assert.equal(doc.activeElement, cmBtn);
  assert.ok(cmBtn.parentNode !== null);
  assert.equal(cmBtn.getAttribute("aria-pressed"), "true");
  assert.equal(mmBtn.getAttribute("aria-pressed"), "false");
  assert.equal(cmBtn.className, "unit-btn active");
  assert.equal(mmBtn.className, "unit-btn");

  const afterCmText = collectText(strip);
  assert.match(afterCmText, /184\.00 cm²/);
  assert.match(afterCmText, /120\.00 cm³/);
  assert.match(afterCmText, /\(1\.00, 5\.00, 3\.00\) cm/);
  assert.match(afterCmText, /324\.0 g/);

  // Focus material select and switch to Steel 304: select must remain attached and focused
  matSelect.focus();
  assert.equal(doc.activeElement, matSelect);
  matSelect.value = "steel-304";
  matSelect.dispatchEvent({ type: "change" });

  assert.equal(massRollupContainer.querySelector("select.assembly-mass-select"), matSelect);
  assert.equal(doc.activeElement, matSelect);
  assert.equal(matSelect.value, "steel-304");
  assert.match(collectText(strip), /960\.0 g/);
});

const VIEWER_JS_PATH = path.resolve(import.meta.dirname, "..", "site", "viewer", "viewer.js");
const VIEWER_JS_SOURCE = fs.readFileSync(VIEWER_JS_PATH, "utf8");

function extractMassCopyJsonBlock() {
  const start = VIEWER_JS_SOURCE.indexOf("if (els.massCopyJson) {");
  assert.ok(start !== -1, "Could not locate els.massCopyJson handler in viewer.js");
  const end = VIEWER_JS_SOURCE.indexOf("\nels.materialBtn.addEventListener", start);
  assert.ok(end !== -1, "Could not locate end of els.massCopyJson handler in viewer.js");
  return VIEWER_JS_SOURCE.slice(start, end);
}

function mountMassCopyJsonHarness({
  lang = "en",
  initialLabel = lang === "es" ? "Copiar JSON" : "Copy JSON",
  clipboardWrite = async () => {},
  hasClipboard = true,
  withAnnouncer = true,
} = {}) {
  const listeners = {};
  const announcements = [];
  const copiedPayloads = [];
  const timers = new Map();
  const clearedTimers = [];
  let timerSeq = 0;

  const btn = {
    textContent: initialLabel,
    addEventListener(type, fn) {
      listeners[type] = fn;
    },
  };

  const sandbox = {
    els: { massCopyJson: btn },
    currentMassSummary: {
      bounding_box: { min: [0, 0, 0], max: [20, 100, 60] },
      mass_properties: {
        surface_area: 18400,
        volume: 120000,
        centroid: [10, 50, 30],
        volume_valid: true,
        volume_invalid_reason: null,
      },
    },
    viewerState: { fileName: "Box.CATPart" },
    displayUnit: "mm",
    massMaterialId: "aluminum-6061",
    massDensityGcm3: 2.7,
    massDensityValid: true,
    buildMassPropertiesSnapshot,
    document: { documentElement: { lang } },
    window: withAnnouncer
      ? { CARDIS: { announceStatus: (msg) => announcements.push(msg) } }
      : {},
    navigator: hasClipboard
      ? {
          clipboard: {
            writeText: async (txt) => {
              copiedPayloads.push(txt);
              return clipboardWrite(txt);
            },
          },
        }
      : {},
    setTimeout(fn, delay) {
      const id = ++timerSeq;
      timers.set(id, { fn, delay });
      return id;
    },
    clearTimeout(id) {
      clearedTimers.push(id);
      timers.delete(id);
    },
  };

  sandbox.isSpanish = () => sandbox.document.documentElement.lang === "es";
  vm.runInNewContext(extractMassCopyJsonBlock(), sandbox);
  return {
    btn,
    listeners,
    announcements,
    copiedPayloads,
    timers,
    clearedTimers,
    flushTimers() {
      for (const [id, entry] of Array.from(timers.entries())) {
        timers.delete(id);
        entry.fn();
      }
    },
  };
}

for (const cfg of [
  {
    lang: "en",
    initialLabel: "Copy JSON",
    copiedLabel: "Copied",
    failedLabel: "Copy failed",
    successMsg: /copied/i,
    failMsg: /failed/i,
  },
  {
    lang: "es",
    initialLabel: "Copiar JSON",
    copiedLabel: "Copiado",
    failedLabel: "No se pudo copiar",
    successMsg: /copiado/i,
    failMsg: /no se pudo copiar/i,
  },
]) {
  test(`#mass-copy-json announces status, cancels overlapping timers, and restores label (${cfg.lang})`, async () => {
    const h = mountMassCopyJsonHarness({ lang: cfg.lang, initialLabel: cfg.initialLabel });

    // First click succeeds
    await h.listeners.click();
    assert.equal(h.copiedPayloads.length, 1);
    assert.equal(h.btn.textContent, cfg.copiedLabel);
    assert.equal(h.announcements.length, 1);
    assert.match(h.announcements[0], cfg.successMsg);
    assert.equal(h.timers.size, 1);
    const firstTimerId = Array.from(h.timers.keys())[0];
    assert.equal(h.timers.get(firstTimerId).delay, 1500);

    // Rapid second click before 1500 ms cancels first timer and does not capture "Copied" as default
    await h.listeners.click();
    assert.equal(h.copiedPayloads.length, 2);
    assert.ok(h.clearedTimers.includes(firstTimerId), "Previous reset timer must be cancelled");
    assert.equal(h.timers.size, 1);
    assert.equal(h.btn.textContent, cfg.copiedLabel);
    assert.equal(h.announcements.length, 2);
    assert.match(h.announcements[1], cfg.successMsg);

    // Flushing timer restores original localized label
    h.flushTimers();
    assert.equal(h.btn.textContent, cfg.initialLabel);

    // Clipboard rejection announces failure and restores original localized label
    const failH = mountMassCopyJsonHarness({
      lang: cfg.lang,
      initialLabel: cfg.initialLabel,
      clipboardWrite: async () => {
        throw new Error("Permission denied");
      },
    });
    await failH.listeners.click();
    assert.equal(failH.btn.textContent, cfg.failedLabel);
    assert.equal(failH.announcements.length, 1);
    assert.match(failH.announcements[0], cfg.failMsg);
    failH.flushTimers();
    assert.equal(failH.btn.textContent, cfg.initialLabel);
  });
}

test("#mass-copy-json succeeds safely without throwing when window.CARDIS.announceStatus is unavailable", async () => {
  const h = mountMassCopyJsonHarness({ lang: "en", withAnnouncer: false });
  await h.listeners.click();
  assert.equal(h.copiedPayloads.length, 1);
  assert.equal(h.btn.textContent, "Copied");
  h.flushTimers();
  assert.equal(h.btn.textContent, "Copy JSON");

  const noClip = mountMassCopyJsonHarness({ lang: "en", hasClipboard: false, withAnnouncer: false });
  await noClip.listeners.click();
  assert.equal(noClip.btn.textContent, "Copy failed");
  noClip.flushTimers();
  assert.equal(noClip.btn.textContent, "Copy JSON");
});

test("viewer HTML sets aria-invalid on #mass-density and omits duplicated static Technical details", () => {
  for (const rel of ["site/viewer/viewer.html", "site/es/viewer.html"]) {
    const html = fs.readFileSync(path.resolve(rel), "utf8");
    assert.match(
      html,
      /<input[^>]+id="mass-density"[^>]+aria-invalid="false"/,
      `${rel} must initialize #mass-density with aria-invalid="false"`,
    );
    for (const panelId of ["gate-panel", "feature-panel", "meta-panel"]) {
      const m = html.match(new RegExp(`<section id="${panelId}"[\\s\\S]*?<\\/section>`));
      assert.ok(m, `${rel} must contain #${panelId}`);
      assert.equal(
        (m[0].match(/<details class="tech-details">/g) || []).length,
        0,
        `${rel} #${panelId} must not include a duplicated static Technical details block`,
      );
    }
  }
});

test("AssemblyUI.setMassUnit and onUnitChange sync units across panels without recursion", () => {
  const pool = new GeometryPool();
  pool.set("Box", {
    geometry: { dispose() {} },
    summary: {
      bounding_box: { min: [0, 0, 0], max: [25.4, 25.4, 25.4] },
      mass_properties: {
        surface_area: 3870.96,
        volume: 16387.064,
        centroid: [12.7, 12.7, 12.7],
        volume_valid: true,
        volume_invalid_reason: null,
      },
    },
  });
  const doc = createMinimalDocument();
  const massRollupContainer = doc.createElement("div");
  const inspectorContainer = doc.createElement("div");
  const observedUnits = [];
  const ui = new AssemblyUI({
    document: doc,
    treeContainer: doc.createElement("div"),
    massRollupContainer,
    inspectorContainer,
    scene: { geometryPool: pool },
    onUnitChange: (u) => {
      observedUnits.push(u);
      // Simulate external controller calling setMassUnit back
      ui.setMassUnit(u);
    },
  });
  ui.setAssembly({
    product_name: "SyncTest.CATProduct",
    instances: [
      { instance_name: "Box.1", part_number: "Box", placement_status: "identity", transform: null },
    ],
  });
  ui.selectInstance("Box.1");

  // External unit change updates both rollup and inspector without firing onUnitChange
  ui.setMassUnit("in");
  assert.equal(ui.massUnit, "in");
  assert.equal(observedUnits.length, 0);
  assert.match(collectText(massRollupContainer), /in²/);
  assert.match(collectText(inspectorContainer), /1\.00 × 1\.00 × 1\.00 in/);

  // Clicking cm button inside assembly rollup fires onUnitChange once and updates both
  const cmBtn = massRollupContainer.querySelector?.('button[data-unit="cm"]');
  if (cmBtn) {
    cmBtn.dispatchEvent({ type: "click" });
    assert.deepEqual(observedUnits, ["cm"]);
    assert.equal(ui.massUnit, "cm");
    assert.match(collectText(inspectorContainer), /2\.54 × 2\.54 × 2\.54 cm/);
  }
});

test("mass.invalidDensity localization exists in EN and ES", () => {
  assert.match(t("mass.invalidDensity", {}, { lang: "en" }), /positive density/i);
  assert.match(t("mass.invalidDensity", {}, { lang: "es" }), /densidad positiva/i);
});
