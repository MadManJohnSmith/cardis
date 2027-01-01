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
      ? "Face angle: click a first face on the model"
      : "Face angle: now click a second face";
  }
  if (mode === "parallel") {
    return step === 0
      ? "Parallel faces: click a first face on the model"
      : "Parallel faces: now click a second parallel face";
  }
  return step === 0
    ? "Distance: click a first point on the model"
    : "Distance: now click a second point";
}

/**
 * Resolves a second-click pick against an existing pendingPick.
 * Preserves pendingPick (clearPending: false) when Parallel faces mode
 * rejects a non-parallel second face, and clears it only on commit.
 */
export function resolveMeasurePick(
  pendingPick,
  point,
  normal,
  mode,
  isExploded = false,
  toleranceDeg = PARALLEL_TOLERANCE_DEG,
) {
  if (!pendingPick) {
    return {
      committed: false,
      clearPending: false,
      nextPendingPick: { point, normal },
      entry: null,
      error: null,
    };
  }

  if (mode === "distance") {
    const { distance, dx, dy, dz } = computeDistance(pendingPick.point, point);
    return {
      committed: true,
      clearPending: true,
      nextPendingPick: null,
      entry: {
        type: "distance",
        p1: pendingPick.point,
        p2: point,
        distanceMm: distance,
        dxMm: dx,
        dyMm: dy,
        dzMm: dz,
        exploded: Boolean(isExploded),
      },
      error: null,
    };
  }

  if (mode === "angle") {
    const angleDeg = computeFaceAngle(pendingPick.normal, normal);
    return {
      committed: true,
      clearPending: true,
      nextPendingPick: null,
      entry: {
        type: "angle",
        p1: pendingPick.point,
        p2: point,
        n1: pendingPick.normal,
        n2: normal,
        angleDeg,
      },
      error: null,
    };
  }

  if (mode === "parallel") {
    const res = computeParallelClearance(
      pendingPick.point,
      pendingPick.normal,
      point,
      normal,
      toleranceDeg,
    );
    if (!res.parallel) {
      return {
        committed: false,
        clearPending: false,
        nextPendingPick: pendingPick,
        entry: null,
        error: `Faces are not parallel (${res.deviationDeg.toFixed(1)}° apart; max ${res.toleranceDeg.toFixed(1)}°). Select two parallel faces.`,
        deviationDeg: res.deviationDeg,
        toleranceDeg: res.toleranceDeg,
      };
    }
    return {
      committed: true,
      clearPending: true,
      nextPendingPick: null,
      entry: {
        type: "parallel",
        p1: pendingPick.point,
        p2: point,
        n1: pendingPick.normal,
        n2: normal,
        projectedPoint: res.projectedPoint,
        distanceMm: res.distance,
        exploded: Boolean(isExploded),
      },
      error: null,
    };
  }

  return {
    committed: false,
    clearPending: false,
    nextPendingPick: pendingPick,
    entry: null,
    error: null,
  };
}
