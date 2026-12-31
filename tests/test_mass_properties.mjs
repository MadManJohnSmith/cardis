import test from "node:test";
import assert from "node:assert/strict";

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
  const el = createAssemblyMassRollupElement(rollup, { unit: "mm", densityGcm3: 2.7 });
  const text = collectText(el);
  assert.match(text, /Assembly mass rollup/);
  assert.match(text, /18,400\.0 mm²/);
  assert.match(text, /120,000\.0 mm³/);
  assert.match(text, /324\.0 g/);
  assert.match(text, /1 unresolved/);

  // Integration through AssemblyUI
  const ui = new AssemblyUI({ scene: { geometryPool: pool } });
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

  const el = createAssemblyMassRollupElement(rollup, { unit: "mm", densityGcm3: 2.7 });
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

test("viewer HTML consolidates Part properties into one foldable card without duplicate Technical details", async () => {
  const { readFileSync } = await import("node:fs");
  const pages = [
    new URL("../site/viewer/viewer.html", import.meta.url),
    new URL("../site/es/viewer.html", import.meta.url),
  ];
  for (const pageUrl of pages) {
    const html = readFileSync(pageUrl, "utf8");
    assert.ok(!html.includes('id="geometry-panel"'), `${pageUrl.pathname} must not declare #geometry-panel`);
    assert.match(
      html,
      /<section id="mass-panel"[^>]*>\s*<div class="fold">\s*<h2 class="fold-head"><button type="button" class="fold-toggle" aria-expanded="true" aria-controls="mass-body">/,
      `${pageUrl.pathname} #mass-panel must use .fold-toggle disclosure button`,
    );
    assert.ok(html.includes('id="mass-closure"'), `${pageUrl.pathname} must include #mass-closure row`);
    for (const panelId of ["gate-panel", "feature-panel", "meta-panel"]) {
      const m = html.match(new RegExp(`<section id="${panelId}"[\\s\\S]*?<\\/section>`));
      assert.ok(m, `${pageUrl.pathname} missing #${panelId}`);
      assert.ok(
        !m[0].includes('<details class="tech-details">'),
        `${pageUrl.pathname} #${panelId} must not declare a static Technical details disclosure`,
      );
    }
  }
});
