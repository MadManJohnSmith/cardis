/* Unit tests for site/viewer/context_menu.js and Shift+F helper in shortcuts.js.
   Run via: node --test tests/test_viewer_context_menu.mjs */

import assert from "node:assert/strict";
import test from "node:test";
import {
  buildContextMenuItems,
  clampMenuPosition,
  createViewportContextMenu,
  isShortRightClick,
} from "../site/viewer/context_menu.js";
import { isFitAllShortcut } from "../site/viewer/shortcuts.js";

function createMockDocument() {
  const docListeners = new Map();
  let activeElement = null;

  function makeNode(tag) {
    const attrs = new Map();
    const listeners = new Map();
    const node = {
      tagName: tag.toUpperCase(),
      id: "",
      className: "",
      hidden: false,
      textContent: "",
      dataset: {},
      style: {},
      children: [],
      parentNode: null,
      set innerHTML(val) {
        if (val === "") {
          for (const c of this.children) c.parentNode = null;
          this.children = [];
        }
      },
      setAttribute(k, v) {
        attrs.set(k, String(v));
      },
      getAttribute(k) {
        return attrs.has(k) ? attrs.get(k) : null;
      },
      appendChild(child) {
        if (child && child.isFragment) {
          for (const c of child.children) {
            c.parentNode = this;
            this.children.push(c);
          }
          child.children = [];
          return child;
        }
        child.parentNode = this;
        this.children.push(child);
        return child;
      },
      removeChild(child) {
        const idx = this.children.indexOf(child);
        if (idx >= 0) {
          this.children.splice(idx, 1);
          child.parentNode = null;
        }
        return child;
      },
      replaceChildren(frag) {
        this.innerHTML = "";
        this.appendChild(frag);
      },
      contains(target) {
        if (target === this) return true;
        return this.children.some((c) => c.contains && c.contains(target));
      },
      addEventListener(type, fn) {
        if (!listeners.has(type)) listeners.set(type, []);
        listeners.get(type).push(fn);
      },
      dispatch(type, ev = {}) {
        const list = listeners.get(type) || [];
        for (const fn of list) fn(ev);
      },
      focus() {
        activeElement = this;
      },
      getBoundingClientRect() {
        return { left: 100, top: 50, width: 640, height: 420 };
      },
    };
    return node;
  }

  return {
    get activeElement() {
      return activeElement;
    },
    set activeElement(el) {
      activeElement = el;
    },
    createElement(tag) {
      return makeNode(tag);
    },
    createDocumentFragment() {
      return {
        isFragment: true,
        children: [],
        appendChild(c) {
          this.children.push(c);
          return c;
        },
      };
    },
    addEventListener(type, fn) {
      if (!docListeners.has(type)) docListeners.set(type, []);
      docListeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = docListeners.get(type);
      if (!list) return;
      const idx = list.indexOf(fn);
      if (idx >= 0) list.splice(idx, 1);
    },
    dispatchDoc(type, ev = {}) {
      const list = docListeners.get(type) || [];
      for (const fn of list) fn(ev);
    },
  };
}

test("isShortRightClick distinguishes short right-click from right-drag pan", () => {
  assert.equal(isShortRightClick({ x: 100, y: 100, t: 1000, id: 1 }, { x: 103, y: 104, t: 1120, id: 1 }), true);
  assert.equal(isShortRightClick({ x: 100, y: 100, t: 1000, id: 1 }, { x: 106, y: 100, t: 1120, id: 1 }), false, ">= 6px drag");
  assert.equal(isShortRightClick({ x: 100, y: 100, t: 1000, id: 1 }, { x: 100, y: 100, t: 1500, id: 1 }), false, ">= 500ms hold");
  assert.equal(isShortRightClick({ x: 100, y: 100, t: 1000, id: 1 }, { x: 100, y: 100, t: 1100, id: 2 }), false, "different pointerId");
  assert.equal(isShortRightClick(null, { x: 100, y: 100, t: 1100 }), false);
});

test("clampMenuPosition keeps menu inside viewport container bounds", () => {
  assert.deepEqual(clampMenuPosition(200, 150, 184, 140, 640, 420, 8), { left: 200, top: 150 });
  assert.deepEqual(clampMenuPosition(610, 400, 184, 140, 640, 420, 8), { left: 448, top: 272 });
  assert.deepEqual(clampMenuPosition(-20, -10, 184, 140, 640, 420, 8), { left: 8, top: 8 });
});

test("buildContextMenuItems builds mesh and empty-space menu items", () => {
  const meshItems = buildContextMenuItems({ hasTarget: true, isIsolated: false });
  assert.deepEqual(
    meshItems.map((i) => (i.type === "separator" ? "---" : `${i.id}:${i.label}${i.shortcut ? `[${i.shortcut}]` : ""}`)),
    ["hide:Hide", "isolate:Isolate", "fit:Fit to window[F]", "---", "show-all:Show all"],
  );

  const isolatedItems = buildContextMenuItems({ hasTarget: true, isIsolated: true });
  assert.equal(isolatedItems[1].label, "Remove isolation");

  const emptyItems = buildContextMenuItems({ hasTarget: false });
  assert.deepEqual(
    emptyItems.map((i) => `${i.id}:${i.label}${i.shortcut ? `[${i.shortcut}]` : ""}`),
    ["fit:Fit to window[F]", "show-all:Show all"],
  );
});

test("createViewportContextMenu supports ARIA roles, keyboard navigation, and dismissal", () => {
  const doc = createMockDocument();
  const container = doc.createElement("div");
  const canvas = doc.createElement("canvas");
  const actions = [];

  const menu = createViewportContextMenu({
    container,
    document: doc,
    returnFocusTo: canvas,
    onAction: (id, ctx) => actions.push({ id, ctx }),
  });

  const menuEl = menu.getElement();
  assert.equal(menuEl.getAttribute("role"), "menu");
  assert.equal(menuEl.hidden, true);

  menu.open({ clientX: 250, clientY: 180, hasTarget: true, isIsolated: false, context: { bodyIndex: 1 } });
  assert.equal(menu.isOpen(), true);
  assert.equal(menuEl.hidden, false);

  const items = menuEl.children.filter((c) => c.getAttribute("role") === "menuitem");
  assert.equal(items.length, 4);
  assert.equal(doc.activeElement, items[0], "first menuitem focused on open");

  // ArrowDown wraps and navigates
  menuEl.dispatch("keydown", { key: "ArrowDown", preventDefault() {} });
  assert.equal(doc.activeElement, items[1]);
  menuEl.dispatch("keydown", { key: "ArrowUp", preventDefault() {} });
  assert.equal(doc.activeElement, items[0]);
  menuEl.dispatch("keydown", { key: "ArrowUp", preventDefault() {} });
  assert.equal(doc.activeElement, items[3], "ArrowUp wraps to last item");

  // Enter activates focused menuitem and closes menu
  menuEl.dispatch("keydown", { key: "Enter", preventDefault() {} });
  assert.equal(menu.isOpen(), false);
  assert.deepEqual(actions, [{ id: "show-all", ctx: { bodyIndex: 1 } }]);

  // Reopen and dismiss with Escape -> restores focus to canvas
  menu.open({ clientX: 200, clientY: 150, hasTarget: false });
  assert.equal(menu.isOpen(), true);
  menuEl.dispatch("keydown", { key: "Escape", preventDefault() {}, stopPropagation() {} });
  assert.equal(menu.isOpen(), false);
  assert.equal(doc.activeElement, canvas, "Escape returns focus to canvas");

  // Reopen and dismiss on outside pointerdown
  menu.open({ clientX: 200, clientY: 150, hasTarget: false });
  doc.dispatchDoc("pointerdown", { target: canvas });
  assert.equal(menu.isOpen(), false);

  menu.destroy();
});

test("isFitAllShortcut distinguishes Shift+F from F and Alt+Shift+F", () => {
  assert.equal(isFitAllShortcut({ key: "f", shiftKey: false, altKey: false }), false);
  assert.equal(isFitAllShortcut({ key: "F", shiftKey: true, altKey: false }), true);
  assert.equal(isFitAllShortcut({ key: "F", shiftKey: true, altKey: true }), false);
});
