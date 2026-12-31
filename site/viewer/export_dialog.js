/* Accessible client-side Export modal dialog controller for CARDIS viewer.
   Handles format selection (STL, OBJ, GLB, glTF), scope selection
   (Entire model vs Visible only), live triangle/scope summary, zero-triangle
   guard, active exporting state, and keyboard accessibility (Escape, focus trap). */

import {
  baseExportName,
  exportSceneToBytesAsync,
  isExportAbortError,
} from "./export.js";

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Returns true if a click event landed on a native <dialog>'s ::backdrop
 * outside its content bounding box.
 * @param {HTMLDialogElement} dialog
 * @param {MouseEvent} ev
 * @returns {boolean}
 */
function isBackdropClick(dialog, ev) {
  if (ev.target !== dialog) return false;
  if (typeof dialog.getBoundingClientRect !== "function") return true;
  const rect = dialog.getBoundingClientRect();
  if (rect.width === 0 && rect.height === 0) return true;
  return (
    ev.clientX < rect.left ||
    ev.clientX > rect.right ||
    ev.clientY < rect.top ||
    ev.clientY > rect.bottom
  );
}

/**
 * Yields to the browser so the active "Exporting…" state paints before
 * serialization runs on large assemblies.
 * @returns {Promise<void>}
 */
function nextPaint() {
  return new Promise((resolve) => {
    if (typeof requestAnimationFrame === "function") {
      requestAnimationFrame(() => setTimeout(resolve, 0));
    } else {
      setTimeout(resolve, 0);
    }
  });
}

/**
 * Formats the scope summary phrase in English (i18n.js rewrites it on es/viewer.html).
 * @param {ReturnType<import("./export.js").collectExportScene>} scene
 * @returns {string}
 */
export function formatScopeSummary(scene) {
  const tris = `${scene.triangleCount.toLocaleString("en")} triangle${scene.triangleCount === 1 ? "" : "s"}`;
  if (scene.unitKind === "instance") {
    return `${tris} · ${scene.includedCount.toLocaleString("en")} of ${scene.totalCount.toLocaleString("en")} instances`;
  }
  if (scene.unitKind === "body") {
    return `${tris} · ${scene.includedCount.toLocaleString("en")} of ${scene.totalCount.toLocaleString("en")} bodies`;
  }
  const scopeLabel = scene.scope === "visible" ? "visible only" : "entire model";
  return `${tris} · ${scopeLabel}`;
}

/**
 * Creates the Export modal dialog controller.
 *
 * @param {Object} opts
 * @param {HTMLDialogElement|null} opts.modal
 * @param {HTMLElement|null} opts.triggerBtn
 * @param {(scope: "entire"|"visible") => ReturnType<import("./export.js").collectExportScene>|null} opts.collectScene
 * @param {(blob: Blob, filename: string) => void} [opts.triggerDownload]
 * @param {(scene: any, format: string, options?: { signal?: AbortSignal }) => Promise<{ bytes: Uint8Array, mime: string, extension: string }> | { bytes: Uint8Array, mime: string, extension: string }} [opts.exportScene]
 */
export function createExportDialog({
  modal,
  triggerBtn,
  collectScene,
  triggerDownload = defaultTriggerDownload,
  exportScene = exportSceneToBytesAsync,
}) {
  if (!modal) {
    return {
      isOpen: () => false,
      open: () => {},
      close: () => {},
      refresh: () => {},
    };
  }

  const card = modal.querySelector(".export-dialog-card");
  const closeBtn = modal.querySelector("#export-close");
  const cancelBtn = modal.querySelector("#export-cancel");
  const confirmBtn = modal.querySelector("#export-confirm");
  const summaryEl = modal.querySelector("#export-summary");
  const errorEl = modal.querySelector("#export-error");
  const statusEl = modal.querySelector("#export-status");
  const formatInputs = Array.from(modal.querySelectorAll('input[name="export-format"]'));
  const scopeInputs = Array.from(modal.querySelectorAll('input[name="export-scope"]'));

  let busy = false;
  let hasExportError = false;
  let activeAbortController = null;
  let lastTrigger = triggerBtn || null;
  let pendingFocusRestore = false;

  function selectedFormat() {
    const checked = formatInputs.find((i) => i.checked);
    return checked ? checked.value : "glb";
  }

  function selectedScope() {
    const checked = scopeInputs.find((i) => i.checked);
    return checked ? checked.value : "entire";
  }

  function isOpen() {
    return Boolean(modal.open);
  }

  function setError(msg) {
    if (!errorEl) return;
    errorEl.textContent = msg || "";
    errorEl.hidden = !msg;
  }

  function setStatusText(msg) {
    if (!statusEl) return;
    statusEl.textContent = msg || "";
    statusEl.hidden = !msg;
  }

  function setBusy(nextBusy) {
    busy = !!nextBusy;
    for (const input of [...formatInputs, ...scopeInputs]) {
      input.disabled = busy;
    }
    if (closeBtn) closeBtn.disabled = busy;
    // Keep Cancel enabled while busy so large exports can be cancelled mid-flight.
    if (cancelBtn) cancelBtn.disabled = false;
    if (confirmBtn) confirmBtn.disabled = busy;
    modal.setAttribute("aria-busy", busy ? "true" : "false");
  }

  function refresh() {
    if (!isOpen()) return;
    const scope = selectedScope();
    const scene = collectScene ? collectScene(scope) : null;

    if (!scene || scene.triangleCount <= 0) {
      hasExportError = false;
      if (summaryEl) {
        summaryEl.textContent = scene
          ? formatScopeSummary(scene)
          : "0 triangles";
      }
      setError(
        scope === "visible"
          ? "No visible triangles to export. Show at least one part or switch to Entire model."
          : "No exportable triangles are currently loaded.",
      );
      if (confirmBtn) confirmBtn.disabled = true;
      return;
    }

    if (summaryEl) {
      summaryEl.textContent = formatScopeSummary(scene);
    }
    if (!hasExportError) {
      setError("");
    }
    if (confirmBtn) confirmBtn.disabled = busy;
  }

  function finalizeClose() {
    hasExportError = false;
    setStatusText("");
    setError("");
    if (pendingFocusRestore) {
      pendingFocusRestore = false;
      if (lastTrigger && typeof lastTrigger.focus === "function") {
        lastTrigger.focus();
      }
    }
  }

  function open(invoker = null) {
    if (invoker) lastTrigger = invoker;
    hasExportError = false;
    pendingFocusRestore = true;
    setStatusText("");
    setError("");
    if (!isOpen()) {
      if (typeof modal.showModal === "function") {
        modal.showModal();
      } else {
        modal.open = true;
      }
    }
    refresh();
    // Move focus to the checked format radio or close button for keyboard navigation
    const focusTarget =
      formatInputs.find((i) => i.checked) ||
      closeBtn ||
      confirmBtn;
    if (focusTarget && typeof focusTarget.focus === "function") {
      focusTarget.focus();
    }
  }

  function close() {
    if (busy || !isOpen()) return;
    if (typeof modal.close === "function") {
      modal.close();
    } else {
      modal.open = false;
      finalizeClose();
    }
  }

  function cancelOrClose() {
    if (busy) {
      if (activeAbortController && !activeAbortController.signal.aborted) {
        setStatusText("Cancelling…");
        activeAbortController.abort();
      }
      return;
    }
    close();
  }

  async function onConfirm() {
    if (busy) return;
    const scope = selectedScope();
    const format = selectedFormat();
    const scene = collectScene ? collectScene(scope) : null;

    if (!scene || scene.triangleCount <= 0) {
      refresh();
      return;
    }

    const controller = typeof AbortController === "function" ? new AbortController() : null;
    activeAbortController = controller;
    hasExportError = false;
    setBusy(true);
    setError("");
    setStatusText("Exporting…");

    try {
      await nextPaint();
      if (controller && controller.signal.aborted) {
        const abortErr = new Error("Export cancelled");
        abortErr.name = "AbortError";
        throw abortErr;
      }
      const { bytes, mime, extension } = await exportScene(scene, format, {
        signal: controller ? controller.signal : undefined,
      });
      if (controller && controller.signal.aborted) {
        const abortErr = new Error("Export cancelled");
        abortErr.name = "AbortError";
        throw abortErr;
      }
      const filename = `${baseExportName(scene.name)}.${extension}`;
      const blob = new Blob([bytes], { type: mime });
      triggerDownload(blob, filename);
      activeAbortController = null;
      setBusy(false);
      close();
    } catch (err) {
      activeAbortController = null;
      setBusy(false);
      setStatusText("");
      if (isExportAbortError(err)) {
        hasExportError = false;
        setError("");
        return;
      }
      hasExportError = true;
      setError(`Export failed: ${err && err.message ? err.message : String(err)}`);
    }
  }

  // Event listeners
  for (const input of scopeInputs) {
    input.addEventListener("change", () => {
      hasExportError = false;
      setError("");
      refresh();
    });
  }
  for (const input of formatInputs) {
    input.addEventListener("change", () => {
      hasExportError = false;
      setError("");
      refresh();
    });
  }
  if (closeBtn) closeBtn.addEventListener("click", close);
  if (cancelBtn) cancelBtn.addEventListener("click", cancelOrClose);
  if (confirmBtn) confirmBtn.addEventListener("click", onConfirm);

  // Intercept native Escape cancel while serialization is busy
  modal.addEventListener("cancel", (ev) => {
    if (busy) {
      ev.preventDefault();
    }
  });

  // Clean up state and restore focus whenever the native dialog closes
  modal.addEventListener("close", () => {
    finalizeClose();
  });

  // Backdrop click closes the modal when not busy
  modal.addEventListener("click", (ev) => {
    if (isBackdropClick(modal, ev)) close();
  });

  // Keep Tab/Shift+Tab cycling strictly inside the dialog
  modal.addEventListener("keydown", (ev) => {
    if (!isOpen()) return;
    if (ev.key === "Tab") {
      const container = card || modal;
      const focusable = Array.from(container.querySelectorAll(FOCUSABLE_SELECTOR)).filter(
        (el) => !el.hidden && el.offsetParent !== null,
      );
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (ev.shiftKey) {
        if (document.activeElement === first || !container.contains(document.activeElement)) {
          ev.preventDefault();
          last.focus();
        }
      } else if (document.activeElement === last || !container.contains(document.activeElement)) {
        ev.preventDefault();
        first.focus();
      }
    }
  });

  return { isOpen, open, close, refresh };
}

function defaultTriggerDownload(blob, filename) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
