/* Bounded-parallel mesh pack prefetching and WASM-decoupled boot coordination
   for hosted flat assembly manifests (e.g. TR-1700 S42).

   Compressed pack ArrayBuffers are prefetched with bounded concurrency while
   SHA-256 verification and gzip decompression stay lazy on first consumer
   access so at most one decompressed pack buffer resides in memory at a time. */

export const DEFAULT_PACK_PREFETCH_CONCURRENCY = 4;
export const FLAT_ASSEMBLY_SCHEMA = "catpart-viewer-flat-assembly-v1";
export const FLAT_ASSEMBLY_COORDINATE_FRAME = "mesh-assembly-world";

function flatAssemblyError(detail, errorClass = "flat-assembly-error") {
  const err = new Error(detail);
  err.error_class = errorClass;
  err.detail = detail;
  return err;
}

async function defaultDigestSha256(buffer) {
  return crypto.subtle.digest("SHA-256", buffer);
}

async function defaultDecompressGzip(compressed) {
  if (typeof DecompressionStream !== "function") {
    throw flatAssemblyError("this browser cannot decompress the S42 mesh package");
  }
  const stream = new Blob([compressed]).stream().pipeThrough(new DecompressionStream("gzip"));
  return new Response(stream).arrayBuffer();
}

function toHexDigest(digestBuffer) {
  return Array.from(new Uint8Array(digestBuffer), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/**
 * Validates and fetches a same-origin flat-assembly manifest JSON document.
 * Throws standard Error instances annotated with `error_class` and `detail`.
 */
export async function loadFlatAssemblyManifest({
  manifestPath,
  baseUrl,
  origin,
  fetchImpl = globalThis.fetch,
  isCancelled = null,
} = {}) {
  const manifestUrl = new URL(manifestPath, baseUrl);
  const expectedOrigin = origin ?? new URL(baseUrl).origin;
  if (manifestUrl.origin !== expectedOrigin) {
    throw flatAssemblyError(
      "flat assembly manifest must be served from the viewer's origin",
      "flat-assembly-error",
    );
  }
  const response = await fetchImpl(manifestUrl);
  if (isCancelled?.()) return { cancelled: true, manifestUrl, manifest: null };
  if (!response.ok) {
    throw flatAssemblyError(
      `flat assembly manifest fetch failed: HTTP ${response.status}`,
      "remote-http-error",
    );
  }
  const manifest = await response.json();
  if (isCancelled?.()) return { cancelled: true, manifestUrl, manifest: null };
  if (
    !manifest ||
    manifest.schema !== FLAT_ASSEMBLY_SCHEMA ||
    manifest.coordinate_frame !== FLAT_ASSEMBLY_COORDINATE_FRAME ||
    !Array.isArray(manifest.instances) ||
    manifest.instances.length === 0
  ) {
    throw flatAssemblyError(
      "invalid flat assembly manifest or coordinate frame",
      "flat-assembly-error",
    );
  }
  return { cancelled: false, manifestUrl, manifest };
}

/**
 * Creates a ref-counted mesh pack reader that prefetches unique same-origin
 * compressed pack payloads with bounded concurrency and lazily verifies and
 * decompresses each pack on first consumer access.
 */
export function createMeshPackReader({
  manifestUrl,
  meshPacks = [],
  meshPackConsumers = new Map(),
  concurrency = DEFAULT_PACK_PREFETCH_CONCURRENCY,
  fetchImpl = globalThis.fetch,
  digestSha256 = defaultDigestSha256,
  decompressGzip = defaultDecompressGzip,
} = {}) {
  const maxConcurrency = Math.max(1, Number.isFinite(concurrency) ? Math.floor(concurrency) : DEFAULT_PACK_PREFETCH_CONCURRENCY);
  const meshPackInfo = new Map();
  const prefetchUrls = [];
  const seenPrefetchUrls = new Set();

  for (const pack of Array.isArray(meshPacks) ? meshPacks : []) {
    if (typeof pack?.url !== "string") continue;
    const packUrl = new URL(pack.url, manifestUrl);
    if (packUrl.origin !== manifestUrl.origin) continue;
    if (typeof pack.sha256 === "string") {
      meshPackInfo.set(packUrl.href, {
        sha256: pack.sha256.toLowerCase(),
        compression: pack.compression,
      });
    }
    if (!seenPrefetchUrls.has(packUrl.href)) {
      seenPrefetchUrls.add(packUrl.href);
      prefetchUrls.push(packUrl);
    }
  }

  const abortController = typeof AbortController === "function" ? new AbortController() : null;
  const prefetchedCompressed = new Map();
  const meshPackBuffers = new Map();
  const pendingQueue = [];
  let activeFetches = 0;
  let disposed = false;

  async function fetchCompressedPack(url, priority) {
    const options = {};
    if (abortController) options.signal = abortController.signal;
    if (priority) options.priority = priority;
    const packResponse = await fetchImpl(url, Object.keys(options).length > 0 ? options : undefined);
    if (!packResponse.ok) throw flatAssemblyError(`mesh pack fetch failed: ${packResponse.status}`);
    return packResponse.arrayBuffer();
  }

  function pumpPrefetchQueue() {
    while (!disposed && activeFetches < maxConcurrency && pendingQueue.length > 0) {
      const task = pendingQueue.shift();
      activeFetches += 1;
      fetchCompressedPack(task.url, task.priority)
        .then(task.resolve, task.reject)
        .finally(() => {
          activeFetches -= 1;
          pumpPrefetchQueue();
        });
    }
  }

  for (let index = 0; index < prefetchUrls.length; index += 1) {
    const packUrl = prefetchUrls[index];
    const priority = index === 0 ? "high" : "low";
    const compressedPromise = new Promise((resolve, reject) => {
      pendingQueue.push({ url: packUrl, priority, resolve, reject });
    });
    // Suppress unhandledRejection if loading aborts or fails before this pack is consumed.
    compressedPromise.catch(() => {});
    prefetchedCompressed.set(packUrl.href, compressedPromise);
  }
  pumpPrefetchQueue();

  async function readMeshPack(meshUrl) {
    let entry = meshPackBuffers.get(meshUrl.href);
    if (!entry) {
      const compressedPromise = prefetchedCompressed.get(meshUrl.href);
      prefetchedCompressed.delete(meshUrl.href);
      const promise = (async () => {
        let compressed = compressedPromise
          ? await compressedPromise
          : await fetchCompressedPack(meshUrl);
        const packInfo = meshPackInfo.get(meshUrl.href);
        if (packInfo?.sha256) {
          const digest = await digestSha256(compressed);
          if (toHexDigest(digest) !== packInfo.sha256) {
            throw flatAssemblyError("S42 mesh package checksum mismatch");
          }
        }
        if (packInfo?.compression === "gzip") {
          const decompressed = await decompressGzip(compressed);
          compressed = null;
          return decompressed;
        }
        return compressed;
      })();
      entry = { promise, remaining: meshPackConsumers.get(meshUrl.href) || 0 };
      meshPackBuffers.set(meshUrl.href, entry);
    }
    try {
      return await entry.promise;
    } finally {
      entry.remaining -= 1;
      if (entry.remaining <= 0) meshPackBuffers.delete(meshUrl.href);
    }
  }

  function dispose() {
    disposed = true;
    pendingQueue.length = 0;
    if (abortController) abortController.abort();
    prefetchedCompressed.clear();
    meshPackBuffers.clear();
  }

  return {
    readMeshPack,
    dispose,
    meshPackInfo,
    prefetchedCompressed,
    meshPackBuffers,
  };
}

/**
 * Validates flat-assembly instance entries, initializes bounded mesh-pack
 * prefetching, and builds a `{ resolvePart }` catalog using an injected
 * `buildGeometry(vertices, triangles)` callback.
 */
export function createFlatAssemblyCatalog({
  manifest,
  manifestUrl,
  buildGeometry,
  concurrency = DEFAULT_PACK_PREFETCH_CONCURRENCY,
  fetchImpl = globalThis.fetch,
  digestSha256,
  decompressGzip,
} = {}) {
  const seenPartNumbers = new Set();
  const meshPackConsumers = new Map();

  for (const record of manifest.instances) {
    if (
      !record || typeof record.part_number !== "string" ||
      (typeof record.source_url !== "string" && typeof record.mesh_url !== "string") ||
      seenPartNumbers.has(record.part_number)
    ) {
      throw flatAssemblyError("flat assembly manifest has an invalid or duplicate part entry");
    }
    seenPartNumbers.add(record.part_number);

    if (typeof record.source_url === "string") {
      const assetUrl = new URL(record.source_url, manifestUrl);
      if (assetUrl.origin !== manifestUrl.origin) {
        throw flatAssemblyError(`flat assembly part must be same-origin: ${record.part_number}`);
      }
    }

    if (typeof record.mesh_url === "string") {
      const meshUrl = new URL(record.mesh_url, manifestUrl);
      if (meshUrl.origin !== manifestUrl.origin) {
        throw flatAssemblyError(`flat assembly mesh must be same-origin: ${record.part_number}`);
      }
      if (Number.isSafeInteger(record.mesh_offset)) {
        meshPackConsumers.set(meshUrl.href, (meshPackConsumers.get(meshUrl.href) || 0) + 1);
      }
    }
  }

  const meshPackReader = createMeshPackReader({
    manifestUrl,
    meshPacks: manifest.mesh_packs,
    meshPackConsumers,
    concurrency,
    fetchImpl,
    digestSha256,
    decompressGzip,
  });
  const { readMeshPack } = meshPackReader;

  const entries = new Map();
  for (const record of manifest.instances) {
    entries.set(record.part_number, {
      ...(typeof record.source_url === "string" ? {
        getBytes: async () => {
          const assetUrl = new URL(record.source_url, manifestUrl);
          if (assetUrl.origin !== manifestUrl.origin) {
            throw flatAssemblyError(`flat assembly part must be same-origin: ${record.part_number}`);
          }
          const partResponse = await fetchImpl(assetUrl);
          if (!partResponse.ok) throw flatAssemblyError(`part fetch failed: ${partResponse.status}`);
          return new Uint8Array(await partResponse.arrayBuffer());
        },
      } : {}),
      ...(typeof record.mesh_url === "string" ? {
        getGeometry: async () => {
          if (
            !Number.isSafeInteger(record.vertex_count) || record.vertex_count <= 0 ||
            !Number.isSafeInteger(record.triangle_count) || record.triangle_count <= 0
          ) {
            throw flatAssemblyError(`invalid predecoded mesh counts for ${record.part_number}`);
          }
          const meshUrl = new URL(record.mesh_url, manifestUrl);
          if (meshUrl.origin !== manifestUrl.origin) {
            throw flatAssemblyError(`flat assembly mesh must be same-origin: ${record.part_number}`);
          }
          const vertexBytes = record.vertex_count * 3 * Float32Array.BYTES_PER_ELEMENT;
          const indexBytes = record.triangle_count * 3 * Uint32Array.BYTES_PER_ELEMENT;
          const meshBytes = vertexBytes + indexBytes;
          if (!Number.isSafeInteger(meshBytes)) {
            throw flatAssemblyError(`predecoded mesh is too large for ${record.part_number}`);
          }
          const packed = record.mesh_offset !== undefined || record.mesh_length !== undefined;
          let sourceBuffer;
          let baseOffset = 0;
          let byteLength = 0;
          if (packed) {
            if (
              !Number.isSafeInteger(record.mesh_offset) || record.mesh_offset < 0 ||
              !Number.isSafeInteger(record.mesh_length) || record.mesh_length !== meshBytes ||
              !meshPackConsumers.has(meshUrl.href)
            ) {
              throw flatAssemblyError(`invalid packed mesh range for ${record.part_number}`);
            }
            const packBuffer = await readMeshPack(meshUrl);
            const meshEnd = record.mesh_offset + record.mesh_length;
            if (!Number.isSafeInteger(meshEnd) || meshEnd > packBuffer.byteLength) {
              throw flatAssemblyError(`packed mesh range exceeds its package for ${record.part_number}`);
            }
            sourceBuffer = packBuffer;
            baseOffset = record.mesh_offset;
            byteLength = record.mesh_length;
          } else {
            const meshResponse = await fetchImpl(meshUrl);
            if (!meshResponse.ok) throw flatAssemblyError(`mesh fetch failed: ${meshResponse.status}`);
            sourceBuffer = await meshResponse.arrayBuffer();
            baseOffset = 0;
            byteLength = sourceBuffer.byteLength;
          }
          if (byteLength !== vertexBytes + indexBytes) {
            throw flatAssemblyError(`predecoded mesh size mismatch for ${record.part_number}`);
          }
          const vertexOffset = baseOffset;
          const indexOffset = baseOffset + vertexBytes;
          const vertices = vertexOffset % Float32Array.BYTES_PER_ELEMENT === 0
            ? new Float32Array(sourceBuffer, vertexOffset, record.vertex_count * 3)
            : new Float32Array(sourceBuffer.slice(vertexOffset, vertexOffset + vertexBytes));
          const triangles = indexOffset % Uint32Array.BYTES_PER_ELEMENT === 0
            ? new Uint32Array(sourceBuffer, indexOffset, record.triangle_count * 3)
            : new Uint32Array(sourceBuffer.slice(indexOffset, indexOffset + indexBytes));
          const vertexCount = record.vertex_count;
          for (let i = 0, len = triangles.length; i < len; i += 1) {
            if (triangles[i] >= vertexCount) {
              throw flatAssemblyError(`predecoded mesh index out of range for ${record.part_number}`);
            }
          }
          return {
            geometry: buildGeometry(vertices, triangles),
            summary: { vertex_count: record.vertex_count, triangle_count: record.triangle_count },
          };
        },
      } : {}),
    });
  }

  return {
    catalog: { resolvePart: (name) => entries.get(name) || null },
    dispose: meshPackReader.dispose,
    meshPackReader,
    meshPackConsumers,
  };
}
