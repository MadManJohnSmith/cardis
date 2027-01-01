import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import * as THREE from "../site/viewer/three.module.min.js";
import { AssemblyScene } from "../site/viewer/assembly_scene.js";
import {
  HLR_DARK_BG_EDGE_FALLBACK,
  isDarkHexColor,
  resolveEffectiveEdgeColor,
  DEFAULT_DISPLAY_SETTINGS,
  DISPLAY_STORAGE_KEY,
  MAX_SNAPSHOT_DIM,
  THEME_BG_COLORS,
  applyAspectLock,
  clampCreaseAngle,
  clampSnapshotDimensions,
  clampXrayOpacity,
  computePreviewDimensions,
  computeSnapshotLimits,
  computeXrayEdgeOpacity,
  formatSnapshotCaption,
  isDefaultDisplaySettings,
  loadDisplaySettings,
  normalizeDisplaySettings,
  resolveBackgroundColor,
  resolveLightingPreset,
  resolveThemeName,
  sanitizeHexColor,
  saveDisplaySettings,
} from "../site/viewer/display_snapshot.js";

test("resolveThemeName respects explicit data-theme attribute and prefers-color-scheme", () => {
  assert.equal(resolveThemeName("light", false), "light");
  assert.equal(resolveThemeName("dark", true), "dark");
  assert.equal(resolveThemeName(null, true), "light");
  assert.equal(resolveThemeName(null, false), "dark");
  assert.equal(resolveThemeName("", true), "light");
});

test("resolveBackgroundColor maps Theme preset to dark/light colors and supports presets + custom", () => {
  assert.equal(resolveBackgroundColor("theme", "#123456", "dark"), THEME_BG_COLORS.dark);
  assert.equal(resolveBackgroundColor("theme", "#123456", "light"), THEME_BG_COLORS.light);
  assert.equal(resolveBackgroundColor("dark", "#123456", "light"), "#111214");
  assert.equal(resolveBackgroundColor("light", "#123456", "dark"), "#f2efe8");
  assert.equal(resolveBackgroundColor("white", "#123456", "dark"), "#ffffff");
  assert.equal(resolveBackgroundColor("custom", "#AABBCC", "dark"), "#aabbcc");
  assert.equal(resolveBackgroundColor("custom", "not-a-color", "light"), THEME_BG_COLORS.light);
  assert.equal(resolveBackgroundColor("unknown", "#000000", "dark"), THEME_BG_COLORS.dark);
});

test("resolveLightingPreset returns intensities for Default, Bright, Soft and falls back safely", () => {
  const def = resolveLightingPreset("default");
  const bright = resolveLightingPreset("bright");
  const soft = resolveLightingPreset("soft");
  assert.equal(def.hemiIntensity, 1.5);
  assert.equal(def.keyIntensity, 1.8);
  assert.ok(bright.keyIntensity > def.keyIntensity);
  assert.ok(soft.keyIntensity < def.keyIntensity);
  assert.deepEqual(resolveLightingPreset("invalid"), def);
});

test("clampCreaseAngle and sanitizeHexColor enforce bounds and formats", () => {
  assert.equal(clampCreaseAngle(28), 28);
  assert.equal(clampCreaseAngle(-10), 0);
  assert.equal(clampCreaseAngle(120), 90);
  assert.equal(clampCreaseAngle(44.6), 45);
  assert.equal(clampCreaseAngle("bad", 28), 28);
  assert.equal(sanitizeHexColor(" #FF5A36 ", "#000000"), "#ff5a36");
  assert.equal(sanitizeHexColor("#fff", "#1c1d20"), "#1c1d20");
});

test("localStorage display settings load, save, normalize, and survive storage errors", () => {
  const store = new Map();
  const mockStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, v),
  };

  assert.deepEqual(loadDisplaySettings(mockStorage), DEFAULT_DISPLAY_SETTINGS);

  const saved = saveDisplaySettings(mockStorage, {
    backgroundPreset: "light",
    customBackground: "#334455",
    lightingPreset: "bright",
    edgeColor: "#223344",
    creaseAngleDeg: 42,
    showGrid: true,
  });
  assert.equal(saved, true);
  assert.ok(store.has(DISPLAY_STORAGE_KEY));
  assert.deepEqual(loadDisplaySettings(mockStorage), {
    backgroundPreset: "light",
    customBackground: "#334455",
    lightingPreset: "bright",
    edgeColor: "#223344",
    creaseAngleDeg: 42,
    showGrid: true,
    xrayEnabled: false,
    xrayOpacity: 30,
    renderMode: "shaded",
  });

  // Persist and reload renderMode: "hlr"
  assert.equal(saveDisplaySettings(mockStorage, { ...DEFAULT_DISPLAY_SETTINGS, renderMode: "hlr" }), true);
  assert.equal(loadDisplaySettings(mockStorage).renderMode, "hlr");

  // Corrupted JSON and throwing storage must fall back cleanly
  store.set(DISPLAY_STORAGE_KEY, "{not json");
  assert.deepEqual(loadDisplaySettings(mockStorage), DEFAULT_DISPLAY_SETTINGS);

  const brokenStorage = {
    getItem() {
      throw new Error("SecurityError");
    },
    setItem() {
      throw new Error("QuotaExceededError");
    },
  };
  assert.deepEqual(loadDisplaySettings(brokenStorage), DEFAULT_DISPLAY_SETTINGS);
  assert.equal(saveDisplaySettings(brokenStorage, DEFAULT_DISPLAY_SETTINGS), false);

  assert.deepEqual(normalizeDisplaySettings({ backgroundPreset: "bogus", creaseAngleDeg: 500, showGrid: "yes" }), {
    ...DEFAULT_DISPLAY_SETTINGS,
    creaseAngleDeg: 90,
    showGrid: false,
  });
  assert.equal(DEFAULT_DISPLAY_SETTINGS.showGrid, false);
});

test("snapshot dimension clamping respects WebGL limits and 4096 cap", () => {
  assert.deepEqual(
    computeSnapshotLimits({ maxRenderbufferSize: 16384, maxViewportWidth: 16384, maxViewportHeight: 16384 }),
    { maxWidth: MAX_SNAPSHOT_DIM, maxHeight: MAX_SNAPSHOT_DIM },
  );
  assert.deepEqual(
    computeSnapshotLimits({ maxRenderbufferSize: 2048, maxViewportWidth: 4096, maxViewportHeight: 1024 }),
    { maxWidth: 2048, maxHeight: 1024 },
  );

  assert.deepEqual(
    clampSnapshotDimensions(8000, 6000, { maxRenderbufferSize: 8192, maxViewportWidth: 8192, maxViewportHeight: 8192 }),
    { width: 4096, height: 4096 },
  );
  assert.deepEqual(
    clampSnapshotDimensions(3000, 2000, { maxRenderbufferSize: 2048, maxViewportWidth: 2048, maxViewportHeight: 1500 }),
    { width: 2048, height: 1500 },
  );
  assert.deepEqual(clampSnapshotDimensions(0, -5, null, { width: 800, height: 600 }), { width: 800, height: 600 });
});

test("applyAspectLock keeps aspect ratio on width/height edits and clamps both axes", () => {
  const limits = { maxRenderbufferSize: 2048, maxViewportWidth: 2048, maxViewportHeight: 2048 };
  assert.deepEqual(applyAspectLock("width", 1920, 16 / 9, limits), { width: 1920, height: 1080 });
  assert.deepEqual(applyAspectLock("height", 720, 16 / 9, limits), { width: 1280, height: 720 });
  // When height drives width past maxWidth (2048), both axes stay clamped and proportional
  assert.deepEqual(applyAspectLock("height", 2000, 2, limits), { width: 2048, height: 1024 });
});

test("computePreviewDimensions and formatSnapshotCaption produce expected outputs", () => {
  assert.deepEqual(computePreviewDimensions(1920, 1080, 640), { width: 640, height: 360 });
  assert.deepEqual(computePreviewDimensions(320, 240, 640), { width: 320, height: 240 });
  assert.equal(formatSnapshotCaption(1920, 1080, true), "1920 × 1080 · PNG · Transparent");
  assert.equal(formatSnapshotCaption(1280, 720, false), "1280 × 720 · PNG · Opaque");
});

test("AssemblyScene.setEdgeColor and setEdgeAngle update material color and rebuild EdgesGeometry", async () => {
  const threeScene = new THREE.Scene();
  let updatedCalls = 0;
  const assembly = new AssemblyScene(threeScene, {
    edgeThresholdAngle: 28,
    onEdgesUpdated: () => {
      updatedCalls += 1;
    },
  });

  // Cylinder with 12 radial segments has 30° side creases and 90° cap creases
  const cyl = new THREE.CylinderGeometry(10, 10, 10, 12);
  const catalog = {
    resolvePart: (partNumber) =>
      partNumber === "CylPart" ? { getGeometry: async () => ({ geometry: cyl }) } : null,
  };
  const doc = {
    instances: [
      {
        instance_name: "Cyl.1",
        part_number: "CylPart",
        placement_status: "placed",
        transform: [0, 0, 0, 1, 0, 0, 0],
      },
    ],
  };
  await assembly.loadAssembly(doc, catalog, { autoFrame: false });

  assembly.setEdgeColor("#ff5a36");
  assert.equal(`#${assembly.edgesMaterial.color.getHexString()}`, "#ff5a36");

  // Wait for initial lazy edge build at 28° (includes 30° side creases and 90° cap creases)
  await new Promise((r) => setTimeout(r, 30));
  const entry = assembly.geometryPool.get("CylPart");
  assert.ok(entry && entry.edges, "initial lazy edges should be built");
  const countAt28 = entry.edges.attributes.position.count;
  assert.ok(countAt28 > 0);

  // Set crease angle to 60° -> 30° side creases are excluded, leaving strictly fewer edges
  assembly.setEdgeAngle(60);
  assert.equal(assembly.edgeThresholdAngle, 60);
  await new Promise((r) => setTimeout(r, 30));
  assert.ok(entry.edges, "rebuilt edges geometry should exist");
  assert.ok(entry.edges.attributes.position.count < countAt28, "higher crease angle should produce fewer edges");
  assert.ok(updatedCalls >= 2, "onEdgesUpdated should fire after edge slices");

  assembly.dispose();
});

test("clampXrayOpacity, computeXrayEdgeOpacity, and X-ray persistence normalize bounds cleanly", () => {
  assert.equal(DEFAULT_DISPLAY_SETTINGS.xrayEnabled, false);
  assert.equal(DEFAULT_DISPLAY_SETTINGS.xrayOpacity, 30);

  assert.equal(clampXrayOpacity(30), 30);
  assert.equal(clampXrayOpacity(0), 10);
  assert.equal(clampXrayOpacity(-25), 10);
  assert.equal(clampXrayOpacity(100), 90);
  assert.equal(clampXrayOpacity(44.6), 45);
  assert.equal(clampXrayOpacity("invalid", 30), 30);

  assert.equal(computeXrayEdgeOpacity(false, 0.3), 0.85);
  assert.equal(computeXrayEdgeOpacity(true, 1.0), 0.85);
  assert.ok(computeXrayEdgeOpacity(true, 0.3) < 0.85 && computeXrayEdgeOpacity(true, 0.3) >= 0.35);

  assert.deepEqual(
    normalizeDisplaySettings({ xrayEnabled: true, xrayOpacity: 5 }),
    { ...DEFAULT_DISPLAY_SETTINGS, xrayEnabled: true, xrayOpacity: 10 },
  );
  assert.deepEqual(
    normalizeDisplaySettings({ xrayEnabled: 1, xrayOpacity: 95 }),
    { ...DEFAULT_DISPLAY_SETTINGS, xrayEnabled: true, xrayOpacity: 90 },
  );

  const store = new Map();
  const mockStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, v),
  };
  saveDisplaySettings(mockStorage, { ...DEFAULT_DISPLAY_SETTINGS, xrayEnabled: true, xrayOpacity: 45 });
  const loaded = loadDisplaySettings(mockStorage);
  assert.equal(loaded.xrayEnabled, true);
  assert.equal(loaded.xrayOpacity, 45);
});

test("AssemblyScene global X-ray preserves shared GeometryPool materials and syncs with Ghost Others", async () => {
  const threeScene = new THREE.Scene();
  const assembly = new AssemblyScene(threeScene, {
    xrayEnabled: false,
    xrayOpacity: 0.3,
  });

  const box = new THREE.BoxGeometry(10, 10, 10);
  const catalog = {
    resolvePart: (partNumber) =>
      partNumber === "SharedBox" ? { getGeometry: async () => ({ geometry: box }) } : null,
  };
  const doc = {
    instances: [
      {
        instance_name: "Box.1",
        part_number: "SharedBox",
        placement_status: "placed",
        transform: [0, 0, 0, 1, 0, 0, 0],
      },
      {
        instance_name: "Box.2",
        part_number: "SharedBox",
        placement_status: "placed",
        transform: [20, 0, 0, 1, 0, 0, 0],
      },
    ],
  };
  await assembly.loadAssembly(doc, catalog, { autoFrame: false });

  const inst1 = assembly.getInstance("Box.1");
  const inst2 = assembly.getInstance("Box.2");
  const mesh1 = inst1.children.find((c) => c.isMesh);
  const mesh2 = inst2.children.find((c) => c.isMesh);
  const origMat = mesh1.material;
  assert.equal(mesh2.material, origMat, "instances initially share GeometryPool material");
  assert.equal(origMat.transparent, false);
  assert.equal(origMat.depthWrite, true);

  // Enable global X-ray at 40%
  assembly.setXray(true, 0.4);
  assert.notEqual(mesh1.material, origMat, "X-ray uses cached clone instead of mutating shared material");
  assert.equal(mesh1.material, mesh2.material, "shared base material reuses one cached X-ray clone");
  assert.equal(mesh1.material.transparent, true);
  assert.equal(mesh1.material.opacity, 0.4);
  assert.equal(mesh1.material.depthWrite, false);
  assert.equal(origMat.transparent, false, "original GeometryPool material stays opaque");
  assert.equal(origMat.depthWrite, true, "original GeometryPool material keeps depthWrite=true");
  assert.ok(assembly.edgesMaterial.opacity < 0.85, "edges opacity scales down in X-ray mode");

  // Activate Ghost Others on Box.1 while X-ray is active: Box.1 stays opaque, Box.2 uses ghostMaterial at 40%
  assembly.ghostOthers("Box.1", true);
  assert.equal(mesh1.material, origMat, "selected instance stays opaque during Ghost Others");
  assert.equal(mesh2.material, assembly.ghostMaterial, "unselected instance uses shared ghostMaterial");
  assert.equal(assembly.ghostMaterial.opacity, 0.4, "ghostMaterial opacity syncs with user opacity");

  // Update opacity to 25% while Ghost Others is active
  assembly.setXray(true, 0.25);
  assert.equal(mesh1.material, origMat, "selected instance remains opaque after opacity update");
  assert.equal(assembly.ghostMaterial.opacity, 0.25, "ghostMaterial updates live to 25%");

  // Clear Ghost Others -> restores active X-ray state at 25%
  assembly.clearGhosting();
  assert.equal(mesh1.material.transparent, true);
  assert.equal(mesh1.material.opacity, 0.25);
  assert.equal(mesh2.material.opacity, 0.25);

  // Turn X-ray off -> restores original opaque materials with depthWrite=true
  assembly.setXray(false);
  assert.equal(mesh1.material, origMat);
  assert.equal(mesh2.material, origMat);
  assert.equal(mesh1.material.transparent, false);
  assert.equal(mesh1.material.depthWrite, true);
  assert.equal(assembly.edgesMaterial.opacity, 0.85);

  // clear() disposes cached X-ray clones cleanly
  assembly.setXray(true, 0.3);
  assert.equal(assembly._xrayMaterialCache.size, 1);
  assembly.clear();
  assert.equal(assembly._xrayMaterialCache.size, 0, "clear() disposes and empties cached X-ray materials");

  assembly.dispose();
});

test("isDefaultDisplaySettings flags any popover setting that differs from the default", () => {
  assert.equal(isDefaultDisplaySettings(null), true);
  assert.equal(isDefaultDisplaySettings({ ...DEFAULT_DISPLAY_SETTINGS, showGrid: true, xrayOpacity: 70 }), true);
  for (const change of [
    { backgroundPreset: "white" },
    { customBackground: "#223344" },
    { lightingPreset: "bright" },
    { edgeColor: "#ff5a36" },
    { creaseAngleDeg: 45 },
    { xrayEnabled: true },
    { renderMode: "hlr" },
  ]) {
    assert.equal(isDefaultDisplaySettings({ ...DEFAULT_DISPLAY_SETTINGS, ...change }), false, JSON.stringify(change));
  }
});

test("resolveEffectiveEdgeColor applies light fallback only for default dark edge on dark bg in HLR", () => {
  assert.equal(isDarkHexColor("#111214"), true);
  assert.equal(isDarkHexColor("#f2efe8"), false);
  assert.equal(isDarkHexColor("#ffffff"), false);

  // HLR + dark background + unmodified default dark edge -> light fallback
  assert.equal(
    resolveEffectiveEdgeColor(DEFAULT_DISPLAY_SETTINGS.edgeColor, "#111214", "hlr"),
    HLR_DARK_BG_EDGE_FALLBACK,
  );
  // HLR + light/white background + default dark edge -> keeps dark edge
  assert.equal(
    resolveEffectiveEdgeColor(DEFAULT_DISPLAY_SETTINGS.edgeColor, "#f2efe8", "hlr"),
    DEFAULT_DISPLAY_SETTINGS.edgeColor,
  );
  assert.equal(
    resolveEffectiveEdgeColor(DEFAULT_DISPLAY_SETTINGS.edgeColor, "#ffffff", "hlr"),
    DEFAULT_DISPLAY_SETTINGS.edgeColor,
  );
  // HLR + dark background + user custom edge color -> preserves custom color
  assert.equal(resolveEffectiveEdgeColor("#ff5a36", "#111214", "hlr"), "#ff5a36");
  // Shaded mode -> always keeps configured edge color
  assert.equal(
    resolveEffectiveEdgeColor(DEFAULT_DISPLAY_SETTINGS.edgeColor, "#111214", "shaded"),
    DEFAULT_DISPLAY_SETTINGS.edgeColor,
  );
});

test("AssemblyScene HLR swaps materials, syncs background, toggles transparent depth pass, and coexists with ghosting", async () => {
  const threeScene = new THREE.Scene();
  const assembly = new AssemblyScene(threeScene, { edgeThresholdAngle: 28 });

  const boxA = new THREE.BoxGeometry(10, 10, 10);
  const boxB = new THREE.BoxGeometry(6, 6, 6);
  const catalog = {
    resolvePart: (partNumber) => {
      if (partNumber === "PartA") return { getGeometry: async () => ({ geometry: boxA }) };
      if (partNumber === "PartB") return { getGeometry: async () => ({ geometry: boxB }) };
      return null;
    },
  };
  const doc = {
    instances: [
      {
        instance_name: "A.1",
        part_number: "PartA",
        placement_status: "placed",
        transform: [0, 0, 0, 1, 0, 0, 0],
      },
      {
        instance_name: "B.1",
        part_number: "PartB",
        placement_status: "placed",
        transform: [20, 0, 0, 1, 0, 0, 0],
      },
    ],
  };

  // Start with edges disabled to confirm HLR forces lazy edge build & visibility
  assembly.setEdges(false);
  await assembly.loadAssembly(doc, catalog, { autoFrame: false });

  const instA = assembly.getInstance("A.1");
  const instB = assembly.getInstance("B.1");
  const meshA = instA.children.find((c) => c.isMesh);
  const meshB = instB.children.find((c) => c.isMesh);
  const origMatA = meshA.material;
  const origMatB = meshB.material;

  // Enable HLR
  assembly.setHlrBackgroundColor("#f2efe8");
  assembly.setHiddenLineRemoved(true);
  assert.equal(assembly.hiddenLineRemoved, true);
  assert.equal(meshA.material, assembly.hlrMaterial);
  assert.equal(meshB.material, assembly.hlrMaterial);
  assert.equal(assembly.hlrMaterial.polygonOffset, true);
  assert.equal(`#${assembly.hlrMaterial.color.getHexString()}`, "#f2efe8");
  assert.equal(assembly.getOriginalMaterial(meshA), origMatA);

  // Lazy edges should build and be visible even though edgesEnabled === false
  await new Promise((r) => setTimeout(r, 30));
  const edgesA = instA.children.find((c) => c.name === "A.1__edges");
  assert.ok(edgesA, "HLR should trigger lazy crease-edge build");
  assert.equal(edgesA.visible, true);
  assert.ok(meshA.renderOrder < edgesA.renderOrder, "occluder mesh should draw before crease edges");

  // Transparent PNG depth prepass toggles colorWrite without losing depth occlusion
  assert.equal(assembly.hlrMaterial.colorWrite, true);
  assembly.setHlrTransparentPass(true);
  assert.equal(assembly.hlrMaterial.colorWrite, false);
  assembly.setHlrTransparentPass(false);
  assert.equal(assembly.hlrMaterial.colorWrite, true);

  // Newly added instance while HLR is active immediately uses hlrMaterial
  const entryA = assembly.geometryPool.get("PartA");
  const instC = assembly.addInstance(
    {
      instance_name: "A.2",
      part_number: "PartA",
      placement_status: "placed",
      transform: [40, 0, 0, 1, 0, 0, 0],
    },
    entryA,
  );
  const meshC = instC.children.find((c) => c.isMesh);
  assert.equal(meshC.material, assembly.hlrMaterial);
  assert.ok(assembly._hlrSavedMaterials.has(meshC));

  // Coexistence order 1: HLR on -> ghostOthers(A.1) -> clearGhosting() -> HLR off
  assembly.ghostOthers("A.1", true);
  assert.equal(meshA.material, assembly.hlrMaterial);
  assert.equal(meshB.material, assembly.ghostMaterial);
  assembly.clearGhosting();
  assert.equal(meshA.material, assembly.hlrMaterial);
  assert.equal(meshB.material, assembly.hlrMaterial);
  assembly.setHiddenLineRemoved(false);
  assert.equal(meshA.material, origMatA);
  assert.equal(meshB.material, origMatB);
  assert.equal(edgesA.visible, false, "edges return to user edgesEnabled=false after disabling HLR");

  // Coexistence order 2: ghostOthers(A.1) -> HLR on -> HLR off -> clearGhosting()
  assembly.ghostOthers("A.1", true);
  assert.equal(meshB.material, assembly.ghostMaterial);
  assembly.setHiddenLineRemoved(true);
  assert.equal(meshA.material, assembly.hlrMaterial);
  assert.equal(meshB.material, assembly.ghostMaterial);
  assembly.setHiddenLineRemoved(false);
  assert.equal(meshA.material, origMatA);
  assert.equal(meshB.material, assembly.ghostMaterial);
  assembly.clearGhosting();
  assert.equal(meshA.material, origMatA);
  assert.equal(meshB.material, origMatB);

  // clear() clears _hlrSavedMaterials
  assembly.setHiddenLineRemoved(true);
  assert.ok(assembly._hlrSavedMaterials.size > 0);
  assembly.clear();
  assert.equal(assembly._hlrSavedMaterials.size, 0);

  assembly.dispose();
});

test("syncDisplayControls reflects a persisted hidden-line mode on the toolbar button", () => {
  // Assembly loads never call refreshToggles, so the startup sync is what
  // keeps #hlr-toggle truthful after a reload with hidden line saved.
  const source = fs.readFileSync(new URL("../site/viewer/viewer.js", import.meta.url), "utf8");
  const start = source.indexOf("function syncDisplayControls()");
  const end = source.indexOf("function resetDisplaySettings()", start);
  assert.ok(start >= 0 && end > start, "syncDisplayControls must exist");
  for (const showHiddenLine of [true, false]) {
    const attrs = {};
    vm.runInNewContext(`${source.slice(start, end)}\nsyncDisplayControls();`, {
      document: {},
      displaySettings: { ...DEFAULT_DISPLAY_SETTINGS },
      showHiddenLine,
      showReferenceGrid: false,
      els: { hlrBtn: { setAttribute: (name, value) => { attrs[name] = value; } } },
      displayBgColorInput: null,
      displayEdgeColorInput: null,
      displayEdgeAngleInput: null,
      displayEdgeAngleValue: null,
      displayOpacityInput: null,
      displayOpacityValue: null,
      displayResetBtn: null,
    });
    assert.equal(attrs["aria-pressed"], String(showHiddenLine));
  }
});
