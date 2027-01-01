import assert from "node:assert/strict";
import crypto from "node:crypto";
import { registerHooks } from "node:module";
import test from "node:test";
import zlib from "node:zlib";

const harness = {
  wasmInitCalls: 0,
  wasmInitImpl: async () => {},
  decodeExportCalls: 0,
  decodeProductCalls: 0,
};

const PORT_STUB_URL = "test-stub://embed-port";
const THREE_STUB_URL = "test-stub://embed-three";
const REAL_THREE_URL = new URL("../site/viewer/three.module.min.js", import.meta.url).href;

globalThis.__CARDIS_EMBED_TEST_HARNESS__ = harness;

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === "./pkg/port.js" && context.parentURL?.includes("/site/viewer/embed.js")) {
      return { url: PORT_STUB_URL, shortCircuit: true };
    }
    if (specifier === "./three.module.min.js" && context.parentURL?.includes("/site/viewer/embed.js")) {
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
          const h = globalThis.__CARDIS_EMBED_TEST_HARNESS__;
          export default async function init() {
            h.wasmInitCalls += 1;
            return h.wasmInitImpl();
          }
          export function decode_export() {
            h.decodeExportCalls += 1;
            return {
              vertices: new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]),
              triangles: new Uint32Array([0, 1, 2]),
            };
          }
          export function decode_product_structure() {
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
  const listeners = new Map();
  return {
    tagName: tag.toUpperCase(),
    id,
    hidden: false,
    textContent: "",
    href: "",
    style: {},
    clientWidth: 640,
    clientHeight: 420,
    getBoundingClientRect() {
      return { left: 0, top: 0, width: 640, height: 420 };
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      listeners.get(type)?.delete(fn);
    },
    dispatchEvent(event) {
      for (const fn of listeners.get(event.type) || []) fn(event);
    },
    setPointerCapture() {},
    releasePointerCapture() {},
  };
}

function installEmbedEnv({ search = "", hash = "", fetchImpl } = {}) {
  const elements = new Map([
    ["scene", createFakeElement("canvas", "scene")],
    ["embed-status", createFakeElement("div", "embed-status")],
    ["error-panel", createFakeElement("div", "error-panel")],
    ["error-class", createFakeElement("div", "error-class")],
    ["error-detail", createFakeElement("div", "error-detail")],
    ["error-next", createFakeElement("div", "error-next")],
    ["open-in-cardis", createFakeElement("a", "open-in-cardis")],
  ]);
  elements.get("error-panel").hidden = true;

  const doc = {
    getElementById(id) {
      return elements.get(id) || null;
    },
  };

  const winListeners = new Map();
  const win = {
    location: {
      origin: "https://cardis.test",
      href: `https://cardis.test/viewer/embed.html${search}${hash}`,
      search,
      hash,
    },
    innerWidth: 640,
    innerHeight: 420,
    devicePixelRatio: 1,
    viewer: null,
    addEventListener(type, fn) {
      if (!winListeners.has(type)) winListeners.set(type, new Set());
      winListeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      winListeners.get(type)?.delete(fn);
    },
  };

  globalThis.window = win;
  globalThis.document = doc;
  globalThis.requestAnimationFrame = (cb) => {
    const id = setTimeout(() => cb(Date.now()), 0);
    return Number(id);
  };
  globalThis.cancelAnimationFrame = (id) => clearTimeout(id);
  if (fetchImpl) globalThis.fetch = fetchImpl;

  return { win, elements };
}

function encodeTriangleMesh(offsetX = 0) {
  const vertices = new Float32Array([
    offsetX, 0, 0,
    offsetX + 1, 0, 0,
    offsetX, 1, 0,
  ]);
  const triangles = new Uint32Array([0, 1, 2]);
  const out = new Uint8Array(vertices.byteLength + triangles.byteLength);
  out.set(new Uint8Array(vertices.buffer), 0);
  out.set(new Uint8Array(triangles.buffer), vertices.byteLength);
  return out;
}

function makeGzipPack(rawBytes) {
  const gz = zlib.gzipSync(rawBytes);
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

async function waitForStatus(win, targetStatuses, timeoutMs = 4000) {
  const targets = Array.isArray(targetStatuses) ? targetStatuses : [targetStatuses];
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (win.viewer && targets.includes(win.viewer.status)) {
      return win.viewer;
    }
    await new Promise((r) => setTimeout(r, 10));
  }
  throw new Error(`Timed out waiting for embed status ${targets.join("|")}; got ${win.viewer?.status}`);
}

let bootCounter = 0;
async function bootEmbed() {
  bootCounter += 1;
  const embedUrl = new URL(`../site/viewer/embed.js?boot=${bootCounter}`, import.meta.url).href;
  return import(embedUrl);
}

test("embed.js loads packed gzip flat assembly via flat_assembly_loader without WASM init and applies view/cut", async () => {
  harness.wasmInitCalls = 0;

  const raw0 = encodeTriangleMesh(0);
  const raw1 = encodeTriangleMesh(10);
  const combined = new Uint8Array(raw0.byteLength + raw1.byteLength);
  combined.set(raw0, 0);
  combined.set(raw1, raw0.byteLength);
  const pack0 = makeGzipPack(combined);

  const manifest = {
    schema: "catpart-viewer-flat-assembly-v1",
    title: "Embed S42",
    coordinate_frame: "mesh-assembly-world",
    mesh_packs: [
      { url: "meshes/pack-000.meshpack", compression: "gzip", sha256: pack0.sha256 },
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
        mesh_url: "meshes/pack-000.meshpack",
        mesh_offset: raw0.byteLength,
        mesh_length: raw1.byteLength,
      },
    ],
  };

  let packFetchCount = 0;
  let sawAbortSignal = false;
  const fetchImpl = async (input, init) => {
    const urlStr = String(input);
    if (urlStr.endsWith("/assembly.json")) {
      return new Response(JSON.stringify(manifest), { status: 200 });
    }
    if (urlStr.endsWith("/meshes/pack-000.meshpack")) {
      packFetchCount += 1;
      if (init?.signal) sawAbortSignal = true;
      return new Response(pack0.gz, { status: 200 });
    }
    return new Response("not found", { status: 404 });
  };

  const { win, elements } = installEmbedEnv({
    search: "?flatAssembly=assets/s42/assembly.json",
    hash: "#view=0.5,1.2,50,1,2,3,0,0,1&cut=-x:580",
    fetchImpl,
  });

  await bootEmbed();
  const state = await waitForStatus(win, ["loaded", "failed"]);
  assert.equal(state.status, "loaded");
  assert.equal(state.mode, "assembly");
  assert.equal(state.fileName, "Embed S42");
  assert.equal(state.cut, "-x:580");
  assert.equal(packFetchCount, 1);
  assert.equal(sawAbortSignal, true);
  assert.equal(harness.wasmInitCalls, 0);
  assert.equal(elements.get("error-panel").hidden, true);
});

test("embed.js disposes and aborts pending prefetched packs on failure with zero unhandled rejections", async () => {
  harness.wasmInitCalls = 0;
  harness.wasmInitImpl = async () => {
    throw new Error("WASM init failed");
  };

  const raw0 = encodeTriangleMesh(0);
  const pack0 = makeGzipPack(raw0);
  const pack0Gate = deferred();
  let pack0Aborted = false;

  const manifest = {
    schema: "catpart-viewer-flat-assembly-v1",
    title: "Embed Abort Test",
    coordinate_frame: "mesh-assembly-world",
    mesh_packs: [
      { url: "meshes/pack-000.meshpack", compression: "gzip", sha256: pack0.sha256 },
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
        source_url: "parts/p1.CATPart",
      },
    ],
  };

  const unhandled = [];
  const onUnhandled = (reason) => unhandled.push(reason);
  process.on("unhandledRejection", onUnhandled);

  try {
    const fetchImpl = async (input, init) => {
      const urlStr = String(input);
      if (urlStr.endsWith("/assembly.json")) {
        return new Response(JSON.stringify(manifest), { status: 200 });
      }
      if (urlStr.endsWith("/meshes/pack-000.meshpack")) {
        init?.signal?.addEventListener("abort", () => {
          pack0Aborted = true;
          pack0Gate.reject(new DOMException("Aborted", "AbortError"));
        });
        await pack0Gate.promise;
        return new Response(pack0.gz, { status: 200 });
      }
      return new Response("not found", { status: 404 });
    };

    const { win, elements } = installEmbedEnv({
      search: "?flatAssembly=assets/s42/assembly.json",
      fetchImpl,
    });

    await bootEmbed();
    const state = await waitForStatus(win, ["loaded", "failed"]);
    await new Promise((r) => setTimeout(r, 20));
    assert.equal(state.status, "failed");
    assert.equal(pack0Aborted, true);
    assert.equal(unhandled.length, 0);
    assert.equal(harness.wasmInitCalls, 1);
    assert.equal(elements.get("error-panel").hidden, false);
    assert.equal(elements.get("error-next").textContent, "Open the full viewer for diagnostic details.");
  } finally {
    harness.wasmInitImpl = async () => {};
    process.off("unhandledRejection", onUnhandled);
  }
});

test("embed.js disposes unused prefetched packs after assembly load completes", async () => {
  harness.wasmInitCalls = 0;

  const raw0 = encodeTriangleMesh(0);
  const pack0 = makeGzipPack(raw0);
  const unusedGate = deferred();
  let unusedAborted = false;

  const manifest = {
    schema: "catpart-viewer-flat-assembly-v1",
    title: "Embed Dispose On Complete",
    coordinate_frame: "mesh-assembly-world",
    mesh_packs: [
      { url: "meshes/pack-000.meshpack", compression: "gzip", sha256: pack0.sha256 },
      { url: "meshes/pack-unused.meshpack", compression: "gzip", sha256: pack0.sha256 },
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
    ],
  };

  const unhandled = [];
  const onUnhandled = (reason) => unhandled.push(reason);
  process.on("unhandledRejection", onUnhandled);

  try {
    const fetchImpl = async (input, init) => {
      const urlStr = String(input);
      if (urlStr.endsWith("/assembly.json")) {
        return new Response(JSON.stringify(manifest), { status: 200 });
      }
      if (urlStr.endsWith("/meshes/pack-000.meshpack")) {
        return new Response(pack0.gz, { status: 200 });
      }
      if (urlStr.endsWith("/meshes/pack-unused.meshpack")) {
        init?.signal?.addEventListener("abort", () => {
          unusedAborted = true;
          unusedGate.reject(new DOMException("Aborted", "AbortError"));
        });
        await unusedGate.promise;
        return new Response(pack0.gz, { status: 200 });
      }
      return new Response("not found", { status: 404 });
    };

    const { win } = installEmbedEnv({
      search: "?flatAssembly=assets/s42/assembly.json",
      fetchImpl,
    });

    await bootEmbed();
    const state = await waitForStatus(win, ["loaded", "failed"]);
    await new Promise((r) => setTimeout(r, 20));
    assert.equal(state.status, "loaded");
    assert.equal(unusedAborted, true);
    assert.equal(unhandled.length, 0);
    assert.equal(harness.wasmInitCalls, 0);
  } finally {
    process.off("unhandledRejection", onUnhandled);
  }
});

test("embed.js rejects cross-origin mesh_url before issuing any cross-origin fetch", async () => {
  harness.wasmInitCalls = 0;

  const raw0 = encodeTriangleMesh(0);
  const manifest = {
    schema: "catpart-viewer-flat-assembly-v1",
    title: "Embed Cross-Origin Test",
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

  const { win } = installEmbedEnv({
    search: "?flatAssembly=assets/s42/assembly.json",
    fetchImpl,
  });

  await bootEmbed();
  const state = await waitForStatus(win, ["loaded", "failed"]);
  assert.equal(state.status, "failed");
  assert.match(state.error?.detail || "", /same-origin/);
  assert.equal(requestedUrls.some((u) => u.includes("evil.example")), false);
  assert.equal(harness.wasmInitCalls, 0);
});
