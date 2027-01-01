/* Test Suite for VirtualFileCatalog & Ingestion Coordinator (Phase 6, Ticket P3-V3)
   Design Authority: docs/specs/phase6-assembly-viewer-spec.md §4.1, §4.2, §4.3, §8
   Pure ES module, zero npm dependencies. Run via: node tests/test_viewer_catalog.mjs
*/

import assert from "node:assert/strict";
import zlib from "node:zlib";
import {
  VirtualFileCatalog,
  CatalogEntry,
  normalizePath,
  extractFilename,
  extractStem,
  extractExtension,
  STATUS_RESOLVED,
  STATUS_UNRESOLVED,
} from "../site/viewer/catalog.js";
import {
  DEFAULT_ZIP_LIMITS,
  ZipLimitError,
  isZipSignature,
  isZipFile,
  decompressDeflateRaw,
  unpackZip,
  selectRootProduct,
  ingestFiles,
  traverseFileSystemEntry,
  scanDataTransfer,
  scanFileInput,
} from "../site/viewer/ingest.js";

// Helper: In-memory ZIP builder for testing zero-npm unpacker
function createSyntheticZip(entries) {
  const localHeaders = [];
  const cdHeaders = [];
  let offset = 0;

  // CRC32 table
  const table = new Uint32Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let k = 0; k < 8; k++) {
      c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    }
    table[i] = c;
  }

  for (const entry of entries) {
    const raw = Buffer.isBuffer(entry.content)
      ? entry.content
      : Buffer.from(entry.content || "");
    const method = entry.method !== undefined ? entry.method : 8;
    const compressed = method === 8 ? zlib.deflateRawSync(raw) : raw;
    const nameBuf = Buffer.from(entry.path, "utf-8");

    let crc = 0 ^ -1;
    for (let i = 0; i < raw.length; i++) {
      crc = (crc >>> 8) ^ table[(crc ^ raw[i]) & 0xff];
    }
    crc = (crc ^ -1) >>> 0;

    // Local Header (30 bytes + name length)
    const locHdr = Buffer.alloc(30 + nameBuf.length);
    locHdr.writeUInt32LE(0x04034b50, 0); // signature
    locHdr.writeUInt16LE(20, 4); // version needed
    locHdr.writeUInt16LE(0, 6); // flags
    locHdr.writeUInt16LE(method, 8); // compression method
    locHdr.writeUInt16LE(0, 10); // mod time
    locHdr.writeUInt16LE(0, 12); // mod date
    locHdr.writeUInt32LE(crc, 14); // crc32
    locHdr.writeUInt32LE(compressed.length, 18); // comp size
    locHdr.writeUInt32LE(raw.length, 22); // uncomp size
    locHdr.writeUInt16LE(nameBuf.length, 26); // name length
    locHdr.writeUInt16LE(0, 28); // extra length
    nameBuf.copy(locHdr, 30);

    const locOffset = offset;
    localHeaders.push(locHdr, compressed);
    offset += locHdr.length + compressed.length;

    // Central Directory Header (46 bytes + name length)
    const cdHdr = Buffer.alloc(46 + nameBuf.length);
    cdHdr.writeUInt32LE(0x02014b50, 0); // signature
    cdHdr.writeUInt16LE(20, 4); // version made by
    cdHdr.writeUInt16LE(20, 6); // version needed
    cdHdr.writeUInt16LE(0, 8); // flags
    cdHdr.writeUInt16LE(method, 10); // method
    cdHdr.writeUInt16LE(0, 12); // mod time
    cdHdr.writeUInt16LE(0, 14); // mod date
    cdHdr.writeUInt32LE(crc, 16); // crc32
    cdHdr.writeUInt32LE(compressed.length, 20); // comp size
    cdHdr.writeUInt32LE(raw.length, 24); // uncomp size
    cdHdr.writeUInt16LE(nameBuf.length, 28); // name len
    cdHdr.writeUInt16LE(0, 30); // extra len
    cdHdr.writeUInt16LE(0, 32); // comment len
    cdHdr.writeUInt16LE(0, 34); // disk number
    cdHdr.writeUInt16LE(0, 36); // internal attr
    cdHdr.writeUInt32LE(0, 38); // external attr
    cdHdr.writeUInt32LE(locOffset, 42); // relative offset of local header
    nameBuf.copy(cdHdr, 46);

    cdHeaders.push(cdHdr);
  }

  const cdOffset = offset;
  const cdBuf = Buffer.concat(cdHeaders);
  const cdSize = cdBuf.length;

  // End of Central Directory Record (22 bytes)
  const eocd = Buffer.alloc(22);
  eocd.writeUInt32LE(0x06054b50, 0); // EOCD signature
  eocd.writeUInt16LE(0, 4); // disk number
  eocd.writeUInt16LE(0, 6); // disk with CD
  eocd.writeUInt16LE(entries.length, 8); // entries on disk
  eocd.writeUInt16LE(entries.length, 10); // total entries
  eocd.writeUInt32LE(cdSize, 12); // CD size
  eocd.writeUInt32LE(cdOffset, 16); // CD offset
  eocd.writeUInt16LE(0, 20); // comment length

  return Buffer.concat([...localHeaders, cdBuf, eocd]);
}

// Test Runner
const tests = [];
function test(name, fn) {
  tests.push({ name, fn });
}

/* -------------------------------------------------------------------------- */
/* Test 1: Path normalization and stem/extension extraction                   */
/* -------------------------------------------------------------------------- */
test("normalizePath, extractFilename, extractStem, extractExtension", () => {
  // normalizePath
  assert.equal(normalizePath(""), "");
  assert.equal(normalizePath(null), "");
  assert.equal(normalizePath("sub\\dir\\part.CATPart"), "sub/dir/part.CATPart");
  assert.equal(normalizePath("./models/part.CATPart"), "models/part.CATPart");
  assert.equal(normalizePath("/root//sub///file.CATPart"), "root/sub/file.CATPart");

  // extractFilename
  assert.equal(extractFilename("part.CATPart"), "part.CATPart");
  assert.equal(extractFilename("a/b/c/part.CATPart"), "part.CATPart");
  assert.equal(extractFilename(""), "");

  // extractStem
  assert.equal(extractStem("ac1.CATPart"), "ac1");
  assert.equal(extractStem("AC1.CATPART"), "AC1");
  assert.equal(extractStem("Root.CATProduct"), "Root");
  assert.equal(extractStem("assembly.catproduct"), "assembly");
  assert.equal(extractStem("Part11.1.CATPart"), "Part11.1");
  assert.equal(extractStem("lower_teeth_blend.CATPart"), "lower_teeth_blend");
  assert.equal(extractStem("no_ext"), "no_ext");

  // extractExtension
  assert.equal(extractExtension("part.CATPart"), ".catpart");
  assert.equal(extractExtension("sub/prod.CATProduct"), ".catproduct");
  assert.equal(extractExtension("ARCHIVE.ZIP"), ".zip");
  assert.equal(extractExtension("noextension"), "");
});

/* -------------------------------------------------------------------------- */
/* Test 2: VirtualFileCatalog 248/382 Same-Repo Stem-Join Resolution          */
/* -------------------------------------------------------------------------- */
test("VirtualFileCatalog exact and case-insensitive stem matching", () => {
  const catalog = new VirtualFileCatalog();

  // Register synthetic parts and products
  catalog.register({
    name: "ac1.CATPart",
    path: "models/ac1.CATPart",
    bytes: new Uint8Array([1, 2, 3]),
  });
  catalog.register({
    name: "AC2.CATPart",
    path: "parts/AC2.CATPart",
    bytes: new Uint8Array([4, 5, 6]),
  });
  catalog.register({
    name: "Part11.1.CATPart",
    path: "sub/Part11.1.CATPart",
    bytes: new Uint8Array([7, 8]),
  });
  catalog.register({
    name: "lower_teeth_blend.CATPart",
    path: "lower_teeth_blend.CATPart",
    bytes: new Uint8Array([9]),
  });
  catalog.register({
    name: "EngineAssembly.CATProduct",
    path: "EngineAssembly.CATProduct",
    bytes: new Uint8Array([10, 11]),
  });

  // Verify catalog counts
  assert.equal(catalog.size, 5);
  assert.equal(catalog.parts.length, 4);
  assert.equal(catalog.products.length, 1);

  // 1. Exact stem matching
  const ac1 = catalog.resolvePart("ac1");
  assert.ok(ac1, "Should resolve exact stem 'ac1'");
  assert.equal(ac1.name, "ac1.CATPart");
  assert.equal(ac1.stem, "ac1");

  const part11 = catalog.resolvePart("Part11.1");
  assert.ok(part11, "Should resolve exact stem 'Part11.1'");
  assert.equal(part11.name, "Part11.1.CATPart");

  // 2. Exact filename matching
  assert.equal(catalog.resolvePart("ac1.CATPart")?.name, "ac1.CATPart");
  assert.equal(catalog.resolvePart("Part11.1.CATPart")?.name, "Part11.1.CATPart");

  // 3. Exact path matching
  assert.equal(catalog.resolvePart("models/ac1.CATPart")?.name, "ac1.CATPart");
  assert.equal(catalog.resolvePart("sub/Part11.1.CATPart")?.name, "Part11.1.CATPart");

  // 4. Case-insensitive stem matching
  const ac1Upper = catalog.resolvePart("AC1");
  assert.ok(ac1Upper, "Should resolve uppercase 'AC1' to lowercase 'ac1.CATPart'");
  assert.equal(ac1Upper.name, "ac1.CATPart");

  const ac2Lower = catalog.resolvePart("ac2");
  assert.ok(ac2Lower, "Should resolve lowercase 'ac2' to uppercase 'AC2.CATPart'");
  assert.equal(ac2Lower.name, "AC2.CATPart");

  const part11Lower = catalog.resolvePart("part11.1");
  assert.ok(part11Lower, "Should resolve 'part11.1' case-insensitively");
  assert.equal(part11Lower.name, "Part11.1.CATPart");

  const lowerTeethUpper = catalog.resolvePart("LOWER_TEETH_BLEND");
  assert.ok(lowerTeethUpper, "Should resolve 'LOWER_TEETH_BLEND' case-insensitively");
  assert.equal(lowerTeethUpper.name, "lower_teeth_blend.CATPart");

  // 5. Case-insensitive filename & path matching
  assert.equal(catalog.resolvePart("MODELS/AC1.CATPART")?.name, "ac1.CATPart");
  assert.equal(catalog.resolvePart("ac2.catpart")?.name, "AC2.CATPart");

  // 6. Non-existent parts return null
  assert.equal(catalog.resolvePart("missing_part"), null);
  assert.equal(catalog.resolvePart("EngineAssembly"), null, "Product should not resolve as part");
  assert.equal(catalog.resolvePart(""), null);
  assert.equal(catalog.resolvePart(null), null);

  // 7. Product resolution
  const prod = catalog.resolveProduct("EngineAssembly");
  assert.ok(prod, "Should resolve product by exact stem");
  assert.equal(prod.name, "EngineAssembly.CATProduct");

  const prodLower = catalog.resolveProduct("engineassembly.catproduct");
  assert.ok(prodLower, "Should resolve product case-insensitively");
  assert.equal(prodLower.name, "EngineAssembly.CATProduct");
});

/* -------------------------------------------------------------------------- */
/* Test 3: Instance Resolution & Tracking                                     */
/* -------------------------------------------------------------------------- */
test("Instance resolution, status tracking, and listUnresolved", () => {
  const catalog = new VirtualFileCatalog();
  catalog.register({ name: "ac1.CATPart", bytes: new Uint8Array([1]) });
  catalog.register({ name: "bracket.CATPart", bytes: new Uint8Array([2]) });

  // Resolve existing instance
  const r1 = catalog.resolveInstance({
    part_number: "ac1",
    instance_name: "ac1.1",
  });
  assert.equal(r1.status, STATUS_RESOLVED);
  assert.equal(r1.resolved, true);
  assert.equal(r1.instanceId, "ac1.1");
  assert.equal(r1.partNumber, "ac1");
  assert.ok(r1.entry);

  // Resolve missing instance
  const r2 = catalog.resolveInstance({
    part_number: "bolt_m8",
    instance_name: "bolt_m8.1",
  });
  assert.equal(r2.status, STATUS_UNRESOLVED);
  assert.equal(r2.resolved, false);
  assert.equal(r2.instanceId, "bolt_m8.1");
  assert.equal(r2.partNumber, "bolt_m8");
  assert.equal(r2.entry, null);

  // Check getInstanceStatus
  assert.equal(catalog.getInstanceStatus("ac1.1")?.status, STATUS_RESOLVED);
  assert.equal(catalog.getInstanceStatus("bolt_m8.1")?.status, STATUS_UNRESOLVED);

  // Test listUnresolved and listResolved
  const required = ["ac1", "bracket", "bolt_m8", "nut_m8", "AC1.CATPart"];
  const unresolved = catalog.listUnresolved(required);
  assert.deepEqual(unresolved.sort(), ["bolt_m8", "nut_m8"].sort());

  const resolved = catalog.listResolved(required);
  assert.deepEqual(resolved.sort(), ["ac1", "bracket", "AC1.CATPart"].sort());
});

/* -------------------------------------------------------------------------- */
/* Test 4: Catalog Summary & Lifecycle                                        */
/* -------------------------------------------------------------------------- */
test("Catalog summary and clear lifecycle", () => {
  const catalog = new VirtualFileCatalog();
  catalog.register({ name: "p1.CATPart", bytes: new Uint8Array([1]) });
  catalog.register({ name: "p2.CATPart", bytes: new Uint8Array([2]) });
  catalog.register({ name: "root.CATProduct", bytes: new Uint8Array([3]) });

  catalog.resolveInstance("p1");
  catalog.resolveInstance("p2");
  catalog.resolveInstance("missing");

  const s1 = catalog.summary();
  assert.equal(s1.total, 3);
  assert.equal(s1.parts, 2);
  assert.equal(s1.products, 1);
  assert.equal(s1.instancesTracked, 3);

  // Clear catalog
  catalog.clear();
  const s2 = catalog.summary();
  assert.equal(s2.total, 0);
  assert.equal(s2.parts, 0);
  assert.equal(s2.products, 0);
  assert.equal(s2.instancesTracked, 0);
  assert.equal(catalog.resolvePart("p1"), null);
});

/* -------------------------------------------------------------------------- */
/* Test 5: ZIP Signature and File Detection                                   */
/* -------------------------------------------------------------------------- */
test("isZipSignature and isZipFile detection", () => {
  // Signatures
  assert.equal(isZipSignature(new Uint8Array([0x50, 0x4b, 0x03, 0x04])), true);
  assert.equal(isZipSignature(new Uint8Array([0x50, 0x4b, 0x05, 0x06])), true);
  assert.equal(isZipSignature(new Uint8Array([0x50, 0x4b, 0x07, 0x08])), true);
  assert.equal(isZipSignature(new Uint8Array([0x50, 0x4b, 0x01, 0x02])), false);
  assert.equal(isZipSignature(new Uint8Array([1, 2, 3, 4])), false);
  assert.equal(isZipSignature(new Uint8Array([0x50, 0x4b])), false);
  assert.equal(isZipSignature(null), false);

  // File objects / names
  assert.equal(isZipFile("archive.zip"), true);
  assert.equal(isZipFile("ARCHIVE.ZIP"), true);
  assert.equal(isZipFile({ name: "models.zip" }), true);
  assert.equal(isZipFile({ type: "application/zip" }), true);
  assert.equal(isZipFile({ type: "application/x-zip-compressed" }), true);
  assert.equal(isZipFile("model.CATPart"), false);
  assert.equal(isZipFile(null), false);
});

/* -------------------------------------------------------------------------- */
/* Test 6: In-Memory Zero-Dependency ZIP Extraction                           */
/* -------------------------------------------------------------------------- */
test("unpackZip decompresses STORED and DEFLATE entries with nested paths", async () => {
  const zipBuffer = createSyntheticZip([
    { path: "README.txt", content: "Assembly instructions", method: 0 }, // Stored
    { path: "assembly/root.CATProduct", content: "<product>root</product>", method: 8 }, // Deflated
    { path: "assembly/parts/p1.CATPart", content: "part1_payload", method: 8 },
    { path: "assembly/parts/P2.CATPart", content: "part2_payload", method: 8 },
    { path: "__MACOSX/._root.CATProduct", content: "dummy macos metadata", method: 0 }, // Should be skipped
    { path: "assembly/empty_dir/", content: "", method: 0 }, // Should be skipped
  ]);

  const extracted = await unpackZip(new Uint8Array(zipBuffer));
  assert.equal(extracted.length, 4, "Should extract exactly 4 non-metadata files");

  const byPath = new Map(extracted.map((f) => [f.path, f]));

  // Verify Stored entry
  const readme = byPath.get("README.txt");
  assert.ok(readme);
  assert.equal(new TextDecoder().decode(readme.bytes), "Assembly instructions");
  assert.equal(readme.size, Buffer.from("Assembly instructions").length);

  // Verify Deflated entries
  const root = byPath.get("assembly/root.CATProduct");
  assert.ok(root);
  assert.equal(new TextDecoder().decode(root.bytes), "<product>root</product>");

  const p1 = byPath.get("assembly/parts/p1.CATPart");
  assert.ok(p1);
  assert.equal(new TextDecoder().decode(p1.bytes), "part1_payload");

  const p2 = byPath.get("assembly/parts/P2.CATPart");
  assert.ok(p2);
  assert.equal(new TextDecoder().decode(p2.bytes), "part2_payload");
});

/* -------------------------------------------------------------------------- */
/* Test 7: Root Product Resolution & Disambiguation (§4.3)                    */
/* -------------------------------------------------------------------------- */
test("selectRootProduct single auto-select and multi-candidate heuristic", () => {
  // Case 0: No products
  const empty = selectRootProduct([]);
  assert.equal(empty.rootProduct, null);
  assert.deepEqual(empty.candidates, []);

  // Case 1: Exactly 1 product -> auto-select
  const single = [new CatalogEntry({ name: "Car.CATProduct" })];
  const rSingle = selectRootProduct(single);
  assert.equal(rSingle.rootProduct?.name, "Car.CATProduct");
  assert.equal(rSingle.candidates.length, 1);

  // Case 2: Multiple products -> heuristic selection
  const multiple = [
    new CatalogEntry({ name: "Bracket_SubAssembly.CATProduct", path: "sub/Bracket_SubAssembly.CATProduct" }),
    new CatalogEntry({ name: "Vehicle_IsRoot.CATProduct", path: "Vehicle_IsRoot.CATProduct" }),
    new CatalogEntry({ name: "Wheel_Unit.CATProduct", path: "sub/Wheel_Unit.CATProduct" }),
  ];
  const rMulti = selectRootProduct(multiple);
  assert.equal(rMulti.candidates.length, 3);
  assert.equal(
    rMulti.rootProduct?.name,
    "Vehicle_IsRoot.CATProduct",
    "Heuristic should prioritize product with 'IsRoot' at root level"
  );

  // Case 3: Override via preferredRoot
  const rPref = selectRootProduct(multiple, null, { preferredRoot: "Wheel_Unit" });
  assert.equal(rPref.rootProduct?.name, "Wheel_Unit.CATProduct");
});

/* -------------------------------------------------------------------------- */
/* Test 8: Ingestion Coordinator ingestFiles Master Pipeline                  */
/* -------------------------------------------------------------------------- */
test("ingestFiles processes files, unpacks ZIPs, and returns IngestionResult", async () => {
  // Construct a ZIP buffer containing 1 product and 2 parts
  const zipBuffer = createSyntheticZip([
    { path: "chassis/RootAssembly.CATProduct", content: "product_data", method: 8 },
    { path: "chassis/parts/ac1.CATPart", content: "part1_data", method: 8 },
    { path: "chassis/parts/AC2.CATPart", content: "part2_data", method: 8 },
  ]);

  const rawZipFile = {
    name: "chassis.zip",
    bytes: new Uint8Array(zipBuffer),
  };

  const result = await ingestFiles(rawZipFile);

  assert.ok(result.catalog instanceof VirtualFileCatalog);
  assert.equal(result.hasRootProduct, true);
  assert.equal(result.isMultiProduct, false);
  assert.equal(result.rootProduct?.name, "RootAssembly.CATProduct");
  assert.equal(result.candidates.length, 1);
  assert.equal(result.partsCount, 2);
  assert.equal(result.productsCount, 1);

  // Verify that the catalog can resolve parts unpacked from the ZIP
  const ac1 = result.catalog.resolvePart("ac1");
  assert.ok(ac1, "Should resolve ac1 from ZIP");
  assert.equal(new TextDecoder().decode(ac1.bytes), "part1_data");

  const ac2 = result.catalog.resolvePart("AC2");
  assert.ok(ac2, "Should resolve AC2 from ZIP");
  assert.equal(new TextDecoder().decode(ac2.bytes), "part2_data");

  // Case: Ingesting parts without any product
  const partsOnly = await ingestFiles([
    { name: "part_a.CATPart", bytes: new Uint8Array([1]) },
    { name: "part_b.CATPart", bytes: new Uint8Array([2]) },
  ]);
  assert.equal(partsOnly.hasRootProduct, false);
  assert.equal(partsOnly.rootProduct, null);
  assert.equal(partsOnly.partsCount, 2);
  assert.equal(partsOnly.productsCount, 0);
});

/* -------------------------------------------------------------------------- */
/* Test 10: Recursive Directory Traversal & Batching Reader                   */
/* -------------------------------------------------------------------------- */
test("traverseFileSystemEntry handles nested directories and batching reader", async () => {
  // Mock FileEntry
  function mockFile(name, fullPath, content) {
    return {
      isFile: true,
      isDirectory: false,
      name,
      fullPath,
      file(cb) {
        cb({
          name,
          size: content.length,
          arrayBuffer: async () => Buffer.from(content).buffer,
        });
      },
    };
  }

  // Mock DirectoryEntry with batching (returning in 2 batches of 1 then empty)
  const f1 = mockFile("p1.CATPart", "/assembly/p1.CATPart", "p1");
  const f2 = mockFile("p2.CATPart", "/assembly/sub/p2.CATPart", "p2");

  const subDir = {
    isFile: false,
    isDirectory: true,
    name: "sub",
    fullPath: "/assembly/sub",
    createReader() {
      let callCount = 0;
      return {
        readEntries(cb) {
          if (callCount === 0) {
            callCount++;
            cb([f2]);
          } else {
            cb([]);
          }
        },
      };
    },
  };

  const rootDir = {
    isFile: false,
    isDirectory: true,
    name: "assembly",
    fullPath: "/assembly",
    createReader() {
      let callCount = 0;
      return {
        readEntries(cb) {
          if (callCount === 0) {
            callCount++;
            cb([f1]);
          } else if (callCount === 1) {
            callCount++;
            cb([subDir]);
          } else {
            cb([]);
          }
        },
      };
    },
  };

  const walked = await traverseFileSystemEntry(rootDir);
  assert.equal(walked.length, 2);
  assert.equal(walked[0].path, "assembly/p1.CATPart");
  assert.equal(walked[1].path, "assembly/sub/p2.CATPart");
});

/* -------------------------------------------------------------------------- */
/* Test 11: scanDataTransfer and scanFileInput                                */
/* -------------------------------------------------------------------------- */
test("scanDataTransfer and scanFileInput handle standard DOM inputs", async () => {
  // Mock DataTransfer with items
  const mockDt = {
    items: [
      {
        kind: "file",
        webkitGetAsEntry: () => ({
          isFile: true,
          isDirectory: false,
          name: "bracket.CATPart",
          fullPath: "/models/bracket.CATPart",
          file: (cb) => cb({ name: "bracket.CATPart", size: 100 }),
        }),
      },
      {
        kind: "string", // non-file item, should be ignored
      },
    ],
  };

  const scanned = await scanDataTransfer(mockDt);
  assert.equal(scanned.length, 1);
  assert.equal(scanned[0].path, "models/bracket.CATPart");
  assert.equal(scanned[0].name, "bracket.CATPart");

  // Mock FileInput
  const mockInput = {
    files: [
      { name: "part1.CATPart", webkitRelativePath: "folder/part1.CATPart", size: 50 },
      { name: "part2.CATPart", webkitRelativePath: "", size: 60 },
    ],
  };
  const fromInput = scanFileInput(mockInput);
  assert.equal(fromInput.length, 2);
  assert.equal(fromInput[0].path, "folder/part1.CATPart");
  assert.equal(fromInput[1].path, "part2.CATPart");
});

/* -------------------------------------------------------------------------- */
/* Test 12: Corrupt ZIP handling and edge cases                               */
/* -------------------------------------------------------------------------- */
test("unpackZip rejects invalid or corrupted zip archives cleanly", async () => {
  // Too small
  await assert.rejects(
    async () => unpackZip(new Uint8Array([1, 2, 3])),
    /too small/i
  );

  // Missing EOCD signature
  const nonZip = new Uint8Array(100);
  await assert.rejects(
    async () => unpackZip(nonZip),
    /End of Central Directory/i
  );

  // Empty zip (valid structure, 0 entries)
  const emptyZip = createSyntheticZip([]);
  const extracted = await unpackZip(new Uint8Array(emptyZip));
  assert.equal(extracted.length, 0);
});

/* -------------------------------------------------------------------------- */
/* Test 13: CatalogEntry.getBytes Lazy Loading                                */
/* -------------------------------------------------------------------------- */
test("CatalogEntry.getBytes reads bytes lazily from file or buffer", async () => {
  // Eager bytes
  const e1 = new CatalogEntry({
    name: "eager.CATPart",
    bytes: new Uint8Array([1, 2, 3]),
  });
  const b1 = await e1.getBytes();
  assert.deepEqual(Array.from(b1), [1, 2, 3]);

  // Lazy arrayBuffer from File/Blob mock
  const e2 = new CatalogEntry({
    name: "lazy.CATPart",
    file: {
      name: "lazy.CATPart",
      size: 4,
      async arrayBuffer() {
        return new Uint8Array([4, 5, 6, 7]).buffer;
      },
    },
  });
  assert.equal(e2.bytes, null, "Bytes should be null initially before getBytes");
  const b2 = await e2.getBytes();
  assert.deepEqual(Array.from(b2), [4, 5, 6, 7]);
  assert.ok(e2.bytes instanceof Uint8Array, "Bytes should be cached after first read");
});

/* -------------------------------------------------------------------------- */
/* Execute All Tests                                                          */
/* -------------------------------------------------------------------------- */
test("#1300: drag and drop keeps every item although the browser empties the list", async () => {
  const items = [];
  const fileEntry = (name) => ({
    isFile: true,
    fullPath: `/${name}`,
    file: (ok) => queueMicrotask(() => ok({ name, size: 1 })),
  });
  for (const name of ["a.CATPart", "b.CATPart"]) {
    items.push({ kind: "file", webkitGetAsEntry: () => fileEntry(name) });
  }
  items.push({ kind: "file", webkitGetAsEntry: () => null, getAsFile: () => ({ name: "c.CATPart", size: 1 }) });

  const pending = scanDataTransfer({ items, files: [] });
  items.length = 0; // what a browser does when the drop handler returns
  const got = await pending;
  assert.deepEqual(got.map((e) => e.name), ["a.CATPart", "b.CATPart", "c.CATPart"]);
});

test("unpackZip collects structured warnings for unsupported compression and reports progress", async () => {
  const zipBuf = createSyntheticZip([
    { path: "ok.CATPart", content: "V5_CFV2_OK", method: 0 },
    { path: "bzip.CATPart", content: "COMPRESSED", method: 12 },
    { path: "deflated.CATPart", content: "V5_CFV2_DEF", method: 8 },
  ]);

  const progressEvents = [];
  const warnings = [];
  const extracted = await unpackZip(zipBuf, {
    archiveName: "mixed.zip",
    warnings,
    onProgress: (p) => progressEvents.push(p),
  });

  assert.equal(extracted.length, 2);
  assert.deepEqual(extracted.map((f) => f.name), ["ok.CATPart", "deflated.CATPart"]);
  assert.equal(warnings.length, 1);
  assert.equal(warnings[0].code, "unsupported-zip-compression");
  assert.equal(warnings[0].entry, "bzip.CATPart");
  assert.equal(warnings[0].method, 12);
  assert.equal(warnings[0].archive, "mixed.zip");
  assert.equal(extracted.warnings.length, 1);
  assert.equal(progressEvents.length, 3);
  assert.deepEqual(progressEvents.map((p) => p.completed), [1, 2, 3]);
  assert.equal(progressEvents[2].total, 3);
});

test("ingestFiles propagates unsupported ZIP warnings and onProgress", async () => {
  const zipBuf = createSyntheticZip([
    { path: "part1.CATPart", content: "V5_CFV2_1", method: 0 },
    { path: "lzma.CATPart", content: "LZMA_DATA", method: 14 },
  ]);

  const progress = [];
  const result = await ingestFiles(
    [{ name: "bundle.zip", bytes: new Uint8Array(zipBuf) }],
    { onProgress: (p) => progress.push(p) },
  );

  assert.equal(result.partsCount, 1);
  assert.equal(result.warnings.length, 1);
  assert.equal(result.warnings[0].code, "unsupported-zip-compression");
  assert.equal(result.warnings[0].entry, "lzma.CATPart");
  assert.equal(result.warnings[0].archive, "bundle.zip");
  assert.ok(progress.length >= 2);
  assert.equal(progress[0].phase, "unzip");
  assert.equal(progress[0].archive, "bundle.zip");
});

test("handoff.js fromDataTransfer traverses nested directories before filtering", async () => {
  await import("../site/handoff.js");
  assert.ok(globalThis.CardisHandoff && typeof globalThis.CardisHandoff.fromDataTransfer === "function");

  const makeFileEntry = (name) => ({
    isFile: true,
    isDirectory: false,
    fullPath: `/${name}`,
    file: (ok) => queueMicrotask(() => ok({ name, size: 4 })),
  });
  const makeDirEntry = (name, children) => ({
    isFile: false,
    isDirectory: true,
    fullPath: `/${name}`,
    createReader() {
      let sent = false;
      return {
        readEntries(ok) {
          queueMicrotask(() => {
            if (!sent) {
              sent = true;
              ok(children);
            } else {
              ok([]);
            }
          });
        },
      };
    },
  });

  const nestedDir = makeDirEntry("assembly", [
    makeFileEntry("root.CATProduct"),
    makeDirEntry("parts", [
      makeFileEntry("bracket.CATPart"),
      makeFileEntry("notes.txt"),
    ]),
  ]);

  const items = [{ kind: "file", webkitGetAsEntry: () => nestedDir }];
  const pending = globalThis.CardisHandoff.fromDataTransfer({ items, files: [] });
  items.length = 0; // simulate browser clearing DataTransferItemList after drop returns
  const allFiles = await pending;
  const accepted = globalThis.CardisHandoff.accept(allFiles);

  assert.deepEqual(allFiles.map((f) => f.name), ["root.CATProduct", "bracket.CATPart", "notes.txt"]);
  assert.deepEqual(accepted.map((f) => f.name), ["root.CATProduct", "bracket.CATPart"]);
});

/* -------------------------------------------------------------------------- */
/* Helpers for ZIP Budget & Security Regression Tests                         */
/* -------------------------------------------------------------------------- */
function createOverlappingZip(entryCount, payloadBytes) {
  const compressed = zlib.deflateRawSync(payloadBytes);
  const localName = Buffer.from("shared.CATPart", "utf-8");

  // Single local file header + compressed payload at offset 0
  const locHdr = Buffer.alloc(30 + localName.length);
  locHdr.writeUInt32LE(0x04034b50, 0);
  locHdr.writeUInt16LE(20, 4);
  locHdr.writeUInt16LE(0, 6);
  locHdr.writeUInt16LE(8, 8); // DEFLATE
  locHdr.writeUInt32LE(compressed.length, 18);
  locHdr.writeUInt32LE(payloadBytes.length, 22);
  locHdr.writeUInt16LE(localName.length, 26);
  locHdr.writeUInt16LE(0, 28);
  localName.copy(locHdr, 30);

  const cdHeaders = [];
  for (let i = 0; i < entryCount; i++) {
    const nameBuf = Buffer.from(`overlap_${i}.CATPart`, "utf-8");
    const cdHdr = Buffer.alloc(46 + nameBuf.length);
    cdHdr.writeUInt32LE(0x02014b50, 0);
    cdHdr.writeUInt16LE(20, 4);
    cdHdr.writeUInt16LE(20, 6);
    cdHdr.writeUInt16LE(0, 8);
    cdHdr.writeUInt16LE(8, 10);
    cdHdr.writeUInt32LE(compressed.length, 20);
    cdHdr.writeUInt32LE(payloadBytes.length, 24);
    cdHdr.writeUInt16LE(nameBuf.length, 28);
    cdHdr.writeUInt32LE(0, 42); // All CDFH entries point to localHeaderOffset 0
    nameBuf.copy(cdHdr, 46);
    cdHeaders.push(cdHdr);
  }

  const cdOffset = locHdr.length + compressed.length;
  const cdBuf = Buffer.concat(cdHeaders);
  const eocd = Buffer.alloc(22);
  eocd.writeUInt32LE(0x06054b50, 0);
  eocd.writeUInt16LE(entryCount, 8);
  eocd.writeUInt16LE(entryCount, 10);
  eocd.writeUInt32LE(cdBuf.length, 12);
  eocd.writeUInt32LE(cdOffset, 16);

  return Buffer.concat([locHdr, compressed, cdBuf, eocd]);
}

function forgeUncompressedSize(zipBuf, forgedSize) {
  const copy = Buffer.from(zipBuf);
  // Patch local header uncompressedSize (offset 22) and first CDFH uncompressedSize
  copy.writeUInt32LE(forgedSize, 22);
  const cdPos = copy.indexOf(Buffer.from([0x50, 0x4b, 0x01, 0x02]));
  assert.ok(cdPos > 0, "Expected CDFH signature in synthetic ZIP");
  copy.writeUInt32LE(forgedSize, cdPos + 24);
  return copy;
}

/* -------------------------------------------------------------------------- */
/* Test 16: decompressDeflateRaw streaming maxBytes & Node fallback           */
/* -------------------------------------------------------------------------- */
test("decompressDeflateRaw enforces maxBytes via DecompressionStream and zlib fallback", async () => {
  const payload = Buffer.alloc(256 * 1024, 0x41); // 256 KiB
  const compressed = new Uint8Array(zlib.deflateRawSync(payload));

  // Succeeds when within limit
  const ok = await decompressDeflateRaw(compressed, { maxBytes: payload.length });
  assert.equal(ok.byteLength, payload.length);

  // Rejects via DecompressionStream when output exceeds maxBytes
  await assert.rejects(
    async () => decompressDeflateRaw(compressed, { maxBytes: 1024 }),
    (err) => err instanceof ZipLimitError && err.code === "MAX_BYTES_EXCEEDED"
  );

  // Rejects when maxBytes === 0 for non-empty decompressed output
  await assert.rejects(
    async () => decompressDeflateRaw(compressed, { maxBytes: 0 }),
    (err) => err instanceof ZipLimitError && err.code === "MAX_BYTES_EXCEEDED"
  );

  // Test Node.js zlib.inflateRaw fallback path
  const savedDS = globalThis.DecompressionStream;
  try {
    globalThis.DecompressionStream = undefined;

    const okFallback = await decompressDeflateRaw(compressed, { maxBytes: payload.length });
    assert.equal(okFallback.byteLength, payload.length);

    await assert.rejects(
      async () => decompressDeflateRaw(compressed, { maxBytes: 1024 }),
      (err) => err instanceof ZipLimitError && err.code === "MAX_BYTES_EXCEEDED"
    );

    await assert.rejects(
      async () => decompressDeflateRaw(compressed, { maxBytes: 0 }),
      (err) => err instanceof ZipLimitError && err.code === "MAX_BYTES_EXCEEDED"
    );
  } finally {
    globalThis.DecompressionStream = savedDS;
  }
});

/* -------------------------------------------------------------------------- */
/* Test 17: High-ratio deflate archive rejection (16 KiB -> 16 MiB)           */
/* -------------------------------------------------------------------------- */
test("unpackZip and ingestFiles reject high-ratio deflate bombs (16 KiB -> 16 MiB)", async () => {
  const sixteenMiB = Buffer.alloc(16 * 1024 * 1024, 0);
  const highRatioZip = createSyntheticZip([
    { path: "bomb.CATPart", content: sixteenMiB, method: 8 },
  ]);

  assert.ok(highRatioZip.length < 32 * 1024, "Synthetic high-ratio ZIP should be ~16 KiB");

  await assert.rejects(
    async () => unpackZip(new Uint8Array(highRatioZip)),
    (err) => err instanceof ZipLimitError && err.code === "MAX_COMPRESSION_RATIO"
  );

  await assert.rejects(
    async () => ingestFiles([{ name: "high_ratio.zip", bytes: new Uint8Array(highRatioZip) }]),
    (err) =>
      err instanceof ZipLimitError &&
      err.code === "MAX_COMPRESSION_RATIO" &&
      err.error_class === "zip-limit-exceeded"
  );

  // Even when header uncompressedSize is forged to 64 bytes, streaming cap rejects it
  const forgedZip = forgeUncompressedSize(highRatioZip, 64);
  await assert.rejects(
    async () => unpackZip(new Uint8Array(forgedZip)),
    (err) => err instanceof ZipLimitError && err.code === "MAX_COMPRESSION_RATIO"
  );
});

/* -------------------------------------------------------------------------- */
/* Test 18: Overlapping Central Directory headers rejection                   */
/* -------------------------------------------------------------------------- */
test("unpackZip and ingestFiles reject overlapping Central Directory headers", async () => {
  const oneMiB = Buffer.alloc(1 * 1024 * 1024, 0x42);
  const overlapZip = createOverlappingZip(32, oneMiB);

  await assert.rejects(
    async () => unpackZip(new Uint8Array(overlapZip)),
    (err) => err instanceof ZipLimitError && err.code === "OVERLAPPING_ENTRIES"
  );

  await assert.rejects(
    async () => ingestFiles([{ name: "overlap.zip", bytes: new Uint8Array(overlapZip) }]),
    (err) => err instanceof ZipLimitError && err.code === "OVERLAPPING_ENTRIES"
  );
});

/* -------------------------------------------------------------------------- */
/* Test 19: Entry count, per-entry size, and cumulative byte budgets          */
/* -------------------------------------------------------------------------- */
test("unpackZip enforces maxEntries, maxEntryBytes, and maxTotalBytes budgets", async () => {
  // Excessive entry count
  const manyEntries = Array.from({ length: 12 }, (_, idx) => ({
    path: `parts/p${idx}.CATPart`,
    content: "ok",
    method: 0,
  }));
  const manyZip = createSyntheticZip(manyEntries);

  await assert.rejects(
    async () => unpackZip(new Uint8Array(manyZip), { maxEntries: 10 }),
    (err) => err instanceof ZipLimitError && err.code === "MAX_ENTRIES"
  );

  // Per-entry size cap (STORED and DEFLATE)
  const storedZip = createSyntheticZip([
    { path: "big_stored.CATPart", content: Buffer.alloc(2048, 0x55), method: 0 },
  ]);
  await assert.rejects(
    async () => unpackZip(new Uint8Array(storedZip), { maxEntryBytes: 1024 }),
    (err) => err instanceof ZipLimitError && err.code === "MAX_ENTRY_BYTES"
  );

  const deflatedZip = createSyntheticZip([
    { path: "big_deflated.CATPart", content: Buffer.alloc(4096, 0x55), method: 8 },
  ]);
  const forgedDeflated = forgeUncompressedSize(deflatedZip, 10);
  await assert.rejects(
    async () => unpackZip(new Uint8Array(forgedDeflated), { maxEntryBytes: 1024 }),
    (err) => err instanceof ZipLimitError && err.code === "MAX_ENTRY_BYTES"
  );

  // Cumulative total byte budget across multiple entries
  const multiZip = createSyntheticZip([
    { path: "a.CATPart", content: Buffer.alloc(1024, 0x31), method: 0 },
    { path: "b.CATPart", content: Buffer.alloc(1024, 0x32), method: 0 },
    { path: "c.CATPart", content: Buffer.alloc(1024, 0x33), method: 0 },
  ]);
  await assert.rejects(
    async () => unpackZip(new Uint8Array(multiZip), { maxTotalBytes: 2500 }),
    (err) => err instanceof ZipLimitError && err.code === "MAX_TOTAL_BYTES"
  );

  // Small high-ratio valid file below minRatioCheckBytes (1 MiB) is allowed
  const smallSparseZip = createSyntheticZip([
    { path: "sparse_meta.CATPart", content: Buffer.alloc(200 * 1024, 0), method: 8 },
  ]);
  const extracted = await unpackZip(new Uint8Array(smallSparseZip));
  assert.equal(extracted.length, 1);
  assert.equal(extracted[0].bytes.byteLength, 200 * 1024);
  assert.equal(DEFAULT_ZIP_LIMITS.minRatioCheckBytes, 1024 * 1024);
});

/* -------------------------------------------------------------------------- */
/* Test 20: Shared budget & limit propagation across nested ZIPs              */
/* -------------------------------------------------------------------------- */
test("ingestFiles shares budget across nested ZIPs and propagates limit errors", async () => {
  // 1. Nested high-ratio deflate bomb must reject instead of being swallowed
  const sixteenMiB = Buffer.alloc(16 * 1024 * 1024, 0);
  const innerBombZip = createSyntheticZip([
    { path: "inner_bomb.CATPart", content: sixteenMiB, method: 8 },
  ]);
  const nestedOuterZip = createSyntheticZip([
    { path: "inner.zip", content: innerBombZip, method: 0 },
  ]);

  await assert.rejects(
    async () => ingestFiles([{ name: "nested.zip", bytes: new Uint8Array(nestedOuterZip) }]),
    (err) => err instanceof ZipLimitError && err.code === "MAX_COMPRESSION_RATIO"
  );

  // 2. Shared cumulative byte budget across outer + inner ZIP
  const innerNormalZip = createSyntheticZip([
    { path: "nested/p2.CATPart", content: Buffer.alloc(4096, 0x62), method: 0 },
  ]);
  const outerSharedZip = createSyntheticZip([
    { path: "root.CATProduct", content: Buffer.alloc(4096, 0x61), method: 0 },
    { path: "inner.zip", content: innerNormalZip, method: 0 },
  ]);

  await assert.rejects(
    async () =>
      ingestFiles([{ name: "shared.zip", bytes: new Uint8Array(outerSharedZip) }], {
        maxTotalBytes: 9000,
      }),
    (err) => err instanceof ZipLimitError && err.code === "MAX_TOTAL_BYTES"
  );

  // 3. Shared entry budget across outer + inner ZIP (2 outer + 1 inner = 3 > 2)
  await assert.rejects(
    async () =>
      ingestFiles([{ name: "shared_entries.zip", bytes: new Uint8Array(outerSharedZip) }], {
        maxEntries: 2,
      }),
    (err) => err instanceof ZipLimitError && err.code === "MAX_ENTRIES"
  );

  // 4. Deeply nested ZIP (depth 2 > maxNestingDepth 1) rejected
  const level2Zip = createSyntheticZip([
    { path: "deep.CATPart", content: "deep_part", method: 8 },
  ]);
  const level1Zip = createSyntheticZip([
    { path: "level2.zip", content: level2Zip, method: 0 },
  ]);
  const level0Zip = createSyntheticZip([
    { path: "level1.zip", content: level1Zip, method: 0 },
  ]);

  await assert.rejects(
    async () => ingestFiles([{ name: "deep.zip", bytes: new Uint8Array(level0Zip) }]),
    (err) => err instanceof ZipLimitError && err.code === "MAX_NESTING_DEPTH"
  );

  // 5. Legitimate 1-level nested .CATProduct/.CATPart bundle unpacks cleanly
  const legitInner = createSyntheticZip([
    { path: "parts/p1.CATPart", content: "part1_bytes", method: 8 },
    { path: "parts/p2.CATPart", content: "part2_bytes", method: 8 },
  ]);
  const legitOuter = createSyntheticZip([
    { path: "Root.CATProduct", content: "root_product_bytes", method: 8 },
    { path: "parts_bundle.zip", content: legitInner, method: 0 },
    { path: "not_really_a_zip.zip", content: "plain text masquerading as zip", method: 0 },
  ]);

  const res = await ingestFiles([{ name: "legit.zip", bytes: new Uint8Array(legitOuter) }]);
  assert.equal(res.hasRootProduct, true);
  assert.equal(res.rootProduct?.name, "Root.CATProduct");
  assert.equal(res.partsCount, 2);
  assert.ok(res.catalog.resolvePart("p1"));
  assert.ok(res.catalog.resolvePart("p2"));
});

/* -------------------------------------------------------------------------- */
/* Test 24: Bounded Traversal Concurrency, Deep Nesting & Deterministic Order */
/* -------------------------------------------------------------------------- */
test("traverseFileSystemEntry and scanDataTransfer bound concurrency and preserve deterministic order", async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  let active = 0;
  let maxActive = 0;

  function makeDelayedFileEntry(name, fullPath, delayMs) {
    return {
      isFile: true,
      isDirectory: false,
      name,
      fullPath,
      file(cb) {
        active++;
        if (active > maxActive) maxActive = active;
        sleep(delayMs).then(() => {
          active--;
          cb({ name, size: 16 });
        });
      },
    };
  }

  function makeDirEntry(name, fullPath, children) {
    return {
      isFile: false,
      isDirectory: true,
      name,
      fullPath,
      createReader() {
        let idx = 0;
        return {
          readEntries(cb) {
            active++;
            if (active > maxActive) maxActive = active;
            sleep(1).then(() => {
              active--;
              if (idx < children.length) {
                const batch = children.slice(idx, idx + 20);
                idx += 20;
                cb(batch);
              } else {
                cb([]);
              }
            });
          },
        };
      },
    };
  }

  // 40 files with inverted delays (earlier files finish later) to verify deterministic order
  const fileEntries = [];
  for (let i = 0; i < 40; i++) {
    const pad = String(i).padStart(2, "0");
    const delayMs = (40 - i) % 10 + 1;
    fileEntries.push(makeDelayedFileEntry(`part_${pad}.CATPart`, `/root/part_${pad}.CATPart`, delayMs));
  }

  // Deeply nested directory chain (24 levels > concurrency limit 16) must not deadlock
  let deep = makeDelayedFileEntry("leaf.CATPart", "/root/deep/leaf.CATPart", 1);
  for (let d = 23; d >= 0; d--) {
    deep = makeDirEntry(`d${d}`, `/root/d${d}`, [deep]);
  }

  const rootDir = makeDirEntry("root", "/root", [...fileEntries.slice(0, 20), deep, ...fileEntries.slice(20)]);
  const walked = await traverseFileSystemEntry(rootDir);

  assert.equal(walked.length, 41);
  assert.ok(maxActive > 1, `expected concurrent reads (>1), got maxActive=${maxActive}`);
  assert.ok(maxActive <= 16, `expected bounded concurrency (<=16), got maxActive=${maxActive}`);

  const expectedNames = [
    ...fileEntries.slice(0, 20).map((e) => e.name),
    "leaf.CATPart",
    ...fileEntries.slice(20).map((e) => e.name),
  ];
  assert.deepEqual(walked.map((e) => e.name), expectedNames);

  // Also verify scanDataTransfer preserves order across multiple top-level dropped entries
  active = 0;
  maxActive = 0;
  const topItems = [];
  for (let i = 0; i < 24; i++) {
    const pad = String(i).padStart(2, "0");
    const entry = makeDelayedFileEntry(`top_${pad}.CATPart`, `/top_${pad}.CATPart`, (24 - i) % 8 + 1);
    topItems.push({ kind: "file", webkitGetAsEntry: () => entry });
  }
  const scanned = await scanDataTransfer({ items: topItems, files: [] });
  assert.equal(scanned.length, 24);
  assert.ok(maxActive > 1 && maxActive <= 16, `scanDataTransfer maxActive=${maxActive}`);
  assert.deepEqual(
    scanned.map((e) => e.name),
    Array.from({ length: 24 }, (_, i) => `top_${String(i).padStart(2, "0")}.CATPart`)
  );
});

/* -------------------------------------------------------------------------- */
/* Test 25: CAD Magic-Probe Skipping & Bounded Non-ZIP Archive Probes         */
/* -------------------------------------------------------------------------- */
test("ingestFiles skips magic probes for .CATPart/.CATProduct and bounds remaining probes", async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  let cadSliceCalls = 0;
  let activeProbes = 0;
  let maxActiveProbes = 0;

  function makeMockFile(name, bytes, { delayMs = 2, type = "", onSlice = null, failSlice = false } = {}) {
    const buf = new Uint8Array(bytes);
    return {
      name,
      size: buf.byteLength,
      type,
      slice(start, end) {
        if (onSlice) onSlice();
        return {
          async arrayBuffer() {
            activeProbes++;
            if (activeProbes > maxActiveProbes) maxActiveProbes = activeProbes;
            try {
              await sleep(delayMs);
              if (failSlice) throw new Error("Simulated slice read failure");
              return buf.slice(start, end).buffer;
            } finally {
              activeProbes--;
            }
          },
        };
      },
      async arrayBuffer() {
        return buf.slice().buffer;
      },
    };
  }

  // 1. Known CAD extensions (.CATPart, .catpart, .CATProduct, .catproduct) must not be probed
  const cadDescriptors = [
    "Assembly.CATProduct",
    "sub.catproduct",
    "PartA.CATPart",
    "partb.catpart",
  ].map((name) => ({
    name,
    path: `cad/${name}`,
    size: 8,
    file: makeMockFile(name, new Uint8Array([0xd0, 0xcf, 0x11, 0xe0, 0, 0, 0, 0]), {
      onSlice: () => {
        cadSliceCalls++;
      },
    }),
  }));

  // 2. Misnamed .CATPart with application/zip MIME type must still unpack via isZipFile
  const misnamedZipBytes = createSyntheticZip([
    { path: "from_mime_zip.CATPart", content: "mime_zip_part", method: 0 },
  ]);
  const misnamedMimeDescriptor = {
    name: "actually_archive.CATPart",
    path: "cad/actually_archive.CATPart",
    size: misnamedZipBytes.length,
    file: makeMockFile("actually_archive.CATPart", misnamedZipBytes, {
      type: "application/zip",
      onSlice: () => {
        cadSliceCalls++;
      },
    }),
  };

  // 3. Non-.zip files (some real ZIPs, some plain data, one failing probe) with inverted delays
  const hiddenZipA = createSyntheticZip([
    { path: "hidden_a.CATPart", content: "hidden_a_content", method: 0 },
  ]);
  const hiddenZipB = createSyntheticZip([
    { path: "hidden_b.CATPart", content: "hidden_b_content", method: 0 },
  ]);

  const nonZipDescriptors = [];
  for (let i = 0; i < 24; i++) {
    const pad = String(i).padStart(2, "0");
    const delayMs = (24 - i) % 8 + 1;
    if (i === 2) {
      nonZipDescriptors.push({
        name: `bundle_${pad}.dat`,
        path: `misc/bundle_${pad}.dat`,
        size: hiddenZipA.length,
        file: makeMockFile(`bundle_${pad}.dat`, hiddenZipA, { delayMs: 12 }),
      });
    } else if (i === 18) {
      nonZipDescriptors.push({
        name: `bundle_${pad}.bin`,
        path: `misc/bundle_${pad}.bin`,
        size: hiddenZipB.length,
        file: makeMockFile(`bundle_${pad}.bin`, hiddenZipB, { delayMs: 1 }),
      });
    } else if (i === 10) {
      nonZipDescriptors.push({
        name: `unreadable_${pad}.dat`,
        path: `misc/unreadable_${pad}.dat`,
        size: 8,
        file: makeMockFile(`unreadable_${pad}.dat`, new Uint8Array(8), { delayMs, failSlice: true }),
      });
    } else {
      nonZipDescriptors.push({
        name: `note_${pad}.txt`,
        path: `misc/note_${pad}.txt`,
        size: 8,
        file: makeMockFile(`note_${pad}.txt`, new Uint8Array([0x41, 0x42, 0x43, 0x44, 0, 0, 0, 0]), { delayMs }),
      });
    }
  }

  const res = await ingestFiles([...cadDescriptors, misnamedMimeDescriptor, ...nonZipDescriptors]);

  assert.equal(cadSliceCalls, 0, "Expected zero magic-byte slice probes for .CATPart/.CATProduct files");
  assert.ok(maxActiveProbes > 1, `Expected concurrent magic probes (>1), got ${maxActiveProbes}`);
  assert.ok(maxActiveProbes <= 16, `Expected bounded magic probes (<=16), got ${maxActiveProbes}`);

  // All 3 ZIPs (misnamed MIME + 2 magic-detected non-.zip archives) unpacked cleanly
  assert.ok(res.catalog.resolvePart("from_mime_zip"), "Misnamed application/zip should unpack");
  assert.ok(res.catalog.resolvePart("hidden_a"), "Magic-detected .dat ZIP should unpack");
  assert.ok(res.catalog.resolvePart("hidden_b"), "Magic-detected .bin ZIP should unpack");

  // Deterministic catalog order: hidden_a (index 2) must precede unreadable_10 (index 10) and hidden_b (index 18)
  const paths = res.catalog.getAllEntries().map((e) => e.path);
  const idxA = paths.indexOf("hidden_a.CATPart");
  const idxFail = paths.indexOf("misc/unreadable_10.dat");
  const idxB = paths.indexOf("hidden_b.CATPart");
  assert.ok(idxA !== -1 && idxFail !== -1 && idxB !== -1);
  assert.ok(idxA < idxFail && idxFail < idxB, `Expected deterministic order, got indices ${idxA}, ${idxFail}, ${idxB}`);
});

/* -------------------------------------------------------------------------- */
/* Test 26: CAD Pre-Filtering in ingestFiles ZIP Ingestion                    */
/* -------------------------------------------------------------------------- */
test("ingestFiles skips decompressing non-CAD ZIP entries while keeping CAD, nested ZIPs, and extensionless parts", async () => {
  const nestedZip = createSyntheticZip([
    { path: "nested/sub_part.CATPart", content: "nested_part_bytes", method: 8 },
    { path: "nested/ignore_me.pdf", content: Buffer.alloc(4096, 0x25), method: 8 },
  ]);

  const mixedZip = createSyntheticZip([
    { path: "pkg/Root.CATProduct", content: "root_product_bytes", method: 8 },
    { path: "pkg/parts/bracket.CATPart", content: "bracket_bytes", method: 8 },
    { path: "pkg/parts/raw_part_no_ext", content: "extensionless_part_bytes", method: 8 },
    { path: "pkg/sub/bundle.zip", content: nestedZip, method: 8 },
    { path: "pkg/docs/manual.pdf", content: Buffer.alloc(8192, 0x50), method: 8 },
    { path: "pkg/docs/render.png", content: Buffer.alloc(8192, 0x89), method: 8 },
    { path: "pkg/docs/readme.txt", content: Buffer.alloc(8192, 0x54), method: 8 },
    { path: "pkg/exports/model.step", content: Buffer.alloc(8192, 0x53), method: 8 },
  ]);

  // Instrument DecompressionStream to count how many deflate streams are actually inflated
  const OrigDS = globalThis.DecompressionStream;
  let deflateCalls = 0;
  class CountingDecompressionStream extends OrigDS {
    constructor(format) {
      super(format);
      if (format === "deflate-raw") deflateCalls++;
    }
  }

  const progress = [];
  let res;
  try {
    globalThis.DecompressionStream = CountingDecompressionStream;
    // Budget of 2048 bytes is plenty for CAD + nested ZIP entries (~500B total),
    // but far smaller than the 36 KiB of skipped non-CAD entries.
    res = await ingestFiles([{ name: "mixed.zip", bytes: new Uint8Array(mixedZip) }], {
      maxTotalBytes: 2048,
      onProgress: (p) => progress.push(p),
    });
  } finally {
    globalThis.DecompressionStream = OrigDS;
  }

  // Only 4 outer CAD/zip/extensionless entries + 1 inner CAD entry = 5 deflate streams (0 non-CAD inflated)
  assert.equal(deflateCalls, 5, `Expected 5 deflate streams (4 outer + 1 inner), got ${deflateCalls}`);

  // Verify CAD, nested ZIP part, and extensionless part are registered and resolvable
  assert.equal(res.productsCount, 1);
  assert.equal(res.partsCount, 2);
  assert.equal(res.totalFiles, 4); // Root.CATProduct, bracket.CATPart, raw_part_no_ext, sub_part.CATPart
  assert.equal(res.rootProduct?.name, "Root.CATProduct");
  assert.equal(new TextDecoder().decode(res.catalog.resolvePart("bracket").bytes), "bracket_bytes");
  assert.equal(new TextDecoder().decode(res.catalog.resolvePart("sub_part").bytes), "nested_part_bytes");
  assert.equal(new TextDecoder().decode(res.catalog.resolvePart("raw_part_no_ext").bytes), "extensionless_part_bytes");

  // Non-CAD files must not be registered
  const paths = res.catalog.getAllEntries().map((e) => e.path);
  for (const skipped of ["pkg/docs/manual.pdf", "pkg/docs/render.png", "pkg/docs/readme.txt", "pkg/exports/model.step", "nested/ignore_me.pdf"]) {
    assert.ok(!paths.includes(skipped), `Non-CAD entry ${skipped} should not be registered`);
  }

  // Progress for outer archive must reach completed === total (8) with total === 8
  const outerProgress = progress.filter((p) => p.archive === "mixed.zip");
  assert.equal(outerProgress.length, 8);
  assert.deepEqual(outerProgress.map((p) => p.completed), [1, 2, 3, 4, 5, 6, 7, 8]);
  assert.ok(outerProgress.every((p) => p.total === 8));
});

/* -------------------------------------------------------------------------- */
/* Test 27: Overlap Detection Still Runs on Filtered-Out Non-CAD Entries      */
/* -------------------------------------------------------------------------- */
test("ingestFiles rejects overlapping local headers even when entries are non-CAD", async () => {
  const payload = Buffer.alloc(4096, 0x41);
  const compressed = zlib.deflateRawSync(payload);
  const localName = Buffer.from("shared.pdf", "utf-8");

  const locHdr = Buffer.alloc(30 + localName.length);
  locHdr.writeUInt32LE(0x04034b50, 0);
  locHdr.writeUInt16LE(20, 4);
  locHdr.writeUInt16LE(8, 8);
  locHdr.writeUInt32LE(compressed.length, 18);
  locHdr.writeUInt32LE(payload.length, 22);
  locHdr.writeUInt16LE(localName.length, 26);
  localName.copy(locHdr, 30);

  const cdHeaders = [];
  for (let i = 0; i < 4; i++) {
    const nameBuf = Buffer.from(`overlap_${i}.pdf`, "utf-8");
    const cdHdr = Buffer.alloc(46 + nameBuf.length);
    cdHdr.writeUInt32LE(0x02014b50, 0);
    cdHdr.writeUInt16LE(20, 4);
    cdHdr.writeUInt16LE(20, 6);
    cdHdr.writeUInt16LE(8, 10);
    cdHdr.writeUInt32LE(compressed.length, 20);
    cdHdr.writeUInt32LE(payload.length, 24);
    cdHdr.writeUInt16LE(nameBuf.length, 28);
    cdHdr.writeUInt32LE(0, 42); // All point to offset 0
    nameBuf.copy(cdHdr, 46);
    cdHeaders.push(cdHdr);
  }

  const cdBuf = Buffer.concat(cdHeaders);
  const eocd = Buffer.alloc(22);
  eocd.writeUInt32LE(0x06054b50, 0);
  eocd.writeUInt16LE(4, 8);
  eocd.writeUInt16LE(4, 10);
  eocd.writeUInt32LE(cdBuf.length, 12);
  eocd.writeUInt32LE(locHdr.length + compressed.length, 16);

  const overlapNonCadZip = Buffer.concat([locHdr, compressed, cdBuf, eocd]);

  await assert.rejects(
    async () => ingestFiles([{ name: "overlap_pdf.zip", bytes: new Uint8Array(overlapNonCadZip) }]),
    (err) => err instanceof ZipLimitError && err.code === "OVERLAPPING_ENTRIES"
  );
});

/* -------------------------------------------------------------------------- */
/* Test 28: Bounded Parallel DEFLATE Concurrency & Deterministic CD Order     */
/* -------------------------------------------------------------------------- */
test("unpackZip bounds parallel decompression concurrency and preserves Central Directory order", async () => {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const entries = [];
  for (let i = 0; i < 16; i++) {
    const pad = String(i).padStart(2, "0");
    if (i === 5 || i === 11) {
      entries.push({ path: `unsupported_${pad}.CATPart`, content: `u${i}`, method: 12 });
    } else {
      entries.push({ path: `part_${pad}.CATPart`, content: `payload_${pad}`, method: 8 });
    }
  }
  const zipBuf = createSyntheticZip(entries);

  const OrigDS = globalThis.DecompressionStream;
  let active = 0;
  let maxActive = 0;
  let streamSeq = 0;

  // Wrap DecompressionStream with inverted delays so later entries finish before earlier entries
  class DelayedDecompressionStream {
    constructor(format) {
      const inner = new OrigDS(format);
      const mySeq = streamSeq++;
      const delayMs = ((14 - mySeq) % 7) * 4 + 2;
      const innerWriter = inner.writable.getWriter();
      const innerReader = inner.readable.getReader();
      let started = false;
      let decremented = false;
      const finish = () => {
        if (started && !decremented) {
          decremented = true;
          active--;
        }
      };

      this.writable = {
        getWriter: () => ({
          write: async (chunk) => {
            if (!started) {
              started = true;
              active++;
              if (active > maxActive) maxActive = active;
            }
            return innerWriter.write(chunk);
          },
          close: () => innerWriter.close(),
          abort: (reason) => {
            finish();
            return innerWriter.abort(reason);
          },
        }),
      };
      this.readable = {
        getReader: () => ({
          read: async () => {
            await sleep(delayMs);
            const res = await innerReader.read();
            if (res.done) finish();
            return res;
          },
          cancel: (reason) => {
            finish();
            return innerReader.cancel(reason);
          },
          releaseLock: () => {
            finish();
            innerReader.releaseLock();
          },
        }),
      };
    }
  }

  const warnings = [];
  const progress = [];
  let extracted;
  try {
    globalThis.DecompressionStream = DelayedDecompressionStream;
    extracted = await unpackZip(new Uint8Array(zipBuf), {
      concurrency: 4,
      warnings,
      onProgress: (p) => progress.push(p),
    });
  } finally {
    globalThis.DecompressionStream = OrigDS;
  }

  assert.ok(maxActive > 1, `Expected concurrent DEFLATE decompression (>1), got maxActive=${maxActive}`);
  assert.ok(maxActive <= 4, `Expected concurrency bound <=4, got maxActive=${maxActive}`);
  assert.equal(active, 0, "All decompression streams should finish cleanly");

  // Deterministic Central Directory order for extractedFiles and warnings
  const expectedParts = entries.filter((e) => e.method === 8).map((e) => e.path);
  assert.deepEqual(extracted.map((f) => f.path), expectedParts);
  assert.deepEqual(warnings.map((w) => w.entry), ["unsupported_05.CATPart", "unsupported_11.CATPart"]);
  assert.equal(progress.length, entries.length);
  assert.deepEqual(
    progress.map((p) => p.completed),
    Array.from({ length: entries.length }, (_, i) => i + 1)
  );
  assert.ok(progress.every((p) => p.total === entries.length));
});

/* -------------------------------------------------------------------------- */
/* Test 29: Concurrent maxTotalBytes Budget Enforcement with Forged Headers   */
/* -------------------------------------------------------------------------- */
test("unpackZip enforces cumulative maxTotalBytes across concurrent DEFLATE tasks", async () => {
  // 6 entries * 4096 bytes = 24576 bytes total; forge header uncompressedSize to 16 bytes
  const rawEntries = Array.from({ length: 6 }, (_, i) => ({
    path: `p${i}.CATPart`,
    content: Buffer.alloc(4096, 0x30 + i),
    method: 8,
  }));
  const zipBuf = Buffer.from(createSyntheticZip(rawEntries));

  // Forge uncompressedSize to 16 in every local header and CDFH
  let pos = 0;
  while ((pos = zipBuf.indexOf(Buffer.from([0x50, 0x4b, 0x03, 0x04]), pos)) !== -1) {
    zipBuf.writeUInt32LE(16, pos + 22);
    pos += 4;
  }
  pos = 0;
  while ((pos = zipBuf.indexOf(Buffer.from([0x50, 0x4b, 0x01, 0x02]), pos)) !== -1) {
    zipBuf.writeUInt32LE(16, pos + 24);
    pos += 4;
  }

  await assert.rejects(
    async () =>
      unpackZip(new Uint8Array(zipBuf), {
        concurrency: 4,
        maxTotalBytes: 10000,
      }),
    (err) => err instanceof ZipLimitError && err.code === "MAX_TOTAL_BYTES"
  );
});

async function run() {
  console.log("Running VirtualFileCatalog & Ingestion Coordinator test suite...\n");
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
  console.log(`\nAll ${passed}/${tests.length} tests passed successfully.`);
}

run();
