import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import test from "node:test";
import { createMinimalDocument } from "./dom_mock.mjs";

const harness = {
  productDocsByName: new Map(),
  curves: [],
  decodeExportCalls: 0,
  decodeProductCalls: 0,
};

const PORT_STUB_URL = "test-stub://stage-drop-port";
const THREE_STUB_URL = "test-stub://stage-drop-three";
const REAL_THREE_URL = new URL("../site/viewer/three.module.min.js", import.meta.url).href;

globalThis.__CARDIS_STAGE_DROP_HARNESS__ = harness;

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === "./pkg/port.js" && context.parentURL?.includes("/site/viewer/viewer.js")) {
      return { url: PORT_STUB_URL, shortCircuit: true };
    }
    if (specifier === "./three.module.min.js" && context.parentURL?.includes("/site/viewer/viewer.js")) {
      return { url: THREE_STUB_URL, shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
  load(url, context, nextLoad) {
    if (url === PORT_STUB_URL) {
      return {
        format: "module",
        shortCircuit: true,
        source: `
          const h = globalThis.__CARDIS_STAGE_DROP_HARNESS__;
          export default async function init() {}
          export function decode_export(bytes) {
            h.decodeExportCalls += 1;
            return {
              vertices: new Float32Array([0, 0, 0, 10, 0, 0, 0, 10, 0]),
              triangles: new Uint32Array([0, 1, 2]),
              curves: h.curves,
              summary: {
                vertex_count: 3,
                triangle_count: 1,
                degenerate_triangle_count: 0,
                mesh: { manifold: true, closed: false, oriented: true, edge_count: 3, boundary_edge_count: 3 },
                warnings: [],
                quality: { status: "complete", declined: {}, declined_total: 0, dup_pin_loops: 0, inferred_grid_meshes: 0, untrimmed_bspline_surfaces: 0 },
                bounding_box: { min: [0, 0, 0], max: [10, 10, 0] },
              },
            };
          }
          export function decode_inspect(bytes) {
            return {
              schema_version: 1,
              document_name: "Part.CATPart",
              detected_version: "V5R21",
              kind: "CATPart",
              file_size: bytes.byteLength,
              containers: [],
            };
          }
          export function decode_part(bytes) {
            return {
              export: decode_export(bytes),
              exportError: null,
              inspect: decode_inspect(bytes),
              inspectError: null,
            };
          }
          export function decode_product_structure(bytes) {
            h.decodeProductCalls += 1;
            const key = new TextDecoder().decode(bytes);
            const doc = h.productDocsByName.get(key);
            if (!doc) throw { error_class: "unknown-product", detail: key };
            return structuredClone(doc);
          }
        `,
      };
    }
    if (url === THREE_STUB_URL) {
      return {
        format: "module",
        shortCircuit: true,
        source: `
          export * from ${JSON.stringify(REAL_THREE_URL)};
          export class WebGLRenderer {
            constructor() {
              this.domElement = { width: 640, height: 420 };
              this.localClippingEnabled = false;
              this.clippingPlanes = [];
            }
            setClearColor() {}
            setPixelRatio() {}
            setSize() {}
            render() {}
            dispose() {}
          }
        `,
      };
    }
    return nextLoad(url, context);
  },
});

function makeFakeFile(name, content) {
  const bytes = typeof content === "string"
    ? new TextEncoder().encode(content)
    : content instanceof Uint8Array
      ? content
      : new Uint8Array(content);
  return {
    name,
    size: bytes.byteLength,
    async arrayBuffer() {
      return bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
    },
    slice(start, end) {
      const sub = bytes.slice(start, end);
      return {
        async arrayBuffer() {
          return sub.buffer.slice(sub.byteOffset, sub.byteOffset + sub.byteLength);
        },
      };
    },
  };
}

function makeDragEvent(type, { types = ["Files"], files = [] } = {}) {
  let prevented = false;
  return {
    type,
    dataTransfer: {
      types,
      files,
      dropEffect: "none",
    },
    preventDefault() {
      prevented = true;
    },
    get defaultPrevented() {
      return prevented;
    },
  };
}

let caseSeq = 0;

async function bootViewer({ lang = "en" } = {}) {
  const doc = createMinimalDocument();
  doc.documentElement = { lang };

  const stage = doc.createElement("section");
  stage.className = "stage panel";
  doc.body.appendChild(stage);

  const ids = [
    ["button", "drop"],
    ["span", "drop-compact-prompt"],
    ["input", "file-input"],
    ["input", "assembly-folder-input"],
    ["input", "s42-folder-input"],
    ["button", "s42-folder-button"],
    ["p", "assembly-view-note"],
    ["div", "status"],
    ["div", "scene-wrap"],
    ["canvas", "scene"],
    ["div", "stage-drop-overlay"],
    ["p", "stage-drop-title"],
    ["p", "stage-drop-sub"],
    ["div", "error-panel"],
    ["code", "error-class"],
    ["p", "error-detail"],
    ["p", "error-next"],
    ["div", "gate"],
    ["section", "gate-panel"],
    ["section", "feature-panel"],
    ["div", "feature-tree"],
    ["div", "feature-detail"],
    ["section", "bodies-panel"],
    ["div", "bodies-list"],
    ["div", "meta"],
    ["section", "meta-panel"],
    ["div", "display-label"],
    ["div", "quality-badge"],
    ["span", "display-label-text"],
    ["button", "curve-toggle"],
    ["button", "wire-toggle"],
    ["button", "edges-toggle"],
    ["button", "shading-toggle"],
    ["button", "material-toggle"],
    ["button", "download-stl"],
    ["span", "size-readout"],
    ["button", "view-iso"],
    ["button", "view-front"],
    ["button", "view-top"],
    ["button", "view-right"],
    ["span", "curve-state"],
    ["section", "assembly-panel"],
    ["section", "inspector-panel"],
    ["div", "assembly-tree-container"],
    ["div", "assembly-summary-bar"],
    ["div", "assembly-missing-banner"],
    ["div", "assembly-switcher-container"],
    ["div", "instance-inspector"],
    ["div", "exploded-view-toolbar"],
    ["input", "assembly-search"],
    ["span", "assembly-search-count"],
  ];

  const byId = new Map();
  for (const [tag, id] of ids) {
    const el = doc.createElement(tag);
    el.id = id;
    el.getBoundingClientRect = () => ({ left: 0, top: 0, width: 640, height: 420 });
    el.setPointerCapture = () => {};
    el.releasePointerCapture = () => {};
    stage.appendChild(el);
    byId.set(id, el);
  }
  byId.get("assembly-missing-banner").hidden = true;
  byId.get("drop-compact-prompt").hidden = true;
  byId.get("stage-drop-overlay").hidden = true;

  const origQuerySelector = doc.querySelector ? doc.querySelector.bind(doc) : null;
  doc.querySelector = (sel) => {
    if (sel === ".stage") return stage;
    return origQuerySelector ? origQuerySelector(sel) : null;
  };

  const windowListeners = new Map();
  const win = {
    document: doc,
    location: { href: "https://cardis.test/viewer/viewer.html", origin: "https://cardis.test", search: "", hash: "" },
    history: { replaceState() {} },
    devicePixelRatio: 1,
    addEventListener(type, fn) {
      if (!windowListeners.has(type)) windowListeners.set(type, []);
      windowListeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = windowListeners.get(type);
      if (!list) return;
      const idx = list.indexOf(fn);
      if (idx >= 0) list.splice(idx, 1);
    },
    dispatchEvent(ev) {
      const list = windowListeners.get(ev.type) || [];
      for (const fn of list) fn(ev);
    },
    matchMedia: () => ({ matches: false }),
    viewer: null,
  };
  doc.defaultView = null;
  doc.addEventListener = () => {};
  doc.removeEventListener = () => {};
  doc.head = doc.createElement("head");

  globalThis.window = win;
  globalThis.document = doc;
  globalThis.location = win.location;
  globalThis.MutationObserver = class { observe() {} disconnect() {} };
  globalThis.requestAnimationFrame = () => 1;
  globalThis.cancelAnimationFrame = () => {};
  globalThis.File = class FakeFile {
    constructor(parts, name) {
      const buf = parts[0] instanceof Uint8Array ? parts[0] : new Uint8Array(parts[0]);
      this.name = name;
      this.size = buf.byteLength;
      this._buf = buf;
    }
    async arrayBuffer() {
      return this._buf.buffer.slice(this._buf.byteOffset, this._buf.byteOffset + this._buf.byteLength);
    }
  };
  globalThis.FileList = class FakeFileList {};

  caseSeq += 1;
  await import(`../site/viewer/viewer.js?stageDropCase=${caseSeq}`);
  await new Promise((r) => setTimeout(r, 15));

  async function waitIdle() {
    for (let i = 0; i < 40; i++) {
      await new Promise((r) => setTimeout(r, 10));
      if (win.viewer && win.viewer.status !== "decoding") break;
    }
  }

  return { win, stage, byId, waitIdle };
}

test("Full-stage drop handles file drags without flicker, ignores non-file drags, and guards window drops", async () => {
  const { win, stage, byId, waitIdle } = await bootViewer({ lang: "en" });
  const drop = byId.get("drop");
  const overlay = byId.get("stage-drop-overlay");
  const title = byId.get("stage-drop-title");
  const sub = byId.get("stage-drop-sub");

  // 1. Non-file drag (text selection) must never activate drop state or overlay
  const textEnter = makeDragEvent("dragenter", { types: ["text/plain"] });
  stage.dispatchEvent(textEnter);
  assert.equal(textEnter.defaultPrevented, false);
  assert.equal(drop.classList.contains("over"), false);
  assert.equal(overlay.hidden, true);

  const textOver = makeDragEvent("dragover", { types: ["text/plain"] });
  stage.dispatchEvent(textOver);
  assert.equal(textOver.defaultPrevented, false);
  assert.equal(overlay.hidden, true);

  // 2. Real file drag activates overlay and uses dragDepth to avoid nested-child flicker
  const enter1 = makeDragEvent("dragenter", { types: ["Files"] });
  stage.dispatchEvent(enter1);
  assert.equal(enter1.defaultPrevented, true);
  assert.equal(drop.classList.contains("over"), true);
  assert.equal(overlay.hidden, false);
  assert.equal(title.textContent, "Drop anywhere on the 3D stage");
  assert.ok(sub.textContent.includes(".CATPart"));
  assert.ok(sub.textContent.includes(".CATProduct"));
  assert.ok(sub.textContent.includes(".zip"));

  // Entering nested child (#scene or #gizmo-overlay) increments depth to 2
  stage.dispatchEvent(makeDragEvent("dragenter", { types: ["Files"] }));
  // Leaving parent decrements depth to 1 -> overlay must remain steady (no flicker)
  stage.dispatchEvent(makeDragEvent("dragleave", { types: ["Files"] }));
  assert.equal(drop.classList.contains("over"), true);
  assert.equal(overlay.hidden, false);

  // Leaving stage completely decrements depth to 0 -> hides overlay
  stage.dispatchEvent(makeDragEvent("dragleave", { types: ["Files"] }));
  assert.equal(drop.classList.contains("over"), false);
  assert.equal(overlay.hidden, true);

  // 3. Window blur and dragend reset stuck drag state
  stage.dispatchEvent(makeDragEvent("dragenter", { types: ["Files"] }));
  assert.equal(overlay.hidden, false);
  win.dispatchEvent({ type: "blur" });
  assert.equal(overlay.hidden, true);
  assert.equal(drop.classList.contains("over"), false);

  stage.dispatchEvent(makeDragEvent("dragenter", { types: ["Files"] }));
  assert.equal(overlay.hidden, false);
  win.dispatchEvent({ type: "dragend" });
  assert.equal(overlay.hidden, true);

  // 4. Dropping a file on .stage loads it and hides the overlay
  const partFile = makeFakeFile("Bracket.CATPart", "PART_BYTES");
  stage.dispatchEvent(makeDragEvent("dragenter", { types: ["Files"] }));
  const dropEv = makeDragEvent("drop", { types: ["Files"], files: [partFile] });
  stage.dispatchEvent(dropEv);
  assert.equal(dropEv.defaultPrevented, true);
  assert.equal(overlay.hidden, true);
  assert.equal(drop.classList.contains("over"), false);
  await waitIdle();

  assert.equal(win.viewer.mode, "part");
  assert.equal(win.viewer.status, "loaded");
  assert.equal(win.viewer.fileName, "Bracket.CATPart");

  // 5. Stray drop on window outside .stage prevents navigation and preserves loaded model
  const strayOver = makeDragEvent("dragover", { types: ["Files"] });
  win.dispatchEvent(strayOver);
  assert.equal(strayOver.defaultPrevented, true, "window dragover must prevent default");

  const strayDrop = makeDragEvent("drop", {
    types: ["Files"],
    files: [makeFakeFile("Other.CATPart", "OTHER_BYTES")],
  });
  win.dispatchEvent(strayDrop);
  assert.equal(strayDrop.defaultPrevented, true, "window drop must prevent default");
  await waitIdle();
  assert.equal(win.viewer.fileName, "Bracket.CATPart", "stray window drop must preserve active model");
});

test("Incomplete assembly shows localized missing-part overlay and compact prompt in Spanish and merges stage drops", async () => {
  harness.productDocsByName.clear();
  harness.productDocsByName.set("VALVE_PROD", {
    schema_version: 1,
    product_name: "Valve_Assembly.CATProduct",
    detected_version: "V5R21",
    instances: [
      { instance_name: "Housing.1", part_number: "Housing", placement_status: "placed", transform: [0, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Seal_Ring.1", part_number: "Seal_Ring", placement_status: "placed", transform: [10, 0, 0, 1, 0, 0, 0] },
    ],
  });

  const { win, stage, byId, waitIdle } = await bootViewer({ lang: "es" });
  const overlay = byId.get("stage-drop-overlay");
  const title = byId.get("stage-drop-title");
  const sub = byId.get("stage-drop-sub");
  const prompt = byId.get("drop-compact-prompt");

  // Load incomplete assembly via stage drop
  stage.dispatchEvent(
    makeDragEvent("drop", {
      types: ["Files"],
      files: [
        makeFakeFile("Valve_Assembly.CATProduct", "VALVE_PROD"),
        makeFakeFile("Housing.CATPart", "HOUSING_DATA"),
      ],
    }),
  );
  await waitIdle();

  assert.equal(win.viewer.mode, "assembly");
  assert.equal(win.viewer.assembly.unresolvedInstances, 1);

  // Verify Spanish localized compact missing-part prompt
  assert.equal(prompt.hidden, false);
  assert.ok(prompt.textContent.includes("Falta 1 archivo .CATPart"), prompt.textContent);

  // Dragging over stage shows Spanish missing-part merge copy
  stage.dispatchEvent(makeDragEvent("dragenter", { types: ["Files"] }));
  assert.equal(overlay.hidden, false);
  assert.equal(overlay.classList.contains("has-missing-parts"), true);
  assert.equal(title.textContent, "Suelta para agregar las piezas faltantes a este ensamble");
  assert.ok(sub.textContent.includes("faltantes"));

  // Releasing missing .CATPart onto stage merges it into active catalog
  stage.dispatchEvent(
    makeDragEvent("drop", {
      types: ["Files"],
      files: [makeFakeFile("Seal_Ring.CATPart", "SEAL_DATA")],
    }),
  );
  await waitIdle();

  assert.equal(win.viewer.mode, "assembly");
  assert.equal(win.viewer.assembly.placedInstances, 2);
  assert.equal(win.viewer.assembly.unresolvedInstances, 0);
  assert.equal(prompt.hidden, true);

  // Dragging again after all parts resolved reverts overlay to standard Spanish open-file copy
  stage.dispatchEvent(makeDragEvent("dragenter", { types: ["Files"] }));
  assert.equal(overlay.classList.contains("has-missing-parts"), false);
  assert.equal(title.textContent, "Suelta en cualquier lugar del visor 3D");
  stage.dispatchEvent(makeDragEvent("dragleave", { types: ["Files"] }));
});

test("Curve overlay state does not outlive the part: an assembly opens with it off and disabled", async () => {
  harness.productDocsByName.set("CURVE_PROD", {
    schema_version: 1,
    product_name: "Curve_Assembly.CATProduct",
    detected_version: "V5R21",
    instances: [
      { instance_name: "Housing.1", part_number: "Housing", placement_status: "placed", transform: [0, 0, 0, 1, 0, 0, 0] },
    ],
  });
  const { win, stage, byId, waitIdle } = await bootViewer();
  const toggle = byId.get("curve-toggle");
  const drop = (files) => stage.dispatchEvent(makeDragEvent("drop", { files }));

  harness.curves = [new Float32Array([0, 0, 0, 10, 0, 0])];
  try {
    drop([makeFakeFile("Bracket.CATPart", "PART_BYTES")]);
    await waitIdle();
    toggle.dispatchEvent({ type: "click" });
    assert.equal(byId.get("curve-state").textContent, "1 loop");
    assert.equal(toggle.getAttribute("aria-pressed"), "true");

    drop([
      makeFakeFile("Curve_Assembly.CATProduct", "CURVE_PROD"),
      makeFakeFile("Housing.CATPart", "HOUSING_DATA"),
    ]);
    await waitIdle();
    assert.equal(win.viewer.mode, "assembly");
    assert.equal(byId.get("curve-state").textContent, "0 loops");
    assert.equal(toggle.disabled, true);
    assert.equal(toggle.getAttribute("aria-pressed"), "false");
    assert.equal(win.viewer.curvesVisible, false);
  } finally {
    harness.curves = [];
  }
});
