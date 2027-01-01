/* Client-side mesh metrology helpers for the CARDIS 3D viewer.
   Pure ES module over the pinned three.js module — zero external
   dependencies, zero DOM access at import time, directly testable under
   Node (`node --test tests/test_viewer_measure.mjs`).

   CATIA V5 .CATPart files record no explicit unit metadata
   (payload-blocks §5.3), and across the measured corpus coordinates read
   as millimetres (geometry.md GE-P4). All unit conversions here scale
   from assumed millimetre file units and label the assumption explicitly. */

import * as THREE from "./three.module.min.js";
import { UNIT_CONFIG } from "./mass_properties.js";

export const MEASURE_MODES = [
  "distance",
  "angle",
  "parallel",
  "radius",
  "hole_distance",
];

export const CIRCLE_MIN_SEPARATION_MM = 1e-4;
export const CIRCLE_MIN_ANGLE_DEG = 1.0;

export const UNITS = Object.fromEntries(
  Object.entries(UNIT_CONFIG).map(([id, cfg]) => [
    id,
    { id: cfg.id, label: cfg.label, factorFromMm: cfg.lengthFactor },
  ]),
);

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

function toVec3(p) {
  if (
    !p ||
    !Number.isFinite(p.x) ||
    !Number.isFinite(p.y) ||
    !Number.isFinite(p.z)
  ) {
    return null;
  }
  return new THREE.Vector3(p.x, p.y, p.z);
}

/**
 * Fit a 3D circle through three points (in assumed mm) using the exact
 * circumcircle in the plane spanned by (p1, p2, p3).
 *
 * Rejects duplicate/coincident points and collinear or nearly-collinear
 * triples using configurable thresholds (`minSeparation`, `minAngleDeg`,
 * `minArea`), returning `{ valid: false, reason, message }`.
 */
export function computeCircleFrom3Points(p1, p2, p3, options = {}) {
  const v1 = toVec3(p1);
  const v2 = toVec3(p2);
  const v3 = toVec3(p3);
  if (!v1 || !v2 || !v3) {
    return {
      valid: false,
      reason: "invalid",
      message: "Invalid pick coordinates. Pick three points along the arc or hole rim.",
    };
  }

  const minSeparation =
    Number.isFinite(options.minSeparation) && options.minSeparation > 0
      ? options.minSeparation
      : CIRCLE_MIN_SEPARATION_MM;
  const minAngleDeg =
    Number.isFinite(options.minAngleDeg) && options.minAngleDeg >= 0
      ? options.minAngleDeg
      : CIRCLE_MIN_ANGLE_DEG;
  const minArea =
    Number.isFinite(options.minArea) && options.minArea > 0
      ? options.minArea
      : 0;

  const a = new THREE.Vector3().subVectors(v2, v1);
  const b = new THREE.Vector3().subVectors(v3, v1);
  const c = new THREE.Vector3().subVectors(v3, v2);
  const lenA = a.length();
  const lenB = b.length();
  const lenC = c.length();

  if (lenA < minSeparation || lenB < minSeparation || lenC < minSeparation) {
    return {
      valid: false,
      reason: "duplicate",
      message: "Points are too close or duplicate. Pick three distinct points along the arc.",
    };
  }

  const cross = new THREE.Vector3().crossVectors(a, b);
  const crossLen = cross.length();
  const area = 0.5 * crossLen;
  const minPair = Math.min(lenA * lenB, lenA * lenC, lenB * lenC);
  const sinAngle = minPair > 0 ? crossLen / minPair : 0;
  const minSin = Math.sin((minAngleDeg * Math.PI) / 180);

  if (
    !Number.isFinite(crossLen) ||
    crossLen < 1e-12 ||
    sinAngle < minSin ||
    (minArea > 0 && area < minArea)
  ) {
    return {
      valid: false,
      reason: "collinear",
      message: "Points are collinear or nearly straight. Pick three curved points along the arc.",
    };
  }

  const crossSq = crossLen * crossLen;
  const term1 = new THREE.Vector3().crossVectors(cross, a).multiplyScalar(lenB * lenB);
  const term2 = new THREE.Vector3().crossVectors(b, cross).multiplyScalar(lenA * lenA);
  const offset = term1.add(term2).divideScalar(2 * crossSq);

  const radius = offset.length();
  if (!Number.isFinite(radius) || radius <= 0) {
    return {
      valid: false,
      reason: "collinear",
      message: "Points are collinear or nearly straight. Pick three curved points along the arc.",
    };
  }

  const center = v1.clone().add(offset);
  const normal = cross.clone().divideScalar(crossLen);
  const uAxis = v1.clone().sub(center).divideScalar(radius);
  const vAxis = new THREE.Vector3().crossVectors(normal, uAxis).normalize();

  const rel3 = v3.clone().sub(center);
  let ang3 = Math.atan2(rel3.dot(vAxis), rel3.dot(uAxis));
  if (ang3 < 0) ang3 += Math.PI * 2;
  const arcSpanDeg = ang3 * (180 / Math.PI);

  return {
    valid: true,
    center,
    radius,
    diameter: radius * 2,
    normal,
    arcSpanDeg,
    uAxis,
    vAxis,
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
  if (entry.type === "radius") {
    return `R ${formatLength(entry.radiusMm, u)}`;
  }
  if (entry.type === "hole_distance") {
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
  if (entry.type === "radius") {
    const r = formatLength(entry.radiusMm, u);
    const d = formatLength(
      Number.isFinite(entry.diameterMm) ? entry.diameterMm : entry.radiusMm * 2,
      u,
    );
    const c = entry.centerMm || entry.center;
    if (c && Number.isFinite(c.x) && Number.isFinite(c.y) && Number.isFinite(c.z)) {
      const cx = formatNumber(convertLength(c.x, u));
      const cy = formatNumber(convertLength(c.y, u));
      const cz = formatNumber(convertLength(c.z, u));
      return `Radius / arc · R ${r} · Ø ${d} (center ${cx}, ${cy}, ${cz})${warn}`;
    }
    return `Radius / arc · R ${r} · Ø ${d}${warn}`;
  }
  if (entry.type === "hole_distance") {
    const dist = formatLength(entry.distanceMm, u);
    const dx = formatNumber(convertLength(entry.dxMm, u));
    const dy = formatNumber(convertLength(entry.dyMm, u));
    const dz = formatNumber(convertLength(entry.dzMm, u));
    return `Hole centers · ${dist} (dx ${dx} × dy ${dy} × dz ${dz})${warn}`;
  }
  return "";
}

export const CENTER_RETICLE_NDC = Object.freeze({ x: 0, y: 0 });

/**
 * Convert viewport client coordinates within `rect` into Three.js
 * normalized device coordinates ([-1, 1] x [-1, 1]), or `null` if the
 * canvas rect is degenerate.
 */
export function clientToNdc(clientX, clientY, rect) {
  if (!rect || rect.width <= 0 || rect.height <= 0) return null;
  return {
    x: ((clientX - rect.left) / rect.width) * 2 - 1,
    y: -((clientY - rect.top) / rect.height) * 2 + 1,
  };
}

/**
 * Configure `raycaster` from normalized device coordinates `(ndcX, ndcY)`
 * for both perspective and orthographic cameras, and return intersections
 * against `target`.
 */
export function raycastObjectAtNdc(
  raycaster,
  ndcX,
  ndcY,
  camera,
  target,
  ndcVec = new THREE.Vector2(),
) {
  if (!raycaster || !camera || !target) return [];
  ndcVec.set(ndcX, ndcY);
  raycaster.setFromCamera(ndcVec, camera);
  if (camera.isOrthographicCamera) {
    raycaster.ray.origin.set(ndcVec.x, ndcVec.y, -1).unproject(camera);
  }
  return raycaster.intersectObject(target, true);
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
    } else if (entry.type === "radius") {
      rows.push(
        [index, "radius", formatCsvNumber(convertLength(entry.radiusMm, u)), u, "", "", "", exploded]
          .map(csvEscape)
          .join(","),
      );
    } else if (entry.type === "hole_distance") {
      rows.push(
        [
          index,
          "hole_distance",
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
      ? "Face angle: click a first face on the model, or focus the 3D view and press Enter or Space"
      : "Face angle: now click a second face, or press Enter or Space (Esc to cancel)";
  }
  if (mode === "parallel") {
    return step === 0
      ? "Parallel faces: click a first face on the model, or focus the 3D view and press Enter or Space"
      : "Parallel faces: now click a second parallel face, or press Enter or Space (Esc to cancel)";
  }
  if (mode === "radius") {
    if (step === 0) return "Radius / arc: click point 1 of 3 on the arc or hole rim";
    if (step === 1) return "Radius / arc: click point 2 of 3 on the arc or hole rim";
    return "Radius / arc: click point 3 of 3 to fit the circle";
  }
  if (mode === "hole_distance") {
    if (step === 0) return "Hole center distance: click point 1 of 3 on the first hole rim";
    if (step === 1) return "Hole center distance: click point 2 of 3 on the first hole rim";
    if (step === 2) return "Hole center distance: click point 3 of 3 on the first hole rim";
    if (step === 3) return "Hole center distance: click point 1 of 3 on the second hole rim";
    if (step === 4) return "Hole center distance: click point 2 of 3 on the second hole rim";
    return "Hole center distance: click point 3 of 3 on the second hole rim";
  }
  return step === 0
    ? "Distance: click a first point on the model, or focus the 3D view and press Enter or Space"
    : "Distance: now click a second point, or press Enter or Space (Esc to cancel)";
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
