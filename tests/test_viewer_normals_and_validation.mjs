import assert from "node:assert/strict";
import crypto from "node:crypto";
import { registerHooks } from "node:module";
import test from "node:test";
import zlib from "node:zlib";

import * as THREE from "../site/viewer/three.module.min.js";
import {
  buildBufferGeometry,
  computeVertexNormals,
} from "../site/viewer/assembly_scene.js";

const NORMAL_TOL = 1e-6;

function threeReferenceNormals(positions, triangles) {
  const geom = new THREE.BufferGeometry();
  const posArr = positions instanceof Float32Array ? positions : new Float32Array(positions);
  const idxArr = triangles instanceof Uint32Array ? triangles : new Uint32Array(triangles);
  geom.setAttribute("position", new THREE.BufferAttribute(posArr, 3));
  geom.setIndex(new THREE.BufferAttribute(idxArr, 1));
  geom.computeVertexNormals();
  return geom.getAttribute("normal").array;
}

function assertNormalsMatch(actual, expected, label) {
  assert.equal(actual.length, expected.length, `${label}: length mismatch`);
  let maxDiff = 0;
  for (let i = 0; i < expected.length; i += 1) {
    assert.ok(!Number.isNaN(actual[i]), `${label}: NaN at index ${i}`);
    const diff = Math.abs(actual[i] - expected[i]);
    if (diff > maxDiff) maxDiff = diff;
  }
  assert.ok(
    maxDiff <= NORMAL_TOL,
    `${label}: max abs diff ${maxDiff} exceeds ${NORMAL_TOL}`,
  );
}

test("computeVertexNormals and buildBufferGeometry match Three.js on area-weighted smooth meshes", () => {
  // Asymmetric pyramid + extended wing so shared vertices accumulate faces of different areas and angles.
  const vertices = new Float32Array([
    0, 0, 0,       // 0: apex/shared center
    1, 0, 0,       // 1
    0, 2.5, 0,     // 2
    -3, 0, 0.5,    // 3
    0, -1.25, 1.5, // 4
    1.5, -1, -2,   // 5
  ]);
  const triangles = new Uint32Array([
    0, 1, 2,
    0, 2, 3,
    0, 3, 4,
    0, 4, 1,
    1, 4, 5,
    1, 5, 2,
  ]);

  const expected = threeReferenceNormals(vertices, triangles);
  const direct = computeVertexNormals(vertices, triangles);
  assertNormalsMatch(direct, expected, "direct typed-array computeVertexNormals");

  const geom = buildBufferGeometry(vertices, triangles);
  const attr = geom.getAttribute("normal");
  assert.ok(attr, "normal attribute must be attached");
  assertNormalsMatch(attr.array, expected, "buildBufferGeometry default path");
  assert.ok(geom.boundingBox, "boundingBox must be computed");
  assert.ok(geom.boundingSphere, "boundingSphere must be computed");

  // Plain JS array inputs must produce identical results.
  const geomFromArrays = buildBufferGeometry(Array.from(vertices), Array.from(triangles));
  assertNormalsMatch(
    geomFromArrays.getAttribute("normal").array,
    expected,
    "buildBufferGeometry plain array inputs",
  );
});

test("computeVertexNormals handles degenerate triangles, empty meshes, and cancelling normals without NaNs", () => {
  // 1. Empty mesh
  const emptyNormals = computeVertexNormals(new Float32Array(0), new Uint32Array(0));
  assert.equal(emptyNormals.length, 0);

  const emptyGeom = buildBufferGeometry(new Float32Array(0), new Uint32Array(0));
  assert.equal(emptyGeom.getAttribute("normal").array.length, 0);

  // 2. Vertices present, no triangles
  const vertsOnly = new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]);
  const noTriNormals = computeVertexNormals(vertsOnly, new Uint32Array(0));
  assert.deepEqual(Array.from(noTriNormals), [0, 0, 0, 0, 0, 0, 0, 0, 0]);

  // 3. Collinear zero-area triangle + repeated vertex indices + isolated vertex + cancelling opposing triangles
  const vertices = new Float32Array([
    0, 0, 0, // 0: collinear start
    1, 0, 0, // 1: collinear mid
    2, 0, 0, // 2: collinear end
    5, 5, 5, // 3: isolated unreferenced vertex
    0, 0, 1, // 4: cancelling pair A
    1, 0, 1, // 5: cancelling pair B
    0, 1, 1, // 6: cancelling pair C
    0, 0, 2, // 7: valid non-degenerate triangle
    2, 0, 2, // 8
    0, 2, 2, // 9
  ]);
  const triangles = new Uint32Array([
    0, 1, 2, // collinear (zero cross product)
    0, 0, 1, // repeated vertex index
    4, 5, 6, // +Z normal
    4, 6, 5, // -Z normal (cancels 4,5,6 to zero)
    7, 8, 9, // valid +Z normal
  ]);

  const expected = threeReferenceNormals(vertices, triangles);
  const geom = buildBufferGeometry(vertices, triangles);
  const actual = geom.getAttribute("normal").array;
  assertNormalsMatch(actual, expected, "degenerate and cancelling triangles");

  // Explicitly confirm zeroed normals for degenerate, isolated, and cancelled vertices
  for (const vi of [0, 1, 2, 3, 4, 5, 6]) {
    assert.deepEqual(
      [actual[3 * vi], actual[3 * vi + 1], actual[3 * vi + 2]],
      [0, 0, 0],
      `vertex ${vi} normal should be zeroed`,
    );
  }
  // Valid triangle vertices must be unit length along +Z
  for (const vi of [7, 8, 9]) {
    assert.deepEqual(
      [actual[3 * vi], actual[3 * vi + 1], actual[3 * vi + 2]],
      [0, 0, 1],
      `vertex ${vi} normal should be (0, 0, 1)`,
    );
  }
});

test("buildBufferGeometry per-triangle color splitting matches Three.js normals", () => {
  // Two triangles sharing edge (1, 2) with a bent hinge so split vs smooth normals differ.
  const vertices = new Float32Array([
    0, 0, 0,  // 0
    1, 0, 0,  // 1 (shared)
    0, 1, 0,  // 2 (shared)
    1, 1, 1,  // 3
  ]);
  const triangles = new Uint32Array([
    0, 1, 2,
    2, 1, 3,
  ]);

  // Case A: distinct colors per triangle -> vertices 1 and 2 are split -> flat face normals per split copy.
  const splitColors = new Uint8Array([
    255, 0, 0,
    0, 128, 255,
  ]);
  const splitGeom = buildBufferGeometry(vertices, triangles, splitColors);
  const splitPos = splitGeom.getAttribute("position").array;
  const splitIdx = splitGeom.getIndex().array;
  const splitExpected = threeReferenceNormals(splitPos, splitIdx);
  assertNormalsMatch(
    splitGeom.getAttribute("normal").array,
    splitExpected,
    "per-triangle split color normals",
  );
  assert.equal(splitGeom.getAttribute("position").count, 6, "shared vertices split across distinct colors");
  assert.ok(splitGeom.getAttribute("color"), "color attribute attached");

  // Case B: identical colors -> shared vertices remain merged -> smooth averaged normals.
  const sameColors = new Uint8Array([
    200, 100, 50,
    200, 100, 50,
  ]);
  const mergedGeom = buildBufferGeometry(vertices, triangles, sameColors);
  const mergedPos = mergedGeom.getAttribute("position").array;
  const mergedIdx = mergedGeom.getIndex().array;
  const mergedExpected = threeReferenceNormals(mergedPos, mergedIdx);
  assertNormalsMatch(
    mergedGeom.getAttribute("normal").array,
    mergedExpected,
    "per-triangle same color normals",
  );
  assert.equal(mergedGeom.getAttribute("position").count, 4, "shared vertices kept merged when colors match");
});

// --- Out-of-range triangle index validation in viewer.js flat-assembly loader ---

const PORT_STUB_URL = "test-stub-normals://port";
const THREE_STUB_URL = "test-stub-normals://three";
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
          export function decode_export() { return null; }
          export function decode_inspect() { return null; }
          export function decode_part() { return null; }
          export function decode_product_structure() { return null; }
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
  globalThis.ResizeObserver = class { observe() {} disconnect() {} };
  globalThis.MutationObserver = class { observe() {} disconnect() {} };
  globalThis.FileList = class {};
  globalThis.HTMLElement = class {};
  return { win };
}

function encodeMeshBuffer(verts, tris) {
  const vArr = new Float32Array(verts);
  const tArr = new Uint32Array(tris);
  const buf = Buffer.alloc(vArr.byteLength + tArr.byteLength);
  Buffer.from(vArr.buffer).copy(buf, 0);
  Buffer.from(tArr.buffer).copy(buf, vArr.byteLength);
  return buf;
}

function makeGzipPack(rawBuf) {
  const gz = zlib.gzipSync(rawBuf);
  const sha256 = crypto.createHash("sha256").update(gz).digest("hex");
  return { gz, sha256 };
}

let bootSeq = 0;
async function bootViewer() {
  bootSeq += 1;
  await import(`../site/viewer/viewer.js?normals-test=${bootSeq}`);
}

async function waitForStatus(win, expected, timeoutMs = 4000) {
  const targets = new Set(Array.isArray(expected) ? expected : [expected]);
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (win.viewer && targets.has(win.viewer.status)) return win.viewer;
    await new Promise((r) => setTimeout(r, 15));
  }
  throw new Error(
    `Timed out waiting for viewer status [${[...targets].join("|")}]; got ${win.viewer?.status}`,
  );
}

test("viewer flat-assembly loader accepts valid in-range indices and rejects out-of-range triangle index with exact error message", async () => {
  // 1. Valid indices (0, 1, 2 with vertex_count = 3) must load cleanly.
  const validRaw = encodeMeshBuffer(
    [0, 0, 0, 1, 0, 0, 0, 1, 0],
    [0, 1, 2],
  );
  const validPack = makeGzipPack(validRaw);
  const validManifest = {
    schema: "catpart-viewer-flat-assembly-v1",
    title: "Valid index test",
    coordinate_frame: "mesh-assembly-world",
    mesh_packs: [
      { url: "meshes/pack-ok.meshpack", compression: "gzip", sha256: validPack.sha256 },
    ],
    instances: [
      {
        instance_name: "ok-part",
        part_number: "ok-part",
        placement_status: "identity",
        transform: [0, 0, 0, 1, 0, 0, 0],
        vertex_count: 3,
        triangle_count: 1,
        mesh_url: "meshes/pack-ok.meshpack",
        mesh_offset: 0,
        mesh_length: validRaw.byteLength,
      },
    ],
  };

  {
    const fetchImpl = async (input) => {
      const urlStr = String(input);
      if (urlStr.endsWith("/assembly.json")) {
        return new Response(JSON.stringify(validManifest), { status: 200 });
      }
      if (urlStr.endsWith("/meshes/pack-ok.meshpack")) {
        return new Response(validPack.gz, { status: 200 });
      }
      return new Response("not found", { status: 404 });
    };
    const { win } = installBrowserEnv({
      search: "?flatAssembly=assets/s42/assembly.json",
      fetchImpl,
    });
    await bootViewer();
    const state = await waitForStatus(win, ["loaded", "failed"]);
    assert.equal(state.status, "loaded");
    assert.equal(state.error, null);
    assert.equal(state.assembly.counts.total, 1);
  }

  // 2. Out-of-range index (3 === vertex_count) must fail with the exact error message.
  const badRaw = encodeMeshBuffer(
    [0, 0, 0, 1, 0, 0, 0, 1, 0], // vertex_count = 3 (valid indices: 0, 1, 2)
    [0, 1, 3],                    // index 3 === vertex_count -> out of range!
  );
  const pack = makeGzipPack(badRaw);
  const manifest = {
    schema: "catpart-viewer-flat-assembly-v1",
    title: "Out-of-range index test",
    coordinate_frame: "mesh-assembly-world",
    mesh_packs: [
      { url: "meshes/pack-bad.meshpack", compression: "gzip", sha256: pack.sha256 },
    ],
    instances: [
      {
        instance_name: "bad-part",
        part_number: "bad-part",
        placement_status: "identity",
        transform: [0, 0, 0, 1, 0, 0, 0],
        vertex_count: 3,
        triangle_count: 1,
        mesh_url: "meshes/pack-bad.meshpack",
        mesh_offset: 0,
        mesh_length: badRaw.byteLength,
      },
    ],
  };

  const warnings = [];
  const origWarn = console.warn;
  console.warn = (...args) => warnings.push(args);

  try {
    const fetchImpl = async (input) => {
      const urlStr = String(input);
      if (urlStr.endsWith("/assembly.json")) {
        return new Response(JSON.stringify(manifest), { status: 200 });
      }
      if (urlStr.endsWith("/meshes/pack-bad.meshpack")) {
        return new Response(pack.gz, { status: 200 });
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

    const oobWarning = warnings.find((args) =>
      args.some((arg) =>
        (arg instanceof Error ? arg.message : String(arg)).includes(
          "predecoded mesh index out of range for bad-part",
        ),
      ),
    );
    assert.ok(
      oobWarning,
      "Expected exact error 'predecoded mesh index out of range for bad-part'",
    );
  } finally {
    console.warn = origWarn;
  }
});

test("buildBufferGeometry leaves out a triangle with a NaN vertex", () => {
  const vertices = new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0, NaN, 0, 0]);
  const geometry = buildBufferGeometry(vertices, new Uint32Array([0, 1, 2, 1, 2, 3]));
  geometry.computeBoundingSphere();
  assert.ok(Number.isFinite(geometry.boundingSphere.radius));
  const index = geometry.getIndex();
  assert.equal(index ? index.count : geometry.getAttribute("position").count, 3);
});
