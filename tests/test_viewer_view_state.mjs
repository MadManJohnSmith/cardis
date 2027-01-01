/* Unit tests for site/viewer/view_state.js:
   versioned view-state serialization, schema validation, deterministic model
   fingerprinting, localStorage persistence, cap & quota fallback, and CRUD helpers.
   Zero external dependencies. Run via: node --test tests/test_viewer_view_state.mjs */

import test from "node:test";
import assert from "node:assert/strict";
import {
  MAX_BOOKMARKS_PER_MODEL,
  VIEW_STATE_VERSION,
  VIEWS_STORAGE_KEY,
  addBookmark,
  buildModelFingerprint,
  createViewState,
  deleteBookmark,
  formatBookmarkMeta,
  loadModelBookmarks,
  mergeImportedBookmarks,
  overwriteBookmark,
  parseViewStateJson,
  renameBookmark,
  saveModelBookmarks,
  serializeBookmarkSet,
  serializeSingleView,
  validateViewState,
} from "../site/viewer/view_state.js";

function makeMemoryStorage() {
  const map = new Map();
  return {
    map,
    getItem(k) {
      return map.has(k) ? map.get(k) : null;
    },
    setItem(k, v) {
      map.set(k, String(v));
    },
  };
}

function samplePose() {
  return {
    az: 0.785398,
    pol: 0.61548,
    radius: 1450.25,
    target: [10.5, -20.25, 300],
    up: [0, 1, 0],
  };
}

test("buildModelFingerprint is deterministic across reloads and normalizes paths/casing", () => {
  const fp1 = buildModelFingerprint({ mode: "part", fileName: "C:\\CAD\\Hull_Part.CATPart", byteSize: 48120 });
  const fp2 = buildModelFingerprint({ mode: "part", fileName: "/home/user/hull_part.catpart", byteSize: 48120 });
  const fp3 = buildModelFingerprint({ mode: "part", fileName: "Hull_Part.CATPart", byteSize: 48121 });

  assert.equal(fp1, fp2);
  assert.notEqual(fp1, fp3);
  assert.equal(fp1, "part:hull_part.catpart:48120");

  const asm1 = buildModelFingerprint({ mode: "assembly", rootName: "TR-1700.CATProduct", byteSize: 99200 });
  const asm2 = buildModelFingerprint({ mode: "assembly", rootName: "tr-1700.catproduct" });
  assert.equal(asm1, "assembly:tr-1700.catproduct:99200");
  assert.equal(asm2, "assembly:tr-1700.catproduct");

  const flat = buildModelFingerprint({ mode: "assembly", flatAssembly: "assets/s42/assembly.json" });
  assert.equal(flat, "flat:assets/s42/assembly.json");
});

test("single view and bookmark set round-trip through JSON serialization", () => {
  const v1 = createViewState({
    id: "v_bow",
    name: "Bow section cut",
    pose: samplePose(),
    projection: "orthographic",
    section: {
      open: true,
      showPlanes: true,
      axes: {
        x: { enabled: true, flipped: true, slider: 620, offset: 125.5 },
        y: { enabled: false, flipped: false, slider: 500, offset: null },
        z: { enabled: true, flipped: false, slider: 410, offset: null },
      },
    },
    assembly: {
      explodedScale: 1.4,
      hiddenParts: ["Cover.1", "Bolt.2", "Cover.1"],
      ghostedTargetId: "EngineCore.1",
    },
    now: "2026-12-31T10:00:00.000Z",
  });
  assert.equal(v1.ok, true);
  assert.equal(v1.value.version, VIEW_STATE_VERSION);
  assert.deepEqual(v1.value.assembly.hiddenParts, ["Cover.1", "Bolt.2"]);

  const singleJson = serializeSingleView(v1.value, { name: "TR-1700.CATProduct", fingerprint: "assembly:tr-1700.catproduct:99200" });
  const parsedSingle = parseViewStateJson(singleJson);
  assert.equal(parsedSingle.ok, true);
  assert.equal(parsedSingle.kind, "single");
  assert.equal(parsedSingle.views.length, 1);
  assert.deepEqual(parsedSingle.views[0].camera, v1.value.camera);
  assert.equal(parsedSingle.views[0].projection, "orthographic");
  assert.equal(parsedSingle.views[0].section.open, true);
  assert.equal(parsedSingle.views[0].section.axes.x.flipped, true);
  assert.equal(parsedSingle.views[0].section.axes.x.offset, 125.5);
  assert.equal(parsedSingle.views[0].assembly.explodedScale, 1.4);
  assert.deepEqual(parsedSingle.views[0].assembly.hiddenParts, ["Cover.1", "Bolt.2"]);
  assert.equal(parsedSingle.views[0].assembly.ghostedTargetId, "EngineCore.1");

  const v2 = createViewState({
    id: "v_iso",
    name: "Iso overview",
    pose: samplePose(),
    projection: "perspective",
  });
  assert.equal(v2.ok, true);

  const setJson = serializeBookmarkSet([v1.value, v2.value], { name: "TR-1700.CATProduct" });
  const parsedSet = parseViewStateJson(setJson);
  assert.equal(parsedSet.ok, true);
  assert.equal(parsedSet.kind, "set");
  assert.equal(parsedSet.views.length, 2);
  assert.equal(parsedSet.views[0].name, "Bow section cut");
  assert.equal(parsedSet.views[1].name, "Iso overview");
});

test("parseViewStateJson and validateViewState reject malformed, truncated, or invalid inputs", () => {
  assert.equal(parseViewStateJson("").ok, false);
  assert.equal(parseViewStateJson("{truncated").ok, false);
  assert.equal(parseViewStateJson("[]").ok, false);
  assert.equal(parseViewStateJson(JSON.stringify({ version: 2, camera: samplePose() })).ok, false);
  assert.equal(parseViewStateJson(JSON.stringify({ version: 1, kind: "cardis-view-set", views: [] })).ok, false);

  // Invalid camera values
  assert.equal(validateViewState({ version: 1, camera: null }).ok, false);
  assert.equal(
    validateViewState({ version: 1, camera: { ...samplePose(), radius: 0 } }).ok,
    false,
  );
  assert.equal(
    validateViewState({ version: 1, camera: { ...samplePose(), radius: -5 } }).ok,
    false,
  );
  assert.equal(
    validateViewState({ version: 1, camera: { ...samplePose(), az: Number.NaN } }).ok,
    false,
  );
  assert.equal(
    validateViewState({ version: 1, camera: { ...samplePose(), target: [1, 2] } }).ok,
    false,
  );
  assert.equal(
    validateViewState({ version: 1, camera: { ...samplePose(), up: [0, 0, 0] } }).ok,
    false,
  );

  // Invalid projection, section, and assembly fields
  assert.equal(
    validateViewState({ version: 1, camera: samplePose(), projection: "isometric" }).ok,
    false,
  );
  assert.equal(
    validateViewState({ version: 1, camera: samplePose(), section: "x:500" }).ok,
    false,
  );
  assert.equal(
    validateViewState({ version: 1, camera: samplePose(), assembly: { explodedScale: -1 } }).ok,
    false,
  );
  assert.equal(
    validateViewState({ version: 1, camera: samplePose(), assembly: { hiddenParts: [123] } }).ok,
    false,
  );
});

test("localStorage persistence scopes by fingerprint, enforces cap, and handles QuotaExceededError", () => {
  const storage = makeMemoryStorage();
  const fpA = "part:bracket.catpart:1000";
  const fpB = "part:shaft.catpart:2000";

  const vA = createViewState({ id: "a1", name: "Front flange", pose: samplePose() }).value;
  const vB = createViewState({ id: "b1", name: "Keyway detail", pose: samplePose() }).value;

  const savedA = saveModelBookmarks(storage, fpA, [vA]);
  assert.equal(savedA.ok, true);
  assert.ok(storage.map.has(VIEWS_STORAGE_KEY));

  const savedB = saveModelBookmarks(storage, fpB, [vB]);
  assert.equal(savedB.ok, true);

  assert.equal(loadModelBookmarks(storage, fpA).length, 1);
  assert.equal(loadModelBookmarks(storage, fpA)[0].name, "Front flange");
  assert.equal(loadModelBookmarks(storage, fpB).length, 1);
  assert.equal(loadModelBookmarks(storage, fpB)[0].name, "Keyway detail");

  // Cap enforcement
  const tooMany = Array.from({ length: MAX_BOOKMARKS_PER_MODEL + 1 }, (_, i) =>
    createViewState({ id: `v_${i}`, name: `View ${i}`, pose: samplePose() }).value,
  );
  const capped = saveModelBookmarks(storage, fpA, tooMany);
  assert.equal(capped.ok, false);
  assert.match(capped.error, /Bookmark limit reached/);

  // QuotaExceededError fallback
  const quotaStorage = {
    getItem: () => null,
    setItem() {
      const err = new Error("Storage quota exceeded");
      err.name = "QuotaExceededError";
      throw err;
    },
  };
  const quotaRes = saveModelBookmarks(quotaStorage, fpA, [vA]);
  assert.equal(quotaRes.ok, false);
  assert.equal(quotaRes.quotaExceeded, true);
  assert.match(quotaRes.error, /storage is full/i);

  // Corrupted storage degrades cleanly to empty list
  storage.setItem(VIEWS_STORAGE_KEY, "{not valid json");
  assert.deepEqual(loadModelBookmarks(storage, fpA), []);
});

test("CRUD helpers and formatBookmarkMeta behave cleanly", () => {
  const base = createViewState({ id: "id1", name: "Iso overview", pose: samplePose() }).value;
  assert.equal(formatBookmarkMeta(base), "Perspective");

  const added = addBookmark([], base);
  assert.equal(added.ok, true);
  assert.equal(added.bookmarks.length, 1);

  const renamed = renameBookmark(added.bookmarks, "id1", "  New   Overview  ");
  assert.equal(renamed.ok, true);
  assert.equal(renamed.bookmarks[0].name, "New Overview");
  assert.equal(renameBookmark(added.bookmarks, "id1", "   ").ok, false);

  const updatedState = createViewState({
    name: "Ignored",
    pose: { ...samplePose(), radius: 500 },
    projection: "orthographic",
    section: {
      open: true,
      showPlanes: true,
      axes: {
        x: { enabled: true, flipped: false, slider: 500, offset: null },
        y: { enabled: false, flipped: false, slider: 500, offset: null },
        z: { enabled: false, flipped: false, slider: 500, offset: null },
      },
    },
    assembly: { explodedScale: 1.4, hiddenParts: ["A", "B", "C"], ghostedTargetId: "Core" },
  }).value;
  assert.equal(formatBookmarkMeta(updatedState), "Ortho · X cut · Exploded 1.4x · 3 hidden · Ghosted");

  const overwritten = overwriteBookmark(renamed.bookmarks, "id1", updatedState);
  assert.equal(overwritten.ok, true);
  assert.equal(overwritten.bookmarks[0].id, "id1");
  assert.equal(overwritten.bookmarks[0].name, "New Overview");
  assert.equal(overwritten.bookmarks[0].camera.radius, 500);

  // Merging imported bookmark with colliding ID assigns a fresh ID
  const merged = mergeImportedBookmarks(overwritten.bookmarks, [overwritten.bookmarks[0]]);
  assert.equal(merged.ok, true);
  assert.equal(merged.addedCount, 1);
  assert.equal(merged.bookmarks.length, 2);
  assert.notEqual(merged.bookmarks[0].id, merged.bookmarks[1].id);

  const deleted = deleteBookmark(merged.bookmarks, "id1");
  assert.equal(deleted.ok, true);
  assert.equal(deleted.bookmarks.length, 1);
});
