/* Viewer keyboard shortcut gating and preference persistence.
   Plain ES module, zero dependencies — testable directly in Node.
   Satisfies WCAG 2.2 SC 2.1.4 (Character Key Shortcuts): users can turn
   single-character shortcuts off, restrict them to viewer focus, or keep
   them active across the page, with Alt+Shift+<key> as a modifier fallback. */

export const SHORTCUT_STORAGE_KEY = "cardis-viewer-shortcuts";
export const SHORTCUT_MODES = ["on", "focus", "off"];
export const DEFAULT_SHORTCUT_MODE = "on";

export const NAVIGATION_STORAGE_KEY = "cardis-viewer-nav-style";
export const NAVIGATION_STYLES = ["cardis", "catia", "solidworks", "unigraphics", "proengineer"];
export const DEFAULT_NAVIGATION_STYLE = "cardis";

export function normalizeShortcutMode(value) {
  return SHORTCUT_MODES.includes(value) ? value : DEFAULT_SHORTCUT_MODE;
}

export function loadShortcutMode(storage = typeof localStorage !== "undefined" ? localStorage : null) {
  try {
    if (!storage || typeof storage.getItem !== "function") return DEFAULT_SHORTCUT_MODE;
    return normalizeShortcutMode(storage.getItem(SHORTCUT_STORAGE_KEY));
  } catch {
    return DEFAULT_SHORTCUT_MODE;
  }
}

export function saveShortcutMode(mode, storage = typeof localStorage !== "undefined" ? localStorage : null) {
  const normalized = normalizeShortcutMode(mode);
  try {
    if (storage && typeof storage.setItem === "function") {
      storage.setItem(SHORTCUT_STORAGE_KEY, normalized);
    }
  } catch {
    /* storage unavailable or disabled */
  }
  return normalized;
}

export function normalizeNavigationStyle(value) {
  return NAVIGATION_STYLES.includes(value) ? value : DEFAULT_NAVIGATION_STYLE;
}

export function loadNavigationStyle(storage = typeof localStorage !== "undefined" ? localStorage : null) {
  try {
    if (!storage || typeof storage.getItem !== "function") return DEFAULT_NAVIGATION_STYLE;
    return normalizeNavigationStyle(storage.getItem(NAVIGATION_STORAGE_KEY));
  } catch {
    return DEFAULT_NAVIGATION_STYLE;
  }
}

export function saveNavigationStyle(style, storage = typeof localStorage !== "undefined" ? localStorage : null) {
  const normalized = normalizeNavigationStyle(style);
  try {
    if (storage && typeof storage.setItem === "function") {
      storage.setItem(NAVIGATION_STORAGE_KEY, normalized);
    }
  } catch {
    /* storage unavailable or disabled */
  }
  return normalized;
}

export function isEditableTarget(target) {
  if (!target) return false;
  const tag = target.tagName || "";
  return /^(INPUT|TEXTAREA|SELECT)$/.test(tag) || Boolean(target.isContentEditable);
}

const KEY_TO_ACTION = {
  f: "fit",
  F: "fit",
  1: "view-iso",
  2: "view-front",
  3: "view-back",
  4: "view-top",
  5: "view-bottom",
  6: "view-left",
  7: "view-right",
  o: "projection-toggle",
  O: "projection-toggle",
  k: "orbit-mode-toggle",
  K: "orbit-mode-toggle",
  w: "wire-toggle",
  W: "wire-toggle",
  x: "xray-toggle",
  X: "xray-toggle",
  ",": "opacity-down",
  ".": "opacity-up",
  e: "edges-toggle",
  E: "edges-toggle",
  a: "axes-toggle",
  A: "axes-toggle",
  g: "grid-toggle",
  G: "grid-toggle",
  s: "section-toggle",
  S: "section-toggle",
  m: "measure-toggle",
  M: "measure-toggle",
  "[": "part-prev",
  "]": "part-next",
  b: "saved-views-toggle",
  B: "saved-views-toggle",
  "?": "keys-help",
};

const SHIFTED_KEY_TO_ACTION = {
  "!": "view-iso",
  "@": "view-front",
  "#": "view-back",
  $: "view-top",
  "%": "view-bottom",
  "^": "view-left",
  "&": "view-right",
  "{": "part-prev",
  "}": "part-next",
  "<": "opacity-down",
  ">": "opacity-up",
  "/": "keys-help",
};

const CODE_TO_ACTION = {
  KeyF: "fit",
  Digit1: "view-iso",
  Digit2: "view-front",
  Digit3: "view-back",
  Digit4: "view-top",
  Digit5: "view-bottom",
  Digit6: "view-left",
  Digit7: "view-right",
  KeyO: "projection-toggle",
  KeyK: "orbit-mode-toggle",
  KeyW: "wire-toggle",
  KeyX: "xray-toggle",
  Comma: "opacity-down",
  Period: "opacity-up",
  KeyE: "edges-toggle",
  KeyA: "axes-toggle",
  KeyG: "grid-toggle",
  KeyS: "section-toggle",
  KeyM: "measure-toggle",
  BracketLeft: "part-prev",
  BracketRight: "part-next",
  KeyB: "saved-views-toggle",
  Slash: "keys-help",
};

/**
 * Returns true when a "fit" shortcut event explicitly requests framing the
 * full model (Shift+F) rather than the active selection (F or Alt+Shift+F).
 */
export function isFitAllShortcut(ev) {
  return Boolean(ev && ev.shiftKey && !ev.altKey);
}

/**
 * Resolve a keydown event to a viewer shortcut action name, or null if
 * the event should be ignored under the current shortcut mode.
 */
export function resolveShortcutAction(ev, mode, opts = {}) {
  if (!ev || ev.ctrlKey || ev.metaKey) return null;
  if (isEditableTarget(ev.target)) return null;

  const isModifierFallback = Boolean(ev.altKey && ev.shiftKey);
  if (ev.altKey && !ev.shiftKey) return null;

  if (isModifierFallback) {
    return KEY_TO_ACTION[ev.key] || SHIFTED_KEY_TO_ACTION[ev.key] || CODE_TO_ACTION[ev.code] || null;
  }

  const normalizedMode = normalizeShortcutMode(mode);
  if (normalizedMode === "off") return null;

  if (normalizedMode === "focus") {
    const { canvas, stage, activeElement } = opts;
    const inViewer = Boolean(
      activeElement &&
        (activeElement === canvas ||
          (stage && typeof stage.contains === "function" && stage.contains(activeElement))),
    );
    if (!inViewer) return null;
  }

  return KEY_TO_ACTION[ev.key] || null;
}
