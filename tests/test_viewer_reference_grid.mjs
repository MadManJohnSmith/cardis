/* Unit tests for site/viewer/reference_grid.js.
   Pure ES module tests over the pinned three.js — run via:
   node --test tests/test_viewer_reference_grid.mjs */

import test from "node:test";
import assert from "node:assert/strict";
import * as THREE from "../site/viewer/three.module.min.js";
import { firstVisibleHit } from "../site/viewer/assembly_scene.js";
import {
  DEFAULT_GRID_RADIUS,
  computeGridSpec,
  computeHexLuminance,
  createReferenceGridGroup,
  resolveGridColors,
} from "../site/viewer/reference_grid.js";

const EPS = 1e-5;

function collectWorldVertices(group) {
  group.updateMatrixWorld(true);
  const points = [];
  const v = new THREE.Vector3();
  group.traverse((child) => {
    const pos = child.geometry && child.geometry.getAttribute("position");
    if (!pos) return;
    for (let i = 0; i < pos.count; i++) {
      v.fromBufferAttribute(pos, i).applyMatrix4(child.matrixWorld);
      points.push(v.clone());
    }
  });
  return points;
}

test("computeGridSpec produces clean decimal steps and falls back to radius 10 on degenerate bounds", () => {
  const fallback = computeGridSpec();
  assert.equal(fallback.radius, DEFAULT_GRID_RADIUS);
  assert.equal(fallback.majorStep, 5);
  assert.equal(fallback.minorStep, 1);
  assert.ok(fallback.size >= fallback.radius * 5);

  for (const invalid of [null, undefined, 0, -5, NaN, Infinity]) {
    assert.deepEqual(computeGridSpec(invalid), fallback);
  }

  const small = computeGridSpec(0.004);
  assert.equal(small.majorStep, 0.002);
  assert.equal(small.minorStep, 0.0005);
  assert.ok(small.size > small.radius * 4);

  const medium = computeGridSpec(100);
  assert.equal(medium.majorStep, 50);
  assert.equal(medium.minorStep, 10);
  assert.equal(medium.majorDivisions % 2, 0);
  assert.equal(medium.minorDivisions, medium.majorDivisions * medium.subdivisions);

  const large = computeGridSpec(2500);
  assert.equal(large.majorStep, 1000);
  assert.equal(large.minorStep, 200);
});

test("createReferenceGridGroup aligns to XY plane in Part Mode (Z-up) and XZ plane in Assembly Mode (Y-up)", () => {
  const partGrid = createReferenceGridGroup(25, "part", "#111214");
  assert.equal(partGrid.userData.mode, "part");
  assert.equal(partGrid.userData.plane, "XY");
  assert.deepEqual(partGrid.userData.upAxis, [0, 0, 1]);

  const partPts = collectWorldVertices(partGrid);
  assert.ok(partPts.length > 0, "part grid should contain line vertices");
  let partMaxAbsX = 0;
  let partMaxAbsY = 0;
  for (const p of partPts) {
    assert.ok(Math.abs(p.z) < EPS, `part mode grid vertex must lie on XY plane (z=0), got z=${p.z}`);
    partMaxAbsX = Math.max(partMaxAbsX, Math.abs(p.x));
    partMaxAbsY = Math.max(partMaxAbsY, Math.abs(p.y));
  }
  assert.ok(partMaxAbsX > 25 && partMaxAbsY > 25, "part grid should span across X and Y");

  const asmGrid = createReferenceGridGroup(25, "assembly", "#111214");
  assert.equal(asmGrid.userData.mode, "assembly");
  assert.equal(asmGrid.userData.plane, "XZ");
  assert.deepEqual(asmGrid.userData.upAxis, [0, 1, 0]);

  const asmPts = collectWorldVertices(asmGrid);
  assert.ok(asmPts.length > 0, "assembly grid should contain line vertices");
  let asmMaxAbsX = 0;
  let asmMaxAbsZ = 0;
  for (const p of asmPts) {
    assert.ok(Math.abs(p.y) < EPS, `assembly mode grid vertex must lie on XZ plane (y=0), got y=${p.y}`);
    asmMaxAbsX = Math.max(asmMaxAbsX, Math.abs(p.x));
    asmMaxAbsZ = Math.max(asmMaxAbsZ, Math.abs(p.z));
  }
  assert.ok(asmMaxAbsX > 25 && asmMaxAbsZ > 25, "assembly grid should span across X and Z");
});

test("resolveGridColors adapts major and minor contrast across dark, light, white, and custom backgrounds", () => {
  const dark = resolveGridColors("#111214");
  const light = resolveGridColors("#f2efe8");
  const white = resolveGridColors("#ffffff");
  const customDark = resolveGridColors("#1e293b");
  const customLight = resolveGridColors("#dce6f2");

  assert.equal(dark.tone, "dark");
  assert.equal(customDark.tone, "dark");
  assert.equal(light.tone, "light");
  assert.equal(white.tone, "light");
  assert.equal(customLight.tone, "light");

  // Major and minor colors must remain distinct and contrast against their background.
  assert.notEqual(dark.majorColor, dark.minorColor);
  assert.notEqual(light.majorColor, light.minorColor);
  assert.ok(computeHexLuminance(dark.majorColor) > computeHexLuminance("#111214"));
  assert.ok(computeHexLuminance(dark.majorColor) > computeHexLuminance(dark.minorColor));
  assert.ok(computeHexLuminance(light.majorColor) < computeHexLuminance("#f2efe8"));
  assert.ok(computeHexLuminance(light.majorColor) < computeHexLuminance(light.minorColor));
  assert.ok(computeHexLuminance(white.minorColor) < computeHexLuminance("#ffffff"));
});

test("reference grid contains no meshes and is ignored by firstVisibleHit raycasting", () => {
  const grid = createReferenceGridGroup(10, "part", "#f2efe8");
  const gridChildren = [];
  grid.traverse((child) => {
    assert.notEqual(child.isMesh, true, "grid helper objects must not be meshes");
    if (child.isLineSegments) gridChildren.push(child);
  });
  assert.equal(gridChildren.length, 2, "expected minor and major THREE.GridHelper children");

  const mesh = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshBasicMaterial());
  const hit = firstVisibleHit([
    { object: gridChildren[0], point: new THREE.Vector3(0, 0, 0) },
    { object: gridChildren[1], point: new THREE.Vector3(0, 0, 0) },
    { object: mesh, point: new THREE.Vector3(0, 0, 1) },
  ]);
  assert.equal(hit.object, mesh);
});
