import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const MD = require("../site/markdown.js");

function makeEl(tag, attrs = {}, children = []) {
  const map = new Map(Object.entries(attrs));
  const classes = new Set();
  const focusCalls = [];
  const scrollCalls = [];
  const listeners = new Map();
  const el = {
    tagName: tag.toUpperCase(),
    textContent: "",
    dataset: {},
    focusCalls,
    scrollCalls,
    classList: {
      toggle(cls, force) {
        if (force) classes.add(cls);
        else classes.delete(cls);
        return classes.has(cls);
      },
      contains(cls) {
        return classes.has(cls);
      },
    },
    hasAttribute(k) {
      return map.has(k);
    },
    getAttribute(k) {
      return map.has(k) ? map.get(k) : null;
    },
    setAttribute(k, v) {
      map.set(k, String(v));
    },
    removeAttribute(k) {
      map.delete(k);
    },
    querySelector(selector) {
      if (selector.includes("h1")) {
        return children.find((c) => /^H[1-6]$/.test(c.tagName)) || null;
      }
      return null;
    },
    querySelectorAll() {
      return children;
    },
    scrollIntoView(opts) {
      scrollCalls.push(opts);
    },
    focus(opts) {
      focusCalls.push(opts);
    },
    addEventListener(type, fn) {
      listeners.set(type, fn);
    },
    _listeners: listeners,
  };
  if (attrs["data-id"] !== undefined) {
    el.dataset.id = attrs["data-id"];
  }
  return el;
}

test("markdown.js preserves Node exports and markdown rendering without a DOM", () => {
  assert.equal(typeof MD.renderMarkdown, "function");
  assert.equal(typeof MD.inline, "function");
  assert.equal(typeof MD.slug, "function");
  assert.equal(typeof MD.siteRoute, "function");

  const html = MD.renderMarkdown("# Hello World\n\nSee [Header](header.md).", {
    path: "docs/format/README.md",
    route: MD.siteRoute,
  });
  assert.match(html, /<h1 id="hello-world">Hello World<\/h1>/);
  assert.match(html, /href="docs\.html#format\/header"/);
  assert.equal(MD.slug("Magic Bytes & Header"), "magic-bytes--header");
});

test("isSpanish and statusText produce concise localized EN and ES messages", () => {
  const enDoc = { documentElement: { lang: "en" } };
  const esDoc = { documentElement: { lang: "es" } };

  assert.equal(MD.isSpanish(enDoc), false);
  assert.equal(MD.isSpanish(esDoc), true);
  assert.equal(MD.isSpanish(null), false);

  assert.equal(MD.statusText("loading", { title: "Header" }, enDoc), "Loading Header…");
  assert.equal(MD.statusText("loaded", { title: "Header" }, enDoc), "Loaded Header.");
  assert.equal(MD.statusText("loadingResults", {}, esDoc), "Cargando los resultados completos…");
  assert.equal(MD.statusText("loadedResults", {}, esDoc), "Resultados técnicos completos cargados.");
  assert.equal(MD.statusText("searching", {}, enDoc), "Searching documentation…");
  assert.equal(MD.statusText("searching", {}, esDoc), "Buscando en la documentación…");

  assert.equal(MD.statusText("searchResults", { count: 0, query: "xyz" }, enDoc), 'No matches for "xyz".');
  assert.equal(MD.statusText("searchResults", { count: 1, query: "magic" }, enDoc), '1 match for "magic".');
  assert.equal(MD.statusText("searchResults", { count: 60, capped: true, query: "header" }, enDoc), '60+ matches for "header".');
  assert.equal(MD.statusText("searchResults", { count: 0, query: "xyz" }, esDoc), 'Sin resultados para "xyz".');
  assert.equal(MD.statusText("searchResults", { count: 1, query: "malla" }, esDoc), '1 resultado para "malla".');
  assert.equal(MD.statusText("searchResults", { count: 5, query: "malla" }, esDoc), '5 resultados para "malla".');
});

test("announceStatus clears synchronously and updates textContent asynchronously", async () => {
  const statusEl = makeEl("div");
  statusEl.textContent = "stale";
  MD.announceStatus(statusEl, "Loading Header…");
  assert.equal(statusEl.textContent, "");
  MD.announceStatus(statusEl, "Loaded Header.");
  assert.equal(statusEl.textContent, "");

  await new Promise((resolve) => setTimeout(resolve, 15));
  assert.equal(statusEl.textContent, "Loaded Header.");

  MD.announceStatus(statusEl, "");
  assert.equal(statusEl.textContent, "");
});

test("focusTarget sets tabindex=-1, scrolls, focuses with preventScroll, and falls back safely", () => {
  const heading = makeEl("h2", { id: "magic-bytes" });
  const container = makeEl("div", { id: "doc-body" }, [heading]);
  const doc = {
    getElementById(id) {
      return id === "magic-bytes" ? heading : null;
    },
  };

  const focused = MD.focusTarget("#magic-bytes", { document: doc, behavior: "auto" });
  assert.equal(focused, heading);
  assert.equal(heading.getAttribute("tabindex"), "-1");
  assert.equal(heading.scrollCalls.length, 1);
  assert.deepEqual(heading.scrollCalls[0], { behavior: "auto", block: "start" });
  assert.deepEqual(heading.focusCalls, [{ preventScroll: true }]);

  // Fallback to first heading in container when target is absent
  const firstHeading = MD.focusTarget("missing", { document: doc, container, scroll: false });
  assert.equal(firstHeading, heading);
  assert.equal(heading.scrollCalls.length, 1);
  assert.equal(heading.focusCalls.length, 2);

  // Fallback to container itself when container has no headings
  const emptyContainer = makeEl("div", { id: "doc-body" }, []);
  const fallback = MD.focusTarget(null, { container: emptyContainer, scroll: false });
  assert.equal(fallback, emptyContainer);
  assert.equal(emptyContainer.getAttribute("tabindex"), "-1");
  assert.equal(emptyContainer.focusCalls.length, 1);

  // Older browser fallback when focus({ preventScroll: true }) throws
  const legacyHeading = makeEl("h2", { id: "legacy" });
  let plainFocusCalled = false;
  legacyHeading.focus = (opts) => {
    if (opts && opts.preventScroll) throw new TypeError("unsupported");
    plainFocusCalled = true;
  };
  MD.focusTarget(legacyHeading, { scroll: false });
  assert.equal(plainFocusCalled, true);
});

test("bindAnchorFocus intercepts in-doc anchors and respects ignoreSelector", () => {
  const target = makeEl("h2", { id: "section-a" });
  const doc = { getElementById: (id) => (id === "section-a" ? target : null) };
  const root = makeEl("div");
  MD.bindAnchorFocus(root, { document: doc, ignoreSelector: ".search-hits", behavior: "auto" });

  const clickHandler = root._listeners.get("click");
  assert.equal(typeof clickHandler, "function");

  let prevented = false;
  const anchor = {
    closest(sel) {
      if (sel === "a[href^='#']") return this;
      return null;
    },
    getAttribute(attr) {
      return attr === "href" ? "#section-a" : null;
    },
  };
  clickHandler({
    button: 0,
    target: anchor,
    preventDefault() {
      prevented = true;
    },
  });
  assert.equal(prevented, true);
  assert.equal(target.getAttribute("tabindex"), "-1");
  assert.equal(target.focusCalls.length, 1);

  // Ignored link inside .search-hits must not be intercepted
  let ignoredPrevented = false;
  const searchAnchor = {
    closest(sel) {
      if (sel === "a[href^='#']") return this;
      if (sel === ".search-hits") return {};
      return null;
    },
    getAttribute() {
      return "#section-a";
    },
  };
  clickHandler({
    button: 0,
    target: searchAnchor,
    preventDefault() {
      ignoredPrevented = true;
    },
  });
  assert.equal(ignoredPrevented, false);
});

test("setActiveLink sets aria-current='page' only on the active #toc link", () => {
  const linkA = makeEl("a", { "data-id": "architecture" });
  const linkB = makeEl("a", { "data-id": "format/header" });
  const toc = makeEl("nav", {}, [linkA, linkB]);

  const first = MD.setActiveLink(toc, "architecture");
  assert.equal(first, linkA);
  assert.equal(linkA.classList.contains("active"), true);
  assert.equal(linkA.getAttribute("aria-current"), "page");
  assert.equal(linkB.classList.contains("active"), false);
  assert.equal(linkB.getAttribute("aria-current"), null);

  const second = MD.setActiveLink(toc, "format/header");
  assert.equal(second, linkB);
  assert.equal(linkA.classList.contains("active"), false);
  assert.equal(linkA.getAttribute("aria-current"), null);
  assert.equal(linkB.classList.contains("active"), true);
  assert.equal(linkB.getAttribute("aria-current"), "page");
});

test("renderMarkdown wraps fenced code blocks in .codebox.md-codebox with localized copy button", () => {
  const enDoc = { documentElement: { lang: "en" } };
  const esDoc = { documentElement: { lang: "es" } };

  const enHtml = MD.renderMarkdown("```bash\ncardis-inspect model.CATPart --json\n```", { document: enDoc });
  assert.match(enHtml, /<div class="codebox md-codebox">/);
  assert.match(enHtml, /<div class="md-code-head">/);
  assert.match(enHtml, /<span class="lang">bash<\/span>/);
  assert.match(enHtml, /<button class="copy" type="button" aria-label="Copy bash code">Copy<\/button>/);
  assert.match(enHtml, /<pre class="md-code"[^>]*><code>cardis-inspect model\.CATPart --json<\/code><\/pre>/);
  assert.doesNotMatch(enHtml, /<pre class="md-code"[^>]*><span class="lang">/);

  const esHtml = MD.renderMarkdown("```python\nprint(1)\n```", { document: esDoc });
  assert.match(esHtml, /<button class="copy" type="button" aria-label="Copiar código python">Copiar<\/button>/);
});

test("stripMarkdown removes formatting tokens while preserving readable text and identifiers", () => {
  assert.equal(
    MD.stripMarkdown("| `V5_CFV2\\0` | **1,480/1,818 = 81.4%** | [Details](docs/results.md) |"),
    "V5_CFV2\\0 · 1,480/1,818 = 81.4% · Details"
  );
  assert.equal(
    MD.stripMarkdown("> **Note:** _italic_ and *emphasis* with `inline_code`"),
    "Note: italic and emphasis with inline_code"
  );
  assert.equal(MD.stripMarkdown("### `header` and **1,818/1,824**"), "header and 1,818/1,824");
});
