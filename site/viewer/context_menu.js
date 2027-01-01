/* Custom 3D viewport right-click context menu.
   Zero-dependency ES module — testable directly in Node.
   Triggered only by short right-clicks (< 6 px movement, < 500 ms) so
   right-drag panning in cadviews.js stays intact. */

export const RIGHT_CLICK_MAX_DIST = 6;
export const RIGHT_CLICK_MAX_MS = 500;

/**
 * Returns true when a right-button pointerdown/pointerup pair qualifies as a
 * short right-click rather than a right-drag pan.
 *
 * @param {{ x: number, y: number, t: number, id?: number } | null} down
 * @param {{ x: number, y: number, t: number, id?: number } | null} up
 * @param {number} [maxDist=6]
 * @param {number} [maxMs=500]
 * @returns {boolean}
 */
export function isShortRightClick(down, up, maxDist = RIGHT_CLICK_MAX_DIST, maxMs = RIGHT_CLICK_MAX_MS) {
  if (!down || !up) return false;
  if (down.id !== undefined && up.id !== undefined && down.id !== up.id) return false;
  const dist = Math.hypot((up.x || 0) - (down.x || 0), (up.y || 0) - (down.y || 0));
  const dt = (up.t || 0) - (down.t || 0);
  return dist < maxDist && dt >= 0 && dt < maxMs;
}

/**
 * Clamps menu coordinates (x, y) inside a container of size (containerW, containerH)
 * while keeping a small margin from the edges.
 *
 * @param {number} x
 * @param {number} y
 * @param {number} menuW
 * @param {number} menuH
 * @param {number} containerW
 * @param {number} containerH
 * @param {number} [margin=8]
 * @returns {{ left: number, top: number }}
 */
export function clampMenuPosition(x, y, menuW, menuH, containerW, containerH, margin = 8) {
  const maxLeft = Math.max(margin, containerW - menuW - margin);
  const maxTop = Math.max(margin, containerH - menuH - margin);
  const left = Math.min(Math.max(margin, x), maxLeft);
  const top = Math.min(Math.max(margin, y), maxTop);
  return { left: Math.round(left), top: Math.round(top) };
}

/**
 * Builds the descriptor list for the viewport context menu.
 *
 * @param {{ hasTarget: boolean, isIsolated?: boolean }} opts
 * @returns {Array<{ type: "item", id: string, label: string, shortcut?: string } | { type: "separator" }>}
 */
export function buildContextMenuItems({ hasTarget, isIsolated = false } = {}) {
  if (hasTarget) {
    return [
      { type: "item", id: "hide", label: "Hide" },
      {
        type: "item",
        id: "isolate",
        label: isIsolated ? "Remove isolation" : "Isolate",
      },
      { type: "item", id: "fit", label: "Fit to window", shortcut: "F" },
      { type: "separator" },
      { type: "item", id: "show-all", label: "Show all" },
    ];
  }
  return [
    { type: "item", id: "fit", label: "Fit to window", shortcut: "F" },
    { type: "item", id: "show-all", label: "Show all" },
  ];
}

/**
 * Creates a DOM-backed viewport context menu anchored inside `container`.
 *
 * @param {{
 *   container: HTMLElement | null,
 *   document?: Document,
 *   onAction?: (actionId: string, context: any) => void,
 *   onClose?: () => void,
 *   returnFocusTo?: HTMLElement | null,
 * }} opts
 */
export function createViewportContextMenu(opts = {}) {
  const doc = opts.document || (typeof document !== "undefined" ? document : null);
  const container = opts.container || null;
  const onAction = typeof opts.onAction === "function" ? opts.onAction : () => {};
  const onClose = typeof opts.onClose === "function" ? opts.onClose : () => {};
  const returnFocusTo = opts.returnFocusTo || null;

  let menuEl = null;
  let openState = false;
  let activeContext = null;
  let itemButtons = [];

  if (doc && container) {
    menuEl = doc.createElement("div");
    menuEl.id = "viewport-context-menu";
    menuEl.className = "viewport-context-menu";
    menuEl.setAttribute("role", "menu");
    menuEl.setAttribute("aria-label", "Viewport actions");
    menuEl.hidden = true;
    container.appendChild(menuEl);
  }

  function focusIndex(idx) {
    if (!itemButtons.length) return;
    const wrapped = ((idx % itemButtons.length) + itemButtons.length) % itemButtons.length;
    const btn = itemButtons[wrapped];
    if (btn && typeof btn.focus === "function") {
      try {
        btn.focus({ preventScroll: true });
      } catch {
        btn.focus();
      }
    }
  }

  function close({ restoreFocus = false } = {}) {
    if (!openState) return false;
    openState = false;
    activeContext = null;
    itemButtons = [];
    if (menuEl) {
      menuEl.hidden = true;
      menuEl.innerHTML = "";
    }
    if (restoreFocus && returnFocusTo && typeof returnFocusTo.focus === "function") {
      try {
        returnFocusTo.focus({ preventScroll: true });
      } catch {
        returnFocusTo.focus();
      }
    }
    onClose();
    return true;
  }

  function triggerItem(actionId) {
    const ctx = activeContext;
    close({ restoreFocus: false });
    onAction(actionId, ctx);
  }

  function handleMenuKeyDown(ev) {
    if (!openState) return;
    const currentIdx = itemButtons.indexOf(doc && doc.activeElement);
    switch (ev.key) {
      case "ArrowDown":
        ev.preventDefault();
        focusIndex(currentIdx < 0 ? 0 : currentIdx + 1);
        break;
      case "ArrowUp":
        ev.preventDefault();
        focusIndex(currentIdx < 0 ? itemButtons.length - 1 : currentIdx - 1);
        break;
      case "Home":
        ev.preventDefault();
        focusIndex(0);
        break;
      case "End":
        ev.preventDefault();
        focusIndex(itemButtons.length - 1);
        break;
      case "Enter":
      case " ": {
        if (currentIdx >= 0 && itemButtons[currentIdx]) {
          ev.preventDefault();
          const actionId = itemButtons[currentIdx].dataset.action;
          if (actionId) triggerItem(actionId);
        }
        break;
      }
      case "Escape":
        ev.preventDefault();
        if (typeof ev.stopPropagation === "function") ev.stopPropagation();
        close({ restoreFocus: true });
        break;
      case "Tab":
        close({ restoreFocus: false });
        break;
      default:
        break;
    }
  }

  function handleDocumentPointerDown(ev) {
    if (!openState || !menuEl) return;
    if (ev.target && typeof menuEl.contains === "function" && menuEl.contains(ev.target)) {
      return;
    }
    close({ restoreFocus: false });
  }

  if (menuEl && typeof menuEl.addEventListener === "function") {
    menuEl.addEventListener("keydown", handleMenuKeyDown);
    menuEl.addEventListener("contextmenu", (ev) => {
      if (typeof ev.preventDefault === "function") ev.preventDefault();
    });
  }
  if (doc && typeof doc.addEventListener === "function") {
    doc.addEventListener("pointerdown", handleDocumentPointerDown, true);
  }

  /**
   * Opens the context menu at client coordinates (clientX, clientY).
   *
   * @param {{ clientX: number, clientY: number, hasTarget: boolean, isIsolated?: boolean, context?: any }} params
   */
  function open(params) {
    if (!menuEl || !container || !doc) return false;
    const items = buildContextMenuItems({
      hasTarget: Boolean(params.hasTarget),
      isIsolated: Boolean(params.isIsolated),
    });

    activeContext = params.context || null;
    itemButtons = [];
    const frag = doc.createDocumentFragment();
    for (const item of items) {
      if (item.type === "separator") {
        const sep = doc.createElement("div");
        sep.className = "vcm-sep";
        sep.setAttribute("role", "separator");
        frag.appendChild(sep);
        continue;
      }
      const btn = doc.createElement("button");
      btn.type = "button";
      btn.className = "vcm-item";
      btn.setAttribute("role", "menuitem");
      btn.dataset.action = item.id;

      const labelEl = doc.createElement("span");
      labelEl.className = "vcm-label";
      labelEl.textContent = item.label;
      btn.appendChild(labelEl);

      if (item.shortcut) {
        const keyEl = doc.createElement("span");
        keyEl.className = "vcm-shortcut";
        keyEl.setAttribute("aria-hidden", "true");
        keyEl.textContent = item.shortcut;
        btn.appendChild(keyEl);
      }

      btn.addEventListener("click", (ev) => {
        if (typeof ev.stopPropagation === "function") ev.stopPropagation();
        triggerItem(item.id);
      });
      frag.appendChild(btn);
      itemButtons.push(btn);
    }

    menuEl.replaceChildren(frag);
    menuEl.hidden = false;
    openState = true;

    const containerRect =
      typeof container.getBoundingClientRect === "function"
        ? container.getBoundingClientRect()
        : { left: 0, top: 0, width: 640, height: 420 };
    const menuRect =
      typeof menuEl.getBoundingClientRect === "function"
        ? menuEl.getBoundingClientRect()
        : { width: 184, height: itemButtons.length * 32 + 12 };

    const relX = (params.clientX || 0) - containerRect.left;
    const relY = (params.clientY || 0) - containerRect.top;
    const pos = clampMenuPosition(
      relX,
      relY,
      menuRect.width || 184,
      menuRect.height || itemButtons.length * 32 + 12,
      containerRect.width || 640,
      containerRect.height || 420,
    );
    menuEl.style.left = `${pos.left}px`;
    menuEl.style.top = `${pos.top}px`;

    focusIndex(0);
    return true;
  }

  function destroy() {
    close({ restoreFocus: false });
    if (doc && typeof doc.removeEventListener === "function") {
      doc.removeEventListener("pointerdown", handleDocumentPointerDown, true);
    }
    if (menuEl && menuEl.parentNode) {
      menuEl.parentNode.removeChild(menuEl);
    }
    menuEl = null;
  }

  return {
    open,
    close,
    destroy,
    isOpen: () => openState,
    getElement: () => menuEl,
  };
}
