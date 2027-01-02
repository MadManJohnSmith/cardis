/* Shared pure orchestration helpers for viewer.js and embed.js.
   Pure native ES module with zero DOM or WASM imports. */

import { decodeSectionCut } from "./section.js";
import { MAX_COORDINATE_MM } from "./mass_properties.js";
import { parseViewerHash } from "./url_loader.js";

/**
 * Shared error-class guidance rules common to both the full and embedded viewers.
 * Callers can prepend viewer-specific overrides before spreading SHARED_NEXT_STEPS
 * into resolveNextStep().
 */
export const SHARED_NEXT_STEPS = [
  [/^invalid-url-scheme/, "Only https:// URLs are allowed for remote models (or http://localhost and http://127.0.0.1 for local development)."],
  [/^remote-http-error/, "Check that the URL is spelled correctly and publicly reachable without authentication."],
  [/^remote-size-limit/, "The remote download exceeded the browser safety limit (128 MiB per file, 512 MiB total)."],
  [/^remote-cors-error/, "The hosting server blocked cross-origin browser requests (CORS). Configure Access-Control-Allow-Origin on the host."],
  [/^(not-catia|not-a-catpart)/, "This does not look like a CATIA V5 .CATPart or .CATProduct file."],
  [/^truncated/, "The file seems to be cut short."],
  [/^missing-(product-)?file/, "A file the assembly needs is missing."],
];

/**
 * Resolves user-facing recovery guidance for an error class against an ordered
 * list of [RegExp, string] rules, returning fallback when no rule matches.
 *
 * @param {string|null|undefined} cls
 * @param {Array<[RegExp, string]>} [rules]
 * @param {string} [fallback]
 * @returns {string}
 */
export function resolveNextStep(cls, rules = SHARED_NEXT_STEPS, fallback = "") {
  const value = cls || "";
  const hit = rules.find(([re]) => re.test(value));
  return hit ? hit[1] : fallback;
}

/**
 * Creates a memoized, retry-on-failure async initializer around a WASM `init`
 * function. Passing `initFn` from the entry module keeps viewer_core.js free
 * of ./pkg/port.js imports.
 *
 * @param {() => Promise<unknown>|unknown} initFn
 * @returns {() => Promise<unknown>}
 */
export function createWasmInitializer(initFn) {
  let wasmReadyPromise = null;
  return async function ensureWasmReady() {
    if (!wasmReadyPromise) {
      wasmReadyPromise = Promise.resolve()
        .then(() => initFn())
        .catch((err) => {
          wasmReadyPromise = null;
          throw err;
        });
    }
    return wasmReadyPromise;
  };
}

/**
 * Returns the active bounding sphere for camera fit calculations: the world
 * bounding sphere of assemblyScene in assembly mode, or sceneBounds (falling
 * back to defaultCenter with radius 10) in part mode.
 *
 * @param {string} mode
 * @param {{ computeBoundingSphere: (space: string) => unknown }} assemblyScene
 * @param {unknown} sceneBounds
 * @param {unknown} [defaultCenter]
 * @returns {unknown}
 */
export function computeCurrentFit(mode, assemblyScene, sceneBounds, defaultCenter = { x: 0, y: 0, z: 0 }) {
  if (mode === "assembly") {
    return assemblyScene.computeBoundingSphere("world");
  }
  return sceneBounds || { center: defaultCenter, radius: 10 };
}

/**
 * Parses shared camera pose (`view`), projection (`proj`), and section cut (`cut`)
 * parameters from URL hash and query strings. Hash parameters take precedence
 * over query-string parameters.
 *
 * @param {string} [hash]
 * @param {string} [search]
 * @returns {{
 *   pose: { az: number, pol: number, radius: number, target: number[], up: number[] } | null,
 *   projection: "orthographic" | "perspective" | null,
 *   cut: Record<string, { enabled: boolean, flipped: boolean, slider: number, offset: null }> | null,
 * }}
 */
export function parseSharedViewParams(hash = "", search = "") {
  const hashState = parseViewerHash(hash || "");
  const query = new URLSearchParams(search || "");

  let pose = null;
  const viewRaw = hashState.view || query.get("view") || "";
  if (viewRaw) {
    const v = viewRaw.split(",").map(Number);
    if (v.length === 9 && v.every(Number.isFinite) && Math.hypot(v[6], v[7], v[8]) > 0) {
      pose = {
        az: v[0],
        pol: v[1],
        radius: v[2],
        target: v.slice(3, 6),
        up: v.slice(6, 9),
      };
    }
  }

  let projection = null;
  const projRaw = hashState.proj || query.get("proj") || "";
  if (projRaw === "ortho" || projRaw === "orthographic") {
    projection = "orthographic";
  } else if (projRaw === "persp" || projRaw === "perspective") {
    projection = "perspective";
  }

  const cutRaw = hashState.cut || query.get("cut") || "";
  const cut = decodeSectionCut(cutRaw);

  return { pose, projection, cut };
}

export { MAX_COORDINATE_MM };

/**
 * A damaged part can decode with a coordinate that is NaN, infinite or beyond
 * MAX_COORDINATE_MM. A NaN turns the bounding sphere into NaN and the canvas
 * stays empty; a huge value shrinks the real part to nothing. This drops the
 * elements that use such a vertex and moves the vertex onto a usable one, so
 * that it cannot widen the bounds. Input without such a value is returned as it
 * is; the input arrays are never changed.
 *
 * @param {Float32Array} vertices xyz triples
 * @param {Uint32Array} indices
 * @param {Uint8Array|null} [colors] RGB per element
 * @param {number} [size] indices per element (3 triangles, 2 segments)
 * @returns {{vertices: Float32Array, indices: Uint32Array, colors: Uint8Array|null, dropped: number}}
 */
export function dropUnusable(vertices, indices, colors = null, size = 3) {
  const bad = new Set();
  for (let i = 0; i < vertices.length; i++) {
    if (!(Math.abs(vertices[i]) <= MAX_COORDINATE_MM)) bad.add((i / 3) | 0);
  }
  if (bad.size === 0) return { vertices, indices, colors, dropped: 0 };
  let anchor = [0, 0, 0];
  for (let v = 0; v < vertices.length / 3; v++) {
    if (!bad.has(v)) {
      anchor = vertices.slice(3 * v, 3 * v + 3);
      break;
    }
  }
  const moved = Float32Array.from(vertices);
  for (const v of bad) moved.set(anchor, 3 * v);
  const kept = [];
  const keptColors = [];
  let dropped = 0;
  for (let e = 0; e < indices.length / size; e++) {
    const element = indices.subarray(size * e, size * e + size);
    if (element.some((v) => bad.has(v))) {
      dropped++;
      continue;
    }
    kept.push(...element);
    if (colors) keptColors.push(...colors.subarray(3 * e, 3 * e + 3));
  }
  return {
    vertices: moved,
    indices: Uint32Array.from(kept),
    colors: colors ? Uint8Array.from(keptColors) : null,
    dropped,
  };
}
