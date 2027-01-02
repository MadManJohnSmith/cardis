/* 3D Spatial Assembly Placement & WebGL Scene Graph Engine (Phase 6, Ticket P3-V4)
   Design Authority: docs/specs/phase6-assembly-viewer-spec.md §5 and §8
   Prior Art: site/viewer/catalog.js, site/viewer/ingest.js, site/viewer/viewer.js

   Implements:
   1. Coordinate transformation B = R_X(-pi/2) mapping CATIA Z-up coordinates to Three.js Y-up.
   2. Unit-quaternion and translation matrix composition M_CATIA = T(t) * R(q).
   3. Geometry pooling and GPU buffer sharing across repeated component instances.
   4. Hierarchical AssemblyRoot scene-graph management with tagged instance userData.
   5. Interactive assembly features: exploded view slider, aggregate bounding sphere, auto-framing,
      instance visibility toggle, and instance isolation.
   6. Anti-masking enforcement: undecodable placements are never defaulted to identity.

   Pure ES module style with zero external dependencies beyond Three.js.
*/

import * as THREE from "./three.module.min.js";
import {
  computeGeometryMetrics,
  deriveGeometryMetricsFromSummary,
} from "./geometry_metrics.js";
import { computeXrayEdgeOpacity } from "./display_snapshot.js";
import { dropUnusable } from "./viewer_core.js";

// --- Classification Status Constants (Spec §3.2 & §6.2) -----------------------

export const STATUS_PLACED = "placed";
export const STATUS_IDENTITY = "identity";
export const STATUS_UNRESOLVED = "unresolved";
export const STATUS_UNDECODABLE = "undecodable";

// Canonical pairing rules (Spec §2)
export const PAIRING_RULE_TRIPLE = "triple";
export const PAIRING_RULE_DESC_BLOCK = "desc_block";
export const PAIRING_RULE_BARE_PAIR = "bare_pair";

// Rotation angle for basis transformation: -90 degrees (-pi / 2 radians)
export const BASIS_ROTATION_X = -Math.PI / 2;

// --- 1. Coordinate Basis Transformation (B = R_X(-pi/2)) ----------------------

/**
 * The first raycast hit that is really on screen. three.js intersects hidden
 * objects too, and the scene hides an instance through its parent group, so
 * every ancestor is checked. `cut` may be a single section plane or an array
 * of active clipping planes; a hit is rejected if it lies behind any plane.
 *
 * @param {Array<{object: any, point: any}>} hits - nearest first
 * @param {{distanceToPoint: Function}|Array<{distanceToPoint: Function}>|null} [cut]
 */
export function firstVisibleHit(hits, cut = null) {
  const planes = !cut ? [] : Array.isArray(cut) ? cut : [cut];
  return hits.find((h) => {
    if (!h.object.isMesh) return false;
    for (let i = 0; i < planes.length; i++) {
      const p = planes[i];
      if (p && p.distanceToPoint(h.point) < 0) return false;
    }
    for (let node = h.object; node; node = node.parent) {
      if (node.visible === false) return false;
    }
    return true;
  });
}

/**
 * Creates the 4x4 change-of-basis matrix B = R_X(-pi/2) mapping CATIA right-handed Z-up
 * coordinates (+X right, +Y forward/in-depth, +Z up) to Three.js right-handed Y-up
 * coordinates (+X right, +Y up, +Z out of screen/south).
 *
 * Geometric mapping:
 *   (x_C, y_C, z_C) -> (x_C, z_C, -y_C)
 *
 * Matrix in standard row-major form:
 *   [ 1,  0, 0, 0 ]
 *   [ 0,  0, 1, 0 ]
 *   [ 0, -1, 0, 0 ]
 *   [ 0,  0, 0, 1 ]
 *
 * Stored with exact integer elements to eliminate minute trigonometric float fuzz.
 *
 * @returns {THREE.Matrix4}
 */
export function createBasisMatrix() {
  return new THREE.Matrix4().set(
    1, 0, 0, 0,
    0, 0, 1, 0,
    0, -1, 0, 0,
    0, 0, 0, 1
  );
}

/**
 * Creates the inverse change-of-basis matrix B^{-1} = R_X(+pi/2) = B^T mapping Three.js
 * Y-up coordinates back to CATIA Z-up coordinates.
 *
 * Geometric mapping:
 *   (x_T, y_T, z_T) -> (x_T, -z_T, y_T)
 *
 * @returns {THREE.Matrix4}
 */
export function createBasisInverseMatrix() {
  return new THREE.Matrix4().set(
    1, 0, -0, 0,
    0, 0, -1, 0,
    0, 1, 0, 0,
    0, 0, 0, 1
  );
}

/**
 * Transforms a 3D coordinate from CATIA space to Three.js space using basis matrix B.
 *
 * @param {THREE.Vector3|number[]} p
 * @param {THREE.Matrix4} [B]
 * @returns {THREE.Vector3}
 */
export function transformPointBasis(p, B = null) {
  const basis = B || createBasisMatrix();
  const v = Array.isArray(p)
    ? new THREE.Vector3(p[0], p[1], p[2])
    : p.clone();
  return v.applyMatrix4(basis);
}

// --- 2. Transform Composition & Quaternion Pipeline ---------------------------

/**
 * Composes a local CATIA 4x4 transform matrix from the 7-tuple:
 *   [tx, ty, tz, qw, qx, qy, qz]
 *
 * CATIA stores unit quaternions with the scalar part qw first (P2.5 §4).
 * Three.js THREE.Quaternion constructor takes arguments in (x, y, z, w) order.
 *
 * @param {number[]} transform - 7-tuple [tx, ty, tz, qw, qx, qy, qz]
 * @returns {THREE.Matrix4} - M_CATIA = T(t) * R(q)
 */
export function composeCatiaMatrix(transform) {
  if (!transform || !Array.isArray(transform) || transform.length < 7) {
    return new THREE.Matrix4().identity();
  }

  const tx = Number(transform[0]);
  const ty = Number(transform[1]);
  const tz = Number(transform[2]);
  const qw = Number(transform[3]);
  const qx = Number(transform[4]);
  const qy = Number(transform[5]);
  const qz = Number(transform[6]);

  // Three.js takes (x, y, z, w)
  const quat = new THREE.Quaternion(qx, qy, qz, qw);
  // Normalize to guard against minute floating-point rounding
  if (quat.lengthSq() > 0) {
    quat.normalize();
  } else {
    quat.set(0, 0, 0, 1);
  }

  const pos = new THREE.Vector3(tx, ty, tz);
  const scale = new THREE.Vector3(1.0, 1.0, 1.0);

  return new THREE.Matrix4().compose(pos, quat, scale);
}

/**
 * Converts a CATIA local matrix into Three.js basis:
 *   M_Three = B * M_CATIA * B^{-1}
 *
 * @param {THREE.Matrix4} mCatia
 * @param {THREE.Matrix4} [B]
 * @param {THREE.Matrix4} [B_inv]
 * @returns {THREE.Matrix4}
 */
export function catiaToThreeMatrix(mCatia, B = null, B_inv = null) {
  const basis = B || createBasisMatrix();
  const basisInv = B_inv || createBasisInverseMatrix();
  return new THREE.Matrix4().multiplyMatrices(basis, mCatia).multiply(basisInv);
}

/**
 * Directly composes a Three.js-basis matrix from a CATIA 7-tuple:
 *   [tx, ty, tz, qw, qx, qy, qz]
 *
 * @param {number[]} transform
 * @returns {THREE.Matrix4}
 */
export function composeThreeMatrix(transform) {
  const mCatia = composeCatiaMatrix(transform);
  return catiaToThreeMatrix(mCatia);
}

/**
 * Decomposes a Matrix4 into [tx, ty, tz, qw, qx, qy, qz] (w-first quaternion).
 *
 * @param {THREE.Matrix4} matrix
 * @returns {number[]} 7-tuple
 */
export function decomposeTransform(matrix) {
  const pos = new THREE.Vector3();
  const quat = new THREE.Quaternion();
  const scale = new THREE.Vector3();
  matrix.decompose(pos, quat, scale);
  return [pos.x, pos.y, pos.z, quat.w, quat.x, quat.y, quat.z];
}

/**
 * Computes Euler angles in degrees (XYZ order) from a unit quaternion.
 *
 * @param {THREE.Quaternion|number[]} quat - Quaternion object or [qw, qx, qy, qz]
 * @returns {{ x: number, y: number, z: number }} Degrees
 */
export function computeEulerDegrees(quat) {
  const q = quat instanceof THREE.Quaternion
    ? quat
    : new THREE.Quaternion(quat[1], quat[2], quat[3], quat[0]);
  const euler = new THREE.Euler().setFromQuaternion(q, "XYZ");
  return {
    x: (euler.x * 180) / Math.PI,
    y: (euler.y * 180) / Math.PI,
    z: (euler.z * 180) / Math.PI,
  };
}

/**
 * Computes rotation axis and angle (degrees) from a unit quaternion.
 *
 * @param {THREE.Quaternion|number[]} quat - Quaternion object or [qw, qx, qy, qz]
 * @returns {{ axis: THREE.Vector3, angleDeg: number, angleRad: number }}
 */
export function computeAxisAngle(quat) {
  const q = quat instanceof THREE.Quaternion
    ? quat
    : new THREE.Quaternion(quat[1], quat[2], quat[3], quat[0]);
  const wClamped = Math.min(Math.max(q.w, -1.0), 1.0);
  const angleRad = 2.0 * Math.acos(wClamped);
  const s = Math.sqrt(Math.max(0.0, 1.0 - wClamped * wClamped));
  const axis = new THREE.Vector3();
  if (s < 1e-6) {
    axis.set(1.0, 0.0, 0.0);
  } else {
    axis.set(q.x / s, q.y / s, q.z / s);
  }
  return {
    axis,
    angleRad,
    angleDeg: (angleRad * 180) / Math.PI,
  };
}

/**
 * Normalizes a PartNumber string for caching and lookup:
 * - Trims whitespace
 * - Strips file extensions if passed as filename (.CATPart / .catpart)
 *
 * @param {string} partNumber
 * @returns {string}
 */
export function normalizePartNumber(partNumber) {
  if (!partNumber || typeof partNumber !== "string") return "";
  let s = partNumber.trim();
  const lower = s.toLowerCase();
  if (lower.endsWith(".catpart")) {
    s = s.slice(0, -8);
  } else if (lower.endsWith(".catproduct")) {
    s = s.slice(0, -11);
  }
  return s;
}

// --- 3. Geometry Pooling & GPU Buffer Sharing ----------------------------------

function readGeometryFallbackCounts(geometry) {
  if (!geometry || typeof geometry.getAttribute !== "function") {
    return null;
  }
  const posAttr = geometry.getAttribute("position");
  const indexAttr = typeof geometry.getIndex === "function" ? geometry.getIndex() : null;
  const vertexCount = posAttr && posAttr.array ? Math.floor(posAttr.array.length / 3) : 0;
  const triangleCount =
    indexAttr && indexAttr.array
      ? Math.floor(indexAttr.array.length / 3)
      : Math.floor(vertexCount / 3);
  return { vertexCount, triangleCount };
}

/**
 * Manages unique THREE.BufferGeometry allocations and GPU memory lifecycle.
 * Ensures component geometries (e.g. repeated bolts, brackets) are decoded and
 * uploaded to GPU memory exactly once.
 */
export class GeometryPool {
  constructor() {
    /** @type {Map<string, { geometry: THREE.BufferGeometry, curves?: THREE.Group|null, summary?: any, material?: THREE.Material|null, canonicalName: string }>} */
    this.entries = new Map();
    /** @type {Map<string, string>} lowercase -> canonical */
    this.caseIndex = new Map();
  }

  /**
   * Number of unique BufferGeometry allocations stored.
   * @returns {number}
   */
  get size() {
    return this.entries.size;
  }

  /**
   * Alias for size to verify memory footprint contract.
   * @returns {number}
   */
  get uniqueGeometryCount() {
    return this.entries.size;
  }

  /**
   * Checks whether geometry for the given PartNumber is already cached.
   *
   * @param {string} partNumber
   * @returns {boolean}
   */
  has(partNumber) {
    const norm = normalizePartNumber(partNumber);
    if (this.entries.has(norm)) return true;
    return this.caseIndex.has(norm.toLowerCase());
  }

  /**
   * Retrieves the cached geometry pool entry by PartNumber.
   *
   * @param {string} partNumber
   * @returns {{ geometry: THREE.BufferGeometry, curves?: THREE.Group|null, summary?: any, material?: THREE.Material|null }|null}
   */
  get(partNumber) {
    const norm = normalizePartNumber(partNumber);
    const direct = this.entries.get(norm);
    if (direct) return direct;
    const canonical = this.caseIndex.get(norm.toLowerCase());
    return canonical ? this.entries.get(canonical) || null : null;
  }

  /**
   * Stores a decoded geometry in the pool.
   *
   * @param {string} partNumber
   * @param {Object} entry
   * @param {THREE.BufferGeometry} entry.geometry
   * @param {THREE.Group} [entry.curves]
   * @param {any} [entry.summary]
   * @param {THREE.Material} [entry.material]
   * @returns {this}
   */
  set(partNumber, { geometry, curves = null, summary = null, material = null, metrics = null }) {
    if (!geometry) {
      throw new Error(`Cannot register null geometry for PartNumber "${partNumber}"`);
    }
    const norm = normalizePartNumber(partNumber);
    const derivedMetrics =
      metrics ||
      deriveGeometryMetricsFromSummary(summary, readGeometryFallbackCounts(geometry));
    // Crease-edge overlays (25-degree EdgesGeometry) are built lazily per
    // unique part geometry by AssemblyScene's time-sliced scheduler when
    // edges are enabled, shared across every instance, and disposed with the pool.
    const item = {
      geometry,
      edges: null,
      curves,
      summary,
      massProperties: summary && summary.mass_properties ? summary.mass_properties : null,
      material,
      metrics: derivedMetrics,
      metricsPromise: null,
      canonicalName: norm,
    };
    this.entries.set(norm, item);
    this.caseIndex.set(norm.toLowerCase(), norm);
    return this;
  }

  /**
   * Retrieves the cached mass_properties block for a PartNumber, if present.
   *
   * @param {string} partNumber
   * @returns {Object|null}
   */
  getMassProperties(partNumber) {
    const entry = this.get(partNumber);
    if (!entry) return null;
    return entry.massProperties || (entry.summary && entry.summary.mass_properties) || null;
  }

  /**
   * Returns cached geometric metrics for a part if already computed or
   * derivable in O(1) from decoded WASM summary metadata.
   *
   * @param {string} partNumber
   * @returns {Object|null}
   */
  getMetrics(partNumber) {
    const entry = this.get(partNumber);
    if (!entry) return null;
    if (entry.metrics) return entry.metrics;
    const derived = deriveGeometryMetricsFromSummary(
      entry.summary,
      readGeometryFallbackCounts(entry.geometry),
    );
    if (derived) {
      entry.metrics = derived;
      return derived;
    }
    return null;
  }

  /**
   * Computes and caches geometric metrics once per unique part in the pool.
   * Uses O(1) WASM summary metrics when available; otherwise falls back to
   * chunked JS triangle evaluation shared across repeated instances and
   * deduplicated for concurrent in-flight computations.
   *
   * @param {string} partNumber
   * @param {Object} [opts={}]
   * @returns {Promise<Object|null>}
   */
  async computeMetrics(partNumber, opts = {}) {
    const entry = this.get(partNumber);
    if (!entry || !entry.geometry) return null;
    if (entry.metrics) return entry.metrics;
    const derived = deriveGeometryMetricsFromSummary(
      entry.summary,
      readGeometryFallbackCounts(entry.geometry),
    );
    if (derived) {
      entry.metrics = derived;
      return derived;
    }
    if (entry.metricsPromise) return entry.metricsPromise;

    if (typeof entry.geometry.getAttribute !== "function") return null;
    const posAttr = entry.geometry.getAttribute("position");
    const indexAttr =
      typeof entry.geometry.getIndex === "function" ? entry.geometry.getIndex() : null;
    if (!posAttr || !posAttr.array) return null;

    const meshMeta = entry.summary && entry.summary.mesh ? entry.summary.mesh : null;
    const manifold = meshMeta ? meshMeta.manifold : undefined;
    const closed = meshMeta ? meshMeta.closed : undefined;

    entry.metricsPromise = computeGeometryMetrics(
      posAttr.array,
      indexAttr ? indexAttr.array : null,
      {
        ...opts,
        manifold,
        closed,
      },
    )
      .then((result) => {
        entry.metrics = result;
        entry.metricsPromise = null;
        return result;
      })
      .catch((err) => {
        entry.metricsPromise = null;
        throw err;
      });

    return entry.metricsPromise;
  }

  /**
   * Retrieves an existing geometry or decodes/creates it via the factory callback.
   *
   * @param {string} partNumber
   * @param {() => { geometry: THREE.BufferGeometry, curves?: THREE.Group, summary?: any, material?: THREE.Material }} factoryFn
   * @returns {{ geometry: THREE.BufferGeometry, curves?: THREE.Group, summary?: any, material?: THREE.Material }}
   */
  getOrCreate(partNumber, factoryFn) {
    const existing = this.get(partNumber);
    if (existing) return existing;
    const created = factoryFn();
    this.set(partNumber, created);
    return created;
  }

  /**
   * Returns list of canonical part numbers stored in pool.
   * @returns {string[]}
   */
  getPartNumbers() {
    return Array.from(this.entries.keys());
  }

  /**
   * Enforces full GPU resource disposal lifecycle:
   * disposes all BufferGeometry, Material, and curve buffers, then clears the pool.
   */
  dispose() {
    for (const entry of this.entries.values()) {
      if (entry.geometry && typeof entry.geometry.dispose === "function") {
        entry.geometry.dispose();
      }
      if (entry.edges && typeof entry.edges.dispose === "function") {
        entry.edges.dispose();
      }
      if (entry.material && typeof entry.material.dispose === "function") {
        entry.material.dispose();
      }
      if (entry.curves && typeof entry.curves.traverse === "function") {
        entry.curves.traverse((child) => {
          if (child.geometry && typeof child.geometry.dispose === "function") {
            child.geometry.dispose();
          }
          if (child.material && typeof child.material.dispose === "function") {
            child.material.dispose();
          }
        });
      }
    }
    this.entries.clear();
    this.caseIndex.clear();
  }
}

// --- 4. BufferGeometry and Curve Builder Utilities ----------------------------

/**
 * Computes area-weighted smooth vertex normals directly from vertex positions
 * and triangle indices using typed-array indexing, matching Three.js
 * BufferGeometry.prototype.computeVertexNormals() semantics without per-vertex
 * Vector3 or BufferAttribute dispatch overhead.
 *
 * @param {Float32Array|number[]} positions
 * @param {Uint32Array|number[]} triangles
 * @returns {Float32Array}
 */
export function computeVertexNormals(positions, triangles) {
  const vertexCount = (positions.length / 3) | 0;
  const normals = new Float32Array(vertexCount * 3);
  const indexCount = ((triangles.length / 3) | 0) * 3;

  for (let i = 0; i < indexCount; i += 3) {
    const a3 = triangles[i] * 3;
    const b3 = triangles[i + 1] * 3;
    const c3 = triangles[i + 2] * 3;

    const ax = positions[a3];
    const ay = positions[a3 + 1];
    const az = positions[a3 + 2];

    const bx = positions[b3];
    const by = positions[b3 + 1];
    const bz = positions[b3 + 2];

    const cx = positions[c3];
    const cy = positions[c3 + 1];
    const cz = positions[c3 + 2];

    const cbx = cx - bx;
    const cby = cy - by;
    const cbz = cz - bz;

    const abx = ax - bx;
    const aby = ay - by;
    const abz = az - bz;

    const nx = cby * abz - cbz * aby;
    const ny = cbz * abx - cbx * abz;
    const nz = cbx * aby - cby * abx;

    normals[a3] += nx;
    normals[a3 + 1] += ny;
    normals[a3 + 2] += nz;

    normals[b3] += nx;
    normals[b3 + 1] += ny;
    normals[b3 + 2] += nz;

    normals[c3] += nx;
    normals[c3 + 1] += ny;
    normals[c3 + 2] += nz;
  }

  for (let i = 0, len = normals.length; i < len; i += 3) {
    const nx = normals[i];
    const ny = normals[i + 1];
    const nz = normals[i + 2];
    const lenSq = nx * nx + ny * ny + nz * nz;
    if (lenSq > 0) {
      const invLen = 1 / Math.sqrt(lenSq);
      normals[i] = nx * invLen;
      normals[i + 1] = ny * invLen;
      normals[i + 2] = nz * invLen;
    }
  }

  return normals;
}

/**
 * Builds a THREE.BufferGeometry from decoded vertex coordinates and triangle indices.
 * Computes vertex normals automatically. Optionally attaches per-triangle native
 * CATIA RGB colors (Uint8Array, 3 bytes per triangle).
 *
 * @param {Float32Array|number[]} vertices
 * @param {Uint32Array|number[]} triangles
 * @param {Uint8Array|number[]|null} [triColors=null]
 * @returns {THREE.BufferGeometry}
 */
export function buildBufferGeometry(vertices, triangles, triColors = null) {
  const drawn = dropUnusable(
    vertices instanceof Float32Array ? vertices : new Float32Array(vertices),
    triangles instanceof Uint32Array ? triangles : new Uint32Array(triangles),
    triColors instanceof Uint8Array || !triColors ? triColors : new Uint8Array(triColors),
  );
  ({ vertices, indices: triangles, colors: triColors } = drawn);
  const geometry = new THREE.BufferGeometry();
  const triCount = (triangles.length / 3) | 0;
  const useColors = !!(triColors && triColors.length >= triCount * 3 && triCount > 0);

  if (!useColors) {
    const posArray = vertices instanceof Float32Array ? vertices : new Float32Array(vertices);
    const idxArray = triangles instanceof Uint32Array ? triangles : new Uint32Array(triangles);
    const normals = computeVertexNormals(posArray, idxArray);

    geometry.setAttribute("position", new THREE.BufferAttribute(posArray, 3));
    geometry.setAttribute("normal", new THREE.BufferAttribute(normals, 3));
    geometry.setIndex(new THREE.BufferAttribute(idxArray, 1));
    geometry.computeBoundingBox();
    geometry.computeBoundingSphere();
    return geometry;
  }

  // Split vertices only when adjacent triangles carry different RGB colors
  const slotMap = new Map();
  const outPos = [];
  const outCol = [];
  const outIdx = new Uint32Array(triCount * 3);

  for (let t = 0; t < triCount; t++) {
    const r = triColors[3 * t];
    const g = triColors[3 * t + 1];
    const b = triColors[3 * t + 2];
    const cKey = (r << 16) | (g << 8) | b;
    for (let k = 0; k < 3; k++) {
      const vi = triangles[3 * t + k];
      const skey = `${vi}:${cKey}`;
      let slot = slotMap.get(skey);
      if (slot === undefined) {
        slot = (outPos.length / 3) | 0;
        slotMap.set(skey, slot);
        outPos.push(vertices[3 * vi], vertices[3 * vi + 1], vertices[3 * vi + 2]);
        outCol.push(r / 255, g / 255, b / 255);
      }
      outIdx[3 * t + k] = slot;
    }
  }

  const posArray = new Float32Array(outPos);
  const normals = computeVertexNormals(posArray, outIdx);

  geometry.setAttribute("position", new THREE.BufferAttribute(posArray, 3));
  geometry.setAttribute("normal", new THREE.BufferAttribute(normals, 3));
  geometry.setAttribute("color", new THREE.BufferAttribute(new Float32Array(outCol), 3));
  geometry.setIndex(new THREE.BufferAttribute(outIdx, 1));
  geometry.computeBoundingBox();
  geometry.computeBoundingSphere();
  return geometry;
}

/**
 * Builds a THREE.Group of line loops from decoded curve polyline arrays.
 *
 * @param {Array<Float32Array|number[]>} curves
 * @param {THREE.Material} [material]
 * @returns {THREE.Group}
 */
export function buildCurvesGroup(curves, material = null) {
  const group = new THREE.Group();
  group.name = "CurvesGroup";
  if (!curves || !Array.isArray(curves) || curves.length === 0) {
    return group;
  }

  const mat = material || new THREE.LineBasicMaterial({ color: 0x9fe3d6 });
  for (const loop of curves) {
    if (!loop || loop.length < 6) continue;
    const geom = new THREE.BufferGeometry();
    const pos = loop instanceof Float32Array
      ? new THREE.BufferAttribute(loop, 3)
      : new THREE.BufferAttribute(new Float32Array(loop), 3);
    geom.setAttribute("position", pos);
    group.add(new THREE.Line(geom, mat.clone()));
  }
  return group;
}

/**
 * Creates default Three.js standard material for assembly mesh rendering.
 *
 * @param {Object} [overrides]
 * @returns {THREE.MeshStandardMaterial}
 */
export function createDefaultAssemblyMaterial(overrides = {}) {
  return new THREE.MeshStandardMaterial({
    color: 0x8fb8d8,
    metalness: 0.1,
    roughness: 0.65,
    side: THREE.DoubleSide,
    ...overrides,
  });
}

// --- 5. Centroid & Exploded View Math ------------------------------------------

/**
 * Computes the aggregate centroid of all placed instances.
 *
 * @param {THREE.Object3D[]|Map<string, THREE.Object3D>} instances
 * @param {"positions"|"bounding_box"} [type="positions"]
 * @returns {THREE.Vector3}
 */
export function computeAssemblyCentroid(instances, type = "positions") {
  const list = instances instanceof Map
    ? Array.from(instances.values())
    : Array.from(instances || []);

  const placed = list.filter((inst) => {
    const status = inst.userData && inst.userData.placementStatus;
    return status === STATUS_PLACED || status === STATUS_IDENTITY;
  });

  if (placed.length === 0) {
    return new THREE.Vector3(0, 0, 0);
  }

  if (type === "bounding_box") {
    const box = new THREE.Box3();
    let hasValidBox = false;
    for (const inst of placed) {
      const instBox = new THREE.Box3();
      inst.traverse((child) => {
        if (child.isMesh && child.geometry) {
          if (!child.geometry.boundingBox) child.geometry.computeBoundingBox();
          if (child.geometry.boundingBox) {
            instBox.union(child.geometry.boundingBox);
          }
        }
      });
      if (!instBox.isEmpty()) {
        instBox.applyMatrix4(inst.matrix);
        box.union(instBox);
        hasValidBox = true;
      }
    }
    if (hasValidBox && !box.isEmpty()) {
      const center = new THREE.Vector3();
      box.getCenter(center);
      return center;
    }
  }

  // Default: average of instance base positions
  const centroid = new THREE.Vector3(0, 0, 0);
  for (const inst of placed) {
    const basePos = (inst.userData && inst.userData.basePosition)
      ? inst.userData.basePosition
      : new THREE.Vector3().setFromMatrixPosition(inst.matrix);
    centroid.add(basePos);
  }
  centroid.divideScalar(placed.length);
  return centroid;
}

/**
 * Calculates exploded translation for an instance given aggregate centroid and slider scale lambda.
 *
 * Formula (§5.4):
 *   d_i = pos_i - centroid
 *   pos_i(lambda) = pos_i + lambda * d_i
 *
 * If ||d_i|| < 1e-6 (instance at centroid), falls back to default upward displacement.
 *
 * @param {THREE.Vector3} basePos
 * @param {THREE.Vector3} centroid
 * @param {number} scale - Lambda >= 0
 * @param {Object} [options]
 * @param {boolean} [options.normalized=false]
 * @param {number} [options.scaleFactor]
 * @returns {THREE.Vector3}
 */
export function computeExplodedPosition(basePos, centroid, scale, options = {}) {
  const d = basePos.clone().sub(centroid);
  const lenSq = d.lengthSq();

  if (lenSq < 1e-12) {
    // Instance placed at exact centroid: fallback direction along +Z in CATIA coordinates
    d.set(0, 0, 1.0);
  }

  if (options.normalized) {
    d.normalize();
    const factor = typeof options.scaleFactor === "number" ? options.scaleFactor : 10.0;
    return basePos.clone().addScaledVector(d, scale * factor);
  }

  // Linear outward translation along d_i
  return basePos.clone().addScaledVector(d, scale);
}

// --- 6. Scene Graph Engine (AssemblyScene & AssemblyRoot) ----------------------

const LOAD_FRAME_BUDGET_MS = 12;
const EDGE_SLICE_BUDGET_MS = 12;

function nowMs() {
  return typeof performance !== "undefined" && typeof performance.now === "function"
    ? performance.now()
    : Date.now();
}

function yieldToMacrotask() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}

function createCancelledResult() {
  return {
    cancelled: true,
    totalInstances: 0,
    placedInstances: 0,
    identityInstances: 0,
    unresolvedInstances: 0,
    undecodableInstances: 0,
    spatialInstances: 0,
    uniqueGeometries: 0,
  };
}

function formatDecodeError(err) {
  if (!err) return "unknown decode error";
  if (typeof err === "object") {
    if (err.error_class && err.detail) return `${err.error_class}: ${err.detail}`;
    if (err.detail) return String(err.detail);
    if (err.message) return String(err.message);
  }
  return String(err);
}

/**
 * The 3D Spatial Assembly Placement & WebGL Scene Graph Engine.
 *
 * Architecture:
 *   Three.Scene (Default Y-up world)
 *     └── AssemblyRoot (THREE.Group: rotation.x = -Math.PI / 2, matrix = B)
 *           ├── Instance_1 (THREE.Group: local matrix in CATIA coords)
 *           │     └── Mesh (shared BufferGeometry A)
 *           ├── Instance_2 (THREE.Group: local matrix in CATIA coords)
 *           │     └── Mesh (shared BufferGeometry B)
 *           └── Instance_3 (THREE.Group: local matrix in CATIA coords)
 *                 └── Mesh (shared BufferGeometry A)  <-- Reuses Geometry A!
 */
export class AssemblyScene {
  /**
   * @param {THREE.Scene|null} [scene=null] - The parent Three.js scene (or null for headless tests)
   * @param {Object} [options={}]
   * @param {THREE.Material} [options.defaultMaterial]
   * @param {boolean} [options.applyRootBasis=true] - Whether to apply R_X(-pi/2) basis rotation to AssemblyRoot
   */
  constructor(scene = null, options = {}) {
    this.scene = scene;
    this.options = options;

    this.basisMatrix = createBasisMatrix();
    this.basisInverseMatrix = createBasisInverseMatrix();

    // Top-level AssemblyRoot node
    this.root = new THREE.Group();
    this.root.name = "AssemblyRoot";

    const applyBasis = options.applyRootBasis !== false;
    if (applyBasis) {
      // Pin AssemblyRoot orientation to B = R_X(-pi/2)
      this.root.rotation.x = BASIS_ROTATION_X;
      this.root.matrix.copy(this.basisMatrix);
      this.root.matrixAutoUpdate = false;
    }

    if (this.scene) {
      this.scene.add(this.root);
    }

    /** @type {GeometryPool} */
    this.geometryPool = new GeometryPool();

    /** @type {Map<string, THREE.Group>} instanceName -> instanceNode */
    this.instances = new Map();

    /** @type {THREE.Mesh[]} Cached list of visible pickable instance meshes */
    this._pickableMeshes = [];
    /** @type {boolean} Dirty flag for cached pickable meshes */
    this._pickableMeshesDirty = true;

    /** @type {number} Current exploded scale lambda */
    this.explodedScale = 0.0;

    /** @type {THREE.Vector3} Aggregate centroid of placed instances */
    this.assemblyCentroid = new THREE.Vector3(0, 0, 0);

    /** @type {THREE.Box3} Aggregate bounding box in CATIA coordinates */
    this.catiaBoundingBox = new THREE.Box3();

    /** @type {THREE.Box3} Aggregate bounding box in Three.js world coordinates */
    this.worldBoundingBox = new THREE.Box3();

    /** @type {THREE.Sphere} Aggregate bounding sphere in world coordinates */
    this.worldBoundingSphere = new THREE.Sphere();

    /** @type {THREE.Material} */
    this.defaultMaterial = options.defaultMaterial || createDefaultAssemblyMaterial();

    /** @type {string|null} ID of currently isolated instance */
    this.isolatedInstanceId = null;

    /** @type {string|null} ID of instance kept solid while others are ghosted */
    this.ghostedTargetId = null;

    /** @type {Map<THREE.Object3D, THREE.Material>} Original material references saved while ghosting or X-raying */
    this._savedMaterials = new Map();

    /** @type {Map<THREE.Object3D, THREE.Material>} Original material references saved while selected */
    this._savedSelectionMaterials = new Map();

    /** @type {THREE.MeshStandardMaterial} Shared terracotta highlight material for selected instance */
    this.selectionMaterial = new THREE.MeshStandardMaterial({
      color: 0xc84b31,
      emissive: 0x3d140c,
      emissiveIntensity: 0.25,
      metalness: 0.1,
      roughness: 0.45,
      side: THREE.DoubleSide,
    });

    /** @type {Map<THREE.Material, THREE.Material>} Cached translucent X-ray clones keyed by shared base material */
    this._xrayMaterialCache = new Map();

    /** @type {boolean} Global X-ray translucency mode */
    this.xrayEnabled = Boolean(options.xrayEnabled);

    /** @type {number} Active X-ray / ghost opacity in [0.1, 0.9] */
    this.xrayOpacity =
      typeof options.xrayOpacity === "number" && Number.isFinite(options.xrayOpacity)
        ? Math.max(0.1, Math.min(0.9, options.xrayOpacity))
        : 0.3;

    /** @type {Map<THREE.Object3D, THREE.Material>} Original shaded material references saved while HLR is active */
    this._hlrSavedMaterials = new Map();

    /** @type {boolean} Global Hidden Line Removed (HLR) mode state */
    this.hiddenLineRemoved = false;

    /** @type {THREE.MeshBasicMaterial} Shared opaque background-matched occluder for HLR mode */
    this.hlrMaterial = new THREE.MeshBasicMaterial({
      color: 0x111214,
      side: THREE.DoubleSide,
      polygonOffset: true,
      polygonOffsetFactor: 1,
      polygonOffsetUnits: 1,
    });

    /** @type {THREE.MeshStandardMaterial} Shared translucent material for ghosted instances */
    this.ghostMaterial = new THREE.MeshStandardMaterial({
      color: 0x8fb8d8,
      metalness: 0.05,
      roughness: 0.75,
      transparent: true,
      opacity: this.xrayOpacity,
      depthWrite: false,
      side: THREE.DoubleSide,
    });

    /** @type {THREE.LineBasicMaterial} Shared subtle edge material for ghosted instances */
    this.ghostEdgesMaterial = new THREE.LineBasicMaterial({
      color: 0x94a3b8,
      transparent: true,
      opacity: computeXrayEdgeOpacity(true, this.xrayOpacity),
    });

    /** @type {boolean} Global wireframe state */
    this.wireframe = false;
    /** @type {boolean} Global crease-edge overlay state (CATIA-style; on by default) */
    this.edgesEnabled = true;
    /** @type {number} Crease-edge threshold angle in degrees (0..90) */
    this.edgeThresholdAngle =
      typeof options.edgeThresholdAngle === "number" && Number.isFinite(options.edgeThresholdAngle)
        ? Math.max(0, Math.min(90, Math.round(options.edgeThresholdAngle)))
        : 25;
    /** @type {(() => void)|null} Optional callback invoked after lazy edge slices update the scene */
    this._onEdgesUpdated = typeof options.onEdgesUpdated === "function" ? options.onEdgesUpdated : null;
    /** @type {THREE.LineBasicMaterial} Shared dark subtle edge-line material */
    this.edgesMaterial = new THREE.LineBasicMaterial({
      color: 0x1c1d20,
      transparent: true,
      opacity: computeXrayEdgeOpacity(this.xrayEnabled, this.xrayOpacity),
    });

    /** @type {boolean} Global curves visibility state */
    this.curvesVisible = false;

    /** @type {number} Monotonic generation counter incremented on clear()/dispose() */
    this._sceneGeneration = 0;
    /** @type {number} Monotonic generation counter to cancel stale lazy-edge timers */
    this._edgeGeneration = 0;
    /** @type {ReturnType<typeof setTimeout>|null} Pending timer handle for lazy edge slicing */
    this._edgeTimerId = null;
    /** @type {string[]} Queue of canonical part numbers awaiting lazy edge generation */
    this._edgeQueue = [];
    /** @type {number} Read cursor into _edgeQueue for O(1) dequeue */
    this._edgeQueueHead = 0;
    /** @type {Set<string>} Set of canonical part numbers currently queued */
    this._edgeQueuedSet = new Set();
    /** @type {Map<THREE.BufferGeometry, Set<THREE.Group>>} Incremental geometry-to-instance index for O(1) edge attachment */
    this._instancesByGeometry = new Map();
    /** @type {number} Time-slice budget in ms for background edge generation */
    this._edgeSliceBudgetMs =
      typeof options.edgeSliceBudgetMs === "number" && options.edgeSliceBudgetMs >= 0
        ? options.edgeSliceBudgetMs
        : EDGE_SLICE_BUDGET_MS;
  }

  /**
   * Total number of registered instances.
   * @returns {number}
   */
  get totalInstances() {
    return this.instances.size;
  }

  /**
   * Total unique BufferGeometry allocations cached in the pool.
   * @returns {number}
   */
  get uniqueGeometryCount() {
    return this.geometryPool.uniqueGeometryCount;
  }

  /**
   * Registers a decoded part geometry in the geometry pool.
   *
   * @param {string} partNumber
   * @param {THREE.BufferGeometry} geometry
   * @param {THREE.Group|null} [curves=null]
   * @param {any} [summary=null]
   * @param {THREE.Material|null} [material=null]
   * @returns {this}
   */
  registerGeometry(partNumber, geometry, curves = null, summary = null, material = null, metrics = null) {
    this.geometryPool.set(partNumber, {
      geometry,
      curves,
      summary,
      material: material || this.defaultMaterial,
      metrics,
    });
    return this;
  }

  /**
   * Returns cached geometric metrics for a part number if already computed.
   *
   * @param {string} partNumber
   * @returns {Object|null}
   */
  getPartMetrics(partNumber) {
    if (!partNumber) return null;
    return this.geometryPool.getMetrics(partNumber);
  }

  /**
   * Computes (once per unique part) and caches geometric metrics in GeometryPool.
   *
   * @param {string} partNumber
   * @param {Object} [opts={}]
   * @returns {Promise<Object|null>}
   */
  ensurePartMetrics(partNumber, opts = {}) {
    if (!partNumber) return Promise.resolve(null);
    return this.geometryPool.computeMetrics(partNumber, opts);
  }

  /**
   * Adds an instance to the assembly scene graph.
   *
   * @param {Object} record
   * @param {string} record.instance_name - Unique instance name (e.g. "Part001.1", "ac1:1")
   * @param {string} record.part_number - Component part number (e.g. "Part001", "Bolt_M8")
   * @param {string} [record.placement_status="placed"] - "placed" | "identity" | "unresolved" | "undecodable"
   * @param {number[]|null} [record.transform=null] - 7-tuple [tx, ty, tz, qw, qx, qy, qz]
   * @param {string} [record.pairing_rule]
   * @param {boolean} [record.has_position_attr]
   * @param {string} [record.classification_detail]
   * @param {Object} [options={}]
   * @param {THREE.BufferGeometry} [options.geometry] - Explicit geometry override
   * @param {THREE.Material} [options.material] - Explicit material override
   * @param {THREE.Group} [options.curves] - Explicit curves override
   * @returns {THREE.Group} - The created instance scene-graph node
   */
  addInstance(record, options = {}) {
    if (!record || !record.instance_name) {
      throw new Error("Cannot add instance: record must contain instance_name");
    }

    const instanceName = String(record.instance_name);
    const partNumber = String(record.part_number || "");
    const placementStatus = String(record.placement_status || STATUS_PLACED).toLowerCase();

    // 1. Resolve geometry from options or geometry pool
    let geomEntry = null;
    if (options.geometry) {
      geomEntry = {
        geometry: options.geometry,
        curves: options.curves || null,
        material: options.material || this.defaultMaterial,
      };
    } else if (partNumber && this.geometryPool.has(partNumber)) {
      geomEntry = this.geometryPool.get(partNumber);
    }

    // 2. Compose local transform matrix
    let localMatrix = new THREE.Matrix4();
    let basePos = new THREE.Vector3(0, 0, 0);
    let baseQuat = new THREE.Quaternion(0, 0, 0, 1);
    const baseScale = new THREE.Vector3(1, 1, 1);
    let isPlacedSpatial = false;

    if (placementStatus === STATUS_PLACED && record.transform && record.transform.length >= 7) {
      localMatrix = composeCatiaMatrix(record.transform);
      localMatrix.decompose(basePos, baseQuat, baseScale);
      isPlacedSpatial = true;
    } else if (placementStatus === STATUS_IDENTITY) {
      localMatrix.identity();
      basePos.set(0, 0, 0);
      baseQuat.set(0, 0, 0, 1);
      isPlacedSpatial = true;
    } else {
      // STATUS_UNRESOLVED or STATUS_UNDECODABLE:
      // Invariant: MUST NEVER default an undecodable placement to origin identity.
      // Anti-masking rule (Clause 3 of declared P4 Bar).
      localMatrix.identity();
      isPlacedSpatial = false;
    }

    // 3. Create the instance node in the scene graph
    const instanceGroup = new THREE.Group();
    instanceGroup.name = instanceName;
    instanceGroup.matrixAutoUpdate = false;
    instanceGroup.matrix.copy(localMatrix);
    instanceGroup.matrixWorldNeedsUpdate = true;

    // Attach mesh referencing shared BufferGeometry if resolved
    let mesh = null;
    if (geomEntry && geomEntry.geometry) {
      const mat = options.material || geomEntry.material || this.defaultMaterial;
      if (mat && "wireframe" in mat) {
        mat.wireframe = this.wireframe;
      }
      mesh = new THREE.Mesh(geomEntry.geometry, mat);
      mesh.name = `${instanceName}__mesh`;
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      mesh.renderOrder = 0;
      if (this.hiddenLineRemoved) {
        this._hlrSavedMaterials.set(mesh, mat);
        mesh.material = this.hlrMaterial;
      } else if (isPlacedSpatial && this.xrayEnabled && !this.ghostedTargetId) {
        this._savedMaterials.set(mesh, mat);
        mesh.material = this._getXrayMaterial(mat);
      }
      instanceGroup.add(mesh);

      // The crease-edge overlay: a LineSegments child sharing the
      // pool's once-built EdgesGeometry (one per unique part, never
      // per instance); visibility rides this.edgesEnabled || this.hiddenLineRemoved.
      if (geomEntry.edges) {
        const edgesLine = new THREE.LineSegments(
          geomEntry.edges,
          this.edgesMaterial
        );
        edgesLine.name = `${instanceName}__edges`;
        edgesLine.renderOrder = 1;
        edgesLine.visible = this.edgesEnabled || this.hiddenLineRemoved;
        instanceGroup.add(edgesLine);
      }

      // Attach curve overlay if present
      if (geomEntry.curves) {
        const curvesClone = geomEntry.curves.clone(true);
        curvesClone.name = `${instanceName}__curves`;
        curvesClone.visible = this.curvesVisible;
        instanceGroup.add(curvesClone);
      }
    }

    // Hide undecodable or unresolved instances from spatial rendering
    if (
      !isPlacedSpatial ||
      placementStatus === STATUS_UNDECODABLE ||
      (this.isolatedInstanceId !== null && instanceName !== this.isolatedInstanceId)
    ) {
      instanceGroup.visible = false;
    }

    // 4. Tag userData with required contract fields
    const threeMatrix = catiaToThreeMatrix(localMatrix, this.basisMatrix, this.basisInverseMatrix);
    instanceGroup.userData = {
      instanceName,
      partNumber,
      placementStatus,
      originalMatrix: localMatrix.clone(),
      currentMatrix: localMatrix.clone(),
      catiaMatrix: localMatrix.clone(),
      threeMatrix,
      transform: (record.transform && Array.isArray(record.transform)) ? [...record.transform] : null,
      pairingRule: record.pairing_rule || null,
      hasPositionAttr: !!record.has_position_attr,
      classificationDetail: record.classification_detail || null,
      basePosition: basePos.clone(),
      baseQuaternion: baseQuat.clone(),
      baseScale: baseScale.clone(),
      isPlacedSpatial,
      mesh,
    };

    // 5. Add to AssemblyRoot and registry
    const previousInstance = this.instances.get(instanceName);
    if (previousInstance) {
      const prevMesh = previousInstance.children.find((child) => child.isMesh);
      if (prevMesh && prevMesh.geometry) {
        const prevBucket = this._instancesByGeometry.get(prevMesh.geometry);
        if (prevBucket) {
          prevBucket.delete(previousInstance);
          if (prevBucket.size === 0) {
            this._instancesByGeometry.delete(prevMesh.geometry);
          }
        }
      }
    }

    this.root.add(instanceGroup);
    this.instances.set(instanceName, instanceGroup);
    this._pickableMeshesDirty = true;

    if (geomEntry && geomEntry.geometry) {
      let bucket = this._instancesByGeometry.get(geomEntry.geometry);
      if (!bucket) {
        bucket = new Set();
        this._instancesByGeometry.set(geomEntry.geometry, bucket);
      }
      bucket.add(instanceGroup);
    }

    // Refresh bounds and centroid (skipped during bulk loadAssembly, which recomputes once)
    if (!options._skipBoundsRecompute) {
      this._recomputeBoundsAndCentroid();
    }

    return instanceGroup;
  }

  /**
   * Ingests a decoded ProductStructureDocument and associates component .CATPart files
   * from a VirtualFileCatalog.
   *
   * @param {Object} productDoc - Decoded product structure document
   * @param {Object} [catalog=null] - VirtualFileCatalog instance from catalog.js
   * @param {Object} [options={}]
   * @param {(bytes: Uint8Array) => { vertices: Float32Array, triangles: Uint32Array, curves: Float32Array[], summary: any }} [options.decodeExport]
   * @param {any} [options.orbit] - Camera orbit controller to auto-frame
   * @param {boolean} [options.autoFrame=true]
   * @param {() => boolean} [options.isCancelled] - Cancellation predicate checked across awaits
   * @returns {Promise<{ totalInstances: number, placedInstances: number, identityInstances: number, unresolvedInstances: number, undecodableInstances: number, uniqueGeometries: number, cancelled?: boolean }>}
   */
  async loadAssembly(productDoc, catalog = null, options = {}) {
    if (!productDoc || !Array.isArray(productDoc.instances)) {
      throw new Error("Invalid product structure: missing instances array");
    }

    const isCancelled = typeof options.isCancelled === "function" ? options.isCancelled : () => false;

    if (isCancelled()) return createCancelledResult();

    // Reset previous assembly state and GPU geometry pool (§5.3)
    this.clear();
    this.geometryPool.dispose();

    const loadGeneration = this._sceneGeneration;
    const decodeFn = options.decodeExport;
    const failedParts = new Set();
    const failedPartDetails = new Map();
    const frameBudgetMs =
      typeof options.yieldBudgetMs === "number" && options.yieldBudgetMs >= 0
        ? options.yieldBudgetMs
        : LOAD_FRAME_BUDGET_MS;
    let sliceStart = nowMs();

    // 1. Resolve and decode geometries
    for (let index = 0; index < productDoc.instances.length; index += 1) {
      if (isCancelled()) return createCancelledResult();
      if (this._sceneGeneration !== loadGeneration) {
        return this._snapshotCounts();
      }
      const record = productDoc.instances[index];
      const partNumber = record.part_number;
      if (!partNumber) {
        options.onProgress?.({ completed: index + 1, total: productDoc.instances.length });
        if (nowMs() - sliceStart >= frameBudgetMs) {
          await yieldToMacrotask();
          sliceStart = nowMs();
        }
        continue;
      }

      const partKey = normalizePartNumber(partNumber).toLowerCase();
      if (
        !this.geometryPool.has(partNumber) &&
        !failedParts.has(partKey) &&
        catalog &&
        typeof catalog.resolvePart === "function"
      ) {
        const catEntry = catalog.resolvePart(partNumber);
        const outcome = await this._decodeCatalogEntry(partNumber, catEntry, {
          decodeFn,
          isCancelled,
          loadGeneration,
        });
        if (outcome.status === "cancelled") return createCancelledResult();
        if (outcome.status === "stale") return this._snapshotCounts();
        if (outcome.status === "ok") {
          const { item } = outcome;
          this.registerGeometry(
            item.partNumber,
            item.geometry,
            item.curves,
            item.summary,
            item.material,
          );
        } else if (outcome.status === "error") {
          failedParts.add(partKey);
          failedPartDetails.set(partKey, outcome.detail);
        }
      }
      if (isCancelled()) return createCancelledResult();
      options.onProgress?.({ completed: index + 1, total: productDoc.instances.length, partNumber });
      if (nowMs() - sliceStart >= frameBudgetMs) {
        await yieldToMacrotask();
        sliceStart = nowMs();
      }
    }

    if (this._sceneGeneration !== loadGeneration) {
      return this._snapshotCounts();
    }

    if (isCancelled()) return createCancelledResult();

    // 2. Instantiate all declared instances
    for (const record of productDoc.instances) {
      this._classifyAndAddInstance(record, failedParts, failedPartDetails);
    }

    // 3. Compute final bounds and centroid
    this._recomputeBoundsAndCentroid();

    // 4. Auto-frame camera if requested
    if (options.autoFrame !== false && options.orbit) {
      this.frameCamera(options.orbit);
    }

    // 5. Schedule lazy time-sliced crease-edge generation when enabled
    if (this.edgesEnabled) {
      this._schedulePendingEdges();
    }

    return this._snapshotCounts();
  }

  /**
   * Decodes a catalog entry via either its predecoded `getGeometry()` hook or
   * raw `getBytes()` + `decodeFn`, checking cancellation and scene generation
   * across every `await` and `catch` path.
   *
   * @private
   */
  async _decodeCatalogEntry(
    partNumber,
    catEntry,
    { decodeFn = null, isCancelled = () => false, loadGeneration = this._sceneGeneration } = {},
  ) {
    if (catEntry && typeof catEntry.getGeometry === "function") {
      try {
        const decoded = await catEntry.getGeometry();
        if (isCancelled()) {
          if (decoded?.geometry && typeof decoded.geometry.dispose === "function") {
            decoded.geometry.dispose();
          }
          return { status: "cancelled" };
        }
        if (this._sceneGeneration !== loadGeneration) {
          if (decoded?.geometry && typeof decoded.geometry.dispose === "function") {
            decoded.geometry.dispose();
          }
          return { status: "stale" };
        }
        if (decoded && decoded.geometry) {
          return {
            status: "ok",
            item: {
              partNumber,
              geometry: decoded.geometry,
              curves: decoded.curves || null,
              summary: decoded.summary || null,
              material: null,
            },
          };
        }
        return { status: "empty" };
      } catch (err) {
        if (isCancelled()) return { status: "cancelled" };
        if (this._sceneGeneration !== loadGeneration) return { status: "stale" };
        console.warn(`Failed to load predecoded geometry for part "${partNumber}":`, err);
        return { status: "error", detail: formatDecodeError(err) };
      }
    }

    if (catEntry && typeof catEntry.getBytes === "function" && decodeFn) {
      try {
        const bytes = await catEntry.getBytes();
        if (isCancelled()) return { status: "cancelled" };
        if (this._sceneGeneration !== loadGeneration) return { status: "stale" };
        if (bytes && bytes.length > 0) {
          const decoded = decodeFn(bytes);
          if (decoded?.triangles && decoded.triangles.length === 0) {
            return { status: "error", detail: "empty mesh: no surface triangles decoded" };
          }
          if (decoded && decoded.vertices && decoded.triangles) {
            const geometry = buildBufferGeometry(
              decoded.vertices,
              decoded.triangles,
              decoded.triColors || null,
            );
            const curves = decoded.curves ? buildCurvesGroup(decoded.curves) : null;
            if (decoded.mass_properties && decoded.summary && !decoded.summary.mass_properties) {
              decoded.summary.mass_properties = decoded.mass_properties;
            }
            const material = geometry.getAttribute("color")
              ? createDefaultAssemblyMaterial({ color: 0xffffff, vertexColors: true })
              : null;
            return {
              status: "ok",
              item: {
                partNumber,
                geometry,
                curves,
                summary: decoded.summary || null,
                material,
              },
            };
          }
        }
        return { status: "empty" };
      } catch (err) {
        if (isCancelled()) return { status: "cancelled" };
        if (this._sceneGeneration !== loadGeneration) return { status: "stale" };
        // Non-fatal part decode failure; logged and marked undecodable
        console.warn(`Failed to decode part "${partNumber}":`, err);
        return { status: "error", detail: formatDecodeError(err) };
      }
    }

    return { status: "empty" };
  }

  /**
   * Classifies an instance record against GeometryPool and recorded decode
   * failures, then adds it to the scene graph without recomputing bounds.
   *
   * @private
   */
  _classifyAndAddInstance(record, failedParts, failedPartDetails) {
    let status = record.placement_status || STATUS_PLACED;
    let classificationDetail = record.classification_detail || null;
    const partKey = normalizePartNumber(record.part_number).toLowerCase();
    // Distinguish decode failures (present in catalog, decode threw) from missing parts
    if (!this.geometryPool.has(record.part_number)) {
      if (failedParts.has(partKey)) {
        status = STATUS_UNDECODABLE;
        const decodeErr = failedPartDetails.get(partKey);
        classificationDetail = classificationDetail
          ? `${classificationDetail}; part decode failed: ${decodeErr}`
          : `part decode failed: ${decodeErr}`;
      } else if (status !== STATUS_UNDECODABLE) {
        status = STATUS_UNRESOLVED;
      }
    }

    return this.addInstance(
      {
        ...record,
        placement_status: status,
        classification_detail: classificationDetail,
      },
      { _skipBoundsRecompute: true },
    );
  }

  /**
   * Returns current instance and geometry-pool tallies.
   * @private
   */
  _snapshotCounts() {
    return {
      totalInstances: this.instances.size,
      placedInstances: this.getInstancesByStatus(STATUS_PLACED).length,
      identityInstances: this.getInstancesByStatus(STATUS_IDENTITY).length,
      unresolvedInstances: this.getInstancesByStatus(STATUS_UNRESOLVED).length,
      undecodableInstances: this.getInstancesByStatus(STATUS_UNDECODABLE).length,
      spatialInstances: this.getPlacedInstances().length,
      uniqueGeometries: this.geometryPool.uniqueGeometryCount,
    };
  }

  /**
   * Disposes GPU resources held by a staged geometry entry that was never
   * committed to GeometryPool (e.g. after stale-load cancellation).
   * @private
   */
  _disposeStagedGeometry(item) {
    if (!item) return;
    if (item.geometry && typeof item.geometry.dispose === "function") {
      item.geometry.dispose();
    }
    if (item.edges && typeof item.edges.dispose === "function") {
      item.edges.dispose();
    }
    if (
      item.material &&
      item.material !== this.defaultMaterial &&
      typeof item.material.dispose === "function"
    ) {
      item.material.dispose();
    }
    if (item.curves && typeof item.curves.traverse === "function") {
      item.curves.traverse((child) => {
        if (child.geometry && typeof child.geometry.dispose === "function") {
          child.geometry.dispose();
        }
        if (child.material && typeof child.material.dispose === "function") {
          child.material.dispose();
        }
      });
    }
  }

  /**
   * Incrementally resolves newly supplied parts into an already-loaded assembly
   * without calling clear() or disposing existing GeometryPool entries.
   *
   * Decodes only the specified (or currently unresolved/undecodable) unique part
   * numbers, updates only the affected scene-graph instances, recomputes bounds
   * and centroid once, and applies active display settings (wireframe, curves,
   * crease-edge scheduling, exploded offset, ghosting/isolation).
   *
   * @param {Object} productDoc - Previously decoded ProductStructureDocument
   * @param {Object} [catalog=null] - VirtualFileCatalog containing newly registered parts
   * @param {Object} [options={}]
   * @param {Iterable<string>} [options.partNumbers] - Explicit candidate part numbers to decode
   * @param {(bytes: Uint8Array) => { vertices: Float32Array, triangles: Uint32Array, curves?: Float32Array[], summary?: any, triColors?: Uint8Array, mass_properties?: any }} [options.decodeExport]
   * @param {() => boolean} [options.isCancelled] - Cancellation predicate checked across awaits
   * @param {number} [options.yieldBudgetMs]
   * @param {(info: { completed: number, total: number, partNumber?: string }) => void} [options.onProgress]
   * @returns {Promise<{ totalInstances: number, placedInstances: number, identityInstances: number, unresolvedInstances: number, undecodableInstances: number, spatialInstances: number, uniqueGeometries: number, updatedInstanceNames?: string[], cancelled?: boolean }>}
   */
  async resolveIncrementalParts(productDoc, catalog = null, options = {}) {
    if (!productDoc || !Array.isArray(productDoc.instances)) {
      throw new Error("Invalid product structure: missing instances array");
    }

    const isCancelled = typeof options.isCancelled === "function" ? options.isCancelled : () => false;

    if (isCancelled()) return createCancelledResult();

    const loadGeneration = this._sceneGeneration;
    const decodeFn = options.decodeExport;
    const frameBudgetMs =
      typeof options.yieldBudgetMs === "number" && options.yieldBudgetMs >= 0
        ? options.yieldBudgetMs
        : LOAD_FRAME_BUDGET_MS;

    // 1. Collect unique candidate part numbers not yet present in GeometryPool
    const candidateKeys = new Set();
    const uniquePartNumbers = [];
    const addCandidate = (pn) => {
      if (!pn) return;
      const partKey = normalizePartNumber(pn).toLowerCase();
      if (!partKey || candidateKeys.has(partKey)) return;
      if (this.geometryPool.has(pn)) return;
      candidateKeys.add(partKey);
      uniquePartNumbers.push(pn);
    };

    if (options.partNumbers) {
      for (const pn of options.partNumbers) {
        addCandidate(pn);
      }
    } else {
      for (const record of productDoc.instances) {
        const inst = this.instances.get(record.instance_name);
        const curStatus = inst?.userData?.placementStatus ?? record.placement_status;
        if (
          (curStatus === STATUS_UNRESOLVED || curStatus === STATUS_UNDECODABLE) &&
          record.part_number &&
          catalog &&
          typeof catalog.resolvePart === "function" &&
          catalog.resolvePart(record.part_number)
        ) {
          addCandidate(record.part_number);
        }
      }
    }

    if (uniquePartNumbers.length === 0) {
      return { ...this._snapshotCounts(), updatedInstanceNames: [] };
    }

    // 2. Decode only the newly matched unique part numbers, staging geometries
    //    locally so cancellation disposes orphaned buffers cleanly.
    const stagedGeometries = new Map();
    const failedParts = new Set();
    const failedPartDetails = new Map();
    const disposeAllStaged = () => {
      for (const item of stagedGeometries.values()) {
        this._disposeStagedGeometry(item);
      }
      stagedGeometries.clear();
    };

    let sliceStart = nowMs();
    for (let index = 0; index < uniquePartNumbers.length; index += 1) {
      if (isCancelled()) {
        disposeAllStaged();
        return createCancelledResult();
      }
      if (this._sceneGeneration !== loadGeneration) {
        disposeAllStaged();
        return this._snapshotCounts();
      }

      const partNumber = uniquePartNumbers[index];
      const partKey = normalizePartNumber(partNumber).toLowerCase();
      const catEntry =
        catalog && typeof catalog.resolvePart === "function"
          ? catalog.resolvePart(partNumber)
          : null;

      const outcome = await this._decodeCatalogEntry(partNumber, catEntry, {
        decodeFn,
        isCancelled,
        loadGeneration,
      });
      if (outcome.status === "cancelled") {
        disposeAllStaged();
        return createCancelledResult();
      }
      if (outcome.status === "stale") {
        disposeAllStaged();
        return this._snapshotCounts();
      }
      if (outcome.status === "ok") {
        stagedGeometries.set(partKey, outcome.item);
      } else if (outcome.status === "error") {
        failedParts.add(partKey);
        failedPartDetails.set(partKey, outcome.detail);
      }

      if (isCancelled()) {
        disposeAllStaged();
        return createCancelledResult();
      }
      options.onProgress?.({ completed: index + 1, total: uniquePartNumbers.length, partNumber });
      if (nowMs() - sliceStart >= frameBudgetMs) {
        await yieldToMacrotask();
        sliceStart = nowMs();
      }
    }

    if (isCancelled()) {
      disposeAllStaged();
      return createCancelledResult();
    }
    if (this._sceneGeneration !== loadGeneration) {
      disposeAllStaged();
      return this._snapshotCounts();
    }

    // 3. Commit newly decoded geometries into GeometryPool without touching existing entries
    for (const item of stagedGeometries.values()) {
      this.registerGeometry(
        item.partNumber,
        item.geometry,
        item.curves,
        item.summary,
        item.material,
      );
    }
    stagedGeometries.clear();

    // 4. Update only affected instances in the scene graph
    const updatedInstanceNames = [];
    for (const record of productDoc.instances) {
      const partKey = normalizePartNumber(record.part_number).toLowerCase();
      if (!candidateKeys.has(partKey)) continue;

      const existing = this.instances.get(record.instance_name);
      const curStatus = existing?.userData?.placementStatus ?? null;
      if (
        existing &&
        curStatus !== STATUS_UNRESOLVED &&
        curStatus !== STATUS_UNDECODABLE
      ) {
        continue;
      }

      if (existing) {
        this.root.remove(existing);
      }

      this._classifyAndAddInstance(record, failedParts, failedPartDetails);
      updatedInstanceNames.push(record.instance_name);
    }

    // 5. Re-apply active exploded offset & ghosting, then recompute bounds/centroid once
    if (this.explodedScale > 0) {
      this.assemblyCentroid.copy(computeAssemblyCentroid(this.instances, "positions"));
      this.setExplodedScale(this.explodedScale);
    }
    if (this.ghostedTargetId) {
      this.ghostOthers(this.ghostedTargetId, true);
    }
    this._recomputeBoundsAndCentroid();

    // 6. Schedule lazy crease-edge generation for newly added pool entries only
    if (this.edgesEnabled || this.hiddenLineRemoved) {
      this._schedulePendingEdges();
    }

    return {
      ...this._snapshotCounts(),
      updatedInstanceNames,
    };
  }

  /**
   * Recomputes aggregate bounding box and centroid across all placed instances.
   * @private
   */
  _recomputeBoundsAndCentroid() {
    this.catiaBoundingBox.makeEmpty();
    this.worldBoundingBox.makeEmpty();

    const placed = this.getPlacedInstances();
    if (placed.length === 0) {
      this.assemblyCentroid.set(0, 0, 0);
      this.worldBoundingSphere.set(new THREE.Vector3(0, 0, 0), 0);
      return;
    }

    // Compute bounding box in local CATIA coordinates (inside AssemblyRoot)
    for (const inst of placed) {
      const instBox = new THREE.Box3();
      inst.traverse((child) => {
        if (child.isMesh && child.geometry) {
          if (!child.geometry.boundingBox) child.geometry.computeBoundingBox();
          if (child.geometry.boundingBox) {
            instBox.union(child.geometry.boundingBox);
          }
        }
      });
      if (!instBox.isEmpty()) {
        instBox.applyMatrix4(inst.matrix);
        this.catiaBoundingBox.union(instBox);
      }
    }

    // World bounding box (transformed by AssemblyRoot's basis matrix)
    if (!this.catiaBoundingBox.isEmpty()) {
      this.worldBoundingBox.copy(this.catiaBoundingBox).applyMatrix4(this.root.matrix);
      this.worldBoundingBox.getBoundingSphere(this.worldBoundingSphere);
    } else {
      this.worldBoundingSphere.set(new THREE.Vector3(0, 0, 0), 0);
    }

    // Compute centroid of base positions
    this.assemblyCentroid.copy(computeAssemblyCentroid(this.instances, "positions"));
  }

  /**
   * Retrieves an instance node by name.
   * @param {string} instanceName
   * @returns {THREE.Group|null}
   */
  getInstance(instanceName) {
    return this.instances.get(instanceName) || null;
  }

  /**
   * Checks whether an instance is present.
   * @param {string} instanceName
   * @returns {boolean}
   */
  hasInstance(instanceName) {
    return this.instances.has(instanceName);
  }

  /**
   * Returns all instance scene nodes.
   * @returns {THREE.Group[]}
   */
  getAllInstances() {
    return Array.from(this.instances.values());
  }

  /**
   * Returns all placed spatial instances (STATUS_PLACED and STATUS_IDENTITY).
   * @returns {THREE.Group[]}
   */
  getPlacedInstances() {
    return Array.from(this.instances.values()).filter((inst) => {
      const status = inst.userData && inst.userData.placementStatus;
      return (status === STATUS_PLACED || status === STATUS_IDENTITY) && inst.userData.isPlacedSpatial;
    });
  }

  /**
   * Returns instances filtered by placement status.
   * @param {string} status
   * @returns {THREE.Group[]}
   */
  getInstancesByStatus(status) {
    const s = String(status).toLowerCase();
    return Array.from(this.instances.values()).filter(
      (inst) => inst.userData && inst.userData.placementStatus === s
    );
  }

  // --- Interactive Exploded View ---------------------------------------------

  /**
   * Applies an exploded view displacement to all placed instances.
   *
   * @param {number} scale - Lambda >= 0
   * @param {Object} [options={}]
   * @param {THREE.Vector3} [options.centroid]
   * @returns {number} The applied scale
   */
  setExplodedScale(scale, options = {}) {
    const lambda = Math.max(0.0, Number(scale) || 0.0);
    this.explodedScale = lambda;

    const centroid = options.centroid || this.assemblyCentroid;
    const placed = this.getPlacedInstances();

    for (const inst of placed) {
      const userData = inst.userData;
      if (!userData || !userData.basePosition) continue;

      const newPos = computeExplodedPosition(userData.basePosition, centroid, lambda, options);

      // Re-compose matrix with displaced position while strictly preserving orientation and scale
      inst.matrix.compose(newPos, userData.baseQuaternion, userData.baseScale);
      userData.currentMatrix.copy(inst.matrix);
      inst.matrixWorldNeedsUpdate = true;
    }

    return lambda;
  }

  /**
   * Current exploded view scale.
   * @returns {number}
   */
  getExplodedScale() {
    return this.explodedScale;
  }

  // --- Auto-Framing & Bounding Spheres -----------------------------------------

  /**
   * Computes the aggregate bounding box.
   *
   * @param {"catia"|"world"} [space="world"]
   * @returns {THREE.Box3}
   */
  computeBoundingBox(space = "world") {
    this._recomputeBoundsAndCentroid();
    return space === "catia"
      ? this.catiaBoundingBox.clone()
      : this.worldBoundingBox.clone();
  }

  /**
   * Computes the bounding box of a single instance in CATIA or world space.
   * Returns an empty THREE.Box3 if the instance is missing or has no mesh geometry.
   *
   * @param {string} instanceId
   * @param {"catia"|"world"} [space="world"]
   * @returns {THREE.Box3}
   */
  computeInstanceBoundingBox(instanceId, space = "world") {
    const box = new THREE.Box3();
    const inst = this.getInstance(instanceId);
    if (!inst) return box;

    inst.traverse((child) => {
      if (child.isMesh && child.geometry) {
        if (!child.geometry.boundingBox) child.geometry.computeBoundingBox();
        if (child.geometry.boundingBox) {
          box.union(child.geometry.boundingBox);
        }
      }
    });

    if (box.isEmpty()) return box;

    box.applyMatrix4(inst.matrix);
    if (space !== "catia") {
      box.applyMatrix4(this.root.matrix);
    }
    return box;
  }

  /**
   * Computes the aggregate bounding sphere.
   *
   * @param {"catia"|"world"} [space="world"]
   * @returns {{ center: THREE.Vector3, radius: number, sphere: THREE.Sphere }}
   */
  computeBoundingSphere(space = "world") {
    this._recomputeBoundsAndCentroid();
    if (space === "catia") {
      const sphere = new THREE.Sphere();
      this.catiaBoundingBox.getBoundingSphere(sphere);
      return { center: sphere.center, radius: sphere.radius, sphere };
    }
    return {
      center: this.worldBoundingSphere.center.clone(),
      radius: this.worldBoundingSphere.radius,
      sphere: this.worldBoundingSphere.clone(),
    };
  }

  /**
   * Retrieves or computes the aggregate bounding sphere.
   *
   * @param {"catia"|"world"} [space="world"]
   * @returns {{ center: THREE.Vector3, radius: number, sphere: THREE.Sphere }}
   */
  getBoundingSphere(space = "world") {
    return this.computeBoundingSphere(space);
  }

  /**
   * Frames the camera orbit on the aggregate bounding sphere.
   *
   * @param {any} orbit - Orbit controller with frame(center, radius) method (createCadOrbit in site/viewer/cadviews.js)
   * @param {THREE.Camera} [camera=null]
   * @returns {THREE.Sphere}
   */
  frameCamera(orbit, camera = null) {
    const { center, radius, sphere } = this.computeBoundingSphere("world");
    const safeRadius = Math.max(radius, 1e-4);

    if (orbit && typeof orbit.frame === "function") {
      orbit.frame(center, safeRadius);
    } else if (camera) {
      camera.position.set(center.x, center.y + safeRadius * 1.5, center.z + safeRadius * 2.0);
      camera.lookAt(center);
    }
    return sphere;
  }

  /**
   * Frames the camera orbit on a specific instance's bounding sphere.
   *
   * @param {string} instanceId
   * @param {any} orbit
   * @param {THREE.Camera} [camera=null]
   * @returns {THREE.Sphere|null}
   */
  frameInstance(instanceId, orbit, camera = null) {
    const box = this.computeInstanceBoundingBox(instanceId, "world");
    if (box.isEmpty()) return null;

    const sphere = new THREE.Sphere();
    box.getBoundingSphere(sphere);
    const safeRadius = Math.max(sphere.radius, 1e-4);

    if (orbit && typeof orbit.frame === "function") {
      orbit.frame(sphere.center, safeRadius);
    } else if (camera) {
      camera.position.set(sphere.center.x, sphere.center.y + safeRadius * 1.5, sphere.center.z + safeRadius * 2.0);
      camera.lookAt(sphere.center);
    }
    return sphere;
  }

  /**
   * Retrieves comprehensive transform inspector details for an instance:
   * raw 7-tuple, translation [tx, ty, tz] in mm, quaternion [qw, qx, qy, qz],
   * computed Euler angles in degrees, and rotation axis/angle.
   *
   * @param {string} instanceId
   * @returns {Object|null}
   */
  getInstanceTransformInfo(instanceId) {
    const inst = this.getInstance(instanceId);
    if (!inst || !inst.userData) return null;

    const ud = inst.userData;
    const basePos = ud.basePosition || new THREE.Vector3();
    const baseQuat = ud.baseQuaternion || new THREE.Quaternion(0, 0, 0, 1);

    const eulerDeg = computeEulerDegrees(baseQuat);
    const { axis, angleDeg, angleRad } = computeAxisAngle(baseQuat);

    return {
      instanceName: ud.instanceName,
      partNumber: ud.partNumber,
      placementStatus: ud.placementStatus,
      pairingRule: ud.pairingRule,
      hasPositionAttr: ud.hasPositionAttr,
      translation: [basePos.x, basePos.y, basePos.z],
      quaternion: [baseQuat.w, baseQuat.x, baseQuat.y, baseQuat.z],
      eulerDeg,
      axis: [axis.x, axis.y, axis.z],
      angleDeg,
      angleRad,
      rawTransform: ud.transform,
      classificationDetail: ud.classificationDetail,
    };
  }

  // --- Visibility & Isolation Controls ----------------------------------------

  /**
   * Sets visibility of an instance by name.
   *
   * @param {string} instanceId
   * @param {boolean} visible
   * @returns {boolean} Whether instance was found
   */
  setInstanceVisibility(instanceId, visible) {
    const inst = this.getInstance(instanceId);
    if (!inst) return false;
    inst.visible = !!visible && !!inst.userData?.isPlacedSpatial;
    this._pickableMeshesDirty = true;
    return true;
  }

  /**
   * Gets visibility of an instance by name.
   *
   * @param {string} instanceId
   * @returns {boolean}
   */
  getInstanceVisibility(instanceId) {
    const inst = this.getInstance(instanceId);
    return inst ? inst.visible : false;
  }

  /**
   * Toggles visibility of an instance.
   *
   * @param {string} instanceId
   * @returns {boolean}
   */
  toggleInstanceVisibility(instanceId) {
    const inst = this.getInstance(instanceId);
    if (!inst) return false;
    inst.visible = !inst.visible && !!inst.userData?.isPlacedSpatial;
    this._pickableMeshesDirty = true;
    return inst.visible;
  }

  /**
   * Isolates an instance: hides all other instances.
   * If instanceId is null or matches current isolation, restores all instances.
   *
   * @param {string|null} instanceId
   * @param {boolean} [isolate] - Wanted state; without it the call toggles.
   * @returns {string|null} The currently isolated instance ID, or null
   */
  isolateInstance(instanceId, isolate) {
    // Without `isolate` the call toggles. With it the caller states the wanted
    // state, so repeating a call does not undo it.
    const restore =
      isolate === undefined ? this.isolatedInstanceId === instanceId : !isolate;
    if (!instanceId || restore) {
      return this.clearIsolation();
    }

    const target = this.getInstance(instanceId);
    if (!target) return null;
    // Isolating an instance with no spatial placement would only blank the view.
    if (!target.userData?.isPlacedSpatial) return this.isolatedInstanceId;

    this.isolatedInstanceId = instanceId;
    for (const inst of this.instances.values()) {
      inst.visible = (inst.name === instanceId);
    }
    this._pickableMeshesDirty = true;
    return instanceId;
  }

  /**
   * Clears active isolation, restoring visibility of all placed instances.
   *
   * @returns {null}
   */
  clearIsolation() {
    this.isolatedInstanceId = null;
    for (const inst of this.instances.values()) {
      const isSpatial = inst.userData && inst.userData.isPlacedSpatial;
      inst.visible = !!isSpatial;
    }
    this._pickableMeshesDirty = true;
    return null;
  }

  /**
   * Sets visibility of all instances at once.
   * When showing all, keeps unresolved and undecodable instances hidden
   * (preserving the anti-masking and spatial-only rendering invariants).
   *
   * @param {boolean} visible
   */
  setAllVisibility(visible) {
    const show = !!visible;
    for (const inst of this.instances.values()) {
      if (show) {
        const isSpatial = inst.userData && inst.userData.isPlacedSpatial;
        inst.visible = !!isSpatial;
      } else {
        inst.visible = false;
      }
    }
    this._pickableMeshesDirty = true;
  }

  /**
   * Returns a cached array of visible pickable THREE.Mesh nodes for non-recursive
   * raycasting (excluding __edges LineSegments, __curves overlays, and hidden instances).
   *
   * @returns {THREE.Mesh[]}
   */
  getPickableMeshes() {
    if (!this.root || this.root.visible === false) {
      return [];
    }
    if (this._pickableMeshesDirty) {
      const meshes = [];
      for (const inst of this.instances.values()) {
        if (!inst.visible) continue;
        const mesh = inst.userData && inst.userData.mesh;
        if (mesh && mesh.isMesh && mesh.visible !== false) {
          meshes.push(mesh);
        }
      }
      this._pickableMeshes = meshes;
      this._pickableMeshesDirty = false;
    }
    return this._pickableMeshes;
  }

  /**
   * Returns the un-swapped base material for an instance child mesh or edge line.
   *
   * @param {THREE.Object3D} obj
   * @returns {THREE.Material|null}
   */
  getOriginalMaterial(obj) {
    if (!obj) return null;
    return this._savedMaterials.get(obj) || obj.material || null;
  }

  /**
   * Returns a cached translucent X-ray clone of a shared GeometryPool material
   * without mutating the original material.
   *
   * @param {THREE.Material} baseMat
   * @returns {THREE.Material}
   * @private
   */
  _getXrayMaterial(baseMat) {
    let xrayMat = this._xrayMaterialCache.get(baseMat);
    if (!xrayMat) {
      xrayMat = typeof baseMat.clone === "function" ? baseMat.clone() : this.ghostMaterial;
      if (xrayMat !== this.ghostMaterial) {
        this._xrayMaterialCache.set(baseMat, xrayMat);
      }
    }
    if (xrayMat && xrayMat !== this.ghostMaterial) {
      xrayMat.transparent = true;
      xrayMat.opacity = this.xrayOpacity;
      xrayMat.depthWrite = false;
      xrayMat.side = THREE.DoubleSide;
      if ("wireframe" in xrayMat) {
        xrayMat.wireframe = this.wireframe;
      }
      xrayMat.needsUpdate = true;
    }
    return xrayMat;
  }

  /**
   * Syncs shading/color properties from original materials to cached X-ray clones
   * (e.g. after toggling Native colors or Even shading while X-ray is active).
   */
  syncXrayMaterialProperties() {
    for (const [baseMat, xrayMat] of this._xrayMaterialCache.entries()) {
      if (!baseMat || !xrayMat) continue;
      if (xrayMat.color && baseMat.color) xrayMat.color.copy(baseMat.color);
      if ("vertexColors" in xrayMat && "vertexColors" in baseMat) {
        xrayMat.vertexColors = baseMat.vertexColors;
      }
      if ("metalness" in xrayMat && "metalness" in baseMat) {
        xrayMat.metalness = baseMat.metalness;
      }
      if ("roughness" in xrayMat && "roughness" in baseMat) {
        xrayMat.roughness = baseMat.roughness;
      }
      if ("flatShading" in xrayMat && "flatShading" in baseMat) {
        xrayMat.flatShading = baseMat.flatShading;
      }
      if ("wireframe" in xrayMat) {
        xrayMat.wireframe = this.wireframe;
      }
      xrayMat.transparent = true;
      xrayMat.opacity = this.xrayOpacity;
      xrayMat.depthWrite = false;
      xrayMat.needsUpdate = true;
    }
  }

  /**
   * Disposes and clears all cached X-ray cloned materials.
   *
   * @private
   */
  _disposeXrayMaterials() {
    for (const xrayMat of this._xrayMaterialCache.values()) {
      if (xrayMat && typeof xrayMat.dispose === "function") {
        xrayMat.dispose();
      }
    }
    this._xrayMaterialCache.clear();
  }

  /**
   * Restores all mesh materials swapped during selection highlighting without
   * mutating shared geometry pool materials.
   *
   * @private
   */
  _restoreSelectionMaterials() {
    for (const [obj, origMat] of this._savedSelectionMaterials.entries()) {
      if (obj) {
        if (this._savedMaterials.has(obj)) {
          obj.material = this.ghostMaterial;
        } else {
          obj.material = origMat;
        }
        if (obj.isMesh && origMat && "wireframe" in origMat) {
          origMat.wireframe = this.wireframe;
        }
      }
    }
    this._savedSelectionMaterials.clear();
  }

  /**
   * Applies the shared selection highlight material to `instanceId` without
   * mutating shared GeometryPool materials.
   *
   * @private
   * @param {string} instanceId
   */
  _applySelectionHighlight(instanceId) {
    const target = this.getInstance(instanceId);
    if (!target || !target.userData || !target.userData.isPlacedSpatial) return;

    this.selectionMaterial.wireframe = this.wireframe;
    target.traverse((child) => {
      if (child.isMesh) {
        const origMat = this._savedMaterials.has(child)
          ? this._savedMaterials.get(child)
          : child.material;
        if (!this._savedSelectionMaterials.has(child)) {
          this._savedSelectionMaterials.set(child, origMat);
        }
        child.material = this.selectionMaterial;
      }
    });
  }

  /**
   * Highlights the specified instance in 3D using a non-mutating material swap.
   * Pass null/undefined to clear the active highlight.
   *
   * @param {string|null} instanceId
   * @returns {string|null} The highlighted instance ID, or null
   */
  setSelectedInstance(instanceId) {
    this._restoreSelectionMaterials();
    if (!instanceId) {
      this.selectedInstanceId = null;
      return null;
    }
    const target = this.getInstance(instanceId);
    if (!target || !target.userData || !target.userData.isPlacedSpatial) {
      this.selectedInstanceId = null;
      return null;
    }
    this.selectedInstanceId = instanceId;
    this._applySelectionHighlight(instanceId);
    return this.selectedInstanceId;
  }

  /**
   * Clears the active 3D selection highlight and restores original materials.
   *
   * @returns {null}
   */
  clearSelection() {
    this._restoreSelectionMaterials();
    this.selectedInstanceId = null;
    return null;
  }

  /**
   * Returns the currently highlighted instance ID, or null.
   *
   * @returns {string|null}
   */
  getSelectedInstanceId() {
    return this.selectedInstanceId;
  }

  /**
   * Restores all mesh and edge materials swapped during ghosting or X-ray without
   * mutating shared geometry pool materials.
   *
   * @private
   */
  _restoreGhostedMaterials() {
    for (const [obj, origMat] of this._savedMaterials.entries()) {
      if (obj) {
        if (this.hiddenLineRemoved && obj.isMesh) {
          obj.material = this.hlrMaterial;
        } else {
          obj.material = origMat;
          if (obj.isMesh && origMat && origMat !== this.hlrMaterial && "wireframe" in origMat) {
            origMat.wireframe = this.wireframe;
          }
        }
      }
    }
    this._savedMaterials.clear();
  }

  /**
   * Re-applies active Ghost Others or global X-ray materials cleanly on top of
   * restored original GeometryPool materials.
   *
   * @private
   */
  _applyDisplayMaterials() {
    this._restoreGhostedMaterials();

    if (this.ghostMaterial) {
      this.ghostMaterial.opacity = this.xrayOpacity;
      this.ghostMaterial.wireframe = this.wireframe;
      this.ghostMaterial.needsUpdate = true;
    }
    if (this.ghostEdgesMaterial) {
      this.ghostEdgesMaterial.opacity = computeXrayEdgeOpacity(true, this.xrayOpacity);
    }

    if (this.ghostedTargetId) {
      if (this.edgesMaterial) {
        this.edgesMaterial.opacity = 0.85;
      }
      for (const inst of this.instances.values()) {
        if (!inst.userData || !inst.userData.isPlacedSpatial) continue;
        if (inst.name === this.ghostedTargetId) continue;

        inst.traverse((child) => {
          if (child.isMesh) {
            if (!this._savedMaterials.has(child)) {
              this._savedMaterials.set(child, child.material);
            }
            child.material = this.ghostMaterial;
          } else if (child.name && child.name.endsWith("__edges")) {
            if (!this._savedMaterials.has(child)) {
              this._savedMaterials.set(child, child.material);
            }
            child.material = this.ghostEdgesMaterial;
          }
        });
      }
      return;
    }

    if (this.xrayEnabled && this.xrayOpacity < 1) {
      if (this.edgesMaterial) {
        this.edgesMaterial.opacity = computeXrayEdgeOpacity(true, this.xrayOpacity);
      }
      for (const inst of this.instances.values()) {
        if (!inst.userData || !inst.userData.isPlacedSpatial) continue;
        inst.traverse((child) => {
          if (child.isMesh && child.material) {
            if (!this._savedMaterials.has(child)) {
              this._savedMaterials.set(child, child.material);
            }
            child.material = this._getXrayMaterial(child.material);
          }
        });
      }
      return;
    }

    if (this.edgesMaterial) {
      this.edgesMaterial.opacity = 0.85;
    }
  }

  /**
   * Enables or disables global X-ray translucency and updates the active opacity
   * (also synced with Ghost Others unselected instances).
   *
   * @param {boolean} enabled
   * @param {number} [opacity01] - Opacity in [0.1, 0.9]
   */
  setXray(enabled, opacity01) {
    this.xrayEnabled = Boolean(enabled);
    if (typeof opacity01 === "number" && Number.isFinite(opacity01)) {
      this.xrayOpacity = Math.max(0.1, Math.min(0.9, opacity01));
    }
    this._applyDisplayMaterials();
  }

  /**
   * Updates the configured X-ray / ghost opacity without toggling global X-ray on.
   *
   * @param {number} opacity01 - Opacity in [0.1, 0.9]
   */
  setXrayOpacity(opacity01) {
    if (typeof opacity01 === "number" && Number.isFinite(opacity01)) {
      this.xrayOpacity = Math.max(0.1, Math.min(0.9, opacity01));
    }
    this._applyDisplayMaterials();
  }

  /**
   * Applies a shared translucent ghost material to all placed/identity instances
   * other than `instanceId`, keeping `instanceId` solid.
   * Never mutates shared GeometryPool materials in place.
   *
   * @param {string|null} instanceId - The instance to keep solid
   * @param {boolean} [enabled] - Explicit state; omits to toggle when matching current target
   * @returns {string|null} Active solid target instance ID, or null when ghosting is off
   */
  ghostOthers(instanceId, enabled) {
    const shouldClear =
      enabled === false ||
      !instanceId ||
      (enabled === undefined && this.ghostedTargetId === instanceId);
    if (shouldClear) {
      return this.clearGhosting();
    }

    const target = this.getInstance(instanceId);
    if (!target || !target.userData || !target.userData.isPlacedSpatial) {
      return this.clearGhosting();
    }

    const prevSelected = this.selectedInstanceId;
    this._restoreSelectionMaterials();
    this.ghostedTargetId = instanceId;
    this._applyDisplayMaterials();

    if (prevSelected) {
      this._applySelectionHighlight(prevSelected);
    }
    return this.ghostedTargetId;
  }

  /**
   * Clears active ghosting and restores the active X-ray or opaque state on all instances.
   *
   * @returns {null}
   */
  clearGhosting() {
    const prevSelected = this.selectedInstanceId;
    this._restoreSelectionMaterials();
    this.ghostedTargetId = null;
    this._applyDisplayMaterials();
    if (prevSelected) {
      this._applySelectionHighlight(prevSelected);
    }
    return null;
  }

  /**
   * Returns whether ghost-others mode is currently active.
   *
   * @returns {boolean}
   */
  isGhostingActive() {
    return this.ghostedTargetId !== null;
  }

  /**
   * Returns the instance ID currently kept solid in ghost-others mode, or null.
   *
   * @returns {string|null}
   */
  getGhostedTargetId() {
    return this.ghostedTargetId;
  }

  /**
   * Returns the underlying shaded material for a mesh even while ghosted or in HLR mode.
   *
   * @param {THREE.Object3D} mesh
   * @returns {THREE.Material|null}
   */
  getOriginalMaterial(mesh) {
    if (!mesh) return null;
    if (this._hlrSavedMaterials.has(mesh)) {
      return this._hlrSavedMaterials.get(mesh) || null;
    }
    if (this._savedMaterials.has(mesh)) {
      const saved = this._savedMaterials.get(mesh);
      return saved && saved !== this.hlrMaterial && saved !== this.ghostMaterial ? saved : null;
    }
    if (mesh.material && mesh.material !== this.ghostMaterial && mesh.material !== this.hlrMaterial) {
      return mesh.material;
    }
    return null;
  }

  /**
   * Sets wireframe mode on all instance materials.
   *
   * @param {boolean} wireframe
   */
  setWireframe(wireframe) {
    this.wireframe = !!wireframe;
    if (this.ghostMaterial) {
      this.ghostMaterial.wireframe = this.wireframe;
    }
    if (this.selectionMaterial) {
      this.selectionMaterial.wireframe = this.wireframe;
    }
    for (const xrayMat of this._xrayMaterialCache.values()) {
      if (xrayMat && "wireframe" in xrayMat) {
        xrayMat.wireframe = this.wireframe;
      }
    }
    for (const origMat of this._savedMaterials.values()) {
      if (origMat && origMat !== this.hlrMaterial && "wireframe" in origMat) {
        origMat.wireframe = this.wireframe;
      }
    }
    for (const origMat of this._hlrSavedMaterials.values()) {
      if (origMat && origMat !== this.hlrMaterial && "wireframe" in origMat) {
        origMat.wireframe = this.wireframe;
      }
    }
    for (const origMat of this._savedSelectionMaterials.values()) {
      if (origMat && "wireframe" in origMat) {
        origMat.wireframe = this.wireframe;
      }
    }
    for (const inst of this.instances.values()) {
      inst.traverse((child) => {
        if (child.isMesh && child.material && child.material !== this.hlrMaterial) {
          child.material.wireframe = this.wireframe;
        }
      });
    }
  }

  /**
   * Toggles Hidden Line Removed (HLR) technical line-art mode across all instances.
   * Swaps solid mesh materials to a background-matched depth occluder while preserving
   * original shaded materials and ghosting state, and forces crease edges on.
   *
   * @param {boolean} enabled
   */
  setHiddenLineRemoved(enabled) {
    const next = !!enabled;
    this.hiddenLineRemoved = next;
    if (next) {
      for (const inst of this.instances.values()) {
        inst.traverse((child) => {
          if (child.isMesh) {
            if (child.material === this.ghostMaterial) {
              const orig = this._savedMaterials.get(child);
              if (orig && orig !== this.hlrMaterial && !this._hlrSavedMaterials.has(child)) {
                this._hlrSavedMaterials.set(child, orig);
              }
              this._savedMaterials.set(child, this.hlrMaterial);
            } else if (child.material && child.material !== this.hlrMaterial) {
              if (!this._hlrSavedMaterials.has(child)) {
                this._hlrSavedMaterials.set(child, child.material);
              }
              child.material = this.hlrMaterial;
            }
          } else if (child.name && child.name.endsWith("__edges")) {
            child.visible = true;
          }
        });
      }
      this._schedulePendingEdges();
    } else {
      for (const [obj, origMat] of this._hlrSavedMaterials.entries()) {
        if (!obj) continue;
        if (obj.material === this.ghostMaterial) {
          this._savedMaterials.set(obj, origMat);
        } else {
          obj.material = origMat;
        }
        if (origMat && "wireframe" in origMat) {
          origMat.wireframe = this.wireframe;
        }
      }
      this._hlrSavedMaterials.clear();
      for (const inst of this.instances.values()) {
        inst.traverse((child) => {
          if (child.name && child.name.endsWith("__edges")) {
            child.visible = this.edgesEnabled;
          }
        });
      }
      if (!this.edgesEnabled) {
        this._cancelEdgeBuild();
      }
    }
  }

  /**
   * Syncs the HLR occluder fill color to the active viewport background.
   *
   * @param {string|number|THREE.Color} color
   */
  setHlrBackgroundColor(color) {
    if (this.hlrMaterial && this.hlrMaterial.color) {
      this.hlrMaterial.color.set(color);
    }
  }

  /**
   * Configures the HLR occluder for transparent PNG snapshot renders:
   * when true, disables color writes so meshes write only depth to occlude back edges.
   *
   * @param {boolean} transparent
   */
  setHlrTransparentPass(transparent) {
    if (this.hlrMaterial) {
      this.hlrMaterial.colorWrite = !transparent;
    }
  }

  /**
   * Cancels any pending background crease-edge generation timers and clears the queue.
   * @private
   */
  _cancelEdgeBuild() {
    this._edgeGeneration += 1;
    if (this._edgeTimerId !== null) {
      clearTimeout(this._edgeTimerId);
      this._edgeTimerId = null;
    }
    this._edgeQueue.length = 0;
    this._edgeQueueHead = 0;
    this._edgeQueuedSet.clear();
  }

  /**
   * Enqueues any pool entries whose crease-edge geometry has not yet been built
   * and starts the time-sliced background scheduler if not already running.
   * @private
   */
  _schedulePendingEdges() {
    if (!this.edgesEnabled && !this.hiddenLineRemoved) return;
    for (const [canonicalName, entry] of this.geometryPool.entries) {
      if (!entry.edges && entry.geometry && entry.geometry.index && !this._edgeQueuedSet.has(canonicalName)) {
        this._edgeQueue.push(canonicalName);
        this._edgeQueuedSet.add(canonicalName);
      }
    }
    if (this._edgeQueueHead >= this._edgeQueue.length || this._edgeTimerId !== null) return;
    const generation = this._edgeGeneration;
    this._edgeTimerId = setTimeout(() => {
      this._edgeTimerId = null;
      this._processEdgeSlice(generation);
    }, 0);
  }

  /**
   * Builds crease-edge geometries for queued pool entries within a single frame
   * budget slice, attaching shared LineSegments overlays to matching instances.
   *
   * @param {number} generation
   * @private
   */
  _processEdgeSlice(generation) {
    if (generation !== this._edgeGeneration || (!this.edgesEnabled && !this.hiddenLineRemoved)) return;
    if (this._edgeQueueHead >= this._edgeQueue.length) {
      this._edgeQueue.length = 0;
      this._edgeQueueHead = 0;
      return;
    }

    const sliceStart = nowMs();
    while (this._edgeQueueHead < this._edgeQueue.length) {
      if (generation !== this._edgeGeneration || (!this.edgesEnabled && !this.hiddenLineRemoved)) return;
      const canonicalName = this._edgeQueue[this._edgeQueueHead];
      this._edgeQueueHead += 1;
      this._edgeQueuedSet.delete(canonicalName);
      const entry = this.geometryPool.entries.get(canonicalName);
      if (!entry || entry.edges || !entry.geometry || !entry.geometry.index) continue;

      entry.edges = new THREE.EdgesGeometry(entry.geometry, this.edgeThresholdAngle);
      const matchingInstances = this._instancesByGeometry.get(entry.geometry);
      if (matchingInstances) {
        for (const inst of matchingInstances) {
          const edgesName = `${inst.name}__edges`;
          if (inst.children.some((child) => child.name === edgesName)) continue;
          const isGhostedInst =
            Boolean(this.ghostedTargetId) &&
            inst.userData &&
            inst.userData.isPlacedSpatial &&
            inst.name !== this.ghostedTargetId;
          const edgesLine = new THREE.LineSegments(
            entry.edges,
            isGhostedInst ? this.ghostEdgesMaterial : this.edgesMaterial,
          );
          if (isGhostedInst) {
            this._savedMaterials.set(edgesLine, this.edgesMaterial);
          }
          edgesLine.name = edgesName;
          edgesLine.renderOrder = 1;
          edgesLine.visible = this.edgesEnabled || this.hiddenLineRemoved;
          inst.add(edgesLine);
        }
      }

      if (nowMs() - sliceStart >= this._edgeSliceBudgetMs) {
        break;
      }
    }

    if (this._edgeQueueHead >= this._edgeQueue.length) {
      this._edgeQueue.length = 0;
      this._edgeQueueHead = 0;
    }

    if (this._onEdgesUpdated) {
      this._onEdgesUpdated();
    }

    if (
      this._edgeQueueHead < this._edgeQueue.length &&
      generation === this._edgeGeneration &&
      (this.edgesEnabled || this.hiddenLineRemoved) &&
      this._edgeTimerId === null
    ) {
      this._edgeTimerId = setTimeout(() => {
        this._edgeTimerId = null;
        this._processEdgeSlice(generation);
      }, 0);
    }
  }

  /**
   * Updates the shared crease-edge material color across all instances.
   *
   * @param {string|number|THREE.Color} color
   */
  setEdgeColor(color) {
    if (this.edgesMaterial && this.edgesMaterial.color) {
      this.edgesMaterial.color.set(color);
    }
  }

  /**
   * Updates the crease-edge threshold angle (0..90 degrees) and rebuilds
   * pool EdgesGeometry entries lazily when edges are enabled.
   *
   * @param {number} angleDeg
   */
  setEdgeAngle(angleDeg) {
    const next = Math.max(0, Math.min(90, Math.round(Number(angleDeg))));
    if (!Number.isFinite(next) || next === this.edgeThresholdAngle) return;
    this.edgeThresholdAngle = next;
    this._cancelEdgeBuild();
    for (const inst of this.instances.values()) {
      for (let i = inst.children.length - 1; i >= 0; i--) {
        const child = inst.children[i];
        if (child.name && child.name.endsWith("__edges")) {
          inst.remove(child);
        }
      }
    }
    for (const entry of this.geometryPool.entries.values()) {
      if (entry.edges) {
        entry.edges.dispose();
        entry.edges = null;
      }
    }
    if (this.edgesEnabled || this.hiddenLineRemoved) {
      this._schedulePendingEdges();
    }
  }

  /**
   * Toggles the CATIA-style crease-edge overlays across all instances
   * (each overlay shares its pool entry's once-built EdgesGeometry).
   *
   * @param {boolean} enabled
   */
  setEdges(enabled) {
    this.edgesEnabled = !!enabled;
    const showEdges = this.edgesEnabled || this.hiddenLineRemoved;
    for (const inst of this.instances.values()) {
      inst.traverse((child) => {
        if (child.name && child.name.endsWith("__edges")) {
          child.visible = showEdges;
        }
      });
    }
    if (showEdges) {
      this._schedulePendingEdges();
    } else {
      this._cancelEdgeBuild();
    }
  }

  /**
   * Toggles visibility of curve overlays across all instances.
   *
   * @param {boolean} visible
   */
  setCurvesVisible(visible) {
    this.curvesVisible = !!visible;
    for (const inst of this.instances.values()) {
      inst.traverse((child) => {
        if (child.name && child.name.endsWith("__curves")) {
          child.visible = this.curvesVisible;
        }
      });
    }
  }

  // --- Reset & Disposal Lifecycle ---------------------------------------------

  /**
   * Clears all instance nodes from the AssemblyRoot without disposing the shared geometry pool.
   */
  clear() {
    this._sceneGeneration += 1;
    this._cancelEdgeBuild();
    this.clearSelection();
    this.clearGhosting();
    this._restoreGhostedMaterials();
    this.ghostedTargetId = null;
    this._disposeXrayMaterials();
    this._hlrSavedMaterials.clear();
    for (const inst of this.instances.values()) {
      this.root.remove(inst);
    }
    this.instances.clear();
    this._instancesByGeometry.clear();
    this._pickableMeshes = [];
    this._pickableMeshesDirty = true;
    this.explodedScale = 0.0;
    this.isolatedInstanceId = null;
    this.catiaBoundingBox.makeEmpty();
    this.worldBoundingBox.makeEmpty();
    this.worldBoundingSphere.set(new THREE.Vector3(0, 0, 0), 0);
    this.assemblyCentroid.set(0, 0, 0);
  }

  /**
   * Completely disposes all GPU geometry, material, and curve resources,
   * removes the AssemblyRoot from the scene, and cleans up all state.
   */
  dispose() {
    this.clear();
    this._sceneGeneration += 1;
    this._cancelEdgeBuild();
    if (this.edgesMaterial && typeof this.edgesMaterial.dispose === "function") {
      this.edgesMaterial.dispose();
    }
    if (this.ghostMaterial && typeof this.ghostMaterial.dispose === "function") {
      this.ghostMaterial.dispose();
    }
    if (this.ghostEdgesMaterial && typeof this.ghostEdgesMaterial.dispose === "function") {
      this.ghostEdgesMaterial.dispose();
    }
    if (this.selectionMaterial && typeof this.selectionMaterial.dispose === "function") {
      this.selectionMaterial.dispose();
    }
    if (this.hlrMaterial && typeof this.hlrMaterial.dispose === "function") {
      this.hlrMaterial.dispose();
    }
    this.geometryPool.dispose();
    if (this.scene) {
      this.scene.remove(this.root);
    }
  }
}
