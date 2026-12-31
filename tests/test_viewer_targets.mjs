import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel) => fs.readFileSync(path.join(REPO_ROOT, rel), "utf8");

test("viewer.css enforces 24px minimum target sizes on stacked controls and sliders", () => {
  const css = read("site/viewer/viewer.css");
  assert.match(
    css,
    /\.body-toggle,\s*\.bodies-show-all\s*\{[^}]*min-width:\s*24px;[^}]*min-height:\s*24px;/s,
  );
  assert.match(
    css,
    /button\.feature-row\s*\{[^}]*min-width:\s*24px;[^}]*min-height:\s*24px;/s,
  );
  assert.match(
    css,
    /\.node-select-btn\s*\{[^}]*min-width:\s*24px;[^}]*min-height:\s*24px;/s,
  );
  assert.match(
    css,
    /\.exploded-slider\s*\{[^}]*height:\s*24px;[^}]*min-width:\s*24px;[^}]*min-height:\s*24px;/s,
  );
  assert.match(css, /\.exploded-slider:focus-visible\s*\{[^}]*outline:/s);
  assert.match(css, /\.exploded-slider::-webkit-slider-runnable-track\s*\{[^}]*height:\s*6px;/s);
  assert.match(
    css,
    /\.exploded-slider::-webkit-slider-thumb\s*\{[^}]*width:\s*18px;[^}]*height:\s*18px;/s,
  );
  assert.match(css, /\.exploded-slider::-moz-range-track\s*\{[^}]*height:\s*6px;/s);
  assert.match(
    css,
    /\.exploded-slider::-moz-range-thumb\s*\{[^}]*width:\s*18px;[^}]*height:\s*18px;/s,
  );
  assert.match(css, /\.section-slider\s*\{[^}]*min-height:\s*24px;/s);
  assert.match(
    css,
    /\.display-popover input\[type="color"\]\s*\{[^}]*width:\s*24px;[^}]*height:\s*24px;/s,
  );
  assert.match(css, /\.display-angle-slider\s*\{[^}]*min-height:\s*24px;/s);
  assert.match(css, /\.status-legend\s*\{[^}]*padding:\s*0;/s);
  assert.match(
    css,
    /\.status-legend\s*>\s*summary\s*\{[^}]*min-height:\s*24px;[^}]*box-sizing:\s*border-box;[^}]*padding:\s*6px\s+10px;/s,
  );
  assert.match(css, /\.status-legend-list\s*\{[^}]*padding:\s*0\s+10px\s+8px;/s);
  const treeContainerMatch = css.match(/\.tree-container\s*\{([^}]*)\}/s);
  assert.ok(treeContainerMatch, ".tree-container rule must exist");
  assert.doesNotMatch(treeContainerMatch[1], /max-height\s*:/);
  assert.doesNotMatch(treeContainerMatch[1], /overflow-y\s*:/);
  assert.match(
    css,
    /\.assembly-tree\s*\{[^}]*max-height:\s*364px;[^}]*overflow-y:\s*auto;[^}]*scroll-padding-block:\s*4px;[^}]*scroll-snap-type:\s*y\s+proximity;/s,
  );
  assert.match(
    css,
    /\.tree-node\s*\{[^}]*flex-shrink:\s*0;[^}]*scroll-snap-align:\s*start;/s,
  );
  assert.match(
    css,
    /\.inst-browse-btn\s*\{[^}]*min-width:\s*24px;[^}]*min-height:\s*24px;/s,
  );
});

test("viewer.css enables narrow-viewport reflow and 24px control heights on section rows", () => {
  const css = read("site/viewer/viewer.css");
  assert.match(css, /\.section-show-planes\s*\{[^}]*min-height:\s*24px;/s);
  assert.match(css, /\.section-reset-btn\s*\{[^}]*min-height:\s*24px;/s);
  assert.match(css, /\.section-flip-btn\s*\{[^}]*min-height:\s*24px;/s);
  assert.match(css, /\.section-slider\s*\{[^}]*min-height:\s*24px;/s);
  assert.match(css, /\.section-offset\s*\{[^}]*min-height:\s*24px;/s);
  assert.match(
    css,
    /@media\s*\(max-width:\s*720px\)\s*\{[^}]*\.section-panel-head\s*\{\s*flex-wrap:\s*wrap;\s*\}[\s\S]*?\.section-row\s*\{[^}]*flex-wrap:\s*wrap;[^}]*gap:\s*8px\s+10px;[^}]*\}[\s\S]*?\.section-slider\s*\{[^}]*flex:\s*1\s+1\s+\d+px;[^}]*\}/,
  );
});

test("viewer HTML files expose #section-panel as a labeled section landmark with an h2 title", () => {
  for (const rel of ["site/viewer/viewer.html", "site/es/viewer.html"]) {
    const html = read(rel);
    assert.match(
      html,
      /<section\s+id="section-panel"\s+class="section-panel"\s+aria-labelledby="section-panel-title"\s+hidden>/,
      `${rel} should render #section-panel as a labeled <section> landmark`,
    );
    assert.match(
      html,
      /<h2\s+id="section-panel-title"\s+class="section-panel-title">[^<]+<\/h2>/,
      `${rel} should render #section-panel-title as an <h2> heading`,
    );
    assert.doesNotMatch(
      html,
      /<h3[^>]*class="section-panel-title"/,
      `${rel} should not skip heading levels with an <h3> section panel title`,
    );
  }
});

