import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import {
  COMPARE_COLORS,
  DEFAULT_UNCHANGED_OPACITY,
  computeCombinedBounds,
  computeCompareDeltas,
  formatBboxDeltaTriple,
  formatBboxTriple,
  formatPercentDelta,
  formatSignedDelta,
  splitTrianglesByMask,
  toleranceConfigForBounds,
} from "../site/viewer/compare.js";

const __dirname = dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = join(__dirname, "..");

function makeBox(x0, y0, z0, x1, y1, z1) {
  const vertices = new Float32Array([
    x0, y0, z0,
    x1, y0, z0,
    x1, y1, z0,
    x0, y1, z0,
    x0, y0, z1,
    x1, y0, z1,
    x1, y1, z1,
    x0, y1, z1,
  ]);
  const triangles = new Uint32Array([
    0, 2, 1, 0, 3, 2,
    4, 5, 6, 4, 6, 7,
    0, 1, 5, 0, 5, 4,
    2, 3, 7, 2, 7, 6,
    1, 2, 6, 1, 6, 5,
    3, 0, 4, 3, 4, 7,
  ]);
  return { vertices, triangles };
}

test("splitTrianglesByMask partitions triangles into unchanged and changed buffers", () => {
  const tris = new Uint32Array([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]);
  const mask = new Uint8Array([0, 1, 0, 1]);
  const { unchanged, changed } = splitTrianglesByMask(tris, mask);
  assert.deepEqual(Array.from(unchanged), [0, 1, 2, 6, 7, 8]);
  assert.deepEqual(Array.from(changed), [3, 4, 5, 9, 10, 11]);
});

test("computeCombinedBounds merges Revision A and B bounding boxes", () => {
  const combined = computeCombinedBounds(
    { min: [0, 0, 0], max: [10, 20, 30] },
    { min: [-5, 5, 0], max: [15, 25, 40] },
  );
  assert.deepEqual(combined.min, [-5, 0, 0]);
  assert.deepEqual(combined.max, [15, 25, 40]);
  assert.deepEqual(combined.size, [20, 25, 40]);
  assert.deepEqual(combined.center, [5, 12.5, 20]);
  assert.ok(combined.radius > 25);
});

test("toleranceConfigForBounds scales cleanly with part size", () => {
  const small = toleranceConfigForBounds(
    { min: [0, 0, 0], max: [10, 10, 10] },
    { min: [0, 0, 0], max: [10, 10, 10] },
  );
  assert.ok(small.initial > 0 && small.initial <= small.max);
  assert.equal(small.min, 0);

  const large = toleranceConfigForBounds(
    { min: [0, 0, 0], max: [1000, 500, 500] },
    { min: [0, 0, 0], max: [1000, 500, 500] },
  );
  assert.ok(large.max > small.max);
});

test("computeCompareDeltas computes bbox, area, volume, and triangle deltas", () => {
  const stats = {
    bbox_a_size: [10, 10, 10],
    bbox_b_size: [12, 10, 15],
    bbox_size_delta: [2, 0, 5],
    surface_area_a: 600,
    surface_area_b: 900,
    total_a_count: 12,
    total_b_count: 24,
    unchanged_a_count: 10,
    removed_count: 2,
    unchanged_b_count: 10,
    added_count: 14,
    max_deviation: 5.0,
    mean_deviation: 1.25,
  };
  const valid = computeCompareDeltas(
    stats,
    { surface_area: 600, volume: 1000, volume_valid: true },
    { surface_area: 900, volume: 1800, volume_valid: true },
  );
  assert.equal(valid.surfaceArea.delta, 300);
  assert.equal(valid.surfaceArea.pct, 50);
  assert.equal(valid.volume.valid, true);
  assert.equal(valid.volume.delta, 800);
  assert.equal(valid.volume.pct, 80);
  assert.equal(valid.triangles.delta, 12);
  assert.equal(valid.maxDeviation, 5.0);

  // If either mesh has invalid volume (e.g. open shell), volume delta must stay invalid.
  const invalid = computeCompareDeltas(
    stats,
    { surface_area: 600, volume: 1000, volume_valid: true },
    { surface_area: 900, volume: null, volume_valid: false, volume_invalid_reason: "open-shell" },
  );
  assert.equal(invalid.volume.valid, false);
  assert.equal(invalid.volume.delta, null);
  assert.equal(invalid.volume.reason, "open-shell");
});

test("compare formatting helpers and palette constants match Glovius conventions", () => {
  assert.equal(COMPARE_COLORS.unchanged, 0x9aa4b2);
  assert.equal(COMPARE_COLORS.removed, 0xe85d9a);
  assert.equal(COMPARE_COLORS.added, 0x3b82f6);
  assert.equal(DEFAULT_UNCHANGED_OPACITY, 0.32);

  assert.equal(formatSignedDelta(2.5, "mm", 1), "+2.5 mm");
  assert.equal(formatSignedDelta(-1.25, "mm", 2), "−1.25 mm");
  assert.equal(formatPercentDelta(25), "(+25.0%)");
  assert.equal(formatBboxTriple([10, 20, 30]), "10.0 × 20.0 × 30.0");
  assert.equal(formatBboxDeltaTriple([2, -1, 0]), "+2.00 × −1.00 × ±0.00");
});

test("WASM compare_meshes end-to-end classifies identical, shifted, added, and removed geometry", async () => {
  const pkgDir = join(REPO_ROOT, "port", "pkg");
  const mod = await import(pathToFileURL(join(pkgDir, "port.js")).href);
  mod.initSync({ module: readFileSync(join(pkgDir, "port_bg.wasm")) });

  const boxA = makeBox(0, 0, 0, 20, 20, 10);
  const same = mod.compare_meshes(
    boxA.vertices,
    boxA.triangles,
    boxA.vertices,
    boxA.triangles,
    0.05,
  );
  assert.equal(same.stats.unchanged_a_count, 12);
  assert.equal(same.stats.removed_count, 0);
  assert.equal(same.stats.added_count, 0);
  assert.equal(same.maskA.length, 12);
  assert.equal(same.maskB.length, 12);

  // Shifted box: within tolerance vs beyond tolerance.
  const shifted = makeBox(0.4, 0, 0, 20.4, 20, 10);
  const tight = mod.compare_meshes(
    boxA.vertices,
    boxA.triangles,
    shifted.vertices,
    shifted.triangles,
    0.1,
  );
  assert.ok(tight.stats.removed_count > 0);
  assert.ok(tight.stats.added_count > 0);
  assert.ok(Math.abs(tight.stats.max_deviation - 0.4) < 1e-4);

  const loose = mod.compare_meshes(
    boxA.vertices,
    boxA.triangles,
    shifted.vertices,
    shifted.triangles,
    0.5,
  );
  assert.equal(loose.stats.removed_count, 0);
  assert.equal(loose.stats.added_count, 0);

  // Added boss in B.
  const boss = makeBox(5, 5, 14, 15, 15, 22);
  const vertsB = new Float32Array(boxA.vertices.length + boss.vertices.length);
  vertsB.set(boxA.vertices, 0);
  vertsB.set(boss.vertices, boxA.vertices.length);
  const trisB = new Uint32Array(boxA.triangles.length + boss.triangles.length);
  trisB.set(boxA.triangles, 0);
  for (let i = 0; i < boss.triangles.length; i++) {
    trisB[boxA.triangles.length + i] = boss.triangles[i] + 8;
  }

  const addedRes = mod.compare_meshes(boxA.vertices, boxA.triangles, vertsB, trisB, 0.05);
  assert.equal(addedRes.stats.unchanged_a_count, 12);
  assert.equal(addedRes.stats.removed_count, 0);
  assert.equal(addedRes.stats.unchanged_b_count, 12);
  assert.equal(addedRes.stats.added_count, 12);
  const splitB = splitTrianglesByMask(trisB, addedRes.maskB);
  assert.equal(splitB.unchanged.length, 36);
  assert.equal(splitB.changed.length, 36);
});
