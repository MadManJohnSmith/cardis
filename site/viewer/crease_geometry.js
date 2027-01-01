/* Pure crease-angle normal splitting and optional per-triangle color packing
   for Part Mode meshes. Zero Three.js or DOM dependencies so Node tests can
   verify exact output parity and benchmark directly. */

export const DEFAULT_CREASE_ANGLE_DEG = 28;

/**
 * Split vertex normals at sharp creases (> creaseDeg) while keeping smooth
 * shading across curved CAD surfaces (cylinders, fillets, bodywork).
 * Optionally attaches per-triangle native CATIA RGB colors (Uint8Array, 3 B/tri).
 *
 * Uses flat typed-array tables (open-addressed edge hash table + per-vertex
 * linked chain for output slots) and pre-sized typed output buffers sliced to
 * exact length so no oversized backing ArrayBuffers are retained.
 *
 * @param {Float32Array} vertices  Flat xyz coordinates (length = vCount * 3)
 * @param {Uint32Array} triangles  Flat triangle vertex indices (length = triCount * 3)
 * @param {number} [creaseDeg=28]  Dihedral crease threshold in degrees
 * @param {Uint8Array|null} [triColors=null] Optional per-triangle RGB bytes (length >= triCount * 3)
 * @returns {{
 *   positions: Float32Array,
 *   normals: Float32Array|null,
 *   colors: Float32Array|null,
 *   indices: Uint32Array,
 * }}
 */
export function buildCreaseBuffers(
  vertices,
  triangles,
  creaseDeg = DEFAULT_CREASE_ANGLE_DEG,
  triColors = null,
) {
  const triCount = (triangles.length / 3) | 0;
  if (triCount === 0) {
    return {
      positions: vertices,
      normals: null,
      colors: null,
      indices: triangles,
    };
  }

  const useColors = !!(triColors && triColors.length >= triCount * 3);
  const cosLimit = Math.cos((creaseDeg * Math.PI) / 180);

  const faceNx = new Float32Array(triCount);
  const faceNy = new Float32Array(triCount);
  const faceNz = new Float32Array(triCount);
  const faceArea = new Float32Array(triCount);

  // Phase 1: Face normals and power-of-two open-addressed edge hash table.
  // Sized to at least 4 * triCount slots so load factor stays <= 0.75 even for
  // completely disconnected triangle soups (3 * triCount unique edges).
  let edgeCap = 16;
  const minEdgeCap = triCount * 4;
  while (edgeCap < minEdgeCap) edgeCap *= 2;
  const edgeMask = edgeCap - 1;

  const edgeU = new Int32Array(edgeCap);
  edgeU.fill(-1);
  const edgeV = new Int32Array(edgeCap);
  const edgeT0 = new Int32Array(edgeCap);
  // edgeT1 sentinel states:
  //   -1  : empty slot or single triangle (boundary edge)
  //   >=0 : manifold edge shared by (edgeT0[i], edgeT1[i])
  //   -2  : non-manifold edge shared by 3+ triangles
  const edgeT1 = new Int32Array(edgeCap);
  edgeT1.fill(-1);

  const insertEdge = (p0, p1, t) => {
    const u = p0 < p1 ? p0 : p1;
    const v = p0 < p1 ? p1 : p0;
    let h = (Math.imul(u, 0x9e3779b1) ^ Math.imul(v, 0x85ebca77)) & edgeMask;
    while (true) {
      const eu = edgeU[h];
      if (eu === -1) {
        edgeU[h] = u;
        edgeV[h] = v;
        edgeT0[h] = t;
        return;
      }
      if (eu === u && edgeV[h] === v) {
        edgeT1[h] = edgeT1[h] === -1 ? t : -2;
        return;
      }
      h = (h + 1) & edgeMask;
    }
  };

  for (let t = 0; t < triCount; t++) {
    const t3 = 3 * t;
    const a = triangles[t3];
    const b = triangles[t3 + 1];
    const c = triangles[t3 + 2];
    const a3 = 3 * a;
    const b3 = 3 * b;
    const c3 = 3 * c;
    const ax = vertices[a3];
    const ay = vertices[a3 + 1];
    const az = vertices[a3 + 2];
    const ux = vertices[b3] - ax;
    const uy = vertices[b3 + 1] - ay;
    const uz = vertices[b3 + 2] - az;
    const vx = vertices[c3] - ax;
    const vy = vertices[c3 + 1] - ay;
    const vz = vertices[c3 + 2] - az;
    const nx = uy * vz - uz * vy;
    const ny = uz * vx - ux * vz;
    const nz = ux * vy - uy * vx;
    const len = Math.sqrt(nx * nx + ny * ny + nz * nz);
    if (len > 1e-12) {
      const invLen = 1 / len;
      faceNx[t] = nx * invLen;
      faceNy[t] = ny * invLen;
      faceNz[t] = nz * invLen;
      faceArea[t] = 0.5 * len;
    }
    insertEdge(a, b, t);
    insertEdge(b, c, t);
    insertEdge(c, a, t);
  }

  // Phase 2: Path-compressed union-find over manifold edges within crease angle.
  const parent = new Int32Array(triCount);
  for (let t = 0; t < triCount; t++) parent[t] = t;
  const find = (x) => {
    while (parent[x] !== x) {
      parent[x] = parent[parent[x]];
      x = parent[x];
    }
    return x;
  };

  for (let i = 0; i < edgeCap; i++) {
    const t1 = edgeT1[i];
    if (t1 >= 0) {
      const t0 = edgeT0[i];
      const dot =
        faceNx[t0] * faceNx[t1] +
        faceNy[t0] * faceNy[t1] +
        faceNz[t0] * faceNz[t1];
      if (dot >= cosLimit) {
        const r0 = find(t0);
        const r1 = find(t1);
        if (r0 !== r1) parent[r1] = r0;
      }
    }
  }

  // Phase 3: Vertex splitting via per-vertex Int32Array linked chains and
  // direct typed-array output accumulation.
  const vCount = (vertices.length / 3) | 0;
  const maxSlots = triCount * 3;
  const vertHead = new Int32Array(vCount);
  vertHead.fill(-1);
  const slotNext = new Int32Array(maxSlots);
  const slotGrp = new Int32Array(maxSlots);
  const slotCol = useColors ? new Int32Array(maxSlots) : null;

  const outPos = new Float32Array(maxSlots * 3);
  const outNorm = new Float32Array(maxSlots * 3);
  const outCol = useColors ? new Float32Array(maxSlots * 3) : null;
  const outIdx = new Uint32Array(triangles.length);

  let slotCount = 0;
  if (useColors) {
    for (let t = 0; t < triCount; t++) {
      const grp = find(t);
      const w = faceArea[t] || 1e-6;
      const wx = faceNx[t] * w;
      const wy = faceNy[t] * w;
      const wz = faceNz[t] * w;
      const t3 = 3 * t;
      const r = triColors[t3];
      const g = triColors[t3 + 1];
      const b = triColors[t3 + 2];
      const packedColor = (r << 16) | (g << 8) | b;
      const rf = r / 255;
      const gf = g / 255;
      const bf = b / 255;

      for (let k = 0; k < 3; k++) {
        const vi = triangles[t3 + k];
        let slot = vertHead[vi];
        while (slot >= 0 && (slotGrp[slot] !== grp || slotCol[slot] !== packedColor)) {
          slot = slotNext[slot];
        }
        if (!(slot >= 0)) {
          slot = slotCount++;
          slotGrp[slot] = grp;
          slotCol[slot] = packedColor;
          slotNext[slot] = vertHead[vi];
          vertHead[vi] = slot;
          const s3 = 3 * slot;
          const v3 = 3 * vi;
          outPos[s3] = vertices[v3];
          outPos[s3 + 1] = vertices[v3 + 1];
          outPos[s3 + 2] = vertices[v3 + 2];
          outNorm[s3] = wx;
          outNorm[s3 + 1] = wy;
          outNorm[s3 + 2] = wz;
          outCol[s3] = rf;
          outCol[s3 + 1] = gf;
          outCol[s3 + 2] = bf;
        } else {
          const s3 = 3 * slot;
          outNorm[s3] += wx;
          outNorm[s3 + 1] += wy;
          outNorm[s3 + 2] += wz;
        }
        outIdx[t3 + k] = slot;
      }
    }
  } else {
    for (let t = 0; t < triCount; t++) {
      const grp = find(t);
      const w = faceArea[t] || 1e-6;
      const wx = faceNx[t] * w;
      const wy = faceNy[t] * w;
      const wz = faceNz[t] * w;
      const t3 = 3 * t;

      for (let k = 0; k < 3; k++) {
        const vi = triangles[t3 + k];
        let slot = vertHead[vi];
        while (slot >= 0 && slotGrp[slot] !== grp) {
          slot = slotNext[slot];
        }
        if (!(slot >= 0)) {
          slot = slotCount++;
          slotGrp[slot] = grp;
          slotNext[slot] = vertHead[vi];
          vertHead[vi] = slot;
          const s3 = 3 * slot;
          const v3 = 3 * vi;
          outPos[s3] = vertices[v3];
          outPos[s3 + 1] = vertices[v3 + 1];
          outPos[s3 + 2] = vertices[v3 + 2];
          outNorm[s3] = wx;
          outNorm[s3 + 1] = wy;
          outNorm[s3 + 2] = wz;
        } else {
          const s3 = 3 * slot;
          outNorm[s3] += wx;
          outNorm[s3 + 1] += wy;
          outNorm[s3 + 2] += wz;
        }
        outIdx[t3 + k] = slot;
      }
    }
  }

  // Normalize accumulated vertex normals in place.
  const outLen = slotCount * 3;
  for (let s3 = 0; s3 < outLen; s3 += 3) {
    const nx = outNorm[s3];
    const ny = outNorm[s3 + 1];
    const nz = outNorm[s3 + 2];
    const len = Math.sqrt(nx * nx + ny * ny + nz * nz) || 1;
    outNorm[s3] = nx / len;
    outNorm[s3 + 1] = ny / len;
    outNorm[s3 + 2] = nz / len;
  }

  // Slice to exact active length so oversized backing buffers are not retained.
  const tight = slotCount === maxSlots;
  return {
    positions: tight ? outPos : outPos.slice(0, outLen),
    normals: tight ? outNorm : outNorm.slice(0, outLen),
    colors: useColors ? (tight ? outCol : outCol.slice(0, outLen)) : null,
    indices: outIdx,
  };
}
