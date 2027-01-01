//! The wasm-bindgen Node tests (spec §7 step 6 of
//! ``docs/specs/phase5-viewer-spec.md``): CI *runs* the shipped WASM
//! artifact headlessly — not merely builds it — catching
//! wasm-linkage-only bugs the native runs cannot see. The subset is the
//! §7 shape: the canonical store + corrupted variants (one per
//! classified class) + the composite curve-entry shape (the §2.3 curve
//! exposure at the boundary) + the short-file inspect refusal (the
//! ``not-catia-container`` label, N-104).
//!
//! The fixture bytes are the GENERATED source arrays in
//! ``tests/fixtures/mod.rs`` (``scripts/gen_wasm_fixture_data.py``; the
//! binary guard forbids committed fixture binaries and the Node
//! harness has no fs) — the same generator the fixture-mode Fidelity
//! harness drives, so the subset is the real A2 bytes, and
//! ``tests/test_wasm_fixture_data.py`` (the Python gate) pins the
//! committed arrays byte-identical to a fresh generation.
//!
//! The expected classes below are the twin's raise-site classes (the
//! same rows the fixture-mode harness compares against Python —
//! captured 2026-11-14 from ``catpart-export`` on the identical bytes).
//! Whole-file ``#![cfg(target_arch = "wasm32")]``: the native test
//! binary compiles empty (no wasm runtime natively); ``wasm-pack test
//! --node`` compiles and runs these under Node.

#![cfg(target_arch = "wasm32")]

mod fixtures;

use wasm_bindgen::prelude::*;
use wasm_bindgen_test::wasm_bindgen_test;

use js_sys::{Array, Float32Array, Object, Reflect, Uint8Array, Uint32Array};
use port::wasm_boundary::{
    decode_export, decode_inspect, decode_part, decode_product_structure, wasm_source_digest,
};
use wasm_bindgen::JsCast;

/// The classified error's ``error_class`` field off a thrown value.
fn error_class(err: &JsValue) -> String {
    Reflect::get(err, &JsValue::from_str("error_class"))
        .expect("the classified error object carries error_class")
        .as_string()
        .expect("error_class is a string")
}

/// The classified error's ``detail`` field (non-empty house convention).
fn error_detail(err: &JsValue) -> String {
    Reflect::get(err, &JsValue::from_str("detail"))
        .expect("the classified error object carries detail")
        .as_string()
        .expect("detail is a string")
}

/// A summary field by name as f64 (counts are numbers across the
/// boundary).
fn summary_f64(summary: &JsValue, field: &str) -> f64 {
    Reflect::get(summary, &JsValue::from_str(field))
        .expect("the summary carries the field")
        .as_f64()
        .expect("the field is a number")
}

#[wasm_bindgen_test]
fn inspect_document_canonical() {
    let doc = decode_inspect(fixtures::GEOMETRY).expect("the canonical fixture inspects");
    assert_eq!(
        Reflect::get(&doc, &JsValue::from_str("schema_version"))
            .unwrap()
            .as_f64(),
        Some(1.0)
    );
    assert_eq!(
        Reflect::get(&doc, &JsValue::from_str("kind"))
            .unwrap()
            .as_string(),
        Some("part".into())
    );
    assert_eq!(
        Reflect::get(&doc, &JsValue::from_str("detected_version"))
            .unwrap()
            .as_string(),
        Some("V5R21SP0HF0".into())
    );
    let containers = Reflect::get(&doc, &JsValue::from_str("containers"))
        .unwrap()
        .dyn_into::<Array>()
        .unwrap();
    assert_eq!(containers.length(), 3);
    let trailer = Reflect::get(&doc, &JsValue::from_str("trailer")).unwrap();
    assert!(!trailer.is_null() && !trailer.is_undefined());
}

#[wasm_bindgen_test]
fn inspect_document_short_file_refuses_not_catia_container() {
    // The A2 table pins short-file -> the documented non-container
    // refusal: the Python runner's ``not-catia-container`` label for
    // its NotACatiaContainerError, on both sides since N-104.
    let err = decode_inspect(fixtures::SHORT_FILE).unwrap_err();
    assert_eq!(error_class(&err), "not-catia-container");
    assert!(
        error_detail(&err).contains("header needs 32 bytes, got 16"),
        "the detail cites the violated claim"
    );
}

#[wasm_bindgen_test]
fn inspect_document_placeholder_stub_refuses_not_catia_container() {
    // N-104: the 11-byte templates/AssemblyTemplate.CATProduct
    // placeholder (dyn-154: its bytes are the word itself) — the same
    // label the Python runner and the native port give it.
    let err = decode_inspect(b"placeholder").unwrap_err();
    assert_eq!(error_class(&err), "not-catia-container");
    assert!(error_detail(&err).contains("header needs 32 bytes, got 11"));
}

#[wasm_bindgen_test]
fn inspect_document_without_magic_is_not_a_catpart() {
    // N-104: the other 5 magic_ok=no files are >= 32 bytes, so they
    // describe and classify kind not-a-catpart (the twin's kind arm).
    let mut bytes = vec![b' '; 40];
    bytes[..8].copy_from_slice(b"It is a ");
    let doc = decode_inspect(&bytes).expect("a 40-byte buffer describes");
    assert_eq!(
        Reflect::get(&doc, &JsValue::from_str("kind"))
            .unwrap()
            .as_string(),
        Some("not-a-catpart".into())
    );
}

#[wasm_bindgen_test]
fn export_canonical_summary_and_typed_arrays() {
    // Captured from catpart-export on the identical bytes (2026-11-14):
    // v 8 / t 12, closed manifold, bbox [0,0,0]-[20,100,60].
    let result = decode_export(fixtures::GEOMETRY).expect("the canonical fixture exports");
    let summary = Reflect::get(&result, &JsValue::from_str("summary")).unwrap();
    assert_eq!(summary_f64(&summary, "vertex_count"), 8.0);
    assert_eq!(summary_f64(&summary, "triangle_count"), 12.0);
    assert_eq!(summary_f64(&summary, "degenerate_triangle_count"), 0.0);
    let mesh = Reflect::get(&summary, &JsValue::from_str("mesh")).unwrap();
    assert_eq!(
        Reflect::get(&mesh, &JsValue::from_str("manifold"))
            .unwrap()
            .as_bool(),
        Some(true)
    );
    assert_eq!(
        Reflect::get(&mesh, &JsValue::from_str("closed"))
            .unwrap()
            .as_bool(),
        Some(true)
    );
    let bbox_max = Reflect::get(&summary, &JsValue::from_str("bounding_box"))
        .unwrap()
        .dyn_into::<Object>()
        .unwrap();
    let max = Reflect::get(&bbox_max, &JsValue::from_str("max"))
        .unwrap()
        .dyn_into::<Array>()
        .unwrap();
    assert_eq!(max.get(0).as_f64(), Some(20.0));
    assert_eq!(max.get(1).as_f64(), Some(100.0));
    assert_eq!(max.get(2).as_f64(), Some(60.0));

    // The typed arrays (§2.3): Float32Array xyz in walk order, Uint32Array
    // triangle soup — real typed arrays, not boxed JS arrays.
    let vertices = Reflect::get(&result, &JsValue::from_str("vertices"))
        .unwrap()
        .dyn_into::<Float32Array>()
        .expect("vertices is a Float32Array");
    assert_eq!(vertices.length(), 24); // 8 vertices x 3
    let triangles = Reflect::get(&result, &JsValue::from_str("triangles"))
        .unwrap()
        .dyn_into::<Uint32Array>()
        .expect("triangles is a Uint32Array");
    assert_eq!(triangles.length(), 36); // 12 triangles x 3
    // The canonical store has no curve-entry loops: the additive
    // §2.3 curves ride empty.
    let curves = Reflect::get(&result, &JsValue::from_str("curves"))
        .unwrap()
        .dyn_into::<Array>()
        .unwrap();
    assert_eq!(curves.length(), 0);
}

#[wasm_bindgen_test]
fn export_composite_curve_exposure_at_the_boundary() {
    // The composite decode's dropped curve-entry loop crosses as one
    // pre-weld polyline loop (§2.3, additive — never in the summary).
    let result = decode_export(fixtures::COMPOSITE_CURVE_ENTRIES)
        .expect("the curve-entry composite fixture exports");
    let summary = Reflect::get(&result, &JsValue::from_str("summary")).unwrap();
    assert_eq!(summary_f64(&summary, "triangle_count"), 12.0);
    let composite = Reflect::get(&summary, &JsValue::from_str("composite")).unwrap();
    assert_eq!(
        Reflect::get(&composite, &JsValue::from_str("loops_curve_entry"))
            .unwrap()
            .as_f64(),
        Some(1.0),
        "one loop still dropped (the summary block the Fidelity harness compares)"
    );
    let curves = Reflect::get(&result, &JsValue::from_str("curves"))
        .unwrap()
        .dyn_into::<Array>()
        .unwrap();
    assert_eq!(curves.length(), 1, "one dropped loop -> one polyline");
    let curve = curves
        .get(0)
        .dyn_into::<Float32Array>()
        .expect("each curve is a Float32Array");
    assert_eq!(curve.length() % 3, 0, "xyz triples");
    assert!(curve.length() >= 6, "a polyline has at least two points");
}

#[wasm_bindgen_test]
fn export_no_surface_display_carriers_at_the_boundary() {
    // The display fallback (2026-11-19): no triangle is ever emitted; the
    // decoded carriers cross as typed arrays — points f32 xyz, the
    // segment index pairs u32 — beside the summary's no_surface_display
    // block (the single source, so the Fidelity harness compares it).
    let result = decode_export(fixtures::NO_SURFACE_POINTS)
        .expect("the point-carrier fixture exports its carriers");
    let summary = Reflect::get(&result, &JsValue::from_str("summary")).unwrap();
    assert_eq!(summary_f64(&summary, "vertex_count"), 0.0);
    assert_eq!(summary_f64(&summary, "triangle_count"), 0.0);
    let block = Reflect::get(&summary, &JsValue::from_str("no_surface_display")).unwrap();
    assert_eq!(
        Reflect::get(&block, &JsValue::from_str("surface"))
            .unwrap()
            .as_bool(),
        Some(false),
        "never presented as a surface"
    );
    assert_eq!(
        Reflect::get(&block, &JsValue::from_str("label"))
            .unwrap()
            .as_string()
            .as_deref(),
        Some("no surface — showing 6 points, 0 curve segments")
    );
    let points = Reflect::get(&result, &JsValue::from_str("points"))
        .unwrap()
        .dyn_into::<Float32Array>()
        .expect("points is a Float32Array");
    assert_eq!(points.length(), 18); // 6 points x 3
    let segments = Reflect::get(&result, &JsValue::from_str("curveSegments"))
        .unwrap()
        .dyn_into::<Uint32Array>()
        .expect("curveSegments is a Uint32Array");
    assert_eq!(segments.length(), 0);

    let result = decode_export(fixtures::NO_SURFACE_CURVES)
        .expect("the curve-carrier fixture exports its carriers");
    let summary = Reflect::get(&result, &JsValue::from_str("summary")).unwrap();
    assert_eq!(summary_f64(&summary, "triangle_count"), 0.0);
    let block = Reflect::get(&summary, &JsValue::from_str("no_surface_display")).unwrap();
    assert_eq!(
        Reflect::get(&block, &JsValue::from_str("curve_segment_count"))
            .unwrap()
            .as_f64(),
        Some(1.0),
        "one law-holding 33 32 record pins one segment"
    );
    let points = Reflect::get(&result, &JsValue::from_str("points"))
        .unwrap()
        .dyn_into::<Float32Array>()
        .expect("points is a Float32Array");
    assert_eq!(points.length(), 9); // P, P+Q, circle center
    let segments = Reflect::get(&result, &JsValue::from_str("curveSegments"))
        .unwrap()
        .dyn_into::<Uint32Array>()
        .expect("curveSegments is a Uint32Array");
    assert_eq!(segments.length(), 2);
    assert_eq!(segments.get_index(0), 0);
    assert_eq!(segments.get_index(1), 1);

    // N-603: an 01 01 list whose references are a clean pool's lex
    // ranks — a 3-point strip and a pair, 5 points and 3 segments (the
    // twin's export of the same bytes, tests/test_no_surface_fallback.py).
    let result = decode_export(fixtures::NO_SURFACE_POLYLINE)
        .expect("the polyline fixture exports its carriers");
    let points = Reflect::get(&result, &JsValue::from_str("points"))
        .unwrap()
        .dyn_into::<Float32Array>()
        .expect("points is a Float32Array");
    assert_eq!(
        points.to_vec(),
        vec![
            0.0, 0.0, 0.0, 10.0, 0.0, 0.0, 10.0, 10.0, 0.0, 0.0, 10.0, 0.0, 10.0, 10.0, 0.0
        ]
    );
    let segments = Reflect::get(&result, &JsValue::from_str("curveSegments"))
        .unwrap()
        .dyn_into::<Uint32Array>()
        .expect("curveSegments is a Uint32Array");
    assert_eq!(segments.to_vec(), vec![0, 1, 1, 2, 3, 4]);
}

#[wasm_bindgen_test]
fn export_classified_failures_match_the_twin_vocabulary() {
    // One corrupted variant per classified class — the exact kebab
    // strings the twin raises on these bytes (fixture-mode harness
    // rows, §3.2).
    let cases: [(&[u8], &str); 4] = [
        (fixtures::BAD_NESTED_MAGIC, "missing-geometry-store"),
        (fixtures::TRUNCATED_POOL, "malformed-pool-group"),
        (fixtures::NAN_COORDS, "malformed-pool-vertex"),
        (fixtures::OUT_OF_RANGE_REFS, "undecoded-variant"),
    ];
    for (bytes, expected) in cases {
        let err = decode_export(bytes).unwrap_err();
        assert_eq!(error_class(&err), expected, "class matches the twin");
        assert!(!error_detail(&err).is_empty(), "detail is non-empty");
    }
    // The store-less short file: the twin's export seam raises
    // missing-geometry-store on it (no CATStdCont block, nothing to
    // probe) — NOT an invented crash class.
    let err = decode_export(fixtures::SHORT_FILE).unwrap_err();
    assert_eq!(error_class(&err), "missing-geometry-store");
}

#[wasm_bindgen_test]
fn export_empty_buffer_classifies_crash() {
    // The twin's mmap refuses an empty file with an unclassified
    // ValueError; the boundary classifies it (the runner's crash
    // class) so the viewer displays it — never a blank screen, never a
    // wasm trap (the module header).
    let err = decode_export(&[]).unwrap_err();
    assert_eq!(error_class(&err), "crash");
    assert!(!error_detail(&err).is_empty());
}

#[wasm_bindgen_test]
fn decode_part_matches_separate_export_and_inspect() {
    let cases: [(&str, &[u8]); 10] = [
        ("geometry", fixtures::GEOMETRY),
        ("composite_curves", fixtures::COMPOSITE_CURVE_ENTRIES),
        ("no_surface_points", fixtures::NO_SURFACE_POINTS),
        ("no_surface_curves", fixtures::NO_SURFACE_CURVES),
        ("no_surface_polyline", fixtures::NO_SURFACE_POLYLINE),
        ("bad_nested_magic", fixtures::BAD_NESTED_MAGIC),
        ("truncated_pool", fixtures::TRUNCATED_POOL),
        ("nan_coords", fixtures::NAN_COORDS),
        ("out_of_range_refs", fixtures::OUT_OF_RANGE_REFS),
        ("short_file", fixtures::SHORT_FILE),
    ];

    for (name, bytes) in cases.into_iter().chain([("empty", &[][..])]) {
        let part = decode_part(bytes);
        let part_export = Reflect::get(&part, &JsValue::from_str("export")).unwrap();
        let part_export_err = Reflect::get(&part, &JsValue::from_str("exportError")).unwrap();
        let part_inspect = Reflect::get(&part, &JsValue::from_str("inspect")).unwrap();
        let part_inspect_err = Reflect::get(&part, &JsValue::from_str("inspectError")).unwrap();

        match decode_export(bytes) {
            Ok(sep_export) => {
                assert!(
                    part_export_err.is_null(),
                    "{name}: expected null exportError"
                );
                assert!(!part_export.is_null(), "{name}: expected non-null export");

                let p_v = Reflect::get(&part_export, &JsValue::from_str("vertices"))
                    .unwrap()
                    .dyn_into::<Float32Array>()
                    .unwrap()
                    .to_vec();
                let s_v = Reflect::get(&sep_export, &JsValue::from_str("vertices"))
                    .unwrap()
                    .dyn_into::<Float32Array>()
                    .unwrap()
                    .to_vec();
                assert_eq!(p_v, s_v, "{name}: vertices mismatch");

                let p_t = Reflect::get(&part_export, &JsValue::from_str("triangles"))
                    .unwrap()
                    .dyn_into::<Uint32Array>()
                    .unwrap()
                    .to_vec();
                let s_t = Reflect::get(&sep_export, &JsValue::from_str("triangles"))
                    .unwrap()
                    .dyn_into::<Uint32Array>()
                    .unwrap()
                    .to_vec();
                assert_eq!(p_t, s_t, "{name}: triangles mismatch");

                let p_c = Reflect::get(&part_export, &JsValue::from_str("triColors"))
                    .unwrap()
                    .dyn_into::<Uint8Array>()
                    .unwrap()
                    .to_vec();
                let s_c = Reflect::get(&sep_export, &JsValue::from_str("triColors"))
                    .unwrap()
                    .dyn_into::<Uint8Array>()
                    .unwrap()
                    .to_vec();
                assert_eq!(p_c, s_c, "{name}: triColors mismatch");

                let p_curves = Reflect::get(&part_export, &JsValue::from_str("curves"))
                    .unwrap()
                    .dyn_into::<Array>()
                    .unwrap();
                let s_curves = Reflect::get(&sep_export, &JsValue::from_str("curves"))
                    .unwrap()
                    .dyn_into::<Array>()
                    .unwrap();
                assert_eq!(p_curves.length(), s_curves.length(), "{name}: curves count");
                for i in 0..p_curves.length() {
                    let pc = p_curves.get(i).dyn_into::<Float32Array>().unwrap().to_vec();
                    let sc = s_curves.get(i).dyn_into::<Float32Array>().unwrap().to_vec();
                    assert_eq!(pc, sc, "{name}: curve[{i}] mismatch");
                }

                let p_pts = Reflect::get(&part_export, &JsValue::from_str("points"))
                    .unwrap()
                    .dyn_into::<Float32Array>()
                    .unwrap()
                    .to_vec();
                let s_pts = Reflect::get(&sep_export, &JsValue::from_str("points"))
                    .unwrap()
                    .dyn_into::<Float32Array>()
                    .unwrap()
                    .to_vec();
                assert_eq!(p_pts, s_pts, "{name}: points mismatch");

                let p_segs = Reflect::get(&part_export, &JsValue::from_str("curveSegments"))
                    .unwrap()
                    .dyn_into::<Uint32Array>()
                    .unwrap()
                    .to_vec();
                let s_segs = Reflect::get(&sep_export, &JsValue::from_str("curveSegments"))
                    .unwrap()
                    .dyn_into::<Uint32Array>()
                    .unwrap()
                    .to_vec();
                assert_eq!(p_segs, s_segs, "{name}: curveSegments mismatch");
            }
            Err(sep_err) => {
                assert!(
                    part_export.is_null(),
                    "{name}: expected null export on error"
                );
                assert!(!part_export_err.is_null(), "{name}: expected exportError");
                assert_eq!(
                    error_class(&part_export_err),
                    error_class(&sep_err),
                    "{name}: export error_class mismatch"
                );
                assert_eq!(
                    error_detail(&part_export_err),
                    error_detail(&sep_err),
                    "{name}: export detail mismatch"
                );
            }
        }

        match decode_inspect(bytes) {
            Ok(sep_doc) => {
                assert!(
                    part_inspect_err.is_null(),
                    "{name}: expected null inspectError"
                );
                assert!(!part_inspect.is_null(), "{name}: expected non-null inspect");
                let p_json = js_sys::JSON::stringify(&part_inspect).unwrap().as_string();
                let s_json = js_sys::JSON::stringify(&sep_doc).unwrap().as_string();
                assert_eq!(p_json, s_json, "{name}: inspect document mismatch");
            }
            Err(sep_err) => {
                assert!(
                    part_inspect.is_null(),
                    "{name}: expected null inspect on error"
                );
                assert!(!part_inspect_err.is_null(), "{name}: expected inspectError");
                assert_eq!(
                    error_class(&part_inspect_err),
                    error_class(&sep_err),
                    "{name}: inspect error_class mismatch"
                );
                assert_eq!(
                    error_detail(&part_inspect_err),
                    error_detail(&sep_err),
                    "{name}: inspect detail mismatch"
                );
            }
        }
    }
}

#[wasm_bindgen_test]
fn decode_part_omits_boxed_no_surface_display_arrays() {
    for (name, bytes, expected_pts_len, expected_segs_len) in [
        (
            "no_surface_points",
            fixtures::NO_SURFACE_POINTS,
            18u32,
            0u32,
        ),
        ("no_surface_curves", fixtures::NO_SURFACE_CURVES, 9u32, 2u32),
        (
            "no_surface_polyline",
            fixtures::NO_SURFACE_POLYLINE,
            15u32,
            6u32,
        ),
    ] {
        let part = decode_part(bytes);
        let export = Reflect::get(&part, &JsValue::from_str("export")).unwrap();
        let summary = Reflect::get(&export, &JsValue::from_str("summary")).unwrap();
        let block = Reflect::get(&summary, &JsValue::from_str("no_surface_display")).unwrap();
        assert!(
            !block.is_null() && !block.is_undefined(),
            "{name}: no_surface_display present"
        );

        // Boxed points and curve_segments arrays are omitted from the viewer summary.
        assert!(
            !Reflect::has(&block, &JsValue::from_str("points")).unwrap(),
            "{name}: summary.no_surface_display must omit boxed points"
        );
        assert!(
            !Reflect::has(&block, &JsValue::from_str("curve_segments")).unwrap(),
            "{name}: summary.no_surface_display must omit boxed curve_segments"
        );

        // Metadata fields remain intact.
        assert!(
            Reflect::get(&block, &JsValue::from_str("label"))
                .unwrap()
                .as_string()
                .is_some(),
            "{name}: label intact"
        );
        assert_eq!(
            Reflect::get(&block, &JsValue::from_str("point_count"))
                .unwrap()
                .as_f64(),
            Some(f64::from(expected_pts_len / 3)),
            "{name}: point_count intact"
        );
        assert_eq!(
            Reflect::get(&block, &JsValue::from_str("curve_segment_count"))
                .unwrap()
                .as_f64(),
            Some(f64::from(expected_segs_len / 2)),
            "{name}: curve_segment_count intact"
        );

        // Typed arrays are returned directly on the export object.
        let points = Reflect::get(&export, &JsValue::from_str("points"))
            .unwrap()
            .dyn_into::<Float32Array>()
            .expect("points is a Float32Array");
        assert_eq!(
            points.length(),
            expected_pts_len,
            "{name}: points typed array length"
        );
        let segments = Reflect::get(&export, &JsValue::from_str("curveSegments"))
            .unwrap()
            .dyn_into::<Uint32Array>()
            .expect("curveSegments is a Uint32Array");
        assert_eq!(
            segments.length(),
            expected_segs_len,
            "{name}: curveSegments typed array length"
        );
    }
}

fn build_synthetic_product_fixture(product_name: &str, part_num: &str, inst_name: &str) -> Vec<u8> {
    let mut payload = Vec::new();
    payload.push((b"ASMPRODUCT".len() + 1) as u8);
    payload.extend_from_slice(b"ASMPRODUCT");
    payload.push((product_name.len() + 1) as u8);
    payload.extend_from_slice(product_name.as_bytes());

    payload.push((b"_PartNumber".len() + 1) as u8);
    payload.extend_from_slice(b"_PartNumber");
    payload.push((part_num.len() + 1) as u8);
    payload.extend_from_slice(part_num.as_bytes());
    payload.push((b"_InstanceName".len() + 1) as u8);
    payload.extend_from_slice(b"_InstanceName");
    payload.push((inst_name.len() + 1) as u8);
    payload.extend_from_slice(inst_name.as_bytes());
    payload.push((b"_Position".len() + 1) as u8);
    payload.extend_from_slice(b"_Position");
    payload.push((b"PRDREP".len() + 1) as u8);
    payload.extend_from_slice(b"PRDREP");

    let mut data = vec![0u8; 32];
    data[..8].copy_from_slice(b"V5_CFV2\x00");
    data.extend_from_slice(b"\x00\x00CNEXTINFOS\x00\x00V5R21SP0HF0\x00\x00");

    let tb = 1;
    let pool_span = payload.len();
    let ln = (6 + tb + pool_span) as u32;

    let mut rec = Vec::new();
    rec.extend_from_slice(&[0xfe, 0x7c]);
    rec.push(0x02);
    rec.extend_from_slice(&ln.to_le_bytes());
    rec.push(0xbf); // tb=1
    rec.extend_from_slice(&payload);

    data.extend_from_slice(&rec);

    // Append 129-byte transform record (RECORD_129B_MAGIC_R20):
    // translation, frame rows A/B, the two unit-scale fields, bounding box.
    let magic = [0xb5, 0x13, 0x27, 0x79];
    let tag_id: u32 = 42;
    let sep = 0x80;
    let t = [12.5f64, -34.0, 56.78];
    let a = [1.0f64, 0.0, 0.0];
    let b = [0.0f64, 1.0, 0.0];
    let scale = [1.0f64, 1.0];
    let bbox = [10.0f64, 20.0, 30.0, 40.0];

    let mut trans_rec = Vec::with_capacity(129);
    trans_rec.extend_from_slice(&magic);
    trans_rec.extend_from_slice(&tag_id.to_le_bytes());
    trans_rec.push(sep);
    for v in t {
        trans_rec.extend_from_slice(&v.to_le_bytes());
    }
    for v in a {
        trans_rec.extend_from_slice(&v.to_le_bytes());
    }
    for v in b {
        trans_rec.extend_from_slice(&v.to_le_bytes());
    }
    for v in scale {
        trans_rec.extend_from_slice(&v.to_le_bytes());
    }
    for v in bbox {
        trans_rec.extend_from_slice(&v.to_le_bytes());
    }

    data.extend_from_slice(&trans_rec);
    data
}

#[wasm_bindgen_test]
fn product_structure_empty_buffer_refuses_empty_buffer() {
    let err = decode_product_structure(&[]).unwrap_err();
    assert_eq!(error_class(&err), "empty-buffer");
    assert!(!error_detail(&err).is_empty());
}

#[wasm_bindgen_test]
fn product_structure_short_buffer_refuses_truncated_file() {
    let err = decode_product_structure(&[0u8; 10]).unwrap_err();
    assert_eq!(error_class(&err), "truncated-file");
    assert!(!error_detail(&err).is_empty());
}

#[wasm_bindgen_test]
fn product_structure_synthetic_valid_decode() {
    let fixture = build_synthetic_product_fixture("AssemblyRoot", "PartA", "PartA.1");
    let doc = decode_product_structure(&fixture).expect("synthetic product fixture decodes");

    assert_eq!(
        Reflect::get(&doc, &JsValue::from_str("schema_version"))
            .unwrap()
            .as_f64(),
        Some(1.0)
    );
    assert_eq!(
        Reflect::get(&doc, &JsValue::from_str("product_name"))
            .unwrap()
            .as_string(),
        Some("AssemblyRoot".into())
    );
    assert_eq!(
        Reflect::get(&doc, &JsValue::from_str("detected_version"))
            .unwrap()
            .as_string(),
        Some("V5R21SP0HF0".into())
    );
    assert_eq!(
        Reflect::get(&doc, &JsValue::from_str("pool_form"))
            .unwrap()
            .as_string(),
        Some("framed".into())
    );
    assert_eq!(
        Reflect::get(&doc, &JsValue::from_str("total_instances"))
            .unwrap()
            .as_f64(),
        Some(1.0)
    );
    assert_eq!(
        Reflect::get(&doc, &JsValue::from_str("placed_instances"))
            .unwrap()
            .as_f64(),
        Some(1.0)
    );
    assert_eq!(
        Reflect::get(&doc, &JsValue::from_str("identity_instances"))
            .unwrap()
            .as_f64(),
        Some(0.0)
    );

    let instances = Reflect::get(&doc, &JsValue::from_str("instances"))
        .unwrap()
        .dyn_into::<Array>()
        .unwrap();
    assert_eq!(instances.length(), 1);

    let inst0 = instances.get(0);
    assert_eq!(
        Reflect::get(&inst0, &JsValue::from_str("instance_name"))
            .unwrap()
            .as_string(),
        Some("PartA.1".into())
    );
    assert_eq!(
        Reflect::get(&inst0, &JsValue::from_str("part_number"))
            .unwrap()
            .as_string(),
        Some("PartA".into())
    );
    assert_eq!(
        Reflect::get(&inst0, &JsValue::from_str("pairing_rule"))
            .unwrap()
            .as_string(),
        Some("triple".into())
    );
    assert_eq!(
        Reflect::get(&inst0, &JsValue::from_str("has_position_attr"))
            .unwrap()
            .as_bool(),
        Some(true)
    );
    assert_eq!(
        Reflect::get(&inst0, &JsValue::from_str("placement_status"))
            .unwrap()
            .as_string(),
        Some("placed".into())
    );
    assert_eq!(
        Reflect::get(&inst0, &JsValue::from_str("object_tag"))
            .unwrap()
            .as_f64(),
        Some(42.0)
    );

    let transform = Reflect::get(&inst0, &JsValue::from_str("transform"))
        .unwrap()
        .dyn_into::<Array>()
        .unwrap();
    assert_eq!(transform.length(), 7);
    assert_eq!(transform.get(0).as_f64(), Some(12.5));
    assert_eq!(transform.get(1).as_f64(), Some(-34.0));
    assert_eq!(transform.get(2).as_f64(), Some(56.78));
    assert_eq!(transform.get(3).as_f64(), Some(1.0));
    assert_eq!(transform.get(4).as_f64(), Some(0.0));
    assert_eq!(transform.get(5).as_f64(), Some(0.0));
    assert_eq!(transform.get(6).as_f64(), Some(0.0));

    let warnings = Reflect::get(&doc, &JsValue::from_str("warnings"))
        .unwrap()
        .dyn_into::<Array>()
        .unwrap();
    assert_eq!(warnings.length(), 0);
}

#[wasm_bindgen_test]
fn product_structure_synthetic_identity_decode() {
    let mut payload = Vec::new();
    payload.push((b"ASMPRODUCT".len() + 1) as u8);
    payload.extend_from_slice(b"ASMPRODUCT");
    payload.push((b"IdentityAssy".len() + 1) as u8);
    payload.extend_from_slice(b"IdentityAssy");

    payload.push((b"_PartNumber".len() + 1) as u8);
    payload.extend_from_slice(b"_PartNumber");
    payload.push((b"PartB".len() + 1) as u8);
    payload.extend_from_slice(b"PartB");
    payload.push((b"_InstanceName".len() + 1) as u8);
    payload.extend_from_slice(b"_InstanceName");
    payload.push((b"PartB.1".len() + 1) as u8);
    payload.extend_from_slice(b"PartB.1");
    payload.push((b"PRDREP".len() + 1) as u8);
    payload.extend_from_slice(b"PRDREP");

    let mut data = vec![0u8; 32];
    data[..8].copy_from_slice(b"V5_CFV2\x00");
    data.extend_from_slice(b"\x00\x00CNEXTINFOS\x00\x00V5R21SP0HF0\x00\x00");

    let tb = 1;
    let pool_span = payload.len();
    let ln = (6 + tb + pool_span) as u32;

    let mut rec = Vec::new();
    rec.extend_from_slice(&[0xfe, 0x7c]);
    rec.push(0x02);
    rec.extend_from_slice(&ln.to_le_bytes());
    rec.push(0xbf);
    rec.extend_from_slice(&payload);
    data.extend_from_slice(&rec);

    let doc = decode_product_structure(&data).expect("identity product fixture decodes");
    assert_eq!(
        Reflect::get(&doc, &JsValue::from_str("total_instances"))
            .unwrap()
            .as_f64(),
        Some(1.0)
    );
    assert_eq!(
        Reflect::get(&doc, &JsValue::from_str("placed_instances"))
            .unwrap()
            .as_f64(),
        Some(0.0)
    );
    assert_eq!(
        Reflect::get(&doc, &JsValue::from_str("identity_instances"))
            .unwrap()
            .as_f64(),
        Some(1.0)
    );

    let instances = Reflect::get(&doc, &JsValue::from_str("instances"))
        .unwrap()
        .dyn_into::<Array>()
        .unwrap();
    let inst0 = instances.get(0);
    assert_eq!(
        Reflect::get(&inst0, &JsValue::from_str("placement_status"))
            .unwrap()
            .as_string(),
        Some("identity".into())
    );
    assert_eq!(
        Reflect::get(&inst0, &JsValue::from_str("has_position_attr"))
            .unwrap()
            .as_bool(),
        Some(false)
    );
}

/// #1300: a LONG item whose u32 length is near `u32::MAX` must stop the walk.
/// On wasm32 `usize` has 32 bits, so `i + 5 + n` used to wrap and panic.
#[wasm_bindgen_test]
fn a_huge_long_item_length_stops_the_walk() {
    for n in [u32::MAX, u32::MAX - 4] {
        let mut data = vec![0x00];
        data.extend_from_slice(&n.to_le_bytes());
        let (items, tiled) = port::product::walk_chain(&data, 0, data.len());
        assert!(items.is_empty());
        assert!(!tiled);
    }
}

/// #1300: the frame length has the same sum. It panicked only with overflow
/// checks on; a release build wrapped and skipped the record.
#[wasm_bindgen_test]
fn a_huge_frame_length_is_not_a_candidate() {
    let mut data = vec![0xFE, 0x7C, 0x02];
    data.extend_from_slice(&u32::MAX.to_le_bytes());
    data.push(0x00);
    assert!(port::product::scan_framing_candidates(&data).is_empty());
}

/// The storage block of `CATPrtCont`, without which no frame is read.
fn prt_cont_block(bytes: &mut Vec<u8>) {
    bytes.extend_from_slice(b"\x34\x12CATStorageProperty");
    bytes.extend_from_slice(&[0u8; 10]);
    bytes.extend_from_slice(b"CATUnicodeString");
    bytes.extend_from_slice(b"\xa0\x02\x00\x00\x00\x00\x34\x0aCATPrtCont");
    bytes.extend_from_slice(&[0u8; 64]);
}

/// Regression test: an 0xE7 framed surface record with count = 0x1FFF_FFFE
/// used to wrap 32-bit usize arithmetic in `framed_brep::surface_extent`
/// and trap out of bounds on wasm32. It must fail closed with
/// `missing-geometry-store`.
#[wasm_bindgen_test]
fn decode_export_overflowing_framed_e7_count_fails_closed() {
    let mut bytes = Vec::new();
    bytes.extend_from_slice(b"V5_CFV2\0");
    bytes.extend_from_slice(&[0u8; 24]);
    prt_cont_block(&mut bytes);
    let mut tail_e7 = vec![0xFFu8; 12];
    tail_e7.extend_from_slice(&0x1FFF_FFFEu32.to_le_bytes());
    tail_e7.extend_from_slice(&[0u8; 12]);
    bytes.extend_from_slice(&[0xB2, 0x03, 0x34, (1 + tail_e7.len()) as u8, 1, 0x80]);
    bytes.extend_from_slice(&tail_e7);
    bytes.extend_from_slice(&[0xB2, 0x03, 0x18, 11, 2, 0x81, 0x81, 0x04]);
    bytes.extend_from_slice(&[0u8; 8]);
    bytes.extend_from_slice(&[0xB2, 0x03, 0x37, 1, 3, 0x80]);
    bytes.extend_from_slice(&[0xB2, 0x03, 0x37, 1, 4, 0x80]);

    let err = decode_export(&bytes).unwrap_err();
    assert_eq!(error_class(&err), "missing-geometry-store");
}

/// A framed plane with a malformed tail is refused. It does not reach the
/// `0xC8` length guard, which the unit tests of `surface_extent` cover.
#[wasm_bindgen_test]
fn decode_export_malformed_framed_plane_fails_closed() {
    let mut bytes = Vec::new();
    bytes.extend_from_slice(b"V5_CFV2\0");
    bytes.extend_from_slice(&[0u8; 24]);
    prt_cont_block(&mut bytes);
    bytes.extend_from_slice(&[0xB2, 0x03, 0x27, 80, 1, 0x80]);
    bytes.extend_from_slice(&[0u8; 79]);
    bytes.extend_from_slice(&[0xB2, 0x03, 0x18, 11, 2, 0x81, 0x81, 0x04]);
    bytes.extend_from_slice(&[0u8; 8]);
    bytes.extend_from_slice(&[0xB2, 0x03, 0x37, 1, 3, 0x80]);
    bytes.extend_from_slice(&[0xB2, 0x03, 0x37, 1, 4, 0x80]);

    let err = decode_export(&bytes).unwrap_err();
    assert_eq!(error_class(&err), "missing-geometry-store");
}

/// Regression test: a self-referential 0x1BF curve record (framed class 0x23)
/// must fail closed with `missing-geometry-store` instead of overflowing the
/// WASM stack in `curve_limit`.
#[wasm_bindgen_test]
fn decode_export_cyclic_framed_curve_fails_closed() {
    let mut bytes = Vec::new();
    bytes.extend_from_slice(b"V5_CFV2\0");
    bytes.extend_from_slice(&[0u8; 24]);
    prt_cont_block(&mut bytes);
    // rec1: 0x23 (CURVE 0x1BF) with refs=[1]
    bytes.extend_from_slice(&[0xB2, 0x03, 0x23, 2, 1, 0x81, 0x81]);
    // rec2: 0x06 (PARAMETER) with refs=[1, 1], tail=[0x14]
    bytes.extend_from_slice(&[0xB2, 0x03, 0x06, 4, 2, 0x82, 0x81, 0x81, 0x14]);
    // rec3, rec4: padding to meet MIN_RUN=4
    bytes.extend_from_slice(&[0xB2, 0x03, 0x60, 1, 3, 0x80]);
    bytes.extend_from_slice(&[0xB2, 0x03, 0x60, 1, 4, 0x80]);

    let err = decode_export(&bytes).unwrap_err();
    assert_eq!(error_class(&err), "missing-geometry-store");
}

#[wasm_bindgen_test]
fn product_structure_1302_keeps_real_parts_and_legacy_129b() {
    // Exercises #1302.9 (Fixture.1, AngleBracket.1, Offset_arm.1 not dropped as
    // constraints) and #1302.5 (legacy unit-quaternion 129b record surviving
    // frame-law failure) across the WASM boundary.
    let mut payload = Vec::new();
    for item in [
        "ASMPRODUCT",
        "ParityAssy",
        "_PartNumber",
        "Fixture",
        "_InstanceName",
        "Fixture.1",
        "_Position",
        "_PartNumber",
        "AngleBracket",
        "_InstanceName",
        "AngleBracket.1",
        "_Position",
        "_PartNumber",
        "Fix",
        "_InstanceName",
        "Fix.1",
        "PRDREP",
    ] {
        payload.push((item.len() + 1) as u8);
        payload.extend_from_slice(item.as_bytes());
    }

    let mut data = vec![0u8; 32];
    data[..8].copy_from_slice(b"V5_CFV2\x00");
    data.extend_from_slice(b"\x00\x00CNEXTINFOS\x00\x00V5R21SP0HF0\x00\x00");

    let tb = 1usize;
    let ln = (6 + tb + payload.len()) as u32;
    data.extend_from_slice(&[0xfe, 0x7c, 0x02]);
    data.extend_from_slice(&ln.to_le_bytes());
    data.push(0xbf);
    data.extend_from_slice(&payload);

    // Two legacy-quaternion 129b records (d7..d10 = 0.0 -> frame law fails).
    for (idx, tx) in [10.0f64, 25.0].iter().enumerate() {
        data.extend_from_slice(&[0xb5, 0x13, 0x27, 0x00]);
        data.extend_from_slice(&(100u32 + idx as u32).to_le_bytes());
        data.push(0x80);
        for v in [*tx, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0] {
            data.extend_from_slice(&v.to_le_bytes());
        }
        for _ in 0..8 {
            data.extend_from_slice(&0.0f64.to_le_bytes());
        }
    }

    let doc = decode_product_structure(&data).expect("product decodes over WASM");
    assert_eq!(
        Reflect::get(&doc, &JsValue::from_str("total_instances"))
            .unwrap()
            .as_f64(),
        Some(2.0)
    );
    assert_eq!(
        Reflect::get(&doc, &JsValue::from_str("placed_instances"))
            .unwrap()
            .as_f64(),
        Some(2.0)
    );
    let instances = Reflect::get(&doc, &JsValue::from_str("instances"))
        .unwrap()
        .dyn_into::<Array>()
        .unwrap();
    assert_eq!(
        Reflect::get(&instances.get(0), &JsValue::from_str("instance_name"))
            .unwrap()
            .as_string(),
        Some("Fixture.1".into())
    );
    assert_eq!(
        Reflect::get(&instances.get(1), &JsValue::from_str("instance_name"))
            .unwrap()
            .as_string(),
        Some("AngleBracket.1".into())
    );
}

#[wasm_bindgen_test]
fn source_digest_matches_compile_time_constant() {
    let digest = wasm_source_digest();
    assert_eq!(digest.len(), 64);
    assert!(
        digest
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)),
        "expected lowercase hex sha256 digest, got {digest}"
    );
    assert_eq!(digest, port::PORT_SOURCE_DIGEST);
}

#[wasm_bindgen_test]
fn truncated_block_name_header_returns_classified_error() {
    let mut trunc72 = Vec::new();
    trunc72.extend_from_slice(b"V5_CFV2\x00");
    trunc72.extend_from_slice(&[0u8; 24]);
    trunc72.extend_from_slice(b"CATStoragePropertyCATUnicodeString\xa0\x02\x00\x00\x00\x00");
    assert_eq!(trunc72.len(), 72);

    let mut trunc73 = trunc72.clone();
    trunc73.push(0x34);
    assert_eq!(trunc73.len(), 73);

    for payload in [&trunc72, &trunc73] {
        let export_err = decode_export(payload).unwrap_err();
        assert_eq!(error_class(&export_err), "missing-geometry-store");
        assert!(!error_detail(&export_err).is_empty());

        let part = decode_part(payload);
        let part_export = Reflect::get(&part, &JsValue::from_str("export")).unwrap();
        let part_export_err = Reflect::get(&part, &JsValue::from_str("exportError")).unwrap();
        assert!(part_export.is_null());
        assert_eq!(error_class(&part_export_err), "missing-geometry-store");
        assert!(!error_detail(&part_export_err).is_empty());
    }
}

#[wasm_bindgen_test]
fn export_truncated_catprtcont_pool_wrapper_returns_classified_error() {
    let mut payload = Vec::new();
    payload.extend_from_slice(b"V5_CFV2\x00");
    payload.extend_from_slice(&[0u8; 24]);
    payload.extend_from_slice(b"\x34\x12CATStorageProperty");
    payload.extend_from_slice(b"CATUnicodeString\xa0\x02\x00\x00\x00\x00\x34");
    payload.push(b"CATPrtCont".len() as u8);
    payload.extend_from_slice(b"CATPrtCont");
    payload.extend_from_slice(b"\x01\x01\x01\x02\x01\x00");
    payload.extend_from_slice(b"\x10\x24\x04\xff\xff\x00\x00\x00\x01\x06");
    assert_eq!(payload.len(), 102);

    let err = decode_export(&payload).unwrap_err();
    assert_eq!(error_class(&err), "missing-geometry-store");
    assert!(!error_detail(&err).is_empty());
}

#[wasm_bindgen_test]
fn wrapping_store_header_offset_returns_malformed_store_header() {
    // 300-byte buffer: valid 64-byte CB0001..CB__END tail at [0..64),
    // CATStdCont block at [64..116), V5_CFV2\0 header at j=200 with
    // d8n = 0x100000000 - j (wraps j + d8n to 0 on 32-bit wasm32).
    let mut buf = vec![0u8; 300];
    let mut tail = Vec::new();
    tail.extend_from_slice(b"CATIA_V5 CB0001\x00");
    tail.extend_from_slice(&[0u8; 12]);
    for dword in [1u32, 0, 0xE7, 0xE7, 0, 0, 64] {
        tail.extend_from_slice(&dword.to_be_bytes());
    }
    tail.extend_from_slice(b"CB__END\x00");
    assert_eq!(tail.len(), 64);
    buf[..64].copy_from_slice(&tail);

    let block = b"CATStoragePropertyCATUnicodeString\xa0\x02\x00\x00\x00\x00\x34\x0aCATStdCont";
    buf[64..64 + block.len()].copy_from_slice(block);

    let j = 200usize;
    let d8n = 0u32.wrapping_sub(j as u32);
    let d12n = 64u32;
    buf[j..j + 8].copy_from_slice(b"V5_CFV2\x00");
    buf[j + 8..j + 12].copy_from_slice(&d8n.to_be_bytes());
    buf[j + 12..j + 16].copy_from_slice(&d12n.to_be_bytes());
    buf[j + 16..j + 24].copy_from_slice(&[0xff; 8]);
    buf[j + 24..j + 32].copy_from_slice(&[0x00; 8]);

    let export_err = decode_export(&buf).unwrap_err();
    assert_eq!(error_class(&export_err), "malformed-store-header");
    assert!(!error_detail(&export_err).is_empty());

    let part = decode_part(&buf);
    let part_export = Reflect::get(&part, &JsValue::from_str("export")).unwrap();
    let part_export_err = Reflect::get(&part, &JsValue::from_str("exportError")).unwrap();
    assert!(part_export.is_null());
    assert_eq!(error_class(&part_export_err), "malformed-store-header");
    assert!(!error_detail(&part_export_err).is_empty());
}
