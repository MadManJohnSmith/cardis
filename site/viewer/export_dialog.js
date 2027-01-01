/* Accessible client-side Export modal dialog controller for CARDIS viewer.
   Handles format selection (STL, OBJ, GLB, glTF), scope selection
   (Entire model vs Visible only), live triangle/scope summary, zero-triangle
   guard, active exporting state, and keyboard accessibility (Escape, focus trap). */

import { baseExportName, exportSceneToBytes } from "./export.js";
import { createOverlayController } from "./overlay_controller.js";

/**
 * Yields to the browser so the active "Exporting…" state paints before
 * synchronous serialization runs on large assemblies.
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
 * @param {HTMLElement|null} opts.modal
 * @param {HTMLElement|null} opts.triggerBtn
 * @param {(scope: "entire"|"visible") => ReturnType<import("./export.js").collectExportScene>|null} opts.collectScene
 * @param {(blob: Blob, filename: string) => void} [opts.triggerDownload]
 * @param {ReturnType<import("./overlay_controller.js").createOverlayController>|null} [opts.overlayController]
 * @param {string} [opts.dialogId="export"]
 * @param {(message: string, options?: Object) => void} [opts.announceStatus]
 */
export function createExportDialog({
  modal,
  triggerBtn,
  collectScene,
  triggerDownload = defaultTriggerDownload,
  overlayController = null,
  dialogId = "export",
  announceStatus = defaultAnnounceStatus,
}) {
  if (!modal) {
    return {
      isOpen: () => false,
      open: () => {},
      close: () => {},
      refresh: () => {},
    };
  }

  const controller = overlayController || createOverlayController();
  const closeBtn = modal.querySelector("#export-close");
  const cancelBtn = modal.querySelector("#export-cancel");
  const confirmBtn = modal.querySelector("#export-confirm");
  const summaryEl = modal.querySelector("#export-summary");
  const errorEl = modal.querySelector("#export-error");
  const statusEl = modal.querySelector("#export-status");
  const formatInputs = Array.from(modal.querySelectorAll('input[name="export-format"]'));
  const scopeInputs = Array.from(modal.querySelectorAll('input[name="export-scope"]'));

  let busy = false;

  function selectedFormat() {
    const checked = formatInputs.find((i) => i.checked);
    return checked ? checked.value : "glb";
  }

  function selectedScope() {
    const checked = scopeInputs.find((i) => i.checked);
    return checked ? checked.value : "entire";
  }

  function isOpen() {
    return controller.isDialogOpen(dialogId);
  }

  function setError(msg) {
    if (!errorEl) return;
    errorEl.textContent = msg || "";
    errorEl.hidden = !msg;
  }

  function setStatusText(msg) {
    const text = msg == null ? "" : String(msg).trim();
    if (statusEl) {
      statusEl.textContent = msg || "";
      statusEl.hidden = !msg;
    }
    if (text && typeof announceStatus === "function") {
      announceStatus(text);
    }
  }

  function setBusy(nextBusy) {
    busy = !!nextBusy;
    for (const input of [...formatInputs, ...scopeInputs]) {
      input.disabled = busy;
    }
    if (closeBtn) closeBtn.disabled = busy;
    if (cancelBtn) cancelBtn.disabled = busy;
    if (confirmBtn) confirmBtn.disabled = busy;
    modal.setAttribute("aria-busy", busy ? "true" : "false");
  }

  function refresh() {
    if (!isOpen()) return;
    const scope = selectedScope();
    const scene = collectScene ? collectScene(scope) : null;

    if (!scene || scene.triangleCount <= 0) {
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
    setError("");
    if (confirmBtn) confirmBtn.disabled = busy;
  }

  controller.registerDialog(dialogId, {
    element: modal,
    defaultTrigger: triggerBtn || null,
    isBusy: () => busy,
    getInitialFocus: () =>
      formatInputs.find((i) => i.checked) ||
      closeBtn ||
      confirmBtn,
    onBeforeOpen: () => {
      setStatusText("");
      setError("");
    },
    onOpen: () => {
      refresh();
    },
    onClose: () => {
      setStatusText("");
      setError("");
    },
  });

  function open(invoker = null) {
    controller.openDialog(dialogId, invoker || triggerBtn || null);
  }

  function close() {
    controller.closeDialog(dialogId);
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

    setBusy(true);
    setError("");
    setStatusText("Exporting…");

    try {
      await nextPaint();
      const { bytes, mime, extension } = exportSceneToBytes(scene, format);
      const filename = `${baseExportName(scene.name)}.${extension}`;
      const blob = new Blob([bytes], { type: mime });
      triggerDownload(blob, filename);
      setBusy(false);
      close();
    } catch (err) {
      setBusy(false);
      setStatusText("");
      setError(`Export failed: ${err && err.message ? err.message : String(err)}`);
      refresh();
    }
  }

  // Event listeners
  for (const input of scopeInputs) {
    input.addEventListener("change", refresh);
  }
  for (const input of formatInputs) {
    input.addEventListener("change", () => {
      setError("");
      refresh();
    });
  }
  if (closeBtn) closeBtn.addEventListener("click", close);
  if (cancelBtn) cancelBtn.addEventListener("click", close);
  if (confirmBtn) confirmBtn.addEventListener("click", onConfirm);

  return { isOpen, open, close, refresh };
}

function defaultAnnounceStatus(message, options) {
  if (
    typeof window !== "undefined" &&
    window.CARDIS &&
    typeof window.CARDIS.announceStatus === "function"
  ) {
    window.CARDIS.announceStatus(message, options);
  }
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
