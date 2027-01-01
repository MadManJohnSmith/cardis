import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import test from "node:test";

import {
  clampPartIndex,
  createPartBatchState,
  extractParentDir,
  formatPartCounter,
  formatPartOptionLabels,
} from "../site/viewer/part_switcher.js";

/* ---- 1. Pure unit tests for site/viewer/part_switcher.js ---------- */

test("extractParentDir returns normalized relative folder or empty string at root", () => {
  assert.equal(extractParentDir("bracket.CATPart"), "");
  assert.equal(extractParentDir("./bracket.CATPart"), "");
  assert.equal(extractParentDir("/sub/dir/bracket.CATPart"), "sub/dir");
  assert.equal(extractParentDir("a\\b\\part.CATPart"), "a/b");
});

test("formatPartOptionLabels keeps unique names plain and disambiguates duplicates by folder path", () => {
  assert.deepEqual(
    formatPartOptionLabels([
      { name: "housing.CATPart", path: "housing.CATPart" },
      { name: "flange.CATPart", path: "sub/flange.CATPart" },
      { name: "pin.CATPart", path: "pin.CATPart" },
    ]),
    ["housing.CATPart", "flange.CATPart", "pin.CATPart"],
  );

  assert.deepEqual(
    formatPartOptionLabels([
      { name: "bracket.CATPart", path: "left/bracket.CATPart" },
      { name: "bracket.CATPart", path: "right/sub/bracket.CATPart" },
      { name: "bolt.CATPart", path: "hardware/bolt.CATPart" },
    ]),
    [
      "bracket.CATPart (left)",
      "bracket.CATPart (right/sub)",
      "bolt.CATPart",
    ],
  );

  // One at root + one in subfolder
  assert.deepEqual(
    formatPartOptionLabels([
      { name: "bracket.CATPart", path: "bracket.CATPart" },
      { name: "bracket.CATPart", path: "alt/bracket.CATPart" },
    ]),
    ["bracket.CATPart", "bracket.CATPart (alt)"],
  );

  // Identical paths (e.g., two root-level files with the same name)
  assert.deepEqual(
    formatPartOptionLabels([
      { name: "dup.CATPart", path: "dup.CATPart" },
      { name: "dup.CATPart", path: "dup.CATPart" },
    ]),
    ["dup.CATPart (#1)", "dup.CATPart (#2)"],
  );
});

test("createPartBatchState, clampPartIndex, and formatPartCounter handle bounds", () => {
  assert.equal(createPartBatchState({}, []), null);
  assert.equal(createPartBatchState({}, [{ name: "only.CATPart", path: "only.CATPart" }]), null);

  const batch = createPartBatchState(
    { id: "cat" },
    [
      { name: "a.CATPart", path: "a.CATPart" },
      { name: "b.CATPart", path: "b.CATPart" },
      { name: "c.CATPart", path: "c.CATPart" },
    ],
    99,
  );
  assert.equal(batch.index, 2);
  assert.deepEqual(batch.labels, ["a.CATPart", "b.CATPart", "c.CATPart"]);
  assert.equal(clampPartIndex(-5, 3), 0);
  assert.equal(clampPartIndex(1, 3), 1);
  assert.equal(clampPartIndex(10, 3), 2);
  assert.equal(formatPartCounter(0, 5), "1 / 5");
  assert.equal(formatPartCounter(4, 5), "5 / 5");
  assert.equal(formatPartCounter(0, 0), "0 / 0");
});

/* ---- 2. Integration tests against site/viewer/viewer.js ----------- */

const harness = {
  decodePartImpl: null,
  decodeProductImpl: null,
};

const PORT_STUB_URL = "test-stub://part-switcher-port";
const THREE_STUB_URL = "test-stub://part-switcher-three";
const REAL_THREE_URL = new URL("../site/viewer/three.module.min.js", import.meta.url).href;

globalThis.__CARDIS_PART_SWITCHER_HARNESS__ = harness;

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === "./pkg/port.js" && context.parentURL?.includes("/site/viewer/viewer.js")) {
      return { url: PORT_STUB_URL, shortCircuit: true };
    }
    if (specifier === "./three.module.min.js" && context.parentURL?.includes("/site/viewer/viewer.js")) {
      return { url: THREE_STUB_URL, shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
  load(url, context, nextLoad) {
    if (url === PORT_STUB_URL) {
      return {
        format: "module",
        shortCircuit: true,
        source: `
          const h = globalThis.__CARDIS_PART_SWITCHER_HARNESS__;
          export default async function init() {}
          export function decode_export(bytes) {
            return decode_part(bytes).export;
          }
          export function decode_inspect(bytes) {
            return decode_part(bytes).inspect;
          }
          export function decode_part(bytes) {
            if (typeof h.decodePartImpl === "function") {
              return h.decodePartImpl(bytes);
            }
            const tag = new TextDecoder().decode(bytes);
            const verts = tag.length + 3;
            return {
              export: {
                vertices: new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]),
                triangles: new Uint32Array([0, 1, 2]),
                curves: [],
                summary: {
                  vertex_count: verts,
                  triangle_count: 1,
                  degenerate_triangle_count: 0,
                  mesh: { manifold: true, closed: false, oriented: true, edge_count: 3, boundary_edge_count: 3 },
                  warnings: [],
                  quality: { status: "complete", declined: {}, declined_total: 0, dup_pin_loops: 0, inferred_grid_meshes: 0, untrimmed_bspline_surfaces: 0 },
                  bounding_box: { min: [0, 0, 0], max: [1, 1, 0] },
                },
              },
              exportError: null,
              inspect: {
                schema_version: 1,
                document_name: tag || "Sample.CATPart",
                detected_version: "V5",
                kind: "CATPart",
                file_size: bytes.byteLength,
                containers: [],
              },
              inspectError: null,
            };
          }
          export function decode_product_structure(bytes) {
            if (typeof h.decodeProductImpl === "function") {
              return h.decodeProductImpl(bytes);
            }
            return { schema_version: 1, document_name: "Asm.CATProduct", instances: [] };
          }
        `,
      };
    }
    if (url === THREE_STUB_URL) {
      return {
        format: "module",
        shortCircuit: true,
        source: `
          export * from ${JSON.stringify(REAL_THREE_URL)};
          export class WebGLRenderer {
            constructor() {
              this.domElement = { width: 640, height: 420 };
              this.localClippingEnabled = false;
              this.clippingPlanes = [];
            }
            setClearColor() {}
            setPixelRatio() {}
            setSize() {}
            render() {}
            dispose() {}
          }
        `,
      };
    }
    return nextLoad(url, context);
  },
});

function createFakeElement(tag = "div", id = "") {
  const classes = new Set();
  const listeners = new Map();
  const attrs = new Map();
  const el = {
    tagName: tag.toUpperCase(),
    id,
    hidden: false,
    disabled: false,
    textContent: "",
    innerHTML: "",
    value: "",
    title: "",
    type: "",
    checked: false,
    open: false,
    files: [],
    dataset: {},
    style: { setProperty() {} },
    children: [],
    classList: {
      add(...names) { names.forEach((n) => classes.add(n)); },
      remove(...names) { names.forEach((n) => classes.delete(n)); },
      toggle(name, force) {
        if (force === undefined) {
          if (classes.has(name)) { classes.delete(name); return false; }
          classes.add(name);
          return true;
        }
        if (force) classes.add(name);
        else classes.delete(name);
        return Boolean(force);
      },
      contains(name) { return classes.has(name); },
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = listeners.get(type);
      if (!list) return;
      const idx = list.indexOf(fn);
      if (idx !== -1) list.splice(idx, 1);
    },
    dispatch(type, event = {}) {
      const ev = { target: el, preventDefault() {}, stopPropagation() {}, ...event };
      for (const fn of listeners.get(type) || []) {
        fn(ev);
      }
      return ev;
    },
    click() {
      if (el.disabled) return;
      el.dispatch("click");
    },
    setAttribute(name, value) {
      attrs.set(name, String(value));
      if (name === "hidden") el.hidden = true;
    },
    getAttribute(name) {
      return attrs.has(name) ? attrs.get(name) : null;
    },
    removeAttribute(name) {
      attrs.delete(name);
      if (name === "hidden") el.hidden = false;
    },
    getBoundingClientRect() {
      return { left: 0, top: 0, width: 640, height: 420, right: 640, bottom: 420 };
    },
    appendChild(child) {
      el.children.push(child);
      return child;
    },
    append(...nodes) {
      el.children.push(...nodes);
    },
    replaceChildren(...nodes) {
      el.children = nodes.slice();
    },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    closest() { return null; },
    contains(other) { return other === el || el.children.includes(other); },
    focus() {},
    setPointerCapture() {},
    releasePointerCapture() {},
  };
  return el;
}

function buildMinimalZip(entries) {
  const encoder = new TextEncoder();
  const localParts = [];
  const centralParts = [];
  let offset = 0;

  for (const entry of entries) {
    const nameBytes = encoder.encode(entry.path);
    const data = entry.bytes instanceof Uint8Array ? entry.bytes : encoder.encode(String(entry.bytes || ""));
    const method = entry.method ?? 0; // 0 = STORE

    const local = new Uint8Array(30 + nameBytes.length + data.length);
    const ldv = new DataView(local.buffer);
    ldv.setUint32(0, 0x04034b50, true);
    ldv.setUint16(4, 20, true);
    ldv.setUint16(6, 0, true);
    ldv.setUint16(8, method, true);
    ldv.setUint32(18, data.length, true);
    ldv.setUint32(22, data.length, true);
    ldv.setUint16(26, nameBytes.length, true);
    local.set(nameBytes, 30);
    local.set(data, 30 + nameBytes.length);
    localParts.push(local);

    const central = new Uint8Array(46 + nameBytes.length);
    const cdv = new DataView(central.buffer);
    cdv.setUint32(0, 0x02014b50, true);
    cdv.setUint16(4, 20, true);
    cdv.setUint16(6, 20, true);
    cdv.setUint16(8, 0, true);
    cdv.setUint16(10, method, true);
    cdv.setUint32(20, data.length, true);
    cdv.setUint32(24, data.length, true);
    cdv.setUint16(28, nameBytes.length, true);
    cdv.setUint32(42, offset, true);
    central.set(nameBytes, 46);
    centralParts.push(central);

    offset += local.length;
  }

  const centralSize = centralParts.reduce((s, p) => s + p.length, 0);
  const eocd = new Uint8Array(22);
  const edv = new DataView(eocd.buffer);
  edv.setUint32(0, 0x06054b50, true);
  edv.setUint16(8, entries.length, true);
  edv.setUint16(10, entries.length, true);
  edv.setUint32(12, centralSize, true);
  edv.setUint32(16, offset, true);

  const total = offset + centralSize + eocd.length;
  const out = new Uint8Array(total);
  let pos = 0;
  for (const p of localParts) { out.set(p, pos); pos += p.length; }
  for (const p of centralParts) { out.set(p, pos); pos += p.length; }
  out.set(eocd, pos);
  return out;
}

function makeTrackedPartFile(name, payload, { delayMs = 0, onRead = null } = {}) {
  const bytes = new TextEncoder().encode(payload);
  const file = new File([bytes], name);
  const origArrayBuffer = file.arrayBuffer.bind(file);
  file.arrayBuffer = async () => {
    if (onRead) onRead(name);
    if (delayMs > 0) {
      await new Promise((resolve) => setTimeout(resolve, delayMs));
    }
    return origArrayBuffer();
  };
  return file;
}

async function bootViewer() {
  const elements = new Map();
  const knownIds = [
    ["drop", "button"],
    ["drop-compact-prompt", "span"],
    ["file-input", "input"],
    ["assembly-folder-input", "input"],
    ["s42-folder-input", "input"],
    ["s42-folder-button", "button"],
    ["assembly-view-note", "p"],
    ["part-switcher", "div"],
    ["part-switcher-select", "select"],
    ["part-switcher-count", "span"],
    ["part-switcher-prev", "button"],
    ["part-switcher-next", "button"],
    ["status", "div"],
    ["ingest-warning", "div"],
    ["ingest-warning-text", "p"],
    ["ingest-warning-dismiss", "button"],
    ["scene", "canvas"],
    ["scene-loader", "div"],
    ["scene-loader-title", "div"],
    ["scene-loader-bar", "div"],
    ["scene-loader-fill", "div"],
    ["scene-loader-count", "span"],
    ["scene-loader-pct", "span"],
    ["gizmo-overlay", "div"],
    ["error-panel", "div"],
    ["error-class", "code"],
    ["error-detail", "p"],
    ["error-next", "p"],
    ["error-report-link", "a"],
    ["error-add-missing", "button"],
    ["error-try-another", "button"],
    ["error-load-sample", "button"],
    ["gate", "div"],
    ["gate-panel", "section"],
    ["mass-panel", "section"],
    ["geometry-panel", "section"],
    ["geometry-props", "div"],
    ["feature-panel", "section"],
    ["feature-tree", "div"],
    ["feature-detail", "div"],
    ["bodies-panel", "section"],
    ["bodies-list", "div"],
    ["meta", "div"],
    ["meta-panel", "section"],
    ["display-label", "div"],
    ["display-label-text", "span"],
    ["quality-badge", "div"],
    ["curve-toggle", "button"],
    ["wire-toggle", "button"],
    ["edges-toggle", "button"],
    ["shading-toggle", "button"],
    ["material-toggle", "button"],
    ["axes-toggle", "button"],
    ["export-open", "button"],
    ["export-modal", "div"],
    ["save-png", "button"],
    ["measure-toggle", "button"],
    ["measure-tools", "span"],
    ["share-view", "button"],
    ["assembly-search", "input"],
    ["assembly-search-count", "span"],
    ["size-readout", "span"],
    ["view-iso", "button"],
    ["view-front", "button"],
    ["view-back", "button"],
    ["view-top", "button"],
    ["view-bottom", "button"],
    ["view-left", "button"],
    ["view-right", "button"],
    ["projection-toggle", "button"],
    ["curve-state", "span"],
    ["assembly-panel", "section"],
    ["inspector-panel", "section"],
    ["assembly-tree-container", "div"],
    ["assembly-summary-bar", "div"],
    ["assembly-mass-rollup", "div"],
    ["assembly-missing-banner", "div"],
    ["assembly-actions", "div"],
    ["assembly-switcher-container", "div"],
    ["instance-inspector", "div"],
    ["exploded-view-toolbar", "div"],
    ["section-toggle", "button"],
    ["section-panel", "div"],
    ["share-msg", "span"],
    ["keys-toggle", "button"],
    ["keys-help", "div"],
    ["shortcut-mode", "select"],
  ];

  for (const [id, tag] of knownIds) {
    const el = createFakeElement(tag, id);
    if (
      id === "part-switcher" ||
      id === "ingest-warning" ||
      id === "error-panel" ||
      id === "assembly-view-note" ||
      id === "keys-help"
    ) {
      el.hidden = true;
    }
    elements.set(id, el);
  }

  const docListeners = new Map();
  const winListeners = new Map();
  const fakeBody = createFakeElement("body");
  const fakeDoc = {
    documentElement: {
      lang: "en",
      getAttribute() { return null; },
      style: { setProperty() {} },
    },
    body: fakeBody,
    activeElement: fakeBody,
    getElementById(id) { return elements.get(id) || null; },
    createElement(tag) { return createFakeElement(tag); },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    addEventListener(type, fn) {
      if (!docListeners.has(type)) docListeners.set(type, []);
      docListeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = docListeners.get(type);
      if (!list) return;
      const idx = list.indexOf(fn);
      if (idx !== -1) list.splice(idx, 1);
    },
    dispatch(type, event = {}) {
      const ev = { target: fakeBody, preventDefault() {}, stopPropagation() {}, ...event };
      for (const fn of docListeners.get(type) || []) fn(ev);
      return ev;
    },
  };

  const fakeWindow = {
    document: fakeDoc,
    devicePixelRatio: 1,
    location: {
      href: "http://127.0.0.1/viewer/viewer.html",
      search: "",
      hash: "",
    },
    history: { replaceState() {} },
    addEventListener(type, fn) {
      if (!winListeners.has(type)) winListeners.set(type, []);
      winListeners.get(type).push(fn);
    },
    removeEventListener() {},
    requestAnimationFrame() { return 1; },
    cancelAnimationFrame() {},
    matchMedia() { return { matches: false, addEventListener() {} }; },
    getComputedStyle() {
      return { getPropertyValue() { return "#111214"; } };
    },
    viewer: null,
  };

  globalThis.window = fakeWindow;
  globalThis.document = fakeDoc;
  globalThis.HTMLElement = Object;
  globalThis.FileList = class FakeFileList extends Array {};
  globalThis.ResizeObserver = class { observe() {} disconnect() {} };
  globalThis.MutationObserver = class { observe() {} disconnect() {} };
  globalThis.requestAnimationFrame = () => 1;
  globalThis.cancelAnimationFrame = () => {};
  globalThis.getComputedStyle = fakeWindow.getComputedStyle;
  globalThis.matchMedia = fakeWindow.matchMedia;

  const cacheBust = `?t=${Date.now()}-${Math.random()}`;
  await import(`../site/viewer/viewer.js${cacheBust}`);

  return {
    elements,
    doc: fakeDoc,
    window: fakeWindow,
    async dropFiles(files) {
      const input = elements.get("file-input");
      input.files = files;
      input.dispatch("change");
      await waitForSettled(() => fakeWindow.viewer?.status);
    },
  };
}

async function waitForSettled(getStatus, timeoutMs = 1500) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    await new Promise((r) => setTimeout(r, 15));
    const s = getStatus();
    if (s === "loaded" || s === "failed") return;
  }
}

test("multi-part drop retains all parts, lazily decodes only active part, hides skipped warning, and switches via buttons/select/keys", async () => {
  harness.decodePartImpl = null;
  const env = await bootViewer();
  const readLog = [];

  const f1 = makeTrackedPartFile("part_one.CATPart", "ONE", { onRead: (n) => readLog.push(n) });
  const f2 = makeTrackedPartFile("part_two.CATPart", "TWO_DATA", { onRead: (n) => readLog.push(n) });
  const f3 = makeTrackedPartFile("part_three.CATPart", "THREE_LONG", { onRead: (n) => readLog.push(n) });

  await env.dropFiles([f1, f2, f3]);

  const switcher = env.elements.get("part-switcher");
  const select = env.elements.get("part-switcher-select");
  const count = env.elements.get("part-switcher-count");
  const prev = env.elements.get("part-switcher-prev");
  const next = env.elements.get("part-switcher-next");
  const warning = env.elements.get("ingest-warning");
  const status = env.elements.get("status");

  assert.equal(switcher.hidden, false, "switcher bar is visible for 3 parts");
  assert.equal(warning.hidden, true, "skipped-files warning is not shown");
  assert.equal(count.textContent, "1 / 3");
  assert.equal(prev.disabled, true);
  assert.equal(next.disabled, false);
  assert.equal(select.children.length, 3);
  assert.equal(select.value, "0");
  assert.equal(env.window.viewer.fileName, "part_one.CATPart");
  assert.doesNotMatch(status.textContent, /extra \.CATPart/i);
  assert.deepEqual(readLog, ["part_one.CATPart"], "only active part was lazily read");

  // Click Next
  next.click();
  await waitForSettled(() => env.window.viewer.fileName === "part_two.CATPart" ? env.window.viewer.status : "decoding");
  assert.equal(count.textContent, "2 / 3");
  assert.equal(prev.disabled, false);
  assert.equal(next.disabled, false);
  assert.equal(select.value, "1");
  assert.equal(env.window.viewer.fileName, "part_two.CATPart");
  assert.deepEqual(readLog, ["part_one.CATPart", "part_two.CATPart"]);

  // Press ] keyboard shortcut -> part 3
  env.doc.dispatch("keydown", { key: "]", code: "BracketRight" });
  await waitForSettled(() => env.window.viewer.fileName === "part_three.CATPart" ? env.window.viewer.status : "decoding");
  assert.equal(count.textContent, "3 / 3");
  assert.equal(prev.disabled, false);
  assert.equal(next.disabled, true);
  assert.equal(env.window.viewer.fileName, "part_three.CATPart");
  assert.deepEqual(readLog, ["part_one.CATPart", "part_two.CATPart", "part_three.CATPart"]);

  // Press [ keyboard shortcut -> back to part 2
  env.doc.dispatch("keydown", { key: "[", code: "BracketLeft" });
  await waitForSettled(() => env.window.viewer.fileName === "part_two.CATPart" ? env.window.viewer.status : "decoding");
  assert.equal(count.textContent, "2 / 3");
  assert.equal(env.window.viewer.fileName, "part_two.CATPart");

  // Select dropdown directly -> part 0
  select.value = "0";
  select.dispatch("change");
  await waitForSettled(() => env.window.viewer.fileName === "part_one.CATPart" ? env.window.viewer.status : "decoding");
  assert.equal(count.textContent, "1 / 3");
  assert.equal(env.window.viewer.fileName, "part_one.CATPart");

  // Dropping a single .CATPart hides the switcher bar and clears batch state
  const single = makeTrackedPartFile("solo.CATPart", "SOLO");
  await env.dropFiles([single]);
  assert.equal(switcher.hidden, true, "single part drop hides switcher bar");
  assert.equal(env.window.viewer.partBatch, null);
  assert.equal(env.window.viewer.fileName, "solo.CATPart");
});

test("rapid Next clicks cancel stale decodes via load epoch and settle on final part", async () => {
  harness.decodePartImpl = null;
  const env = await bootViewer();

  const f1 = makeTrackedPartFile("p1.CATPart", "P1", { delayMs: 0 });
  const f2 = makeTrackedPartFile("p2.CATPart", "P2_SLOW", { delayMs: 80 });
  const f3 = makeTrackedPartFile("p3.CATPart", "P3_FAST", { delayMs: 10 });

  await env.dropFiles([f1, f2, f3]);
  assert.equal(env.window.viewer.fileName, "p1.CATPart");

  const next = env.elements.get("part-switcher-next");
  const count = env.elements.get("part-switcher-count");

  // Rapidly click Next twice: p1 -> p2 (slow 80ms) -> p3 (fast 10ms)
  next.click();
  next.click();

  assert.equal(count.textContent, "3 / 3", "counter immediately advances to final part");
  // Wait longer than slow p2 delay so if stale guard failed, p2 would overwrite p3
  await new Promise((r) => setTimeout(r, 140));

  assert.equal(env.window.viewer.status, "loaded");
  assert.equal(env.window.viewer.fileName, "p3.CATPart", "final part wins over slower stale decode");
  assert.equal(env.window.viewer.partBatch.index, 2);
});

test("decode failure on one part keeps switcher bar visible and usable to open other parts", async () => {
  harness.decodePartImpl = (bytes) => {
    const tag = new TextDecoder().decode(bytes);
    if (tag === "BROKEN") {
      return {
        export: null,
        exportError: { error_class: "unsupported-surface", detail: "Synthetic broken part" },
        inspect: {
          schema_version: 1,
          document_name: "broken.CATPart",
          detected_version: "V5",
          kind: "CATPart",
          file_size: bytes.byteLength,
          containers: [],
        },
        inspectError: null,
      };
    }
    return {
      export: {
        vertices: new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]),
        triangles: new Uint32Array([0, 1, 2]),
        curves: [],
        summary: {
          vertex_count: 3,
          triangle_count: 1,
          degenerate_triangle_count: 0,
          mesh: { manifold: true, closed: false, oriented: true, edge_count: 3, boundary_edge_count: 3 },
          warnings: [],
          quality: { status: "complete", declined: {}, declined_total: 0, dup_pin_loops: 0, inferred_grid_meshes: 0, untrimmed_bspline_surfaces: 0 },
          bounding_box: { min: [0, 0, 0], max: [1, 1, 0] },
        },
      },
      exportError: null,
      inspect: {
        schema_version: 1,
        document_name: tag,
        detected_version: "V5",
        kind: "CATPart",
        file_size: bytes.byteLength,
        containers: [],
      },
      inspectError: null,
    };
  };

  const env = await bootViewer();
  const f1 = makeTrackedPartFile("broken.CATPart", "BROKEN");
  const f2 = makeTrackedPartFile("good.CATPart", "GOOD");

  await env.dropFiles([f1, f2]);

  const switcher = env.elements.get("part-switcher");
  const errorPanel = env.elements.get("error-panel");
  const errorClass = env.elements.get("error-class");
  const next = env.elements.get("part-switcher-next");

  assert.equal(env.window.viewer.status, "failed");
  assert.equal(errorPanel.hidden, false, "error panel shown for broken part");
  assert.equal(errorClass.textContent, "unsupported-surface");
  assert.equal(switcher.hidden, false, "switcher bar stays visible on part decode error");
  assert.equal(next.disabled, false);

  // Switch to the valid part
  next.click();
  await waitForSettled(() => env.window.viewer.fileName === "good.CATPart" ? env.window.viewer.status : "decoding");
  assert.equal(env.window.viewer.status, "loaded");
  assert.equal(env.window.viewer.fileName, "good.CATPart");
  assert.equal(errorPanel.hidden, true, "error panel cleared when valid part loads");
  assert.equal(switcher.hidden, false);
});

test("part-only ZIP with duplicate filenames and unsupported compression disambiguates names and preserves ZIP warning", async () => {
  harness.decodePartImpl = null;
  const env = await bootViewer();

  const zipBytes = buildMinimalZip([
    { path: "left/bracket.CATPart", bytes: "LEFT", method: 0 },
    { path: "right/bracket.CATPart", bytes: "RIGHT", method: 0 },
    { path: "deflate64/unsupported.CATPart", bytes: "BADZIP", method: 9 }, // Deflate64 unsupported
  ]);
  const zipFile = new File([zipBytes], "parts.zip");

  await env.dropFiles([zipFile]);

  const switcher = env.elements.get("part-switcher");
  const select = env.elements.get("part-switcher-select");
  const warning = env.elements.get("ingest-warning");
  const warningText = env.elements.get("ingest-warning-text");

  assert.equal(switcher.hidden, false);
  assert.deepEqual(
    select.children.map((opt) => opt.textContent),
    ["bracket.CATPart (left)", "bracket.CATPart (right)"],
  );
  assert.equal(warning.hidden, false, "unsupported ZIP compression warning stays visible");
  assert.match(warningText.textContent, /unsupported compression/i);
  assert.doesNotMatch(warningText.textContent, /extra \.CATPart/i);

  // Dropping a .CATProduct assembly hides the switcher bar
  const prodFile = new File([new TextEncoder().encode("PROD")], "asm.CATProduct");
  await env.dropFiles([prodFile]);
  assert.equal(switcher.hidden, true, "assembly load hides part switcher bar");
  assert.equal(env.window.viewer.partBatch, null);
});
