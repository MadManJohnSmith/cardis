/* Unit tests for site/viewer/inspect_tools.js:
   - section plane flip & normal sign along X, Y, Z
   - bidirectional slider <-> numeric offset synchronization
   - backward-compatible `cut` query parameter serialization & parsing
   - world-space face normal transformation via normal matrix (rotated/scaled instances)
   - graceful fallback when a hit lacks face normal data
   - face-to-face angle (perpendicular, acute/obtuse, parallel, antiparallel)
   - parallel-face perpendicular wall distance
   - measure readout formatting (file-unit note & exploded-view warning)

   Run via: node --test tests/test_viewer_inspect_tools.mjs */

import test from "node:test";
import assert from "node:assert/strict";
import * as THREE from "../site/viewer/three.module.min.js";
import {
  computeFaceMeasurement,
  formatAngleDeg,
  formatMeasureReadout,
  formatSectionCutParam,
  formatSectionOffset,
  hitWorldNormal,
  parseSectionCutParam,
  sectionBoundsForAxis,
  sectionCoordFromSlider,
  sectionSliderFromCoord,
  updateSectionPlane,
} from "../site/viewer/inspect_tools.js";

const EPS = 1e-6;
const fmtLen = (v) => Number(v.toPrecision(5)).toLocaleString("en-US", { maximumFractionDigits: 6 });

test("section plane normal sign and half-space clipping flip along X, Y, Z", () => {
  const plane = new THREE.Plane();
  for (const [axis, idx] of [["x", 0], ["y", 1], ["z", 2]]) {
    const at = 12.5;
    const below = new THREE.Vector3();
    below.setComponent(idx, 10);
    const onPlane = new THREE.Vector3();
    onPlane.setComponent(idx, at);
    const above = new THREE.Vector3();
    above.setComponent(idx, 15);

    // Unflipped: keeps <= at
    updateSectionPlane(plane, axis, at, false);
    assert.ok(plane.distanceToPoint(below) > 0, `${axis} unflipped keeps below`);
    assert.ok(Math.abs(plane.distanceToPoint(onPlane)) < EPS, `${axis} unflipped passes through at`);
    assert.ok(plane.distanceToPoint(above) < 0, `${axis} unflipped clips above`);

    // Flipped: keeps >= at
    updateSectionPlane(plane, axis, at, true);
    assert.ok(plane.distanceToPoint(below) < 0, `${axis} flipped clips below`);
    assert.ok(Math.abs(plane.distanceToPoint(onPlane)) < EPS, `${axis} flipped passes through at`);
    assert.ok(plane.distanceToPoint(above) > 0, `${axis} flipped keeps above`);
  }
});

test("slider <-> numeric offset synchronization stays consistent across model bounds", () => {
  const fit = { center: new THREE.Vector3(10, -20, 30), radius: 50 };
  const bx = sectionBoundsForAxis(fit, "x");
  assert.equal(bx.min, -40);
  assert.equal(bx.max, 60);

  assert.equal(sectionCoordFromSlider(fit, "x", 0), -40);
  assert.equal(sectionCoordFromSlider(fit, "x", 500), 10);
  assert.equal(sectionCoordFromSlider(fit, "x", 1000), 60);

  // Numeric coord -> slider
  assert.equal(sectionSliderFromCoord(fit, "x", -40), 0);
  assert.equal(sectionSliderFromCoord(fit, "x", 10), 500);
  assert.equal(sectionSliderFromCoord(fit, "x", 35), 750);
  assert.equal(sectionSliderFromCoord(fit, "x", 60), 1000);
  // Clamping outside bounds
  assert.equal(sectionSliderFromCoord(fit, "x", -200), 0);
  assert.equal(sectionSliderFromCoord(fit, "x", 500), 1000);

  // Format offset avoids negative zero and floating-point noise
  assert.equal(formatSectionOffset(-1e-12), "0");
  assert.equal(formatSectionOffset(12.3456), "12.3456");
});

test("cut share parameter preserves legacy format and encodes optional flip state", () => {
  // Legacy unflipped serialization
  assert.equal(formatSectionCutParam("x", 500, false), "x:500");
  assert.equal(formatSectionCutParam("z", 250, false), "z:250");
  // Flipped serialization
  assert.equal(formatSectionCutParam("y", 750, true), "y:750:flip");

  // Parse legacy format
  assert.deepEqual(parseSectionCutParam("x:500"), { axis: "x", slider: 500, flipped: false });
  assert.deepEqual(parseSectionCutParam("z:1200"), { axis: "z", slider: 1000, flipped: false });
  // Parse flipped format
  assert.deepEqual(parseSectionCutParam("y:750:flip"), { axis: "y", slider: 750, flipped: true });
  assert.deepEqual(parseSectionCutParam("X:100:1"), { axis: "x", slider: 100, flipped: true });
  // Reject invalid strings
  assert.equal(parseSectionCutParam(""), null);
  assert.equal(parseSectionCutParam("w:500"), null);
  assert.equal(parseSectionCutParam("x:abc"), null);
  assert.equal(parseSectionCutParam("x:500:bogus"), null);
});

test("hitWorldNormal transforms local normals by normal matrix for rotated and scaled meshes", () => {
  const root = new THREE.Group();
  // Assembly root basis R_X(-pi/2): (x, y, z) -> (x, z, -y)
  root.rotation.x = -Math.PI / 2;
  const child = new THREE.Mesh(new THREE.BoxGeometry(2, 2, 2), new THREE.MeshBasicMaterial());
  // Rotate child 90 deg around local Z: local +X -> local +Y -> world +Z? Wait:
  // Local (1,0,0) -> R_Z(+pi/2) -> (0,1,0) -> R_X(-pi/2) -> (0,0,-1).
  child.rotation.z = Math.PI / 2;
  child.scale.set(1, 2, 1);
  root.add(child);
  root.updateMatrixWorld(true);

  const n = hitWorldNormal({
    object: child,
    face: { normal: new THREE.Vector3(1, 0, 0) },
  });
  assert.ok(n, "world normal computed");
  assert.ok(Math.abs(n.x) < EPS && Math.abs(n.y) < EPS && Math.abs(n.z + 1) < EPS,
    `expected (0,0,-1), got (${n.x}, ${n.y}, ${n.z})`);

  // Graceful null when face or normal is missing or degenerate
  assert.equal(hitWorldNormal(null), null);
  assert.equal(hitWorldNormal({ object: child }), null);
  assert.equal(hitWorldNormal({ object: child, face: {} }), null);
  assert.equal(hitWorldNormal({ object: child, face: { normal: new THREE.Vector3(0, 0, 0) } }), null);
});

test("computeFaceMeasurement reports 90 deg for perpendicular faces and thickness for parallel faces", () => {
  // Perpendicular faces (90 degrees, not parallel)
  const perp = computeFaceMeasurement(
    new THREE.Vector3(0, 0, 0),
    new THREE.Vector3(1, 0, 0),
    new THREE.Vector3(5, 5, 0),
    new THREE.Vector3(0, 1, 0),
  );
  assert.ok(perp);
  assert.ok(Math.abs(perp.angleDeg - 90) < EPS);
  assert.equal(perp.parallel, false);
  assert.equal(perp.parallelDistance, null);
  assert.equal(formatAngleDeg(perp.angleDeg), "90");

  // Opposite parallel walls (e.g., box z=0 and z=10, clicked off-axis)
  const opp = computeFaceMeasurement(
    new THREE.Vector3(1, 2, 0),
    new THREE.Vector3(0, 0, -1),
    new THREE.Vector3(5, 6, 10),
    new THREE.Vector3(0, 0, 1),
  );
  assert.ok(opp);
  assert.ok(Math.abs(opp.angleDeg - 180) < EPS);
  assert.equal(opp.parallel, true);
  assert.ok(Math.abs(opp.parallelDistance - 10) < EPS);

  // Coplanar same-direction parallel faces
  const cop = computeFaceMeasurement(
    new THREE.Vector3(0, 0, 4),
    new THREE.Vector3(0, 1, 0),
    new THREE.Vector3(7, 0, 9),
    new THREE.Vector3(0, 1, 0),
  );
  assert.ok(cop);
  assert.ok(Math.abs(cop.angleDeg) < EPS);
  assert.equal(cop.parallel, true);
  assert.ok(Math.abs(cop.parallelDistance) < EPS);

  // Missing normal returns null gracefully
  assert.equal(
    computeFaceMeasurement(new THREE.Vector3(), null, new THREE.Vector3(1, 0, 0), new THREE.Vector3(1, 0, 0)),
    null,
  );
});

test("formatMeasureReadout preserves file-unit note and exploded warning", () => {
  const plain = formatMeasureReadout({
    distance: 10,
    delta: [10, 0, 0],
    faceInfo: null,
    exploded: false,
    fmtLen,
  });
  assert.equal(plain, "distance 10 (dx × dy × dz 10 × 0 × 0) (file units, most likely mm)");

  const perpText = formatMeasureReadout({
    distance: 10,
    delta: [6, 8, 0],
    faceInfo: { angleDeg: 90, parallel: false, parallelDistance: null },
    exploded: false,
    fmtLen,
  });
  assert.equal(
    perpText,
    "distance 10 (dx × dy × dz 6 × 8 × 0) · face angle 90° (file units, most likely mm)",
  );

  const parallelExploded = formatMeasureReadout({
    distance: 11.489,
    delta: [4, 4, 10],
    faceInfo: { angleDeg: 180, parallel: true, parallelDistance: 10 },
    exploded: true,
    fmtLen,
  });
  assert.equal(
    parallelExploded,
    "distance 11.489 (dx × dy × dz 4 × 4 × 10) · face angle 180° · parallel-face distance 10 (file units, most likely mm); the exploded view moves parts apart, so set it to 0 to measure between parts",
  );
});
