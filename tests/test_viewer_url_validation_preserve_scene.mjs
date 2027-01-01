import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import test from "node:test";

const harness = {
  wasmInitCalls: 0,
  decodeExportCalls: 0,
  decodeInspectCalls: 0,
};

const PORT_STUB_URL = "test-stub://url-preserve-port";
const THREE_STUB_URL = "test-stub://url-preserve-three";
const REAL_THREE_URL = new URL("../site/viewer/three.module.min.js", import.meta.url).href;

globalThis.__CARDIS_URL_PRESERVE_HARNESS__ = harness;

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
          const h = globalThis.__CARDIS_URL_PRESERVE_HARNESS__;
          export default async function init() {
            h.wasmInitCalls += 1;
          }
          export function decode_export(bytes) {
            h.decodeExportCalls += 1;
            return {
              vertices: new Float32Array([0, 0, 0, 10, 0, 0, 0, 10, 0]),
              triangles: new Uint32Array([0, 1, 2]),
              curves: [],
              summary: {
                vertex_count: 3,
                triangle_count: 1,
                degenerate_triangle_count: 0,
                mesh: { manifold: true, closed: false, oriented: true, edge_count: 3, boundary_edge_count: 3 },
                warnings: [],
                quality: { status: "complete", declined: {}, declined_total: 0, dup_pin_loops: 0, inferred_grid_meshes: 0, untrimmed_bspline_surfaces: 0 },
                bounding_box: { min: [0, 0, 0], max: [10, 10, 0] },
              },
            };
          }
          export function decode_inspect(bytes) {
            h.decodeInspectCalls += 1;
            return {
              schema_version: 1,
              document_name: "ValveHousing.CATPart",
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
          export function decode_product_structure() {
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
  let focusCount = 0;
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
    get focusCount() {
      return focusCount;
    },
    focus() {
      focusCount += 1;
      if (globalThis.document) globalThis.document.activeElement = el;
    },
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

function installViewerEnv({ search = "", hash = "" } = {}) {
  const byId = new Map();
  const getOrCreate = (id) => {
    if (!byId.has(id)) {
      const el = createFakeElement("div", id);
      if (
        id === "url-modal" ||
        id === "share-modal" ||
        id === "url-modal-error" ||
        id === "remote-fetch-error" ||
        id === "error-panel" ||
        id === "section-panel"
      ) {
        el.hidden = true;
      }
      byId.set(id, el);
    }
    return byId.get(id);
  };

  const doc = {
    head: createFakeElement("head"),
    body: createFakeElement("body"),
    documentElement: createFakeElement("html"),
    activeElement: null,
    getElementById: (id) => getOrCreate(id),
    createElement: (tag) => createFakeElement(tag),
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener() {},
    removeEventListener() {},
  };

  const loc = {
    href: `https://viewer.test/viewer/viewer.html${search}${hash}`,
    origin: "https://viewer.test",
    pathname: "/viewer/viewer.html",
    search,
    hash,
  };

  const history = {
    replaceState(_state, _title, url) {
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

  return { win, doc, loc, byId, getOrCreate };
}

async function flushMicrotasks(rounds = 8) {
  for (let i = 0; i < rounds; i++) {
    await new Promise((r) => setTimeout(r, 5));
  }
}

async function loadLocalPart(env) {
  const fileInput = env.getOrCreate("file-input");
  const fakeFile = new File([new Uint8Array([1, 2, 3, 4])], "ValveHousing.CATPart");
  fileInput.files = [fakeFile];
  fileInput.dispatchEvent({ type: "change" });
  await flushMicrotasks();
  assert.equal(env.win.viewer.status, "loaded");
  assert.equal(env.getOrCreate("scene").hidden, false);
}

test("inline URL validation rejects empty, malformed, and http:// URLs without closing modal or clearing active scene", async () => {
  const prevFetch = globalThis.fetch;
  let fetchCalls = 0;
  globalThis.fetch = async () => {
    fetchCalls += 1;
    return new Response(new Uint8Array([1, 2, 3]), { status: 200 });
  };

  try {
    const env = installViewerEnv();
    await import(`../site/viewer/viewer.js?url-inline-val=${Date.now()}`);
    await loadLocalPart(env);

    // Enable section cut to verify active session state stays intact.
    env.getOrCreate("section-toggle").click();
    assert.equal(env.win.viewer.section.open, true);

    const openUrlBtn = env.getOrCreate("open-url-button");
    const urlModal = env.getOrCreate("url-modal");
    const urlModalInput = env.getOrCreate("url-modal-input");
    const urlModalError = env.getOrCreate("url-modal-error");
    const urlModalLoad = env.getOrCreate("url-modal-load");

    openUrlBtn.click();
    assert.equal(urlModal.hidden, false);

    // 1. Empty input
    urlModalInput.value = "   \n  ";
    const focusBeforeEmpty = urlModalInput.focusCount;
    urlModalLoad.click();
    await flushMicrotasks();
    assert.equal(urlModal.hidden, false);
    assert.equal(urlModalError.hidden, false);
    assert.match(urlModalError.textContent, /at least one HTTPS URL/i);
    assert.equal(urlModalInput.getAttribute("aria-invalid"), "true");
    assert.ok(urlModalInput.focusCount > focusBeforeEmpty);
    assert.equal(fetchCalls, 0);

    // Editing input clears inline error and aria-invalid.
    urlModalInput.value = "not-a-valid-url";
    urlModalInput.dispatchEvent({ type: "input" });
    assert.equal(urlModalError.hidden, true);
    assert.equal(urlModalError.textContent, "");
    assert.equal(urlModalInput.getAttribute("aria-invalid"), null);

    // 2. Malformed URL
    urlModalLoad.click();
    await flushMicrotasks();
    assert.equal(urlModal.hidden, false);
    assert.equal(urlModalError.hidden, false);
    assert.match(urlModalError.textContent, /Invalid URL/i);
    assert.equal(urlModalInput.getAttribute("aria-invalid"), "true");
    assert.equal(fetchCalls, 0);

    // 3. Disallowed http:// scheme
    urlModalInput.value = "http://example.com/part.CATPart\nhttps://example.com/seal.CATPart";
    urlModalLoad.click();
    await flushMicrotasks();
    assert.equal(urlModal.hidden, false);
    assert.equal(urlModalError.hidden, false);
    assert.match(urlModalError.textContent, /Disallowed URL scheme "http:"/i);
    assert.equal(urlModalInput.value, "http://example.com/part.CATPart\nhttps://example.com/seal.CATPart");
    assert.equal(fetchCalls, 0);

    // Active 3D scene and section cut remain completely untouched.
    assert.equal(env.win.viewer.status, "loaded");
    assert.equal(env.getOrCreate("scene").hidden, false);
    assert.equal(env.getOrCreate("error-panel").hidden, true);
    assert.equal(env.win.viewer.section.open, true);

    // Reopening modal clears inline error.
    openUrlBtn.click();
    assert.equal(urlModalError.hidden, true);
    assert.equal(urlModalInput.getAttribute("aria-invalid"), null);
  } finally {
    globalThis.fetch = prevFetch;
  }
});

test("remote fetch CORS, HTTP 404, and size-limit errors preserve active scene and show non-destructive alert banner with Edit URLs and Dismiss", async () => {
  const prevFetch = globalThis.fetch;
  let mode = "http404";
  globalThis.fetch = async (url) => {
    if (mode === "http404") {
      return new Response("Not Found", { status: 404, statusText: "Not Found" });
    }
    if (mode === "cors") {
      throw new TypeError("Failed to fetch");
    }
    if (mode === "size") {
      return new Response(new Uint8Array(10), {
        status: 200,
        headers: { "content-length": String(200 * 1024 * 1024) },
      });
    }
    throw new Error(`Unexpected fetch for ${url}`);
  };

  try {
    const env = installViewerEnv();
    await import(`../site/viewer/viewer.js?url-preserve-scene=${Date.now()}`);
    await loadLocalPart(env);

    // Activate section cut so we can assert it stays active after fetch failure.
    env.getOrCreate("section-toggle").click();
    assert.equal(env.win.viewer.section.open, true);
    const originalStatus = env.getOrCreate("status").textContent;

    const openUrlBtn = env.getOrCreate("open-url-button");
    const urlModal = env.getOrCreate("url-modal");
    const urlModalInput = env.getOrCreate("url-modal-input");
    const urlModalLoad = env.getOrCreate("url-modal-load");
    const alertBanner = env.getOrCreate("remote-fetch-error");
    const alertText = env.getOrCreate("remote-fetch-error-text");
    const alertEdit = env.getOrCreate("remote-fetch-error-edit");
    const alertDismiss = env.getOrCreate("remote-fetch-error-dismiss");

    for (const [nextMode, testUrl, expectedPattern] of [
      ["http404", "https://cdn.example.com/missing.CATPart", /HTTP 404/i],
      ["cors", "https://blocked.example.com/part.CATPart", /CORS/i],
      ["size", "https://cdn.example.com/huge.CATPart", /exceeds the .*per-file limit/i],
    ]) {
      mode = nextMode;
      openUrlBtn.click();
      urlModalInput.value = testUrl;
      urlModalLoad.click();
      await flushMicrotasks();

      // Modal closed, active scene preserved, full-stage error panel NOT shown.
      assert.equal(urlModal.hidden, true);
      assert.equal(env.win.viewer.status, "loaded");
      assert.equal(env.win.viewer.fileName, "ValveHousing.CATPart");
      assert.equal(env.win.viewer.section.open, true);
      assert.equal(env.getOrCreate("scene").hidden, false);
      assert.equal(env.getOrCreate("error-panel").hidden, true);
      assert.equal(env.getOrCreate("status").textContent, originalStatus);

      // Non-destructive alert banner shown with failure reason.
      assert.equal(alertBanner.hidden, false);
      assert.match(alertText.textContent, expectedPattern);

      // Edit URLs reopens modal with last submitted URL even if textarea was cleared.
      urlModalInput.value = "";
      alertEdit.click();
      assert.equal(urlModal.hidden, false);
      assert.equal(urlModalInput.value, testUrl);
      env.getOrCreate("url-modal-cancel").click();
      assert.equal(urlModal.hidden, true);

      // Dismiss closes the alert banner.
      alertDismiss.click();
      assert.equal(alertBanner.hidden, true);
      assert.equal(alertText.textContent, "");
    }
  } finally {
    globalThis.fetch = prevFetch;
  }
});

test("unreachable #model=... hash on fresh page with no active scene still shows full-stage #error-panel", async () => {
  const prevFetch = globalThis.fetch;
  globalThis.fetch = async () => new Response("Not Found", { status: 404, statusText: "Not Found" });

  try {
    const env = installViewerEnv({
      hash: "#model=https%3A%2F%2Fcdn.example.com%2Fbroken.CATPart",
    });
    await import(`../site/viewer/viewer.js?url-hash-fail=${Date.now()}`);
    await flushMicrotasks();

    assert.equal(env.win.viewer.status, "failed");
    assert.equal(env.getOrCreate("scene").hidden, true);
    assert.equal(env.getOrCreate("error-panel").hidden, false);
    assert.equal(env.getOrCreate("error-class").textContent, "remote-http-error");
    assert.match(env.getOrCreate("error-detail").textContent, /HTTP 404/i);
    assert.equal(env.getOrCreate("remote-fetch-error").hidden, true);
  } finally {
    globalThis.fetch = prevFetch;
  }
});
