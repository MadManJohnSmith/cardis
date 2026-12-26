import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { gzipSync } from "node:zlib";
import test from "node:test";

import {
  coordinateFlatAssemblyBoot,
  createMeshPackReader,
} from "../site/viewer/flat_assembly_loader.js";

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function sha256Hex(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

function toArrayBuffer(uint8) {
  return uint8.buffer.slice(uint8.byteOffset, uint8.byteOffset + uint8.byteLength);
}

test("coordinateFlatAssemblyBoot starts flat assembly fetch before WASM init resolves", async () => {
  const wasmGate = deferred();
  const events = [];
  let wasmInitCalls = 0;

  const { wasmReady, wasmPromise, flatAssemblyPromise } = coordinateFlatAssemblyBoot({
    hasFlatAssembly: true,
    initWasm: () => {
      wasmInitCalls += 1;
      events.push("wasm:start");
      return wasmGate.promise;
    },
    loadFlatAssembly: async (readyPromise) => {
      assert.strictEqual(readyPromise, wasmReady);
      events.push("manifest:start");
      return true;
    },
    onFlatAssemblyLoaded: (loaded) => {
      events.push(`flat:loaded:${loaded}`);
    },
    onFlatAssemblyError: (err) => {
      events.push(`flat:error:${err}`);
    },
    onWasmReady: () => {
      events.push("wasm:ready");
    },
    onWasmError: (err) => {
      events.push(`wasm:error:${err}`);
    },
  });

  await flatAssemblyPromise;
  assert.equal(wasmInitCalls, 1);
  assert.deepEqual(events, ["wasm:start", "manifest:start", "flat:loaded:true"]);

  wasmGate.resolve();
  await wasmPromise;
  assert.deepEqual(events, ["wasm:start", "manifest:start", "flat:loaded:true", "wasm:ready"]);
});

test("coordinateFlatAssemblyBoot suppresses viewer-init error during active predecoded flat assembly", async () => {
  const wasmGate = deferred();
  const events = [];

  const { wasmPromise, flatAssemblyPromise } = coordinateFlatAssemblyBoot({
    hasFlatAssembly: true,
    initWasm: () => wasmGate.promise,
    loadFlatAssembly: async () => true,
    onFlatAssemblyLoaded: () => events.push("flat:loaded"),
    onFlatAssemblyError: (err) => events.push(`flat:error:${err.message}`),
    onWasmReady: () => events.push("wasm:ready"),
    onWasmError: (err) => events.push(`wasm:error:${err.message}`),
  });

  wasmGate.reject(new Error("wasm broken"));
  await Promise.all([wasmPromise, flatAssemblyPromise]);
  assert.deepEqual(events, ["flat:loaded"]);
});

test("coordinateFlatAssemblyBoot reports viewer-init error when no flat assembly is active", async () => {
  const wasmGate = deferred();
  const errors = [];

  const { wasmPromise, flatAssemblyPromise } = coordinateFlatAssemblyBoot({
    hasFlatAssembly: false,
    initWasm: () => wasmGate.promise,
    loadFlatAssembly: async () => {
      throw new Error("should not be called");
    },
    onWasmError: (err) => errors.push(err.message),
  });

  assert.equal(flatAssemblyPromise, null);
  wasmGate.reject(new Error("wasm broken"));
  await wasmPromise;
  assert.deepEqual(errors, ["wasm broken"]);
});

test("createMeshPackReader prefetches multiple packs in parallel with bounded concurrency", async () => {
  const manifestUrl = new URL("https://viewer.test/assets/s42/assembly.json");
  const packGates = new Map();
  const startedUrls = [];
  let inFlight = 0;
  let maxInFlight = 0;

  const packPayloads = new Map();
  const meshPacks = [];
  const meshPackConsumers = new Map();

  for (let i = 0; i < 6; i += 1) {
    const relUrl = `meshes/pack-00${i}.meshpack`;
    const absHref = new URL(relUrl, manifestUrl).href;
    const raw = new Uint8Array([i, i + 1, i + 2, i + 3]);
    const gz = gzipSync(raw);
    packPayloads.set(absHref, { raw, gz });
    packGates.set(absHref, deferred());
    meshPacks.push({
      url: relUrl,
      compression: "gzip",
      sha256: sha256Hex(gz),
    });
    meshPackConsumers.set(absHref, 2);
  }

  const decompressedUrls = [];
  const reader = createMeshPackReader({
    manifestUrl,
    meshPacks,
    meshPackConsumers,
    concurrency: 4,
    fetchImpl: async (url) => {
      const href = url.href;
      startedUrls.push(href);
      inFlight += 1;
      maxInFlight = Math.max(maxInFlight, inFlight);
      try {
        await packGates.get(href).promise;
        const { gz } = packPayloads.get(href);
        return {
          ok: true,
          status: 200,
          arrayBuffer: async () => toArrayBuffer(gz),
        };
      } finally {
        inFlight -= 1;
      }
    },
    decompressGzip: async (compressed) => {
      decompressedUrls.push(compressed.byteLength);
      const stream = new Blob([compressed]).stream().pipeThrough(new DecompressionStream("gzip"));
      return new Response(stream).arrayBuffer();
    },
  });

  // 4 packs start immediately before any pack resolves; packs 4 and 5 wait in the bounded queue.
  assert.equal(startedUrls.length, 4);
  assert.equal(maxInFlight, 4);
  assert.equal(decompressedUrls.length, 0);

  // Resolve pack 0: pack 4 should start fetching automatically.
  const pack0Href = new URL("meshes/pack-000.meshpack", manifestUrl).href;
  packGates.get(pack0Href).resolve();
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(startedUrls.length, 5);
  assert.equal(maxInFlight, 4);
  // Still zero decompressions before first consumer reads pack 0.
  assert.equal(decompressedUrls.length, 0);

  // Consume pack 0 twice (matching consumer count 2): decompresses once, then deletes buffer.
  const buf0a = await reader.readMeshPack(new URL(pack0Href));
  assert.equal(decompressedUrls.length, 1);
  assert.equal(reader.prefetchedCompressed.has(pack0Href), false);
  assert.equal(reader.meshPackBuffers.has(pack0Href), true);
  assert.deepEqual(new Uint8Array(buf0a), new Uint8Array([0, 1, 2, 3]));

  const buf0b = await reader.readMeshPack(new URL(pack0Href));
  assert.equal(decompressedUrls.length, 1);
  assert.equal(reader.meshPackBuffers.has(pack0Href), false);
  assert.deepEqual(new Uint8Array(buf0b), new Uint8Array([0, 1, 2, 3]));

  // Resolve remaining packs and verify dispose cleans up without unhandled rejections.
  for (let i = 1; i < 6; i += 1) {
    const href = new URL(`meshes/pack-00${i}.meshpack`, manifestUrl).href;
    packGates.get(href).resolve();
  }
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(startedUrls.length, 6);
  assert.equal(maxInFlight, 4);

  reader.dispose();
  assert.equal(reader.prefetchedCompressed.size, 0);
  assert.equal(reader.meshPackBuffers.size, 0);
});

test("createMeshPackReader skips cross-origin pack URLs during prefetch and handles pack errors cleanly", async () => {
  const manifestUrl = new URL("https://viewer.test/assets/s42/assembly.json");
  const fetched = [];

  const reader = createMeshPackReader({
    manifestUrl,
    meshPacks: [
      { url: "https://evil.example/pack-000.meshpack", compression: "gzip", sha256: "0".repeat(64) },
      { url: "meshes/missing.meshpack", compression: "gzip", sha256: "0".repeat(64) },
    ],
    meshPackConsumers: new Map([[new URL("meshes/missing.meshpack", manifestUrl).href, 1]]),
    fetchImpl: async (url) => {
      fetched.push(url.href);
      return { ok: false, status: 404, arrayBuffer: async () => new ArrayBuffer(0) };
    },
  });

  // Cross-origin URL must never be prefetched.
  assert.deepEqual(fetched, [new URL("meshes/missing.meshpack", manifestUrl).href]);

  await assert.rejects(
    () => reader.readMeshPack(new URL("meshes/missing.meshpack", manifestUrl)),
    /mesh pack fetch failed: 404/,
  );
  // Failed pack buffer entry is cleaned up when remaining reaches 0.
  assert.equal(reader.meshPackBuffers.size, 0);
  reader.dispose();
});
