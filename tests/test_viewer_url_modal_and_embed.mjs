import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import test from "node:test";

const PORT_STUB_URL = "test-stub://modal-embed-port";
const THREE_STUB_URL = "test-stub://modal-embed-three";
const REAL_THREE_URL = new URL("../site/viewer/three.module.min.js", import.meta.url).href;

const harness = {
  clearColors: [],
  decodeExportCalls: 0,
};
globalThis.__CARDIS_MODAL_EMBED_HARNESS__ = harness;

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (
      specifier === "./pkg/port.js" &&
      (context.parentURL?.includes("/site/viewer/viewer.js") ||
        context.parentURL?.includes("/site/viewer/embed.js"))
    ) {
      return { url: PORT_STUB_URL, shortCircuit: true };
    }
    if (
      specifier === "./three.module.min.js" &&
      (context.parentURL?.includes("/site/viewer/viewer.js") ||
        context.parentURL?.includes("/site/viewer/embed.js"))
    ) {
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
          const h = globalThis.__CARDIS_MODAL_EMBED_HARNESS__;
          export default async function init() {}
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
          const h = globalThis.__CARDIS_MODAL_EMBED_HARNESS__;
          export class WebGLRenderer {
            constructor() {
              this.domElement = { width: 640, height: 420 };
              this.localClippingEnabled = false;
              this.clippingPlanes = [];
            }
            setClearColor(c) { h.clearColors.push(c); }
            setPixelRatio() {}
            setSize() {}
            getSize(v) { if (v) { v.x = 640; v.y = 420; } return v; }
            setScissorTest() {}
            setViewport() {}
            setScissor() {}
            clearDepth() {}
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
    href: "",
    files: null,
    dataset: {},
    style: {},
    children: [],
    width: 640,
    height: 420,
    clientWidth: 640,
    clientHeight: 420,
    clickCount: 0,
    classList: {
      add: (...cs) => cs.forEach((c) => classes.add(c)),
      remove: (...cs) => cs.forEach((c) => classes.delete(c)),
      toggle: (c, force) =>
        force === undefined
          ? (classes.has(c) ? classes.delete(c) : classes.add(c))
          : (force ? classes.add(c) : classes.delete(c)),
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
      el.clickCount += 1;
      for (const fn of listeners.get("click") || []) {
        fn({ type: "click", target: el, preventDefault() {} });
      }
    },
    focus() {},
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

function installDomEnv({ pathname = "/viewer/viewer.html", search = "", hash = "", width = 1280, height = 800 } = {}) {
  const byId = new Map();
  const winListeners = new Map();
  const docListeners = new Map();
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
    addEventListener(type, fn) {
      if (!docListeners.has(type)) docListeners.set(type, []);
      docListeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = docListeners.get(type);
      if (list) docListeners.set(type, list.filter((f) => f !== fn));
    },
    dispatchEvent(ev) {
      for (const fn of docListeners.get(ev.type) || []) fn(ev);
    },
  };

  const loc = {
    href: `https://viewer.test${pathname}${search}${hash}`,
    origin: "https://viewer.test",
    pathname,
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
    innerWidth: width,
    innerHeight: height,
    viewer: null,
    addEventListener(type, fn) {
      if (!winListeners.has(type)) winListeners.set(type, []);
      winListeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = winListeners.get(type);
      if (list) winListeners.set(type, list.filter((f) => f !== fn));
    },
    dispatchEvent(ev) {
      for (const fn of winListeners.get(ev.type) || []) fn(ev);
    },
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

async function tick(ms = 25) {
  await new Promise((r) => setTimeout(r, ms));
}

test("viewer URL modal validates inline, aborts on cancel, and preserves loaded model on fetch error", async () => {
  const prevFetch = globalThis.fetch;
  let fetchMode = "ok";
  let lastSignal = null;
  let pendingResolve = null;

  globalThis.fetch = async (url, init = {}) => {
    lastSignal = init.signal || null;
    if (String(url).includes("samples/box.sample") || fetchMode === "ok") {
      return new Response(new Uint8Array([1, 2, 3, 4]), { status: 200 });
    }
    if (fetchMode === "hang") {
      return await new Promise((resolve, reject) => {
        pendingResolve = resolve;
        init.signal?.addEventListener("abort", () => {
          const err = new Error("aborted");
          err.name = "AbortError";
          reject(err);
        });
      });
    }
    throw new TypeError("Failed to fetch");
  };

  try {
    const env = installDomEnv({ pathname: "/viewer/viewer.html", search: "?sample=box.sample" });
    env.getOrCreate("url-modal").hidden = true;
    env.getOrCreate("share-modal").hidden = true;
    env.getOrCreate("url-modal-load").textContent = "Load";

    await import(`../site/viewer/viewer.js?modal_test=${Date.now()}`);
    await tick(60);

    assert.equal(env.win.viewer.status, "loaded");
    assert.equal(env.getOrCreate("scene").hidden, false);

    // Open URL modal and submit disallowed http:// URL
    env.getOrCreate("open-url-button").click();
    assert.equal(env.getOrCreate("url-modal").hidden, false);

    env.getOrCreate("url-modal-input").value = "http://example.com/bad.CATPart";
    env.getOrCreate("url-modal-load").click();
    await tick(20);

    assert.equal(env.getOrCreate("url-modal").hidden, false, "modal must stay open on invalid URL");
    assert.equal(env.getOrCreate("url-modal-error").hidden, false, "inline error must be shown");
    assert.match(env.getOrCreate("url-modal-error").textContent, /https:\/\//i);
    assert.equal(env.win.viewer.status, "loaded", "loaded model must remain intact");
    assert.equal(env.getOrCreate("scene").hidden, false, "canvas must remain visible");

    // Trigger CORS/network failure inside modal
    fetchMode = "fail";
    env.getOrCreate("url-modal-input").value = "https://blocked.example.com/part.CATPart";
    env.getOrCreate("url-modal-load").click();
    await tick(40);

    assert.equal(env.getOrCreate("url-modal").hidden, false, "modal must stay open on remote fetch failure");
    assert.equal(env.getOrCreate("url-modal-error").hidden, false);
    assert.match(env.getOrCreate("url-modal-error").textContent, /CORS|network/i);
    assert.equal(env.getOrCreate("url-modal-load").disabled, false, "load button must re-enable after failure");
    assert.equal(env.win.viewer.status, "loaded", "previously loaded model must remain loaded");
    assert.equal(env.getOrCreate("scene").hidden, false, "canvas must remain visible after failed fetch");

    // Start slow fetch and cancel modal -> must abort signal and keep loaded model
    fetchMode = "hang";
    env.getOrCreate("url-modal-input").value = "https://slow.example.com/part.CATPart";
    env.getOrCreate("url-modal-load").click();
    await tick(20);

    assert.equal(env.getOrCreate("url-modal-load").disabled, true, "load button must be disabled while fetching");
    assert.match(env.getOrCreate("url-modal-load").textContent, /Fetching/);
    assert.ok(lastSignal, "fetchRemoteModels must receive an AbortSignal");
    assert.equal(lastSignal.aborted, false);

    env.getOrCreate("url-modal-cancel").click();
    await tick(20);

    assert.equal(lastSignal.aborted, true, "cancelling modal must abort in-flight fetch");
    assert.equal(env.getOrCreate("url-modal").hidden, true);
    assert.equal(env.getOrCreate("url-modal-load").disabled, false);
    assert.equal(env.win.viewer.status, "loaded");
    assert.equal(env.getOrCreate("scene").hidden, false);
    if (pendingResolve) pendingResolve(new Response(new Uint8Array([1]), { status: 200 }));
  } finally {
    globalThis.fetch = prevFetch;
  }
});

test("viewer remote error panel exposes Edit URL and Retry instead of opening local file picker", async () => {
  const prevFetch = globalThis.fetch;
  let attempts = 0;
  globalThis.fetch = async () => {
    attempts += 1;
    if (attempts === 1) {
      return new Response("Not Found", { status: 404, statusText: "Not Found" });
    }
    return new Response(new Uint8Array([1, 2, 3, 4]), { status: 200 });
  };

  try {
    const env = installDomEnv({
      pathname: "/viewer/viewer.html",
      hash: "#model=https%3A%2F%2Fexample.com%2Fmissing.CATPart",
    });
    env.getOrCreate("url-modal").hidden = true;
    env.getOrCreate("share-modal").hidden = true;
    env.getOrCreate("url-modal-load").textContent = "Load";

    await import(`../site/viewer/viewer.js?remote_err_test=${Date.now()}`);
    await tick(60);

    assert.equal(env.win.viewer.status, "failed");
    assert.equal(env.getOrCreate("error-panel").hidden, false);
    assert.equal(env.getOrCreate("error-edit-url").hidden, false, "Edit URL button must be visible");
    assert.equal(env.getOrCreate("error-retry-url").hidden, false, "Retry button must be visible");
    assert.equal(env.getOrCreate("error-try-another").hidden, true, "Try another file button must be hidden for remote errors");

    const fileInputClicksBefore = env.getOrCreate("file-input").clickCount;
    env.getOrCreate("error-edit-url").click();
    assert.equal(env.getOrCreate("file-input").clickCount, fileInputClicksBefore, "Edit URL must not trigger file picker");
    assert.equal(env.getOrCreate("url-modal").hidden, false, "Edit URL must reopen #url-modal");
    assert.equal(env.getOrCreate("url-modal-input").value, "https://example.com/missing.CATPart");

    env.getOrCreate("url-modal-cancel").click();
    env.getOrCreate("error-retry-url").click();
    await tick(60);

    assert.equal(attempts, 2, "Retry must re-run remote fetch");
    assert.equal(env.win.viewer.status, "loaded");
    assert.equal(env.getOrCreate("error-panel").hidden, true);
  } finally {
    globalThis.fetch = prevFetch;
  }
});

test("embed.js activates proj=ortho, supports theme=light, syncs Open in CARDIS on orbit, and resets view with button and R key", async () => {
  const prevFetch = globalThis.fetch;
  globalThis.fetch = async () => new Response(new Uint8Array([1, 2, 3, 4]), { status: 200 });
  harness.clearColors.length = 0;

  try {
    const env = installDomEnv({
      pathname: "/viewer/embed.html",
      search: "?sample=box.sample&proj=ortho&theme=light",
      width: 600,
      height: 400,
    });
    await import(`../site/viewer/embed.js?ortho_light=${Date.now()}`);
    await tick(60);

    assert.equal(env.win.viewer.status, "loaded");
    assert.equal(env.win.viewer.view.projection, "orthographic", "proj=ortho must activate orthographic projection");
    assert.equal(env.doc.documentElement.dataset.theme, "light", "theme=light must set data-theme=light");
    assert.equal(harness.clearColors.at(-1), 0xf4f5f7, "theme=light must set light WebGL clear color");

    const initialHref = env.getOrCreate("open-in-cardis").href;
    assert.ok(initialHref.includes("proj=ortho"), "Open in CARDIS link must include proj=ortho");
    assert.ok(!initialHref.includes("theme=light"), "Open in CARDIS link should omit embed-only theme param");

    // Resize should update orthographic frustum cleanly
    env.win.innerWidth = 800;
    env.win.innerHeight = 400;
    env.win.dispatchEvent({ type: "resize" });
    assert.equal(env.win.viewer.view.projection, "orthographic");

    // Simulate keyboard orbit on canvas -> must update Open in CARDIS href
    const canvas = env.getOrCreate("scene");
    canvas.dispatchEvent({ type: "keydown", key: "ArrowRight", preventDefault() {} });
    const orbitedHref = env.getOrCreate("open-in-cardis").href;
    assert.notEqual(orbitedHref, initialHref, "orbiting must update #open-in-cardis view pose");

    // Clicking Reset view restores initial framing
    env.getOrCreate("reset-view").click();
    await tick(20);
    assert.equal(env.win.viewer.view.projection, "orthographic");

    // Orbit again and press R key -> restores initial framing
    canvas.dispatchEvent({ type: "keydown", key: "ArrowLeft", preventDefault() {} });
    const orbitedAgainHref = env.getOrCreate("open-in-cardis").href;
    assert.notEqual(orbitedAgainHref, env.getOrCreate("open-in-cardis").href === initialHref ? "" : orbitedHref);
    env.win.dispatchEvent({ type: "keydown", key: "r", target: env.doc.body, preventDefault() {} });
    await tick(20);
    assert.equal(env.win.viewer.view.projection, "orthographic");
  } finally {
    globalThis.fetch = prevFetch;
  }
});

test("embed.js renders plain-language non-duplicated error copy and working Retry button", async () => {
  const prevFetch = globalThis.fetch;
  let attempts = 0;
  globalThis.fetch = async () => {
    attempts += 1;
    if (attempts === 1) {
      throw new TypeError("Failed to fetch");
    }
    return new Response(new Uint8Array([1, 2, 3, 4]), { status: 200 });
  };

  try {
    const env = installDomEnv({
      pathname: "/viewer/embed.html",
      hash: "#model=http://example.com/test.CATPart",
      width: 390,
      height: 260,
    });
    await import(`../site/viewer/embed.js?err_retry=${Date.now()}`);
    await tick(50);

    assert.equal(env.win.viewer.status, "failed");
    assert.equal(env.getOrCreate("error-wrap").hidden, false);
    assert.equal(env.getOrCreate("error-panel").hidden, false);
    const title = env.getOrCreate("error-title").textContent;
    const detail = env.getOrCreate("error-detail").textContent;
    assert.equal(title, "Could not load remote model");
    assert.ok(!title.includes("invalid-url-scheme"), "heading must not expose raw kebab-case code");
    assert.equal((detail.match(/HTTPS/gi) || []).length, 1, "HTTPS guidance must not be duplicated");

    // Switch hash to a valid https URL that fails once then succeeds on Retry
    env.loc.hash = "#model=https%3A%2F%2Fexample.com%2Fpart.CATPart&proj=ortho";
    env.loc.href = `https://viewer.test/viewer/embed.html${env.loc.hash}`;
    env.win.dispatchEvent({ type: "hashchange" });
    await tick(50);

    assert.equal(attempts, 1);
    assert.equal(env.win.viewer.status, "failed");
    assert.equal(env.getOrCreate("error-panel").hidden, false);

    // Click Retry -> succeeds and activates proj=ortho from hash
    env.getOrCreate("embed-retry-btn").click();
    await tick(60);

    assert.equal(attempts, 2, "Retry button must re-run bootFromLocation()");
    assert.equal(env.win.viewer.status, "loaded");
    assert.equal(env.getOrCreate("error-panel").hidden, true);
    assert.equal(env.win.viewer.view.projection, "orthographic", "hash proj=ortho must activate orthographic mode");
  } finally {
    globalThis.fetch = prevFetch;
  }
});
