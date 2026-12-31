/* Client-side multi-format 3D mesh serializer for CARDIS browser viewer.
   Pure ES module over pinned three.module.min.js — no bundler, no DOM,
   no network calls.

   Supported formats:
   - Binary STL (.stl)
   - Wavefront OBJ (.obj) with per-instance o/g groups
   - Binary glTF 2.0 (.glb) with shared geometry buffers, node hierarchy, and COLOR_0
   - JSON glTF 2.0 (.gltf) with embedded base64 data URI buffer
*/

import * as THREE from "./three.module.min.js";

const STATUS_PLACED = "placed";
const STATUS_IDENTITY = "identity";

const FORMAT_META = {
  stl: { mime: "model/stl", extension: "stl" },
  obj: { mime: "text/plain;charset=utf-8", extension: "obj" },
  glb: { mime: "model/gltf-binary", extension: "glb" },
  gltf: { mime: "model/gltf+json", extension: "gltf" },
};

const GLTF_ARRAY_BUFFER = 34962;
const GLTF_ELEMENT_ARRAY_BUFFER = 34963;
const GLTF_UNSIGNED_SHORT = 5123;
const GLTF_UNSIGNED_INT = 5125;
const GLTF_FLOAT = 5126;
const GLTF_TRIANGLES = 4;

const GLB_MAGIC = 0x46546c67; // "glTF"
const GLB_VERSION = 2;
const GLB_CHUNK_JSON = 0x4e4f534a; // "JSON"
const GLB_CHUNK_BIN = 0x004e4942; // "BIN\0"

const DEFAULT_BASE_COLOR = [0.824, 0.824, 1.0, 1.0];
const WHITE_BASE_COLOR = [1.0, 1.0, 1.0, 1.0];

/**
 * Strips a trailing file extension and produces a safe base filename.
 * @param {string|null|undefined} name
 * @returns {string}
 */
export function baseExportName(name) {
  const raw = String(name || "cardis-model").trim();
  const stripped = raw.replace(/\.[^./\\]+$/, "");
  return stripped || "cardis-model";
}

/**
 * Sanitizes an object/group identifier for Wavefront OBJ output.
 * @param {string} name
 * @param {number} fallbackIndex
 * @returns {string}
 */
export function sanitizeObjName(name, fallbackIndex = 0) {
  const cleaned = String(name || "")
    .trim()
    .replace(/[\r\n\t\s]+/g, "_")
    .replace(/[^\x21-\x7e]/g, "_");
  return cleaned || `mesh_${fallbackIndex + 1}`;
}

/**
 * Counts triangles in a BufferGeometry (respecting drawRange if set).
 * @param {THREE.BufferGeometry|null|undefined} geometry
 * @returns {number}
 */
export function countGeometryTriangles(geometry) {
  if (!geometry) return 0;
  const pos = geometry.getAttribute("position");
  if (!pos || pos.count === 0) return 0;
  const idx = geometry.getIndex();
  const rawCount = idx ? idx.count : pos.count;
  const dr = geometry.drawRange;
  let count = rawCount;
  if (dr && Number.isFinite(dr.count) && dr.count >= 0 && dr.count < rawCount) {
    count = Math.min(dr.count, Math.max(0, rawCount - (dr.start || 0)));
  }
  return (count / 3) | 0;
}

/**
 * Extracts compact indexed mesh buffers from a THREE.BufferGeometry.
 * When the index references only a subset of vertices (such as per-body
 * component draw ranges in part mode), vertices are compacted so hidden
 * geometry is never leaked and accessor min/max bounds remain exact.
 *
 * @param {THREE.BufferGeometry} geometry
 * @returns {{
 *   positions: Float32Array,
 *   normals: Float32Array|null,
 *   colors: Float32Array|null,
 *   indices: Uint32Array,
 *   vertexCount: number,
 *   triangleCount: number,
 *   min: [number, number, number],
 *   max: [number, number, number],
 * }}
 */
export function extractIndexedMeshData(geometry) {
  const posAttr = geometry.getAttribute("position");
  if (!posAttr || posAttr.count === 0) {
    return {
      positions: new Float32Array(0),
      normals: null,
      colors: null,
      indices: new Uint32Array(0),
      vertexCount: 0,
      triangleCount: 0,
      min: [0, 0, 0],
      max: [0, 0, 0],
    };
  }
  const normAttr = geometry.getAttribute("normal") || null;
  const colorAttr = geometry.getAttribute("color") || null;
  const indexAttr = geometry.getIndex();

  const rawTotal = indexAttr ? indexAttr.count : posAttr.count;
  const dr = geometry.drawRange;
  const start = dr && dr.start > 0 ? dr.start : 0;
  const count =
    dr && Number.isFinite(dr.count) && dr.count >= 0 && dr.count < rawTotal
      ? Math.min(dr.count, Math.max(0, rawTotal - start))
      : rawTotal - start;
  const triCount = (count / 3) | 0;
  const idxCount = triCount * 3;

  if (triCount === 0) {
    return {
      positions: new Float32Array(0),
      normals: null,
      colors: null,
      indices: new Uint32Array(0),
      vertexCount: 0,
      triangleCount: 0,
      min: [0, 0, 0],
      max: [0, 0, 0],
    };
  }

  // Remap referenced vertices into a compact array [0..usedCount-1]
  const totalSrcVerts = posAttr.count;
  const remap = new Int32Array(totalSrcVerts);
  remap.fill(-1);
  const usedSrc = [];
  const outIndices = new Uint32Array(idxCount);

  if (indexAttr) {
    const srcIdx = indexAttr.array;
    for (let i = 0; i < idxCount; i++) {
      const vi = srcIdx[start + i];
      let mapped = remap[vi];
      if (mapped === -1) {
        mapped = usedSrc.length;
        remap[vi] = mapped;
        usedSrc.push(vi);
      }
      outIndices[i] = mapped;
    }
  } else {
    for (let i = 0; i < idxCount; i++) {
      const vi = start + i;
      let mapped = remap[vi];
      if (mapped === -1) {
        mapped = usedSrc.length;
        remap[vi] = mapped;
        usedSrc.push(vi);
      }
      outIndices[i] = mapped;
    }
  }

  const vCount = usedSrc.length;
  const positions = new Float32Array(vCount * 3);
  const normals = normAttr ? new Float32Array(vCount * 3) : null;
  const colors = colorAttr ? new Float32Array(vCount * 3) : null;

  let minX = Infinity, minY = Infinity, minZ = Infinity;
  let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;

  for (let i = 0; i < vCount; i++) {
    const src = usedSrc[i];
    const x = posAttr.getX(src);
    const y = posAttr.getY(src);
    const z = posAttr.getZ(src);
    positions[3 * i] = x;
    positions[3 * i + 1] = y;
    positions[3 * i + 2] = z;
    if (x < minX) minX = x;
    if (y < minY) minY = y;
    if (z < minZ) minZ = z;
    if (x > maxX) maxX = x;
    if (y > maxY) maxY = y;
    if (z > maxZ) maxZ = z;

    if (normals) {
      let nx = normAttr.getX(src);
      let ny = normAttr.getY(src);
      let nz = normAttr.getZ(src);
      const len = Math.hypot(nx, ny, nz);
      if (len > 1e-12) {
        nx /= len;
        ny /= len;
        nz /= len;
      } else {
        nx = 0;
        ny = 0;
        nz = 1;
      }
      normals[3 * i] = nx;
      normals[3 * i + 1] = ny;
      normals[3 * i + 2] = nz;
    }

    if (colors) {
      colors[3 * i] = Math.min(1, Math.max(0, colorAttr.getX(src)));
      colors[3 * i + 1] = Math.min(1, Math.max(0, colorAttr.getY(src)));
      colors[3 * i + 2] = Math.min(1, Math.max(0, colorAttr.getZ(src)));
    }
  }

  return {
    positions,
    normals,
    colors,
    indices: outIndices,
    vertexCount: vCount,
    triangleCount: triCount,
    min: [minX, minY, minZ],
    max: [maxX, maxY, maxZ],
  };
}

/**
 * Builds a fallback BufferGeometry from raw vertices/triangles/triColors when
 * meshObject is unavailable.
 * @param {{ vertices: Float32Array, triangles: Uint32Array, triColors?: Uint8Array|null }} fallback
 * @returns {THREE.BufferGeometry}
 */
function buildFallbackGeometry(fallback) {
  const { vertices, triangles, triColors } = fallback;
  const triCount = (triangles.length / 3) | 0;
  const useColors = !!(triColors && triColors.length >= triCount * 3);
  const g = new THREE.BufferGeometry();
  if (!useColors) {
    g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(vertices), 3));
    g.setIndex(new THREE.BufferAttribute(new Uint32Array(triangles), 1));
    g.computeVertexNormals();
    return g;
  }
  // Split vertices per triangle to preserve flat per-triangle RGB colors
  const pos = new Float32Array(triCount * 9);
  const col = new Float32Array(triCount * 9);
  const idx = new Uint32Array(triCount * 3);
  for (let t = 0; t < triCount; t++) {
    const r = triColors[3 * t] / 255;
    const gr = triColors[3 * t + 1] / 255;
    const b = triColors[3 * t + 2] / 255;
    for (let k = 0; k < 3; k++) {
      const vi = triangles[3 * t + k];
      const out = 3 * t + k;
      pos[3 * out] = vertices[3 * vi];
      pos[3 * out + 1] = vertices[3 * vi + 1];
      pos[3 * out + 2] = vertices[3 * vi + 2];
      col[3 * out] = r;
      col[3 * out + 1] = gr;
      col[3 * out + 2] = b;
      idx[out] = out;
    }
  }
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  g.setAttribute("color", new THREE.BufferAttribute(col, 3));
  g.setIndex(new THREE.BufferAttribute(idx, 1));
  g.computeVertexNormals();
  return g;
}

/**
 * Collects exportable mesh items from the current viewer state (part or assembly).
 *
 * - In part mode, reads from `bodiesComponents` when multi-body labeling is active,
 *   or from `meshObject` (with `partFallback` as backup).
 * - In assembly mode, reads from `assemblyScene.instances`, excluding `unresolved`
 *   and `undecodable` instances, and uses `originalMatrix` (native CATIA placement
 *   space, before exploded-view offsets).
 *
 * @param {Object} params
 * @param {"part"|"assembly"} params.mode
 * @param {string} [params.modelName]
 * @param {THREE.Object3D|null} [params.meshObject]
 * @param {Array<{ mesh: THREE.Mesh, triangles: number, visible: boolean }>|null} [params.bodiesComponents]
 * @param {{ vertices: Float32Array, triangles: Uint32Array, triColors?: Uint8Array|null }|null} [params.partFallback]
 * @param {{ instances: Map<string, THREE.Group> }|null} [params.assemblyScene]
 * @param {"entire"|"visible"} [params.scope="entire"]
 * @returns {{
 *   name: string,
 *   mode: "part"|"assembly",
 *   scope: "entire"|"visible",
 *   unitKind: "instance"|"body"|"part",
 *   items: Array<{
 *     name: string,
 *     partNumber: string|null,
 *     geometry: THREE.BufferGeometry,
 *     geometryKey: string,
 *     matrix: THREE.Matrix4,
 *     triangleCount: number,
 *   }>,
 *   totalCount: number,
 *   includedCount: number,
 *   triangleCount: number,
 *   hasColors: boolean,
 * }}
 */
export function collectExportScene({
  mode = "part",
  modelName = "cardis-model",
  meshObject = null,
  bodiesComponents = null,
  partFallback = null,
  assemblyScene = null,
  scope = "entire",
} = {}) {
  const normalizedScope = scope === "visible" ? "visible" : "entire";
  const baseName = baseExportName(modelName);
  const items = [];
  let totalCount = 0;
  let includedCount = 0;
  let triangleCount = 0;
  let hasColors = false;
  let unitKind = mode === "assembly" ? "instance" : "part";

  if (mode === "assembly" && assemblyScene && assemblyScene.instances) {
    const identity = new THREE.Matrix4().identity();
    for (const inst of assemblyScene.instances.values()) {
      const ud = inst.userData || {};
      const status = String(ud.placementStatus || "").toLowerCase();
      // Exclude unresolved and undecodable instances
      if (status !== STATUS_PLACED && status !== STATUS_IDENTITY) continue;
      if (ud.isPlacedSpatial === false) continue;

      let meshChild = null;
      inst.traverse((child) => {
        if (!meshChild && child.isMesh && child.geometry) {
          meshChild = child;
        }
      });
      if (!meshChild) continue;

      const triCount = countGeometryTriangles(meshChild.geometry);
      if (triCount === 0) continue;

      totalCount += 1;
      if (normalizedScope === "visible" && inst.visible === false) continue;

      const mat = ud.originalMatrix
        ? ud.originalMatrix.clone()
        : inst.matrix
          ? inst.matrix.clone()
          : identity.clone();

      const instName = ud.instanceName || inst.name || `instance_${totalCount}`;
      const partNumber = ud.partNumber || null;
      const geometryKey = meshChild.geometry.uuid || (partNumber ? `part:${partNumber}` : `inst:${instName}`);

      if (meshChild.geometry.getAttribute("color")) hasColors = true;

      items.push({
        name: instName,
        partNumber,
        geometry: meshChild.geometry,
        geometryKey,
        matrix: mat,
        triangleCount: triCount,
      });
      includedCount += 1;
      triangleCount += triCount;
    }
  } else if (Array.isArray(bodiesComponents) && bodiesComponents.length > 0) {
    unitKind = "body";
    const identity = new THREE.Matrix4().identity();
    for (let k = 0; k < bodiesComponents.length; k++) {
      const comp = bodiesComponents[k];
      if (!comp || !comp.mesh || !comp.mesh.geometry) continue;
      const triCount = countGeometryTriangles(comp.mesh.geometry);
      if (triCount === 0) continue;

      totalCount += 1;
      if (normalizedScope === "visible" && !comp.visible) continue;

      if (comp.mesh.geometry.getAttribute("color")) hasColors = true;
      items.push({
        name: `Component_${k + 1}`,
        partNumber: baseName,
        geometry: comp.mesh.geometry,
        geometryKey: `body:${k}:${comp.mesh.geometry.uuid}`,
        matrix: identity.clone(),
        triangleCount: triCount,
      });
      includedCount += 1;
      triangleCount += triCount;
    }
  } else {
    const identity = new THREE.Matrix4().identity();
    let foundMesh = false;
    if (meshObject) {
      meshObject.traverse((child) => {
        if (child.isMesh && child.geometry) {
          const triCount = countGeometryTriangles(child.geometry);
          if (triCount === 0) return;
          foundMesh = true;
          totalCount += 1;
          if (normalizedScope === "visible" && child.visible === false) return;
          if (child.geometry.getAttribute("color")) hasColors = true;
          items.push({
            name: baseName,
            partNumber: baseName,
            geometry: child.geometry,
            geometryKey: child.geometry.uuid || `part:${baseName}`,
            matrix: identity.clone(),
            triangleCount: triCount,
          });
          includedCount += 1;
          triangleCount += triCount;
        }
      });
    }
    if (!foundMesh && partFallback && partFallback.vertices && partFallback.triangles) {
      const geom = buildFallbackGeometry(partFallback);
      const triCount = countGeometryTriangles(geom);
      if (triCount > 0) {
        totalCount = 1;
        includedCount = 1;
        triangleCount = triCount;
        if (geom.getAttribute("color")) hasColors = true;
        items.push({
          name: baseName,
          partNumber: baseName,
          geometry: geom,
          geometryKey: geom.uuid || `part:${baseName}`,
          matrix: identity.clone(),
          triangleCount: triCount,
        });
      }
    }
  }

  return {
    name: baseName,
    mode,
    scope: normalizedScope,
    unitKind,
    items,
    totalCount,
    includedCount,
    triangleCount,
    hasColors,
  };
}

/**
 * Serializes an exportScene to binary STL (Uint8Array).
 * Applies each item's native placement matrix to vertex positions.
 *
 * @param {ReturnType<typeof collectExportScene>} exportScene
 * @returns {Uint8Array}
 */
export function serializeStlBinary(exportScene) {
  if (!exportScene || exportScene.triangleCount <= 0) {
    throw new Error("No triangles to export");
  }

  const totalTris = exportScene.triangleCount;
  const buf = new ArrayBuffer(84 + totalTris * 50);
  const view = new DataView(buf);
  const head = "CARDIS mesh export";
  for (let i = 0; i < head.length; i++) view.setUint8(i, head.charCodeAt(i));
  view.setUint32(80, totalTris, true);

  const p0 = new THREE.Vector3();
  const p1 = new THREE.Vector3();
  const p2 = new THREE.Vector3();

  let offset = 84;
  for (const item of exportScene.items) {
    const data = extractIndexedMeshData(item.geometry);
    const { positions, indices, triangleCount } = data;
    const m = item.matrix;

    for (let t = 0; t < triangleCount; t++) {
      const i0 = indices[3 * t] * 3;
      const i1 = indices[3 * t + 1] * 3;
      const i2 = indices[3 * t + 2] * 3;

      p0.set(positions[i0], positions[i0 + 1], positions[i0 + 2]).applyMatrix4(m);
      p1.set(positions[i1], positions[i1 + 1], positions[i1 + 2]).applyMatrix4(m);
      p2.set(positions[i2], positions[i2 + 1], positions[i2 + 2]).applyMatrix4(m);

      const ux = p1.x - p0.x, uy = p1.y - p0.y, uz = p1.z - p0.z;
      const vx = p2.x - p0.x, vy = p2.y - p0.y, vz = p2.z - p0.z;
      let nx = uy * vz - uz * vy;
      let ny = uz * vx - ux * vz;
      let nz = ux * vy - uy * vx;
      const len = Math.hypot(nx, ny, nz) || 1;
      nx /= len;
      ny /= len;
      nz /= len;

      view.setFloat32(offset, nx, true); offset += 4;
      view.setFloat32(offset, ny, true); offset += 4;
      view.setFloat32(offset, nz, true); offset += 4;

      view.setFloat32(offset, p0.x, true); offset += 4;
      view.setFloat32(offset, p0.y, true); offset += 4;
      view.setFloat32(offset, p0.z, true); offset += 4;

      view.setFloat32(offset, p1.x, true); offset += 4;
      view.setFloat32(offset, p1.y, true); offset += 4;
      view.setFloat32(offset, p1.z, true); offset += 4;

      view.setFloat32(offset, p2.x, true); offset += 4;
      view.setFloat32(offset, p2.y, true); offset += 4;
      view.setFloat32(offset, p2.z, true); offset += 4;

      view.setUint16(offset, 0, true); offset += 2;
    }
  }

  return new Uint8Array(buf);
}

/**
 * Formats a finite float cleanly for OBJ output.
 * @param {number} v
 * @returns {string}
 */
function fmtObjNum(v) {
  if (!Number.isFinite(v) || Math.abs(v) < 1e-12) return "0";
  return Number(v.toPrecision(7)).toString();
}

/**
 * Serializes an exportScene to Wavefront OBJ text.
 * Groups meshes by instance/body name using `o` and `g` directives and applies
 * each item's native placement transform.
 *
 * @param {ReturnType<typeof collectExportScene>} exportScene
 * @returns {string}
 */
export function serializeObj(exportScene) {
  if (!exportScene || exportScene.triangleCount <= 0) {
    throw new Error("No triangles to export");
  }

  const lines = [
    "# CARDIS Wavefront OBJ export",
    `# Model: ${exportScene.name}`,
    `# Triangles: ${exportScene.triangleCount}`,
  ];

  const v = new THREE.Vector3();
  const n = new THREE.Vector3();
  const normalMatrix = new THREE.Matrix3();

  let vertexOffset = 1;
  let normalOffset = 1;

  for (let idx = 0; idx < exportScene.items.length; idx++) {
    const item = exportScene.items[idx];
    const data = extractIndexedMeshData(item.geometry);
    if (data.triangleCount === 0) continue;

    const groupName = sanitizeObjName(item.name, idx);
    lines.push(`o ${groupName}`);
    lines.push(`g ${groupName}`);

    const m = item.matrix;
    const hasNormals = !!data.normals;
    if (hasNormals) normalMatrix.getNormalMatrix(m);

    const { positions, normals, indices, vertexCount, triangleCount } = data;

    for (let i = 0; i < vertexCount; i++) {
      v.set(positions[3 * i], positions[3 * i + 1], positions[3 * i + 2]).applyMatrix4(m);
      lines.push(`v ${fmtObjNum(v.x)} ${fmtObjNum(v.y)} ${fmtObjNum(v.z)}`);
    }

    if (hasNormals) {
      for (let i = 0; i < vertexCount; i++) {
        n.set(normals[3 * i], normals[3 * i + 1], normals[3 * i + 2])
          .applyMatrix3(normalMatrix)
          .normalize();
        lines.push(`vn ${fmtObjNum(n.x)} ${fmtObjNum(n.y)} ${fmtObjNum(n.z)}`);
      }
      for (let t = 0; t < triangleCount; t++) {
        const a = indices[3 * t] + vertexOffset;
        const b = indices[3 * t + 1] + vertexOffset;
        const c = indices[3 * t + 2] + vertexOffset;
        const na = indices[3 * t] + normalOffset;
        const nb = indices[3 * t + 1] + normalOffset;
        const nc = indices[3 * t + 2] + normalOffset;
        lines.push(`f ${a}//${na} ${b}//${nb} ${c}//${nc}`);
      }
      normalOffset += vertexCount;
    } else {
      for (let t = 0; t < triangleCount; t++) {
        const a = indices[3 * t] + vertexOffset;
        const b = indices[3 * t + 1] + vertexOffset;
        const c = indices[3 * t + 2] + vertexOffset;
        lines.push(`f ${a} ${b} ${c}`);
      }
    }

    vertexOffset += vertexCount;
  }

  return lines.join("\n") + "\n";
}

/**
 * Pads a byte length up to a 4-byte boundary.
 * @param {number} n
 * @returns {number}
 */
function align4(n) {
  return (n + 3) & ~3;
}

/**
 * Builds a glTF 2.0 JSON document and its packed binary buffer.
 * Deduplicates shared geometries across assembly instances into shared glTF
 * meshes/accessors, preserves per-instance node names and transforms, and
 * writes COLOR_0 vertex colors when present.
 *
 * @param {ReturnType<typeof collectExportScene>} exportScene
 * @returns {{ gltf: Object, binaryBuffer: Uint8Array }}
 */
export function serializeGltfDocument(exportScene) {
  if (!exportScene || exportScene.triangleCount <= 0) {
    throw new Error("No triangles to export");
  }

  const chunks = [];
  let byteLength = 0;

  const bufferViews = [];
  const accessors = [];
  const meshes = [];
  const nodes = [];
  const materials = [];

  let coloredMaterialIdx = -1;
  let plainMaterialIdx = -1;

  function getMaterialIndex(hasColor) {
    if (hasColor) {
      if (coloredMaterialIdx === -1) {
        coloredMaterialIdx = materials.length;
        materials.push({
          name: "CATIA_Native_Colors",
          pbrMetallicRoughness: {
            baseColorFactor: WHITE_BASE_COLOR,
            metallicFactor: 0.1,
            roughnessFactor: 0.65,
          },
          doubleSided: true,
        });
      }
      return coloredMaterialIdx;
    }
    if (plainMaterialIdx === -1) {
      plainMaterialIdx = materials.length;
      materials.push({
        name: "CARDIS_Default",
        pbrMetallicRoughness: {
          baseColorFactor: DEFAULT_BASE_COLOR,
          metallicFactor: 0.1,
          roughnessFactor: 0.65,
        },
        doubleSided: true,
      });
    }
    return plainMaterialIdx;
  }

  function appendBufferView(typedArray, target) {
    const pad = align4(byteLength) - byteLength;
    if (pad > 0) {
      chunks.push(new Uint8Array(pad));
      byteLength += pad;
    }
    const raw = new Uint8Array(
      typedArray.buffer,
      typedArray.byteOffset,
      typedArray.byteLength,
    );
    const viewIndex = bufferViews.length;
    bufferViews.push({
      buffer: 0,
      byteOffset: byteLength,
      byteLength: raw.byteLength,
      target,
    });
    chunks.push(raw);
    byteLength += raw.byteLength;
    return viewIndex;
  }

  const meshByKey = new Map();
  const pos = new THREE.Vector3();
  const quat = new THREE.Quaternion();
  const scale = new THREE.Vector3();

  for (let i = 0; i < exportScene.items.length; i++) {
    const item = exportScene.items[i];
    let meshIndex = meshByKey.get(item.geometryKey);

    if (meshIndex === undefined) {
      const data = extractIndexedMeshData(item.geometry);
      if (data.triangleCount === 0) continue;

      const posView = appendBufferView(data.positions, GLTF_ARRAY_BUFFER);
      const posAccessor = accessors.length;
      accessors.push({
        bufferView: posView,
        byteOffset: 0,
        componentType: GLTF_FLOAT,
        count: data.vertexCount,
        type: "VEC3",
        min: data.min,
        max: data.max,
      });

      const attributes = { POSITION: posAccessor };

      if (data.normals) {
        const normView = appendBufferView(data.normals, GLTF_ARRAY_BUFFER);
        const normAccessor = accessors.length;
        accessors.push({
          bufferView: normView,
          byteOffset: 0,
          componentType: GLTF_FLOAT,
          count: data.vertexCount,
          type: "VEC3",
        });
        attributes.NORMAL = normAccessor;
      }

      const hasColor = !!data.colors;
      if (hasColor) {
        const colView = appendBufferView(data.colors, GLTF_ARRAY_BUFFER);
        const colAccessor = accessors.length;
        accessors.push({
          bufferView: colView,
          byteOffset: 0,
          componentType: GLTF_FLOAT,
          count: data.vertexCount,
          type: "VEC3",
        });
        attributes.COLOR_0 = colAccessor;
      }

      const useUint16 = data.vertexCount <= 65535;
      const indexArray = useUint16 ? new Uint16Array(data.indices) : data.indices;
      const idxView = appendBufferView(indexArray, GLTF_ELEMENT_ARRAY_BUFFER);
      const idxAccessor = accessors.length;
      accessors.push({
        bufferView: idxView,
        byteOffset: 0,
        componentType: useUint16 ? GLTF_UNSIGNED_SHORT : GLTF_UNSIGNED_INT,
        count: data.indices.length,
        type: "SCALAR",
        min: [0],
        max: [data.vertexCount - 1],
      });

      meshIndex = meshes.length;
      meshes.push({
        name: item.partNumber || item.name,
        primitives: [
          {
            attributes,
            indices: idxAccessor,
            mode: GLTF_TRIANGLES,
            material: getMaterialIndex(hasColor),
          },
        ],
      });
      meshByKey.set(item.geometryKey, meshIndex);
    }

    const node = {
      name: item.name,
      mesh: meshIndex,
    };

    if (item.matrix) {
      item.matrix.decompose(pos, quat, scale);
      quat.normalize();
      const hasTranslation =
        Math.abs(pos.x) > 1e-9 || Math.abs(pos.y) > 1e-9 || Math.abs(pos.z) > 1e-9;
      const hasRotation =
        Math.abs(quat.x) > 1e-9 ||
        Math.abs(quat.y) > 1e-9 ||
        Math.abs(quat.z) > 1e-9 ||
        Math.abs(Math.abs(quat.w) - 1) > 1e-9;
      const hasScale =
        Math.abs(scale.x - 1) > 1e-6 ||
        Math.abs(scale.y - 1) > 1e-6 ||
        Math.abs(scale.z - 1) > 1e-6;

      if (hasTranslation) node.translation = [pos.x, pos.y, pos.z];
      if (hasRotation) node.rotation = [quat.x, quat.y, quat.z, quat.w];
      if (hasScale) node.scale = [scale.x, scale.y, scale.z];
    }

    nodes.push(node);
  }

  // Pad final binary buffer to 4-byte boundary
  const finalPad = align4(byteLength) - byteLength;
  if (finalPad > 0) {
    chunks.push(new Uint8Array(finalPad));
    byteLength += finalPad;
  }

  const binaryBuffer = new Uint8Array(byteLength);
  let writePos = 0;
  for (const chunk of chunks) {
    binaryBuffer.set(chunk, writePos);
    writePos += chunk.byteLength;
  }

  const gltf = {
    asset: {
      version: "2.0",
      generator: "CARDIS browser viewer",
    },
    scene: 0,
    scenes: [
      {
        name: exportScene.name,
        nodes: nodes.map((_, idx) => idx),
      },
    ],
    nodes,
    meshes,
    materials,
    accessors,
    bufferViews,
    buffers: [{ byteLength: binaryBuffer.byteLength }],
  };

  return { gltf, binaryBuffer };
}

/**
 * Encodes a Uint8Array to base64 in 30 KiB (multiple-of-3) chunks so large
 * binary buffers never overflow call stacks.
 * @param {Uint8Array} bytes
 * @returns {string}
 */
function uint8ToBase64(bytes) {
  const CHUNK_SIZE = 30720; // divisible by 3 -> no intermediate '=' padding
  const parts = [];
  for (let i = 0; i < bytes.length; i += CHUNK_SIZE) {
    const slice = bytes.subarray(i, Math.min(i + CHUNK_SIZE, bytes.length));
    let binary = "";
    for (let j = 0; j < slice.length; j++) {
      binary += String.fromCharCode(slice[j]);
    }
    parts.push(btoa(binary));
  }
  return parts.join("");
}

/**
 * Serializes an exportScene to binary glTF 2.0 (.glb).
 * @param {ReturnType<typeof collectExportScene>} exportScene
 * @returns {Uint8Array}
 */
export function serializeGlb(exportScene) {
  const { gltf, binaryBuffer } = serializeGltfDocument(exportScene);
  const encoder = new TextEncoder();
  const jsonBytes = encoder.encode(JSON.stringify(gltf));
  const jsonPaddedLen = align4(jsonBytes.byteLength);
  const binPaddedLen = align4(binaryBuffer.byteLength);

  const totalLen = 12 + 8 + jsonPaddedLen + 8 + binPaddedLen;
  const out = new Uint8Array(totalLen);
  const view = new DataView(out.buffer);

  // Header
  view.setUint32(0, GLB_MAGIC, true);
  view.setUint32(4, GLB_VERSION, true);
  view.setUint32(8, totalLen, true);

  // JSON chunk (padded with 0x20 space per glTF 2.0 spec)
  view.setUint32(12, jsonPaddedLen, true);
  view.setUint32(16, GLB_CHUNK_JSON, true);
  out.set(jsonBytes, 20);
  for (let i = jsonBytes.byteLength; i < jsonPaddedLen; i++) {
    out[20 + i] = 0x20;
  }

  // BIN chunk (padded with 0x00 per glTF 2.0 spec)
  const binHeaderOffset = 20 + jsonPaddedLen;
  view.setUint32(binHeaderOffset, binPaddedLen, true);
  view.setUint32(binHeaderOffset + 4, GLB_CHUNK_BIN, true);
  out.set(binaryBuffer, binHeaderOffset + 8);

  return out;
}

/**
 * Serializes an exportScene to self-contained JSON glTF 2.0 (.gltf) with
 * embedded base64 data URI buffer.
 * @param {ReturnType<typeof collectExportScene>} exportScene
 * @returns {string}
 */
export function serializeGltfJson(exportScene) {
  const { gltf, binaryBuffer } = serializeGltfDocument(exportScene);
  gltf.buffers[0].uri = `data:application/octet-stream;base64,${uint8ToBase64(binaryBuffer)}`;
  return JSON.stringify(gltf, null, 2);
}

/**
 * Creates a standard AbortError for cancelled exports.
 * @returns {Error}
 */
function createExportAbortError() {
  const err = new Error("Export cancelled");
  err.name = "AbortError";
  return err;
}

/**
 * Returns true if an error represents a cancelled export.
 * @param {unknown} err
 * @returns {boolean}
 */
export function isExportAbortError(err) {
  return Boolean(err && typeof err === "object" && err.name === "AbortError");
}

function throwIfAborted(signal) {
  if (signal && signal.aborted) {
    throw createExportAbortError();
  }
}

function defaultYieldControl() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}

function nowMs() {
  return typeof performance !== "undefined" && typeof performance.now === "function"
    ? performance.now()
    : Date.now();
}

/**
 * Creates a cooperative budget tracker that yields to the event loop when
 * either a work-unit chunk threshold or a wall-clock time slice is exceeded.
 */
function createYielder({ signal = null, yieldControl = defaultYieldControl, yieldIntervalMs = 12 } = {}) {
  let lastYield = nowMs();
  return async function maybeYield(force = false) {
    throwIfAborted(signal);
    const elapsed = nowMs() - lastYield;
    if (force || elapsed >= yieldIntervalMs) {
      await yieldControl();
      throwIfAborted(signal);
      lastYield = nowMs();
    }
  };
}

/**
 * Cooperative async version of serializeStlBinary with chunked yielding and cancellation.
 * @param {ReturnType<typeof collectExportScene>} exportScene
 * @param {{ signal?: AbortSignal, yieldControl?: () => Promise<void>, chunkSize?: number, yieldIntervalMs?: number }} [options]
 * @returns {Promise<Uint8Array>}
 */
export async function serializeStlBinaryAsync(exportScene, options = {}) {
  const { signal = null, chunkSize = 16384 } = options;
  throwIfAborted(signal);
  if (!exportScene || exportScene.triangleCount <= 0) {
    throw new Error("No triangles to export");
  }

  const maybeYield = createYielder(options);
  const totalTris = exportScene.triangleCount;
  const buf = new ArrayBuffer(84 + totalTris * 50);
  const view = new DataView(buf);
  const head = "CARDIS mesh export";
  for (let i = 0; i < head.length; i++) view.setUint8(i, head.charCodeAt(i));
  view.setUint32(80, totalTris, true);

  const p0 = new THREE.Vector3();
  const p1 = new THREE.Vector3();
  const p2 = new THREE.Vector3();

  let offset = 84;
  let processed = 0;
  for (const item of exportScene.items) {
    throwIfAborted(signal);
    const data = extractIndexedMeshData(item.geometry);
    const { positions, indices, triangleCount } = data;
    const m = item.matrix;

    for (let t = 0; t < triangleCount; t++) {
      const i0 = indices[3 * t] * 3;
      const i1 = indices[3 * t + 1] * 3;
      const i2 = indices[3 * t + 2] * 3;

      p0.set(positions[i0], positions[i0 + 1], positions[i0 + 2]).applyMatrix4(m);
      p1.set(positions[i1], positions[i1 + 1], positions[i1 + 2]).applyMatrix4(m);
      p2.set(positions[i2], positions[i2 + 1], positions[i2 + 2]).applyMatrix4(m);

      const ux = p1.x - p0.x, uy = p1.y - p0.y, uz = p1.z - p0.z;
      const vx = p2.x - p0.x, vy = p2.y - p0.y, vz = p2.z - p0.z;
      let nx = uy * vz - uz * vy;
      let ny = uz * vx - ux * vz;
      let nz = ux * vy - uy * vx;
      const len = Math.hypot(nx, ny, nz) || 1;
      nx /= len;
      ny /= len;
      nz /= len;

      view.setFloat32(offset, nx, true); offset += 4;
      view.setFloat32(offset, ny, true); offset += 4;
      view.setFloat32(offset, nz, true); offset += 4;

      view.setFloat32(offset, p0.x, true); offset += 4;
      view.setFloat32(offset, p0.y, true); offset += 4;
      view.setFloat32(offset, p0.z, true); offset += 4;

      view.setFloat32(offset, p1.x, true); offset += 4;
      view.setFloat32(offset, p1.y, true); offset += 4;
      view.setFloat32(offset, p1.z, true); offset += 4;

      view.setFloat32(offset, p2.x, true); offset += 4;
      view.setFloat32(offset, p2.y, true); offset += 4;
      view.setFloat32(offset, p2.z, true); offset += 4;

      view.setUint16(offset, 0, true); offset += 2;

      processed += 1;
      if (processed >= chunkSize) {
        processed = 0;
        await maybeYield(true);
      }
    }
    await maybeYield(false);
  }

  return new Uint8Array(buf);
}

/**
 * Cooperative async version of serializeObj with chunked yielding and cancellation.
 * @param {ReturnType<typeof collectExportScene>} exportScene
 * @param {{ signal?: AbortSignal, yieldControl?: () => Promise<void>, chunkSize?: number, yieldIntervalMs?: number }} [options]
 * @returns {Promise<string>}
 */
export async function serializeObjAsync(exportScene, options = {}) {
  const { signal = null, chunkSize = 16384 } = options;
  throwIfAborted(signal);
  if (!exportScene || exportScene.triangleCount <= 0) {
    throw new Error("No triangles to export");
  }

  const maybeYield = createYielder(options);
  const lines = [
    "# CARDIS Wavefront OBJ export",
    `# Model: ${exportScene.name}`,
    `# Triangles: ${exportScene.triangleCount}`,
  ];

  const v = new THREE.Vector3();
  const n = new THREE.Vector3();
  const normalMatrix = new THREE.Matrix3();

  let vertexOffset = 1;
  let normalOffset = 1;
  let processed = 0;

  for (let idx = 0; idx < exportScene.items.length; idx++) {
    throwIfAborted(signal);
    const item = exportScene.items[idx];
    const data = extractIndexedMeshData(item.geometry);
    if (data.triangleCount === 0) continue;

    const groupName = sanitizeObjName(item.name, idx);
    lines.push(`o ${groupName}`);
    lines.push(`g ${groupName}`);

    const m = item.matrix;
    const hasNormals = !!data.normals;
    if (hasNormals) normalMatrix.getNormalMatrix(m);

    const { positions, normals, indices, vertexCount, triangleCount } = data;

    for (let i = 0; i < vertexCount; i++) {
      v.set(positions[3 * i], positions[3 * i + 1], positions[3 * i + 2]).applyMatrix4(m);
      lines.push(`v ${fmtObjNum(v.x)} ${fmtObjNum(v.y)} ${fmtObjNum(v.z)}`);
      processed += 1;
      if (processed >= chunkSize) {
        processed = 0;
        await maybeYield(true);
      }
    }

    if (hasNormals) {
      for (let i = 0; i < vertexCount; i++) {
        n.set(normals[3 * i], normals[3 * i + 1], normals[3 * i + 2])
          .applyMatrix3(normalMatrix)
          .normalize();
        lines.push(`vn ${fmtObjNum(n.x)} ${fmtObjNum(n.y)} ${fmtObjNum(n.z)}`);
        processed += 1;
        if (processed >= chunkSize) {
          processed = 0;
          await maybeYield(true);
        }
      }
      for (let t = 0; t < triangleCount; t++) {
        const a = indices[3 * t] + vertexOffset;
        const b = indices[3 * t + 1] + vertexOffset;
        const c = indices[3 * t + 2] + vertexOffset;
        const na = indices[3 * t] + normalOffset;
        const nb = indices[3 * t + 1] + normalOffset;
        const nc = indices[3 * t + 2] + normalOffset;
        lines.push(`f ${a}//${na} ${b}//${nb} ${c}//${nc}`);
        processed += 1;
        if (processed >= chunkSize) {
          processed = 0;
          await maybeYield(true);
        }
      }
      normalOffset += vertexCount;
    } else {
      for (let t = 0; t < triangleCount; t++) {
        const a = indices[3 * t] + vertexOffset;
        const b = indices[3 * t + 1] + vertexOffset;
        const c = indices[3 * t + 2] + vertexOffset;
        lines.push(`f ${a} ${b} ${c}`);
        processed += 1;
        if (processed >= chunkSize) {
          processed = 0;
          await maybeYield(true);
        }
      }
    }

    vertexOffset += vertexCount;
    await maybeYield(false);
  }

  throwIfAborted(signal);
  return lines.join("\n") + "\n";
}

/**
 * Cooperative async version of serializeGltfDocument with yielding and cancellation.
 * @param {ReturnType<typeof collectExportScene>} exportScene
 * @param {{ signal?: AbortSignal, yieldControl?: () => Promise<void>, chunkSize?: number, yieldIntervalMs?: number }} [options]
 * @returns {Promise<{ gltf: Object, binaryBuffer: Uint8Array }>}
 */
export async function serializeGltfDocumentAsync(exportScene, options = {}) {
  const { signal = null, chunkSize = 32 } = options;
  throwIfAborted(signal);
  if (!exportScene || exportScene.triangleCount <= 0) {
    throw new Error("No triangles to export");
  }

  const maybeYield = createYielder(options);
  const chunks = [];
  let byteLength = 0;

  const bufferViews = [];
  const accessors = [];
  const meshes = [];
  const nodes = [];
  const materials = [];

  let coloredMaterialIdx = -1;
  let plainMaterialIdx = -1;

  function getMaterialIndex(hasColor) {
    if (hasColor) {
      if (coloredMaterialIdx === -1) {
        coloredMaterialIdx = materials.length;
        materials.push({
          name: "CATIA_Native_Colors",
          pbrMetallicRoughness: {
            baseColorFactor: WHITE_BASE_COLOR,
            metallicFactor: 0.1,
            roughnessFactor: 0.65,
          },
          doubleSided: true,
        });
      }
      return coloredMaterialIdx;
    }
    if (plainMaterialIdx === -1) {
      plainMaterialIdx = materials.length;
      materials.push({
        name: "CARDIS_Default",
        pbrMetallicRoughness: {
          baseColorFactor: DEFAULT_BASE_COLOR,
          metallicFactor: 0.1,
          roughnessFactor: 0.65,
        },
        doubleSided: true,
      });
    }
    return plainMaterialIdx;
  }

  function appendBufferView(typedArray, target) {
    const pad = align4(byteLength) - byteLength;
    if (pad > 0) {
      chunks.push(new Uint8Array(pad));
      byteLength += pad;
    }
    const raw = new Uint8Array(
      typedArray.buffer,
      typedArray.byteOffset,
      typedArray.byteLength,
    );
    const viewIndex = bufferViews.length;
    bufferViews.push({
      buffer: 0,
      byteOffset: byteLength,
      byteLength: raw.byteLength,
      target,
    });
    chunks.push(raw);
    byteLength += raw.byteLength;
    return viewIndex;
  }

  const meshByKey = new Map();
  const pos = new THREE.Vector3();
  const quat = new THREE.Quaternion();
  const scale = new THREE.Vector3();

  for (let i = 0; i < exportScene.items.length; i++) {
    throwIfAborted(signal);
    const item = exportScene.items[i];
    let meshIndex = meshByKey.get(item.geometryKey);

    if (meshIndex === undefined) {
      const data = extractIndexedMeshData(item.geometry);
      if (data.triangleCount === 0) continue;

      const posView = appendBufferView(data.positions, GLTF_ARRAY_BUFFER);
      const posAccessor = accessors.length;
      accessors.push({
        bufferView: posView,
        byteOffset: 0,
        componentType: GLTF_FLOAT,
        count: data.vertexCount,
        type: "VEC3",
        min: data.min,
        max: data.max,
      });

      const attributes = { POSITION: posAccessor };

      if (data.normals) {
        const normView = appendBufferView(data.normals, GLTF_ARRAY_BUFFER);
        const normAccessor = accessors.length;
        accessors.push({
          bufferView: normView,
          byteOffset: 0,
          componentType: GLTF_FLOAT,
          count: data.vertexCount,
          type: "VEC3",
        });
        attributes.NORMAL = normAccessor;
      }

      const hasColor = !!data.colors;
      if (hasColor) {
        const colView = appendBufferView(data.colors, GLTF_ARRAY_BUFFER);
        const colAccessor = accessors.length;
        accessors.push({
          bufferView: colView,
          byteOffset: 0,
          componentType: GLTF_FLOAT,
          count: data.vertexCount,
          type: "VEC3",
        });
        attributes.COLOR_0 = colAccessor;
      }

      const useUint16 = data.vertexCount <= 65535;
      const indexArray = useUint16 ? new Uint16Array(data.indices) : data.indices;
      const idxView = appendBufferView(indexArray, GLTF_ELEMENT_ARRAY_BUFFER);
      const idxAccessor = accessors.length;
      accessors.push({
        bufferView: idxView,
        byteOffset: 0,
        componentType: useUint16 ? GLTF_UNSIGNED_SHORT : GLTF_UNSIGNED_INT,
        count: data.indices.length,
        type: "SCALAR",
        min: [0],
        max: [data.vertexCount - 1],
      });

      meshIndex = meshes.length;
      meshes.push({
        name: item.partNumber || item.name,
        primitives: [
          {
            attributes,
            indices: idxAccessor,
            mode: GLTF_TRIANGLES,
            material: getMaterialIndex(hasColor),
          },
        ],
      });
      meshByKey.set(item.geometryKey, meshIndex);
    }

    const node = {
      name: item.name,
      mesh: meshIndex,
    };

    if (item.matrix) {
      item.matrix.decompose(pos, quat, scale);
      quat.normalize();
      const hasTranslation =
        Math.abs(pos.x) > 1e-9 || Math.abs(pos.y) > 1e-9 || Math.abs(pos.z) > 1e-9;
      const hasRotation =
        Math.abs(quat.x) > 1e-9 ||
        Math.abs(quat.y) > 1e-9 ||
        Math.abs(quat.z) > 1e-9 ||
        Math.abs(Math.abs(quat.w) - 1) > 1e-9;
      const hasScale =
        Math.abs(scale.x - 1) > 1e-6 ||
        Math.abs(scale.y - 1) > 1e-6 ||
        Math.abs(scale.z - 1) > 1e-6;

      if (hasTranslation) node.translation = [pos.x, pos.y, pos.z];
      if (hasRotation) node.rotation = [quat.x, quat.y, quat.z, quat.w];
      if (hasScale) node.scale = [scale.x, scale.y, scale.z];
    }

    nodes.push(node);

    if ((i + 1) % chunkSize === 0) {
      await maybeYield(true);
    } else {
      await maybeYield(false);
    }
  }

  throwIfAborted(signal);
  const finalPad = align4(byteLength) - byteLength;
  if (finalPad > 0) {
    chunks.push(new Uint8Array(finalPad));
    byteLength += finalPad;
  }

  const binaryBuffer = new Uint8Array(byteLength);
  let writePos = 0;
  for (let i = 0; i < chunks.length; i++) {
    binaryBuffer.set(chunks[i], writePos);
    writePos += chunks[i].byteLength;
    if ((i + 1) % 64 === 0) {
      await maybeYield(false);
    }
  }

  const gltf = {
    asset: {
      version: "2.0",
      generator: "CARDIS browser viewer",
    },
    scene: 0,
    scenes: [
      {
        name: exportScene.name,
        nodes: nodes.map((_, idx) => idx),
      },
    ],
    nodes,
    meshes,
    materials,
    accessors,
    bufferViews,
    buffers: [{ byteLength: binaryBuffer.byteLength }],
  };

  return { gltf, binaryBuffer };
}

/**
 * Cooperative async base64 encoder for large binary buffers.
 */
async function uint8ToBase64Async(bytes, options = {}) {
  const { signal = null, chunkSize = 8 } = options;
  const CHUNK_SIZE = 30720; // divisible by 3 -> no intermediate '=' padding
  const maybeYield = createYielder(options);
  const parts = [];
  let chunksSinceYield = 0;
  for (let i = 0; i < bytes.length; i += CHUNK_SIZE) {
    throwIfAborted(signal);
    const slice = bytes.subarray(i, Math.min(i + CHUNK_SIZE, bytes.length));
    let binary = "";
    for (let j = 0; j < slice.length; j++) {
      binary += String.fromCharCode(slice[j]);
    }
    parts.push(btoa(binary));
    chunksSinceYield += 1;
    if (chunksSinceYield >= chunkSize) {
      chunksSinceYield = 0;
      await maybeYield(true);
    } else {
      await maybeYield(false);
    }
  }
  return parts.join("");
}

/**
 * Cooperative async version of serializeGlb.
 * @param {ReturnType<typeof collectExportScene>} exportScene
 * @param {{ signal?: AbortSignal, yieldControl?: () => Promise<void>, chunkSize?: number, yieldIntervalMs?: number }} [options]
 * @returns {Promise<Uint8Array>}
 */
export async function serializeGlbAsync(exportScene, options = {}) {
  const { signal = null } = options;
  const { gltf, binaryBuffer } = await serializeGltfDocumentAsync(exportScene, options);
  throwIfAborted(signal);
  const encoder = new TextEncoder();
  const jsonBytes = encoder.encode(JSON.stringify(gltf));
  const jsonPaddedLen = align4(jsonBytes.byteLength);
  const binPaddedLen = align4(binaryBuffer.byteLength);

  const totalLen = 12 + 8 + jsonPaddedLen + 8 + binPaddedLen;
  const out = new Uint8Array(totalLen);
  const view = new DataView(out.buffer);

  view.setUint32(0, GLB_MAGIC, true);
  view.setUint32(4, GLB_VERSION, true);
  view.setUint32(8, totalLen, true);

  view.setUint32(12, jsonPaddedLen, true);
  view.setUint32(16, GLB_CHUNK_JSON, true);
  out.set(jsonBytes, 20);
  for (let i = jsonBytes.byteLength; i < jsonPaddedLen; i++) {
    out[20 + i] = 0x20;
  }

  const binHeaderOffset = 20 + jsonPaddedLen;
  view.setUint32(binHeaderOffset, binPaddedLen, true);
  view.setUint32(binHeaderOffset + 4, GLB_CHUNK_BIN, true);
  out.set(binaryBuffer, binHeaderOffset + 8);

  return out;
}

/**
 * Cooperative async version of serializeGltfJson.
 * @param {ReturnType<typeof collectExportScene>} exportScene
 * @param {{ signal?: AbortSignal, yieldControl?: () => Promise<void>, chunkSize?: number, yieldIntervalMs?: number }} [options]
 * @returns {Promise<string>}
 */
export async function serializeGltfJsonAsync(exportScene, options = {}) {
  const { signal = null } = options;
  const { gltf, binaryBuffer } = await serializeGltfDocumentAsync(exportScene, options);
  const base64 = await uint8ToBase64Async(binaryBuffer, options);
  throwIfAborted(signal);
  gltf.buffers[0].uri = `data:application/octet-stream;base64,${base64}`;
  return JSON.stringify(gltf, null, 2);
}

/**
 * Serializes an exportScene into downloadable bytes + MIME metadata.
 *
 * @param {ReturnType<typeof collectExportScene>} exportScene
 * @param {"stl"|"obj"|"glb"|"gltf"} format
 * @returns {{ bytes: Uint8Array, mime: string, extension: string }}
 */
export function exportSceneToBytes(exportScene, format) {
  const key = String(format || "stl").toLowerCase();
  const meta = FORMAT_META[key];
  if (!meta) {
    throw new Error(`Unsupported export format: ${format}`);
  }
  if (!exportScene || exportScene.triangleCount <= 0) {
    throw new Error("No triangles to export");
  }

  let bytes;
  if (key === "stl") {
    bytes = serializeStlBinary(exportScene);
  } else if (key === "obj") {
    bytes = new TextEncoder().encode(serializeObj(exportScene));
  } else if (key === "glb") {
    bytes = serializeGlb(exportScene);
  } else {
    bytes = new TextEncoder().encode(serializeGltfJson(exportScene));
  }

  return { bytes, mime: meta.mime, extension: meta.extension };
}

/**
 * Cooperative async version of exportSceneToBytes with chunked yielding and
 * AbortSignal cancellation support.
 *
 * @param {ReturnType<typeof collectExportScene>} exportScene
 * @param {"stl"|"obj"|"glb"|"gltf"} format
 * @param {{ signal?: AbortSignal, yieldControl?: () => Promise<void>, chunkSize?: number, yieldIntervalMs?: number }} [options]
 * @returns {Promise<{ bytes: Uint8Array, mime: string, extension: string }>}
 */
export async function exportSceneToBytesAsync(exportScene, format, options = {}) {
  const { signal = null } = options;
  throwIfAborted(signal);
  const key = String(format || "stl").toLowerCase();
  const meta = FORMAT_META[key];
  if (!meta) {
    throw new Error(`Unsupported export format: ${format}`);
  }
  if (!exportScene || exportScene.triangleCount <= 0) {
    throw new Error("No triangles to export");
  }

  let bytes;
  if (key === "stl") {
    bytes = await serializeStlBinaryAsync(exportScene, options);
  } else if (key === "obj") {
    bytes = new TextEncoder().encode(await serializeObjAsync(exportScene, options));
  } else if (key === "glb") {
    bytes = await serializeGlbAsync(exportScene, options);
  } else {
    bytes = new TextEncoder().encode(await serializeGltfJsonAsync(exportScene, options));
  }

  throwIfAborted(signal);
  return { bytes, mime: meta.mime, extension: meta.extension };
}
