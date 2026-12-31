import test from "node:test";
import assert from "node:assert/strict";

import {
  DEFAULT_DENSITY_GCM3,
  MATERIAL_PRESETS,
  buildAssemblyMassRollupSnapshot,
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

function findByClass(node, className) {
  const out = [];
  if (!node) return out;
  const cls = String(node.className || "").split(/\s+/);
  if (cls.includes(className)) out.push(node);
  if (Array.isArray(node.children)) {
    for (const c of node.children) {
      out.push(...findByClass(c, className));
    }
  }
  return out;
}

test("formatMass formats imperial oz and lb when unit is in, and metric g/kg for mm and cm", () => {
  // 324.0 g -> 11.43 oz in imperial, 324.0 g in mm/cm
  assert.equal(formatMass(324.0, "mm"), "324.0 g");
  assert.equal(formatMass(324.0, "cm"), "324.0 g");
  assert.equal(formatMass(324.0, "in"), "11.43 oz");

  // 503.49 g (~1.11 lb) -> 1.11 lb in imperial, 503.5 g in metric
  assert.equal(formatMass(503.49, "in"), "1.11 lb");
  assert.equal(formatMass(503.49, "mm"), "503.5 g");

  // 1920 g -> 4.23 lb in imperial, 1.92 kg in metric
  assert.equal(formatMass(1920, "in"), "4.23 lb");
  assert.equal(formatMass(1920, "cm"), "1.92 kg");

  // Invalid or null mass -> em dash
  assert.equal(formatMass(null, "in"), "—");
  assert.equal(formatMass(-5, "in"), "—");
});

test("createInspectorElement omits duplicate .inspector-geometry and respects imperial mass and null density", () => {
  const el = createInspectorElement(
    {
      instance_name: "Bracket.1",
      part_number: "Bracket_6061",
      placement_status: "placed",
      vertex_count: 6242,
      triangle_count: 12480,
      transform: [0, 0, 0, 1, 0, 0, 0],
    },
    {
      summary: {
        bounding_box: { min: [0, 0, 0], max: [120, 80, 40] },
        mass_properties: {
          surface_area: 31122.5,
          volume: 187140,
          centroid: [60, 40, 20],
          volume_valid: true,
          volume_invalid_reason: null,
        },
      },
      unit: "in",
      densityGcm3: 2.7,
    },
  );

  // No legacy .inspector-geometry section
  assert.equal(findByClass(el, "inspector-geometry").length, 0);
  assert.equal(findByClass(el, "inspector-mass-section").length, 1);

  const text = el.textContent;
  // Vertex and triangle counts appear once in header
  assert.equal((text.match(/6,242/g) || []).length, 1);
  assert.equal((text.match(/12,480/g) || []).length, 1);
  // Imperial mass in lb (~1.11 lb for 187.14 cm3 * 2.70 g/cm3 = 505.28 g = 1.11 lb)
  assert.match(text, /1\.11 lb/);

  // Explicit null density renders em dash for Mass rather than falling back to 2.70
  const invalidDensityEl = createInspectorElement(
    {
      instance_name: "Bracket.1",
      part_number: "Bracket_6061",
      placement_status: "placed",
      transform: [0, 0, 0, 1, 0, 0, 0],
    },
    {
      summary: {
        bounding_box: { min: [0, 0, 0], max: [120, 80, 40] },
        mass_properties: {
          surface_area: 31122.5,
          volume: 187140,
          centroid: [60, 40, 20],
          volume_valid: true,
          volume_invalid_reason: null,
        },
      },
      unit: "in",
      densityGcm3: null,
    },
  );
  const invalidText = collectText(invalidDensityEl);
  assert.doesNotMatch(invalidText, /1\.11 lb/);
  assert.match(invalidText, /Mass\s+—/);
});

test("createAssemblyMassRollupElement supports custom density validation, CoG toggle, and Copy JSON error handling", async () => {
  const pool = new GeometryPool();
  pool.set("SolidPart", {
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
    [{ instance_name: "Solid.1", part_number: "SolidPart", placement_status: "identity", transform: null }],
    pool,
    2.7,
  );

  let cogToggled = 0;
  let lastCopied = null;
  let densityUpdates = [];

  const el = createAssemblyMassRollupElement(rollup, {
    productName: "DemoAsm",
    unit: "in",
    materialId: "aluminum-6061",
    densityGcm3: 2.7,
    cogMarkerVisible: false,
    onDensityInput: (density, raw) => densityUpdates.push({ density, raw }),
    onToggleCogMarker: () => {
      cogToggled += 1;
    },
    copyText: async (text) => {
      lastCopied = JSON.parse(text);
    },
  });

  // Includes custom material preset
  const matSelect = findByClass(el, "assembly-mass-select")[0];
  assert.ok(matSelect, "material select must exist");
  const optionValues = matSelect.children.map((o) => o.value);
  assert.ok(optionValues.includes("custom"), "custom material preset must be available");

  // Initial imperial mass: 324 g = 11.43 oz
  assert.match(collectText(el), /11\.43 oz/);

  // Clearing density input sets mass to — and shows inline validation error
  const densityInput = findByClass(el, "assembly-mass-density")[0];
  const densityError = findByClass(el, "mass-density-error")[0];
  assert.equal(densityError.hidden, true);
  densityInput.value = "";
  densityInput.dispatchEvent({ type: "input", target: densityInput });
  assert.equal(densityError.hidden, false);
  assert.equal(densityInput.getAttribute("aria-invalid"), "true");
  assert.equal(densityUpdates[0].density, null);
  assert.doesNotMatch(collectText(el), /11\.43 oz/);

  // Entering positive custom density restores valid mass
  densityInput.value = "5.40";
  densityInput.dispatchEvent({ type: "input", target: densityInput });
  assert.equal(densityError.hidden, true);
  assert.equal(densityUpdates[1].density, 5.4);
  // 120 cm3 * 5.40 g/cm3 = 648 g = 1.43 lb
  assert.match(collectText(el), /1\.43 lb/);

  // CoG toggle button is enabled and fires callback
  const cogBtn = findByClass(el, "assembly-cog-toggle")[0];
  assert.equal(cogBtn.disabled, false);
  cogBtn.dispatchEvent({ type: "click", target: cogBtn });
  assert.equal(cogToggled, 1);

  // Copy JSON resolves -> shows "Copied" and exports updated custom density snapshot
  const copyBtn = findByClass(el, "assembly-copy-json")[0];
  copyBtn.dispatchEvent({ type: "click", target: copyBtn });
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(copyBtn.textContent, "Copied");
  assert.equal(lastCopied.product, "DemoAsm");
  assert.equal(lastCopied.unit, "in");
  assert.equal(lastCopied.material.preset, "custom");
  assert.equal(lastCopied.material.density_g_cm3, 5.4);
  assert.equal(lastCopied.mass_display, "1.43 lb");

  // Copy JSON failure -> shows "Copy failed" instead of "Copied"
  const failEl = createAssemblyMassRollupElement(rollup, {
    productName: "DemoAsm",
    unit: "mm",
    densityGcm3: 2.7,
    copyText: async () => {
      throw new Error("Permission denied");
    },
  });
  const failCopyBtn = findByClass(failEl, "assembly-copy-json")[0];
  failCopyBtn.dispatchEvent({ type: "click", target: failCopyBtn });
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(failCopyBtn.textContent, "Copy failed");
  assert.match(failCopyBtn.className, /copy-failed/);
});

test("buildAssemblyMassRollupSnapshot and AssemblyUI.setMassUnit synchronize units and CoG marker", () => {
  const pool = new GeometryPool();
  pool.set("Cube", {
    geometry: { dispose() {} },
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

  const unitEvents = [];
  const cogEvents = [];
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
    onUnitChange: (u) => unitEvents.push(u),
    onCogMarkerChange: (vis, centroid) => cogEvents.push({ vis, centroid }),
  });

  ui.setAssembly({
    product_name: "SyncAsm",
    instances: [
      { instance_name: "Cube.1", part_number: "Cube", placement_status: "identity", transform: null },
    ],
  });

  // Silent sync from external Part/Measure control does not re-emit onUnitChange
  ui.setMassUnit("in", { silent: true });
  assert.equal(ui.massUnit, "in");
  assert.equal(unitEvents.length, 0);

  // User unit change inside AssemblyUI emits onUnitChange
  ui.setMassUnit("cm");
  assert.equal(ui.massUnit, "cm");
  assert.deepEqual(unitEvents, ["cm"]);

  // CoG toggle emits world centroid
  ui.setCogMarkerVisible(true);
  const lastCog = cogEvents[cogEvents.length - 1];
  assert.equal(lastCog.vis, true);
  assert.deepEqual(lastCog.centroid, [5, 5, 5]);

  // Snapshot with null density withholds mass
  const snap = buildAssemblyMassRollupSnapshot({
    productName: "SyncAsm",
    rollup: ui.lastMassRollup,
    unit: "in",
    materialId: "custom",
    densityGcm3: null,
  });
  assert.equal(snap.mass_g, null);
  assert.equal(snap.mass_display, "—");
  assert.equal(snap.included_solid_count, 1);
});
