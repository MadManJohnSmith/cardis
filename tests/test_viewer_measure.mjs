/* Unit tests for site/viewer/measure.js — unit conversion, face-angle
   dihedral math, parallel-face clearance and tolerance rejection, world
   normal transformation, and readout formatting.
   Run via: node --test tests/test_viewer_measure.mjs */

import test from "node:test";
import assert from "node:assert/strict";
import * as THREE from "../site/viewer/three.module.min.js";
import {
  EXPLODED_VIEW_WARNING,
  PARALLEL_TOLERANCE_DEG,
  RETICLE_NDC_LIMIT,
  RETICLE_STEP_COARSE,
  RETICLE_STEP_FINE,
  computeDistance,
  computeFaceAngle,
  computeParallelClearance,
  convertLength,
  formatLength,
  formatMeasurementRow,
  formatRemoveMeasurementLabel,
  formatReticleStatus,
  formatSizeReadout,
  measurePrompt,
  nextMeasureFocusTarget,
  nudgeReticleNdc,
  unitAssumptionNote,
  worldFaceNormal,
} from "../site/viewer/measure.js";

const EPS = 1e-6;

test("unit conversions from assumed millimetres", () => {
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

test("measurePrompt describes both pointer and keyboard picking", () => {
  for (const mode of ["distance", "angle", "parallel"]) {
    assert.match(measurePrompt(mode, 0), /Enter\/Space/);
    assert.match(measurePrompt(mode, 1), /Enter\/Space/);
    assert.match(measurePrompt(mode, 1), /Esc cancels/);
  }
});

test("nudgeReticleNdc steps coarse and fine and clamps within viewport limits", () => {
  const right = nudgeReticleNdc({ x: 0, y: 0 }, "ArrowRight", false);
  assert.ok(Math.abs(right.x - RETICLE_STEP_COARSE) < EPS);
  assert.equal(right.y, 0);

  const fineUp = nudgeReticleNdc({ x: 0, y: 0 }, "ArrowUp", true);
  assert.equal(fineUp.x, 0);
  assert.ok(Math.abs(fineUp.y - RETICLE_STEP_FINE) < EPS);

  const leftClamp = nudgeReticleNdc({ x: -RETICLE_NDC_LIMIT, y: 0 }, "ArrowLeft", false);
  assert.equal(leftClamp.x, -RETICLE_NDC_LIMIT);

  const downClamp = nudgeReticleNdc({ x: 0, y: -RETICLE_NDC_LIMIT }, "ArrowDown", false);
  assert.equal(downClamp.y, -RETICLE_NDC_LIMIT);

  assert.equal(nudgeReticleNdc({ x: 0, y: 0 }, "Enter", false), null);
});

test("formatReticleStatus announces hit coordinates, part names, units, and misses", () => {
  assert.equal(formatReticleStatus(null, "mm"), "Reticle off model");
  assert.equal(
    formatReticleStatus({ point: { x: 25.4, y: 0, z: -12.7 } }, "mm"),
    "Reticle on model (25.4, 0, -12.7 mm)",
  );
  assert.equal(
    formatReticleStatus({ point: { x: 25.4, y: 50.8, z: 0 }, partName: "Hull.1" }, "in"),
    "Reticle on Hull.1 (1, 2, 0 in)",
  );
});

test("formatRemoveMeasurementLabel and nextMeasureFocusTarget support accessible flattened rows", () => {
  assert.equal(
    formatRemoveMeasurementLabel(1, "Distance · 40 mm (dx 40 × dy 0 × dz 0)"),
    "Remove measurement 1: Distance · 40 mm (dx 40 × dy 0 × dz 0)",
  );

  // Removing middle item moves focus to the next item (now at the same index).
  assert.deepEqual(
    nextMeasureFocusTarget([{ id: 1 }, { id: 3 }], 1),
    { type: "select", id: 3 },
  );
  // Removing last item moves focus to the previous item.
  assert.deepEqual(
    nextMeasureFocusTarget([{ id: 1 }, { id: 2 }], 2),
    { type: "select", id: 2 },
  );
  // Removing the final remaining item moves focus back to #measure-toggle.
  assert.deepEqual(
    nextMeasureFocusTarget([], 0),
    { type: "toggle" },
  );
});
