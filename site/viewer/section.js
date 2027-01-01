/* Multi-axis X/Y/Z section-cut state, clipping-plane math, and URL sync.
   Pure ES module with zero external dependencies. */

import { convertLength, normalizeUnit } from "./measure.js";

export const SECTION_AXES = ["x", "y", "z"];
export const SLIDER_MIN = 0;
export const SLIDER_MAX = 1000;
export const SLIDER_MID = 500;

export const AXIS_VECTORS = {
  x: [1, 0, 0],
  y: [0, 1, 0],
  z: [0, 0, 1],
};

function clamp(v, lo, hi) {
  return Math.min(Math.max(v, lo), hi);
}

/**
 * Creates the default multi-axis section state.
 * X is enabled by default at midpoint (unflipped); Y and Z start disabled.
 */
export function createSectionState() {
  return {
    open: false,
    showPlanes: true,
    axes: {
      x: { enabled: true, flipped: false, slider: SLIDER_MID, offset: null },
      y: { enabled: false, flipped: false, slider: SLIDER_MID, offset: null },
      z: { enabled: false, flipped: false, slider: SLIDER_MID, offset: null },
    },
  };
}

/**
 * Resets all three axes to default midpoint offsets, unflipped direction,
 * default enablement (X active, Y/Z inactive), and restores visible plane
 * guides, while preserving panel open state.
 */
export function resetSectionState(state) {
  state.showPlanes = true;
  state.axes.x = { enabled: true, flipped: false, slider: SLIDER_MID, offset: null };
  state.axes.y = { enabled: false, flipped: false, slider: SLIDER_MID, offset: null };
  state.axes.z = { enabled: false, flipped: false, slider: SLIDER_MID, offset: null };
  return state;
}

/**
 * Converts an internal model-unit offset (assumed mm) to the active display unit.
 */
export function offsetToDisplayUnit(offsetMm, unit = "mm") {
  const n = Number(offsetMm);
  if (!Number.isFinite(n)) return 0;
  return convertLength(n, normalizeUnit(unit));
}

/**
 * Converts a numeric offset entered in the active display unit back to canonical model units (mm).
 */
export function displayUnitToOffset(displayValue, unit = "mm") {
  const n = Number(displayValue);
  if (!Number.isFinite(n)) return 0;
  const factor = convertLength(1, normalizeUnit(unit));
  return n / factor;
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

const SECTION_UNIT_MM = {
  mm: 1,
  cm: 10,
  in: 25.4,
};

function mmPerSectionUnit(unit) {
  return Object.prototype.hasOwnProperty.call(SECTION_UNIT_MM, unit) ? SECTION_UNIT_MM[unit] : 1;
}

/**
 * Converts an internal file-unit (assumed mm) section offset into the active display unit.
 */
export function mmToDisplayOffset(mmValue, unit = "mm") {
  const n = Number(mmValue);
  if (!Number.isFinite(n)) return 0;
  return n / mmPerSectionUnit(unit);
}

/**
 * Converts a user-entered section offset in the active display unit back into internal assumed mm.
 */
export function displayOffsetToMm(displayValue, unit = "mm") {
  const n = Number(displayValue);
  if (!Number.isFinite(n)) return 0;
  return n * mmPerSectionUnit(unit);
}

/**
 * Formats an internal assumed-mm section offset in the active display unit.
 */
export function formatSectionOffset(mmValue, unit = "mm") {
  return formatOffset(mmToDisplayOffset(mmValue, unit));
}

/**
 * Formats a model-unit section offset with units for slider aria-valuetext.
 */
export function formatSectionValueText(value, unit = "mm") {
  const formatted = formatOffset(value);
  const suffix = typeof unit === "string" ? unit.trim() : "";
  return suffix ? `${formatted} ${suffix}` : formatted;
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

function formatUrlOffset(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return null;
  const cleaned = Math.abs(n) < 1e-12 ? 0 : Number(n.toFixed(6));
  return Object.is(cleaned, -0) ? "0" : String(cleaned);
}

/**
 * Encodes active section planes for the `cut` URL query parameter.
 * Single unflipped axis produces legacy-identical `x:500`.
 * Flipped axes prefix `-` (e.g. `-x:580`); multiple axes are comma-separated (`-x:580,z:420`).
 * When an axis has an exact numeric `offset`, appends `@<offset>` (e.g. `x:573@14.5`).
 */
export function encodeSectionCut(state) {
  if (!state || !state.open) return "";
  const parts = [];
  for (const axis of SECTION_AXES) {
    const ax = state.axes[axis];
    if (!ax || !ax.enabled) continue;
    const s = Math.round(clamp(Number(ax.slider), SLIDER_MIN, SLIDER_MAX));
    const exact = typeof ax.offset === "number" && Number.isFinite(ax.offset)
      ? formatUrlOffset(ax.offset)
      : null;
    parts.push(`${ax.flipped ? "-" : ""}${axis}:${s}${exact !== null ? `@${exact}` : ""}`);
  }
  return parts.join(",");
}

/**
 * Decodes a `cut` URL parameter into axis entries.
 * Supports legacy tick-only tokens (`x:500`, `-x:580,z:420`) and exact-offset
 * tokens (`x:573@14.5`, `-y:250@-150.25`).
 * Returns null if the parameter is empty or invalid.
 */
export function decodeSectionCut(param) {
  if (!param || typeof param !== "string") return null;
  const tokens = param.split(",").map((t) => t.trim()).filter(Boolean);
  if (tokens.length === 0) return null;
  const parsed = {};
  for (const token of tokens) {
    const m = /^(-)?([xyz]):(\d{1,4})(?:@(-?\d+(?:\.\d+)?))?$/.exec(token);
    if (!m) return null;
    const flipped = Boolean(m[1]);
    const axis = m[2];
    const slider = Math.min(Number(m[3]), SLIDER_MAX);
    let offset = null;
    if (m[4] !== undefined) {
      const parsedOffset = Number(m[4]);
      if (!Number.isFinite(parsedOffset)) return null;
      offset = Object.is(parsedOffset, -0) ? 0 : parsedOffset;
    }
    parsed[axis] = { enabled: true, flipped, slider, offset };
  }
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
  state.open = true;
  return true;
}
