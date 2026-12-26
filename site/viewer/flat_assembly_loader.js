/* Bounded-parallel mesh pack prefetching and WASM-decoupled boot coordination
   for hosted flat assembly manifests (e.g. TR-1700 S42).

   Compressed pack ArrayBuffers are prefetched with bounded concurrency while
   SHA-256 verification and gzip decompression stay lazy on first consumer
   access so at most one decompressed pack buffer resides in memory at a time. */

export const DEFAULT_PACK_PREFETCH_CONCURRENCY = 4;

async function defaultDigestSha256(buffer) {
  return crypto.subtle.digest("SHA-256", buffer);
}

async function defaultDecompressGzip(compressed) {
  if (typeof DecompressionStream !== "function") {
    throw new Error("this browser cannot decompress the S42 mesh package");
  }
  const stream = new Blob([compressed]).stream().pipeThrough(new DecompressionStream("gzip"));
  return new Response(stream).arrayBuffer();
}

function toHexDigest(digestBuffer) {
  return Array.from(new Uint8Array(digestBuffer), (byte) => byte.toString(16).padStart(2, "0")).join("");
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
    if (!packResponse.ok) throw new Error(`mesh pack fetch failed: ${packResponse.status}`);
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
            throw new Error("S42 mesh package checksum mismatch");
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
 * Coordinates parallel WASM initialization and flat assembly boot.
 *
 * Starts `initWasm()` once immediately and stores its promise as `wasmReady`.
 * When `hasFlatAssembly` is true, invokes `loadFlatAssembly(wasmReady)`
 * immediately without gating behind WASM initialization, and only surfaces a
 * WASM init failure via `onWasmError` when no flat assembly boot is active.
 */
export function coordinateFlatAssemblyBoot({
  hasFlatAssembly,
  initWasm,
  loadFlatAssembly,
  onFlatAssemblyLoaded,
  onFlatAssemblyError,
  onWasmReady,
  onWasmError,
}) {
  const wasmReady = Promise.resolve().then(() => initWasm());
  // Prevent unhandled rejection when a predecoded flat assembly runs without WASM.
  wasmReady.catch(() => {});

  const wasmPromise = wasmReady.then(
    () => onWasmReady?.({ hasFlatAssembly }),
    (err) => {
      if (!hasFlatAssembly) {
        return onWasmError?.(err);
      }
      return undefined;
    },
  );

  let flatAssemblyPromise = null;
  if (hasFlatAssembly) {
    flatAssemblyPromise = Promise.resolve()
      .then(() => loadFlatAssembly(wasmReady))
      .then(
        (loaded) => onFlatAssemblyLoaded?.(loaded),
        (err) => onFlatAssemblyError?.(err),
      );
  }

  return { wasmReady, wasmPromise, flatAssemblyPromise };
}
