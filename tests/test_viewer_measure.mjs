/* Unit tests for site/viewer/measure.js — unit conversion, face-angle
   dihedral math, parallel-face clearance and tolerance rejection, world
   normal transformation, and readout formatting.
   Run via: node --test tests/test_viewer_measure.mjs */

import test from "node:test";
import assert from "node:assert/strict";
import * as THREE from "../site/viewer/three.module.min.js";
import {
  CENTER_RETICLE_NDC,
  EXPLODED_VIEW_WARNING,
  PARALLEL_TOLERANCE_DEG,
  UNITS,
  clientToNdc,
  computeDistance,
  computeFaceAngle,
  computeParallelClearance,
  convertLength,
  formatLength,
  formatMeasurementRow,
  formatNumber,
  formatSizeReadout,
  measurePrompt,
  normalizeDecimals,
  raycastObjectAtNdc,
  unitAssumptionNote,
  worldFaceNormal,
} from "../site/viewer/measure.js";
import { UNIT_CONFIG } from "../site/viewer/mass_properties.js";

const EPS = 1e-6;

test("unit conversions from assumed millimetres", () => {
  for (const unit of ["mm", "cm", "in"]) {
    assert.equal(UNITS[unit].id, UNIT_CONFIG[unit].id);
    assert.equal(UNITS[unit].label, UNIT_CONFIG[unit].label);
    assert.equal(UNITS[unit].factorFromMm, UNIT_CONFIG[unit].lengthFactor);
  }
  assert.ok(Math.abs(convertLength(25.4, "mm") - 25.4) < EPS);
  assert.ok(Math.abs(convertLength(25.4, "cm") - 2.54) < EPS);
  assert.ok(Math.abs(convertLength(25.4, "in") - 1.0) < EPS);
  assert.ok(Math.abs(convertLength(100, "unknown") - 100) < EPS);
  assert.equal(formatLength(25.4, "mm"), "25.4 mm");
  assert.equal(formatLength(25.4, "cm"), "2.54 cm");
  assert.equal(formatLength(25.4, "in"), "1 in");
});

test("size-readout formatting updates with unit and labels assumption", () => {
  const bbox = { min: [0, 0, 0], max: [50.8, 25.4, 12.7] };
  assert.equal(
    formatSizeReadout(bbox, "mm"),
    "size 50.8 × 25.4 × 12.7 mm (assumed file units: mm)",
  );
  assert.equal(
    formatSizeReadout(bbox, "cm"),
    "size 5.08 × 2.54 × 1.27 cm (converted from assumed mm)",
  );
  assert.equal(
    formatSizeReadout(bbox, "in"),
    "size 2 × 1 × 0.5 in (converted from assumed mm)",
  );
  assert.equal(formatSizeReadout(null, "mm"), "");
  assert.equal(unitAssumptionNote("mm"), "Assumed file units: mm");
  assert.equal(unitAssumptionNote("in"), "Converted from assumed file units: mm");
});

test("computeDistance returns Euclidean distance and axis deltas", () => {
  const p1 = new THREE.Vector3(10, 20, 30);
  const p2 = new THREE.Vector3(13, 24, 30);
  const res = computeDistance(p1, p2);
  assert.ok(Math.abs(res.distance - 5) < EPS);
  assert.ok(Math.abs(res.dx - 3) < EPS);
  assert.ok(Math.abs(res.dy - 4) < EPS);
  assert.ok(Math.abs(res.dz - 0) < EPS);
});

test("computeFaceAngle computes dihedral angle in degrees", () => {
  const x = new THREE.Vector3(1, 0, 0);
  const y = new THREE.Vector3(0, 1, 0);
  const negX = new THREE.Vector3(-1, 0, 0);
  const diag = new THREE.Vector3(1, 1, 0); // non-unit input

  assert.ok(Math.abs(computeFaceAngle(x, x) - 0) < EPS);
  assert.ok(Math.abs(computeFaceAngle(x, y) - 90) < EPS);
  assert.ok(Math.abs(computeFaceAngle(x, negX) - 180) < EPS);
  assert.ok(Math.abs(computeFaceAngle(x, diag) - 45) < EPS);
});

test("computeParallelClearance measures opposing and same-normal parallel faces", () => {
  // Opposing faces of an 8 mm thick plate, offset laterally in X and Y.
  const p1 = new THREE.Vector3(0, 0, 0);
  const n1 = new THREE.Vector3(0, 0, 1);
  const p2 = new THREE.Vector3(15, -7, 8);
  const n2 = new THREE.Vector3(0, 0, -1);

  const res = computeParallelClearance(p1, n1, p2, n2);
  assert.equal(res.parallel, true);
  assert.ok(Math.abs(res.distance - 8) < EPS);
  assert.ok(res.deviationDeg < EPS);
  assert.ok(Math.abs(res.projectedPoint.x - 0) < EPS);
  assert.ok(Math.abs(res.projectedPoint.y - 0) < EPS);
  assert.ok(Math.abs(res.projectedPoint.z - 8) < EPS);

  // Same-direction normals (stepped parallel planes 12.5 mm apart).
  const res2 = computeParallelClearance(
    new THREE.Vector3(2, 3, 4),
    new THREE.Vector3(1, 0, 0),
    new THREE.Vector3(14.5, 99, -20),
    new THREE.Vector3(1, 0, 0),
  );
  assert.equal(res2.parallel, true);
  assert.ok(Math.abs(res2.distance - 12.5) < EPS);
});

test("computeParallelClearance rejects non-parallel faces outside tolerance", () => {
  const p1 = new THREE.Vector3(0, 0, 0);
  const p2 = new THREE.Vector3(10, 10, 0);
  const n1 = new THREE.Vector3(0, 0, 1);
  const n2 = new THREE.Vector3(0, 1, 0);

  const perp = computeParallelClearance(p1, n1, p2, n2);
  assert.equal(perp.parallel, false);
  assert.ok(Math.abs(perp.deviationDeg - 90) < EPS);
  assert.equal(perp.toleranceDeg, PARALLEL_TOLERANCE_DEG);

  // 1 degree wobble is within the 2 degree default tolerance.
  const rad1 = (1 * Math.PI) / 180;
  const near = computeParallelClearance(
    p1,
    new THREE.Vector3(0, 0, 1),
    new THREE.Vector3(0, 0, 10),
    new THREE.Vector3(Math.sin(rad1), 0, -Math.cos(rad1)),
  );
  assert.equal(near.parallel, true);
  assert.ok(near.deviationDeg <= PARALLEL_TOLERANCE_DEG);
  assert.ok(Math.abs(near.distance - 10) < 0.05);
});

test("worldFaceNormal transforms local face normal into world space", () => {
  const mesh = new THREE.Mesh();
  // Rotate -90 deg around X (same basis transform as assembly mode).
  mesh.rotation.x = -Math.PI / 2;
  mesh.updateMatrixWorld(true);

  const hit = {
    object: mesh,
    face: { normal: new THREE.Vector3(0, 0, 1) },
  };
  const wn = worldFaceNormal(hit);
  assert.ok(wn);
  assert.ok(Math.abs(wn.x - 0) < EPS);
  assert.ok(Math.abs(wn.y - 1) < EPS);
  assert.ok(Math.abs(wn.z - 0) < EPS);
  assert.equal(worldFaceNormal({ object: mesh }), null);
});

test("formatMeasurementRow formats all modes across units and preserves exploded warning", () => {
  const distEntry = {
    type: "distance",
    distanceMm: 25.4,
    dxMm: 25.4,
    dyMm: 0,
    dzMm: 0,
    exploded: false,
  };
  assert.equal(
    formatMeasurementRow(distEntry, "mm"),
    "Distance · 25.4 mm (dx 25.4 × dy 0 × dz 0)",
  );
  assert.equal(
    formatMeasurementRow(distEntry, "in"),
    "Distance · 1 in (dx 1 × dy 0 × dz 0)",
  );

  const explodedDist = { ...distEntry, exploded: true };
  assert.ok(formatMeasurementRow(explodedDist, "mm").endsWith(EXPLODED_VIEW_WARNING));

  const angleEntry = { type: "angle", angleDeg: 90 };
  assert.equal(formatMeasurementRow(angleEntry, "in"), "Face angle · 90.0° (2 faces)");

  const parallelEntry = { type: "parallel", distanceMm: 25.4, exploded: false };
  assert.equal(formatMeasurementRow(parallelEntry, "cm"), "Parallel faces · 2.54 cm (clearance)");
  assert.equal(formatMeasurementRow(parallelEntry, "in"), "Parallel faces · 1 in (clearance)");

  assert.match(measurePrompt("distance", 0), /first point/);
  assert.match(measurePrompt("angle", 1), /second face/);
  assert.match(measurePrompt("parallel", 1), /parallel face/);
});

test("measurePrompt mentions keyboard activation and Escape cancel across all modes", () => {
  for (const mode of ["distance", "angle", "parallel"]) {
    const step0 = measurePrompt(mode, 0);
    const step1 = measurePrompt(mode, 1);
    assert.match(step0, /Enter or Space/);
    assert.match(step1, /Enter or Space/);
    assert.match(step1, /Esc to cancel/);
  }
});

test("clientToNdc maps viewport coordinates and rejects degenerate rects", () => {
  assert.deepEqual(CENTER_RETICLE_NDC, { x: 0, y: 0 });
  const rect = { left: 100, top: 50, width: 400, height: 200 };
  const center = clientToNdc(300, 150, rect);
  assert.ok(center);
  assert.ok(Math.abs(center.x - 0) < EPS);
  assert.ok(Math.abs(center.y - 0) < EPS);

  const topLeft = clientToNdc(100, 50, rect);
  assert.ok(Math.abs(topLeft.x - -1) < EPS);
  assert.ok(Math.abs(topLeft.y - 1) < EPS);

  const bottomRight = clientToNdc(500, 250, rect);
  assert.ok(Math.abs(bottomRight.x - 1) < EPS);
  assert.ok(Math.abs(bottomRight.y - -1) < EPS);

  assert.equal(clientToNdc(10, 10, { left: 0, top: 0, width: 0, height: 200 }), null);
  assert.equal(clientToNdc(10, 10, { left: 0, top: 0, width: 200, height: 0 }), null);
  assert.equal(clientToNdc(10, 10, null), null);
});

test("raycastObjectAtNdc hits center-reticle target under perspective and orthographic cameras", () => {
  const box = new THREE.Mesh(
    new THREE.BoxGeometry(2, 2, 2),
    new THREE.MeshBasicMaterial(),
  );
  box.updateMatrixWorld(true);
  const raycaster = new THREE.Raycaster();

  const persp = new THREE.PerspectiveCamera(45, 1, 0.1, 100);
  persp.position.set(0, 0, 10);
  persp.lookAt(0, 0, 0);
  persp.updateMatrixWorld(true);

  const perspHits = raycastObjectAtNdc(
    raycaster,
    CENTER_RETICLE_NDC.x,
    CENTER_RETICLE_NDC.y,
    persp,
    box,
  );
  assert.ok(perspHits.length > 0);
  assert.ok(Math.abs(perspHits[0].point.x) < EPS);
  assert.ok(Math.abs(perspHits[0].point.y) < EPS);
  assert.ok(Math.abs(perspHits[0].point.z - 1) < EPS);

  const ortho = new THREE.OrthographicCamera(-5, 5, 5, -5, 0.1, 100);
  ortho.position.set(0, 0, 10);
  ortho.lookAt(0, 0, 0);
  ortho.updateMatrixWorld(true);

  const orthoHits = raycastObjectAtNdc(
    raycaster,
    CENTER_RETICLE_NDC.x,
    CENTER_RETICLE_NDC.y,
    ortho,
    box,
  );
  assert.ok(orthoHits.length > 0);
  assert.ok(Math.abs(orthoHits[0].point.x) < EPS);
  assert.ok(Math.abs(orthoHits[0].point.y) < EPS);
  assert.ok(Math.abs(orthoHits[0].point.z - 1) < EPS);

  // Off-target NDC misses the box.
  const miss = raycastObjectAtNdc(raycaster, 0.95, 0.95, ortho, box);
  assert.equal(miss.length, 0);
  assert.deepEqual(raycastObjectAtNdc(raycaster, 0, 0, ortho, null), []);
});

test("measure.js derives m unit from UNIT_CONFIG and formats fixed decimal precision", () => {
  assert.equal(UNITS.m.id, UNIT_CONFIG.m.id);
  assert.equal(UNITS.m.factorFromMm, UNIT_CONFIG.m.lengthFactor);
  assert.equal(convertLength(250, "m"), 0.25);
  assert.equal(normalizeDecimals(3), 3);

  assert.equal(formatNumber(12.3456, 5, 3), "12.346");
  assert.equal(formatLength(250, "m", 3), "0.250 m");
  assert.equal(
    formatSizeReadout({ min: [0, 0, 0], max: [100, 200, 300] }, "m", 3),
    "size 0.100 × 0.200 × 0.300 m (converted from assumed mm)",
  );
  assert.equal(
    formatMeasurementRow(
      { type: "distance", distanceMm: 250, dxMm: 100, dyMm: 200, dzMm: 50 },
      "m",
      3,
    ),
    "Distance · 0.250 m (dx 0.100 × dy 0.200 × dz 0.050)",
  );
});
