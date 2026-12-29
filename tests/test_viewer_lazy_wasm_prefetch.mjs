import assert from "node:assert/strict";
import crypto from "node:crypto";
import { registerHooks } from "node:module";
import test from "node:test";
import zlib from "node:zlib";

// Shared test harness state read by the hooked ./pkg/port.js and WebGLRenderer stubs.
const harness = {
  wasmInitCalls: 0,
  wasmInitImpl: async () => {},
  decodeExportCalls: 0,
  decodeInspectCalls: 0,
  decodeProductCalls: 0,
};

const PORT_STUB_URL = "test-stub://port";
const THREE_STUB_URL = "test-stub://three";
const REAL_THREE_URL = new URL("../site/viewer/three.module.min.js", import.meta.url).href;

globalThis.__CARDIS_TEST_HARNESS__ = harness;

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
          const h = globalThis.__CARDIS_TEST_HARNESS__;
          export default async function init() {
            h.wasmInitCalls += 1;
            return h.wasmInitImpl();
          }
          export function decode_export(bytes) {
            h.decodeExportCalls += 1;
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
          import * as RealThree from ${JSON.stringify(REAL_THREE_URL)};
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
          export { RealThree };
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

function installBrowserEnv({ search = "", fetchImpl }) {
  const byId = new Map();
  const sampleBtn = createFakeElement("button");
  sampleBtn.dataset.sample = "samples/box.sample";
  sampleBtn.disabled = true;

  const s42Btn = createFakeElement("button", "s42-folder-button");
  s42Btn.disabled = true;
  byId.set("s42-folder-button", s42Btn);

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
    querySelectorAll: (sel) => {
      if (sel === "button[data-sample]") return [sampleBtn];
      return [];
    },
    addEventListener() {},
    removeEventListener() {},
  };

  const href = `https://viewer.test/viewer/viewer.html${search}`;
  const loc = {
    href,
    origin: "https://viewer.test",
    pathname: "/viewer/viewer.html",
    search,
    hash: "",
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
  globalThis.ResizeObserver = class {
    observe() {}
    disconnect() {}
  };
  globalThis.MutationObserver = class {
    observe() {}
    disconnect() {}
  };
  globalThis.FileList = class {};
  globalThis.HTMLElement = class {};

  return { win, doc, sampleBtn, s42Btn };
}

function encodeTriangleMesh(offsetX = 0) {
  const verts = new Float32Array([
    offsetX, 0, 0,
    offsetX + 1, 0, 0,
    offsetX, 1, 0,
  ]);
  const tris = new Uint32Array([0, 1, 2]);
  const buf = Buffer.alloc(verts.byteLength + tris.byteLength);
  Buffer.from(verts.buffer).copy(buf, 0);
  Buffer.from(tris.buffer).copy(buf, verts.byteLength);
  return buf;
}

function makeGzipPack(rawBuf) {
  const gz = zlib.gzipSync(rawBuf);
  const sha256 = crypto.createHash("sha256").update(gz).digest("hex");
  return { gz, sha256 };
}

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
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
  const url = new URL(`../site/viewer/viewer.js?testCase=${importCounter}`, import.meta.url).href;
  await import(url);
}

test("flat-assembly boot makes 0 WASM init calls and prefetches all 4 mesh packs concurrently", async () => {
  harness.wasmInitCalls = 0;
  harness.decodeExportCalls = 0;

  const packCount = 4;
  const packs = [];
  const manifest = {
    schema: "catpart-viewer-flat-assembly-v1",
    title: "S42 test",
    coordinate_frame: "mesh-assembly-world",
    mesh_packs: [],
    instances: [],
  };

  for (let i = 0; i < packCount; i++) {
    const raw = encodeTriangleMesh(i * 10);
    const { gz, sha256 } = makeGzipPack(raw);
    const url = `meshes/pack-00${i}.meshpack`;
    packs.push({ url, gz, sha256, gate: deferred() });
    manifest.mesh_packs.push({ url, compression: "gzip", sha256 });
    manifest.instances.push({
      instance_name: `part-${i}`,
      part_number: `part-${i}`,
      placement_status: "identity",
      transform: [0, 0, 0, 1, 0, 0, 0],
      vertex_count: 3,
      triangle_count: 1,
      mesh_url: url,
      mesh_offset: 0,
      mesh_length: raw.byteLength,
    });
  }

  const fetchedPackUrls = [];
  const allFourStarted = deferred();

  const fetchImpl = async (input) => {
    const urlStr = String(input);
    if (urlStr.endsWith("/assets/s42/assembly.json")) {
      return new Response(JSON.stringify(manifest), { status: 200 });
    }
    const idx = packs.findIndex((p) => urlStr.endsWith(`/${p.url}`));
    if (idx !== -1) {
      fetchedPackUrls.push(packs[idx].url);
      if (fetchedPackUrls.length === packCount) allFourStarted.resolve();
      // Hold every pack behind its gate until the test verifies all 4 started concurrently.
      await packs[idx].gate.promise;
      return new Response(packs[idx].gz, { status: 200 });
    }
    return new Response("not found", { status: 404 });
  };

  const { win, s42Btn, sampleBtn } = installBrowserEnv({
    search: "?flatAssembly=assets/s42/assembly.json",
    fetchImpl,
  });

  await bootViewer();

  // Controls are enabled immediately without waiting for WASM.
  assert.equal(s42Btn.disabled, false);
  assert.equal(sampleBtn.disabled, false);
  assert.equal(harness.wasmInitCalls, 0);

  // All 4 .meshpack fetches MUST start concurrently before pack-000 resolves.
  await Promise.race([
    allFourStarted.promise,
    new Promise((_, rej) => setTimeout(() => rej(new Error(`Expected 4 concurrent pack fetches; only started: ${fetchedPackUrls.join(", ")}`)), 2000)),
  ]);
  assert.deepEqual(
    [...fetchedPackUrls].sort(),
    packs.map((p) => p.url).sort(),
  );
  assert.equal(harness.wasmInitCalls, 0);

  // Release packs out of order to verify prefetching handles arbitrary completion order.
  for (const p of [...packs].reverse()) p.gate.resolve();

  const state = await waitForStatus(win, ["loaded", "failed"]);
  assert.equal(state.status, "loaded");
  assert.equal(state.error, null);
  assert.equal(state.assembly.counts.total, 4);
  assert.equal(state.assembly.counts.identity, 4);
  assert.equal(state.assembly.counts.unresolved, 0);
  assert.equal(state.assembly.uniqueGeometries, 4);
  assert.ok(state.assembly.boundingSphere.radius > 0);
  assert.equal(harness.wasmInitCalls, 0);
  assert.equal(harness.decodeExportCalls, 0);
});

test("sample button initializes WASM lazily once and reuses it on subsequent clicks", async () => {
  harness.wasmInitCalls = 0;
  harness.decodeExportCalls = 0;

  const sampleBytes = new Uint8Array([1, 2, 3, 4]);
  const fetchImpl = async (input) => {
    const urlStr = String(input);
    if (urlStr.includes("samples/box.sample")) {
      return new Response(sampleBytes, { status: 200 });
    }
    return new Response("not found", { status: 404 });
  };

  const { win, sampleBtn, s42Btn } = installBrowserEnv({
    search: "",
    fetchImpl,
  });

  await bootViewer();

  // Idle viewer boot must NOT initialize WASM.
  assert.equal(harness.wasmInitCalls, 0);
  assert.equal(s42Btn.disabled, false);
  assert.equal(sampleBtn.disabled, false);

  // First click initializes WASM once and decodes cleanly.
  sampleBtn.click();
  await waitForStatus(win, "loaded");
  assert.equal(harness.wasmInitCalls, 1);
  assert.equal(harness.decodeExportCalls, 1);

  // Second click reuses already-initialized WASM.
  win.viewer.status = "idle";
  sampleBtn.click();
  await waitForStatus(win, "loaded");
  assert.equal(harness.wasmInitCalls, 1);
  assert.equal(harness.decodeExportCalls, 2);
});

test("flat-assembly manifest with source_url initializes WASM lazily", async () => {
  harness.wasmInitCalls = 0;
  harness.decodeExportCalls = 0;

  const manifest = {
    schema: "catpart-viewer-flat-assembly-v1",
    title: "Source URL flat assembly",
    coordinate_frame: "mesh-assembly-world",
    instances: [
      {
        instance_name: "raw-part-0",
        part_number: "raw-part-0",
        placement_status: "identity",
        transform: [0, 0, 0, 1, 0, 0, 0],
        source_url: "parts/raw-part-0.CATPart",
      },
    ],
  };

  const fetchImpl = async (input) => {
    const urlStr = String(input);
    if (urlStr.endsWith("/assets/mixed/assembly.json")) {
      return new Response(JSON.stringify(manifest), { status: 200 });
    }
    if (urlStr.endsWith("/assets/mixed/parts/raw-part-0.CATPart")) {
      return new Response(new Uint8Array([9, 8, 7, 6]), { status: 200 });
    }
    return new Response("not found", { status: 404 });
  };

  const { win } = installBrowserEnv({
    search: "?flatAssembly=assets/mixed/assembly.json",
    fetchImpl,
  });

  await bootViewer();
  const state = await waitForStatus(win, ["loaded", "failed"]);
  assert.equal(state.status, "loaded");
  assert.equal(harness.wasmInitCalls, 1);
  assert.equal(harness.decodeExportCalls, 1);
});

test("fast HTTP 404 on a prefetched pack reports flat-assembly-error with zero unhandled rejections", async () => {
  harness.wasmInitCalls = 0;

  const raw0 = encodeTriangleMesh(0);
  const pack0 = makeGzipPack(raw0);
  const pack0Gate = deferred();

  const manifest = {
    schema: "catpart-viewer-flat-assembly-v1",
    title: "Missing pack test",
    coordinate_frame: "mesh-assembly-world",
    mesh_packs: [
      { url: "meshes/pack-000.meshpack", compression: "gzip", sha256: pack0.sha256 },
      { url: "meshes/pack-001.meshpack", compression: "gzip", sha256: "0".repeat(64) },
    ],
    instances: [
      {
        instance_name: "p0",
        part_number: "p0",
        placement_status: "identity",
        transform: [0, 0, 0, 1, 0, 0, 0],
        vertex_count: 3,
        triangle_count: 1,
        mesh_url: "meshes/pack-000.meshpack",
        mesh_offset: 0,
        mesh_length: raw0.byteLength,
      },
      {
        instance_name: "p1",
        part_number: "p1",
        placement_status: "identity",
        transform: [0, 0, 0, 1, 0, 0, 0],
        vertex_count: 3,
        triangle_count: 1,
        mesh_url: "meshes/pack-001.meshpack",
        mesh_offset: 0,
        mesh_length: raw0.byteLength,
      },
    ],
  };

  const unhandled = [];
  const onUnhandled = (reason) => unhandled.push(reason);
  process.on("unhandledRejection", onUnhandled);

  try {
    const fetchImpl = async (input) => {
      const urlStr = String(input);
      if (urlStr.endsWith("/assembly.json")) {
        return new Response(JSON.stringify(manifest), { status: 200 });
      }
      if (urlStr.endsWith("/meshes/pack-001.meshpack")) {
        // Fails immediately while pack-000 is still in flight.
        return new Response("missing", { status: 404 });
      }
      if (urlStr.endsWith("/meshes/pack-000.meshpack")) {
        await pack0Gate.promise;
        return new Response(pack0.gz, { status: 200 });
      }
      return new Response("not found", { status: 404 });
    };

    const { win } = installBrowserEnv({
      search: "?flatAssembly=assets/s42/assembly.json",
      fetchImpl,
    });

    await bootViewer();
    // Wait a macrotask so pack-001's rejection settles before pack-000 resolves.
    await new Promise((r) => setTimeout(r, 30));
    pack0Gate.resolve();

    const state = await waitForStatus(win, ["loaded", "failed"]);
    await new Promise((r) => setTimeout(r, 20));
    assert.equal(state.status, "failed");
    assert.equal(state.error?.error_class, "flat-assembly-error");
    assert.equal(unhandled.length, 0);
    assert.equal(harness.wasmInitCalls, 0);
  } finally {
    process.off("unhandledRejection", onUnhandled);
  }
});

test("fast SHA-256 checksum mismatch on a prefetched pack reports flat-assembly-error with zero unhandled rejections", async () => {
  harness.wasmInitCalls = 0;

  const raw0 = encodeTriangleMesh(0);
  const raw1 = encodeTriangleMesh(10);
  const pack0 = makeGzipPack(raw0);
  const pack1 = makeGzipPack(raw1);
  const pack0Gate = deferred();

  const manifest = {
    schema: "catpart-viewer-flat-assembly-v1",
    title: "Checksum mismatch test",
    coordinate_frame: "mesh-assembly-world",
    mesh_packs: [
      { url: "meshes/pack-000.meshpack", compression: "gzip", sha256: pack0.sha256 },
      { url: "meshes/pack-001.meshpack", compression: "gzip", sha256: "f".repeat(64) },
    ],
    instances: [
      {
        instance_name: "p0",
        part_number: "p0",
        placement_status: "identity",
        transform: [0, 0, 0, 1, 0, 0, 0],
        vertex_count: 3,
        triangle_count: 1,
        mesh_url: "meshes/pack-000.meshpack",
        mesh_offset: 0,
        mesh_length: raw0.byteLength,
      },
      {
        instance_name: "p1",
        part_number: "p1",
        placement_status: "identity",
        transform: [0, 0, 0, 1, 0, 0, 0],
        vertex_count: 3,
        triangle_count: 1,
        mesh_url: "meshes/pack-001.meshpack",
        mesh_offset: 0,
        mesh_length: raw1.byteLength,
      },
    ],
  };

  const unhandled = [];
  const onUnhandled = (reason) => unhandled.push(reason);
  process.on("unhandledRejection", onUnhandled);

  try {
    const fetchImpl = async (input) => {
      const urlStr = String(input);
      if (urlStr.endsWith("/assembly.json")) {
        return new Response(JSON.stringify(manifest), { status: 200 });
      }
      if (urlStr.endsWith("/meshes/pack-001.meshpack")) {
        return new Response(pack1.gz, { status: 200 });
      }
      if (urlStr.endsWith("/meshes/pack-000.meshpack")) {
        await pack0Gate.promise;
        return new Response(pack0.gz, { status: 200 });
      }
      return new Response("not found", { status: 404 });
    };

    const { win } = installBrowserEnv({
      search: "?flatAssembly=assets/s42/assembly.json",
      fetchImpl,
    });

    await bootViewer();
    await new Promise((r) => setTimeout(r, 30));
    pack0Gate.resolve();

    const state = await waitForStatus(win, ["loaded", "failed"]);
    await new Promise((r) => setTimeout(r, 20));
    assert.equal(state.status, "failed");
    assert.equal(state.error?.error_class, "flat-assembly-error");
    assert.equal(unhandled.length, 0);
    assert.equal(harness.wasmInitCalls, 0);
  } finally {
    process.off("unhandledRejection", onUnhandled);
  }
});

test("cross-origin mesh_url is rejected before any cross-origin fetch is issued", async () => {
  harness.wasmInitCalls = 0;

  const raw0 = encodeTriangleMesh(0);
  const manifest = {
    schema: "catpart-viewer-flat-assembly-v1",
    title: "Cross-origin test",
    coordinate_frame: "mesh-assembly-world",
    instances: [
      {
        instance_name: "evil-part",
        part_number: "evil-part",
        placement_status: "identity",
        transform: [0, 0, 0, 1, 0, 0, 0],
        vertex_count: 3,
        triangle_count: 1,
        mesh_url: "https://evil.example/pack-000.meshpack",
        mesh_offset: 0,
        mesh_length: raw0.byteLength,
      },
    ],
  };

  const requestedUrls = [];
  const fetchImpl = async (input) => {
    const urlStr = String(input);
    requestedUrls.push(urlStr);
    if (urlStr.endsWith("/assembly.json")) {
      return new Response(JSON.stringify(manifest), { status: 200 });
    }
    return new Response("not found", { status: 404 });
  };

  const { win } = installBrowserEnv({
    search: "?flatAssembly=assets/s42/assembly.json",
    fetchImpl,
  });

  await bootViewer();
  const state = await waitForStatus(win, ["loaded", "failed"]);
  assert.equal(state.status, "failed");
  assert.equal(state.error?.error_class, "flat-assembly-error");
  assert.match(state.error?.detail || "", /same-origin/);
  assert.equal(requestedUrls.some((u) => u.includes("evil.example")), false);
  assert.equal(harness.wasmInitCalls, 0);
});
