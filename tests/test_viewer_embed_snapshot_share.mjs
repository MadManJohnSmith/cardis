import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import test from "node:test";

const harness = {
  renderCalls: [],
  clearColorCalls: [],
  blobClearColor: null,
  lastDataUrlClearColor: null,
  currentClearColor: null,
  currentClearAlpha: 1,
};

const PORT_STUB_URL = "test-stub://ess-port";
const THREE_STUB_URL = "test-stub://ess-three";
const REAL_THREE_URL = new URL("../site/viewer/three.module.min.js", import.meta.url).href;

globalThis.__CARDIS_ESS_HARNESS__ = harness;

registerHooks({
  resolve(specifier, context, nextResolve) {
    const parent = context.parentURL || "";
    if (
      specifier === "./pkg/port.js" &&
      (parent.includes("/site/viewer/embed.js") || parent.includes("/site/viewer/viewer.js"))
    ) {
      return { url: PORT_STUB_URL, shortCircuit: true };
    }
    if (
      specifier === "./three.module.min.js" &&
      (parent.includes("/site/viewer/embed.js") || parent.includes("/site/viewer/viewer.js"))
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
          export default async function init() {}
          export function decode_export() {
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
          const h = globalThis.__CARDIS_ESS_HARNESS__;
          export class WebGLRenderer {
            constructor({ canvas } = {}) {
              this.domElement = canvas || { width: 800, height: 600 };
              this.localClippingEnabled = false;
              this.clippingPlanes = [];
              this.autoClear = true;
              this._size = { x: 800, y: 600 };
            }
            setClearColor(color, alpha = 1) {
              h.currentClearColor = color;
              h.currentClearAlpha = alpha;
              h.clearColorCalls.push({ color, alpha });
            }
            setClearAlpha(alpha) {
              h.currentClearAlpha = alpha;
            }
            setPixelRatio() {}
            setSize(w, hSize) {
              this._size = { x: w, y: hSize };
            }
            getSize(target) {
              target.set(this._size.x, this._size.y);
              return target;
            }
            setScissorTest() {}
            setViewport() {}
            setScissor() {}
            clearDepth() {}
            getContext() {
              return {
                MAX_RENDERBUFFER_SIZE: 1,
                MAX_VIEWPORT_DIMS: 2,
                getParameter(param) {
                  return param === 1 ? 4096 : [4096, 4096];
                },
              };
            }
            render(scene, camera) {
              h.renderCalls.push({
                camera,
                clearColor: h.currentClearColor,
                clearAlpha: h.currentClearAlpha,
              });
            }
            dispose() {}
          }
        `,
      };
    }
    return nextLoad(url, context);
  },
});

function createFakeElement(tag = "div", id = "", { classNames = [], dataset = {}, attrs: initAttrs = {} } = {}) {
  const classes = new Set(classNames);
  const listeners = new Map();
  const attrs = new Map(Object.entries(initAttrs));
  const children = [];
  const el = {
    tagName: tag.toUpperCase(),
    id,
    hidden: false,
    disabled: false,
    checked: false,
    value: "",
    src: "",
    href: "",
    open: false,
    textContent: "",
    innerHTML: "",
    style: {},
    dataset: { ...dataset },
    parentElement: null,
    children,
    classList: {
      add: (...c) => c.forEach((x) => classes.add(x)),
      remove: (...c) => c.forEach((x) => classes.delete(x)),
      toggle: (c, force) => {
        const next = force === undefined ? !classes.has(c) : Boolean(force);
        if (next) classes.add(c);
        else classes.delete(c);
        return next;
      },
      contains: (c) => classes.has(c),
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = listeners.get(type);
      if (!list) return;
      const idx = list.indexOf(fn);
      if (idx >= 0) list.splice(idx, 1);
    },
    dispatchEvent(ev) {
      const event = { target: el, preventDefault() {}, stopPropagation() {}, ...ev };
      for (const fn of listeners.get(event.type) || []) fn(event);
      return true;
    },
    click() {
      if (el.disabled) return;
      el.dispatchEvent({ type: "click" });
    },
    focus() {},
    select() {},
    setAttribute(k, v) {
      attrs.set(k, String(v));
    },
    getAttribute(k) {
      return attrs.has(k) ? attrs.get(k) : null;
    },
    removeAttribute(k) {
      attrs.delete(k);
    },
    hasAttribute(k) {
      return attrs.has(k);
    },
    appendChild(child) {
      child.parentElement = el;
      children.push(child);
      return child;
    },
    replaceChildren(...nodes) {
      children.length = 0;
      for (const n of nodes) {
        if (n && typeof n === "object") {
          n.parentElement = el;
          children.push(n);
        }
      }
    },
    remove() {},
    contains(other) {
      if (other === el) return true;
      return children.some((c) => c.contains && c.contains(other));
    },
    closest(selector) {
      let cur = el;
      while (cur) {
        if (selector.startsWith(".") && cur.classList.contains(selector.slice(1))) return cur;
        cur = cur.parentElement;
      }
      return null;
    },
    querySelectorAll(selector) {
      const out = [];
      const visit = (node) => {
        for (const child of node.children || []) {
          if (
            (selector === "[data-snap-bg]" && child.dataset?.snapBg !== undefined) ||
            (selector === "[data-snap-preset]" && child.dataset?.snapPreset !== undefined) ||
            (selector === "[data-bg-preset]" && child.dataset?.bgPreset !== undefined) ||
            (selector === "[data-light-preset]" && child.dataset?.lightPreset !== undefined)
          ) {
            out.push(child);
          }
          visit(child);
        }
      };
      visit(el);
      return out;
    },
    querySelector(selector) {
      return el.querySelectorAll(selector)[0] || null;
    },
    getBoundingClientRect() {
      return { width: 800, height: 600, left: 0, top: 0, right: 800, bottom: 600 };
    },
    setPointerCapture() {},
    releasePointerCapture() {},
  };
  return el;
}

function createMemoryStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
    _map: map,
  };
}

async function flushMicrotasks(turns = 12) {
  for (let i = 0; i < turns; i += 1) {
    await new Promise((r) => setTimeout(r, 0));
  }
}

test("embed.js renders orthographic camera for proj=ortho in query and hash, syncs resize, and switches back on proj=persp", async () => {
  harness.renderCalls.length = 0;
  harness.clearColorCalls.length = 0;

  const elements = new Map();
  for (const id of ["scene", "embed-status", "error-panel", "error-class", "error-detail", "error-next", "open-in-cardis"]) {
    elements.set(id, createFakeElement(id === "scene" ? "canvas" : "div", id));
  }

  const windowListeners = new Map();
  const fakeLocation = {
    href: "https://example.test/viewer/embed.html?sample=cube.sample&proj=ortho",
    origin: "https://example.test",
    pathname: "/viewer/embed.html",
    search: "?sample=cube.sample&proj=ortho",
    hash: "",
  };

  const prevWindow = globalThis.window;
  const prevDocument = globalThis.document;
  const prevLocation = globalThis.location;
  const prevRaf = globalThis.requestAnimationFrame;
  const prevCancelRaf = globalThis.cancelAnimationFrame;
  const prevFetch = globalThis.fetch;

  const rafQueue = [];
  const flushRaf = () => {
    while (rafQueue.length > 0) {
      const fn = rafQueue.shift();
      fn(0);
    }
  };

  globalThis.window = {
    innerWidth: 1000,
    innerHeight: 500,
    devicePixelRatio: 1,
    location: fakeLocation,
    addEventListener(type, fn) {
      if (!windowListeners.has(type)) windowListeners.set(type, []);
      windowListeners.get(type).push(fn);
    },
    dispatchEvent(ev) {
      for (const fn of windowListeners.get(ev.type) || []) fn(ev);
    },
  };
  globalThis.location = fakeLocation;
  globalThis.document = {
    getElementById: (id) => elements.get(id) || null,
  };
  globalThis.requestAnimationFrame = (cb) => {
    rafQueue.push(cb);
    return rafQueue.length;
  };
  globalThis.cancelAnimationFrame = () => {};
  globalThis.fetch = async () => ({
    ok: true,
    status: 200,
    headers: new Headers({ "content-length": "16" }),
    arrayBuffer: async () => new Uint8Array(16).buffer,
  });

  try {
    await import(`../site/viewer/embed.js?test=${Date.now()}`);
    await flushMicrotasks();
    flushRaf();

    assert.equal(globalThis.window.viewer.status, "loaded");
    assert.equal(globalThis.window.viewer.projection, "orthographic");
    assert.equal(globalThis.window.viewer.view.projection, "orthographic");

    const orthoRender = harness.renderCalls.at(-1);
    assert.ok(orthoRender, "embed.js should have rendered at least once");
    assert.equal(orthoRender.camera.isOrthographicCamera, true, "active camera should be OrthographicCamera");
    const widthBefore = orthoRender.camera.right - orthoRender.camera.left;
    const heightBefore = orthoRender.camera.top - orthoRender.camera.bottom;
    assert.ok(Math.abs(widthBefore / heightBefore - 2.0) < 1e-4, "ortho frustum aspect should match 1000x500 (2.0)");

    // Resizing window must update the orthographic frustum aspect
    globalThis.window.innerWidth = 600;
    globalThis.window.innerHeight = 600;
    globalThis.window.dispatchEvent({ type: "resize" });
    flushRaf();
    const resizedRender = harness.renderCalls.at(-1);
    assert.equal(resizedRender.camera.isOrthographicCamera, true);
    const widthAfter = resizedRender.camera.right - resizedRender.camera.left;
    const heightAfter = resizedRender.camera.top - resizedRender.camera.bottom;
    assert.ok(Math.abs(widthAfter / heightAfter - 1.0) < 1e-4, "ortho frustum aspect should update to 1.0 on resize");

    // Hash proj=persp switches back to perspective
    fakeLocation.search = "";
    fakeLocation.hash = "#model=https%3A%2F%2Fexample.test%2Fpart.CATPart&proj=persp";
    fakeLocation.href = `https://example.test/viewer/embed.html${fakeLocation.hash}`;
    globalThis.window.dispatchEvent({ type: "hashchange" });
    await flushMicrotasks();
    flushRaf();

    assert.equal(globalThis.window.viewer.projection, "perspective");
    assert.equal(globalThis.window.viewer.view.projection, "perspective");
    assert.equal(harness.renderCalls.at(-1).camera.isPerspectiveCamera, true);

    // Hash proj=orthographic switches back to orthographic
    fakeLocation.hash = "#model=https%3A%2F%2Fexample.test%2Fpart.CATPart&proj=orthographic";
    fakeLocation.href = `https://example.test/viewer/embed.html${fakeLocation.hash}`;
    globalThis.window.dispatchEvent({ type: "hashchange" });
    await flushMicrotasks();
    flushRaf();

    assert.equal(globalThis.window.viewer.projection, "orthographic");
    assert.equal(globalThis.window.viewer.view.projection, "orthographic");
    assert.equal(harness.renderCalls.at(-1).camera.isOrthographicCamera, true);
  } finally {
    globalThis.window = prevWindow;
    globalThis.document = prevDocument;
    globalThis.location = prevLocation;
    globalThis.requestAnimationFrame = prevRaf;
    globalThis.cancelAnimationFrame = prevCancelRaf;
    globalThis.fetch = prevFetch;
  }
});

test("viewer.js isolates Save Snapshot background state from live viewport/localStorage and guards Share section-cut toggle", async () => {
  harness.renderCalls.length = 0;
  harness.clearColorCalls.length = 0;
  harness.blobClearColor = null;
  harness.lastDataUrlClearColor = null;

  const elements = new Map();
  const reg = (el) => {
    if (el.id) elements.set(el.id, el);
    return el;
  };

  const docRoot = createFakeElement("div", "root");
  const canvas = reg(createFakeElement("canvas", "scene"));
  canvas.toDataURL = () => {
    harness.lastDataUrlClearColor = harness.currentClearColor;
    return `data:image/png;bg=${harness.currentClearColor}`;
  };
  canvas.toBlob = (cb) => {
    harness.blobClearColor = harness.currentClearColor;
    cb(new Blob(["png"], { type: "image/png" }));
  };
  docRoot.appendChild(canvas);

  for (const id of [
    "drop", "file", "file-folder", "drop-button", "drop-folder-button", "drop-compact-prompt",
    "status", "ingest-warning", "ingest-warning-text", "ingest-warning-dismiss",
    "error-panel", "error-class", "error-detail", "error-next", "error-add-missing",
    "error-try-another", "error-load-sample", "error-report-link",
    "edges-toggle", "wire-toggle", "curve-toggle", "shading-toggle", "material-toggle",
    "display-toggle", "display-popover", "display-bg-color", "display-edge-color",
    "display-edge-angle", "display-edge-angle-value",
    "view-iso", "view-front", "view-back", "view-top", "view-bottom", "view-left", "view-right",
    "projection-toggle", "axes-toggle", "curve-state", "size-readout", "measure-readout", "share-msg",
    "assembly-panel", "inspector-panel", "assembly-tree-container", "assembly-summary-bar",
    "assembly-mass-rollup", "assembly-missing-banner", "assembly-actions",
    "assembly-switcher-container", "instance-inspector", "exploded-view-toolbar",
    "section-panel", "section-show-planes", "section-reset",
    "section-enable-x", "section-flip-x", "section-slider-x", "section-offset-x",
    "section-enable-y", "section-flip-y", "section-slider-y", "section-offset-y",
    "section-enable-z", "section-flip-z", "section-slider-z", "section-offset-z",
    "save-png", "share-view", "open-url-button", "url-modal", "url-modal-close",
    "url-modal-cancel", "url-modal-load", "url-modal-input", "url-modal-error",
    "share-modal", "share-modal-close", "share-modal-hosted", "share-modal-local",
    "share-local-close", "share-open-url-btn", "share-direct-link", "share-embed-code",
    "share-copy-link", "share-copy-embed", "share-modal-status",
    "quality-panel", "quality-body", "geometry-panel", "geometry-body",
    "bodies-panel", "bodies-list", "meta-panel", "meta", "features-panel", "features-list",
    "sample-list", "sample-select", "gizmo-overlay", "export-open", "export-modal",
  ]) {
    docRoot.appendChild(reg(createFakeElement("div", id)));
  }

  const sectionToggle = reg(createFakeElement("button", "section-toggle", { attrs: { "aria-pressed": "false" } }));
  docRoot.appendChild(sectionToggle);

  // Build #snapshot-dialog with swatches + custom color picker
  const snapshotDialog = reg(createFakeElement("dialog", "snapshot-dialog"));
  snapshotDialog.showModal = () => {
    snapshotDialog.open = true;
  };
  snapshotDialog.close = () => {
    snapshotDialog.open = false;
  };
  const snapClose = reg(createFakeElement("button", "snapshot-close"));
  const snapCancel = reg(createFakeElement("button", "snapshot-cancel"));
  const snapCopy = reg(createFakeElement("button", "snapshot-copy"));
  const snapDownload = reg(createFakeElement("button", "snapshot-download"));
  const snapPreview = reg(createFakeElement("img", "snapshot-preview"));
  const snapCaption = reg(createFakeElement("p", "snapshot-caption"));
  const snapStatus = reg(createFakeElement("span", "snapshot-status"));
  const snapWidth = reg(createFakeElement("input", "snapshot-width"));
  snapWidth.value = "1280";
  const snapHeight = reg(createFakeElement("input", "snapshot-height"));
  snapHeight.value = "720";
  const snapLock = reg(createFakeElement("input", "snapshot-lock-aspect"));
  snapLock.checked = true;
  const snapTransparent = reg(createFakeElement("input", "snapshot-transparent"));
  snapTransparent.checked = false;

  const snapSwatches = {};
  for (const bg of ["theme", "dark", "light", "white"]) {
    const btn = createFakeElement("button", "", { dataset: { snapBg: bg }, attrs: { "aria-pressed": String(bg === "theme") } });
    snapSwatches[bg] = btn;
    snapshotDialog.appendChild(btn);
  }
  const snapCustomPill = createFakeElement("label", "", { classNames: ["display-color-pill"] });
  const snapBgColor = reg(createFakeElement("input", "snapshot-bg-color"));
  snapBgColor.value = "#111214";
  snapCustomPill.appendChild(snapBgColor);
  snapshotDialog.appendChild(snapCustomPill);
  for (const child of [snapClose, snapCancel, snapCopy, snapDownload, snapPreview, snapCaption, snapStatus, snapWidth, snapHeight, snapLock, snapTransparent]) {
    snapshotDialog.appendChild(child);
  }
  docRoot.appendChild(snapshotDialog);

  // Build #share-modal options
  const shareModal = elements.get("share-modal");
  shareModal.hidden = true;
  const shareIncludeCamera = reg(createFakeElement("input", "share-include-camera"));
  shareIncludeCamera.checked = true;
  const shareCutLabel = createFakeElement("label", "", { classNames: ["share-check"] });
  const shareIncludeCut = reg(createFakeElement("input", "share-include-cut", { attrs: { "aria-describedby": "share-cut-hint" } }));
  shareCutLabel.appendChild(shareIncludeCut);
  const shareCutHint = reg(createFakeElement("p", "share-cut-hint"));
  shareCutHint.hidden = true;
  shareModal.appendChild(shareIncludeCamera);
  shareModal.appendChild(shareCutLabel);
  shareModal.appendChild(shareCutHint);

  const storage = createMemoryStorage();
  const fakeLocation = {
    href: "https://example.test/viewer/viewer.html?sample=cube.sample",
    origin: "https://example.test",
    pathname: "/viewer/viewer.html",
    search: "?sample=cube.sample",
    hash: "",
  };

  const prevWindow = globalThis.window;
  const prevDocument = globalThis.document;
  const prevLocation = globalThis.location;
  const prevLocalStorage = globalThis.localStorage;
  const prevRaf = globalThis.requestAnimationFrame;
  const prevCancelRaf = globalThis.cancelAnimationFrame;
  const prevFetch = globalThis.fetch;
  const prevMutationObserver = globalThis.MutationObserver;
  const prevFileList = globalThis.FileList;
  const prevCreateObjectURL = URL.createObjectURL;
  const prevRevokeObjectURL = URL.revokeObjectURL;

  const docListeners = new Map();
  globalThis.MutationObserver = class {
    observe() {}
    disconnect() {}
  };
  globalThis.FileList = class FileList {};
  globalThis.window = {
    innerWidth: 1200,
    innerHeight: 800,
    devicePixelRatio: 1,
    location: fakeLocation,
    history: { replaceState() {} },
    matchMedia: () => ({ matches: false, addEventListener() {} }),
    addEventListener() {},
  };
  globalThis.location = fakeLocation;
  globalThis.localStorage = storage;
  globalThis.document = {
    documentElement: {
      lang: "en",
      getAttribute: (k) => (k === "data-theme" ? "dark" : null),
    },
    body: {
      appendChild(el) { return el; },
    },
    getElementById: (id) => {
      if (!elements.has(id)) {
        docRoot.appendChild(reg(createFakeElement("div", id)));
      }
      return elements.get(id);
    },
    querySelectorAll: (sel) => docRoot.querySelectorAll(sel),
    querySelector: (sel) => docRoot.querySelector(sel),
    createElement: (tag) => createFakeElement(tag),
    addEventListener(type, fn) {
      if (!docListeners.has(type)) docListeners.set(type, []);
      docListeners.get(type).push(fn);
    },
  };
  globalThis.requestAnimationFrame = (cb) => {
    cb(0);
    return 1;
  };
  globalThis.cancelAnimationFrame = () => {};
  globalThis.fetch = async () => ({
    ok: true,
    status: 200,
    headers: new Headers({ "content-length": "16" }),
    arrayBuffer: async () => new Uint8Array(16).buffer,
  });
  URL.createObjectURL = () => "blob:test";
  URL.revokeObjectURL = () => {};

  try {
    await import(`../site/viewer/viewer.js?test=${Date.now()}`);
    await flushMicrotasks();

    assert.equal(
      globalThis.window.viewer.status,
      "loaded",
      `expected loaded, got error: ${JSON.stringify(globalThis.window.viewer.error)}`,
    );
    const initialBg = globalThis.window.viewer.resolvedBackground;
    assert.equal(initialBg, "#111214");
    assert.equal(storage.getItem("cardis-viewer-display"), null);

    // 1. Open Save Snapshot, switch to White, then Custom, verify live viewport & localStorage untouched
    elements.get("save-png").click();
    assert.equal(snapshotDialog.open, true);
    assert.equal(snapSwatches.theme.getAttribute("aria-pressed"), "true");

    snapSwatches.white.click();
    assert.equal(snapSwatches.white.getAttribute("aria-pressed"), "true");
    assert.equal(snapSwatches.theme.getAttribute("aria-pressed"), "false");
    assert.equal(harness.lastDataUrlClearColor, "#ffffff", "preview should render with White background");
    assert.equal(harness.currentClearColor, "#111214", "live renderer clear color must be restored");
    assert.equal(globalThis.window.viewer.resolvedBackground, "#111214");
    assert.equal(storage.getItem("cardis-viewer-display"), null, "snapshot swatch must not write localStorage");

    // Select Custom color in Save Snapshot
    snapBgColor.value = "#00acab";
    snapBgColor.dispatchEvent({ type: "input" });
    assert.equal(snapCustomPill.classList.contains("active"), true);
    assert.equal(snapSwatches.white.getAttribute("aria-pressed"), "false");
    assert.equal(harness.lastDataUrlClearColor, "#00acab", "preview should render with Custom background");
    assert.equal(harness.currentClearColor, "#111214", "live renderer clear color must remain dark");
    assert.equal(storage.getItem("cardis-viewer-display"), null, "custom snapshot color must not write localStorage");

    // Download PNG uses the dialog-local Custom background and still restores live viewport
    snapDownload.click();
    await flushMicrotasks();
    assert.equal(harness.blobClearColor, "#00acab", "exported PNG should use dialog-local Custom background");
    assert.equal(harness.currentClearColor, "#111214", "live renderer clear color restored after export");
    assert.equal(storage.getItem("cardis-viewer-display"), null);

    // Click Cancel -> live viewport unchanged; reopening resets dialog to displaySettings ("theme")
    snapCancel.click();
    assert.equal(snapshotDialog.open, false);
    assert.equal(globalThis.window.viewer.resolvedBackground, "#111214");
    assert.equal(storage.getItem("cardis-viewer-display"), null);

    elements.get("save-png").click();
    assert.equal(snapSwatches.theme.getAttribute("aria-pressed"), "true");
    assert.equal(snapCustomPill.classList.contains("active"), false);
    snapCancel.click();

    // 2. Open Share view with section cut OFF -> checkbox disabled, unchecked, helper visible
    assert.equal(sectionToggle.getAttribute("aria-pressed"), "false");
    elements.get("share-view").click();
    assert.equal(shareModal.hidden, false);
    assert.equal(shareIncludeCut.disabled, true);
    assert.equal(shareIncludeCut.checked, false);
    assert.equal(shareCutHint.hidden, false);
    assert.equal(shareIncludeCut.getAttribute("aria-describedby"), "share-cut-hint");
    assert.equal(shareCutLabel.classList.contains("is-disabled"), true);
    assert.equal(elements.get("share-direct-link").value.includes("cut="), false);
    assert.equal(elements.get("share-embed-code").value.includes("cut="), false);
    elements.get("share-modal-close").click();

    // 3. Turn section cut ON, open Share view -> checkbox enabled, checked, helper hidden, cut in links
    sectionToggle.click();
    assert.equal(sectionToggle.getAttribute("aria-pressed"), "true");
    elements.get("share-view").click();
    assert.equal(shareIncludeCut.disabled, false);
    assert.equal(shareIncludeCut.checked, true);
    assert.equal(shareCutHint.hidden, true);
    assert.equal(shareIncludeCut.getAttribute("aria-describedby"), null);
    assert.equal(shareCutLabel.classList.contains("is-disabled"), false);
    assert.equal(elements.get("share-direct-link").value.includes("cut=x%3A500"), true);
    assert.equal(elements.get("share-embed-code").value.includes("cut=x%3A500"), true);

    // Unchecking updates direct link and embed snippet
    shareIncludeCut.checked = false;
    shareIncludeCut.dispatchEvent({ type: "change" });
    assert.equal(elements.get("share-direct-link").value.includes("cut="), false);
    assert.equal(elements.get("share-embed-code").value.includes("cut="), false);

    // Re-checking adds cut back
    shareIncludeCut.checked = true;
    shareIncludeCut.dispatchEvent({ type: "change" });
    assert.equal(elements.get("share-direct-link").value.includes("cut=x%3A500"), true);
    assert.equal(elements.get("share-embed-code").value.includes("cut=x%3A500"), true);
  } finally {
    globalThis.window = prevWindow;
    globalThis.document = prevDocument;
    globalThis.location = prevLocation;
    globalThis.localStorage = prevLocalStorage;
    globalThis.requestAnimationFrame = prevRaf;
    globalThis.cancelAnimationFrame = prevCancelRaf;
    globalThis.fetch = prevFetch;
    globalThis.MutationObserver = prevMutationObserver;
    globalThis.FileList = prevFileList;
    URL.createObjectURL = prevCreateObjectURL;
    URL.revokeObjectURL = prevRevokeObjectURL;
  }
});
