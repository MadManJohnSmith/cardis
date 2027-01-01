/* Pure display-settings and snapshot-export helpers for the CARDIS 3D viewer.
   Zero DOM or Three.js dependencies so both viewer.js and Node unit tests
   can import and verify the exact same contracts. */

export const DISPLAY_STORAGE_KEY = "cardis-viewer-display";
export const MAX_SNAPSHOT_DIM = 4096;

export const THEME_BG_COLORS = Object.freeze({
  dark: "#111214",
  light: "#f2efe8",
});

export const BACKGROUND_PRESETS = Object.freeze({
  theme: null, // resolved dynamically from active light/dark theme
  dark: "#111214",
  light: "#f2efe8",
  white: "#ffffff",
  custom: null,
});

export const LIGHTING_PRESETS = Object.freeze({
  default: Object.freeze({ hemiIntensity: 1.5, keyIntensity: 1.8 }),
  bright: Object.freeze({ hemiIntensity: 2.1, keyIntensity: 2.4 }),
  soft: Object.freeze({ hemiIntensity: 1.9, keyIntensity: 1.0 }),
});

export const ENV_PRESETS = Object.freeze({
  off: "off",
  studio: "studio",
  softbox: "softbox",
  outdoor: "outdoor",
});

export const MATCAP_PRESETS = Object.freeze({
  none: "none",
  clay: "clay",
  chrome: "chrome",
  zebra: "zebra",
});

export const SNAPSHOT_PRESETS = Object.freeze({
  current: null,
  "1280x720": Object.freeze({ width: 1280, height: 720 }),
  "1920x1080": Object.freeze({ width: 1920, height: 1080 }),
  "2560x1440": Object.freeze({ width: 2560, height: 1440 }),
  custom: null,
});

export const DEFAULT_DISPLAY_SETTINGS = Object.freeze({
  backgroundPreset: "theme",
  customBackground: "#111214",
  lightingPreset: "default",
  envPreset: "studio",
  envIntensity: 1.0,
  matcapPreset: "none",
  edgeColor: "#1c1d20",
  creaseAngleDeg: 28,
});

const HEX_COLOR_RE = /^#[0-9a-f]{6}$/i;

/**
 * Resolves the active site theme ("light" or "dark") from the html[data-theme]
 * attribute and the browser's prefers-color-scheme media query.
 *
 * @param {string|null|undefined} dataThemeAttr
 * @param {boolean} prefersLight
 * @returns {"light"|"dark"}
 */
export function resolveThemeName(dataThemeAttr, prefersLight = false) {
  if (dataThemeAttr === "light" || dataThemeAttr === "dark") {
    return dataThemeAttr;
  }
  return prefersLight ? "light" : "dark";
}

/**
 * Normalizes a 6-digit hex color string or returns the fallback.
 *
 * @param {unknown} value
 * @param {string} [fallback="#111214"]
 * @returns {string}
 */
export function sanitizeHexColor(value, fallback = "#111214") {
  if (typeof value === "string") {
    const trimmed = value.trim();
    if (HEX_COLOR_RE.test(trimmed)) {
      return trimmed.toLowerCase();
    }
  }
  return fallback;
}

/**
 * Resolves a viewport background hex color for the chosen preset and theme.
 *
 * @param {string} preset
 * @param {string} customColor
 * @param {"light"|"dark"} themeName
 * @returns {string}
 */
export function resolveBackgroundColor(preset, customColor, themeName = "dark") {
  if (preset === "dark") return BACKGROUND_PRESETS.dark;
  if (preset === "light") return BACKGROUND_PRESETS.light;
  if (preset === "white") return BACKGROUND_PRESETS.white;
  if (preset === "custom") {
    return sanitizeHexColor(customColor, THEME_BG_COLORS[themeName === "light" ? "light" : "dark"]);
  }
  return themeName === "light" ? THEME_BG_COLORS.light : THEME_BG_COLORS.dark;
}

/**
 * Resolves HemisphereLight and DirectionalLight intensities for a lighting preset.
 *
 * @param {string} presetName
 * @returns {{ hemiIntensity: number, keyIntensity: number }}
 */
export function resolveLightingPreset(presetName) {
  return LIGHTING_PRESETS[presetName] || LIGHTING_PRESETS.default;
}

/**
 * Clamps a crease angle threshold to the integer range [0, 90].
 *
 * @param {unknown} value
 * @param {number} [fallback=28]
 * @returns {number}
 */
export function clampCreaseAngle(value, fallback = DEFAULT_DISPLAY_SETTINGS.creaseAngleDeg) {
  const n = Number(value);
  if (!Number.isFinite(n)) return fallback;
  return Math.max(0, Math.min(90, Math.round(n)));
}

/**
 * Clamps an environment intensity multiplier to [0.0, 2.0] with 0.1 precision.
 *
 * @param {unknown} value
 * @param {number} [fallback=1.0]
 * @returns {number}
 */
export function clampEnvIntensity(value, fallback = DEFAULT_DISPLAY_SETTINGS.envIntensity) {
  const n = Number(value);
  if (!Number.isFinite(n)) return fallback;
  const clamped = Math.max(0, Math.min(2, n));
  return Math.round(clamped * 10) / 10;
}

/**
 * Validates and fills missing fields in a persisted display settings object.
 *
 * @param {unknown} raw
 * @returns {{
 *   backgroundPreset: string,
 *   customBackground: string,
 *   lightingPreset: string,
 *   envPreset: string,
 *   envIntensity: number,
 *   matcapPreset: string,
 *   edgeColor: string,
 *   creaseAngleDeg: number,
 * }}
 */
export function normalizeDisplaySettings(raw) {
  const src = raw && typeof raw === "object" ? raw : {};
  const backgroundPreset = Object.prototype.hasOwnProperty.call(BACKGROUND_PRESETS, src.backgroundPreset)
    ? src.backgroundPreset
    : DEFAULT_DISPLAY_SETTINGS.backgroundPreset;
  const lightingPreset = Object.prototype.hasOwnProperty.call(LIGHTING_PRESETS, src.lightingPreset)
    ? src.lightingPreset
    : DEFAULT_DISPLAY_SETTINGS.lightingPreset;
  const envPreset = Object.prototype.hasOwnProperty.call(ENV_PRESETS, src.envPreset)
    ? src.envPreset
    : DEFAULT_DISPLAY_SETTINGS.envPreset;
  const matcapPreset = Object.prototype.hasOwnProperty.call(MATCAP_PRESETS, src.matcapPreset)
    ? src.matcapPreset
    : DEFAULT_DISPLAY_SETTINGS.matcapPreset;
  return {
    backgroundPreset,
    customBackground: sanitizeHexColor(src.customBackground, DEFAULT_DISPLAY_SETTINGS.customBackground),
    lightingPreset,
    envPreset,
    envIntensity: clampEnvIntensity(src.envIntensity, DEFAULT_DISPLAY_SETTINGS.envIntensity),
    matcapPreset,
    edgeColor: sanitizeHexColor(src.edgeColor, DEFAULT_DISPLAY_SETTINGS.edgeColor),
    creaseAngleDeg: clampCreaseAngle(src.creaseAngleDeg, DEFAULT_DISPLAY_SETTINGS.creaseAngleDeg),
  };
}

/**
 * Safely loads persisted display settings from a Storage-like object.
 *
 * @param {{ getItem?: (k: string) => string|null }|null|undefined} storage
 * @returns {ReturnType<typeof normalizeDisplaySettings>}
 */
export function loadDisplaySettings(storage) {
  try {
    if (!storage || typeof storage.getItem !== "function") {
      return normalizeDisplaySettings(null);
    }
    const raw = storage.getItem(DISPLAY_STORAGE_KEY);
    if (!raw) return normalizeDisplaySettings(null);
    return normalizeDisplaySettings(JSON.parse(raw));
  } catch {
    return normalizeDisplaySettings(null);
  }
}

/**
 * Safely persists display settings to a Storage-like object.
 *
 * @param {{ setItem?: (k: string, v: string) => void }|null|undefined} storage
 * @param {object} settings
 * @returns {boolean}
 */
export function saveDisplaySettings(storage, settings) {
  try {
    if (!storage || typeof storage.setItem !== "function") return false;
    storage.setItem(DISPLAY_STORAGE_KEY, JSON.stringify(normalizeDisplaySettings(settings)));
    return true;
  } catch {
    return false;
  }
}

/**
 * Computes the maximum safe snapshot dimension given WebGL limits, capped at 4096.
 *
 * @param {{ maxRenderbufferSize?: number, maxViewportWidth?: number, maxViewportHeight?: number }|null|undefined} limits
 * @returns {{ maxWidth: number, maxHeight: number }}
 */
export function computeSnapshotLimits(limits) {
  const cap = (v) => (Number.isFinite(v) && v >= 1 ? Math.min(MAX_SNAPSHOT_DIM, Math.floor(v)) : MAX_SNAPSHOT_DIM);
  const rb = cap(limits && limits.maxRenderbufferSize);
  const vw = cap(limits && limits.maxViewportWidth);
  const vh = cap(limits && limits.maxViewportHeight);
  return {
    maxWidth: Math.max(1, Math.min(rb, vw)),
    maxHeight: Math.max(1, Math.min(rb, vh)),
  };
}

/**
 * Clamps snapshot width and height to [1, WebGL limits] (capped at 4096).
 *
 * @param {unknown} width
 * @param {unknown} height
 * @param {{ maxRenderbufferSize?: number, maxViewportWidth?: number, maxViewportHeight?: number }|null|undefined} limits
 * @param {{ width?: number, height?: number }} [fallback]
 * @returns {{ width: number, height: number }}
 */
export function clampSnapshotDimensions(width, height, limits = null, fallback = { width: 1280, height: 720 }) {
  const { maxWidth, maxHeight } = computeSnapshotLimits(limits);
  const fw = Number.isFinite(fallback && fallback.width) && fallback.width >= 1 ? Math.round(fallback.width) : 1280;
  const fh = Number.isFinite(fallback && fallback.height) && fallback.height >= 1 ? Math.round(fallback.height) : 720;
  const wRaw = Number(width);
  const hRaw = Number(height);
  const w = Number.isFinite(wRaw) && wRaw >= 1 ? Math.round(wRaw) : fw;
  const h = Number.isFinite(hRaw) && hRaw >= 1 ? Math.round(hRaw) : fh;
  return {
    width: Math.max(1, Math.min(maxWidth, w)),
    height: Math.max(1, Math.min(maxHeight, h)),
  };
}

/**
 * Computes linked width/height when aspect-ratio lock is active.
 *
 * @param {"width"|"height"} changedAxis
 * @param {unknown} rawValue
 * @param {number} aspectRatio width / height
 * @param {{ maxRenderbufferSize?: number, maxViewportWidth?: number, maxViewportHeight?: number }|null|undefined} limits
 * @returns {{ width: number, height: number }}
 */
export function applyAspectLock(changedAxis, rawValue, aspectRatio, limits = null) {
  const ratio = Number.isFinite(aspectRatio) && aspectRatio > 0 ? aspectRatio : 16 / 9;
  const { maxWidth, maxHeight } = computeSnapshotLimits(limits);
  const n = Number(rawValue);
  const primary = Number.isFinite(n) && n >= 1 ? Math.round(n) : 1;

  if (changedAxis === "height") {
    let h = Math.max(1, Math.min(maxHeight, primary));
    let w = Math.max(1, Math.round(h * ratio));
    if (w > maxWidth) {
      w = maxWidth;
      h = Math.max(1, Math.min(maxHeight, Math.round(w / ratio)));
    }
    return { width: w, height: h };
  }

  let w = Math.max(1, Math.min(maxWidth, primary));
  let h = Math.max(1, Math.round(w / ratio));
  if (h > maxHeight) {
    h = maxHeight;
    w = Math.max(1, Math.min(maxWidth, Math.round(h * ratio)));
  }
  return { width: w, height: h };
}

/**
 * Computes a fast preview resolution preserving the target snapshot's aspect ratio.
 *
 * @param {number} targetWidth
 * @param {number} targetHeight
 * @param {number} [maxPreviewDim=640]
 * @returns {{ width: number, height: number }}
 */
export function computePreviewDimensions(targetWidth, targetHeight, maxPreviewDim = 640) {
  const w = Math.max(1, Math.round(Number(targetWidth) || 640));
  const h = Math.max(1, Math.round(Number(targetHeight) || 400));
  const cap = Math.max(64, Math.round(Number(maxPreviewDim) || 640));
  const scale = Math.min(1, cap / Math.max(w, h));
  return {
    width: Math.max(1, Math.round(w * scale)),
    height: Math.max(1, Math.round(h * scale)),
  };
}

/**
 * Formats the snapshot preview caption line.
 *
 * @param {number} width
 * @param {number} height
 * @param {boolean} transparent
 * @returns {string}
 */
export function formatSnapshotCaption(width, height, transparent) {
  return `${width} × ${height} · PNG · ${transparent ? "Transparent" : "Opaque"}`;
}
