/* Unit tests for site/viewer/measure.js — unit conversion, face-angle
   dihedral math, parallel-face clearance and tolerance rejection, world
   normal transformation, and readout formatting.
   Run via: node --test tests/test_viewer_measure.mjs */

import test from "node:test";
import assert from "node:assert/strict";
import * as THREE from "../site/viewer/three.module.min.js";
import {
  CENTER_RETICLE_NDC,
  CIRCLE_MIN_ANGLE_DEG,
  CIRCLE_MIN_SEPARATION_MM,
  EXPLODED_VIEW_WARNING,
  MEASURE_MODES,
  PARALLEL_TOLERANCE_DEG,
  UNITS,
  clientToNdc,
  computeCircleFrom3Points,
  RETICLE_NDC_LIMIT,
  RETICLE_STEP_COARSE,
  RETICLE_STEP_FINE,
  computeDistance,
  computeFaceAngle,
  computeParallelClearance,
  convertLength,
  formatLength,
  formatMeasurementBadge,
  formatMeasurementRow,
  formatMeasurementsCsv,
  formatMeasurementsText,
  formatRemoveMeasurementLabel,
  formatReticleStatus,
  formatSizeReadout,
  measurePrompt,
  resolveMeasurePick,
  raycastObjectAtNdc,
  nextMeasureFocusTarget,
  nudgeReticleNdc,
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

test("resolveMeasurePick preserves pendingPick on non-parallel second click and clears only on commit", () => {
  const firstPick = {
    point: new THREE.Vector3(0, 0, 0),
    normal: new THREE.Vector3(0, 0, 1),
  };

  // Second click hits a perpendicular face -> must NOT clear pendingPick
  const rejected = resolveMeasurePick(
    firstPick,
    new THREE.Vector3(10, 5, 0),
    new THREE.Vector3(0, 1, 0),
    "parallel",
    false,
  );
  assert.equal(rejected.committed, false);
  assert.equal(rejected.clearPending, false);
  assert.strictEqual(rejected.nextPendingPick, firstPick);
  assert.equal(rejected.entry, null);
  assert.match(rejected.error, /Faces are not parallel \(90\.0° apart; max 2\.0°\)/);

  // Subsequent click hits a valid opposing parallel face -> commits and clears pendingPick
  const accepted = resolveMeasurePick(
    rejected.nextPendingPick,
    new THREE.Vector3(12, -3, 25.4),
    new THREE.Vector3(0, 0, -1),
    "parallel",
    false,
  );
  assert.equal(accepted.committed, true);
  assert.equal(accepted.clearPending, true);
  assert.equal(accepted.nextPendingPick, null);
  assert.equal(accepted.error, null);
  assert.equal(accepted.entry.type, "parallel");
  assert.ok(Math.abs(accepted.entry.distanceMm - 25.4) < EPS);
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

  assert.equal(formatMeasurementBadge({ type: "radius", radiusMm: 25.4 }, "in"), "R 1 in");
  assert.equal(formatMeasurementBadge({ type: "hole_distance", distanceMm: 25.4 }, "cm"), "2.54 cm");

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

test("formatMeasurementsCsv includes radius and hole_distance rows", () => {
  const csv = formatMeasurementsCsv(
    [
      { type: "radius", radiusMm: 25.4, exploded: false },
      { type: "hole_distance", distanceMm: 25.4, dxMm: 25.4, dyMm: 0, dzMm: 0, exploded: false },
    ],
    "in",
  );
  assert.deepEqual(csv.split("\n").slice(1), [
    "1,radius,1,in,,,,false",
    "2,hole_distance,1,in,1,0,0,false",
  ]);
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

test("MEASURE_MODES exposes radius and hole_distance alongside existing modes", () => {
  assert.deepEqual(MEASURE_MODES, [
    "distance",
    "angle",
    "parallel",
    "radius",
    "hole_distance",
  ]);
});

test("computeCircleFrom3Points fits circles accurately in coordinate and arbitrary 3D planes", () => {
  // XY plane: center (10, -5, 3), radius 12.5 mm.
  const cXY = new THREE.Vector3(10, -5, 3);
  const rXY = 12.5;
  const p1 = new THREE.Vector3(cXY.x + rXY, cXY.y, cXY.z);
  const p2 = new THREE.Vector3(cXY.x, cXY.y + rXY, cXY.z);
  const p3 = new THREE.Vector3(cXY.x - rXY, cXY.y, cXY.z);
  const resXY = computeCircleFrom3Points(p1, p2, p3);
  assert.equal(resXY.valid, true);
  assert.ok(resXY.center.distanceTo(cXY) < EPS);
  assert.ok(Math.abs(resXY.radius - rXY) < EPS);
  assert.ok(Math.abs(resXY.diameter - rXY * 2) < EPS);
  assert.ok(Math.abs(Math.abs(resXY.normal.z) - 1) < EPS);
  assert.ok(Math.abs(resXY.arcSpanDeg - 180) < 1e-4);

  // Arbitrary tilted 3D plane: normal (1, 2, -2) normalized, center (4, -7, 11), radius 8 mm.
  const trueCenter = new THREE.Vector3(4, -7, 11);
  const trueNormal = new THREE.Vector3(1, 2, -2).normalize();
  const u = new THREE.Vector3(2, -1, 0).normalize();
  const v = new THREE.Vector3().crossVectors(trueNormal, u).normalize();
  const trueRadius = 8.0;
  const ptAt = (deg) => {
    const rad = (deg * Math.PI) / 180;
    return trueCenter
      .clone()
      .addScaledVector(u, Math.cos(rad) * trueRadius)
      .addScaledVector(v, Math.sin(rad) * trueRadius);
  };

  const res3D = computeCircleFrom3Points(ptAt(15), ptAt(95), ptAt(225));
  assert.equal(res3D.valid, true);
  assert.ok(res3D.center.distanceTo(trueCenter) < EPS);
  assert.ok(Math.abs(res3D.radius - trueRadius) < EPS);
  assert.ok(Math.abs(res3D.diameter - 16.0) < EPS);
  assert.ok(Math.abs(Math.abs(res3D.normal.dot(trueNormal)) - 1) < EPS);
  assert.ok(Math.abs(res3D.arcSpanDeg - 210) < 1e-4);
});

test("computeCircleFrom3Points rejects duplicate, collinear, and invalid triples", () => {
  const a = new THREE.Vector3(0, 0, 0);
  const b = new THREE.Vector3(10, 0, 0);
  const c = new THREE.Vector3(20, 0, 0);

  // Exact collinear points.
  const col = computeCircleFrom3Points(a, b, c);
  assert.equal(col.valid, false);
  assert.equal(col.reason, "collinear");
  assert.match(col.message, /collinear/i);

  // Nearly collinear points (angle ~ 0.1 deg, below default CIRCLE_MIN_ANGLE_DEG).
  const nearly = computeCircleFrom3Points(
    new THREE.Vector3(0, 0, 0),
    new THREE.Vector3(10, 0.01, 0),
    new THREE.Vector3(20, 0, 0),
  );
  assert.equal(nearly.valid, false);
  assert.equal(nearly.reason, "collinear");
  assert.ok(CIRCLE_MIN_ANGLE_DEG > 0);

  // Duplicate / coincident points.
  const dup = computeCircleFrom3Points(a, a.clone(), b);
  assert.equal(dup.valid, false);
  assert.equal(dup.reason, "duplicate");
  assert.ok(CIRCLE_MIN_SEPARATION_MM > 0);

  // Custom minArea threshold rejection.
  const smallTri = computeCircleFrom3Points(
    new THREE.Vector3(0, 0, 0),
    new THREE.Vector3(1, 0, 0),
    new THREE.Vector3(0, 1, 0),
    { minArea: 2.0 },
  );
  assert.equal(smallTri.valid, false);
  assert.equal(smallTri.reason, "collinear");

  // Invalid / non-finite input.
  const bad = computeCircleFrom3Points(null, b, c);
  assert.equal(bad.valid, false);
  assert.equal(bad.reason, "invalid");
});

test("formatMeasurementRow and measurePrompt handle radius and hole_distance across units", () => {
  const radiusEntry = {
    type: "radius",
    radiusMm: 12.7,
    diameterMm: 25.4,
    centerMm: { x: 25.4, y: 50.8, z: 0 },
    exploded: false,
  };
  assert.equal(
    formatMeasurementRow(radiusEntry, "mm"),
    "Radius / arc · R 12.7 mm · Ø 25.4 mm (center 25.4, 50.8, 0)",
  );
  assert.equal(
    formatMeasurementRow(radiusEntry, "cm"),
    "Radius / arc · R 1.27 cm · Ø 2.54 cm (center 2.54, 5.08, 0)",
  );
  assert.equal(
    formatMeasurementRow(radiusEntry, "in"),
    "Radius / arc · R 0.5 in · Ø 1 in (center 1, 2, 0)",
  );
  assert.ok(
    formatMeasurementRow({ ...radiusEntry, exploded: true }, "mm").endsWith(
      EXPLODED_VIEW_WARNING,
    ),
  );

  const holeEntry = {
    type: "hole_distance",
    distanceMm: 50.8,
    dxMm: 50.8,
    dyMm: 0,
    dzMm: 0,
    exploded: false,
  };
  assert.equal(
    formatMeasurementRow(holeEntry, "mm"),
    "Hole centers · 50.8 mm (dx 50.8 × dy 0 × dz 0)",
  );
  assert.equal(
    formatMeasurementRow(holeEntry, "cm"),
    "Hole centers · 5.08 cm (dx 5.08 × dy 0 × dz 0)",
  );
  assert.equal(
    formatMeasurementRow(holeEntry, "in"),
    "Hole centers · 2 in (dx 2 × dy 0 × dz 0)",
  );
  assert.ok(
    formatMeasurementRow({ ...holeEntry, exploded: true }, "in").endsWith(
      EXPLODED_VIEW_WARNING,
    ),
  );

  // Step prompts for 3-pick radius and 6-pick hole_distance.
  assert.match(measurePrompt("radius", 0), /point 1 of 3/);
  assert.match(measurePrompt("radius", 1), /point 2 of 3/);
  assert.match(measurePrompt("radius", 2), /point 3 of 3/);
  assert.match(measurePrompt("hole_distance", 0), /point 1 of 3.*first hole/);
  assert.match(measurePrompt("hole_distance", 1), /point 2 of 3.*first hole/);
  assert.match(measurePrompt("hole_distance", 2), /point 3 of 3.*first hole/);
  assert.match(measurePrompt("hole_distance", 3), /point 1 of 3.*second hole/);
  assert.match(measurePrompt("hole_distance", 4), /point 2 of 3.*second hole/);
  assert.match(measurePrompt("hole_distance", 5), /point 3 of 3.*second hole/);
});

test("measurePrompt describes both pointer and keyboard picking", () => {
  for (const mode of ["distance", "angle", "parallel"]) {
    assert.match(measurePrompt(mode, 0), /Enter or Space/);
    assert.match(measurePrompt(mode, 1), /Enter or Space/);
    assert.match(measurePrompt(mode, 1), /Esc to cancel/);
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
