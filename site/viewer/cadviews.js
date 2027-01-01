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

export const NAVIGATION_PRESETS = ["cardis", "catia", "solidworks", "unigraphics", "proengineer"];
export const DEFAULT_NAVIGATION_STYLE = "cardis";

export function normalizeNavigationPreset(style) {
  return NAVIGATION_PRESETS.includes(style) ? style : DEFAULT_NAVIGATION_STYLE;
}

/* Map a mouse button bitmask (buttons: 1=left, 2=right, 4=middle),
   modifier keys, and CATIA chord-zoom latch to a drag mode
   ("orbit" | "pan" | "zoom" | null) for the active CAD preset. */
export function resolveNavigationDragMode(style, {
  buttons = 0,
  shiftKey = false,
  ctrlKey = false,
  catiaZoomLatched = false,
} = {}) {
  const preset = normalizeNavigationPreset(style);
  const hasLeft = (buttons & 1) !== 0;
  const hasRight = (buttons & 2) !== 0;
  const hasMiddle = (buttons & 4) !== 0;

  if (preset === "catia") {
    if (!hasMiddle) return null;
    if (ctrlKey) return "zoom";
    if (hasLeft || hasRight) return "orbit";
    return catiaZoomLatched ? "zoom" : "pan";
  }
  if (preset === "solidworks") {
    if (!hasMiddle) return null;
    if (ctrlKey) return "pan";
    if (shiftKey) return "zoom";
    return "orbit";
  }
  if (preset === "unigraphics") {
    if (!hasMiddle) return null;
    if (ctrlKey || hasLeft) return "zoom";
    if (shiftKey || hasRight) return "pan";
    return "orbit";
  }
  if (preset === "proengineer") {
    if (!hasMiddle) return null;
    if (ctrlKey) return "zoom";
    if (shiftKey) return "pan";
    return "orbit";
  }
  // Default "cardis" preset: left-drag orbits, right/middle/Shift-drag pans.
  if (hasRight || hasMiddle || (hasLeft && shiftKey)) return "pan";
  if (hasLeft) return "orbit";
  return null;
}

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

/* Normalize an up-axis input (Vector3, {x,y,z}, [x,y,z], or canonical string
   like "+z", "-z", "+y", "-y") into a unit THREE.Vector3, or null if unset/invalid. */
export function normalizeUpVector(input) {
  if (input === null || input === undefined) return null;
  let v = null;
  if (typeof input === "string") {
    const key = input.trim().toLowerCase();
    if (key === "z" || key === "+z") v = new THREE.Vector3(0, 0, 1);
    else if (key === "-z") v = new THREE.Vector3(0, 0, -1);
    else if (key === "y" || key === "+y") v = new THREE.Vector3(0, 1, 0);
    else if (key === "-y") v = new THREE.Vector3(0, -1, 0);
    else if (key === "x" || key === "+x") v = new THREE.Vector3(1, 0, 0);
    else if (key === "-x") v = new THREE.Vector3(-1, 0, 0);
  } else if (Array.isArray(input) && input.length >= 3) {
    const [x, y, z] = input;
    if (Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(z)) {
      v = new THREE.Vector3(x, y, z);
    }
  } else if (
    typeof input === "object" &&
    Number.isFinite(input.x) &&
    Number.isFinite(input.y) &&
    Number.isFinite(input.z)
  ) {
    v = new THREE.Vector3(input.x, input.y, input.z);
  }
  if (!v || v.lengthSq() < 1e-12) return null;
  return v.normalize();
}

/* Format a cardinal up-axis vector as a canonical persistence key ("+z", "-z", "+y", "-y", etc.). */
export function formatUpAxisKey(input) {
  const v = normalizeUpVector(input);
  if (!v) return null;
  const ax = Math.abs(v.x);
  const ay = Math.abs(v.y);
  const az = Math.abs(v.z);
  if (az >= ax && az >= ay) return v.z >= 0 ? "+z" : "-z";
  if (ay >= ax && ay >= az) return v.y >= 0 ? "+y" : "-y";
  return v.x >= 0 ? "+x" : "-x";
}

/* The per-mode default up axis (the drag-orbit's turntable axis). */
export function modeUpAxis(mode) {
  return mode === "assembly"
    ? new THREE.Vector3(0, 1, 0) // B stands CATIA Z onto world Y
    : new THREE.Vector3(0, 0, 1); // raw coordinates: CATIA Z up
}

/* Right-handed rotation mapping CATIA +Z onto the active up vector.
   +Z -> identity, +Y -> R_X(-pi/2) (matches assembly mode B),
   -Z -> R_X(pi), -Y -> R_X(+pi/2). */
export function upAxisBasisQuaternion(upAxis, mode = "part") {
  const u = normalizeUpVector(upAxis) || modeUpAxis(mode);
  const zAxis = new THREE.Vector3(0, 0, 1);
  if (u.z < -1 + 1e-6) {
    return new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), Math.PI);
  }
  return new THREE.Quaternion().setFromUnitVectors(zAxis, u);
}

/* One preset, resolved for a display mode and optional up-axis override:
   { dir, up } in world space (unit direction from the model's center toward the camera). */
export function resolvePreset(name, mode, upAxis = null) {
  const preset = CATIA_VIEW_PRESETS[name];
  if (!preset) throw new Error(`unknown CAD view: ${name}`);
  const q = upAxisBasisQuaternion(upAxis, mode);
  return {
    dir: new THREE.Vector3(...preset.dir).applyQuaternion(q).normalize(),
    up: new THREE.Vector3(...preset.up).applyQuaternion(q).normalize(),
  };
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

  const initialUpOverride = normalizeUpVector(opts.upAxis);
  const initialMode = opts.mode === "assembly" ? "assembly" : "part";
  const initialOrbitMode = opts.orbitMode === "free" ? "free" : "fixed";
  const initialUp = initialUpOverride ? initialUpOverride.clone() : modeUpAxis(initialMode);

  const state = {
    mode: initialMode,
    orbitMode: initialOrbitMode, // "fixed" | "free"
    userUpAxis: initialUpOverride ? initialUpOverride.clone() : null,
    navigationStyle: normalizeNavigationPreset(opts.navigationStyle),
    target: new THREE.Vector3(0, 0, 0),
    radius: 10,
    az: Math.PI * 0.25,
    pol: 0.9553166, // atan(sqrt(2)) off the up axis: the CATIA iso elevation
    upAxis: initialUp,
    freeDir: new THREE.Vector3(1, 1, 1).normalize(),
    freeUp: initialUp.clone(),
    dragging: false,
    dragMode: null, // "orbit" | "pan" | "zoom" | null
    lastX: 0,
    lastY: 0,
    // The scripted-check surface for the current view preset.
    currentView: null,
    transitioning: false,
  };

  function activeUpAxis() {
    return state.userUpAxis ? state.userUpAxis.clone() : modeUpAxis(state.mode);
  }

  function syncFreeFromSpherical() {
    const { u, h, b } = basis();
    const clampedPol = Math.min(Math.max(state.pol, PHI_MIN), PHI_MAX);
    const sinPol = Math.sin(clampedPol);
    state.freeDir
      .set(0, 0, 0)
      .addScaledVector(u, Math.cos(clampedPol))
      .addScaledVector(h, sinPol * Math.cos(state.az))
      .addScaledVector(b, sinPol * Math.sin(state.az))
      .normalize();
    state.freeUp.copy(u).addScaledVector(state.freeDir, -u.dot(state.freeDir));
    if (state.freeUp.lengthSq() < 1e-12) {
      state.freeUp.copy(h);
    }
    state.freeUp.normalize();
  }

  function syncFreeFromCamera() {
    const dir = camera.position.clone().sub(state.target);
    if (dir.lengthSq() > 1e-12) {
      state.freeDir.copy(dir).normalize();
    } else {
      syncFreeFromSpherical();
      return;
    }
    state.freeUp.copy(camera.up).addScaledVector(state.freeDir, -camera.up.dot(state.freeDir));
    if (state.freeUp.lengthSq() < 1e-12) {
      const fallback = Math.abs(state.freeDir.z) < 0.9
        ? new THREE.Vector3(0, 0, 1)
        : new THREE.Vector3(0, 1, 0);
      state.freeUp.copy(fallback).addScaledVector(state.freeDir, -fallback.dot(state.freeDir));
    }
    state.freeUp.normalize();
  }

  syncFreeFromSpherical();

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

  function syncProjection(r = state.radius) {
    if (camera.isOrthographicCamera) {
      syncOrthoCamera(camera, r, fov, aspect);
    }
  }

  function applyFixed() {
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

  function applyFree() {
    const dir = state.freeDir.normalize();
    state.freeUp.addScaledVector(dir, -state.freeUp.dot(dir));
    if (state.freeUp.lengthSq() < 1e-12) {
      const fallback = Math.abs(dir.z) < 0.9
        ? new THREE.Vector3(0, 0, 1)
        : new THREE.Vector3(0, 1, 0);
      state.freeUp.copy(fallback).addScaledVector(dir, -fallback.dot(dir));
    }
    state.freeUp.normalize();
    camera.position.copy(state.target).addScaledVector(dir, state.radius);
    camera.up.copy(state.freeUp);
    camera.lookAt(state.target);
    syncProjection(state.radius);
    onChange();
  }

  function apply() {
    if (state.orbitMode === "free") {
      applyFree();
    } else {
      applyFixed();
    }
  }

  function rotateFree(yawAngle, pitchAngle) {
    const dir = state.freeDir.normalize();
    const up = state.freeUp.normalize();
    const right = new THREE.Vector3().crossVectors(up, dir).normalize();
    const qYaw = new THREE.Quaternion().setFromAxisAngle(up, yawAngle);
    const qPitch = new THREE.Quaternion().setFromAxisAngle(right, pitchAngle);
    const q = qYaw.multiply(qPitch);
    state.freeDir.applyQuaternion(q).normalize();
    state.freeUp.applyQuaternion(q).normalize();
    state.currentView = null;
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

  /* Re-base the spherical and free-orbit state from an exact camera pose (used when a
     transition is cancelled mid-flight and on preset completion). */
  function rebaseFromPose(dir, up, target, radius) {
    const pose = poseFromDirUp(dir, up, state.az);
    state.az = pose.az;
    state.pol = pose.pol;
    state.upAxis.copy(pose.upAxis);
    state.target.copy(target);
    state.radius = Math.max(radius, 0.01);
    const d = dir.clone().normalize();
    state.freeDir.copy(d);
    state.freeUp.copy(up).addScaledVector(d, -up.dot(d));
    if (state.freeUp.lengthSq() < 1e-12) {
      const fallback = Math.abs(d.z) < 0.9
        ? new THREE.Vector3(0, 0, 1)
        : new THREE.Vector3(0, 1, 0);
      state.freeUp.copy(fallback).addScaledVector(d, -fallback.dot(d));
    }
    state.freeUp.normalize();
  }

  function cancelTransition() {
    if (!transition) return;
    const tr = transition;
    transition = null;
    state.transitioning = false;
    // The exact mid-flight pose: the tween's lerped target/radius and
    // the camera's current orientation.
    const dir = camera.position.clone().sub(tr.target).normalize();
    rebaseFromPose(dir, camera.up, tr.target, tr.radius);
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
    const { dir: dir1, up: up1 } = resolvePreset(name, state.mode, state.userUpAxis);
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
    if (!state.userUpAxis) {
      state.upAxis.copy(modeUpAxis(state.mode));
    }
  }

  function setUpAxis(axis) {
    cancelTransition();
    if (axis === null || axis === undefined) {
      state.userUpAxis = null;
    } else {
      const normalized = normalizeUpVector(axis);
      if (!normalized) return;
      state.userUpAxis = normalized;
    }
    const nextUp = activeUpAxis();
    const dir = camera.position.clone().sub(state.target);
    if (dir.lengthSq() < 1e-12) {
      dir.copy(state.freeDir);
    }
    dir.normalize();
    const pose = poseFromDirUp(dir, nextUp, state.az);
    state.az = pose.az;
    state.pol = pose.pol;
    state.upAxis.copy(nextUp);
    state.currentView = null;
    applyFixed();
  }

  function flipUpAxis() {
    const nextUp = activeUpAxis().negate();
    setUpAxis(nextUp);
  }

  function setOrbitMode(nextMode) {
    const normalized = nextMode === "free" ? "free" : "fixed";
    if (normalized === state.orbitMode) return;
    cancelTransition();
    if (normalized === "free") {
      syncFreeFromCamera();
      state.orbitMode = "free";
      applyFree();
    } else {
      const up = activeUpAxis();
      const dir = state.freeDir.clone().normalize();
      const pose = poseFromDirUp(dir, up, state.az);
      state.az = pose.az;
      state.pol = pose.pol;
      state.upAxis.copy(up);
      state.orbitMode = "fixed";
      applyFixed();
    }
  }

  function setNavigationStyle(style) {
    const next = normalizeNavigationPreset(style);
    if (state.navigationStyle !== next) {
      state.navigationStyle = next;
      onChange();
    }
    return state.navigationStyle;
  }

  /* --- user interaction (drag orbit, wheel and pinch dolly) ------- */

  if (canvas) {
    // One touch pointer always orbits; two touch pointers pan via midpoint
    // delta and dolly via finger spread. Mouse buttons dispatch through
    // the active CAD navigation preset.
    const pointers = new Map();
    let pinch = 0;
    let mid = null;
    let activeButtons = 0;
    let catiaChordButton = false;
    let catiaChordMoved = false;
    let catiaChordStartX = 0;
    let catiaChordStartY = 0;
    let catiaZoomLatched = false;
    const CATIA_CHORD_MOVE_THRESHOLD = 3;

    const resetCatiaChord = () => {
      catiaChordButton = false;
      catiaChordMoved = false;
      catiaZoomLatched = false;
    };
    const buttonBitFromEvent = (ev) => {
      if (ev.button === 2) return 2;
      if (ev.button === 1) return 4;
      return 1;
    };
    const effectiveButtons = (ev, fallback = 0) =>
      typeof ev.buttons === "number" ? ev.buttons : fallback;

    const updateMouseDragMode = (ev, nextButtons, isMove = false) => {
      const prevButtons = activeButtons;
      activeButtons = nextButtons;
      const hadMiddle = (prevButtons & 4) !== 0;
      const hasMiddle = (nextButtons & 4) !== 0;
      const hadChord = (prevButtons & 3) !== 0;
      const hasChord = (nextButtons & 3) !== 0;

      if (state.navigationStyle === "catia") {
        if (!hasMiddle) {
          resetCatiaChord();
        } else {
          if (!hadChord && hasChord) {
            catiaChordButton = true;
            catiaChordMoved = false;
            catiaChordStartX = ev.clientX ?? state.lastX;
            catiaChordStartY = ev.clientY ?? state.lastY;
            catiaZoomLatched = false;
          } else if (hadMiddle && hadChord && !hasChord) {
            if (catiaChordButton && !catiaChordMoved) {
              catiaZoomLatched = true;
            } else {
              catiaZoomLatched = false;
            }
            catiaChordButton = false;
          } else if (isMove && catiaChordButton && hasChord && !catiaChordMoved) {
            const cx = ev.clientX ?? state.lastX;
            const cy = ev.clientY ?? state.lastY;
            if (Math.hypot(cx - catiaChordStartX, cy - catiaChordStartY) > CATIA_CHORD_MOVE_THRESHOLD) {
              catiaChordMoved = true;
            }
          }
        }
      } else {
        resetCatiaChord();
      }

      state.dragMode = resolveNavigationDragMode(state.navigationStyle, {
        buttons: nextButtons,
        shiftKey: Boolean(ev.shiftKey),
        ctrlKey: Boolean(ev.ctrlKey),
        catiaZoomLatched,
      });
    };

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
      const buttons = effectiveButtons(ev, buttonBitFromEvent(ev));
      if ((ev.button === 1 || (buttons & 4)) && typeof ev.preventDefault === "function") {
        ev.preventDefault();
      }
      pointers.set(ev.pointerId, {
        x: ev.clientX,
        y: ev.clientY,
        pointerType: ev.pointerType || "mouse",
      });
      canvas.setPointerCapture(ev.pointerId);
      if (pointers.size === 2) {
        state.dragging = false;
        state.dragMode = null;
        resetCatiaChord();
        pinch = spread();
        mid = midpoint();
        return;
      }
      state.dragging = pointers.size === 1;
      state.lastX = ev.clientX;
      state.lastY = ev.clientY;
      if (!state.dragging) {
        state.dragMode = null;
        return;
      }
      if (ev.pointerType === "touch") {
        resetCatiaChord();
        state.dragMode = "orbit";
      } else {
        updateMouseDragMode(ev, buttons, false);
      }
    });
    canvas.addEventListener("pointermove", (ev) => {
      if (pointers.has(ev.pointerId)) {
        const prev = pointers.get(ev.pointerId);
        pointers.set(ev.pointerId, {
          x: ev.clientX,
          y: ev.clientY,
          pointerType: ev.pointerType || prev.pointerType || "mouse",
        });
      }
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
      const isTouch = ev.pointerType === "touch" || pointers.get(ev.pointerId)?.pointerType === "touch";
      if (!isTouch) {
        const buttons = effectiveButtons(ev, activeButtons);
        updateMouseDragMode(ev, buttons, true);
      }
      if (!state.dragMode) return;
      if (state.dragMode === "pan") {
        pan(dx, dy);
        apply();
        return;
      }
      if (state.dragMode === "zoom") {
        if (dy !== 0) {
          const factor = Math.exp(dy * 0.008);
          state.radius = Math.min(Math.max(state.radius * factor, 0.01), 1e7);
          apply();
        }
        return;
      }
      if (state.orbitMode === "free") {
        rotateFree(-dx * 0.008, -dy * 0.008);
        applyFree();
        return;
      }
      const TWO_PI = Math.PI * 2;
      state.az = (state.az - dx * 0.008) % TWO_PI;
      state.pol = Math.min(Math.max(state.pol - dy * 0.008, PHI_MIN), PHI_MAX);
      apply();
    });
    const endDrag = (ev) => {
      const isTouch = ev.pointerType === "touch" || pointers.get(ev.pointerId)?.pointerType === "touch";
      if (
        ev.type !== "pointercancel" &&
        !isTouch &&
        pointers.size === 1 &&
        typeof ev.buttons === "number" &&
        ev.buttons !== 0
      ) {
        // Another mouse button is still held (e.g. CATIA middle-hold chord
        // releasing left/right): keep pointer capture and transition dragMode.
        if (typeof ev.clientX === "number" && typeof ev.clientY === "number") {
          state.lastX = ev.clientX;
          state.lastY = ev.clientY;
        }
        updateMouseDragMode(ev, ev.buttons, false);
        return;
      }
      pointers.delete(ev.pointerId);
      pinch = 0;
      mid = null;
      activeButtons = 0;
      resetCatiaChord();
      state.dragging = false;
      state.dragMode = null;
      if (pointers.size === 1) {
        // The finger left on the screen carries on orbiting from where it is.
        const [rest] = pointers.values();
        rest.pointerType = "touch";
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
      if (typeof opts.shouldHandleKey === "function" && !opts.shouldHandleKey(ev)) return;
      const TWO_PI = Math.PI * 2;
      const step = ev.shiftKey ? Math.PI / 72 : Math.PI / 18;
      const zoomFactor = ev.shiftKey ? 1.04 : 1.15;
      switch (ev.key) {
        case "ArrowLeft":
          cancelTransition();
          if (state.orbitMode === "free") rotateFree(step, 0);
          else state.az = (state.az + step) % TWO_PI;
          break;
        case "ArrowRight":
          cancelTransition();
          if (state.orbitMode === "free") rotateFree(-step, 0);
          else state.az = (state.az - step) % TWO_PI;
          break;
        case "ArrowUp":
          cancelTransition();
          if (state.orbitMode === "free") rotateFree(0, -step);
          else state.pol = Math.min(Math.max(state.pol - step, PHI_MIN), PHI_MAX);
          break;
        case "ArrowDown":
          cancelTransition();
          if (state.orbitMode === "free") rotateFree(0, step);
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
    flipUpAxis,
    setOrbitMode,
    setNavigationStyle,
    setPreset,
    /* The orbit pose as plain numbers, for a link that reopens this view. */
    pose() {
      if (state.orbitMode === "free") {
        const p = poseFromDirUp(state.freeDir, state.freeUp, state.az);
        const u = p.upAxis;
        return {
          az: p.az,
          pol: p.pol,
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
      applyFixed();
    },
    /* The pose readout for the scripted checks (window.viewer.view). */
    readout() {
      const dir = camera.position.clone().sub(state.target).normalize();
      const upAxis = activeUpAxis();
      return {
        mode: state.mode,
        orbitMode: state.orbitMode,
        upAxis: [upAxis.x, upAxis.y, upAxis.z],
        navigationStyle: state.navigationStyle,
        projection: camera.isOrthographicCamera ? "orthographic" : "perspective",
        currentView: state.currentView,
        transitioning: state.transitioning,
        dir: [dir.x, dir.y, dir.z],
        up: [camera.up.x, camera.up.y, camera.up.z],
        radius: state.radius,
        target: [state.target.x, state.target.y, state.target.z],
      };
    },
  };
}
