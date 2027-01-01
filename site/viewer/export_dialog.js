/* Accessible client-side Export modal dialog controller for CARDIS viewer.
   Handles format selection (STL, OBJ, GLB, glTF), scope selection
   (Entire model vs Visible only), live triangle/scope summary, zero-triangle
   guard, active exporting state, and keyboard accessibility (Escape, focus trap). */

import {
  baseExportName,
  defaultExportUnitForFormat,
  exportSceneToBytes,
} from "./export.js";
import { normalizeUnit } from "./mass_properties.js";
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
  const scopeLabel =
    scene.scope === "selected"
      ? "selected only"
      : scene.scope === "visible"
        ? "visible only"
        : "entire model";
  return `${tris} · ${scopeLabel}`;
}

/**
 * Creates the Export modal dialog controller.
 *
 * @param {Object} opts
 * @param {HTMLElement|null} opts.modal
 * @param {HTMLElement|null} opts.triggerBtn
 * @param {(scope: "entire"|"visible"|"selected") => ReturnType<import("./export.js").collectExportScene>|null} opts.collectScene
 * @param {() => boolean} [opts.hasSelection]
 * @param {(blob: Blob, filename: string) => void} [opts.triggerDownload]
 * @param {ReturnType<import("./overlay_controller.js").createOverlayController>|null} [opts.overlayController]
 * @param {string} [opts.dialogId="export"]
 */
export function createExportDialog({
  modal,
  triggerBtn,
  collectScene,
  hasSelection = null,
  triggerDownload = defaultTriggerDownload,
  overlayController = null,
  dialogId = "export",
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
  const unitSelect = modal.querySelector("#export-unit");
  const scopeHintEl = modal.querySelector("#export-scope-hint");
  const formatInputs = Array.from(modal.querySelectorAll('input[name="export-format"]'));
  const scopeInputs = Array.from(modal.querySelectorAll('input[name="export-scope"]'));
  const selectedScopeInput = scopeInputs.find((i) => i.value === "selected") || null;
  const entireScopeInput = scopeInputs.find((i) => i.value === "entire") || scopeInputs[0] || null;

  let busy = false;
  let unitManuallyOverridden = false;
  let pendingInitialScope = null;

  function selectedFormat() {
    const checked = formatInputs.find((i) => i.checked);
    return checked ? checked.value : "glb";
  }

  function selectedScope() {
    const checked = scopeInputs.find((i) => i.checked);
    return checked ? checked.value : "entire";
  }

  function selectedUnit() {
    if (unitSelect && unitSelect.value) {
      return normalizeUnit(unitSelect.value);
    }
    return defaultExportUnitForFormat(selectedFormat());
  }

  function setUnitForFormat(format, force = false) {
    if (!unitSelect) return;
    if (!force && unitManuallyOverridden) return;
    unitSelect.value = defaultExportUnitForFormat(format);
  }

  function selectionAvailable() {
    if (typeof hasSelection === "function") {
      return Boolean(hasSelection());
    }
    if (!selectedScopeInput) return false;
    const probe = collectScene ? collectScene("selected") : null;
    return Boolean(probe && probe.triangleCount > 0);
  }

  function syncSelectedScopeAvailability() {
    if (!selectedScopeInput) return;
    const available = selectionAvailable();
    selectedScopeInput.disabled = busy || !available;
    const label = selectedScopeInput.closest ? selectedScopeInput.closest("label") : null;
    if (label && label.classList) {
      label.classList.toggle("is-disabled", !available);
    }
    if (scopeHintEl) {
      scopeHintEl.textContent = available
        ? ""
        : "Select a part or body first to enable Selected only.";
      scopeHintEl.hidden = available;
    }
    if (!available && selectedScopeInput.checked && entireScopeInput) {
      selectedScopeInput.checked = false;
      entireScopeInput.checked = true;
    }
  }

  function setScopeValue(scope) {
    if (!scope) return;
    const target = scopeInputs.find((i) => i.value === scope);
    if (!target || target.disabled) return;
    for (const input of scopeInputs) {
      input.checked = input === target;
    }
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
    if (!statusEl) return;
    statusEl.textContent = msg || "";
    statusEl.hidden = !msg;
  }

  function setBusy(nextBusy) {
    busy = !!nextBusy;
    for (const input of [...formatInputs, ...scopeInputs]) {
      input.disabled = busy;
    }
    if (unitSelect) unitSelect.disabled = busy;
    if (!busy) {
      syncSelectedScopeAvailability();
    }
    if (closeBtn) closeBtn.disabled = busy;
    if (cancelBtn) cancelBtn.disabled = busy;
    if (confirmBtn) confirmBtn.disabled = busy;
    modal.setAttribute("aria-busy", busy ? "true" : "false");
  }

  function refresh() {
    if (!isOpen()) return;
    syncSelectedScopeAvailability();
    const scope = selectedScope();
    const scene = collectScene ? collectScene(scope) : null;

    if (!scene || scene.triangleCount <= 0) {
      if (summaryEl) {
        summaryEl.textContent = scene
          ? formatScopeSummary(scene)
          : "0 triangles";
      }
      setError(
        scope === "selected"
          ? "No exportable triangles in the current selection. Select a part or switch to Entire model."
          : scope === "visible"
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
      unitManuallyOverridden = false;
      setUnitForFormat(selectedFormat(), true);
      syncSelectedScopeAvailability();
      if (pendingInitialScope) {
        setScopeValue(pendingInitialScope);
        pendingInitialScope = null;
      }
      setStatusText("");
      setError("");
    },
    onOpen: () => {
      refresh();
    },
    onClose: () => {
      pendingInitialScope = null;
      setStatusText("");
      setError("");
    },
  });

  function open(invoker = null, opts = {}) {
    pendingInitialScope = opts && opts.scope ? opts.scope : null;
    controller.openDialog(dialogId, invoker || triggerBtn || null);
  }

  function close() {
    controller.closeDialog(dialogId);
  }

  async function onConfirm() {
    if (busy) return;
    const scope = selectedScope();
    const format = selectedFormat();
    const unit = selectedUnit();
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
      const { bytes, mime, extension } = exportSceneToBytes(scene, format, { unit });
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
      setUnitForFormat(selectedFormat(), false);
      setError("");
      refresh();
    });
  }
  if (unitSelect) {
    unitSelect.addEventListener("change", () => {
      unitManuallyOverridden = true;
      setError("");
      refresh();
    });
  }
  if (closeBtn) closeBtn.addEventListener("click", close);
  if (cancelBtn) cancelBtn.addEventListener("click", close);
  if (confirmBtn) confirmBtn.addEventListener("click", onConfirm);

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
