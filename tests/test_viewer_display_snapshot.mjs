import test from "node:test";
import assert from "node:assert/strict";
import * as THREE from "../site/viewer/three.module.min.js";
import { AssemblyScene } from "../site/viewer/assembly_scene.js";
import {
  DEFAULT_DISPLAY_SETTINGS,
  DISPLAY_STORAGE_KEY,
  HLR_DARK_BG_EDGE_FALLBACK,
  MAX_SNAPSHOT_DIM,
  RENDER_MODES,
  THEME_BG_COLORS,
  applyAspectLock,
  clampCreaseAngle,
  clampSnapshotDimensions,
  computePreviewDimensions,
  computeSnapshotLimits,
  formatSnapshotCaption,
  isDarkHexColor,
  loadDisplaySettings,
  normalizeDisplaySettings,
  resolveBackgroundColor,
  resolveEffectiveEdgeColor,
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
  });
  assert.equal(saved, true);
  assert.ok(store.has(DISPLAY_STORAGE_KEY));
  assert.deepEqual(loadDisplaySettings(mockStorage), {
    backgroundPreset: "light",
    customBackground: "#334455",
    lightingPreset: "bright",
    edgeColor: "#223344",
    creaseAngleDeg: 42,
    renderMode: "shaded",
  });

  // Persist and reload renderMode: "hlr"
  assert.equal(
    saveDisplaySettings(mockStorage, {
      ...DEFAULT_DISPLAY_SETTINGS,
      renderMode: RENDER_MODES.hlr,
    }),
    true,
  );
  assert.equal(loadDisplaySettings(mockStorage).renderMode, "hlr");

  // Unknown or missing renderMode falls back safely to "shaded"
  assert.equal(normalizeDisplaySettings({ renderMode: "wireframe" }).renderMode, "shaded");
  assert.equal(normalizeDisplaySettings({}).renderMode, "shaded");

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

  assert.deepEqual(normalizeDisplaySettings({ backgroundPreset: "bogus", creaseAngleDeg: 500 }), {
    ...DEFAULT_DISPLAY_SETTINGS,
    creaseAngleDeg: 90,
  });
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
