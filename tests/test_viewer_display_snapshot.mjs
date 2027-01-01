import test from "node:test";
import assert from "node:assert/strict";
import * as THREE from "../site/viewer/three.module.min.js";
import { AssemblyScene } from "../site/viewer/assembly_scene.js";
import {
  DEFAULT_DISPLAY_SETTINGS,
  DISPLAY_STORAGE_KEY,
  MAX_SNAPSHOT_DIM,
  THEME_BG_COLORS,
  applyAspectLock,
  clampCreaseAngle,
  clampSnapshotDimensions,
  computePreviewDimensions,
  computeSnapshotLimits,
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
  });
  assert.equal(saved, true);
  assert.ok(store.has(DISPLAY_STORAGE_KEY));
  assert.deepEqual(loadDisplaySettings(mockStorage), {
    backgroundPreset: "light",
    customBackground: "#334455",
    lightingPreset: "bright",
    edgeColor: "#223344",
    creaseAngleDeg: 42,
  });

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

test("isDefaultDisplaySettings detects defaults and flags any single setting divergence", () => {
  assert.equal(isDefaultDisplaySettings(DEFAULT_DISPLAY_SETTINGS), true);
  assert.equal(isDefaultDisplaySettings({ ...DEFAULT_DISPLAY_SETTINGS }), true);
  assert.equal(isDefaultDisplaySettings(null), true);
  assert.equal(isDefaultDisplaySettings(undefined), true);
  assert.equal(
    isDefaultDisplaySettings({
      ...DEFAULT_DISPLAY_SETTINGS,
      customBackground: "#111214",
      edgeColor: "#1C1D20",
    }),
    true,
  );

  assert.equal(isDefaultDisplaySettings({ ...DEFAULT_DISPLAY_SETTINGS, backgroundPreset: "white" }), false);
  assert.equal(isDefaultDisplaySettings({ ...DEFAULT_DISPLAY_SETTINGS, backgroundPreset: "custom" }), false);
  assert.equal(isDefaultDisplaySettings({ ...DEFAULT_DISPLAY_SETTINGS, customBackground: "#223344" }), false);
  assert.equal(isDefaultDisplaySettings({ ...DEFAULT_DISPLAY_SETTINGS, lightingPreset: "bright" }), false);
  assert.equal(isDefaultDisplaySettings({ ...DEFAULT_DISPLAY_SETTINGS, edgeColor: "#ff5a36" }), false);
  assert.equal(isDefaultDisplaySettings({ ...DEFAULT_DISPLAY_SETTINGS, creaseAngleDeg: 45 }), false);
});

test("custom snapshot background color resolution normalizes hex and falls back to active theme", () => {
  assert.equal(resolveBackgroundColor("custom", " #0A1B2C ", "dark"), "#0a1b2c");
  assert.equal(resolveBackgroundColor("custom", "#FFFFFF", "light"), "#ffffff");
  assert.equal(resolveBackgroundColor("custom", "", "dark"), THEME_BG_COLORS.dark);
  assert.equal(resolveBackgroundColor("custom", "#123", "light"), THEME_BG_COLORS.light);
  assert.equal(resolveBackgroundColor("white", "#0a1b2c", "dark"), "#ffffff");
  assert.equal(resolveBackgroundColor("theme", "#0a1b2c", "light"), THEME_BG_COLORS.light);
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
