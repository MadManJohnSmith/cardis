/* Pure client-side geometric properties module for Part and Assembly modes.
   Zero DOM dependencies — Node-testable and browser-ready.

   Computes bounding dimensions, surface area (half cross-product magnitudes),
   and manifold+closed-guarded enclosed volume (reference-shifted signed
   tetrahedron summation) from flat Float32Array vertices and Uint32Array
   triangles, using chunked frame-yielding passes like cadviews.js so large
   meshes never block main-thread rendering frames. */

const DEFAULT_CHUNK = 250000;

function defaultScheduleFrame(cb) {
  if (typeof requestAnimationFrame === "function") {
    requestAnimationFrame(cb);
  } else {
    setTimeout(cb, 0);
  }
}

/**
 * Classifies closure status and volume availability from mesh topology flags.
 *
 * @param {boolean|undefined} manifold
 * @param {boolean|undefined} closed
 * @returns {{ volumeValid: boolean, closureStatus: string, volumeUnavailableReason: string|null }}
 */
export function classifyClosure(manifold, closed) {
  if (manifold === true && closed === true) {
    return {
      volumeValid: true,
      closureStatus: "closed-manifold",
      volumeUnavailableReason: null,
    };
  }
  if (manifold === false) {
    return {
      volumeValid: false,
      closureStatus: "non-manifold",
      volumeUnavailableReason: "non-manifold mesh",
    };
  }
  if (manifold === true && closed === false) {
    return {
      volumeValid: false,
      closureStatus: "open-shell",
      volumeUnavailableReason: "open shell",
    };
  }
  return {
    volumeValid: false,
    closureStatus: "unverified",
    volumeUnavailableReason: "closure unverified",
  };
}

function isFiniteVec3(vec) {
  return (
    (Array.isArray(vec) || ArrayBuffer.isView(vec)) &&
    vec.length >= 3 &&
    typeof vec[0] === "number" &&
    typeof vec[1] === "number" &&
    typeof vec[2] === "number" &&
    Number.isFinite(vec[0]) &&
    Number.isFinite(vec[1]) &&
    Number.isFinite(vec[2])
  );
}

function formatVolumeInvalidReason(reason, closure) {
  switch (reason) {
    case "open-shell":
      return "open shell";
    case "not-manifold":
      return "non-manifold mesh";
    case "not-oriented":
      return "inconsistent face winding";
    case "empty-mesh":
      return "empty mesh";
    case "zero-volume":
      return "zero enclosed volume";
    case "ambiguous-shells":
      return "ambiguous or overlapping shells";
    case "nonfinite-geometry":
      return "non-finite geometry";
    default:
      if (typeof reason === "string" && reason.trim().length > 0) {
        return reason.trim().replace(/-/g, " ");
      }
      return (closure && closure.volumeUnavailableReason) || "volume unavailable";
  }
}

/**
 * Derives viewer geometric metrics in O(1) time from a decoded WASM export
 * summary (`summary.mass_properties`, `summary.bounding_box`, and `summary.mesh`).
 * Returns `null` when required WASM fields are absent or non-finite so callers
 * can fall back to `computeGeometryMetrics`.
 *
 * @param {Object|null|undefined} summary
 * @param {{ vertexCount?: number, triangleCount?: number }|null} [fallbackCounts=null]
 * @returns {{
 *   vertexCount: number,
 *   triangleCount: number,
 *   boundingBox: { min: [number, number, number], max: [number, number, number] },
 *   dimensions: [number, number, number],
 *   surfaceArea: number,
 *   volume: number | null,
 *   closureStatus: string,
 *   volumeUnavailableReason: string | null,
 * } | null}
 */
export function deriveGeometryMetricsFromSummary(summary, fallbackCounts = null) {
  if (!summary || typeof summary !== "object") return null;

  const mp = summary.mass_properties;
  if (
    !mp ||
    typeof mp !== "object" ||
    typeof mp.surface_area !== "number" ||
    !Number.isFinite(mp.surface_area) ||
    mp.surface_area < 0
  ) {
    return null;
  }

  const bbox = summary.bounding_box;
  if (!bbox || typeof bbox !== "object" || !isFiniteVec3(bbox.min) || !isFiniteVec3(bbox.max)) {
    return null;
  }

  const min = [bbox.min[0], bbox.min[1], bbox.min[2]];
  const max = [bbox.max[0], bbox.max[1], bbox.max[2]];
  const dimensions = [
    Math.max(0, max[0] - min[0]),
    Math.max(0, max[1] - min[1]),
    Math.max(0, max[2] - min[2]),
  ];

  const vertexCount =
    typeof summary.vertex_count === "number" &&
    Number.isFinite(summary.vertex_count) &&
    summary.vertex_count >= 0
      ? Math.floor(summary.vertex_count)
      : fallbackCounts &&
          typeof fallbackCounts.vertexCount === "number" &&
          Number.isFinite(fallbackCounts.vertexCount) &&
          fallbackCounts.vertexCount >= 0
        ? Math.floor(fallbackCounts.vertexCount)
        : 0;

  const triangleCount =
    typeof summary.triangle_count === "number" &&
    Number.isFinite(summary.triangle_count) &&
    summary.triangle_count >= 0
      ? Math.floor(summary.triangle_count)
      : fallbackCounts &&
          typeof fallbackCounts.triangleCount === "number" &&
          Number.isFinite(fallbackCounts.triangleCount) &&
          fallbackCounts.triangleCount >= 0
        ? Math.floor(fallbackCounts.triangleCount)
        : 0;

  const meshMeta = summary.mesh && typeof summary.mesh === "object" ? summary.mesh : null;
  const closure = classifyClosure(
    meshMeta ? meshMeta.manifold : undefined,
    meshMeta ? meshMeta.closed : undefined,
  );

  const hasValidVolume =
    mp.volume_valid === true &&
    typeof mp.volume === "number" &&
    Number.isFinite(mp.volume) &&
    closure.closureStatus !== "non-manifold" &&
    closure.closureStatus !== "open-shell";

  const volume = hasValidVolume ? mp.volume : null;
  const volumeUnavailableReason = hasValidVolume
    ? null
    : formatVolumeInvalidReason(mp.volume_invalid_reason, closure);

  return {
    vertexCount,
    triangleCount,
    boundingBox: { min, max },
    dimensions,
    surfaceArea: mp.surface_area,
    volume,
    closureStatus: closure.closureStatus,
    volumeUnavailableReason,
  };
}

/**
 * Computes mesh geometric properties client-side in chunked, frame-yielding passes.
 *
 * @param {Float32Array|ArrayLike<number>} vertices - Flat [x0, y0, z0, ...] vertex coordinates
 * @param {Uint32Array|Uint16Array|ArrayLike<number>|null} triangles - Flat [a0, b0, c0, ...] triangle indices (or null for non-indexed)
 * @param {Object} [opts={}]
 * @param {boolean} [opts.manifold] - Whether the mesh is 2-manifold (summary.mesh.manifold)
 * @param {boolean} [opts.closed] - Whether the mesh is closed / watertight (summary.mesh.closed)
 * @param {number} [opts.chunk=250000] - Triangles processed per frame slice
 * @param {Function} [opts.yieldFrame] - Frame scheduler callback (defaults to rAF / setTimeout)
 * @returns {Promise<{
 *   vertexCount: number,
 *   triangleCount: number,
 *   boundingBox: { min: [number, number, number], max: [number, number, number] } | null,
 *   dimensions: [number, number, number],
 *   surfaceArea: number,
 *   volume: number | null,
 *   closureStatus: string,
 *   volumeUnavailableReason: string | null,
 * }>}
 */
export async function computeGeometryMetrics(vertices, triangles, opts = {}) {
  const chunk = opts.chunk > 0 ? opts.chunk : DEFAULT_CHUNK;
  const yieldFrame = opts.yieldFrame || defaultScheduleFrame;
  const vertexCount = vertices ? Math.floor(vertices.length / 3) : 0;
  const indexed = triangles !== null && triangles !== undefined;
  const triCount = indexed
    ? Math.floor(triangles.length / 3)
    : Math.floor(vertexCount / 3);

  const closure = classifyClosure(opts.manifold, opts.closed);

  if (vertexCount === 0 || triCount === 0) {
    return {
      vertexCount,
      triangleCount: 0,
      boundingBox: null,
      dimensions: [0, 0, 0],
      surfaceArea: 0,
      volume: null,
      closureStatus: closure.closureStatus,
      volumeUnavailableReason: triCount === 0 ? "empty mesh" : closure.volumeUnavailableReason,
    };
  }

  let minX = Infinity;
  let minY = Infinity;
  let minZ = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  let maxZ = -Infinity;

  let doubleArea = 0;
  let sixSignedVol = 0;
  const computeVol = closure.volumeValid;

  // Reference point shifted to the first valid vertex to eliminate catastrophic
  // floating-point cancellation on meshes translated far from the origin.
  let refSet = false;
  let refX = 0;
  let refY = 0;
  let refZ = 0;

  let done = 0;
  while (done < triCount) {
    const end = Math.min(done + chunk, triCount);
    for (let t = done; t < end; t++) {
      const i0 = indexed ? triangles[3 * t] : 3 * t;
      const i1 = indexed ? triangles[3 * t + 1] : 3 * t + 1;
      const i2 = indexed ? triangles[3 * t + 2] : 3 * t + 2;
      if (i0 >= vertexCount || i1 >= vertexCount || i2 >= vertexCount) continue;

      const o0 = 3 * i0;
      const o1 = 3 * i1;
      const o2 = 3 * i2;

      const ax = vertices[o0];
      const ay = vertices[o0 + 1];
      const az = vertices[o0 + 2];
      const bx = vertices[o1];
      const by = vertices[o1 + 1];
      const bz = vertices[o1 + 2];
      const cx = vertices[o2];
      const cy = vertices[o2 + 1];
      const cz = vertices[o2 + 2];

      if (ax < minX) minX = ax;
      if (ay < minY) minY = ay;
      if (az < minZ) minZ = az;
      if (ax > maxX) maxX = ax;
      if (ay > maxY) maxY = ay;
      if (az > maxZ) maxZ = az;

      if (bx < minX) minX = bx;
      if (by < minY) minY = by;
      if (bz < minZ) minZ = bz;
      if (bx > maxX) maxX = bx;
      if (by > maxY) maxY = by;
      if (bz > maxZ) maxZ = bz;

      if (cx < minX) minX = cx;
      if (cy < minY) minY = cy;
      if (cz < minZ) minZ = cz;
      if (cx > maxX) maxX = cx;
      if (cy > maxY) maxY = cy;
      if (cz > maxZ) maxZ = cz;

      const ux = bx - ax;
      const uy = by - ay;
      const uz = bz - az;
      const vx = cx - ax;
      const vy = cy - ay;
      const vz = cz - az;

      const nx = uy * vz - uz * vy;
      const ny = uz * vx - ux * vz;
      const nz = ux * vy - uy * vx;
      doubleArea += Math.hypot(nx, ny, nz);

      if (computeVol) {
        if (!refSet) {
          refX = ax;
          refY = ay;
          refZ = az;
          refSet = true;
        }
        const rax = ax - refX;
        const ray = ay - refY;
        const raz = az - refZ;
        const rbx = bx - refX;
        const rby = by - refY;
        const rbz = bz - refZ;
        const rcx = cx - refX;
        const rcy = cy - refY;
        const rcz = cz - refZ;

        // Scalar triple product: ra · (rb × rc) = 6 * signed tetrahedron volume
        const cpx = rby * rcz - rbz * rcy;
        const cpy = rbz * rcx - rbx * rcz;
        const cpz = rbx * rcy - rby * rcx;
        sixSignedVol += rax * cpx + ray * cpy + raz * cpz;
      }
    }
    done = end;
    if (done < triCount) {
      await new Promise(yieldFrame);
    }
  }

  const hasBounds = Number.isFinite(minX) && Number.isFinite(maxX);
  const boundingBox = hasBounds
    ? { min: [minX, minY, minZ], max: [maxX, maxY, maxZ] }
    : null;
  const dimensions = hasBounds
    ? [maxX - minX, maxY - minY, maxZ - minZ]
    : [0, 0, 0];

  return {
    vertexCount,
    triangleCount: triCount,
    boundingBox,
    dimensions,
    surfaceArea: 0.5 * doubleArea,
    volume: computeVol ? Math.abs(sixSignedVol) / 6 : null,
    closureStatus: closure.closureStatus,
    volumeUnavailableReason: closure.volumeUnavailableReason,
  };
}

/**
 * Computes per-component bounding dimensions and surface area in chunked passes.
 *
 * @param {Float32Array|ArrayLike<number>} vertices - Flat [x0, y0, z0, ...] vertex coordinates
 * @param {Uint32Array|Uint16Array|ArrayLike<number>} triangles - Flat [a0, b0, c0, ...] triangle indices
 * @param {Int32Array|ArrayLike<number>} labels - Per-triangle component id in [0, componentCount)
 * @param {number} componentCount - Number of visual components
 * @param {Object} [opts={}]
 * @param {number} [opts.chunk=250000]
 * @param {Function} [opts.yieldFrame]
 * @returns {Promise<Array<{
 *   triangleCount: number,
 *   boundingBox: { min: [number, number, number], max: [number, number, number] } | null,
 *   dimensions: [number, number, number],
 *   surfaceArea: number,
 * }>>}
 */
export async function computeComponentMetrics(
  vertices,
  triangles,
  labels,
  componentCount,
  opts = {},
) {
  const chunk = opts.chunk > 0 ? opts.chunk : DEFAULT_CHUNK;
  const yieldFrame = opts.yieldFrame || defaultScheduleFrame;
  const vertexCount = vertices ? Math.floor(vertices.length / 3) : 0;
  const triCount = Math.min(
    triangles ? Math.floor(triangles.length / 3) : 0,
    labels ? labels.length : 0,
  );

  const minX = new Float64Array(componentCount).fill(Infinity);
  const minY = new Float64Array(componentCount).fill(Infinity);
  const minZ = new Float64Array(componentCount).fill(Infinity);
  const maxX = new Float64Array(componentCount).fill(-Infinity);
  const maxY = new Float64Array(componentCount).fill(-Infinity);
  const maxZ = new Float64Array(componentCount).fill(-Infinity);
  const doubleArea = new Float64Array(componentCount);
  const triCounts = new Uint32Array(componentCount);

  let done = 0;
  while (done < triCount) {
    const end = Math.min(done + chunk, triCount);
    for (let t = done; t < end; t++) {
      const k = labels[t];
      if (k < 0 || k >= componentCount) continue;
      const i0 = triangles[3 * t];
      const i1 = triangles[3 * t + 1];
      const i2 = triangles[3 * t + 2];
      if (i0 >= vertexCount || i1 >= vertexCount || i2 >= vertexCount) continue;

      triCounts[k] += 1;

      const o0 = 3 * i0;
      const o1 = 3 * i1;
      const o2 = 3 * i2;

      const ax = vertices[o0];
      const ay = vertices[o0 + 1];
      const az = vertices[o0 + 2];
      const bx = vertices[o1];
      const by = vertices[o1 + 1];
      const bz = vertices[o1 + 2];
      const cx = vertices[o2];
      const cy = vertices[o2 + 1];
      const cz = vertices[o2 + 2];

      if (ax < minX[k]) minX[k] = ax;
      if (ay < minY[k]) minY[k] = ay;
      if (az < minZ[k]) minZ[k] = az;
      if (ax > maxX[k]) maxX[k] = ax;
      if (ay > maxY[k]) maxY[k] = ay;
      if (az > maxZ[k]) maxZ[k] = az;

      if (bx < minX[k]) minX[k] = bx;
      if (by < minY[k]) minY[k] = by;
      if (bz < minZ[k]) minZ[k] = bz;
      if (bx > maxX[k]) maxX[k] = bx;
      if (by > maxY[k]) maxY[k] = by;
      if (bz > maxZ[k]) maxZ[k] = bz;

      if (cx < minX[k]) minX[k] = cx;
      if (cy < minY[k]) minY[k] = cy;
      if (cz < minZ[k]) minZ[k] = cz;
      if (cx > maxX[k]) maxX[k] = cx;
      if (cy > maxY[k]) maxY[k] = cy;
      if (cz > maxZ[k]) maxZ[k] = cz;

      const ux = bx - ax;
      const uy = by - ay;
      const uz = bz - az;
      const vx = cx - ax;
      const vy = cy - ay;
      const vz = cz - az;

      const nx = uy * vz - uz * vy;
      const ny = uz * vx - ux * vz;
      const nz = ux * vy - uy * vx;
      doubleArea[k] += Math.hypot(nx, ny, nz);
    }
    done = end;
    if (done < triCount) {
      await new Promise(yieldFrame);
    }
  }

  const results = [];
  for (let k = 0; k < componentCount; k++) {
    const hasBounds = Number.isFinite(minX[k]) && Number.isFinite(maxX[k]);
    results.push({
      triangleCount: triCounts[k],
      boundingBox: hasBounds
        ? { min: [minX[k], minY[k], minZ[k]], max: [maxX[k], maxY[k], maxZ[k]] }
        : null,
      dimensions: hasBounds
        ? [maxX[k] - minX[k], maxY[k] - minY[k], maxZ[k] - minZ[k]]
        : [0, 0, 0],
      surfaceArea: 0.5 * doubleArea[k],
    });
  }
  return results;
}

/* ---- Formatting helpers (shared by Part Mode, Bodies panel, and Assembly Inspector) ---- */

/**
 * Formats a scalar geometric value with clean engineering precision.
 *
 * @param {number} value
 * @returns {string}
 */
export function formatMetricNumber(value) {
  if (!Number.isFinite(value)) return "—";
  const abs = Math.abs(value);
  if (abs === 0) return "0.0";
  if (abs >= 1000) {
    return value.toLocaleString("en-US", {
      minimumFractionDigits: 1,
      maximumFractionDigits: 1,
    });
  }
  if (abs >= 1) {
    return value.toLocaleString("en-US", {
      minimumFractionDigits: 1,
      maximumFractionDigits: 2,
    });
  }
  return Number(value.toPrecision(4)).toString();
}

/**
 * Formats X × Y × Z dimensions.
 *
 * @param {number[]} dims
 * @param {boolean} [includeUnit=true]
 * @returns {string}
 */
export function formatDimensions(dims, includeUnit = true) {
  if (!Array.isArray(dims) || dims.length < 3) return "—";
  const text = dims.slice(0, 3).map((v) => formatMetricNumber(v)).join(" × ");
  return includeUnit ? `${text} mm` : text;
}

/**
 * Formats surface area in file units squared (most likely mm²).
 *
 * @param {number} area
 * @returns {string}
 */
export function formatArea(area) {
  if (!Number.isFinite(area)) return "—";
  return `${formatMetricNumber(area)} mm²`;
}

/**
 * Formats guarded enclosed volume or explicit unavailability notice.
 *
 * @param {{ volume: number|null, volumeUnavailableReason?: string|null }} metrics
 * @returns {string}
 */
export function formatVolume(metrics) {
  if (!metrics) return "—";
  if (metrics.volume !== null && Number.isFinite(metrics.volume)) {
    return `${formatMetricNumber(metrics.volume)} mm³`;
  }
  const reason = metrics.volumeUnavailableReason || "open shell";
  return `Unavailable (${reason})`;
}

/**
 * Formats closure status into a short human-readable label.
 *
 * @param {string} status
 * @returns {string}
 */
export function formatClosureLabel(status) {
  switch (status) {
    case "closed-manifold":
      return "Closed manifold";
    case "open-shell":
      return "Open shell";
    case "non-manifold":
      return "Non-manifold";
    default:
      return "Unverified";
  }
}

/**
 * Formats the compact toolbar #size-readout string matching Part Mode's convention.
 *
 * @param {number[]} dims - [dx, dy, dz]
 * @returns {string}
 */
export function formatSizeReadout(dims) {
  if (!Array.isArray(dims) || dims.length < 3) return "";
  if (!dims.every((v) => Number.isFinite(v))) return "";
  return (
    "size " +
    dims.slice(0, 3).map((v) => Number(v.toPrecision(4))).join(" × ") +
    " (file units, most likely mm)"
  );
}
