import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { t } from "../site/viewer/i18n_helper.js";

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

test("common.js announces inside the open modal dialog, and on the page otherwise", () => {
  const { sandbox, byId, flushRaf } = runCommonJs("en");
  const page = byId.get("cardis-status-live");
  const alert = byId.get("cardis-alert-live");
  const inDialog = { textContent: "" };
  sandbox.document.querySelector = (sel) => (sel === "dialog[open] [data-status-live]" ? inDialog : null);

  sandbox.window.CARDIS.announceStatus("Exporting…");
  flushRaf();
  assert.equal(inDialog.textContent, "Exporting…");
  assert.equal(page.textContent, "");

  sandbox.window.CARDIS.announceStatus("Failed", { assertive: true });
  flushRaf();
  assert.equal(alert.textContent, "Failed");

  sandbox.document.querySelector = () => null;
  sandbox.window.CARDIS.announceStatus("Link copied");
  flushRaf();
  assert.equal(page.textContent, "Link copied");
});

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

const VIEWER_JS = fs.readFileSync(path.join(REPO_ROOT, "site", "viewer", "viewer.js"), "utf8");
const VIEWER_I18N_JS = fs.readFileSync(path.join(REPO_ROOT, "site", "viewer", "i18n.js"), "utf8");

function extractFunction(source, signature) {
  const start = source.indexOf(signature);
  assert.notEqual(start, -1, `Could not find ${signature} in viewer.js`);
  const parenStart = source.indexOf("(", start);
  let parenDepth = 0;
  let parenEnd = parenStart;
  for (let i = parenStart; i < source.length; i++) {
    if (source[i] === "(") parenDepth += 1;
    else if (source[i] === ")") {
      parenDepth -= 1;
      if (parenDepth === 0) {
        parenEnd = i;
        break;
      }
    }
  }
  const braceStart = source.indexOf("{", parenEnd);
  let depth = 0;
  let inSingle = false;
  let inDouble = false;
  let inTemplate = false;
  let escaped = false;
  for (let i = braceStart; i < source.length; i++) {
    const ch = source[i];
    if (escaped) {
      escaped = false;
      continue;
    }
    if (ch === "\\") {
      escaped = true;
      continue;
    }
    if (!inDouble && !inTemplate && ch === "'") inSingle = !inSingle;
    else if (!inSingle && !inTemplate && ch === '"') inDouble = !inDouble;
    else if (!inSingle && !inDouble && ch === "`") inTemplate = !inTemplate;
    else if (!inSingle && !inDouble && !inTemplate) {
      if (ch === "{") depth += 1;
      else if (ch === "}") {
        depth -= 1;
        if (depth === 0) return source.slice(start, i + 1);
      }
    }
  }
  throw new Error(`Unclosed function body for ${signature}`);
}

function makeViewerHarness(lang) {
  const { sandbox: commonSandbox, byId, flushRaf } = runCommonJs(lang);

  // Load viewer/i18n.js into the same window/document environment when Spanish
  const i18nSandbox = {
    window: commonSandbox.window,
    document: {
      documentElement: { lang },
      body: { nodeType: 1, tagName: "BODY", firstChild: null, getAttribute: () => null },
      querySelector: () => null,
    },
    MutationObserver: class {
      observe() {}
    },
  };
  vm.runInNewContext(VIEWER_I18N_JS, i18nSandbox);

  const rawAnnounce = commonSandbox.window.CARDIS.announceStatus;
  const announced = [];
  commonSandbox.window.CARDIS.announceStatus = function (msg, opts) {
    announced.push({ msg, opts });
    return rawAnnounce(msg, opts);
  };

  function makeEl(initialText = "") {
    const attrs = new Map();
    const classes = new Set();
    return {
      hidden: true,
      textContent: initialText,
      innerHTML: "",
      disabled: false,
      style: {},
      setAttribute(k, v) { attrs.set(k, String(v)); },
      getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
      classList: {
        toggle(cls, force) {
          if (force) classes.add(cls);
          else classes.delete(cls);
        },
        contains(cls) { return classes.has(cls); },
      },
    };
  }

  const els = {
    massPanel: makeEl(),
    massExtents: makeEl("—"),
    massArea: makeEl("—"),
    massVolume: makeEl("—"),
    massCog: makeEl("—"),
    massWeight: makeEl("—"),
    massNotice: makeEl(),
    cogToggle: makeEl(),
    sceneLoader: makeEl(),
    sceneLoaderTitle: makeEl(
      lang === "es"
        ? "Cargando la vista previa del submarino S42…"
        : "Loading S42 submarine mesh preview…",
    ),
    sceneLoaderFill: makeEl(),
    sceneLoaderBar: makeEl(),
    sceneLoaderCount: makeEl(),
    sceneLoaderPct: makeEl(),
    qualityBadge: makeEl(),
    shareMsg: makeEl(),
  };
  const measureReadout = makeEl();
  const shareModalStatus = makeEl();

  let clipboardShouldSucceed = true;
  const timers = [];
  const extracted = [
    'let currentMassSummary = null;',
    'let lastAnnouncedMassNotice = "";',
    'let measureStatusRafId = 0;',
    'const sceneLoaderAnnounceState = { active: false, lastMilestone: -1, total: 0, title: "" };',
    'let restoreCanvasFocusAfterLoader = false;',
    'let displayUnit = "mm";',
    'let massDensityValid = true;',
    'let massMaterialId = "aluminum-6061";',
    'let massDensityGcm3 = 2.7;',
    'let showCogMarker = false;',
    'let shareMsgTimer = null;',
    'const SHARE_MSG_TIMEOUT_MS = 5000;',
    'const viewerState = { mode: "part", massProperties: null };',
    extractFunction(VIEWER_JS, "function translateViewerText("),
    extractFunction(VIEWER_JS, "function announceViewerStatus("),
    extractFunction(VIEWER_JS, "function clearMassProperties("),
    extractFunction(VIEWER_JS, "function renderMassProperties("),
    extractFunction(VIEWER_JS, "function showSceneLoader("),
    extractFunction(VIEWER_JS, "function hideSceneLoader("),
    extractFunction(VIEWER_JS, "function renderQualityBadge("),
    extractFunction(VIEWER_JS, "function setMeasureStatus("),
    extractFunction(VIEWER_JS, "function sayShare("),
    extractFunction(VIEWER_JS, "async function copyFieldText("),
    'this.api = { announceViewerStatus, clearMassProperties, renderMassProperties, showSceneLoader, hideSceneLoader, renderQualityBadge, setMeasureStatus, sayShare, copyFieldText, setDensityInvalid: () => { massDensityValid = false; massDensityGcm3 = null; } };',
  ].join("\n\n");

  const viewerSandbox = {
    window: commonSandbox.window,
    document: {
      documentElement: { lang },
      execCommand: () => false,
    },
    navigator: {
      clipboard: {
        writeText() {
          return clipboardShouldSucceed
            ? Promise.resolve()
            : Promise.reject(new Error("denied"));
        },
      },
    },
    els,
    measureReadout,
    shareModalStatus,
    t: (key, params) => t(key, params, { lang }),
    requestAnimationFrame: commonSandbox.requestAnimationFrame,
    cancelAnimationFrame: commonSandbox.cancelAnimationFrame,
    escapeHtml: (s) => String(s),
    isSpanish: () => lang === "es",
    disposeCogMarker() {},
    syncCogMarker() {},
    formatExtents: () => "10 × 10 × 10 mm",
    formatMassArea: () => "600 mm²",
    formatMassVolume: () => "1000 mm³",
    formatArea: () => "600 mm²",
    formatVolume: () => "1000 mm³",
    formatPoint: () => "0, 0, 0 mm",
    formatMass: () => "2.7 g",
    computeMassGrams: () => 2.7,
    formatInvalidVolumeNotice: (reason) =>
      reason === "open_shell"
        ? "Open shell — volume, center of gravity, and mass are withheld because the mesh is not closed."
        : "Not a closed solid — volume, center of gravity, and mass are withheld.",
    qualityBadges: (q) => (q && q.badges ? q.badges : []),
    esc: (s) => String(s),
    setTimeout(fn, ms) {
      const id = timers.length + 1;
      timers.push({ id, fn, ms, cleared: false });
      return id;
    },
    clearTimeout(id) {
      const t = timers.find((x) => x.id === id);
      if (t) t.cleared = true;
    },
  };
  vm.runInNewContext(extracted, viewerSandbox);

  return {
    api: viewerSandbox.api,
    els,
    measureReadout,
    shareModalStatus,
    announced,
    statusLiveEl: byId.get("cardis-status-live"),
    alertLiveEl: byId.get("cardis-alert-live"),
    flushRaf,
    setClipboardOk(v) { clipboardShouldSucceed = v; },
  };
}

for (const lang of ["en", "es"]) {
  test(`viewer status call sites route through shared announcer (${lang})`, async () => {
    const h = makeViewerHarness(lang);
    const isEs = lang === "es";

    // 0. A closed mesh with an invalid density withholds mass and announces once.
    const closed = {
      bounding_box: { min: [0, 0, 0], max: [10, 10, 10] },
      mass_properties: { surface_area: 600, volume: 1000, centroid: [5, 5, 5], volume_valid: true },
    };
    h.api.setDensityInvalid();
    h.api.renderMassProperties(closed);
    h.api.renderMassProperties(closed);
    assert.equal(h.els.massWeight.textContent, "—");
    assert.equal(h.announced.length, 1);
    h.announced.length = 0;

    // 1. renderMassProperties invalid volume notice
    h.api.renderMassProperties({
      bounding_box: { min: [0, 0, 0], max: [10, 10, 10] },
      mass_properties: {
        surface_area: 600,
        volume_valid: false,
        volume_invalid_reason: "open_shell",
      },
    });
    assert.equal(h.els.massNotice.hidden, false);
    assert.equal(h.announced.length, 1);
    const expectedMass = isEs
      ? "Cáscara abierta — el volumen, el centro de gravedad y la masa se omiten porque la malla no está cerrada."
      : "Open shell — volume, center of gravity, and mass are withheld because the mesh is not closed.";
    assert.equal(h.announced[0].msg, expectedMass);
    h.flushRaf();
    assert.equal(h.statusLiveEl.textContent, expectedMass);

    // Re-rendering with same invalid reason (e.g., unit/density change) does not spam
    h.api.renderMassProperties({
      bounding_box: { min: [0, 0, 0], max: [10, 10, 10] },
      mass_properties: {
        surface_area: 600,
        volume_valid: false,
        volume_invalid_reason: "open_shell",
      },
    });
    assert.equal(h.announced.length, 1);

    // Clearing and re-rendering announces again
    h.api.clearMassProperties();
    h.api.renderMassProperties({
      bounding_box: { min: [0, 0, 0], max: [10, 10, 10] },
      mass_properties: {
        surface_area: 600,
        volume_valid: false,
        volume_invalid_reason: "open_shell",
      },
    });
    assert.equal(h.announced.length, 2);

    // 2. showSceneLoader & hideSceneLoader throttling (start, 25% milestones, completion)
    h.announced.length = 0;
    for (let i = 0; i <= 20; i++) {
      h.api.showSceneLoader(i, 20);
    }
    assert.equal(h.els.sceneLoader.hidden, false);
    assert.equal(h.els.sceneLoaderBar.getAttribute("aria-valuenow"), "100");
    assert.equal(h.announced.length, 5, "should announce start, 25%, 50%, 75%, and 100% only");
    assert.match(h.announced[0].msg, isEs ? /0 \/ 20 piezas, 0%/ : /0 \/ 20 parts, 0%/);
    assert.match(h.announced[1].msg, isEs ? /Progreso de carga: 25%/ : /Loading progress: 25%/);
    assert.match(h.announced[2].msg, isEs ? /Progreso de carga: 50%/ : /Loading progress: 50%/);
    assert.match(h.announced[3].msg, isEs ? /Progreso de carga: 75%/ : /Loading progress: 75%/);
    assert.match(h.announced[4].msg, isEs ? /Carga completa: 20 \/ 20 piezas \(100%\)/ : /Loading complete: 20 \/ 20 parts \(100%\)/);

    // hideSceneLoader after 100% does not double-announce
    h.api.hideSceneLoader({ announceComplete: true });
    assert.equal(h.els.sceneLoader.hidden, true);
    assert.equal(h.announced.length, 5);

    // hideSceneLoader({ announceComplete: true }) announces completion if stopped before 100%
    h.announced.length = 0;
    h.api.showSceneLoader(0, 10);
    h.api.showSceneLoader(5, 10);
    h.api.hideSceneLoader({ announceComplete: true });
    assert.equal(h.announced.length, 3);
    assert.match(h.announced[2].msg, isEs ? /Carga completa/ : /Loading complete/);

    // hideSceneLoader() without announceComplete (e.g. clearScene) does not announce completion
    h.announced.length = 0;
    h.api.showSceneLoader(0, 10);
    h.api.hideSceneLoader();
    assert.equal(h.announced.length, 1);

    // 3. renderQualityBadge
    h.announced.length = 0;
    h.api.renderQualityBadge({
      quality: {
        badges: [{ kind: "warn", title: "Skipped", text: "Partial mesh · 3 skipped" }],
      },
    });
    assert.equal(h.els.qualityBadge.hidden, false);
    assert.equal(h.announced.length, 1);
    assert.equal(
      h.announced[0].msg,
      isEs
        ? "Malla parcial · 3 omitidos. La malla se puede ver, pero algunas superficies se omitieron o se estimaron."
        : "Partial mesh · 3 skipped. Mesh is viewable, but some surfaces were skipped or estimated.",
    );
    h.api.renderQualityBadge(null);
    assert.equal(h.els.qualityBadge.hidden, true);
    assert.equal(h.announced.length, 1);

    // 4. setMeasureStatus
    h.announced.length = 0;
    h.api.setMeasureStatus("Distance: click or press Enter/Space on the 3D view for a first point", false);
    // #measure-readout is its own mounted live region (#1551): it shows and hides
    // through .sr-only and is not repeated through the shared announcer.
    assert.equal(h.measureReadout.classList.contains("sr-only"), false);
    h.flushRaf();
    assert.equal(
      h.measureReadout.textContent,
      "Distance: click or press Enter/Space on the 3D view for a first point",
    );
    assert.equal(h.announced.length, 0);
    h.api.setMeasureStatus("", false);
    assert.equal(h.measureReadout.classList.contains("sr-only"), true);
    assert.equal(h.measureReadout.textContent, "");
    assert.equal(h.announced.length, 0);

    // 5. sayShare
    h.announced.length = 0;
    h.api.sayShare("Link copied. It opens this part with this angle and cut.");
    assert.equal(h.els.shareMsg.hidden, false);
    assert.equal(h.announced.length, 1);
    const expectedShare = isEs
      ? "Enlace copiado. Abre esta pieza con este ángulo y este corte."
      : "Link copied. It opens this part with this angle and cut.";
    assert.equal(h.announced[0].msg, expectedShare);

    // 6. copyFieldText + repeated identical re-announcement via rAF
    h.announced.length = 0;
    const inputEl = { value: "https://example.com/view", select() {} };
    await h.api.copyFieldText(inputEl, "Direct link copied.");
    assert.equal(h.shareModalStatus.hidden, false);
    const expectedCopy = isEs ? "Enlace directo copiado." : "Direct link copied.";
    assert.equal(h.announced[0].msg, expectedCopy);
    h.flushRaf();
    assert.equal(h.statusLiveEl.textContent, expectedCopy);

    // Triggering the identical copy action again clears synchronously and re-announces on next rAF
    await h.api.copyFieldText(inputEl, "Direct link copied.");
    assert.equal(h.statusLiveEl.textContent, "");
    h.flushRaf();
    assert.equal(h.statusLiveEl.textContent, expectedCopy);

    // Clipboard failure fallback message
    h.setClipboardOk(false);
    await h.api.copyFieldText(inputEl, "Direct link copied.");
    const expectedFallback = isEs
      ? "Selecciona y copia el texto de arriba."
      : "Select and copy the text above.";
    assert.equal(h.announced[h.announced.length - 1].msg, expectedFallback);

    // Assertive alert option routes to #cardis-alert-live
    h.api.announceViewerStatus("Export failed: disk full", { assertive: true });
    h.flushRaf();
    assert.equal(
      h.alertLiveEl.textContent,
      isEs ? "Error al exportar: disk full" : "Export failed: disk full",
    );
  });
}

