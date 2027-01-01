import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";

import { escapeHtml } from "../site/viewer/html_escape.js";
import { escapeHtml as assemblyEscapeHtml } from "../site/viewer/assembly_ui.js";
import { escapeHtmlAttr } from "../site/viewer/url_loader.js";

test("escapeHtml returns empty string for nullish values", () => {
  assert.equal(escapeHtml(null), "");
  assert.equal(escapeHtml(undefined), "");
});

test("escapeHtml coerces non-string values via String()", () => {
  assert.equal(escapeHtml(0), "0");
  assert.equal(escapeHtml(42), "42");
  assert.equal(escapeHtml(Number.NaN), "NaN");
  assert.equal(escapeHtml(false), "false");
  assert.equal(escapeHtml(true), "true");
  assert.equal(escapeHtml({ toString: () => '<a & "b">' }), "&lt;a &amp; &quot;b&quot;&gt;");
});

test("escapeHtml escapes all five HTML special characters", () => {
  assert.equal(escapeHtml("&"), "&amp;");
  assert.equal(escapeHtml("<"), "&lt;");
  assert.equal(escapeHtml(">"), "&gt;");
  assert.equal(escapeHtml('"'), "&quot;");
  assert.equal(escapeHtml("'"), "&#39;");
  assert.equal(
    escapeHtml(`& < > " ' <script>alert("x" & 'y')</script>`),
    "&amp; &lt; &gt; &quot; &#39; &lt;script&gt;alert(&quot;x&quot; &amp; &#39;y&#39;)&lt;/script&gt;",
  );
});

test("escapeHtml leaves empty and safe strings unchanged", () => {
  assert.equal(escapeHtml(""), "");
  assert.equal(escapeHtml("CATPart V5-6R2024 (mm)"), "CATPart V5-6R2024 (mm)");
});

test("assembly_ui.js re-exports canonical escapeHtml and url_loader.js escapeHtmlAttr delegates to it", () => {
  assert.strictEqual(assemblyEscapeHtml, escapeHtml);
  assert.equal(escapeHtmlAttr(null), "");
  assert.equal(escapeHtmlAttr(undefined), "");
  assert.equal(escapeHtmlAttr(`"a" & 'b' <c>`), "&quot;a&quot; &amp; &#39;b&#39; &lt;c&gt;");
});

test("site/common.js prefetches html_escape.js and viewer.js uses shared escapeHtml", () => {
  const commonSrc = fs.readFileSync(new URL("../site/common.js", import.meta.url), "utf8");
  assert.match(commonSrc, /"html_escape\.js"/);

  const viewerSrc = fs.readFileSync(new URL("../site/viewer/viewer.js", import.meta.url), "utf8");
  assert.match(viewerSrc, /import\s*\{\s*escapeHtml\s*\}\s*from\s*"\.\/html_escape\.js"/);
  assert.equal(/\bfunction\s+esc\s*\(/.test(viewerSrc), false);
  assert.equal(/\besc\s*\(/.test(viewerSrc), false);
});
