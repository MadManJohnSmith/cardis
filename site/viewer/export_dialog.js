/* Accessible client-side Export modal dialog controller for CARDIS viewer.
   Handles format selection (STL, OBJ, GLB, glTF), scope selection
   (Entire model vs Visible only), live triangle/scope summary, zero-triangle
   guard, active exporting state, and keyboard accessibility (Escape, focus trap). */

import {
  baseExportName,
  defaultExportUnitForFormat,
  exportSceneToBytes,
} from "./export.js";
import { normalizeUnit } from "./measure.js";

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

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
    scene.scope === "visible"
      ? "visible only"
      : scene.scope === "selected"
        ? "selected only"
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
 */
export function createExportDialog({
  modal,
  triggerBtn,
  collectScene,
  hasSelection = null,
  triggerDownload = defaultTriggerDownload,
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
  const unitSelect = modal.querySelector("#export-unit");
  const scopeHintEl = modal.querySelector("#export-scope-hint");
  const formatInputs = Array.from(modal.querySelectorAll('input[name="export-format"]'));
  const scopeInputs = Array.from(modal.querySelectorAll('input[name="export-scope"]'));
  const selectedScopeInput = scopeInputs.find((i) => i.value === "selected") || null;

  let busy = false;
  let lastTrigger = triggerBtn || null;
  let unitManuallyOverridden = false;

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

  function setExportUnitValue(unit) {
    if (!unitSelect) return;
    unitSelect.value = normalizeUnit(unit);
  }

  function canUseSelectedScope() {
    if (typeof hasSelection === "function") {
      return Boolean(hasSelection());
    }
    if (!collectScene) return false;
    const probe = collectScene("selected");
    return Boolean(probe && probe.triangleCount > 0);
  }

  function syncSelectedScopeAvailability() {
    if (!selectedScopeInput) return;
    const available = canUseSelectedScope();
    selectedScopeInput.disabled = busy || !available;
    const labelEl =
      typeof selectedScopeInput.closest === "function"
        ? selectedScopeInput.closest(".export-scope-option")
        : null;
    if (labelEl && labelEl.classList) {
      labelEl.classList.toggle("is-disabled", !available);
    }
    if (!available && selectedScopeInput.checked) {
      const entireInput = scopeInputs.find((i) => i.value === "entire");
      if (entireInput) entireInput.checked = true;
    }
    if (scopeHintEl) {
      scopeHintEl.textContent = available
        ? ""
        : "Select a part or body to enable Selected only.";
      scopeHintEl.hidden = available;
    }
  }

  function isOpen() {
    return !modal.hidden;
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
    if (closeBtn) closeBtn.disabled = busy;
    if (cancelBtn) cancelBtn.disabled = busy;
    if (confirmBtn) confirmBtn.disabled = busy;
    modal.setAttribute("aria-busy", busy ? "true" : "false");
    if (!busy) {
      syncSelectedScopeAvailability();
    }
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
        scope === "visible"
          ? "No visible triangles to export. Show at least one part or switch to Entire model."
          : scope === "selected"
            ? "No selected triangles to export. Select a part or switch to Entire model."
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

  function open(invoker = null, opts = {}) {
    if (invoker) lastTrigger = invoker;
    unitManuallyOverridden = false;
    setExportUnitValue(
      opts && opts.unit ? opts.unit : defaultExportUnitForFormat(selectedFormat()),
    );
    if (opts && opts.scope) {
      const target = scopeInputs.find((i) => i.value === opts.scope);
      if (target) target.checked = true;
    }
    modal.hidden = false;
    setStatusText("");
    setError("");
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
    modal.hidden = true;
    setStatusText("");
    setError("");
    if (lastTrigger && typeof lastTrigger.focus === "function") {
      lastTrigger.focus();
    }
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
      if (!unitManuallyOverridden) {
        setExportUnitValue(defaultExportUnitForFormat(selectedFormat()));
      }
      setError("");
      refresh();
    });
  }
  if (unitSelect) {
    unitSelect.addEventListener("change", () => {
      unitManuallyOverridden = true;
      setError("");
    });
  }
  if (closeBtn) closeBtn.addEventListener("click", close);
  if (cancelBtn) cancelBtn.addEventListener("click", close);
  if (confirmBtn) confirmBtn.addEventListener("click", onConfirm);

  // Backdrop click closes the modal
  modal.addEventListener("click", (ev) => {
    if (ev.target === modal) close();
  });

  // Keyboard handling: Escape to close, Tab/Shift+Tab focus trap
  modal.addEventListener("keydown", (ev) => {
    if (!isOpen()) return;
    if (ev.key === "Escape") {
      ev.preventDefault();
      ev.stopPropagation();
      close();
      return;
    }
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
