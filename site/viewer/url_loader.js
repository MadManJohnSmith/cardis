/* Remote URL normalization, CORS-aware fetching, hash/query parsing, and
   share/embed link builders for the CARDIS 3D viewer.
   Zero-bundler ES module — runs identically in browser and Node tests. */

export const DEFAULT_MAX_REMOTE_BYTES = 100 * 1024 * 1024; // 100 MiB

function makeUrlError(error_class, detail) {
  const err = new Error(detail);
  err.error_class = error_class;
  err.detail = detail;
  return err;
}

/**
 * Validate and normalize a user-supplied remote model URL.
 * - Allows https: URLs and http://localhost or http://127.0.0.1 for local testing.
 * - Rejects all other schemes with error_class "invalid-url".
 * - Rewrites GitHub blob/raw URLs to raw.githubusercontent.com.
 * - Rewrites Dropbox share links (dl=0 or missing dl) to dl=1.
 */
export function normalizeRemoteUrl(rawUrl) {
  const trimmed = String(rawUrl || "").trim();
  if (!trimmed) {
    throw makeUrlError("invalid-url", "URL cannot be empty.");
  }
  let parsed;
  try {
    parsed = new URL(trimmed);
  } catch {
    throw makeUrlError("invalid-url", `Invalid URL: ${trimmed}`);
  }

  const protocol = parsed.protocol.toLowerCase();
  const host = parsed.hostname.toLowerCase();
  const isLocalHttp = protocol === "http:" && (host === "localhost" || host === "127.0.0.1");
  if (protocol !== "https:" && !isLocalHttp) {
    throw makeUrlError(
      "invalid-url",
      `Unsupported URL scheme "${parsed.protocol}" for ${trimmed}. Only HTTPS URLs (or http://localhost / http://127.0.0.1) are allowed.`,
    );
  }

  // GitHub blob / raw URLs -> raw.githubusercontent.com
  if (host === "github.com" || host === "www.github.com") {
    const match = /^\/([^/]+)\/([^/]+)\/(?:blob|raw)\/(.+)$/.exec(parsed.pathname);
    if (match) {
      const [, owner, repo, rest] = match;
      const raw = new URL(`https://raw.githubusercontent.com/${owner}/${repo}/${rest}`);
      raw.search = parsed.search;
      return raw.toString();
    }
  }

  // Dropbox share links -> dl=1
  if (host === "dropbox.com" || host === "www.dropbox.com") {
    parsed.searchParams.set("dl", "1");
    return parsed.toString();
  }

  return parsed.toString();
}

/**
 * Parse a multi-line textarea value into a list of normalized URLs.
 */
export function parseUrlInputList(text) {
  const lines = String(text || "")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
  if (lines.length === 0) {
    throw makeUrlError("invalid-url", "Enter at least one HTTPS URL.");
  }
  return lines.map((line) => normalizeRemoteUrl(line));
}

/**
 * Infer a filename for a fetched remote response so handleUploadedInputs /
 * ingestFiles can route .CATPart, .CATProduct, and .zip identically to local files.
 */
export function inferFilenameFromUrl(urlStr, contentDisposition = "") {
  const cd = String(contentDisposition || "");
  const utf8Match = /filename\*\s*=\s*(?:UTF-8''|utf-8'')([^;\r\n]+)/i.exec(cd);
  if (utf8Match) {
    try {
      const decoded = decodeURIComponent(utf8Match[1].trim().replace(/^["']|["']$/g, ""));
      if (decoded) return decoded.split(/[\\/]/).pop();
    } catch {
      // fall through
    }
  }
  const plainMatch = /filename\s*=\s*"?([^";\r\n]+)"?/i.exec(cd);
  if (plainMatch) {
    const name = plainMatch[1].trim().split(/[\\/]/).pop();
    if (name) return name;
  }

  try {
    const parsed = new URL(urlStr);
    const segments = parsed.pathname.split("/").filter(Boolean);
    if (segments.length > 0) {
      const last = decodeURIComponent(segments[segments.length - 1]);
      if (last) return last;
    }
  } catch {
    // fall through
  }
  return "remote-model.CATPart";
}

/**
 * Read a Response body as Uint8Array while enforcing an optional streaming size guardrail.
 */
async function readResponseWithGuard(response, state) {
  if (!response.body || typeof response.body.getReader !== "function") {
    const buf = new Uint8Array(await response.arrayBuffer());
    state.totalBytes += buf.byteLength;
    if (state.totalBytes > state.maxBytes && !state.warned) {
      state.warned = true;
      if (state.onSizeWarning) {
        const proceed = await state.onSizeWarning(state.totalBytes);
        if (!proceed) throw makeUrlError("remote-download-cancelled", "Remote download cancelled by user.");
      }
    }
    return buf;
  }

  const reader = response.body.getReader();
  const chunks = [];
  let length = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    if (value && value.byteLength > 0) {
      chunks.push(value);
      length += value.byteLength;
      state.totalBytes += value.byteLength;
      if (state.totalBytes > state.maxBytes && !state.warned) {
        state.warned = true;
        if (state.onSizeWarning) {
          const proceed = await state.onSizeWarning(state.totalBytes);
          if (!proceed) {
            try { await reader.cancel(); } catch { /* ignore */ }
            throw makeUrlError("remote-download-cancelled", "Remote download cancelled by user.");
          }
        }
      }
    }
  }
  const out = new Uint8Array(length);
  let offset = 0;
  for (const chunk of chunks) {
    out.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return out;
}

/**
 * Fetch one or more remote URLs in the browser, classifying CORS/network and
 * HTTP errors and enforcing the configurable total-size warning guardrail.
 */
export async function fetchRemoteFiles(rawUrls, options = {}) {
  const {
    fetchFn = globalThis.fetch,
    maxBytesBeforeWarn = DEFAULT_MAX_REMOTE_BYTES,
    onSizeWarning = null,
    onProgress = null,
  } = options;

  if (!Array.isArray(rawUrls) || rawUrls.length === 0) {
    throw makeUrlError("invalid-url", "Enter at least one HTTPS URL.");
  }

  const normalizedUrls = rawUrls.map((u) => normalizeRemoteUrl(u));
  const files = [];
  const state = {
    totalBytes: 0,
    announcedBytes: 0,
    maxBytes: maxBytesBeforeWarn,
    warned: false,
    onSizeWarning,
  };

  for (let i = 0; i < normalizedUrls.length; i++) {
    const url = normalizedUrls[i];
    if (onProgress) onProgress({ index: i, total: normalizedUrls.length, url });

    let response;
    try {
      response = await fetchFn(url, { mode: "cors" });
    } catch (err) {
      throw makeUrlError(
        "cors-blocked",
        `Could not fetch ${url}: cross-origin request blocked by CORS or network error (${err && err.message ? err.message : String(err)}).`,
      );
    }

    if (!response || !response.ok) {
      const status = response ? response.status : 0;
      const statusText = response && response.statusText ? ` ${response.statusText}` : "";
      throw makeUrlError(
        "remote-http-error",
        `Remote server returned HTTP ${status}${statusText} for ${url}.`,
      );
    }

    const contentLengthHeader = response.headers && typeof response.headers.get === "function"
      ? response.headers.get("content-length")
      : null;
    const declaredBytes = contentLengthHeader ? Number(contentLengthHeader) : 0;
    if (Number.isFinite(declaredBytes) && declaredBytes > 0) {
      state.announcedBytes += declaredBytes;
      const estimatedTotal = Math.max(state.totalBytes + declaredBytes, state.announcedBytes);
      if (estimatedTotal > state.maxBytes && !state.warned) {
        state.warned = true;
        if (state.onSizeWarning) {
          const proceed = await state.onSizeWarning(estimatedTotal);
          if (!proceed) {
            throw makeUrlError("remote-download-cancelled", "Remote download cancelled by user.");
          }
        }
      }
    }

    const bytes = await readResponseWithGuard(response, state);
    const cd = response.headers && typeof response.headers.get === "function"
      ? response.headers.get("content-disposition") || ""
      : "";
    const filename = inferFilenameFromUrl(url, cd);
    files.push(new File([bytes], filename));
  }

  return { files, urls: normalizedUrls, totalBytes: state.totalBytes };
}

/**
 * Parse raw hash parameters without decoding commas before splitting `#model=`.
 */
function parseRawHash(hashStr) {
  const clean = String(hashStr || "").replace(/^#/, "");
  const out = { modelUrls: [], view: null, cut: null };
  if (!clean) return out;

  for (const part of clean.split("&")) {
    if (!part) continue;
    const eq = part.indexOf("=");
    const rawKey = eq === -1 ? part : part.slice(0, eq);
    const rawVal = eq === -1 ? "" : part.slice(eq + 1);
    let key;
    try {
      key = decodeURIComponent(rawKey);
    } catch {
      key = rawKey;
    }
    if (key === "model" && rawVal) {
      for (const seg of rawVal.split(",")) {
        if (!seg) continue;
        try {
          const decoded = decodeURIComponent(seg).trim();
          if (decoded) out.modelUrls.push(decoded);
        } catch {
          if (seg.trim()) out.modelUrls.push(seg.trim());
        }
      }
    } else if (key === "view" && rawVal) {
      try { out.view = decodeURIComponent(rawVal); } catch { out.view = rawVal; }
    } else if (key === "cut" && rawVal) {
      try { out.cut = decodeURIComponent(rawVal); } catch { out.cut = rawVal; }
    }
  }
  return out;
}

/**
 * Parse viewer boot parameters from both `location.search` and `location.hash`.
 */
export function parseViewerLocation(locationLike) {
  const search = (locationLike && locationLike.search) || "";
  const hash = (locationLike && locationLike.hash) || "";
  const query = new URLSearchParams(search);
  const hashParams = parseRawHash(hash);

  let modelUrls = hashParams.modelUrls;
  if (modelUrls.length === 0) {
    const queryUrls = query.getAll("url").map((u) => u.trim()).filter(Boolean);
    if (queryUrls.length > 0) modelUrls = queryUrls;
  }

  const embedRaw = (query.get("embed") || "").toLowerCase();
  const embed = embedRaw === "1" || embedRaw === "true";

  const toolbarRaw = (query.get("toolbar") || "").toLowerCase();
  const hideToolbar = toolbarRaw === "none" || toolbarRaw === "0" || toolbarRaw === "false" || toolbarRaw === "hidden";

  return {
    modelUrls,
    view: hashParams.view || query.get("view") || null,
    cut: hashParams.cut || query.get("cut") || null,
    embed,
    hideToolbar,
  };
}

/**
 * Build a shareable or embeddable URL for the current shareSource, camera pose, and section cut.
 */
export function buildShareUrl(baseHref, shareSource, options = {}) {
  const {
    view = null,
    cut = null,
    embed = false,
    toolbar = "compact",
  } = options;

  const base = String(baseHref || "").split("?")[0].split("#")[0];
  const url = new URL(base);

  if (embed) {
    url.searchParams.set("embed", "1");
    if (toolbar === "none") {
      url.searchParams.set("toolbar", "none");
    } else if (toolbar === "compact") {
      url.searchParams.set("toolbar", "compact");
    }
  }

  if (shareSource && Array.isArray(shareSource.urls) && shareSource.urls.length > 0) {
    const hashParts = [
      `model=${shareSource.urls.map((u) => encodeURIComponent(u)).join(",")}`,
    ];
    if (view) hashParts.push(`view=${encodeURIComponent(view)}`);
    if (cut) hashParts.push(`cut=${encodeURIComponent(cut)}`);
    url.hash = hashParts.join("&");
    return url.toString();
  }

  if (shareSource && shareSource.sample) {
    url.searchParams.set("sample", shareSource.sample);
  }
  if (shareSource && shareSource.flatAssembly) {
    url.searchParams.set("flatAssembly", shareSource.flatAssembly);
  }
  if (view) url.searchParams.set("view", view);
  if (cut) url.searchParams.set("cut", cut);
  return url.toString();
}

/**
 * Build a copyable HTML <iframe> embed snippet.
 */
export function buildEmbedSnippet(embedUrl, { width = 640, height = 420 } = {}) {
  const w = Math.max(200, Math.min(4096, Math.round(Number(width) || 640)));
  const h = Math.max(160, Math.min(4096, Math.round(Number(height) || 420)));
  const safeSrc = String(embedUrl || "").replaceAll('"', "%22");
  return `<iframe src="${safeSrc}" width="${w}" height="${h}" style="border:0;border-radius:12px;" allowfullscreen></iframe>`;
}
