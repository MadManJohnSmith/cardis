/* What each documented keyboard shortcut does once it is resolved
   (docs/viewer-manual.md, "Keyboard shortcuts"). test_viewer_keyboard.mjs
   covers key -> action; this covers action -> effect, by running the keydown
   handler and its helpers straight out of viewer.js against small stubs. */

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import { isFitAllShortcut, resolveShortcutAction } from "../site/viewer/shortcuts.js";
import { clampXrayOpacity } from "../site/viewer/display_snapshot.js";

const read = (path) => fs.readFileSync(new URL(path, import.meta.url), "utf8");
const source = read("../site/viewer/viewer.js");
const html = read("../site/viewer/viewer.html");

function slice(from, to) {
  const start = source.indexOf(from);
  const end = source.indexOf(to, start);
  assert.ok(start >= 0 && end > start, `viewer.js must contain ${from}`);
  return source.slice(start, end);
}

const handlerSource = slice('document.addEventListener("keydown", (ev) => {\n  if (overlayController', "\n});\n") + "\n});\n";

/* Run the handler with a document whose buttons record their clicks. */
function viewer({ batch = null, disabled = [], hidden = [] } = {}) {
  const log = [];
  let listener;
  const button = (id) => ({
    disabled: disabled.includes(id),
    hidden: hidden.includes(id),
    click: () => log.push(`click:${id}`),
  });
  vm.runInNewContext(handlerSource, {
    document: {
      activeElement: null,
      getElementById: button,
      addEventListener: (type, fn) => { if (type === "keydown") listener = fn; },
    },
    overlayController: { isAnyDialogOpen: () => false, isPopoverOpen: () => false },
    viewportContextMenu: null,
    measuring: false,
    shortcutMode: "on",
    resolveShortcutAction,
    isFitAllShortcut,
    els: { canvas: {} },
    stageEl: null,
    activePartBatch: batch,
    loadPartBatchEntry: (i) => log.push(`part:${i}`),
    stepOpacity: (d) => log.push(`opacity:${d}`),
    fitToWindow: ({ forceFull }) => log.push(`fit:${forceFull}`),
    toggleSavedViewsPanel: () => log.push("saved-views"),
    keysHelp: {},
    toggleKeys: () => log.push("keys"),
  });
  return {
    log,
    press(key, extra = {}) {
      let prevented = false;
      listener({ key, target: { tagName: "BODY" }, preventDefault: () => { prevented = true; }, ...extra });
      return prevented;
    },
  };
}

test("each toolbar shortcut clicks a button that exists in viewer.html", () => {
  const keys = {
    1: "view-iso", 2: "view-front", 3: "view-back", 4: "view-top",
    5: "view-bottom", 6: "view-left", 7: "view-right",
    o: "projection-toggle", k: "orbit-mode-toggle", w: "wire-toggle",
    x: "xray-toggle", e: "edges-toggle", a: "axes-toggle", g: "grid-toggle",
    s: "section-toggle", m: "measure-toggle",
  };
  for (const [key, id] of Object.entries(keys)) {
    const v = viewer();
    assert.equal(v.press(key), true, `${key} is consumed`);
    assert.deepEqual(v.log, [`click:${id}`], `${key} clicks ${id}`);
    assert.ok(html.includes(`id="${id}"`), `viewer.html has #${id}`);
  }
});

test("a shortcut does not click a disabled or hidden button", () => {
  for (const state of [{ disabled: ["xray-toggle"] }, { hidden: ["xray-toggle"] }]) {
    const v = viewer(state);
    v.press("x");
    assert.deepEqual(v.log, []);
  }
});

test("opacity, saved views, shortcut help and fit keys reach their actions", () => {
  const v = viewer();
  v.press(",");
  v.press(".");
  v.press("b");
  v.press("?");
  v.press("f");
  v.press("F", { shiftKey: true });
  v.press("F", { shiftKey: true, altKey: true });
  assert.deepEqual(v.log, [
    "opacity:-10", "opacity:10", "saved-views", "keys", "fit:false", "fit:true", "fit:false",
  ]);
});

test("[ and ] step through loaded parts without wrapping around", () => {
  const press = (index, key, count = 3) => {
    const v = viewer({ batch: { index, entries: new Array(count).fill({}) } });
    v.press(key);
    return v.log;
  };
  assert.deepEqual(press(1, "["), ["part:0"]);
  assert.deepEqual(press(1, "]"), ["part:2"]);
  assert.deepEqual(press(0, "["), []);
  assert.deepEqual(press(2, "]"), []);
  assert.deepEqual(press(0, "]", 1), []);
  const none = viewer();
  assert.equal(none.press("]"), false, "with no batch the key is left to the browser");
});

test("opacity steps by 10% and reaching 100% turns translucency off", () => {
  const step = (delta, { enabled, opacity, disabled = false }) => {
    const calls = [];
    vm.runInNewContext(`${slice("function stepOpacity(", "\nfunction rebuildPartEdges(")}\nstepOpacity(${delta});`, {
      els: { xrayBtn: { disabled } },
      displaySettings: { xrayEnabled: enabled, xrayOpacity: opacity },
      clampXrayOpacity,
      setXrayState: (on, pct) => calls.push(pct === undefined ? [on] : [on, pct]),
    });
    return calls;
  };
  assert.deepEqual(step(-10, { enabled: false, opacity: 30 }), [[true, 90]], "starts from fully opaque");
  assert.deepEqual(step(10, { enabled: true, opacity: 50 }), [[true, 60]]);
  assert.deepEqual(step(10, { enabled: true, opacity: 90 }), [[false]]);
  assert.deepEqual(step(-10, { enabled: true, opacity: 10 }), [[true, clampXrayOpacity(0, 10)]], "never below the minimum");
  assert.equal(clampXrayOpacity(0, 10), 10, "manual: opacity range is 10%-100%");
  assert.deepEqual(step(-10, { enabled: false, opacity: 50, disabled: true }), [], "nothing loaded");
});

test("B folds and unfolds the saved views panel, only when a model shows it", () => {
  const run = ({ panelHidden = false, expanded }) => {
    const attrs = { "aria-expanded": String(expanded) };
    const calls = [];
    const savedViewsBody = { hidden: !expanded };
    vm.runInNewContext(`${slice("function toggleSavedViewsPanel(", "\nfunction captureCurrentViewState(")}\ntoggleSavedViewsPanel();`, {
      savedViewsPanel: { hidden: panelHidden },
      savedViewsBody,
      savedViewsToggle: {
        getAttribute: (n) => attrs[n],
        setAttribute: (n, val) => { attrs[n] = val; },
      },
      expandSavedViewsPanel: () => calls.push("expand"),
    });
    return { expanded: attrs["aria-expanded"], hidden: savedViewsBody.hidden, calls };
  };
  assert.deepEqual(run({ expanded: true }), { expanded: "false", hidden: true, calls: [] });
  assert.deepEqual(run({ expanded: false }).calls, ["expand"]);
  assert.deepEqual(run({ panelHidden: true, expanded: true }), { expanded: "true", hidden: false, calls: [] });
});

test("F frames the selected part; Shift+F frames the whole model", () => {
  const fit = (forceFull, { selected }) => {
    const calls = [];
    vm.runInNewContext(
      `${slice("function fitToWindow(", "\n/* The even-shading option")}\nfitToWindow({ forceFull: ${forceFull} });`,
      {
        viewerState: { mode: "assembly" },
        assemblyUI: { getSelectedInstance: () => (selected ? { instance_name: "pin.1" } : null) },
        assemblyScene: { frameInstance: (name) => { calls.push(`instance:${name}`); return {}; } },
        currentFit: () => ({ center: "c", radius: 5 }),
        orbit: { frame: () => calls.push("whole") },
        requestRender: () => {},
        publishState: () => {},
      },
    );
    return calls;
  };
  assert.deepEqual(fit(false, { selected: true }), ["instance:pin.1"]);
  assert.deepEqual(fit(true, { selected: true }), ["whole"]);
  assert.deepEqual(fit(false, { selected: false }), ["whole"]);
});
