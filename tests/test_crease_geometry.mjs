import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import zlib from "node:zlib";

import {
  DEFAULT_CREASE_ANGLE_DEG,
  buildCreaseBuffers,
} from "../site/viewer/crease_geometry.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..");

/**
 * Verbatim reference copy of the pre-optimization buildCreaseGeometry buffer
 * construction (Map-based edgeMap, template-literal slotMap, dynamic JS arrays)
 * used to verify exact behavioral parity.
 */
function baselineBuildCreaseBuffers(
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

  const edgeMap = new Map();
  const vCount = (vertices.length / 3) | 0;
  for (let t = 0; t < triCount; t++) {
    const a = triangles[3 * t], b = triangles[3 * t + 1], c = triangles[3 * t + 2];
    const ax = vertices[3 * a], ay = vertices[3 * a + 1], az = vertices[3 * a + 2];
    const ux = vertices[3 * b] - ax, uy = vertices[3 * b + 1] - ay, uz = vertices[3 * b + 2] - az;
    const vx = vertices[3 * c] - ax, vy = vertices[3 * c + 1] - ay, vz = vertices[3 * c + 2] - az;
    const nx = uy * vz - uz * vy;
    const ny = uz * vx - ux * vz;
    const nz = ux * vy - uy * vx;
    const len = Math.hypot(nx, ny, nz);
    if (len > 1e-12) {
      faceNx[t] = nx / len;
      faceNy[t] = ny / len;
      faceNz[t] = nz / len;
      faceArea[t] = 0.5 * len;
    }
    const pairs = [[a, b], [b, c], [c, a]];
    for (let p = 0; p < 3; p++) {
      const u = pairs[p][0] < pairs[p][1] ? pairs[p][0] : pairs[p][1];
      const v = pairs[p][0] < pairs[p][1] ? pairs[p][1] : pairs[p][0];
      const key = u * vCount + v;
      const prev = edgeMap.get(key);
      if (prev === undefined) {
        edgeMap.set(key, t);
      } else if (prev >= 0) {
        edgeMap.set(key, -(prev * triCount + t + 1));
      } else {
        edgeMap.set(key, -Number.MAX_SAFE_INTEGER);
      }
    }
  }

  const parent = new Int32Array(triCount);
  for (let t = 0; t < triCount; t++) parent[t] = t;
  const find = (x) => {
    while (parent[x] !== x) {
      parent[x] = parent[parent[x]];
      x = parent[x];
    }
    return x;
  };
  for (const val of edgeMap.values()) {
    if (val < 0 && val > -Number.MAX_SAFE_INTEGER) {
      const code = -val - 1;
      const t0 = Math.floor(code / triCount);
      const t1 = code - t0 * triCount;
      const dot = faceNx[t0] * faceNx[t1] + faceNy[t0] * faceNy[t1] + faceNz[t0] * faceNz[t1];
      if (dot >= cosLimit) {
        const r0 = find(t0), r1 = find(t1);
        if (r0 !== r1) parent[r1] = r0;
      }
    }
  }

  const slotMap = new Map();
  const outPos = [];
  const outNx = [];
  const outNy = [];
  const outNz = [];
  const outCol = useColors ? [] : null;
  const outIdx = new Uint32Array(triangles.length);
  for (let t = 0; t < triCount; t++) {
    const grp = find(t);
    const w = faceArea[t] || 1e-6;
    const wx = faceNx[t] * w, wy = faceNy[t] * w, wz = faceNz[t] * w;
    const cTag = useColors
      ? `${triColors[3 * t]},${triColors[3 * t + 1]},${triColors[3 * t + 2]}`
      : "";
    for (let k = 0; k < 3; k++) {
      const vi = triangles[3 * t + k];
      const skey = useColors ? `${vi}:${grp}:${cTag}` : `${vi}:${grp}`;
      let slot = slotMap.get(skey);
      if (slot === undefined) {
        slot = outNx.length;
        slotMap.set(skey, slot);
        outPos.push(vertices[3 * vi], vertices[3 * vi + 1], vertices[3 * vi + 2]);
        outNx.push(wx);
        outNy.push(wy);
        outNz.push(wz);
        if (useColors) {
          outCol.push(
            triColors[3 * t] / 255,
            triColors[3 * t + 1] / 255,
            triColors[3 * t + 2] / 255,
          );
        }
      } else {
        outNx[slot] += wx;
        outNy[slot] += wy;
        outNz[slot] += wz;
      }
      outIdx[3 * t + k] = slot;
    }
  }
  const outNorm = new Float32Array(outNx.length * 3);
  for (let i = 0; i < outNx.length; i++) {
    const len = Math.hypot(outNx[i], outNy[i], outNz[i]) || 1;
    outNorm[3 * i] = outNx[i] / len;
    outNorm[3 * i + 1] = outNy[i] / len;
    outNorm[3 * i + 2] = outNz[i] / len;
  }
  return {
    positions: new Float32Array(outPos),
    normals: outNorm,
    colors: useColors ? new Float32Array(outCol) : null,
    indices: outIdx,
  };
}

/**
 * Matches publishRenderReadout in site/viewer/viewer.js: extracts distinct
 * rendered RGB triples in first-use vertex order.
 */
function extractFirstUseColors(colors) {
  if (!colors) return [];
  const out = [];
  const seen = new Set();
  for (let i = 0; i < colors.length; i += 3) {
    const key = `${Math.round(colors[i] * 255)},${Math.round(colors[i + 1] * 255)},${Math.round(colors[i + 2] * 255)}`;
    if (!seen.has(key)) {
      seen.add(key);
      out.push(key);
    }
  }
  return out;
}

function assertBuffersMatch(actual, expected, { normTol = 1e-5 } = {}) {
  assert.equal(actual.positions.length, expected.positions.length, "positions length");
  assert.deepEqual(actual.positions, expected.positions, "positions exact match");
  assert.equal(actual.indices.length, expected.indices.length, "indices length");
  assert.deepEqual(actual.indices, expected.indices, "indices exact match");

  if (expected.normals === null) {
    assert.equal(actual.normals, null, "normals null");
  } else {
    assert.ok(actual.normals instanceof Float32Array, "normals is Float32Array");
    assert.equal(actual.normals.length, expected.normals.length, "normals length");
    let maxDiff = 0;
    for (let i = 0; i < expected.normals.length; i++) {
      const diff = Math.abs(actual.normals[i] - expected.normals[i]);
      if (diff > maxDiff) maxDiff = diff;
    }
    assert.ok(
      maxDiff <= normTol,
      `normals max diff ${maxDiff} exceeded tolerance ${normTol}`,
    );
    // Ensure typed arrays were sliced tightly and do not retain oversized backing buffers.
    assert.equal(
      actual.positions.buffer.byteLength,
      actual.positions.byteLength,
      "positions backing buffer tightly sized",
    );
    assert.equal(
      actual.normals.buffer.byteLength,
      actual.normals.byteLength,
      "normals backing buffer tightly sized",
    );
  }

  if (expected.colors === null) {
    assert.equal(actual.colors, null, "colors null");
  } else {
    assert.ok(actual.colors instanceof Float32Array, "colors is Float32Array");
    assert.deepEqual(actual.colors, expected.colors, "colors exact match");
    assert.equal(
      actual.colors.buffer.byteLength,
      actual.colors.byteLength,
      "colors backing buffer tightly sized",
    );
    assert.deepEqual(
      extractFirstUseColors(actual.colors),
      extractFirstUseColors(expected.colors),
      "first-use RGB color order matches",
    );
  }
}

function makeUnitCube() {
  const vertices = new Float32Array([
    0, 0, 0,
    1, 0, 0,
    1, 1, 0,
    0, 1, 0,
    0, 0, 1,
    1, 0, 1,
    1, 1, 1,
    0, 1, 1,
  ]);
  const triangles = new Uint32Array([
    0, 2, 1, 0, 3, 2, // bottom (-Z)
    0, 1, 5, 0, 5, 4, // front (-Y)
    1, 2, 6, 1, 6, 5, // right (+X)
    2, 3, 7, 2, 7, 6, // back (+Y)
    3, 0, 4, 3, 4, 7, // left (-X)
    4, 5, 6, 4, 6, 7, // top (+Z)
  ]);
  return { vertices, triangles };
}

function makeSmoothCylinder(segments = 24, radius = 1, height = 2) {
  const vertices = new Float32Array(segments * 2 * 3);
  for (let i = 0; i < segments; i++) {
    const theta = (2 * Math.PI * i) / segments;
    const x = radius * Math.cos(theta);
    const y = radius * Math.sin(theta);
    const b = 3 * (2 * i);
    vertices[b] = x;
    vertices[b + 1] = y;
    vertices[b + 2] = 0;
    vertices[b + 3] = x;
    vertices[b + 4] = y;
    vertices[b + 5] = height;
  }
  const triangles = new Uint32Array(segments * 2 * 3);
  for (let i = 0; i < segments; i++) {
    const next = (i + 1) % segments;
    const b0 = 2 * i;
    const t0 = 2 * i + 1;
    const b1 = 2 * next;
    const t1 = 2 * next + 1;
    const o = 6 * i;
    triangles[o] = b0;
    triangles[o + 1] = b1;
    triangles[o + 2] = t1;
    triangles[o + 3] = b0;
    triangles[o + 4] = t1;
    triangles[o + 5] = t0;
  }
  return { vertices, triangles };
}

function loadS42BallastMesh() {
  const manifestPath = path.join(REPO_ROOT, "site/viewer/assets/s42/assembly.json");
  const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
  const record = manifest.instances.find((inst) => inst.part_number === "BW-tank-ballast-bow-YR");
  assert.ok(record, "BW-tank-ballast-bow-YR present in S42 manifest");
  const packPath = path.join(REPO_ROOT, "site/viewer/assets/s42", record.mesh_url);
  const packBuf = zlib.gunzipSync(fs.readFileSync(packPath));
  const vertexBytes = record.vertex_count * 3 * Float32Array.BYTES_PER_ELEMENT;
  const indexBytes = record.triangle_count * 3 * Uint32Array.BYTES_PER_ELEMENT;
  const slice = packBuf.subarray(record.mesh_offset, record.mesh_offset + record.mesh_length);
  assert.equal(slice.byteLength, vertexBytes + indexBytes);
  const ab = slice.buffer.slice(slice.byteOffset, slice.byteOffset + slice.byteLength);
  return {
    vertices: new Float32Array(ab, 0, record.vertex_count * 3),
    triangles: new Uint32Array(ab, vertexBytes, record.triangle_count * 3),
  };
}

test("empty mesh preserves early return without normals or colors", () => {
  const vertices = new Float32Array([1, 2, 3]);
  const triangles = new Uint32Array(0);
  const actual = buildCreaseBuffers(vertices, triangles);
  const expected = baselineBuildCreaseBuffers(vertices, triangles);
  assert.strictEqual(actual.positions, vertices);
  assert.strictEqual(actual.indices, triangles);
  assert.equal(actual.normals, null);
  assert.equal(actual.colors, null);
  assertBuffersMatch(actual, expected);
});

test("smooth curved cylinder keeps shared vertices without splitting", () => {
  // 24 segments => 15 deg dihedral < 28 deg crease angle => all triangles in 1 smoothing group
  const { vertices, triangles } = makeSmoothCylinder(24);
  const actual = buildCreaseBuffers(vertices, triangles, 28);
  const expected = baselineBuildCreaseBuffers(vertices, triangles, 28);
  assert.equal(actual.positions.length / 3, 48, "no vertices split on smooth cylinder");
  assertBuffersMatch(actual, expected);
});

test("sharp creases on unit cube split 8 vertices into 24 with exact parity", () => {
  const { vertices, triangles } = makeUnitCube();
  const actual = buildCreaseBuffers(vertices, triangles, 28);
  const expected = baselineBuildCreaseBuffers(vertices, triangles, 28);
  assert.equal(actual.positions.length / 3, 24, "6 faces * 4 vertices = 24 split vertices");
  assertBuffersMatch(actual, expected);
});

test("degenerate and zero-area triangles preserve 1e-6 weight fallback and parity", () => {
  const vertices = new Float32Array([
    0, 0, 0,
    1, 0, 0,
    0, 1, 0,
    2, 0, 0, // collinear with (0,0,0) and (1,0,0)
  ]);
  const triangles = new Uint32Array([
    0, 1, 2, // valid triangle (+Z)
    0, 1, 3, // collinear zero-area triangle
    1, 1, 2, // repeated vertex degenerate triangle
  ]);
  const actual = buildCreaseBuffers(vertices, triangles, 28);
  const expected = baselineBuildCreaseBuffers(vertices, triangles, 28);
  assertBuffersMatch(actual, expected);
  // Ensure no NaN normals
  for (let i = 0; i < actual.normals.length; i++) {
    assert.ok(Number.isFinite(actual.normals[i]), `normal[${i}] is finite`);
  }
});

test("non-manifold edge (3+ coplanar triangles) does not union smoothing groups", () => {
  // Three triangles sharing edge (0, 1), all facing +Z (dot === 1 >= cosLimit).
  // Because edge (0, 1) has multiplicity 3, none of them may union across (0, 1).
  const vertices = new Float32Array([
    0, 0, 0, // 0
    1, 0, 0, // 1
    0.5, 1, 0, // 2
    0.5, 2, 0, // 3
    0.5, 3, 0, // 4
  ]);
  const triangles = new Uint32Array([
    0, 1, 2,
    0, 1, 3,
    0, 1, 4,
  ]);
  const actual = buildCreaseBuffers(vertices, triangles, 28);
  const expected = baselineBuildCreaseBuffers(vertices, triangles, 28);
  // Each triangle stays in its own smoothing group => 3 * 3 = 9 split vertices.
  assert.equal(actual.positions.length / 3, 9, "non-manifold shared vertices remain split");
  assertBuffersMatch(actual, expected);
});

test("colored meshes split vertices across color boundaries and preserve first-use color order", () => {
  // Two coplanar triangles sharing edge (1, 2) => same smoothing group.
  // Different colors must still split the shared vertices (1, 2).
  // A third coplanar triangle sharing edge (2, 3) with the same color as tri 1 shares vertices.
  const vertices = new Float32Array([
    0, 0, 0, // 0
    1, 0, 0, // 1
    0, 1, 0, // 2
    1, 1, 0, // 3
    2, 1, 0, // 4
  ]);
  const triangles = new Uint32Array([
    0, 1, 2, // color A (200, 30, 40)
    1, 3, 2, // color B (10, 120, 250)
    1, 4, 3, // color B (10, 120, 250)
  ]);
  const triColors = new Uint8Array([
    200, 30, 40,
    10, 120, 250,
    10, 120, 250,
  ]);
  const actual = buildCreaseBuffers(vertices, triangles, 28, triColors);
  const expected = baselineBuildCreaseBuffers(vertices, triangles, 28, triColors);
  // Tri 0 uses 3 slots (color A); Tri 1 splits verts 1 & 2 and adds 3 (3 new slots, color B);
  // Tri 2 reuses slots for verts 1 & 3 (same group + color B) and adds vert 4 (1 new slot) => 7 slots total.
  assert.equal(actual.positions.length / 3, 7);
  assert.deepEqual(extractFirstUseColors(actual.colors), ["200,30,40", "10,120,250"]);
  assertBuffersMatch(actual, expected);

  // Short triColors array must fall back to uncolored (matching baseline).
  const shortColors = new Uint8Array([200, 30, 40]);
  const actualShort = buildCreaseBuffers(vertices, triangles, 28, shortColors);
  const expectedShort = baselineBuildCreaseBuffers(vertices, triangles, 28, shortColors);
  assert.equal(actualShort.colors, null);
  assertBuffersMatch(actualShort, expectedShort);
});

test("BW-tank-ballast-bow-YR (123,138 tris) matches baseline in uncolored and colored modes", () => {
  const { vertices, triangles } = loadS42BallastMesh();
  const triCount = (triangles.length / 3) | 0;
  assert.equal(vertices.length / 3, 61569);
  assert.equal(triCount, 123138);

  // Uncolored parity
  const actualUncolored = buildCreaseBuffers(vertices, triangles, DEFAULT_CREASE_ANGLE_DEG, null);
  const expectedUncolored = baselineBuildCreaseBuffers(vertices, triangles, DEFAULT_CREASE_ANGLE_DEG, null);
  assertBuffersMatch(actualUncolored, expectedUncolored);

  // Colored parity (synthetic deterministic multi-color palette across triangles)
  const palette = [
    [180, 195, 210],
    [220, 90, 45],
    [60, 140, 200],
    [90, 175, 110],
    [235, 200, 65],
  ];
  const triColors = new Uint8Array(triCount * 3);
  for (let t = 0; t < triCount; t++) {
    const c = palette[((t / 64) | 0) % palette.length];
    triColors[3 * t] = c[0];
    triColors[3 * t + 1] = c[1];
    triColors[3 * t + 2] = c[2];
  }
  const actualColored = buildCreaseBuffers(vertices, triangles, DEFAULT_CREASE_ANGLE_DEG, triColors);
  const expectedColored = baselineBuildCreaseBuffers(vertices, triangles, DEFAULT_CREASE_ANGLE_DEG, triColors);
  assertBuffersMatch(actualColored, expectedColored);
});
