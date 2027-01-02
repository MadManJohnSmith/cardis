import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { gzipSync } from "node:zlib";
import test from "node:test";

import {
  SHARED_NEXT_STEPS,
  computeCurrentFit,
  createWasmInitializer,
  dropUnusable,
  parseSharedViewParams,
  resolveNextStep,
} from "../site/viewer/viewer_core.js";
import { createFlatAssemblyCatalog } from "../site/viewer/flat_assembly_loader.js";

function sha256Hex(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

function encodeTriangleMesh(offsetX = 0, indices = [0, 1, 2]) {
  const vertices = new Float32Array([
    offsetX, 0, 0,
    offsetX + 1, 0, 0,
    offsetX, 1, 0,
  ]);
  const triangles = new Uint32Array(indices);
  const out = new Uint8Array(vertices.byteLength + triangles.byteLength);
  out.set(new Uint8Array(vertices.buffer), 0);
  out.set(new Uint8Array(triangles.buffer), vertices.byteLength);
  return out;
}

function toArrayBuffer(uint8) {
  return uint8.buffer.slice(uint8.byteOffset, uint8.byteOffset + uint8.byteLength);
}

test("createWasmInitializer deduplicates concurrent calls and caches resolved promise", async () => {
  let calls = 0;
  let release;
  const gate = new Promise((res) => {
    release = res;
  });
  const ensureWasmReady = createWasmInitializer(async () => {
    calls += 1;
    await gate;
    return "ready";
  });

  const p1 = ensureWasmReady();
  const p2 = ensureWasmReady();
  assert.equal(calls, 0);
  release();

  const [r1, r2] = await Promise.all([p1, p2]);
  assert.equal(r1, "ready");
  assert.equal(r2, "ready");
  assert.equal(calls, 1);

  const r3 = await ensureWasmReady();
  assert.equal(r3, "ready");
  assert.equal(calls, 1);
});

test("createWasmInitializer retries after both async rejection and synchronous throw", async () => {
  let attempt = 0;
  const ensureWasmReady = createWasmInitializer(() => {
    attempt += 1;
    if (attempt === 1) {
      throw new Error("sync boom");
    }
    if (attempt === 2) {
      return Promise.reject(new Error("async boom"));
    }
    return Promise.resolve("ok");
  });

  await assert.rejects(() => ensureWasmReady(), /sync boom/);
  await assert.rejects(() => ensureWasmReady(), /async boom/);
  assert.equal(await ensureWasmReady(), "ok");
  assert.equal(attempt, 3);
  assert.equal(await ensureWasmReady(), "ok");
  assert.equal(attempt, 3);
});

test("computeCurrentFit returns world bounds in assembly mode and sceneBounds or fallback in part mode", () => {
  const worldBounds = { center: { x: 1, y: 2, z: 3 }, radius: 42 };
  const calls = [];
  const fakeAssemblyScene = {
    computeBoundingSphere(space) {
      calls.push(space);
      return worldBounds;
    },
  };
  const partBounds = { center: { x: 4, y: 5, z: 6 }, radius: 7 };

  assert.equal(computeCurrentFit("assembly", fakeAssemblyScene, partBounds), worldBounds);
  assert.deepEqual(calls, ["world"]);

  assert.equal(computeCurrentFit("part", fakeAssemblyScene, partBounds), partBounds);

  const customDefault = { x: 9, y: 8, z: 7 };
  assert.deepEqual(computeCurrentFit("part", fakeAssemblyScene, null, customDefault), {
    center: customDefault,
    radius: 10,
  });
  assert.deepEqual(computeCurrentFit("part", fakeAssemblyScene, null), {
    center: { x: 0, y: 0, z: 0 },
    radius: 10,
  });
});

test("resolveNextStep preserves exact guidance parity for embed.js and viewer.js rules", () => {
  const embedRules = [
    ...SHARED_NEXT_STEPS,
    [/^webgl-unavailable/, "Turn on hardware acceleration or open this page in another browser."],
  ];
  const embedFallback = "Open the full viewer for diagnostic details.";

  assert.equal(
    resolveNextStep("invalid-url-scheme", embedRules, embedFallback),
    "Only https:// URLs are allowed for remote models (or http://localhost and http://127.0.0.1 for local development).",
  );
  assert.equal(
    resolveNextStep("remote-http-error", embedRules, embedFallback),
    "Check that the URL is spelled correctly and publicly reachable without authentication.",
  );
  assert.equal(
    resolveNextStep("remote-size-limit", embedRules, embedFallback),
    "The remote download exceeded the browser safety limit (128 MiB per file, 512 MiB total).",
  );
  assert.equal(
    resolveNextStep("remote-cors-error", embedRules, embedFallback),
    "The hosting server blocked cross-origin browser requests (CORS). Configure Access-Control-Allow-Origin on the host.",
  );
  assert.equal(
    resolveNextStep("not-catia", embedRules, embedFallback),
    "This does not look like a CATIA V5 .CATPart or .CATProduct file.",
  );
  assert.equal(
    resolveNextStep("truncated-header", embedRules, embedFallback),
    "The file seems to be cut short.",
  );
  assert.equal(
    resolveNextStep("missing-product-file", embedRules, embedFallback),
    "A file the assembly needs is missing.",
  );
  assert.equal(
    resolveNextStep("webgl-unavailable", embedRules, embedFallback),
    "Turn on hardware acceleration or open this page in another browser.",
  );
  assert.equal(resolveNextStep("unknown-class", embedRules, embedFallback), embedFallback);
  assert.equal(resolveNextStep(null, embedRules, embedFallback), embedFallback);

  const viewerRules = [
    [/^(not-catia|not-a-catpart)/, "This does not look like a CATIA V5 file. Check that it is a .CATPart or .CATProduct saved by CATIA V5, not V4 or 3DEXPERIENCE."],
    [/^truncated/, "The file seems to be cut short. Download or copy it again, then drop it here once more."],
    [/^missing-(product-)?file/, "A file the assembly needs is missing. Drop the .CATProduct together with all its .CATPart files, or a .zip of the whole folder."],
    [/^remote-size-limit/, "The remote download exceeded the browser safety limit (128 MiB per file, 512 MiB total). Download the files locally and open them directly instead."],
    [/^remote-cors-error/, "The hosting server blocked cross-origin browser requests (CORS). Configure the server to send Access-Control-Allow-Origin, or download the file locally and drop it here."],
    ...SHARED_NEXT_STEPS,
  ];
  const viewerFallback = "You can report it on GitHub with the error name above; the file itself is not needed.";

  assert.equal(
    resolveNextStep("invalid-url-scheme", viewerRules, viewerFallback),
    "Only https:// URLs are allowed for remote models (or http://localhost and http://127.0.0.1 for local development).",
  );
  assert.equal(
    resolveNextStep("remote-http-error", viewerRules, viewerFallback),
    "Check that the URL is spelled correctly and publicly reachable without authentication.",
  );
  assert.equal(
    resolveNextStep("not-a-catpart", viewerRules, viewerFallback),
    "This does not look like a CATIA V5 file. Check that it is a .CATPart or .CATProduct saved by CATIA V5, not V4 or 3DEXPERIENCE.",
  );
  assert.equal(
    resolveNextStep("remote-cors-error", viewerRules, viewerFallback),
    "The hosting server blocked cross-origin browser requests (CORS). Configure the server to send Access-Control-Allow-Origin, or download the file locally and drop it here.",
  );
  assert.equal(resolveNextStep("totally-unknown", viewerRules, viewerFallback), viewerFallback);
});

test("parseSharedViewParams parses view, proj, and cut with hash precedence and edge-case validation", () => {
  const fromHash = parseSharedViewParams(
    "#view=0.5,1.2,100,1,2,3,0,0,1&proj=ortho&cut=-x:580,z:420",
    "?view=9,9,9,0,0,0,0,1,0&proj=persp&cut=y:200",
  );
  assert.deepEqual(fromHash.pose, {
    az: 0.5,
    pol: 1.2,
    radius: 100,
    target: [1, 2, 3],
    up: [0, 0, 1],
  });
  assert.equal(fromHash.projection, "orthographic");
  assert.deepEqual(fromHash.cut, {
    x: { enabled: true, flipped: true, slider: 580, offset: null },
    z: { enabled: true, flipped: false, slider: 420, offset: null },
  });

  const fromSearch = parseSharedViewParams(
    "",
    "?view=1,2,3,4,5,6,0,1,0&proj=persp&cut=y:250",
  );
  assert.deepEqual(fromSearch.pose, {
    az: 1,
    pol: 2,
    radius: 3,
    target: [4, 5, 6],
    up: [0, 1, 0],
  });
  assert.equal(fromSearch.projection, "perspective");
  assert.deepEqual(fromSearch.cut, {
    y: { enabled: true, flipped: false, slider: 250, offset: null },
  });

  assert.equal(parseSharedViewParams("#proj=orthographic", "").projection, "orthographic");
  assert.equal(parseSharedViewParams("#proj=perspective", "").projection, "perspective");
  assert.equal(parseSharedViewParams("#proj=isometric", "").projection, null);

  // Invalid view cases: wrong length, non-finite number, zero up vector.
  assert.equal(parseSharedViewParams("#view=1,2,3", "").pose, null);
  assert.equal(parseSharedViewParams("#view=1,2,NaN,4,5,6,0,0,1", "").pose, null);
  assert.equal(parseSharedViewParams("#view=1,2,Infinity,4,5,6,0,0,1", "").pose, null);
  assert.equal(parseSharedViewParams("#view=1,2,3,4,5,6,0,0,0", "").pose, null);

  // Invalid cut and empty inputs.
  assert.deepEqual(parseSharedViewParams("", ""), { pose: null, projection: null, cut: null });
  assert.equal(parseSharedViewParams("#cut=invalid", "").cut, null);
});

test("createFlatAssemblyCatalog validates packed and unpacked meshes, ref-counts pack release, and disposes on error", async () => {
  const manifestUrl = new URL("https://viewer.test/assets/s42/assembly.json");
  const raw0 = encodeTriangleMesh(0);
  const raw1 = encodeTriangleMesh(5);
  const packBytes = new Uint8Array(raw0.byteLength + raw1.byteLength);
  packBytes.set(raw0, 0);
  packBytes.set(raw1, raw0.byteLength);
  const packGz = gzipSync(packBytes);
  const packSha = sha256Hex(packGz);

  const manifest = {
    schema: "catpart-viewer-flat-assembly-v1",
    coordinate_frame: "mesh-assembly-world",
    mesh_packs: [{ url: "meshes/pack-000.meshpack", compression: "gzip", sha256: packSha }],
    instances: [
      {
        part_number: "packed-a",
        vertex_count: 3,
        triangle_count: 1,
        mesh_url: "meshes/pack-000.meshpack",
        mesh_offset: 0,
        mesh_length: raw0.byteLength,
      },
      {
        part_number: "packed-b",
        vertex_count: 3,
        triangle_count: 1,
        mesh_url: "meshes/pack-000.meshpack",
        mesh_offset: raw0.byteLength,
        mesh_length: raw1.byteLength,
      },
      {
        part_number: "unpacked-c",
        vertex_count: 3,
        triangle_count: 1,
        mesh_url: "meshes/unpacked-c.bin",
      },
    ],
  };

  const flatCatalog = createFlatAssemblyCatalog({
    manifest,
    manifestUrl,
    buildGeometry: (vertices, triangles) => ({
      vertexCount: vertices.length / 3,
      triangleCount: triangles.length / 3,
    }),
    fetchImpl: async (url) => {
      if (url.href.endsWith("/pack-000.meshpack")) {
        return { ok: true, status: 200, arrayBuffer: async () => toArrayBuffer(packGz) };
      }
      if (url.href.endsWith("/unpacked-c.bin")) {
        return { ok: true, status: 200, arrayBuffer: async () => toArrayBuffer(raw0) };
      }
      return { ok: false, status: 404, arrayBuffer: async () => new ArrayBuffer(0) };
    },
  });

  const packHref = new URL("meshes/pack-000.meshpack", manifestUrl).href;
  assert.equal(flatCatalog.meshPackConsumers.get(packHref), 2);

  const gA = await flatCatalog.catalog.resolvePart("packed-a").getGeometry();
  assert.deepEqual(gA.geometry, { vertexCount: 3, triangleCount: 1 });
  assert.equal(flatCatalog.meshPackReader.meshPackBuffers.has(packHref), true);

  const gB = await flatCatalog.catalog.resolvePart("packed-b").getGeometry();
  assert.deepEqual(gB.geometry, { vertexCount: 3, triangleCount: 1 });
  assert.equal(flatCatalog.meshPackReader.meshPackBuffers.has(packHref), false);

  const gC = await flatCatalog.catalog.resolvePart("unpacked-c").getGeometry();
  assert.deepEqual(gC.geometry, { vertexCount: 3, triangleCount: 1 });

  flatCatalog.dispose();

  // Out-of-range triangle index is rejected.
  const badIndexRaw = encodeTriangleMesh(0, [0, 1, 99]);
  const badIndexCatalog = createFlatAssemblyCatalog({
    manifest: {
      instances: [
        {
          part_number: "bad-idx",
          vertex_count: 3,
          triangle_count: 1,
          mesh_url: "meshes/bad-idx.bin",
        },
      ],
    },
    manifestUrl,
    buildGeometry: (v, t) => ({ v, t }),
    fetchImpl: async () => ({
      ok: true,
      status: 200,
      arrayBuffer: async () => toArrayBuffer(badIndexRaw),
    }),
  });
  await assert.rejects(
    () => badIndexCatalog.catalog.resolvePart("bad-idx").getGeometry(),
    /predecoded mesh index out of range/,
  );
  badIndexCatalog.dispose();

  // Cross-origin unpacked mesh_url is rejected eagerly without fetching.
  let crossOriginFetched = false;
  assert.throws(
    () => createFlatAssemblyCatalog({
      manifest: {
        instances: [
          {
            part_number: "evil-unpacked",
            vertex_count: 3,
            triangle_count: 1,
            mesh_url: "https://evil.example/mesh.bin",
          },
        ],
      },
      manifestUrl,
      buildGeometry: (v, t) => ({ v, t }),
      fetchImpl: async () => {
        crossOriginFetched = true;
        return { ok: true, status: 200, arrayBuffer: async () => new ArrayBuffer(0) };
      },
    }),
    /same-origin/,
  );
  assert.equal(crossOriginFetched, false);

  // Duplicate part_number throws eagerly before starting any prefetch.
  let duplicateFetchCalls = 0;
  assert.throws(
    () => createFlatAssemblyCatalog({
      manifest: {
        mesh_packs: [{ url: "meshes/pack-000.meshpack", compression: "gzip", sha256: packSha }],
        instances: [
          {
            part_number: "dup",
            vertex_count: 3,
            triangle_count: 1,
            mesh_url: "meshes/pack-000.meshpack",
            mesh_offset: 0,
            mesh_length: raw0.byteLength,
          },
          {
            part_number: "dup",
            vertex_count: 3,
            triangle_count: 1,
            mesh_url: "meshes/pack-000.meshpack",
            mesh_offset: raw0.byteLength,
            mesh_length: raw1.byteLength,
          },
        ],
      },
      manifestUrl,
      buildGeometry: (v, t) => ({ v, t }),
      fetchImpl: async () => {
        duplicateFetchCalls += 1;
        return new Promise(() => {});
      },
    }),
    /invalid or duplicate part entry/,
  );
  assert.equal(duplicateFetchCalls, 0);
});

test("dropUnusable removes triangles with unusable coordinates", () => {
  const vertices = new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0, Infinity, 1e26, NaN]);
  const triangles = new Uint32Array([0, 1, 2, 1, 2, 3]);
  const colors = new Uint8Array([1, 2, 3, 4, 5, 6]);
  const out = dropUnusable(vertices, triangles, colors);
  assert.equal(out.dropped, 1);
  assert.deepEqual([...out.indices], [0, 1, 2]);
  assert.deepEqual([...out.colors], [1, 2, 3]);
  assert.deepEqual([...out.vertices.slice(9)], [0, 0, 0]);
  assert.equal(vertices[9], Infinity);
  const clean = new Float32Array([0, 0, 0]);
  assert.equal(dropUnusable(clean, new Uint32Array()).vertices, clean);
});

test("the size readouts hide the bounds of a damaged part", async () => {
  const { formatSizeReadout } = await import("../site/viewer/measure.js");
  const { formatExtents, buildMassPropertiesSnapshot } = await import("../site/viewer/mass_properties.js");
  for (const bad of [-4.1e19, Infinity, NaN, null]) {
    const bbox = { min: [0, 0, bad], max: [1, 2, 3] };
    assert.equal(formatSizeReadout(bbox), "");
    assert.equal(formatExtents(bbox), "—");
    assert.equal(buildMassPropertiesSnapshot({ bbox }).extents, null);
  }
  const good = { min: [0, 0, 0], max: [1, 2, 3] };
  assert.equal(formatSizeReadout(good), "size 1 × 2 × 3 mm (assumed file units: mm)");
  assert.equal(formatExtents(good), "1.0 × 2.0 × 3.0 mm");
});

test("dropUnusable drops a segment with an unusable end", () => {
  const points = new Float32Array([0, 0, 0, 1, 0, 0, NaN, 0, 0]);
  const out = dropUnusable(points, new Uint32Array([0, 1, 1, 2]), null, 2);
  assert.equal(out.dropped, 1);
  assert.deepEqual([...out.indices], [0, 1]);
});
