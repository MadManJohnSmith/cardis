/* Client-side mesh metrology helpers for the CARDIS 3D viewer.
   Pure ES module over the pinned three.js module — zero external
   dependencies, zero DOM access at import time, directly testable under
   Node (`node --test tests/test_viewer_measure.mjs`).

   CATIA V5 .CATPart files record no explicit unit metadata
   (payload-blocks §5.3), and across the measured corpus coordinates read
   as millimetres (geometry.md GE-P4). All unit conversions here scale
   from assumed millimetre file units and label the assumption explicitly. */

import * as THREE from "./three.module.min.js";

export const MEASURE_MODES = ["distance", "angle", "parallel"];

export const UNITS = {
  mm: { id: "mm", label: "mm", factorFromMm: 1 },
  cm: { id: "cm", label: "cm", factorFromMm: 0.1 },
  in: { id: "in", label: "in", factorFromMm: 1 / 25.4 },
};

export const PARALLEL_TOLERANCE_DEG = 2.0;

export const EXPLODED_VIEW_WARNING =
  "; the exploded view moves parts apart, so set it to 0 to measure between parts";

export function normalizeUnit(unit) {
  return Object.prototype.hasOwnProperty.call(UNITS, unit) ? unit : "mm";
}

export function convertLength(valueMm, unit = "mm") {
  const u = UNITS[normalizeUnit(unit)];
  return valueMm * u.factorFromMm;
}

export function formatNumber(v, sigFigs = 5) {
  if (!Number.isFinite(v)) return "0";
  const rounded = Math.abs(v) < 1e-12 ? 0 : Number(v.toPrecision(sigFigs));
  return rounded.toLocaleString("en-US", { maximumFractionDigits: 6 });
}

export function formatLength(valueMm, unit = "mm") {
  const u = normalizeUnit(unit);
  return `${formatNumber(convertLength(valueMm, u))} ${u}`;
}

export function formatAngle(deg) {
  if (!Number.isFinite(deg)) return "0.0°";
  return `${deg.toFixed(1)}°`;
}

export function unitAssumptionNote(unit = "mm") {
  const u = normalizeUnit(unit);
  return u === "mm"
    ? "Assumed file units: mm"
    : "Converted from assumed file units: mm";
}

export function formatSizeReadout(bbox, unit = "mm") {
  if (!bbox || !bbox.min || !bbox.max) return "";
  const u = normalizeUnit(unit);
  const dims = bbox.max
    .map((v, i) => Number(convertLength(v - bbox.min[i], u).toPrecision(4)))
    .join(" × ");
  return u === "mm"
    ? `size ${dims} mm (assumed file units: mm)`
    : `size ${dims} ${u} (converted from assumed mm)`;
}

/**
 * Transform a raycast hit's triangle face normal into a unit world-space
 * vector, accounting for object rotations and non-uniform transforms
 * (such as the assembly R_X(-pi/2) basis matrix).
 */
export function worldFaceNormal(hit) {
  if (!hit || !hit.face || !hit.face.normal || !hit.object) return null;
  const normal = hit.face.normal.clone();
  if (hit.object.matrixWorld) {
    const normalMatrix = new THREE.Matrix3().getNormalMatrix(hit.object.matrixWorld);
    normal.applyMatrix3(normalMatrix);
  }
  const len = normal.length();
  if (!Number.isFinite(len) || len < 1e-12) return null;
  return normal.divideScalar(len);
}

/**
 * Straight-line distance and axis deltas between two 3D points in raw
 * file units (assumed mm).
 */
export function computeDistance(p1, p2) {
  const dx = Math.abs(p2.x - p1.x);
  const dy = Math.abs(p2.y - p1.y);
  const dz = Math.abs(p2.z - p1.z);
  const distance = Math.hypot(dx, dy, dz);
  return { distance, dx, dy, dz };
}

/**
 * Dihedral angle in degrees [0, 180] between two world-space face normals.
 */
export function computeFaceAngle(n1, n2) {
  const a = n1.clone().normalize();
  const b = n2.clone().normalize();
  const dot = Math.min(1, Math.max(-1, a.dot(b)));
  return Math.acos(dot) * (180 / Math.PI);
}

/**
 * Perpendicular plane-to-plane clearance between two faces defined by
 * (p1, n1) and (p2, n2) in world space.
 *
 * Returns `{ parallel: false, deviationDeg, toleranceDeg }` when the
 * normals deviate from parallel/anti-parallel by more than `toleranceDeg`.
 */
export function computeParallelClearance(
  p1,
  n1,
  p2,
  n2,
  toleranceDeg = PARALLEL_TOLERANCE_DEG,
) {
  const a = n1.clone().normalize();
  const b = n2.clone().normalize();
  const dot = Math.min(1, Math.max(-1, a.dot(b)));
  const deviationDeg = Math.acos(Math.min(1, Math.abs(dot))) * (180 / Math.PI);
  if (deviationDeg > toleranceDeg) {
    return { parallel: false, deviationDeg, toleranceDeg };
  }
  // Average aligned normals so tiny tessellation wobble is symmetric
  // regardless of which face the engineer clicked first.
  const bAligned = dot < 0 ? b.clone().negate() : b.clone();
  const avg = a.clone().add(bAligned);
  const axis = avg.lengthSq() > 1e-12 ? avg.normalize() : a.clone();
  const delta = new THREE.Vector3().subVectors(p2, p1);
  const signedDist = delta.dot(axis);
  const distance = Math.abs(signedDist);
  const projectedPoint = p1.clone().addScaledVector(axis, signedDist);
  return {
    parallel: true,
    distance,
    deviationDeg,
    axis,
    projectedPoint,
  };
}

/**
 * Human-readable monospace summary line for a stored measurement record.
 */
export function formatMeasurementRow(entry, unit = "mm") {
  const u = normalizeUnit(unit);
  const warn = entry.exploded ? EXPLODED_VIEW_WARNING : "";
  if (entry.type === "distance") {
    const dist = formatLength(entry.distanceMm, u);
    const dx = formatNumber(convertLength(entry.dxMm, u));
    const dy = formatNumber(convertLength(entry.dyMm, u));
    const dz = formatNumber(convertLength(entry.dzMm, u));
    return `Distance · ${dist} (dx ${dx} × dy ${dy} × dz ${dz})${warn}`;
  }
  if (entry.type === "angle") {
    return `Face angle · ${formatAngle(entry.angleDeg)} (2 faces)`;
  }
  if (entry.type === "parallel") {
    const dist = formatLength(entry.distanceMm, u);
    return `Parallel faces · ${dist} (clearance)${warn}`;
  }
  return "";
}

/**
 * Live status prompt for the active measurement mode and pick step.
 */
export function measurePrompt(mode, step) {
  if (mode === "angle") {
    return step === 0
      ? "Face angle: click or press Enter/Space on the 3D view for a first face"
      : "Face angle: click or press Enter/Space for a second face (Esc cancels)";
  }
  if (mode === "parallel") {
    return step === 0
      ? "Parallel faces: click or press Enter/Space on the 3D view for a first face"
      : "Parallel faces: click or press Enter/Space for a second parallel face (Esc cancels)";
  }
  return step === 0
    ? "Distance: click or press Enter/Space on the 3D view for a first point"
    : "Distance: click or press Enter/Space for a second point (Esc cancels)";
}

export const RETICLE_STEP_COARSE = 0.05;
export const RETICLE_STEP_FINE = 0.01;
export const RETICLE_NDC_LIMIT = 0.98;

/**
 * Compute the next clamped reticle NDC position for an Arrow key press,
 * or null if the key is not an Arrow key.
 */
export function nudgeReticleNdc(ndc, key, fine = false) {
  const step = fine ? RETICLE_STEP_FINE : RETICLE_STEP_COARSE;
  let dx = 0;
  let dy = 0;
  switch (key) {
    case "ArrowLeft":
      dx = -step;
      break;
    case "ArrowRight":
      dx = step;
      break;
    case "ArrowUp":
      dy = step;
      break;
    case "ArrowDown":
      dy = -step;
      break;
    default:
      return null;
  }
  const clamp = (v) => Math.max(-RETICLE_NDC_LIMIT, Math.min(RETICLE_NDC_LIMIT, v));
  return {
    x: clamp((ndc?.x ?? 0) + dx),
    y: clamp((ndc?.y ?? 0) + dy),
  };
}

/**
 * Format a concise live-region status message describing what is under
 * the keyboard reticle (part name and coordinates on hit, or miss).
 */
export function formatReticleStatus(hitInfo, unit = "mm") {
  if (!hitInfo || !hitInfo.point) {
    return "Reticle off model";
  }
  const u = normalizeUnit(unit);
  const x = formatNumber(convertLength(hitInfo.point.x, u), 4);
  const y = formatNumber(convertLength(hitInfo.point.y, u), 4);
  const z = formatNumber(convertLength(hitInfo.point.z, u), 4);
  const label = hitInfo.partName ? `Reticle on ${hitInfo.partName}` : "Reticle on model";
  return `${label} (${x}, ${y}, ${z} ${u})`;
}

/**
 * Build a unique accessible label for a measurement row's remove button.
 */
export function formatRemoveMeasurementLabel(index, summary) {
  return `Remove measurement ${index}: ${summary}`;
}

/**
 * Determine where focus should move after removing a measurement row at
 * `removedIndex` from `entries` (after the item has been spliced out).
 */
export function nextMeasureFocusTarget(entries, removedIndex) {
  if (!Array.isArray(entries) || entries.length === 0) {
    return { type: "toggle" };
  }
  const targetIdx = Math.min(Math.max(removedIndex, 0), entries.length - 1);
  return { type: "select", id: entries[targetIdx].id };
}
