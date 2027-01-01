import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";

import {
  buildS42FlatManifest,
  isS42Catalog,
  S42_RENDERED_PART_COUNT,
  S42_SOURCE_PART_COUNT,
} from "../site/viewer/submarine.js";

function makeCatalog({ partCount = S42_SOURCE_PART_COUNT, root = true, duplicate = false } = {}) {
  const parts = Array.from({ length: partCount }, (_, index) => ({
    stem: index === partCount - 1 ? "ST-hull-pink-blue-stern" : `fixture-part-${index}`,
  }));
  if (duplicate && parts.length > 2) parts[1].stem = parts[0].stem;
  return {
    getProducts: () => root ? [{ stem: "Submarine-Tr-1700-S42", name: "Submarine-Tr-1700-S42.CATProduct" }] : [],
    getParts: () => parts,
  };
}

test("recognizes the S42 root product without relying on case", () => {
  assert.equal(isS42Catalog(makeCatalog()), true);
  assert.equal(isS42Catalog(makeCatalog({ root: false })), false);
});

test("builds one flat mesh instance for each reachable unique S42 part", () => {
  const manifest = buildS42FlatManifest(makeCatalog());

  assert.equal(manifest.source_part_count, S42_SOURCE_PART_COUNT);
  assert.equal(manifest.instances.length, S42_RENDERED_PART_COUNT);
  assert.equal(manifest.coordinate_frame, "mesh-assembly-world");
  assert.ok(manifest.instances.every((row) => row.placement_status === "identity"));
  assert.ok(!manifest.instances.some((row) => row.part_number === "ST-hull-pink-blue-stern"));
});

test("rejects a partial folder rather than labelling it a full S42 view", () => {
  assert.throws(
    () => buildS42FlatManifest(makeCatalog({ partCount: 12 })),
    /expects 757 CATPart files; found 12/,
  );
});

test("rejects duplicate part names that would alias catalog geometry", () => {
  assert.throws(
    () => buildS42FlatManifest(makeCatalog({ duplicate: true })),
    /duplicate part name/,
  );
});

test("viewer links directly to the hosted S42 mesh preview without requiring a local folder", () => {
  const html = readFileSync(new URL("../site/viewer/viewer.html", import.meta.url), "utf8");
  assert.match(html, /href="\?flatAssembly=assets\/s42\/assembly\.json"/);
  assert.match(html, /Open S42 submarine mesh preview/);
  assert.match(html, /Open a local S42 folder/);
});

test("English and Spanish viewers wrap #scene with a localized in-canvas loading overlay", () => {
  const enHtml = readFileSync(new URL("../site/viewer/viewer.html", import.meta.url), "utf8");
  const esHtml = readFileSync(new URL("../site/es/viewer.html", import.meta.url), "utf8");

  for (const [label, html] of [["en", enHtml], ["es", esHtml]]) {
    assert.match(html, /<div[^>]*class="scene-wrap"[^>]*>/, `${label} viewer must wrap #scene in .scene-wrap`);
    assert.match(html, /<div[^>]*id="scene-loader"[^>]*hidden[^>]*>/, `${label} viewer must include #scene-loader overlay`);
    assert.doesNotMatch(html, /id="scene-loader"[^>]*(?:role="status"|aria-live=)/, `${label} viewer must not combine #scene-loader hidden with live region attributes`);
    assert.match(html, /id="scene-loader-bar"[^>]*role="progressbar"/, `${label} viewer must include progressbar`);
    assert.match(html, /id="scene-loader-count"/, `${label} viewer must include part count`);
    assert.match(html, /id="scene-loader-pct"/, `${label} viewer must include percentage`);
  }
  assert.match(enHtml, /Loading S42 submarine mesh preview/);
  assert.match(esHtml, /Cargando la vista previa del submarino S42/);
});
