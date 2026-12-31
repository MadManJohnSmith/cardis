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
 * Compact on-canvas badge label for a stored measurement record.
 */
export function formatMeasurementBadge(entry, unit = "mm") {
  if (!entry) return "";
  const u = normalizeUnit(unit);
  if (entry.type === "distance") {
    return formatLength(entry.distanceMm, u);
  }
  if (entry.type === "angle") {
    return formatAngle(entry.angleDeg);
  }
  if (entry.type === "parallel") {
    return formatLength(entry.distanceMm, u);
  }
  return "";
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

function formatCsvNumber(v, sigFigs = 5) {
  if (!Number.isFinite(v)) return "0";
  const rounded = Math.abs(v) < 1e-12 ? 0 : Number(v.toPrecision(sigFigs));
  return String(rounded);
}

function csvEscape(value) {
  const str = String(value ?? "");
  if (/[",\r\n]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

/**
 * Plain-text summary of all saved measurements for clipboard copy.
 */
export function formatMeasurementsText(entries, unit = "mm") {
  if (!Array.isArray(entries) || entries.length === 0) return "";
  const u = normalizeUnit(unit);
  return entries
    .map((entry, idx) => `${idx + 1}. ${formatMeasurementRow(entry, u)}`)
    .filter((line) => line.length > 0)
    .join("\n");
}

/**
 * RFC-4180 CSV table of saved measurements with type, value, unit,
 * axis deltas, and exploded status.
 */
export function formatMeasurementsCsv(entries, unit = "mm") {
  const u = normalizeUnit(unit);
  const header = "index,type,value,unit,dx,dy,dz,exploded";
  if (!Array.isArray(entries) || entries.length === 0) return header;
  const rows = [header];
  entries.forEach((entry, idx) => {
    if (!entry) return;
    const index = String(idx + 1);
    const exploded = entry.exploded ? "true" : "false";
    if (entry.type === "distance") {
      rows.push(
        [
          index,
          "distance",
          formatCsvNumber(convertLength(entry.distanceMm, u)),
          u,
          formatCsvNumber(convertLength(entry.dxMm, u)),
          formatCsvNumber(convertLength(entry.dyMm, u)),
          formatCsvNumber(convertLength(entry.dzMm, u)),
          exploded,
        ]
          .map(csvEscape)
          .join(","),
      );
    } else if (entry.type === "angle") {
      const deg = Number.isFinite(entry.angleDeg) ? entry.angleDeg.toFixed(1) : "0.0";
      rows.push(
        [index, "angle", deg, "deg", "", "", "", exploded].map(csvEscape).join(","),
      );
    } else if (entry.type === "parallel") {
      rows.push(
        [
          index,
          "parallel",
          formatCsvNumber(convertLength(entry.distanceMm, u)),
          u,
          "",
          "",
          "",
          exploded,
        ]
          .map(csvEscape)
          .join(","),
      );
    }
  });
  return rows.join("\n");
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
