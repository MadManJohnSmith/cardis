import { escapeHtml } from "../../site/viewer/assembly_ui.js";

// --- Lightweight Headless DOM Mock for Testing -------------------------------

/**
 * Creates a minimal DOM element mock when running outside the browser (e.g. Node tests).
 *
 * @param {string} tag
 * @param {any} [ownerDoc=null]
 * @returns {any}
 */
export function createMockElement(tag, ownerDoc = null) {
  const tagName = String(tag).toUpperCase();
  const attributes = new Map();
  const listeners = new Map();
  const children = [];
  const classSet = new Set();

  const el = {
    tagName,
    nodeType: 1,
    ownerDocument: ownerDoc,
    parentNode: null,
    parentElement: null,
    style: {},
    dataset: {},
    value: "",
    disabled: false,
    checked: false,
    title: "",
    hidden: false,

    get className() {
      return Array.from(classSet).join(" ");
    },
    set className(val) {
      classSet.clear();
      if (val) {
        for (const c of String(val).trim().split(/\s+/)) {
          if (c) classSet.add(c);
        }
        attributes.set("class", Array.from(classSet).join(" "));
      } else {
        attributes.delete("class");
      }
    },

    classList: {
      add(...classes) {
        for (const c of classes) if (c) classSet.add(c);
        attributes.set("class", Array.from(classSet).join(" "));
      },
      remove(...classes) {
        for (const c of classes) classSet.delete(c);
        attributes.set("class", Array.from(classSet).join(" "));
      },
      toggle(c, force) {
        let res = false;
        if (force === true) {
          classSet.add(c);
          res = true;
        } else if (force === false) {
          classSet.delete(c);
          res = false;
        } else if (classSet.has(c)) {
          classSet.delete(c);
          res = false;
        } else {
          classSet.add(c);
          res = true;
        }
        attributes.set("class", Array.from(classSet).join(" "));
        return res;
      },
      contains(c) {
        return classSet.has(c);
      },
    },

    setAttribute(k, v) {
      const key = String(k).toLowerCase();
      const val = String(v);
      attributes.set(key, val);
      if (key === "class") el.className = val;
      if (key === "id") el.id = val;
      if (key === "value") el.value = val;
      if (key === "disabled") el.disabled = true;
      if (key === "hidden") el.hidden = true;
      if (key.startsWith("data-")) {
        const camel = key.slice(5).replace(/-([a-z])/g, (_, g) => g.toUpperCase());
        el.dataset[camel] = val;
      }
    },

    getAttribute(k) {
      const key = String(k).toLowerCase();
      if (key === "class") return el.className;
      if (key === "id") return el.id || null;
      if (key === "value") return el.value || null;
      return attributes.has(key) ? attributes.get(key) : null;
    },

    hasAttribute(k) {
      return attributes.has(String(k).toLowerCase());
    },

    removeAttribute(k) {
      const key = String(k).toLowerCase();
      attributes.delete(key);
      if (key === "disabled") el.disabled = false;
      if (key === "hidden") el.hidden = false;
    },

    get children() {
      return children.filter((c) => c && c.nodeType === 1);
    },

    get childNodes() {
      return [...children];
    },

    appendChild(child) {
      if (!child) return child;
      child.parentNode = el;
      child.parentElement = el;
      children.push(child);
      return child;
    },

    removeChild(child) {
      const idx = children.indexOf(child);
      if (idx !== -1) {
        children.splice(idx, 1);
        child.parentNode = null;
        child.parentElement = null;
      }
      return child;
    },

    replaceChildren(...newChildren) {
      for (const c of children) {
        c.parentNode = null;
        c.parentElement = null;
      }
      children.length = 0;
      for (const c of newChildren) {
        if (c) el.appendChild(c);
      }
    },

    addEventListener(event, fn) {
      const e = String(event).toLowerCase();
      if (!listeners.has(e)) listeners.set(e, []);
      listeners.get(e).push(fn);
    },

    removeEventListener(event, fn) {
      const e = String(event).toLowerCase();
      if (listeners.has(e)) {
        const list = listeners.get(e);
        const idx = list.indexOf(fn);
        if (idx !== -1) list.splice(idx, 1);
      }
    },

    dispatchEvent(ev) {
      const type = (ev && ev.type ? ev.type : String(ev)).toLowerCase();
      if (ev && !ev.target) ev.target = el;
      if (ev && !ev.currentTarget) ev.currentTarget = el;
      if (listeners.has(type)) {
        for (const fn of listeners.get(type)) {
          fn.call(el, ev);
        }
      }
      if (ev && ev.bubbles && el.parentNode && typeof el.parentNode.dispatchEvent === "function") {
        el.parentNode.dispatchEvent(ev);
      }
      return true;
    },

    click() {
      const ev = {
        type: "click",
        target: el,
        currentTarget: el,
        preventDefault() {},
        stopPropagation() {},
        bubbles: true,
      };
      el.dispatchEvent(ev);
    },

    focus() {
      if (el.disabled) return;
      if (ownerDoc) ownerDoc.activeElement = el;
      el.dispatchEvent({
        type: "focusin",
        target: el,
        currentTarget: el,
        preventDefault() {},
        stopPropagation() {},
        bubbles: true,
      });
    },

    closest(selector) {
      let cur = el;
      while (cur) {
        if (elementMatches(cur, selector)) return cur;
        cur = cur.parentElement;
      }
      return null;
    },

    _rawHtml: "",
    get innerHTML() {
      if (children.length > 0) {
        return children
          .map((c) => {
            if (c.outerHTML) return c.outerHTML;
            return c.textContent || "";
          })
          .join("");
      }
      return el._rawHtml;
    },
    set innerHTML(html) {
      el._rawHtml = String(html);
      // Clear children
      children.length = 0;
    },

    get outerHTML() {
      const tag = el.tagName.toLowerCase();
      const attrStrs = [];
      for (const [k, v] of attributes) {
        attrStrs.push(`${k}="${escapeHtml(v)}"`);
      }
      const attrPart = attrStrs.length > 0 ? " " + attrStrs.join(" ") : "";
      return `<${tag}${attrPart}>${el.innerHTML}</${tag}>`;
    },

    _text: "",
    get textContent() {
      if (children.length > 0) {
        return children.map((c) => c.textContent).join("");
      }
      return el._text || el._rawHtml.replace(/<[^>]+>/g, "");
    },
    set textContent(txt) {
      el._text = String(txt);
      el._rawHtml = escapeHtml(txt);
      children.length = 0;
    },

    querySelector(selector) {
      return queryMock(el, selector)[0] || null;
    },

    querySelectorAll(selector) {
      return queryMock(el, selector);
    },

    closest(selector) {
      const selectors = String(selector)
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      let cur = el;
      while (cur && cur.nodeType === 1) {
        for (const s of selectors) {
          if (elementMatches(cur, s)) return cur;
        }
        cur = cur.parentNode;
      }
      return null;
    },
  };

  return el;
}

/**
 * Minimal selector matcher for mock elements.
 * Supports: tag, #id, .class, [attr], [attr="val"]
 */
function elementMatches(el, sel) {
  if (!el || el.nodeType !== 1) return false;
  let s = sel.trim();
  if (s === "*") return true;

  // 1. Extract and test all [attr=val] or [attr] segments
  const attrRegex = /\[([^\]]+)\]/g;
  let match;
  while ((match = attrRegex.exec(s)) !== null) {
    const inner = match[1].trim();
    const eqIdx = inner.indexOf("=");
    if (eqIdx === -1) {
      if (!el.hasAttribute(inner)) return false;
    } else {
      const attr = inner.slice(0, eqIdx).trim();
      let val = inner.slice(eqIdx + 1).trim();
      if ((val.startsWith('"') && val.endsWith('"')) || (val.startsWith("'") && val.endsWith("'"))) {
        val = val.slice(1, -1);
      }
      if (el.getAttribute(attr) !== val) return false;
    }
  }
  // Strip attribute selectors
  s = s.replace(attrRegex, "").trim();
  if (!s) return true;

  // 2. Extract and test #id
  const hashIdx = s.indexOf("#");
  if (hashIdx !== -1) {
    const afterHash = s.slice(hashIdx + 1).split(".")[0];
    if (el.id !== afterHash) return false;
    s = s.slice(0, hashIdx) + s.slice(hashIdx + 1 + afterHash.length);
  }
  if (!s) return true;

  // 3. Extract and test .classes and tag
  const dotParts = s.split(".");
  const tagPart = dotParts[0].trim();
  if (tagPart && el.tagName.toLowerCase() !== tagPart.toLowerCase()) {
    return false;
  }

  for (let i = 1; i < dotParts.length; i++) {
    const c = dotParts[i].trim();
    if (c && !el.classList.contains(c)) return false;
  }

  return true;
}

function queryMock(root, selector) {
  const results = [];
  const parts = selector.trim().split(/\s+/);
  if (parts.length === 0) return results;

  function walk(node) {
    for (const child of node.children) {
      let matches = false;
      if (parts.length === 1) {
        matches = elementMatches(child, parts[0]);
      } else {
        if (elementMatches(child, parts[parts.length - 1])) {
          matches = true;
        }
      }
      if (matches) results.push(child);
      walk(child);
    }
  }

  walk(root);
  return results;
}

/**
 * Creates a minimal headless Document mock.
 */
export function createMinimalDocument() {
  const doc = {
    activeElement: null,
    createElement(tag) {
      return createMockElement(tag, doc);
    },
    getElementById(id) {
      return queryMock(doc.body, `#${id}`)[0] || null;
    },
    querySelector(sel) {
      return queryMock(doc.body, sel)[0] || null;
    },
    querySelectorAll(sel) {
      return queryMock(doc.body, sel);
    },
  };
  doc.body = createMockElement("BODY", doc);
  doc.activeElement = doc.body;
  return doc;
}
