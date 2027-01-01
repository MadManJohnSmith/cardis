import test from "node:test";
import assert from "node:assert/strict";
import * as THREE from "../site/viewer/three.module.min.js";
import { AssemblyScene } from "../site/viewer/assembly_scene.js";
import {
  DEFAULT_DISPLAY_SETTINGS,
  DISPLAY_STORAGE_KEY,
  ENV_PRESETS,
  MATCAP_PRESETS,
  MAX_SNAPSHOT_DIM,
  THEME_BG_COLORS,
  applyAspectLock,
  clampCreaseAngle,
  clampEnvIntensity,
  clampSnapshotDimensions,
  computePreviewDimensions,
  computeSnapshotLimits,
  formatSnapshotCaption,
  loadDisplaySettings,
  normalizeDisplaySettings,
  resolveBackgroundColor,
  resolveLightingPreset,
  resolveThemeName,
  sanitizeHexColor,
  saveDisplaySettings,
} from "../site/viewer/display_snapshot.js";
import {
  MATCAP_SIZE,
  buildEnvironmentScene,
  createMatcapTexture,
  createShadingEnvironmentManager,
  fillMatcapPixels,
} from "../site/viewer/shading_env.js";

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
    envPreset: "outdoor",
    envIntensity: 1.6,
    matcapPreset: "zebra",
    edgeColor: "#223344",
    creaseAngleDeg: 42,
  });
  assert.equal(saved, true);
  assert.ok(store.has(DISPLAY_STORAGE_KEY));
  assert.deepEqual(loadDisplaySettings(mockStorage), {
    backgroundPreset: "light",
    customBackground: "#334455",
    lightingPreset: "bright",
    envPreset: "outdoor",
    envIntensity: 1.6,
    matcapPreset: "zebra",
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

test("envPreset, envIntensity, and matcapPreset normalize and clamp cleanly", () => {
  assert.deepEqual(Object.keys(ENV_PRESETS), ["off", "studio", "softbox", "outdoor"]);
  assert.deepEqual(Object.keys(MATCAP_PRESETS), ["none", "clay", "chrome", "zebra"]);
  assert.equal(DEFAULT_DISPLAY_SETTINGS.envPreset, "studio");
  assert.equal(DEFAULT_DISPLAY_SETTINGS.envIntensity, 1.0);
  assert.equal(DEFAULT_DISPLAY_SETTINGS.matcapPreset, "none");

  assert.equal(clampEnvIntensity(1.24), 1.2);
  assert.equal(clampEnvIntensity(-0.5), 0);
  assert.equal(clampEnvIntensity(3.5), 2);
  assert.equal(clampEnvIntensity("bad", 1.0), 1.0);

  const normalized = normalizeDisplaySettings({
    envPreset: "invalid-env",
    envIntensity: 99,
    matcapPreset: "invalid-matcap",
  });
  assert.equal(normalized.envPreset, DEFAULT_DISPLAY_SETTINGS.envPreset);
  assert.equal(normalized.envIntensity, 2.0);
  assert.equal(normalized.matcapPreset, DEFAULT_DISPLAY_SETTINGS.matcapPreset);
});

test("shading_env generates procedural environments and 256x256 MatCap textures", () => {
  assert.equal(MATCAP_SIZE, 256);
  assert.equal(buildEnvironmentScene("off"), null);
  assert.equal(buildEnvironmentScene("bogus"), null);
  for (const preset of ["studio", "softbox", "outdoor"]) {
    const envScene = buildEnvironmentScene(preset);
    assert.ok(envScene && envScene.isScene, `${preset} should return a THREE.Scene`);
    assert.ok(envScene.children.length >= 2, `${preset} scene should contain procedural light cards/domes`);
  }

  assert.equal(createMatcapTexture("none"), null);
  assert.equal(createMatcapTexture("bogus"), null);

  const samples = new Map();
  for (const preset of ["clay", "chrome", "zebra"]) {
    const buf = new Uint8ClampedArray(64 * 64 * 4);
    fillMatcapPixels(preset, 64, buf);
    let minLuma = 255;
    let maxLuma = 0;
    for (let i = 0; i < buf.length; i += 4) {
      assert.equal(buf[i + 3], 255);
      const luma = 0.299 * buf[i] + 0.587 * buf[i + 1] + 0.114 * buf[i + 2];
      if (luma < minLuma) minLuma = luma;
      if (luma > maxLuma) maxLuma = luma;
    }
    assert.ok(maxLuma - minLuma > 60, `${preset} MatCap should have visible tonal contrast`);
    samples.set(preset, buf);

    const tex = createMatcapTexture(preset);
    assert.ok(tex, `${preset} should create a Three.js texture`);
    assert.equal(tex.image.width, MATCAP_SIZE);
    assert.equal(tex.image.height, MATCAP_SIZE);
    tex.dispose();
  }

  // Zebra should exhibit strong dark-to-bright stripe contrast
  let zebraDark = 0;
  let zebraLight = 0;
  const zBuf = samples.get("zebra");
  for (let i = 0; i < zBuf.length; i += 4) {
    if (zBuf[i] < 60) zebraDark += 1;
    if (zBuf[i] > 200) zebraLight += 1;
  }
  assert.ok(zebraDark > 400 && zebraLight > 400, "zebra MatCap should contain alternating dark and light bands");

  // Manager disposes previous MatCap textures cleanly when switching presets
  const manager = createShadingEnvironmentManager(null);
  const t1 = manager.getMatcapTexture("clay");
  let t1Disposed = false;
  const origDispose = t1.dispose.bind(t1);
  t1.dispose = () => {
    t1Disposed = true;
    origDispose();
  };
  const t2 = manager.getMatcapTexture("chrome");
  assert.equal(t1Disposed, true, "switching MatCap preset should dispose previous texture");
  assert.ok(t2 && t2 !== t1);
  assert.equal(manager.getMatcapTexture("none"), null);
  manager.dispose();
});

test("AssemblyScene preserves ghostMaterial, wireframe, flatShading, and DoubleSide across MatCap switches", async () => {
  const threeScene = new THREE.Scene();
  const assembly = new AssemblyScene(threeScene, { edgeThresholdAngle: 28 });

  const boxA = new THREE.BoxGeometry(10, 10, 10);
  const boxB = new THREE.BoxGeometry(10, 10, 10);
  const catalog = {
    resolvePart: (partNumber) => {
      if (partNumber === "PartA") return { getGeometry: async () => ({ geometry: boxA }) };
      if (partNumber === "PartB") return { getGeometry: async () => ({ geometry: boxB }) };
      return null;
    },
  };
  const doc = {
    instances: [
      { instance_name: "A.1", part_number: "PartA", placement_status: "placed", transform: [0, 0, 0, 1, 0, 0, 0] },
      { instance_name: "B.1", part_number: "PartB", placement_status: "placed", transform: [20, 0, 0, 1, 0, 0, 0] },
    ],
  };
  await assembly.loadAssembly(doc, catalog, { autoFrame: false });

  const meshA = assembly.getInstance("A.1").children.find((c) => c.isMesh);
  const meshB = assembly.getInstance("B.1").children.find((c) => c.isMesh);
  const origMatA = meshA.material;
  const origMatB = meshB.material;

  // Adjust envMapIntensity in real time without recreating geometry
  assembly.setEnvMapIntensity(1.7);
  assert.equal(origMatA.envMapIntensity, 1.7);
  assert.equal(meshA.geometry, boxA);

  // Enable wireframe, flatShading, and Ghost Others (A.1 solid, B.1 ghosted)
  assembly.setWireframe(true);
  assembly.setFlatShading(true);
  assembly.ghostOthers("A.1", true);
  assert.equal(meshA.material, origMatA);
  assert.equal(meshB.material, assembly.ghostMaterial);

  // Switch to Zebra MatCap while ghosting is active
  const zebraTex = createMatcapTexture("zebra", 32);
  assembly.setMatcapTexture(zebraTex);
  assert.ok(meshA.material instanceof THREE.MeshMatcapMaterial);
  assert.equal(meshA.material.wireframe, true);
  assert.equal(meshA.material.flatShading, true);
  assert.equal(meshA.material.side, THREE.DoubleSide);
  assert.equal(meshB.material, assembly.ghostMaterial, "ghosted instance must stay translucent in MatCap mode");
  assert.equal(assembly.getPbrMaterial(meshB), origMatB);

  // Clear ghosting while in MatCap -> B.1 should reveal MatCap material
  assembly.clearGhosting();
  assert.ok(meshB.material instanceof THREE.MeshMatcapMaterial);

  // Re-enable ghosting, then return to PBR -> A.1 restores origMatA, B.1 stays ghosted
  assembly.ghostOthers("A.1", true);
  assembly.setMatcapTexture(null);
  assert.equal(meshA.material, origMatA);
  assert.equal(meshA.material.wireframe, true);
  assert.equal(meshA.material.flatShading, true);
  assert.equal(meshA.material.envMapIntensity, 1.7);
  assert.equal(meshB.material, assembly.ghostMaterial);

  // Clear ghosting in PBR -> B.1 restores origMatB
  assembly.clearGhosting();
  assert.equal(meshB.material, origMatB);

  zebraTex.dispose();
  assembly.dispose();
});
