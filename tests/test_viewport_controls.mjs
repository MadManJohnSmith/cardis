/* Unit tests for site/viewport_controls.js and the reduced-motion /
   keyboard-step additions in site/viewer/cadviews.js.
   Pure ES module, DOM-free at import time. Run via:
   node --test tests/test_viewport_controls.mjs */

import assert from "node:assert/strict";
import * as THREE from "../site/viewer/three.module.min.js";
import { createCadOrbit, resolvePreset } from "../site/viewer/cadviews.js";
import {
  DEFAULT_ORBIT_STEP,
  DEFAULT_ZOOM_IN,
  DEFAULT_ZOOM_OUT,
  attachViewportControls,
  buildCanvasAriaLabel,
  prefersReducedMotion,
  watchReducedMotion,
} from "../site/viewport_controls.js";

function makeFakeElement(tag = "div") {
  const attrs = new Map();
  const listeners = new Map();
  const children = [];
  return {
    tagName: tag.toUpperCase(),
    className: "",
    type: "",
    title: "",
    textContent: "",
    dataset: {},
    parentNode: null,
    nextSibling: null,
    children,
    setAttribute(k, v) {
      attrs.set(k, String(v));
    },
    getAttribute(k) {
      return attrs.has(k) ? attrs.get(k) : null;
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = listeners.get(type) || [];
      listeners.set(type, list.filter((x) => x !== fn));
    },
    dispatch(type, ev = {}) {
      let prevented = false;
      const event = {
        ...ev,
        preventDefault() {
          prevented = true;
        },
      };
      for (const fn of listeners.get(type) || []) fn(event);
      return prevented;
    },
    appendChild(child) {
      child.parentNode = this;
      children.push(child);
      return child;
    },
    removeChild(child) {
      const idx = children.indexOf(child);
      if (idx >= 0) children.splice(idx, 1);
      child.parentNode = null;
      return child;
    },
  };
}

function makeFakeDoc(lang = "en") {
  return {
    documentElement: { lang },
    createElement: (tag) => makeFakeElement(tag),
  };
}

/* ---- 1. prefersReducedMotion & watchReducedMotion (modern + Safari) ---- */

{
  assert.equal(prefersReducedMotion(null), false, "DOM-free prefersReducedMotion returns false");

  // Modern addEventListener("change")
  let changeFn = null;
  const modernWin = {
    matchMedia() {
      return {
        matches: true,
        addEventListener(ev, fn) {
          if (ev === "change") changeFn = fn;
        },
        removeEventListener(ev, fn) {
          if (ev === "change" && changeFn === fn) changeFn = null;
        },
      };
    },
  };
  assert.equal(prefersReducedMotion(modernWin), true, "detects reduced motion");
  const seen = [];
  const watcher = watchReducedMotion((m) => seen.push(m), modernWin);
  assert.equal(watcher.matches, true);
  changeFn({ matches: false });
  assert.deepEqual(seen, [false]);
  watcher.dispose();
  assert.equal(changeFn, null, "dispose removes change listener");

  // Legacy Safari addListener / removeListener fallback
  let legacyFn = null;
  const legacyWin = {
    matchMedia() {
      return {
        matches: false,
        addListener(fn) {
          legacyFn = fn;
        },
        removeListener(fn) {
          if (legacyFn === fn) legacyFn = null;
        },
      };
    },
  };
  const legacySeen = [];
  const legacyWatcher = watchReducedMotion((m) => legacySeen.push(m), legacyWin);
  assert.equal(legacyWatcher.matches, false);
  legacyFn({ matches: true });
  assert.deepEqual(legacySeen, [true]);
  legacyWatcher.dispose();
  assert.equal(legacyFn, null, "dispose removes legacy listener");
}

/* ---- 2. buildCanvasAriaLabel (EN & ES) ---- */

{
  const en = buildCanvasAriaLabel("box.sample", { lang: "en", supportsAutoRotate: false });
  assert.match(en, /box\.sample/);
  assert.match(en, /arrow keys/i);
  assert.doesNotMatch(en, /Space/);

  const enRot = buildCanvasAriaLabel("Box", { lang: "en", supportsAutoRotate: true });
  assert.match(enRot, /Space/);

  const es = buildCanvasAriaLabel("caja.CATPart", { lang: "es", supportsAutoRotate: false });
  assert.match(es, /Vista 3D de caja\.CATPart/);
  assert.match(es, /flechas/);
}

/* ---- 3. attachViewportControls: keyboard + HUD buttons + live region ---- */

{
  const doc = makeFakeDoc("en");
  const canvas = makeFakeElement("canvas");
  const hudContainer = makeFakeElement("div");
  const log = [];
  let rotating = true;

  const ctrl = attachViewportControls({
    canvas,
    hudContainer,
    doc,
    win: null,
    modelName: "Box",
    supportsAutoRotate: true,
    isAutoRotating: () => rotating,
    orbitBy: (dAz, dEl) => log.push(["orbit", dAz, dEl]),
    zoomBy: (f) => log.push(["zoom", f]),
    resetView: () => log.push(["reset"]),
    toggleAutoRotate: () => {
      rotating = !rotating;
      log.push(["rotate", rotating]);
      return rotating;
    },
    announceThrottleMs: 0,
  });

  assert.equal(canvas.getAttribute("tabindex"), "0", "canvas gets tabindex=0");
  assert.equal(canvas.getAttribute("role"), "img", "canvas gets role=img");
  assert.match(canvas.getAttribute("aria-label"), /Box/, "aria-label names initial model");

  // Dynamic model name update
  ctrl.setModelName("Slanted face");
  assert.match(canvas.getAttribute("aria-label"), /Slanted face/, "aria-label updates dynamically");

  // Keyboard commands on canvas
  assert.equal(canvas.dispatch("keydown", { key: "ArrowLeft" }), true);
  assert.equal(canvas.dispatch("keydown", { key: "ArrowRight" }), true);
  assert.equal(canvas.dispatch("keydown", { key: "ArrowUp" }), true);
  assert.equal(canvas.dispatch("keydown", { key: "ArrowDown" }), true);
  assert.equal(canvas.dispatch("keydown", { key: "+" }), true);
  assert.equal(canvas.dispatch("keydown", { key: "-" }), true);
  assert.equal(canvas.dispatch("keydown", { key: "0" }), true);
  assert.equal(canvas.dispatch("keydown", { key: "Home" }), true);
  assert.equal(canvas.dispatch("keydown", { key: " " }), true);
  // Modifier keys ignored
  assert.equal(canvas.dispatch("keydown", { key: "ArrowLeft", ctrlKey: true }), false);
  // Unrelated keys ignored
  assert.equal(canvas.dispatch("keydown", { key: "f" }), false);

  assert.deepEqual(log, [
    ["orbit", -DEFAULT_ORBIT_STEP, 0],
    ["orbit", DEFAULT_ORBIT_STEP, 0],
    ["orbit", 0, DEFAULT_ORBIT_STEP],
    ["orbit", 0, -DEFAULT_ORBIT_STEP],
    ["zoom", DEFAULT_ZOOM_IN],
    ["zoom", DEFAULT_ZOOM_OUT],
    ["reset"],
    ["reset"],
    ["rotate", false],
  ]);

  // HUD buttons exist and trigger the same handlers
  const hud = ctrl.hudElement;
  assert.equal(hud.getAttribute("role"), "toolbar");
  const btns = hud.children.filter((c) => c.tagName === "BUTTON");
  assert.equal(btns.length, 8, "7 camera buttons + 1 pause/resume button");
  const pauseBtn = btns.find((b) => b.dataset.vpAction === "toggle-rotate");
  assert.equal(pauseBtn.getAttribute("aria-pressed"), "true", "paused -> aria-pressed=true");
  pauseBtn.dispatch("click");
  assert.equal(rotating, true, "clicking Resume resumes rotation");
  assert.equal(pauseBtn.getAttribute("aria-pressed"), "false", "rotating -> aria-pressed=false");

  ctrl.dispose();
}

/* ---- 4. cadviews.js reduced-motion 0ms snap + orbitBy / zoomBy ---- */

{
  const camera = new THREE.PerspectiveCamera(50, 1, 0.01, 1e7);
  let scheduled = 0;
  let doneCalls = 0;
  const orbit = createCadOrbit(camera, null, {
    reducedMotion: () => true,
    scheduleFrame() {
      scheduled += 1;
    },
  });
  orbit.setMode("part");
  const fit = { center: new THREE.Vector3(0, 0, 0), radius: 5 };
  orbit.setPreset("front", fit, () => {
    doneCalls += 1;
  });
  assert.equal(scheduled, 0, "reduced-motion preset snaps with 0 scheduled frames");
  assert.equal(doneCalls, 1, "onDone fires immediately");
  assert.equal(orbit.readout().transitioning, false, "not transitioning after 0ms snap");
  const preset = resolvePreset("front", "part");
  const ro = orbit.readout();
  assert.ok(
    Math.hypot(ro.dir[0] - preset.dir.x, ro.dir[1] - preset.dir.y, ro.dir[2] - preset.dir.z) < 1e-6,
    "reduced-motion lands on exact preset direction",
  );

  // orbitBy and zoomBy update camera pose immediately
  const rBefore = orbit.readout().radius;
  const dirBefore = orbit.readout().dir;
  orbit.orbitBy(0.25, -0.1);
  assert.equal(orbit.readout().currentView, null, "manual orbit clears named preset");
  assert.notDeepEqual(
    orbit.readout().dir.map((v) => +v.toFixed(6)),
    dirBefore.map((v) => +v.toFixed(6)),
    "orbitBy changes view direction",
  );
  orbit.zoomBy(0.8);
  assert.ok(Math.abs(orbit.readout().radius - rBefore * 0.8) < 1e-9, "zoomBy scales radius");
}

console.log("test_viewport_controls: all checks passed");
