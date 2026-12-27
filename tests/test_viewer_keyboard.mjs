/* Test suite for standalone orbit keyboard controls (site/viewer/orbit.js)
   and configurable shortcut gating + persistence (site/viewer/shortcuts.js).
   Zero-dependency ES module. Run via: node tests/test_viewer_keyboard.mjs */

import assert from "node:assert/strict";
import * as THREE from "../site/viewer/three.module.min.js";
import { attachOrbit } from "../site/viewer/orbit.js";
import {
  DEFAULT_SHORTCUT_MODE,
  SHORTCUT_STORAGE_KEY,
  loadShortcutMode,
  resolveShortcutAction,
  saveShortcutMode,
} from "../site/viewer/shortcuts.js";

/* ---- 1. attachOrbit keyboard orbit & zoom ------------------------ */

{
  const handlers = {};
  const canvas = {
    addEventListener: (type, fn) => { handlers[type] = fn; },
    setPointerCapture() {},
    releasePointerCapture() {},
  };
  const camera = new THREE.PerspectiveCamera(50, 1, 0.01, 1e7);
  const orbit = attachOrbit(canvas, camera);
  orbit.frame(new THREE.Vector3(0, 0, 0), 10);

  const fire = (key, extra = {}) => {
    let prevented = false;
    handlers.keydown({ key, preventDefault: () => { prevented = true; }, ...extra });
    return prevented;
  };

  const pos0 = camera.position.clone();
  const r0 = camera.position.length();

  // ArrowLeft / ArrowRight orbit azimuth at constant radius.
  assert.equal(fire("ArrowLeft"), true, "orbit.js ArrowLeft prevents default");
  assert.ok(camera.position.distanceTo(pos0) > 1e-3, "orbit.js ArrowLeft moves camera");
  assert.ok(Math.abs(camera.position.length() - r0) < 1e-6, "orbit.js ArrowLeft keeps radius");

  const posAfterLeft = camera.position.clone();
  assert.equal(fire("ArrowRight", { shiftKey: true }), true, "orbit.js Shift+ArrowRight prevents default");
  const fineMove = camera.position.distanceTo(posAfterLeft);
  const coarseMove = posAfterLeft.distanceTo(pos0);
  assert.ok(fineMove > 0 && fineMove < coarseMove / 2, "orbit.js Shift+ArrowRight is finer than coarse step");

  // ArrowUp / ArrowDown change polar angle (y coordinate) and clamp inside (0, PI).
  const y0 = camera.position.y;
  assert.equal(fire("ArrowUp"), true, "orbit.js ArrowUp prevents default");
  assert.ok(camera.position.y > y0, "orbit.js ArrowUp raises camera toward north pole");
  for (let i = 0; i < 40; i++) fire("ArrowUp");
  assert.ok(camera.position.y < r0 && camera.position.y > r0 * Math.cos(0.02), "orbit.js ArrowUp clamps at PHI_MIN");
  for (let i = 0; i < 60; i++) fire("ArrowDown");
  assert.ok(camera.position.y > -r0 && camera.position.y < -r0 * Math.cos(0.02), "orbit.js ArrowDown clamps at PHI_MAX");

  // +, =, - zoom radius within [0.01, 1e7].
  orbit.frame(new THREE.Vector3(0, 0, 0), 10);
  const rStart = camera.position.length();
  assert.equal(fire("+"), true, "orbit.js + prevents default");
  const rIn1 = camera.position.length();
  assert.ok(rIn1 < rStart, "orbit.js + zooms in");
  assert.equal(fire("="), true, "orbit.js = prevents default");
  const rIn2 = camera.position.length();
  assert.ok(rIn2 < rIn1, "orbit.js = zooms in");
  assert.equal(fire("-"), true, "orbit.js - prevents default");
  assert.ok(camera.position.length() > rIn2, "orbit.js - zooms out");

  // Lower and upper clamps.
  orbit.frame(new THREE.Vector3(0, 0, 0), 0.001);
  assert.ok(Math.abs(camera.position.length() - 0.01) < 1e-6);
  fire("+");
  assert.ok(Math.abs(camera.position.length() - 0.01) < 1e-6, "orbit.js zoom in clamps at 0.01");

  // Ignored modifiers and unrelated keys.
  const posFrozen = camera.position.clone();
  assert.equal(fire("ArrowLeft", { ctrlKey: true }), false, "orbit.js ignores Ctrl+ArrowLeft");
  assert.equal(fire("ArrowDown", { metaKey: true }), false, "orbit.js ignores Meta+ArrowDown");
  assert.equal(fire("-", { altKey: true }), false, "orbit.js ignores Alt+-");
  assert.equal(fire("w"), false, "orbit.js ignores unrelated keys");
  assert.ok(camera.position.distanceTo(posFrozen) < 1e-12, "orbit.js ignored keys leave camera untouched");
}

/* ---- 2. shortcut mode persistence -------------------------------- */

{
  const store = new Map();
  const mockStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => { store.set(k, String(v)); },
  };
  assert.equal(loadShortcutMode(mockStorage), DEFAULT_SHORTCUT_MODE, "defaults to on");
  assert.equal(saveShortcutMode("off", mockStorage), "off");
  assert.equal(store.get(SHORTCUT_STORAGE_KEY), "off", "persisted under cardis-viewer-shortcuts");
  assert.equal(loadShortcutMode(mockStorage), "off", "loads saved off mode");
  assert.equal(saveShortcutMode("focus", mockStorage), "focus");
  assert.equal(loadShortcutMode(mockStorage), "focus", "loads saved focus mode");
  assert.equal(saveShortcutMode("bogus", mockStorage), "on", "invalid values normalize to on");

  // Throwing storage (private mode / blocked storage) never throws.
  const throwingStorage = {
    getItem() { throw new Error("SecurityError"); },
    setItem() { throw new Error("SecurityError"); },
  };
  assert.equal(loadShortcutMode(throwingStorage), "on", "load survives storage error");
  assert.equal(saveShortcutMode("off", throwingStorage), "off", "save survives storage error");
}

/* ---- 3. shortcut gating: on, focus, off, Alt+Shift fallback ------ */

{
  const canvas = { id: "scene" };
  const insideBtn = { id: "wire-toggle" };
  const body = { tagName: "BODY" };
  const stage = {
    contains: (el) => el === canvas || el === insideBtn,
  };

  const singleKeys = [
    ["f", "fit"],
    ["F", "fit"],
    ["1", "view-iso"],
    ["2", "view-front"],
    ["3", "view-top"],
    ["4", "view-right"],
    ["w", "wire-toggle"],
    ["e", "edges-toggle"],
    ["s", "section-toggle"],
    ["m", "measure-toggle"],
    ["?", "keys-help"],
  ];

  // Mode "on": all unmodified keys fire even when body has focus.
  for (const [key, expected] of singleKeys) {
    assert.equal(
      resolveShortcutAction({ key, target: body }, "on", { canvas, stage, activeElement: body }),
      expected,
      `mode=on fires ${key}`,
    );
  }

  // Mode "off": unmodified keys never fire, even when canvas has focus.
  for (const [key] of singleKeys) {
    assert.equal(
      resolveShortcutAction({ key, target: body }, "off", { canvas, stage, activeElement: body }),
      null,
      `mode=off blocks unmodified ${key} on body`,
    );
    assert.equal(
      resolveShortcutAction({ key, target: canvas }, "off", { canvas, stage, activeElement: canvas }),
      null,
      `mode=off blocks unmodified ${key} on canvas`,
    );
  }

  // Mode "off": Alt+Shift+<key> fallback triggers every action (including shifted symbols & codes).
  const altShiftCases = [
    [{ key: "F", altKey: true, shiftKey: true }, "fit"],
    [{ key: "!", code: "Digit1", altKey: true, shiftKey: true }, "view-iso"],
    [{ key: "@", code: "Digit2", altKey: true, shiftKey: true }, "view-front"],
    [{ key: "#", code: "Digit3", altKey: true, shiftKey: true }, "view-top"],
    [{ key: "$", code: "Digit4", altKey: true, shiftKey: true }, "view-right"],
    [{ key: "W", altKey: true, shiftKey: true }, "wire-toggle"],
    [{ key: "„", code: "KeyW", altKey: true, shiftKey: true }, "wire-toggle"],
    [{ key: "E", altKey: true, shiftKey: true }, "edges-toggle"],
    [{ key: "S", altKey: true, shiftKey: true }, "section-toggle"],
    [{ key: "M", altKey: true, shiftKey: true }, "measure-toggle"],
    [{ key: "?", altKey: true, shiftKey: true }, "keys-help"],
    [{ key: "/", code: "Slash", altKey: true, shiftKey: true }, "keys-help"],
  ];
  for (const [ev, expected] of altShiftCases) {
    assert.equal(
      resolveShortcutAction({ target: body, ...ev }, "off", { canvas, stage, activeElement: body }),
      expected,
      `mode=off allows Alt+Shift fallback for ${expected}`,
    );
  }

  // Mode "focus": fires only when canvas or .stage contains activeElement.
  assert.equal(
    resolveShortcutAction({ key: "w", target: body }, "focus", { canvas, stage, activeElement: body }),
    null,
    "mode=focus blocks key when body has focus",
  );
  assert.equal(
    resolveShortcutAction({ key: "w", target: canvas }, "focus", { canvas, stage, activeElement: canvas }),
    "wire-toggle",
    "mode=focus fires key when canvas has focus",
  );
  assert.equal(
    resolveShortcutAction({ key: "e", target: insideBtn }, "focus", { canvas, stage, activeElement: insideBtn }),
    "edges-toggle",
    "mode=focus fires key when .stage descendant has focus",
  );

  // Never hijack Ctrl/Meta/bare Alt or editable fields.
  assert.equal(resolveShortcutAction({ key: "w", ctrlKey: true, target: body }, "on"), null);
  assert.equal(resolveShortcutAction({ key: "w", metaKey: true, target: body }, "on"), null);
  assert.equal(resolveShortcutAction({ key: "w", altKey: true, target: body }, "on"), null);
  assert.equal(resolveShortcutAction({ key: "w", target: { tagName: "INPUT" } }, "on"), null);
  assert.equal(resolveShortcutAction({ key: "w", target: { tagName: "TEXTAREA" } }, "on"), null);
  assert.equal(resolveShortcutAction({ key: "w", target: { tagName: "SELECT" } }, "on"), null);
  assert.equal(resolveShortcutAction({ key: "w", target: { tagName: "DIV", isContentEditable: true } }, "on"), null);
}

console.log("test_viewer_keyboard: all checks passed");
