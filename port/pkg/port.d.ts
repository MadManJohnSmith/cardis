/* tslint:disable */
/* eslint-disable */

/**
 * Compare two decoded triangle meshes locally in WebAssembly.
 *
 * Accepts flat `Float32Array` vertex pools and `Uint32Array` triangle index
 * buffers for Revision A and Revision B plus a spatial tolerance, and returns
 * `{ stats, maskA: Uint8Array, maskB: Uint8Array }` where:
 * - `maskA[i]`: `0` = unchanged, `1` = removed (only in A)
 * - `maskB[j]`: `0` = unchanged, `1` = added (only in B)
 *
 * Temporary Rust vectors are dropped sequentially before allocating each JS
 * typed array (mirroring `pack_export_outcome`).
 */
export function compare_meshes(verts_a: Float32Array | number[], tris_a: Uint32Array | number[], verts_b: Float32Array | number[], tris_b: Uint32Array | number[], tolerance: number): any;

/**
 * The §2.3 export entry: the summary plus the typed-array mesh and the
 * additive curve loops, or the classified error thrown. The PLY has no
 * meaning at this boundary — the viewer consumes the arrays directly.
 */
export function decode_export(bytes: Uint8Array | number[]): any;

/**
 * The §2.3 inspect entry: the schema-v1 document for the whole buffer,
 * or the classified error thrown (see the module header). Whole-buffer
 * only — the decode is one pass over the in-memory buffer, the shape
 * the Fidelity harness compares (§2.3's rationale).
 */
export function decode_inspect(bytes: Uint8Array | number[]): any;

/**
 * Combined single-copy viewer entry for opening a ``.CATPart``: copies
 * ``bytes`` into WASM linear memory once, runs both geometry export
 * (omitting duplicate boxed ``no_surface_display`` arrays from the
 * serialized summary) and inspect document decoding on that slice, and
 * returns ``{ export, exportError, inspect, inspectError }`` with
 * independent classified errors for each phase.
 */
export function decode_part(bytes: Uint8Array | number[]): any;

/**
 * The Phase 6 product structure entry point (spec §7.2 of
 * ``docs/specs/phase6-assembly-viewer-spec.md``).
 * Accepts raw bytes of a .CATProduct file and returns the parsed
 * hierarchy, instance list, and transform vectors.
 */
export function decode_product_structure(bytes: Uint8Array | number[]): any;

/**
 * Deterministic SHA-256 source digest of `port/src/`, `port/Cargo.toml`,
 * and `port/Cargo.lock` embedded at build time for cross-OS freshness
 * verification.
 */
export function wasm_source_digest(): string;

export type InitInput = RequestInfo | URL | Response | BufferSource | WebAssembly.Module;

export interface InitOutput {
    readonly memory: WebAssembly.Memory;
    readonly compare_meshes: (a: number, b: number, c: number, d: number, e: number, f: number, g: number, h: number, i: number, j: number) => void;
    readonly decode_export: (a: number, b: number, c: number) => void;
    readonly decode_inspect: (a: number, b: number, c: number) => void;
    readonly decode_part: (a: number, b: number) => any;
    readonly decode_product_structure: (a: number, b: number, c: number) => void;
    readonly wasm_source_digest: (a: number) => void;
    readonly __wbindgen_export: (a: number, b: number) => number;
    readonly __wbindgen_export2: (a: number, b: number, c: number, d: number) => number;
    readonly __wbindgen_export3: (a: number, b: number, c: number) => void;
    readonly __wbindgen_export4: (a: number) => void;
    readonly __wbindgen_export5: () => number;
    readonly __wbindgen_externrefs: WebAssembly.Table;
    readonly __wbindgen_add_to_stack_pointer: (a: number) => number;
    readonly __wbindgen_export6: (a: number) => void;
    readonly __wbindgen_start: () => void;
}

export type SyncInitInput = BufferSource | WebAssembly.Module;

/**
 * Instantiates the given `module`, which can either be bytes or
 * a precompiled `WebAssembly.Module`.
 *
 * @param {{ module: SyncInitInput }} module - Passing `SyncInitInput` directly is deprecated.
 *
 * @returns {InitOutput}
 */
export function initSync(module: { module: SyncInitInput } | SyncInitInput): InitOutput;

/**
 * If `module_or_path` is {RequestInfo} or {URL}, makes a request and
 * for everything else, calls `WebAssembly.instantiate` directly.
 *
 * @param {{ module_or_path: InitInput | Promise<InitInput> }} module_or_path - Passing `InitInput` directly is deprecated.
 *
 * @returns {Promise<InitOutput>}
 */
export default function __wbg_init (module_or_path?: { module_or_path: InitInput | Promise<InitInput> } | InitInput | Promise<InitInput>): Promise<InitOutput>;
