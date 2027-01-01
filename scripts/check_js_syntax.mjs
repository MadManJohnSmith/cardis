#!/usr/bin/env node
// Syntax-check all first-party .js and .mjs files under site/, scripts/, and tests/
// using `node --check` with explicit --input-type (module vs commonjs), excluding
// generated WASM bindings and vendored Three.js.
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const SCAN_DIRS = ["site", "scripts", "tests"];
const EXCLUDED_DIRS = new Set(["port/pkg", "site/viewer/pkg"]);
const EXCLUDED_FILES = new Set(["site/viewer/three.module.min.js"]);

function isClassicScript(relPath) {
  return relPath === "site/viewer/i18n.js" || /^site\/[^/]+\.js$/.test(relPath);
}

function collectJsFiles(relDir, out) {
  const absDir = path.join(ROOT, relDir);
  if (!fs.existsSync(absDir)) return;
  for (const entry of fs.readdirSync(absDir, { withFileTypes: true })) {
    const relPath = path.posix.join(relDir, entry.name);
    if (entry.isDirectory()) {
      if (EXCLUDED_DIRS.has(relPath)) continue;
      collectJsFiles(relPath, out);
    } else if (entry.isFile()) {
      if (EXCLUDED_FILES.has(relPath)) continue;
      if (entry.name.endsWith(".js") || entry.name.endsWith(".mjs")) {
        out.push(relPath);
      }
    }
  }
}

const files = [];
for (const dir of SCAN_DIRS) {
  collectJsFiles(dir, files);
}
files.sort();

if (files.length === 0) {
  console.error("check_js_syntax: no JavaScript files found.");
  process.exit(1);
}

let failures = 0;
for (const relPath of files) {
  const inputType = isClassicScript(relPath) ? "commonjs" : "module";
  const source = fs.readFileSync(path.join(ROOT, relPath), "utf8");
  const result = spawnSync(
    process.execPath,
    ["--check", `--input-type=${inputType}`],
    { input: source, encoding: "utf8" }
  );
  if (result.status !== 0) {
    failures += 1;
    process.stderr.write(`syntax error in ${relPath}:\n`);
    if (result.stderr) process.stderr.write(result.stderr);
  }
}

if (failures > 0) {
  console.error(`check_js_syntax: ${failures} of ${files.length} files failed.`);
  process.exit(1);
}

console.log(`check_js_syntax: ${files.length} files OK.`);
