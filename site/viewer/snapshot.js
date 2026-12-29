/* Theme-synced canvas background and offscreen snapshot export helpers.
   Pure ES module with zero DOM or Three.js dependencies so it can be unit
   tested directly under Node (tests/test_viewer_snapshot.mjs). */

export const DARK_BG_HEX = "#111214";
export const LIGHT_BG_HEX = "#ece8df";
export const DEFAULT_CUSTOM_BG_HEX = "#ffffff";
export const DEFAULT_MAX_RENDERBUFFER_SIZE = 4096;

export const SNAPSHOT_PRESETS = Object.freeze({
  current: Object.freeze({ id: "current", label: "Current", width: null, height: null }),
  "1280x720": Object.freeze({ id: "1280x720", label: "1280 × 720", width: 1280, height: 720 }),
  "1920x1080": Object.freeze({ id: "1920x1080", label: "1920 × 1080", width: 1920, height: 1080 }),
  "2560x1440": Object.freeze({ id: "2560x1440", label: "2560 × 1440", width: 2560, height: 1440 }),
});

export const SNAPSHOT_FORMATS = Object.freeze({
  png: Object.freeze({ id: "png", mime: "image/png", ext: "png", supportsAlpha: true, quality: undefined }),
  jpg: Object.freeze({ id: "jpg", mime: "image/jpeg", ext: "jpg", supportsAlpha: false, quality: 0.92 }),
});

export function resolveThemeMode(dataTheme, prefersLight) {
  if (dataTheme === "light") return "light";
  if (dataTheme === "dark") return "dark";
  return prefersLight ? "light" : "dark";
}

export function normalizeHexColor(value, fallback = DARK_BG_HEX) {
  if (typeof value !== "string") return fallback;
  const trimmed = value.trim().toLowerCase();
  if (/^#[0-9a-f]{6}$/.test(trimmed)) return trimmed;
  if (/^#[0-9a-f]{3}$/.test(trimmed)) {
    return `#${trimmed[1]}${trimmed[1]}${trimmed[2]}${trimmed[2]}${trimmed[3]}${trimmed[3]}`;
  }
  return fallback;
}

export function hexToInt(hex) {
  const normalized = normalizeHexColor(hex, DARK_BG_HEX);
  return Number.parseInt(normalized.slice(1), 16);
}

export function resolveCanvasBackground({
  preset = "auto",
  customColor = DEFAULT_CUSTOM_BG_HEX,
  dataTheme = null,
  prefersLight = false,
} = {}) {
  const themeMode = resolveThemeMode(dataTheme, prefersLight);
  if (preset === "custom") {
    const hex = normalizeHexColor(customColor, themeMode === "light" ? LIGHT_BG_HEX : DARK_BG_HEX);
    return { preset: "custom", mode: "custom", hex, colorInt: hexToInt(hex) };
  }
  const effectiveMode = preset === "light" || preset === "dark" ? preset : themeMode;
  const hex = effectiveMode === "light" ? LIGHT_BG_HEX : DARK_BG_HEX;
  return {
    preset: preset === "light" || preset === "dark" ? preset : "auto",
    mode: effectiveMode,
    hex,
    colorInt: hexToInt(hex),
  };
}

export function resolveSnapshotDimensions({
  presetId = "current",
  currentWidth = 640,
  currentHeight = 420,
  maxSize = DEFAULT_MAX_RENDERBUFFER_SIZE,
} = {}) {
  const preset = SNAPSHOT_PRESETS[presetId] || SNAPSHOT_PRESETS.current;
  let width = preset.width != null ? preset.width : Math.round(Number(currentWidth) || 640);
  let height = preset.height != null ? preset.height : Math.round(Number(currentHeight) || 420);
  width = Math.max(1, Math.round(width));
  height = Math.max(1, Math.round(height));

  const limit = Number.isFinite(maxSize) && maxSize >= 1 ? Math.floor(maxSize) : DEFAULT_MAX_RENDERBUFFER_SIZE;
  let clamped = false;
  if (width > limit || height > limit) {
    const scale = limit / Math.max(width, height);
    width = Math.max(1, Math.floor(width * scale));
    height = Math.max(1, Math.floor(height * scale));
    clamped = true;
  }

  return { presetId: preset.id, width, height, clamped };
}

export function resolveSnapshotFormat({ format = "png", transparent = false } = {}) {
  const key = String(format || "png").toLowerCase();
  const entry = key === "jpg" || key === "jpeg" ? SNAPSHOT_FORMATS.jpg : SNAPSHOT_FORMATS.png;
  return {
    id: entry.id,
    mime: entry.mime,
    ext: entry.ext,
    quality: entry.quality,
    supportsAlpha: entry.supportsAlpha,
    transparent: entry.supportsAlpha ? Boolean(transparent) : false,
  };
}

export function buildSnapshotFilename(fileName, ext = "png") {
  const cleanExt = ext === "jpg" ? "jpg" : "png";
  const base = (fileName || "cardis-view").replace(/\.[^.]+$/, "") || "cardis-view";
  return `${base}.${cleanExt}`;
}
