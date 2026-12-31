//! The WASM boundary (spec §2.3 of ``docs/specs/phase5-viewer-
//! spec.md`` and §7.2 of ``docs/specs/phase6-assembly-viewer-
//! spec.md``) — the three whole-buffer entries the viewer drives, no
//! streaming. This module is compiled **only** for
//! ``wasm32-unknown-unknown`` (the ``cdylib`` the viewer ships, §5);
//! the native ``rlib`` the Fidelity harness drives has no JS runtime
//! and never links it. The decode itself is the SAME code the harness
//! proved natively (§2.1: one crate, two targets) — this file is the
//! seam, assembly only: **it performs no decode arithmetic** (the V0
//! lint policy, ``lib.rs``; no ``suboptimal_flops`` allow here).
//!
//! # The three entries (§2.3 and §7.2)
//!
//! - ``decode_inspect(bytes) -> JsValue`` — the schema-v1 inspect
//!   document (what the metadata panel renders), via
//!   :fn:`crate::inspect::build_inspect_document` (the shared document
//!   builder; field order single-sourced with the native CLI seam,
//!   §2.4).
//! - ``decode_export(bytes) -> { summary, vertices: Float32Array,
//!   triangles: Uint32Array, triColors: Uint8Array,
//!   curves: Array<Float32Array>, points: Float32Array,
//!   curveSegments: Uint32Array }`` — the export-summary object, the
//!   pool in walk order, the decoded triangles, the native per-triangle
//!   CATIA RGB colors of the compact see-body route (flat RGB, same
//!   triangle order; empty on every other path), the decoded polyline
//!   loops (the curve-entry point sequences) for the overlay, and the
//!   no-surface display carriers
//!   (a flat f32 xyz point cloud + flat u32 point-index pairs, present
//!   only when the part has no surface; see
//!   ``docs/evidence/2026-11-19-no-surface-fallback.md``). ``curves``
//!   and the two display arrays are **additive and NOT part of the
//!   Fidelity definition** (§2.3; V3 carried ``curves`` on
//!   ``CompositeDecode`` for exactly this handoff) — the PLY never
//!   contains them, and the display arrays live on the summary's
//!   ``no_surface_display`` block so the harness compares them parsed.
//! - ``decode_product_structure(bytes) -> JsValue`` — the Phase 6
//!   assembly product structure document (Ticket P3-V2 under Spec F #45,
//!   §7.2), returning the parsed hierarchy, declared instances, resolution
//!   keys, transform vectors, and classified refusal states via
//!   :fn:`crate::product::parse_product`.
//!
//! # Failure: the classified error object
//!
//! Both entries return ``Result<JsValue, JsValue>``; the ``Err`` value
//! is the classified error object ``{ error_class, detail }`` itself,
//! thrown to the caller by the generated glue (a JS exception whose
//! payload IS that object). The vocabulary is the exact Python
//! error-class vocabulary (§2.3): the geometry classes come from
//! :mod:`crate::geometry::errors` at the twin's raise sites; the
//! inspect seam's short-buffer refusal classifies as
//! ``not-catia-container`` (the Python runner's label for the
//! documented non-container refusal — ``runner.py::_classify_file``;
//! see the ``inspect`` module header). One boundary-specific arm: an EMPTY
//! buffer on ``decode_export`` — the twin's ``mmap`` refuses an empty
//! file with an unclassified ``ValueError`` (the native CLI mirrors it
//! with a panic, exiting the 0/1 seam contract) — is classified
//! ``crash`` here instead, because the viewer must display a failure,
//! never a blank screen (§5) and a wasm trap is not a classified
//! error. The ``detail`` prose is never compared byte-wise (§3.2) and
//! cites the violated claim.
//!
//! # The typed arrays (§2.3) and the one narrowing
//!
//! ``vertices``/``triangles`` are real typed arrays (the viewer
//! consumes them directly — a JSON round-trip per mesh is waste; the
//! JSON contract lives where it is measured, the native CLI, §2.3).
//! The boundary's ONLY numeric operation is the exact narrowing
//! ``f64 -> f32`` of the pool coordinates: the decode widened every
//! coordinate once at load, f32 -> f64 (§2.2's widening point,
//! ``pool.rs``), so the f64 holds the f32 value exactly and ``as f32``
//! recovers it bit-exactly — no rounding decision is made here. The
//! summary crosses as a ``JsValue`` via ``serde_wasm_bindgen`` (the
//! §2.3-prescribed dependency; no string intermediate).
//!
//! # Dependencies added at V4 (§2.3; recorded on ticket #43)
//!
//! ``serde_wasm_bindgen`` — the §2.3-prescribed summary conversion;
//! ``js-sys`` — the typed-array constructors the §2.3 shapes require
//! (same wasm-bindgen family, same release cadence). No other crates.

use wasm_bindgen::prelude::*;

use js_sys::{Array, Float32Array, Object, Uint8Array, Uint32Array};

use crate::geometry::errors::IO_ERROR;
use crate::geometry::export::{ExportOutcome, export_data};
use crate::geometry::properties::compute_mass_properties_from_flags;
// The "crash" class: the Python side's own classification for an
// exception raised while producing an output (``runner.py::
// _classify_file``); the inspect module owns the constant with the
// citation. Used here for the boundary's own failure arms (a summary
// that cannot serialize; ``decode_export``'s empty-file arm, the twin's
// unclassified ValueError — same runner classification).
use crate::inspect::{INSPECT_CRASH, build_inspect_document};
use crate::mesh_diff::{MeshDiffOutcome, compare_meshes as compare_meshes_core};
use crate::product::parse_product;
use serde::Serialize;
use serde_wasm_bindgen::to_value;

/// The classified error object ``{ error_class, detail }`` (§2.3's
/// exact shape) as a ``JsValue``. Built by property assignment — a
/// two-string-field object cannot fail to construct, so the failure
/// path has no failure path of its own.
fn classified_error(error_class: &str, detail: &str) -> JsValue {
    let error = Object::new();
    js_sys::Reflect::set(
        &error,
        &JsValue::from_str("error_class"),
        &JsValue::from_str(error_class),
    )
    .expect("a fresh Object accepts a string-keyed property");
    js_sys::Reflect::set(
        &error,
        &JsValue::from_str("detail"),
        &JsValue::from_str(detail),
    )
    .expect("a fresh Object accepts a string-keyed property");
    error.into()
}

fn decode_inspect_inner(bytes: &[u8]) -> Result<JsValue, JsValue> {
    match build_inspect_document(bytes) {
        Ok(document) => to_value(&document).map_err(|err| {
            classified_error(
                INSPECT_CRASH,
                &format!("cannot serialize the inspect document: {err}"),
            )
        }),
        Err(refusal) => Err(classified_error(refusal.error_class, &refusal.detail)),
    }
}

/// Convert an owned [`ExportOutcome`] into the JS result object,
/// destructuring and dropping each Rust buffer sequentially before
/// allocating the next typed array.
///
/// When ``omit_display_arrays`` is true (the combined ``decode_part``
/// viewer entry), ``no_surface_display.points`` and
/// ``no_surface_display.curve_segments`` are moved into typed arrays
/// before serializing ``summary`` and omitted from the serialized
/// ``summary.no_surface_display`` object so they are never boxed twice.
/// When false (``decode_export``), ``summary`` is serialized unchanged
/// so ``scripts/wasm_parity.py`` compares parsed summary equality
/// against the Python reference.
fn pack_export_outcome(
    outcome: ExportOutcome,
    omit_display_arrays: bool,
) -> Result<JsValue, JsValue> {
    let ExportOutcome {
        mut summary,
        vertices,
        triangles,
        curves,
        tri_colors,
    } = outcome;

    // The summary crosses with serde_json's semantics, the native seam
    // the twin is proven against: maps (the quality block's ``declined``)
    // as plain objects — the default emits an ES2015 ``Map``, which
    // ``Object.keys`` and ``JSON.stringify`` read as empty — and ``None``
    // as ``null`` rather than a missing key (``no_surface_display.block``).
    // Both found by scripts/wasm_parity.py, 2026-11-29.
    let serializer = serde_wasm_bindgen::Serializer::json_compatible();
    let mass_props = compute_mass_properties_from_flags(
        &vertices,
        &triangles,
        summary.mesh.manifold,
        summary.mesh.closed,
        summary.mesh.oriented,
    );
    let mass_properties = mass_props.serialize(&serializer).map_err(|err| {
        classified_error(
            IO_ERROR,
            &format!("cannot serialize mass_properties: {err}"),
        )
    })?;
    let (summary_js, points, curve_segments) = if omit_display_arrays {
        let (points, curve_segments, has_no_surface_display) =
            match summary.no_surface_display.as_mut() {
                Some(block) => {
                    let raw_points = std::mem::take(&mut block.points);
                    let points = {
                        let mut pts_f32 = Vec::with_capacity(raw_points.len());
                        for value in raw_points {
                            pts_f32.push(value as f32);
                        }
                        Float32Array::from(pts_f32.as_slice())
                    };
                    let raw_segments = std::mem::take(&mut block.curve_segments);
                    let curve_segments = Uint32Array::from(raw_segments.as_slice());
                    drop(raw_segments);
                    (points, curve_segments, true)
                }
                None => (
                    Float32Array::new_with_length(0),
                    Uint32Array::new_with_length(0),
                    false,
                ),
            };
        let summary_js = summary.serialize(&serializer).map_err(|err| {
            classified_error(IO_ERROR, &format!("cannot serialize the summary: {err}"))
        })?;
        drop(summary);
        if has_no_surface_display {
            let block_js: Object =
                js_sys::Reflect::get(&summary_js, &JsValue::from_str("no_surface_display"))
                    .expect("summary carries no_surface_display when present")
                    .dyn_into()
                    .expect("no_surface_display is an Object");
            js_sys::Reflect::delete_property(&block_js, &JsValue::from_str("points"))
                .expect("no_surface_display accepts property deletion");
            js_sys::Reflect::delete_property(&block_js, &JsValue::from_str("curve_segments"))
                .expect("no_surface_display accepts property deletion");
        }
        (summary_js, points, curve_segments)
    } else {
        let summary_js = summary.serialize(&serializer).map_err(|err| {
            classified_error(IO_ERROR, &format!("cannot serialize the summary: {err}"))
        })?;
        // The display carriers (2026-11-19, the no-surface fallback): a
        // part with no surface renders its decoded point cloud and its
        // law-pinned curve segments — additive, like ``curves``, and
        // never a surface. The summary's `no_surface_display` block is
        // the single source; the arrays cross narrowed to f32 (already
        // f32-valued: the decode rounds once) / u32 indices.
        let (points, curve_segments) = match summary.no_surface_display {
            Some(block) => {
                let points = {
                    let mut pts_f32 = Vec::with_capacity(block.points.len());
                    for value in block.points {
                        pts_f32.push(value as f32);
                    }
                    Float32Array::from(pts_f32.as_slice())
                };
                let curve_segments = Uint32Array::from(block.curve_segments.as_slice());
                (points, curve_segments)
            }
            None => (
                Float32Array::new_with_length(0),
                Uint32Array::new_with_length(0),
            ),
        };
        (summary_js, points, curve_segments)
    };

    // The exact f64 -> f32 narrowing (module header): the decode's f64s
    // hold widened f32s, so `as f32` is bit-exact recovery, not a
    // rounding decision (§2.2). Consume and drop each Rust vector before
    // allocating the next typed array.
    let vertices_js = {
        let mut xyz = Vec::with_capacity(vertices.len() * 3);
        for (x, y, z) in vertices {
            xyz.push(x as f32);
            xyz.push(y as f32);
            xyz.push(z as f32);
        }
        Float32Array::from(xyz.as_slice())
    };

    let triangles_js = {
        let mut abc = Vec::with_capacity(triangles.len() * 3);
        for (a, b, c) in triangles {
            abc.push(a);
            abc.push(b);
            abc.push(c);
        }
        Uint32Array::from(abc.as_slice())
    };

    // The native per-triangle colors of the compact see-body route
    // (W26, 2026-11-24): flat RGB bytes, same triangle order as
    // ``triangles``. Built directly from the contiguous ``[u8; 3]``
    // slice via ``as_flattened()`` with no intermediate ``Vec<u8>``.
    let tri_colors_js = {
        let arr = Uint8Array::from(tri_colors.as_flattened());
        drop(tri_colors);
        arr
    };

    // The additive curve exposure (§2.3): every dropped curve-entry
    // loop's pre-weld point sequence, in encounter order. Reuses one
    // scratch ``Vec<f32>`` across all curves.
    let curves_js = {
        let out = Array::new();
        let mut scratch: Vec<f32> = Vec::new();
        for curve in curves {
            scratch.clear();
            scratch.reserve(curve.len() * 3);
            for (x, y, z) in curve {
                scratch.push(x as f32);
                scratch.push(y as f32);
                scratch.push(z as f32);
            }
            out.push(&Float32Array::from(scratch.as_slice()).into());
        }
        out
    };

    let result = Object::new();
    js_sys::Reflect::set(&result, &JsValue::from_str("summary"), &summary_js)
        .expect("a fresh Object accepts a string-keyed property");
    js_sys::Reflect::set(&result, &JsValue::from_str("vertices"), &vertices_js.into())
        .expect("a fresh Object accepts a string-keyed property");
    js_sys::Reflect::set(
        &result,
        &JsValue::from_str("triangles"),
        &triangles_js.into(),
    )
    .expect("a fresh Object accepts a string-keyed property");
    js_sys::Reflect::set(
        &result,
        &JsValue::from_str("triColors"),
        &tri_colors_js.into(),
    )
    .expect("a fresh Object accepts a string-keyed property");
    js_sys::Reflect::set(&result, &JsValue::from_str("curves"), &curves_js.into())
        .expect("a fresh Object accepts a string-keyed property");
    js_sys::Reflect::set(&result, &JsValue::from_str("points"), &points.into())
        .expect("a fresh Object accepts a string-keyed property");
    js_sys::Reflect::set(
        &result,
        &JsValue::from_str("curveSegments"),
        &curve_segments.into(),
    )
    .expect("a fresh Object accepts a string-keyed property");
    js_sys::Reflect::set(
        &result,
        &JsValue::from_str("mass_properties"),
        &mass_properties,
    )
    .expect("a fresh Object accepts a string-keyed property");
    Ok(result.into())
}

fn decode_export_inner(bytes: &[u8], omit_display_arrays: bool) -> Result<JsValue, JsValue> {
    if bytes.is_empty() {
        // The twin's mmap refuses an empty file with an unclassified
        // ValueError (the native CLI mirrors it with a panic); here it
        // classifies as the crash class so the viewer displays it
        // (module header).
        return Err(classified_error(
            INSPECT_CRASH,
            "empty buffer: the twin's mmap refuses an empty file \
             (unclassified ValueError; the crash class)",
        ));
    }
    let outcome =
        export_data(bytes).map_err(|exc| classified_error(exc.error_class, &exc.detail))?;
    pack_export_outcome(outcome, omit_display_arrays)
}

/// The §2.3 inspect entry: the schema-v1 document for the whole buffer,
/// or the classified error thrown (see the module header). Whole-buffer
/// only — the decode is one pass over the in-memory buffer, the shape
/// the Fidelity harness compares (§2.3's rationale).
#[wasm_bindgen]
pub fn decode_inspect(bytes: &[u8]) -> Result<JsValue, JsValue> {
    decode_inspect_inner(bytes)
}

/// The §2.3 export entry: the summary plus the typed-array mesh and the
/// additive curve loops, or the classified error thrown. The PLY has no
/// meaning at this boundary — the viewer consumes the arrays directly.
#[wasm_bindgen]
pub fn decode_export(bytes: &[u8]) -> Result<JsValue, JsValue> {
    decode_export_inner(bytes, false)
}

/// Combined single-copy viewer entry for opening a ``.CATPart``: copies
/// ``bytes`` into WASM linear memory once, runs both geometry export
/// (omitting duplicate boxed ``no_surface_display`` arrays from the
/// serialized summary) and inspect document decoding on that slice, and
/// returns ``{ export, exportError, inspect, inspectError }`` with
/// independent classified errors for each phase.
#[wasm_bindgen]
pub fn decode_part(bytes: &[u8]) -> JsValue {
    let (export_val, export_err) = match decode_export_inner(bytes, true) {
        Ok(val) => (val, JsValue::NULL),
        Err(err) => (JsValue::NULL, err),
    };
    let (inspect_val, inspect_err) = match decode_inspect_inner(bytes) {
        Ok(val) => (val, JsValue::NULL),
        Err(err) => (JsValue::NULL, err),
    };

    let result = Object::new();
    js_sys::Reflect::set(&result, &JsValue::from_str("export"), &export_val)
        .expect("a fresh Object accepts a string-keyed property");
    js_sys::Reflect::set(&result, &JsValue::from_str("exportError"), &export_err)
        .expect("a fresh Object accepts a string-keyed property");
    js_sys::Reflect::set(&result, &JsValue::from_str("inspect"), &inspect_val)
        .expect("a fresh Object accepts a string-keyed property");
    js_sys::Reflect::set(&result, &JsValue::from_str("inspectError"), &inspect_err)
        .expect("a fresh Object accepts a string-keyed property");
    result.into()
}

/// The Phase 6 product structure entry point (spec §7.2 of
/// ``docs/specs/phase6-assembly-viewer-spec.md``).
/// Accepts raw bytes of a .CATProduct file and returns the parsed
/// hierarchy, instance list, and transform vectors.
#[wasm_bindgen]
pub fn decode_product_structure(bytes: &[u8]) -> Result<JsValue, JsValue> {
    match parse_product(bytes) {
        Ok(doc) => to_value(&doc).map_err(|err| {
            classified_error(
                IO_ERROR,
                &format!("cannot serialize product structure: {err}"),
            )
        }),
        Err(refusal) => Err(classified_error(refusal.class, &refusal.detail)),
    }
}

/// Deterministic SHA-256 source digest of `port/src/`, `port/Cargo.toml`,
/// and `port/Cargo.lock` embedded at build time for cross-OS freshness
/// verification.
#[wasm_bindgen]
pub fn wasm_source_digest() -> String {
    crate::PORT_SOURCE_DIGEST.to_string()
}

/// Compare two decoded triangle meshes locally in WebAssembly.
///
/// Accepts flat `Float32Array` vertex pools and `Uint32Array` triangle index
/// buffers for Revision A and Revision B plus a spatial tolerance, and returns
/// `{ stats, maskA: Uint8Array, maskB: Uint8Array }` where:
/// - `maskA[i]`: `0` = unchanged, `1` = removed (only in A)
/// - `maskB[j]`: `0` = unchanged, `1` = added (only in B)
///
/// Temporary Rust vectors are dropped sequentially before allocating each JS
/// typed array (mirroring `pack_export_outcome`).
#[wasm_bindgen]
pub fn compare_meshes(
    verts_a: &[f32],
    tris_a: &[u32],
    verts_b: &[f32],
    tris_b: &[u32],
    tolerance: f32,
) -> Result<JsValue, JsValue> {
    let MeshDiffOutcome {
        stats,
        mask_a,
        mask_b,
    } = compare_meshes_core(verts_a, tris_a, verts_b, tris_b, tolerance)
        .map_err(|err| classified_error(err.error_class, &err.detail))?;

    let serializer = serde_wasm_bindgen::Serializer::json_compatible();
    let stats_js = stats.serialize(&serializer).map_err(|err| {
        classified_error(
            IO_ERROR,
            &format!("cannot serialize mesh diff stats: {err}"),
        )
    })?;

    let mask_a_js = {
        let arr = Uint8Array::from(mask_a.as_slice());
        drop(mask_a);
        arr
    };

    let mask_b_js = {
        let arr = Uint8Array::from(mask_b.as_slice());
        drop(mask_b);
        arr
    };

    let result = Object::new();
    js_sys::Reflect::set(&result, &JsValue::from_str("stats"), &stats_js)
        .expect("a fresh Object accepts a string-keyed property");
    js_sys::Reflect::set(&result, &JsValue::from_str("maskA"), &mask_a_js.into())
        .expect("a fresh Object accepts a string-keyed property");
    js_sys::Reflect::set(&result, &JsValue::from_str("maskB"), &mask_b_js.into())
        .expect("a fresh Object accepts a string-keyed property");
    Ok(result.into())
}
