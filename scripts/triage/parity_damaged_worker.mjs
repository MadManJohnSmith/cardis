import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { createInterface } from "node:readline";
const pkg = process.argv[2];
const { initSync, decode_export, decode_inspect } = await import(pkg + "/port.js");
initSync({ module: readFileSync(pkg + "/port_bg.wasm") });
const sha = (t) => createHash("sha256").update(Buffer.from(t.buffer, t.byteOffset, t.byteLength)).digest("hex");
const err = (e) => (e && typeof e === "object" && "error_class" in e ? { ok: false, cls: e.error_class } : { ok: false, cls: "TRAP", raw: String(e) });
const plain = (v) => v instanceof Map ? Object.fromEntries([...v].map(([k, x]) => [k, plain(x)])) : Array.isArray(v) ? v.map(plain) : v && typeof v === "object" ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, plain(x)])) : v;
for await (const path of createInterface({ input: process.stdin, crlfDelay: Infinity })) {
  const data = readFileSync(path);
  const row = {};
  try { row.inspect = { ok: true, doc: plain(decode_inspect(data)) }; } catch (e) { row.inspect = err(e); }
  if (row.inspect.cls !== "TRAP") {
    try { const o = decode_export(data); row.export = { ok: true, doc: plain(o.summary), v: sha(o.vertices), t: sha(o.triangles) }; } catch (e) { row.export = err(e); }
  } else row.export = { ok: false, cls: "skipped" };
  process.stdout.write(JSON.stringify(row) + "\n");
}
