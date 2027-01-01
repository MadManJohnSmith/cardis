/* Remote URL loader, hash state serializer, and share/embed snippet builder.
   Pure ES module, zero npm runtime dependencies.

   Security & memory guardrails:
   - Only https: URLs are allowed for remote fetches (plus http://localhost and
     http://127.0.0.1 for local development). file:, javascript:, data:, and
     other schemes are rejected before calling fetch().
   - Enforces client-side download size caps matching DEFAULT_ZIP_LIMITS
     (128 MiB per file, 512 MiB total) and aborts oversized responses via
     AbortController before exhausting tab memory.
   - Strictly validates URLs and escapes HTML attribute values in generated
     <iframe> embed snippets so no untrusted markup can be injected.
*/

import {
  applyDecodedCut,
  createSectionState,
  decodeSectionCut,
  encodeSectionCut,
} from "./section.js";

export const REMOTE_FETCH_LIMITS = Object.freeze({
  maxFileBytes: 128 * 1024 * 1024, // 128 MiB per file
  maxTotalBytes: 512 * 1024 * 1024, // 512 MiB total across a multi-file batch
});

export const DEFAULT_REMOTE_FETCH_CONCURRENCY = 4;

export class RemoteFetchError extends Error {
  /**
   * @param {string} errorClass
   * @param {string} detail
   * @param {{ url?: string, status?: number, cause?: unknown }} [meta]
   */
  constructor(errorClass, detail, meta = {}) {
    super(detail);
    this.name = "RemoteFetchError";
    this.error_class = errorClass;
    this.detail = detail;
    if (meta.url !== undefined) this.url = meta.url;
    if (meta.status !== undefined) this.status = meta.status;
    if (meta.cause !== undefined) this.cause = meta.cause;
  }
}

/**
 * Validates that a remote model URL uses https: (or http://localhost /
 * http://127.0.0.1 for local development). Throws RemoteFetchError with
 * error_class "invalid-url-scheme" before any network request is made.
 *
 * @param {string} raw
 * @returns {URL}
 */
export function validateRemoteModelUrl(raw) {
  const trimmed = typeof raw === "string" ? raw.trim() : "";
  if (!trimmed) {
    throw new RemoteFetchError("invalid-url-scheme", "Please enter at least one HTTPS URL.");
  }
  let parsed;
  try {
    parsed = new URL(trimmed);
  } catch {
    throw new RemoteFetchError(
      "invalid-url-scheme",
      `Invalid URL: "${trimmed}". Enter a full https:// URL.`,
      { url: trimmed },
    );
  }
  const protocol = parsed.protocol.toLowerCase();
  if (protocol === "https:") {
    return parsed;
  }
  if (protocol === "http:" && (parsed.hostname === "localhost" || parsed.hostname === "127.0.0.1")) {
    return parsed;
  }
  throw new RemoteFetchError(
    "invalid-url-scheme",
    `Disallowed URL scheme "${parsed.protocol}" in "${trimmed}". Only https:// URLs are allowed (or http://localhost / http://127.0.0.1 for local development).`,
    { url: trimmed },
  );
}

/**
 * Parses a multi-line text input into an array of validated URL href strings.
 * Blank lines are ignored. Throws RemoteFetchError if no URLs are provided or
 * any line fails scheme/format validation.
 *
 * @param {string} text
 * @returns {string[]}
 */
export function parseUrlList(text) {
  const lines = String(text || "")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
  if (lines.length === 0) {
    throw new RemoteFetchError("invalid-url-scheme", "Please enter at least one HTTPS URL.");
  }
  return lines.map((line) => validateRemoteModelUrl(line).href);
}

/**
 * Sanitizes a filename derived from Content-Disposition or a URL path.
 * Strips directory components, control characters, and unsafe characters.
 *
 * @param {string} raw
 * @param {string} [fallback]
 * @returns {string}
 */
export function sanitizeFilename(raw, fallback = "model.CATPart") {
  let name = typeof raw === "string" ? raw : "";
  // Strip any path separators (Windows or POSIX) and keep only the basename.
  name = name.replace(/\\/g, "/");
  const lastSlash = name.lastIndexOf("/");
  if (lastSlash >= 0) name = name.slice(lastSlash + 1);
  // Remove control characters, quotes, angle brackets, and leading dots.
  name = name
    .replace(/[\u0000-\u001f\u007f<>:"|?*]/g, "_")
    .replace(/^\.+/, "")
    .trim();
  if (!name || name === "." || name === "..") {
    return fallback;
  }
  return name.slice(0, 240);
}

/**
 * Extracts a filename from a Content-Disposition header value, supporting
 * RFC 5987 filename*=UTF-8''... and standard filename="..." / filename=...
 *
 * @param {string|null|undefined} header
 * @returns {string|null}
 */
export function parseContentDispositionFilename(header) {
  if (!header || typeof header !== "string") return null;
  // RFC 5987 extended parameter: filename*=UTF-8''encoded-name
  const extMatch = /filename\*\s*=\s*(?:UTF-8''|utf-8'')?([^;\r\n]+)/i.exec(header);
  if (extMatch) {
    const raw = extMatch[1].trim().replace(/^["']|["']$/g, "");
    try {
      return decodeURIComponent(raw);
    } catch {
      return raw;
    }
  }
  const quotedMatch = /filename\s*=\s*"([^"]+)"/i.exec(header);
  if (quotedMatch) return quotedMatch[1];
  const bareMatch = /filename\s*=\s*([^;\r\n]+)/i.exec(header);
  if (bareMatch) return bareMatch[1].trim().replace(/^['"]|['"]$/g, "");
  return null;
}

/**
 * Derives a sanitized filename from a fetch Response and its URL.
 *
 * @param {string|URL} url
 * @param {Response|{ headers?: { get?: (k: string) => string|null } }} response
 * @param {number} [index]
 * @returns {string}
 */
export function filenameFromResponse(url, response, index = 0) {
  const fallback = `model-${index + 1}.CATPart`;
  const cd = response?.headers?.get?.("content-disposition");
  const fromCd = parseContentDispositionFilename(cd);
  if (fromCd) {
    return sanitizeFilename(fromCd, fallback);
  }
  try {
    const parsed = url instanceof URL ? url : new URL(String(url));
    const segments = parsed.pathname.split("/").filter(Boolean);
    if (segments.length > 0) {
      let last = segments[segments.length - 1];
      try {
        last = decodeURIComponent(last);
      } catch {
        // Keep raw segment if percent-encoding is malformed.
      }
      return sanitizeFilename(last, fallback);
    }
  } catch {
    // Fall through to fallback.
  }
  return fallback;
}

function formatMiB(bytes) {
  return `${Math.round((bytes / (1024 * 1024)) * 10) / 10} MiB`;
}

/**
 * Fetches one or more remote model URLs in the browser using a bounded parallel
 * worker pool, enforcing URL scheme validation, per-file and total byte limits
 * (via a shared AbortController), and classifying invalid-url-scheme,
 * remote-http-error, remote-size-limit, and remote-cors-error failures.
 *
 * @param {string[]} urls
 * @param {{
 *   fetchImpl?: typeof fetch,
 *   maxFileBytes?: number,
 *   maxTotalBytes?: number,
 *   concurrency?: number,
 *   signal?: AbortSignal,
 *   onProgress?: (info: { index: number, total: number, url: string }) => void,
 * }} [options]
 * @returns {Promise<{ files: File[], urls: string[] }>}
 */
export async function fetchRemoteModels(urls, options = {}) {
  if (!Array.isArray(urls) || urls.length === 0) {
    throw new RemoteFetchError("invalid-url-scheme", "Please enter at least one HTTPS URL.");
  }
  // Validate all URLs before issuing any network request.
  const validated = urls.map((u) => validateRemoteModelUrl(u));
  const fetchImpl = options.fetchImpl || globalThis.fetch;
  const maxFileBytes = options.maxFileBytes ?? REMOTE_FETCH_LIMITS.maxFileBytes;
  const maxTotalBytes = options.maxTotalBytes ?? REMOTE_FETCH_LIMITS.maxTotalBytes;
  const onProgress = typeof options.onProgress === "function" ? options.onProgress : null;
  const concurrency = Math.max(
    1,
    Number.isFinite(options.concurrency)
      ? Math.floor(options.concurrency)
      : DEFAULT_REMOTE_FETCH_CONCURRENCY,
  );
  const externalSignal = options.signal || null;

  const batchController = typeof AbortController === "function" ? new AbortController() : null;
  let firstError = null;

  function failBatch(err) {
    if (!firstError) {
      firstError = err;
    }
    if (batchController && !batchController.signal.aborted) {
      batchController.abort(err);
    }
  }

  const onExternalAbort = () => {
    const abortErr = new RemoteFetchError(
      "remote-cors-error",
      "Remote download was aborted.",
      { url: validated[0].href, cause: externalSignal?.reason },
    );
    failBatch(abortErr);
  };

  if (externalSignal) {
    if (externalSignal.aborted) {
      onExternalAbort();
      throw firstError;
    }
    externalSignal.addEventListener("abort", onExternalAbort, { once: true });
  }

  let totalAccountedBytes = 0;
  let nextIndex = 0;
  let completedCount = 0;
  const files = new Array(validated.length);

  async function fetchOne(index) {
    if (firstError || batchController?.signal.aborted) return;
    const parsedUrl = validated[index];
    const href = parsedUrl.href;

    let response;
    try {
      response = await fetchImpl(href, {
        mode: "cors",
        credentials: "omit",
        ...(batchController ? { signal: batchController.signal } : {}),
      });
    } catch (err) {
      if (firstError) return;
      if (err instanceof RemoteFetchError) {
        failBatch(err);
        return;
      }
      failBatch(
        new RemoteFetchError(
          "remote-cors-error",
          `Could not fetch ${href}: the request was blocked by CORS or a network error (${err && err.message ? err.message : String(err)}).`,
          { url: href, cause: err },
        ),
      );
      return;
    }

    if (firstError || batchController?.signal.aborted) return;

    if (!response || !response.ok) {
      const status = response ? response.status : 0;
      const statusText = response && response.statusText ? ` ${response.statusText}` : "";
      failBatch(
        new RemoteFetchError(
          "remote-http-error",
          `Remote server returned HTTP ${status}${statusText} for ${href}.`,
          { url: href, status },
        ),
      );
      return;
    }

    // Check Content-Length header upfront before reading the body.
    let remainingReserved = 0;
    const contentLengthHeader = response.headers?.get?.("content-length");
    if (contentLengthHeader !== null && contentLengthHeader !== undefined && contentLengthHeader !== "") {
      const declared = Number(contentLengthHeader);
      if (Number.isFinite(declared) && declared >= 0) {
        if (declared > maxFileBytes) {
          failBatch(
            new RemoteFetchError(
              "remote-size-limit",
              `Remote file ${href} (${formatMiB(declared)}) exceeds the ${formatMiB(maxFileBytes)} per-file limit.`,
              { url: href },
            ),
          );
          return;
        }
        if (totalAccountedBytes + declared > maxTotalBytes) {
          failBatch(
            new RemoteFetchError(
              "remote-size-limit",
              `Remote download exceeds the ${formatMiB(maxTotalBytes)} total size limit.`,
              { url: href },
            ),
          );
          return;
        }
        totalAccountedBytes += declared;
        remainingReserved = declared;
      }
    }

    // Stream response body to enforce byte limits even without Content-Length.
    let bytes;
    if (response.body && typeof response.body.getReader === "function") {
      const reader = response.body.getReader();
      const onBatchAbort = () => {
        reader.cancel().catch(() => {});
      };
      batchController?.signal.addEventListener("abort", onBatchAbort, { once: true });
      const chunks = [];
      let fileBytes = 0;
      try {
        while (true) {
          if (firstError || batchController?.signal.aborted) {
            try { await reader.cancel(); } catch { /* ignore */ }
            return;
          }
          const { done, value } = await reader.read();
          if (done) break;
          if (!value || value.byteLength === 0) continue;
          const chunkLen = value.byteLength;
          fileBytes += chunkLen;
          if (remainingReserved > 0) {
            const fromReserve = Math.min(remainingReserved, chunkLen);
            remainingReserved -= fromReserve;
            totalAccountedBytes += chunkLen - fromReserve;
          } else {
            totalAccountedBytes += chunkLen;
          }
          if (fileBytes > maxFileBytes) {
            failBatch(
              new RemoteFetchError(
                "remote-size-limit",
                `Remote file ${href} exceeded the ${formatMiB(maxFileBytes)} per-file limit.`,
                { url: href },
              ),
            );
            try { await reader.cancel(); } catch { /* ignore */ }
            return;
          }
          if (totalAccountedBytes > maxTotalBytes) {
            failBatch(
              new RemoteFetchError(
                "remote-size-limit",
                `Remote download exceeds the ${formatMiB(maxTotalBytes)} total size limit.`,
                { url: href },
              ),
            );
            try { await reader.cancel(); } catch { /* ignore */ }
            return;
          }
          chunks.push(value);
        }
        if (remainingReserved > 0) {
          totalAccountedBytes -= remainingReserved;
          remainingReserved = 0;
        }
      } catch (err) {
        if (firstError) return;
        if (err instanceof RemoteFetchError) {
          failBatch(err);
          return;
        }
        failBatch(
          new RemoteFetchError(
            "remote-cors-error",
            `Interrupted while downloading ${href}: ${err && err.message ? err.message : String(err)}.`,
            { url: href, cause: err },
          ),
        );
        return;
      } finally {
        batchController?.signal.removeEventListener("abort", onBatchAbort);
      }
      if (firstError || batchController?.signal.aborted) return;
      bytes = new Uint8Array(fileBytes);
      let offset = 0;
      for (const chunk of chunks) {
        bytes.set(chunk, offset);
        offset += chunk.byteLength;
      }
    } else {
      let buf;
      try {
        buf = await response.arrayBuffer();
      } catch (err) {
        if (firstError) return;
        failBatch(
          new RemoteFetchError(
            "remote-cors-error",
            `Interrupted while downloading ${href}: ${err && err.message ? err.message : String(err)}.`,
            { url: href, cause: err },
          ),
        );
        return;
      }
      if (firstError || batchController?.signal.aborted) return;
      const fileBytes = buf.byteLength;
      if (remainingReserved > 0) {
        const fromReserve = Math.min(remainingReserved, fileBytes);
        remainingReserved -= fromReserve;
        totalAccountedBytes += fileBytes - fromReserve;
      } else {
        totalAccountedBytes += fileBytes;
      }
      if (fileBytes > maxFileBytes) {
        failBatch(
          new RemoteFetchError(
            "remote-size-limit",
            `Remote file ${href} (${formatMiB(fileBytes)}) exceeds the ${formatMiB(maxFileBytes)} per-file limit.`,
            { url: href },
          ),
        );
        return;
      }
      if (totalAccountedBytes > maxTotalBytes) {
        failBatch(
          new RemoteFetchError(
            "remote-size-limit",
            `Remote download exceeds the ${formatMiB(maxTotalBytes)} total size limit.`,
            { url: href },
          ),
        );
        return;
      }
      if (remainingReserved > 0) {
        totalAccountedBytes -= remainingReserved;
        remainingReserved = 0;
      }
      bytes = new Uint8Array(buf);
    }

    if (firstError || batchController?.signal.aborted) return;
    const name = filenameFromResponse(parsedUrl, response, index);
    const contentType = response.headers?.get?.("content-type") || "application/octet-stream";
    files[index] = new File([bytes], name, { type: contentType.split(";")[0].trim() });
    completedCount += 1;
    if (onProgress) {
      onProgress({ index: completedCount, total: validated.length, url: href });
    }
  }

  const workerCount = Math.min(concurrency, validated.length);
  const workers = Array.from({ length: workerCount }, async () => {
    while (!firstError && !batchController?.signal.aborted) {
      const index = nextIndex;
      if (index >= validated.length) break;
      nextIndex += 1;
      await fetchOne(index);
    }
  });

  try {
    await Promise.all(workers);
  } finally {
    externalSignal?.removeEventListener?.("abort", onExternalAbort);
  }

  if (firstError) {
    throw firstError;
  }

  return { files, urls: validated.map((u) => u.href) };
}

/**
 * Parses viewer hash state: `#model=<encodedUrl1>,<encodedUrl2>&view=...&cut=...`
 * Supports both URL-encoded and plain comma-separated model URLs.
 *
 * @param {string} hash
 * @returns {{ models: string[], view: string|null, cut: string|null }}
 */
export function parseViewerHash(hash) {
  const result = { models: [], view: null, cut: null, proj: null };
  if (!hash || typeof hash !== "string") return result;
  const raw = hash.startsWith("#") ? hash.slice(1) : hash;
  if (!raw) return result;

  // Split parameters on '&' or '$' (Online3DViewer uses '$' or '&').
  const parts = raw.split(/[&$]/).filter(Boolean);
  for (const part of parts) {
    const eq = part.indexOf("=");
    if (eq < 0) continue;
    const key = part.slice(0, eq).trim();
    const val = part.slice(eq + 1);
    if (key === "model" && val) {
      const items = val.split(",").map((s) => s.trim()).filter(Boolean);
      for (const item of items) {
        let decoded = item;
        try {
          decoded = decodeURIComponent(item);
        } catch {
          // Keep raw string so validateRemoteModelUrl can classify it.
        }
        if (decoded) result.models.push(decoded);
      }
    } else if (key === "view" && val) {
      try {
        result.view = decodeURIComponent(val);
      } catch {
        result.view = val;
      }
    } else if (key === "cut" && val) {
      try {
        result.cut = decodeURIComponent(val);
      } catch {
        result.cut = val;
      }
    } else if (key === "proj" && val) {
      try {
        result.proj = decodeURIComponent(val);
      } catch {
        result.proj = val;
      }
    }
  }
  return result;
}

/**
 * Serializes viewer hash state as `#model=<encodedUrl1>,<encodedUrl2>&view=...&cut=...`.
 *
 * @param {{ models?: string[], view?: string|null, cut?: string|null }} params
 * @returns {string}
 */
export function buildViewerHash({ models = [], view = null, cut = null, proj = null } = {}) {
  const parts = [];
  if (Array.isArray(models) && models.length > 0) {
    parts.push(`model=${models.map((u) => encodeURIComponent(u)).join(",")}`);
  }
  if (view) {
    parts.push(`view=${encodeURIComponent(view)}`);
  }
  if (proj) {
    parts.push(`proj=${encodeURIComponent(proj)}`);
  }
  if (cut) {
    parts.push(`cut=${encodeURIComponent(cut)}`);
  }
  return parts.length > 0 ? `#${parts.join("&")}` : "";
}

/**
 * Formats a camera pose object from cadviews.js into the 9-number view string.
 *
 * @param {{ az: number, pol: number, radius: number, target: number[], up: number[] }|null} pose
 * @returns {string|null}
 */
export function formatViewPose(pose) {
  if (!pose) return null;
  const nums = [pose.az, pose.pol, pose.radius, ...(pose.target || []), ...(pose.up || [])];
  if (nums.length !== 9 || !nums.every(Number.isFinite)) return null;
  return nums.map((v) => Number(Number(v).toPrecision(6))).join(",");
}

/**
 * Formats a section cut setting into `<axis>:<pos>` or multi-axis
 * `[-]<axis>:<pos>,...` (e.g. `x:500`, `-x:580,z:420`).
 * Supports the multi-axis `sectionState` shape from `section.js`,
 * legacy single-axis `{ active, axis, slider }`, or an encoded cut string.
 *
 * @param {{
 *   open?: boolean,
 *   axes?: Record<string, { enabled: boolean, flipped?: boolean, slider: number|string }>,
 *   active?: boolean,
 *   axis?: string,
 *   slider?: number|string,
 *   flipped?: boolean,
 * }|string|null} cut
 * @returns {string|null}
 */
export function formatSectionCut(cut) {
  if (!cut) return null;
  if (typeof cut === "string") {
    const trimmed = cut.trim();
    if (!trimmed) return null;
    const decoded = decodeSectionCut(trimmed);
    if (!decoded) return null;
    const state = createSectionState();
    applyDecodedCut(state, decoded);
    return encodeSectionCut(state) || null;
  }
  if (cut.axes && typeof cut.axes === "object") {
    return encodeSectionCut(cut) || null;
  }
  if (!cut.active) return null;
  const axis = String(cut.axis || "").toLowerCase();
  if (!/^[xyz]$/.test(axis)) return null;
  const pos = Math.max(0, Math.min(1000, Math.round(Number(cut.slider))));
  if (!Number.isFinite(pos)) return null;
  return `${cut.flipped ? "-" : ""}${axis}:${pos}`;
}

/**
 * Resolves a relative flatAssembly path against the current page URL and
 * returns a path relative to the target page URL (same-origin) when possible.
 *
 * @param {string} flatAssembly
 * @param {string} currentPageUrl
 * @param {string} targetPageUrl
 * @returns {string}
 */
function normalizeFlatAssemblyForTarget(flatAssembly, currentPageUrl, targetPageUrl) {
  try {
    const abs = new URL(flatAssembly, currentPageUrl);
    const targetDir = new URL("./", targetPageUrl);
    if (abs.origin === targetDir.origin && abs.pathname.startsWith(targetDir.pathname)) {
      return abs.pathname.slice(targetDir.pathname.length) + abs.search;
    }
    if (abs.origin === targetDir.origin) {
      return abs.pathname + abs.search;
    }
  } catch {
    // Fall back to original string.
  }
  return flatAssembly;
}

/**
 * Builds a direct share link for the full viewer.
 *
 * @param {{
 *   pageUrl: string,
 *   shareSource: { models?: string[], sample?: string, flatAssembly?: string },
 *   pose?: { az: number, pol: number, radius: number, target: number[], up: number[] }|null,
 *   cut?: { active: boolean, axis: string, slider: number|string }|null,
 *   includeCamera?: boolean,
 *   includeCut?: boolean,
 * }} opts
 * @returns {string}
 */
export function buildDirectLink({
  pageUrl,
  shareSource,
  pose = null,
  cut = null,
  projection = null,
  includeCamera = true,
  includeCut = false,
}) {
  const url = new URL(String(pageUrl).split("?")[0].split("#")[0]);
  const viewStr = includeCamera ? formatViewPose(pose) : null;
  const projStr = includeCamera && projection === "orthographic" ? "ortho" : null;
  const cutStr = includeCut ? formatSectionCut(cut) : null;

  if (shareSource?.models && shareSource.models.length > 0) {
    url.hash = buildViewerHash({
      models: shareSource.models,
      view: viewStr,
      proj: projStr,
      cut: cutStr,
    });
    return url.toString();
  }

  if (shareSource?.sample) {
    url.searchParams.set("sample", shareSource.sample);
  }
  if (shareSource?.flatAssembly) {
    url.searchParams.set("flatAssembly", shareSource.flatAssembly);
  }
  if (viewStr) url.searchParams.set("view", viewStr);
  if (projStr) url.searchParams.set("proj", projStr);
  if (cutStr) url.searchParams.set("cut", cutStr);
  return url.toString();
}

/**
 * Builds the frameless embed viewer URL (`site/viewer/embed.html`) for the
 * current model and optional camera/section settings.
 *
 * @param {{
 *   pageUrl: string,
 *   embedBaseUrl?: string,
 *   shareSource: { models?: string[], sample?: string, flatAssembly?: string },
 *   pose?: { az: number, pol: number, radius: number, target: number[], up: number[] }|null,
 *   cut?: { active: boolean, axis: string, slider: number|string }|null,
 *   includeCamera?: boolean,
 *   includeCut?: boolean,
 * }} opts
 * @returns {string}
 */
export function buildEmbedUrl({
  pageUrl,
  embedBaseUrl,
  shareSource,
  pose = null,
  cut = null,
  projection = null,
  includeCamera = true,
  includeCut = false,
}) {
  let target;
  if (embedBaseUrl) {
    target = new URL(embedBaseUrl);
  } else {
    // Resolve embed.html in the viewer/ directory whether called from
    // /viewer/viewer.html or /es/viewer.html.
    const page = new URL(String(pageUrl));
    if (/\/es\/[^/]*$/.test(page.pathname)) {
      target = new URL("../viewer/embed.html", page);
    } else {
      target = new URL("embed.html", page);
    }
  }
  target.search = "";
  target.hash = "";

  const viewStr = includeCamera ? formatViewPose(pose) : null;
  const projStr = includeCamera && projection === "orthographic" ? "ortho" : null;
  const cutStr = includeCut ? formatSectionCut(cut) : null;

  if (shareSource?.models && shareSource.models.length > 0) {
    target.hash = buildViewerHash({
      models: shareSource.models,
      view: viewStr,
      proj: projStr,
      cut: cutStr,
    });
    return target.toString();
  }

  if (shareSource?.sample) {
    target.searchParams.set("sample", shareSource.sample);
  }
  if (shareSource?.flatAssembly) {
    target.searchParams.set(
      "flatAssembly",
      normalizeFlatAssemblyForTarget(shareSource.flatAssembly, pageUrl, target.toString()),
    );
  }
  if (viewStr) target.searchParams.set("view", viewStr);
  if (projStr) target.searchParams.set("proj", projStr);
  if (cutStr) target.searchParams.set("cut", cutStr);
  return target.toString();
}

/**
 * Escapes a string for safe inclusion inside a double-quoted HTML attribute.
 *
 * @param {string} value
 * @returns {string}
 */
export function escapeHtmlAttr(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

/**
 * Generates a sanitized HTML <iframe> embed snippet for the given embed URL.
 * Strictly validates that the URL uses http: or https: and encodes all
 * attribute values so no untrusted markup can be injected.
 *
 * @param {string} embedUrl
 * @param {{ width?: string, height?: string, title?: string }} [opts]
 * @returns {string}
 */
export function buildEmbedSnippet(
  embedUrl,
  { width = "100%", height = "480", title = "CARDIS 3D model viewer" } = {},
) {
  let parsed;
  try {
    parsed = new URL(String(embedUrl));
  } catch {
    throw new RemoteFetchError("invalid-url-scheme", "Cannot build embed snippet for an invalid URL.");
  }
  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
    throw new RemoteFetchError("invalid-url-scheme", "Embed URL must use https: or http:.");
  }
  const safeSrc = escapeHtmlAttr(parsed.toString());
  const safeTitle = escapeHtmlAttr(String(title ?? "").trim() || "CARDIS 3D model viewer");
  const safeWidth = escapeHtmlAttr(String(width).replace(/[^0-9%pxa-zA-Z]/g, "") || "100%");
  const safeHeight = escapeHtmlAttr(String(height).replace(/[^0-9%pxa-zA-Z]/g, "") || "480");
  return `<iframe\n  src="${safeSrc}"\n  title="${safeTitle}"\n  width="${safeWidth}" height="${safeHeight}" frameborder="0"></iframe>`;
}
