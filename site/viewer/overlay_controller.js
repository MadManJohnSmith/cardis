/* Shared overlay controller for CARDIS 3D viewer.
   Coordinates native <dialog> modals (#snapshot-dialog, #export-modal,
   #url-modal, #share-modal) and #display-popover with:
   - Mutual exclusion (opening any dialog closes the popover and other dialogs)
   - Native showModal() with graceful fallback when showModal is unavailable
   - Busy-state cancel/close guards (e.g. while exporting)
   - Strict Tab / Shift+Tab focus trap and trigger focus restoration
   - Backdrop click dismissal (ignoring drags that started inside the dialog)
   - Dynamic viewport clamping for #display-popover on open, resize, and fullscreenchange. */

const FOCUSABLE_SELECTOR = [
  "a[href]",
  "area[href]",
  "button:not([disabled])",
  'input:not([disabled]):not([type="hidden"])',
  "select:not([disabled])",
  "textarea:not([disabled])",
  "summary",
  '[tabindex]:not([tabindex="-1"])',
].join(", ");

const DEFAULT_POPOVER_MARGIN = 12;
const DEFAULT_POPOVER_GAP = 8;

/**
 * Pure helper computing viewport-clamped popover placement.
 * Ensures both horizontal edges remain within [margin, viewportWidth - margin]
 * whenever the popover fits in the viewport.
 *
 * @param {Object} params
 * @param {{ left: number, right: number, top: number, bottom: number, width?: number, height?: number }} params.triggerRect
 * @param {number} params.popoverWidth
 * @param {number} params.popoverHeight
 * @param {number} params.viewportWidth
 * @param {number} params.viewportHeight
 * @param {number} [params.margin=12]
 * @param {number} [params.gap=8]
 * @returns {{ left: number, placement: "below"|"above", align: "right"|"left"|"clamped" }}
 */
export function computePopoverPosition({
  triggerRect,
  popoverWidth,
  popoverHeight,
  viewportWidth,
  viewportHeight,
  margin = DEFAULT_POPOVER_MARGIN,
  gap = DEFAULT_POPOVER_GAP,
}) {
  const safeMargin = Math.max(0, Number(margin) || 0);
  const safeGap = Math.max(0, Number(gap) || 0);
  const vw = Math.max(0, Number(viewportWidth) || 0);
  const vh = Math.max(0, Number(viewportHeight) || 0);
  const pw = Math.max(0, Number(popoverWidth) || 0);
  const ph = Math.max(0, Number(popoverHeight) || 0);

  const minLeft = safeMargin;
  const maxLeft = Math.max(safeMargin, vw - pw - safeMargin);

  const rightAlignedLeft = triggerRect.right - pw;
  const leftAlignedLeft = triggerRect.left;

  let preferredLeft;
  let align;
  if (rightAlignedLeft >= minLeft && rightAlignedLeft <= maxLeft) {
    preferredLeft = rightAlignedLeft;
    align = "right";
  } else if (leftAlignedLeft >= minLeft && leftAlignedLeft <= maxLeft) {
    preferredLeft = leftAlignedLeft;
    align = "left";
  } else {
    // Clamp whichever edge is closer to the trigger
    preferredLeft = Math.min(Math.max(leftAlignedLeft, minLeft), maxLeft);
    align = "clamped";
  }

  const left = Math.min(Math.max(preferredLeft, minLeft), maxLeft);

  const spaceBelow = vh - triggerRect.bottom - safeGap - safeMargin;
  const spaceAbove = triggerRect.top - safeGap - safeMargin;
  const placement = spaceBelow < ph && spaceAbove > spaceBelow ? "above" : "below";

  return { left, placement, align };
}

function isElementVisible(el, root) {
  if (!el) return false;
  if (el.hidden) return false;
  if (typeof el.getAttribute === "function" && el.getAttribute("aria-hidden") === "true") {
    return false;
  }
  let cur = el;
  while (cur && cur !== root) {
    if (cur.hidden) return false;
    if (typeof cur.getAttribute === "function" && cur.getAttribute("aria-hidden") === "true") {
      return false;
    }
    cur = cur.parentElement || null;
  }
  if (typeof el.getClientRects === "function" && "offsetParent" in el) {
    // In real browsers, display:none elements have 0 client rects.
    // In minimal test mocks without layout, getClientRects may not exist.
    const rects = el.getClientRects();
    if (rects && rects.length === 0 && el.offsetParent === null) {
      return false;
    }
  }
  return true;
}

/**
 * Returns visible, tabbable focusable elements inside a container.
 * For radio groups sharing a `name`, keeps the checked radio (or the first
 * radio if none is checked) so Tab/Shift+Tab wrapping matches browser behavior.
 *
 * @param {HTMLElement} container
 * @returns {HTMLElement[]}
 */
export function getFocusableElements(container) {
  if (!container || typeof container.querySelectorAll !== "function") return [];
  const raw = Array.from(container.querySelectorAll(FOCUSABLE_SELECTOR)).filter(
    (el) => !el.disabled && isElementVisible(el, container),
  );

  // Determine which radio represents each named radio group
  const radioChoice = new Map();
  for (const el of raw) {
    if (el.tagName === "INPUT" && el.type === "radio" && el.name) {
      if (!radioChoice.has(el.name) || el.checked) {
        radioChoice.set(el.name, el);
      }
    }
  }

  return raw.filter((el) => {
    if (el.tagName === "INPUT" && el.type === "radio" && el.name) {
      return radioChoice.get(el.name) === el;
    }
    return true;
  });
}

function isDialogElementOpen(dialog) {
  if (!dialog) return false;
  if (dialog.open === true) return true;
  if (typeof dialog.getAttribute === "function" && dialog.getAttribute("data-fallback-open") === "true") {
    return true;
  }
  return false;
}

function isPointerOutsideRect(ev, rect) {
  if (!rect || (rect.width === 0 && rect.height === 0)) return false;
  if (typeof ev.clientX !== "number" || typeof ev.clientY !== "number") return false;
  // Synthetic keyboard-triggered clicks have clientX === 0 && clientY === 0
  if (ev.clientX === 0 && ev.clientY === 0) return false;
  return (
    ev.clientX < rect.left ||
    ev.clientX > rect.right ||
    ev.clientY < rect.top ||
    ev.clientY > rect.bottom
  );
}

/**
 * Creates the shared overlay controller for the viewer's dialogs and display popover.
 *
 * @param {Object} [opts]
 * @param {Document} [opts.documentRef]
 * @param {Window} [opts.windowRef]
 */
export function createOverlayController({
  documentRef = typeof document !== "undefined" ? document : null,
  windowRef = typeof window !== "undefined" ? window : null,
} = {}) {
  const dialogs = new Map();
  let popoverState = null;

  function focusElement(el) {
    if (el && typeof el.focus === "function") {
      try {
        el.focus();
      } catch {
        // Ignore focus errors on detached elements
      }
    }
  }

  function isDialogBusy(entry) {
    return Boolean(entry && typeof entry.isBusy === "function" && entry.isBusy());
  }

  function isDialogOpen(id) {
    const entry = dialogs.get(id);
    return Boolean(entry && isDialogElementOpen(entry.element));
  }

  function getOpenDialogEntry() {
    for (const entry of dialogs.values()) {
      if (isDialogElementOpen(entry.element)) return entry;
    }
    return null;
  }

  function isAnyDialogOpen() {
    return getOpenDialogEntry() !== null;
  }

  function isPopoverOpen() {
    return Boolean(popoverState && popoverState.element && !popoverState.element.hidden);
  }

  function isAnyOverlayOpen() {
    return isAnyDialogOpen() || isPopoverOpen();
  }

  function positionPopover() {
    if (!popoverState || !isPopoverOpen()) return null;
    const { element, trigger } = popoverState;
    if (!trigger || typeof trigger.getBoundingClientRect !== "function") return null;
    if (typeof element.getBoundingClientRect !== "function") return null;

    const triggerRect = trigger.getBoundingClientRect();
    const popRect = element.getBoundingClientRect();
    const viewportWidth =
      (windowRef && windowRef.innerWidth) ||
      (documentRef && documentRef.documentElement && documentRef.documentElement.clientWidth) ||
      0;
    const viewportHeight =
      (windowRef && windowRef.innerHeight) ||
      (documentRef && documentRef.documentElement && documentRef.documentElement.clientHeight) ||
      0;

    if (viewportWidth <= 0) return null;

    const pos = computePopoverPosition({
      triggerRect,
      popoverWidth: popRect.width,
      popoverHeight: popRect.height,
      viewportWidth,
      viewportHeight,
      margin: DEFAULT_POPOVER_MARGIN,
      gap: DEFAULT_POPOVER_GAP,
    });

    const anchorParent = element.offsetParent || element.parentElement || trigger.parentElement;
    const parentRect =
      anchorParent && typeof anchorParent.getBoundingClientRect === "function"
        ? anchorParent.getBoundingClientRect()
        : { left: triggerRect.left, top: triggerRect.top };

    const offsetLeft = Math.round(pos.left - parentRect.left);
    if (element.style) {
      element.style.left = `${offsetLeft}px`;
      element.style.right = "auto";
      if (pos.placement === "above") {
        element.style.top = "auto";
        element.style.bottom = `calc(100% + ${DEFAULT_POPOVER_GAP}px)`;
      } else {
        element.style.top = `calc(100% + ${DEFAULT_POPOVER_GAP}px)`;
        element.style.bottom = "auto";
      }
    }
    if (typeof element.setAttribute === "function") {
      element.setAttribute("data-placement", pos.placement);
    }
    return pos;
  }

  function closePopover({ restoreFocus = false } = {}) {
    if (!popoverState || !isPopoverOpen()) return false;
    const { element, trigger } = popoverState;
    element.hidden = true;
    if (trigger && typeof trigger.setAttribute === "function") {
      trigger.setAttribute("aria-expanded", "false");
    }
    if (restoreFocus && trigger) {
      focusElement(trigger);
    }
    return true;
  }

  function openPopover() {
    if (!popoverState || !popoverState.element) return false;
    // Do not open popover while a busy modal is active
    const openEntry = getOpenDialogEntry();
    if (openEntry && isDialogBusy(openEntry)) return false;
    if (openEntry) {
      closeDialog(openEntry.id, { restoreFocus: false });
    }
    const { element, trigger } = popoverState;
    element.hidden = false;
    if (trigger && typeof trigger.setAttribute === "function") {
      trigger.setAttribute("aria-expanded", "true");
    }
    positionPopover();
    return true;
  }

  function togglePopover() {
    if (isPopoverOpen()) {
      closePopover({ restoreFocus: false });
      return false;
    }
    return openPopover();
  }

  function finalizeDialogClose(entry) {
    if (!entry.isOpenState) return;
    entry.isOpenState = false;
    const restore = !entry.suppressRestoreFocus;
    const trigger = entry.returnFocusEl;
    entry.suppressRestoreFocus = false;
    entry.returnFocusEl = null;
    entry.pointerDownOnBackdrop = false;
    entry.usedNativeShowModal = false;

    if (typeof entry.onClose === "function") {
      entry.onClose();
    }
    if (restore && trigger) {
      focusElement(trigger);
    }
  }

  function closeDialog(id, { restoreFocus = true, force = false } = {}) {
    const entry = dialogs.get(id);
    if (!entry || !isDialogElementOpen(entry.element)) return false;
    if (!force && isDialogBusy(entry)) return false;

    entry.suppressRestoreFocus = !restoreFocus;
    const dialog = entry.element;

    if (entry.sharedOverlay) {
      entry.sharedOverlay.deactivate({ restoreFocus: false });
      entry.sharedOverlay = null;
    }

    if (entry.usedNativeShowModal && typeof dialog.close === "function") {
      dialog.close();
    } else {
      dialog.open = false;
      if (typeof dialog.removeAttribute === "function") {
        dialog.removeAttribute("open");
        dialog.removeAttribute("data-fallback-open");
      }
    }
    finalizeDialogClose(entry);
    return true;
  }

  function closeAllDialogs({ restoreFocus = false, force = false } = {}) {
    let closedAny = false;
    for (const entry of dialogs.values()) {
      if (isDialogElementOpen(entry.element)) {
        if (closeDialog(entry.id, { restoreFocus, force })) {
          closedAny = true;
        }
      }
    }
    return closedAny;
  }

  function openDialog(id, triggerEl = null) {
    const entry = dialogs.get(id);
    if (!entry || !entry.element) return false;

    // Mutual exclusion: always close display popover immediately
    closePopover({ restoreFocus: false });

    // Mutual exclusion: close any other open dialog (unless it is busy)
    for (const other of dialogs.values()) {
      if (other.id !== id && isDialogElementOpen(other.element)) {
        if (isDialogBusy(other)) {
          return false;
        }
        closeDialog(other.id, { restoreFocus: false });
      }
    }

    const activeTrigger =
      triggerEl ||
      (documentRef && documentRef.activeElement) ||
      entry.defaultTrigger ||
      null;
    entry.returnFocusEl = activeTrigger;
    entry.suppressRestoreFocus = false;
    entry.pointerDownOnBackdrop = false;
    entry.isOpenState = true;

    if (typeof entry.onBeforeOpen === "function") {
      entry.onBeforeOpen();
    }

    const dialog = entry.element;
    if (dialog.hidden) dialog.hidden = false;

    if (typeof dialog.showModal === "function") {
      if (!dialog.open) {
        dialog.showModal();
      }
      entry.usedNativeShowModal = true;
      if (typeof dialog.removeAttribute === "function") {
        dialog.removeAttribute("data-fallback-open");
      }
    } else {
      dialog.open = true;
      if (typeof dialog.setAttribute === "function") {
        dialog.setAttribute("open", "");
        dialog.setAttribute("data-fallback-open", "true");
      }
      entry.usedNativeShowModal = false;
      // Without showModal() nothing makes the page behind inert; the site's
      // shared overlay manager (common.js) does when it is loaded.
      const manager = windowRef && windowRef.CARDIS;
      if (manager && typeof manager.activateOverlay === "function") {
        entry.sharedOverlay = manager.activateOverlay(dialog, {
          returnFocus: null,
          initialFocus: null,
          canClose: () => !isDialogBusy(entry),
          onRequestClose: () => closeDialog(id),
        });
      }
    }

    if (typeof entry.onOpen === "function") {
      entry.onOpen();
    }

    const initialFocus =
      (typeof entry.getInitialFocus === "function" ? entry.getInitialFocus() : null) ||
      getFocusableElements(dialog)[0] ||
      dialog;
    focusElement(initialFocus);

    return true;
  }

  function registerDialog(
    id,
    {
      element,
      defaultTrigger = null,
      getInitialFocus = null,
      isBusy = null,
      onBeforeOpen = null,
      onOpen = null,
      onClose = null,
    },
  ) {
    if (!element) return null;

    const entry = {
      id,
      element,
      defaultTrigger,
      getInitialFocus,
      isBusy,
      onBeforeOpen,
      onOpen,
      onClose,
      returnFocusEl: null,
      suppressRestoreFocus: false,
      usedNativeShowModal: false,
      sharedOverlay: null,
      isOpenState: false,
      pointerDownOnBackdrop: false,
      lastPointerDownTarget: null,
    };

    const onCancel = (ev) => {
      if (isDialogBusy(entry)) {
        ev.preventDefault();
      }
    };

    const onNativeClose = () => {
      if (typeof element.removeAttribute === "function") {
        element.removeAttribute("data-fallback-open");
      }
      finalizeDialogClose(entry);
    };

    const onPointerDown = (ev) => {
      entry.lastPointerDownTarget = ev.target;
      if (ev.target !== element) {
        entry.pointerDownOnBackdrop = false;
        return;
      }
      if (!entry.usedNativeShowModal) {
        entry.pointerDownOnBackdrop = true;
        return;
      }
      const rect = typeof element.getBoundingClientRect === "function"
        ? element.getBoundingClientRect()
        : null;
      entry.pointerDownOnBackdrop = !rect || isPointerOutsideRect(ev, rect);
    };

    const onClick = (ev) => {
      if (!isDialogElementOpen(element)) return;
      if (ev.target !== element) {
        entry.lastPointerDownTarget = null;
        entry.pointerDownOnBackdrop = false;
        return;
      }
      const startedInside =
        entry.lastPointerDownTarget !== null && entry.lastPointerDownTarget !== element;
      const hadPointerDown = entry.lastPointerDownTarget !== null;
      const wasBackdropDown = entry.pointerDownOnBackdrop;
      entry.lastPointerDownTarget = null;
      entry.pointerDownOnBackdrop = false;

      if (startedInside) return;
      if (hadPointerDown && !wasBackdropDown) return;

      if (!hadPointerDown && entry.usedNativeShowModal) {
        const rect = typeof element.getBoundingClientRect === "function"
          ? element.getBoundingClientRect()
          : null;
        if (rect && typeof ev.clientX === "number" && typeof ev.clientY === "number" && (ev.clientX !== 0 || ev.clientY !== 0)) {
          if (!isPointerOutsideRect(ev, rect)) return;
        }
      }

      closeDialog(id);
    };

    const onKeyDown = (ev) => {
      if (!isDialogElementOpen(element)) return;

      if (ev.key === "Escape") {
        if (isDialogBusy(entry)) {
          ev.preventDefault();
          ev.stopPropagation();
          return;
        }
        if (!entry.usedNativeShowModal && !entry.sharedOverlay) {
          ev.preventDefault();
          ev.stopPropagation();
          closeDialog(id);
        }
        return;
      }

      if (ev.key === "Tab") {
        const focusable = getFocusableElements(element);
        if (focusable.length === 0) {
          ev.preventDefault();
          return;
        }
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        const active = documentRef ? documentRef.activeElement : null;
        const inside = active && typeof element.contains === "function" && element.contains(active);

        if (ev.shiftKey) {
          if (!inside || active === first) {
            ev.preventDefault();
            focusElement(last);
          }
        } else if (!inside || active === last) {
          ev.preventDefault();
          focusElement(first);
        }
      }
    };

    if (typeof element.addEventListener === "function") {
      element.addEventListener("cancel", onCancel);
      element.addEventListener("close", onNativeClose);
      element.addEventListener("mousedown", onPointerDown);
      element.addEventListener("click", onClick);
      element.addEventListener("keydown", onKeyDown);
    }

    entry.cleanup = () => {
      if (typeof element.removeEventListener === "function") {
        element.removeEventListener("cancel", onCancel);
        element.removeEventListener("close", onNativeClose);
        element.removeEventListener("mousedown", onPointerDown);
        element.removeEventListener("click", onClick);
        element.removeEventListener("keydown", onKeyDown);
      }
    };

    dialogs.set(id, entry);
    return entry;
  }

  function registerPopover({ element, trigger }) {
    if (!element || !trigger) return null;
    if (popoverState && popoverState.cleanup) {
      popoverState.cleanup();
    }

    const onTriggerClick = (ev) => {
      if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
      togglePopover();
    };
    const onPopoverClick = (ev) => {
      if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
    };

    if (typeof trigger.addEventListener === "function") {
      trigger.addEventListener("click", onTriggerClick);
    }
    if (typeof element.addEventListener === "function") {
      element.addEventListener("click", onPopoverClick);
    }

    popoverState = {
      element,
      trigger,
      cleanup: () => {
        if (typeof trigger.removeEventListener === "function") {
          trigger.removeEventListener("click", onTriggerClick);
        }
        if (typeof element.removeEventListener === "function") {
          element.removeEventListener("click", onPopoverClick);
        }
      },
    };
    return popoverState;
  }

  const onDocumentClick = (ev) => {
    if (!isPopoverOpen()) return;
    const { element, trigger } = popoverState;
    const target = ev && ev.target;
    if (target && trigger && typeof trigger.contains === "function" && trigger.contains(target)) {
      return;
    }
    if (target && element && typeof element.contains === "function" && element.contains(target)) {
      return;
    }
    closePopover({ restoreFocus: false });
  };

  const onDocumentKeyDown = (ev) => {
    if (!ev || ev.key !== "Escape") return;
    if (isPopoverOpen()) {
      closePopover({ restoreFocus: true });
      if (typeof ev.preventDefault === "function") ev.preventDefault();
    }
  };

  const onViewportChange = () => {
    if (isPopoverOpen()) {
      positionPopover();
    }
  };

  if (documentRef && typeof documentRef.addEventListener === "function") {
    documentRef.addEventListener("click", onDocumentClick);
    documentRef.addEventListener("keydown", onDocumentKeyDown);
    documentRef.addEventListener("fullscreenchange", onViewportChange);
  }
  if (windowRef && typeof windowRef.addEventListener === "function") {
    windowRef.addEventListener("resize", onViewportChange);
  }

  function destroy() {
    for (const entry of dialogs.values()) {
      if (entry.cleanup) entry.cleanup();
    }
    dialogs.clear();
    if (popoverState && popoverState.cleanup) {
      popoverState.cleanup();
    }
    popoverState = null;
    if (documentRef && typeof documentRef.removeEventListener === "function") {
      documentRef.removeEventListener("click", onDocumentClick);
      documentRef.removeEventListener("keydown", onDocumentKeyDown);
      documentRef.removeEventListener("fullscreenchange", onViewportChange);
    }
    if (windowRef && typeof windowRef.removeEventListener === "function") {
      windowRef.removeEventListener("resize", onViewportChange);
    }
  }

  return {
    registerDialog,
    registerPopover,
    openDialog,
    closeDialog,
    closeAllDialogs,
    isDialogOpen,
    isAnyDialogOpen,
    isAnyOverlayOpen,
    openPopover,
    closePopover,
    togglePopover,
    isPopoverOpen,
    positionPopover,
    destroy,
  };
}
