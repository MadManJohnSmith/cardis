/* Unit tests for theme-synced canvas background and snapshot export helpers
   (site/viewer/snapshot.js). Pure ES module — zero npm dependencies.
   Run via: node --test tests/test_viewer_snapshot.mjs */

import assert from "node:assert/strict";
import test from "node:test";
import {
  DARK_BG_HEX,
  LIGHT_BG_HEX,
  SNAPSHOT_PRESETS,
  buildSnapshotFilename,
  hexToInt,
  normalizeHexColor,
  resolveCanvasBackground,
  resolveSnapshotDimensions,
  resolveSnapshotFormat,
  resolveThemeMode,
} from "../site/viewer/snapshot.js";

test("resolveThemeMode honors explicit data-theme over system preference", () => {
  assert.equal(resolveThemeMode("light", false), "light");
  assert.equal(resolveThemeMode("dark", true), "dark");
  assert.equal(resolveThemeMode(null, true), "light");
  assert.equal(resolveThemeMode(null, false), "dark");
  assert.equal(resolveThemeMode("", true), "light");
});

test("normalizeHexColor expands shorthand and falls back on invalid values", () => {
  assert.equal(normalizeHexColor("#ABC"), "#aabbcc");
  assert.equal(normalizeHexColor("  #ECE8DF "), "#ece8df");
  assert.equal(normalizeHexColor("not-a-color", DARK_BG_HEX), DARK_BG_HEX);
  assert.equal(normalizeHexColor(null, LIGHT_BG_HEX), LIGHT_BG_HEX);
  assert.equal(hexToInt("#111214"), 0x111214);
  assert.equal(hexToInt("#ece8df"), 0xece8df);
});

test("resolveCanvasBackground syncs with site theme unless custom is active", () => {
  const autoDark = resolveCanvasBackground({ preset: "auto", dataTheme: "dark", prefersLight: true });
  assert.deepEqual(autoDark, {
    preset: "auto",
    mode: "dark",
    hex: DARK_BG_HEX,
    colorInt: 0x111214,
  });

  const autoLight = resolveCanvasBackground({ preset: "auto", dataTheme: "light", prefersLight: false });
  assert.deepEqual(autoLight, {
    preset: "auto",
    mode: "light",
    hex: LIGHT_BG_HEX,
    colorInt: 0xece8df,
  });

  const systemLight = resolveCanvasBackground({ preset: "auto", dataTheme: null, prefersLight: true });
  assert.equal(systemLight.mode, "light");
  assert.equal(systemLight.hex, LIGHT_BG_HEX);

  const explicitLight = resolveCanvasBackground({ preset: "light", dataTheme: "dark", prefersLight: false });
  assert.equal(explicitLight.preset, "light");
  assert.equal(explicitLight.mode, "light");
  assert.equal(explicitLight.hex, LIGHT_BG_HEX);

  const custom = resolveCanvasBackground({
    preset: "custom",
    customColor: "#336699",
    dataTheme: "light",
    prefersLight: true,
  });
  assert.deepEqual(custom, {
    preset: "custom",
    mode: "custom",
    hex: "#336699",
    colorInt: 0x336699,
  });
});

test("resolveSnapshotDimensions resolves presets and clamps to maxSize", () => {
  assert.deepEqual(
    resolveSnapshotDimensions({ presetId: "current", currentWidth: 800, currentHeight: 420 }),
    { presetId: "current", width: 800, height: 420, clamped: false },
  );
  assert.deepEqual(
    resolveSnapshotDimensions({ presetId: "1280x720", currentWidth: 640, currentHeight: 420 }),
    { presetId: "1280x720", width: 1280, height: 720, clamped: false },
  );
  assert.deepEqual(
    resolveSnapshotDimensions({ presetId: "1920x1080", currentWidth: 640, currentHeight: 420 }),
    { presetId: "1920x1080", width: 1920, height: 1080, clamped: false },
  );
  assert.deepEqual(
    resolveSnapshotDimensions({ presetId: "2560x1440", currentWidth: 640, currentHeight: 420 }),
    { presetId: "2560x1440", width: 2560, height: 1440, clamped: false },
  );

  // Proportional clamping when WebGL MAX_RENDERBUFFER_SIZE is smaller than preset.
  const clamped = resolveSnapshotDimensions({
    presetId: "2560x1440",
    maxSize: 1280,
  });
  assert.deepEqual(clamped, {
    presetId: "2560x1440",
    width: 1280,
    height: 720,
    clamped: true,
  });

  // Unknown preset falls back to current canvas dimensions.
  const fallback = resolveSnapshotDimensions({
    presetId: "unknown-preset",
    currentWidth: 640,
    currentHeight: 420,
  });
  assert.equal(fallback.presetId, "current");
  assert.equal(fallback.width, 640);
  assert.equal(fallback.height, 420);
  assert.ok(SNAPSHOT_PRESETS["1920x1080"]);
});

test("resolveSnapshotFormat enforces PNG/JPG rules and disables alpha for JPG", () => {
  const pngOpaque = resolveSnapshotFormat({ format: "png", transparent: false });
  assert.equal(pngOpaque.id, "png");
  assert.equal(pngOpaque.mime, "image/png");
  assert.equal(pngOpaque.ext, "png");
  assert.equal(pngOpaque.supportsAlpha, true);
  assert.equal(pngOpaque.transparent, false);

  const pngAlpha = resolveSnapshotFormat({ format: "png", transparent: true });
  assert.equal(pngAlpha.transparent, true);

  const jpg = resolveSnapshotFormat({ format: "jpg", transparent: true });
  assert.equal(jpg.id, "jpg");
  assert.equal(jpg.mime, "image/jpeg");
  assert.equal(jpg.ext, "jpg");
  assert.equal(jpg.supportsAlpha, false);
  assert.equal(jpg.transparent, false);

  const jpegAlias = resolveSnapshotFormat({ format: "JPEG", transparent: true });
  assert.equal(jpegAlias.id, "jpg");
  assert.equal(jpegAlias.transparent, false);

  const unknownFallback = resolveSnapshotFormat({ format: "bmp", transparent: true });
  assert.equal(unknownFallback.id, "png");
  assert.equal(unknownFallback.transparent, true);
});

test("buildSnapshotFilename replaces extension and handles missing names", () => {
  assert.equal(buildSnapshotFilename("bracket.CATPart", "png"), "bracket.png");
  assert.equal(buildSnapshotFilename("bracket.CATPart", "jpg"), "bracket.jpg");
  assert.equal(buildSnapshotFilename(null, "png"), "cardis-view.png");
  assert.equal(buildSnapshotFilename("", "jpg"), "cardis-view.jpg");
});
