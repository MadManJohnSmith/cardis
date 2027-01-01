import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { createExportDialog } from "../site/viewer/export_dialog.js";

const REPO_ROOT = path.resolve(import.meta.dirname, "..");
const COMMON_JS = fs.readFileSync(path.join(REPO_ROOT, "site", "common.js"), "utf8");

function createMockDom({ nativeInert = true } = {}) {
  const docListeners = new Map();
  const byId = new Map();
  let activeElement = null;

  class MockElement {
    constructor(tagName, { id = "", classes = [], attrs = {} } = {}) {
      this.nodeType = 1;
      this.tagName = tagName.toUpperCase();
      this.parentNode = null;
      this.children = [];
      this.childNodes = this.children;
      this.hidden = false;
      this.disabled = false;
      this.inert = false;
      this.open = false;
      this.type = attrs.type || "";
      this.name = attrs.name || "";
      this.value = attrs.value || "";
      this.checked = Boolean(attrs.checked);
      this._attrs = new Map();
      this._listeners = new Map();
      this._classes = new Set(classes);
      this.classList = {
        contains: (c) => this._classes.has(c),
        add: (c) => this._classes.add(c),
        remove: (c) => this._classes.delete(c),
      };
      for (const [k, v] of Object.entries(attrs)) {
        if (k !== "checked") this._attrs.set(k, String(v));
      }
      if (id) this.id = id;
    }

    get id() {
      return this._attrs.get("id") || "";
    }
    set id(v) {
      this._attrs.set("id", String(v));
      byId.set(String(v), this);
    }

    get className() {
      return Array.from(this._classes).join(" ");
    }
    set className(v) {
      this._classes = new Set(String(v).split(/\s+/).filter(Boolean));
    }

    setAttribute(k, v) {
      this._attrs.set(k, String(v));
      if (k === "id") byId.set(String(v), this);
      if (k === "hidden") this.hidden = true;
      if (k === "inert") this.inert = true;
    }

    getAttribute(k) {
      return this._attrs.has(k) ? this._attrs.get(k) : null;
    }

    hasAttribute(k) {
      return this._attrs.has(k);
    }

    removeAttribute(k) {
      this._attrs.delete(k);
      if (k === "hidden") this.hidden = false;
      if (k === "inert") this.inert = false;
    }

    appendChild(child) {
      child.parentNode = this;
      this.children.push(child);
      return child;
    }

    contains(node) {
      let cur = node;
      while (cur) {
        if (cur === this) return true;
        cur = cur.parentNode;
      }
      return false;
    }

    focus() {
      activeElement = this;
    }

    addEventListener(type, fn) {
      if (!this._listeners.has(type)) this._listeners.set(type, []);
      this._listeners.get(type).push(fn);
    }

    dispatchEvent(ev) {
      const fns = this._listeners.get(ev.type) || [];
      for (const fn of [...fns]) fn(ev);
    }

    matchesSimple(sel) {
      const s = sel.trim();
      if (s === ".drawer-panel a[href]") {
        return this.tagName === "A" && this.hasAttribute("href") && this.closest(".drawer-panel") !== null;
      }
      if (s === ".drawer-panel button:not([disabled])") {
        return this.tagName === "BUTTON" && !this.disabled && this.closest(".drawer-panel") !== null;
      }
      if (s.startsWith("#")) return this.id === s.slice(1);
      if (s.startsWith(".")) return this._classes.has(s.slice(1));
      if (s === "summary") return this.tagName === "SUMMARY";
      if (s === "a[href]") return this.tagName === "A" && this.hasAttribute("href");
      if (s === "area[href]") return this.tagName === "AREA" && this.hasAttribute("href");
      if (s === "button:not([disabled])") return this.tagName === "BUTTON" && !this.disabled;
      if (s === 'input:not([disabled]):not([type="hidden"])') {
        return this.tagName === "INPUT" && !this.disabled && this.type !== "hidden";
      }
      if (s === "select:not([disabled])") return this.tagName === "SELECT" && !this.disabled;
      if (s === "textarea:not([disabled])") return this.tagName === "TEXTAREA" && !this.disabled;
      if (s === "iframe") return this.tagName === "IFRAME";
      if (s === '[tabindex]:not([tabindex="-1"])') {
        return this.hasAttribute("tabindex") && this.getAttribute("tabindex") !== "-1";
      }
      if (s === '[contenteditable="true"]') return this.getAttribute("contenteditable") === "true";
      if (s === "nav.top details") {
        return this.tagName === "DETAILS" && this.parentNode && this.closest("nav.top") !== null;
      }
      if (s === "nav.top") return this.tagName === "NAV" && this._classes.has("top");
      if (s === ".drawer-panel a[href]") {
        return this.tagName === "A" && this.hasAttribute("href") && this.closest(".drawer-panel") !== null;
      }
      if (s === ".drawer-panel button:not([disabled])") {
        return this.tagName === "BUTTON" && !this.disabled && this.closest(".drawer-panel") !== null;
      }
      if (s === 'input[name="export-format"]') {
        return this.tagName === "INPUT" && this.name === "export-format";
      }
      if (s === 'input[name="export-scope"]') {
        return this.tagName === "INPUT" && this.name === "export-scope";
      }
      return false;
    }

    closest(sel) {
      let cur = this;
      while (cur) {
        if (cur.matchesSimple && cur.matchesSimple(sel)) return cur;
        cur = cur.parentNode;
      }
      return null;
    }

    querySelectorAll(selectorList) {
      const parts = selectorList.split(",").map((p) => p.trim()).filter(Boolean);
      const out = [];
      const walk = (node) => {
        for (const child of node.children) {
          if (parts.some((p) => child.matchesSimple(p))) out.push(child);
          walk(child);
        }
      };
      walk(this);
      return out;
    }

    querySelector(selectorList) {
      return this.querySelectorAll(selectorList)[0] || null;
    }
  }

  const body = new MockElement("body");
  activeElement = body;

  const document = {
    documentElement: { lang: "en", getAttribute: () => null, setAttribute() {} },
    body,
    currentScript: null,
    get activeElement() {
      return activeElement;
    },
    set activeElement(el) {
      activeElement = el;
    },
    getElementById: (id) => byId.get(id) || null,
    createElement: (tag) => new MockElement(tag),
    querySelector: (sel) => body.querySelector(sel),
    querySelectorAll: (sel) => body.querySelectorAll(sel),
    addEventListener(type, fn, capture = false) {
      const key = `${type}:${Boolean(capture)}`;
      if (!docListeners.has(key)) docListeners.set(key, []);
      docListeners.get(key).push(fn);
    },
    removeEventListener(type, fn, capture = false) {
      const key = `${type}:${Boolean(capture)}`;
      const list = docListeners.get(key);
      if (!list) return;
      const idx = list.indexOf(fn);
      if (idx !== -1) list.splice(idx, 1);
    },
  };

  function fireDocKeydown(key, { shiftKey = false } = {}) {
    let prevented = false;
    let stopped = false;
    const ev = {
      type: "keydown",
      key,
      shiftKey,
      preventDefault() { prevented = true; },
      stopPropagation() { stopped = true; },
    };
    for (const fn of [...(docListeners.get("keydown:true") || [])]) {
      fn(ev);
      if (stopped) return { prevented, stopped };
    }
    for (const fn of [...(docListeners.get("keydown:false") || [])]) {
      fn(ev);
      if (stopped) return { prevented, stopped };
    }
    return { prevented, stopped };
  }

  function fireDocClick(target) {
    const ev = { type: "click", target };
    for (const fn of [...(docListeners.get("click:false") || [])]) {
      fn(ev);
    }
  }

  const HTMLElementCtor = function HTMLElement() {};
  if (nativeInert) {
    HTMLElementCtor.prototype.inert = false;
  }

  const sandbox = {
    window: {
      addEventListener() {},
      getComputedStyle: () => ({ display: "block", visibility: "visible" }),
    },
    HTMLElement: HTMLElementCtor,
    document,
    location: { pathname: "/viewer/viewer.html" },
    navigator: { languages: ["en"] },
    setTimeout,
    clearTimeout,
    WeakMap,
    Map,
    Array,
    Object,
    String,
    Boolean,
  };
  sandbox.window.document = document;
  sandbox.globalThis = sandbox;

  return {
    MockElement,
    body,
    document,
    sandbox,
    fireDocKeydown,
    fireDocClick,
    runCommon() {
      vm.runInNewContext(COMMON_JS, sandbox);
      return sandbox.window.CARDIS;
    },
  };
}

test("activateOverlay traps Tab/Shift+Tab, skips hidden subtrees and unchecked radios, and handles Escape", () => {
  const { MockElement, body, document, fireDocKeydown, runCommon } = createMockDom();
  const trigger = new MockElement("button", { id: "open-btn" });
  const bgLink = new MockElement("a", { id: "bg-link", attrs: { href: "#top" } });
  const main = new MockElement("main", { id: "main" });
  main.appendChild(trigger);

  const modal = new MockElement("div", { id: "test-modal" });
  const closeBtn = new MockElement("button", { id: "m-close" });
  const r1 = new MockElement("input", { id: "r1", attrs: { type: "radio", name: "fmt", checked: true } });
  const r2 = new MockElement("input", { id: "r2", attrs: { type: "radio", name: "fmt", checked: false } });
  const hiddenWrap = new MockElement("div", { id: "hidden-wrap" });
  hiddenWrap.hidden = true;
  const hiddenBtn = new MockElement("button", { id: "hidden-btn" });
  hiddenWrap.appendChild(hiddenBtn);
  const saveBtn = new MockElement("button", { id: "m-save" });
  modal.appendChild(closeBtn);
  modal.appendChild(r1);
  modal.appendChild(r2);
  modal.appendChild(hiddenWrap);
  modal.appendChild(saveBtn);

  body.appendChild(bgLink);
  body.appendChild(main);
  body.appendChild(modal);

  const cardis = runCommon();
  trigger.focus();

  let requestedClose = 0;
  const handle = cardis.activateOverlay(modal, {
    returnFocus: trigger,
    onRequestClose() {
      requestedClose += 1;
      handle.deactivate({ restoreFocus: true });
    },
  });

  // Initial focus moves to first focusable element inside modal
  assert.equal(document.activeElement, closeBtn);
  // Background siblings are inert; persistent live regions are NOT inert
  assert.equal(bgLink.inert, true);
  assert.equal(main.inert, true);
  assert.equal(document.getElementById("cardis-status-live").inert, false);
  assert.equal(document.getElementById("cardis-alert-live").inert, false);

  // Shift+Tab on first element wraps to last visible focusable (saveBtn, NOT hiddenBtn)
  const shiftRes = fireDocKeydown("Tab", { shiftKey: true });
  assert.equal(shiftRes.prevented, true);
  assert.equal(document.activeElement, saveBtn);

  // Tab on last element wraps to first element (closeBtn)
  const fwdRes = fireDocKeydown("Tab");
  assert.equal(fwdRes.prevented, true);
  assert.equal(document.activeElement, closeBtn);

  // Escape invokes onRequestClose, deactivates, clears inert, and restores focus to trigger
  const escRes = fireDocKeydown("Escape");
  assert.equal(escRes.prevented, true);
  assert.equal(requestedClose, 1);
  assert.equal(handle.isActive(), false);
  assert.equal(bgLink.inert, false);
  assert.equal(main.inert, false);
  assert.equal(document.activeElement, trigger);

  // Idempotent deactivate
  handle.deactivate();
  assert.equal(bgLink.inert, false);
});

test("reference-counted inert preserves isolation during modal-to-modal transition and preserves pre-existing inert", () => {
  const { MockElement, body, runCommon } = createMockDom();
  const header = new MockElement("header", { id: "hdr" });
  const preInert = new MockElement("div", { id: "pre-inert" });
  preInert.inert = true;
  const shareModal = new MockElement("div", { id: "share-modal" });
  const urlModal = new MockElement("div", { id: "url-modal" });
  const shareBtn = new MockElement("button", { id: "share-btn" });
  const urlInput = new MockElement("textarea", { id: "url-input" });
  shareModal.appendChild(shareBtn);
  urlModal.appendChild(urlInput);

  body.appendChild(header);
  body.appendChild(preInert);
  body.appendChild(shareModal);
  body.appendChild(urlModal);

  const cardis = runCommon();

  // Open shareModal: header, preInert, urlModal become inert (refcount 1)
  const shareHandle = cardis.activateOverlay(shareModal, { initialFocus: shareBtn });
  assert.equal(header.inert, true);
  assert.equal(preInert.inert, true);
  assert.equal(urlModal.inert, true);

  // Transition directly to urlModal: activate urlModal first (refcount -> 2 on header/preInert),
  // then deactivate shareModal (refcount -> 1 on header/preInert, 0 on urlModal)
  const urlHandle = cardis.activateOverlay(urlModal, { initialFocus: null });
  shareHandle.deactivate({ restoreFocus: false });

  assert.equal(header.inert, true, "header must stay inert during transition");
  assert.equal(preInert.inert, true);
  assert.equal(urlModal.inert, false, "urlModal must no longer be inert after shareModal deactivates");
  assert.equal(shareModal.inert, true);

  // Closing final overlay restores original state (header -> false, preInert -> still true!)
  urlHandle.deactivate({ restoreFocus: false });
  assert.equal(header.inert, false);
  assert.equal(shareModal.inert, false);
  assert.equal(preInert.inert, true, "pre-existing inert element must remain inert");
});

test("aria-hidden fallback is applied and restored when HTMLElement.prototype.inert is unsupported", () => {
  const { MockElement, body, runCommon } = createMockDom({ nativeInert: false });
  const bg = new MockElement("main", { id: "main" });
  const alreadyHidden = new MockElement("aside", { id: "aside", attrs: { "aria-hidden": "false" } });
  const modal = new MockElement("div", { id: "modal" });
  modal.appendChild(new MockElement("button", { id: "ok" }));

  body.appendChild(bg);
  body.appendChild(alreadyHidden);
  body.appendChild(modal);

  const cardis = runCommon();
  const handle = cardis.activateOverlay(modal);

  assert.equal(bg.getAttribute("aria-hidden"), "true");
  assert.equal(alreadyHidden.getAttribute("aria-hidden"), "true");

  handle.deactivate({ restoreFocus: false });
  assert.equal(bg.getAttribute("aria-hidden"), null);
  assert.equal(alreadyHidden.getAttribute("aria-hidden"), "false");
});

test("activateOverlay rolls back inert refs if initialFocus callback throws", () => {
  const { MockElement, body, runCommon } = createMockDom();
  const bg = new MockElement("main", { id: "main" });
  const modal = new MockElement("div", { id: "modal" });
  body.appendChild(bg);
  body.appendChild(modal);

  const cardis = runCommon();
  assert.throws(() => {
    cardis.activateOverlay(modal, {
      initialFocus() {
        throw new Error("boom");
      },
    });
  }, /boom/);

  assert.equal(bg.inert, false, "background must not remain inert after activation error");
});

test("mobile .nav-drawer traps focus and sets inert while desktop .nav-menu stays non-modal", () => {
  const { MockElement, body, document, fireDocKeydown, fireDocClick, runCommon } = createMockDom();

  const nav = new MockElement("nav", { classes: ["top"] });
  const inner = new MockElement("div", { classes: ["in"] });
  const logo = new MockElement("a", { id: "logo", attrs: { href: "index.html" } });

  const desktopMenu = new MockElement("details", { classes: ["nav-menu"] });
  const desktopSummary = new MockElement("summary");
  const desktopLink = new MockElement("a", { attrs: { href: "results.html" } });
  desktopMenu.appendChild(desktopSummary);
  desktopMenu.appendChild(desktopLink);

  const actions = new MockElement("div", { classes: ["nav-actions"] });
  const themeBtn = new MockElement("button", { classes: ["theme"] });
  const drawer = new MockElement("details", { classes: ["nav-drawer"] });
  const drawerSummary = new MockElement("summary", { classes: ["nav-toggle"] });
  const drawerPanel = new MockElement("div", { classes: ["drawer-panel"] });
  const drawerLink1 = new MockElement("a", { id: "dl1", attrs: { href: "viewer/viewer.html" } });
  const drawerLink2 = new MockElement("a", { id: "dl2", attrs: { href: "docs.html" } });
  drawerPanel.appendChild(drawerLink1);
  drawerPanel.appendChild(drawerLink2);
  drawer.appendChild(drawerSummary);
  drawer.appendChild(drawerPanel);

  actions.appendChild(themeBtn);
  actions.appendChild(drawer);
  inner.appendChild(logo);
  inner.appendChild(desktopMenu);
  inner.appendChild(actions);
  nav.appendChild(inner);

  const page = new MockElement("div", { classes: ["page"] });
  body.appendChild(nav);
  body.appendChild(page);

  runCommon();

  // Desktop .nav-menu remains non-modal (does NOT mark page inert)
  desktopMenu.open = true;
  desktopMenu.dispatchEvent({ type: "toggle" });
  assert.equal(page.inert, false);
  desktopMenu.open = false;
  desktopMenu.dispatchEvent({ type: "toggle" });

  // Opening mobile .nav-drawer marks background inert and moves focus to first link
  drawer.open = true;
  drawer.dispatchEvent({ type: "toggle" });
  assert.equal(page.inert, true);
  assert.equal(logo.inert, true);
  assert.equal(themeBtn.inert, true);
  assert.equal(document.activeElement, drawerLink1);

  // Tab wraps from last drawer link back to drawerSummary
  drawerLink2.focus();
  fireDocKeydown("Tab");
  assert.equal(document.activeElement, drawerSummary);

  // Shift+Tab from drawerSummary wraps to last drawer link
  fireDocKeydown("Tab", { shiftKey: true });
  assert.equal(document.activeElement, drawerLink2);

  // Escape closes drawer, clears inert, and restores focus to drawerSummary
  fireDocKeydown("Escape");
  assert.equal(drawer.open, false);
  assert.equal(page.inert, false);
  assert.equal(logo.inert, false);
  assert.equal(themeBtn.inert, false);
  assert.equal(document.activeElement, drawerSummary);

  // Reopen and close via outside click
  drawer.open = true;
  drawer.dispatchEvent({ type: "toggle" });
  assert.equal(page.inert, true);
  fireDocClick(body);
  assert.equal(drawer.open, false);
  assert.equal(page.inert, false);
  assert.equal(document.activeElement, drawerSummary);

  // Reopen and close via link activation inside drawer
  drawer.open = true;
  drawer.dispatchEvent({ type: "toggle" });
  assert.equal(page.inert, true);
  drawer.dispatchEvent({ type: "click", target: drawerLink1 });
  assert.equal(drawer.open, false);
  assert.equal(page.inert, false);
});

test("createExportDialog delegates inert and focus trapping to window.CARDIS.activateOverlay and preserves busy guard", () => {
  const { MockElement, body, document, fireDocKeydown, runCommon } = createMockDom();
  const prevWindow = globalThis.window;
  const prevDocument = globalThis.document;

  try {
    const cardis = runCommon();
    globalThis.window = { CARDIS: cardis, getComputedStyle: () => ({ display: "block", visibility: "visible" }) };
    globalThis.document = document;

    const trigger = new MockElement("button", { id: "export-open" });
    const stage = new MockElement("section", { classes: ["stage"] });
    stage.appendChild(trigger);

    const modal = new MockElement("div", { id: "export-modal" });
    modal.hidden = true;
    const card = new MockElement("div", { classes: ["export-dialog-card"] });
    const closeBtn = new MockElement("button", { id: "export-close" });
    const radioGlb = new MockElement("input", { attrs: { type: "radio", name: "export-format", value: "glb", checked: true } });
    const radioStl = new MockElement("input", { attrs: { type: "radio", name: "export-format", value: "stl" } });
    const scopeEntire = new MockElement("input", { attrs: { type: "radio", name: "export-scope", value: "entire", checked: true } });
    const cancelBtn = new MockElement("button", { id: "export-cancel" });
    const confirmBtn = new MockElement("button", { id: "export-confirm" });
    card.appendChild(closeBtn);
    card.appendChild(radioGlb);
    card.appendChild(radioStl);
    card.appendChild(scopeEntire);
    card.appendChild(cancelBtn);
    card.appendChild(confirmBtn);
    modal.appendChild(card);

    body.appendChild(stage);
    body.appendChild(modal);

    const dialog = createExportDialog({
      modal,
      triggerBtn: trigger,
      collectScene: () => ({
        name: "Box",
        triangleCount: 2,
        unitKind: "part",
        scope: "entire",
        includedCount: 1,
        totalCount: 1,
      }),
    });

    trigger.focus();
    dialog.open(trigger);
    assert.equal(dialog.isOpen(), true);
    assert.equal(stage.inert, true);
    assert.equal(document.activeElement, radioGlb);

    // Tab wraps from confirmBtn back to closeBtn
    confirmBtn.focus();
    fireDocKeydown("Tab");
    assert.equal(document.activeElement, closeBtn);

    // Escape closes export dialog, clears inert, and returns focus to trigger
    fireDocKeydown("Escape");
    assert.equal(dialog.isOpen(), false);
    assert.equal(stage.inert, false);
    assert.equal(document.activeElement, trigger);
  } finally {
    globalThis.window = prevWindow;
    globalThis.document = prevDocument;
  }
});
