/* Test suite for the W22 CAD-view module (site/viewer/cadviews.js):
   the CATIA-space preset mapping per display mode, the pose-based
   orbit controller (preset transitions, cancellation, frame()
   refitting), and the client-side mesh components behind the Bodies
   section. Pure ES module over the pinned three.js — zero npm
   dependencies. Run via: node tests/test_viewer_cadviews.mjs
   (wired into the gate's `node --test tests/*.mjs`). */

import assert from "node:assert/strict";
import * as THREE from "../site/viewer/three.module.min.js";
import {
  CATIA_VIEW_PRESETS,
  VIEW_NAMES,
  catiaToWorld,
  computeComponents,
  createCadOrbit,
  easeInOut,
  modeUpAxis,
  orthoFrustumForRadius,
  poseFromDirUp,
  reorderByComponents,
  resolvePreset,
  slerpUnit,
  syncOrthoCamera,
} from "../site/viewer/cadviews.js";

const EPS = 1e-6;
function vecClose(actual, expected, eps = EPS, label = "") {
  assert.ok(
    Math.abs(actual.x - expected[0]) < eps &&
      Math.abs(actual.y - expected[1]) < eps &&
      Math.abs(actual.z - expected[2]) < eps,
    `${label}: got (${actual.x}, ${actual.y}, ${actual.z}), expected ${expected}`,
  );
}

/* A synchronous scheduler: every scheduleFrame call runs the frame
   immediately (recursively), so a transition completes inside the
   setPreset call. frameDelta is injectable per test. */
function syncScheduler(frameDelta = 16) {
  return {
    scheduleFrame(cb) {
      cb();
    },
    frameDelta,
  };
}

/* A manual scheduler: callbacks queue up; the test pumps them one by
   one (mid-flight cancellation tests). */
function manualScheduler(frameDelta = 16) {
  const queue = [];
  return {
    scheduleFrame(cb) {
      queue.push(cb);
    },
    get pending() {
      return queue.length;
    },
    pump(steps = 1) {
      for (let i = 0; i < steps; i++) {
        const cb = queue.shift();
        if (!cb) break;
        cb();
      }
    },
    frameDelta,
  };
};

function newCamera() {
  return new THREE.PerspectiveCamera(50, 1, 0.01, 1e7);
}

/* ---- 1. the CATIA -> world mapping per mode ---------------------- */

{
  vecClose(catiaToWorld([1, 2, 3], "part"), [1, 2, 3], EPS, "part mapping is the identity");
  vecClose(catiaToWorld([1, 2, 3], "assembly"), [1, 3, -2], EPS, "assembly mapping is B: (x,y,z)->(x,z,-y)");
  vecClose(modeUpAxis("part"), [0, 0, 1], EPS, "part up axis is CATIA Z");
  vecClose(modeUpAxis("assembly"), [0, 1, 0], EPS, "assembly up axis is world Y (B stands CATIA Z up)");
}

/* ---- 2. the standard views, resolved per mode -------------------- */

{
  assert.deepEqual(VIEW_NAMES, ["iso", "front", "back", "top", "bottom", "left", "right"], "all 7 standard views");
  for (const name of VIEW_NAMES) {
    assert.ok(CATIA_VIEW_PRESETS[name], `preset ${name} exists`);
  }
  // Part mode: raw coordinates ARE CATIA axes.
  let p = resolvePreset("front", "part");
  vecClose(p.dir, [0, 1, 0], EPS, "part front: camera on CATIA +Y");
  vecClose(p.up, [0, 0, 1], EPS, "part front: CATIA Z up on screen");
  p = resolvePreset("back", "part");
  vecClose(p.dir, [0, -1, 0], EPS, "part back: camera on CATIA -Y");
  vecClose(p.up, [0, 0, 1], EPS, "part back: CATIA Z up on screen");
  p = resolvePreset("top", "part");
  vecClose(p.dir, [0, 0, 1], EPS, "part top: camera on CATIA +Z");
  vecClose(p.up, [0, 1, 0], EPS, "part top: CATIA Y up on screen");
  p = resolvePreset("bottom", "part");
  vecClose(p.dir, [0, 0, -1], EPS, "part bottom: camera on CATIA -Z");
  vecClose(p.up, [0, -1, 0], EPS, "part bottom: CATIA -Y up on screen");
  p = resolvePreset("left", "part");
  vecClose(p.dir, [-1, 0, 0], EPS, "part left: camera on CATIA -X");
  vecClose(p.up, [0, 0, 1], EPS, "part left: CATIA Z up on screen");
  p = resolvePreset("right", "part");
  vecClose(p.dir, [1, 0, 0], EPS, "part right: camera on CATIA +X");
  vecClose(p.up, [0, 0, 1], EPS, "part right: CATIA Z up on screen");
  p = resolvePreset("iso", "part");
  const s = 1 / Math.sqrt(3);
  vecClose(p.dir, [s, s, s], EPS, "part iso: (1,1,1)/sqrt(3)");
  // Assembly mode: the root basis B = R_X(-pi/2) maps the presets.
  p = resolvePreset("front", "assembly");
  vecClose(p.dir, [0, 0, -1], EPS, "assembly front: CATIA +Y -> world -Z");
  vecClose(p.up, [0, 1, 0], EPS, "assembly front: world Y up on screen");
  p = resolvePreset("back", "assembly");
  vecClose(p.dir, [0, 0, 1], EPS, "assembly back: CATIA -Y -> world +Z");
  vecClose(p.up, [0, 1, 0], EPS, "assembly back: world Y up on screen");
  p = resolvePreset("top", "assembly");
  vecClose(p.dir, [0, 1, 0], EPS, "assembly top: camera on CATIA +Z = world +Y");
  vecClose(p.up, [0, 0, -1], EPS, "assembly top: CATIA +Y up on screen = world -Z");
  p = resolvePreset("bottom", "assembly");
  vecClose(p.dir, [0, -1, 0], EPS, "assembly bottom: camera on CATIA -Z = world -Y");
  vecClose(p.up, [0, 0, 1], EPS, "assembly bottom: CATIA -Y up on screen = world +Z");
  p = resolvePreset("left", "assembly");
  vecClose(p.dir, [-1, 0, 0], EPS, "assembly left: CATIA -X = world -X");
  vecClose(p.up, [0, 1, 0], EPS, "assembly left: world Y up on screen");
  p = resolvePreset("right", "assembly");
  vecClose(p.dir, [1, 0, 0], EPS, "assembly right: CATIA +X = world +X");
  p = resolvePreset("iso", "assembly");
  vecClose(p.dir, [s, s, -s], EPS, "assembly iso: (1,1,-1)/sqrt(3)");
  assert.throws(() => resolvePreset("nope", "part"), /unknown CAD view/, "unknown preset rejected");
}

/* ---- 3. the controller: presets land the exact pose -------------- */

{
  const camera = newCamera();
  const sched = syncScheduler(16);
  const orbit = createCadOrbit(camera, null, {
    scheduleFrame: sched.scheduleFrame,
    frameDelta: sched.frameDelta,
  });
  const fit = { center: new THREE.Vector3(10, -4, 2), radius: 5 };
  orbit.setMode("part");
  for (const name of VIEW_NAMES) {
    camera.position.set(100, 100, 100);
    camera.up.set(0, 1, 0);
    orbit.setPreset(name, fit);
    const ro = orbit.readout();
    assert.equal(ro.currentView, name, `${name}: currentView set`);
    assert.equal(ro.transitioning, false, `${name}: transition completed synchronously`);
    assert.equal(ro.mode, "part", `${name}: mode carried`);
    const preset = resolvePreset(name, "part");
    vecClose(new THREE.Vector3(...ro.dir), [preset.dir.x, preset.dir.y, preset.dir.z], 1e-6, `${name}: direction`);
    vecClose(new THREE.Vector3(...ro.up), [preset.up.x, preset.up.y, preset.up.z], 1e-6, `${name}: screen-up`);
    assert.ok(Math.abs(ro.radius - fit.radius * 2.2) < 1e-9, `${name}: framing radius is the 2.2x margin`);
    vecClose(new THREE.Vector3(...ro.target), [fit.center.x, fit.center.y, fit.center.z], 1e-9, `${name}: target`);
    // The camera really sits where the pose says: eye = target + dir*radius.
    const eye = camera.position.clone().sub(new THREE.Vector3(...ro.target));
    vecClose(eye.normalize(), [preset.dir.x, preset.dir.y, preset.dir.z], 1e-6, `${name}: eye on the pose ray`);
  }
}

/* ---- 4. the assembly-mode presets through the controller --------- */

{
  const camera = newCamera();
  const sched = syncScheduler(16);
  const orbit = createCadOrbit(camera, null, {
    scheduleFrame: sched.scheduleFrame,
    frameDelta: sched.frameDelta,
  });
  orbit.setMode("assembly");
  orbit.setPreset("top", { center: new THREE.Vector3(), radius: 4 });
  let ro = orbit.readout();
  vecClose(new THREE.Vector3(...ro.dir), [0, 1, 0], EPS, "assembly top: looks down the world Y axis");
  vecClose(new THREE.Vector3(...ro.up), [0, 0, -1], EPS, "assembly top: screen-up = world -Z");
  orbit.setPreset("front", { center: new THREE.Vector3(), radius: 4 });
  ro = orbit.readout();
  vecClose(new THREE.Vector3(...ro.dir), [0, 0, -1], EPS, "assembly front: camera on world -Z");
  vecClose(new THREE.Vector3(...ro.up), [0, 1, 0], EPS, "assembly front: screen-up = world Y");
}

/* ---- 5. frame() refits target + radius while keeping angles ------ */

{
  const camera = newCamera();
  const orbit = createCadOrbit(camera, null);
  orbit.setMode("part");
  orbit.frame(new THREE.Vector3(1, 2, 3), 10);
  const ro = orbit.readout();
  assert.ok(Math.abs(ro.radius - 22) < 1e-9, "frame: the 2.2x margin radius");
  vecClose(new THREE.Vector3(...ro.target), [1, 2, 3], 1e-9, "frame: target copied");
  // The frame() angles are kept: a second frame() with a different fit
  // moves only target + radius.
  const dirBefore = orbit.readout().dir;
  orbit.frame(new THREE.Vector3(5, 5, 5), 2);
  const ro2 = orbit.readout();
  assert.deepEqual(ro2.dir.map((v) => +v.toFixed(9)), dirBefore.map((v) => +v.toFixed(9)), "frame: angles kept");
}

/* ---- 6. mid-flight cancellation re-bases without a snap ---------- */

{
  const camera = newCamera();
  const sched = manualScheduler(28); // 280ms / 28 = 10 steps
  const orbit = createCadOrbit(camera, null, {
    scheduleFrame: sched.scheduleFrame,
    frameDelta: sched.frameDelta,
  });
  orbit.setMode("part");
  orbit.frame(new THREE.Vector3(), 10);
  orbit.setPreset("front", { center: new THREE.Vector3(), radius: 10 });
  assert.equal(orbit.readout().transitioning, true, "transition in flight");
  sched.pump(4);
  const midPos = camera.position.clone();
  const midUp = camera.up.clone();
  assert.equal(orbit.readout().transitioning, true, "still in flight at step 4");
  // A drag (pointerdown) cancels the transition; without a canvas we
  // exercise the same path through frame() (the rebase-and-apply).
  orbit.frame(new THREE.Vector3(0, 0, 0), 10);
  const ro = orbit.readout();
  assert.equal(ro.transitioning, false, "cancelled");
  const posAfter = camera.position.clone();
  const dist = midPos.distanceTo(posAfter);
  assert.ok(dist < 1e-6, `cancel must not snap (jumped ${dist})`);
  assert.ok(midUp.angleTo(camera.up) < 1e-6, "cancel keeps the mid-flight up");
}

/* ---- 7. poseFromDirUp round-trip --------------------------------- */

{
  for (const mode of ["part", "assembly"]) {
    for (const name of VIEW_NAMES) {
      const preset = resolvePreset(name, mode);
      const pose = poseFromDirUp(preset.dir, preset.up);
      // Reconstruct the direction from the spherical form around the
      // pose's own up axis.
      const axes = [
        new THREE.Vector3(1, 0, 0),
        new THREE.Vector3(0, 1, 0),
        new THREE.Vector3(0, 0, 1),
      ];
      let best = axes[0];
      for (const axis of axes) {
        if (Math.abs(axis.dot(pose.upAxis)) < Math.abs(best.dot(pose.upAxis))) best = axis;
      }
      const h = best.clone().addScaledVector(pose.upAxis, -best.dot(pose.upAxis)).normalize();
      const b = new THREE.Vector3().crossVectors(pose.upAxis, h);
      const dir = pose.upAxis
        .clone()
        .multiplyScalar(Math.cos(pose.pol))
        .addScaledVector(h, Math.sin(pose.pol) * Math.cos(pose.az))
        .addScaledVector(b, Math.sin(pose.pol) * Math.sin(pose.az));
      assert.ok(dir.angleTo(preset.dir) < 1e-6, `${mode}/${name}: pose round-trip`);
    }
  }
  // Pole: dir parallel to upAxis keeps the previous azimuth.
  const pose = poseFromDirUp(new THREE.Vector3(0, 0, 1), new THREE.Vector3(0, 0, 1), 0.7);
  assert.ok(Math.abs(pose.az - 0.7) < 1e-12, "pole keeps the previous azimuth");
}

/* ---- 8. the interpolation helpers -------------------------------- */

{
  const a = new THREE.Vector3(1, 0, 0);
  const b = new THREE.Vector3(0, 1, 0);
  vecClose(slerpUnit(a, b, 0), [1, 0, 0], EPS, "slerp t=0 is a");
  vecClose(slerpUnit(a, b, 1), [0, 1, 0], EPS, "slerp t=1 is b");
  const mid = slerpUnit(a, b, 0.5);
  assert.ok(Math.abs(mid.x - Math.SQRT1_2) < EPS && Math.abs(mid.y - Math.SQRT1_2) < EPS, "slerp midpoint");
  // Antipodal pair: defined (fallback), unit, never NaN.
  const anti = slerpUnit(new THREE.Vector3(0, 0, 1), new THREE.Vector3(0, 0, -1), 0.5);
  assert.ok(Number.isFinite(anti.x) && Math.abs(anti.length() - 1) < EPS, "antipodal slerp stays finite+unit");
  assert.ok(Math.abs(easeInOut(0)) < EPS && Math.abs(easeInOut(1) - 1) < EPS, "easeInOut endpoints");
  assert.ok(Math.abs(easeInOut(0.5) - 0.5) < EPS, "easeInOut midpoint");
}

/* ---- 9. computeComponents (the Bodies grouping law) -------------- */

{
  // Two disjoint triangles -> 2 components.
  let r = await computeComponents(
    6,
    new Uint32Array([0, 1, 2, 3, 4, 5]),
  );
  assert.equal(r.count, 2, "disjoint triangles: 2 components");
  assert.deepEqual(Array.from(r.counts), [1, 1], "disjoint: one triangle each");

  // Two triangles sharing one vertex -> 1 component.
  r = await computeComponents(5, new Uint32Array([0, 1, 2, 2, 3, 4]));
  assert.equal(r.count, 1, "vertex-shared triangles: 1 component");

  // The canonical fixture's shape (a box: 8 verts, 12 tris) -> 1.
  const boxTris = [
    0, 2, 1, 2, 3, 1, 4, 6, 5, 6, 7, 5, 0, 4, 1, 4, 5, 1, 2, 6, 3, 6, 7, 3,
    0, 1, 5, 0, 5, 4, 2, 3, 7, 2, 7, 6,
  ];
  r = await computeComponents(8, new Uint32Array(boxTris));
  assert.equal(r.count, 1, "the box fixture: 1 component");

  // Empty mesh -> 0 components.
  r = await computeComponents(0, new Uint32Array([]));
  assert.equal(r.count, 0, "empty mesh: 0 components");

  // Three disjoint pairs -> labels in first-seen order.
  r = await computeComponents(
    12,
    new Uint32Array([3, 4, 5, 0, 1, 2, 9, 10, 11, 6, 7, 8]),
  );
  assert.equal(r.count, 4, "four disjoint triangles");
  assert.deepEqual(Array.from(r.labels), [0, 1, 2, 3], "labels in first-seen order");
  assert.deepEqual(Array.from(r.counts), [1, 1, 1, 1], "counts match labels");

  // Chunking must not change the result (yield between chunks).
  const threeBodies = new Uint32Array([0, 1, 2, 3, 4, 5, 0, 1, 2, 6, 7, 8]);
  const whole = await computeComponents(9, threeBodies, { chunk: 1000 });
  const chunked = await computeComponents(9, threeBodies, { chunk: 1, yieldFrame: (cb) => cb() });
  assert.equal(whole.count, 3, "three vertex groups -> 3 components");
  assert.deepEqual(Array.from(whole.counts), Array.from(chunked.counts), "chunked == whole");
}

/* ---- 10. reorderByComponents (stable, ranges aligned) ------------ */

{
  // 4 triangles, labels [1, 0, 1, 0]: comp0 keeps t1, t3; comp1 keeps
  // t0, t2 — the original order inside each component.
  const tris = new Uint32Array([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]);
  const labels = new Int32Array([1, 0, 1, 0]);
  const r = reorderByComponents(tris, labels, 2);
  assert.deepEqual(
    Array.from(r.index),
    [3, 4, 5, 9, 10, 11, 0, 1, 2, 6, 7, 8],
    "stable reorder by component",
  );
  assert.deepEqual(
    r.ranges.map((x) => x.start),
    [0, 6],
    "component 0 first, component 1 second",
  );
  assert.deepEqual(
    r.ranges.map((x) => x.count),
    [6, 6],
    "ranges count indices (3 per triangle)",
  );
  // The multiset is preserved.
  const sortedA = Array.from(tris).sort((x, y) => x - y);
  const sortedB = Array.from(r.index).sort((x, y) => x - y);
  assert.deepEqual(sortedA, sortedB, "reorder preserves the index multiset");
}

/* ---- pinch zoom: two pointers dolly, one pointer still orbits ---- */

{
  const handlers = {};
  const canvas = {
    addEventListener: (type, fn) => { handlers[type] = fn; },
    setPointerCapture() {},
    releasePointerCapture() {},
  };
  const camera = newCamera();
  const orbit = createCadOrbit(camera, canvas);
  orbit.setMode("part");
  orbit.frame(new THREE.Vector3(0, 0, 0), 10);
  const r0 = orbit.readout().radius;
  const dir0 = orbit.readout().dir;
  handlers.pointerdown({ pointerId: 1, clientX: 100, clientY: 100 });
  handlers.pointerdown({ pointerId: 2, clientX: 200, clientY: 100 });
  handlers.pointermove({ pointerId: 2, clientX: 300, clientY: 100 }); // spread 100 -> 200
  const r1 = orbit.readout().radius;
  assert.ok(Math.abs(r1 - r0 / 2) < 1e-9, `pinch out halves the radius: ${r0} -> ${r1}`);
  assert.deepEqual(orbit.readout().dir.map((v) => +v.toFixed(9)), dir0.map((v) => +v.toFixed(9)), "pinch does not orbit");
  handlers.pointerup({ pointerId: 2 });
  handlers.pointermove({ pointerId: 1, clientX: 140, clientY: 100 }); // the finger left orbits
  assert.notDeepEqual(orbit.readout().dir.map((v) => +v.toFixed(6)), dir0.map((v) => +v.toFixed(6)), "one finger orbits again");
  assert.ok(Math.abs(orbit.readout().radius - r1) < 1e-9, "orbiting keeps the pinched radius");
}

/* ---- a shared link's pose: pose() then setPose() gives the same camera ---- */

{
  const camera = newCamera();
  const sched = syncScheduler(16);
  const orbit = createCadOrbit(camera, null, { scheduleFrame: sched.scheduleFrame, frameDelta: sched.frameDelta });
  orbit.setMode("part");
  orbit.frame(new THREE.Vector3(1, 2, 3), 7);
  orbit.setPreset("top", { center: new THREE.Vector3(1, 2, 3), radius: 7 });
  const saved = JSON.parse(JSON.stringify(orbit.pose()));
  const before = camera.position.toArray();
  orbit.setPreset("iso", { center: new THREE.Vector3(0, 0, 0), radius: 2 });
  orbit.setPose(saved);
  camera.position.toArray().forEach((v, i) => assert.ok(Math.abs(v - before[i]) < 1e-9, "setPose restores the camera"));
  assert.equal(orbit.readout().currentView, null, "a restored pose names no preset");
}

/* ---- 11. camera pan: right/middle/Shift-drag, 2-finger pan, contextmenu ---- */

{
  const handlers = {};
  const canvas = {
    clientHeight: 400,
    addEventListener: (type, fn) => { handlers[type] = fn; },
    setPointerCapture() {},
    releasePointerCapture() {},
  };
  const camera = new THREE.PerspectiveCamera(50, 1.5, 0.01, 1e7);
  const sched = syncScheduler(16);
  const orbit = createCadOrbit(camera, canvas, {
    scheduleFrame: sched.scheduleFrame,
    frameDelta: sched.frameDelta,
  });
  orbit.setMode("part");
  // Set top view: camera at +Z, up = +Y, screen-right = +X.
  orbit.setPreset("top", { center: new THREE.Vector3(0, 0, 0), radius: 10 });
  const r = orbit.readout().radius; // 22
  const expectedWorldPerPx = (2 * r * Math.tan(THREE.MathUtils.degToRad(25))) / 400;

  // Context menu must be suppressed on the canvas.
  let ctxPrevented = false;
  handlers.contextmenu({ preventDefault() { ctxPrevented = true; } });
  assert.equal(ctxPrevented, true, "contextmenu calls preventDefault");

  // Right-drag (+40px right, +20px down): target shifts (-40 * wpp, +20 * wpp, 0).
  const dirBefore = orbit.readout().dir;
  handlers.pointerdown({ pointerId: 1, button: 2, clientX: 100, clientY: 100 });
  handlers.pointermove({ pointerId: 1, button: 2, clientX: 140, clientY: 120 });
  handlers.pointerup({ pointerId: 1, button: 2 });
  vecClose(
    new THREE.Vector3(...orbit.readout().target),
    [-40 * expectedWorldPerPx, 20 * expectedWorldPerPx, 0],
    1e-6,
    "right-drag pans target 1:1 in screen space",
  );
  assert.deepEqual(
    orbit.readout().dir.map((v) => +v.toFixed(9)),
    dirBefore.map((v) => +v.toFixed(9)),
    "right-drag pan keeps view direction",
  );

  // Middle-drag (-40px right, -20px down): returns target to origin and calls preventDefault.
  let midPrevented = false;
  handlers.pointerdown({ pointerId: 2, button: 1, clientX: 140, clientY: 120, preventDefault() { midPrevented = true; } });
  assert.equal(midPrevented, true, "middle-drag pointerdown prevents auto-scroll");
  handlers.pointermove({ pointerId: 2, button: 1, clientX: 100, clientY: 100 });
  handlers.pointerup({ pointerId: 2, button: 1 });
  vecClose(new THREE.Vector3(...orbit.readout().target), [0, 0, 0], 1e-6, "middle-drag pans target back to origin");

  // Shift+left-drag (+25px right, 0 down).
  handlers.pointerdown({ pointerId: 3, button: 0, shiftKey: true, clientX: 50, clientY: 50 });
  handlers.pointermove({ pointerId: 3, button: 0, shiftKey: true, clientX: 75, clientY: 50 });
  handlers.pointerup({ pointerId: 3, button: 0, shiftKey: true });
  vecClose(
    new THREE.Vector3(...orbit.readout().target),
    [-25 * expectedWorldPerPx, 0, 0],
    1e-6,
    "Shift+left-drag pans target in screen space",
  );

  // Two-finger parallel drag: midpoint moves (+25, -10) with constant net spread -> pans without net zoom.
  const rBeforeTwo = orbit.readout().radius;
  const targetBeforeTwo = new THREE.Vector3(...orbit.readout().target);
  handlers.pointerdown({ pointerId: 10, button: 0, clientX: 100, clientY: 100 });
  handlers.pointerdown({ pointerId: 11, button: 0, clientX: 200, clientY: 100 });
  handlers.pointermove({ pointerId: 10, clientX: 125, clientY: 90 });
  const rMidTwo = orbit.readout().radius;
  handlers.pointermove({ pointerId: 11, clientX: 225, clientY: 90 });
  handlers.pointerup({ pointerId: 10 });
  handlers.pointerup({ pointerId: 11 });
  assert.ok(Math.abs(orbit.readout().radius - rBeforeTwo) < 1e-6, "parallel two-finger pan keeps net radius");
  const wppMid = (2 * rMidTwo * Math.tan(THREE.MathUtils.degToRad(25))) / 400;
  const expectedTwoDx = -(12.5 * wppMid + 12.5 * expectedWorldPerPx);
  const expectedTwoDy = -(5 * wppMid + 5 * expectedWorldPerPx);
  vecClose(
    new THREE.Vector3(...orbit.readout().target),
    [targetBeforeTwo.x + expectedTwoDx, targetBeforeTwo.y + expectedTwoDy, 0],
    1e-6,
    "two-finger midpoint delta pans target",
  );
}

/* ---- 12. orthographic frustum math & camera projection toggle ---- */

{
  const f = orthoFrustumForRadius(20, 50, 16 / 9);
  const expectedHalfH = 20 * Math.tan(THREE.MathUtils.degToRad(25));
  const expectedHalfW = expectedHalfH * (16 / 9);
  assert.ok(Math.abs(f.top - expectedHalfH) < 1e-9, "ortho top matches perspective half-height at radius");
  assert.ok(Math.abs(f.bottom + expectedHalfH) < 1e-9, "ortho bottom is -halfH");
  assert.ok(Math.abs(f.right - expectedHalfW) < 1e-9, "ortho right matches aspect");
  assert.ok(Math.abs(f.left + expectedHalfW) < 1e-9, "ortho left is -halfW");

  const persp = new THREE.PerspectiveCamera(50, 1.5, 0.01, 1e7);
  const ortho = new THREE.OrthographicCamera(-1, 1, 1, -1, -100, 100);
  const sched = syncScheduler(16);
  const orbit = createCadOrbit(persp, null, {
    scheduleFrame: sched.scheduleFrame,
    frameDelta: sched.frameDelta,
  });
  orbit.setMode("assembly");
  orbit.setPreset("back", { center: new THREE.Vector3(2, 3, 4), radius: 10 });
  assert.equal(orbit.readout().projection, "perspective", "starts in perspective");
  const posPersp = persp.position.clone();
  const r0 = orbit.readout().radius;

  // Switch to orthographic: frustum height matches perspective view height at r0.
  orbit.setCamera(ortho, { aspect: 1.5, fov: 50 });
  assert.equal(orbit.readout().projection, "orthographic", "switches to orthographic");
  vecClose(ortho.position, [posPersp.x, posPersp.y, posPersp.z], 1e-6, "ortho camera keeps exact eye position");
  const expectedH = 2 * r0 * Math.tan(THREE.MathUtils.degToRad(25));
  assert.ok(Math.abs((ortho.top - ortho.bottom) - expectedH) < 1e-6, "ortho frustum height matches perspective at radius");
  assert.ok(Math.abs((ortho.right - ortho.left) - expectedH * 1.5) < 1e-6, "ortho frustum width matches aspect");
  assert.ok(ortho.near < 0 && ortho.far > 0, "ortho near/far span symmetrically around camera plane");

  // Aspect change updates ortho frustum width.
  orbit.setAspect(2.0);
  assert.ok(Math.abs((ortho.right - ortho.left) - expectedH * 2.0) < 1e-6, "setAspect updates ortho width");

  // Preset transition in ortho updates frustum height for new radius.
  orbit.setPreset("bottom", { center: new THREE.Vector3(0, 0, 0), radius: 5 });
  const expectedH2 = 2 * (5 * 2.2) * Math.tan(THREE.MathUtils.degToRad(25));
  assert.ok(Math.abs((ortho.top - ortho.bottom) - expectedH2) < 1e-6, "setPreset updates ortho frustum height");

  // Panning in orthographic mode scales 1:1 with frustum height / viewportHeight.
  orbit.pan(100, 0, 400);
  const expectedShift = (expectedH2 / 400) * 100;
  // In assembly bottom view: dir = (0,-1,0), up = (0,0,1), screen-right = up x dir = (1,0,0).
  vecClose(new THREE.Vector3(...orbit.readout().target), [-expectedShift, 0, 0], 1e-6, "ortho pan scales 1:1");

  // Sync helper works standalone.
  syncOrthoCamera(ortho, 15, 60, 1);
  assert.ok(Math.abs(ortho.top - 15 * Math.tan(THREE.MathUtils.degToRad(30))) < 1e-9, "syncOrthoCamera standalone");

  // Switch back to perspective.
  orbit.setCamera(persp, { aspect: 2.0, fov: 50 });
  assert.equal(orbit.readout().projection, "perspective", "switches back to perspective");
  assert.ok(Math.abs(persp.aspect - 2.0) < 1e-9, "perspective aspect updated");
}

/* ---- 13. onChange hook for on-demand rendering ----------------------- */

{
  const handlers = {};
  const canvas = {
    addEventListener: (type, fn) => { handlers[type] = fn; },
    setPointerCapture() {},
    releasePointerCapture() {},
  };
  const camera = newCamera();
  const sched = manualScheduler(70); // 280ms / 70ms = 4 steps
  let changes = 0;
  const orbit = createCadOrbit(camera, canvas, {
    scheduleFrame: sched.scheduleFrame,
    frameDelta: sched.frameDelta,
    onChange: () => { changes += 1; },
  });
  assert.equal(changes, 0, "no onChange fired during construction");

  orbit.frame(new THREE.Vector3(0, 0, 0), 10);
  assert.equal(changes, 1, "frame() fires onChange");

  orbit.update();
  assert.equal(changes, 2, "update() fires onChange");

  const saved = orbit.pose();
  orbit.setPose(saved);
  assert.equal(changes, 3, "setPose() fires onChange");

  // Pointer drag fires onChange on move, not on down/up alone.
  handlers.pointerdown({ pointerId: 1, clientX: 50, clientY: 50 });
  assert.equal(changes, 3, "pointerdown without active transition does not fire onChange");
  handlers.pointermove({ pointerId: 1, clientX: 80, clientY: 60 });
  assert.equal(changes, 4, "pointer drag move fires onChange");
  handlers.pointerup({ pointerId: 1 });
  assert.equal(changes, 4, "pointerup does not fire onChange");

  // Wheel zoom fires onChange.
  handlers.wheel({ deltaY: -120, preventDefault() {} });
  assert.equal(changes, 5, "wheel zoom fires onChange");

  // Eased setPreset() fires onChange on every step and stops after completion.
  let doneCount = 0;
  orbit.setPreset("front", { center: new THREE.Vector3(0, 0, 0), radius: 10 }, () => { doneCount += 1; });
  assert.equal(changes, 6, "setPreset initial step (1/4) fires onChange");
  assert.equal(sched.pending, 1, "next transition step scheduled");

  sched.pump(1);
  assert.equal(changes, 7, "setPreset step 2/4 fires onChange");
  sched.pump(1);
  assert.equal(changes, 8, "setPreset step 3/4 fires onChange");
  sched.pump(1);
  assert.equal(changes, 9, "setPreset final step 4/4 fires onChange");
  assert.equal(doneCount, 1, "onDone fired once on completion");
  assert.equal(orbit.readout().transitioning, false, "transition completed");
  assert.equal(sched.pending, 0, "no further frames scheduled after completion");

  // Pumping an empty queue fires nothing further.
  sched.pump(5);
  assert.equal(changes, 9, "onChange stops firing after transition completion");
}

/* ---- 14. keyboard orbit and zoom: arrows, +/-, Shift fine step, cancel transition ---- */

{
  const handlers = {};
  const canvas = {
    addEventListener: (type, fn) => { handlers[type] = fn; },
    setPointerCapture() {},
    releasePointerCapture() {},
  };
  const camera = newCamera();
  const sched = manualScheduler(28);
  let changes = 0;
  const orbit = createCadOrbit(camera, canvas, {
    scheduleFrame: sched.scheduleFrame,
    frameDelta: sched.frameDelta,
    onChange: () => { changes += 1; },
  });
  orbit.setMode("part");
  orbit.frame(new THREE.Vector3(0, 0, 0), 10);

  const fire = (key, extra = {}) => {
    let prevented = false;
    handlers.keydown({ key, preventDefault: () => { prevented = true; }, ...extra });
    return prevented;
  };

  // ArrowLeft / ArrowRight orbit azimuth, Shift uses finer step, fires onChange once.
  const az0 = orbit.pose().az;
  const changesBeforeKey = changes;
  assert.equal(fire("ArrowLeft"), true, "ArrowLeft prevents default");
  assert.equal(changes, changesBeforeKey + 1, "ArrowLeft fires onChange exactly once");
  const azLeft = orbit.pose().az;
  assert.ok(Math.abs(azLeft - az0 - Math.PI / 18) < 1e-9, "ArrowLeft steps azimuth");
  assert.equal(fire("ArrowRight", { shiftKey: true }), true, "Shift+ArrowRight prevents default");
  const azFine = orbit.pose().az;
  assert.ok(Math.abs(azLeft - azFine - Math.PI / 72) < 1e-9, "Shift+ArrowRight uses fine step");

  // ArrowUp / ArrowDown orbit polar angle within [PHI_MIN, PHI_MAX].
  const pol0 = orbit.pose().pol;
  assert.equal(fire("ArrowUp"), true, "ArrowUp prevents default");
  assert.ok(orbit.pose().pol < pol0, "ArrowUp decreases polar angle");
  for (let i = 0; i < 40; i++) fire("ArrowUp");
  assert.ok(Math.abs(orbit.pose().pol - 0.01) < 1e-9, "ArrowUp clamps at PHI_MIN");
  for (let i = 0; i < 60; i++) fire("ArrowDown");
  assert.ok(Math.abs(orbit.pose().pol - (Math.PI - 0.01)) < 1e-9, "ArrowDown clamps at PHI_MAX");

  // +, =, - dolly radius within [0.01, 1e7], Shift uses finer step.
  orbit.frame(new THREE.Vector3(0, 0, 0), 10);
  const r0 = orbit.pose().radius;
  assert.equal(fire("="), true, "= prevents default");
  const rIn = orbit.pose().radius;
  assert.ok(rIn < r0, "= zooms in");
  assert.equal(fire("+"), true, "+ prevents default");
  assert.ok(orbit.pose().radius < rIn, "+ zooms in further");
  const rBeforeOut = orbit.pose().radius;
  assert.equal(fire("-"), true, "- prevents default");
  const rOut = orbit.pose().radius;
  assert.ok(rOut > rBeforeOut, "- zooms out");
  assert.equal(fire("-", { shiftKey: true }), true, "Shift+- prevents default");
  const rOutFine = orbit.pose().radius;
  assert.ok(rOutFine > rOut && (rOutFine / rOut) < (rOut / rBeforeOut), "Shift+- zooms out by finer step");

  // Clamp at lower and upper radius bounds.
  orbit.setPose({ az: 0.5, pol: 1.0, radius: 0.01, target: [0, 0, 0], up: [0, 0, 1] });
  fire("+");
  assert.equal(orbit.pose().radius, 0.01, "zoom in clamps at 0.01");
  orbit.setPose({ az: 0.5, pol: 1.0, radius: 1e7, target: [0, 0, 0], up: [0, 0, 1] });
  fire("-");
  assert.equal(orbit.pose().radius, 1e7, "zoom out clamps at 1e7");

  // Ignore Ctrl / Meta / Alt combos and unrelated keys.
  const poseBeforeIgnored = orbit.pose();
  assert.equal(fire("ArrowLeft", { ctrlKey: true }), false, "Ctrl+ArrowLeft ignored");
  assert.equal(fire("ArrowRight", { metaKey: true }), false, "Meta+ArrowRight ignored");
  assert.equal(fire("+", { altKey: true }), false, "Alt++ ignored");
  assert.equal(fire("w"), false, "non-navigation key ignored");
  assert.deepEqual(orbit.pose(), poseBeforeIgnored, "ignored keys do not change pose");

  // Mid-flight preset transition is cancelled by keyboard camera input.
  orbit.frame(new THREE.Vector3(0, 0, 0), 10);
  orbit.setPreset("front", { center: new THREE.Vector3(0, 0, 0), radius: 10 });
  assert.equal(orbit.readout().transitioning, true, "preset transition active");
  sched.pump(3);
  assert.equal(fire("ArrowLeft"), true, "ArrowLeft cancels active transition");
  assert.equal(orbit.readout().transitioning, false, "transition cancelled on keyboard orbit");
}

/* ---- 15. up-axis switching (Y-up / Z-up), flipUp, and pole safety ---- */

{
  const camera = newCamera();
  const sched = syncScheduler(16);
  const orbit = createCadOrbit(camera, null, {
    scheduleFrame: sched.scheduleFrame,
    frameDelta: sched.frameDelta,
  });
  orbit.setMode("part");
  orbit.frame(new THREE.Vector3(0, 0, 0), 10);

  let ro = orbit.readout();
  assert.equal(ro.navigationMode, "fixed-up", "default navigationMode is fixed-up");
  vecClose(new THREE.Vector3(...ro.upAxis), [0, 0, 1], EPS, "part mode starts Z-up");

  // Switch to assembly mode: defaults to Y-up.
  orbit.setMode("assembly");
  orbit.update();
  ro = orbit.readout();
  vecClose(new THREE.Vector3(...ro.upAxis), [0, 1, 0], EPS, "assembly mode defaults to Y-up");

  // Switch explicitly to Z-up and Y-up while preserving view direction.
  orbit.setMode("part");
  orbit.setPreset("iso", { center: new THREE.Vector3(0, 0, 0), radius: 5 });
  const dirBefore = new THREE.Vector3(...orbit.readout().dir);
  orbit.setUpAxis("y");
  ro = orbit.readout();
  vecClose(new THREE.Vector3(...ro.upAxis), [0, 1, 0], EPS, "setUpAxis('y') sets upAxis to +Y");
  vecClose(new THREE.Vector3(...ro.up), [0, 1, 0], EPS, "setUpAxis('y') updates camera.up to +Y");
  assert.ok(new THREE.Vector3(...ro.dir).angleTo(dirBefore) < 1e-6, "setUpAxis('y') preserves view direction");
  assert.equal(ro.currentView, null, "setUpAxis clears currentView");

  orbit.setUpAxis("z");
  ro = orbit.readout();
  vecClose(new THREE.Vector3(...ro.upAxis), [0, 0, 1], EPS, "setUpAxis('z') sets upAxis to +Z");
  vecClose(new THREE.Vector3(...ro.up), [0, 0, 1], EPS, "setUpAxis('z') updates camera.up to +Z");
  assert.ok(new THREE.Vector3(...ro.dir).angleTo(dirBefore) < 1e-6, "setUpAxis('z') preserves view direction");

  assert.throws(() => orbit.setUpAxis("invalid"), /unknown up axis/, "invalid up axis string rejected");

  // Flip up inverts upAxis and camera.up; flipping twice restores original.
  orbit.flipUp();
  ro = orbit.readout();
  vecClose(new THREE.Vector3(...ro.upAxis), [0, 0, -1], EPS, "flipUp() negates upAxis");
  vecClose(new THREE.Vector3(...ro.up), [0, 0, -1], EPS, "flipUp() negates camera.up");
  assert.ok(new THREE.Vector3(...ro.dir).angleTo(dirBefore) < 1e-6, "flipUp() keeps view direction");

  orbit.flipUp();
  ro = orbit.readout();
  vecClose(new THREE.Vector3(...ro.upAxis), [0, 0, 1], EPS, "second flipUp() restores +Z upAxis");
  vecClose(new THREE.Vector3(...ro.up), [0, 0, 1], EPS, "second flipUp() restores +Z camera.up");

  // Pole proximity: top view in part mode sits on +Z pole; switching to Z-up
  // must stay finite, clamp pol inside [0.01, pi - 0.01], and reuse previous az.
  orbit.setPreset("top", { center: new THREE.Vector3(0, 0, 0), radius: 5 });
  const azBeforePole = orbit.pose().az;
  orbit.setUpAxis("z");
  const poseAtPole = orbit.pose();
  assert.ok(Number.isFinite(poseAtPole.az) && Number.isFinite(poseAtPole.pol), "pole switch stays finite");
  assert.ok(poseAtPole.pol >= 0.01 - 1e-12 && poseAtPole.pol <= Math.PI - 0.01 + 1e-12, "pole switch clamps pol");
  assert.ok(Math.abs(poseAtPole.az - azBeforePole) < 1e-12, "pole switch reuses previous azimuth");
}

/* ---- 16. free-orbit: unclamped pole crossing, mode switch, presets, pose round-trip ---- */

{
  const handlers = {};
  const canvas = {
    addEventListener: (type, fn) => { handlers[type] = fn; },
    setPointerCapture() {},
    releasePointerCapture() {},
  };
  const camera = newCamera();
  const sched = syncScheduler(16);
  const orbit = createCadOrbit(camera, canvas, {
    scheduleFrame: sched.scheduleFrame,
    frameDelta: sched.frameDelta,
  });
  orbit.setMode("part");
  orbit.setPreset("front", { center: new THREE.Vector3(0, 0, 0), radius: 10 });
  // Front in part mode: dir = (0, 1, 0), up = (0, 0, 1).
  const posBeforeSwitch = camera.position.clone();
  const quatBeforeSwitch = camera.quaternion.clone();

  orbit.setNavigationMode("free-orbit");
  assert.equal(orbit.readout().navigationMode, "free-orbit", "navigationMode switches to free-orbit");
  assert.ok(camera.position.distanceTo(posBeforeSwitch) < 1e-6, "entering free-orbit does not jump position");
  assert.ok(camera.quaternion.angleTo(quatBeforeSwitch) < 1e-6, "entering free-orbit does not jump orientation");

  // Pointer drag vertically past the +Z north pole (dy > 0 pitches up past +Z).
  // Dragging dy = 300px -> 2.4 rad (> pi/2), so camera crosses over +Z and camera.up.z becomes negative!
  handlers.pointerdown({ pointerId: 1, button: 0, clientX: 200, clientY: 100 });
  handlers.pointermove({ pointerId: 1, button: 0, clientX: 200, clientY: 400 });
  handlers.pointerup({ pointerId: 1 });
  const roAfterDrag = orbit.readout();
  assert.ok(roAfterDrag.up[2] < -0.5, `free-orbit pointer drag crosses pole without clamping (up.z=${roAfterDrag.up[2]})`);
  assert.ok(roAfterDrag.dir[1] < -0.5, `free-orbit pointer drag reaches far side of pole (dir.y=${roAfterDrag.dir[1]})`);

  // Keyboard ArrowUp/ArrowDown also cross poles without clamping in free-orbit.
  const fire = (key, extra = {}) => {
    let prevented = false;
    handlers.keydown({ key, preventDefault: () => { prevented = true; }, ...extra });
    return prevented;
  };
  orbit.setPreset("front", { center: new THREE.Vector3(0, 0, 0), radius: 10 });
  assert.equal(orbit.readout().navigationMode, "free-orbit", "setPreset preserves free-orbit mode");
  // 12 steps * (pi/18) = 2*pi/3 (120 deg) > 90 deg -> crosses north pole cleanly.
  for (let i = 0; i < 12; i++) assert.equal(fire("ArrowUp"), true, "ArrowUp handled in free-orbit");
  const roAfterKeys = orbit.readout();
  assert.ok(roAfterKeys.up[2] < -0.4, `free-orbit ArrowUp crosses pole cleanly (up.z=${roAfterKeys.up[2]})`);
  assert.ok(Math.abs(new THREE.Vector3(...roAfterKeys.dir).dot(new THREE.Vector3(...roAfterKeys.up))) < 1e-6, "free-orbit dir and up stay orthogonal");

  // Horizontal arrow keys rotate around camera's local vertical axis.
  const dirBeforeYaw = new THREE.Vector3(...orbit.readout().dir);
  const upBeforeYaw = new THREE.Vector3(...orbit.readout().up);
  assert.equal(fire("ArrowLeft"), true, "ArrowLeft handled in free-orbit");
  assert.ok(new THREE.Vector3(...orbit.readout().dir).angleTo(dirBeforeYaw) > 0.1, "ArrowLeft orbits in free-orbit");
  vecClose(new THREE.Vector3(...orbit.readout().up), [upBeforeYaw.x, upBeforeYaw.y, upBeforeYaw.z], 1e-6, "ArrowLeft keeps local up axis");

  // pose() / setPose() round-trip in free-orbit restores exact camera position & up.
  const savedFree = JSON.parse(JSON.stringify(orbit.pose()));
  const freePosBefore = camera.position.toArray();
  const freeUpBefore = camera.up.toArray();
  orbit.setPreset("iso", { center: new THREE.Vector3(1, 2, 3), radius: 4 });
  orbit.setPose(savedFree);
  camera.position.toArray().forEach((v, i) => assert.ok(Math.abs(v - freePosBefore[i]) < 1e-6, "free-orbit setPose restores position"));
  camera.up.toArray().forEach((v, i) => assert.ok(Math.abs(v - freeUpBefore[i]) < 1e-6, "free-orbit setPose restores up"));

  // flipUp() in free-orbit inverts both upAxis and camera.up.
  const upBeforeFlip = new THREE.Vector3(...orbit.readout().up);
  const upAxisBeforeFlip = new THREE.Vector3(...orbit.readout().upAxis);
  orbit.flipUp();
  vecClose(new THREE.Vector3(...orbit.readout().up), [-upBeforeFlip.x, -upBeforeFlip.y, -upBeforeFlip.z], 1e-6, "flipUp in free-orbit inverts camera.up");
  vecClose(new THREE.Vector3(...orbit.readout().upAxis), [-upAxisBeforeFlip.x, -upAxisBeforeFlip.y, -upAxisBeforeFlip.z], 1e-6, "flipUp in free-orbit inverts upAxis");

  // Switching back to fixed-up while sitting exactly on a pole of upAxis must not NaN or snap wildly.
  orbit.setUpAxis("z");
  orbit.setPreset("top", { center: new THREE.Vector3(0, 0, 0), radius: 5 });
  // Part top has dir = (0,0,1), upAxis = (0,1,0). Put upAxis back to (0,0,1) while dir is near pole:
  orbit.setUpAxis("z");
  orbit.setNavigationMode("fixed-up");
  const roFixed = orbit.readout();
  assert.equal(roFixed.navigationMode, "fixed-up", "switches back to fixed-up");
  vecClose(new THREE.Vector3(...roFixed.upAxis), [0, 0, 1], EPS, "fixed-up keeps configured upAxis");
  vecClose(new THREE.Vector3(...roFixed.up), [0, 0, 1], EPS, "fixed-up levels camera.up to upAxis");
  assert.ok(roFixed.dir.every(Number.isFinite) && roFixed.up.every(Number.isFinite), "returning to fixed-up near pole stays finite");
  assert.ok(orbit.pose().pol >= 0.01 - 1e-12 && orbit.pose().pol <= Math.PI - 0.01 + 1e-12, "returning to fixed-up clamps pol");
}

console.log("test_viewer_cadviews: all checks passed");
