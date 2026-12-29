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
  getStatusDescriptionId,
  renderBadgeHtml,
  renderTransformTableHtml,
  renderSummaryBarHtml,
  renderRootRowHtml,
  renderTreeNodeHtml,
  renderInspectorHtml,
  createTreeNodeElement,
  formatCoordinate,
  normalizeStatus,
  createMinimalDocument,
} from "../site/viewer/assembly_ui.js";

import { VirtualFileCatalog } from "../site/viewer/catalog.js";
import { AssemblyScene } from "../site/viewer/assembly_scene.js";

const tests = [];
function test(name, fn) {
  tests.push({ name, fn });
}

console.log("Running Assembly UI & Classification Tree test suite (Ticket P3-V5)...\n");

/* -------------------------------------------------------------------------- */
/* Test 1: The 4 Canonical Classification Badges (§4.1, §3.2)                 */
/* -------------------------------------------------------------------------- */
test("The 4 Canonical Classification Badges render with exact classes, labels, and colors", () => {
  // 1. Placed (Green #22c55e / var(--color-success))
  const placedHtml = renderBadgeHtml(STATUS_PLACED);
  assert.ok(placedHtml.includes("badge-placed"), "Placed badge must have class badge-placed");
  assert.ok(placedHtml.includes("pill good"), "Placed badge must have class pill good");
  assert.ok(placedHtml.includes("Placed"), "Placed badge must display label 'Placed'");
  assert.ok(placedHtml.includes("3D position"), "Placed tooltip must explain 3D position");
  assert.equal(BADGE_CONFIG[STATUS_PLACED].colorHex, "#22c55e");
  assert.equal(BADGE_CONFIG[STATUS_PLACED].cssVar, "var(--color-success)");

  // 2. At origin (Cyan/Blue #06b6d4 / var(--color-info))
  const identityHtml = renderBadgeHtml(STATUS_IDENTITY);
  assert.ok(identityHtml.includes("badge-identity"), "Identity badge must have class badge-identity");
  assert.ok(identityHtml.includes("pill neutral"), "Identity badge must have class pill neutral");
  assert.ok(identityHtml.includes("At origin"), "Identity badge must display label 'At origin'");
  assert.ok(identityHtml.includes("origin"), "Identity tooltip must mention origin");
  assert.equal(BADGE_CONFIG[STATUS_IDENTITY].colorHex, "#06b6d4");
  assert.equal(BADGE_CONFIG[STATUS_IDENTITY].cssVar, "var(--color-info)");

  // 3. Missing part (Amber/Yellow #f59e0b / var(--color-warning))
  const unresolvedHtml = renderBadgeHtml(STATUS_UNRESOLVED);
  assert.ok(unresolvedHtml.includes("badge-unresolved"), "Unresolved badge must have class badge-unresolved");
  assert.ok(unresolvedHtml.includes("pill warn"), "Unresolved badge must have class pill warn");
  assert.ok(unresolvedHtml.includes("Missing part"), "Unresolved badge must display label 'Missing part'");
  assert.ok(unresolvedHtml.includes("not found"), "Unresolved tooltip must mention part file not found");
  assert.equal(BADGE_CONFIG[STATUS_UNRESOLVED].colorHex, "#f59e0b");
  assert.equal(BADGE_CONFIG[STATUS_UNRESOLVED].cssVar, "var(--color-warning)");

  // 4. Placement unavailable (Red/Rose #ef4444 / var(--color-danger))
  const undecodableHtml = renderBadgeHtml(STATUS_UNDECODABLE);
  assert.ok(undecodableHtml.includes("badge-undecodable"), "Undecodable badge must have class badge-undecodable");
  assert.ok(undecodableHtml.includes("pill bad"), "Undecodable badge must have class pill bad");
  assert.ok(undecodableHtml.includes("Placement unavailable"), "Undecodable badge must display label 'Placement unavailable'");
  assert.ok(undecodableHtml.includes("hidden instead of placed at the origin"), "Undecodable tooltip must explain anti-masking in plain language");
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
    setInstanceVisibility(id, bool) {},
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

test("A11y: Assembly list uses semantic <ul> without role=tree/treeitem and labels via aria-labelledby", () => {
  const doc = createMinimalDocument();
  const treeContainer = doc.createElement("div");
  const ui = new AssemblyUI({ document: doc, treeContainer });
  ui.setAssembly(twoPartProduct(), null);

  const ul = treeContainer.querySelector(".assembly-tree");
  assert.ok(ul, "Assembly <ul> grid must exist");
  assert.equal(ul.getAttribute("role"), "grid", "<ul> must declare role='grid' rather than role='tree'");
  assert.equal(ul.getAttribute("aria-labelledby"), "assembly-panel-heading");

  const items = ul.querySelectorAll(".tree-node");
  assert.equal(items.length, 2);
  for (const li of items) {
    assert.equal(li.getAttribute("role"), "row", "<li> must declare role='row' rather than role='treeitem'");
  }

  // Static English & Spanish viewer HTML pages must also use ARIA grid markup without role="tree"
  for (const rel of ["site/viewer/viewer.html", "site/es/viewer.html"]) {
    const html = fs.readFileSync(path.join(REPO_ROOT, rel), "utf-8");
    assert.equal(html.includes('role="tree"'), false, `${rel} must not contain role="tree"`);
    assert.ok(html.includes('id="assembly-panel-heading"'), `${rel} must define #assembly-panel-heading`);
    assert.ok(
      html.includes('<ul id="assembly-tree" class="assembly-tree" role="grid" aria-labelledby="assembly-panel-heading">'),
      `${rel} must label #assembly-tree as role="grid" via aria-labelledby`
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

  // HTML renderer parity
  const html = renderTreeNodeHtml(
    { instance_name: "A.1", part_number: "A", placement_status: STATUS_PLACED },
    { visible: false, isolated: true, selected: true }
  );
  assert.ok(html.includes('class="inst-vis-toggle icon-btn is-hidden" type="button" aria-pressed="false"'));
  assert.ok(html.includes('class="inst-isolate-btn icon-btn is-isolated" type="button" aria-pressed="true"'));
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
  assert.equal(grid.getAttribute("role"), "grid");
  assert.equal(grid.getAttribute("aria-labelledby"), "assembly-panel-heading");

  const rows = grid.querySelectorAll(".tree-node");
  assert.equal(rows.length, 2);
  for (const row of rows) {
    assert.equal(row.getAttribute("role"), "row");
    assert.equal(row.getAttribute("aria-selected"), "false");
    const cells = row.querySelectorAll('[role="gridcell"]');
    assert.equal(cells.length, 4, "Each row must wrap vis, isolate, select, and badge in gridcells");
    assert.equal(row.querySelector(".inst-vis-toggle").getAttribute("aria-pressed"), "true");
    assert.equal(row.querySelector(".inst-isolate-btn").getAttribute("aria-pressed"), "false");
  }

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

  // Initial selected state in createTreeNodeElement and renderTreeNodeHtml
  const selectedLi = createTreeNodeElement(
    { instance_name: "Init.1", part_number: "Init", placement_status: STATUS_PLACED },
    { selected: true },
    doc
  );
  assert.equal(selectedLi.querySelector(".node-select-btn").getAttribute("aria-current"), "true");

  const selectedHtml = renderTreeNodeHtml(
    { instance_name: "Init.1", part_number: "Init", placement_status: STATUS_PLACED },
    { selected: true }
  );
  assert.ok(selectedHtml.includes('class="node-select-btn" type="button" aria-current="true"'));

  const unselectedHtml = renderTreeNodeHtml(
    { instance_name: "Init.1", part_number: "Init", placement_status: STATUS_PLACED },
    { selected: false }
  );
  assert.equal(unselectedHtml.includes("aria-current"), false);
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

  // 3. Summary HTML renderer also includes .chip-desc.sr-only
  const summaryHtml = renderSummaryBarHtml({ total: 4, placed: 1, identity: 1, unresolved: 1, undecodable: 1 });
  assert.ok(summaryHtml.includes('<span class="chip-desc sr-only">Part files missing from the loaded files</span>'));

  // 4. Expandable status legend lists all 4 statuses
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
  assert.equal(doc.activeElement, btn("R4.1"), "Ctrl+End moves to last row");

  assert.equal(pressKey(btn("R4.1"), "ArrowDown"), true);
  assert.equal(doc.activeElement, btn("R4.1"), "ArrowDown clamps at last row");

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
  assert.equal(doc.activeElement, btn("R3.1"), "Ctrl+End lands on last visible row R3.1, skipping hidden R4.1");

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
  const allButtons = () => grid.querySelectorAll("button");
  const tabbableButtons = () => allButtons().filter((b) => b.getAttribute("tabindex") === "0");

  // Exactly one button has tabindex="0" initially
  assert.equal(tabbableButtons().length, 1);
  const row0Vis = rows[0].querySelector(".inst-vis-toggle");
  const row0Iso = rows[0].querySelector(".inst-isolate-btn");
  const row0Sel = rows[0].querySelector(".node-select-btn");
  const row1Sel = rows[1].querySelector(".node-select-btn");
  const row2Vis = rows[2].querySelector(".inst-vis-toggle");
  const row2Sel = rows[2].querySelector(".node-select-btn");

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

  // ArrowRight moves horizontally within row 0: vis -> iso -> select
  assert.equal(pressKey(row0Vis, "ArrowRight"), true);
  assert.equal(doc.activeElement, row0Iso);
  assert.deepEqual(tabbableButtons(), [row0Iso]);

  assert.equal(pressKey(row0Iso, "ArrowRight"), true);
  assert.equal(doc.activeElement, row0Sel);
  assert.deepEqual(tabbableButtons(), [row0Sel]);

  // Home moves to first enabled button in current row; End moves to last
  pressKey(row0Sel, "Home");
  assert.equal(doc.activeElement, row0Vis);
  pressKey(row0Vis, "End");
  assert.equal(doc.activeElement, row0Sel);

  // ArrowLeft moves back: select -> iso -> vis
  pressKey(row0Sel, "ArrowLeft");
  assert.equal(doc.activeElement, row0Iso);
  pressKey(row0Iso, "ArrowLeft");
  assert.equal(doc.activeElement, row0Vis);

  // ArrowDown from row 0 col 0 onto unresolved row 1 falls back to enabled select button
  pressKey(row0Vis, "ArrowDown");
  assert.equal(doc.activeElement, row1Sel);
  assert.deepEqual(tabbableButtons(), [row1Sel]);

  // ArrowDown from row 1 col 2 (select) to row 2 lands on row 2 col 2 (select)
  pressKey(row1Sel, "ArrowDown");
  assert.equal(doc.activeElement, row2Sel);
  assert.deepEqual(tabbableButtons(), [row2Sel]);

  // Ctrl+Home jumps to first visible row's first enabled button; Ctrl+End jumps to last
  pressKey(row2Sel, "Home", { ctrlKey: true });
  assert.equal(doc.activeElement, row0Vis);
  pressKey(row0Vis, "End", { ctrlKey: true });
  assert.equal(doc.activeElement, row2Sel);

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
