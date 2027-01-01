/* Saved views, 3D text callouts, clipping-plane visibility, 2D snapshot
   compositing, and strict JSON import/export for the CARDIS 3D viewer.
   Pure ES module with zero external dependencies — directly testable in Node. */

export const REVIEW_SCHEMA_NAME = "cardis-review";
export const REVIEW_SCHEMA_VERSION = 1;
export const MAX_VIEW_NAME_LENGTH = 80;
export const MAX_CALLOUT_TEXT_LENGTH = 240;
export const MAX_SAVED_VIEWS = 100;
export const MAX_CALLOUTS = 200;

const SECTION_AXES = ["x", "y", "z"];
const SLIDER_MIN = 0;
const SLIDER_MAX = 1000;
const SLIDER_MID = 500;

function clamp(v, lo, hi) {
  return Math.min(Math.max(v, lo), hi);
}

function isFiniteNumber(v) {
  return typeof v === "number" && Number.isFinite(v);
}

function isFiniteVec3(v) {
  return (
    Array.isArray(v) &&
    v.length === 3 &&
    isFiniteNumber(v[0]) &&
    isFiniteNumber(v[1]) &&
    isFiniteNumber(v[2])
  );
}

/**
 * Normalizes plain text (strips control characters, trims, caps length).
 */
export function sanitizePlainText(raw, maxLen, fallback = "") {
  if (typeof raw !== "string") return fallback;
  // Strip C0 control chars except space, collapse newlines/tabs to single spaces
  const cleaned = raw
    .replace(/[\r\n\t]+/g, " ")
    .replace(/[\x00-\x1f\x7f]/g, "")
    .trim();
  if (!cleaned) return fallback;
  return cleaned.length > maxLen ? cleaned.slice(0, maxLen).trim() : cleaned;
}

/**
 * Creates a fresh client-side review state container.
 */
export function createReviewState() {
  return {
    open: false,
    placingCallout: false,
    showCallouts: true,
    activeViewId: null,
    activeCalloutId: null,
    views: [],
    callouts: [],
    nextViewNum: 1,
    nextCalloutNum: 1,
  };
}

/**
 * Resets all saved views, callouts, and transient modes in place.
 */
export function resetReviewState(state) {
  state.placingCallout = false;
  state.showCallouts = true;
  state.activeViewId = null;
  state.activeCalloutId = null;
  state.views = [];
  state.callouts = [];
  state.nextViewNum = 1;
  state.nextCalloutNum = 1;
  return state;
}

/**
 * Validates and clones a camera orbit pose object.
 * Returns null if invalid.
 */
export function normalizePose(raw) {
  if (!raw || typeof raw !== "object") return null;
  if (!isFiniteNumber(raw.az) || !isFiniteNumber(raw.pol) || !isFiniteNumber(raw.radius)) {
    return null;
  }
  if (raw.radius <= 0 || raw.radius > 1e8) return null;
  if (!isFiniteVec3(raw.target)) return null;
  let up = [0, 1, 0];
  if (raw.up !== undefined) {
    if (!isFiniteVec3(raw.up)) return null;
    const len = Math.hypot(raw.up[0], raw.up[1], raw.up[2]);
    if (len < 1e-6) return null;
    up = [raw.up[0] / len, raw.up[1] / len, raw.up[2] / len];
  }
  return {
    az: raw.az,
    pol: raw.pol,
    radius: raw.radius,
    target: [raw.target[0], raw.target[1], raw.target[2]],
    up,
  };
}

/**
 * Captures a plain-object snapshot of the viewer's multi-axis section state.
 */
export function captureSectionSnapshot(sectionState) {
  const open = Boolean(sectionState && sectionState.open);
  const showPlanes = sectionState && typeof sectionState.showPlanes === "boolean"
    ? sectionState.showPlanes
    : true;
  const axes = {};
  for (const axis of SECTION_AXES) {
    const src = sectionState && sectionState.axes && sectionState.axes[axis];
    const enabled = src ? Boolean(src.enabled) : axis === "x";
    const flipped = src ? Boolean(src.flipped) : false;
    const sliderRaw = src && isFiniteNumber(src.slider) ? src.slider : SLIDER_MID;
    const slider = Math.round(clamp(sliderRaw, SLIDER_MIN, SLIDER_MAX));
    const offset = src && isFiniteNumber(src.offset) ? src.offset : null;
    axes[axis] = { enabled, flipped, slider, offset };
  }
  return { open, showPlanes, axes };
}

/**
 * Validates and normalizes a serialized section snapshot.
 */
export function normalizeSectionSnapshot(raw) {
  if (!raw || typeof raw !== "object") {
    return captureSectionSnapshot(null);
  }
  return captureSectionSnapshot(raw);
}

/**
 * Applies a saved section snapshot back into a mutable viewer sectionState object.
 */
export function applySectionSnapshot(sectionState, snapshot) {
  if (!sectionState || typeof sectionState !== "object") return false;
  const norm = normalizeSectionSnapshot(snapshot);
  sectionState.open = norm.open;
  sectionState.showPlanes = norm.showPlanes;
  if (!sectionState.axes) sectionState.axes = {};
  for (const axis of SECTION_AXES) {
    sectionState.axes[axis] = { ...norm.axes[axis] };
  }
  return true;
}

function normalizeProjection(raw) {
  return raw === "orthographic" ? "orthographic" : "perspective";
}

function normalizeExplodedScale(raw) {
  if (!isFiniteNumber(raw)) return 0;
  return clamp(raw, 0, 10);
}

/**
 * Adds a new saved view to state and returns the created view (or null if pose is invalid).
 */
export function createSavedView(state, { name, pose, projection, section, explodedScale } = {}) {
  if (!state || state.views.length >= MAX_SAVED_VIEWS) return null;
  const normPose = normalizePose(pose);
  if (!normPose) return null;
  const num = state.nextViewNum++;
  const view = {
    id: `view-${num}`,
    name: sanitizePlainText(name, MAX_VIEW_NAME_LENGTH, `View ${num}`),
    pose: normPose,
    projection: normalizeProjection(projection),
    section: normalizeSectionSnapshot(section),
    explodedScale: normalizeExplodedScale(explodedScale),
  };
  state.views.push(view);
  state.activeViewId = view.id;
  return view;
}

/**
 * Renames an existing saved view.
 */
export function renameSavedView(state, id, nextName) {
  if (!state) return null;
  const view = state.views.find((v) => v.id === id);
  if (!view) return null;
  const cleaned = sanitizePlainText(nextName, MAX_VIEW_NAME_LENGTH, "");
  if (!cleaned) return null;
  view.name = cleaned;
  return view;
}

/**
 * Updates an existing saved view's camera pose, projection, section, and explode scale.
 */
export function updateSavedView(state, id, { pose, projection, section, explodedScale } = {}) {
  if (!state) return null;
  const view = state.views.find((v) => v.id === id);
  if (!view) return null;
  const normPose = normalizePose(pose);
  if (!normPose) return null;
  view.pose = normPose;
  view.projection = normalizeProjection(projection);
  view.section = normalizeSectionSnapshot(section);
  view.explodedScale = normalizeExplodedScale(explodedScale);
  state.activeViewId = view.id;
  return view;
}

/**
 * Reorders a saved view by delta (-1 for up, +1 for down).
 * Returns true if the order changed.
 */
export function moveSavedView(state, id, delta) {
  if (!state || !Array.isArray(state.views)) return false;
  const idx = state.views.findIndex((v) => v.id === id);
  if (idx < 0) return false;
  const nextIdx = idx + (delta < 0 ? -1 : 1);
  if (nextIdx < 0 || nextIdx >= state.views.length) return false;
  const [item] = state.views.splice(idx, 1);
  state.views.splice(nextIdx, 0, item);
  return true;
}

/**
 * Deletes a saved view by id.
 */
export function deleteSavedView(state, id) {
  if (!state) return false;
  const idx = state.views.findIndex((v) => v.id === id);
  if (idx < 0) return false;
  state.views.splice(idx, 1);
  if (state.activeViewId === id) state.activeViewId = null;
  return true;
}

/**
 * Creates and appends a new 3D text callout anchored at a 3D world point.
 */
export function createCallout(state, { position, normal = null, text = "", visible = true } = {}) {
  if (!state || state.callouts.length >= MAX_CALLOUTS) return null;
  if (!isFiniteVec3(position)) return null;
  let normNormal = null;
  if (normal !== null && normal !== undefined) {
    if (isFiniteVec3(normal)) {
      const len = Math.hypot(normal[0], normal[1], normal[2]);
      if (len > 1e-6) {
        normNormal = [normal[0] / len, normal[1] / len, normal[2] / len];
      }
    }
  }
  const num = state.nextCalloutNum++;
  const callout = {
    id: `callout-${num}`,
    position: [position[0], position[1], position[2]],
    normal: normNormal,
    text: sanitizePlainText(text, MAX_CALLOUT_TEXT_LENGTH, `Callout ${num}`),
    visible: Boolean(visible),
  };
  state.callouts.push(callout);
  state.activeCalloutId = callout.id;
  return callout;
}

/**
 * Updates a callout's text label.
 */
export function updateCalloutText(state, id, nextText) {
  if (!state) return null;
  const callout = state.callouts.find((c) => c.id === id);
  if (!callout) return null;
  const cleaned = sanitizePlainText(nextText, MAX_CALLOUT_TEXT_LENGTH, "");
  if (!cleaned) return null;
  callout.text = cleaned;
  return callout;
}

/**
 * Toggles or sets an individual callout's visibility.
 */
export function toggleCalloutVisibility(state, id, explicitVisible) {
  if (!state) return null;
  const callout = state.callouts.find((c) => c.id === id);
  if (!callout) return null;
  callout.visible = typeof explicitVisible === "boolean" ? explicitVisible : !callout.visible;
  return callout;
}

/**
 * Deletes a callout by id.
 */
export function deleteCallout(state, id) {
  if (!state) return false;
  const idx = state.callouts.findIndex((c) => c.id === id);
  if (idx < 0) return false;
  state.callouts.splice(idx, 1);
  if (state.activeCalloutId === id) state.activeCalloutId = null;
  return true;
}

/**
 * Returns true if a 3D world point [x, y, z] sits on the clipped side of any
 * active clipping plane (normal · point + constant < -epsilon).
 * Supports both THREE.Plane ({ normal: {x,y,z}, constant }) and plain
 * descriptors ({ normal: [nx,ny,nz], constant }).
 */
export function isPointClipped(point, clippingPlanes, epsilon = 1e-4) {
  if (!isFiniteVec3(point) || !Array.isArray(clippingPlanes) || clippingPlanes.length === 0) {
    return false;
  }
  const [px, py, pz] = point;
  for (const plane of clippingPlanes) {
    if (!plane) continue;
    const n = plane.normal;
    const c = plane.constant;
    if (!isFiniteNumber(c) || !n) continue;
    let nx, ny, nz;
    if (Array.isArray(n) && n.length === 3) {
      [nx, ny, nz] = n;
    } else if (typeof n === "object") {
      nx = n.x;
      ny = n.y;
      nz = n.z;
    } else {
      continue;
    }
    if (!isFiniteNumber(nx) || !isFiniteNumber(ny) || !isFiniteNumber(nz)) continue;
    const dist = nx * px + ny * py + nz * pz + c;
    if (dist < -epsilon) return true;
  }
  return false;
}

/**
 * Projects a 3D world point [x, y, z] through a column-major 4x4
 * view-projection matrix (e.g. THREE.Matrix4.elements) into viewport pixels.
 */
export function projectWorldPoint(point, m, width, height) {
  if (!isFiniteVec3(point) || !m || m.length < 16 || width <= 0 || height <= 0) {
    return { x: 0, y: 0, ndcX: 0, ndcY: 0, ndcZ: 2, inFront: false, onScreen: false };
  }
  const [px, py, pz] = point;
  const cx = m[0] * px + m[4] * py + m[8] * pz + m[12];
  const cy = m[1] * px + m[5] * py + m[9] * pz + m[13];
  const cz = m[2] * px + m[6] * py + m[10] * pz + m[14];
  const cw = m[3] * px + m[7] * py + m[11] * pz + m[15];

  if (!Number.isFinite(cw) || cw <= 1e-6) {
    return { x: 0, y: 0, ndcX: 0, ndcY: 0, ndcZ: 2, inFront: false, onScreen: false };
  }
  const invW = 1 / cw;
  const ndcX = cx * invW;
  const ndcY = cy * invW;
  const ndcZ = cz * invW;
  const inFront = ndcZ >= -1 && ndcZ <= 1;
  const x = (ndcX * 0.5 + 0.5) * width;
  const y = (-ndcY * 0.5 + 0.5) * height;
  const onScreen = inFront && x >= 0 && x <= width && y >= 0 && y <= height;
  return { x, y, ndcX, ndcY, ndcZ, inFront, onScreen };
}

/**
 * Computes screen-space layout for all callouts, determining visibility,
 * hidden reasons ("hidden", "clipped", "behind"), anchor coordinates, and
 * clamped label box positions with leader lines.
 */
export function computeCalloutLayout(
  callouts,
  projectFn,
  clippingPlanes,
  width,
  height,
  { showAll = true, scale = 1 } = {},
) {
  const s = Math.max(0.5, Number(scale) || 1);
  const leaderDx = 24 * s;
  const leaderDy = -22 * s;
  const margin = 8 * s;
  const padX = 10 * s;
  const boxH = 26 * s;
  const charW = 7.2 * s;
  const maxBoxW = Math.min(Math.max(180 * s, width * 0.34), 320 * s);

  const items = [];
  for (let i = 0; i < callouts.length; i++) {
    const c = callouts[i];
    const index = i + 1;
    const base = {
      id: c.id,
      index,
      text: c.text,
      visible: false,
      hiddenReason: null,
      anchorX: 0,
      anchorY: 0,
      boxX: 0,
      boxY: 0,
      boxW: 0,
      boxH,
      attachX: 0,
      attachY: 0,
    };

    if (!showAll || !c.visible) {
      base.hiddenReason = "hidden";
      items.push(base);
      continue;
    }

    if (isPointClipped(c.position, clippingPlanes)) {
      base.hiddenReason = "clipped";
      items.push(base);
      continue;
    }

    const proj = projectFn(c.position, width, height);
    if (!proj || !proj.inFront || !Number.isFinite(proj.x) || !Number.isFinite(proj.y)) {
      base.hiddenReason = "behind";
      items.push(base);
      continue;
    }

    // Hide pins whose anchor is far outside the viewport
    if (proj.x < -margin || proj.x > width + margin || proj.y < -margin || proj.y > height + margin) {
      base.hiddenReason = "behind";
      items.push(base);
      continue;
    }

    const displayLabel = `${index}. ${c.text}`;
    const estW = clamp(displayLabel.length * charW + padX * 2, 64 * s, maxBoxW);

    // Place label to upper-right by default, flipping left/down near edges
    const preferLeft = proj.x + leaderDx + estW + margin > width;
    const preferDown = proj.y + leaderDy - boxH / 2 < margin;

    let boxX = preferLeft ? proj.x - leaderDx - estW : proj.x + leaderDx;
    let boxY = preferDown ? proj.y - leaderDy - boxH / 2 : proj.y + leaderDy - boxH / 2;

    boxX = clamp(boxX, margin, Math.max(margin, width - estW - margin));
    boxY = clamp(boxY, margin, Math.max(margin, height - boxH - margin));

    // De-overlap against previously placed visible labels so nearby pins remain readable
    const stepY = boxH + 6 * s;
    for (let attempt = 0; attempt < 8; attempt++) {
      const collides = items.some((prev) => {
        if (!prev.visible) return false;
        const xOverlap = boxX < prev.boxX + prev.boxW + 4 * s && boxX + estW + 4 * s > prev.boxX;
        const yOverlap = boxY < prev.boxY + prev.boxH + 4 * s && boxY + boxH + 4 * s > prev.boxY;
        return xOverlap && yOverlap;
      });
      if (!collides) break;
      const dir = attempt % 2 === 0 ? -1 : 1;
      const mag = Math.floor(attempt / 2) + 1;
      const candidateY = clamp(boxY + dir * mag * stepY, margin, Math.max(margin, height - boxH - margin));
      if (candidateY !== boxY) {
        boxY = candidateY;
      } else {
        boxY = clamp(boxY - dir * mag * stepY, margin, Math.max(margin, height - boxH - margin));
      }
    }

    const attachX = boxX + estW * 0.5 >= proj.x ? boxX : boxX + estW;
    const attachY = boxY + boxH * 0.5;

    base.visible = true;
    base.anchorX = proj.x;
    base.anchorY = proj.y;
    base.boxX = boxX;
    base.boxY = boxY;
    base.boxW = estW;
    base.boxH = boxH;
    base.attachX = attachX;
    base.attachY = attachY;
    items.push(base);
  }
  return items;
}

function drawRoundedRect(ctx, x, y, w, h, r) {
  const rad = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rad, y);
  ctx.lineTo(x + w - rad, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
  ctx.lineTo(x + w, y + h - rad);
  ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
  ctx.lineTo(x + rad, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
  ctx.lineTo(x, y + rad);
  ctx.quadraticCurveTo(x, y, x + rad, y);
  ctx.closePath();
}

function truncateTextToWidth(ctx, text, maxWidth) {
  if (!ctx || typeof ctx.measureText !== "function") return text;
  if (ctx.measureText(text).width <= maxWidth) return text;
  const ellipsis = "…";
  let lo = 0;
  let hi = text.length;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    const candidate = text.slice(0, mid) + ellipsis;
    if (ctx.measureText(candidate).width <= maxWidth) lo = mid;
    else hi = mid - 1;
  }
  return lo > 0 ? text.slice(0, lo) + ellipsis : ellipsis;
}

/**
 * Draws visible 3D callout pins, leader lines, and text labels onto a 2D canvas
 * context using fillText only (XSS-safe, preserves alpha transparency).
 */
export function drawCalloutsToCanvas2D(ctx, layoutItems, width, height, options = {}) {
  if (!ctx || !Array.isArray(layoutItems) || layoutItems.length === 0) return;
  const visible = layoutItems.filter((item) => item && item.visible);
  if (visible.length === 0) return;

  const scale = Math.max(0.75, Number(options.scale) || Math.min(width, height) / 720);
  const fontSize = Math.round(13 * scale);
  const badgeFontSize = Math.round(11 * scale);
  const pinRadius = Math.max(7, Math.round(9 * scale));
  const lineWidth = Math.max(1.5, 1.8 * scale);
  const padX = Math.round(10 * scale);
  const radius = Math.round(7 * scale);

  ctx.save();
  ctx.lineCap = "round";
  ctx.lineJoin = "round";

  for (const item of visible) {
    // Leader line (dark halo + bright stroke for contrast on any background)
    ctx.beginPath();
    ctx.moveTo(item.anchorX, item.anchorY);
    ctx.lineTo(item.attachX, item.attachY);
    ctx.strokeStyle = "rgba(17, 18, 20, 0.72)";
    ctx.lineWidth = lineWidth + 2 * scale;
    ctx.stroke();

    ctx.beginPath();
    ctx.moveTo(item.anchorX, item.anchorY);
    ctx.lineTo(item.attachX, item.attachY);
    ctx.strokeStyle = "#ff5a36";
    ctx.lineWidth = lineWidth;
    ctx.stroke();

    // Label pill background
    ctx.font = `600 ${fontSize}px system-ui, -apple-system, sans-serif`;
    const labelText = `${item.index}. ${item.text}`;
    const maxBoxW = Math.min(Math.max(260 * scale, width * 0.36), 420 * scale);
    const maxTextWidth = Math.max(40 * scale, Math.max(item.boxW, maxBoxW) - padX * 2);
    const fittedText = truncateTextToWidth(ctx, labelText, maxTextWidth);
    const measuredW = typeof ctx.measureText === "function"
      ? ctx.measureText(fittedText).width + padX * 2
      : item.boxW;
    const finalW = Math.min(Math.max(measuredW, 56 * scale), Math.max(maxBoxW, width - 16 * scale));
    const finalX = clamp(item.boxX, 8 * scale, Math.max(8 * scale, width - finalW - 8 * scale));

    drawRoundedRect(ctx, finalX, item.boxY, finalW, item.boxH, radius);
    ctx.fillStyle = "rgba(20, 22, 26, 0.92)";
    ctx.fill();
    ctx.strokeStyle = "rgba(255, 255, 255, 0.24)";
    ctx.lineWidth = Math.max(1, 1.2 * scale);
    ctx.stroke();

    // Label text
    ctx.fillStyle = "#f5f2eb";
    ctx.textBaseline = "middle";
    ctx.textAlign = "left";
    ctx.fillText(fittedText, finalX + padX, item.boxY + item.boxH * 0.5);

    // Anchor marker pin circle + number
    ctx.beginPath();
    ctx.arc(item.anchorX, item.anchorY, pinRadius, 0, Math.PI * 2);
    ctx.fillStyle = "#ff5a36";
    ctx.fill();
    ctx.strokeStyle = "#111214";
    ctx.lineWidth = Math.max(1.5, 2 * scale);
    ctx.stroke();

    ctx.font = `700 ${badgeFontSize}px system-ui, -apple-system, sans-serif`;
    ctx.fillStyle = "#ffffff";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(String(item.index), item.anchorX, item.anchorY + 0.5);
  }

  ctx.restore();
}

/**
 * Serializes saved views and 3D callouts into a versioned review JSON string.
 */
export function serializeReviewJson(state, meta = {}) {
  const payload = {
    schema: REVIEW_SCHEMA_NAME,
    version: REVIEW_SCHEMA_VERSION,
    exportedAt: meta.exportedAt || new Date().toISOString(),
    modelName: sanitizePlainText(meta.modelName || "", 160, ""),
    views: (state && Array.isArray(state.views) ? state.views : []).map((v) => ({
      name: v.name,
      pose: {
        az: v.pose.az,
        pol: v.pose.pol,
        radius: v.pose.radius,
        target: [...v.pose.target],
        up: [...v.pose.up],
      },
      projection: v.projection,
      section: captureSectionSnapshot(v.section),
      explodedScale: v.explodedScale,
    })),
    callouts: (state && Array.isArray(state.callouts) ? state.callouts : []).map((c) => ({
      position: [...c.position],
      normal: c.normal ? [...c.normal] : null,
      text: c.text,
      visible: Boolean(c.visible),
    })),
  };
  return JSON.stringify(payload, null, 2);
}

/**
 * Strictly parses and validates a review JSON string.
 * Returns { ok: true, views, callouts, modelName } or { ok: false, error }.
 */
export function parseReviewJson(rawText) {
  if (typeof rawText !== "string" || !rawText.trim()) {
    return { ok: false, error: "Review file is empty." };
  }
  let parsed;
  try {
    parsed = JSON.parse(rawText);
  } catch {
    return { ok: false, error: "Invalid JSON syntax in review file." };
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    return { ok: false, error: "Review file must contain a JSON object." };
  }
  if (parsed.schema !== REVIEW_SCHEMA_NAME) {
    return { ok: false, error: `Unsupported review file schema (expected "${REVIEW_SCHEMA_NAME}").` };
  }
  if (parsed.version !== REVIEW_SCHEMA_VERSION) {
    return { ok: false, error: `Unsupported review file version (expected ${REVIEW_SCHEMA_VERSION}).` };
  }
  if (!Array.isArray(parsed.views) || !Array.isArray(parsed.callouts)) {
    return { ok: false, error: "Review file must contain views and callouts arrays." };
  }
  if (parsed.views.length > MAX_SAVED_VIEWS) {
    return { ok: false, error: `Review file exceeds maximum of ${MAX_SAVED_VIEWS} saved views.` };
  }
  if (parsed.callouts.length > MAX_CALLOUTS) {
    return { ok: false, error: `Review file exceeds maximum of ${MAX_CALLOUTS} callouts.` };
  }

  const tempState = createReviewState();
  for (let i = 0; i < parsed.views.length; i++) {
    const rawView = parsed.views[i];
    if (!rawView || typeof rawView !== "object") {
      return { ok: false, error: `Saved view #${i + 1} is malformed.` };
    }
    if (
      rawView.projection !== undefined &&
      rawView.projection !== "perspective" &&
      rawView.projection !== "orthographic"
    ) {
      return { ok: false, error: `Saved view #${i + 1} has an invalid projection mode.` };
    }
    if (rawView.explodedScale !== undefined && (!isFiniteNumber(rawView.explodedScale) || rawView.explodedScale < 0)) {
      return { ok: false, error: `Saved view #${i + 1} has an invalid explode scale.` };
    }
    const created = createSavedView(tempState, {
      name: rawView.name,
      pose: rawView.pose,
      projection: rawView.projection,
      section: rawView.section,
      explodedScale: rawView.explodedScale,
    });
    if (!created) {
      return { ok: false, error: `Saved view #${i + 1} has an invalid camera pose.` };
    }
  }

  for (let i = 0; i < parsed.callouts.length; i++) {
    const rawCallout = parsed.callouts[i];
    if (!rawCallout || typeof rawCallout !== "object") {
      return { ok: false, error: `Callout #${i + 1} is malformed.` };
    }
    if (!isFiniteVec3(rawCallout.position)) {
      return { ok: false, error: `Callout #${i + 1} has invalid 3D coordinates.` };
    }
    if (rawCallout.text !== undefined && typeof rawCallout.text !== "string") {
      return { ok: false, error: `Callout #${i + 1} has invalid text.` };
    }
    const created = createCallout(tempState, {
      position: rawCallout.position,
      normal: rawCallout.normal ?? null,
      text: rawCallout.text ?? "",
      visible: rawCallout.visible !== undefined ? Boolean(rawCallout.visible) : true,
    });
    if (!created) {
      return { ok: false, error: `Callout #${i + 1} could not be imported.` };
    }
  }

  return {
    ok: true,
    modelName: sanitizePlainText(parsed.modelName || "", 160, ""),
    views: tempState.views,
    callouts: tempState.callouts,
    nextViewNum: tempState.nextViewNum,
    nextCalloutNum: tempState.nextCalloutNum,
  };
}

/**
 * Replaces state's views and callouts from a validated parseReviewJson() result.
 */
export function applyImportedReview(state, parsedResult) {
  if (!state || !parsedResult || !parsedResult.ok) return false;
  state.views = parsedResult.views.map((v) => ({
    ...v,
    pose: { ...v.pose, target: [...v.pose.target], up: [...v.pose.up] },
    section: captureSectionSnapshot(v.section),
  }));
  state.callouts = parsedResult.callouts.map((c) => ({
    ...c,
    position: [...c.position],
    normal: c.normal ? [...c.normal] : null,
  }));
  state.nextViewNum = parsedResult.nextViewNum;
  state.nextCalloutNum = parsedResult.nextCalloutNum;
  state.activeViewId = null;
  state.activeCalloutId = null;
  return true;
}
