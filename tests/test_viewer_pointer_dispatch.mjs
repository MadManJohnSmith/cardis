/* What a click or tap, the Opacity slider, the mouse navigation selector and
   the wheel do (docs/viewer-manual.md, "Mouse and touch" and "Display
   settings"). test_viewer_cadviews.mjs covers drag, pan and pinch in the orbit
   controller; this covers the handlers in viewer.js, run against small stubs. */

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import * as THREE from "../site/viewer/three.module.min.js";
import { createCadOrbit } from "../site/viewer/cadviews.js";
import { isShortRightClick } from "../site/viewer/context_menu.js";
import { clampXrayOpacity } from "../site/viewer/display_snapshot.js";

const source = fs.readFileSync(new URL("../site/viewer/viewer.js", import.meta.url), "utf8");

function slice(from, to) {
  const start = source.indexOf(from);
  const end = source.indexOf(to, start);
  assert.ok(start >= 0 && end > start, `viewer.js must contain ${from}`);
  return source.slice(start, end);
}

const pickSource = slice('els.canvas.addEventListener("pointerdown"', "\n}\n\n// Section cut:");

function canvasViewer({ picked = null, measuring = false, mode = "assembly" } = {}) {
  const log = [];
  const handlers = {};
  let now = 0;
  vm.runInNewContext(`let leftDown = null; let rightDown = null;\n${pickSource}`, {
    els: { canvas: { addEventListener: (type, fn) => { handlers[type] = fn; } } },
    performance: { now: () => now },
    measuring,
    viewportContextMenu: null,
    viewerState: { status: "loaded", mode },
    pickSceneTarget: () => picked,
    assemblyUI: {
      selectInstance: (id) => log.push(`select:${id}`),
      clearSelection: () => log.push("clear"),
    },
    selectBody: (index) => log.push(`body:${index}`),
    isShortRightClick,
  });
  const event = (extra) => ({
    button: 0, buttons: 1, pointerId: 1, clientX: 100, clientY: 100, isPrimary: true, shiftKey: false, ...extra,
  });
  return {
    log,
    down: (extra) => handlers.pointerdown(event(extra)),
    up: (extra) => handlers.pointerup(event({ buttons: 0, ...extra })),
    wait: (ms) => { now += ms; },
  };
}

const PART = { kind: "assembly-instance", instanceId: "p1" };

test("a click or a tap selects the part under the pointer", () => {
  for (const pointerType of ["mouse", "touch"]) {
    const v = canvasViewer({ picked: PART });
    v.down({ pointerType });
    v.up({ pointerType, clientX: 104 });
    assert.deepEqual(v.log, ["select:p1"], pointerType);
  }
});

test("a click on empty space clears the selection", () => {
  const assembly = canvasViewer();
  assembly.down();
  assembly.up();
  assert.deepEqual(assembly.log, ["clear"]);
  const part = canvasViewer({ mode: "part" });
  part.down();
  part.up();
  assert.deepEqual(part.log, ["body:null"]);
});

test("a drag, a long press, Shift+click or a measuring click selects nothing", () => {
  const cases = [
    ["drag", {}, (v) => { v.down(); v.up({ clientX: 120 }); }],
    ["long press", {}, (v) => { v.down(); v.wait(600); v.up(); }],
    ["shift (pan)", {}, (v) => { v.down({ shiftKey: true }); v.up({ shiftKey: true }); }],
    ["middle held", {}, (v) => { v.down({ buttons: 5 }); v.up(); }],
    ["measuring", { measuring: true }, (v) => { v.down(); v.up(); }],
  ];
  for (const [name, options, act] of cases) {
    const v = canvasViewer({ picked: PART, ...options });
    act(v);
    assert.deepEqual(v.log, [], name);
  }
});

test("the second finger of a pinch never selects or clears", () => {
  for (const picked of [PART, null]) {
    const v = canvasViewer({ picked });
    v.down({ pointerType: "touch", pointerId: 1 });
    v.down({ pointerType: "touch", pointerId: 2, isPrimary: false, clientX: 200 });
    v.up({ pointerType: "touch", pointerId: 2, isPrimary: false, clientX: 200 }); // held still, lifted first
    v.up({ pointerType: "touch", pointerId: 1, clientX: 40 });
    assert.deepEqual(v.log, []);
  }
});

test("the Opacity slider turns translucency on below 100% and off at 100%", () => {
  const calls = [];
  let listener;
  const input = { value: "100", addEventListener: (type, fn) => { if (type === "input") listener = fn; } };
  const block = slice('displayOpacityInput.addEventListener("input"', "\n  }\n}");
  vm.runInNewContext(block, {
    displayOpacityInput: input,
    displaySettings: { xrayOpacity: 40 },
    clampXrayOpacity,
    setXrayState: (...args) => calls.push(args),
  });
  for (const value of ["55", "100", "0", "abc"]) {
    input.value = value;
    listener();
  }
  assert.deepEqual(calls, [[true, 55], [false], [true, 10]]);
});

test("the Mouse navigation selector saves the style and applies it to the camera", () => {
  const log = [];
  let listener;
  const select = { value: "", addEventListener: (type, fn) => { if (type === "change") listener = fn; } };
  vm.runInNewContext(slice("if (navStyleSelect) {", "\nif (navigationStyle !== \"cardis\")"), {
    navStyleSelect: select,
    navigationStyle: "cardis",
    saveNavigationStyle: (style) => { log.push(`save:${style}`); return style; },
    orbit: { setNavigationStyle: (style) => log.push(`orbit:${style}`) },
    syncNavigationHints: (style) => log.push(`hints:${style}`),
    publishState: () => {},
  });
  assert.equal(select.value, "cardis", "shows the stored style");
  select.value = "solidworks";
  listener();
  assert.deepEqual(log, ["save:solidworks", "orbit:solidworks", "hints:solidworks"]);
});

test("the wheel zooms in on scroll up and out on scroll down; a cancelled drag stops", () => {
  const handlers = {};
  const canvas = {
    addEventListener: (type, fn) => { handlers[type] = fn; },
    setPointerCapture() {},
    releasePointerCapture() {},
  };
  const orbit = createCadOrbit(new THREE.PerspectiveCamera(), canvas);
  orbit.frame(new THREE.Vector3(), 10);
  const start = orbit.readout().radius;
  handlers.wheel({ deltaY: -100, preventDefault() {} });
  const near = orbit.readout().radius;
  assert.ok(near < start, "scroll up comes closer");
  handlers.wheel({ deltaY: 200, preventDefault() {} });
  assert.ok(orbit.readout().radius > near, "scroll down moves away");
  handlers.pointerdown({ pointerId: 1, button: 0, clientX: 10, clientY: 10 });
  handlers.pointercancel({ type: "pointercancel", pointerId: 1, buttons: 1 });
  const dir = orbit.readout().dir;
  handlers.pointermove({ pointerId: 1, button: 0, clientX: 90, clientY: 40 });
  assert.deepEqual(orbit.readout().dir, dir);
});
