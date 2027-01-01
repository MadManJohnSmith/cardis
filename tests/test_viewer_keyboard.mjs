/* Test suite for configurable shortcut gating + persistence (site/viewer/shortcuts.js).
   Zero-dependency ES module. Run via: node tests/test_viewer_keyboard.mjs */

import assert from "node:assert/strict";
import {
  DEFAULT_SHORTCUT_MODE,
  SHORTCUT_STORAGE_KEY,
  loadShortcutMode,
  resolveShortcutAction,
  saveShortcutMode,
} from "../site/viewer/shortcuts.js";

/* ---- 1. shortcut mode persistence -------------------------------- */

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

/* ---- 2. shortcut gating: on, focus, off, Alt+Shift fallback ------ */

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
    ["3", "view-back"],
    ["4", "view-top"],
    ["5", "view-bottom"],
    ["6", "view-left"],
    ["7", "view-right"],
    ["o", "projection-toggle"],
    ["O", "projection-toggle"],
    ["k", "orbit-mode-toggle"],
    ["K", "orbit-mode-toggle"],
    ["w", "wire-toggle"],
    ["x", "xray-toggle"],
    ["X", "xray-toggle"],
    [",", "opacity-down"],
    [".", "opacity-up"],
    ["e", "edges-toggle"],
    ["a", "axes-toggle"],
    ["A", "axes-toggle"],
    ["g", "grid-toggle"],
    ["G", "grid-toggle"],
    ["s", "section-toggle"],
    ["m", "measure-toggle"],
    ["[", "part-prev"],
    ["]", "part-next"],
    ["b", "saved-views-toggle"],
    ["B", "saved-views-toggle"],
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
    [{ key: "#", code: "Digit3", altKey: true, shiftKey: true }, "view-back"],
    [{ key: "$", code: "Digit4", altKey: true, shiftKey: true }, "view-top"],
    [{ key: "%", code: "Digit5", altKey: true, shiftKey: true }, "view-bottom"],
    [{ key: "^", code: "Digit6", altKey: true, shiftKey: true }, "view-left"],
    [{ key: "&", code: "Digit7", altKey: true, shiftKey: true }, "view-right"],
    [{ key: "O", altKey: true, shiftKey: true }, "projection-toggle"],
    [{ key: "K", altKey: true, shiftKey: true }, "orbit-mode-toggle"],
    [{ key: "˚", code: "KeyK", altKey: true, shiftKey: true }, "orbit-mode-toggle"],
    [{ key: "W", altKey: true, shiftKey: true }, "wire-toggle"],
    [{ key: "„", code: "KeyW", altKey: true, shiftKey: true }, "wire-toggle"],
    [{ key: "X", altKey: true, shiftKey: true }, "xray-toggle"],
    [{ key: "≈", code: "KeyX", altKey: true, shiftKey: true }, "xray-toggle"],
    [{ key: "<", code: "Comma", altKey: true, shiftKey: true }, "opacity-down"],
    [{ key: ">", code: "Period", altKey: true, shiftKey: true }, "opacity-up"],
    [{ key: "E", altKey: true, shiftKey: true }, "edges-toggle"],
    [{ key: "A", altKey: true, shiftKey: true }, "axes-toggle"],
    [{ key: "G", altKey: true, shiftKey: true }, "grid-toggle"],
    [{ key: "©", code: "KeyG", altKey: true, shiftKey: true }, "grid-toggle"],
    [{ key: "S", altKey: true, shiftKey: true }, "section-toggle"],
    [{ key: "M", altKey: true, shiftKey: true }, "measure-toggle"],
    [{ key: "{", code: "BracketLeft", altKey: true, shiftKey: true }, "part-prev"],
    [{ key: "}", code: "BracketRight", altKey: true, shiftKey: true }, "part-next"],
    [{ key: "”", code: "BracketLeft", altKey: true, shiftKey: true }, "part-prev"],
    [{ key: "’", code: "BracketRight", altKey: true, shiftKey: true }, "part-next"],
    [{ key: "B", altKey: true, shiftKey: true }, "saved-views-toggle"],
    [{ key: "ı", code: "KeyB", altKey: true, shiftKey: true }, "saved-views-toggle"],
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
