import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel) => fs.readFileSync(path.join(REPO_ROOT, rel), "utf8");

test("viewer HTML (EN and ES) makes #scene focusable and documents focus-scoped shortcuts with toggle", () => {
  for (const rel of ["site/viewer/viewer.html", "site/es/viewer.html"]) {
    const html = read(rel);
    assert.match(
      html,
      /<canvas\b[^>]*\bid="scene"[^>]*\btabindex="0"[^>]*\baria-describedby="keys-help-note"/,
      `${rel}: #scene must have tabindex="0" and aria-describedby="keys-help-note"`,
    );
    assert.match(
      html,
      /<button\b[^>]*\bid="shortcuts-toggle"[^>]*\brole="switch"[^>]*\baria-checked="true"/,
      `${rel}: #keys-help must include #shortcuts-toggle switch`,
    );
    assert.match(
      html,
      /id="shortcuts-status"/,
      `${rel}: #keys-help must include #shortcuts-status live readout`,
    );
    assert.match(
      html,
      /id="keys-help-note"/,
      `${rel}: #keys-help must include #keys-help-note explaining focus scoping`,
    );
  }
});

test("viewer.js scopes single-character shortcuts to #scene focus, focuses on pointerdown, and persists cardis-viewer-shortcuts", () => {
  const js = read("site/viewer/viewer.js");
  assert.match(js, /const SHORTCUTS_STORAGE_KEY = "cardis-viewer-shortcuts";/);
  assert.match(js, /els\.canvas\.focus\(\{\s*preventScroll:\s*true\s*\}\)/);
  assert.match(
    js,
    /if\s*\(\s*!shortcutsEnabled\s*\|\|\s*!els\.canvas\s*\|\|\s*document\.activeElement\s*!==\s*els\.canvas\s*\)\s*return;/,
  );
});

test("i18n.js translates dynamic shortcut toggle status strings", () => {
  const i18n = read("site/viewer/i18n.js");
  assert.match(i18n, /Shortcuts on/);
  assert.match(i18n, /Shortcuts off/);
});

test("viewer.css enforces 24px minimum target sizes and :focus-visible on #scene and .exploded-slider", () => {
  const css = read("site/viewer/viewer.css");
  assert.match(css, /\.scene:focus-visible\s*\{[^}]*outline:/s);
  assert.match(css, /\.body-toggle,\s*\.bodies-show-all\s*\{[^}]*min-width:\s*24px;[^}]*min-height:\s*24px;/s);
  assert.match(css, /button\.feature-row\s*\{[^}]*min-width:\s*24px;[^}]*min-height:\s*24px;/s);
  assert.match(css, /\.node-select-btn\s*\{[^}]*min-width:\s*24px;[^}]*min-height:\s*24px;/s);
  assert.match(css, /\.exploded-slider\s*\{[^}]*height:\s*24px;/s);
  assert.match(css, /\.exploded-slider::-webkit-slider-runnable-track\s*\{[^}]*height:\s*6px;/s);
  assert.match(css, /\.exploded-slider::-webkit-slider-thumb\s*\{[^}]*width:\s*18px;[^}]*height:\s*18px;/s);
  assert.match(css, /\.exploded-slider::-moz-range-track\s*\{[^}]*height:\s*6px;/s);
  assert.match(css, /\.exploded-slider::-moz-range-thumb\s*\{[^}]*width:\s*18px;[^}]*height:\s*18px;/s);
});
