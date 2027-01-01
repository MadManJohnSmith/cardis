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
  DEFAULT_NAVIGATION_STYLE,
  NAVIGATION_PRESETS,
  VIEW_NAMES,
  catiaToWorld,
  computeComponents,
  createCadOrbit,
  easeInOut,
  formatUpAxisKey,
  modeUpAxis,
  normalizeUpVector,
  normalizeNavigationPreset,
  orthoFrustumForRadius,
  poseFromDirUp,
  reorderByComponents,
  resolveNavigationDragMode,
  resolvePreset,
  slerpUnit,
  syncOrthoCamera,
  upAxisBasisQuaternion,
} from "../site/viewer/cadviews.js";
import {
  NAVIGATION_STORAGE_KEY,
  loadNavigationStyle,
  normalizeNavigationStyle,
  saveNavigationStyle,
} from "../site/viewer/shortcuts.js";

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

/* ---- 15. up-axis selection, flip, mode override, and mid-flight cancel ---- */

{
  vecClose(normalizeUpVector("+z"), [0, 0, 1], EPS, "normalizeUpVector +z");
  vecClose(normalizeUpVector("-z"), [0, 0, -1], EPS, "normalizeUpVector -z");
  vecClose(normalizeUpVector("+y"), [0, 1, 0], EPS, "normalizeUpVector +y");
  vecClose(normalizeUpVector("-y"), [0, -1, 0], EPS, "normalizeUpVector -y");
  assert.equal(normalizeUpVector(null), null, "normalizeUpVector null");
  assert.equal(normalizeUpVector([0, 0, 0]), null, "normalizeUpVector zero vector");
  assert.equal(formatUpAxisKey([0, 0, 1]), "+z");
  assert.equal(formatUpAxisKey([0, 0, -1]), "-z");
  assert.equal(formatUpAxisKey([0, 1, 0]), "+y");
  assert.equal(formatUpAxisKey([0, -1, 0]), "-y");

  // upAxisBasisQuaternion aligns +Z to the target up axis with right-handed basis.
  for (const [key, expectedTop] of [
    ["+z", [0, 0, 1]],
    ["+y", [0, 1, 0]],
    ["-z", [0, 0, -1]],
    ["-y", [0, -1, 0]],
  ]) {
    const q = upAxisBasisQuaternion(key, "part");
    vecClose(new THREE.Vector3(0, 0, 1).applyQuaternion(q), expectedTop, EPS, `basis ${key} top`);
    const pTop = resolvePreset("top", "part", key);
    vecClose(pTop.dir, expectedTop, EPS, `resolvePreset top with ${key}`);
  }

  // Controller up-axis switching & flip, plus setMode override behavior.
  const camera = newCamera();
  const sched = syncScheduler(16);
  const orbit = createCadOrbit(camera, null, {
    scheduleFrame: sched.scheduleFrame,
    frameDelta: sched.frameDelta,
  });
  orbit.setMode("part");
  orbit.frame(new THREE.Vector3(0, 0, 0), 5);
  assert.equal(orbit.readout().orbitMode, "fixed", "defaults to fixed orbitMode");
  vecClose(new THREE.Vector3(...orbit.readout().upAxis), [0, 0, 1], EPS, "part default upAxis +Z");

  // Switching mode with no explicit override switches active upAxis to modeUpAxis(mode).
  orbit.setMode("assembly");
  vecClose(new THREE.Vector3(...orbit.readout().upAxis), [0, 1, 0], EPS, "assembly default upAxis +Y");
  orbit.setMode("part");
  vecClose(new THREE.Vector3(...orbit.readout().upAxis), [0, 0, 1], EPS, "back to part default +Z");

  // Explicit user override to +Y in part mode aligns presets and survives setMode().
  orbit.setUpAxis("+y");
  vecClose(new THREE.Vector3(...orbit.readout().upAxis), [0, 1, 0], EPS, "user override +Y");
  vecClose(camera.up, [0, 1, 0], EPS, "camera.up aligned to +Y");
  orbit.setPreset("top", { center: new THREE.Vector3(), radius: 4 });
  vecClose(new THREE.Vector3(...orbit.readout().dir), [0, 1, 0], EPS, "part +Y override top dir");
  orbit.setPreset("front", { center: new THREE.Vector3(), radius: 4 });
  vecClose(new THREE.Vector3(...orbit.readout().dir), [0, 0, -1], EPS, "part +Y override front dir");
  vecClose(new THREE.Vector3(...orbit.readout().up), [0, 1, 0], EPS, "part +Y override front up");

  // Flip up toggles +Y -> -Y -> +Y.
  orbit.flipUpAxis();
  vecClose(new THREE.Vector3(...orbit.readout().upAxis), [0, -1, 0], EPS, "flipUpAxis -> -Y");
  vecClose(camera.up, [0, -1, 0], EPS, "camera.up aligned to -Y");
  orbit.setPreset("top", { center: new THREE.Vector3(), radius: 4 });
  vecClose(new THREE.Vector3(...orbit.readout().dir), [0, -1, 0], EPS, "-Y override top dir");

  // Explicit override is honored across setMode().
  orbit.setMode("assembly");
  vecClose(new THREE.Vector3(...orbit.readout().upAxis), [0, -1, 0], EPS, "setMode honors explicit override");
  orbit.setUpAxis(null);
  vecClose(new THREE.Vector3(...orbit.readout().upAxis), [0, 1, 0], EPS, "setUpAxis(null) restores mode default");

  // Mid-flight preset tween is cancelled before rebasing on setUpAxis / flipUpAxis.
  const mSched = manualScheduler(28);
  const mCam = newCamera();
  const mOrbit = createCadOrbit(mCam, null, {
    scheduleFrame: mSched.scheduleFrame,
    frameDelta: mSched.frameDelta,
  });
  mOrbit.frame(new THREE.Vector3(), 10);
  mOrbit.setPreset("front", { center: new THREE.Vector3(), radius: 10 });
  assert.equal(mOrbit.readout().transitioning, true, "tween active");
  mSched.pump(3);
  mOrbit.setUpAxis("+y");
  assert.equal(mOrbit.readout().transitioning, false, "setUpAxis cancels active tween");
  vecClose(new THREE.Vector3(...mOrbit.readout().upAxis), [0, 1, 0], EPS, "setUpAxis rebased to +Y");
  mOrbit.setPreset("right", { center: new THREE.Vector3(), radius: 10 });
  assert.equal(mOrbit.readout().transitioning, true, "second tween active");
  mSched.pump(2);
  mOrbit.flipUpAxis();
  assert.equal(mOrbit.readout().transitioning, false, "flipUpAxis cancels active tween");
  vecClose(new THREE.Vector3(...mOrbit.readout().upAxis), [0, -1, 0], EPS, "flipUpAxis rebased to -Y");
}

/* ---- 16. free-orbit trackball drag, arrow keys over pole, fixed-up recovery ---- */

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
  orbit.setOrbitMode("free");
  assert.equal(orbit.readout().orbitMode, "free", "orbitMode switched to free");

  // Drag vertically past the +Z pole: camera.up.z becomes negative (inverted) without clamping.
  const pitchSteps = Math.ceil((Math.PI * 0.75) / 0.008); // ~135 deg over the pole
  handlers.pointerdown({ pointerId: 1, button: 0, clientX: 100, clientY: 100 });
  for (let i = 1; i <= 15; i++) {
    handlers.pointermove({ pointerId: 1, button: 0, clientX: 100, clientY: 100 + (pitchSteps * i) / 15 });
  }
  handlers.pointerup({ pointerId: 1, button: 0 });
  assert.ok(camera.up.z < -0.5, `free-orbit vertical drag crosses pole and inverts up (got up.z=${camera.up.z})`);

  // ArrowUp in free mode continues pitching unconstrained over poles.
  const upBeforeArrows = camera.up.clone();
  for (let i = 0; i < 18; i++) {
    handlers.keydown({ key: "ArrowUp", preventDefault() {} });
  }
  // 18 * (pi/18) = pi radians -> camera.up flips sign relative to before.
  assert.ok(camera.up.dot(upBeforeArrows) < -0.95, "ArrowUp in free mode pitches full 180 deg unconstrained");

  // pose() / setPose() round-trip in free mode preserves exact camera position & up.
  const posBeforePose = camera.position.clone();
  const upBeforePose = camera.up.clone();
  const savedFree = JSON.parse(JSON.stringify(orbit.pose()));
  orbit.setPose(savedFree);
  vecClose(camera.position, [posBeforePose.x, posBeforePose.y, posBeforePose.z], 1e-5, "free pose round-trip pos");
  vecClose(camera.up, [upBeforePose.x, upBeforePose.y, upBeforePose.z], 1e-5, "free pose round-trip up");

  // Returning to fixed mode near a pole preserves azimuth cleanly without NaN or jump.
  orbit.setOrbitMode("free");
  orbit.setPreset("top", { center: new THREE.Vector3(0, 0, 0), radius: 10 });
  const azBeforeReturn = orbit.pose().az;
  orbit.setOrbitMode("fixed");
  assert.equal(orbit.readout().orbitMode, "fixed", "returned to fixed orbitMode");
  assert.ok(Number.isFinite(orbit.pose().az) && Number.isFinite(orbit.pose().pol), "fixed pose finite after pole return");
  vecClose(camera.up, [0, 0, 1], EPS, "fixed mode restores active +Z up vector");
  assert.ok(Math.abs(orbit.pose().pol - 0.01) < 1e-6, "near-pole return clamps to PHI_MIN cleanly");
  assert.ok(Number.isFinite(azBeforeReturn), "prior azimuth was finite");
}

/* ---- 15. CAD mouse navigation presets, persistence, chords, touch ---- */

{
  // Preset catalog and persistence in shortcuts.js.
  assert.deepEqual(
    NAVIGATION_PRESETS,
    ["cardis", "catia", "solidworks", "unigraphics", "proengineer"],
    "all five CAD navigation presets exported",
  );
  assert.equal(DEFAULT_NAVIGATION_STYLE, "cardis", "default preset is cardis");
  assert.equal(normalizeNavigationPreset("catia"), "catia");
  assert.equal(normalizeNavigationPreset("unknown"), "cardis");
  assert.equal(normalizeNavigationStyle("solidworks"), "solidworks");
  assert.equal(normalizeNavigationStyle("bogus"), "cardis");

  const store = new Map();
  const mockStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => { store.set(k, String(v)); },
  };
  assert.equal(loadNavigationStyle(mockStorage), "cardis", "empty storage defaults to cardis");
  assert.equal(saveNavigationStyle("catia", mockStorage), "catia");
  assert.equal(store.get(NAVIGATION_STORAGE_KEY), "catia", "persisted under cardis-viewer-nav-style");
  assert.equal(loadNavigationStyle(mockStorage), "catia", "loads saved catia preset");
  assert.equal(saveNavigationStyle("invalid", mockStorage), "cardis", "invalid value normalizes to cardis");
  assert.equal(loadNavigationStyle(null), "cardis", "null storage falls back to cardis");

  const throwingStorage = {
    getItem() { throw new Error("SecurityError"); },
    setItem() { throw new Error("SecurityError"); },
  };
  assert.equal(loadNavigationStyle(throwingStorage), "cardis", "load survives storage error");
  assert.equal(saveNavigationStyle("proengineer", throwingStorage), "proengineer", "save survives storage error");

  // Pure matcher sanity checks.
  assert.equal(resolveNavigationDragMode("cardis", { buttons: 1 }), "orbit");
  assert.equal(resolveNavigationDragMode("cardis", { buttons: 1, shiftKey: true }), "pan");
  assert.equal(resolveNavigationDragMode("cardis", { buttons: 2 }), "pan");
  assert.equal(resolveNavigationDragMode("cardis", { buttons: 4 }), "pan");
  assert.equal(resolveNavigationDragMode("catia", { buttons: 1 }), null);
  assert.equal(resolveNavigationDragMode("catia", { buttons: 4 }), "pan");
  assert.equal(resolveNavigationDragMode("catia", { buttons: 5 }), "orbit");
  assert.equal(resolveNavigationDragMode("catia", { buttons: 6 }), "orbit");
  assert.equal(resolveNavigationDragMode("catia", { buttons: 4, ctrlKey: true }), "zoom");
  assert.equal(resolveNavigationDragMode("catia", { buttons: 4, catiaZoomLatched: true }), "zoom");
  assert.equal(resolveNavigationDragMode("solidworks", { buttons: 4 }), "orbit");
  assert.equal(resolveNavigationDragMode("solidworks", { buttons: 4, ctrlKey: true }), "pan");
  assert.equal(resolveNavigationDragMode("solidworks", { buttons: 4, shiftKey: true }), "zoom");
  assert.equal(resolveNavigationDragMode("unigraphics", { buttons: 4 }), "orbit");
  assert.equal(resolveNavigationDragMode("unigraphics", { buttons: 4, shiftKey: true }), "pan");
  assert.equal(resolveNavigationDragMode("unigraphics", { buttons: 6 }), "pan");
  assert.equal(resolveNavigationDragMode("unigraphics", { buttons: 4, ctrlKey: true }), "zoom");
  assert.equal(resolveNavigationDragMode("unigraphics", { buttons: 5 }), "zoom");
  assert.equal(resolveNavigationDragMode("proengineer", { buttons: 4 }), "orbit");
  assert.equal(resolveNavigationDragMode("proengineer", { buttons: 4, shiftKey: true }), "pan");
  assert.equal(resolveNavigationDragMode("proengineer", { buttons: 4, ctrlKey: true }), "zoom");

  // Controller integration with live switching and pointer capture tracking.
  const handlers = {};
  let captured = new Set();
  const canvas = {
    clientHeight: 400,
    addEventListener: (type, fn) => { handlers[type] = fn; },
    setPointerCapture(id) { captured.add(id); },
    releasePointerCapture(id) { captured.delete(id); },
  };
  const camera = new THREE.PerspectiveCamera(50, 1.5, 0.01, 1e7);
  const sched = syncScheduler(16);
  const orbit = createCadOrbit(camera, canvas, {
    navigationStyle: "catia",
    scheduleFrame: sched.scheduleFrame,
    frameDelta: sched.frameDelta,
  });
  orbit.setMode("part");
  orbit.setPreset("top", { center: new THREE.Vector3(0, 0, 0), radius: 10 });
  assert.equal(orbit.readout().navigationStyle, "catia", "initial navigationStyle reported in readout");

  // CATIA: bare left-drag does nothing (preserves selection).
  const poseBeforeLeft = orbit.pose();
  handlers.pointerdown({ pointerId: 1, button: 0, buttons: 1, clientX: 100, clientY: 100 });
  handlers.pointermove({ pointerId: 1, button: 0, buttons: 1, clientX: 150, clientY: 120 });
  handlers.pointerup({ pointerId: 1, button: 0, buttons: 0, clientX: 150, clientY: 120 });
  assert.deepEqual(orbit.pose(), poseBeforeLeft, "CATIA bare left-drag does not move camera");

  // CATIA: middle-drag pans.
  const target0 = new THREE.Vector3(...orbit.readout().target);
  const dir0 = orbit.readout().dir;
  handlers.pointerdown({ pointerId: 2, button: 1, buttons: 4, clientX: 100, clientY: 100 });
  handlers.pointermove({ pointerId: 2, button: 1, buttons: 4, clientX: 140, clientY: 120 });
  assert.notEqual(orbit.readout().target[0], target0.x, "CATIA middle-drag pans target");
  assert.deepEqual(orbit.readout().dir.map((v) => +v.toFixed(9)), dir0.map((v) => +v.toFixed(9)), "CATIA middle-drag keeps direction");

  // CATIA: pressing left while holding middle (buttons 4 -> 5) transitions to orbit without dropping capture.
  const azBeforeChord = orbit.pose().az;
  handlers.pointermove({ pointerId: 2, button: 0, buttons: 5, clientX: 140, clientY: 120 });
  handlers.pointermove({ pointerId: 2, button: 0, buttons: 5, clientX: 190, clientY: 140 });
  assert.notEqual(orbit.pose().az, azBeforeChord, "CATIA middle+left chord orbits");
  assert.equal(captured.has(2), true, "pointer capture kept during CATIA middle+left chord");

  // Releasing left via pointerup while middle stays held (buttons: 4) keeps pointer capture and returns to pan.
  const targetAfterOrbit = orbit.readout().target.slice();
  const azAfterOrbit = orbit.pose().az;
  handlers.pointerup({ pointerId: 2, button: 0, buttons: 4, clientX: 190, clientY: 140 });
  assert.equal(captured.has(2), true, "pointer capture preserved when releasing left while middle stays held");
  handlers.pointermove({ pointerId: 2, button: 1, buttons: 4, clientX: 210, clientY: 140 });
  assert.notEqual(orbit.readout().target[0], targetAfterOrbit[0], "CATIA returns to pan after releasing chord orbit");
  assert.equal(orbit.pose().az, azAfterOrbit, "returning to pan does not orbit");

  // CATIA: middle+right chord also orbits.
  handlers.pointermove({ pointerId: 2, button: 2, buttons: 6, clientX: 210, clientY: 140 });
  handlers.pointermove({ pointerId: 2, button: 2, buttons: 6, clientX: 250, clientY: 150 });
  assert.notEqual(orbit.pose().az, azAfterOrbit, "CATIA middle+right chord orbits");
  handlers.pointerup({ pointerId: 2, button: 1, buttons: 0, clientX: 250, clientY: 150 });
  assert.equal(captured.has(2), false, "pointer capture released when all buttons released");

  // CATIA: middle-hold + quick left click-release latches zoom drag.
  const rBeforeChordZoom = orbit.readout().radius;
  handlers.pointerdown({ pointerId: 3, button: 1, buttons: 4, clientX: 100, clientY: 100 });
  handlers.pointermove({ pointerId: 3, button: 0, buttons: 5, clientX: 100, clientY: 100 });
  handlers.pointermove({ pointerId: 3, button: 0, buttons: 4, clientX: 101, clientY: 100 });
  handlers.pointermove({ pointerId: 3, button: 1, buttons: 4, clientX: 101, clientY: 60 }); // drag up -> zoom in
  assert.ok(orbit.readout().radius < rBeforeChordZoom, "CATIA middle-hold+click drag up zooms in");
  handlers.pointerup({ pointerId: 3, button: 1, buttons: 0, clientX: 101, clientY: 60 });

  // CATIA: Ctrl+middle vertical drag zooms.
  const rBeforeCtrlZoom = orbit.readout().radius;
  handlers.pointerdown({ pointerId: 4, button: 1, buttons: 4, ctrlKey: true, clientX: 100, clientY: 100 });
  handlers.pointermove({ pointerId: 4, button: 1, buttons: 4, ctrlKey: true, clientX: 100, clientY: 150 }); // drag down -> zoom out
  assert.ok(orbit.readout().radius > rBeforeCtrlZoom, "CATIA Ctrl+middle drag down zooms out");
  handlers.pointerup({ pointerId: 4, button: 1, buttons: 0, ctrlKey: true, clientX: 100, clientY: 150 });

  // Touch gestures remain unchanged under CATIA preset.
  const azBeforeTouch = orbit.pose().az;
  handlers.pointerdown({ pointerId: 20, pointerType: "touch", button: 0, buttons: 1, clientX: 100, clientY: 100 });
  handlers.pointermove({ pointerId: 20, pointerType: "touch", button: 0, buttons: 1, clientX: 150, clientY: 110 });
  assert.notEqual(orbit.pose().az, azBeforeTouch, "single-finger touch still orbits in CATIA preset");
  const rBeforeTouchPinch = orbit.readout().radius;
  handlers.pointerdown({ pointerId: 21, pointerType: "touch", button: 0, buttons: 1, clientX: 250, clientY: 110 });
  handlers.pointermove({ pointerId: 21, pointerType: "touch", button: 0, buttons: 1, clientX: 350, clientY: 110 });
  assert.ok(orbit.readout().radius < rBeforeTouchPinch, "two-finger touch pinch still zooms in CATIA preset");
  handlers.pointerup({ pointerId: 20, pointerType: "touch" });
  handlers.pointerup({ pointerId: 21, pointerType: "touch" });

  // Live switch to SolidWorks: middle orbits, Ctrl+middle pans, Shift+middle zooms.
  assert.equal(orbit.setNavigationStyle("solidworks"), "solidworks");
  assert.equal(orbit.readout().navigationStyle, "solidworks");
  const azSw = orbit.pose().az;
  handlers.pointerdown({ pointerId: 5, button: 1, buttons: 4, clientX: 100, clientY: 100 });
  handlers.pointermove({ pointerId: 5, button: 1, buttons: 4, clientX: 140, clientY: 100 });
  handlers.pointerup({ pointerId: 5, button: 1, buttons: 0 });
  assert.notEqual(orbit.pose().az, azSw, "SolidWorks middle-drag orbits");

  const tSw = orbit.readout().target.slice();
  handlers.pointerdown({ pointerId: 6, button: 1, buttons: 4, ctrlKey: true, clientX: 100, clientY: 100 });
  handlers.pointermove({ pointerId: 6, button: 1, buttons: 4, ctrlKey: true, clientX: 140, clientY: 100 });
  handlers.pointerup({ pointerId: 6, button: 1, buttons: 0, ctrlKey: true });
  assert.notEqual(orbit.readout().target[0], tSw[0], "SolidWorks Ctrl+middle-drag pans");

  const rSw = orbit.readout().radius;
  handlers.pointerdown({ pointerId: 7, button: 1, buttons: 4, shiftKey: true, clientX: 100, clientY: 100 });
  handlers.pointermove({ pointerId: 7, button: 1, buttons: 4, shiftKey: true, clientX: 100, clientY: 60 });
  handlers.pointerup({ pointerId: 7, button: 1, buttons: 0, shiftKey: true });
  assert.ok(orbit.readout().radius < rSw, "SolidWorks Shift+middle-drag zooms");

  // Live switch to Unigraphics (NX): middle orbits, middle+right pans, middle+left zooms.
  assert.equal(orbit.setNavigationStyle("unigraphics"), "unigraphics");
  const tNx = orbit.readout().target.slice();
  handlers.pointerdown({ pointerId: 8, button: 1, buttons: 6, clientX: 100, clientY: 100 });
  handlers.pointermove({ pointerId: 8, button: 1, buttons: 6, clientX: 130, clientY: 100 });
  handlers.pointerup({ pointerId: 8, button: 1, buttons: 0 });
  assert.notEqual(orbit.readout().target[0], tNx[0], "Unigraphics middle+right pans");

  const rNx = orbit.readout().radius;
  handlers.pointerdown({ pointerId: 9, button: 1, buttons: 5, clientX: 100, clientY: 100 });
  handlers.pointermove({ pointerId: 9, button: 1, buttons: 5, clientX: 100, clientY: 140 });
  handlers.pointerup({ pointerId: 9, button: 1, buttons: 0 });
  assert.ok(orbit.readout().radius > rNx, "Unigraphics middle+left zooms");

  // Live switch to Pro/Engineer (Creo): middle orbits, Shift+middle pans, Ctrl+middle zooms.
  assert.equal(orbit.setNavigationStyle("proengineer"), "proengineer");
  const tProe = orbit.readout().target.slice();
  handlers.pointerdown({ pointerId: 10, button: 1, buttons: 4, shiftKey: true, clientX: 100, clientY: 100 });
  handlers.pointermove({ pointerId: 10, button: 1, buttons: 4, shiftKey: true, clientX: 130, clientY: 100 });
  handlers.pointerup({ pointerId: 10, button: 1, buttons: 0, shiftKey: true });
  assert.notEqual(orbit.readout().target[0], tProe[0], "Pro/Engineer Shift+middle pans");

  const rProe = orbit.readout().radius;
  handlers.pointerdown({ pointerId: 11, button: 1, buttons: 4, ctrlKey: true, clientX: 100, clientY: 100 });
  handlers.pointermove({ pointerId: 11, button: 1, buttons: 4, ctrlKey: true, clientX: 100, clientY: 60 });
  handlers.pointerup({ pointerId: 11, button: 1, buttons: 0, ctrlKey: true });
  assert.ok(orbit.readout().radius < rProe, "Pro/Engineer Ctrl+middle zooms");

  // Live switch back to CARDIS default: left-drag orbits again.
  assert.equal(orbit.setNavigationStyle("unknown-preset"), "cardis", "unknown preset falls back to cardis");
  assert.equal(orbit.readout().navigationStyle, "cardis");
  const azCardis = orbit.pose().az;
  handlers.pointerdown({ pointerId: 12, button: 0, buttons: 1, clientX: 100, clientY: 100 });
  handlers.pointermove({ pointerId: 12, button: 0, buttons: 1, clientX: 140, clientY: 100 });
  handlers.pointerup({ pointerId: 12, button: 0, buttons: 0 });
  assert.notEqual(orbit.pose().az, azCardis, "CARDIS left-drag orbits after switching back");
}

/* ---- 12. shouldHandleKey guard (reticle aim mode yields Arrows) -- */

{
  const listeners = new Map();
  const mockCanvas = {
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    getBoundingClientRect: () => ({ width: 640, height: 420 }),
    clientHeight: 420,
    height: 420,
  };
  let reticleAim = true;
  const cam = newCamera();
  const orbit = createCadOrbit(cam, mockCanvas, {
    shouldHandleKey: (ev) =>
      !(
        reticleAim &&
        (ev.key === "ArrowLeft" ||
          ev.key === "ArrowRight" ||
          ev.key === "ArrowUp" ||
          ev.key === "ArrowDown")
      ),
  });
  orbit.frame(new THREE.Vector3(0, 0, 0), 10);

  const fire = (key) => {
    let prevented = false;
    for (const fn of listeners.get("keydown") || []) {
      fn({ key, preventDefault() { prevented = true; } });
    }
    return prevented;
  };

  const before = orbit.pose();
  assert.equal(fire("ArrowLeft"), false, "ArrowLeft yielded when shouldHandleKey returns false");
  assert.deepEqual(orbit.pose(), before, "pose unchanged when ArrowLeft yielded");
  assert.equal(fire("+"), true, "zoom + still handled while Arrows are yielded");
  assert.ok(orbit.pose().radius < before.radius, "zoom + decreased radius");

  reticleAim = false;
  assert.equal(fire("ArrowLeft"), true, "ArrowLeft orbits again once guard returns true");
}

console.log("test_viewer_cadviews: all checks passed");
