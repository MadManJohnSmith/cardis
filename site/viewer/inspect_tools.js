/* Pure, zero-DOM helpers for the viewer's section cut (flip + numeric offset +
   share-link serialization) and measure tool (world-space face normals,
   face-to-face angle, parallel-face distance, readout formatting).

   Node-testable over the pinned three.js module (tests/test_viewer_inspect_tools.mjs). */

import * as THREE from "./three.module.min.js";

export const PARALLEL_ANGLE_TOL_DEG = 0.5;

const AXES = {
  x: [1, 0, 0],
  y: [0, 1, 0],
  z: [0, 0, 1],
};

/**
 * Unit normal vector for a section axis ("x", "y", or "z").
 */
export function sectionAxisNormal(axisKey) {
  const coords = AXES[axisKey] || AXES.x;
  return new THREE.Vector3(coords[0], coords[1], coords[2]);
}

/**
 * Axis-aligned section bounds derived from the current model fit sphere.
 */
export function sectionBoundsForAxis(fit, axisKey) {
  const normal = sectionAxisNormal(axisKey);
  const center = (fit && fit.center) || new THREE.Vector3();
  const radius = Math.max(Number(fit && fit.radius) || 0, 1e-6);
  const c = normal.dot(center);
  return { normal, min: c - radius, max: c + radius, radius };
}

/**
 * Convert a 0..1000 section slider value to a coordinate in file units.
 */
export function sectionCoordFromSlider(fit, axisKey, sliderValue) {
  const { min, max } = sectionBoundsForAxis(fit, axisKey);
  const t = Math.min(1000, Math.max(0, Number(sliderValue) || 0)) / 1000;
  return min + (max - min) * t;
}

/**
 * Convert a coordinate in file units to a clamped 0..1000 slider integer.
 */
export function sectionSliderFromCoord(fit, axisKey, coord) {
  const { min, max } = sectionBoundsForAxis(fit, axisKey);
  const span = max - min;
  if (!(span > 0) || !Number.isFinite(coord)) return 500;
  const t = Math.min(1, Math.max(0, (coord - min) / span));
  return Math.round(t * 1000);
}

/**
 * Format a numeric section offset cleanly for <input type="number">.
 */
export function formatSectionOffset(coord) {
  if (!Number.isFinite(coord)) return "0";
  const rounded = Math.abs(coord) < 1e-9 ? 0 : Number(coord.toPrecision(6));
  return String(rounded);
}

/**
 * Configure a THREE.Plane for the given axis, coordinate, and flip state.
 * - Unflipped (false): keeps points where axis·p <= coord  ((-n)·p + coord >= 0)
 * - Flipped   (true):  keeps points where axis·p >= coord  ((+n)·p - coord >= 0)
 */
export function updateSectionPlane(plane, axisKey, coord, flipped = false) {
  const normal = sectionAxisNormal(axisKey);
  if (flipped) {
    plane.normal.copy(normal);
    plane.constant = -coord;
  } else {
    plane.normal.copy(normal).negate();
    plane.constant = coord;
  }
  return plane;
}

/**
 * Serialize section cut state for the `cut` URL query parameter.
 * Legacy format `x:500` is emitted when not flipped; `x:500:flip` when flipped.
 */
export function formatSectionCutParam(axisKey, sliderValue, flipped = false) {
  const axis = axisKey in AXES ? axisKey : "x";
  const slider = Math.round(Math.min(1000, Math.max(0, Number(sliderValue) || 0)));
  return flipped ? `${axis}:${slider}:flip` : `${axis}:${slider}`;
}

/**
 * Parse a `cut` query parameter (supports legacy `x:500` and flipped `x:500:flip`).
 */
export function parseSectionCutParam(raw) {
  const m = /^([xyz]):(\d{1,4})(?::(flip|1|-1))?$/i.exec(String(raw || "").trim());
  if (!m) return null;
  return {
    axis: m[1].toLowerCase(),
    slider: Math.min(Number(m[2]), 1000),
    flipped: Boolean(m[3]),
  };
}

/**
 * Compute the unit world-space face normal for a Three.js raycast hit,
 * transforming the local triangle normal by the hit object's normal matrix.
 * Returns null gracefully when face normal data is missing or degenerate.
 */
export function hitWorldNormal(hit) {
  if (!hit || !hit.face || !hit.face.normal || !hit.object) return null;
  const local = hit.face.normal;
  if (
    !Number.isFinite(local.x) ||
    !Number.isFinite(local.y) ||
    !Number.isFinite(local.z)
  ) {
    return null;
  }
  if (typeof hit.object.updateWorldMatrix === "function") {
    hit.object.updateWorldMatrix(true, false);
  }
  if (!hit.object.matrixWorld) return null;
  const normalMatrix = new THREE.Matrix3().getNormalMatrix(hit.object.matrixWorld);
  const world = new THREE.Vector3(local.x, local.y, local.z).applyMatrix3(normalMatrix);
  const len = world.length();
  if (!Number.isFinite(len) || len < 1e-12) return null;
  return world.divideScalar(len);
}

/**
 * Compute face-to-face angle (in degrees, [0, 180]) and, when the two faces are
 * parallel within `parallelTolDeg`, the perpendicular distance between the two
 * parallel planes. Returns null when either normal is missing or degenerate.
 */
export function computeFaceMeasurement(
  pointA,
  normalA,
  pointB,
  normalB,
  parallelTolDeg = PARALLEL_ANGLE_TOL_DEG,
) {
  if (!pointA || !pointB || !normalA || !normalB) return null;
  const nA = normalA.clone();
  const nB = normalB.clone();
  const lenA = nA.length();
  const lenB = nB.length();
  if (!(lenA > 1e-12) || !(lenB > 1e-12)) return null;
  nA.divideScalar(lenA);
  nB.divideScalar(lenB);

  const dot = Math.min(1, Math.max(-1, nA.dot(nB)));
  const angleDeg = (Math.acos(dot) * 180) / Math.PI;
  const parallel = Math.abs(dot) >= Math.cos((parallelTolDeg * Math.PI) / 180);

  let parallelDistance = null;
  if (parallel) {
    const avg = dot >= 0 ? nA.clone().add(nB) : nA.clone().sub(nB);
    const avgLen = avg.length();
    const axis = avgLen > 1e-12 ? avg.divideScalar(avgLen) : nA;
    const dx = pointB.x - pointA.x;
    const dy = pointB.y - pointA.y;
    const dz = pointB.z - pointA.z;
    parallelDistance = Math.abs(dx * axis.x + dy * axis.y + dz * axis.z);
  }

  return { angleDeg, parallel, parallelDistance };
}

/**
 * Format an angle in degrees cleanly (e.g. 90, 45.25, 0).
 */
export function formatAngleDeg(deg) {
  if (!Number.isFinite(deg)) return "0";
  const rounded = Math.round(deg * 100) / 100;
  return String(Math.abs(rounded) < 1e-9 ? 0 : rounded);
}

/**
 * Format the #measure-readout text, retaining the file-unit note and
 * optional exploded-view warning.
 */
export function formatMeasureReadout({ distance, delta, faceInfo, exploded, fmtLen }) {
  const parts = delta.map(fmtLen).join(" × ");
  let text = `distance ${fmtLen(distance)} (dx × dy × dz ${parts})`;
  if (faceInfo && Number.isFinite(faceInfo.angleDeg)) {
    text += ` · face angle ${formatAngleDeg(faceInfo.angleDeg)}°`;
    if (faceInfo.parallel && Number.isFinite(faceInfo.parallelDistance)) {
      text += ` · parallel-face distance ${fmtLen(faceInfo.parallelDistance)}`;
    }
  }
  text += " (file units, most likely mm)";
  if (exploded) {
    text += "; the exploded view moves parts apart, so set it to 0 to measure between parts";
  }
  return text;
}
