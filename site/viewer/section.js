/* Multi-axis X/Y/Z section-cut state, clipping-plane math, and URL sync.
   Pure ES module with zero external dependencies. */

export const SECTION_AXES = ["x", "y", "z"];
export const SLIDER_MIN = 0;
export const SLIDER_MAX = 1000;
export const SLIDER_MID = 500;
export const DEFAULT_CAP_COLOR = "#d47a4a";

export const AXIS_VECTORS = {
  x: [1, 0, 0],
  y: [0, 1, 0],
  z: [0, 0, 1],
};

function clamp(v, lo, hi) {
  return Math.min(Math.max(v, lo), hi);
}

/**
 * Normalizes a hex color string to lowercase `#rrggbb`, returning fallback if invalid.
 */
export function normalizeCapColor(value, fallback = DEFAULT_CAP_COLOR) {
  if (typeof value !== "string") return fallback;
  const trimmed = value.trim();
  const m = /^#?([0-9a-fA-F]{6})$/.exec(trimmed);
  if (!m) return fallback;
  return `#${m[1].toLowerCase()}`;
}

/**
 * Creates the default multi-axis section state.
 * X is enabled by default at midpoint (unflipped); Y and Z start disabled.
 * Solid caps start enabled; diagonal hatching starts disabled.
 */
export function createSectionState() {
  return {
    open: false,
    showPlanes: true,
    showCaps: true,
    showHatching: false,
    capColor: DEFAULT_CAP_COLOR,
    axes: {
      x: { enabled: true, flipped: false, slider: SLIDER_MID, offset: null },
      y: { enabled: false, flipped: false, slider: SLIDER_MID, offset: null },
      z: { enabled: false, flipped: false, slider: SLIDER_MID, offset: null },
    },
  };
}

/**
 * Resets all three axes to default midpoint offsets, unflipped direction,
 * default enablement (X active, Y/Z inactive), and default cap/hatching settings,
 * preserving panel open state.
 */
export function resetSectionState(state) {
  state.showCaps = true;
  state.showHatching = false;
  state.capColor = DEFAULT_CAP_COLOR;
  state.axes.x = { enabled: true, flipped: false, slider: SLIDER_MID, offset: null };
  state.axes.y = { enabled: false, flipped: false, slider: SLIDER_MID, offset: null };
  state.axes.z = { enabled: false, flipped: false, slider: SLIDER_MID, offset: null };
  return state;
}

/**
 * Converts a slider position in [0, 1000] to a model-unit coordinate along an axis.
 */
export function sliderToOffset(slider, centerCoord, radius) {
  const r = Math.max(Number(radius) || 0, 1e-6);
  const c = Number(centerCoord) || 0;
  const s = clamp(Number(slider), SLIDER_MIN, SLIDER_MAX);
  return c - r + (2 * r * s) / SLIDER_MAX;
}

/**
 * Converts a model-unit coordinate along an axis back to a slider integer in [0, 1000].
 */
export function offsetToSlider(offset, centerCoord, radius) {
  const r = Math.max(Number(radius) || 0, 1e-6);
  const c = Number(centerCoord) || 0;
  const raw = ((Number(offset) - (c - r)) / (2 * r)) * SLIDER_MAX;
  return Math.round(clamp(raw, SLIDER_MIN, SLIDER_MAX));
}

/**
 * Returns the effective model-unit offset for an axis given current fit bounds.
 */
export function resolveAxisOffset(axisState, axis, fit) {
  if (typeof axisState.offset === "number" && Number.isFinite(axisState.offset)) {
    return axisState.offset;
  }
  const c = fit && fit.center ? fit.center[axis] || 0 : 0;
  const r = fit ? fit.radius : 10;
  return sliderToOffset(axisState.slider, c, r);
}

/**
 * Formats a numeric offset for compact display in the numeric input.
 */
export function formatOffset(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return "0.0";
  const rounded = Math.abs(n) < 1e-9 ? 0 : Number(n.toFixed(2));
  return Object.is(rounded, -0) ? "0.0" : rounded.toFixed(Math.abs(rounded) >= 100 ? 1 : Math.abs(rounded * 10 - Math.round(rounded * 10)) < 1e-6 ? 1 : 2);
}

/**
 * Computes plane normal and constant for a single axis at a given offset.
 * Unflipped keeps geometry with coord <= offset (normal = -axis, constant = +offset).
 * Flipped keeps geometry with coord >= offset (normal = +axis, constant = -offset).
 */
export function computePlaneParams(axis, offset, flipped) {
  const vec = AXIS_VECTORS[axis];
  if (!vec) throw new Error(`Unknown section axis: ${axis}`);
  const sign = flipped ? 1 : -1;
  return {
    normal: [
      vec[0] ? vec[0] * sign : 0,
      vec[1] ? vec[1] * sign : 0,
      vec[2] ? vec[2] * sign : 0,
    ],
    constant: flipped ? -offset : offset,
    offset,
  };
}

/**
 * Builds active Three.js Plane objects (or plain descriptors if THREE is omitted)
 * for all enabled axes when the section panel is open.
 */
export function buildClippingPlanes(state, fit, THREE = null) {
  if (!state || !state.open) return [];
  const planes = [];
  for (const axis of SECTION_AXES) {
    const ax = state.axes[axis];
    if (!ax || !ax.enabled) continue;
    const offset = resolveAxisOffset(ax, axis, fit);
    const { normal, constant } = computePlaneParams(axis, offset, ax.flipped);
    if (THREE) {
      planes.push(new THREE.Plane(new THREE.Vector3(normal[0], normal[1], normal[2]), constant));
    } else {
      planes.push({ axis, normal, constant, offset, flipped: ax.flipped });
    }
  }
  return planes;
}

/**
 * Encodes active section planes for the `cut` URL query parameter.
 * Single unflipped axis with default cap/hatching settings produces legacy-identical `x:500`.
 * Flipped axes prefix `-` (e.g. `-x:580`); multiple axes are comma-separated (`-x:580,z:420`).
 * Non-default cap/hatching/color settings append `cap:0`, `hatch:1`, and/or `color:rrggbb`.
 */
export function encodeSectionCut(state) {
  if (!state || !state.open) return "";
  const parts = [];
  for (const axis of SECTION_AXES) {
    const ax = state.axes[axis];
    if (!ax || !ax.enabled) continue;
    const s = Math.round(clamp(Number(ax.slider), SLIDER_MIN, SLIDER_MAX));
    parts.push(`${ax.flipped ? "-" : ""}${axis}:${s}`);
  }
  if (parts.length === 0) return "";
  if (state.showCaps === false) {
    parts.push("cap:0");
  }
  if (state.showHatching === true) {
    parts.push("hatch:1");
  }
  const color = normalizeCapColor(state.capColor, DEFAULT_CAP_COLOR);
  if (color !== DEFAULT_CAP_COLOR) {
    parts.push(`color:${color.slice(1)}`);
  }
  return parts.join(",");
}

/**
 * Decodes a `cut` URL parameter into axis entries and optional cap/hatching settings.
 * Supports both legacy single-plane `x:500`, multi-axis `-x:580,z:420`, and optional
 * `cap:0|1`, `hatch:0|1`, `color:rrggbb` tokens.
 * Returns null if the parameter is empty, invalid, or contains no axis planes.
 */
export function decodeSectionCut(param) {
  if (!param || typeof param !== "string") return null;
  const tokens = param.split(",").map((t) => t.trim()).filter(Boolean);
  if (tokens.length === 0) return null;
  const parsed = {};
  let axisCount = 0;
  for (const token of tokens) {
    const axisMatch = /^(-)?([xyz]):(\d{1,4})$/.exec(token);
    if (axisMatch) {
      const flipped = Boolean(axisMatch[1]);
      const axis = axisMatch[2];
      const slider = Math.min(Number(axisMatch[3]), SLIDER_MAX);
      parsed[axis] = { enabled: true, flipped, slider, offset: null };
      axisCount += 1;
      continue;
    }
    const capMatch = /^cap:([01])$/.exec(token);
    if (capMatch) {
      parsed.showCaps = capMatch[1] === "1";
      continue;
    }
    const hatchMatch = /^hatch:([01])$/.exec(token);
    if (hatchMatch) {
      parsed.showHatching = hatchMatch[1] === "1";
      continue;
    }
    const colorMatch = /^color:([0-9a-fA-F]{6})$/.exec(token);
    if (colorMatch) {
      parsed.capColor = `#${colorMatch[1].toLowerCase()}`;
      continue;
    }
    return null;
  }
  if (axisCount === 0) return null;
  return parsed;
}

/**
 * Applies a decoded `cut` map (from decodeSectionCut) onto a section state.
 */
export function applyDecodedCut(state, decoded) {
  if (!decoded) return false;
  for (const axis of SECTION_AXES) {
    if (decoded[axis]) {
      state.axes[axis] = { ...decoded[axis] };
    } else {
      state.axes[axis] = { enabled: false, flipped: false, slider: SLIDER_MID, offset: null };
    }
  }
  state.showCaps = typeof decoded.showCaps === "boolean" ? decoded.showCaps : true;
  state.showHatching = typeof decoded.showHatching === "boolean" ? decoded.showHatching : false;
  state.capColor = typeof decoded.capColor === "string"
    ? normalizeCapColor(decoded.capColor, DEFAULT_CAP_COLOR)
    : DEFAULT_CAP_COLOR;
  state.open = true;
  return true;
}
