//! The CATProduct structure decode core (Phase 6, Ticket P3-V0 under Spec F #45).
//!
//! Authority: `docs/specs/phase6-assembly-viewer-spec.md` (§2 and §8).
//! Prior evidence: `scripts/triage/p2_pool_pairing.py` and
//! `scripts/triage/p26_instance_binding.py`.

#![allow(clippy::suboptimal_flops)]

pub mod binding;
pub mod framing;
pub mod ownership;
pub mod pairing;
pub mod pool;
pub mod transforms;

pub use binding::{
    BindingMode, IDENTITY_TRANSFORM, PlacementBinding, PlacementStatus, bind_instances,
    bind_name_table, bind_position_layer, compute_bindings, mark_position_layer_undecodable,
};
pub use framing::{
    PoolCandidate, PoolForm, detect_pool_form, extract_r15_instance_names, find_structure_pool,
    scan_framing_candidates, verify_length_law,
};
pub use ownership::{OwnedInstanceRecord, OwnedTreeDocument, own_children, resolve_owned_assembly};
pub use pairing::{
    InstanceRecord, NameTable, PairingClassificationSummary, PairingRule, ProductInstanceRecord,
    classify_pairings, extract_instances, extract_name_table_instances, has_name_table_signature,
    is_constraint_name, read_name_table, separate_instances_and_constraints,
};
pub use pool::{
    BINARY_SENTINEL, ItemKind, PoolItem, decode_pool_texts, is_colon_shape, is_dot_shape, is_token,
    is_uscore_shape, walk_chain,
};
pub use transforms::{
    PositionKind, PositionRecord, TransformRecord, decode_129b_record, decode_r15_matrix_stream,
    is_81b_connector_record, is_129b_magic, is_legacy_129b_claim_record, parse_run_length_floats,
    position_kind_before, scan_modern_transform_records, scan_position_matrix_streams,
    scan_r15_matrix_streams, scan_raw_56b_records,
};

use serde::{Deserialize, Serialize};

/// Document representation of a decoded CATProduct structure (spec §7.1).
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq)]
pub struct ProductStructureDocument {
    pub schema_version: u32,
    pub product_name: String,
    pub detected_version: String,
    pub pool_form: String,
    pub total_instances: usize,
    pub placed_instances: usize,
    pub identity_instances: usize,
    pub instances: Vec<ProductInstanceRecord>,
    pub warnings: Vec<ProductWarning>,
}

/// Type alias for the top-level product structure document.
pub type ProductStructure = ProductStructureDocument;

/// Non-fatal diagnostic warning emitted during product structure decode.
#[derive(Serialize, Deserialize, Debug, Clone, PartialEq, Eq)]
pub struct ProductWarning {
    pub class: String,
    pub detail: String,
}

/// Refusal or decode error during product structure parsing.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ProductError {
    pub class: &'static str,
    pub detail: String,
}

impl core::fmt::Display for ProductError {
    fn fmt(&self, f: &mut core::fmt::Formatter<'_>) -> core::fmt::Result {
        write!(f, "{}: {}", self.class, self.detail)
    }
}

impl std::error::Error for ProductError {}

/// Parse a CATProduct binary buffer into a structured [`ProductStructureDocument`].
pub fn parse_product(data: &[u8]) -> Result<ProductStructureDocument, ProductError> {
    if data.is_empty() {
        return Err(ProductError {
            class: "empty-buffer",
            detail: "cannot decode product structure from 0 bytes".to_string(),
        });
    }
    if data.len() < 32 {
        return Err(ProductError {
            class: "truncated-file",
            detail: format!(
                "buffer too short for CATIA container header: {} bytes",
                data.len()
            ),
        });
    }

    let detected_version = crate::version::detect_version(data).to_string();
    let pool_form = detect_pool_form(data);

    match pool_form {
        PoolForm::Framed => {
            let pool = find_structure_pool(data).ok_or_else(|| ProductError {
                class: "missing-structure-pool",
                detail: "failed to locate valid framed structure pool".to_string(),
            })?;

            let texts = decode_pool_texts(&pool.items);

            // Determine product name from ASMPRODUCT successor, identity block, or fallback
            let mut product_name = String::new();
            for (i, t) in texts.iter().enumerate() {
                if t == "ASMPRODUCT" && i + 1 < texts.len() {
                    let next = &texts[i + 1];
                    if !is_token(next) && !pool::is_class_token(next) && next != BINARY_SENTINEL {
                        product_name.clone_from(next);
                        break;
                    }
                }
            }
            if product_name.is_empty() {
                if let Some(doc_name) = crate::identity::parse_document_name(data) {
                    product_name = doc_name;
                } else {
                    product_name = "Product".to_string();
                }
            }

            let pool_has_position = texts.iter().any(|t| t == "_Position");
            let mut instances = extract_instances(&texts, pool_has_position);
            let mut warnings = Vec::new();

            // V5R26 name-table pools (ticket #68): `_InstanceName` is schema
            // vocabulary and the body is an interned name table, so the marker
            // passes find nothing. The branch fills that gap only (additive).
            if instances.is_empty() && has_name_table_signature(&texts) {
                instances = extract_name_table_instances(&texts).unwrap_or_default();
                // Single-document read: `own(D)` needs the document set, so
                // `n_own` is `None` and the binding stays fail-closed. The
                // S7 placed refinement fires only in the tree walker
                // (`ownership::resolve_owned_assembly`).
                let _n_records = bind_name_table(&mut instances, data, None, None);
                warnings.push(ProductWarning {
                    class: "name-table-v5r26".to_string(),
                    detail: format!(
                        "V5R26 name-table pool: {} interned names enumerated from the pool body",
                        instances.len()
                    ),
                });
                if instances
                    .iter()
                    .any(|inst| inst.placement_status == PlacementStatus::Undecodable)
                {
                    warnings.push(ProductWarning {
                        class: "position-binding-open-v5r26".to_string(),
                        detail: "the document carries _Position transform records but the name \
                                 table has no instance order; placement stays undecodable \
                                 (never identity)"
                            .to_string(),
                    });
                }
            } else {
                // Scan for modern 129b transform records (mirrors Python _bind_framed_instances:
                // bind only from the 129b layer or the header-classified _Position 8d81 layer,
                // never from unclassified R15 matrix streams or raw 56-byte scans).
                let transform_records = scan_modern_transform_records(data);
                let has_modern = !transform_records.is_empty();

                // Bind instances to transforms. When the modern 129b layer is present, the
                // 129b records are constraint/connector frames, NOT placement: if the legacy
                // gate would have placed this file, prefer the `_Position` 8d81 layer and fail
                // closed to undecodable on a count mismatch. Files the legacy gate rejects are
                // not promoted by a bare matrix count (attribution order is not proven there).
                let legacy_mode =
                    compute_bindings(&instances, &transform_records, pool_has_position).1;
                let legacy_would_place = matches!(
                    legacy_mode,
                    BindingMode::Sequential1to1
                        | BindingMode::RootPlusSequential
                        | BindingMode::IdentityDefault
                );
                let positions = if has_modern && pool_has_position && legacy_would_place {
                    scan_position_matrix_streams(data)
                } else {
                    Vec::new()
                };
                let binding_mode = if !positions.is_empty()
                    && instances.iter().any(|inst| inst.has_position_attr)
                {
                    match bind_position_layer(&mut instances, &positions) {
                        Some(mode) => mode,
                        None => {
                            let n_explicit = positions
                                .iter()
                                .filter(|p| p.kind == PositionKind::Explicit)
                                .count();
                            let n_identity = positions.len() - n_explicit;
                            mark_position_layer_undecodable(&mut instances, n_explicit, n_identity);
                            BindingMode::Undecodable
                        }
                    }
                } else {
                    bind_instances(&mut instances, &transform_records, pool_has_position)
                };

                if binding_mode == BindingMode::PositionStream8d81 {
                    warnings.push(ProductWarning {
                    class: "position-stream-8d81".to_string(),
                    detail: format!(
                        "placement bound from the _Position 8d81 layer ({} records; 129-byte layer not used)",
                        positions.len()
                    ),
                });
                }
                if binding_mode == BindingMode::Undecodable {
                    warnings.push(ProductWarning {
                    class: "undecodable-placement".to_string(),
                    detail: format!(
                        "constraint mesh override or unresolvable transform records ({} records for {} instances)",
                        transform_records.len(),
                        instances.len()
                    ),
                });
                }
            }

            let total_instances = instances.len();
            let placed_instances = instances
                .iter()
                .filter(|i| i.placement_status == PlacementStatus::Placed)
                .count();
            let identity_instances = instances
                .iter()
                .filter(|i| i.placement_status == PlacementStatus::Identity)
                .count();

            Ok(ProductStructureDocument {
                schema_version: 1,
                product_name,
                detected_version,
                pool_form: pool_form.as_str().to_string(),
                total_instances,
                placed_instances,
                identity_instances,
                instances,
                warnings,
            })
        }
        PoolForm::R15Ref => {
            let inst_names = extract_r15_instance_names(data);
            let instances: Vec<ProductInstanceRecord> = inst_names
                .into_iter()
                .map(|name| {
                    let part_number = name
                        .rsplit_once('.')
                        .map_or(&name[..], |(stem, _)| stem)
                        .to_string();
                    ProductInstanceRecord {
                        instance_name: name,
                        part_number,
                        pairing_rule: crate::product::pairing::PairingRule::BarePair,
                        has_position_attr: true,
                        placement_status: PlacementStatus::Undecodable,
                        transform: None,
                        object_tag: None,
                        classification_detail: Some("r15-legacy-reference-form".to_string()),
                    }
                })
                .collect();
            let total_instances = instances.len();
            Ok(ProductStructureDocument {
                schema_version: 1,
                product_name: crate::identity::parse_document_name(data)
                    .unwrap_or_else(|| "Product".to_string()),
                detected_version,
                pool_form: pool_form.as_str().to_string(),
                total_instances,
                placed_instances: 0,
                identity_instances: 0,
                instances,
                warnings: vec![ProductWarning {
                    class: "r15-legacy-reference-form".to_string(),
                    detail: "R15 attribute-reference form detected; structure pool is unframed"
                        .to_string(),
                }],
            })
        }
        PoolForm::Unframed => Ok(ProductStructureDocument {
            schema_version: 1,
            product_name: crate::identity::parse_document_name(data)
                .unwrap_or_else(|| "Product".to_string()),
            detected_version,
            pool_form: pool_form.as_str().to_string(),
            total_instances: 0,
            placed_instances: 0,
            identity_instances: 0,
            instances: Vec::new(),
            warnings: vec![ProductWarning {
                class: "unframed-pool".to_string(),
                detail: "no framed structure pool or R15 reference entries found".to_string(),
            }],
        }),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn build_synthetic_product_data(instances_payload: &[u8]) -> Vec<u8> {
        let mut data = vec![0u8; 32];
        data[..8].copy_from_slice(b"V5_CFV2\x00");
        // Embed CNEXTINFOS version token
        data.extend_from_slice(b"\x00\x00CNEXTINFOS\x00\x00B24\x00\x00");

        let tb = 1;
        let pool_span = instances_payload.len();
        let ln = (6 + tb + pool_span) as u32;

        let mut rec = Vec::new();
        rec.extend_from_slice(&framing::FRAME_MARK);
        rec.push(framing::FRAME_TAG_POOL);
        rec.extend_from_slice(&ln.to_le_bytes());
        rec.push(0xbf); // tb=1
        rec.extend_from_slice(instances_payload);

        data.extend_from_slice(&rec);
        data
    }

    fn push_pool_item(payload: &mut Vec<u8>, text: &str) {
        payload.push((text.len() + 1) as u8);
        payload.extend_from_slice(text.as_bytes());
    }

    #[test]
    fn parse_product_empty_buffer_fails_closed() {
        let err = parse_product(&[]).unwrap_err();
        assert_eq!(err.class, "empty-buffer");
    }

    #[test]
    fn parse_product_short_buffer_fails_closed() {
        let err = parse_product(&[0u8; 10]).unwrap_err();
        assert_eq!(err.class, "truncated-file");
    }

    #[test]
    fn parse_synthetic_placed_product() {
        let mut payload = Vec::new();
        payload.push(11);
        payload.extend_from_slice(b"ASMPRODUCT");
        payload.push(9);
        payload.extend_from_slice(b"Product1");
        payload.push(12);
        payload.extend_from_slice(b"_PartNumber");
        payload.push(8);
        payload.extend_from_slice(b"Part001");
        payload.push(14);
        payload.extend_from_slice(b"_InstanceName");
        payload.push(10);
        payload.extend_from_slice(b"Part001.1");
        payload.push(10);
        payload.extend_from_slice(b"_Position");
        payload.push(7);
        payload.extend_from_slice(b"PRDREP");

        let file_data = build_synthetic_product_data(&payload);
        let doc = parse_product(&file_data).unwrap();

        assert_eq!(doc.schema_version, 1);
        assert_eq!(doc.product_name, "Product1");
        assert_eq!(doc.pool_form, "framed");
        assert_eq!(doc.total_instances, 1);
        assert_eq!(doc.placed_instances, 1);
        assert_eq!(doc.identity_instances, 0);
        assert_eq!(doc.instances[0].part_number, "Part001");
        assert_eq!(doc.instances[0].instance_name, "Part001.1");
        assert_eq!(doc.instances[0].pairing_rule, PairingRule::Triple);
        assert!(doc.instances[0].has_position_attr);
        assert_eq!(doc.instances[0].placement_status, "placed");
    }

    #[test]
    fn parse_synthetic_identity_product() {
        // Without _Position
        let mut payload = Vec::new();
        payload.push(11);
        payload.extend_from_slice(b"ASMPRODUCT");
        payload.push(9);
        payload.extend_from_slice(b"Product1");
        payload.push(12);
        payload.extend_from_slice(b"_PartNumber");
        payload.push(8);
        payload.extend_from_slice(b"Part001");
        payload.push(14);
        payload.extend_from_slice(b"_InstanceName");
        payload.push(10);
        payload.extend_from_slice(b"Part001.1");
        payload.push(7);
        payload.extend_from_slice(b"PRDREP");

        let file_data = build_synthetic_product_data(&payload);
        let doc = parse_product(&file_data).unwrap();

        assert_eq!(doc.total_instances, 1);
        assert_eq!(doc.placed_instances, 0);
        assert_eq!(doc.identity_instances, 1);
        assert!(!doc.instances[0].has_position_attr);
        assert_eq!(doc.instances[0].placement_status, "identity");
    }

    #[test]
    fn parse_synthetic_placed_product_with_129b_transform() {
        let mut payload = Vec::new();
        payload.push(11);
        payload.extend_from_slice(b"ASMPRODUCT");
        payload.push(9);
        payload.extend_from_slice(b"Product1");
        payload.push(12);
        payload.extend_from_slice(b"_PartNumber");
        payload.push(8);
        payload.extend_from_slice(b"Part001");
        payload.push(14);
        payload.extend_from_slice(b"_InstanceName");
        payload.push(10);
        payload.extend_from_slice(b"Part001.1");
        payload.push(10);
        payload.extend_from_slice(b"_Position");
        payload.push(7);
        payload.extend_from_slice(b"PRDREP");

        let mut file_data = build_synthetic_product_data(&payload);

        // Append a valid 129-byte transform record: translation, frame rows
        // A/B, the two unit-scale fields, and the bounding box.
        let magic = transforms::RECORD_129B_MAGIC_R20;
        let tag_id: u32 = 42;
        let sep = transforms::SEPARATOR_BYTE;
        let t = [12.5f64, -34.0, 56.78];
        let a = [1.0f64, 0.0, 0.0];
        let b = [0.0f64, 1.0, 0.0];
        let scale = [1.0f64, 1.0];
        let bbox = [10.0f64, 20.0, 30.0, 40.0];

        let mut rec = Vec::with_capacity(129);
        rec.extend_from_slice(&magic);
        rec.extend_from_slice(&tag_id.to_le_bytes());
        rec.push(sep);
        for v in t {
            rec.extend_from_slice(&v.to_le_bytes());
        }
        for v in a {
            rec.extend_from_slice(&v.to_le_bytes());
        }
        for v in b {
            rec.extend_from_slice(&v.to_le_bytes());
        }
        for v in scale {
            rec.extend_from_slice(&v.to_le_bytes());
        }
        for v in bbox {
            rec.extend_from_slice(&v.to_le_bytes());
        }

        file_data.extend_from_slice(&rec);

        let doc = parse_product(&file_data).unwrap();
        assert_eq!(doc.total_instances, 1);
        assert_eq!(doc.placed_instances, 1);
        assert_eq!(doc.identity_instances, 0);
        assert_eq!(doc.instances[0].placement_status, PlacementStatus::Placed);
        assert_eq!(
            doc.instances[0].transform,
            Some([12.5, -34.0, 56.78, 1.0, 0.0, 0.0, 0.0])
        );
        assert_eq!(doc.instances[0].object_tag, Some(42));
        assert!(doc.warnings.is_empty());
    }

    #[test]
    fn parse_synthetic_product_root_plus_sequential() {
        let mut payload = Vec::new();
        push_pool_item(&mut payload, "ASMPRODUCT");
        push_pool_item(&mut payload, "RootAssy");

        // Instance 1: PartA PartA.1 _Position
        push_pool_item(&mut payload, "_PartNumber");
        push_pool_item(&mut payload, "PartA");
        push_pool_item(&mut payload, "_InstanceName");
        push_pool_item(&mut payload, "PartA.1");
        push_pool_item(&mut payload, "_Position");
        push_pool_item(&mut payload, "PRDREP");

        // Instance 2: PartB PartB.1 _Position
        push_pool_item(&mut payload, "_PartNumber");
        push_pool_item(&mut payload, "PartB");
        push_pool_item(&mut payload, "_InstanceName");
        push_pool_item(&mut payload, "PartB.1");
        push_pool_item(&mut payload, "_Position");
        push_pool_item(&mut payload, "PRDREP");

        let mut file_data = build_synthetic_product_data(&payload);

        // Build 3 records (1 root group + 2 instance records)
        let magic = transforms::RECORD_129B_MAGIC_R20;
        let sep = transforms::SEPARATOR_BYTE;

        for (i, t_x) in [0.0f64, 100.0, 200.0].iter().enumerate() {
            let mut rec = Vec::with_capacity(129);
            rec.extend_from_slice(&magic);
            rec.extend_from_slice(&(100u32 + i as u32).to_le_bytes());
            rec.push(sep);
            for v in [*t_x, 0.0f64, 0.0f64] {
                rec.extend_from_slice(&v.to_le_bytes());
            }
            for v in [1.0f64, 0.0f64, 0.0f64] {
                rec.extend_from_slice(&v.to_le_bytes());
            }
            for v in [0.0f64, 1.0f64, 0.0f64] {
                rec.extend_from_slice(&v.to_le_bytes());
            }
            for v in [1.0f64, 1.0f64] {
                rec.extend_from_slice(&v.to_le_bytes());
            }
            for v in [0.0f64; 4] {
                rec.extend_from_slice(&v.to_le_bytes());
            }
            file_data.extend_from_slice(&rec);
        }

        let doc = parse_product(&file_data).unwrap();
        assert_eq!(doc.total_instances, 2);
        assert_eq!(doc.placed_instances, 2);
        assert_eq!(doc.identity_instances, 0);

        // Instance 0 matches record 1 (skip root record 0)
        assert_eq!(doc.instances[0].instance_name, "PartA.1");
        assert_eq!(
            doc.instances[0].transform,
            Some([100.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0])
        );
        assert_eq!(doc.instances[0].object_tag, Some(101));

        // Instance 1 matches record 2
        assert_eq!(doc.instances[1].instance_name, "PartB.1");
        assert_eq!(
            doc.instances[1].transform,
            Some([200.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0])
        );
        assert_eq!(doc.instances[1].object_tag, Some(102));
        assert!(doc.warnings.is_empty());
    }

    #[test]
    fn parse_synthetic_product_undecodable_mesh_anti_masking() {
        let mut payload = Vec::new();
        push_pool_item(&mut payload, "ASMPRODUCT");
        push_pool_item(&mut payload, "MeshAssy");

        // 2 instances with _Position
        for name in &["PartA.1", "PartB.1"] {
            push_pool_item(&mut payload, "_PartNumber");
            push_pool_item(&mut payload, "PartX");
            push_pool_item(&mut payload, "_InstanceName");
            push_pool_item(&mut payload, name);
            push_pool_item(&mut payload, "_Position");
            push_pool_item(&mut payload, "PRDREP");
        }

        let mut file_data = build_synthetic_product_data(&payload);

        // Append 5 records (mismatch with 2 instances -> undecodable constraint mesh)
        let magic = transforms::RECORD_129B_MAGIC_R20;
        let sep = transforms::SEPARATOR_BYTE;
        for i in 0..5 {
            let mut rec = Vec::with_capacity(129);
            rec.extend_from_slice(&magic);
            rec.extend_from_slice(&(i as u32).to_le_bytes());
            rec.push(sep);
            for v in [i as f64, 0.0f64, 0.0f64] {
                rec.extend_from_slice(&v.to_le_bytes());
            }
            for v in [1.0f64, 0.0f64, 0.0f64, 0.0f64] {
                rec.extend_from_slice(&v.to_le_bytes());
            }
            for v in [0.0f64; 4] {
                rec.extend_from_slice(&v.to_le_bytes());
            }
            for v in [0.0f64; 4] {
                rec.extend_from_slice(&v.to_le_bytes());
            }
            file_data.extend_from_slice(&rec);
        }

        let doc = parse_product(&file_data).unwrap();
        assert_eq!(doc.total_instances, 2);
        assert_eq!(doc.placed_instances, 0);
        assert_eq!(doc.identity_instances, 0);

        // Strict Anti-Masking: transform must be None, never origin identity!
        for inst in &doc.instances {
            assert_eq!(inst.placement_status, PlacementStatus::Undecodable);
            assert!(inst.transform.is_none());
        }
        assert!(
            doc.warnings
                .iter()
                .any(|w| w.class == "undecodable-placement")
        );
    }

    #[test]
    fn parse_corpus_coso_root_plus_sequential_if_available() {
        let manifest_dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
        let path = manifest_dir
            .join("../corpus/Apoloo13/ASE_III/diseño_3d/prueba_tensor_cable/coso.CATProduct");
        if !path.exists() {
            return;
        }
        let data = std::fs::read(&path).expect("read coso");
        let doc = parse_product(&data).unwrap();
        assert_eq!(doc.pool_form, "framed");
        assert_eq!(doc.total_instances, 7);
        assert_eq!(doc.placed_instances, 6);
        assert_eq!(doc.identity_instances, 0);
        assert_eq!(
            doc.instances
                .iter()
                .filter(|i| i.placement_status == PlacementStatus::Undecodable)
                .count(),
            1
        );
        assert!(
            doc.warnings
                .iter()
                .any(|w| w.class == "position-stream-8d81")
        );
        // Part5.1 is the identity frame placeholder: undecodable, never identity.
        assert_eq!(doc.instances[1].instance_name, "Part5.1");
        assert_eq!(
            doc.instances[1].placement_status,
            PlacementStatus::Undecodable
        );
        assert!(doc.instances[1].transform.is_none());
        assert!(
            doc.instances[1]
                .classification_detail
                .as_deref()
                .is_some_and(|d| d.contains("constraint/connector placeholder"))
        );
        // The order did not shift: Part5.1.2 keeps the third explicit record.
        assert_eq!(doc.instances[2].instance_name, "Part5.1.2");
        assert_eq!(doc.instances[2].placement_status, PlacementStatus::Placed);
        assert!(doc.instances[2].transform.is_some());
        assert!(
            !doc.warnings
                .iter()
                .any(|w| w.class == "undecodable-placement")
        );
    }

    #[test]
    fn parse_corpus_servo_sts3215_if_available() {
        let manifest_dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
        let path = manifest_dir.join(
            "../corpus/Apoloo13/ASE_III/diseño_3d/lengua/lengua_v2/servo_STS3215_03a v1.CATProduct",
        );
        if !path.exists() {
            return;
        }
        let data = std::fs::read(&path).expect("read servo");
        let doc = parse_product(&data).unwrap();
        assert_eq!(doc.pool_form, "framed");
        assert_eq!(doc.total_instances, 3);
        assert_eq!(doc.placed_instances, 2);
        assert!(
            doc.warnings
                .iter()
                .any(|w| w.class == "position-stream-8d81")
        );
        // The first 2 instances are placed parts with valid transforms
        assert_eq!(doc.instances[0].placement_status, PlacementStatus::Placed);
        assert!(doc.instances[0].transform.is_some());
        assert_eq!(doc.instances[1].placement_status, PlacementStatus::Placed);
        assert!(doc.instances[1].transform.is_some());
        // The root reference has an explicit record (row 3), excluded by precedence.
        assert_eq!(
            doc.instances[2].placement_status,
            PlacementStatus::Undecodable
        );
        assert!(doc.instances[2].transform.is_none());
        assert!(
            doc.instances[2]
                .classification_detail
                .as_deref()
                .is_some_and(|d| d.contains("positional precedence"))
        );
    }

    #[test]
    fn parse_corpus_dictor_product1_if_available() {
        let manifest_dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
        let path = manifest_dir.join("../corpus/Dictor/HaneulMyo/model/Product1.CATProduct");
        if !path.exists() {
            return;
        }
        let data = std::fs::read(&path).expect("read Dictor Product1");
        let doc = parse_product(&data).unwrap();
        assert_eq!(doc.pool_form, "framed");
        assert_eq!(doc.product_name, "Product1");
        // Dictor Product1 declares 3 instances (Part001.1, Part0024.1, Part001.2) and 5 constraints
        assert_eq!(doc.total_instances, 3);
        assert_eq!(doc.instances[0].part_number, "Part001");
        assert_eq!(doc.instances[0].instance_name, "Part001.1");
        assert_eq!(doc.instances[0].pairing_rule, PairingRule::Triple);
        assert!(doc.instances[0].has_position_attr);

        assert_eq!(doc.instances[1].part_number, "Part0024");
        assert_eq!(doc.instances[1].instance_name, "Part0024.1");
        assert_eq!(doc.instances[1].pairing_rule, PairingRule::BarePair);

        assert_eq!(doc.instances[2].part_number, "Part001");
        assert_eq!(doc.instances[2].instance_name, "Part001.2");
        assert_eq!(doc.instances[2].pairing_rule, PairingRule::BarePair);
    }

    #[test]
    fn parse_corpus_lengua_v2_if_available() {
        let manifest_dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
        let path = manifest_dir
            .join("../corpus/Apoloo13/ASE_III/diseño_3d/lengua/lengua_v2/lengua.CATProduct");
        if !path.exists() {
            return;
        }
        let data = std::fs::read(&path).expect("read lengua_v2");
        let doc = parse_product(&data).unwrap();
        assert_eq!(doc.pool_form, "framed");
        assert!(doc.total_instances >= 30);
        // Ensure no constraints leaked into instances
        for inst in &doc.instances {
            assert!(
                !is_constraint_name(&inst.instance_name),
                "constraint {} leaked into instances!",
                inst.instance_name
            );
        }

        // Anti-masking invariant: complex constraint mesh instances must be Undecodable with transform: None
        assert!(
            doc.warnings
                .iter()
                .any(|w| w.class == "undecodable-placement")
        );
        for inst in &doc.instances {
            if inst.has_position_attr {
                assert_eq!(inst.placement_status, PlacementStatus::Undecodable);
                assert!(inst.transform.is_none());
            }
        }
    }

    fn name_table_payload(name: &str, names: &[&str], extra_head: &[&str], bag: bool) -> Vec<u8> {
        let mut payload = Vec::new();
        for text in [
            "CATCatalogManager",
            "catalogManager",
            "catalogLinks",
            "",
            "ASMPRODUCT",
            "ASMProduct",
            "_ViewsList",
            "_Connectors",
            "_RepresentedBy",
            "_Component",
            "_PartNumber",
        ] {
            push_pool_item(&mut payload, text);
        }
        push_pool_item(&mut payload, name);
        for text in extra_head {
            push_pool_item(&mut payload, text);
        }
        for text in [
            "_BagRepsList",
            "_PrdVersion",
            "_PubConnectors",
            "_AttrForLiterals",
            "_RefProduct",
            "_Disciplines",
            "PRDBAGREP",
            "3DIC",
            "_Reps",
            "_InstanceName",
        ] {
            if !bag && (text == "PRDBAGREP" || text == "3DIC") {
                continue;
            }
            push_pool_item(&mut payload, text);
        }
        for text in names {
            push_pool_item(&mut payload, text);
        }
        push_pool_item(&mut payload, "IsRoot");
        payload
    }

    #[test]
    fn parse_name_table_pool_enumerates_identity() {
        let payload = name_table_payload("TableAssembly", &["Widget", "Bracket"], &[], true);
        let file_data = build_synthetic_product_data(&payload);

        let doc = parse_product(&file_data).unwrap();

        assert_eq!(doc.pool_form, "framed");
        assert_eq!(doc.total_instances, 2);
        assert_eq!(doc.placed_instances, 0);
        assert_eq!(doc.identity_instances, 2);
        assert_eq!(doc.instances[0].instance_name, "Widget");
        assert_eq!(doc.instances[0].part_number, "Widget");
        assert_eq!(doc.instances[0].pairing_rule, PairingRule::NameTable);
        assert!(!doc.instances[0].has_position_attr);
        assert_eq!(doc.instances[0].placement_status, PlacementStatus::Identity);
        assert_eq!(doc.instances[0].transform, Some(IDENTITY_TRANSFORM));
        assert!(doc.warnings.iter().any(|w| w.class == "name-table-v5r26"));
        assert!(
            !doc.warnings
                .iter()
                .any(|w| w.class == "position-binding-open-v5r26")
        );
    }

    #[test]
    fn parse_name_table_with_position_records_stays_undecodable() {
        let payload = name_table_payload("PositionedTable", &["Widget", "Bracket"], &[], true);
        let mut file_data = build_synthetic_product_data(&payload);
        file_data.extend_from_slice(&crate::product::transforms::POSITION_EXPLICIT_HEADER);
        file_data.extend_from_slice(&crate::product::transforms::R15_MATRIX_MARKER);
        file_data.extend_from_slice(&[0xE7, 0xE8, 0xE8, 0xE8]);
        file_data.extend_from_slice(&[0xE7, 0xE8, 0xE8, 0xE8]);
        file_data.push(0xE7);
        for v in [12.5f64, 0.0, 14.4] {
            file_data.push(0xE6);
            file_data.extend_from_slice(&v.to_le_bytes());
        }
        file_data.push(0xFE);

        let doc = parse_product(&file_data).unwrap();

        assert_eq!(doc.total_instances, 2);
        assert_eq!(doc.identity_instances, 0);
        for inst in &doc.instances {
            // Anti-masking: never identity when a position record exists.
            assert_eq!(inst.placement_status, PlacementStatus::Undecodable);
            assert!(inst.transform.is_none());
            assert!(inst.has_position_attr);
        }
        assert!(
            doc.warnings
                .iter()
                .any(|w| w.class == "position-binding-open-v5r26")
        );
    }

    #[test]
    fn parse_name_table_gate_rejects_other_generations() {
        let with_mechprod = name_table_payload(
            "MechProduct",
            &["Widget", "Bracket"],
            &["CATMechProdCont"],
            true,
        );
        let doc = parse_product(&build_synthetic_product_data(&with_mechprod)).unwrap();
        assert_eq!(doc.total_instances, 0);
        assert!(!doc.warnings.iter().any(|w| w.class == "name-table-v5r26"));

        let without_bag = name_table_payload("NoBag", &["Widget", "Bracket"], &[], false);
        let doc = parse_product(&build_synthetic_product_data(&without_bag)).unwrap();
        assert_eq!(doc.total_instances, 0);
        assert!(!doc.warnings.iter().any(|w| w.class == "name-table-v5r26"));
    }

    #[test]
    fn parse_name_table_branch_yields_to_the_marker_passes() {
        let payload = name_table_payload(
            "Mixed",
            &["Base", "_InstanceName", "Base.1", "Other"],
            &[],
            true,
        );
        let doc = parse_product(&build_synthetic_product_data(&payload)).unwrap();

        assert_eq!(doc.total_instances, 1);
        assert_eq!(doc.instances[0].instance_name, "Base.1");
        assert_eq!(doc.instances[0].pairing_rule, PairingRule::Triple);
        assert!(!doc.warnings.iter().any(|w| w.class == "name-table-v5r26"));
    }

    #[test]
    fn parse_product_does_not_use_unclassified_r15_or_raw_56b_fallbacks() {
        // #1302.4: without 129b records, parse_product must NOT bind an
        // unclassified 8d 81 matrix (e.g. product-root header) or a raw 56-byte
        // double sequence; it must stay on IdentityDefault like Python.
        let mut payload = Vec::new();
        push_pool_item(&mut payload, "ASMPRODUCT");
        push_pool_item(&mut payload, "NoFallbackAssy");
        push_pool_item(&mut payload, "_PartNumber");
        push_pool_item(&mut payload, "PartA");
        push_pool_item(&mut payload, "_InstanceName");
        push_pool_item(&mut payload, "PartA.1");
        push_pool_item(&mut payload, "_Position");
        push_pool_item(&mut payload, "PRDREP");

        let mut file_data = build_synthetic_product_data(&payload);
        // Append an unclassified 8d 81 matrix (product-root header) with non-zero translation.
        file_data.extend_from_slice(&crate::product::transforms::POSITION_ROOT_HEADER);
        file_data.extend_from_slice(&crate::product::transforms::R15_MATRIX_MARKER);
        file_data.extend_from_slice(&[0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8, 0xE7]);
        for v in [99.0f64, 88.0, 77.0] {
            file_data.push(0xE6);
            file_data.extend_from_slice(&v.to_le_bytes());
        }
        // Also append a raw 56-byte window after offset 0x400 with loose quaternion.
        file_data.resize(0x420, 0);
        for v in [50.0f64, 60.0, 70.0, 1.0, 0.0, 0.0, 0.0] {
            file_data.extend_from_slice(&v.to_le_bytes());
        }

        let doc = parse_product(&file_data).unwrap();
        assert_eq!(doc.total_instances, 1);
        assert_eq!(doc.placed_instances, 1);
        assert_eq!(doc.instances[0].transform, Some(IDENTITY_TRANSFORM));
    }

    #[test]
    fn parse_name_table_clause3_only_stays_undecodable_and_empty_table_omits_warning() {
        // #1302.6 (part 1): single-document name table with Clause-3 identity
        // frame stays fail-closed Undecodable and emits position-binding-open-v5r26.
        let payload = name_table_payload("Clause3Only", &["Widget"], &[], true);
        let mut file_data = build_synthetic_product_data(&payload);
        file_data.extend_from_slice(&crate::product::transforms::POSITION_IDENTITY_HEADER);
        file_data.extend_from_slice(&crate::product::transforms::R15_MATRIX_MARKER);
        file_data.extend_from_slice(&[0xE7, 0xE8, 0xE8, 0xE8]);
        file_data.extend_from_slice(&[0xE7, 0xE8, 0xE8, 0xE8]);
        file_data.extend_from_slice(&[0xE7, 0xE8, 0xE8, 0xE8]);

        let doc = parse_product(&file_data).unwrap();
        assert_eq!(doc.total_instances, 1);
        assert_eq!(doc.identity_instances, 0);
        assert_eq!(
            doc.instances[0].placement_status,
            PlacementStatus::Undecodable
        );
        assert!(doc.instances[0].transform.is_none());
        assert!(
            doc.warnings
                .iter()
                .any(|w| w.class == "position-binding-open-v5r26")
        );

        // #1302.6 (part 2): name table with zero instances does NOT emit
        // position-binding-open-v5r26 even when _Position records are present.
        let empty_payload = name_table_payload("EmptyTable", &[], &[], true);
        let mut empty_data = build_synthetic_product_data(&empty_payload);
        empty_data.extend_from_slice(&crate::product::transforms::POSITION_EXPLICIT_HEADER);
        empty_data.extend_from_slice(&crate::product::transforms::R15_MATRIX_MARKER);
        empty_data.extend_from_slice(&[0xE7, 0xE8, 0xE8, 0xE8]);
        empty_data.extend_from_slice(&[0xE7, 0xE8, 0xE8, 0xE8]);
        empty_data.extend_from_slice(&[0xE7, 0xE8, 0xE8, 0xE8]);

        let empty_doc = parse_product(&empty_data).unwrap();
        assert_eq!(empty_doc.total_instances, 0);
        assert!(
            !empty_doc
                .warnings
                .iter()
                .any(|w| w.class == "position-binding-open-v5r26")
        );
    }
}
