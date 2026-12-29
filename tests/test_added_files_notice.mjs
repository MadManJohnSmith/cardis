import test from "node:test";
import assert from "node:assert/strict";
import { addedFilesChangedNothing } from "../site/viewer/assembly_ui.js";

const partial = {
  placedInstances: 2,
  identityInstances: 0,
  unresolvedInstances: 2,
  undecodableInstances: 0,
};

test("files that supply no missing part change nothing", () => {
  assert.equal(addedFilesChangedNothing(partial, { ...partial }), true);
});

test("a supplied or replaced part counts as a change", () => {
  const supplied = { ...partial, placedInstances: 3, unresolvedInstances: 1 };
  const broken = { ...partial, placedInstances: 1, undecodableInstances: 1 };
  assert.equal(addedFilesChangedNothing(partial, supplied), false);
  assert.equal(addedFilesChangedNothing(partial, broken), false);
  assert.equal(addedFilesChangedNothing(broken, partial), false);
});
