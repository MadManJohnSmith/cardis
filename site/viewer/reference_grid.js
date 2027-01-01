/* Pure 3D reference grid helper for the CARDIS web viewer.
   Zero DOM dependencies so both viewer.js and Node unit tests can import
   and verify spacing, plane orientation, and background contrast directly. */

import * as THREE from "./three.module.min.js";

export const DEFAULT_GRID_RADIUS = 10;

const HEX_COLOR_RE = /^#([0-9a-f]{6})$/i;

function normalizeMode(mode) {
  return mode === "assembly" ? "assembly" : "part";
}

function roundCleanDecimal(value) {
  if (!Number.isFinite(value) || value === 0) return 0;
  return Number(value.toPrecision(12));
}

/**
 * Computes relative sRGB luminance in [0, 1] for a 6-digit hex color string.
 * Falls back to dark background (#111214) if the input is invalid.
 *
 * @param {string} backgroundHex
 * @returns {number}
 */
export function computeHexLuminance(backgroundHex) {
  const match = typeof backgroundHex === "string" ? HEX_COLOR_RE.exec(backgroundHex.trim()) : null;
  const hex = match ? match[1] : "111214";
  const r = parseInt(hex.slice(0, 2), 16) / 255;
  const g = parseInt(hex.slice(2, 4), 16) / 255;
  const b = parseInt(hex.slice(4, 6), 16) / 255;
  const toLinear = (c) => (c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4));
  return 0.2126 * toLinear(r) + 0.7152 * toLinear(g) + 0.0722 * toLinear(b);
}

/**
 * Selects major, minor, and center-axis grid line colors and opacities from the
 * resolved background color luminance so grid lines stay legible on dark, light,
 * white, and custom backgrounds without obscuring model geometry.
 *
 * @param {string} [backgroundHex="#111214"]
 * @returns {{
 *   tone: "dark"|"light",
 *   luminance: number,
 *   centerColor: string,
 *   majorColor: string,
 *   minorColor: string,
 *   majorOpacity: number,
 *   minorOpacity: number,
 * }}
 */
export function resolveGridColors(backgroundHex = "#111214") {
  const luminance = computeHexLuminance(backgroundHex);
  if (luminance >= 0.35) {
    return {
      tone: "light",
      luminance,
      centerColor: "#6d727a",
      majorColor: "#9499a1",
      minorColor: "#cbc8c0",
      majorOpacity: 0.72,
      minorOpacity: 0.52,
    };
  }
  return {
    tone: "dark",
    luminance,
    centerColor: "#7c8799",
    majorColor: "#545d6b",
    minorColor: "#2d333d",
    majorOpacity: 0.68,
    minorOpacity: 0.48,
  };
}

/**
 * Computes clean decimal (1-2-5 × 10^n) grid spacing and extent from a model
 * bounding sphere radius. Uses DEFAULT_GRID_RADIUS (10) when radius is missing
 * or degenerate.
 *
 * @param {number} [radius=DEFAULT_GRID_RADIUS]
 * @returns {{
 *   radius: number,
 *   majorStep: number,
 *   minorStep: number,
 *   subdivisions: number,
 *   majorDivisions: number,
 *   minorDivisions: number,
 *   size: number,
 * }}
 */
export function computeGridSpec(radius = DEFAULT_GRID_RADIUS) {
  const safeRadius = Number.isFinite(radius) && radius > 0 ? radius : DEFAULT_GRID_RADIUS;
  const rawStep = safeRadius * 0.5;
  const exponent = Math.floor(Math.log10(rawStep));
  const base = Math.pow(10, exponent);
  const fraction = rawStep / base;

  let nice = 10;
  if (fraction <= 1.5) nice = 1;
  else if (fraction <= 3.5) nice = 2;
  else if (fraction <= 7.5) nice = 5;

  const majorStep = roundCleanDecimal(nice * base);
  const subdivisions = nice === 2 ? 4 : 5;
  const minorStep = roundCleanDecimal(majorStep / subdivisions);
  const halfMajorCells = Math.max(4, Math.ceil((safeRadius * 2.5) / majorStep));
  const majorDivisions = halfMajorCells * 2;
  const minorDivisions = majorDivisions * subdivisions;
  const size = roundCleanDecimal(majorStep * majorDivisions);

  return {
    radius: safeRadius,
    majorStep,
    minorStep,
    subdivisions,
    majorDivisions,
    minorDivisions,
    size,
  };
}

function configureGridHelperMaterial(gridHelper, opacity) {
  const mats = Array.isArray(gridHelper.material) ? gridHelper.material : [gridHelper.material];
  for (const mat of mats) {
    if (!mat) continue;
    mat.transparent = true;
    mat.opacity = opacity;
    mat.depthWrite = false;
  }
}

/**
 * Creates an auto-scaled 3D reference grid group aligned to the active up-axis:
 * - Part Mode (Z-up): lies on the XY plane (z = 0, rotation.x = +pi/2)
 * - Assembly Mode (Y-up): lies on the XZ plane (y = 0, rotation.x = 0)
 *
 * Uses THREE.GridHelper (LineSegments, not Mesh) so raycast picking in
 * firstVisibleHit ignores it and model bounds remain unchanged.
 *
 * @param {number} [radius=DEFAULT_GRID_RADIUS]
 * @param {"part"|"assembly"} [mode="part"]
 * @param {string} [backgroundHex="#111214"]
 * @returns {THREE.Group}
 */
export function createReferenceGridGroup(
  radius = DEFAULT_GRID_RADIUS,
  mode = "part",
  backgroundHex = "#111214",
) {
  const safeMode = normalizeMode(mode);
  const spec = computeGridSpec(radius);
  const colors = resolveGridColors(backgroundHex);

  const group = new THREE.Group();
  group.name = "reference-grid";
  group.userData = {
    mode: safeMode,
    plane: safeMode === "assembly" ? "XZ" : "XY",
    upAxis: safeMode === "assembly" ? [0, 1, 0] : [0, 0, 1],
    radius: spec.radius,
    size: spec.size,
    majorStep: spec.majorStep,
    minorStep: spec.minorStep,
    subdivisions: spec.subdivisions,
    majorDivisions: spec.majorDivisions,
    minorDivisions: spec.minorDivisions,
    colors,
  };

  const minorGrid = new THREE.GridHelper(
    spec.size,
    spec.minorDivisions,
    colors.minorColor,
    colors.minorColor,
  );
  minorGrid.name = "reference-grid-minor";
  minorGrid.renderOrder = 0;
  configureGridHelperMaterial(minorGrid, colors.minorOpacity);
  group.add(minorGrid);

  const majorGrid = new THREE.GridHelper(
    spec.size,
    spec.majorDivisions,
    colors.centerColor,
    colors.majorColor,
  );
  majorGrid.name = "reference-grid-major";
  majorGrid.renderOrder = 1;
  configureGridHelperMaterial(majorGrid, colors.majorOpacity);
  group.add(majorGrid);

  // THREE.GridHelper lies in the XZ plane by default (Y-up, Assembly Mode).
  // Rotating +pi/2 around X aligns it with the XY plane (Z-up, Part Mode).
  group.rotation.x = safeMode === "assembly" ? 0 : Math.PI / 2;
  group.updateMatrixWorld(true);

  return group;
}
