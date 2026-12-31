import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

const REPO_ROOT = path.resolve(import.meta.dirname, "..");
const COMMON_JS = fs.readFileSync(path.join(REPO_ROOT, "site", "common.js"), "utf8");
const EVIDENCE_HTML = fs.readFileSync(path.join(REPO_ROOT, "site", "evidence.html"), "utf8");

function runCommonJs(lang) {
  const byId = new Map();
  const docListeners = {};
  function makeNode(tag) {
    const attrs = new Map();
    let text = "";
    const node = {
      tagName: tag.toUpperCase(),
      className: "",
      parentNode: null,
      get id() { return attrs.get("id") || ""; },
      set id(v) { attrs.set("id", String(v)); byId.set(String(v), node); },
      get textContent() { return text; },
      set textContent(v) { text = String(v); },
      setAttribute(k, v) { attrs.set(k, String(v)); },
      getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
    };
    return node;
  }

  const body = {
    appendChild(el) {
      el.parentNode = body;
      return el;
    },
  };

  let rafSeq = 0;
  const rafQueue = new Map();
  const flushRaf = () => {
    const fns = Array.from(rafQueue.values());
    rafQueue.clear();
    for (const fn of fns) fn();
  };

  let clipboardOk = true;
  const sandbox = {
    window: { addEventListener() {} },
    location: { pathname: "/index.html" },
    navigator: {
      languages: ["en"],
      clipboard: {
        writeText() {
          return clipboardOk ? Promise.resolve() : Promise.reject(new Error("denied"));
        },
      },
    },
    document: {
      documentElement: { lang, getAttribute: () => null, setAttribute() {} },
      body,
      currentScript: null,
      getElementById: (id) => byId.get(id) || null,
      createElement: (tag) => makeNode(tag),
      querySelector: () => null,
      querySelectorAll: () => [],
      addEventListener(type, fn) {
        if (!docListeners[type]) docListeners[type] = [];
        docListeners[type].push(fn);
      },
    },
    requestAnimationFrame(fn) {
      const id = ++rafSeq;
      rafQueue.set(id, fn);
      return id;
    },
    cancelAnimationFrame(id) {
      rafQueue.delete(id);
    },
    setTimeout,
    clearTimeout,
  };
  sandbox.globalThis = sandbox;
  vm.runInNewContext(COMMON_JS, sandbox);
  return {
    sandbox,
    byId,
    docListeners,
    flushRaf,
    setClipboardOk(v) { clipboardOk = v; },
  };
}

for (const [lang, expectedDone, expectedFail] of [
  ["en", "Copied", "Copy failed"],
  ["es", "Copiado", "No se pudo copiar"],
]) {
  test(`common.js live regions, re-announcement, and copy handler (${lang})`, async () => {
    const { sandbox, byId, docListeners, flushRaf, setClipboardOk } = runCommonJs(lang);
    const statusEl = byId.get("cardis-status-live");
    const alertEl = byId.get("cardis-alert-live");

    assert.equal(statusEl.className, "sr");
    assert.equal(statusEl.getAttribute("role"), "status");
    assert.equal(statusEl.getAttribute("aria-live"), "polite");
    assert.equal(statusEl.getAttribute("aria-atomic"), "true");

    assert.equal(alertEl.className, "sr");
    assert.equal(alertEl.getAttribute("role"), "alert");
    assert.equal(alertEl.getAttribute("aria-live"), "assertive");
    assert.equal(alertEl.getAttribute("aria-atomic"), "true");

    // Repeated identical announcements clear synchronously and write on next rAF
    sandbox.window.CARDIS.announceStatus("Hello");
    assert.equal(statusEl.textContent, "");
    flushRaf();
    assert.equal(statusEl.textContent, "Hello");

    sandbox.window.CARDIS.announceStatus("Hello");
    assert.equal(statusEl.textContent, "");
    flushRaf();
    assert.equal(statusEl.textContent, "Hello");

    // Assertive alert mode
    sandbox.window.CARDIS.announceStatus("Load failed", { assertive: true });
    flushRaf();
    assert.equal(alertEl.textContent, "Load failed");

    // Copy button click (success twice, then failure)
    const copyBtn = {
      textContent: "Copy",
      closest: (sel) => (sel === ".copy" ? copyBtn : null),
      parentNode: {
        querySelector: () => ({
          textContent: "pip install cardis",
          querySelectorAll: () => [{ textContent: "pip install cardis" }],
        }),
      },
    };

    docListeners.click[0]({ target: copyBtn });
    await new Promise((r) => setTimeout(r, 0));
    flushRaf();
    assert.equal(statusEl.textContent, expectedDone);

    docListeners.click[0]({ target: copyBtn });
    await new Promise((r) => setTimeout(r, 0));
    assert.equal(statusEl.textContent, "");
    flushRaf();
    assert.equal(statusEl.textContent, expectedDone);

    setClipboardOk(false);
    docListeners.click[0]({ target: copyBtn });
    await new Promise((r) => setTimeout(r, 0));
    flushRaf();
    assert.equal(statusEl.textContent, expectedFail);

    if (copyBtn._copyTimer) clearTimeout(copyBtn._copyTimer);
  });
}

test("common.js copies only <code> text for .md-codebox blocks without .cmd spans", async () => {
  let copiedText = "";
  const { sandbox, byId, docListeners, flushRaf } = runCommonJs("en");
  sandbox.navigator.clipboard.writeText = (t) => {
    copiedText = t;
    return Promise.resolve();
  };

  const preEl = {
    textContent: "BASH\ncardis-inspect model.CATPart",
    querySelectorAll: () => [],
    querySelector: (sel) => (sel === "code" ? { textContent: "cardis-inspect model.CATPart" } : null),
  };
  const codeboxEl = {
    querySelector: (sel) => (sel === "pre" ? preEl : null),
  };
  const mdCopyBtn = {
    textContent: "Copy",
    closest: (sel) => (sel === ".copy" ? mdCopyBtn : sel === ".codebox" ? codeboxEl : null),
    parentNode: { querySelector: () => null },
  };

  docListeners.click[0]({ target: mdCopyBtn });
  await new Promise((r) => setTimeout(r, 0));
  flushRaf();

  assert.equal(copiedText, "cardis-inspect model.CATPart");
  assert.equal(mdCopyBtn.textContent, "Copied");
  assert.equal(byId.get("cardis-status-live").textContent, "Copied");
  if (mdCopyBtn._copyTimer) clearTimeout(mdCopyBtn._copyTimer);
});

test("evidence.html debounces search updates, writes #ev-count once, and announces sort", async () => {
  const scripts = [...EVIDENCE_HTML.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]);
  assert.ok(scripts.length >= 2);
  const evJs = scripts[scripts.length - 1];

  const listeners = {};
  const countWrites = [];
  const announcements = [];
  function makeEl(id) {
    let text = "";
    return {
      id,
      value: "",
      hidden: true,
      innerHTML: "",
      get textContent() { return text; },
      set textContent(v) { text = String(v); if (id === "ev-count") countWrites.push(text); },
      addEventListener(type, fn) {
        if (!listeners[id]) listeners[id] = {};
        listeners[id][type] = fn;
      },
      querySelector: () => null,
      querySelectorAll: () => [],
      focus() {},
    };
  }

  const els = {
    "ev-tabs": makeEl("ev-tabs"),
    "ev-search": makeEl("ev-search"),
    "ev-search-clear": makeEl("ev-search-clear"),
    "ev-count": makeEl("ev-count"),
    "ev-note": makeEl("ev-note"),
    "ev-table": makeEl("ev-table"),
  };

  const timers = new Map();
  let timerSeq = 0;
  const rowsData = Array.from({ length: 450 }, (_, i) => [
    "claim-" + i,
    i % 2 === 0 ? "pass" : "fail",
  ]);

  const sandbox = {
    Map,
    Array,
    String,
    Number,
    Error,
    AbortController,
    isFinite,
    parseFloat,
    isNaN,
    encodeURIComponent,
    decodeURIComponent,
    setTimeout(fn, ms) {
      const id = ++timerSeq;
      timers.set(id, { fn, ms });
      return id;
    },
    clearTimeout(id) { timers.delete(id); },
    fetch(url) {
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve(
          url.includes("manifest.json")
            ? { tables: [{ id: "t1", title: "T1", data: "t1.json", note: "n", source: "s" }] }
            : { columns: ["Claim", "Result"], rows: rowsData }
        ),
      });
    },
    window: {
      location: { hash: "" },
      addEventListener() {},
      CARDIS: {
        announceStatus(msg, opts) { announcements.push({ msg, opts }); },
      },
    },
    document: {
      getElementById: (id) => els[id] || null,
    },
  };
  vm.runInNewContext(evJs, sandbox);

  await new Promise((r) => setTimeout(r, 10));
  assert.equal(countWrites[countWrites.length - 1], "450 / 450 rows · showing first 400");
  assert.equal(countWrites.filter((w) => w === "450 / 450 rows").length, 0);
  countWrites.length = 0;

  // Rapid typing debounces
  els["ev-search"].value = "p";
  listeners["ev-search"].input();
  els["ev-search"].value = "pa";
  listeners["ev-search"].input();
  els["ev-search"].value = "pass";
  listeners["ev-search"].input();
  assert.deepEqual(countWrites, []);

  for (const item of Array.from(timers.values())) item.fn();
  timers.clear();
  assert.deepEqual(countWrites, ["225 / 450 rows"]);

  // Column sort runs immediately and announces sort order
  listeners["ev-table"].click({
    target: { closest: (sel) => (sel.includes("data-c") ? { getAttribute: () => "0" } : null) },
  });
  assert.deepEqual(announcements, [{ msg: "Sorted by Claim, ascending", opts: undefined }]);
});
