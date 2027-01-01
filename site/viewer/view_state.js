/* Pure view-state serialization, validation, model fingerprinting, and
   localStorage bookmark persistence for the CARDIS 3D viewer.
   Zero DOM or Three.js dependencies so both viewer.js and Node unit tests
   can import and verify the exact same contracts. */

export const VIEW_STATE_VERSION = 1;
export const VIEWS_STORAGE_KEY = "cardis-viewer-views";
export const MAX_BOOKMARKS_PER_MODEL = 50;
export const MAX_MODELS_STORED = 50;
export const MAX_BOOKMARK_NAME_LENGTH = 80;
export const MAX_EXPLODED_SCALE = 3.0;

const SECTION_AXES = ["x", "y", "z"];
const SLIDER_MIN = 0;
const SLIDER_MAX = 1000;
const SLIDER_MID = 500;

function isPlainObject(v) {
  return Boolean(v) && typeof v === "object" && !Array.isArray(v);
}

function isFiniteNumber(v) {
  return typeof v === "number" && Number.isFinite(v);
}

function clamp(v, lo, hi) {
  return Math.min(Math.max(v, lo), hi);
}

function roundNum(v, digits = 6) {
  if (!Number.isFinite(v)) return 0;
  const factor = 10 ** digits;
  const r = Math.round(v * factor) / factor;
  return Object.is(r, -0) ? 0 : r;
}

function normalizeNameToken(raw) {
  if (typeof raw !== "string") return "";
  const trimmed = raw.trim();
  if (!trimmed) return "";
  // Strip any local path prefixes (Unix or Windows) while keeping the basename.
  const base = trimmed.replace(/^.*[\\/]/, "");
  return base.trim().toLowerCase();
}

/**
 * Sanitizes a bookmark display name, returning a trimmed string capped at
 * MAX_BOOKMARK_NAME_LENGTH or empty string if blank.
 *
 * @param {unknown} raw
 * @returns {string}
 */
export function sanitizeBookmarkName(raw) {
  if (typeof raw !== "string") return "";
  return raw.replace(/\s+/g, " ").trim().slice(0, MAX_BOOKMARK_NAME_LENGTH);
}

/**
 * Generates a short deterministic-friendly unique ID for a bookmark.
 *
 * @param {string} [prefix="v"]
 * @returns {string}
 */
export function generateBookmarkId(prefix = "v") {
  const ts = Date.now().toString(36);
  const rand = Math.floor(Math.random() * 0x100000).toString(36).padStart(4, "0");
  return `${prefix}_${ts}_${rand}`;
}

/**
 * Builds a deterministic model fingerprint for scoping saved bookmarks in
 * localStorage. Local files are fingerprinted by mode, normalized basename,
 * and byte size (or root assembly name when size is unavailable).
 *
 * @param {{
 *   mode?: "part"|"assembly",
 *   fileName?: string|null,
 *   byteSize?: number|null,
 *   rootName?: string|null,
 *   sample?: string|null,
 *   flatAssembly?: string|null,
 *   urls?: string[]|null,
 * }} info
 * @returns {string}
 */
export function buildModelFingerprint(info = {}) {
  const mode = info.mode === "assembly" ? "assembly" : "part";
  if (typeof info.flatAssembly === "string" && info.flatAssembly.trim()) {
    return `flat:${info.flatAssembly.trim().toLowerCase()}`;
  }
  if (typeof info.sample === "string" && info.sample.trim()) {
    return `sample:${info.sample.trim().toLowerCase()}`;
  }
  if (Array.isArray(info.urls) && info.urls.length > 0) {
    const joined = info.urls
      .map((u) => String(u || "").trim().toLowerCase())
      .filter(Boolean)
      .sort()
      .join("|");
    if (joined) return `url:${mode}:${joined}`;
  }
  const baseName = normalizeNameToken(info.rootName || info.fileName || "model") || "model";
  const sizeNum = Number(info.byteSize);
  if (Number.isFinite(sizeNum) && sizeNum >= 0) {
    return `${mode}:${baseName}:${Math.floor(sizeNum)}`;
  }
  return `${mode}:${baseName}`;
}

function defaultSectionPayload() {
  return {
    open: false,
    showPlanes: true,
    axes: {
      x: { enabled: true, flipped: false, slider: SLIDER_MID, offset: null },
      y: { enabled: false, flipped: false, slider: SLIDER_MID, offset: null },
      z: { enabled: false, flipped: false, slider: SLIDER_MID, offset: null },
    },
  };
}

function validateVector3(arr, label, { requireNonZero = false } = {}) {
  if (!Array.isArray(arr) || arr.length !== 3) {
    return { ok: false, error: `Invalid ${label}: expected 3 numbers.` };
  }
  const nums = [Number(arr[0]), Number(arr[1]), Number(arr[2])];
  if (!nums.every(Number.isFinite)) {
    return { ok: false, error: `Invalid ${label}: contains non-finite numbers.` };
  }
  if (requireNonZero) {
    const mag = Math.hypot(nums[0], nums[1], nums[2]);
    if (!(mag > 1e-9)) {
      return { ok: false, error: `Invalid ${label}: vector magnitude must be positive.` };
    }
    return {
      ok: true,
      value: [roundNum(nums[0] / mag), roundNum(nums[1] / mag), roundNum(nums[2] / mag)],
    };
  }
  return {
    ok: true,
    value: [roundNum(nums[0]), roundNum(nums[1]), roundNum(nums[2])],
  };
}

function validateSection(raw) {
  if (raw === undefined || raw === null) {
    return { ok: true, value: defaultSectionPayload() };
  }
  if (!isPlainObject(raw)) {
    return { ok: false, error: "Invalid section field: expected an object." };
  }
  const open = typeof raw.open === "boolean" ? raw.open : false;
  const showPlanes = typeof raw.showPlanes === "boolean" ? raw.showPlanes : true;
  const rawAxes = raw.axes;
  if (rawAxes !== undefined && !isPlainObject(rawAxes)) {
    return { ok: false, error: "Invalid section.axes field: expected an object." };
  }
  const defaults = defaultSectionPayload().axes;
  const axes = {};
  for (const axis of SECTION_AXES) {
    const src = rawAxes && rawAxes[axis] !== undefined ? rawAxes[axis] : defaults[axis];
    if (!isPlainObject(src)) {
      return { ok: false, error: `Invalid section.axes.${axis}: expected an object.` };
    }
    const enabled = typeof src.enabled === "boolean" ? src.enabled : defaults[axis].enabled;
    const flipped = typeof src.flipped === "boolean" ? src.flipped : false;
    const sliderNum = src.slider === undefined ? SLIDER_MID : Number(src.slider);
    if (!Number.isFinite(sliderNum)) {
      return { ok: false, error: `Invalid section.axes.${axis}.slider: expected a finite number.` };
    }
    let offset = null;
    if (src.offset !== undefined && src.offset !== null) {
      if (!isFiniteNumber(src.offset)) {
        return { ok: false, error: `Invalid section.axes.${axis}.offset: expected a finite number or null.` };
      }
      offset = roundNum(src.offset);
    }
    axes[axis] = {
      enabled,
      flipped,
      slider: Math.round(clamp(sliderNum, SLIDER_MIN, SLIDER_MAX)),
      offset,
    };
  }
  return { ok: true, value: { open, showPlanes, axes } };
}

function validateAssembly(raw) {
  if (raw === undefined || raw === null) {
    return { ok: true, value: { explodedScale: 0, hiddenParts: [], ghostedTargetId: null } };
  }
  if (!isPlainObject(raw)) {
    return { ok: false, error: "Invalid assembly field: expected an object." };
  }
  let explodedScale = 0;
  if (raw.explodedScale !== undefined && raw.explodedScale !== null) {
    if (!isFiniteNumber(raw.explodedScale) || raw.explodedScale < 0) {
      return { ok: false, error: "Invalid assembly.explodedScale: expected a non-negative finite number." };
    }
    explodedScale = roundNum(clamp(raw.explodedScale, 0, MAX_EXPLODED_SCALE), 4);
  }
  let hiddenParts = [];
  if (raw.hiddenParts !== undefined && raw.hiddenParts !== null) {
    if (!Array.isArray(raw.hiddenParts)) {
      return { ok: false, error: "Invalid assembly.hiddenParts: expected an array of part identifiers." };
    }
    const seen = new Set();
    for (const item of raw.hiddenParts) {
      if (typeof item !== "string") {
        return { ok: false, error: "Invalid assembly.hiddenParts: every entry must be a string." };
      }
      const trimmed = item.trim();
      if (trimmed && !seen.has(trimmed)) {
        seen.add(trimmed);
        hiddenParts.push(trimmed);
      }
    }
  }
  let ghostedTargetId = null;
  if (raw.ghostedTargetId !== undefined && raw.ghostedTargetId !== null) {
    if (typeof raw.ghostedTargetId !== "string") {
      return { ok: false, error: "Invalid assembly.ghostedTargetId: expected a string or null." };
    }
    const trimmed = raw.ghostedTargetId.trim();
    ghostedTargetId = trimmed || null;
  }
  return { ok: true, value: { explodedScale, hiddenParts, ghostedTargetId } };
}

/**
 * Strictly validates a versioned view-state object before applying it to the
 * 3D scene or saving it to storage.
 *
 * @param {unknown} raw
 * @returns {{ ok: true, value: object } | { ok: false, error: string }}
 */
export function validateViewState(raw) {
  if (!isPlainObject(raw)) {
    return { ok: false, error: "View state must be a JSON object." };
  }
  if (raw.version !== VIEW_STATE_VERSION) {
    return {
      ok: false,
      error: `Unsupported view-state version (${String(raw.version)}). Expected version ${VIEW_STATE_VERSION}.`,
    };
  }
  if (!isPlainObject(raw.camera)) {
    return { ok: false, error: "Missing or invalid camera object." };
  }
  const { az, pol, radius, target, up } = raw.camera;
  if (!isFiniteNumber(az) || !isFiniteNumber(pol)) {
    return { ok: false, error: "Camera az and pol must be finite numbers." };
  }
  if (!isFiniteNumber(radius) || !(radius > 0)) {
    return { ok: false, error: "Camera radius must be a positive finite number." };
  }
  const targetRes = validateVector3(target, "camera.target");
  if (!targetRes.ok) return targetRes;
  const upRes = validateVector3(up === undefined ? [0, 1, 0] : up, "camera.up", { requireNonZero: true });
  if (!upRes.ok) return upRes;

  let projection = "perspective";
  if (raw.projection !== undefined && raw.projection !== null) {
    if (raw.projection !== "perspective" && raw.projection !== "orthographic") {
      return { ok: false, error: 'Invalid projection: expected "perspective" or "orthographic".' };
    }
    projection = raw.projection;
  }

  const sectionRes = validateSection(raw.section);
  if (!sectionRes.ok) return sectionRes;

  const assemblyRes = validateAssembly(raw.assembly);
  if (!assemblyRes.ok) return assemblyRes;

  const name = sanitizeBookmarkName(raw.name) || "Saved view";
  const id = typeof raw.id === "string" && raw.id.trim() ? raw.id.trim().slice(0, 64) : generateBookmarkId();
  const createdAt = typeof raw.createdAt === "string" && raw.createdAt.trim() ? raw.createdAt.trim() : null;
  const updatedAt = typeof raw.updatedAt === "string" && raw.updatedAt.trim() ? raw.updatedAt.trim() : null;

  const normalized = {
    version: VIEW_STATE_VERSION,
    id,
    name,
    camera: {
      az: roundNum(az),
      pol: roundNum(pol),
      radius: roundNum(clamp(radius, 0.01, 1e7)),
      target: targetRes.value,
      up: upRes.value,
    },
    projection,
    section: sectionRes.value,
    assembly: assemblyRes.value,
  };
  if (createdAt) normalized.createdAt = createdAt;
  if (updatedAt) normalized.updatedAt = updatedAt;

  return { ok: true, value: normalized };
}

/**
 * Builds a validated version 1 view-state bookmark from live viewer state.
 *
 * @param {{
 *   id?: string,
 *   name: string,
 *   pose: { az: number, pol: number, radius: number, target: number[], up?: number[] },
 *   projection?: "perspective"|"orthographic",
 *   section?: object,
 *   assembly?: { explodedScale?: number, hiddenParts?: string[], ghostedTargetId?: string|null },
 *   now?: string,
 * }} params
 * @returns {{ ok: true, value: object } | { ok: false, error: string }}
 */
export function createViewState({
  id,
  name,
  pose,
  projection = "perspective",
  section = null,
  assembly = null,
  now = new Date().toISOString(),
}) {
  const cleanName = sanitizeBookmarkName(name) || "Saved view";
  return validateViewState({
    version: VIEW_STATE_VERSION,
    id: id || generateBookmarkId(),
    name: cleanName,
    createdAt: now,
    updatedAt: now,
    camera: pose,
    projection,
    section: section || defaultSectionPayload(),
    assembly: assembly || { explodedScale: 0, hiddenParts: [], ghostedTargetId: null },
  });
}

/**
 * Serializes a single view-state object to pretty JSON.
 *
 * @param {object} view
 * @param {{ name?: string, fingerprint?: string }|null} [modelMeta]
 * @returns {string}
 */
export function serializeSingleView(view, modelMeta = null) {
  const validated = validateViewState(view);
  if (!validated.ok) {
    throw new Error(validated.error);
  }
  const payload = {
    version: VIEW_STATE_VERSION,
    kind: "cardis-view",
    ...(modelMeta && (modelMeta.name || modelMeta.fingerprint)
      ? {
          model: {
            ...(modelMeta.name ? { name: String(modelMeta.name) } : {}),
            ...(modelMeta.fingerprint ? { fingerprint: String(modelMeta.fingerprint) } : {}),
          },
        }
      : {}),
    ...validated.value,
  };
  return JSON.stringify(payload, null, 2);
}

/**
 * Serializes a full bookmark set for a model to pretty JSON.
 *
 * @param {object[]} views
 * @param {{ name?: string, fingerprint?: string }|null} [modelMeta]
 * @returns {string}
 */
export function serializeBookmarkSet(views, modelMeta = null) {
  if (!Array.isArray(views)) {
    throw new Error("Bookmark list must be an array.");
  }
  const cleanViews = [];
  for (const v of views) {
    const res = validateViewState(v);
    if (res.ok) cleanViews.push(res.value);
  }
  const payload = {
    version: VIEW_STATE_VERSION,
    kind: "cardis-view-set",
    ...(modelMeta && (modelMeta.name || modelMeta.fingerprint)
      ? {
          model: {
            ...(modelMeta.name ? { name: String(modelMeta.name) } : {}),
            ...(modelMeta.fingerprint ? { fingerprint: String(modelMeta.fingerprint) } : {}),
          },
        }
      : {}),
    views: cleanViews,
  };
  return JSON.stringify(payload, null, 2);
}

/**
 * Parses and validates JSON text representing either a single CARDIS view
 * or a CARDIS bookmark set. Never throws; returns a structured result.
 *
 * @param {unknown} text
 * @returns {{ ok: true, kind: "single"|"set", views: object[], model: object|null } | { ok: false, error: string }}
 */
export function parseViewStateJson(text) {
  if (typeof text !== "string" || !text.trim()) {
    return { ok: false, error: "JSON input is empty." };
  }
  let parsed;
  try {
    parsed = JSON.parse(text);
  } catch {
    return { ok: false, error: "Invalid JSON syntax." };
  }
  if (!isPlainObject(parsed)) {
    return { ok: false, error: "View-state JSON must be an object." };
  }
  if (parsed.version !== VIEW_STATE_VERSION) {
    return {
      ok: false,
      error: `Unsupported view-state version (${String(parsed.version)}). Expected version ${VIEW_STATE_VERSION}.`,
    };
  }
  const model = isPlainObject(parsed.model) ? parsed.model : null;

  if (parsed.kind === "cardis-view-set" || Array.isArray(parsed.views)) {
    if (!Array.isArray(parsed.views) || parsed.views.length === 0) {
      return { ok: false, error: "Bookmark set contains no views." };
    }
    const views = [];
    for (let i = 0; i < parsed.views.length; i += 1) {
      const res = validateViewState(parsed.views[i]);
      if (!res.ok) {
        return { ok: false, error: `Invalid view at index ${i}: ${res.error}` };
      }
      views.push(res.value);
    }
    return { ok: true, kind: "set", views, model };
  }

  const single = validateViewState(parsed);
  if (!single.ok) return single;
  return { ok: true, kind: "single", views: [single.value], model };
}

/**
 * Formats a concise human-readable summary subtitle for a bookmark row
 * (e.g. "Perspective", "Ortho · X cut", "Exploded 1.4x · 3 hidden").
 *
 * @param {object} view
 * @returns {string}
 */
export function formatBookmarkMeta(view) {
  if (!isPlainObject(view)) return "Perspective";
  const parts = [];
  const isOrtho = view.projection === "orthographic";

  const activeAxes = [];
  if (view.section && view.section.open && view.section.axes) {
    for (const axis of SECTION_AXES) {
      if (view.section.axes[axis] && view.section.axes[axis].enabled) {
        activeAxes.push(axis.toUpperCase());
      }
    }
  }

  const exploded =
    view.assembly && isFiniteNumber(view.assembly.explodedScale) && view.assembly.explodedScale > 0.005
      ? view.assembly.explodedScale
      : 0;
  const hiddenCount =
    view.assembly && Array.isArray(view.assembly.hiddenParts) ? view.assembly.hiddenParts.length : 0;
  const hasGhost = Boolean(view.assembly && view.assembly.ghostedTargetId);

  if (isOrtho) {
    parts.push("Ortho");
  }
  if (activeAxes.length > 0) {
    parts.push(`${activeAxes.join(", ")} cut`);
  }
  if (exploded > 0) {
    const label = exploded.toFixed(2).replace(/0$/, "").replace(/\.0$/, "");
    parts.push(`Exploded ${label}x`);
  }
  if (hiddenCount > 0) {
    parts.push(`${hiddenCount} hidden`);
  }
  if (hasGhost) {
    parts.push("Ghosted");
  }
  if (parts.length === 0) {
    return "Perspective";
  }
  return parts.join(" · ");
}

/* ---- localStorage persistence (scoped by model fingerprint) -------- */

function readStoreEnvelope(storage) {
  if (!storage || typeof storage.getItem !== "function") {
    return { version: VIEW_STATE_VERSION, models: {} };
  }
  try {
    const raw = storage.getItem(VIEWS_STORAGE_KEY);
    if (!raw) return { version: VIEW_STATE_VERSION, models: {} };
    const parsed = JSON.parse(raw);
    if (!isPlainObject(parsed) || !isPlainObject(parsed.models)) {
      return { version: VIEW_STATE_VERSION, models: {} };
    }
    return { version: VIEW_STATE_VERSION, models: { ...parsed.models } };
  } catch {
    return { version: VIEW_STATE_VERSION, models: {} };
  }
}

function isQuotaError(err) {
  if (!err) return false;
  if (err.name === "QuotaExceededError" || err.name === "NS_ERROR_DOM_QUOTA_REACHED") return true;
  if (err.code === 22 || err.code === 1014) return true;
  return /quota/i.test(String(err.message || err));
}

/**
 * Loads validated saved bookmarks for a specific model fingerprint.
 *
 * @param {{ getItem?: (k: string) => string|null }|null|undefined} storage
 * @param {string} fingerprint
 * @returns {object[]}
 */
export function loadModelBookmarks(storage, fingerprint) {
  if (!fingerprint || typeof fingerprint !== "string") return [];
  const env = readStoreEnvelope(storage);
  const entry = env.models[fingerprint];
  const list = isPlainObject(entry) && Array.isArray(entry.views) ? entry.views : Array.isArray(entry) ? entry : [];
  const valid = [];
  for (const item of list) {
    const res = validateViewState(item);
    if (res.ok) valid.push(res.value);
    if (valid.length >= MAX_BOOKMARKS_PER_MODEL) break;
  }
  return valid;
}

/**
 * Persists a model's bookmark list under VIEWS_STORAGE_KEY, enforcing the
 * per-model cap and catching storage / quota errors cleanly.
 *
 * @param {{ getItem?: (k: string) => string|null, setItem?: (k: string, v: string) => void }|null|undefined} storage
 * @param {string} fingerprint
 * @param {object[]} bookmarks
 * @param {{ maxBookmarks?: number, now?: string }} [opts]
 * @returns {{ ok: true, bookmarks: object[] } | { ok: false, quotaExceeded: boolean, error: string, bookmarks: object[] }}
 */
export function saveModelBookmarks(storage, fingerprint, bookmarks, opts = {}) {
  const maxBookmarks =
    Number.isFinite(opts.maxBookmarks) && opts.maxBookmarks >= 1
      ? Math.floor(opts.maxBookmarks)
      : MAX_BOOKMARKS_PER_MODEL;
  const now = opts.now || new Date().toISOString();

  if (!fingerprint || typeof fingerprint !== "string") {
    return { ok: false, quotaExceeded: false, error: "No active model fingerprint.", bookmarks: [] };
  }
  const clean = [];
  for (const item of Array.isArray(bookmarks) ? bookmarks : []) {
    const res = validateViewState(item);
    if (res.ok) clean.push(res.value);
  }
  if (clean.length > maxBookmarks) {
    return {
      ok: false,
      quotaExceeded: false,
      error: `Bookmark limit reached (${maxBookmarks} views per model). Delete a view before saving another.`,
      bookmarks: clean.slice(0, maxBookmarks),
    };
  }
  if (!storage || typeof storage.setItem !== "function") {
    return {
      ok: false,
      quotaExceeded: false,
      error: "Browser storage is unavailable. Use Export JSON to save your views.",
      bookmarks: clean,
    };
  }

  const env = readStoreEnvelope(storage);
  if (clean.length === 0) {
    delete env.models[fingerprint];
  } else {
    env.models[fingerprint] = {
      updatedAt: now,
      views: clean,
    };
  }

  // Evict oldest models if total stored models exceed MAX_MODELS_STORED.
  const keys = Object.keys(env.models);
  if (keys.length > MAX_MODELS_STORED) {
    keys.sort((a, b) => {
      const ta = String(env.models[a]?.updatedAt || "");
      const tb = String(env.models[b]?.updatedAt || "");
      return ta.localeCompare(tb);
    });
    while (keys.length > MAX_MODELS_STORED) {
      const oldest = keys.shift();
      if (oldest && oldest !== fingerprint) {
        delete env.models[oldest];
      }
    }
  }

  try {
    storage.setItem(VIEWS_STORAGE_KEY, JSON.stringify(env));
    return { ok: true, bookmarks: clean };
  } catch (err) {
    const quota = isQuotaError(err);
    return {
      ok: false,
      quotaExceeded: quota,
      error: quota
        ? "Browser storage is full. Export JSON or delete older saved views to free space."
        : "Could not save views to browser storage. Use Export JSON instead.",
      bookmarks: clean,
    };
  }
}

/* ---- Pure bookmark list CRUD helpers ------------------------------- */

export function addBookmark(list, bookmark, maxBookmarks = MAX_BOOKMARKS_PER_MODEL) {
  const current = Array.isArray(list) ? list : [];
  if (current.length >= maxBookmarks) {
    return {
      ok: false,
      error: `Bookmark limit reached (${maxBookmarks} views per model). Delete a view before saving another.`,
      bookmarks: current,
    };
  }
  const res = validateViewState(bookmark);
  if (!res.ok) return { ok: false, error: res.error, bookmarks: current };
  return { ok: true, bookmark: res.value, bookmarks: [...current, res.value] };
}

export function renameBookmark(list, id, nextName, now = new Date().toISOString()) {
  const cleanName = sanitizeBookmarkName(nextName);
  if (!cleanName) {
    return { ok: false, error: "View name cannot be empty.", bookmarks: list || [] };
  }
  let found = false;
  const next = (Array.isArray(list) ? list : []).map((item) => {
    if (item.id !== id) return item;
    found = true;
    return { ...item, name: cleanName, updatedAt: now };
  });
  if (!found) {
    return { ok: false, error: "Saved view not found.", bookmarks: list || [] };
  }
  return { ok: true, bookmarks: next };
}

export function overwriteBookmark(list, id, nextViewState, now = new Date().toISOString()) {
  const res = validateViewState(nextViewState);
  if (!res.ok) return { ok: false, error: res.error, bookmarks: list || [] };
  let found = false;
  const next = (Array.isArray(list) ? list : []).map((item) => {
    if (item.id !== id) return item;
    found = true;
    return {
      ...res.value,
      id: item.id,
      name: item.name,
      createdAt: item.createdAt || res.value.createdAt || now,
      updatedAt: now,
    };
  });
  if (!found) {
    return { ok: false, error: "Saved view not found.", bookmarks: list || [] };
  }
  return { ok: true, bookmarks: next };
}

export function deleteBookmark(list, id) {
  const current = Array.isArray(list) ? list : [];
  const next = current.filter((item) => item.id !== id);
  return { ok: next.length !== current.length, bookmarks: next };
}

/**
 * Merges imported views into an existing bookmark list, avoiding ID collisions
 * and enforcing the per-model bookmark cap.
 *
 * @param {object[]} existing
 * @param {object[]} incoming
 * @param {number} [maxBookmarks=MAX_BOOKMARKS_PER_MODEL]
 * @returns {{ ok: boolean, bookmarks: object[], addedCount: number, skippedCount: number, error?: string }}
 */
export function mergeImportedBookmarks(existing, incoming, maxBookmarks = MAX_BOOKMARKS_PER_MODEL) {
  const base = Array.isArray(existing) ? [...existing] : [];
  const usedIds = new Set(base.map((b) => b.id));
  let addedCount = 0;
  let skippedCount = 0;

  for (const raw of Array.isArray(incoming) ? incoming : []) {
    if (base.length >= maxBookmarks) {
      skippedCount += 1;
      continue;
    }
    const res = validateViewState(raw);
    if (!res.ok) {
      skippedCount += 1;
      continue;
    }
    let id = res.value.id;
    while (usedIds.has(id)) {
      id = generateBookmarkId();
    }
    usedIds.add(id);
    base.push({ ...res.value, id });
    addedCount += 1;
  }

  return {
    ok: addedCount > 0,
    bookmarks: base,
    addedCount,
    skippedCount,
    ...(addedCount === 0 && skippedCount > 0
      ? { error: `Bookmark limit reached (${maxBookmarks} views per model).` }
      : {}),
  };
}
