import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
import test from "node:test";

import {
  DEFAULT_PACK_PREFETCH_CONCURRENCY,
  createFlatAssemblyCatalog,
  createMeshPackReader,
  loadFlatAssemblyManifest,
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

test("createMeshPackReader parallel prefetching reduces wall-clock load time vs serial consumption", async () => {
  assert.equal(DEFAULT_PACK_PREFETCH_CONCURRENCY, 4);
  const manifestUrl = new URL("https://viewer.test/assets/s42/assembly.json");
  const packCount = 4;
  const meshPacks = [];
  const meshPackConsumers = new Map();
  const payloads = new Map();

  for (let i = 0; i < packCount; i += 1) {
    const relUrl = `meshes/pack-00${i}.meshpack`;
    const absHref = new URL(relUrl, manifestUrl).href;
    const raw = new Uint8Array([i, i + 1, i + 2, i + 3]);
    const gz = gzipSync(raw);
    payloads.set(absHref, gz);
    meshPacks.push({ url: relUrl, compression: "gzip", sha256: sha256Hex(gz) });
    meshPackConsumers.set(absHref, 2);
  }

  async function runSequentialConsumption(concurrency) {
    let maxInFlight = 0;
    let inFlight = 0;
    // Load time counted in fetch round trips, not wall-clock: fetches in flight
    // together complete together on the next event-loop turn and cost one round.
    let rounds = 0;
    let pending = [];
    const roundTrip = () => new Promise((resolve) => {
      if (pending.length === 0) {
        setImmediate(() => {
          rounds += 1;
          const batch = pending;
          pending = [];
          for (const complete of batch) complete();
        });
      }
      pending.push(resolve);
    });
    const reader = createMeshPackReader({
      manifestUrl,
      meshPacks,
      meshPackConsumers,
      concurrency,
      fetchImpl: async (url) => {
        inFlight += 1;
        maxInFlight = Math.max(maxInFlight, inFlight);
        try {
          await roundTrip();
          const gz = payloads.get(url.href);
          return { ok: true, status: 200, arrayBuffer: async () => toArrayBuffer(gz) };
        } finally {
          inFlight -= 1;
        }
      },
    });
    try {
      for (let i = 0; i < packCount; i += 1) {
        const packUrl = new URL(`meshes/pack-00${i}.meshpack`, manifestUrl);
        await reader.readMeshPack(packUrl);
        await reader.readMeshPack(packUrl);
      }
    } finally {
      reader.dispose();
    }
    return { rounds, maxInFlight };
  }

  const serial = await runSequentialConsumption(1);
  const parallel = await runSequentialConsumption(DEFAULT_PACK_PREFETCH_CONCURRENCY);

  assert.equal(serial.maxInFlight, 1);
  assert.equal(parallel.maxInFlight, 4);
  assert.equal(serial.rounds, packCount);
  assert.equal(parallel.rounds, 1, "parallel pack prefetch must overlap all pack fetches in one round trip");
});

function encodeMesh(vertices, triangles) {
  const v = new Float32Array(vertices);
  const t = new Uint32Array(triangles);
  const out = new Uint8Array(v.byteLength + t.byteLength);
  out.set(new Uint8Array(v.buffer, v.byteOffset, v.byteLength), 0);
  out.set(new Uint8Array(t.buffer, t.byteOffset, t.byteLength), v.byteLength);
  return out;
}

function makeManifest(overrides = {}) {
  return {
    schema: "catpart-viewer-flat-assembly-v1",
    title: "Test flat assembly",
    coordinate_frame: "mesh-assembly-world",
    mesh_packs: [],
    instances: [
      {
        part_number: "part-0",
        mesh_url: "meshes/part-0.mesh",
        vertex_count: 3,
        triangle_count: 1,
      },
    ],
    ...overrides,
  };
}

test("loadFlatAssemblyManifest validates origin, HTTP status, schema, and cancellation", async () => {
  const baseUrl = "https://viewer.test/viewer/embed.html";

  // Cross-origin manifest rejects before calling fetch with flat-assembly-error.
  let fetchCalls = 0;
  await assert.rejects(
    () => loadFlatAssemblyManifest({
      manifestPath: "https://evil.example/assembly.json",
      baseUrl,
      origin: "https://viewer.test",
      fetchImpl: async () => {
        fetchCalls += 1;
        return { ok: true, status: 200, json: async () => makeManifest() };
      },
    }),
    (err) => {
      assert.ok(err instanceof Error);
      assert.equal(err.error_class, "flat-assembly-error");
      assert.equal(err.detail, err.message);
      assert.match(err.message, /origin/);
      return true;
    },
  );
  assert.equal(fetchCalls, 0);

  // Non-OK HTTP status rejects with remote-http-error.
  await assert.rejects(
    () => loadFlatAssemblyManifest({
      manifestPath: "assets/missing.json",
      baseUrl,
      origin: "https://viewer.test",
      fetchImpl: async () => ({ ok: false, status: 404, json: async () => ({}) }),
    }),
    (err) => {
      assert.ok(err instanceof Error);
      assert.equal(err.error_class, "remote-http-error");
      assert.equal(err.detail, err.message);
      assert.match(err.message, /404/);
      return true;
    },
  );

  // Invalid schema, coordinate_frame, empty instances, or null payload reject with flat-assembly-error.
  const invalidPayloads = [
    null,
    makeManifest({ schema: "wrong-schema" }),
    makeManifest({ coordinate_frame: "local" }),
    makeManifest({ instances: [] }),
    makeManifest({ instances: "not-an-array" }),
  ];
  for (const payload of invalidPayloads) {
    await assert.rejects(
      () => loadFlatAssemblyManifest({
        manifestPath: "assets/bad.json",
        baseUrl,
        origin: "https://viewer.test",
        fetchImpl: async () => ({ ok: true, status: 200, json: async () => payload }),
      }),
      (err) => {
        assert.ok(err instanceof Error);
        assert.equal(err.error_class, "flat-assembly-error");
        assert.equal(err.detail, err.message);
        return true;
      },
    );
  }

  // Cancellation before status check returns cancelled without parsing JSON.
  let cancelled = false;
  let jsonCalled = false;
  const cancelledBeforeJson = await loadFlatAssemblyManifest({
    manifestPath: "assets/s42/assembly.json",
    baseUrl,
    origin: "https://viewer.test",
    isCancelled: () => cancelled,
    fetchImpl: async () => {
      cancelled = true;
      return {
        ok: true,
        status: 200,
        json: async () => {
          jsonCalled = true;
          return makeManifest();
        },
      };
    },
  });
  assert.equal(cancelledBeforeJson.cancelled, true);
  assert.equal(cancelledBeforeJson.manifest, null);
  assert.equal(jsonCalled, false);

  // Cancellation during response.json() returns cancelled.
  cancelled = false;
  const cancelledAfterJson = await loadFlatAssemblyManifest({
    manifestPath: "assets/s42/assembly.json",
    baseUrl,
    origin: "https://viewer.test",
    isCancelled: () => cancelled,
    fetchImpl: async () => ({
      ok: true,
      status: 200,
      json: async () => {
        cancelled = true;
        return makeManifest();
      },
    }),
  });
  assert.equal(cancelledAfterJson.cancelled, true);
  assert.equal(cancelledAfterJson.manifest, null);

  // Valid manifest succeeds.
  const validManifest = makeManifest();
  const loaded = await loadFlatAssemblyManifest({
    manifestPath: "assets/s42/assembly.json",
    baseUrl,
    origin: "https://viewer.test",
    fetchImpl: async () => ({ ok: true, status: 200, json: async () => validManifest }),
  });
  assert.equal(loaded.cancelled, false);
  assert.equal(loaded.manifestUrl.href, "https://viewer.test/viewer/assets/s42/assembly.json");
  assert.deepEqual(loaded.manifest, validManifest);
});

test("createFlatAssemblyCatalog enforces all six validation checks with flat-assembly-error", async () => {
  const manifestUrl = new URL("https://viewer.test/assets/s42/assembly.json");
  const buildGeometry = (vertices, triangles) => ({ vertices, triangles });
  const validMesh = encodeMesh([0, 0, 0, 1, 0, 0, 0, 1, 0], [0, 1, 2]);

  // 1. Duplicate part_number and invalid entries.
  assert.throws(
    () => createFlatAssemblyCatalog({
      manifestUrl,
      buildGeometry,
      manifest: makeManifest({
        instances: [
          { part_number: "dup", mesh_url: "meshes/a.mesh", vertex_count: 3, triangle_count: 1 },
          { part_number: "dup", mesh_url: "meshes/b.mesh", vertex_count: 3, triangle_count: 1 },
        ],
      }),
    }),
    (err) => err instanceof Error && err.error_class === "flat-assembly-error" && /duplicate/.test(err.detail),
  );
  assert.throws(
    () => createFlatAssemblyCatalog({
      manifestUrl,
      buildGeometry,
      manifest: makeManifest({
        instances: [{ part_number: "no-urls" }],
      }),
    }),
    (err) => err instanceof Error && err.error_class === "flat-assembly-error" && /invalid or duplicate/.test(err.detail),
  );

  // 2. Non-positive or non-safe-integer vertex_count / triangle_count.
  for (const badCounts of [
    { vertex_count: 0, triangle_count: 1 },
    { vertex_count: 3, triangle_count: -1 },
    { vertex_count: 3.5, triangle_count: 1 },
    { vertex_count: 3, triangle_count: Number.NaN },
  ]) {
    const { catalog, dispose } = createFlatAssemblyCatalog({
      manifestUrl,
      buildGeometry,
      manifest: makeManifest({
        instances: [{ part_number: "bad-counts", mesh_url: "meshes/a.mesh", ...badCounts }],
      }),
    });
    try {
      await assert.rejects(
        () => catalog.resolvePart("bad-counts").getGeometry(),
        (err) => err instanceof Error && err.error_class === "flat-assembly-error" && /counts/.test(err.detail),
      );
    } finally {
      dispose();
    }
  }

  // 3. Cross-origin source_url, unpacked mesh_url, and packed mesh_url reject with zero fetches.
  let crossOriginFetches = 0;
  const countingFetch = async () => {
    crossOriginFetches += 1;
    return { ok: true, status: 200, arrayBuffer: async () => toArrayBuffer(validMesh) };
  };
  for (const badInstance of [
    { part_number: "x-src", source_url: "https://evil.example/part.CATPart" },
    { part_number: "x-unpacked", mesh_url: "https://evil.example/part.mesh", vertex_count: 3, triangle_count: 1 },
    {
      part_number: "x-packed",
      mesh_url: "https://evil.example/pack.meshpack",
      mesh_offset: 0,
      mesh_length: validMesh.byteLength,
      vertex_count: 3,
      triangle_count: 1,
    },
  ]) {
    assert.throws(
      () => createFlatAssemblyCatalog({
        manifestUrl,
        buildGeometry,
        fetchImpl: countingFetch,
        manifest: makeManifest({ instances: [badInstance] }),
      }),
      (err) => err instanceof Error && err.error_class === "flat-assembly-error" && /same-origin/.test(err.detail),
    );
  }
  assert.equal(crossOriginFetches, 0);

  // 4. Packed mesh_length mismatch and meshEnd exceeding pack byteLength.
  const gzPack = gzipSync(validMesh);
  const packSha = sha256Hex(gzPack);
  const packFetch = async () => ({
    ok: true,
    status: 200,
    arrayBuffer: async () => toArrayBuffer(gzPack),
  });

  {
    const { catalog, dispose } = createFlatAssemblyCatalog({
      manifestUrl,
      buildGeometry,
      fetchImpl: packFetch,
      manifest: makeManifest({
        mesh_packs: [{ url: "meshes/pack.meshpack", compression: "gzip", sha256: packSha }],
        instances: [{
          part_number: "bad-len",
          mesh_url: "meshes/pack.meshpack",
          mesh_offset: 0,
          mesh_length: validMesh.byteLength - 4,
          vertex_count: 3,
          triangle_count: 1,
        }],
      }),
    });
    try {
      await assert.rejects(
        () => catalog.resolvePart("bad-len").getGeometry(),
        (err) => err instanceof Error && err.error_class === "flat-assembly-error" && /invalid packed mesh range/.test(err.detail),
      );
    } finally {
      dispose();
    }
  }

  {
    const { catalog, dispose } = createFlatAssemblyCatalog({
      manifestUrl,
      buildGeometry,
      fetchImpl: packFetch,
      manifest: makeManifest({
        mesh_packs: [{ url: "meshes/pack.meshpack", compression: "gzip", sha256: packSha }],
        instances: [{
          part_number: "past-end",
          mesh_url: "meshes/pack.meshpack",
          mesh_offset: 4,
          mesh_length: validMesh.byteLength,
          vertex_count: 3,
          triangle_count: 1,
        }],
      }),
    });
    try {
      await assert.rejects(
        () => catalog.resolvePart("past-end").getGeometry(),
        (err) => err instanceof Error && err.error_class === "flat-assembly-error" && /exceeds its package/.test(err.detail),
      );
    } finally {
      dispose();
    }
  }

  // 5. Unpacked mesh byteLength mismatch.
  {
    const truncated = validMesh.slice(0, validMesh.byteLength - 4);
    const { catalog, dispose } = createFlatAssemblyCatalog({
      manifestUrl,
      buildGeometry,
      fetchImpl: async () => ({
        ok: true,
        status: 200,
        arrayBuffer: async () => toArrayBuffer(truncated),
      }),
      manifest: makeManifest({
        instances: [{
          part_number: "short-unpacked",
          mesh_url: "meshes/short.mesh",
          vertex_count: 3,
          triangle_count: 1,
        }],
      }),
    });
    try {
      await assert.rejects(
        () => catalog.resolvePart("short-unpacked").getGeometry(),
        (err) => err instanceof Error && err.error_class === "flat-assembly-error" && /size mismatch/.test(err.detail),
      );
    } finally {
      dispose();
    }
  }

  // 6. Triangle index out of range (index >= vertex_count).
  {
    const badIndexMesh = encodeMesh([0, 0, 0, 1, 0, 0, 0, 1, 0], [0, 1, 3]);
    const { catalog, dispose } = createFlatAssemblyCatalog({
      manifestUrl,
      buildGeometry,
      fetchImpl: async () => ({
        ok: true,
        status: 200,
        arrayBuffer: async () => toArrayBuffer(badIndexMesh),
      }),
      manifest: makeManifest({
        instances: [{
          part_number: "bad-index",
          mesh_url: "meshes/bad-index.mesh",
          vertex_count: 3,
          triangle_count: 1,
        }],
      }),
    });
    try {
      await assert.rejects(
        () => catalog.resolvePart("bad-index").getGeometry(),
        (err) => err instanceof Error && err.error_class === "flat-assembly-error" && /index out of range/.test(err.detail),
      );
    } finally {
      dispose();
    }
  }
});

test("createFlatAssemblyCatalog slices packed meshes, evicts buffers, and aborts on dispose", async () => {
  const manifestUrl = new URL("https://viewer.test/assets/s42/assembly.json");
  const meshA = encodeMesh([0, 0, 0, 1, 0, 0, 0, 1, 0], [0, 1, 2]);
  const meshB = encodeMesh([2, 0, 0, 3, 0, 0, 2, 1, 0], [0, 1, 2]);
  const combined = new Uint8Array(meshA.byteLength + meshB.byteLength);
  combined.set(meshA, 0);
  combined.set(meshB, meshA.byteLength);
  const gzPack0 = gzipSync(combined);
  const pack0Url = new URL("meshes/pack-000.meshpack", manifestUrl).href;

  const pack1Gate = deferred();
  let pack1Signal = null;

  const { catalog, dispose, meshPackReader } = createFlatAssemblyCatalog({
    manifestUrl,
    buildGeometry: (vertices, triangles) => ({
      vertices: Array.from(vertices),
      triangles: Array.from(triangles),
    }),
    fetchImpl: async (url, options) => {
      if (url.href === pack0Url) {
        return { ok: true, status: 200, arrayBuffer: async () => toArrayBuffer(gzPack0) };
      }
      pack1Signal = options?.signal ?? null;
      await pack1Gate.promise;
      return { ok: true, status: 200, arrayBuffer: async () => new ArrayBuffer(0) };
    },
    manifest: makeManifest({
      mesh_packs: [
        { url: "meshes/pack-000.meshpack", compression: "gzip", sha256: sha256Hex(gzPack0) },
        { url: "meshes/pack-001.meshpack", compression: "gzip", sha256: "0".repeat(64) },
      ],
      instances: [
        {
          part_number: "part-a",
          mesh_url: "meshes/pack-000.meshpack",
          mesh_offset: 0,
          mesh_length: meshA.byteLength,
          vertex_count: 3,
          triangle_count: 1,
        },
        {
          part_number: "part-b",
          mesh_url: "meshes/pack-000.meshpack",
          mesh_offset: meshA.byteLength,
          mesh_length: meshB.byteLength,
          vertex_count: 3,
          triangle_count: 1,
        },
      ],
    }),
  });

  const geomA = await catalog.resolvePart("part-a").getGeometry();
  assert.deepEqual(geomA.summary, { vertex_count: 3, triangle_count: 1 });
  assert.deepEqual(geomA.geometry.vertices, [0, 0, 0, 1, 0, 0, 0, 1, 0]);
  assert.equal(meshPackReader.meshPackBuffers.has(pack0Url), true);

  const geomB = await catalog.resolvePart("part-b").getGeometry();
  assert.deepEqual(geomB.geometry.vertices, [2, 0, 0, 3, 0, 0, 2, 1, 0]);
  // Second and final consumer evicts decompressed pack buffer.
  assert.equal(meshPackReader.meshPackBuffers.has(pack0Url), false);

  // Unknown part resolves to null.
  assert.equal(catalog.resolvePart("does-not-exist"), null);

  // Disposing aborts in-flight prefetch and clears maps.
  assert.ok(pack1Signal);
  assert.equal(pack1Signal.aborted, false);
  dispose();
  assert.equal(pack1Signal.aborted, true);
  assert.equal(meshPackReader.prefetchedCompressed.size, 0);
  assert.equal(meshPackReader.meshPackBuffers.size, 0);
  pack1Gate.resolve();
});

test("embed.js and viewer.js both delegate flat-assembly loading to flat_assembly_loader.js", () => {
  const embedSrc = readFileSync(new URL("../site/viewer/embed.js", import.meta.url), "utf8");
  const viewerSrc = readFileSync(new URL("../site/viewer/viewer.js", import.meta.url), "utf8");

  for (const src of [embedSrc, viewerSrc]) {
    assert.match(src, /loadFlatAssemblyManifest/);
    assert.match(src, /createFlatAssemblyCatalog/);
    assert.match(src, /from "\.\/flat_assembly_loader\.js"/);
  }

  // embed.js must not carry inline mesh-pack loading or binary catalog slicing.
  assert.doesNotMatch(embedSrc, /\bmeshPackInfo\b/);
  assert.doesNotMatch(embedSrc, /\breadMeshPack\b/);
  assert.doesNotMatch(embedSrc, /\bDecompressionStream\b/);
  assert.doesNotMatch(embedSrc, /crypto\.subtle\.digest/);
});
