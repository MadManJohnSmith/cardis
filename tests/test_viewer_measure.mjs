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
  computeDistance,
  computeFaceAngle,
  computeParallelClearance,
  convertLength,
  formatLength,
  formatMeasurementBadge,
  formatMeasurementRow,
  formatMeasurementsCsv,
  formatMeasurementsText,
  formatSizeReadout,
  measurePrompt,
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

test("formatMeasurementBadge returns compact unit-aware labels for all modes", () => {
  const dist = { type: "distance", distanceMm: 25.4 };
  const angle = { type: "angle", angleDeg: 45.26 };
  const parallel = { type: "parallel", distanceMm: 50.8 };

  assert.equal(formatMeasurementBadge(dist, "mm"), "25.4 mm");
  assert.equal(formatMeasurementBadge(dist, "cm"), "2.54 cm");
  assert.equal(formatMeasurementBadge(dist, "in"), "1 in");

  assert.equal(formatMeasurementBadge(angle, "mm"), "45.3°");
  assert.equal(formatMeasurementBadge(angle, "in"), "45.3°");

  assert.equal(formatMeasurementBadge(parallel, "mm"), "50.8 mm");
  assert.equal(formatMeasurementBadge(parallel, "cm"), "5.08 cm");
  assert.equal(formatMeasurementBadge(parallel, "in"), "2 in");

  assert.equal(formatMeasurementBadge(null, "mm"), "");
  assert.equal(formatMeasurementBadge({ type: "unknown" }, "mm"), "");
});

test("formatMeasurementsText formats multi-entry summaries across units and empty lists", () => {
  assert.equal(formatMeasurementsText([], "mm"), "");
  assert.equal(formatMeasurementsText(null, "mm"), "");

  const entries = [
    { type: "distance", distanceMm: 25.4, dxMm: 25.4, dyMm: 0, dzMm: 0, exploded: false },
    { type: "angle", angleDeg: 90, exploded: false },
    { type: "parallel", distanceMm: 50.8, exploded: true },
  ];

  const mmText = formatMeasurementsText(entries, "mm");
  assert.equal(
    mmText,
    [
      "1. Distance · 25.4 mm (dx 25.4 × dy 0 × dz 0)",
      "2. Face angle · 90.0° (2 faces)",
      `3. Parallel faces · 50.8 mm (clearance)${EXPLODED_VIEW_WARNING}`,
    ].join("\n"),
  );

  const inText = formatMeasurementsText(entries, "in");
  assert.equal(
    inText,
    [
      "1. Distance · 1 in (dx 1 × dy 0 × dz 0)",
      "2. Face angle · 90.0° (2 faces)",
      `3. Parallel faces · 2 in (clearance)${EXPLODED_VIEW_WARNING}`,
    ].join("\n"),
  );

  const cmText = formatMeasurementsText(entries, "cm");
  assert.ok(cmText.includes("1. Distance · 2.54 cm (dx 2.54 × dy 0 × dz 0)"));
  assert.ok(cmText.includes("3. Parallel faces · 5.08 cm (clearance)"));
});

test("formatMeasurementsCsv produces CSV table across modes, units, exploded flags, and empty lists", () => {
  const header = "index,type,value,unit,dx,dy,dz,exploded";
  assert.equal(formatMeasurementsCsv([], "mm"), header);
  assert.equal(formatMeasurementsCsv(null, "in"), header);

  const entries = [
    { type: "distance", distanceMm: 1250, dxMm: 1000, dyMm: 750, dzMm: 0, exploded: false },
    { type: "angle", angleDeg: 60.0, exploded: false },
    { type: "parallel", distanceMm: 25.4, exploded: true },
  ];

  const mmCsv = formatMeasurementsCsv(entries, "mm");
  assert.equal(
    mmCsv,
    [
      header,
      "1,distance,1250,mm,1000,750,0,false",
      "2,angle,60.0,deg,,,,false",
      "3,parallel,25.4,mm,,,,true",
    ].join("\n"),
  );

  const cmCsv = formatMeasurementsCsv(entries, "cm");
  assert.equal(
    cmCsv,
    [
      header,
      "1,distance,125,cm,100,75,0,false",
      "2,angle,60.0,deg,,,,false",
      "3,parallel,2.54,cm,,,,true",
    ].join("\n"),
  );

  const inCsv = formatMeasurementsCsv(entries, "in");
  const inRows = inCsv.split("\n");
  assert.equal(inRows.length, 4);
  assert.equal(inRows[0], header);
  assert.equal(inRows[1].split(",").length, 8);
  assert.equal(inRows[1].split(",")[3], "in");
  assert.equal(inRows[2], "2,angle,60.0,deg,,,,false");
  assert.equal(inRows[3], "3,parallel,1,in,,,,true");
});
