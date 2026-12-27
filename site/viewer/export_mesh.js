/* Client-side multi-format 3D mesh export (STL, OBJ, PLY, GLB).
   Pure ES module with zero external dependencies and zero network I/O.
   All serialization runs locally in browser memory from decoded mesh data
   (single parts via lastExport, assemblies via AssemblyScene).
*/

export const EXPORT_FORMATS = ["glb", "stl", "obj", "ply"];

const MIME_TYPES = {
  glb: "model/gltf-binary",
  stl: "model/stl",
  obj: "text/plain;charset=utf-8",
  ply: "application/octet-stream",
};

function sanitizeName(name, fallback = "mesh") {
  const cleaned = String(name || fallback)
    .replace(/\.(catpart|catproduct|zip)$/i, "")
    .replace(/[^\w.-]+/g, "_")
    .replace(/^_+|_+$/g, "");
  return cleaned || fallback;
}

function fmtObjCoord(v) {
  if (!Number.isFinite(v)) return "0";
  const rounded = Number(v.toPrecision(7));
  return Object.is(rounded, -0) ? "0" : String(rounded);
}

function srgbByteToLinear(byte) {
  const c = Math.min(Math.max(byte, 0), 255) / 255;
  return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
}

function computeTriNormal(ax, ay, az, bx, by, bz, cx, cy, cz) {
  const ux = bx - ax;
  const uy = by - ay;
  const uz = bz - az;
  const vx = cx - ax;
  const vy = cy - ay;
  const vz = cz - az;
  const nx = uy * vz - uz * vy;
  const ny = uz * vx - ux * vz;
  const nz = ux * vy - uy * vx;
  const len = Math.hypot(nx, ny, nz);
  if (len > 1e-12) {
    return [nx / len, ny / len, nz / len];
  }
  return [0, 0, 0];
}

function computeSmoothNormals(vertices, triangles) {
  const vCount = (vertices.length / 3) | 0;
  const normals = new Float32Array(vCount * 3);
  const triCount = (triangles.length / 3) | 0;
  for (let t = 0; t < triCount; t++) {
    const a = triangles[3 * t];
    const b = triangles[3 * t + 1];
    const c = triangles[3 * t + 2];
    const ax = vertices[3 * a], ay = vertices[3 * a + 1], az = vertices[3 * a + 2];
    const bx = vertices[3 * b], by = vertices[3 * b + 1], bz = vertices[3 * b + 2];
    const cx = vertices[3 * c], cy = vertices[3 * c + 1], cz = vertices[3 * c + 2];
    const ux = bx - ax, uy = by - ay, uz = bz - az;
    const vx = cx - ax, vy = cy - ay, vz = cz - az;
    const nx = uy * vz - uz * vy;
    const ny = uz * vx - ux * vz;
    const nz = ux * vy - uy * vx;
    normals[3 * a] += nx; normals[3 * a + 1] += ny; normals[3 * a + 2] += nz;
    normals[3 * b] += nx; normals[3 * b + 1] += ny; normals[3 * b + 2] += nz;
    normals[3 * c] += nx; normals[3 * c + 1] += ny; normals[3 * c + 2] += nz;
  }
  for (let i = 0; i < vCount; i++) {
    const nx = normals[3 * i];
    const ny = normals[3 * i + 1];
    const nz = normals[3 * i + 2];
    const len = Math.hypot(nx, ny, nz);
    if (len > 1e-12) {
      normals[3 * i] = nx / len;
      normals[3 * i + 1] = ny / len;
      normals[3 * i + 2] = nz / len;
    } else {
      normals[3 * i] = 0;
      normals[3 * i + 1] = 0;
      normals[3 * i + 2] = 1;
    }
  }
  return normals;
}

/**
 * Transform a flat Float32Array of xyz positions by a 4x4 column-major matrix
 * (the layout of THREE.Matrix4.elements).
 */
export function transformPositions(positions, matrixElements) {
  const out = new Float32Array(positions.length);
  if (!matrixElements || matrixElements.length < 16) {
    out.set(positions);
    return out;
  }
  const e = matrixElements;
  const e0 = e[0], e1 = e[1], e2 = e[2];
  const e4 = e[4], e5 = e[5], e6 = e[6];
  const e8 = e[8], e9 = e[9], e10 = e[10];
  const e12 = e[12], e13 = e[13], e14 = e[14];
  for (let i = 0; i < positions.length; i += 3) {
    const x = positions[i];
    const y = positions[i + 1];
    const z = positions[i + 2];
    out[i] = e0 * x + e4 * y + e8 * z + e12;
    out[i + 1] = e1 * x + e5 * y + e9 * z + e13;
    out[i + 2] = e2 * x + e6 * y + e10 * z + e14;
  }
  return out;
}

/**
 * Collect exportable mesh payload for single-part mode.
 * Respects hidden bodies in bodiesComponents when scope === "visible".
 */
export function collectSinglePartExport(lastExport, bodiesComponents = null, scope = "entire") {
  if (!lastExport || !lastExport.vertices || !lastExport.triangles || lastExport.triangles.length === 0) {
    return {
      modelName: (lastExport && lastExport.name) || "model",
      unitLabel: "part",
      totalCount: 0,
      visibleCount: 0,
      selectedCount: 0,
      triangleCount: 0,
      hasNativeColors: false,
      meshes: [],
    };
  }

  const triCount = (lastExport.triangles.length / 3) | 0;
  const hasColors = !!(lastExport.triColors && lastExport.triColors.length >= triCount * 3);
  const hasMultiBodies =
    Array.isArray(bodiesComponents) &&
    bodiesComponents.length >= 2 &&
    lastExport.componentLabels &&
    lastExport.componentLabels.length === triCount;

  if (!hasMultiBodies) {
    return {
      modelName: lastExport.name || "model",
      unitLabel: "part",
      totalCount: 1,
      visibleCount: 1,
      selectedCount: 1,
      triangleCount: triCount,
      hasNativeColors: hasColors,
      meshes: [
        {
          name: sanitizeName(lastExport.name, "part"),
          vertices: lastExport.vertices,
          triangles: lastExport.triangles,
          triColors: hasColors ? lastExport.triColors : null,
        },
      ],
    };
  }

  const totalCount = bodiesComponents.length;
  const visibleCount = bodiesComponents.filter((c) => c.visible).length;
  const wantVisibleOnly = scope === "visible";

  if (!wantVisibleOnly || visibleCount === totalCount) {
    return {
      modelName: lastExport.name || "model",
      unitLabel: "body",
      totalCount,
      visibleCount,
      selectedCount: wantVisibleOnly ? visibleCount : totalCount,
      triangleCount: triCount,
      hasNativeColors: hasColors,
      meshes: [
        {
          name: sanitizeName(lastExport.name, "part"),
          vertices: lastExport.vertices,
          triangles: lastExport.triangles,
          triColors: hasColors ? lastExport.triColors : null,
        },
      ],
    };
  }

  if (visibleCount === 0) {
    return {
      modelName: lastExport.name || "model",
      unitLabel: "body",
      totalCount,
      visibleCount: 0,
      selectedCount: 0,
      triangleCount: 0,
      hasNativeColors: hasColors,
      meshes: [],
    };
  }

  const labels = lastExport.componentLabels;
  const keptTris = [];
  const keptColors = hasColors ? [] : null;
  for (let t = 0; t < triCount; t++) {
    const comp = bodiesComponents[labels[t]];
    if (comp && comp.visible) {
      keptTris.push(
        lastExport.triangles[3 * t],
        lastExport.triangles[3 * t + 1],
        lastExport.triangles[3 * t + 2],
      );
      if (keptColors) {
        keptColors.push(
          lastExport.triColors[3 * t],
          lastExport.triColors[3 * t + 1],
          lastExport.triColors[3 * t + 2],
        );
      }
    }
  }

  // Compact vertices referenced by the kept triangles
  const vertRemap = new Int32Array((lastExport.vertices.length / 3) | 0).fill(-1);
  const newVerts = [];
  const newTris = new Uint32Array(keptTris.length);
  let nextIdx = 0;
  for (let i = 0; i < keptTris.length; i++) {
    const oldV = keptTris[i];
    let mapped = vertRemap[oldV];
    if (mapped === -1) {
      mapped = nextIdx++;
      vertRemap[oldV] = mapped;
      newVerts.push(
        lastExport.vertices[3 * oldV],
        lastExport.vertices[3 * oldV + 1],
        lastExport.vertices[3 * oldV + 2],
      );
    }
    newTris[i] = mapped;
  }

  return {
    modelName: lastExport.name || "model",
    unitLabel: "body",
    totalCount,
    visibleCount,
    selectedCount: visibleCount,
    triangleCount: (newTris.length / 3) | 0,
    hasNativeColors: hasColors,
    meshes: newTris.length > 0
      ? [
          {
            name: sanitizeName(lastExport.name, "part"),
            vertices: new Float32Array(newVerts),
            triangles: newTris,
            triColors: keptColors ? new Uint8Array(keptColors) : null,
          },
        ]
      : [],
  };
}

/**
 * Extract raw geometry arrays from an assembly instance's primary THREE.Mesh child.
 */
function extractInstanceGeometry(inst, assemblyScene) {
  let primaryMesh = null;
  inst.traverse((child) => {
    if (!primaryMesh && child.isMesh && child.geometry) {
      primaryMesh = child;
    }
  });
  if (!primaryMesh) return null;
  const geom = primaryMesh.geometry;
  const posAttr = geom.getAttribute("position");
  if (!posAttr || posAttr.count === 0) return null;

  const indexAttr = geom.getIndex();
  let triangles;
  if (indexAttr && indexAttr.array) {
    triangles = indexAttr.array instanceof Uint32Array
      ? indexAttr.array
      : new Uint32Array(indexAttr.array);
  } else {
    const count = posAttr.count - (posAttr.count % 3);
    triangles = new Uint32Array(count);
    for (let i = 0; i < count; i++) triangles[i] = i;
  }
  const triCount = (triangles.length / 3) | 0;
  if (triCount === 0) return null;

  // Look up optional native triColors from geometryPool or vertex color attribute
  let triColors = null;
  const partNumber = inst.userData && inst.userData.partNumber;
  const poolEntry = partNumber && assemblyScene && assemblyScene.geometryPool
    ? assemblyScene.geometryPool.get(partNumber)
    : null;
  if (poolEntry && poolEntry.triColors && poolEntry.triColors.length >= triCount * 3) {
    triColors = poolEntry.triColors;
  } else {
    const colorAttr = geom.getAttribute("color");
    if (colorAttr && colorAttr.count >= posAttr.count) {
      triColors = new Uint8Array(triCount * 3);
      for (let t = 0; t < triCount; t++) {
        const v0 = triangles[3 * t];
        triColors[3 * t] = Math.round(Math.min(Math.max(colorAttr.getX(v0), 0), 1) * 255);
        triColors[3 * t + 1] = Math.round(Math.min(Math.max(colorAttr.getY(v0), 0), 1) * 255);
        triColors[3 * t + 2] = Math.round(Math.min(Math.max(colorAttr.getZ(v0), 0), 1) * 255);
      }
    }
  }

  return {
    positions: posAttr.array,
    triangles,
    triCount,
    triColors,
  };
}

/**
 * Collect exportable mesh payload for assembly mode from AssemblyScene.
 * Applies each instance's current CATIA assembly transform matrix (inst.matrix)
 * so every exported part sits at its assembled world position.
 */
export function collectAssemblyExport(assemblyScene, modelName = "assembly", scope = "entire") {
  if (!assemblyScene || typeof assemblyScene.getPlacedInstances !== "function") {
    return {
      modelName,
      unitLabel: "part",
      totalCount: 0,
      visibleCount: 0,
      selectedCount: 0,
      triangleCount: 0,
      hasNativeColors: false,
      meshes: [],
    };
  }

  const placed = assemblyScene.getPlacedInstances();
  const wantVisibleOnly = scope === "visible";
  let totalCount = 0;
  let visibleCount = 0;
  let triangleCount = 0;
  let hasNativeColors = false;
  const meshes = [];

  for (const inst of placed) {
    const extracted = extractInstanceGeometry(inst, assemblyScene);
    if (!extracted) continue;
    totalCount += 1;
    const isVis = inst.visible !== false;
    if (isVis) visibleCount += 1;
    if (extracted.triColors) hasNativeColors = true;
    if (wantVisibleOnly && !isVis) continue;

    const matrixElements = inst.matrix && inst.matrix.elements ? inst.matrix.elements : null;
    const transformedVerts = transformPositions(extracted.positions, matrixElements);
    triangleCount += extracted.triCount;
    meshes.push({
      name: sanitizeName(
        (inst.userData && inst.userData.instanceName) || inst.name,
        `part_${meshes.length + 1}`,
      ),
      vertices: transformedVerts,
      triangles: extracted.triangles,
      triColors: extracted.triColors,
    });
  }

  return {
    modelName,
    unitLabel: "part",
    totalCount,
    visibleCount,
    selectedCount: wantVisibleOnly ? visibleCount : totalCount,
    triangleCount,
    hasNativeColors,
    meshes,
  };
}

/**
 * Serialize meshes to binary little-endian STL.
 */
export function serializeSTL(meshes) {
  let totalTris = 0;
  for (const m of meshes) totalTris += (m.triangles.length / 3) | 0;

  const buf = new ArrayBuffer(84 + totalTris * 50);
  const view = new DataView(buf);
  const head = "CARDIS mesh export";
  for (let i = 0; i < head.length; i++) view.setUint8(i, head.charCodeAt(i));
  view.setUint32(80, totalTris, true);

  let o = 84;
  for (const m of meshes) {
    const verts = m.vertices;
    const tris = m.triangles;
    const n = (tris.length / 3) | 0;
    for (let t = 0; t < n; t++) {
      const a = tris[3 * t] * 3;
      const b = tris[3 * t + 1] * 3;
      const c = tris[3 * t + 2] * 3;
      const ax = verts[a], ay = verts[a + 1], az = verts[a + 2];
      const bx = verts[b], by = verts[b + 1], bz = verts[b + 2];
      const cx = verts[c], cy = verts[c + 1], cz = verts[c + 2];
      const [nx, ny, nz] = computeTriNormal(ax, ay, az, bx, by, bz, cx, cy, cz);

      view.setFloat32(o, nx, true); o += 4;
      view.setFloat32(o, ny, true); o += 4;
      view.setFloat32(o, nz, true); o += 4;
      view.setFloat32(o, ax, true); o += 4;
      view.setFloat32(o, ay, true); o += 4;
      view.setFloat32(o, az, true); o += 4;
      view.setFloat32(o, bx, true); o += 4;
      view.setFloat32(o, by, true); o += 4;
      view.setFloat32(o, bz, true); o += 4;
      view.setFloat32(o, cx, true); o += 4;
      view.setFloat32(o, cy, true); o += 4;
      view.setFloat32(o, cz, true); o += 4;
      view.setUint16(o, 0, true); o += 2;
    }
  }
  return new Uint8Array(buf);
}

/**
 * Serialize meshes to plain-text Wavefront OBJ.
 */
export function serializeOBJ(meshes) {
  const lines = ["# CARDIS mesh export"];
  let vertexOffset = 1;
  for (let idx = 0; idx < meshes.length; idx++) {
    const m = meshes[idx];
    const verts = m.vertices;
    const tris = m.triangles;
    const vCount = (verts.length / 3) | 0;
    const tCount = (tris.length / 3) | 0;
    if (vCount === 0 || tCount === 0) continue;

    lines.push(`o ${sanitizeName(m.name, `part_${idx + 1}`)}`);
    for (let i = 0; i < vCount; i++) {
      lines.push(
        `v ${fmtObjCoord(verts[3 * i])} ${fmtObjCoord(verts[3 * i + 1])} ${fmtObjCoord(verts[3 * i + 2])}`,
      );
    }
    for (let t = 0; t < tCount; t++) {
      const a = tris[3 * t] + vertexOffset;
      const b = tris[3 * t + 1] + vertexOffset;
      const c = tris[3 * t + 2] + vertexOffset;
      lines.push(`f ${a} ${b} ${c}`);
    }
    vertexOffset += vCount;
  }
  return new TextEncoder().encode(lines.join("\n") + "\n");
}

/**
 * Serialize meshes to binary little-endian PLY.
 * Preserves native per-face RGB colors when preserveColors is true and
 * at least one mesh provides triColors.
 */
export function serializePLY(meshes, { preserveColors = true } = {}) {
  let totalVerts = 0;
  let totalTris = 0;
  let anyColors = false;
  for (const m of meshes) {
    totalVerts += (m.vertices.length / 3) | 0;
    totalTris += (m.triangles.length / 3) | 0;
    if (m.triColors && m.triColors.length >= m.triangles.length) {
      anyColors = true;
    }
  }
  const writeColors = Boolean(preserveColors && anyColors);

  const headerLines = [
    "ply",
    "format binary_little_endian 1.0",
    "comment CARDIS mesh export",
    `element vertex ${totalVerts}`,
    "property float x",
    "property float y",
    "property float z",
    `element face ${totalTris}`,
    "property list uchar int vertex_indices",
  ];
  if (writeColors) {
    headerLines.push("property uchar red", "property uchar green", "property uchar blue");
  }
  headerLines.push("end_header\n");
  const headerBytes = new TextEncoder().encode(headerLines.join("\n"));

  const faceStride = writeColors ? 16 : 13;
  const bodySize = totalVerts * 12 + totalTris * faceStride;
  const out = new Uint8Array(headerBytes.length + bodySize);
  out.set(headerBytes, 0);
  const view = new DataView(out.buffer, headerBytes.length);

  let o = 0;
  for (const m of meshes) {
    const verts = m.vertices;
    const vCount = (verts.length / 3) | 0;
    for (let i = 0; i < vCount; i++) {
      view.setFloat32(o, verts[3 * i], true); o += 4;
      view.setFloat32(o, verts[3 * i + 1], true); o += 4;
      view.setFloat32(o, verts[3 * i + 2], true); o += 4;
    }
  }

  let vertBase = 0;
  for (const m of meshes) {
    const tris = m.triangles;
    const cols = m.triColors;
    const hasMeshCols = Boolean(cols && cols.length >= tris.length);
    const tCount = (tris.length / 3) | 0;
    for (let t = 0; t < tCount; t++) {
      view.setUint8(o, 3); o += 1;
      view.setInt32(o, tris[3 * t] + vertBase, true); o += 4;
      view.setInt32(o, tris[3 * t + 1] + vertBase, true); o += 4;
      view.setInt32(o, tris[3 * t + 2] + vertBase, true); o += 4;
      if (writeColors) {
        if (hasMeshCols) {
          view.setUint8(o, cols[3 * t]);
          view.setUint8(o + 1, cols[3 * t + 1]);
          view.setUint8(o + 2, cols[3 * t + 2]);
        } else {
          // Default CARDIS lavender-gray fallback when mixing colored & uncolored parts
          view.setUint8(o, 210);
          view.setUint8(o + 1, 210);
          view.setUint8(o + 2, 255);
        }
        o += 3;
      }
    }
    vertBase += (m.vertices.length / 3) | 0;
  }

  return out;
}

/**
 * Serialize meshes to binary glTF 2.0 (.glb).
 * Preserves per-part node hierarchy and optional native linear vertex colors.
 */
export function serializeGLB(meshes, { preserveColors = true, modelName = "CARDIS Export" } = {}) {
  const binChunks = [];
  let binLength = 0;

  function appendBufferView(typedArray, target) {
    const byteLength = typedArray.byteLength;
    const pad = (4 - (byteLength % 4)) % 4;
    const byteOffset = binLength;
    binChunks.push(new Uint8Array(typedArray.buffer, typedArray.byteOffset, byteLength));
    if (pad > 0) binChunks.push(new Uint8Array(pad));
    binLength += byteLength + pad;
    const viewIdx = bufferViews.length;
    bufferViews.push({
      buffer: 0,
      byteOffset,
      byteLength,
      target,
    });
    return viewIdx;
  }

  const bufferViews = [];
  const accessors = [];
  const gltfMeshes = [];
  const nodes = [];
  const materials = [];
  let defaultMatIdx = null;
  let colorMatIdx = null;

  function getMaterialIndex(withVertexColor) {
    if (withVertexColor) {
      if (colorMatIdx === null) {
        colorMatIdx = materials.length;
        materials.push({
          name: "CARDIS Native Color",
          pbrMetallicRoughness: {
            baseColorFactor: [1.0, 1.0, 1.0, 1.0],
            metallicFactor: 0.1,
            roughnessFactor: 0.65,
          },
          doubleSided: true,
        });
      }
      return colorMatIdx;
    }
    if (defaultMatIdx === null) {
      defaultMatIdx = materials.length;
      materials.push({
        name: "CARDIS Default",
        pbrMetallicRoughness: {
          baseColorFactor: [0.8235, 0.8235, 1.0, 1.0],
          metallicFactor: 0.1,
          roughnessFactor: 0.65,
        },
        doubleSided: true,
      });
    }
    return defaultMatIdx;
  }

  for (let idx = 0; idx < meshes.length; idx++) {
    const m = meshes[idx];
    const srcVerts = m.vertices;
    const srcTris = m.triangles;
    const tCount = (srcTris.length / 3) | 0;
    if (tCount === 0 || srcVerts.length === 0) continue;

    const useColors = Boolean(preserveColors && m.triColors && m.triColors.length >= tCount * 3);
    let posArr;
    let normArr;
    let colArr = null;
    let idxArr;

    if (useColors) {
      // Unindex per triangle so each face carries its exact native RGB without bleed.
      const vOutCount = tCount * 3;
      posArr = new Float32Array(vOutCount * 3);
      normArr = new Float32Array(vOutCount * 3);
      colArr = new Float32Array(vOutCount * 3);
      idxArr = new Uint32Array(vOutCount);
      for (let t = 0; t < tCount; t++) {
        const a = srcTris[3 * t] * 3;
        const b = srcTris[3 * t + 1] * 3;
        const c = srcTris[3 * t + 2] * 3;
        const ax = srcVerts[a], ay = srcVerts[a + 1], az = srcVerts[a + 2];
        const bx = srcVerts[b], by = srcVerts[b + 1], bz = srcVerts[b + 2];
        const cx = srcVerts[c], cy = srcVerts[c + 1], cz = srcVerts[c + 2];
        const [nx, ny, nz] = computeTriNormal(ax, ay, az, bx, by, bz, cx, cy, cz);
        const r = srgbByteToLinear(m.triColors[3 * t]);
        const g = srgbByteToLinear(m.triColors[3 * t + 1]);
        const bl = srgbByteToLinear(m.triColors[3 * t + 2]);

        const base = t * 9;
        posArr[base] = ax; posArr[base + 1] = ay; posArr[base + 2] = az;
        posArr[base + 3] = bx; posArr[base + 4] = by; posArr[base + 5] = bz;
        posArr[base + 6] = cx; posArr[base + 7] = cy; posArr[base + 8] = cz;

        for (let k = 0; k < 3; k++) {
          normArr[base + k * 3] = nx;
          normArr[base + k * 3 + 1] = ny;
          normArr[base + k * 3 + 2] = nz;
          colArr[base + k * 3] = r;
          colArr[base + k * 3 + 1] = g;
          colArr[base + k * 3 + 2] = bl;
          idxArr[t * 3 + k] = t * 3 + k;
        }
      }
    } else {
      posArr = srcVerts instanceof Float32Array ? srcVerts : new Float32Array(srcVerts);
      idxArr = srcTris instanceof Uint32Array ? srcTris : new Uint32Array(srcTris);
      normArr = computeSmoothNormals(posArr, idxArr);
    }

    const vCount = (posArr.length / 3) | 0;
    let minX = Infinity, minY = Infinity, minZ = Infinity;
    let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
    for (let i = 0; i < vCount; i++) {
      const x = posArr[3 * i];
      const y = posArr[3 * i + 1];
      const z = posArr[3 * i + 2];
      if (x < minX) minX = x;
      if (y < minY) minY = y;
      if (z < minZ) minZ = z;
      if (x > maxX) maxX = x;
      if (y > maxY) maxY = y;
      if (z > maxZ) maxZ = z;
    }

    const posView = appendBufferView(posArr, 34962);
    const posAcc = accessors.length;
    accessors.push({
      bufferView: posView,
      componentType: 5126,
      count: vCount,
      type: "VEC3",
      min: [minX, minY, minZ],
      max: [maxX, maxY, maxZ],
    });

    const normView = appendBufferView(normArr, 34962);
    const normAcc = accessors.length;
    accessors.push({
      bufferView: normView,
      componentType: 5126,
      count: vCount,
      type: "VEC3",
    });

    const attributes = {
      POSITION: posAcc,
      NORMAL: normAcc,
    };

    if (colArr) {
      const colView = appendBufferView(colArr, 34962);
      const colAcc = accessors.length;
      accessors.push({
        bufferView: colView,
        componentType: 5126,
        count: vCount,
        type: "VEC3",
      });
      attributes.COLOR_0 = colAcc;
    }

    const idxView = appendBufferView(idxArr, 34963);
    const idxAcc = accessors.length;
    accessors.push({
      bufferView: idxView,
      componentType: 5125,
      count: idxArr.length,
      type: "SCALAR",
    });

    const meshName = sanitizeName(m.name, `part_${idx + 1}`);
    const meshIdx = gltfMeshes.length;
    gltfMeshes.push({
      name: meshName,
      primitives: [
        {
          attributes,
          indices: idxAcc,
          material: getMaterialIndex(useColors),
        },
      ],
    });

    nodes.push({
      name: meshName,
      mesh: meshIdx,
    });
  }

  const gltf = {
    asset: {
      version: "2.0",
      generator: "CARDIS",
    },
    scene: 0,
    scenes: [
      {
        name: sanitizeName(modelName, "CARDIS_Export"),
        nodes: nodes.map((_, i) => i),
      },
    ],
    nodes,
    meshes: gltfMeshes,
    materials,
    accessors,
    bufferViews,
    buffers: [{ byteLength: binLength }],
  };

  const jsonRaw = new TextEncoder().encode(JSON.stringify(gltf));
  const jsonPad = (4 - (jsonRaw.length % 4)) % 4;
  const jsonLen = jsonRaw.length + jsonPad;
  const totalLen = 12 + 8 + jsonLen + 8 + binLength;

  const out = new Uint8Array(totalLen);
  const view = new DataView(out.buffer);
  // GLB header
  view.setUint32(0, 0x46546c67, true); // "glTF"
  view.setUint32(4, 2, true); // version 2
  view.setUint32(8, totalLen, true);

  // Chunk 0: JSON
  view.setUint32(12, jsonLen, true);
  view.setUint32(16, 0x4e4f534a, true); // "JSON"
  out.set(jsonRaw, 20);
  for (let i = 0; i < jsonPad; i++) out[20 + jsonRaw.length + i] = 0x20;

  // Chunk 1: BIN
  const binHeaderOffset = 20 + jsonLen;
  view.setUint32(binHeaderOffset, binLength, true);
  view.setUint32(binHeaderOffset + 4, 0x004e4942, true); // "BIN\0"
  let cursor = binHeaderOffset + 8;
  for (const chunk of binChunks) {
    out.set(chunk, cursor);
    cursor += chunk.length;
  }

  return out;
}

/**
 * Serialize collected meshes in the requested format.
 */
export function serializeExport(format, meshes, options = {}) {
  const fmt = String(format || "glb").toLowerCase();
  let bytes;
  switch (fmt) {
    case "stl":
      bytes = serializeSTL(meshes);
      break;
    case "obj":
      bytes = serializeOBJ(meshes);
      break;
    case "ply":
      bytes = serializePLY(meshes, options);
      break;
    case "glb":
      bytes = serializeGLB(meshes, options);
      break;
    default:
      throw new Error(`Unsupported export format: ${format}`);
  }
  return {
    bytes,
    mime: MIME_TYPES[fmt],
    extension: fmt,
  };
}
