import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import test from "node:test";
import { AssemblyScene, GeometryPool } from "../site/viewer/assembly_scene.js";
import { VirtualFileCatalog } from "../site/viewer/catalog.js";
import { createMinimalDocument } from "../site/viewer/assembly_ui.js";

const harness = {
  productDocsByName: new Map(),
  decodeExportCalls: 0,
  decodeProductCalls: 0,
  ingestFilesCalls: 0,
  decodeExportOverride: null,
  lastRenderer: null,
};

const PORT_STUB_URL = "test-stub://merge-port";
const THREE_STUB_URL = "test-stub://merge-three";
const INGEST_STUB_URL = "test-stub://merge-ingest";
const REAL_THREE_URL = new URL("../site/viewer/three.module.min.js", import.meta.url).href;
const REAL_INGEST_URL = new URL("../site/viewer/ingest.js", import.meta.url).href;

globalThis.__CARDIS_MERGE_HARNESS__ = harness;

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === "./pkg/port.js" && context.parentURL?.includes("/site/viewer/viewer.js")) {
      return { url: PORT_STUB_URL, shortCircuit: true };
    }
    if (specifier === "./three.module.min.js" && context.parentURL?.includes("/site/viewer/viewer.js")) {
      return { url: THREE_STUB_URL, shortCircuit: true };
    }
    if (specifier === "./ingest.js" && context.parentURL?.includes("/site/viewer/viewer.js")) {
      return { url: INGEST_STUB_URL, shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
  load(url, context, nextLoad) {
    if (url === PORT_STUB_URL) {
      return {
        format: "module",
        shortCircuit: true,
        source: `
          const h = globalThis.__CARDIS_MERGE_HARNESS__;
          export default async function init() {}
          export function decode_export(bytes) {
            h.decodeExportCalls += 1;
            if (typeof h.decodeExportOverride === "function") {
              return h.decodeExportOverride(bytes);
            }
            return {
              vertices: new Float32Array([0, 0, 0, 10, 0, 0, 0, 10, 0]),
              triangles: new Uint32Array([0, 1, 2]),
              curves: [],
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
              globalThis.__CARDIS_MERGE_HARNESS__.lastRenderer = this;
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
    if (url === INGEST_STUB_URL) {
      return {
        format: "module",
        shortCircuit: true,
        source: `
          import * as realIngest from ${JSON.stringify(REAL_INGEST_URL)};
          export * from ${JSON.stringify(REAL_INGEST_URL)};
          export async function ingestFiles(...args) {
            globalThis.__CARDIS_MERGE_HARNESS__.ingestFilesCalls += 1;
            return realIngest.ingestFiles(...args);
          }
        `,
      };
    }
    return nextLoad(url, context);
  },
});

function crc32(bytes) {
  let crc = 0xffffffff;
  for (let i = 0; i < bytes.length; i++) {
    crc ^= bytes[i];
    for (let j = 0; j < 8; j++) {
      crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
    }
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function buildStoredZip(files) {
  const localChunks = [];
  const centralChunks = [];
  let offset = 0;
  for (const { name, bytes } of files) {
    const nameBytes = new TextEncoder().encode(name);
    const data = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    const crc = crc32(data);

    const local = new Uint8Array(30 + nameBytes.length + data.length);
    const lv = new DataView(local.buffer);
    lv.setUint32(0, 0x04034b50, true);
    lv.setUint16(4, 20, true);
    lv.setUint16(8, 0, true);
    lv.setUint32(14, crc, true);
    lv.setUint32(18, data.length, true);
    lv.setUint32(22, data.length, true);
    lv.setUint16(26, nameBytes.length, true);
    local.set(nameBytes, 30);
    local.set(data, 30 + nameBytes.length);
    localChunks.push(local);

    const central = new Uint8Array(46 + nameBytes.length);
    const cv = new DataView(central.buffer);
    cv.setUint32(0, 0x02014b50, true);
    cv.setUint16(4, 20, true);
    cv.setUint16(6, 20, true);
    cv.setUint16(10, 0, true);
    cv.setUint32(16, crc, true);
    cv.setUint32(20, data.length, true);
    cv.setUint32(24, data.length, true);
    cv.setUint16(28, nameBytes.length, true);
    cv.setUint32(42, offset, true);
    central.set(nameBytes, 46);
    centralChunks.push(central);

    offset += local.length;
  }
  const cdSize = centralChunks.reduce((acc, c) => acc + c.length, 0);
  const eocd = new Uint8Array(22);
  const ev = new DataView(eocd.buffer);
  ev.setUint32(0, 0x06054b50, true);
  ev.setUint16(8, files.length, true);
  ev.setUint16(10, files.length, true);
  ev.setUint32(12, cdSize, true);
  ev.setUint32(16, offset, true);

  const total = offset + cdSize + eocd.length;
  const out = new Uint8Array(total);
  let pos = 0;
  for (const chunk of [...localChunks, ...centralChunks, eocd]) {
    out.set(chunk, pos);
    pos += chunk.length;
  }
  return out;
}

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

let caseSeq = 0;

async function bootViewer() {
  const doc = createMinimalDocument();
  const ids = [
    ["div", "drop"],
    ["div", "drop-compact-prompt"],
    ["input", "file-input"],
    ["input", "assembly-folder-input"],
    ["input", "s42-folder-input"],
    ["button", "s42-folder-button"],
    ["p", "assembly-view-note"],
    ["div", "status"],
    ["canvas", "scene"],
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
    ["div", "ingest-warning"],
    ["span", "ingest-warning-text"],
    ["button", "ingest-warning-dismiss"],
    ["button", "section-toggle"],
  ];

  const byId = new Map();
  for (const [tag, id] of ids) {
    const el = doc.createElement(tag);
    el.id = id;
    el.getBoundingClientRect = () => ({ left: 0, top: 0, width: 640, height: 420 });
    el.setPointerCapture = () => {};
    el.releasePointerCapture = () => {};
    doc.body.appendChild(el);
    byId.set(id, el);
  }
  byId.get("assembly-missing-banner").hidden = true;
  byId.get("drop-compact-prompt").hidden = true;
  byId.get("ingest-warning").hidden = true;

  let fileInputClicks = 0;
  let folderInputClicks = 0;
  byId.get("file-input").click = () => { fileInputClicks += 1; };
  byId.get("assembly-folder-input").click = () => { folderInputClicks += 1; };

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
    async dispatchHashChange(hash) {
      win.location.hash = hash;
      win.location.href = `https://cardis.test/viewer/viewer.html${hash}`;
      const listeners = windowListeners.get("hashchange") || [];
      for (const fn of listeners) {
        await fn({ type: "hashchange" });
      }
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
  await import(`../site/viewer/viewer.js?mergeCase=${caseSeq}`);
  await new Promise((r) => setTimeout(r, 15));

  async function selectFiles(files) {
    const input = byId.get("file-input");
    input.files = files;
    input.dispatchEvent({ type: "change", target: input });
    for (let i = 0; i < 40; i++) {
      await new Promise((r) => setTimeout(r, 10));
      if (win.viewer && win.viewer.status !== "decoding") break;
    }
  }

  return {
    win,
    byId,
    selectFiles,
    getFileInputClicks: () => fileInputClicks,
    getFolderInputClicks: () => folderInputClicks,
  };
}

test("Incremental catalog merge resolves single .CATPart, part-only .zip, replaces on new .CATProduct, and preserves part mode", async () => {
  harness.productDocsByName.clear();
  harness.productDocsByName.set("VALVE_PROD", {
    schema_version: 1,
    product_name: "Valve_Assembly.CATProduct",
    detected_version: "V5R21",
    instances: [
      { instance_name: "Housing.1", part_number: "Housing", placement_status: "placed", transform: [0, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Seal_Ring.1", part_number: "Seal_Ring", placement_status: "placed", transform: [10, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Bracket.1", part_number: "Bracket", placement_status: "placed", transform: [20, 0, 0, 1, 0, 0, 0] },
    ],
  });
  harness.productDocsByName.set("OTHER_PROD", {
    schema_version: 1,
    product_name: "Other_Assembly.CATProduct",
    detected_version: "V5R21",
    instances: [
      { instance_name: "Shaft.1", part_number: "Shaft", placement_status: "placed", transform: [0, 0, 0, 1, 0, 0, 0] },
    ],
  });

  const { win, byId, selectFiles, getFileInputClicks, getFolderInputClicks } = await bootViewer();

  // 1. Open incomplete assembly: Valve_Assembly.CATProduct + Housing.CATPart (2 missing)
  await selectFiles([
    makeFakeFile("Valve_Assembly.CATProduct", "VALVE_PROD"),
    makeFakeFile("Housing.CATPart", "HOUSING_DATA"),
  ]);

  assert.equal(win.viewer.mode, "assembly");
  assert.equal(win.viewer.status, "loaded");
  assert.equal(win.viewer.assembly.placedInstances, 1);
  assert.equal(win.viewer.assembly.unresolvedInstances, 2);

  // Verify Missing parts banner, compact drop bar prompt, status message, and Browse button wiring
  const banner = byId.get("assembly-missing-banner");
  assert.equal(banner.hidden, false, "Missing parts banner must be visible");
  assert.ok(banner.textContent.includes("2 missing parts not in catalog"));

  assert.equal(byId.get("drop").classList.contains("has-missing-parts"), true);
  assert.equal(byId.get("drop-compact-prompt").hidden, false);
  assert.ok(byId.get("drop-compact-prompt").textContent.includes("2 missing .CATPart files"));
  assert.ok(byId.get("status").textContent.includes("Drop or browse missing .CATPart files to complete."));

  // Banner buttons & tree Browse button open file/folder pickers
  banner.querySelector(".missing-parts-add-btn").click();
  assert.equal(getFileInputClicks(), 1);
  banner.querySelector(".missing-parts-folder-btn").click();
  assert.equal(getFolderInputClicks(), 1);
  byId.get("assembly-tree-container").querySelector(".inst-browse-btn").click();
  assert.equal(getFileInputClicks(), 2);

  // 2. Drop a single missing .CATPart -> merges into activeCatalog without switching to part mode
  await selectFiles([makeFakeFile("Seal_Ring.CATPart", "SEAL_DATA")]);

  assert.equal(win.viewer.mode, "assembly", "Single missing .CATPart must NOT switch to part mode");
  assert.equal(win.viewer.status, "loaded");
  assert.equal(win.viewer.fileName, "Valve_Assembly.CATProduct");
  assert.equal(win.viewer.assembly.placedInstances, 2);
  assert.equal(win.viewer.assembly.unresolvedInstances, 1);
  assert.equal(banner.hidden, false);
  assert.ok(banner.textContent.includes("1 missing part not in catalog"));
  assert.ok(byId.get("drop-compact-prompt").textContent.includes("1 missing .CATPart file"));

  // 3. Drop a part-only .zip containing Bracket.CATPart -> merges and resolves all parts
  const partZipBytes = buildStoredZip([
    { name: "parts/Bracket.CATPart", bytes: new TextEncoder().encode("BRACKET_DATA") },
  ]);
  await selectFiles([makeFakeFile("missing-parts.zip", partZipBytes)]);

  assert.equal(win.viewer.mode, "assembly");
  assert.equal(win.viewer.status, "loaded");
  assert.equal(win.viewer.assembly.placedInstances, 3);
  assert.equal(win.viewer.assembly.unresolvedInstances, 0);
  assert.equal(banner.hidden, true, "Missing parts banner must hide once all parts resolve");
  assert.equal(byId.get("drop").classList.contains("has-missing-parts"), false, "Drop bar must revert once resolved");
  assert.equal(byId.get("drop-compact-prompt").hidden, true);

  // 4. With 0 unresolved instances, dropping a single .CATPart enters part mode as before
  await selectFiles([makeFakeFile("Standalone.CATPart", "STANDALONE_DATA")]);
  assert.equal(win.viewer.mode, "part", "Single .CATPart with 0 unresolved instances must enter part mode");
  assert.equal(win.viewer.fileName, "Standalone.CATPart");

  // 5. Re-open incomplete Valve_Assembly, then drop a brand-new .CATProduct -> replaces activeCatalog cleanly
  await selectFiles([makeFakeFile("Valve_Assembly.CATProduct", "VALVE_PROD")]);
  assert.equal(win.viewer.mode, "assembly");
  assert.equal(win.viewer.assembly.unresolvedInstances, 3);
  assert.ok(byId.get("status").textContent.includes("drop or browse missing .CATPart files"));

  await selectFiles([
    makeFakeFile("Other_Assembly.CATProduct", "OTHER_PROD"),
    makeFakeFile("Shaft.CATPart", "SHAFT_DATA"),
  ]);
  assert.equal(win.viewer.mode, "assembly");
  assert.equal(win.viewer.fileName, "Other_Assembly.CATProduct");
  assert.equal(win.viewer.assembly.totalInstances, 1);
  assert.equal(win.viewer.assembly.placedInstances, 1);
  assert.equal(win.viewer.assembly.unresolvedInstances, 0);
  assert.equal(banner.hidden, true);
});

test("Corrupt added file preserves open incomplete assembly scene and allows subsequent valid merge", async () => {
  harness.productDocsByName.clear();
  harness.productDocsByName.set("VALVE_PROD", {
    schema_version: 1,
    product_name: "Valve_Assembly.CATProduct",
    detected_version: "V5R21",
    instances: [
      { instance_name: "Housing.1", part_number: "Housing", placement_status: "placed", transform: [0, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Seal_Ring.1", part_number: "Seal_Ring", placement_status: "placed", transform: [10, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Bracket.1", part_number: "Bracket", placement_status: "placed", transform: [20, 0, 0, 1, 0, 0, 0] },
    ],
  });

  const { win, byId, selectFiles } = await bootViewer();

  // Open incomplete assembly: 1 placed, 2 unresolved
  await selectFiles([
    makeFakeFile("Valve_Assembly.CATProduct", "VALVE_PROD"),
    makeFakeFile("Housing.CATPart", "HOUSING_DATA"),
  ]);

  assert.equal(win.viewer.mode, "assembly");
  assert.equal(win.viewer.status, "loaded");
  assert.equal(win.viewer.assembly.placedInstances, 1);
  assert.equal(win.viewer.assembly.unresolvedInstances, 2);
  assert.equal(byId.get("scene").hidden, false);

  // 1. Add a corrupt .zip file -> must NOT clear the open scene
  await selectFiles([makeFakeFile("corrupt.zip", new Uint8Array([0x50, 0x4b, 0x03, 0x04, 0xff, 0x00, 0x01]))]);

  assert.equal(win.viewer.mode, "assembly", "Corrupt .zip must not leave assembly mode");
  assert.equal(win.viewer.status, "loaded", "Corrupt .zip must keep open assembly loaded");
  assert.equal(win.viewer.fileName, "Valve_Assembly.CATProduct");
  assert.equal(win.viewer.assembly.placedInstances, 1);
  assert.equal(win.viewer.assembly.unresolvedInstances, 2);
  assert.equal(byId.get("scene").hidden, false, "Canvas must remain visible");
  assert.equal(byId.get("assembly-missing-banner").hidden, false, "Missing parts banner must remain visible");
  assert.equal(byId.get("drop").classList.contains("has-missing-parts"), true);
  assert.equal(byId.get("error-panel").hidden, false, "Error panel should report the corrupt file");
  assert.ok(byId.get("status").textContent.includes("open assembly unchanged"));

  // 2. Add a corrupt .CATProduct file -> must NOT clear the open scene
  await selectFiles([makeFakeFile("Broken.CATProduct", "NOT_A_VALID_PRODUCT")]);

  assert.equal(win.viewer.mode, "assembly", "Corrupt .CATProduct must not leave assembly mode");
  assert.equal(win.viewer.status, "loaded", "Corrupt .CATProduct must keep open assembly loaded");
  assert.equal(win.viewer.fileName, "Valve_Assembly.CATProduct");
  assert.equal(win.viewer.assembly.placedInstances, 1);
  assert.equal(win.viewer.assembly.unresolvedInstances, 2);
  assert.equal(byId.get("scene").hidden, false);
  assert.equal(byId.get("error-panel").hidden, false);

  // 3. Subsequent valid missing .CATPart still merges into preserved activeCatalog and clears error
  await selectFiles([makeFakeFile("Seal_Ring.CATPart", "SEAL_DATA")]);

  assert.equal(win.viewer.mode, "assembly");
  assert.equal(win.viewer.status, "loaded");
  assert.equal(win.viewer.fileName, "Valve_Assembly.CATProduct");
  assert.equal(win.viewer.assembly.placedInstances, 2);
  assert.equal(win.viewer.assembly.unresolvedInstances, 1);
  assert.equal(byId.get("error-panel").hidden, true, "Error panel must clear on successful merge");
});

test("loadFromUrls opens a remote .CATPart in part mode instead of merging into an open incomplete assembly", async () => {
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

  const { win, selectFiles } = await bootViewer();

  // Open incomplete assembly where Seal_Ring is missing
  await selectFiles([
    makeFakeFile("Valve_Assembly.CATProduct", "VALVE_PROD"),
    makeFakeFile("Housing.CATPart", "HOUSING_DATA"),
  ]);
  assert.equal(win.viewer.mode, "assembly");
  assert.equal(win.viewer.assembly.unresolvedInstances, 1);

  const originalFetch = globalThis.fetch;
  try {
    const remoteBytes = new TextEncoder().encode("REMOTE_SEAL_DATA");
    globalThis.fetch = async (url) => {
      assert.equal(String(url), "https://example.com/models/Seal_Ring.CATPart");
      return new Response(remoteBytes, {
        status: 200,
        headers: { "content-length": String(remoteBytes.byteLength) },
      });
    };

    await win.dispatchHashChange("#model=https%3A%2F%2Fexample.com%2Fmodels%2FSeal_Ring.CATPart");

    assert.equal(win.viewer.mode, "part", "Remote .CATPart must open in part mode, not merge into open assembly");
    assert.equal(win.viewer.status, "loaded");
    assert.equal(win.viewer.fileName, "Seal_Ring.CATPart");
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("Incremental drops invoke decode_export only for newly matched parts (K=10, 50, 200) and short-circuit zero-match drops", async () => {
  const originalPoolDispose = GeometryPool.prototype.dispose;
  let poolDisposeCalls = 0;
  GeometryPool.prototype.dispose = function patchedDispose(...args) {
    poolDisposeCalls += 1;
    return originalPoolDispose.apply(this, args);
  };

  try {
    for (const K of [10, 50, 200]) {
      harness.productDocsByName.clear();
      harness.decodeExportOverride = null;

      const instances = [];
      const initialFiles = [makeFakeFile(`Assembly_${K}.CATProduct`, `PROD_${K}`)];
      for (let i = 0; i < K; i += 1) {
        const pn = `Part_${i}`;
        instances.push({
          instance_name: `${pn}.1`,
          part_number: pn,
          placement_status: "placed",
          transform: [i * 15, 0, 0, 1, 0, 0, 0],
        });
        initialFiles.push(makeFakeFile(`${pn}.CATPart`, `DATA_${i}`));
      }
      instances.push({
        instance_name: "Missing_Target.1",
        part_number: "Missing_Target",
        placement_status: "placed",
        transform: [K * 15, 20, 0, 1, 0, 0, 0],
      });
      instances.push({
        instance_name: "Missing_Second.1",
        part_number: "Missing_Second",
        placement_status: "placed",
        transform: [(K + 1) * 15, 20, 0, 1, 0, 0, 0],
      });

      harness.productDocsByName.set(`PROD_${K}`, {
        schema_version: 1,
        product_name: `Assembly_${K}.CATProduct`,
        detected_version: "V5R21",
        instances,
      });

      const { win, byId, selectFiles } = await bootViewer();
      await selectFiles(initialFiles);

      assert.equal(win.viewer.mode, "assembly");
      assert.equal(win.viewer.assembly.placedInstances, K);
      assert.equal(win.viewer.assembly.unresolvedInstances, 2);

      // 1. Non-matching drop: 0 decode_export, 0 decode_product_structure, 0 GeometryPool.dispose, 1 ingestFiles
      harness.decodeExportCalls = 0;
      harness.decodeProductCalls = 0;
      harness.ingestFilesCalls = 0;
      poolDisposeCalls = 0;

      await selectFiles([makeFakeFile("Unrelated_Part.CATPart", "UNRELATED")]);

      assert.equal(harness.decodeExportCalls, 0, `K=${K}: non-matching drop must invoke decode_export 0 times`);
      assert.equal(harness.decodeProductCalls, 0, `K=${K}: non-matching drop must invoke decode_product_structure 0 times`);
      assert.equal(poolDisposeCalls, 0, `K=${K}: non-matching drop must invoke GeometryPool.dispose 0 times`);
      assert.equal(harness.ingestFilesCalls, 1, `K=${K}: non-matching drop must invoke ingestFiles 1 time`);
      assert.equal(byId.get("ingest-warning").hidden, false);
      assert.ok(
        byId.get("ingest-warning-text").textContent.includes("The added files did not supply any missing part."),
      );
      assert.equal(win.viewer.assembly.placedInstances, K);
      assert.equal(win.viewer.assembly.unresolvedInstances, 2);

      // 2. Single matching drop: 1 decode_export, 0 decode_product_structure, 0 GeometryPool.dispose, 1 ingestFiles
      harness.decodeExportCalls = 0;
      harness.decodeProductCalls = 0;
      harness.ingestFilesCalls = 0;
      poolDisposeCalls = 0;

      await selectFiles([makeFakeFile("Missing_Target.CATPart", "TARGET_DATA")]);

      assert.equal(harness.decodeExportCalls, 1, `K=${K}: 1-part matching drop must invoke decode_export 1 time`);
      assert.equal(harness.decodeProductCalls, 0, `K=${K}: 1-part matching drop must invoke decode_product_structure 0 times`);
      assert.equal(poolDisposeCalls, 0, `K=${K}: 1-part matching drop must invoke GeometryPool.dispose 0 times`);
      assert.equal(harness.ingestFilesCalls, 1, `K=${K}: 1-part matching drop must invoke ingestFiles 1 time`);
      assert.equal(win.viewer.assembly.placedInstances, K + 1);
      assert.equal(win.viewer.assembly.unresolvedInstances, 1);
      assert.equal(byId.get("ingest-warning").hidden, true);
    }
  } finally {
    GeometryPool.prototype.dispose = originalPoolDispose;
  }
});

test("Corrupt matching .CATPart marks only its instances undecodable without disposing GeometryPool, and valid replacement resolves them", async () => {
  const originalPoolDispose = GeometryPool.prototype.dispose;
  let poolDisposeCalls = 0;
  GeometryPool.prototype.dispose = function patchedDispose(...args) {
    poolDisposeCalls += 1;
    return originalPoolDispose.apply(this, args);
  };

  harness.productDocsByName.clear();
  harness.productDocsByName.set("CORRUPT_REPLACE_PROD", {
    schema_version: 1,
    product_name: "Valve.CATProduct",
    detected_version: "V5R21",
    instances: [
      { instance_name: "Housing.1", part_number: "Housing", placement_status: "placed", transform: [0, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Seal.1", part_number: "Seal", placement_status: "placed", transform: [30, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Seal.2", part_number: "Seal", placement_status: "identity", transform: null },
    ],
  });

  try {
    harness.decodeExportOverride = (bytes) => {
      const text = new TextDecoder().decode(bytes);
      if (text === "CORRUPT_SEAL") {
        throw { error_class: "corrupt-part", detail: "truncated B-Rep stream" };
      }
      return {
        vertices: new Float32Array([0, 0, 0, 10, 0, 0, 0, 10, 0]),
        triangles: new Uint32Array([0, 1, 2]),
        curves: [],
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
    };

    const { win, selectFiles } = await bootViewer();
    await selectFiles([
      makeFakeFile("Valve.CATProduct", "CORRUPT_REPLACE_PROD"),
      makeFakeFile("Housing.CATPart", "VALID_HOUSING"),
    ]);

    assert.equal(win.viewer.assembly.placedInstances, 1);
    assert.equal(win.viewer.assembly.unresolvedInstances, 2);
    assert.equal(win.viewer.assembly.undecodableInstances, 0);

    // Drop corrupt Seal.CATPart -> transitions only Seal.1 and Seal.2 to undecodable
    harness.decodeExportCalls = 0;
    harness.decodeProductCalls = 0;
    poolDisposeCalls = 0;

    await selectFiles([makeFakeFile("Seal.CATPart", "CORRUPT_SEAL")]);

    assert.equal(harness.decodeExportCalls, 1);
    assert.equal(harness.decodeProductCalls, 0);
    assert.equal(poolDisposeCalls, 0);
    assert.equal(win.viewer.assembly.placedInstances, 1);
    assert.equal(win.viewer.assembly.unresolvedInstances, 0);
    assert.equal(win.viewer.assembly.undecodableInstances, 2);
    const seal1Failed = win.viewer.assembly.instances.find((i) => i.instanceName === "Seal.1");
    assert.equal(seal1Failed.placementStatus, "undecodable");
    assert.ok(String(seal1Failed.classificationDetail).includes("corrupt-part: truncated B-Rep stream"));

    // Drop valid Seal.CATPart replacement -> resolves both Seal.1 (placed) and Seal.2 (identity)
    harness.decodeExportCalls = 0;
    harness.decodeProductCalls = 0;
    poolDisposeCalls = 0;

    await selectFiles([makeFakeFile("Seal.CATPart", "VALID_SEAL")]);

    assert.equal(harness.decodeExportCalls, 1);
    assert.equal(harness.decodeProductCalls, 0);
    assert.equal(poolDisposeCalls, 0);
    assert.equal(win.viewer.assembly.placedInstances, 2);
    assert.equal(win.viewer.assembly.identityInstances, 1);
    assert.equal(win.viewer.assembly.unresolvedInstances, 0);
    assert.equal(win.viewer.assembly.undecodableInstances, 0);
    assert.equal(win.viewer.assembly.uniqueGeometries, 2);
  } finally {
    harness.decodeExportOverride = null;
    GeometryPool.prototype.dispose = originalPoolDispose;
  }
});

test("Incremental resolution inherits active display settings, matches full-load bounds, and disposes orphaned geometry on cancellation", async () => {
  const doc = {
    schema_version: 1,
    product_name: "BoundsTest.CATProduct",
    detected_version: "V5R21",
    instances: [
      { instance_name: "Base.1", part_number: "Base", placement_status: "placed", transform: [0, 0, 0, 1, 0, 0, 0] },
      { instance_name: "Arm.1", part_number: "Arm", placement_status: "placed", transform: [50, 20, 10, 1, 0, 0, 0] },
      { instance_name: "Cap.1", part_number: "Cap", placement_status: "identity", transform: null },
    ],
  };

  const makeDecodedPart = () => ({
    vertices: new Float32Array([0, 0, 0, 10, 0, 0, 0, 10, 0, 0, 0, 10]),
    triangles: new Uint32Array([0, 1, 2, 0, 1, 3]),
    curves: [new Float32Array([0, 0, 0, 10, 0, 0])],
    summary: { vertex_count: 4, triangle_count: 2 },
  });

  // 1. Clean full load baseline
  const fullCatalog = new VirtualFileCatalog();
  fullCatalog.register({ name: "Base.CATPart", bytes: new Uint8Array([1]) });
  fullCatalog.register({ name: "Arm.CATPart", bytes: new Uint8Array([2]) });
  fullCatalog.register({ name: "Cap.CATPart", bytes: new Uint8Array([3]) });

  const fullScene = new AssemblyScene(null, { edgeSliceBudgetMs: 50 });
  const fullCounts = await fullScene.loadAssembly(doc, fullCatalog, {
    decodeExport: makeDecodedPart,
    autoFrame: false,
  });
  const fullSphere = fullScene.computeBoundingSphere("world");

  // 2. Incremental load with wireframe, curves, edges, and exploded offset enabled
  const incCatalog = new VirtualFileCatalog();
  incCatalog.register({ name: "Base.CATPart", bytes: new Uint8Array([1]) });

  const incScene = new AssemblyScene(null, { edgeSliceBudgetMs: 50 });
  await incScene.loadAssembly(doc, incCatalog, {
    decodeExport: makeDecodedPart,
    autoFrame: false,
  });
  const baseGeomRef = incScene.geometryPool.get("Base").geometry;

  // Enable display states before incremental merge
  incScene.setWireframe(true);
  incScene.setCurvesVisible(true);
  incScene.setEdges(true);

  incCatalog.register({ name: "Arm.CATPart", bytes: new Uint8Array([2]) });
  incCatalog.register({ name: "Cap.CATPart", bytes: new Uint8Array([3]) });

  let decodeCalls = 0;
  const incCounts = await incScene.resolveIncrementalParts(doc, incCatalog, {
    partNumbers: ["Arm", "Cap"],
    decodeExport: () => {
      decodeCalls += 1;
      return makeDecodedPart();
    },
  });

  assert.equal(decodeCalls, 2);
  assert.strictEqual(incScene.geometryPool.get("Base").geometry, baseGeomRef, "Existing GeometryPool entry must be reused");
  assert.equal(incCounts.placedInstances, fullCounts.placedInstances);
  assert.equal(incCounts.identityInstances, fullCounts.identityInstances);
  assert.equal(incCounts.unresolvedInstances, fullCounts.unresolvedInstances);
  assert.equal(incCounts.undecodableInstances, fullCounts.undecodableInstances);
  assert.equal(incCounts.uniqueGeometries, fullCounts.uniqueGeometries);

  const incSphere = incScene.computeBoundingSphere("world");
  assert.ok(Math.abs(incSphere.radius - fullSphere.radius) < 1e-5, "Aggregate bounding sphere radius must match full load");
  assert.ok(incSphere.center.distanceTo(fullSphere.center) < 1e-5, "Aggregate bounding sphere center must match full load");

  // Verify wireframe, curves visibility, and lazy crease-edge scheduling on newly attached meshes
  const armInst = incScene.getInstance("Arm.1");
  const armMesh = armInst.children.find((c) => c.isMesh);
  const armCurves = armInst.children.find((c) => c.name === "Arm.1__curves");
  assert.equal(armMesh.material.wireframe, true, "Newly attached mesh must inherit wireframe=true");
  assert.equal(armCurves.visible, true, "Newly attached curves must inherit curvesVisible=true");

  // Let lazy crease-edge scheduler tick
  await new Promise((r) => setTimeout(r, 30));
  const armEdges = armInst.children.find((c) => c.name === "Arm.1__edges");
  assert.ok(armEdges, "Lazy crease-edge overlay must be built for newly attached part");
  assert.equal(armEdges.visible, true);

  // Verify exploded offset is applied to newly attached parts
  const explodeScene = new AssemblyScene(null, { edgeSliceBudgetMs: 50 });
  const expCatalog = new VirtualFileCatalog();
  expCatalog.register({ name: "Base.CATPart", bytes: new Uint8Array([1]) });
  await explodeScene.loadAssembly(doc, expCatalog, { decodeExport: makeDecodedPart, autoFrame: false });
  explodeScene.setExplodedScale(1.0);
  expCatalog.register({ name: "Arm.CATPart", bytes: new Uint8Array([2]) });
  await explodeScene.resolveIncrementalParts(doc, expCatalog, {
    partNumbers: ["Arm"],
    decodeExport: makeDecodedPart,
  });
  const expArm = explodeScene.getInstance("Arm.1");
  assert.ok(
    !expArm.matrix.equals(expArm.userData.originalMatrix),
    "Newly resolved instance must inherit active explodedScale displacement",
  );

  // 3. Stale-load cancellation disposes orphaned newly built geometry without mutating pool/scene
  const cancelScene = new AssemblyScene(null, { edgeSliceBudgetMs: 50 });
  const cancelCatalog = new VirtualFileCatalog();
  cancelCatalog.register({ name: "Base.CATPart", bytes: new Uint8Array([1]) });
  await cancelScene.loadAssembly(doc, cancelCatalog, { decodeExport: makeDecodedPart, autoFrame: false });

  let cancelled = false;
  let orphanedDisposed = 0;
  cancelCatalog.register({ name: "Arm.CATPart", bytes: new Uint8Array([2]) });
  cancelCatalog.register({ name: "Cap.CATPart", bytes: new Uint8Array([3]) });

  // Override Cap's getBytes to trigger cancellation after Arm has already been decoded
  const capEntry = cancelCatalog.resolvePart("Cap");
  const origGetBytes = capEntry.getBytes.bind(capEntry);
  capEntry.getBytes = async () => {
    cancelled = true;
    return origGetBytes();
  };

  const origBuildDispose = cancelScene._disposeStagedGeometry.bind(cancelScene);
  cancelScene._disposeStagedGeometry = (item) => {
    orphanedDisposed += 1;
    return origBuildDispose(item);
  };

  const cancelRes = await cancelScene.resolveIncrementalParts(doc, cancelCatalog, {
    partNumbers: ["Arm", "Cap"],
    decodeExport: makeDecodedPart,
    isCancelled: () => cancelled,
  });

  assert.equal(cancelRes.cancelled, true);
  assert.equal(orphanedDisposed, 1, "Orphaned newly built geometry must be disposed on cancellation");
  assert.equal(cancelScene.geometryPool.has("Arm"), false, "Cancelled drop must not mutate GeometryPool");
  assert.equal(cancelScene.getInstance("Arm.1").userData.placementStatus, "unresolved");

  // 4. End-to-end viewer.js test for active flat shading, wireframe, curves, and section clipping planes
  harness.productDocsByName.clear();
  harness.productDocsByName.set("DISPLAY_PROD", doc);
  harness.decodeExportOverride = makeDecodedPart;
  try {
    const { win, byId, selectFiles } = await bootViewer();
    await selectFiles([
      makeFakeFile("BoundsTest.CATProduct", "DISPLAY_PROD"),
      makeFakeFile("Base.CATPart", "BASE"),
    ]);

    // Toggle wireframe, flat shading, curves, and section plane ON before incremental drop
    byId.get("wire-toggle").click();
    byId.get("shading-toggle").click();
    byId.get("curve-toggle").click();
    byId.get("section-toggle").click();

    assert.equal(win.viewer.wireframe, true);
    assert.equal(win.viewer.curvesVisible, true);
    assert.ok(harness.lastRenderer.clippingPlanes.length > 0, "Section clipping planes must be active");
    const planesBefore = harness.lastRenderer.clippingPlanes[0].constant;

    harness.decodeExportCalls = 0;
    harness.decodeProductCalls = 0;
    await selectFiles([
      makeFakeFile("Arm.CATPart", "ARM"),
      makeFakeFile("Cap.CATPart", "CAP"),
    ]);

    assert.equal(harness.decodeExportCalls, 2);
    assert.equal(harness.decodeProductCalls, 0);
    assert.equal(win.viewer.assembly.placedInstances, 2);
    assert.equal(win.viewer.assembly.identityInstances, 1);
    assert.equal(win.viewer.assembly.unresolvedInstances, 0);
    assert.ok(harness.lastRenderer.clippingPlanes.length > 0, "Section clipping planes must remain active after incremental merge");
    assert.notEqual(
      harness.lastRenderer.clippingPlanes[0].constant,
      planesBefore,
      "Section clipping plane must recompute against updated aggregate bounds",
    );
  } finally {
    harness.decodeExportOverride = null;
  }

  fullScene.dispose();
  incScene.dispose();
  explodeScene.dispose();
  cancelScene.dispose();
});

const TWO_PARTS = [
  { instance_name: "Housing.1", part_number: "Housing", placement_status: "placed", transform: [0, 0, 0, 1, 0, 0, 0] },
  { instance_name: "Seal_Ring.1", part_number: "Seal_Ring", placement_status: "placed", transform: [10, 0, 0, 1, 0, 0, 0] },
];

test("Adding a missing part while another is isolated leaves every resolved part visible", async () => {
  harness.productDocsByName.clear();
  harness.productDocsByName.set("ISO_PROD", {
    schema_version: 1,
    product_name: "Iso.CATProduct",
    detected_version: "V5R21",
    instances: TWO_PARTS,
  });
  const scenes = new Set();
  const originalAdd = AssemblyScene.prototype.addInstance;
  AssemblyScene.prototype.addInstance = function capture(...args) {
    scenes.add(this);
    return originalAdd.apply(this, args);
  };
  try {
    const { win, byId, selectFiles } = await bootViewer();
    await selectFiles([makeFakeFile("Iso.CATProduct", "ISO_PROD"), makeFakeFile("Housing.CATPart", "HOUSING_DATA")]);
    byId.get("assembly-tree-container").querySelector(".inst-isolate-btn").click();
    const [scene] = scenes;
    assert.equal(scene.isolatedInstanceId, "Housing.1");

    await selectFiles([makeFakeFile("Seal_Ring.CATPart", "SEAL_DATA")]);

    assert.equal(win.viewer.assembly.placedInstances, 2);
    assert.equal(scene.isolatedInstanceId, null);
    assert.equal(scene.instances.get("Housing.1").visible, true);
    assert.equal(scene.instances.get("Seal_Ring.1").visible, true);
  } finally {
    AssemblyScene.prototype.addInstance = originalAdd;
  }
});

test("An unrelated part opens when the assembly has an undecodable placement but no missing part", async () => {
  harness.productDocsByName.clear();
  harness.productDocsByName.set("UNDEC_PROD", {
    schema_version: 1,
    product_name: "Undec.CATProduct",
    detected_version: "V5R21",
    instances: [TWO_PARTS[0], { ...TWO_PARTS[1], placement_status: "undecodable", transform: null }],
  });
  const { win, selectFiles } = await bootViewer();
  await selectFiles([
    makeFakeFile("Undec.CATProduct", "UNDEC_PROD"),
    makeFakeFile("Housing.CATPart", "HOUSING_DATA"),
    makeFakeFile("Seal_Ring.CATPart", "SEAL_DATA"),
  ]);
  assert.equal(win.viewer.assembly.unresolvedInstances, 0);
  assert.equal(win.viewer.assembly.undecodableInstances, 1);

  await selectFiles([makeFakeFile("Other.CATPart", "OTHER_DATA")]);

  assert.equal(win.viewer.mode, "part");
  assert.equal(win.viewer.fileName, "Other.CATPart");
});

test("An unrelated part still opens when the browser has emptied the file list", async () => {
  harness.productDocsByName.clear();
  harness.productDocsByName.set("UNDEC_PROD", {
    schema_version: 1,
    product_name: "Undec.CATProduct",
    detected_version: "V5R21",
    instances: [TWO_PARTS[0], { ...TWO_PARTS[1], placement_status: "undecodable", transform: null }],
  });
  const { win, byId, selectFiles } = await bootViewer();
  await selectFiles([
    makeFakeFile("Undec.CATProduct", "UNDEC_PROD"),
    makeFakeFile("Housing.CATPart", "HOUSING_DATA"),
    makeFakeFile("Seal_Ring.CATPart", "SEAL_DATA"),
  ]);

  const files = [makeFakeFile("Other.CATPart", "OTHER_DATA")];
  const input = byId.get("file-input");
  input.files = files;
  input.dispatchEvent({ type: "change", target: input });
  // `input.value = ""` empties the live list in a browser.
  files.length = 0;
  for (let i = 0; i < 40; i++) {
    await new Promise((r) => setTimeout(r, 10));
    if (win.viewer.status !== "decoding") break;
  }

  assert.equal(win.viewer.mode, "part");
  assert.equal(win.viewer.fileName, "Other.CATPart");
});
