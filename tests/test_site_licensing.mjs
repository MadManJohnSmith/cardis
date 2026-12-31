import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

const REPO_ROOT = path.resolve(import.meta.dirname, "..");
const LICENSING_JS = fs.readFileSync(path.join(REPO_ROOT, "site", "licensing.js"), "utf8");

function runLicensingJs(lang, { withAnnouncer = true } = {}) {
  const announcements = [];
  const formListeners = {};
  const focused = [];

  function makeField(name, tagName = "INPUT", initialValue = "") {
    const attrs = new Map();
    const listeners = {};
    return {
      name,
      tagName,
      value: initialValue,
      setAttribute(k, v) {
        attrs.set(k, String(v));
      },
      getAttribute(k) {
        return attrs.has(k) ? attrs.get(k) : null;
      },
      removeAttribute(k) {
        attrs.delete(k);
      },
      addEventListener(type, fn) {
        listeners[type] = fn;
      },
      trigger(type) {
        if (listeners[type]) listeners[type]();
      },
      focus() {
        focused.push(name);
      },
    };
  }

  const elements = {
    business_email: makeField("business_email", "INPUT", ""),
    full_name: makeField("full_name", "INPUT", ""),
    company_name: makeField("company_name", "INPUT", ""),
    team_size: makeField("team_size", "SELECT", "1-5"),
    deployment_model: makeField("deployment_model", "SELECT", "Desktop"),
    target_runtime: makeField("target_runtime", "SELECT", "Python"),
    project_details: makeField("project_details", "TEXTAREA", ""),
  };

  const errSpans = {
    "err-business-email": { textContent: "" },
    "err-full-name": { textContent: "" },
    "err-company-name": { textContent: "" },
    "err-team-size": { textContent: "" },
    "err-deployment-model": { textContent: "" },
    "err-target-runtime": { textContent: "" },
  };

  const confirmBox = {
    hidden: true,
    focus() {
      focused.push("inquiry-confirmation");
    },
  };
  const mailtoLink = { href: "" };

  const form = {
    dataset: { contact: "alandanielsalas@gmail.com" },
    elements,
    addEventListener(type, fn) {
      formListeners[type] = fn;
    },
  };

  const byId = {
    "licensing-inquiry-form": form,
    "inquiry-confirmation": confirmBox,
    "inquiry-mailto-link": mailtoLink,
    ...errSpans,
  };

  const win = {
    location: { href: "" },
  };
  if (withAnnouncer) {
    win.CARDIS = {
      announceStatus(msg, opts) {
        announcements.push({
          msg,
          opts: opts ? { assertive: Boolean(opts.assertive) } : null,
        });
      },
    };
  }

  const sandbox = {
    window: win,
    document: {
      documentElement: { lang },
      getElementById: (id) => byId[id] || null,
    },
  };
  sandbox.globalThis = sandbox;
  vm.runInNewContext(LICENSING_JS, sandbox);

  function submit() {
    let prevented = false;
    formListeners.submit({
      preventDefault() {
        prevented = true;
      },
    });
    return prevented;
  }

  return {
    elements,
    errSpans,
    confirmBox,
    mailtoLink,
    win,
    announcements,
    focused,
    submit,
  };
}

for (const [lang, expectedMulti, expectedSingle, expectedDraft] of [
  [
    "en",
    "3 form errors. Enter your business email.",
    "1 form error. Enter a valid email address.",
    "Email draft ready.",
  ],
  [
    "es",
    "3 errores en el formulario. Ingresa tu correo corporativo.",
    "1 error en el formulario. Ingresa una dirección de correo válida.",
    "Borrador de correo listo.",
  ],
]) {
  test(`licensing.js announces error summaries assertively and draft ready politely (${lang})`, () => {
    const ctx = runLicensingJs(lang);

    // 1. Empty submit -> 3 missing text inputs, single assertive summary
    assert.equal(ctx.submit(), true);
    assert.equal(ctx.announcements.length, 1);
    assert.deepEqual(ctx.announcements[0], {
      msg: expectedMulti,
      opts: { assertive: true },
    });
    assert.equal(ctx.focused[0], "business_email");
    assert.equal(ctx.elements.business_email.getAttribute("aria-invalid"), "true");
    assert.equal(ctx.confirmBox.hidden, true);

    // 2. Fill name & company, invalid email -> 1 error singular summary
    ctx.elements.full_name.value = "Alex Rivera";
    ctx.elements.company_name.value = "Acme Aerospace";
    ctx.elements.business_email.value = "not-an-email";
    ctx.submit();
    assert.equal(ctx.announcements.length, 2);
    assert.deepEqual(ctx.announcements[1], {
      msg: expectedSingle,
      opts: { assertive: true },
    });
    assert.equal(ctx.errSpans["err-full-name"].textContent, "");
    assert.equal(ctx.errSpans["err-company-name"].textContent, "");

    // 3. Valid submit -> polite draft-ready announcement and mailto URL
    ctx.elements.business_email.value = "alex@acme.example";
    ctx.submit();
    assert.equal(ctx.announcements.length, 3);
    assert.deepEqual(ctx.announcements[2], {
      msg: expectedDraft,
      opts: null,
    });
    assert.equal(ctx.confirmBox.hidden, false);
    assert.ok(ctx.mailtoLink.href.startsWith("mailto:alandanielsalas@gmail.com?subject="));
    assert.equal(ctx.win.location.href, ctx.mailtoLink.href);
  });
}

test("licensing.js degrades safely when window.CARDIS.announceStatus is absent", () => {
  const ctx = runLicensingJs("en", { withAnnouncer: false });
  assert.doesNotThrow(() => ctx.submit());
  assert.equal(ctx.elements.business_email.getAttribute("aria-invalid"), "true");
  ctx.elements.business_email.value = "alex@acme.example";
  ctx.elements.full_name.value = "Alex Rivera";
  ctx.elements.company_name.value = "Acme Aerospace";
  assert.doesNotThrow(() => ctx.submit());
  assert.equal(ctx.confirmBox.hidden, false);
});
