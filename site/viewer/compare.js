/* Interactive 3D Revision Compare logic (pure ES module, zero DOM/Three.js deps).
   Node-testable helpers for splitting classified triangle masks into layers,
   computing combined scene bounds, scaling tolerance controls, and formatting
   numeric delta readouts (bounding box, surface area, enclosed volume,
   triangle counts, and maximum surface deviation). */

export const COMPARE_COLORS = Object.freeze({
  unchanged: 0x9aa4b2, // neutral translucent gray
  removed: 0xe85d9a, // pink (Glovius removed convention)
  added: 0x3b82f6, // blue (Glovius added convention)
});

export const DEFAULT_UNCHANGED_OPACITY = 0.32;
export const DEFAULT_TOLERANCE_FALLBACK = 0.1;

/**
 * Split a flat Uint32Array triangle index buffer into unchanged (`mask[t] === 0`)
 * and changed (`mask[t] !== 0`) Uint32Array buffers without mutating the source.
 */
export function splitTrianglesByMask(triangles, mask) {
  const triCount = Math.min((triangles.length / 3) | 0, mask ? mask.length : 0);
  let unchangedCount = 0;
  let changedCount = 0;
  for (let t = 0; t < triCount; t++) {
    if (mask[t] === 0) unchangedCount++;
    else changedCount++;
  }
  const unchanged = new Uint32Array(unchangedCount * 3);
  const changed = new Uint32Array(changedCount * 3);
  let uOut = 0;
  let cOut = 0;
  for (let t = 0; t < triCount; t++) {
    const base = t * 3;
    if (mask[t] === 0) {
      unchanged[uOut++] = triangles[base];
      unchanged[uOut++] = triangles[base + 1];
      unchanged[uOut++] = triangles[base + 2];
    } else {
      changed[cOut++] = triangles[base];
      changed[cOut++] = triangles[base + 1];
      changed[cOut++] = triangles[base + 2];
    }
  }
  return { unchanged, changed };
}

/**
 * Merge two `{ min: [x,y,z], max: [x,y,z] }` bounding boxes into a combined
 * bounding box and bounding sphere `{ min, max, size, center, radius }`.
 */
export function computeCombinedBounds(bboxA, bboxB) {
  const boxes = [bboxA, bboxB].filter(
    (b) =>
      b &&
      Array.isArray(b.min) &&
      Array.isArray(b.max) &&
      b.min.length === 3 &&
      b.max.length === 3 &&
      b.min.every(Number.isFinite) &&
      b.max.every(Number.isFinite),
  );
  if (boxes.length === 0) {
    return {
      min: [0, 0, 0],
      max: [0, 0, 0],
      size: [0, 0, 0],
      center: [0, 0, 0],
      radius: 10,
    };
  }
  const min = [Infinity, Infinity, Infinity];
  const max = [-Infinity, -Infinity, -Infinity];
  for (const b of boxes) {
    for (let k = 0; k < 3; k++) {
      if (b.min[k] < min[k]) min[k] = b.min[k];
      if (b.max[k] > max[k]) max[k] = b.max[k];
    }
  }
  const size = [max[0] - min[0], max[1] - min[1], max[2] - min[2]];
  const center = [
    (min[0] + max[0]) * 0.5,
    (min[1] + max[1]) * 0.5,
    (min[2] + max[2]) * 0.5,
  ];
  const diag = Math.hypot(size[0], size[1], size[2]);
  const radius = Math.max(diag * 0.5, 1e-6);
  return { min, max, size, center, radius };
}

/**
 * Compute an initial spatial tolerance and slider bounds scaled to the combined
 * part size so the tolerance slider feels responsive for both small and large parts.
 */
export function toleranceConfigForBounds(bboxA, bboxB) {
  const combined = computeCombinedBounds(bboxA, bboxB);
  const diag = Math.hypot(combined.size[0], combined.size[1], combined.size[2]);
  if (!Number.isFinite(diag) || diag <= 1e-6) {
    return {
      initial: DEFAULT_TOLERANCE_FALLBACK,
      min: 0,
      max: 5,
      step: 0.01,
    };
  }
  // 0.1% of bounding diagonal, rounded to a clean value and clamped.
  const rawInitial = Math.min(Math.max(diag * 0.001, 0.01), 5.0);
  const max = Math.min(Math.max(Number((diag * 0.05).toPrecision(2)), 1.0), 50.0);
  const step = max <= 2 ? 0.01 : max <= 10 ? 0.05 : 0.1;
  const initial = Math.min(
    max,
    Math.max(step, Math.round(rawInitial / step) * step),
  );
  return {
    initial: Number(initial.toFixed(4)),
    min: 0,
    max: Number(max.toFixed(4)),
    step,
  };
}

/**
 * Compute structured comparison deltas from WASM `MeshDiffStats` and optional
 * `mass_properties` blocks for Revision A and Revision B.
 */
export function computeCompareDeltas(stats, massPropsA = null, massPropsB = null) {
  const sizeA = stats?.bbox_a_size || [0, 0, 0];
  const sizeB = stats?.bbox_b_size || [0, 0, 0];
  const sizeDelta = stats?.bbox_size_delta || [
    sizeB[0] - sizeA[0],
    sizeB[1] - sizeA[1],
    sizeB[2] - sizeA[2],
  ];

  const areaA = Number.isFinite(massPropsA?.surface_area)
    ? massPropsA.surface_area
    : Number(stats?.surface_area_a || 0);
  const areaB = Number.isFinite(massPropsB?.surface_area)
    ? massPropsB.surface_area
    : Number(stats?.surface_area_b || 0);
  const areaDelta = areaB - areaA;
  const areaPct = areaA > 1e-12 ? (areaDelta / areaA) * 100 : null;

  const volAValid = Boolean(massPropsA?.volume_valid && Number.isFinite(massPropsA?.volume));
  const volBValid = Boolean(massPropsB?.volume_valid && Number.isFinite(massPropsB?.volume));
  let volume;
  if (volAValid && volBValid) {
    const volA = massPropsA.volume;
    const volB = massPropsB.volume;
    const volDelta = volB - volA;
    const volPct = Math.abs(volA) > 1e-12 ? (volDelta / volA) * 100 : null;
    volume = { valid: true, a: volA, b: volB, delta: volDelta, pct: volPct, reason: null };
  } else {
    const reason =
      (!volAValid && massPropsA?.volume_invalid_reason) ||
      (!volBValid && massPropsB?.volume_invalid_reason) ||
      "open-or-non-manifold";
    volume = {
      valid: false,
      a: volAValid ? massPropsA.volume : null,
      b: volBValid ? massPropsB.volume : null,
      delta: null,
      pct: null,
      reason,
    };
  }

  const triA = Number(stats?.total_a_count || 0);
  const triB = Number(stats?.total_b_count || 0);

  return {
    bbox: {
      sizeA,
      sizeB,
      delta: sizeDelta,
    },
    surfaceArea: {
      a: areaA,
      b: areaB,
      delta: areaDelta,
      pct: areaPct,
    },
    volume,
    triangles: {
      a: triA,
      b: triB,
      delta: triB - triA,
      unchangedA: Number(stats?.unchanged_a_count || 0),
      removed: Number(stats?.removed_count || 0),
      unchangedB: Number(stats?.unchanged_b_count || 0),
      added: Number(stats?.added_count || 0),
    },
    maxDeviation: Number(stats?.max_deviation || 0),
    meanDeviation: Number(stats?.mean_deviation || 0),
  };
}

export function formatCompareNumber(value, digits = 2) {
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  const abs = Math.abs(n);
  if (abs < 1e-9) return (0).toFixed(digits);
  if (abs >= 1000) return n.toLocaleString("en", { maximumFractionDigits: 1 });
  return n.toFixed(digits);
}

export function formatSignedDelta(value, unit = "", digits = 2) {
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  const clean = Math.abs(n) < 1e-9 ? 0 : n;
  const sign = clean > 0 ? "+" : clean < 0 ? "−" : "±";
  const formatted = formatCompareNumber(Math.abs(clean), digits);
  return unit ? `${sign}${formatted} ${unit}` : `${sign}${formatted}`;
}

export function formatPercentDelta(pct) {
  if (!Number.isFinite(pct)) return "";
  const clean = Math.abs(pct) < 1e-6 ? 0 : pct;
  const sign = clean > 0 ? "+" : clean < 0 ? "−" : "";
  return `(${sign}${Math.abs(clean).toFixed(1)}%)`;
}

export function formatBboxTriple(size) {
  if (!Array.isArray(size) || size.length !== 3) return "—";
  return `${formatCompareNumber(size[0], 1)} × ${formatCompareNumber(size[1], 1)} × ${formatCompareNumber(size[2], 1)}`;
}

export function formatBboxDeltaTriple(delta) {
  if (!Array.isArray(delta) || delta.length !== 3) return "—";
  return `${formatSignedDelta(delta[0], "", 2)} × ${formatSignedDelta(delta[1], "", 2)} × ${formatSignedDelta(delta[2], "", 2)}`;
}
