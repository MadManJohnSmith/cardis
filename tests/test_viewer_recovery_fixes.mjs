import assert from "node:assert/strict";
import fs from "node:fs";
import { registerHooks } from "node:module";
import test from "node:test";
import vm from "node:vm";

const harness = {
  wasmInitCalls: 0,
  wasmInitImpl: async () => {},
  decodeExportCalls: 0,
  decodeExportImpl: null,
  decodeInspectCalls: 0,
  decodeProductCalls: 0,
};

const PORT_STUB_URL = "test-stub://recovery-port";
const THREE_STUB_URL = "test-stub://recovery-three";
const REAL_THREE_URL = new URL("../site/viewer/three.module.min.js", import.meta.url).href;

globalThis.__CARDIS_RECOVERY_HARNESS__ = harness;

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
          const h = globalThis.__CARDIS_RECOVERY_HARNESS__;
          export default async function init() {
            h.wasmInitCalls += 1;
            return h.wasmInitImpl();
          }
          export function decode_export(bytes) {
            h.decodeExportCalls += 1;
            if (typeof h.decodeExportImpl === "function") {
              return h.decodeExportImpl(bytes);
            }
            return {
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
            };
          }
          export function decode_inspect(bytes) {
            h.decodeInspectCalls += 1;
            return {
              schema_version: 1,
              document_name: "Sample.CATPart",
              detected_version: "V5",
              kind: "CATPart",
              file_size: bytes.byteLength,
              containers: [],
            };
          }
          export function decode_part(bytes) {
            return {
              export: decode_export(bytes),
              exportError: null,
              inspect: decode_inspect(bytes),
              inspectError: null,
            };
          }
          export function decode_product_structure(bytes) {
            h.decodeProductCalls += 1;
            return { schema_version: 1, instances: [] };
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
    files: null,
    dataset: {},
    style: {},
    children: [],
    width: 640,
    height: 420,
    clientWidth: 640,
    clientHeight: 420,
    classList: {
      add: (...cs) => cs.forEach((c) => classes.add(c)),
      remove: (...cs) => cs.forEach((c) => classes.delete(c)),
      toggle: (c, force) =>
        force === undefined
          ? classes.has(c) ? classes.delete(c) : classes.add(c)
          : force ? classes.add(c) : classes.delete(c),
      contains: (c) => classes.has(c),
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = listeners.get(type);
      if (list) listeners.set(type, list.filter((f) => f !== fn));
    },
    dispatchEvent(ev) {
      for (const fn of listeners.get(ev.type) || []) fn(ev);
    },
    click() {
      for (const fn of listeners.get("click") || []) fn({ type: "click", target: el, preventDefault() {} });
    },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.get(k) ?? null; },
    removeAttribute(k) { attrs.delete(k); },
    hasAttribute(k) { return attrs.has(k); },
    append(...nodes) { el.children.push(...nodes); },
    appendChild(node) { el.children.push(node); return node; },
    replaceChildren(...nodes) { el.children = [...nodes]; },
    remove() {},
    closest() { return null; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    getBoundingClientRect() { return { left: 0, top: 0, width: 640, height: 420 }; },
    setPointerCapture() {},
    releasePointerCapture() {},
  };
  return el;
}

function installViewerEnv({ search = "", handoff = null } = {}) {
  const byId = new Map();
  const getOrCreate = (id) => {
    if (!byId.has(id)) byId.set(id, createFakeElement("div", id));
    return byId.get(id);
  };

  const doc = {
    head: createFakeElement("head"),
    body: createFakeElement("body"),
    documentElement: createFakeElement("html"),
    getElementById: (id) => getOrCreate(id),
    createElement: (tag) => createFakeElement(tag),
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener() {},
    removeEventListener() {},
  };

  const loc = {
    href: `https://viewer.test/viewer/viewer.html${search}`,
    origin: "https://viewer.test",
    pathname: "/viewer/viewer.html",
    search,
    hash: "",
  };

  const replaceStateCalls = [];
  const history = {
    replaceState(state, title, url) {
      replaceStateCalls.push({ state, title, url });
      const resolved = new URL(url, loc.origin);
      loc.href = resolved.href;
      loc.pathname = resolved.pathname;
      loc.search = resolved.search;
      loc.hash = resolved.hash;
    },
  };

  const win = {
    location: loc,
    history,
    document: doc,
    devicePixelRatio: 1,
    innerWidth: 1280,
    innerHeight: 800,
    viewer: null,
    CardisHandoff: handoff,
    addEventListener() {},
    removeEventListener() {},
    matchMedia: () => ({ matches: false, addEventListener() {} }),
    requestAnimationFrame: () => 0,
    cancelAnimationFrame() {},
  };

  globalThis.window = win;
  globalThis.document = doc;
  globalThis.location = loc;
  globalThis.history = history;
  globalThis.requestAnimationFrame = win.requestAnimationFrame;
  globalThis.cancelAnimationFrame = win.cancelAnimationFrame;
  globalThis.ResizeObserver = class { observe() {} disconnect() {} };
  globalThis.MutationObserver = class { observe() {} disconnect() {} };
  globalThis.FileList = class {};
  globalThis.HTMLElement = class {};

  return { win, doc, loc, byId, getOrCreate, replaceStateCalls };
}

function createFakeZipExceedingEntries(count = 2001) {
  // Build a minimal stored ZIP with `count` empty entries to trigger ZipLimitError.
  const localHeaders = [];
  const cdHeaders = [];
  let offset = 0;

  for (let i = 0; i < count; i++) {
    const nameBuf = Buffer.from(`p${i}.CATPart`, "utf-8");
    const locHdr = Buffer.alloc(30 + nameBuf.length);
    locHdr.writeUInt32LE(0x04034b50, 0);
    locHdr.writeUInt16LE(20, 4);
    locHdr.writeUInt16LE(0, 8);
    locHdr.writeUInt16LE(nameBuf.length, 26);
    nameBuf.copy(locHdr, 30);

    const cdHdr = Buffer.alloc(46 + nameBuf.length);
    cdHdr.writeUInt32LE(0x02014b50, 0);
    cdHdr.writeUInt16LE(20, 4);
    cdHdr.writeUInt16LE(20, 6);
    cdHdr.writeUInt16LE(0, 10);
    cdHdr.writeUInt16LE(nameBuf.length, 28);
    cdHdr.writeUInt32LE(offset, 42);
    nameBuf.copy(cdHdr, 46);

    localHeaders.push(locHdr);
    cdHeaders.push(cdHdr);
    offset += locHdr.length;
  }

  const cdBuf = Buffer.concat(cdHeaders);
  const eocd = Buffer.alloc(22);
  eocd.writeUInt32LE(0x06054b50, 0);
  eocd.writeUInt16LE(count, 8);
  eocd.writeUInt16LE(count, 10);
  eocd.writeUInt32LE(cdBuf.length, 12);
  eocd.writeUInt32LE(offset, 16);

  return Buffer.concat([...localHeaders, cdBuf, eocd]);
}

async function waitForStatus(win, targetStatuses, timeoutMs = 5000) {
  const wanted = new Set(Array.isArray(targetStatuses) ? targetStatuses : [targetStatuses]);
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (win.viewer && wanted.has(win.viewer.status)) return win.viewer;
    await new Promise((r) => setTimeout(r, 10));
  }
  throw new Error(`Timed out waiting for status in [${[...wanted].join(", ")}]; got ${win.viewer?.status}`);
}

let importCounter = 0;
async function bootViewer() {
  importCounter += 1;
  const url = new URL(`../site/viewer/viewer.js?recoveryCase=${importCounter}`, import.meta.url).href;
  await import(url);
}

test("dropping a ZIP exceeding entry limit shows zip-limit-exceeded with local-unzip guidance", async () => {
  harness.wasmInitCalls = 0;
  harness.wasmInitImpl = async () => {};

  const { win, getOrCreate } = installViewerEnv();
  await bootViewer();

  const fileInput = getOrCreate("file-input");
  const zipBytes = createFakeZipExceedingEntries(2001);
  fileInput.files = [new File([zipBytes], "huge.zip", { type: "application/zip" })];
  fileInput.dispatchEvent({ type: "change" });

  const state = await waitForStatus(win, "failed");
  assert.equal(state.error?.error_class, "zip-limit-exceeded");
  assert.equal(getOrCreate("error-class").textContent, "zip-limit-exceeded");
  assert.match(getOrCreate("error-next").textContent, /Unzip it on your computer/i);
  assert.doesNotMatch(getOrCreate("error-next").textContent, /report it on GitHub/i);
});

test("rejected ensureWasmReady() in .CATProduct assembly loader reports viewer-init with browser guidance", async () => {
  harness.wasmInitCalls = 0;
  harness.wasmInitImpl = async () => {
    throw new Error("WebAssembly.instantiate failed");
  };

  const { win, getOrCreate } = installViewerEnv();
  await bootViewer();

  const fileInput = getOrCreate("file-input");
  fileInput.files = [
    new File([new Uint8Array([1, 2, 3, 4])], "Root.CATProduct"),
    new File([new Uint8Array([5, 6, 7, 8])], "PartA.CATPart"),
  ];
  fileInput.dispatchEvent({ type: "change" });

  const state = await waitForStatus(win, "failed");
  assert.equal(state.error?.error_class, "viewer-init");
  assert.equal(getOrCreate("error-class").textContent, "viewer-init");
  assert.match(getOrCreate("error-next").textContent, /Chrome, Firefox, Edge or Safari/);
  assert.equal(getOrCreate("status").textContent, "the viewer failed to initialise");
});

test("rejected ensureWasmReady() in local S42 folder loader reports viewer-init with browser guidance", async () => {
  harness.wasmInitCalls = 0;
  harness.wasmInitImpl = async () => {
    throw new Error("WASM init blocked");
  };

  const { win, getOrCreate } = installViewerEnv();
  await bootViewer();

  const s42Files = [new File([new Uint8Array([1, 2])], "Submarine-Tr-1700-S42.CATProduct")];
  s42Files.push(new File([new Uint8Array([1, 2])], "st-hull-pink-blue-stern.CATPart"));
  for (let i = 0; i < 756; i++) {
    s42Files.push(new File([new Uint8Array([1, 2])], `s42-part-${i}.CATPart`));
  }

  const s42Input = getOrCreate("s42-folder-input");
  s42Input.files = s42Files;
  s42Input.dispatchEvent({ type: "change" });

  const state = await waitForStatus(win, "failed");
  assert.equal(state.error?.error_class, "viewer-init");
  assert.equal(getOrCreate("error-class").textContent, "viewer-init");
  assert.match(getOrCreate("error-next").textContent, /Chrome, Firefox, Edge or Safari/);
  assert.equal(getOrCreate("status").textContent, "the viewer failed to initialise");
});

test("CardisHandoff.take() distinguishes ok, empty, expired, and blocked statuses", async () => {
  const handoffSrc = fs.readFileSync(new URL("../site/handoff.js", import.meta.url), "utf8");

  function loadHandoffWithStore(storeImpl) {
    const sandbox = {
      window: null,
      File,
      Date,
      Promise,
      Error,
      Array,
      indexedDB: storeImpl,
    };
    sandbox.window = sandbox;
    vm.runInNewContext(handoffSrc, sandbox);
    return sandbox.CardisHandoff;
  }

  function makeFakeIndexedDB(initialEntry) {
    const map = new Map();
    if (initialEntry !== undefined) map.set("pending", initialEntry);
    return {
      open() {
        const req = {};
        queueMicrotask(() => {
          req.result = {
            close() {},
            transaction() {
              const t = {};
              const store = {
                get(key) {
                  const getReq = {};
                  queueMicrotask(() => {
                    getReq.result = map.get(key);
                    if (getReq.onsuccess) getReq.onsuccess();
                    if (t.oncomplete) t.oncomplete();
                  });
                  return getReq;
                },
                delete(key) {
                  map.delete(key);
                },
                put(val, key) {
                  map.set(key, val);
                  queueMicrotask(() => {
                    if (t.oncomplete) t.oncomplete();
                  });
                },
              };
              t.objectStore = () => store;
              return t;
            },
          };
          if (req.onsuccess) req.onsuccess();
        });
        return req;
      },
    };
  }

  // 1. Fresh entry -> ok
  const freshHandoff = loadHandoffWithStore(
    makeFakeIndexedDB({
      at: Date.now(),
      files: [{ name: "box.CATPart", type: "application/octet-stream", data: new Uint8Array([1, 2, 3]) }],
    }),
  );
  const okRes = await freshHandoff.take();
  assert.equal(okRes.status, "ok");
  assert.equal(okRes.files.length, 1);
  assert.equal(okRes.files[0].name, "box.CATPart");

  // 2. Second take after deletion -> empty
  const emptyRes = await freshHandoff.take();
  assert.equal(emptyRes.status, "empty");
  assert.equal(emptyRes.files.length, 0);

  // 3. Entry older than 10 minutes -> expired
  const expiredHandoff = loadHandoffWithStore(
    makeFakeIndexedDB({
      at: Date.now() - 11 * 60 * 1000,
      files: [{ name: "old.CATPart", type: "application/octet-stream", data: new Uint8Array([1]) }],
    }),
  );
  const expiredRes = await expiredHandoff.take();
  assert.equal(expiredRes.status, "expired");
  assert.equal(expiredRes.files.length, 0);

  // 4. Blocked / missing IndexedDB -> blocked
  const blockedHandoff = loadHandoffWithStore(null);
  const blockedRes = await blockedHandoff.take();
  assert.equal(blockedRes.status, "blocked");
  assert.equal(blockedRes.files.length, 0);
});

test("?from-home strips query param via history.replaceState and shows recovery notices for expired, empty, and blocked handoffs", async () => {
  harness.wasmInitImpl = async () => {};

  const cases = [
    { status: "expired", expected: /expired before it could open/i },
    { status: "empty", expected: /No pending file was found/i },
    { status: "blocked", expected: /Browser storage blocked/i },
  ];

  for (const tc of cases) {
    const { loc, getOrCreate, replaceStateCalls } = installViewerEnv({
      search: "?from-home",
      handoff: {
        take: async () => ({ status: tc.status, files: [] }),
      },
    });
    await bootViewer();
    await new Promise((r) => setTimeout(r, 20));

    assert.equal(replaceStateCalls.length, 1, `expected replaceState for ${tc.status}`);
    assert.equal(loc.search, "", `expected ?from-home removed for ${tc.status}`);
    assert.match(getOrCreate("status").textContent, tc.expected);
  }
});

test("site/viewer/i18n.js translates zip-limit-exceeded and handoff notices to Spanish while keeping error classes untranslated", () => {
  const i18nSrc = fs.readFileSync(new URL("../site/viewer/i18n.js", import.meta.url), "utf8");

  function makeTextNode(text) {
    return { nodeType: 3, nodeValue: text, nextSibling: null };
  }
  function makeElem(tag, child) {
    return { nodeType: 1, tagName: tag.toUpperCase(), firstChild: child, nextSibling: null, getAttribute: () => null };
  }

  const zipNext = makeTextNode(
    "This ZIP archive is larger than the browser safety limit. Unzip it on your computer, then drop the .CATProduct and .CATPart files or folder here directly.",
  );
  const expiredNotice = makeTextNode(
    "The file dropped on the home page expired before it could open. Drop the file here again.",
  );
  const blockedNotice = makeTextNode(
    "Browser storage blocked passing the file from the home page. Drop the file here directly.",
  );
  const emptyNotice = makeTextNode(
    "No pending file was found from the home page. Drop the file here again.",
  );
  const codeText = makeTextNode("zip-limit-exceeded");
  const codeEl = makeElem("code", codeText);

  const nodes = [
    makeElem("p", zipNext),
    makeElem("p", expiredNotice),
    makeElem("p", blockedNotice),
    makeElem("p", emptyNotice),
    codeEl,
  ];
  for (let i = 0; i < nodes.length - 1; i++) nodes[i].nextSibling = nodes[i + 1];
  const root = makeElem("div", nodes[0]);

  const sandbox = {
    document: {
      documentElement: { lang: "es" },
      querySelector: () => root,
      body: root,
    },
    MutationObserver: class {
      observe() {}
    },
  };
  vm.runInNewContext(i18nSrc, sandbox);

  assert.match(zipNext.nodeValue, /Descomprímelo en tu computadora/);
  assert.match(expiredNotice.nodeValue, /caducó antes de abrirse/);
  assert.match(blockedNotice.nodeValue, /almacenamiento del navegador impidió/);
  assert.match(emptyNotice.nodeValue, /No se encontró ningún archivo pendiente/);
  assert.equal(codeText.nodeValue, "zip-limit-exceeded");
});

test("English and Spanish homepage drag listeners ignore non-file drags and accept file drags", () => {
  const homeJs = fs.readFileSync(new URL("../site/home.js", import.meta.url), "utf8");
  const cases = [
    { relPath: "../site/index.html", scriptTag: '<script src="home.js"></script>', lang: "en" },
    { relPath: "../site/es/index.html", scriptTag: '<script src="../home.js"></script>', lang: "es" },
  ];

  for (const { relPath, scriptTag, lang } of cases) {
    const html = fs.readFileSync(new URL(relPath, import.meta.url), "utf8");
    assert.ok(html.includes(scriptTag), `expected ${scriptTag} in ${relPath}`);

    const docListeners = new Map();
    const zone = createFakeElement("div", "dropzone");
    zone.dataset.viewer = "viewer/viewer.html";
    const msg = createFakeElement("p", "drop-msg");
    msg.textContent = "initial message";
    const input = createFakeElement("input", "drop-input");
    const pick = createFakeElement("button", "drop-pick");

    const byId = new Map([
      ["dropzone", zone],
      ["drop-msg", msg],
      ["drop-input", input],
      ["drop-pick", pick],
    ]);

    const sandbox = {
      window: {
        CardisHandoff: {
          accept: (list) => Array.from(list || []).filter((f) => /\.(catpart|catproduct|zip)$/i.test(f.name)),
          put: async () => {},
        },
      },
      location: { href: "https://cardis.test/" },
      matchMedia: () => ({ matches: true, addEventListener() {} }),
      document: {
        documentElement: { lang },
        getElementById: (id) => byId.get(id) || null,
        querySelector: () => null,
        addEventListener(type, fn) {
          if (!docListeners.has(type)) docListeners.set(type, []);
          docListeners.get(type).push(fn);
        },
      },
    };
    vm.runInNewContext(homeJs, sandbox);

    const dispatchDoc = (type, ev) => {
      for (const fn of docListeners.get(type) || []) fn(ev);
    };

    // Non-file dragenter, dragover, drop
    let prevented = false;
    const textEvent = {
      dataTransfer: { types: ["text/plain"], files: [] },
      preventDefault() { prevented = true; },
    };
    dispatchDoc("dragenter", textEvent);
    dispatchDoc("dragover", textEvent);
    assert.equal(zone.classList.contains("over"), false, `${relPath} should not activate dropzone on text drag`);
    assert.equal(prevented, false, `${relPath} should not preventDefault on text drag`);

    dispatchDoc("drop", textEvent);
    assert.equal(zone.classList.contains("over"), false);
    assert.equal(msg.textContent, "initial message", `${relPath} should not overwrite #drop-msg on text drop`);

    // File dragenter / dragover
    const fileEvent = {
      dataTransfer: { types: ["Files"], files: [] },
      preventDefault() { prevented = true; },
    };
    dispatchDoc("dragenter", fileEvent);
    assert.equal(zone.classList.contains("over"), true, `${relPath} should activate dropzone on file drag`);
    assert.equal(prevented, true);
  }
});

test("loading a second model resets section state and DOM controls without leaking prior offsets", async () => {
  harness.wasmInitCalls = 0;
  harness.wasmInitImpl = async () => {};
  harness.decodeExportCalls = 0;

  const makeDecodedPart = (min, max) => ({
    vertices: new Float32Array([
      min[0], min[1], min[2],
      max[0], min[1], min[2],
      min[0], max[1], max[2],
    ]),
    triangles: new Uint32Array([0, 1, 2]),
    curves: [],
    summary: {
      vertex_count: 3,
      triangle_count: 1,
      degenerate_triangle_count: 0,
      mesh: { manifold: true, closed: false, oriented: true, edge_count: 3, boundary_edge_count: 3 },
      warnings: [],
      quality: { status: "complete", declined: {}, declined_total: 0, dup_pin_loops: 0, inferred_grid_meshes: 0, untrimmed_bspline_surfaces: 0 },
      bounding_box: { min, max },
    },
  });

  const parts = [
    makeDecodedPart([0, 0, 0], [10, 10, 0]),
    makeDecodedPart([100, 200, 300], [120, 220, 320]),
  ];
  let partIdx = 0;
  harness.decodeExportImpl = () => parts[Math.min(partIdx++, parts.length - 1)];

  try {
    const { win, getOrCreate } = installViewerEnv();
    await bootViewer();

    const waitForLoadedFile = async (fileName, timeoutMs = 5000) => {
      const deadline = Date.now() + timeoutMs;
      while (Date.now() < deadline) {
        if (win.viewer && win.viewer.status === "loaded" && win.viewer.fileName === fileName) {
          return win.viewer;
        }
        await new Promise((r) => setTimeout(r, 10));
      }
      throw new Error(
        `Timed out waiting for ${fileName} to load; got status=${win.viewer?.status}, fileName=${win.viewer?.fileName}`,
      );
    };

    const fileInput = getOrCreate("file-input");

    // 1. Load first model
    fileInput.files = [new File([new Uint8Array([1, 2, 3, 4])], "First.CATPart")];
    fileInput.dispatchEvent({ type: "change" });
    await waitForLoadedFile("First.CATPart");

    // 2. Open section panel and mutate toggles, flips, sliders, numeric offsets, and showPlanes
    const sectionBtn = getOrCreate("section-toggle");
    const sectionPanel = getOrCreate("section-panel");
    const sectionShowPlanes = getOrCreate("section-show-planes");
    const enableX = getOrCreate("section-enable-x");
    const enableY = getOrCreate("section-enable-y");
    const enableZ = getOrCreate("section-enable-z");
    const flipX = getOrCreate("section-flip-x");
    const flipY = getOrCreate("section-flip-y");
    const sliderX = getOrCreate("section-slider-x");
    const sliderY = getOrCreate("section-slider-y");
    const sliderZ = getOrCreate("section-slider-z");
    const offsetX = getOrCreate("section-offset-x");
    const offsetY = getOrCreate("section-offset-y");
    const offsetZ = getOrCreate("section-offset-z");

    sectionBtn.click();
    assert.equal(win.viewer.section.open, true);

    sectionShowPlanes.checked = false;
    sectionShowPlanes.dispatchEvent({ type: "change" });

    flipX.click();
    offsetX.value = "7.5";
    offsetX.dispatchEvent({ type: "input" });

    enableY.checked = true;
    enableY.dispatchEvent({ type: "change" });
    flipY.click();
    offsetY.value = "2.25";
    offsetY.dispatchEvent({ type: "input" });

    enableZ.checked = true;
    enableZ.dispatchEvent({ type: "change" });
    sliderZ.value = "820";
    sliderZ.dispatchEvent({ type: "input" });

    assert.equal(win.viewer.section.showPlanes, false);
    assert.equal(win.viewer.section.axes.x.flipped, true);
    assert.equal(win.viewer.section.axes.y.enabled, true);
    assert.equal(win.viewer.section.axes.y.flipped, true);
    assert.equal(win.viewer.section.axes.z.enabled, true);
    assert.equal(win.viewer.section.axes.z.slider, 820);

    // 3. Load second model with different bounds
    fileInput.files = [new File([new Uint8Array([5, 6, 7, 8])], "Second.CATPart")];
    fileInput.dispatchEvent({ type: "change" });
    await waitForLoadedFile("Second.CATPart");

    // 4. Before reopening panel, state and controls must be reset to defaults (restoring showPlanes)
    assert.equal(win.viewer.section.open, false);
    assert.equal(win.viewer.section.showPlanes, true);
    assert.equal(win.viewer.section.clippingPlanes, 0);
    assert.deepEqual(win.viewer.section.axes, {
      x: { enabled: true, flipped: false, slider: 500, offset: null },
      y: { enabled: false, flipped: false, slider: 500, offset: null },
      z: { enabled: false, flipped: false, slider: 500, offset: null },
    });

    assert.equal(sectionBtn.getAttribute("aria-pressed"), "false");
    assert.equal(sectionPanel.hidden, true);
    assert.equal(sectionShowPlanes.checked, true);
    assert.equal(enableX.checked, true);
    assert.equal(enableY.checked, false);
    assert.equal(enableZ.checked, false);
    assert.equal(flipX.getAttribute("aria-pressed"), "false");
    assert.equal(flipY.getAttribute("aria-pressed"), "false");
    assert.equal(flipY.disabled, true);
    assert.equal(sliderX.value, "500");
    assert.equal(sliderY.value, "500");
    assert.equal(sliderZ.value, "500");
    assert.equal(offsetX.value, "110.0");
    assert.equal(offsetY.value, "210.0");
    assert.equal(offsetZ.value, "310.0");

    // 5. Reopening panel keeps second model's midpoint (110.0), not stale 7.5
    sectionBtn.click();
    assert.equal(win.viewer.section.open, true);
    assert.equal(win.viewer.section.clippingPlanes, 1);
    assert.equal(offsetX.value, "110.0");
  } finally {
    harness.decodeExportImpl = null;
  }
});
