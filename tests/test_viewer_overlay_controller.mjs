/* Unit & contract tests for site/viewer/overlay_controller.js and unified viewer dialogs.
   Zero-dependency ES module. Run via: node --test tests/test_viewer_overlay_controller.mjs */

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  computePopoverPosition,
  createOverlayController,
  getFocusableElements,
} from "../site/viewer/overlay_controller.js";

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel) => fs.readFileSync(path.join(REPO_ROOT, rel), "utf8");

/** Minimal DOM mock supporting event listeners, attributes, focus, and optional showModal(). */
function createMockDom() {
  const docListeners = new Map();
  const winListeners = new Map();

  const mockDocument = {
    activeElement: null,
    documentElement: { clientWidth: 1280, clientHeight: 800 },
    addEventListener(type, fn) {
      if (!docListeners.has(type)) docListeners.set(type, new Set());
      docListeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      docListeners.get(type)?.delete(fn);
    },
    dispatchEvent(ev) {
      for (const fn of [...(docListeners.get(ev.type) || [])]) fn(ev);
    },
  };

  const mockWindow = {
    innerWidth: 1280,
    innerHeight: 800,
    addEventListener(type, fn) {
      if (!winListeners.has(type)) winListeners.set(type, new Set());
      winListeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      winListeners.get(type)?.delete(fn);
    },
    dispatchEvent(ev) {
      for (const fn of [...(winListeners.get(ev.type) || [])]) fn(ev);
    },
  };

  function makeElement(tag, { id = "", type = "", name = "", checked = false, disabled = false, hidden = false, rect = null } = {}) {
    const listeners = new Map();
    const attrs = new Map();
    const children = [];
    const el = {
      tagName: tag.toUpperCase(),
      id,
      type,
      name,
      checked,
      disabled,
      hidden,
      parentElement: null,
      offsetParent: null,
      style: {},
      children,
      addEventListener(evType, fn) {
        if (!listeners.has(evType)) listeners.set(evType, new Set());
        listeners.get(evType).add(fn);
      },
      removeEventListener(evType, fn) {
        listeners.get(evType)?.delete(fn);
      },
      dispatchEvent(ev) {
        if (!ev.target) ev.target = el;
        for (const fn of [...(listeners.get(ev.type) || [])]) fn(ev);
        return !ev.defaultPrevented;
      },
      setAttribute(k, v) {
        attrs.set(k, String(v));
      },
      getAttribute(k) {
        return attrs.has(k) ? attrs.get(k) : null;
      },
      removeAttribute(k) {
        attrs.delete(k);
      },
      focus() {
        mockDocument.activeElement = el;
      },
      contains(other) {
        if (other === el) return true;
        return children.some((c) => c.contains(other));
      },
      appendChild(child) {
        child.parentElement = el;
        children.push(child);
        return child;
      },
      querySelectorAll(selector) {
        // Simple recursive matcher for our focusable mock elements
        const results = [];
        const walk = (node) => {
          for (const child of node.children) {
            if (
              child.tagName === "BUTTON" ||
              child.tagName === "INPUT" ||
              child.tagName === "TEXTAREA" ||
              child.tagName === "SELECT" ||
              child.tagName === "A"
            ) {
              results.push(child);
            }
            walk(child);
          }
        };
        walk(el);
        return results;
      },
      getBoundingClientRect() {
        return rect || { left: 100, top: 100, right: 620, bottom: 500, width: 520, height: 400 };
      },
    };
    return el;
  }

  function makeDialog(id, { nativeShowModal = true } = {}) {
    const dialog = makeElement("dialog", { id });
    dialog.open = false;
    if (nativeShowModal) {
      dialog.showModal = () => {
        dialog.open = true;
        dialog.setAttribute("open", "");
      };
      dialog.close = () => {
        dialog.open = false;
        dialog.removeAttribute("open");
        dialog.dispatchEvent({ type: "close", target: dialog });
      };
    }
    return dialog;
  }

  return { mockDocument, mockWindow, makeElement, makeDialog };
}

test("computePopoverPosition keeps both horizontal edges >= 12px inside viewport across 375px-1440px", () => {
  const scenarios = [
    // Split-screen 950px where Display button wraps to left edge
    { viewportWidth: 950, triggerLeft: 28, triggerWidth: 74, popoverWidth: 330 },
    // Narrow mobile 375px with trigger near right edge
    { viewportWidth: 375, triggerLeft: 280, triggerWidth: 74, popoverWidth: 330 },
    // Narrow mobile 375px with trigger near left edge
    { viewportWidth: 375, triggerLeft: 16, triggerWidth: 74, popoverWidth: 330 },
    // Tablet 720px with trigger in middle
    { viewportWidth: 720, triggerLeft: 320, triggerWidth: 74, popoverWidth: 330 },
    // Desktop 1280px with trigger near right of stage
    { viewportWidth: 1280, triggerLeft: 760, triggerWidth: 74, popoverWidth: 330 },
    // Wide desktop 1440px
    { viewportWidth: 1440, triggerLeft: 900, triggerWidth: 74, popoverWidth: 330 },
  ];

  for (const s of scenarios) {
    const pos = computePopoverPosition({
      triggerRect: {
        left: s.triggerLeft,
        right: s.triggerLeft + s.triggerWidth,
        top: 120,
        bottom: 152,
      },
      popoverWidth: s.popoverWidth,
      popoverHeight: 260,
      viewportWidth: s.viewportWidth,
      viewportHeight: 800,
      margin: 12,
    });
    assert.ok(
      pos.left >= 12,
      `left (${pos.left}) must be >= 12 at viewport ${s.viewportWidth} (triggerLeft=${s.triggerLeft})`,
    );
    assert.ok(
      pos.left + s.popoverWidth <= s.viewportWidth - 12,
      `right (${pos.left + s.popoverWidth}) must be <= ${s.viewportWidth - 12} at viewport ${s.viewportWidth}`,
    );
  }
});

test("computePopoverPosition flips above trigger when bottom space is insufficient", () => {
  const pos = computePopoverPosition({
    triggerRect: { left: 400, right: 480, top: 620, bottom: 652 },
    popoverWidth: 330,
    popoverHeight: 260,
    viewportWidth: 1280,
    viewportHeight: 700,
  });
  assert.equal(pos.placement, "above");
});

test("overlayController coordinates mutual exclusion, focus trap, focus restoration, and busy-state guard", () => {
  const { mockDocument, mockWindow, makeElement, makeDialog } = createMockDom();
  const controller = createOverlayController({
    documentRef: mockDocument,
    windowRef: mockWindow,
  });

  const displayParent = makeElement("div", {
    rect: { left: 28, top: 120, right: 102, bottom: 152, width: 74, height: 32 },
  });
  const displayTrigger = makeElement("button", {
    id: "display-toggle",
    rect: { left: 28, top: 120, right: 102, bottom: 152, width: 74, height: 32 },
  });
  const displayPopover = makeElement("div", {
    id: "display-popover",
    hidden: true,
    rect: { left: 28, top: 160, right: 358, bottom: 420, width: 330, height: 260 },
  });
  displayParent.appendChild(displayTrigger);
  displayParent.appendChild(displayPopover);
  displayPopover.offsetParent = displayParent;
  mockWindow.innerWidth = 950;

  controller.registerPopover({ element: displayPopover, trigger: displayTrigger });

  const exportTrigger = makeElement("button", { id: "export-open" });
  const exportDialog = makeDialog("export-modal", { nativeShowModal: true });
  const exportRadio1 = makeElement("input", { type: "radio", name: "export-format", checked: true });
  const exportRadio2 = makeElement("input", { type: "radio", name: "export-format", checked: false });
  const exportCancel = makeElement("button", { id: "export-cancel" });
  const exportConfirm = makeElement("button", { id: "export-confirm" });
  exportDialog.appendChild(exportRadio1);
  exportDialog.appendChild(exportRadio2);
  exportDialog.appendChild(exportCancel);
  exportDialog.appendChild(exportConfirm);

  let exportBusy = false;
  controller.registerDialog("export", {
    element: exportDialog,
    defaultTrigger: exportTrigger,
    isBusy: () => exportBusy,
    getInitialFocus: () => exportRadio1,
  });

  // Fallback dialog without native showModal()
  const urlTrigger = makeElement("button", { id: "open-url-button" });
  const urlDialog = makeDialog("url-modal", { nativeShowModal: false });
  const urlInput = makeElement("textarea", { id: "url-modal-input" });
  const urlLoad = makeElement("button", { id: "url-modal-load" });
  urlDialog.appendChild(urlInput);
  urlDialog.appendChild(urlLoad);

  controller.registerDialog("url", {
    element: urlDialog,
    defaultTrigger: urlTrigger,
    getInitialFocus: () => urlInput,
  });

  // 1. Open display popover at 950px split-screen -> positions cleanly inside viewport
  controller.openPopover();
  assert.equal(controller.isPopoverOpen(), true);
  assert.equal(displayTrigger.getAttribute("aria-expanded"), "true");
  assert.equal(displayPopover.style.left, "0px");
  assert.equal(displayPopover.style.right, "auto");

  // 2. Opening export dialog immediately closes display popover
  controller.openDialog("export", exportTrigger);
  assert.equal(controller.isPopoverOpen(), false);
  assert.equal(displayTrigger.getAttribute("aria-expanded"), "false");
  assert.equal(controller.isDialogOpen("export"), true);
  assert.equal(controller.isAnyDialogOpen(), true);
  assert.equal(mockDocument.activeElement, exportRadio1);

  // 3. Radio group deduplication in getFocusableElements + Tab/Shift+Tab trap
  const focusable = getFocusableElements(exportDialog);
  assert.deepEqual(focusable, [exportRadio1, exportCancel, exportConfirm]);

  // Shift+Tab from first element wraps to last
  let prevented = false;
  exportDialog.dispatchEvent({
    type: "keydown",
    key: "Tab",
    shiftKey: true,
    preventDefault() { prevented = true; },
  });
  assert.equal(prevented, true);
  assert.equal(mockDocument.activeElement, exportConfirm);

  // Tab from last element wraps to first
  prevented = false;
  exportDialog.dispatchEvent({
    type: "keydown",
    key: "Tab",
    shiftKey: false,
    preventDefault() { prevented = true; },
  });
  assert.equal(prevented, true);
  assert.equal(mockDocument.activeElement, exportRadio1);

  // 4. Busy-state guard blocks cancel event, closeDialog, backdrop click, and switching dialogs
  exportBusy = true;
  const cancelEv = {
    type: "cancel",
    defaultPrevented: false,
    preventDefault() { this.defaultPrevented = true; },
  };
  exportDialog.dispatchEvent(cancelEv);
  assert.equal(cancelEv.defaultPrevented, true, "cancel event must be prevented while busy");
  assert.equal(controller.closeDialog("export"), false, "closeDialog refused while busy");
  assert.equal(controller.openDialog("url", urlTrigger), false, "switching dialogs refused while busy");
  assert.equal(controller.isDialogOpen("export"), true);

  // 5. Clearing busy allows switching directly to fallback url dialog (closes export without restoring focus)
  exportBusy = false;
  assert.equal(controller.openDialog("url", urlTrigger), true);
  assert.equal(controller.isDialogOpen("export"), false);
  assert.equal(controller.isDialogOpen("url"), true);
  assert.equal(urlDialog.getAttribute("data-fallback-open"), "true");
  assert.equal(mockDocument.activeElement, urlInput);

  // 6. Escape in fallback mode closes url dialog and restores focus to urlTrigger
  urlDialog.dispatchEvent({
    type: "keydown",
    key: "Escape",
    preventDefault() {},
    stopPropagation() {},
  });
  assert.equal(controller.isDialogOpen("url"), false);
  assert.equal(controller.isAnyDialogOpen(), false);
  assert.equal(mockDocument.activeElement, urlTrigger);

  // 7. Re-open export and close via backdrop click -> restores focus to exportTrigger
  controller.openDialog("export", exportTrigger);
  exportDialog.dispatchEvent({ type: "mousedown", target: exportDialog, clientX: 10, clientY: 10 });
  exportDialog.dispatchEvent({ type: "click", target: exportDialog, clientX: 10, clientY: 10 });
  assert.equal(controller.isDialogOpen("export"), false);
  assert.equal(mockDocument.activeElement, exportTrigger);

  controller.destroy();
});

test("English and Spanish viewer HTML place all four dialogs as native <dialog> inside .stage", () => {
  for (const rel of ["site/viewer/viewer.html", "site/es/viewer.html"]) {
    const html = read(rel);
    const start = html.indexOf('<section class="stage panel">');
    assert.ok(start >= 0, `${rel} must contain <section class="stage panel">`);
    // The stage holds nested <section> landmarks, so find its own closing tag.
    let depth = 0;
    let end = -1;
    for (const tag of html.slice(start).matchAll(/<section\b|<\/section>/g)) {
      depth += tag[0] === "</section>" ? -1 : 1;
      if (depth === 0) {
        end = start + tag.index;
        break;
      }
    }
    assert.ok(end > start, `${rel}: <section class="stage panel"> is not closed`);
    const stageHtml = html.slice(start, end);

    for (const id of ["snapshot-dialog", "export-modal", "url-modal", "share-modal"]) {
      assert.match(
        stageHtml,
        new RegExp(`<dialog\\s+id="${id}"[^>]*class="[^"]*viewer-dialog[^"]*"`),
        `${rel}: #${id} must be a native <dialog class="viewer-dialog ..."> inside .stage`,
      );
    }

    assert.doesNotMatch(
      html,
      /role="dialog"/,
      `${rel}: should not contain legacy <div role="dialog"> overlays`,
    );
  }
});

test("viewer.css uses shared responsive dialog bounds and removes fixed 720px popover media query", () => {
  const css = read("site/viewer/viewer.css");
  assert.match(css, /dialog\.viewer-dialog\s*\{[^}]*max-height:\s*calc\(100dvh - 32px\)/s);
  assert.doesNotMatch(css, /@media\s*\(max-width:\s*720px\)\s*\{\s*\.display-popover/s);
});
