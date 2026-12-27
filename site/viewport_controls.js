/* Shared accessible 3D viewport controller for CARDIS viewer and gallery.
   Zero-dependency ES module (also exposed as window.CardisViewportControls
   in browser contexts) that stays DOM-free at import time so Node unit tests
   can import and verify it directly.

   Provides:
   - WCAG 2.2 SC 2.1.1 Keyboard: canvas-scoped Arrow orbit, +/- zoom, 0/Home
     reset, and Space pause/resume rotation.
   - WCAG 2.2 SC 2.5.1 / 2.5.7 Single-pointer HUD toolbar: native buttons for
     orbit left/right/up/down, zoom in/out, reset view, and optional
     pause/resume rotation.
   - WCAG 2.2 SC 2.2.2 Pause, Stop, Hide + prefers-reduced-motion watcher
     (with Safari addListener fallback).
   - WCAG 2.2 SC 1.1.1 Non-text Content: dynamic aria-label on the canvas and
     a throttled aria-live="polite" status region. */

const STRINGS = {
  en: {
    toolbarLabel: "3D camera controls",
    orbitLeft: "Orbit left",
    orbitRight: "Orbit right",
    orbitUp: "Orbit up",
    orbitDown: "Orbit down",
    zoomIn: "Zoom in",
    zoomOut: "Zoom out",
    reset: "Reset view",
    resetShort: "Reset",
    pause: "Pause rotation",
    resume: "Resume rotation",
    pauseShort: "Pause",
    resumeShort: "Resume",
    defaultModel: "3D model",
    canvasHelp: "Use arrow keys to rotate, plus or minus to zoom, 0 or Home to reset view",
    canvasHelpRotate: "Use arrow keys to rotate, plus or minus to zoom, 0 or Home to reset view, Space to pause or resume rotation",
    announcedOrbitLeft: "Rotated left",
    announcedOrbitRight: "Rotated right",
    announcedOrbitUp: "Tilted up",
    announcedOrbitDown: "Tilted down",
    announcedZoomIn: "Zoomed in",
    announcedZoomOut: "Zoomed out",
    announcedReset: "View reset",
    announcedPaused: "Auto-rotation paused",
    announcedResumed: "Auto-rotation resumed",
  },
  es: {
    toolbarLabel: "Controles de cámara 3D",
    orbitLeft: "Girar a la izquierda",
    orbitRight: "Girar a la derecha",
    orbitUp: "Inclinar hacia arriba",
    orbitDown: "Inclinar hacia abajo",
    zoomIn: "Acercar",
    zoomOut: "Alejar",
    reset: "Restablecer vista",
    resetShort: "Restablecer",
    pause: "Pausar rotación",
    resume: "Reanudar rotación",
    pauseShort: "Pausar",
    resumeShort: "Reanudar",
    defaultModel: "modelo 3D",
    canvasHelp: "Usa las flechas para girar, más o menos para acercar o alejar, 0 o Inicio para restablecer la vista",
    canvasHelpRotate: "Usa las flechas para girar, más o menos para acercar o alejar, 0 o Inicio para restablecer la vista, Espacio para pausar o reanudar la rotación",
    announcedOrbitLeft: "Girado a la izquierda",
    announcedOrbitRight: "Girado a la derecha",
    announcedOrbitUp: "Inclinado hacia arriba",
    announcedOrbitDown: "Inclinado hacia abajo",
    announcedZoomIn: "Acercado",
    announcedZoomOut: "Alejado",
    announcedReset: "Vista restablecida",
    announcedPaused: "Rotación automática pausada",
    announcedResumed: "Rotación automática reanudada",
  },
};

export const DEFAULT_ORBIT_STEP = Math.PI / 12; // 15 degrees per press
export const DEFAULT_ZOOM_IN = 0.85;
export const DEFAULT_ZOOM_OUT = 1 / 0.85;
export const DEFAULT_ANNOUNCE_THROTTLE_MS = 350;

export function prefersReducedMotion(win = typeof window !== "undefined" ? window : null) {
  if (!win || typeof win.matchMedia !== "function") return false;
  try {
    return Boolean(win.matchMedia("(prefers-reduced-motion: reduce)").matches);
  } catch {
    return false;
  }
}

export function watchReducedMotion(onChange, win = typeof window !== "undefined" ? window : null) {
  if (!win || typeof win.matchMedia !== "function") {
    return { matches: false, dispose() {} };
  }
  let mql;
  try {
    mql = win.matchMedia("(prefers-reduced-motion: reduce)");
  } catch {
    return { matches: false, dispose() {} };
  }
  const handler = (ev) => {
    const matches = Boolean(ev && typeof ev.matches === "boolean" ? ev.matches : mql.matches);
    if (typeof onChange === "function") onChange(matches);
  };
  if (typeof mql.addEventListener === "function") {
    mql.addEventListener("change", handler);
  } else if (typeof mql.addListener === "function") {
    mql.addListener(handler);
  }
  return {
    get matches() {
      return Boolean(mql.matches);
    },
    dispose() {
      if (typeof mql.removeEventListener === "function") {
        mql.removeEventListener("change", handler);
      } else if (typeof mql.removeListener === "function") {
        mql.removeListener(handler);
      }
    },
  };
}

export function buildCanvasAriaLabel(modelName, opts = {}) {
  const lang = opts.lang === "es" ? "es" : "en";
  const t = STRINGS[lang];
  const name = modelName && String(modelName).trim() ? String(modelName).trim() : t.defaultModel;
  const help = opts.supportsAutoRotate ? t.canvasHelpRotate : t.canvasHelp;
  const prefix = lang === "es" ? `Vista 3D de ${name}` : `3D view of ${name}`;
  return `${prefix}. ${help}.`;
}

export function attachViewportControls(options = {}) {
  const {
    canvas,
    hudContainer = null,
    doc = typeof document !== "undefined" ? document : null,
    win = typeof window !== "undefined" ? window : null,
    lang: optLang,
    modelName: initialModelName = "",
    orbitBy = () => {},
    zoomBy = () => {},
    resetView = () => {},
    supportsAutoRotate = false,
    isAutoRotating = () => false,
    toggleAutoRotate = null,
    onReducedMotionChange = null,
    onKeyDown = null,
    stepAz = DEFAULT_ORBIT_STEP,
    stepEl = DEFAULT_ORBIT_STEP,
    zoomInFactor = DEFAULT_ZOOM_IN,
    zoomOutFactor = DEFAULT_ZOOM_OUT,
    announceThrottleMs = DEFAULT_ANNOUNCE_THROTTLE_MS,
  } = options;

  if (!canvas) {
    throw new Error("attachViewportControls requires a canvas element");
  }

  const detectedLang =
    optLang ||
    (doc && doc.documentElement && doc.documentElement.lang === "es" ? "es" : "en");
  const lang = detectedLang === "es" ? "es" : "en";
  const t = STRINGS[lang];

  let currentModelName = initialModelName;
  let lastAnnounceAt = 0;
  let pendingTimer = null;
  let pendingText = "";

  // Ensure canvas is focusable and carries img role + dynamic aria-label.
  canvas.setAttribute("tabindex", "0");
  canvas.setAttribute("role", "img");

  function updateCanvasLabel(name) {
    currentModelName = name || "";
    canvas.setAttribute(
      "aria-label",
      buildCanvasAriaLabel(currentModelName, { lang, supportsAutoRotate }),
    );
  }
  updateCanvasLabel(currentModelName);

  // Create polite live region for throttled screen-reader feedback.
  let liveRegion = null;
  if (doc && typeof doc.createElement === "function") {
    liveRegion = doc.createElement("div");
    liveRegion.className = "sr vp-live";
    liveRegion.setAttribute("role", "status");
    liveRegion.setAttribute("aria-live", "polite");
    liveRegion.setAttribute("aria-atomic", "true");
  }

  function flushAnnouncement(text) {
    if (!liveRegion || !text) return;
    // Clear then set so repeated identical actions still announce cleanly.
    liveRegion.textContent = "";
    liveRegion.textContent = text;
    lastAnnounceAt = Date.now();
  }

  function announce(text, immediate = false) {
    if (!liveRegion || !text) return;
    if (pendingTimer !== null) {
      clearTimeout(pendingTimer);
      pendingTimer = null;
    }
    const now = Date.now();
    if (immediate || announceThrottleMs <= 0 || now - lastAnnounceAt >= announceThrottleMs) {
      pendingText = "";
      flushAnnouncement(text);
    } else {
      pendingText = text;
      const wait = Math.max(0, announceThrottleMs - (now - lastAnnounceAt));
      pendingTimer = setTimeout(() => {
        pendingTimer = null;
        if (pendingText) {
          const msg = pendingText;
          pendingText = "";
          flushAnnouncement(msg);
        }
      }, wait);
    }
  }

  // Action helpers shared by keyboard and single-pointer HUD buttons.
  function doOrbit(dAz, dEl, msg) {
    orbitBy(dAz, dEl);
    announce(msg, false);
  }
  function doZoom(factor, msg) {
    zoomBy(factor);
    announce(msg, false);
  }
  function doReset() {
    resetView();
    announce(t.announcedReset, true);
  }

  let rotateBtn = null;
  function setAutoRotateState(rotating) {
    if (!rotateBtn) return;
    const isRotating = Boolean(rotating);
    // aria-pressed="true" indicates rotation is paused (matching Pause toggle).
    rotateBtn.setAttribute("aria-pressed", String(!isRotating));
    rotateBtn.setAttribute("aria-label", isRotating ? t.pause : t.resume);
    rotateBtn.textContent = isRotating ? t.pauseShort : t.resumeShort;
  }

  function doToggleRotate() {
    if (!supportsAutoRotate || typeof toggleAutoRotate !== "function") return;
    const next = toggleAutoRotate();
    const rotating = typeof next === "boolean" ? next : Boolean(isAutoRotating());
    setAutoRotateState(rotating);
    announce(rotating ? t.announcedResumed : t.announcedPaused, true);
  }

  // Build compact single-pointer HUD toolbar with native <button type="button">.
  let hudEl = null;
  if (doc && typeof doc.createElement === "function") {
    hudEl = doc.createElement("div");
    hudEl.className = "vp-hud";
    hudEl.setAttribute("role", "toolbar");
    hudEl.setAttribute("aria-label", t.toolbarLabel);

    const buttons = [
      { action: "orbit-left", text: "←", label: t.orbitLeft, onClick: () => doOrbit(-stepAz, 0, t.announcedOrbitLeft) },
      { action: "orbit-right", text: "→", label: t.orbitRight, onClick: () => doOrbit(stepAz, 0, t.announcedOrbitRight) },
      { action: "orbit-up", text: "↑", label: t.orbitUp, onClick: () => doOrbit(0, stepEl, t.announcedOrbitUp) },
      { action: "orbit-down", text: "↓", label: t.orbitDown, onClick: () => doOrbit(0, -stepEl, t.announcedOrbitDown) },
      { action: "zoom-in", text: "+", label: t.zoomIn, onClick: () => doZoom(zoomInFactor, t.announcedZoomIn) },
      { action: "zoom-out", text: "−", label: t.zoomOut, onClick: () => doZoom(zoomOutFactor, t.announcedZoomOut) },
      { action: "reset", text: t.resetShort, label: t.reset, onClick: doReset },
    ];

    for (const def of buttons) {
      const btn = doc.createElement("button");
      btn.type = "button";
      btn.className = "vp-btn";
      btn.dataset.vpAction = def.action;
      btn.setAttribute("aria-label", def.label);
      btn.title = def.label;
      btn.textContent = def.text;
      btn.addEventListener("click", def.onClick);
      hudEl.appendChild(btn);
    }

    if (supportsAutoRotate) {
      rotateBtn = doc.createElement("button");
      rotateBtn.type = "button";
      rotateBtn.className = "vp-btn vp-btn-rotate";
      rotateBtn.dataset.vpAction = "toggle-rotate";
      rotateBtn.addEventListener("click", doToggleRotate);
      setAutoRotateState(Boolean(isAutoRotating()));
      hudEl.appendChild(rotateBtn);
    }

    if (liveRegion) {
      hudEl.appendChild(liveRegion);
    }

    if (hudContainer) {
      hudContainer.appendChild(hudEl);
    } else if (canvas.parentNode) {
      canvas.parentNode.insertBefore(hudEl, canvas.nextSibling);
    }
  }

  // Canvas-scoped keyboard handler.
  function handleKeyDown(ev) {
    if (ev.ctrlKey || ev.metaKey || ev.altKey) return;
    if (typeof onKeyDown === "function" && onKeyDown(ev) === true) {
      ev.preventDefault();
      return;
    }
    switch (ev.key) {
      case "ArrowLeft":
        doOrbit(-stepAz, 0, t.announcedOrbitLeft);
        break;
      case "ArrowRight":
        doOrbit(stepAz, 0, t.announcedOrbitRight);
        break;
      case "ArrowUp":
        doOrbit(0, stepEl, t.announcedOrbitUp);
        break;
      case "ArrowDown":
        doOrbit(0, -stepEl, t.announcedOrbitDown);
        break;
      case "+":
      case "=":
        doZoom(zoomInFactor, t.announcedZoomIn);
        break;
      case "-":
      case "_":
        doZoom(zoomOutFactor, t.announcedZoomOut);
        break;
      case "0":
      case "Home":
        doReset();
        break;
      case " ":
      case "Spacebar":
        if (!supportsAutoRotate) return;
        doToggleRotate();
        break;
      default:
        return;
    }
    ev.preventDefault();
  }

  canvas.addEventListener("keydown", handleKeyDown);

  // Watch prefers-reduced-motion changes.
  const motionWatcher = watchReducedMotion((matches) => {
    if (typeof onReducedMotionChange === "function") {
      onReducedMotionChange(matches);
    }
  }, win);

  return {
    setModelName: updateCanvasLabel,
    setAutoRotateState,
    announce,
    isReducedMotion: () => motionWatcher.matches,
    hudElement: hudEl,
    dispose() {
      canvas.removeEventListener("keydown", handleKeyDown);
      motionWatcher.dispose();
      if (pendingTimer !== null) {
        clearTimeout(pendingTimer);
        pendingTimer = null;
      }
      if (hudEl && hudEl.parentNode) {
        hudEl.parentNode.removeChild(hudEl);
      }
    },
  };
}

export const CardisViewportControls = {
  DEFAULT_ORBIT_STEP,
  DEFAULT_ZOOM_IN,
  DEFAULT_ZOOM_OUT,
  prefersReducedMotion,
  watchReducedMotion,
  buildCanvasAriaLabel,
  attachViewportControls,
};

if (typeof window !== "undefined") {
  window.CardisViewportControls = CardisViewportControls;
}
