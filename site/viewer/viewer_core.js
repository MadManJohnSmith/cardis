/* Shared pure orchestration helpers for viewer.js and embed.js.
   Pure native ES module with zero DOM or WASM imports. */

import { decodeSectionCut } from "./section.js";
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
