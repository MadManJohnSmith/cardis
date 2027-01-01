/* Test Suite for Interactive Assembly UI & Classification Tree (Ticket P3-V5)
   Design Authority: docs/specs/phase6-assembly-viewer-spec.md §4.1, §4.3, §6, §7, §8
   Pure ES module, zero npm dependencies. Run via: node tests/test_assembly_ui.mjs
*/

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  AssemblyUI,
  STATUS_PLACED,
  STATUS_IDENTITY,
  STATUS_UNRESOLVED,
  STATUS_UNDECODABLE,
  PAIRING_RULE_TRIPLE,
  PAIRING_RULE_DESC_BLOCK,
  PAIRING_RULE_BARE_PAIR,
  BADGE_CONFIG,
  isFlatPreviewDocument,
  normalizeFlatAssemblyDocument,
  getStatusDescriptionId,
  createBadgeElement,
  createMissingPartsBannerElement,
  createTreeNodeElement,
  normalizeStatus,
  escapeCsvField,
  buildBomData,
  serializeBomCsv,
  serializeBomJson,
} from "../site/viewer/assembly_ui.js";
import { createMinimalDocument } from "./helpers/mock_dom.mjs";

import { VirtualFileCatalog } from "../site/viewer/catalog.js";
import { AssemblyScene, GeometryPool, buildBufferGeometry } from "../site/viewer/assembly_scene.js";

const tests = [];
function test(name, fn) {
  tests.push({ name, fn });
}

console.log("Running Assembly UI & Classification Tree test suite (Ticket P3-V5)...\n");

/* -------------------------------------------------------------------------- */
/* Test 1: The 4 Canonical Classification Badges (§4.1, §3.2)                 */
/* -------------------------------------------------------------------------- */
test("The 4 Canonical Classification Badges render with exact classes, labels, and colors", () => {
  const doc = createMinimalDocument();

  // 1. Placed (Green #22c55e / var(--color-success))
  const placedEl = createBadgeElement(STATUS_PLACED, {}, doc);
  assert.ok(placedEl.classList.contains("badge-placed"), "Placed badge must have class badge-placed");
  assert.ok(placedEl.className.includes("pill good"), "Placed badge must have class pill good");
  assert.equal(placedEl.textContent, "Placed", "Placed badge must display label 'Placed'");
  assert.ok(placedEl.title.includes("3D position"), "Placed tooltip must explain 3D position");
  assert.equal(placedEl.getAttribute("data-status"), STATUS_PLACED);
  assert.equal(BADGE_CONFIG[STATUS_PLACED].colorHex, "#22c55e");
  assert.equal(BADGE_CONFIG[STATUS_PLACED].cssVar, "var(--color-success)");

  // 2. At origin (Cyan/Blue #06b6d4 / var(--color-info))
  const identityEl = createBadgeElement(STATUS_IDENTITY, {}, doc);
  assert.ok(identityEl.classList.contains("badge-identity"), "Identity badge must have class badge-identity");
  assert.ok(identityEl.className.includes("pill neutral"), "Identity badge must have class pill neutral");
  assert.equal(identityEl.textContent, "At origin", "Identity badge must display label 'At origin'");
  assert.ok(identityEl.title.includes("origin"), "Identity tooltip must mention origin");
  assert.equal(identityEl.getAttribute("data-status"), STATUS_IDENTITY);
  assert.equal(BADGE_CONFIG[STATUS_IDENTITY].colorHex, "#06b6d4");
  assert.equal(BADGE_CONFIG[STATUS_IDENTITY].cssVar, "var(--color-info)");

  // 3. Missing part (Amber/Yellow #f59e0b / var(--color-warning))
  const unresolvedEl = createBadgeElement(STATUS_UNRESOLVED, {}, doc);
  assert.ok(unresolvedEl.classList.contains("badge-unresolved"), "Unresolved badge must have class badge-unresolved");
  assert.ok(unresolvedEl.className.includes("pill warn"), "Unresolved badge must have class pill warn");
  assert.equal(unresolvedEl.textContent, "Missing part", "Unresolved badge must display label 'Missing part'");
  assert.ok(unresolvedEl.title.includes("not found"), "Unresolved tooltip must mention part file not found");
  assert.equal(unresolvedEl.getAttribute("data-status"), STATUS_UNRESOLVED);
  assert.equal(BADGE_CONFIG[STATUS_UNRESOLVED].colorHex, "#f59e0b");
  assert.equal(BADGE_CONFIG[STATUS_UNRESOLVED].cssVar, "var(--color-warning)");

  // 4. Placement unavailable (Red/Rose #ef4444 / var(--color-danger))
  const undecodableEl = createBadgeElement(STATUS_UNDECODABLE, {}, doc);
  assert.ok(undecodableEl.classList.contains("badge-undecodable"), "Undecodable badge must have class badge-undecodable");
  assert.ok(undecodableEl.className.includes("pill bad"), "Undecodable badge must have class pill bad");
  assert.equal(undecodableEl.textContent, "Placement unavailable", "Undecodable badge must display label 'Placement unavailable'");
  assert.ok(undecodableEl.title.includes("hidden instead of placed at the origin"), "Undecodable tooltip must explain anti-masking in plain language");
  assert.equal(undecodableEl.getAttribute("data-status"), STATUS_UNDECODABLE);
  assert.equal(BADGE_CONFIG[STATUS_UNDECODABLE].colorHex, "#ef4444");
  assert.equal(BADGE_CONFIG[STATUS_UNDECODABLE].cssVar, "var(--color-danger)");

  // Normalization and case insensitivity
  assert.equal(normalizeStatus("Resolved & Placed"), STATUS_PLACED);
  assert.equal(normalizeStatus("Resolved & Identity"), STATUS_IDENTITY);
  assert.equal(normalizeStatus("At origin"), STATUS_IDENTITY);
  assert.equal(normalizeStatus("Unresolved Part"), STATUS_UNRESOLVED);
  assert.equal(normalizeStatus("Missing part"), STATUS_UNRESOLVED);
  assert.equal(normalizeStatus("Undecodable Placement"), STATUS_UNDECODABLE);
  assert.equal(normalizeStatus("Placement unavailable"), STATUS_UNDECODABLE);
  assert.equal(normalizeStatus("placed"), STATUS_PLACED);
});

/* -------------------------------------------------------------------------- */
/* Test 2: Anti-Omission Invariant — Unresolved parts are never omitted       */
/* -------------------------------------------------------------------------- */
test("Anti-Omission Invariant: Unresolved parts are NEVER omitted from instance tree", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const summaryContainer = doc.createElement("div");

  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
    summaryContainer,
  });

  // Synthetic document with all 4 states
  const productDoc = {
    schema_version: 1,
    product_name: "AntiOmission_Prod1.CATProduct",
    detected_version: "V5R21",
    total_instances: 4,
    instances: [
      {
        instance_name: "Arm_Placed.1",
        part_number: "Arm",
        pairing_rule: PAIRING_RULE_TRIPLE,
        placement_status: STATUS_PLACED,
        transform: [10.0, 20.0, 30.0, 0.7071, 0.0, 0.7071, 0.0],
      },
      {
        instance_name: "Base_Identity.1",
        part_number: "Base",
        pairing_rule: PAIRING_RULE_DESC_BLOCK,
        placement_status: STATUS_IDENTITY,
        transform: null,
      },
      {
        instance_name: "MissingPin_Unresolved.1",
        part_number: "Pin_Missing",
        pairing_rule: PAIRING_RULE_BARE_PAIR,
        placement_status: STATUS_UNRESOLVED,
        transform: null,
      },
      {
        instance_name: "LegacyR15_Undecodable.1",
        part_number: "Pin_Legacy",
        pairing_rule: PAIRING_RULE_TRIPLE,
        placement_status: STATUS_UNDECODABLE,
        transform: null,
        classification_detail: "R15 legacy reference tags undecoded",
      },
    ],
  };

  ui.setAssembly(productDoc);

  // Assert tree has root container and <ul> list
  const rootRow = treeContainer.querySelector(".tree-root-row");
  assert.ok(rootRow, "Tree must include root product row");
  assert.ok(rootRow.getAttribute("data-root-name").includes("AntiOmission_Prod1.CATProduct"));

  const treeList = treeContainer.querySelector(".assembly-tree");
  assert.ok(treeList, "Tree must include .assembly-tree <ul> element");

  const nodes = treeList.querySelectorAll(".tree-node");
  assert.equal(nodes.length, 4, "Instance tree MUST render all 4 declared instances exactly");

  // Specific Anti-Omission check for the unresolved instance:
  const unresolvedNode = treeList.querySelector('[data-instance-id="MissingPin_Unresolved.1"]');
  assert.ok(unresolvedNode, "Unresolved instance MissingPin_Unresolved.1 MUST BE VISIBLE IN TREE (never omitted!)");
  assert.ok(unresolvedNode.classList.contains("status-unresolved"), "Unresolved node must have class status-unresolved");
  assert.ok(unresolvedNode.innerHTML.includes("badge-unresolved"), "Unresolved node must have badge-unresolved element");
  assert.ok(unresolvedNode.innerHTML.includes("Missing part"), "Unresolved node must render label 'Missing part'");

  // Unresolved instance visibility and isolate buttons must be disabled
  const visBtn = unresolvedNode.querySelector(".inst-vis-toggle");
  assert.ok(visBtn, "Visibility toggle button must exist");
  assert.equal(visBtn.disabled, true, "Unresolved instance visibility toggle MUST be disabled");

  const isoBtn = unresolvedNode.querySelector(".inst-isolate-btn");
  assert.ok(isoBtn, "Isolate button must exist");
  assert.equal(isoBtn.disabled, true, "Unresolved instance isolate button MUST be disabled");
});

/* -------------------------------------------------------------------------- */
/* Test 3: Anti-Masking Invariant — Undecodable placements never identity     */
/* -------------------------------------------------------------------------- */
test("Anti-Masking Invariant: Undecodable placements NEVER fall back to origin identity", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const inspectorContainer = doc.createElement("div");

  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
    inspectorContainer,
  });

  const undecodableRec = {
    instance_name: "Undecodable_Motor.1",
    part_number: "Motor_90W",
    pairing_rule: PAIRING_RULE_TRIPLE,
    placement_status: STATUS_UNDECODABLE,
    transform: null,
    classification_detail: "constraint mesh override: 12 records for 16 instances",
  };

  ui.setAssembly({
    product_name: "TestProduct.CATProduct",
    instances: [undecodableRec],
  });

  // Select the undecodable instance
  ui.selectInstance("Undecodable_Motor.1");

  // Verify inspector content
  const inspectorContent = inspectorContainer.querySelector(".inspector-content");
  assert.ok(inspectorContent, "Inspector content must be rendered");
  assert.equal(inspectorContent.getAttribute("data-instance-id"), "Undecodable_Motor.1");

  const inspectorHtml = inspectorContainer.innerHTML;

  // Anti-masking assertions:
  assert.ok(inspectorHtml.includes("badge-undecodable"), "Inspector must show badge-undecodable");
  assert.ok(inspectorHtml.includes("Placement unavailable"), "Inspector must display 'Placement unavailable'");
  assert.ok(inspectorHtml.includes("hidden from the 3D view rather than placed at the origin"), "Inspector must explicitly state plain anti-masking notice");
  assert.ok(inspectorHtml.includes("constraint mesh override"), "Inspector must display classification detail");

  // Invariant verification: MUST NOT render false identity transform
  assert.equal(
    inspectorHtml.includes('aria-label="Identity coordinates table"'),
    false,
    "Undecodable placement MUST NOT render identity coordinates table (Clause 3 violation!)"
  );
});

/* -------------------------------------------------------------------------- */
/* Test 4: Instance Selection & Event Dispatch with Transform Details        */
/* -------------------------------------------------------------------------- */
test("Instance click dispatches selection event and updates Inspector with transform details", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const inspectorContainer = doc.createElement("div");

  let selectedEventFired = false;
  let selectedDetail = null;
  let callbackFired = false;
  let callbackRecord = null;

  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
    inspectorContainer,
    onSelectInstance(record) {
      callbackFired = true;
      callbackRecord = record;
    },
  });

  doc.body.addEventListener("instance-selected", (ev) => {
    selectedEventFired = true;
    selectedDetail = ev.detail;
  });

  const placedRecord = {
    instance_name: "Bracket_Left.1",
    part_number: "Bracket_2026",
    pairing_rule: PAIRING_RULE_TRIPLE,
    placement_status: STATUS_PLACED,
    transform: [-15.5, 32.25, 120.0, 0.70710678, 0.0, 0.0, 0.70710678],
    object_tag: 0x1234,
  };

  ui.setAssembly({
    product_name: "Carrier.CATProduct",
    instances: [placedRecord],
  });

  // Click on the node select button
  const selectBtn = treeContainer.querySelector(".node-select-btn");
  assert.ok(selectBtn, "Node select button must exist");
  selectBtn.click();

  // 1. Verify callback and event
  assert.ok(callbackFired, "onSelectInstance callback must fire on click");
  assert.equal(callbackRecord.instance_name, "Bracket_Left.1");
  assert.ok(selectedEventFired, "instance-selected DOM event must be dispatched");
  assert.equal(selectedDetail.instanceId, "Bracket_Left.1");
  assert.deepEqual(selectedDetail.transform, [-15.5, 32.25, 120.0, 0.70710678, 0.0, 0.0, 0.70710678]);

  // 2. Verify visual selection highlight
  const selectedNode = treeContainer.querySelector('.tree-node[data-instance-id="Bracket_Left.1"]');
  assert.ok(selectedNode.classList.contains("selected"), "Selected tree node must have class 'selected'");

  // 3. Verify Inspector panel transform table
  const inspectorHtml = inspectorContainer.innerHTML;
  assert.ok(inspectorHtml.includes("Bracket_Left.1"), "Inspector must show instance name");
  assert.ok(inspectorHtml.includes("Bracket_2026"), "Inspector must show part number");
  assert.ok(inspectorHtml.includes("triple"), "Inspector must show pairing rule");
  assert.ok(inspectorHtml.includes("0x1234"), "Inspector must show object tag in hex");

  // Translation table verification [X, Y, Z] in mm
  assert.ok(inspectorHtml.includes("-15.5000 mm"), "Transform table must show X translation in mm");
  assert.ok(inspectorHtml.includes("32.2500 mm"), "Transform table must show Y translation in mm");
  assert.ok(inspectorHtml.includes("120.0000 mm"), "Transform table must show Z translation in mm");

  // Default rotation verification in XYZ degrees (90 deg around Z)
  assert.ok(inspectorHtml.includes("Rotation (deg)"), "Transform table must show Rotation (deg) by default");
  assert.ok(inspectorHtml.includes("90.0°"), "Transform table must show 90.0 deg Z rotation");

  // Technical details collapsed disclosure verification (Pairing Rule, Object Tag, Quaternion)
  const techDetails = inspectorContainer.querySelector("details.tech-details");
  assert.ok(techDetails, "Inspector must include collapsed Technical details disclosure");
  assert.equal(techDetails.hasAttribute("open"), false, "Technical details must be collapsed by default");
  const techHtml = techDetails.innerHTML;
  assert.ok(techHtml.includes("Pairing Rule") && techHtml.includes("triple"), "Technical details must include pairing rule");
  assert.ok(techHtml.includes("Object Tag") && techHtml.includes("0x1234"), "Technical details must include object tag");
  assert.ok(techHtml.includes("Quaternion (w-first)") && techHtml.includes("Q<sub>w</sub>") && techHtml.includes("0.7071"), "Technical details must include w-first quaternion");
});

/* -------------------------------------------------------------------------- */
/* Test 5: Visibility Toggle & Scene Callback                                 */
/* -------------------------------------------------------------------------- */
test("Visibility toggle triggers callback, updates UI state, and calls scene.setInstanceVisibility", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");

  // Mock scene tracking visibility
  const visibilityCalls = [];
  const mockScene = {
    setInstanceVisibility(id, bool) {
      visibilityCalls.push({ id, bool });
      return true;
    },
  };

  let callbackInstanceId = null;
  let callbackVisible = null;

  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
    scene: mockScene,
    onToggleVisibility(id, visible) {
      callbackInstanceId = id;
      callbackVisible = visible;
    },
  });

  const instanceRecord = {
    instance_name: "Bolt_M6.1",
    part_number: "Bolt_M6",
    placement_status: STATUS_PLACED,
    transform: [0, 0, 0, 1, 0, 0, 0],
  };

  ui.setAssembly({
    product_name: "Fasteners.CATProduct",
    instances: [instanceRecord],
  });

  const visBtn = treeContainer.querySelector(".inst-vis-toggle");
  assert.ok(visBtn, "Visibility toggle button must exist");
  assert.equal(ui.getInstanceVisibility("Bolt_M6.1"), true, "Initial visibility should be true");

  // Click 1: Toggle from visible (true) -> hidden (false)
  visBtn.click();

  assert.equal(callbackInstanceId, "Bolt_M6.1");
  assert.equal(callbackVisible, false, "Callback must receive visible=false");
  assert.equal(ui.getInstanceVisibility("Bolt_M6.1"), false);
  assert.deepEqual(visibilityCalls[0], { id: "Bolt_M6.1", bool: false }, "Scene must receive setInstanceVisibility(id, false)");
  assert.ok(visBtn.classList.contains("is-hidden"), "Button should have is-hidden class when hidden");

  // Click 2: Toggle from hidden (false) -> visible (true)
  visBtn.click();

  assert.equal(callbackVisible, true, "Callback must receive visible=true");
  assert.equal(ui.getInstanceVisibility("Bolt_M6.1"), true);
  assert.deepEqual(visibilityCalls[1], { id: "Bolt_M6.1", bool: true }, "Scene must receive setInstanceVisibility(id, true)");
  assert.equal(visBtn.classList.contains("is-hidden"), false, "Button should remove is-hidden class when visible");
});

/* -------------------------------------------------------------------------- */
/* Test 6: Camera Focus / Isolate Instance                                    */
/* -------------------------------------------------------------------------- */
test("Camera isolate button calls scene.isolateInstance and updates UI button state", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");

  const isolateCalls = [];
  const mockScene = {
    setInstanceVisibility() {},
    isolateInstance(id) {
      isolateCalls.push(id);
      return id;
    },
  };

  let isolatedCallbackId = null;
  let isolatedCallbackState = null;

  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
    scene: mockScene,
    onIsolateInstance(id, isIso) {
      isolatedCallbackId = id;
      isolatedCallbackState = isIso;
    },
  });

  ui.setAssembly({
    product_name: "Housing.CATProduct",
    instances: [
      { instance_name: "Shell_Top.1", part_number: "Shell_Top", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Shell_Bottom.1", part_number: "Shell_Bottom", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
    ],
  });

  const node = treeContainer.querySelector('[data-instance-id="Shell_Top.1"]');
  const isoBtn = node.querySelector(".inst-isolate-btn");
  assert.ok(isoBtn, "Isolate button must exist");

  // 1. Isolate Shell_Top.1
  isoBtn.click();

  assert.equal(ui.getIsolatedInstance(), "Shell_Top.1");
  assert.equal(isolatedCallbackId, "Shell_Top.1");
  assert.equal(isolatedCallbackState, true);
  assert.equal(isolateCalls[0], "Shell_Top.1");
  assert.ok(isoBtn.classList.contains("is-isolated"), "Button must have is-isolated class");

  // 2. Click again: Restore all
  isoBtn.click();

  assert.equal(ui.getIsolatedInstance(), null);
  assert.equal(isolatedCallbackState, false);
  assert.equal(isolateCalls[1], null);
  assert.equal(isoBtn.classList.contains("is-isolated"), false, "Button must remove is-isolated class");
});

/* -------------------------------------------------------------------------- */
/* Test 7: Toolbar Exploded View Slider (lambda in [0.0, 3.0])                */
/* -------------------------------------------------------------------------- */
test("Exploded View slider updates real-time display and calls scene.setExplodedScale", () => {
  const doc = createMinimalDocument();
  const toolbarContainer = doc.createElement("div");

  let sceneExplodeScale = null;
  const mockScene = {
    setExplodedScale(scale) {
      sceneExplodeScale = scale;
      return scale;
    },
  };

  let callbackScale = null;

  const ui = new AssemblyUI({
    document: doc,
    toolbarContainer,
    scene: mockScene,
    onExplodeChange(scale) {
      callbackScale = scale;
    },
  });

  ui.setAssembly({
    product_name: "Gearbox.CATProduct",
    instances: [],
  });

  const slider = toolbarContainer.querySelector("#explode-slider");
  const valueDisplay = toolbarContainer.querySelector("#explode-value");

  assert.ok(slider, "Exploded slider input must exist");
  assert.ok(valueDisplay, "Exploded value display must exist");
  assert.equal(slider.getAttribute("min"), "0.0");
  assert.equal(slider.getAttribute("max"), "3.0");
  assert.equal(valueDisplay.textContent, "0.00");

  // Set scale programmatically
  ui.setExplodedScale(1.85);

  assert.equal(ui.getExplodedScale(), 1.85);
  assert.equal(sceneExplodeScale, 1.85);
  assert.equal(callbackScale, 1.85);
  assert.equal(valueDisplay.textContent, "1.85");
  assert.equal(slider.value, "1.85");

  // Clamping test: scale < 0 clamps to 0.0, scale > 3.0 clamps to 3.0
  ui.setExplodedScale(-0.5);
  assert.equal(ui.getExplodedScale(), 0.0);

  ui.setExplodedScale(5.0);
  assert.equal(ui.getExplodedScale(), 3.0);
});

/* -------------------------------------------------------------------------- */
/* Test 8: Summary Bar Counts Verification                                    */
/* -------------------------------------------------------------------------- */
test("Summary Bar renders correct totals and canonical status breakdowns", () => {
  const doc = createMinimalDocument();
  const summaryContainer = doc.createElement("div");

  const ui = new AssemblyUI({
    document: doc,
    summaryContainer,
  });

  const counts = {
    total: 10,
    placed: 6,
    identity: 2,
    unresolved: 1,
    undecodable: 1,
  };

  ui.renderSummary(counts);

  const html = summaryContainer.innerHTML;
  assert.ok(html.includes("Total") && html.includes("10"), "Summary must display total count 10");
  assert.ok(html.includes("Placed") && html.includes("6"), "Summary must display placed count 6");
  assert.ok(html.includes("Identity") && html.includes("2"), "Summary must display identity count 2");
  assert.ok(html.includes("Unresolved") && html.includes("1"), "Summary must display unresolved count 1");
  assert.ok(html.includes("Undecodable") && html.includes("1"), "Summary must display undecodable count 1");
});

/* -------------------------------------------------------------------------- */
/* Test 9: Multi-Product Assembly Switcher (§4.3)                             */
/* -------------------------------------------------------------------------- */
test("Multi-product switcher handles selection and change notifications", () => {
  const doc = createMinimalDocument();
  const switcherContainer = doc.createElement("div");

  let switchedProduct = null;

  const ui = new AssemblyUI({
    document: doc,
    switcherContainer,
    onSwitchProduct(prod) {
      switchedProduct = prod;
    },
  });

  // 1. Single product: switcher remains empty
  ui.setProductList([{ name: "OnlyOne.CATProduct" }]);
  assert.equal(switcherContainer.innerHTML, "", "Switcher should not show for single product");

  // 2. Multi-product dataset: switcher renders select dropdown
  const products = [
    { name: "RootProduct.CATProduct", stem: "RootProduct" },
    { name: "SubAssembly_A.CATProduct", stem: "SubAssembly_A" },
    { name: "SubAssembly_B.CATProduct", stem: "SubAssembly_B" },
  ];

  ui.setProductList(products, "RootProduct.CATProduct");

  const select = switcherContainer.querySelector("#root-product-select");
  assert.ok(select, "Select dropdown must be rendered for multi-product dataset");
  assert.ok(select.innerHTML.includes("SubAssembly_A.CATProduct"));

  // Trigger change
  select.value = "SubAssembly_A.CATProduct";
  select.dispatchEvent({ type: "change" });

  assert.ok(switchedProduct, "onSwitchProduct callback must fire on select change");
  assert.equal(switchedProduct.name, "SubAssembly_A.CATProduct");
});

/* -------------------------------------------------------------------------- */
/* Test 10: Integration with VirtualFileCatalog and AssemblyScene             */
/* -------------------------------------------------------------------------- */
test("Full Integration: VirtualFileCatalog resolution and AssemblyScene coordination", () => {
  const catalog = new VirtualFileCatalog();
  catalog.registerFile({ name: "Base.CATPart", bytes: new Uint8Array([1, 2, 3]) });
  // Note: "MissingBracket.CATPart" is intentionally omitted from catalog!

  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const summaryContainer = doc.createElement("div");
  const inspectorContainer = doc.createElement("div");

  const scene = new AssemblyScene(null, { applyRootBasis: false });

  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
    summaryContainer,
    inspectorContainer,
    scene,
    catalog,
  });

  const productDoc = {
    product_name: "CatalogCoordination.CATProduct",
    instances: [
      {
        instance_name: "Base.1",
        part_number: "Base",
        placement_status: STATUS_PLACED,
        transform: [10, 20, 30, 1, 0, 0, 0],
      },
      {
        instance_name: "MissingBracket.1",
        part_number: "MissingBracket", // Not in catalog!
        placement_status: STATUS_PLACED, // Parser declared placed, but catalog lacks file!
        transform: [0, 0, 0, 1, 0, 0, 0],
      },
    ],
  };

  ui.setAssembly(productDoc, catalog);

  // MissingBracket should be reconciled as unresolved because catalog lacks part!
  const missingNode = treeContainer.querySelector('[data-instance-id="MissingBracket.1"]');
  assert.ok(missingNode, "Missing bracket must be visible in tree");
  assert.ok(missingNode.classList.contains("status-unresolved"), "Missing bracket must be marked status-unresolved");
  assert.ok(missingNode.innerHTML.includes("badge-unresolved"), "Missing bracket must render badge-unresolved");

  // Base.1 is resolved and placed
  const baseNode = treeContainer.querySelector('[data-instance-id="Base.1"]');
  assert.ok(baseNode, "Base instance must be visible in tree");
  assert.ok(baseNode.classList.contains("status-placed"), "Base instance must be marked status-placed");

  // Tree selection updates inspector
  ui.selectInstance("MissingBracket.1");
  const inspectorHtml = inspectorContainer.innerHTML;
  assert.ok(inspectorHtml.includes("Missing part"));
  assert.ok(inspectorHtml.includes("was not included"));
});

/* -------------------------------------------------------------------------- */
/* #1300: browser DOM events and isolation                                    */
/* -------------------------------------------------------------------------- */
function twoPartProduct() {
  return {
    product_name: "Two.CATProduct",
    instances: ["A.1", "B.1"].map((name) => ({
      instance_name: name,
      part_number: name.slice(0, 1),
      placement_status: STATUS_PLACED,
      transform: [0, 0, 0, 1, 0, 0, 0],
    })),
  };
}

test("#1300: UI events are real Events where the document has a window", () => {
  const doc = createMinimalDocument();
  doc.defaultView = { CustomEvent };
  const treeContainer = doc.createElement("div");
  const seen = [];
  // A browser element refuses a plain object; Node's EventTarget does the same.
  const real = new EventTarget();
  treeContainer.dispatchEvent = (ev) => real.dispatchEvent(ev);
  doc.body.dispatchEvent = (ev) => new EventTarget().dispatchEvent(ev);
  real.addEventListener("instance-selected", (ev) => seen.push(ev.detail.instanceId));
  const ui = new AssemblyUI({ document: doc, treeContainer });
  ui.setAssembly(twoPartProduct(), null);
  ui.selectInstance("A.1");
  assert.deepEqual(seen, ["A.1"]);
});

test("#1300: isolate stays applied when the viewer callback repeats it on the scene", () => {
  const doc = createMinimalDocument();
  const scene = new AssemblyScene(null, { applyRootBasis: false });
  const ui = new AssemblyUI({
    document: doc,
    treeContainer: doc.createElement("div"),
    scene,
    // The wiring of site/viewer/viewer.js
    onIsolateInstance: (id, iso) => scene.isolateInstance(id, iso),
  });
  const product = twoPartProduct();
  for (const rec of product.instances) scene.addInstance(rec);
  ui.setAssembly(product, null);

  ui.isolateInstance("A.1");
  assert.equal(scene.getInstance("A.1").visible, true);
  assert.equal(scene.getInstance("B.1").visible, false);

  ui.isolateInstance("A.1");
  assert.equal(scene.getInstance("A.1").visible, true);
  assert.equal(scene.getInstance("B.1").visible, true);
  assert.equal(scene.isolatedInstanceId, null);
});

test("#1303.4: the explode slider keeps the page's label across reloads", () => {
  const doc = createMinimalDocument();
  const toolbar = doc.createElement("div");
  const label = doc.createElement("label");
  label.textContent = "Separar";
  toolbar.appendChild(label);
  const ui = new AssemblyUI({
    document: doc,
    treeContainer: doc.createElement("div"),
    toolbarContainer: toolbar,
  });
  ui.setAssembly(twoPartProduct(), null);
  assert.equal(toolbar.querySelector("label").textContent, "Separar");
  ui.clear();
  ui.setAssembly(twoPartProduct(), null);
  assert.equal(toolbar.querySelector("label").textContent, "Separar");
});

test("Bulk action bar: Show All, Hide Others, Ghost Others, and selection disabled states", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const actionsContainer = doc.createElement("div");
  const scene = new AssemblyScene(null, { applyRootBasis: false });
  const geom = buildBufferGeometry([0, 0, 0, 2, 0, 0, 0, 2, 0], [0, 1, 2]);
  scene.registerGeometry("Bracket", geom);
  scene.registerGeometry("Housing", geom);
  scene.registerGeometry("Bolt", geom);

  const product = {
    schema_version: 1,
    product_name: "Submarine_Hull.CATProduct",
    detected_version: "V5R21",
    instances: [
      {
        instance_name: "Bracket_Main.1",
        part_number: "Bracket",
        pairing_rule: PAIRING_RULE_TRIPLE,
        placement_status: STATUS_PLACED,
        transform: [10, 20, 30, 1, 0, 0, 0],
      },
      {
        instance_name: "Housing_Top.1",
        part_number: "Housing",
        pairing_rule: PAIRING_RULE_TRIPLE,
        placement_status: STATUS_PLACED,
        transform: [0, 50, 0, 1, 0, 0, 0],
      },
      {
        instance_name: "Bolt_M8.1",
        part_number: "Bolt",
        pairing_rule: PAIRING_RULE_DESC_BLOCK,
        placement_status: STATUS_IDENTITY,
        transform: null,
      },
      {
        instance_name: "Gasket_Seal.1",
        part_number: "Gasket",
        pairing_rule: PAIRING_RULE_BARE_PAIR,
        placement_status: STATUS_UNRESOLVED,
        transform: null,
      },
      {
        instance_name: "Sensor_Mount.1",
        part_number: "Bracket",
        pairing_rule: PAIRING_RULE_TRIPLE,
        placement_status: STATUS_UNDECODABLE,
        transform: null,
      },
    ],
  };

  for (const rec of product.instances) {
    scene.addInstance(rec);
  }

  let setAllVisCalls = 0;
  let clearIsoCalls = 0;
  const origSetAll = scene.setAllVisibility.bind(scene);
  const origClearIso = scene.clearIsolation.bind(scene);
  scene.setAllVisibility = (v) => {
    setAllVisCalls++;
    return origSetAll(v);
  };
  scene.clearIsolation = () => {
    clearIsoCalls++;
    return origClearIso();
  };

  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
    actionsContainer,
    scene,
    onIsolateInstance: (id, iso) => scene.isolateInstance(id, iso),
  });
  ui.setAssembly(product, null);

  const showAllBtn = actionsContainer.querySelector("#assembly-show-all");
  const hideOthersBtn = actionsContainer.querySelector("#assembly-hide-others");
  const ghostOthersBtn = actionsContainer.querySelector("#assembly-ghost-others");
  const exportCsvBtn = actionsContainer.querySelector("#assembly-export-csv");
  const exportJsonBtn = actionsContainer.querySelector("#assembly-export-json");

  assert.ok(showAllBtn && hideOthersBtn && ghostOthersBtn && exportCsvBtn && exportJsonBtn);
  // Before selection: Show All & Export enabled, Hide Others & Ghost Others disabled
  assert.equal(showAllBtn.disabled, false);
  assert.equal(exportCsvBtn.disabled, false);
  assert.equal(exportJsonBtn.disabled, false);
  assert.equal(hideOthersBtn.disabled, true, "Hide Others disabled without selection");
  assert.equal(ghostOthersBtn.disabled, true, "Ghost Others disabled without selection");

  // Selecting unresolved or undecodable keeps Hide Others and Ghost Others disabled
  ui.selectInstance("Gasket_Seal.1");
  assert.equal(hideOthersBtn.disabled, true, "Hide Others disabled for unresolved selection");
  assert.equal(ghostOthersBtn.disabled, true, "Ghost Others disabled for unresolved selection");

  ui.selectInstance("Sensor_Mount.1");
  assert.equal(hideOthersBtn.disabled, true, "Hide Others disabled for undecodable selection");
  assert.equal(ghostOthersBtn.disabled, true, "Ghost Others disabled for undecodable selection");

  // Selecting placed instance enables Hide Others and Ghost Others
  ui.selectInstance("Bracket_Main.1");
  assert.equal(hideOthersBtn.disabled, false);
  assert.equal(ghostOthersBtn.disabled, false);

  // Clicking Hide Others isolates Bracket_Main.1 and syncs all row eye icons
  hideOthersBtn.click();
  assert.equal(ui.getIsolatedInstance(), "Bracket_Main.1");
  assert.equal(scene.getInstanceVisibility("Bracket_Main.1"), true);
  assert.equal(scene.getInstanceVisibility("Housing_Top.1"), false);
  assert.equal(scene.getInstanceVisibility("Bolt_M8.1"), false);
  assert.equal(ui.getInstanceVisibility("Bracket_Main.1"), true);
  assert.equal(ui.getInstanceVisibility("Housing_Top.1"), false);
  const housingNode = treeContainer.querySelector('[data-instance-id="Housing_Top.1"]');
  const housingVisBtn = housingNode.querySelector(".inst-vis-toggle");
  assert.ok(housingVisBtn.classList.contains("is-hidden"), "Hidden row eye button marked is-hidden");

  // Clicking Hide Others a second time stays isolated (idempotent)
  hideOthersBtn.click();
  assert.equal(ui.getIsolatedInstance(), "Bracket_Main.1");
  assert.equal(scene.getInstanceVisibility("Housing_Top.1"), false);

  // Clicking Show All calls setAllVisibility + clearIsolation, restores placed/identity, keeps unresolved hidden
  showAllBtn.click();
  assert.equal(setAllVisCalls, 1, "Show All calls scene.setAllVisibility");
  assert.equal(clearIsoCalls, 1, "Show All calls scene.clearIsolation");
  assert.equal(ui.getIsolatedInstance(), null);
  assert.equal(scene.getInstanceVisibility("Bracket_Main.1"), true);
  assert.equal(scene.getInstanceVisibility("Housing_Top.1"), true);
  assert.equal(scene.getInstanceVisibility("Bolt_M8.1"), true);
  assert.equal(scene.getInstanceVisibility("Gasket_Seal.1"), false, "Unresolved stays hidden in scene");
  assert.equal(scene.getInstanceVisibility("Sensor_Mount.1"), false, "Undecodable stays hidden in scene");
  assert.equal(ui.getInstanceVisibility("Gasket_Seal.1"), false, "Unresolved stays hidden in UI");
  assert.equal(housingVisBtn.classList.contains("is-hidden"), false, "Row eye button restored");
  assert.equal(housingVisBtn.getAttribute("aria-pressed"), "true", "Row eye button pressed state restored");

  // Clicking Ghost Others toggles translucency on non-selected placed instances
  ghostOthersBtn.click();
  assert.equal(ui.ghostOthersActive, true);
  assert.equal(ghostOthersBtn.getAttribute("aria-pressed"), "true");
  assert.equal(scene.isGhostingActive(), true);
  assert.equal(scene.getGhostedTargetId(), "Bracket_Main.1");
  assert.equal(
    scene.getInstance("Housing_Top.1").getObjectByName("Housing_Top.1__mesh").material,
    scene.ghostMaterial
  );

  // Selecting another spatial instance re-targets ghosting
  ui.selectInstance("Bolt_M8.1");
  assert.equal(scene.getGhostedTargetId(), "Bolt_M8.1");

  // Selecting an unresolved instance clears ghosting cleanly
  ui.selectInstance("Gasket_Seal.1");
  assert.equal(ui.ghostOthersActive, false);
  assert.equal(scene.isGhostingActive(), false);
  assert.equal(ghostOthersBtn.getAttribute("aria-pressed"), "false");

  // Toggle Ghost Others on and off directly
  ui.selectInstance("Bracket_Main.1");
  ghostOthersBtn.click();
  assert.equal(scene.isGhostingActive(), true);
  ghostOthersBtn.click();
  assert.equal(scene.isGhostingActive(), false);
  assert.equal(ghostOthersBtn.getAttribute("aria-pressed"), "false");
});

test("BOM Export: RFC 4180 CSV and JSON serialization with part counts and anti-masking", () => {
  const doc = createMinimalDocument();
  const actionsContainer = doc.createElement("div");
  const exportsSeen = [];

  const product = {
    schema_version: 1,
    product_name: "Submarine_Hull.CATProduct",
    detected_version: "V5R21",
    instances: [
      {
        instance_name: 'Bracket, "Main".1',
        part_number: "PN-BRK",
        pairing_rule: PAIRING_RULE_TRIPLE,
        placement_status: STATUS_PLACED,
        transform: [142.5, -18.0, 64.25, 1, 0, 0, 0],
      },
      {
        instance_name: "Bracket_Sub.2",
        part_number: "PN-BRK",
        pairing_rule: PAIRING_RULE_TRIPLE,
        placement_status: STATUS_PLACED,
        transform: [10.0, 20.0, 30.0, 1, 0, 0, 0],
      },
      {
        instance_name: "Bolt_M8.1",
        part_number: "PN-BOLT",
        pairing_rule: PAIRING_RULE_DESC_BLOCK,
        placement_status: STATUS_IDENTITY,
        transform: null,
      },
      {
        instance_name: "Gasket_Seal.1",
        part_number: "PN-GSK",
        pairing_rule: PAIRING_RULE_BARE_PAIR,
        placement_status: STATUS_UNRESOLVED,
        transform: null,
      },
      {
        instance_name: "Sensor_Mount.1",
        part_number: "PN-SNS",
        pairing_rule: PAIRING_RULE_TRIPLE,
        placement_status: STATUS_UNDECODABLE,
        // Even if garbage transform array were attached, anti-masking must suppress it
        transform: [0, 0, 0, 1, 0, 0, 0],
      },
    ],
  };

  const ui = new AssemblyUI({
    document: doc,
    treeContainer: doc.createElement("div"),
    actionsContainer,
    onExportBom: (payload) => exportsSeen.push(payload),
  });
  ui.setAssembly(product, null);

  // Trigger CSV export via button
  actionsContainer.querySelector("#assembly-export-csv").click();
  assert.equal(exportsSeen.length, 1);
  assert.equal(exportsSeen[0].filename, "Submarine_Hull-bom.csv");
  assert.equal(exportsSeen[0].mimeType, "text/csv;charset=utf-8");

  const csv = exportsSeen[0].content;
  assert.ok(csv.includes("\r\n"), "CSV uses RFC 4180 CRLF line endings");
  const lines = csv.trimEnd().split("\r\n");
  assert.equal(lines.length, 6, "Header + 5 instance rows");
  assert.equal(
    lines[0],
    "instance_name,part_number,quantity,placement_status,pairing_rule,tx_mm,ty_mm,tz_mm,bbox_dx_mm,bbox_dy_mm,bbox_dz_mm,surface_area_mm2,volume_mm3,cog_x_mm,cog_y_mm,cog_z_mm,mass_g,volume_status",
  );
  // RFC 4180 quoting for comma & double-quote in instance name, quantity 2 for PN-BRK
  assert.equal(lines[1], '"Bracket, ""Main"".1",PN-BRK,2,placed,triple,142.5000,-18.0000,64.2500,,,,,,,,,,');
  assert.equal(lines[2], "Bracket_Sub.2,PN-BRK,2,placed,triple,10.0000,20.0000,30.0000,,,,,,,,,,");
  // Identity has canonical origin coordinates
  assert.equal(lines[3], "Bolt_M8.1,PN-BOLT,1,identity,desc_block,0.0000,0.0000,0.0000,,,,,,,,,,");
  // Unresolved without transform has empty coordinate fields (no fabricated origin zeros)
  assert.equal(lines[4], "Gasket_Seal.1,PN-GSK,1,unresolved,bare_pair,,,,,,,,,,,,,");
  // Undecodable strictly enforces anti-masking: empty coordinate fields
  assert.equal(lines[5], "Sensor_Mount.1,PN-SNS,1,undecodable,triple,,,,,,,,,,,,,");

  // Trigger JSON export via button
  actionsContainer.querySelector("#assembly-export-json").click();
  assert.equal(exportsSeen.length, 2);
  assert.equal(exportsSeen[1].filename, "Submarine_Hull-bom.json");
  assert.equal(exportsSeen[1].mimeType, "application/json;charset=utf-8");

  const parsed = JSON.parse(exportsSeen[1].content);
  assert.equal(parsed.schema, "cardis-bom-v1");
  assert.equal(parsed.assembly.product_name, "Submarine_Hull.CATProduct");
  assert.equal(parsed.assembly.detected_version, "V5R21");
  assert.equal(parsed.assembly.total_instances, 5);
  assert.deepEqual(parsed.assembly.counts, {
    total: 5,
    placed: 2,
    identity: 1,
    unresolved: 1,
    undecodable: 1,
  });
  assert.equal(parsed.mass_properties.unit, "mm");
  assert.equal(parsed.mass_properties.material.preset, "aluminum-6061");
  assert.equal(parsed.mass_properties.material.density_g_cm3, 2.7);
  assert.equal(parsed.mass_properties.rollup.total_volume, null);
  assert.equal(parsed.mass_properties.rollup.total_mass_g, null);
  assert.deepEqual(parsed.part_counts, {
    "PN-BRK": 2,
    "PN-BOLT": 1,
    "PN-GSK": 1,
    "PN-SNS": 1,
  });
  assert.equal(parsed.instances.length, 5);
  assert.deepEqual(parsed.instances[0].translation_mm, [142.5, -18, 64.25]);
  assert.equal(parsed.instances[0].quantity, 2);
  assert.equal(parsed.instances[0].bbox_extents, null);
  assert.equal(parsed.instances[0].surface_area, null);
  assert.equal(parsed.instances[0].volume, null);
  assert.equal(parsed.instances[0].mass_g, null);
  assert.deepEqual(parsed.instances[2].translation_mm, [0, 0, 0]);
  assert.equal(parsed.instances[3].translation_mm, null);
  assert.equal(parsed.instances[3].tx_mm, null);
  assert.equal(parsed.instances[4].placement_status, STATUS_UNDECODABLE);
  assert.equal(parsed.instances[4].translation_mm, null);
  assert.equal(parsed.instances[4].tx_mm, null);
  assert.equal(parsed.instances[4].ty_mm, null);
  assert.equal(parsed.instances[4].tz_mm, null);

  // Also check escapeCsvField directly
  assert.equal(escapeCsvField("plain"), "plain");
  assert.equal(escapeCsvField("a,b"), '"a,b"');
  assert.equal(escapeCsvField('a"b'), '"a""b"');
  assert.equal(escapeCsvField("line1\nline2"), '"line1\nline2"');
  for (const formula of ["=1+1", "+1+1", "@SUM(1)", "-2+3", "\t=1+1"]) {
    assert.equal(escapeCsvField(formula), `'${formula}`);
  }
  assert.equal(escapeCsvField("-1.0000"), "-1.0000", "negative coordinates stay numeric");
  assert.equal(serializeBomCsv(ui.instanceMap, product), csv);
  assert.equal(JSON.parse(serializeBomJson(ui.instanceMap, product)).assembly.total_instances, 5);
  assert.equal(buildBomData(ui.instanceMap, product).part_counts["PN-BRK"], 2);
});

test("BOM Export: includes cached geometry, mass, unit conversions, custom density, and enforces anti-masking", () => {
  const doc = createMinimalDocument();
  const actionsContainer = doc.createElement("div");
  const exportsSeen = [];
  const fakeGeom = { dispose() {} };
  const pool = new GeometryPool();

  // Closed solid: 20 x 100 x 60 mm box -> area 18,400 mm^2, volume 120,000 mm^3, local centroid (10, 50, 30)
  pool.set("SolidBlock", {
    geometry: fakeGeom,
    summary: {
      bounding_box: { min: [0, 0, 0], max: [20, 100, 60] },
      mass_properties: {
        surface_area: 18400,
        volume: 120000,
        centroid: [10, 50, 30],
        volume_valid: true,
        volume_invalid_reason: null,
      },
    },
  });

  // Open shell: 10 x 20 x 0 mm sheet -> area 200 mm^2, volume/CoG/mass withheld
  pool.set("OpenSheet", {
    geometry: fakeGeom,
    summary: {
      bounding_box: { min: [0, 0, 0], max: [10, 20, 0] },
      mass_properties: {
        surface_area: 200,
        volume: null,
        centroid: null,
        volume_valid: false,
        volume_invalid_reason: "open-shell",
      },
    },
  });

  // Metrics-only fallback (no summary.mass_properties)
  pool.set("MetricsPart", {
    geometry: fakeGeom,
    metrics: {
      triangleCount: 12,
      boundingBox: { min: [0, 0, 0], max: [10, 10, 10] },
      dimensions: [10, 10, 10],
      surfaceArea: 600,
      volume: 1000,
      closureStatus: "closed-manifold",
      volumeUnavailableReason: null,
    },
  });

  const s = Math.SQRT1_2; // 90 deg rotation around Z
  const product = {
    product_name: "Mass_Test.CATProduct",
    detected_version: "V5R21",
    instances: [
      {
        instance_name: "Solid_Origin.1",
        part_number: "SolidBlock",
        placement_status: STATUS_IDENTITY,
        pairing_rule: PAIRING_RULE_DESC_BLOCK,
        transform: null,
      },
      {
        instance_name: "Solid_Moved.2",
        part_number: "SolidBlock",
        placement_status: STATUS_PLACED,
        pairing_rule: PAIRING_RULE_TRIPLE,
        // 90 deg Z rotation of (10, 50, 30) -> (-50, 10, 30), then + (100, 0, 0) -> (50, 10, 30)
        transform: [100, 0, 0, s, 0, 0, s],
      },
      {
        instance_name: "Sheet_Open.1",
        part_number: "OpenSheet",
        placement_status: STATUS_PLACED,
        pairing_rule: PAIRING_RULE_TRIPLE,
        transform: [5, 5, 5, 1, 0, 0, 0],
      },
      {
        instance_name: "Metrics_Only.1",
        part_number: "MetricsPart",
        placement_status: STATUS_IDENTITY,
        pairing_rule: PAIRING_RULE_DESC_BLOCK,
        transform: null,
      },
      {
        instance_name: "Missing_Part.1",
        part_number: "GhostPart",
        placement_status: STATUS_UNRESOLVED,
        pairing_rule: PAIRING_RULE_BARE_PAIR,
        transform: null,
      },
      {
        instance_name: "Undecodable_Solid.1",
        part_number: "SolidBlock",
        placement_status: STATUS_UNDECODABLE,
        pairing_rule: PAIRING_RULE_TRIPLE,
        transform: null,
      },
    ],
  };

  const sceneStub = {
    geometryPool: pool,
    setInstanceVisibility() {},
    isolateInstance() {},
    setExplodedScale() {},
    clearHighlight() {},
    highlightInstance() {},
  };

  const ui = new AssemblyUI({
    document: doc,
    scene: sceneStub,
    treeContainer: doc.createElement("div"),
    actionsContainer,
    onExportBom: (payload) => exportsSeen.push(payload),
  });
  ui.setAssembly(product, null);

  // 1. Default unit (mm) + Aluminum 6061 (2.70 g/cm^3)
  actionsContainer.querySelector("#assembly-export-csv").click();
  actionsContainer.querySelector("#assembly-export-json").click();
  const csvMm = exportsSeen[0].content;
  const jsonMm = JSON.parse(exportsSeen[1].content);

  assert.equal(jsonMm.schema, "cardis-bom-v1");
  assert.equal(jsonMm.mass_properties.unit, "mm");
  assert.deepEqual(jsonMm.mass_properties.material, {
    preset: "aluminum-6061",
    label: "Aluminum 6061",
    density_g_cm3: 2.7,
  });

  // Closed solid at identity: extents [20, 100, 60], area 18400, vol 120000, CoG [10, 50, 30], mass 324 g
  const rowOrigin = jsonMm.instances[0];
  assert.deepEqual(rowOrigin.bbox_extents, [20, 100, 60]);
  assert.equal(rowOrigin.surface_area, 18400);
  assert.equal(rowOrigin.volume_valid, true);
  assert.equal(rowOrigin.volume_invalid_reason, null);
  assert.equal(rowOrigin.volume, 120000);
  assert.deepEqual(rowOrigin.world_center_of_gravity, [10, 50, 30]);
  assert.ok(Math.abs(rowOrigin.mass_g - 324) < 1e-9);

  // Closed solid rotated + translated: world CoG (50, 10, 30)
  const rowMoved = jsonMm.instances[1];
  assert.ok(Math.abs(rowMoved.world_center_of_gravity[0] - 50) < 1e-9);
  assert.ok(Math.abs(rowMoved.world_center_of_gravity[1] - 10) < 1e-9);
  assert.ok(Math.abs(rowMoved.world_center_of_gravity[2] - 30) < 1e-9);

  // Open shell: extents and surface area exported; volume, CoG, mass withheld; reason recorded
  const rowOpen = jsonMm.instances[2];
  assert.deepEqual(rowOpen.bbox_extents, [10, 20, 0]);
  assert.equal(rowOpen.surface_area, 200);
  assert.equal(rowOpen.volume_valid, false);
  assert.equal(rowOpen.volume_invalid_reason, "open-shell");
  assert.equal(rowOpen.volume, null);
  assert.equal(rowOpen.world_center_of_gravity, null);
  assert.equal(rowOpen.mass_g, null);

  // Metrics fallback row: extents, area, volume, mass populated; centroid null
  const rowMetrics = jsonMm.instances[3];
  assert.deepEqual(rowMetrics.bbox_extents, [10, 10, 10]);
  assert.equal(rowMetrics.surface_area, 600);
  assert.equal(rowMetrics.volume_valid, true);
  assert.equal(rowMetrics.volume, 1000);
  assert.equal(rowMetrics.world_center_of_gravity, null);
  assert.ok(Math.abs(rowMetrics.mass_g - 2.7) < 1e-9);

  // Unresolved & undecodable (even though SolidBlock is in pool): all null (anti-masking)
  for (const idx of [4, 5]) {
    const r = jsonMm.instances[idx];
    assert.equal(r.bbox_extents, null);
    assert.equal(r.surface_area, null);
    assert.equal(r.volume_valid, null);
    assert.equal(r.volume_invalid_reason, null);
    assert.equal(r.volume, null);
    assert.equal(r.world_center_of_gravity, null);
    assert.equal(r.mass_g, null);
  }

  // Assembly rollup: 2 SolidBlock instances (18400*2 + 200 open = 37000 area, 240000 vol, 648 g)
  // Note: MetricsPart has no massProperties so computeAssemblyMassRollup counts it in excluded_unavailable
  assert.equal(jsonMm.mass_properties.rollup.included_solid_count, 2);
  assert.equal(jsonMm.mass_properties.rollup.included_surface_count, 3);
  assert.equal(jsonMm.mass_properties.rollup.total_surface_area, 37000);
  assert.equal(jsonMm.mass_properties.rollup.total_volume, 240000);
  assert.ok(Math.abs(jsonMm.mass_properties.rollup.total_mass_g - 648) < 1e-9);
  assert.ok(Math.abs(jsonMm.mass_properties.rollup.world_center_of_gravity[0] - 30) < 1e-9);
  assert.ok(Math.abs(jsonMm.mass_properties.rollup.world_center_of_gravity[1] - 30) < 1e-9);
  assert.ok(Math.abs(jsonMm.mass_properties.rollup.world_center_of_gravity[2] - 30) < 1e-9);
  assert.equal(jsonMm.mass_properties.rollup.excluded_unresolved, 1);
  assert.equal(jsonMm.mass_properties.rollup.excluded_undecodable, 1);
  assert.equal(jsonMm.mass_properties.rollup.excluded_open_shell, 1);
  assert.equal(jsonMm.mass_properties.rollup.excluded_unavailable, 1);

  // Verify CSV rows in mm
  const mmLines = csvMm.trimEnd().split("\r\n");
  assert.equal(
    mmLines[0],
    "instance_name,part_number,quantity,placement_status,pairing_rule,tx_mm,ty_mm,tz_mm,bbox_dx_mm,bbox_dy_mm,bbox_dz_mm,surface_area_mm2,volume_mm3,cog_x_mm,cog_y_mm,cog_z_mm,mass_g,volume_status",
  );
  assert.equal(
    mmLines[1],
    "Solid_Origin.1,SolidBlock,3,identity,desc_block,0.0000,0.0000,0.0000,20.0000,100.0000,60.0000,18400.0000,120000.0000,10.0000,50.0000,30.0000,324.0000,valid",
  );
  assert.equal(
    mmLines[3],
    "Sheet_Open.1,OpenSheet,1,placed,triple,5.0000,5.0000,5.0000,10.0000,20.0000,0.0000,200.0000,,,,,,open-shell",
  );
  assert.equal(
    mmLines[5],
    "Missing_Part.1,GhostPart,1,unresolved,bare_pair,,,,,,,,,,,,,",
  );
  assert.equal(
    mmLines[6],
    "Undecodable_Solid.1,SolidBlock,3,undecodable,triple,,,,,,,,,,,,,",
  );

  // 2. Unit switching to cm + custom density (4.5 g/cm^3) via AssemblyUI state
  ui.massUnit = "cm";
  ui.massMaterialId = "custom";
  ui.massDensityGcm3 = 4.5;
  actionsContainer.querySelector("#assembly-export-csv").click();
  actionsContainer.querySelector("#assembly-export-json").click();
  const csvCm = exportsSeen[2].content;
  const jsonCm = JSON.parse(exportsSeen[3].content);

  assert.equal(jsonCm.mass_properties.unit, "cm");
  assert.deepEqual(jsonCm.mass_properties.material, {
    preset: "custom",
    label: "Custom",
    density_g_cm3: 4.5,
  });
  assert.deepEqual(jsonCm.instances[0].bbox_extents, [2, 10, 6]);
  assert.equal(jsonCm.instances[0].surface_area, 184);
  assert.equal(jsonCm.instances[0].volume, 120);
  assert.deepEqual(jsonCm.instances[0].world_center_of_gravity, [1, 5, 3]);
  // 120 cm^3 * 4.5 g/cm^3 = 540 g
  assert.ok(Math.abs(jsonCm.instances[0].mass_g - 540) < 1e-9);
  assert.ok(Math.abs(jsonCm.mass_properties.rollup.total_mass_g - 1080) < 1e-9);
  assert.equal(jsonCm.mass_properties.rollup.total_volume, 240);
  assert.equal(jsonCm.mass_properties.rollup.total_surface_area, 370);
  assert.deepEqual(jsonCm.mass_properties.rollup.world_center_of_gravity, [3, 3, 3]);

  const cmLines = csvCm.trimEnd().split("\r\n");
  assert.equal(
    cmLines[0],
    "instance_name,part_number,quantity,placement_status,pairing_rule,tx_mm,ty_mm,tz_mm,bbox_dx_cm,bbox_dy_cm,bbox_dz_cm,surface_area_cm2,volume_cm3,cog_x_cm,cog_y_cm,cog_z_cm,mass_g,volume_status",
  );
  assert.equal(
    cmLines[1],
    "Solid_Origin.1,SolidBlock,3,identity,desc_block,0.0000,0.0000,0.0000,2.0000,10.0000,6.0000,184.0000,120.0000,1.0000,5.0000,3.0000,540.0000,valid",
  );

  // 3. Unit switching to inches + Steel 304 preset (8.00 g/cm^3)
  const bomIn = buildBomData(ui.instanceMap, product, {
    geometryPool: pool,
    unit: "in",
    materialId: "steel-304",
  });
  assert.equal(bomIn.mass_properties.unit, "in");
  assert.equal(bomIn.mass_properties.material.preset, "steel-304");
  assert.equal(bomIn.mass_properties.material.density_g_cm3, 8);
  assert.ok(Math.abs(bomIn.instances[0].bbox_extents[0] - 20 / 25.4) < 1e-9);
  assert.ok(Math.abs(bomIn.instances[0].surface_area - 18400 / (25.4 * 25.4)) < 1e-9);
  assert.ok(Math.abs(bomIn.instances[0].volume - 120000 / (25.4 ** 3)) < 1e-9);
  assert.ok(Math.abs(bomIn.instances[0].mass_g - 960) < 1e-9);

  const csvIn = serializeBomCsv(ui.instanceMap, product, {
    geometryPool: pool,
    unit: "in",
    materialId: "steel-304",
  });
  const inHeader = csvIn.trimEnd().split("\r\n")[0];
  assert.equal(
    inHeader,
    "instance_name,part_number,quantity,placement_status,pairing_rule,tx_mm,ty_mm,tz_mm,bbox_dx_in,bbox_dy_in,bbox_dz_in,surface_area_in2,volume_in3,cog_x_in,cog_y_in,cog_z_in,mass_g,volume_status",
  );

  // 4. Flat preview mode omits assembly rollup totals (rollup: null)
  const bomFlat = buildBomData(ui.instanceMap, product, {
    geometryPool: pool,
    unit: "mm",
    flatPreview: true,
  });
  assert.equal(bomFlat.mass_properties.rollup, null);
  assert.deepEqual(bomFlat.instances[0].bbox_extents, [20, 100, 60]);
});

/* -------------------------------------------------------------------------- */
/* Flat Mesh Preview Support (Hosted S42 Submarine Preview)                   */
/* -------------------------------------------------------------------------- */
test("Flat mesh preview: normalizes manifest, populates tree & summary, hides explode toolbar, and renders inspector mesh counts", () => {
  const manifest = {
    schema: "catpart-viewer-flat-assembly-v1",
    title: "TR-1700 S42 — 756 unique mesh preview",
    coordinate_frame: "mesh-assembly-world",
    source_product: "Submarine-Tr-1700-S42.CATProduct",
    preview_note: "Showing 756 reachable unique S42 part meshes. This visual preview does not reconstruct repeated CATProduct occurrences or certify placement fidelity.",
    instances: [
      {
        instance_name: "BW-Sonar-Atlas",
        part_number: "BW-Sonar-Atlas",
        placement_status: "identity",
        transform: [0, 0, 0, 1, 0, 0, 0],
        vertex_count: 356,
        triangle_count: 588,
      },
      {
        instance_name: "BW-Hull-Bow-YL",
        part_number: "BW-Hull-Bow-YL",
        placement_status: "identity",
        transform: [0, 0, 0, 1, 0, 0, 0],
        vertex_count: 3877,
        triangle_count: 4981,
      },
    ],
  };

  assert.equal(isFlatPreviewDocument(manifest), true);
  assert.equal(isFlatPreviewDocument(twoPartProduct()), false);

  const normalized = normalizeFlatAssemblyDocument(manifest);
  assert.equal(normalized.product_name, manifest.title);
  assert.equal(normalized.flat_preview, true);
  assert.equal(normalized.instances.length, 2);
  assert.equal(normalized.instances[0].vertex_count, 356);
  assert.equal(normalized.instances[0].triangle_count, 588);

  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const summaryContainer = doc.createElement("div");
  const inspectorContainer = doc.createElement("div");
  const toolbarContainer = doc.createElement("div");
  const switcherContainer = doc.createElement("div");

  const scene = new AssemblyScene(null, { applyRootBasis: false });
  for (const rec of normalized.instances) scene.addInstance(rec);

  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
    summaryContainer,
    inspectorContainer,
    toolbarContainer,
    switcherContainer,
    scene,
  });

  const catalog = { resolvePart: (pn) => ({ name: pn }) };
  ui.setAssembly(normalized, catalog);
  ui.setProductList([]);

  // 1. Summary bar shows flat mesh preview summary instead of CATProduct placement chips
  const summaryHtml = summaryContainer.innerHTML;
  assert.ok(summaryHtml.includes("summary-flat-preview"), "Summary bar must render flat-preview chip");
  assert.ok(summaryHtml.includes("Flat mesh preview"), "Summary bar must label view as Flat mesh preview");
  assert.ok(summaryHtml.includes("2"), "Summary bar must include total part count");
  assert.equal(summaryHtml.includes("badge-undecodable"), false, "Flat preview summary must not show CATProduct undecodable chip");

  // 2. Root row shows manifest title and part count
  const rootRow = treeContainer.querySelector(".tree-root-row");
  assert.ok(rootRow, "Root row must be rendered");
  assert.equal(rootRow.getAttribute("data-root-name"), manifest.title);
  assert.ok(treeContainer.innerHTML.includes("2 parts · Flat mesh preview"));

  // 3. Tree renders all parts with Mesh badge and without duplicate part number
  const nodes = treeContainer.querySelectorAll(".tree-node");
  assert.equal(nodes.length, 2);
  const sonarNode = treeContainer.querySelector('[data-instance-id="BW-Sonar-Atlas"]');
  assert.ok(sonarNode, "BW-Sonar-Atlas row must exist");
  assert.ok(sonarNode.innerHTML.includes("badge-mesh"), "Flat preview node must render Mesh badge");
  assert.equal(sonarNode.innerHTML.includes("badge-identity"), false, "Flat preview node must not render CATProduct Identity badge");

  // 4. Explode toolbar is hidden and empty for flat world-space meshes
  assert.equal(toolbarContainer.hidden, true, "Explode toolbar must be hidden for flat mesh preview");
  assert.equal(toolbarContainer.innerHTML, "", "Explode toolbar must be cleared for flat mesh preview");

  // 5. Selecting a part populates Inspector with vertex/triangle counts and flat-preview note, without transform table
  const selected = ui.selectInstance("BW-Sonar-Atlas");
  assert.ok(selected, "selectInstance must return selected flat preview record");
  const inspectorHtml = inspectorContainer.innerHTML;
  assert.ok(inspectorHtml.includes("BW-Sonar-Atlas"), "Inspector must display part name");
  assert.ok(inspectorHtml.includes("356 vertices · 588 triangles"), "Inspector must display mesh geometry counts");
  assert.ok(inspectorHtml.includes("Flat mesh preview (world-space geometry)"), "Inspector must label mode as flat mesh preview");
  assert.ok(inspectorHtml.includes("does not reconstruct repeated CATProduct occurrences"), "Inspector must show flat-preview disclaimer");
  assert.equal(inspectorHtml.includes("Coordinate Transform"), false, "Inspector must not imply certified CATProduct spatial transforms");
  assert.equal(inspectorHtml.includes("Origin Identity Default"), false, "Inspector must not show CATProduct Origin Identity Default notice");

  // 6. Visibility toggle and isolate work on flat preview instances
  ui.toggleInstanceVisibility("BW-Sonar-Atlas");
  assert.equal(scene.getInstance("BW-Sonar-Atlas").visible, false);
  ui.toggleInstanceVisibility("BW-Sonar-Atlas");
  assert.equal(scene.getInstance("BW-Sonar-Atlas").visible, true);

  ui.isolateInstance("BW-Sonar-Atlas");
  assert.equal(scene.getInstance("BW-Sonar-Atlas").visible, true);
  assert.equal(scene.getInstance("BW-Hull-Bow-YL").visible, false);
  ui.isolateInstance("BW-Sonar-Atlas");
  assert.equal(scene.getInstance("BW-Hull-Bow-YL").visible, true);

  // 7. Switching back to a CATProduct assembly restores the Explode toolbar
  ui.setAssembly(twoPartProduct(), null);
  assert.equal(toolbarContainer.hidden, false, "Explode toolbar must be visible again for CATProduct assemblies");
  assert.ok(toolbarContainer.querySelector("#explode-slider"), "Explode slider must be recreated for CATProduct assemblies");
});

/* -------------------------------------------------------------------------- */
/* Performance & Single-Owner Scene Wiring Regression Tests                   */
/* -------------------------------------------------------------------------- */
test("isolateInstance calls scene.isolateInstance once and scene.setInstanceVisibility zero times", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const isolateCalls = [];
  const visCalls = [];
  const spyScene = {
    isolateInstance(id) {
      isolateCalls.push(id);
      return id;
    },
    setInstanceVisibility(id, vis) {
      visCalls.push({ id, vis });
      return true;
    },
  };

  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
    scene: spyScene,
  });

  const instances = [];
  for (let i = 0; i < 20; i++) {
    instances.push({
      instance_name: `Part_${i}.1`,
      part_number: `PN_${i}`,
      placement_status: i === 19 ? STATUS_UNRESOLVED : STATUS_PLACED,
      transform: i === 19 ? null : [i * 10, 0, 0, 1, 0, 0, 0],
    });
  }
  ui.setAssembly({ product_name: "Spy.CATProduct", instances }, null);

  // Isolate Part_5.1
  ui.isolateInstance("Part_5.1");
  assert.deepEqual(isolateCalls, ["Part_5.1"], "isolate must call scene.isolateInstance once with target id");
  assert.equal(visCalls.length, 0, "isolate must not call scene.setInstanceVisibility per part");
  assert.equal(ui.getInstanceVisibility("Part_5.1"), true);
  assert.equal(ui.getInstanceVisibility("Part_0.1"), false);
  assert.equal(ui.getInstanceVisibility("Part_19.1"), false);

  // Restore all
  ui.isolateInstance("Part_5.1");
  assert.deepEqual(isolateCalls, ["Part_5.1", null], "restore must call scene.isolateInstance once with null");
  assert.equal(visCalls.length, 0, "restore must not call scene.setInstanceVisibility per part");
  assert.equal(ui.getInstanceVisibility("Part_0.1"), true);
  assert.equal(ui.getInstanceVisibility("Part_19.1"), false);
});

test("setInstanceVisibility, selectInstance, and isolateInstance do zero querySelector scans and zero innerHTML writes after renderTree", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
  });

  ui.setAssembly({
    product_name: "NoScan.CATProduct",
    instances: [
      { instance_name: "A.1", part_number: "A", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
      { instance_name: "B.1", part_number: "B", placement_status: STATUS_PLACED, transform: [10, 0, 0, 1, 0, 0, 0] },
      { instance_name: "C.1", part_number: "C", placement_status: STATUS_UNRESOLVED, transform: null },
    ],
  }, null);

  let qsCalls = 0;
  let qsaCalls = 0;
  let innerHtmlWrites = 0;

  const origQS = ui.treeListEl.querySelector.bind(ui.treeListEl);
  const origQSA = ui.treeListEl.querySelectorAll.bind(ui.treeListEl);
  ui.treeListEl.querySelector = (...args) => {
    qsCalls++;
    return origQS(...args);
  };
  ui.treeListEl.querySelectorAll = (...args) => {
    qsaCalls++;
    return origQSA(...args);
  };

  for (const entry of ui.rowCache.values()) {
    for (const el of [entry.row, entry.visBtn, entry.isoBtn]) {
      const desc = Object.getOwnPropertyDescriptor(el, "innerHTML");
      Object.defineProperty(el, "innerHTML", {
        configurable: true,
        get: desc.get,
        set(val) {
          innerHtmlWrites++;
          return desc.set.call(this, val);
        },
      });
    }
  }

  ui.setInstanceVisibility("A.1", false);
  ui.setInstanceVisibility("A.1", true);
  ui.selectInstance("A.1");
  ui.selectInstance("B.1");
  assert.equal(ui.getSelectedNodeElement(), ui.rowCache.get("B.1").row);
  ui.isolateInstance("A.1");
  ui.isolateInstance("B.1");
  ui.isolateInstance("B.1");

  assert.equal(qsCalls, 0, "must perform zero treeListEl.querySelector calls after renderTree");
  assert.equal(qsaCalls, 0, "must perform zero treeListEl.querySelectorAll calls after renderTree");
  assert.equal(innerHtmlWrites, 0, "must perform zero innerHTML writes on cached row elements");

  // Verify aria-pressed and is-hidden updated properly
  const visBtnA = ui.rowCache.get("A.1").visBtn;
  assert.equal(visBtnA.getAttribute("aria-pressed"), "true");
  assert.equal(visBtnA.classList.contains("is-hidden"), false);
  ui.setInstanceVisibility("A.1", false);
  assert.equal(visBtnA.getAttribute("aria-pressed"), "false");
  assert.equal(visBtnA.classList.contains("is-hidden"), true);
});

test("setExplodedScale calls scene.setExplodedScale once per slider input when wired like viewer.js", () => {
  const doc = createMinimalDocument();
  const toolbarContainer = doc.createElement("div");
  const explodeCalls = [];
  const spyScene = {
    setExplodedScale(scale) {
      explodeCalls.push(scale);
      return scale;
    },
  };

  // Single-owner wiring matching site/viewer/viewer.js
  const ui = new AssemblyUI({
    document: doc,
    toolbarContainer,
    scene: spyScene,
  });

  ui.setAssembly(twoPartProduct(), null);

  const slider = ui.sliderInputEl;
  assert.ok(slider, "explode slider must be created");
  slider.value = "1.25";
  slider.dispatchEvent({ type: "input", target: slider });

  assert.deepEqual(explodeCalls, [1.25], "slider input must invoke scene.setExplodedScale exactly once");
  assert.equal(ui.sliderValEl.textContent, "1.25");
});

test("switching isolation between two parts updates only the two affected rows and skips unchanged visibility writes", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
  });

  const instances = [];
  for (let i = 0; i < 10; i++) {
    instances.push({
      instance_name: `Part_${i}.1`,
      part_number: `PN_${i}`,
      placement_status: i === 9 ? STATUS_UNRESOLVED : STATUS_PLACED,
      transform: i === 9 ? null : [i * 10, 0, 0, 1, 0, 0, 0],
    });
  }
  ui.setAssembly({ product_name: "SwitchIso.CATProduct", instances }, null);

  // Isolate Part_0.1 first
  ui.isolateInstance("Part_0.1");

  // Instrument visBtn.setAttribute on every cached row to count DOM mutations
  const mutatedRows = [];
  for (const [id, entry] of ui.rowCache) {
    const origSetAttr = entry.visBtn.setAttribute.bind(entry.visBtn);
    entry.visBtn.setAttribute = (name, val) => {
      if (name === "aria-pressed") mutatedRows.push({ id, val });
      return origSetAttr(name, val);
    };
  }

  // Switch isolation directly from Part_0.1 to Part_1.1: only those 2 rows should mutate
  ui.isolateInstance("Part_1.1");
  assert.deepEqual(mutatedRows, [
    { id: "Part_0.1", val: "false" },
    { id: "Part_1.1", val: "true" },
  ], "switching isolation must update only the previous and next isolated visibility buttons");

  // Repeated setInstanceVisibility with unchanged state must skip DOM writes
  mutatedRows.length = 0;
  ui.setInstanceVisibility("Part_1.1", true);
  assert.equal(mutatedRows.length, 0, "setInstanceVisibility with unchanged boolean must skip DOM writes");
});

test("isolateInstance falls back to scene.setInstanceVisibility when custom scene omits isolateInstance", () => {
  const doc = createMinimalDocument();
  const visCalls = [];
  const customScene = {
    setInstanceVisibility(id, vis) {
      visCalls.push({ id, vis });
    },
  };

  // Also verifies null treeContainer safety
  const ui = new AssemblyUI({
    document: doc,
    treeContainer: null,
    scene: customScene,
  });

  ui.setAssembly({
    product_name: "CustomScene.CATProduct",
    instances: [
      { instance_name: "A.1", part_number: "A", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
      { instance_name: "B.1", part_number: "B", placement_status: STATUS_PLACED, transform: [10, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Missing.1", part_number: "Missing", placement_status: STATUS_UNRESOLVED, transform: null },
    ],
  }, null);

  ui.isolateInstance("A.1");
  assert.deepEqual(visCalls, [
    { id: "A.1", vis: true },
    { id: "B.1", vis: false },
  ], "fallback must update non-unresolved instances via scene.setInstanceVisibility");
  assert.equal(ui.getInstanceVisibility("Missing.1"), false);

  visCalls.length = 0;
  ui.isolateInstance("A.1");
  assert.deepEqual(visCalls, [
    { id: "A.1", vis: true },
    { id: "B.1", vis: true },
  ], "restore fallback must re-show non-unresolved instances via scene.setInstanceVisibility");
  assert.equal(ui.getInstanceVisibility("Missing.1"), false);
});

/* -------------------------------------------------------------------------- */
/* Accessibility: Semantic List, ARIA States, Descriptions, Keyboard Nav      */
/* -------------------------------------------------------------------------- */
const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const REPO_ROOT = path.resolve(__dirname, "..");

test("A11y: Assembly grid uses <div> elements with role=grid/row and labels via aria-labelledby", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const ui = new AssemblyUI({ document: doc, treeContainer });
  ui.setAssembly(twoPartProduct(), null);

  const grid = treeContainer.querySelector(".assembly-tree");
  assert.ok(grid, "Assembly <div> grid must exist");
  assert.equal(grid.tagName, "DIV", "#assembly-tree must be a <div> element");
  assert.equal(grid.getAttribute("role"), "grid", "<div> must declare role='grid' rather than role='tree'");
  assert.equal(grid.getAttribute("aria-labelledby"), "assembly-panel-heading");

  const items = grid.querySelectorAll(".tree-node");
  assert.equal(items.length, 2);
  for (const row of items) {
    assert.equal(row.tagName, "DIV", ".tree-node row must be a <div> element");
    assert.equal(row.getAttribute("role"), "row", "<div> must declare role='row' rather than role='treeitem'");
  }

  // Static English & Spanish viewer HTML pages must also use ARIA <div> grid markup without role="tree"
  for (const rel of ["site/viewer/viewer.html", "site/es/viewer.html"]) {
    const html = fs.readFileSync(path.join(REPO_ROOT, rel), "utf-8");
    assert.equal(html.includes('role="tree"'), false, `${rel} must not contain role="tree"`);
    assert.equal(html.includes('<ul id="assembly-tree"'), false, `${rel} must not use <ul> for #assembly-tree`);
    assert.ok(html.includes('id="assembly-panel-heading"'), `${rel} must define #assembly-panel-heading`);
    assert.ok(
      html.includes('<div id="assembly-tree" class="assembly-tree" role="grid" aria-labelledby="assembly-panel-heading"></div>'),
      `${rel} must label <div id="assembly-tree"> as role="grid" via aria-labelledby`
    );
  }
});

test("A11y: aria-pressed stays synchronized on visibility and isolate buttons (DOM and HTML)", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const ui = new AssemblyUI({ document: doc, treeContainer });

  ui.setAssembly({
    product_name: "AriaPressed.CATProduct",
    instances: [
      { instance_name: "A.1", part_number: "A", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
      { instance_name: "B.1", part_number: "B", placement_status: STATUS_IDENTITY, transform: null },
      { instance_name: "C.1", part_number: "C", placement_status: STATUS_UNRESOLVED, transform: null },
    ],
  }, null);

  const visA = ui.rowCache.get("A.1").visBtn;
  const isoA = ui.rowCache.get("A.1").isoBtn;
  const visB = ui.rowCache.get("B.1").visBtn;
  const isoB = ui.rowCache.get("B.1").isoBtn;
  const visC = ui.rowCache.get("C.1").visBtn;
  const isoC = ui.rowCache.get("C.1").isoBtn;

  // Initial states
  assert.equal(visA.getAttribute("aria-pressed"), "true");
  assert.equal(isoA.getAttribute("aria-pressed"), "false");
  assert.equal(visB.getAttribute("aria-pressed"), "true");
  assert.equal(isoB.getAttribute("aria-pressed"), "false");
  assert.equal(visC.getAttribute("aria-pressed"), "false");
  assert.equal(isoC.getAttribute("aria-pressed"), "false");

  // Toggle visibility on A.1
  ui.setInstanceVisibility("A.1", false);
  assert.equal(visA.getAttribute("aria-pressed"), "false");
  ui.setInstanceVisibility("A.1", true);
  assert.equal(visA.getAttribute("aria-pressed"), "true");

  // Isolate A.1 -> A isolated & visible, B not isolated & hidden
  ui.isolateInstance("A.1");
  assert.equal(isoA.getAttribute("aria-pressed"), "true");
  assert.equal(isoB.getAttribute("aria-pressed"), "false");
  assert.equal(visA.getAttribute("aria-pressed"), "true");
  assert.equal(visB.getAttribute("aria-pressed"), "false");

  // Switch isolation to B.1 -> A loses aria-pressed, B gains aria-pressed
  ui.isolateInstance("B.1");
  assert.equal(isoA.getAttribute("aria-pressed"), "false");
  assert.equal(isoB.getAttribute("aria-pressed"), "true");
  assert.equal(visA.getAttribute("aria-pressed"), "false");
  assert.equal(visB.getAttribute("aria-pressed"), "true");

  // Restore all -> both isolate buttons false, both vis buttons true
  ui.isolateInstance("B.1");
  assert.equal(isoA.getAttribute("aria-pressed"), "false");
  assert.equal(isoB.getAttribute("aria-pressed"), "false");
  assert.equal(visA.getAttribute("aria-pressed"), "true");
  assert.equal(visB.getAttribute("aria-pressed"), "true");
});

test("ARIA grid exposes role=grid, aria-labelledby, role=row/gridcell, aria-selected, and aria-pressed", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const ui = new AssemblyUI({ document: doc, treeContainer });

  ui.setAssembly({
    product_name: "GridProd.CATProduct",
    instances: [
      { instance_name: "Part_A.1", part_number: "Part_A", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Part_B.1", part_number: "Part_B", placement_status: STATUS_PLACED, transform: [10, 0, 0, 1, 0, 0, 0] },
    ],
  }, null);

  const grid = treeContainer.querySelector("#assembly-tree");
  assert.ok(grid, "Rendered list must preserve id='assembly-tree'");
  assert.equal(grid.tagName, "DIV", "Rendered grid must be a <div>");
  assert.equal(grid.getAttribute("role"), "grid");
  assert.equal(grid.getAttribute("aria-labelledby"), "assembly-panel-heading");

  const rows = grid.querySelectorAll(".tree-node");
  assert.equal(rows.length, 2);
  for (const row of rows) {
    assert.equal(row.tagName, "DIV", "Each grid row must be a <div>");
    assert.equal(row.getAttribute("role"), "row");
    assert.equal(row.getAttribute("aria-selected"), "false");
    const cells = row.querySelectorAll('[role="gridcell"]');
    assert.equal(cells.length, 4, "Each row must wrap vis, isolate, select, and badge in gridcells");
    assert.equal(cells[3].getAttribute("tabindex"), "-1", "Resolved status gridcell must be focusable with tabindex='-1'");
    assert.equal(row.querySelector(".inst-vis-toggle").getAttribute("aria-pressed"), "true");
    assert.equal(row.querySelector(".inst-isolate-btn").getAttribute("aria-pressed"), "false");
  }

  // Flat preview mesh badge includes visually hidden description text on focusable status cell
  const flatRow = createTreeNodeElement(
    { instance_name: "Hull.1", part_number: "Hull", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
    { flatPreview: true },
    doc
  );
  const flatStatusCell = flatRow.querySelector(".node-cell-status");
  assert.equal(flatStatusCell.getAttribute("tabindex"), "-1");
  const flatMeshDesc = flatStatusCell.querySelector(".badge-desc.sr-only");
  assert.ok(flatMeshDesc, "Flat preview mesh badge must include visually hidden description");
  assert.equal(flatMeshDesc.textContent, "Flat world-space mesh preview");

  // Selection updates aria-selected
  ui.selectInstance("Part_B.1");
  assert.equal(rows[0].getAttribute("aria-selected"), "false");
  assert.equal(rows[1].getAttribute("aria-selected"), "true");

  // Visibility toggle updates aria-pressed
  const visA = rows[0].querySelector(".inst-vis-toggle");
  visA.click();
  assert.equal(visA.getAttribute("aria-pressed"), "false");
  visA.click();
  assert.equal(visA.getAttribute("aria-pressed"), "true");

  // Isolate updates aria-pressed on isolate buttons and visibility buttons
  const isoA = rows[0].querySelector(".inst-isolate-btn");
  const isoB = rows[1].querySelector(".inst-isolate-btn");
  const visB = rows[1].querySelector(".inst-vis-toggle");
  isoA.click();
  assert.equal(isoA.getAttribute("aria-pressed"), "true");
  assert.equal(isoB.getAttribute("aria-pressed"), "false");
  assert.equal(visA.getAttribute("aria-pressed"), "true");
  assert.equal(visB.getAttribute("aria-pressed"), "false");

  // Restore all
  isoA.click();
  assert.equal(isoA.getAttribute("aria-pressed"), "false");
  assert.equal(visB.getAttribute("aria-pressed"), "true");
});

test("A11y: aria-current='true' marks only the active .node-select-btn (DOM and HTML)", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const ui = new AssemblyUI({ document: doc, treeContainer });
  ui.setAssembly(twoPartProduct(), null);

  const selA = ui.rowCache.get("A.1").selBtn;
  const selB = ui.rowCache.get("B.1").selBtn;

  // Initially neither selected
  assert.equal(selA.hasAttribute("aria-current"), false);
  assert.equal(selB.hasAttribute("aria-current"), false);

  // Select A.1
  ui.selectInstance("A.1");
  assert.equal(selA.getAttribute("aria-current"), "true");
  assert.equal(selB.hasAttribute("aria-current"), false);

  // Select B.1 -> removes aria-current from A.1
  ui.selectInstance("B.1");
  assert.equal(selA.hasAttribute("aria-current"), false);
  assert.equal(selB.getAttribute("aria-current"), "true");

  // Initial selected and unselected states in createTreeNodeElement
  const selectedLi = createTreeNodeElement(
    { instance_name: "Init.1", part_number: "Init", placement_status: STATUS_PLACED },
    { selected: true },
    doc
  );
  assert.equal(selectedLi.querySelector(".node-select-btn").getAttribute("aria-current"), "true");

  const unselectedLi = createTreeNodeElement(
    { instance_name: "Init.1", part_number: "Init", placement_status: STATUS_PLACED },
    { selected: false },
    doc
  );
  assert.equal(unselectedLi.querySelector(".node-select-btn").hasAttribute("aria-current"), false);
});

test("A11y: Status badges, summary chips, aria-describedby descriptions, and status legend expose full text", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const summaryContainer = doc.createElement("div");
  const inspectorContainer = doc.createElement("div");
  doc.body.appendChild(treeContainer);
  doc.body.appendChild(summaryContainer);
  doc.body.appendChild(inspectorContainer);

  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
    summaryContainer,
    inspectorContainer,
  });

  ui.setAssembly({
    product_name: "Descriptions.CATProduct",
    instances: [
      { instance_name: "P.1", part_number: "P", placement_status: STATUS_PLACED, transform: [1, 2, 3, 1, 0, 0, 0] },
      { instance_name: "I.1", part_number: "I", placement_status: STATUS_IDENTITY, transform: null },
      { instance_name: "U.1", part_number: "U", placement_status: STATUS_UNRESOLVED, transform: null },
      { instance_name: "D.1", part_number: "D", placement_status: STATUS_UNDECODABLE, transform: null },
    ],
  }, null);

  // 1. Shared accessible description nodes linked via aria-describedby on .node-select-btn
  for (const [id, status] of [
    ["P.1", STATUS_PLACED],
    ["I.1", STATUS_IDENTITY],
    ["U.1", STATUS_UNRESOLVED],
    ["D.1", STATUS_UNDECODABLE],
  ]) {
    const selBtn = ui.rowCache.get(id).selBtn;
    const descId = selBtn.getAttribute("aria-describedby");
    assert.equal(descId, getStatusDescriptionId(status));
    const descEl = doc.getElementById(descId);
    assert.ok(descEl, `Shared description node #${descId} must exist`);
    assert.equal(descEl.textContent, BADGE_CONFIG[status].tooltip);

    // Badge inside row also exposes visually hidden description text
    const badgeDesc = ui.rowCache.get(id).row.querySelector(".status-badge .badge-desc.sr-only");
    assert.ok(badgeDesc, `Badge in row ${id} must contain .badge-desc.sr-only`);
    assert.equal(badgeDesc.textContent, BADGE_CONFIG[status].tooltip);
  }

  // 2. Summary chips expose visually hidden explanations
  const chipDescs = summaryContainer.querySelectorAll(".summary-chip .chip-desc.sr-only");
  assert.equal(chipDescs.length, 5, "All 5 summary chips must include .chip-desc.sr-only");
  assert.equal(chipDescs[0].textContent, "Total declared instances");
  assert.equal(chipDescs[1].textContent, "Parts placed with a 3D position");
  assert.equal(chipDescs[2].textContent, "Parts placed at the assembly origin");
  assert.equal(chipDescs[3].textContent, "Part files missing from the loaded files");
  assert.equal(chipDescs[4].textContent, "Parts whose position could not be read (hidden instead of placed at origin)");

  // 3. Expandable status legend lists all 4 statuses
  const legend = treeContainer.querySelector("details.status-legend");
  assert.ok(legend, "Expandable status legend must be rendered");
  const legendItems = legend.querySelectorAll(".status-legend-item dd");
  assert.equal(legendItems.length, 4);
  assert.equal(legendItems[2].textContent, BADGE_CONFIG[STATUS_UNRESOLVED].tooltip);
  assert.equal(legendItems[3].textContent, BADGE_CONFIG[STATUS_UNDECODABLE].tooltip);

  // 5. Spanish i18n rules cover every status tooltip, summary description, and legend heading
  const i18nSrc = fs.readFileSync(path.join(REPO_ROOT, "site/viewer/i18n.js"), "utf-8");
  for (const phrase of [
    "Placed at its 3D position in the assembly",
    "Placed at the assembly origin \\(0, 0, 0\\)",
    "Part file not found — listed in the tree but not shown in 3D",
    "Position could not be read — hidden instead of placed at the origin",
    "Part files missing from the loaded files",
    "Status legend",
    "Placement unavailable",
  ]) {
    assert.ok(i18nSrc.includes(phrase), `site/viewer/i18n.js must translate: ${phrase}`);
  }
});

test("A11y: ArrowUp, ArrowDown, Home, and End navigate visible .node-select-btn rows and skip hidden rows", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const ui = new AssemblyUI({ document: doc, treeContainer });

  ui.setAssembly({
    product_name: "KeyboardNav.CATProduct",
    instances: ["R0.1", "R1.1", "R2.1", "R3.1", "R4.1"].map((name) => ({
      instance_name: name,
      part_number: name,
      placement_status: STATUS_PLACED,
      transform: [0, 0, 0, 1, 0, 0, 0],
    })),
  }, null);

  const btn = (id) => ui.rowCache.get(id).selBtn;
  const row = (id) => ui.rowCache.get(id).row;

  const pressKey = (target, key, opts = {}) => {
    let prevented = false;
    target.dispatchEvent({
      type: "keydown",
      key,
      ctrlKey: !!opts.ctrlKey,
      target,
      bubbles: true,
      preventDefault() {
        prevented = true;
      },
      stopPropagation() {},
    });
    return prevented;
  };

  // Unfiltered movement
  btn("R0.1").focus();
  assert.equal(doc.activeElement, btn("R0.1"));

  assert.equal(pressKey(btn("R0.1"), "ArrowDown"), true);
  assert.equal(doc.activeElement, btn("R1.1"), "ArrowDown moves to next row");

  assert.equal(pressKey(btn("R1.1"), "End", { ctrlKey: true }), true);
  assert.equal(doc.activeElement, ui.rowCache.get("R4.1").statusCell, "Ctrl+End moves to last row's status cell");

  assert.equal(pressKey(ui.rowCache.get("R4.1").statusCell, "ArrowDown"), true);
  assert.equal(doc.activeElement, ui.rowCache.get("R4.1").statusCell, "ArrowDown clamps at last row");

  assert.equal(pressKey(btn("R4.1"), "ArrowUp"), true);
  assert.equal(doc.activeElement, btn("R3.1"), "ArrowUp moves to previous row");

  assert.equal(pressKey(btn("R3.1"), "Home", { ctrlKey: true }), true);
  assert.equal(doc.activeElement, ui.rowCache.get("R0.1").visBtn, "Ctrl+Home moves to first row's first enabled button");

  // Simulate filterTree hiding R0.1, R2.1, and R4.1 (only R1.1 and R3.1 remain visible)
  row("R0.1").hidden = true;
  row("R2.1").hidden = true;
  row("R4.1").hidden = true;

  btn("R1.1").focus();
  assert.equal(pressKey(btn("R1.1"), "ArrowDown"), true);
  assert.equal(doc.activeElement, btn("R3.1"), "ArrowDown skips hidden R2.1 and lands on R3.1");

  assert.equal(pressKey(btn("R3.1"), "ArrowDown"), true);
  assert.equal(doc.activeElement, btn("R3.1"), "ArrowDown does not land on hidden R4.1");

  assert.equal(pressKey(btn("R3.1"), "Home", { ctrlKey: true }), true);
  assert.equal(doc.activeElement, ui.rowCache.get("R1.1").visBtn, "Ctrl+Home lands on first visible row R1.1, skipping hidden R0.1");

  assert.equal(pressKey(ui.rowCache.get("R1.1").visBtn, "End", { ctrlKey: true }), true);
  assert.equal(doc.activeElement, ui.rowCache.get("R3.1").statusCell, "Ctrl+End lands on last visible row R3.1's status cell, skipping hidden R4.1");

  assert.equal(pressKey(btn("R3.1"), "ArrowUp"), true);
  assert.equal(doc.activeElement, btn("R1.1"), "ArrowUp skips hidden R2.1 and lands on R1.1");

  // ArrowDown on visibility button navigates down the visibility column
  const visBtn1 = ui.rowCache.get("R1.1").visBtn;
  const visBtn3 = ui.rowCache.get("R3.1").visBtn;
  visBtn1.focus();
  assert.equal(pressKey(visBtn1, "ArrowDown"), true, "keydown on .inst-vis-toggle navigates grid column");
  assert.equal(doc.activeElement, visBtn3);
});

test("Roving tabindex maintains one tab stop, navigates with Arrow/Home/End, skips disabled and hidden rows", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const ui = new AssemblyUI({ document: doc, treeContainer });

  ui.setAssembly({
    product_name: "NavProd.CATProduct",
    instances: [
      { instance_name: "Row0.1", part_number: "P0", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Row1_Unresolved.1", part_number: "P1", placement_status: STATUS_UNRESOLVED, transform: null },
      { instance_name: "Row2.1", part_number: "P2", placement_status: STATUS_PLACED, transform: [20, 0, 0, 1, 0, 0, 0] },
    ],
  }, null);

  const grid = treeContainer.querySelector("#assembly-tree");
  const rows = grid.querySelectorAll(".tree-node");
  const allTargets = () => [
    ...grid.querySelectorAll("button"),
    ...grid.querySelectorAll(".node-cell-status[tabindex]"),
  ];
  const tabbableButtons = () => allTargets().filter((b) => b.getAttribute("tabindex") === "0");

  // Exactly one grid target has tabindex="0" initially
  assert.equal(tabbableButtons().length, 1);
  const row0Vis = rows[0].querySelector(".inst-vis-toggle");
  const row0Iso = rows[0].querySelector(".inst-isolate-btn");
  const row0Sel = rows[0].querySelector(".node-select-btn");
  const row0Status = rows[0].querySelector(".node-cell-status");
  const row1Sel = rows[1].querySelector(".node-select-btn");
  const row1Status = rows[1].querySelector(".node-cell-status");
  const row2Vis = rows[2].querySelector(".inst-vis-toggle");
  const row2Sel = rows[2].querySelector(".node-select-btn");
  const row2Status = rows[2].querySelector(".node-cell-status");

  assert.equal(row0Status.getAttribute("tabindex"), "-1", "Resolved row 0 status cell must be focusable");
  assert.equal(row1Status.hasAttribute("tabindex"), false, "Unresolved row 1 status cell must not be focusable (Browse button is the stop)");
  assert.equal(row2Status.getAttribute("tabindex"), "-1", "Resolved row 2 status cell must be focusable");
  assert.equal(tabbableButtons()[0], row0Vis);

  const pressKey = (target, key, opts = {}) => {
    let prevented = false;
    target.focus();
    grid.dispatchEvent({
      type: "keydown",
      key,
      ctrlKey: !!opts.ctrlKey,
      target,
      currentTarget: grid,
      bubbles: true,
      preventDefault() { prevented = true; },
      stopPropagation() {},
    });
    return prevented;
  };

  // ArrowRight moves horizontally within row 0: vis -> iso -> select -> status
  assert.equal(pressKey(row0Vis, "ArrowRight"), true);
  assert.equal(doc.activeElement, row0Iso);
  assert.deepEqual(tabbableButtons(), [row0Iso]);

  assert.equal(pressKey(row0Iso, "ArrowRight"), true);
  assert.equal(doc.activeElement, row0Sel);
  assert.deepEqual(tabbableButtons(), [row0Sel]);

  assert.equal(pressKey(row0Sel, "ArrowRight"), true);
  assert.equal(doc.activeElement, row0Status);
  assert.deepEqual(tabbableButtons(), [row0Status]);

  // Home moves to first enabled target in current row; End moves to fourth status cell
  pressKey(row0Status, "Home");
  assert.equal(doc.activeElement, row0Vis);
  pressKey(row0Vis, "End");
  assert.equal(doc.activeElement, row0Status);
  assert.deepEqual(tabbableButtons(), [row0Status]);

  // ArrowLeft moves back: status -> select -> iso -> vis
  pressKey(row0Status, "ArrowLeft");
  assert.equal(doc.activeElement, row0Sel);
  pressKey(row0Sel, "ArrowLeft");
  assert.equal(doc.activeElement, row0Iso);
  pressKey(row0Iso, "ArrowLeft");
  assert.equal(doc.activeElement, row0Vis);

  // ArrowDown from row 0 col 0 onto unresolved row 1 falls back to enabled select button
  pressKey(row0Vis, "ArrowDown");
  assert.equal(doc.activeElement, row1Sel);
  assert.deepEqual(tabbableButtons(), [row1Sel]);

  // ArrowRight from unresolved row 1 select button moves to inline Browse button inside status gridcell
  const row1Browse = rows[1].querySelector(".inst-browse-btn");
  assert.ok(row1Browse, "unresolved row must have .inst-browse-btn");
  assert.equal(row1Browse.getAttribute("tabindex"), "-1", "Browse button must participate in roving tabindex");
  pressKey(row1Sel, "ArrowRight");
  assert.equal(doc.activeElement, row1Browse);
  assert.deepEqual(tabbableButtons(), [row1Browse]);

  // Vertical navigation in column 4 aligns resolved status cells with unresolved Browse button
  pressKey(row1Browse, "ArrowUp");
  assert.equal(doc.activeElement, row0Status);
  assert.deepEqual(tabbableButtons(), [row0Status]);
  pressKey(row0Status, "ArrowDown");
  assert.equal(doc.activeElement, row1Browse);
  assert.deepEqual(tabbableButtons(), [row1Browse]);
  pressKey(row1Browse, "ArrowDown");
  assert.equal(doc.activeElement, row2Status);
  assert.deepEqual(tabbableButtons(), [row2Status]);
  pressKey(row2Status, "ArrowUp");
  assert.equal(doc.activeElement, row1Browse);
  assert.deepEqual(tabbableButtons(), [row1Browse]);

  pressKey(row1Browse, "ArrowLeft");
  assert.equal(doc.activeElement, row1Sel);
  assert.deepEqual(tabbableButtons(), [row1Sel]);

  // ArrowDown from row 1 col 2 (select) to row 2 lands on row 2 col 2 (select)
  pressKey(row1Sel, "ArrowDown");
  assert.equal(doc.activeElement, row2Sel);
  assert.deepEqual(tabbableButtons(), [row2Sel]);

  // Ctrl+Home jumps to first visible row's first enabled button; Ctrl+End jumps to last row's status cell
  pressKey(row2Sel, "Home", { ctrlKey: true });
  assert.equal(doc.activeElement, row0Vis);
  pressKey(row0Vis, "End", { ctrlKey: true });
  assert.equal(doc.activeElement, row2Status);
  assert.deepEqual(tabbableButtons(), [row2Status]);

  // Hide row 1 (unresolved) and verify ArrowUp from row 2 skips hidden row 1
  rows[1].hidden = true;
  ui.syncRovingTabindex();
  pressKey(row2Sel, "ArrowUp");
  assert.equal(doc.activeElement, row0Sel);

  // Hide active row 0 and call syncRovingTabindex() -> tabindex="0" moves to first visible row (row 2)
  rows[0].hidden = true;
  ui.syncRovingTabindex();
  assert.deepEqual(tabbableButtons(), [row2Vis]);
});

test("Missing parts banner shows deduplicated listUnresolved count, fires callbacks, and hides when resolved", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const summaryContainer = doc.createElement("div");
  const missingBannerContainer = doc.createElement("div");
  missingBannerContainer.hidden = true;

  const catalog = new VirtualFileCatalog();
  catalog.register({ name: "Housing.CATPart", bytes: new Uint8Array([1, 2, 3]) });

  const addCalls = [];
  const folderCalls = [];
  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
    summaryContainer,
    missingBannerContainer,
    onAddMissingFiles: (ctx) => addCalls.push(ctx),
    onSelectMissingFolder: (ctx) => folderCalls.push(ctx),
  });

  // 3 unresolved instances sharing 2 unique missing part names (Seal_Ring x2, Bracket x1)
  const partialDoc = {
    schema_version: 1,
    product_name: "Valve_Assembly.CATProduct",
    instances: [
      { instance_name: "Housing.1", part_number: "Housing", placement_status: STATUS_PLACED, transform: [0, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Seal_Ring.1", part_number: "Seal_Ring", placement_status: STATUS_PLACED, transform: [1, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Seal_Ring.2", part_number: "Seal_Ring", placement_status: STATUS_PLACED, transform: [2, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Bracket.1", part_number: "Bracket", placement_status: STATUS_PLACED, transform: [3, 0, 0, 1, 0, 0, 0] },
    ],
  };

  ui.setAssembly(partialDoc, catalog);

  assert.equal(missingBannerContainer.hidden, false, "Missing parts banner must be visible when unresolved > 0");
  const msg = missingBannerContainer.querySelector(".missing-parts-msg");
  assert.ok(msg, "Banner must include message element");
  assert.equal(msg.textContent, "2 missing parts not in catalog", "Banner count must be deduplicated via catalog.listUnresolved");

  const addBtn = missingBannerContainer.querySelector(".missing-parts-add-btn");
  const folderBtn = missingBannerContainer.querySelector(".missing-parts-folder-btn");
  assert.ok(addBtn, "Banner must render Add missing files button");
  assert.ok(folderBtn, "Banner must render Select folder button");
  assert.equal(addBtn.textContent, "Add missing files");
  assert.equal(folderBtn.textContent, "Select folder");

  addBtn.click();
  folderBtn.click();
  assert.equal(addCalls.length, 1, "Add missing files click must invoke onAddMissingFiles");
  assert.equal(folderCalls.length, 1, "Select folder click must invoke onSelectMissingFolder");

  // Singular and empty banner DOM helper checks
  const singleBanner = createMissingPartsBannerElement(["Seal_Ring"], doc);
  assert.equal(singleBanner.count, 1);
  assert.equal(singleBanner.messageEl.textContent, "1 missing part not in catalog");
  assert.equal(singleBanner.addBtn.textContent, "Add missing files");
  assert.equal(singleBanner.folderBtn.textContent, "Select folder");
  assert.equal(createMissingPartsBannerElement([], doc).count, 0);

  // Now register the missing parts and reload — banner must hide
  catalog.register({ name: "Seal_Ring.CATPart", bytes: new Uint8Array([4, 5, 6]) });
  catalog.register({ name: "Bracket.CATPart", bytes: new Uint8Array([7, 8, 9]) });
  ui.setAssembly(partialDoc, catalog);
  assert.equal(missingBannerContainer.hidden, true, "Missing parts banner must hide when all parts resolve");
  assert.equal(missingBannerContainer.children.length, 0, "Missing parts banner must clear children when hidden");
});

test("Unresolved tree rows render inline Browse button in both HTML and DOM factories and trigger file picker", () => {
  const unresolvedInst = {
    instance_name: "Seal_Ring.1",
    part_number: "Seal_Ring",
    placement_status: STATUS_UNRESOLVED,
    transform: null,
  };
  const placedInst = {
    instance_name: "Housing.1",
    part_number: "Housing",
    placement_status: STATUS_PLACED,
    transform: [0, 0, 0, 1, 0, 0, 0],
  };

  // 1. createTreeNodeElement
  const doc = createMinimalDocument();
  const unresolvedEl = createTreeNodeElement(unresolvedInst, {}, doc);
  const browseEl = unresolvedEl.querySelector(".inst-browse-btn");
  assert.ok(browseEl, "createTreeNodeElement must render .inst-browse-btn on unresolved row");
  assert.equal(browseEl.textContent, "Browse");
  assert.equal(browseEl.getAttribute("aria-label"), "Browse for missing part Seal_Ring", "Browse button must have accessible aria-label");
  assert.equal(browseEl.getAttribute("data-instance-id"), "Seal_Ring.1");
  assert.equal(browseEl.getAttribute("data-part-number"), "Seal_Ring");

  const placedEl = createTreeNodeElement(placedInst, {}, doc);
  assert.equal(placedEl.querySelector(".inst-browse-btn"), null, "createTreeNodeElement must NOT render Browse button on placed row");

  // 3. Clicking Browse in AssemblyUI triggers onAddMissingFiles without selecting the row
  const treeContainer = doc.createElement("div");
  const browseCalls = [];
  const selectCalls = [];
  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
    onAddMissingFiles: (ctx) => browseCalls.push(ctx),
    onSelectInstance: (rec) => selectCalls.push(rec),
  });

  ui.setAssembly({
    product_name: "Valve_Assembly.CATProduct",
    instances: [placedInst, unresolvedInst],
  });

  const treeBrowseBtn = treeContainer.querySelector(".inst-browse-btn");
  assert.ok(treeBrowseBtn, "Rendered tree must contain inline Browse button for unresolved row");
  treeBrowseBtn.click();

  assert.equal(browseCalls.length, 1, "Clicking Browse must invoke onAddMissingFiles");
  assert.equal(browseCalls[0].instanceId, "Seal_Ring.1");
  assert.equal(browseCalls[0].partNumber, "Seal_Ring");
  assert.equal(selectCalls.length, 0, "Clicking Browse must not trigger row selection");
});

test("Flat preview manifest and all-origin-identity assemblies hide explode toolbar and render mesh counts", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const summaryContainer = doc.createElement("div");
  const inspectorContainer = doc.createElement("div");
  const toolbarContainer = doc.createElement("div");

  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
    summaryContainer,
    inspectorContainer,
    toolbarContainer,
  });

  const flatDoc = {
    schema: "catpart-viewer-flat-assembly-v1",
    product_name: "TR-1700 S42 — 756 unique mesh preview",
    is_flat_preview: true,
    instances: [
      {
        instance_name: "BW-Hull-Bow-YL",
        part_number: "BW-Hull-Bow-YL",
        placement_status: STATUS_IDENTITY,
        transform: [0, 0, 0, 1, 0, 0, 0],
        vertex_count: 3877,
        triangle_count: 4981,
      },
      {
        instance_name: "BW-Hull-Bow-YR",
        part_number: "BW-Hull-Bow-YR",
        placement_status: STATUS_IDENTITY,
        transform: [0, 0, 0, 1, 0, 0, 0],
        vertex_count: 3851,
        triangle_count: 5617,
      },
    ],
  };

  ui.setAssembly(flatDoc, null);

  // Exploded view toolbar is hidden for flat preview
  assert.equal(toolbarContainer.hidden, true, "Explode toolbar must be hidden for all-identity flat preview");

  // Summary bar shows flat mesh preview chip and total part count
  const summaryHtml = summaryContainer.innerHTML;
  assert.ok(summaryHtml.includes("summary-flat-preview"), "Summary must render flat-preview chip");
  assert.ok(summaryHtml.includes("2") && summaryHtml.includes("Flat mesh preview"), "Summary must show part count and Flat mesh preview label");

  // Tree renders all instances without duplicating identical part_number in parens
  const nodes = treeContainer.querySelectorAll(".tree-node");
  assert.equal(nodes.length, 2, "Tree must render all flat preview instances");
  assert.equal(nodes[0].querySelector(".part-number"), null, "Redundant part_number span omitted when identical in flat preview");

  // Selecting an instance shows formatted vertex/triangle counts and flat-preview disclaimer
  ui.selectInstance("BW-Hull-Bow-YL");
  const inspectorHtml = inspectorContainer.innerHTML;
  assert.ok(inspectorHtml.includes("BW-Hull-Bow-YL"), "Inspector must show instance name");
  assert.ok(inspectorHtml.includes("3,877 vertices · 4,981 triangles"), "Inspector must show formatted vertex and triangle counts");
  assert.ok(inspectorHtml.includes("Flat mesh preview (world-space geometry)"), "Inspector must label mode as flat mesh preview");
  assert.ok(inspectorHtml.includes("placement transforms are not reconstructed"), "Inspector must show flat preview callout");

  // Non-flat assembly where all instances share origin identity also hides the explode toolbar
  // and displays Mesh Vertices / Mesh Triangles rows when counts are present
  const originOnlyProduct = {
    product_name: "OriginOnly.CATProduct",
    instances: [
      {
        instance_name: "PartA.1",
        part_number: "PartA",
        placement_status: STATUS_IDENTITY,
        transform: [0, 0, 0, 1, 0, 0, 0],
        vertex_count: 3877,
        triangle_count: 4981,
      },
    ],
  };
  ui.setAssembly(originOnlyProduct, null);
  assert.equal(toolbarContainer.hidden, true, "Explode toolbar must be hidden when all instances share origin identity");
  ui.selectInstance("PartA.1");
  const originInspectorHtml = inspectorContainer.innerHTML;
  assert.ok(originInspectorHtml.includes("Mesh Vertices") && originInspectorHtml.includes("3,877"), "Non-flat inspector must show Mesh Vertices when present");
  assert.ok(originInspectorHtml.includes("Mesh Triangles") && originInspectorHtml.includes("4,981"), "Non-flat inspector must show Mesh Triangles when present");

  // Loading a normal placed assembly unhides the explode toolbar again
  ui.setAssembly(twoPartProduct(), null);
  assert.equal(toolbarContainer.hidden, false, "Explode toolbar must unhide for placed assemblies");
});

test("Roving tabindex uses cached row buttons for O(1) DOM ops on ArrowDown, click, filterTree, and uncached fallback", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const ui = new AssemblyUI({ document: doc, treeContainer });

  const instances = [];
  for (let i = 0; i < 24; i++) {
    const isUnresolved = i === 1 || i === 12;
    instances.push({
      instance_name: `Part_${String(i).padStart(2, "0")}.1`,
      part_number: `PN_${i}`,
      placement_status: isUnresolved ? STATUS_UNRESOLVED : STATUS_PLACED,
      transform: isUnresolved ? null : [i * 10, 0, 0, 1, 0, 0, 0],
    });
  }

  ui.setAssembly({ product_name: "PerfGrid.CATProduct", instances }, null);

  const grid = ui.treeListEl;
  assert.equal(ui._orderedRows.length, 24, "_orderedRows must track all rendered rows in DOM order");
  assert.equal(ui.rowCache.get("Part_00.1").browseBtn, null, "resolved row caches null browseBtn");
  assert.equal(ui.rowCache.get("Part_00.1").buttons.length, 4, "resolved row caches 4 ordered grid targets");
  assert.equal(ui.rowCache.get("Part_00.1").buttons[3], ui.rowCache.get("Part_00.1").statusCell, "resolved row 4th cached target is statusCell");
  assert.ok(ui.rowCache.get("Part_01.1").browseBtn, "unresolved row caches browseBtn");
  assert.equal(ui.rowCache.get("Part_01.1").buttons.length, 4, "unresolved row caches 4 ordered buttons");
  assert.equal(ui.rowCache.get("Part_05.1").index, 5, "rowCache stores DOM row index");

  // Instrument querySelectorAll, querySelector, setAttribute, and syncRovingTabindex
  const counts = { qsa: 0, qs: 0, setAttrTabindex: 0, syncCalls: 0 };
  const wrapSelectors = (el) => {
    const origQsa = el.querySelectorAll.bind(el);
    el.querySelectorAll = (...args) => {
      counts.qsa++;
      return origQsa(...args);
    };
    const origQs = el.querySelector.bind(el);
    el.querySelector = (...args) => {
      counts.qs++;
      return origQs(...args);
    };
  };
  const wrapTabindexAttr = (btn) => {
    const origSetAttr = btn.setAttribute.bind(btn);
    btn.setAttribute = (name, val) => {
      if (String(name).toLowerCase() === "tabindex") counts.setAttrTabindex++;
      return origSetAttr(name, val);
    };
  };

  wrapSelectors(grid);
  for (const entry of ui._orderedRows) {
    wrapSelectors(entry.row);
    for (const btn of entry.buttons) {
      wrapTabindexAttr(btn);
    }
  }

  const origSync = ui.syncRovingTabindex.bind(ui);
  ui.syncRovingTabindex = (...args) => {
    counts.syncCalls++;
    return origSync(...args);
  };

  const resetCounts = () => {
    counts.qsa = 0;
    counts.qs = 0;
    counts.setAttrTabindex = 0;
    counts.syncCalls = 0;
  };

  const tabbableButtons = () => {
    const out = [];
    for (const entry of ui._orderedRows) {
      for (const btn of entry.buttons) {
        if (btn.getAttribute("tabindex") === "0") out.push(btn);
      }
    }
    return out;
  };

  const pressKey = (target, key, opts = {}) => {
    target.focus();
    resetCounts();
    grid.dispatchEvent({
      type: "keydown",
      key,
      ctrlKey: !!opts.ctrlKey,
      target,
      currentTarget: grid,
      bubbles: true,
      preventDefault() {},
      stopPropagation() {},
    });
  };

  // 1. ArrowDown from row 0 (vis) to unresolved row 1 (falls back to selBtn): O(1) DOM ops, no focusin double-fire
  const row0Vis = ui.rowCache.get("Part_00.1").visBtn;
  const row1Sel = ui.rowCache.get("Part_01.1").selBtn;
  const row1Browse = ui.rowCache.get("Part_01.1").browseBtn;
  const row2Sel = ui.rowCache.get("Part_02.1").selBtn;

  pressKey(row0Vis, "ArrowDown");
  assert.equal(doc.activeElement, row1Sel);
  assert.deepEqual(tabbableButtons(), [row1Sel]);
  assert.equal(counts.qsa, 0, "ArrowDown must run 0 querySelectorAll calls");
  assert.equal(counts.qs, 0, "ArrowDown must run 0 querySelector calls");
  assert.equal(counts.setAttrTabindex, 2, "ArrowDown must update only previous and next tabindex");
  assert.equal(counts.syncCalls, 1, "focusin must not double-fire syncRovingTabindex after ArrowDown");

  // 2. ArrowRight within unresolved row 1 to browseBtn, then ArrowDown to row 2
  pressKey(row1Sel, "ArrowRight");
  assert.equal(doc.activeElement, row1Browse);
  assert.equal(counts.qsa, 0);
  assert.equal(counts.qs, 0);
  assert.equal(counts.setAttrTabindex, 2);
  assert.equal(counts.syncCalls, 1);

  pressKey(row1Sel, "ArrowDown");
  assert.equal(doc.activeElement, row2Sel);
  assert.equal(counts.qsa, 0);
  assert.equal(counts.qs, 0);
  assert.equal(counts.setAttrTabindex, 2);
  assert.equal(counts.syncCalls, 1);

  // 3. Button focus + click on another row's button does 0 selector scans and <= 2 tabindex writes
  const row10Iso = ui.rowCache.get("Part_10.1").isoBtn;
  resetCounts();
  row10Iso.focus();
  row10Iso.click();
  assert.deepEqual(tabbableButtons(), [row10Iso]);
  assert.equal(counts.qsa, 0, "click must run 0 querySelectorAll calls");
  assert.equal(counts.qs, 0, "click must run 0 querySelector calls");
  assert.equal(counts.setAttrTabindex, 2, "focus+click must update only previous and next tabindex");

  // 4. filterTree-style row hiding when active row remains visible -> 0 selector scans, 0 tabindex writes
  resetCounts();
  for (let i = 0; i < 10; i++) {
    ui._orderedRows[i].row.hidden = true;
  }
  ui.syncRovingTabindex();
  assert.deepEqual(tabbableButtons(), [row10Iso]);
  assert.equal(counts.qsa, 0);
  assert.equal(counts.qs, 0);
  assert.equal(counts.setAttrTabindex, 0, "syncRovingTabindex is a no-op when active button stays visible");

  // 5. filterTree hides the active row -> moves tabindex="0" to first remaining visible row in O(1) writes
  resetCounts();
  ui._orderedRows[10].row.hidden = true;
  const nextActive = ui.syncRovingTabindex();
  const row11Vis = ui.rowCache.get("Part_11.1").visBtn;
  assert.equal(nextActive, row11Vis);
  assert.deepEqual(tabbableButtons(), [row11Vis]);
  assert.equal(counts.qsa, 0);
  assert.equal(counts.qs, 0);
  assert.equal(counts.setAttrTabindex, 2);

  // 6. filterTree hides all rows -> resets active button to "-1" and returns null
  resetCounts();
  for (const entry of ui._orderedRows) {
    entry.row.hidden = true;
  }
  const noneActive = ui.syncRovingTabindex();
  assert.equal(noneActive, null);
  assert.equal(ui._activeGridButton, null);
  assert.deepEqual(tabbableButtons(), []);
  assert.equal(counts.qsa, 0);
  assert.equal(counts.qs, 0);
  assert.equal(counts.setAttrTabindex, 1, "hiding all rows clears only the previously active button");

  // 7. Unhiding a row restores tabindex="0" with 0 selector scans and 1 tabindex write
  resetCounts();
  ui._orderedRows[5].row.hidden = false;
  const restored = ui.syncRovingTabindex();
  const row5Vis = ui.rowCache.get("Part_05.1").visBtn;
  assert.equal(restored, row5Vis);
  assert.deepEqual(tabbableButtons(), [row5Vis]);
  assert.equal(counts.qsa, 0);
  assert.equal(counts.qs, 0);
  assert.equal(counts.setAttrTabindex, 1);

  // 8. Uncached .tree-node fallback: externally inserted row still receives focus and supports ArrowUp/Down
  ui._orderedRows[5].row.hidden = true;
  const customRow = createTreeNodeElement({
    instance_name: "External.1",
    part_number: "EXT",
    placement_status: STATUS_PLACED,
    transform: [0, 0, 0, 1, 0, 0, 0],
  }, {}, doc);
  grid.appendChild(customRow);
  const customVis = customRow.querySelector(".inst-vis-toggle");
  const customStatus = customRow.querySelector(".node-cell-status");
  const fallbackActive = ui.syncRovingTabindex();
  assert.equal(fallbackActive, customVis, "syncRovingTabindex falls back to uncached .tree-node children");
  assert.equal(customVis.getAttribute("tabindex"), "0");

  // Uncached row resolves fourth focusable status cell via _getRowButtons fallback
  customVis.focus();
  grid.dispatchEvent({
    type: "keydown",
    key: "End",
    ctrlKey: false,
    target: customVis,
    currentTarget: grid,
    bubbles: true,
    preventDefault() {},
    stopPropagation() {},
  });
  assert.equal(doc.activeElement, customStatus, "End on uncached row focuses .node-cell-status[tabindex]");
  assert.equal(customStatus.getAttribute("tabindex"), "0");
  assert.equal(customVis.getAttribute("tabindex"), "-1");

  ui._orderedRows[5].row.hidden = false;
  customVis.focus();
  grid.dispatchEvent({
    type: "keydown",
    key: "ArrowUp",
    ctrlKey: false,
    target: customVis,
    currentTarget: grid,
    bubbles: true,
    preventDefault() {},
    stopPropagation() {},
  });
  assert.equal(doc.activeElement, row5Vis, "ArrowUp from uncached row navigates to visible cached row");
  assert.equal(row5Vis.getAttribute("tabindex"), "0");
  assert.equal(customVis.getAttribute("tabindex"), "-1");
});

/* -------------------------------------------------------------------------- */
/* Test: Assembly mass rollup in-place DOM patching and focus retention       */
/* -------------------------------------------------------------------------- */
test("A11y: Assembly mass rollup patches in place and preserves focus across unit and material changes", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const inspectorContainer = doc.createElement("div");
  const massRollupContainer = doc.createElement("div");

  const pool = new GeometryPool();
  pool.set("Box", {
    geometry: { dispose() {} },
    summary: {
      bounding_box: { min: [0, 0, 0], max: [20, 100, 60] },
      mass_properties: {
        surface_area: 18400,
        volume: 120000,
        centroid: [10, 50, 30],
        volume_valid: true,
        volume_invalid_reason: null,
      },
    },
  });

  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
    inspectorContainer,
    massRollupContainer,
    scene: { geometryPool: pool },
  });

  ui.setAssembly({
    product_name: "MassFocus.CATProduct",
    instances: [
      {
        instance_name: "Box.1",
        part_number: "Box",
        placement_status: STATUS_IDENTITY,
        transform: [0, 0, 0, 1, 0, 0, 0],
      },
    ],
  });
  ui.selectInstance("Box.1");

  const stripBefore = massRollupContainer.querySelector(".assembly-mass-rollup");
  const unitBtns = massRollupContainer.querySelectorAll("button.unit-btn");
  const matSelect = massRollupContainer.querySelector("select.assembly-mass-select");
  const dds = massRollupContainer.querySelectorAll("dd");

  assert.ok(stripBefore, "mass rollup strip must be mounted");
  assert.equal(unitBtns.length, 3, "must render mm, cm, in buttons");
  assert.ok(matSelect, "material preset select must be mounted");
  assert.equal(dds.length, 4, "must render four mass metric dd nodes");

  const [mmBtn, cmBtn, inBtn] = unitBtns;

  // Activate each unit toggle while focused; activeElement must remain the exact button node
  cmBtn.focus();
  assert.equal(doc.activeElement, cmBtn);
  cmBtn.click();
  assert.equal(doc.activeElement, cmBtn, "clicking cm button must keep focus on the exact same DOM node");
  assert.equal(massRollupContainer.querySelector(".assembly-mass-rollup"), stripBefore, "strip node must be reused");
  assert.equal(massRollupContainer.querySelector("select.assembly-mass-select"), matSelect, "select node must be reused");
  assert.equal(mmBtn.getAttribute("aria-pressed"), "false");
  assert.equal(mmBtn.className, "unit-btn");
  assert.equal(cmBtn.getAttribute("aria-pressed"), "true");
  assert.equal(cmBtn.className, "unit-btn active");
  assert.equal(inBtn.getAttribute("aria-pressed"), "false");
  assert.equal(inBtn.className, "unit-btn");
  assert.equal(dds[0].textContent, "184.00 cm²");
  assert.equal(dds[1].textContent, "120.00 cm³");
  assert.match(inspectorContainer.textContent, /184\.00 cm²/, "selected inspector must re-render on unit change");

  inBtn.focus();
  assert.equal(doc.activeElement, inBtn);
  inBtn.click();
  assert.equal(doc.activeElement, inBtn, "clicking in button must keep focus on the exact same DOM node");
  assert.equal(inBtn.getAttribute("aria-pressed"), "true");
  assert.equal(inBtn.className, "unit-btn active");
  assert.equal(cmBtn.getAttribute("aria-pressed"), "false");
  assert.match(dds[0].textContent, /in²/);
  assert.match(dds[1].textContent, /in³/);

  mmBtn.focus();
  assert.equal(doc.activeElement, mmBtn);
  mmBtn.click();
  assert.equal(doc.activeElement, mmBtn, "clicking mm button must keep focus on the exact same DOM node");
  assert.equal(mmBtn.getAttribute("aria-pressed"), "true");
  assert.equal(mmBtn.className, "unit-btn active");
  assert.equal(dds[0].textContent, "18,400.0 mm²");
  assert.equal(dds[1].textContent, "120,000.0 mm³");
  assert.equal(dds[3].textContent, "324.0 g");

  // Dispatch change on material select while focused; activeElement must remain the exact select node
  matSelect.focus();
  assert.equal(doc.activeElement, matSelect);
  matSelect.value = "steel-304";
  matSelect.dispatchEvent({ type: "change", target: matSelect, bubbles: true });
  assert.equal(doc.activeElement, matSelect, "changing material select must keep focus on the exact same DOM node");
  assert.equal(massRollupContainer.querySelector("select.assembly-mass-select"), matSelect);
  assert.equal(matSelect.value, "steel-304");
  const optionsAfter = matSelect.querySelectorAll("option");
  const selectedOptions = optionsAfter.filter((opt) => opt.selected);
  assert.equal(selectedOptions.length, 1);
  assert.equal(selectedOptions[0].value, "steel-304");
  assert.equal(dds[3].textContent, "960.0 g", "total mass must update for 304 steel (8.00 g/cm3)");
  assert.match(inspectorContainer.textContent, /960\.0 g/, "selected inspector must re-render on material change");
});

test("A11y: Assembly mass rollup toggles excluded note in place and resets cleanly on flat preview, clear, or external reset", () => {
  const doc = createMinimalDocument();
  const massRollupContainer = doc.createElement("div");

  const pool = new GeometryPool();
  pool.set("Box", {
    geometry: { dispose() {} },
    summary: {
      bounding_box: { min: [0, 0, 0], max: [20, 100, 60] },
      mass_properties: {
        surface_area: 18400,
        volume: 120000,
        centroid: [10, 50, 30],
        volume_valid: true,
        volume_invalid_reason: null,
      },
    },
  });

  const ui = new AssemblyUI({
    document: doc,
    massRollupContainer,
    scene: { geometryPool: pool },
  });

  const docWithExcluded = {
    product_name: "ExcludedTest.CATProduct",
    instances: [
      { instance_name: "Box.1", part_number: "Box", placement_status: STATUS_IDENTITY, transform: null },
      { instance_name: "Missing.1", part_number: "None", placement_status: STATUS_UNRESOLVED, transform: null },
    ],
  };
  const docWithoutExcluded = {
    product_name: "ExcludedTest.CATProduct",
    instances: [
      { instance_name: "Box.1", part_number: "Box", placement_status: STATUS_IDENTITY, transform: null },
    ],
  };

  ui.setAssembly(docWithExcluded);
  const strip1 = massRollupContainer.querySelector(".assembly-mass-rollup");
  const select1 = massRollupContainer.querySelector("select.assembly-mass-select");
  assert.ok(massRollupContainer.querySelector(".assembly-mass-excluded"), "excluded note must render when parts are excluded");
  assert.match(massRollupContainer.querySelector(".assembly-mass-excluded").textContent, /1 unresolved/);

  // Transition non-zero -> zero excluded parts without replacing controls or disturbing focus
  select1.focus();
  ui.setAssembly(docWithoutExcluded);
  assert.equal(doc.activeElement, select1, "focus must remain on select when excluded note is removed");
  assert.equal(massRollupContainer.querySelector(".assembly-mass-rollup"), strip1);
  assert.equal(massRollupContainer.querySelector(".assembly-mass-excluded"), null, "excluded note must be removed when count reaches 0");

  // Transition zero -> non-zero excluded parts without replacing controls or disturbing focus
  ui.setAssembly(docWithExcluded);
  assert.equal(doc.activeElement, select1, "focus must remain on select when excluded note reappears");
  assert.equal(massRollupContainer.querySelector(".assembly-mass-rollup"), strip1);
  assert.match(massRollupContainer.querySelector(".assembly-mass-excluded").textContent, /1 unresolved/);

  // Switching to flat preview hides container and resets cached strip
  ui.setAssembly({
    product_name: "FlatPreview",
    flat_preview: true,
    instances: [{ instance_name: "Mesh.1", part_number: "Mesh", placement_status: STATUS_IDENTITY, transform: null }],
  });
  assert.equal(massRollupContainer.hidden, true);
  assert.equal(massRollupContainer.children.length, 0);

  // Loading a non-flat assembly afterward mounts a fresh working strip
  ui.setAssembly(docWithoutExcluded);
  assert.equal(massRollupContainer.hidden, false);
  const strip2 = massRollupContainer.querySelector(".assembly-mass-rollup");
  assert.ok(strip2 && strip2 !== strip1, "must mount fresh strip after flat preview");

  // Calling clear() empties container and resets cache; next non-flat assembly remounts cleanly
  ui.clear();
  assert.equal(massRollupContainer.children.length, 0);
  ui.setAssembly(docWithoutExcluded);
  const strip3 = massRollupContainer.querySelector(".assembly-mass-rollup");
  assert.ok(strip3 && strip3 !== strip2, "must mount fresh strip after clear()");

  // External clearing of massRollupContainer triggers clean remount on next renderMassRollup()
  massRollupContainer.replaceChildren();
  ui.renderMassRollup();
  const strip4 = massRollupContainer.querySelector(".assembly-mass-rollup");
  assert.ok(strip4 && strip4 !== strip3, "must remount strip if container was externally cleared");
  const cmBtn = strip4.querySelector('button[data-unit="cm"]');
  cmBtn.focus();
  cmBtn.click();
  assert.equal(doc.activeElement, cmBtn, "remounted strip controls must remain interactive and preserve focus");
  assert.equal(cmBtn.getAttribute("aria-pressed"), "true");
});

test("Unified filter state: interactive summary status chips, text search AND logic, empty state, and Total reset", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const summaryContainer = doc.createElement("div");
  const searchInput = doc.createElement("input");
  const searchClearBtn = doc.createElement("button");
  const searchCountEl = doc.createElement("span");
  const hiddenSelectionBanner = doc.createElement("div");

  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
    summaryContainer,
    searchInput,
    searchClearBtn,
    searchCountEl,
    hiddenSelectionBanner,
  });

  ui.setAssembly({
    product_name: "Submarine.CATProduct",
    instances: [
      { instance_name: "Hull_Frame_04", part_number: "Hull_Frame", placement_status: STATUS_PLACED, transform: [10, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Valve_Main_00", part_number: "Valve_Main", placement_status: STATUS_IDENTITY, transform: [0, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Valve_Intake_01", part_number: "Valve_Intake", placement_status: STATUS_UNRESOLVED, transform: null },
      { instance_name: "Valve_Relief_02", part_number: "Valve_Relief", placement_status: STATUS_UNDECODABLE, transform: null },
    ],
  }, null);

  // Initial state: 4 parts, clear button hidden, empty state hidden
  assert.equal(searchCountEl.textContent, "4 parts");
  assert.equal(searchClearBtn.hidden, true);
  const emptyEl = treeContainer.querySelector(".assembly-empty-state");
  assert.ok(emptyEl, "inline empty state element must be rendered inside treeContainer");
  assert.equal(emptyEl.hidden, true);

  // Summary bar chips are interactive buttons with role="group"
  const bar = summaryContainer.querySelector(".assembly-summary-bar");
  assert.equal(bar.getAttribute("role"), "group");
  assert.equal(bar.getAttribute("aria-label"), "Filter parts by placement status");
  const totalBtn = bar.querySelector(".summary-total");
  const unresolvedBtn = bar.querySelector(".summary-unresolved");
  const undecodableBtn = bar.querySelector(".summary-undecodable");
  assert.equal(totalBtn.tagName, "BUTTON");
  assert.equal(unresolvedBtn.tagName, "BUTTON");
  assert.equal(unresolvedBtn.getAttribute("aria-pressed"), "false");
  assert.equal(undecodableBtn.getAttribute("aria-pressed"), "false");

  // Multi-select Unresolved + Undecodable
  unresolvedBtn.click();
  undecodableBtn.click();
  assert.equal(unresolvedBtn.getAttribute("aria-pressed"), "true");
  assert.equal(undecodableBtn.getAttribute("aria-pressed"), "true");
  assert.equal(searchCountEl.textContent, "2 of 4");
  assert.equal(ui.rowCache.get("Hull_Frame_04").row.hidden, true);
  assert.equal(ui.rowCache.get("Valve_Main_00").row.hidden, true);
  assert.equal(ui.rowCache.get("Valve_Intake_01").row.hidden, false);
  assert.equal(ui.rowCache.get("Valve_Relief_02").row.hidden, false);

  // Logical AND with text query
  searchInput.value = "intake";
  searchInput.dispatchEvent({ type: "input", target: searchInput });
  assert.equal(searchClearBtn.hidden, false, "inline clear button shows when search has text");
  assert.equal(searchCountEl.textContent, "1 of 4");
  assert.equal(ui.rowCache.get("Valve_Intake_01").row.hidden, false);
  assert.equal(ui.rowCache.get("Valve_Relief_02").row.hidden, true);

  // Zero-match combined filter shows empty state with Clear filters button
  searchInput.value = "nonexistent";
  searchInput.dispatchEvent({ type: "input", target: searchInput });
  assert.equal(searchCountEl.textContent, "0 of 4");
  assert.equal(emptyEl.hidden, false);
  assert.ok(emptyEl.textContent.includes("No matching parts"));
  assert.ok(emptyEl.textContent.includes('No parts match "nonexistent" with the selected status filters.'));
  const emptyClearBtn = emptyEl.querySelector(".assembly-empty-clear-btn");
  assert.equal(emptyClearBtn.textContent, "Clear filters");
  assert.equal(ui._activeGridButton, null, "roving tabindex clears active grid button when 0 rows match");

  // Clicking empty-state reset restores all rows and focuses searchInput
  emptyClearBtn.click();
  assert.equal(searchInput.value, "");
  assert.equal(searchClearBtn.hidden, true);
  assert.equal(unresolvedBtn.getAttribute("aria-pressed"), "false");
  assert.equal(undecodableBtn.getAttribute("aria-pressed"), "false");
  assert.equal(searchCountEl.textContent, "4 parts");
  assert.equal(emptyEl.hidden, true);
  assert.equal(doc.activeElement, searchInput);

  // Search-only zero match shows "Clear search" and inline clear button restores list
  searchInput.value = "zzz";
  searchInput.dispatchEvent({ type: "input", target: searchInput });
  assert.equal(emptyEl.hidden, false);
  assert.equal(emptyClearBtn.textContent, "Clear search");
  searchClearBtn.click();
  assert.equal(searchInput.value, "");
  assert.equal(searchCountEl.textContent, "4 parts");
  assert.equal(emptyEl.hidden, true);

  // Total chip clears active status filters while preserving text search
  searchInput.value = "valve";
  searchInput.dispatchEvent({ type: "input", target: searchInput });
  unresolvedBtn.click();
  assert.equal(searchCountEl.textContent, "1 of 4");
  totalBtn.click();
  assert.equal(unresolvedBtn.getAttribute("aria-pressed"), "false");
  assert.equal(searchCountEl.textContent, "3 of 4", "Total clears status filters while preserving text search");

  // Loading a new assembly resets active status filters cleanly
  unresolvedBtn.click();
  assert.equal(ui.activeStatusFilters.size, 1);
  ui.setAssembly({
    product_name: "FlatPreview",
    flat_preview: true,
    instances: [{ instance_name: "Mesh.1", part_number: "Mesh", placement_status: STATUS_IDENTITY, transform: null }],
  });
  assert.equal(ui.activeStatusFilters.size, 0, "setAssembly resets active status filters");
  assert.equal(ui.toggleStatusFilter(STATUS_IDENTITY), false, "flat preview mode is non-filterable");
  const flatChip = summaryContainer.querySelector(".summary-flat-preview");
  assert.equal(flatChip.tagName, "DIV", "flat preview chip remains non-interactive div");
});

test("Non-destructive 3D pick banner: shows for hidden row, preserves filters, and Reveal in tree clears only conflicting filters", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const summaryContainer = doc.createElement("div");
  const inspectorContainer = doc.createElement("div");
  const searchInput = doc.createElement("input");
  const searchClearBtn = doc.createElement("button");
  const searchCountEl = doc.createElement("span");
  const hiddenSelectionBanner = doc.createElement("div");

  const ui = new AssemblyUI({
    document: doc,
    treeContainer,
    summaryContainer,
    inspectorContainer,
    searchInput,
    searchClearBtn,
    searchCountEl,
    hiddenSelectionBanner,
  });

  ui.setAssembly({
    product_name: "Submarine.CATProduct",
    instances: [
      { instance_name: "Hull_Frame_04", part_number: "Hull_Frame", placement_status: STATUS_PLACED, transform: [10, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Valve_Intake_01", part_number: "Valve_Intake", placement_status: STATUS_UNRESOLVED, transform: null },
      { instance_name: "Valve_Placed_02", part_number: "Valve_Placed", placement_status: STATUS_PLACED, transform: [20, 0, 0, 1, 0, 0, 0] },
    ],
  }, null);

  let scrolledArgs = null;
  ui.rowCache.get("Hull_Frame_04").row.scrollIntoView = (opts) => {
    scrolledArgs = opts;
  };

  // Filter by text "valve" AND status "placed" (hides Hull_Frame_04 by text only, status matches)
  ui.setSearchQuery("valve");
  ui.toggleStatusFilter(STATUS_PLACED);
  assert.equal(ui.rowCache.get("Hull_Frame_04").row.hidden, true);
  assert.equal(hiddenSelectionBanner.hidden, true);

  // Pick Hull_Frame_04 in 3D: Inspector updates, filters remain active, banner appears
  ui.selectInstance("Hull_Frame_04");
  assert.equal(ui.selectedInstanceId, "Hull_Frame_04");
  assert.ok(inspectorContainer.textContent.includes("Hull_Frame_04"), "Inspector updates on hidden pick");
  assert.equal(ui.searchQuery, "valve", "text filter is preserved non-destructively");
  assert.equal(ui.activeStatusFilters.has(STATUS_PLACED), true, "status filter is preserved non-destructively");
  assert.equal(hiddenSelectionBanner.hidden, false, "hidden-selection banner is shown");
  assert.ok(hiddenSelectionBanner.textContent.includes("Hull_Frame_04"));

  // Dismiss hides banner without clearing filters
  const dismissBtn = hiddenSelectionBanner.querySelector(".hidden-selection-dismiss-btn");
  dismissBtn.click();
  assert.equal(hiddenSelectionBanner.hidden, true);
  assert.equal(ui.searchQuery, "valve");
  assert.equal(ui.activeStatusFilters.has(STATUS_PLACED), true);

  // Picking Hull_Frame_04 again shows banner; Reveal in tree clears ONLY the conflicting text filter
  ui.selectInstance("Hull_Frame_04");
  assert.equal(hiddenSelectionBanner.hidden, false);
  const revealBtn = hiddenSelectionBanner.querySelector(".hidden-selection-reveal-btn");
  revealBtn.click();
  assert.equal(ui.searchQuery, "", "conflicting text filter cleared");
  assert.equal(ui.activeStatusFilters.has(STATUS_PLACED), true, "non-conflicting status filter preserved");
  assert.equal(ui.rowCache.get("Hull_Frame_04").row.hidden, false, "selected row is now visible");
  assert.equal(hiddenSelectionBanner.hidden, true, "banner hides after reveal");
  assert.deepEqual(scrolledArgs, { block: "nearest" }, "selected row scrolls into view");

  // Now filter by status Unresolved (conflicting status, matching text "") and pick Hull_Frame_04
  ui.clearAllFilters();
  ui.toggleStatusFilter(STATUS_UNRESOLVED);
  ui.selectInstance("Hull_Frame_04");
  assert.equal(hiddenSelectionBanner.hidden, false);
  revealBtn.click();
  assert.equal(ui.activeStatusFilters.size, 0, "conflicting status filter cleared");
  assert.equal(ui.rowCache.get("Hull_Frame_04").row.hidden, false);
  assert.equal(hiddenSelectionBanner.hidden, true);
});

test("A11y: Mass rollup restores keyboard focus by control selector after external container replacement", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const inspectorContainer = doc.createElement("div");
  const massRollupContainer = doc.createElement("div");
  doc.body.appendChild(treeContainer);
  doc.body.appendChild(inspectorContainer);
  doc.body.appendChild(massRollupContainer);

  const pool = {
    get(partNumber) {
      if (partNumber === "PartA") {
        return {
          summary: {
            bounding_box: { min: [0, 0, 0], max: [20, 100, 60] },
            mass_properties: {
              surface_area: 18400,
              volume: 120000,
              centroid: [10, 50, 30],
              volume_valid: true,
              volume_invalid_reason: null,
            },
          },
        };
      }
      return null;
    },
  };

  const ui = new AssemblyUI({
    document: doc,
    scene: { geometryPool: pool },
    treeContainer,
    inspectorContainer,
    massRollupContainer,
  });

  ui.setAssembly({
    product_name: "FocusAsm.CATProduct",
    instances: [
      {
        instance_name: "PartA.1",
        part_number: "PartA",
        placement_status: STATUS_IDENTITY,
        transform: null,
      },
    ],
  });
  ui.selectInstance("PartA.1");

  const staleStrip = doc.createElement("div");
  staleStrip.className = "assembly-mass-rollup";
  const staleBtn = doc.createElement("button");
  staleBtn.className = "unit-btn active";
  staleBtn.setAttribute("data-unit", "in");
  staleStrip.appendChild(staleBtn);
  massRollupContainer.replaceChildren(staleStrip);
  staleBtn.focus();
  assert.equal(doc.activeElement, staleBtn);

  ui.renderMassRollup();
  const restoredBtn = massRollupContainer.querySelector('.unit-btn[data-unit="in"]');
  assert.ok(restoredBtn && restoredBtn !== staleBtn, "Fresh rollup must be mounted when container was replaced");
  assert.equal(doc.activeElement, restoredBtn, "Focus must be restored to matching .unit-btn selector");
});

test("DOM factories and AssemblyUI throw a descriptive Error when no document is available", () => {
  assert.throws(
    () => createBadgeElement(STATUS_PLACED),
    /Document/i,
    "createBadgeElement must throw a descriptive Error when doc and global document are absent"
  );
  assert.throws(
    () => createMissingPartsBannerElement(["PartA.CATPart"]),
    /Document/i,
    "createMissingPartsBannerElement must throw a descriptive Error when doc and global document are absent"
  );
  assert.throws(
    () => new AssemblyUI({}),
    /Document/i,
    "AssemblyUI constructor must throw a descriptive Error when options.document and global document are absent"
  );
});

/* -------------------------------------------------------------------------- */
/* Test: Spanish localization of .inst-browse-btn in DOM builder              */
/* -------------------------------------------------------------------------- */
test("Spanish localization: .inst-browse-btn renders Spanish text, aria-label, and title in DOM builder", () => {
  const missingInst = {
    instance_name: "Bracket_Missing.1",
    part_number: "Bracket_42",
    placement_status: STATUS_UNRESOLVED,
    transform: null,
  };

  // English default (no Spanish document)
  const defaultNode = createTreeNodeElement(missingInst, {}, createMinimalDocument());
  const defaultBtn = defaultNode.querySelector(".inst-browse-btn");
  assert.ok(defaultBtn, "Default unresolved DOM node must include .inst-browse-btn");
  assert.equal(defaultBtn.textContent, "Browse");
  assert.equal(defaultBtn.getAttribute("aria-label"), "Browse for missing part Bracket_42");
  assert.equal(defaultBtn.title, "Browse for missing .CATPart file");

  // Spanish via options.lang in DOM builder
  const esOptNode = createTreeNodeElement(missingInst, { lang: "es" }, createMinimalDocument());
  const esOptBtn = esOptNode.querySelector(".inst-browse-btn");
  assert.ok(esOptBtn, "Spanish options.lang DOM node must include .inst-browse-btn");
  assert.equal(esOptBtn.textContent, "Buscar");
  assert.equal(esOptBtn.getAttribute("aria-label"), "Buscar la pieza faltante Bracket_42");
  assert.equal(esOptBtn.title, "Buscar archivo .CATPart faltante");

  // Spanish via doc.documentElement.lang = "es" in DOM builder
  const esDoc = createMinimalDocument();
  esDoc.documentElement = { lang: "es" };
  const esNode = createTreeNodeElement(missingInst, {}, esDoc);
  const esBtn = esNode.querySelector(".inst-browse-btn");
  assert.ok(esBtn, "Spanish unresolved DOM node must include .inst-browse-btn");
  assert.equal(esBtn.textContent, "Buscar");
  assert.equal(esBtn.getAttribute("aria-label"), "Buscar la pieza faltante Bracket_42");
  assert.equal(esBtn.title, "Buscar archivo .CATPart faltante");

  // English DOM builder remains unchanged when doc is English
  const enDoc = createMinimalDocument();
  enDoc.documentElement = { lang: "en" };
  const enNode = createTreeNodeElement(missingInst, {}, enDoc);
  const enBtn = enNode.querySelector(".inst-browse-btn");
  assert.ok(enBtn, "English unresolved DOM node must include .inst-browse-btn");
  assert.equal(enBtn.textContent, "Browse");
  assert.equal(enBtn.getAttribute("aria-label"), "Browse for missing part Bracket_42");
  assert.equal(enBtn.title, "Browse for missing .CATPart file");
});

test("Assembly tree rows keep long instance names apart inside the fixed row height", () => {
  const row = (instance_name, part_number) => {
    const node = createTreeNodeElement({ instance_name, part_number, placement_status: "placed" }, {}, createMinimalDocument());
    return {
      title: node.querySelector(".node-select-btn").title,
      partNumberClass: node.querySelector(".part-number").className,
    };
  };
  const long = "SP02_BETA5_SEPA2_PALQUE-RETENUE";
  assert.deepEqual(row(`${long}:1`, long), { title: `${long}:1 (${long})`, partNumberClass: "part-number dim sr-only" });
  assert.equal(row("Left wheel", "Wheel").partNumberClass, "part-number dim");
  assert.equal(row("Wheel_rim.1", "Wheel").partNumberClass, "part-number dim");

  const css = fs.readFileSync(
    path.join(path.dirname(fileURLToPath(import.meta.url)), "../site/viewer/viewer.css"),
    "utf8",
  );
  const rule = (selector) => {
    const match = css.match(new RegExp(`^\\${selector} \\{([^}]*)\\}`, "m"));
    assert.ok(match, `${selector} rule is missing`);
    return match[1];
  };
  assert.match(rule(".inst-name"), /-webkit-line-clamp:\s*2/);
  assert.match(rule(".root-name"), /overflow-wrap:\s*anywhere/);
  assert.match(rule(".root-title"), /flex-wrap:\s*wrap/);
});

/* -------------------------------------------------------------------------- */
/* Execute All Tests                                                          */
/* -------------------------------------------------------------------------- */
async function run() {
  let passed = 0;
  for (const { name, fn } of tests) {
    try {
      await fn();
      console.log(`  ✓ ${name}`);
      passed++;
    } catch (err) {
      console.error(`  ✗ ${name}`);
      console.error(err);
      process.exit(1);
    }
  }
  console.log(`\nAll ${passed}/${tests.length} Assembly UI & Classification Tree tests passed successfully!`);
}

run();
