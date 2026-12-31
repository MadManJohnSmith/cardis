/* W22 (2026-11-22, Bloque E18) — the standard CAD-view poses, the
   pose-based orbit controller that drives them, and the client-side
   mesh components behind the viewer's Bodies section.

   A node-testable pure module over the one pinned three.js module: no
   DOM at import time — createCadOrbit touches the canvas only through
   the pointer/wheel listeners it attaches, and the frame scheduler is
   injectable so tests pump transitions synchronously
   (tests/test_viewer_cadviews.mjs).

   createCadOrbit provides camera POSE control — view direction,
   screen-up, radius and target — with eased transitions between
   standard CAD-view presets alongside pointer drag orbit, wheel/pinch
   dolly, the 2.2x framing margin, the polar clamp, and the
   frame()/update()/setMode()/setPreset() controller surface.

   CAD view semantics: the presets are defined in CATIA's coordinate
   axes (Z up, Y depth) — isometric (1,1,1), front (+Y), top (+Z),
   right (+X) — and mapped per display mode: part mode shows the raw
   decoded coordinates (CATIA axes), assembly mode stands the root on
   the R_X(-pi/2) basis B (spec §5.2), CATIA (x, y, z) -> (x, z, -y).
   Screen-up per preset keeps CATIA's convention: iso/front/right carry
   Z up on screen; the top view carries CATIA +Y up on screen. */

import * as THREE from "./three.module.min.js";

export const VIEW_NAMES = ["iso", "front", "back", "top", "bottom", "left", "right"];

/* The default transition duration (ms) — short enough to read as a
   camera jump, long enough to see the rotation (CATIA's animation). */
export const VIEW_TRANSITION_MS = 280;

/* The framing margin (2.2x) used by frame() and setPreset() so the full
   model stays comfortably inside the viewport. */
export const FRAME_MARGIN = 2.2;

/* Polar angle clamp so the camera up vector never flips over the poles. */
const PHI_MIN = 0.01;
const PHI_MAX = Math.PI - 0.01;

/* The standard CATIA views, in CATIA's coordinate axes. */
export const CATIA_VIEW_PRESETS = {
  iso: { dir: [1, 1, 1], up: [0, 0, 1] },
  front: { dir: [0, 1, 0], up: [0, 0, 1] },
  back: { dir: [0, -1, 0], up: [0, 0, 1] },
  top: { dir: [0, 0, 1], up: [0, 1, 0] },
  bottom: { dir: [0, 0, -1], up: [0, -1, 0] },
  left: { dir: [-1, 0, 0], up: [0, 0, 1] },
  right: { dir: [1, 0, 0], up: [0, 0, 1] },
};

/* Compute orthographic frustum bounds matching the perspective camera's
   visible height at `radius` so toggling projection never jumps model scale. */
export function orthoFrustumForRadius(radius, fovDeg, aspect) {
  const r = Math.max(radius, 0.01);
  const halfH = r * Math.tan(THREE.MathUtils.degToRad(fovDeg * 0.5));
  const halfW = halfH * Math.max(aspect, 1e-6);
  return {
    left: -halfW,
    right: halfW,
    top: halfH,
    bottom: -halfH,
    width: halfW * 2,
    height: halfH * 2,
  };
}

/* Synchronize an OrthographicCamera's frustum and clipping depth to match a
   perspective view at `radius`. Near/far span symmetrically around the camera
   plane so zooming in close never clips the front of the model. */
export function syncOrthoCamera(orthoCamera, radius, fovDeg, aspect) {
  const f = orthoFrustumForRadius(radius, fovDeg, aspect);
  const depth = Math.max(Math.max(radius, 0.01) * 100, 100);
  orthoCamera.left = f.left;
  orthoCamera.right = f.right;
  orthoCamera.top = f.top;
  orthoCamera.bottom = f.bottom;
  orthoCamera.near = -depth;
  orthoCamera.far = depth;
  orthoCamera.updateProjectionMatrix();
  return f;
}

/* The per-mode world mapping. "part": the raw decoded coordinates ARE
   CATIA axes. "assembly": the root basis B = R_X(-pi/2) stands the
   model up, CATIA (x, y, z) -> world (x, z, -y). */
export function catiaToWorld(v, mode) {
  if (mode === "assembly") {
    return new THREE.Vector3(v[0], v[2], -v[1]);
  }
  return new THREE.Vector3(v[0], v[1], v[2]);
}

/* One preset, resolved for a display mode: { dir, up } in world space
   (unit direction from the model's center toward the camera). */
export function resolvePreset(name, mode) {
  const preset = CATIA_VIEW_PRESETS[name];
  if (!preset) throw new Error(`unknown CAD view: ${name}`);
  return {
    dir: catiaToWorld(preset.dir, mode).normalize(),
    up: catiaToWorld(preset.up, mode).normalize(),
  };
}

/* The per-mode default up axis (the drag-orbit's turntable axis). */
export function modeUpAxis(mode) {
  return mode === "assembly"
    ? new THREE.Vector3(0, 1, 0) // B stands CATIA Z onto world Y
    : new THREE.Vector3(0, 0, 1); // raw coordinates: CATIA Z up
}

/* Pose <-> spherical conversion. A pose is { dir, up }: the direction
   target->camera and the screen-up. The spherical form is { az, pol,
   upAxis } around the up axis: pol measured from upAxis, az around it,
   measured from the reference horizontal H built below. The conversion
   is exact for dir not parallel to up (the CAD views never are: the
   top view's dir is perpendicular to its own screen-up). At the poles
   (dir parallel to upAxis) the azimuth is undefined — the previous az
   is kept so a pole-to-pole resume never rolls randomly. */
export function poseFromDirUp(dir, up, prevAz = 0) {
  const u = up.clone().normalize();
  // The reference horizontal H: the least-parallel world axis of u,
  // orthogonalized against u — deterministic for any u, degenerate
  // only when u is exactly halfway between two axes (impossible for
  // the axis-aligned CATIA ups).
  const axes = [
    new THREE.Vector3(1, 0, 0),
    new THREE.Vector3(0, 1, 0),
    new THREE.Vector3(0, 0, 1),
  ];
  let best = axes[0];
  for (const axis of axes) {
    if (Math.abs(axis.dot(u)) < Math.abs(best.dot(u))) best = axis;
  }
  const h = best.clone().addScaledVector(u, -best.dot(u)).normalize();
  const b = new THREE.Vector3().crossVectors(u, h);
  const pol = Math.acos(Math.min(1, Math.max(-1, dir.clone().normalize().dot(u))));
  const az = Math.sin(pol) < 1e-6 ? prevAz : Math.atan2(dir.dot(b), dir.dot(h));
  return { az, pol, upAxis: u };
}

/* Vector slerp (rotation between two unit vectors, shortest arc):
   used for the screen-up interpolation during a transition. The
   degenerate cases — parallel and antipodal inputs — fall back to a
   nlerp (an antipodal pair's rotation axis is undefined, so the
   fallback picks the least-parallel world axis as the swing plane;
   no preset pair among the shipped views hits it). */
export function slerpUnit(a, b, t) {
  const out = new THREE.Vector3();
  const dot = Math.min(1, Math.max(-1, a.dot(b)));
  const angle = Math.acos(dot);
  const sinAngle = Math.sin(angle);
  if (sinAngle < 1e-6) {
    out.copy(a).lerp(b, t);
    if (out.lengthSq() < 1e-12) {
      // Antipodal at the midpoint: swing through the least-parallel axis.
      const axes = [
        new THREE.Vector3(1, 0, 0),
        new THREE.Vector3(0, 1, 0),
        new THREE.Vector3(0, 0, 1),
      ];
      let best = axes[0];
      for (const axis of axes) {
        if (Math.abs(axis.dot(a)) < Math.abs(best.dot(a))) best = axis;
      }
      out.copy(best).addScaledVector(a, -best.dot(a));
    }
    return out.normalize();
  }
  const sa = Math.sin((1 - t) * angle) / sinAngle;
  const sb = Math.sin(t * angle) / sinAngle;
  out.copy(a).multiplyScalar(sa).addScaledVector(b, sb).normalize();
  return out;
}

/* The eased fraction (easeInOutQuad) the transitions run on. */
export function easeInOut(t) {
  return t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
}

/* The default frame scheduler: rAF in the browser, setTimeout in node. */
function defaultScheduleFrame(cb) {
  if (typeof requestAnimationFrame === "function") {
    requestAnimationFrame(cb);
  } else {
    setTimeout(cb, 0);
  }
}

/* The client-side mesh components: connected triangle groups over the
   SHARED VERTEX indices of the decoded mesh (two triangles belong to
   the same component when they share a vertex index). This is a
   VISUAL grouping computed in the viewer — never a decoded CATIA body
   boundary: the export contract carries one merged pool and the
   parser is untouched. Labeled honestly in the UI.

   Union-find with path halving + union by size, chunked: the caller
   yields between chunks (requestAnimationFrame in the browser) so a
   Dodge-scale mesh (2.5M triangles) never blocks the main thread in
   one go. Returns { count, labels, counts }: the per-triangle
   component label (compact ids in first-seen order) and the per-
   component triangle count. */
export async function computeComponents(vertexCount, triangles, opts = {}) {
  const chunk = opts.chunk || 250000;
  const yieldFrame = opts.yieldFrame || defaultScheduleFrame;
  const triCount = Math.floor(triangles.length / 3);
  const parent = new Int32Array(vertexCount);
  for (let i = 0; i < vertexCount; i++) parent[i] = i;
  const size = new Uint32Array(vertexCount).fill(1);

  const find = (x) => {
    while (parent[x] !== x) {
      parent[x] = parent[parent[x]]; // path halving
      x = parent[x];
    }
    return x;
  };
  const union = (a, b) => {
    let ra = find(a);
    let rb = find(b);
    if (ra === rb) return;
    if (size[ra] < size[rb]) {
      const swap = ra;
      ra = rb;
      rb = swap;
    }
    parent[rb] = ra;
    size[ra] += size[rb];
  };

  let done = 0;
  while (done < triCount) {
    const end = Math.min(done + chunk, triCount);
    for (let t = done; t < end; t++) {
      const a = triangles[t * 3];
      const b = triangles[t * 3 + 1];
      const c = triangles[t * 3 + 2];
      union(a, b);
      union(b, c);
    }
    done = end;
    if (done < triCount) {
      await new Promise(yieldFrame);
    }
  }

  // Compact the roots into first-seen component ids.
  const labels = new Int32Array(triCount);
  const rootIds = new Map();
  const countsList = [];
  for (let t = 0; t < triCount; t++) {
    const root = find(triangles[t * 3]);
    let id = rootIds.get(root);
    if (id === undefined) {
      id = countsList.length;
      rootIds.set(root, id);
      countsList.push(0);
    }
    labels[t] = id;
    countsList[id] += 1;
  }
  return {
    count: countsList.length,
    labels,
    counts: new Uint32Array(countsList),
  };
}

/* Reorder the mesh's triangle index buffer by component (stable within
   each component: the original triangle order is kept), so each
   component renders as its own draw range over the same geometry.
   Returns { index, ranges } — the ranges are { start, count } in
   INDICES (3 per triangle), ready for BufferGeometry.setDrawRange. */
export function reorderByComponents(triangles, labels, compCount) {
  const triCount = labels.length;
  const starts = new Uint32Array(compCount);
  for (let t = 0; t < triCount; t++) starts[labels[t]] += 1;
  let total = 0;
  for (let k = 0; k < compCount; k++) {
    const n = starts[k];
    starts[k] = total;
    total += n;
  }
  const index = new Uint32Array(triangles.length);
  const cursor = new Uint32Array(compCount);
  for (let t = 0; t < triCount; t++) {
    const k = labels[t];
    const pos = starts[k] + cursor[k];
    cursor[k] += 1;
    index[pos * 3] = triangles[t * 3];
    index[pos * 3 + 1] = triangles[t * 3 + 1];
    index[pos * 3 + 2] = triangles[t * 3 + 2];
  }
  const ranges = [];
  for (let k = 0; k < compCount; k++) {
    const count = cursor[k];
    ranges.push({ start: starts[k] * 3, count: count * 3, triangles: count });
  }
  return { index, ranges };
}

/* The pose-based orbit controller: drag orbit, screen-space pan,
   wheel/pinch dolly, pointer capture, ortho sync, and standard
   CAD-view presets with eased camera transitions. */
export function createCadOrbit(initialCamera, canvas, opts = {}) {
  const scheduleFrame = opts.scheduleFrame || defaultScheduleFrame;
  const transitionMs = opts.transitionMs === undefined ? VIEW_TRANSITION_MS : opts.transitionMs;
  const onChange = typeof opts.onChange === "function" ? opts.onChange : () => {};
  let camera = initialCamera;
  let fov = initialCamera && initialCamera.isPerspectiveCamera
    ? initialCamera.fov
    : (opts.fov || 50);
  let aspect = initialCamera && initialCamera.isPerspectiveCamera
    ? initialCamera.aspect
    : (opts.aspect || 1);

  const state = {
    mode: "part",
    navigationMode: opts.navigationMode === "free-orbit" ? "free-orbit" : "fixed-up", // "fixed-up" | "free-orbit"
    target: new THREE.Vector3(0, 0, 0),
    radius: 10,
    az: Math.PI * 0.25,
    pol: 0.9553166, // atan(sqrt(2)) off the up axis: the CATIA iso elevation
    upAxis: modeUpAxis("part"),
    freeDir: new THREE.Vector3(),
    freeUp: new THREE.Vector3(),
    dragging: false,
    dragMode: null, // "orbit" | "pan" | null
    lastX: 0,
    lastY: 0,
    // The scripted-check surface for the current view preset.
    currentView: null,
    transitioning: false,
  };

  // The transition record (null when idle). The tween drives the
  // camera's quaternion + position directly; lookAt is not called
  // mid-flight. Cancelling re-bases the spherical state from the
  // exact mid-flight camera pose, so a user drag never snaps.
  let transition = null;

  function basis() {
    const u = state.upAxis;
    const axes = [
      new THREE.Vector3(1, 0, 0),
      new THREE.Vector3(0, 1, 0),
      new THREE.Vector3(0, 0, 1),
    ];
    let best = axes[0];
    for (const axis of axes) {
      if (Math.abs(axis.dot(u)) < Math.abs(best.dot(u))) best = axis;
    }
    const h = best.clone().addScaledVector(u, -best.dot(u)).normalize();
    const b = new THREE.Vector3().crossVectors(u, h);
    return { u, h, b };
  }

  function sphericalDir(pol = state.pol, az = state.az) {
    const { u, h, b } = basis();
    const clampedPol = Math.min(Math.max(pol, PHI_MIN), PHI_MAX);
    const sinPol = Math.sin(clampedPol);
    return new THREE.Vector3()
      .addScaledVector(u, Math.cos(clampedPol))
      .addScaledVector(h, sinPol * Math.cos(az))
      .addScaledVector(b, sinPol * Math.sin(az))
      .normalize();
  }

  function orthogonalUp(dir, refUp) {
    const ortho = refUp.clone().addScaledVector(dir, -refUp.dot(dir));
    if (ortho.lengthSq() > 1e-12) return ortho.normalize();
    const { h } = basis();
    const fallback = h.clone().addScaledVector(dir, -h.dot(dir));
    if (fallback.lengthSq() > 1e-12) return fallback.normalize();
    const axes = [
      new THREE.Vector3(1, 0, 0),
      new THREE.Vector3(0, 1, 0),
      new THREE.Vector3(0, 0, 1),
    ];
    let best = axes[0];
    for (const axis of axes) {
      if (Math.abs(axis.dot(dir)) < Math.abs(best.dot(dir))) best = axis;
    }
    return best.clone().addScaledVector(dir, -best.dot(dir)).normalize();
  }

  function syncFreeFromSpherical() {
    const dir = sphericalDir();
    state.freeDir.copy(dir);
    state.freeUp.copy(orthogonalUp(dir, state.upAxis));
  }

  function syncFreeFromCamera() {
    const offset = camera.position.clone().sub(state.target);
    if (offset.lengthSq() <= 1e-12) {
      syncFreeFromSpherical();
      return;
    }
    state.freeDir.copy(offset.normalize());
    const camUp = new THREE.Vector3(0, 1, 0).applyQuaternion(camera.quaternion);
    if (camUp.lengthSq() > 1e-12) {
      state.freeUp.copy(orthogonalUp(state.freeDir, camUp));
    } else {
      state.freeUp.copy(orthogonalUp(state.freeDir, state.upAxis));
    }
  }

  function currentDir() {
    if (state.navigationMode === "free-orbit" && state.freeDir.lengthSq() > 1e-12) {
      return state.freeDir.clone().normalize();
    }
    return sphericalDir();
  }

  function rotateFreeOrbit(dAz, dPol) {
    if (state.freeDir.lengthSq() <= 1e-12 || state.freeUp.lengthSq() <= 1e-12) {
      syncFreeFromSpherical();
    }
    if (dAz !== 0) {
      const qYaw = new THREE.Quaternion().setFromAxisAngle(state.freeUp, dAz);
      state.freeDir.applyQuaternion(qYaw);
    }
    if (dPol !== 0) {
      const right = new THREE.Vector3().crossVectors(state.freeUp, state.freeDir).normalize();
      const qPitch = new THREE.Quaternion().setFromAxisAngle(right, dPol);
      state.freeDir.applyQuaternion(qPitch);
      state.freeUp.applyQuaternion(qPitch);
    }
    state.freeDir.normalize();
    state.freeUp.copy(orthogonalUp(state.freeDir, state.freeUp));
  }

  syncFreeFromSpherical();

  function syncProjection(r = state.radius) {
    if (camera.isOrthographicCamera) {
      syncOrthoCamera(camera, r, fov, aspect);
    }
  }

  function apply() {
    if (state.navigationMode === "free-orbit") {
      if (state.freeDir.lengthSq() <= 1e-12 || state.freeUp.lengthSq() <= 1e-12) {
        syncFreeFromSpherical();
      }
      camera.position.copy(state.target).addScaledVector(state.freeDir, state.radius);
      camera.up.copy(state.freeUp);
      camera.lookAt(state.target);
      syncProjection(state.radius);
      onChange();
      return;
    }
    state.pol = Math.min(Math.max(state.pol, PHI_MIN), PHI_MAX);
    const { u, h, b } = basis();
    const sinPol = Math.sin(state.pol);
    camera.position
      .set(0, 0, 0)
      .addScaledVector(u, state.radius * Math.cos(state.pol))
      .addScaledVector(h, state.radius * sinPol * Math.cos(state.az))
      .addScaledVector(b, state.radius * sinPol * Math.sin(state.az))
      .add(state.target);
    camera.up.copy(u);
    camera.lookAt(state.target);
    syncFreeFromCamera();
    syncProjection(state.radius);
    onChange();
  }

  function getViewportHeight(explicitHeight) {
    if (explicitHeight > 0) return explicitHeight;
    if (canvas) {
      if (canvas.clientHeight > 0) return canvas.clientHeight;
      if (typeof canvas.getBoundingClientRect === "function") {
        const h = canvas.getBoundingClientRect().height;
        if (h > 0) return h;
      }
      if (canvas.height > 0) return canvas.height;
    }
    return 420;
  }

  /* Translate state.target in camera screen space so 1 pixel of drag moves
     geometry by 1 pixel at the target plane in both perspective and ortho. */
  function pan(dx, dy, viewportHeight) {
    if (dx === 0 && dy === 0) return;
    const vh = getViewportHeight(viewportHeight);
    const viewHeight = camera.isOrthographicCamera
      ? (camera.top - camera.bottom) / (camera.zoom || 1)
      : 2 * Math.max(state.radius, 0.01) * Math.tan(THREE.MathUtils.degToRad((camera.fov || fov) * 0.5));
    const worldPerPixel = viewHeight / vh;
    const camRight = new THREE.Vector3(1, 0, 0).applyQuaternion(camera.quaternion);
    const camUp = new THREE.Vector3(0, 1, 0).applyQuaternion(camera.quaternion);
    state.target.addScaledVector(camRight, -dx * worldPerPixel);
    state.target.addScaledVector(camUp, dy * worldPerPixel);
  }

  function setAspect(nextAspect) {
    if (nextAspect > 0) {
      aspect = nextAspect;
      if (camera.isPerspectiveCamera) {
        camera.aspect = aspect;
        camera.updateProjectionMatrix();
      } else if (camera.isOrthographicCamera) {
        syncProjection(transition ? transition.radius : state.radius);
      }
    }
  }

  function setCamera(nextCamera, camOpts = {}) {
    if (!nextCamera) return;
    if (camOpts.fov > 0) fov = camOpts.fov;
    else if (nextCamera.isPerspectiveCamera && nextCamera.fov > 0) fov = nextCamera.fov;
    if (camOpts.aspect > 0) aspect = camOpts.aspect;
    else if (nextCamera.isPerspectiveCamera && nextCamera.aspect > 0) aspect = nextCamera.aspect;
    if (transition) {
      nextCamera.position.copy(camera.position);
      nextCamera.quaternion.copy(camera.quaternion);
      nextCamera.up.copy(camera.up);
      camera = nextCamera;
      if (camera.isPerspectiveCamera) {
        camera.aspect = aspect;
        camera.updateProjectionMatrix();
      } else {
        syncProjection(transition.radius);
      }
      onChange();
      return;
    }
    camera = nextCamera;
    if (camera.isPerspectiveCamera) {
      camera.aspect = aspect;
      camera.updateProjectionMatrix();
    }
    apply();
  }

  /* Re-base the spherical and free-orbit state from an exact camera pose
     (used when a transition is cancelled mid-flight and on preset completion). */
  function rebaseFromPose(dir, up, target, radius) {
    const d = dir.clone().normalize();
    const u = up.clone().normalize();
    const pose = poseFromDirUp(d, u, state.az);
    state.az = pose.az;
    state.pol = Math.min(Math.max(pose.pol, PHI_MIN), PHI_MAX);
    state.upAxis.copy(pose.upAxis);
    state.freeDir.copy(d);
    state.freeUp.copy(orthogonalUp(d, u));
    state.target.copy(target);
    state.radius = Math.max(radius, 0.01);
  }

  function cancelTransition() {
    if (!transition) return;
    const tr = transition;
    transition = null;
    state.transitioning = false;
    // The exact mid-flight pose: the tween's lerped target/radius and
    // the camera's current orientation.
    const dir = camera.position.clone().sub(tr.target).normalize();
    if (state.navigationMode === "free-orbit") {
      const camUp = new THREE.Vector3(0, 1, 0).applyQuaternion(camera.quaternion);
      const savedUpAxis = state.upAxis.clone();
      rebaseFromPose(dir, camUp.lengthSq() > 1e-12 ? camUp : camera.up, tr.target, tr.radius);
      state.upAxis.copy(savedUpAxis);
    } else {
      rebaseFromPose(dir, camera.up, tr.target, tr.radius);
    }
    apply();
  }

  function step() {
    if (!transition) return;
    const tr = transition;
    tr.elapsed += tr.frameDelta();
    const t = Math.min(tr.elapsed / transitionMs, 1);
    const e = easeInOut(t);
    tr.q.copy(tr.q0).slerp(tr.q1, e);
    tr.target.lerpVectors(tr.target0, tr.target1, e);
    const r = Math.exp((1 - e) * Math.log(tr.r0) + e * Math.log(tr.r1));
    camera.up.copy(slerpUnit(tr.u0, tr.u1, e));
    const w = new THREE.Vector3(0, 0, -1).applyQuaternion(tr.q);
    camera.quaternion.copy(tr.q);
    camera.position.copy(tr.target).addScaledVector(w, -r);
    tr.radius = r;
    syncProjection(r);
    if (t >= 1) {
      transition = null;
      state.transitioning = false;
      state.currentView = tr.name;
      rebaseFromPose(tr.dir1, tr.u1, tr.target1, tr.r1);
      apply();
      if (tr.onDone) tr.onDone();
      return;
    }
    onChange();
    scheduleFrame(step);
  }

  /* The standard-view entry: frame the given bounds (center + fitting
     radius, the same 2.2x margin as frame()) and ease the camera into
     the named CATIA view for the current display mode. Camera-only
     work per frame — never a geometry pass, whatever the mesh size. */
  function setPreset(name, fit, onDone = null) {
    const { dir: dir1, up: up1 } = resolvePreset(name, state.mode);
    const r1 = Math.max(fit.radius * FRAME_MARGIN, 0.01);
    const target1 = new THREE.Vector3(fit.center.x, fit.center.y, fit.center.z);
    const eye1 = target1.clone().addScaledVector(dir1, r1);
    const q1 = new THREE.Quaternion().setFromRotationMatrix(
      new THREE.Matrix4().lookAt(eye1, target1, up1),
    );
    cancelTransition();
    const q0 = camera.quaternion.clone();
    const u0 = camera.up.clone().normalize();
    transition = {
      name,
      q0,
      q1,
      u0,
      u1: up1.clone(),
      target0: state.target.clone(),
      target1,
      r0: Math.max(state.radius, 0.01),
      r1,
      dir1,
      q: new THREE.Quaternion(),
      target: state.target.clone(),
      radius: state.radius,
      elapsed: 0,
      frameDelta: () => (opts.frameDelta === undefined ? 16.7 : opts.frameDelta),
      onDone,
    };
    state.transitioning = true;
    state.currentView = name;
    step();
  }

  /* Framing surface used by AssemblyScene's frameCamera() and
     frameInstance(): frame() keeps the current angles and refits
     target + radius with FRAME_MARGIN. */
  function frame(center, radius) {
    cancelTransition();
    state.target.copy(center);
    state.radius = Math.max(radius * FRAME_MARGIN, 0.01);
    apply();
  }

  function setMode(mode) {
    state.mode = mode === "assembly" ? "assembly" : "part";
    state.upAxis.copy(modeUpAxis(state.mode));
    if (state.navigationMode === "fixed-up") {
      syncFreeFromSpherical();
    }
  }

  function resolveUpAxisVector(axis) {
    if (typeof axis === "string") {
      const key = axis.trim().toLowerCase();
      if (key === "y" || key === "+y") return new THREE.Vector3(0, 1, 0);
      if (key === "-y") return new THREE.Vector3(0, -1, 0);
      if (key === "z" || key === "+z") return new THREE.Vector3(0, 0, 1);
      if (key === "-z") return new THREE.Vector3(0, 0, -1);
      if (key === "x" || key === "+x") return new THREE.Vector3(1, 0, 0);
      if (key === "-x") return new THREE.Vector3(-1, 0, 0);
      throw new Error(`unknown up axis: ${axis}`);
    }
    if (Array.isArray(axis) && axis.length >= 3) {
      const v = new THREE.Vector3(axis[0], axis[1], axis[2]);
      if (v.lengthSq() > 1e-12) return v.normalize();
    } else if (axis && typeof axis.x === "number" && typeof axis.y === "number" && typeof axis.z === "number") {
      const v = new THREE.Vector3(axis.x, axis.y, axis.z);
      if (v.lengthSq() > 1e-12) return v.normalize();
    }
    throw new Error(`invalid up axis: ${axis}`);
  }

  function setUpAxis(axis) {
    const nextUp = resolveUpAxisVector(axis);
    cancelTransition();
    const dir = currentDir();
    const pose = poseFromDirUp(dir, nextUp, state.az);
    state.az = pose.az;
    state.pol = Math.min(Math.max(pose.pol, PHI_MIN), PHI_MAX);
    state.upAxis.copy(pose.upAxis);
    state.currentView = null;
    if (state.navigationMode === "free-orbit") {
      const nextDir = sphericalDir(state.pol, state.az);
      state.freeDir.copy(nextDir);
      state.freeUp.copy(orthogonalUp(nextDir, state.upAxis));
    }
    apply();
  }

  function flipUp() {
    cancelTransition();
    const dir = currentDir();
    const nextUp = state.upAxis.clone().negate().normalize();
    const pose = poseFromDirUp(dir, nextUp, state.az);
    state.az = pose.az;
    state.pol = Math.min(Math.max(pose.pol, PHI_MIN), PHI_MAX);
    state.upAxis.copy(pose.upAxis);
    state.currentView = null;
    if (state.navigationMode === "free-orbit") {
      state.freeUp.negate();
      state.freeUp.copy(orthogonalUp(state.freeDir, state.freeUp));
    }
    apply();
  }

  function setNavigationMode(mode) {
    const next = mode === "free-orbit" ? "free-orbit" : "fixed-up";
    if (next === state.navigationMode) return;
    cancelTransition();
    if (next === "free-orbit") {
      syncFreeFromCamera();
      state.navigationMode = "free-orbit";
      apply();
      return;
    }
    // Returning from free-orbit to fixed-up: rebase spherical angles onto
    // state.upAxis and clamp pol to avoid NaN or sudden roll near poles.
    const dir = currentDir();
    const pose = poseFromDirUp(dir, state.upAxis, state.az);
    state.az = pose.az;
    state.pol = Math.min(Math.max(pose.pol, PHI_MIN), PHI_MAX);
    state.navigationMode = "fixed-up";
    apply();
  }

  /* --- user interaction (drag orbit, wheel and pinch dolly) ------- */

  if (canvas) {
    // One pointer orbits (or pans on right/middle/Shift+left drag);
    // two pointers pan via midpoint delta and dolly via finger spread.
    const pointers = new Map();
    let pinch = 0;
    let mid = null;
    const spread = () => {
      const [a, b] = [...pointers.values()];
      return Math.hypot(a.x - b.x, a.y - b.y);
    };
    const midpoint = () => {
      const [a, b] = [...pointers.values()];
      return { x: (a.x + b.x) * 0.5, y: (a.y + b.y) * 0.5 };
    };
    canvas.addEventListener("contextmenu", (ev) => {
      if (typeof ev.preventDefault === "function") ev.preventDefault();
    });
    canvas.addEventListener("pointerdown", (ev) => {
      cancelTransition();
      if (ev.button === 1 && typeof ev.preventDefault === "function") ev.preventDefault();
      pointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
      canvas.setPointerCapture(ev.pointerId);
      if (pointers.size === 2) {
        state.dragging = false;
        state.dragMode = null;
        pinch = spread();
        mid = midpoint();
        return;
      }
      state.dragging = pointers.size === 1;
      state.dragMode = state.dragging
        ? (ev.button === 2 || ev.button === 1 || Boolean(ev.shiftKey) ? "pan" : "orbit")
        : null;
      state.lastX = ev.clientX;
      state.lastY = ev.clientY;
    });
    canvas.addEventListener("pointermove", (ev) => {
      if (pointers.has(ev.pointerId)) pointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
      if (pointers.size === 2) {
        const now = spread();
        const nowMid = midpoint();
        let changed = false;
        if (pinch > 0 && now > 0) {
          state.radius = Math.min(Math.max(state.radius * (pinch / now), 0.01), 1e7);
          changed = true;
        }
        if (mid) {
          const mdx = nowMid.x - mid.x;
          const mdy = nowMid.y - mid.y;
          if (mdx !== 0 || mdy !== 0) {
            pan(mdx, mdy);
            changed = true;
          }
        }
        pinch = now;
        mid = nowMid;
        if (changed) apply();
        return;
      }
      if (!state.dragging) return;
      const dx = ev.clientX - state.lastX;
      const dy = ev.clientY - state.lastY;
      state.lastX = ev.clientX;
      state.lastY = ev.clientY;
      if (state.dragMode === "pan") {
        pan(dx, dy);
        apply();
        return;
      }
      if (state.navigationMode === "free-orbit") {
        rotateFreeOrbit(-dx * 0.008, -dy * 0.008);
      } else {
        const TWO_PI = Math.PI * 2;
        state.az = (state.az - dx * 0.008) % TWO_PI;
        state.pol = Math.min(Math.max(state.pol - dy * 0.008, PHI_MIN), PHI_MAX);
      }
      apply();
    });
    const endDrag = (ev) => {
      pointers.delete(ev.pointerId);
      pinch = 0;
      mid = null;
      state.dragging = false;
      state.dragMode = null;
      if (pointers.size === 1) {
        // The finger left on the screen carries on orbiting from where it is.
        const [rest] = pointers.values();
        state.dragging = true;
        state.dragMode = "orbit";
        state.lastX = rest.x;
        state.lastY = rest.y;
      }
      if (ev.pointerId !== undefined) {
        try {
          canvas.releasePointerCapture(ev.pointerId);
        } catch {
          /* already released */
        }
      }
    };
    canvas.addEventListener("pointerup", endDrag);
    canvas.addEventListener("pointercancel", endDrag);
    canvas.addEventListener(
      "wheel",
      (ev) => {
        ev.preventDefault();
        cancelTransition();
        const factor = Math.exp(ev.deltaY * 0.0012);
        state.radius = Math.min(Math.max(state.radius * factor, 0.01), 1e7);
        apply();
      },
      { passive: false },
    );
    canvas.addEventListener("keydown", (ev) => {
      if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
      const TWO_PI = Math.PI * 2;
      const step = ev.shiftKey ? Math.PI / 72 : Math.PI / 18;
      const zoomFactor = ev.shiftKey ? 1.04 : 1.15;
      switch (ev.key) {
        case "ArrowLeft":
          cancelTransition();
          if (state.navigationMode === "free-orbit") rotateFreeOrbit(step, 0);
          else state.az = (state.az + step) % TWO_PI;
          break;
        case "ArrowRight":
          cancelTransition();
          if (state.navigationMode === "free-orbit") rotateFreeOrbit(-step, 0);
          else state.az = (state.az - step) % TWO_PI;
          break;
        case "ArrowUp":
          cancelTransition();
          if (state.navigationMode === "free-orbit") rotateFreeOrbit(0, -step);
          else state.pol = Math.min(Math.max(state.pol - step, PHI_MIN), PHI_MAX);
          break;
        case "ArrowDown":
          cancelTransition();
          if (state.navigationMode === "free-orbit") rotateFreeOrbit(0, step);
          else state.pol = Math.min(Math.max(state.pol + step, PHI_MIN), PHI_MAX);
          break;
        case "+":
        case "=":
          cancelTransition();
          state.radius = Math.min(Math.max(state.radius / zoomFactor, 0.01), 1e7);
          break;
        case "-":
        case "_":
          cancelTransition();
          state.radius = Math.min(Math.max(state.radius * zoomFactor, 0.01), 1e7);
          break;
        default:
          return;
      }
      if (typeof ev.preventDefault === "function") ev.preventDefault();
      apply();
    });
  }

  return {
    frame,
    update: apply,
    pan(dx, dy, viewportHeight) {
      cancelTransition();
      pan(dx, dy, viewportHeight);
      apply();
    },
    setAspect,
    setCamera,
    setMode,
    setUpAxis,
    flipUp,
    setNavigationMode,
    setPreset,
    /* The orbit pose as plain numbers, for a link that reopens this view. */
    pose() {
      if (state.navigationMode === "free-orbit") {
        const encoded = poseFromDirUp(state.freeDir, state.freeUp, state.az);
        const u = encoded.upAxis;
        return {
          az: encoded.az,
          pol: encoded.pol,
          radius: state.radius,
          target: [state.target.x, state.target.y, state.target.z],
          up: [u.x, u.y, u.z],
        };
      }
      const u = state.upAxis;
      return { az: state.az, pol: state.pol, radius: state.radius, target: [state.target.x, state.target.y, state.target.z], up: [u.x, u.y, u.z] };
    },
    setPose(p) {
      cancelTransition();
      state.az = p.az;
      state.pol = p.pol;
      state.radius = Math.min(Math.max(p.radius, 0.01), 1e7);
      state.target.set(p.target[0], p.target[1], p.target[2]);
      if (p.up) state.upAxis.set(p.up[0], p.up[1], p.up[2]).normalize();
      state.currentView = null;
      syncFreeFromSpherical();
      apply();
    },
    /* The pose readout for the scripted checks (window.viewer.view). */
    readout() {
      const dir = camera.position.clone().sub(state.target).normalize();
      return {
        mode: state.mode,
        projection: camera.isOrthographicCamera ? "orthographic" : "perspective",
        navigationMode: state.navigationMode,
        currentView: state.currentView,
        transitioning: state.transitioning,
        dir: [dir.x, dir.y, dir.z],
        up: [camera.up.x, camera.up.y, camera.up.z],
        upAxis: [state.upAxis.x, state.upAxis.y, state.upAxis.z],
        radius: state.radius,
        target: [state.target.x, state.target.y, state.target.z],
      };
    },
  };
}
