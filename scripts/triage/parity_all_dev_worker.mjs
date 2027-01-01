// WASM side of parity_all_dev.py: the shipped viewer bundle's decode_export
// and decode_inspect over each path read from stdin, one JSON line per path.
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const here = dirname(fileURLToPath(import.meta.url));
const pkgDir = join(here, "..", "..", "site", "viewer", "pkg");
const { initSync, decode_export, decode_inspect } = await import(join(pkgDir, "port.js"));
initSync({ module: readFileSync(join(pkgDir, "port_bg.wasm")) });

const sha = (typed) =>
  createHash("sha256")
    .update(Buffer.from(typed.buffer, typed.byteOffset, typed.byteLength))
    .digest("hex");

const attempt = (fn) => {
  try {
    return fn();
  } catch (err) {
    const cls = err && typeof err === "object" && "error_class" in err ? err.error_class : null;
    return { ok: false, error_class: cls, raw: cls ? null : String(err) };
  }
};

const lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
for await (const path of lines) {
  if (!path) continue;
  const bytes = readFileSync(path);
  const inspect = attempt(() => ({ ok: true, document: decode_inspect(bytes) }));
  const exported = attempt(() => {
    const out = decode_export(bytes);
    return {
      ok: true,
      summary: out.summary,
      vertices_sha: sha(out.vertices),
      triangles_sha: sha(out.triangles),
      tri_colors_sha: sha(out.triColors),
      tri_colors_len: out.triColors.length,
    };
  });
  process.stdout.write(JSON.stringify({ inspect, export: exported }) + "\n");
}
