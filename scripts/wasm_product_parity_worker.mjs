// The shipped-WASM side of scripts/wasm_product_parity.py (#1302):
// load the exact viewer bundle (site/viewer/pkg, byte-identical to port/pkg)
// in Node, decode every .CATProduct path read from stdin (one per line) with
// decode_product_structure, and print one JSON line per path.
import { readFileSync } from "node:fs";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const pkgDir = process.argv[2] || join(here, "..", "site", "viewer", "pkg");
const { initSync, decode_product_structure } = await import(join(pkgDir, "port.js"));
initSync({ module: readFileSync(join(pkgDir, "port_bg.wasm")) });

const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
for await (const path of lines) {
  if (!path) continue;
  let row;
  try {
    const doc = decode_product_structure(readFileSync(path));
    row = { path, ok: true, doc };
  } catch (err) {
    const cls = err && typeof err === "object" && "error_class" in err ? err.error_class : null;
    row = { path, ok: false, error_class: cls, raw: cls ? null : String(err) };
  }
  process.stdout.write(JSON.stringify(row) + "\n");
}
