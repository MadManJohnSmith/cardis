import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

const REPO_ROOT = path.resolve(import.meta.dirname, "..");
const LICENSING_JS = fs.readFileSync(path.join(REPO_ROOT, "site", "licensing.js"), "utf8");

function runLicensingJs({ lang = "en", clipboardMode = "resolve" } = {}) {
  const listeners = {};
  const announcements = [];
  const clipboardWrites = [];
  let selectedNode = null;
  const timers = new Map();
  let timerSeq = 0;

  function makeEl(id, tagName = "DIV", initialValue = "") {
    const attrs = new Map();
    const el = {
      id,
      tagName,
      value: initialValue,
      textContent: "",
      href: "",
      hidden: id === "inquiry-confirmation",
      disabled: id === "copy-inquiry-draft" || id === "copy-inquiry-email",
      focused: false,
      dataset: id === "licensing-inquiry-form" ? { contact: "alandanielsalas@gmail.com" } : {},
      elements: {},
      setAttribute(k, v) { attrs.set(k, String(v)); },
      getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
      removeAttribute(k) { attrs.delete(k); },
      focus() { el.focused = true; },
      addEventListener(type, fn) {
        if (!listeners[id]) listeners[id] = {};
        listeners[id][type] = fn;
      },
    };
    return el;
  }

  const form = makeEl("licensing-inquiry-form", "FORM");
  const fields = {
    business_email: makeEl("business-email", "INPUT"),
    full_name: makeEl("full-name", "INPUT"),
    company_name: makeEl("company-name", "INPUT"),
    team_size: makeEl("team-size", "SELECT", "6-25"),
    deployment_model: makeEl("deployment-model", "SELECT", "On-premise"),
    target_runtime: makeEl("target-runtime", "SELECT", "Rust / WebAssembly"),
    project_details: makeEl("project-details", "TEXTAREA"),
  };
  form.elements = fields;

  const byId = new Map([
    ["licensing-inquiry-form", form],
    ["inquiry-confirmation", makeEl("inquiry-confirmation", "DIV")],
    ["inquiry-mailto-link", makeEl("inquiry-mailto-link", "A")],
    ["inquiry-draft-preview", makeEl("inquiry-draft-preview", "PRE")],
    ["copy-inquiry-draft", makeEl("copy-inquiry-draft", "BUTTON")],
    ["copy-inquiry-email", makeEl("copy-inquiry-email", "BUTTON")],
    ["inquiry-email-display", makeEl("inquiry-email-display", "A")],
    ["err-business-email", makeEl("err-business-email", "SPAN")],
    ["err-full-name", makeEl("err-full-name", "SPAN")],
    ["err-company-name", makeEl("err-company-name", "SPAN")],
    ["err-team-size", makeEl("err-team-size", "SPAN")],
    ["err-deployment-model", makeEl("err-deployment-model", "SPAN")],
    ["err-target-runtime", makeEl("err-target-runtime", "SPAN")],
  ]);

  byId.get("copy-inquiry-draft").textContent = lang === "es" ? "Copiar borrador" : "Copy inquiry draft";
  byId.get("copy-inquiry-email").textContent = lang === "es" ? "Copiar correo" : "Copy email address";

  const clipboard =
    clipboardMode === "unavailable"
      ? undefined
      : {
          writeText(text) {
            clipboardWrites.push(text);
            if (clipboardMode === "reject") return Promise.reject(new Error("denied"));
            return Promise.resolve();
          },
        };

  const selection = {
    ranges: [],
    removeAllRanges() { this.ranges = []; },
    addRange(r) {
      this.ranges.push(r);
      selectedNode = r.node;
    },
  };

  const sandbox = {
    window: {
      location: { href: "" },
      CARDIS: {
        announceStatus(msg) { announcements.push(msg); },
      },
      getSelection: () => selection,
    },
    navigator: { clipboard },
    document: {
      documentElement: { lang },
      getElementById: (id) => byId.get(id) || null,
      createRange: () => ({
        node: null,
        selectNodeContents(node) { this.node = node; },
      }),
    },
    encodeURIComponent,
    setTimeout(fn, ms) {
      const id = ++timerSeq;
      timers.set(id, { fn, ms });
      return id;
    },
    clearTimeout(id) { timers.delete(id); },
  };
  sandbox.globalThis = sandbox;
  vm.runInNewContext(LICENSING_JS, sandbox);

  function flushTimers() {
    for (const item of Array.from(timers.values())) item.fn();
    timers.clear();
  }

  return {
    sandbox,
    byId,
    fields,
    listeners,
    announcements,
    clipboardWrites,
    flushTimers,
    getSelectedNode: () => selectedNode,
  };
}

for (const cfg of [
  {
    lang: "en",
    toPrefix: "To: alandanielsalas@gmail.com",
    subjectPrefix: "Subject: CARDIS Commercial Licensing Inquiry — Acme Aerospace",
    copiedLabel: "Copied",
    draftLabel: "Copy inquiry draft",
    emailLabel: "Copy email address",
    draftReadyAnnounce: "Email draft ready.",
    draftAnnounce: "Inquiry draft copied to clipboard.",
    emailAnnounce: "Email address copied to clipboard.",
  },
  {
    lang: "es",
    toPrefix: "Para: alandanielsalas@gmail.com",
    subjectPrefix: "Asunto: Solicitud de licencia comercial de CARDIS — Acme Aerospace",
    copiedLabel: "Copiado",
    draftLabel: "Copiar borrador",
    emailLabel: "Copiar correo",
    draftReadyAnnounce: "Borrador de correo listo.",
    draftAnnounce: "Borrador de solicitud copiado al portapapeles.",
    emailAnnounce: "Dirección de correo copiada al portapapeles.",
  },
]) {
  test(`licensing.js populates draft preview and copies draft/email (${cfg.lang})`, async () => {
    const ctx = runLicensingJs({ lang: cfg.lang, clipboardMode: "resolve" });
    ctx.fields.business_email.value = "alex@acme-aero.com";
    ctx.fields.full_name.value = "Alex Rivera";
    ctx.fields.company_name.value = "Acme Aerospace";
    ctx.fields.project_details.value = "Embedding WASM parser in browser.";

    ctx.listeners["licensing-inquiry-form"].submit({ preventDefault() {} });

    const confirmBox = ctx.byId.get("inquiry-confirmation");
    const preview = ctx.byId.get("inquiry-draft-preview");
    const mailto = ctx.byId.get("inquiry-mailto-link");
    const copyDraft = ctx.byId.get("copy-inquiry-draft");
    const copyEmail = ctx.byId.get("copy-inquiry-email");

    assert.equal(confirmBox.hidden, false);
    assert.equal(confirmBox.focused, true);
    assert.equal(copyDraft.disabled, false);
    assert.equal(copyEmail.disabled, false);
    assert.ok(preview.textContent.includes(cfg.toPrefix));
    assert.ok(preview.textContent.includes(cfg.subjectPrefix));
    assert.ok(preview.textContent.includes("Business email: alex@acme-aero.com"));
    assert.ok(preview.textContent.includes("Project details:\nEmbedding WASM parser in browser."));
    assert.ok(mailto.href.startsWith("mailto:alandanielsalas@gmail.com?subject="));
    assert.equal(ctx.sandbox.window.location.href, mailto.href);

    assert.equal(ctx.announcements[0], cfg.draftReadyAnnounce);

    ctx.listeners["copy-inquiry-draft"].click();
    await new Promise((r) => setTimeout(r, 0));
    assert.equal(ctx.clipboardWrites[0], preview.textContent);
    assert.equal(copyDraft.textContent, cfg.copiedLabel);
    assert.equal(ctx.announcements[1], cfg.draftAnnounce);

    ctx.flushTimers();
    assert.equal(copyDraft.textContent, cfg.draftLabel);

    ctx.listeners["copy-inquiry-email"].click();
    await new Promise((r) => setTimeout(r, 0));
    assert.equal(ctx.clipboardWrites[1], "alandanielsalas@gmail.com");
    assert.equal(copyEmail.textContent, cfg.copiedLabel);
    assert.equal(ctx.announcements[2], cfg.emailAnnounce);

    ctx.flushTimers();
    assert.equal(copyEmail.textContent, cfg.emailLabel);
  });
}

for (const mode of ["unavailable", "reject"]) {
  test(`licensing.js falls back to selecting preview when clipboard is ${mode}`, async () => {
    const ctx = runLicensingJs({ lang: "en", clipboardMode: mode });
    ctx.fields.business_email.value = "alex@acme-aero.com";
    ctx.fields.full_name.value = "Alex Rivera";
    ctx.fields.company_name.value = "Acme Aerospace";

    ctx.listeners["licensing-inquiry-form"].submit({ preventDefault() {} });
    ctx.listeners["copy-inquiry-draft"].click();
    await new Promise((r) => setTimeout(r, 0));

    const preview = ctx.byId.get("inquiry-draft-preview");
    const copyDraft = ctx.byId.get("copy-inquiry-draft");
    assert.equal(ctx.getSelectedNode(), preview);
    assert.equal(copyDraft.textContent, "Selected");
    assert.match(ctx.announcements[1], /Clipboard unavailable.*Ctrl\+C/i);
  });
}
