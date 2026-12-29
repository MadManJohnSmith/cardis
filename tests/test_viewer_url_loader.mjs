import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import test from "node:test";
import {
  DEFAULT_MAX_REMOTE_BYTES,
  buildEmbedSnippet,
  buildShareUrl,
  fetchRemoteFiles,
  inferFilenameFromUrl,
  normalizeRemoteUrl,
  parseUrlInputList,
  parseViewerLocation,
} from "../site/viewer/url_loader.js";

/* ---- Unit tests for site/viewer/url_loader.js ---- */

test("normalizeRemoteUrl rewrites GitHub blob and raw URLs to raw.githubusercontent.com", () => {
  assert.equal(
    normalizeRemoteUrl("https://github.com/org/repo/blob/main/parts/bracket.CATPart"),
    "https://raw.githubusercontent.com/org/repo/main/parts/bracket.CATPart",
  );
  assert.equal(
    normalizeRemoteUrl("https://www.github.com/org/repo/raw/v1.0/asm.zip"),
    "https://raw.githubusercontent.com/org/repo/v1.0/asm.zip",
  );
});

test("normalizeRemoteUrl rewrites Dropbox share links to dl=1 while preserving params", () => {
  assert.equal(
    normalizeRemoteUrl("https://www.dropbox.com/scl/fi/abc123/part.CATPart?rlkey=xyz&dl=0"),
    "https://www.dropbox.com/scl/fi/abc123/part.CATPart?rlkey=xyz&dl=1",
  );
  assert.equal(
    normalizeRemoteUrl("https://dropbox.com/s/abc123/asm.zip"),
    "https://dropbox.com/s/abc123/asm.zip?dl=1",
  );
});

test("normalizeRemoteUrl allows HTTPS plus localhost/127.0.0.1 HTTP and rejects other schemes", () => {
  assert.equal(
    normalizeRemoteUrl("https://cdn.example.com/models/gear.CATPart"),
    "https://cdn.example.com/models/gear.CATPart",
  );
  assert.equal(
    normalizeRemoteUrl("http://localhost:8000/models/gear.CATPart"),
    "http://localhost:8000/models/gear.CATPart",
  );
  assert.equal(
    normalizeRemoteUrl("http://127.0.0.1:9000/models/asm.zip"),
    "http://127.0.0.1:9000/models/asm.zip",
  );

  for (const bad of [
    "",
    "   ",
    "not-a-url",
    "http://example.com/part.CATPart",
    "javascript:alert(1)",
    "file:///tmp/part.CATPart",
    "ftp://example.com/part.CATPart",
    "data:application/octet-stream;base64,AAAA",
  ]) {
    assert.throws(
      () => normalizeRemoteUrl(bad),
      (err) => err && err.error_class === "invalid-url",
      `Expected invalid-url for: ${bad}`,
    );
  }
});

test("parseUrlInputList splits multi-line inputs, skips blank lines, and normalizes", () => {
  const urls = parseUrlInputList(`
    https://github.com/org/repo/blob/main/root.CATProduct

    https://www.dropbox.com/s/abc/part1.CATPart?dl=0
  `);
  assert.deepEqual(urls, [
    "https://raw.githubusercontent.com/org/repo/main/root.CATProduct",
    "https://www.dropbox.com/s/abc/part1.CATPart?dl=1",
  ]);
  assert.throws(
    () => parseUrlInputList("   \n\n  "),
    (err) => err && err.error_class === "invalid-url",
  );
});

test("inferFilenameFromUrl reads Content-Disposition or falls back to URL pathname", () => {
  assert.equal(
    inferFilenameFromUrl("https://cdn.example.com/download?id=1", 'attachment; filename="housing.CATPart"'),
    "housing.CATPart",
  );
  assert.equal(
    inferFilenameFromUrl("https://cdn.example.com/download?id=2", "attachment; filename*=UTF-8''my%20part.CATPart"),
    "my part.CATPart",
  );
  assert.equal(
    inferFilenameFromUrl("https://raw.githubusercontent.com/org/repo/main/sub/assembly.zip"),
    "assembly.zip",
  );
  assert.equal(inferFilenameFromUrl("https://cdn.example.com/"), "remote-model.CATPart");
});

test("fetchRemoteFiles classifies CORS TypeError and HTTP errors cleanly", async () => {
  await assert.rejects(
    () =>
      fetchRemoteFiles(["https://blocked.example.com/part.CATPart"], {
        fetchFn: async () => {
          throw new TypeError("Failed to fetch");
        },
      }),
    (err) => err && err.error_class === "cors-blocked",
  );

  await assert.rejects(
    () =>
      fetchRemoteFiles(["https://cdn.example.com/missing.CATPart"], {
        fetchFn: async () => new Response("Not Found", { status: 404, statusText: "Not Found" }),
      }),
    (err) => err && err.error_class === "remote-http-error" && /404/.test(err.detail),
  );
});

test("fetchRemoteFiles enforces configurable size guardrail before decoding large downloads", async () => {
  assert.equal(DEFAULT_MAX_REMOTE_BYTES, 100 * 1024 * 1024);
  const bigPayload = new Uint8Array(2048);
  let warnedBytes = 0;

  await assert.rejects(
    () =>
      fetchRemoteFiles(["https://cdn.example.com/large.zip"], {
        maxBytesBeforeWarn: 1024,
        fetchFn: async () =>
          new Response(bigPayload, {
            status: 200,
            headers: { "content-length": String(bigPayload.byteLength) },
          }),
        onSizeWarning: (bytes) => {
          warnedBytes = bytes;
          return false;
        },
      }),
    (err) => err && err.error_class === "remote-download-cancelled",
  );
  assert.equal(warnedBytes, 2048);

  const accepted = await fetchRemoteFiles(["https://cdn.example.com/large.zip"], {
    maxBytesBeforeWarn: 1024,
    fetchFn: async () => new Response(bigPayload, { status: 200 }),
    onSizeWarning: () => true,
  });
  assert.equal(accepted.files.length, 1);
  assert.equal(accepted.files[0].name, "large.zip");
  assert.equal(accepted.totalBytes, 2048);
});

test("parseViewerLocation parses #model=, ?url=, view, cut, embed, and toolbar", () => {
  const urlWithComma = "https://cdn.example.com/parts/a,b.CATPart";
  const url2 = "https://cdn.example.com/parts/root.CATProduct";
  const hash = `#model=${encodeURIComponent(urlWithComma)},${encodeURIComponent(url2)}&view=1,2,3,0,0,0,0,1,0&cut=y:250`;
  const parsed = parseViewerLocation({ search: "?embed=1&toolbar=none", hash });
  assert.deepEqual(parsed.modelUrls, [urlWithComma, url2]);
  assert.equal(parsed.view, "1,2,3,0,0,0,0,1,0");
  assert.equal(parsed.cut, "y:250");
  assert.equal(parsed.embed, true);
  assert.equal(parsed.hideToolbar, true);

  const fromQuery = parseViewerLocation({
    search: "?url=https%3A%2F%2Fexample.com%2Fp1.CATPart&url=https%3A%2F%2Fexample.com%2Fp2.CATPart",
    hash: "",
  });
  assert.deepEqual(fromQuery.modelUrls, [
    "https://example.com/p1.CATPart",
    "https://example.com/p2.CATPart",
  ]);
  assert.equal(fromQuery.embed, false);
  assert.equal(fromQuery.hideToolbar, false);
});

test("buildShareUrl and buildEmbedSnippet round-trip remote URLs, samples, and iframe options", () => {
  const base = "https://madmanjohnsmith.github.io/cardis/viewer/viewer.html";
  const shareSource = { urls: ["https://raw.githubusercontent.com/o/r/main/part.CATPart"] };
  const shareLink = buildShareUrl(base, shareSource, {
    view: "0.5,0.6,10,0,0,0,0,1,0",
    cut: "z:500",
    embed: false,
  });
  assert.ok(shareLink.startsWith(`${base}#model=`));
  const roundTrip = parseViewerLocation(new URL(shareLink));
  assert.deepEqual(roundTrip.modelUrls, shareSource.urls);
  assert.equal(roundTrip.view, "0.5,0.6,10,0,0,0,0,1,0");
  assert.equal(roundTrip.cut, "z:500");

  const embedUrl = buildShareUrl(base, shareSource, {
    view: "0.5,0.6,10,0,0,0,0,1,0",
    embed: true,
    toolbar: "compact",
  });
  assert.ok(embedUrl.includes("?embed=1&toolbar=compact#model="));
  const snippet = buildEmbedSnippet(embedUrl, { width: 800, height: 500 });
  assert.match(snippet, /^<iframe src="https:\/\/madmanjohnsmith\.github\.io\/cardis\/viewer\/viewer\.html\?embed=1&toolbar=compact#model=.*" width="800" height="500" style="border:0;border-radius:12px;" allowfullscreen><\/iframe>$/);
});

/* ---- Integration tests booting viewer.js with stubbed WASM & WebGL ---- */

const PORT_STUB_URL = "test-stub://url-loader-port";
const THREE_STUB_URL = "test-stub://url-loader-three";
const REAL_THREE_URL = new URL("../site/viewer/three.module.min.js", import.meta.url).href;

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
          export default async function init() {}
          export function decode_export() {
            return {
              vertices: new Float32Array([0, 0, 0, 2, 0, 0, 0, 2, 0]),
              triangles: new Uint32Array([0, 1, 2]),
              curves: [],
              summary: {
                vertex_count: 3,
                triangle_count: 1,
                degenerate_triangle_count: 0,
                mesh: { manifold: true, closed: false, oriented: true, edge_count: 3, boundary_edge_count: 3 },
                warnings: [],
                quality: { status: "complete", declined: {}, declined_total: 0, dup_pin_loops: 0, inferred_grid_meshes: 0, untrimmed_bspline_surfaces: 0 },
                bounding_box: { min: [0, 0, 0], max: [2, 2, 0] },
              },
            };
          }
          export function decode_inspect(bytes) {
            return {
              schema_version: 1,
              document_name: "Remote.CATPart",
              detected_version: "V5",
              kind: "part",
              file_size: bytes.byteLength,
              containers: [],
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
  const el = {
    tagName: tag.toUpperCase(),
    id,
    hidden: false,
    disabled: false,
    checked: true,
    textContent: "",
    innerHTML: "",
    value: "",
    href: "",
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
      toggle: (c, force) => (force === undefined ? (classes.has(c) ? classes.delete(c) : classes.add(c)) : (force ? classes.add(c) : classes.delete(c))),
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

function installBrowserEnv({ search = "", hash = "", fetchImpl }) {
  const byId = new Map();
  const getOrCreate = (id) => {
    if (!byId.has(id)) {
      const el = createFakeElement("div", id);
      if (id === "open-url-modal" || id === "share-embed-modal" || id === "open-in-cardis") el.hidden = true;
      if (id === "embed-width") el.value = "640";
      if (id === "embed-height") el.value = "420";
      if (id === "embed-toolbar") el.checked = true;
      if (id === "section-axis") el.value = "x";
      if (id === "section-slider") el.value = "500";
      byId.set(id, el);
    }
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

  const href = `https://viewer.test/viewer/viewer.html${search}${hash}`;
  const loc = {
    href,
    origin: "https://viewer.test",
    pathname: "/viewer/viewer.html",
    search,
    hash,
  };

  const win = {
    location: loc,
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
  globalThis.requestAnimationFrame = win.requestAnimationFrame;
  globalThis.cancelAnimationFrame = win.cancelAnimationFrame;
  globalThis.fetch = fetchImpl;
  globalThis.ResizeObserver = class { observe() {} disconnect() {} };
  globalThis.MutationObserver = class { observe() {} disconnect() {} };
  globalThis.FileList = class {};
  globalThis.HTMLElement = class {};

  return { win, doc, getOrCreate };
}

async function waitForStatus(win, targetStatuses, timeoutMs = 4000) {
  const wanted = new Set(Array.isArray(targetStatuses) ? targetStatuses : [targetStatuses]);
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (win.viewer && wanted.has(win.viewer.status)) return win.viewer;
    await new Promise((r) => setTimeout(r, 10));
  }
  throw new Error(`Timed out waiting for status in [${[...wanted].join(", ")}]; got ${win.viewer?.status}`);
}

let caseIdx = 0;
async function bootViewer() {
  caseIdx += 1;
  const url = new URL(`../site/viewer/viewer.js?urlLoaderTest=${caseIdx}`, import.meta.url).href;
  await import(url);
}

test("viewer boots from #model=<github-blob-url>&view=...&cut=..., populates shareSource, and enables Share/Embed modal", async () => {
  const requested = [];
  const ghBlob = "https://github.com/org/repo/blob/main/box.CATPart";
  const expectedRaw = "https://raw.githubusercontent.com/org/repo/main/box.CATPart";

  const { win, getOrCreate } = installBrowserEnv({
    hash: `#model=${encodeURIComponent(ghBlob)}&view=0.4,0.5,12,0,0,0,0,1,0&cut=y:320`,
    fetchImpl: async (input) => {
      requested.push(String(input));
      if (String(input) === expectedRaw) {
        return new Response(new Uint8Array([1, 2, 3, 4]), { status: 200 });
      }
      return new Response("not found", { status: 404 });
    },
  });

  await bootViewer();
  const state = await waitForStatus(win, ["loaded", "failed"]);
  assert.equal(state.status, "loaded");
  assert.deepEqual(requested, [expectedRaw]);
  assert.deepEqual(state.shareSource, { urls: [expectedRaw] });
  assert.equal(getOrCreate("section-axis").value, "y");
  assert.equal(getOrCreate("section-slider").value, "320");
  assert.equal(getOrCreate("section-toggle").getAttribute("aria-pressed"), "true");

  // Clicking Share / Embed opens modal with Share link and Embed code tabs populated
  getOrCreate("share-view").click();
  assert.equal(getOrCreate("share-embed-modal").hidden, false);
  assert.equal(getOrCreate("share-local-notice").hidden, true);
  assert.equal(getOrCreate("share-tabs-container").hidden, false);
  assert.ok(getOrCreate("share-link-output").textContent.includes("#model="));
  assert.ok(getOrCreate("embed-code-output").textContent.includes("<iframe "));
  assert.ok(getOrCreate("embed-code-output").textContent.includes("?embed=1"));
});

test("viewer boots in ?embed=1 mode with embed-mode class and Open in CARDIS link", async () => {
  const modelUrl = "https://cdn.example.com/part.CATPart";
  const { win, doc, getOrCreate } = installBrowserEnv({
    search: "?embed=1&toolbar=compact",
    hash: `#model=${encodeURIComponent(modelUrl)}`,
    fetchImpl: async () => new Response(new Uint8Array([1, 2, 3, 4]), { status: 200 }),
  });

  await bootViewer();
  const state = await waitForStatus(win, ["loaded", "failed"]);
  assert.equal(state.status, "loaded");
  assert.equal(state.embed, true);
  assert.equal(doc.documentElement.classList.contains("embed-mode"), true);
  assert.equal(doc.documentElement.classList.contains("embed-no-toolbar"), false);
  assert.equal(getOrCreate("open-in-cardis").hidden, false);
  assert.ok(getOrCreate("open-in-cardis").href.includes("#model="));
  assert.equal(getOrCreate("open-in-cardis").href.includes("embed=1"), false);
});

test("viewer classifies CORS fetch failures as cors-blocked in #error-panel", async () => {
  const { win, getOrCreate } = installBrowserEnv({
    search: "?url=https%3A%2F%2Fcors-blocked.example.com%2Fpart.CATPart",
    fetchImpl: async () => {
      throw new TypeError("Failed to fetch");
    },
  });

  await bootViewer();
  const state = await waitForStatus(win, ["loaded", "failed"]);
  assert.equal(state.status, "failed");
  assert.equal(state.error?.error_class, "cors-blocked");
  assert.equal(getOrCreate("error-panel").hidden, false);
  assert.equal(getOrCreate("error-class").textContent, "cors-blocked");
  assert.match(getOrCreate("error-next").textContent, /CORS/i);
});

test("clicking Share / Embed with no shareSource shows local-only privacy notice", async () => {
  const { getOrCreate } = installBrowserEnv({
    search: "",
    fetchImpl: async () => new Response("", { status: 404 }),
  });

  await bootViewer();
  getOrCreate("share-view").click();
  assert.equal(getOrCreate("share-embed-modal").hidden, false);
  assert.equal(getOrCreate("share-local-notice").hidden, false);
  assert.equal(getOrCreate("share-tabs-container").hidden, true);
});
