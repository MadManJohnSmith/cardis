/* Accessible client-side Export modal dialog controller for CARDIS viewer.
   Handles format selection (STL, OBJ, GLB, glTF), scope selection
   (Entire model vs Visible only), live triangle/scope summary, zero-triangle
   guard, active exporting state, and keyboard accessibility (Escape, focus trap). */

import { baseExportName, exportSceneToBytes } from "./export.js";
import { formatNumber, t } from "./i18n.js";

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
  const tris = t(
    scene.triangleCount === 1 ? "export.triangles.one" : "export.triangles.many",
    { count: formatNumber(scene.triangleCount) },
  );
  if (scene.unitKind === "instance") {
    return t("export.scope.instances", {
      tris,
      included: formatNumber(scene.includedCount),
      total: formatNumber(scene.totalCount),
    });
  }
  if (scene.unitKind === "body") {
    return t("export.scope.bodies", {
      tris,
      included: formatNumber(scene.includedCount),
      total: formatNumber(scene.totalCount),
    });
  }
  return t(scene.scope === "visible" ? "export.scope.visible" : "export.scope.entire", { tris });
}

/**
 * Creates the Export modal dialog controller.
 *
 * @param {Object} opts
 * @param {HTMLElement|null} opts.modal
 * @param {HTMLElement|null} opts.triggerBtn
 * @param {(scope: "entire"|"visible") => ReturnType<import("./export.js").collectExportScene>|null} opts.collectScene
 * @param {(blob: Blob, filename: string) => void} [opts.triggerDownload]
 */
export function createExportDialog({
  modal,
  triggerBtn,
  collectScene,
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
  const formatInputs = Array.from(modal.querySelectorAll('input[name="export-format"]'));
  const scopeInputs = Array.from(modal.querySelectorAll('input[name="export-scope"]'));

  let busy = false;
  let lastTrigger = triggerBtn || null;

  function selectedFormat() {
    const checked = formatInputs.find((i) => i.checked);
    return checked ? checked.value : "glb";
  }

  function selectedScope() {
    const checked = scopeInputs.find((i) => i.checked);
    return checked ? checked.value : "entire";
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
          : t("export.triangles.many", { count: formatNumber(0) });
      }
      setError(
        scope === "visible"
          ? t("export.noVisibleTriangles")
          : t("export.noExportableTriangles"),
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

  function open(invoker = null) {
    if (invoker) lastTrigger = invoker;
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
    const scene = collectScene ? collectScene(scope) : null;

    if (!scene || scene.triangleCount <= 0) {
      refresh();
      return;
    }

    setBusy(true);
    setError("");
    setStatusText(t("export.exporting"));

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
      setError(t("export.failed", { error: err && err.message ? err.message : String(err) }));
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
