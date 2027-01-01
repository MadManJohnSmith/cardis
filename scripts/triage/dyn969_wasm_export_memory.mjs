// Peak memory of the shipped WASM export of one part (dyn-969): node
// dyn969_wasm_export_memory.mjs <part>. Prints JSON: the wasm linear memory
// after the call (it never shrinks, so this is its peak), seconds and ok.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const pkg = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "port", "pkg");
const { initSync, decode_export } = await import(join(pkg, "port.js"));
const wasm = initSync({ module: readFileSync(join(pkg, "port_bg.wasm")) });

const bytes = readFileSync(process.argv[2]);
const start = performance.now();
let ok = true;
try {
  decode_export(bytes);
} catch {
  ok = false;
}
const seconds = (performance.now() - start) / 1000;
console.log(JSON.stringify({ wasm_bytes: wasm.memory.buffer.byteLength, seconds, ok }));
