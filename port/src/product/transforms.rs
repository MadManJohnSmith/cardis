//! CATIA V5 transform record decoders (Phase 6, Ticket P3-V1 under Spec F #45).
//!
//! Authority: `docs/specs/phase6-assembly-viewer-spec.md` (§2.4, §5.2).
//! Prior evidence: `scripts/triage/p26_instance_binding.py`, `scripts/triage/p6_r15_position_probe.py`,
//! `docs/evidence/2026-11-16-p26-binding-probe.md`, and `docs/evidence/2026-11-16-r15-position-probe.md`.
//!
//! # Record Architectures
//!
//! 1. **129-byte Modern Transform Record** (R18–R26 `CATCtorProxyCont` / `Cont_*`):
//!    - Bytes `0x00..0x04`: 4-byte Magic (`\xb5\x13\x27\x79` or `\xb5\x03\x27\x79`)
//!    - Bytes `0x04..0x08`: `u32le` OmbObjectTag ID
//!    - Byte `0x08`: Invariant separator byte `0x80`
//!    - Bytes `0x09..0x21`: Translation vector `[tx, ty, tz]` (3 × `f64le`)
//!    - Bytes `0x21..0x39`: Frame row `A` (3 × `f64le`)
//!    - Bytes `0x39..0x51`: Frame row `B` (3 × `f64le`)
//!    - Bytes `0x51..0x61`: Unit/scale fields `d9`, `d10` (2 × `f64le`), both `1.0`
//!    - Bytes `0x61..0x81`: Bounding box sentinels / extents (4 × `f64le`)
//!
//!    `d3..d8` is **not** a quaternion: `A = d3..d5` and `B = d6..d8` are two
//!    orthonormal rows of a right-handed rotation matrix. The third row is
//!    `C = A x B`, so the row-major rotation is `R = [A; B; A x B]` and
//!    `det(R) = +1`. The row convention was pinned empirically against
//!    co-located `8d 81` `_Position` matrices (the only one of the twelve
//!    row/column cyclic completions that matches any non-axis-aligned corpus
//!    rotation). [`TransformRecord`] stores the equivalent w-first quaternion;
//!    [`TransformRecord::rotation_matrix`] recovers `R`.
//!
//! 2. **81-byte Connector Point Record** (`CATCtorProxyCont`):
//!    - Bytes `0x00..0x04`: 4-byte Magic (`\xb5\x13\x0e\x49`)
//!    - Bytes `0x04..0x08`: `u32le` OmbObjectTag ID
//!    - Byte `0x08`: Invariant separator byte `0x80`
//!    - Bytes `0x09..0x51`: Point coordinates (3 × `f64le`), axis direction (4 × `f64le`), limits (2 × `f64le`)
//!    - Identified and filtered out as constraint geometry (never parsed as instance transforms).
//!
//! 3. **R15 Inline Run-Length Matrix Stream** (`8d 81` marker):
//!    - Marker `[0x8d, 0x81]` in attribute stream
//!    - 12 run-length IEEE-754 floats:
//!      - `0xe8`: literal `0.0` (1 byte)
//!      - `0xe7`: literal `1.0` (1 byte)
//!      - `0xe9`: literal `-1.0` (1 byte)
//!      - `0xe6`: literal `f64le` (9 bytes: 1 tag + 8-byte double)
//!    - Floats 0..8: row-major 3x3 proper rotation matrix R (det(R) = +1.0)
//!    - Floats 9..11: 3D translation [Tx, Ty, Tz] in mm
//!    - Matrix R converted to w-first unit quaternion `[qw, qx, qy, qz]`.

#![allow(clippy::suboptimal_flops)]

use serde::{Deserialize, Serialize};

/// Primary magic for 129-byte transform record (`\xb5\x13\x27\x79`).
pub const RECORD_129B_MAGIC_R20: [u8; 4] = [0xb5, 0x13, 0x27, 0x79];
/// Alternative magic for 129-byte transform record (`\xb5\x03\x27\x79`).
pub const RECORD_129B_MAGIC_R20_ALT: [u8; 4] = [0xb5, 0x03, 0x27, 0x79];
/// Magic for 81-byte connector point record (`\xb5\x13\x0e\x49`).
pub const RECORD_81B_MAGIC_R20: [u8; 4] = [0xb5, 0x13, 0x0e, 0x49];

/// Invariant separator byte between header and double-precision array.
pub const SEPARATOR_BYTE: u8 = 0x80;

/// Length of the modern 129-byte transform record.
pub const RECORD_129B_LEN: usize = 129;
/// Length of the 81-byte connector point record.
pub const RECORD_81B_LEN: usize = 81;

/// Unit quaternion gate tolerance: `abs(qw^2 + qx^2 + qy^2 + qz^2 - 1.0) <= 1e-4`.
///
/// Also the orthonormality tolerance for R15 `8d 81` rotation matrices.
pub const QUAT_NORM_TOL: f64 = 1e-4;
/// Strict tolerance for the 129-byte two-row frame and `d9`/`d10` unit fields.
pub const FRAME_TOL: f64 = 1e-4;
/// Historical placement-count gate: `abs(|[d3..d6]|^2 - 1.0) <= 1e-9`.
///
/// The 129-byte layer is a connector/constraint layer, not a placement layer
/// (P3PL-2). The ordinal binding count law was derived on this accidental
/// subset; [`scan_modern_transform_records`] keeps it so coso/servo's
/// `_Position` attribution does not move. [`decode_129b_record`] and
/// [`scan_129b_frame_records`] accept every valid frame.
pub const LEGACY_PLACEMENT_TOL: f64 = 1e-9;
/// Strict spec §2.4 quaternion tolerance for raw 56-byte transform records.
pub const RAW_56B_QUAT_NORM_TOL: f64 = 1e-9;
/// Spec §2.4 minimum non-zero translation magnitude for raw 56-byte transform records (mm).
pub const RAW_56B_TRANSLATION_MIN: f64 = 1e-9;
/// Spec §2.4 maximum physical translation bound for raw 56-byte transform records (mm).
pub const RAW_56B_TRANSLATION_MAX: f64 = 1e6;
/// Maximum physical translation bound (1e7 mm = 10 km).
pub const TRANSLATION_BOUND_MAX: f64 = 1e7;

/// Marker for R15 inline matrix stream: `[0x8d, 0x81]`.
pub const R15_MATRIX_MARKER: [u8; 2] = [0x8d, 0x81];

/// Attribute header immediately preceding an explicit instance `_Position` matrix.
///
/// The 8d81 stream is the `_Position` value layer (P3 position-layer segmentation):
/// the product root carries `e8 e0 07 37`, an explicit instance position
/// `e8 f4 07 37`, and an abbreviated identity position `e9 f4 07 04 37`.
pub const POSITION_EXPLICIT_HEADER: [u8; 4] = [0xe8, 0xf4, 0x07, 0x37];
/// Attribute header immediately preceding an identity attribute frame.
///
/// This header is shared by constraint/connector objects and `_Reps`; it is an
/// ordinal placeholder, not an instance `_Position`.
pub const POSITION_IDENTITY_HEADER: [u8; 5] = [0xe9, 0xf4, 0x07, 0x04, 0x37];
/// Attribute header immediately preceding the product-root position matrix.
pub const POSITION_ROOT_HEADER: [u8; 4] = [0xe8, 0xe0, 0x07, 0x37];

/// Header constant table offset threshold below which fixed false-positives reside.
pub const HEADER_FP_MAX_OFFSET: usize = 0x400;

/// Fixed false-positive patterns in the header constant table (P25-11).
pub const HEADER_FP_PATTERNS: &[[f64; 7]] = &[
    [0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0],
    [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0],
];

/// A decoded CATIA transform record.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct TransformRecord {
    /// 3D Translation vector [tx, ty, tz] in millimeters.
    pub translation: [f64; 3],
    /// Unit rotation quaternion [qw, qx, qy, qz], w-first.
    ///
    /// For a 129-byte record this is the quaternion equivalent of the
    /// two-row frame `R = [A; B; A x B]`, not the raw `d3..d6` payload.
    pub quaternion: [f64; 4],
    /// Persistent OmbObjectTag ID.
    pub tag_id: u32,
    /// Bounding box limits [min_x, max_x, min_y, max_y] or extents.
    pub bounding_box: [f64; 4],
    /// For 129-byte frames: `[d9, d10, 0.0, 0.0]` (both scale fields are 1.0).
    /// Other record families keep their historical flag layout.
    pub flags: [f64; 4],
}

impl TransformRecord {
    /// Construct a new [`TransformRecord`].
    pub fn new(
        translation: [f64; 3],
        quaternion: [f64; 4],
        tag_id: u32,
        bounding_box: [f64; 4],
        flags: [f64; 4],
    ) -> Self {
        Self {
            translation,
            quaternion,
            tag_id,
            bounding_box,
            flags,
        }
    }

    /// Construct a pure placement record with default metadata.
    pub fn from_placement(translation: [f64; 3], quaternion: [f64; 4], tag_id: u32) -> Self {
        Self {
            translation,
            quaternion,
            tag_id,
            bounding_box: [0.0; 4],
            flags: [0.0; 4],
        }
    }

    /// Export the 7-tuple `[tx, ty, tz, qw, qx, qy, qz]`.
    pub fn to_transform_7(&self) -> [f64; 7] {
        [
            self.translation[0],
            self.translation[1],
            self.translation[2],
            self.quaternion[0],
            self.quaternion[1],
            self.quaternion[2],
            self.quaternion[3],
        ]
    }

    /// Check if the quaternion satisfies the unit-norm gate.
    pub fn is_unit_quaternion(&self, tol: f64) -> bool {
        let norm2 = self.quaternion[0] * self.quaternion[0]
            + self.quaternion[1] * self.quaternion[1]
            + self.quaternion[2] * self.quaternion[2]
            + self.quaternion[3] * self.quaternion[3];
        (norm2 - 1.0).abs() <= tol
    }

    /// Row-major 3x3 rotation matrix equivalent to the stored quaternion.
    pub fn rotation_matrix(&self) -> [[f64; 3]; 3] {
        quat_to_mat3(&self.quaternion)
    }

    /// The two `d9`/`d10` unit fields of a decoded 129-byte frame.
    pub fn frame_scale(&self) -> [f64; 2] {
        [self.flags[0], self.flags[1]]
    }
}

/// Row-major 3x3 rotation matrix from a w-first unit quaternion.
///
/// Zero-norm quaternions yield the identity (only malformed records reach
/// this path; [`decode_129b_record`] and [`decode_r15_values`] never do).
pub fn quat_to_mat3(q: &[f64; 4]) -> [[f64; 3]; 3] {
    let norm = (q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]).sqrt();
    if norm <= 1e-12 {
        return [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]];
    }
    let (w, x, y, z) = (q[0] / norm, q[1] / norm, q[2] / norm, q[3] / norm);
    [
        [
            1.0 - 2.0 * (y * y + z * z),
            2.0 * (x * y - z * w),
            2.0 * (x * z + y * w),
        ],
        [
            2.0 * (x * y + z * w),
            1.0 - 2.0 * (x * x + z * z),
            2.0 * (y * z - x * w),
        ],
        [
            2.0 * (x * z - y * w),
            2.0 * (y * z + x * w),
            1.0 - 2.0 * (x * x + y * y),
        ],
    ]
}

/// Build the right-handed rotation `R = [A; B; A x B]` from two rows.
///
/// `None` unless both rows are finite, unit length and mutually orthogonal
/// within `tol`. The third row is their cross product, so `det(R) = +1`.
pub fn frame_to_rotation(a: &[f64; 3], b: &[f64; 3], tol: f64) -> Option<[[f64; 3]; 3]> {
    if !a.iter().chain(b.iter()).all(|v| v.is_finite()) {
        return None;
    }
    if (norm3(a) - 1.0).abs() > tol || (norm3(b) - 1.0).abs() > tol {
        return None;
    }
    if dot3(a, b).abs() > tol {
        return None;
    }
    let c = [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ];
    Some([*a, *b, c])
}

/// Check if a 4-byte slice matches any modern 129-byte transform record magic.
pub fn is_129b_magic(magic: &[u8]) -> bool {
    magic == RECORD_129B_MAGIC_R20 || magic == RECORD_129B_MAGIC_R20_ALT
}

/// The attribute class of an 8d81 matrix in the `_Position` value layer.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum PositionKind {
    /// Explicit instance `_Position` (`e8 f4 07 37`). Decodes to a real transform.
    Explicit,
    /// Abbreviated identity attribute frame (`e9 f4 07 04 37`). Shared by
    /// constraint/connector objects and `_Reps`; it is an ordinal placeholder,
    /// never an instance transform.
    Identity,
}

/// One matrix of the `_Position` value layer, in document order.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct PositionRecord {
    /// Attribute class (explicit or identity).
    pub kind: PositionKind,
    /// Decoded transform record.
    pub transform: TransformRecord,
    /// Byte offset of the `8d 81` marker.
    pub offset: usize,
    /// Raw run-length matrix body (`12` values, `12..=108` bytes), exactly as
    /// encoded after the `8d 81` marker. The `placed` law compares these
    /// bodies byte-for-byte across a document's records.
    pub matrix_body: Vec<u8>,
}

impl PositionRecord {
    /// Export the 7-tuple `[tx, ty, tz, qw, qx, qy, qz]`.
    pub fn to_transform_7(&self) -> [f64; 7] {
        self.transform.to_transform_7()
    }
}

/// Classify the attribute header immediately preceding an `8d 81` marker.
///
/// Returns `None` for the product-root position (`e8 e0 07 37`) and for any
/// other matrix that is not part of the instance `_Position` layer.
pub fn position_kind_before(data: &[u8], marker: usize) -> Option<PositionKind> {
    let pre = &data[..marker];
    if pre.ends_with(&POSITION_IDENTITY_HEADER) {
        Some(PositionKind::Identity)
    } else if pre.ends_with(&POSITION_EXPLICIT_HEADER) {
        Some(PositionKind::Explicit)
    } else {
        None
    }
}

/// Check if a slice starts with the 81-byte connector point record header.
pub fn is_81b_connector_record(buf: &[u8]) -> bool {
    if buf.len() < RECORD_81B_LEN {
        return false;
    }
    buf[0..4] == RECORD_81B_MAGIC_R20 && buf[8] == SEPARATOR_BYTE
}

/// Check if an offset and 7-tuple match the fixed header false-positive table.
pub fn is_header_false_positive(offset: usize, vals: &[f64; 7]) -> bool {
    if offset >= HEADER_FP_MAX_OFFSET {
        return false;
    }
    HEADER_FP_PATTERNS.iter().any(|pat| {
        vals.iter()
            .zip(pat.iter())
            .all(|(a, b)| (a - b).abs() <= 1e-12)
    })
}

/// Decode one 129-byte modern transform record from a slice.
///
/// The payload is `[translation(3), A(3), B(3), d9, d10, extents(4)]`;
/// `A` and `B` are the first two **rows** of the rotation, the third is
/// `A x B`, and the stored [`TransformRecord::quaternion`] is the equivalent
/// w-first quaternion.
///
/// Fails closed (`None`) if:
/// - Buffer length < 129 bytes
/// - Magic is unrecognized
/// - Separator byte at offset 8 is not `0x80`
/// - Any double is non-finite (`NaN` or infinite)
/// - `|A|` or `|B|` differs from 1.0 by more than [`FRAME_TOL`]
/// - `|A . B|` exceeds [`FRAME_TOL`]
/// - `d9` or `d10` differs from 1.0 by more than [`FRAME_TOL`]
/// - Translation exceeds bounds (`abs(t) > 1e7 mm`)
pub fn decode_129b_record(buf: &[u8]) -> Option<TransformRecord> {
    if buf.len() < RECORD_129B_LEN {
        return None;
    }
    if !is_129b_magic(&buf[0..4]) {
        return None;
    }
    if buf[8] != SEPARATOR_BYTE {
        return None;
    }

    let tag_id = u32::from_le_bytes(buf[4..8].try_into().ok()?);

    let mut doubles = [0.0f64; 15];
    for (i, d) in doubles.iter_mut().enumerate() {
        let start = 9 + i * 8;
        let bytes = buf[start..start + 8].try_into().ok()?;
        let val = f64::from_le_bytes(bytes);
        if !val.is_finite() {
            return None;
        }
        *d = val;
    }

    let translation = [doubles[0], doubles[1], doubles[2]];
    // Frame rows: d3..d5 = A (row 0), d6..d8 = B (row 1), d9/d10 = scale.
    let a = [doubles[3], doubles[4], doubles[5]];
    let b = [doubles[6], doubles[7], doubles[8]];
    let scale = [doubles[9], doubles[10]];
    let bounding_box = [doubles[11], doubles[12], doubles[13], doubles[14]];

    // Validate the two-row orthonormal frame and the unit scale fields.
    let rotation = frame_to_rotation(&a, &b, FRAME_TOL)?;
    if scale.iter().any(|v| (v - 1.0).abs() > FRAME_TOL) {
        return None;
    }

    // Validate translation bounds
    for &t in &translation {
        if t.abs() > TRANSLATION_BOUND_MAX {
            return None;
        }
    }

    Some(TransformRecord {
        translation,
        quaternion: mat3_to_quat(&rotation),
        tag_id,
        bounding_box,
        flags: [scale[0], scale[1], 0.0, 0.0],
    })
}

/// Historical placement-count gate for the 129-byte layer.
///
/// `|[d3..d6]|^2 == 1` was the accidental quaternion check under which the
/// ordinal binding count law was derived. It is **not** a validity gate:
/// [`decode_129b_record`] accepts every orthonormal frame. It is retained only
/// inside [`scan_modern_transform_records`] so the connector/constraint layer
/// keeps the same placement-candidate count it had before dyn-61.
fn is_legacy_placement_subset(buf: &[u8]) -> bool {
    let mut norm2 = 0.0;
    for k in 3..7 {
        let start = 9 + k * 8;
        let Ok(bytes) = buf[start..start + 8].try_into() else {
            return false;
        };
        let v = f64::from_le_bytes(bytes);
        norm2 += v * v;
    }
    (norm2 - 1.0).abs() <= LEGACY_PLACEMENT_TOL
}

/// Decode a 129-byte record under the historical placement-count gate.
///
/// Mirrors Python `catpart.fixtures_assembly.parse_129b_transform_records`:
/// gates on the 3-byte prefix (`b5 13 27` or `b5 03 27`), separator `0x80` at
/// offset 8, 15 finite doubles, and `abs(|[d3..d6]|^2 - 1.0) <= 1e-9`.
/// When the record also satisfies [`decode_129b_record`] (canonical two-row
/// frame law), its rotation is decoded from `R = [A; B; A x B]`; otherwise it
/// keeps the historical `d3..d6` quaternion reading.
fn decode_legacy_129b_placement_record(buf: &[u8]) -> Option<TransformRecord> {
    if buf.len() < RECORD_129B_LEN {
        return None;
    }
    if buf[0] != 0xb5 || !matches!(buf[1], 0x13 | 0x03) || buf[2] != 0x27 {
        return None;
    }
    if buf[8] != SEPARATOR_BYTE {
        return None;
    }

    let mut doubles = [0.0f64; 15];
    for (i, d) in doubles.iter_mut().enumerate() {
        let start = 9 + i * 8;
        let bytes = buf[start..start + 8].try_into().ok()?;
        let val = f64::from_le_bytes(bytes);
        if !val.is_finite() {
            return None;
        }
        *d = val;
    }

    if !is_legacy_placement_subset(buf) {
        return None;
    }

    if let Some(frame) = decode_129b_record(buf) {
        return Some(frame);
    }

    let tag_id = u32::from_le_bytes(buf[4..8].try_into().ok()?);
    Some(TransformRecord {
        translation: [doubles[0], doubles[1], doubles[2]],
        quaternion: [doubles[3], doubles[4], doubles[5], doubles[6]],
        tag_id,
        bounding_box: [doubles[11], doubles[12], doubles[13], doubles[14]],
        flags: [doubles[9], doubles[10], 0.0, 0.0],
    })
}

/// Byte-map claim gate for the 129-byte layer, mirroring the Python oracle
/// `catpart.fixtures_assembly.parse_129b_transform_records` exactly: the
/// three magic bytes match, the `0x80` separator is present, all fifteen
/// doubles are finite and the `d3..d6` unit gate holds. It deliberately does
/// **not** apply the two-row frame gates of [`decode_129b_record`]: the byte
/// map must stay in lockstep with the Python oracle, which still classifies
/// by the legacy placement law (dyn-61 kept that subset for `_Position`
/// attribution).
///
/// `buf` must be the 129-byte candidate window.
pub fn is_legacy_129b_claim_record(buf: &[u8]) -> bool {
    if buf.len() < RECORD_129B_LEN {
        return false;
    }
    // The oracle checks the three magic bytes only; byte 3 is unconstrained.
    if buf[0] != 0xb5 || !matches!(buf[1], 0x13 | 0x03) || buf[2] != 0x27 {
        return false;
    }
    if buf[8] != SEPARATOR_BYTE {
        return false;
    }
    let mut norm2 = 0.0;
    for i in 0..15 {
        let start = 9 + i * 8;
        let Ok(bytes) = buf[start..start + 8].try_into() else {
            return false;
        };
        let value = f64::from_le_bytes(bytes);
        if !value.is_finite() {
            return false;
        }
        if (3..7).contains(&i) {
            norm2 += value * value;
        }
    }
    (norm2 - 1.0).abs() <= LEGACY_PLACEMENT_TOL
}

/// Scan a buffer for modern 129-byte transform records.
///
/// This is the legacy **placement** scan: it keeps only the subset accepted by
/// the historical quaternion gate so ordinal attribution (notably coso/servo)
/// is unchanged. Use [`scan_129b_frame_records`] for every decoded frame.
///
/// Automatically identifies and skips 81-byte connector point records (`\xb5\x13\x0e\x49`)
/// as constraint geometry without parsing them as instance transforms.
pub fn scan_modern_transform_records(data: &[u8]) -> Vec<TransformRecord> {
    let mut records = Vec::new();
    let n = data.len();
    let mut i = 0;

    while i + RECORD_81B_LEN <= n {
        // Check for 129-byte record (mirrors Python parse_129b_transform_records)
        if let Some(rec) = data
            .get(i..i + RECORD_129B_LEN)
            .and_then(decode_legacy_129b_placement_record)
        {
            records.push(rec);
            i += RECORD_129B_LEN;
            continue;
        }
        // Check for 81-byte connector point record -> filter as constraint geometry
        if is_81b_connector_record(&data[i..]) {
            i += RECORD_81B_LEN;
            continue;
        }

        i += 1;
    }

    records
}

/// Scan a buffer for every decodable 129-byte frame record.
///
/// Unlike [`scan_modern_transform_records`], this is not restricted to the
/// historical placement subset: it returns all 577/577 valid frames across the
/// dev `CATProduct` corpus (508 `b51327` + 69 `b50327`).
pub fn scan_129b_frame_records(data: &[u8]) -> Vec<TransformRecord> {
    let mut records = Vec::new();
    let n = data.len();
    let mut i = 0;

    while i + RECORD_129B_LEN <= n {
        if let Some(rec) = data
            .get(i..i + RECORD_129B_LEN)
            .and_then(decode_129b_record)
        {
            records.push(rec);
            i += RECORD_129B_LEN;
        } else {
            i += 1;
        }
    }

    records
}

// --- R15 Inline Run-Length Matrix Stream Decoder ------------------------------

/// Parse up to `count` run-length encoded floating point numbers from `stream`.
///
/// Tag grammar:
/// - `0xe8`: literal `0.0` (1 byte)
/// - `0xe7`: literal `1.0` (1 byte)
/// - `0xe9`: literal `-1.0` (1 byte)
/// - `0xe6`: literal `f64le` (9 bytes: 1 tag + 8-byte double)
///
/// Returns `Some((values, bytes_consumed))` if exactly `count` finite floats are decoded.
pub fn parse_run_length_floats(stream: &[u8], count: usize) -> Option<(Vec<f64>, usize)> {
    let mut vals = Vec::with_capacity(count);
    let mut p = 0;

    while p < stream.len() && vals.len() < count {
        let tag = stream[p];
        match tag {
            0xE8 => {
                vals.push(0.0);
                p += 1;
            }
            0xE7 => {
                vals.push(1.0);
                p += 1;
            }
            0xE9 => {
                vals.push(-1.0);
                p += 1;
            }
            0xE6 if p + 9 <= stream.len() => {
                let bytes = stream[p + 1..p + 9].try_into().ok()?;
                let val = f64::from_le_bytes(bytes);
                if !val.is_finite() {
                    return None;
                }
                vals.push(val);
                p += 9;
            }
            0xE6 => return None,
            _ => return None,
        }
    }

    if vals.len() == count {
        Some((vals, p))
    } else {
        None
    }
}

/// Compute 3x3 matrix determinant.
pub fn det3(r: &[[f64; 3]; 3]) -> f64 {
    r[0][0] * (r[1][1] * r[2][2] - r[1][2] * r[2][1])
        - r[0][1] * (r[1][0] * r[2][2] - r[1][2] * r[2][0])
        + r[0][2] * (r[1][0] * r[2][1] - r[1][1] * r[2][0])
}

fn dot3(u: &[f64; 3], v: &[f64; 3]) -> f64 {
    u[0] * v[0] + u[1] * v[1] + u[2] * v[2]
}

fn norm3(u: &[f64; 3]) -> f64 {
    dot3(u, u).sqrt()
}

/// Verify that a 3x3 matrix is a proper rotation (SO(3)):
/// determinant is +1.0, rows have unit norm, and rows are mutually orthogonal.
pub fn is_proper_rotation(r: &[[f64; 3]; 3], tol: f64) -> bool {
    let d = det3(r);
    if (d - 1.0).abs() > tol {
        return false;
    }
    let r1 = &r[0];
    let r2 = &r[1];
    let r3 = &r[2];
    if (norm3(r1) - 1.0).abs() > tol
        || (norm3(r2) - 1.0).abs() > tol
        || (norm3(r3) - 1.0).abs() > tol
    {
        return false;
    }
    if dot3(r1, r2).abs() > tol || dot3(r1, r3).abs() > tol || dot3(r2, r3).abs() > tol {
        return false;
    }
    true
}

/// Convert row-major 3x3 proper rotation matrix to w-first unit quaternion `[qw, qx, qy, qz]`.
///
/// Normalizes the result and pins `qw >= 0.0`.
pub fn mat3_to_quat(r: &[[f64; 3]; 3]) -> [f64; 4] {
    let m00 = r[0][0];
    let m01 = r[0][1];
    let m02 = r[0][2];
    let m10 = r[1][0];
    let m11 = r[1][1];
    let m12 = r[1][2];
    let m20 = r[2][0];
    let m21 = r[2][1];
    let m22 = r[2][2];

    let tr = m00 + m11 + m22;
    let (mut qw, mut qx, mut qy, mut qz) = if tr > 0.0 {
        let s = (tr + 1.0).sqrt() * 2.0;
        (0.25 * s, (m21 - m12) / s, (m02 - m20) / s, (m10 - m01) / s)
    } else if (m00 > m11) && (m00 > m22) {
        let s = (1.0 + m00 - m11 - m22).max(0.0).sqrt() * 2.0;
        ((m21 - m12) / s, 0.25 * s, (m01 + m10) / s, (m02 + m20) / s)
    } else if m11 > m22 {
        let s = (1.0 + m11 - m00 - m22).max(0.0).sqrt() * 2.0;
        ((m02 - m20) / s, (m01 + m10) / s, 0.25 * s, (m12 + m21) / s)
    } else {
        let s = (1.0 + m22 - m00 - m11).max(0.0).sqrt() * 2.0;
        ((m10 - m01) / s, (m02 + m20) / s, (m12 + m21) / s, 0.25 * s)
    };

    let q_norm = (qw * qw + qx * qx + qy * qy + qz * qz).sqrt();
    if q_norm > 1e-12 {
        qw /= q_norm;
        qx /= q_norm;
        qy /= q_norm;
        qz /= q_norm;
    }
    if qw < 0.0 {
        qw = -qw;
        qx = -qx;
        qy = -qy;
        qz = -qz;
    }
    [qw, qx, qy, qz]
}

/// Validate and decode `12` already-parsed run-length values into a transform.
///
/// Floats 0..8 are the row-major rotation R, 9..11 the translation in mm.
fn decode_r15_values(vals: &[f64]) -> Option<([f64; 3], [f64; 4])> {
    let r = [
        [vals[0], vals[1], vals[2]],
        [vals[3], vals[4], vals[5]],
        [vals[6], vals[7], vals[8]],
    ];
    let t = [vals[9], vals[10], vals[11]];

    if !is_proper_rotation(&r, QUAT_NORM_TOL) {
        return None;
    }

    for &coord in &t {
        if coord.abs() > TRANSLATION_BOUND_MAX {
            return None;
        }
    }

    let quat = mat3_to_quat(&r);
    Some((t, quat))
}

/// Decode a 12-element run-length matrix stream from bytes following `[0x8d, 0x81]`.
///
/// Returns `Some(([tx, ty, tz], [qw, qx, qy, qz]))` on success.
pub fn decode_r15_matrix_stream(stream: &[u8]) -> Option<([f64; 3], [f64; 4])> {
    let (vals, _) = parse_run_length_floats(stream, 12)?;
    decode_r15_values(&vals)
}

/// Scan a buffer for R15 inline matrix streams anchored at marker `[0x8d, 0x81]`.
pub fn scan_r15_matrix_streams(data: &[u8]) -> Vec<TransformRecord> {
    let mut records = Vec::new();
    let marker = &R15_MATRIX_MARKER;
    let mut idx = 0;

    while idx + 2 <= data.len() {
        if let Some(pos) = data[idx..]
            .windows(2)
            .position(|w| w == marker)
            .map(|p| idx + p)
        {
            if let Some((t, q)) = decode_r15_matrix_stream(&data[pos + 2..]) {
                records.push(TransformRecord::from_placement(t, q, 0));
            }
            idx = pos + 2;
        } else {
            break;
        }
    }

    records
}

/// Scan the `_Position` value layer: valid `8d 81` matrices whose attribute
/// header is an explicit (`e8 f4 07 37`) or identity (`e9 f4 07 04 37`) instance
/// position. The product-root position (`e8 e0 07 37`) and every other matrix
/// are excluded.
///
/// Records are returned in document order (the serialization order), each with
/// its raw matrix body for the `placed` byte-identity law.
pub fn scan_position_matrix_streams(data: &[u8]) -> Vec<PositionRecord> {
    let mut records = Vec::new();
    let mut idx = 0;

    while idx + 2 <= data.len() {
        let Some(pos) = data[idx..]
            .windows(2)
            .position(|w| w == R15_MATRIX_MARKER)
            .map(|p| idx + p)
        else {
            break;
        };
        if let Some(kind) = position_kind_before(data, pos)
            && let Some((vals, consumed)) = parse_run_length_floats(&data[pos + 2..], 12)
            && let Some((t, q)) = decode_r15_values(&vals)
        {
            records.push(PositionRecord {
                kind,
                transform: TransformRecord::from_placement(t, q, 0),
                offset: pos,
                matrix_body: data[pos + 2..pos + 2 + consumed].to_vec(),
            });
        }
        idx = pos + 2;
    }

    records
}

/// Scan a buffer for raw 56-byte transform records (`[tx, ty, tz, qw, qx, qy, qz]`),
/// filtering out header false positives and denormal phantoms.
pub fn scan_raw_56b_records(data: &[u8]) -> Vec<TransformRecord> {
    const RECORD_BYTES: usize = 56;
    if data.len() < RECORD_BYTES {
        return Vec::new();
    }

    let mut units: Vec<(usize, [f64; 7])> = Vec::new();
    for off in 0..=(data.len() - RECORD_BYTES) {
        let mut vals = [0.0f64; 7];
        let mut all_finite = true;
        for (i, v) in vals.iter_mut().enumerate() {
            let start = off + i * 8;
            if let Ok(b) = data[start..start + 8].try_into() {
                let d = f64::from_le_bytes(b);
                if !d.is_finite() {
                    all_finite = false;
                    break;
                }
                *v = d;
            } else {
                all_finite = false;
                break;
            }
        }
        if !all_finite {
            continue;
        }

        // Header FP rejection
        if is_header_false_positive(off, &vals) {
            continue;
        }

        // Unit quaternion check (spec §2.4: ||q|^2 - 1| <= 1e-9)
        let q = &vals[3..7];
        let norm2 = q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3];
        if (norm2 - 1.0).abs() > RAW_56B_QUAT_NORM_TOL {
            continue;
        }

        // Translation bounds check (spec §2.4: t == 0.0 || 1e-9 <= |t| <= 1e6)
        let t = &vals[0..3];
        if t.iter().any(|&coord| {
            let mag = coord.abs();
            mag != 0.0 && !(RAW_56B_TRANSLATION_MIN..=RAW_56B_TRANSLATION_MAX).contains(&mag)
        }) {
            continue;
        }

        units.push((off, vals));
    }

    // Group overlapping 56-byte windows and keep earliest window
    let mut records = Vec::new();
    let mut i = 0;
    while i < units.len() {
        let mut j = i;
        let mut end = units[i].0 + RECORD_BYTES;
        while j + 1 < units.len() && units[j + 1].0 < end {
            j += 1;
            end = end.max(units[j].0 + RECORD_BYTES);
        }
        let (off, vals) = units[i];
        records.push(TransformRecord::from_placement(
            [vals[0], vals[1], vals[2]],
            [vals[3], vals[4], vals[5], vals[6]],
            off as u32,
        ));
        i = j + 1;
    }

    records
}

#[cfg(test)]
mod tests {
    use super::*;

    struct Synthetic129bSpec {
        magic: [u8; 4],
        id: u32,
        sep: u8,
        t: [f64; 3],
        a: [f64; 3],
        b: [f64; 3],
        scale: [f64; 2],
        bbox: [f64; 4],
    }

    fn build_synthetic_129b(spec: Synthetic129bSpec) -> Vec<u8> {
        let mut rec = Vec::with_capacity(129);
        rec.extend_from_slice(&spec.magic);
        rec.extend_from_slice(&spec.id.to_le_bytes());
        rec.push(spec.sep);
        for v in spec.t {
            rec.extend_from_slice(&v.to_le_bytes());
        }
        for v in spec.a {
            rec.extend_from_slice(&v.to_le_bytes());
        }
        for v in spec.b {
            rec.extend_from_slice(&v.to_le_bytes());
        }
        for v in spec.scale {
            rec.extend_from_slice(&v.to_le_bytes());
        }
        for v in spec.bbox {
            rec.extend_from_slice(&v.to_le_bytes());
        }
        rec
    }

    #[test]
    fn decodes_valid_129b_record_r20_and_alt() {
        let rec_bytes = build_synthetic_129b(Synthetic129bSpec {
            magic: RECORD_129B_MAGIC_R20,
            id: 42,
            sep: SEPARATOR_BYTE,
            t: [10.0, -20.5, 300.0],
            a: [1.0, 0.0, 0.0],
            b: [0.0, 1.0, 0.0],
            scale: [1.0, 1.0],
            bbox: [-100.0, 100.0, -50.0, 50.0],
        });
        let rec = decode_129b_record(&rec_bytes).expect("decode valid 129b");
        assert_eq!(rec.tag_id, 42);
        assert_eq!(rec.translation, [10.0, -20.5, 300.0]);
        assert_eq!(rec.quaternion, [1.0, 0.0, 0.0, 0.0]);
        assert_eq!(rec.flags, [1.0, 1.0, 0.0, 0.0]);
        assert_eq!(rec.bounding_box, [-100.0, 100.0, -50.0, 50.0]);
        assert_eq!(
            rec.to_transform_7(),
            [10.0, -20.5, 300.0, 1.0, 0.0, 0.0, 0.0]
        );
        assert_eq!(
            rec.rotation_matrix(),
            [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        );

        // Alt magic
        let rec_alt = build_synthetic_129b(Synthetic129bSpec {
            magic: RECORD_129B_MAGIC_R20_ALT,
            id: 99,
            sep: SEPARATOR_BYTE,
            t: [0.0, 0.0, 0.0],
            a: [1.0, 0.0, 0.0],
            b: [0.0, 1.0, 0.0],
            scale: [1.0, 1.0],
            bbox: [0.0; 4],
        });
        let parsed_alt = decode_129b_record(&rec_alt).expect("decode alt magic");
        assert_eq!(parsed_alt.tag_id, 99);
        assert_eq!(
            parsed_alt.rotation_matrix(),
            [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        );
    }

    #[test]
    fn frame_rows_are_rows_not_columns() {
        // 90 deg about Z: R = [[0, -1, 0], [1, 0, 0], [0, 0, 1]].
        // A = row 0, B = row 1; the third row is A x B = row 2.
        let rec_bytes = build_synthetic_129b(Synthetic129bSpec {
            magic: RECORD_129B_MAGIC_R20,
            id: 7,
            sep: SEPARATOR_BYTE,
            t: [0.0; 3],
            a: [0.0, -1.0, 0.0],
            b: [1.0, 0.0, 0.0],
            scale: [1.0, 1.0],
            bbox: [0.0; 4],
        });
        let rec = decode_129b_record(&rec_bytes).expect("decode row frame");
        let want = [[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]];
        let got = rec.rotation_matrix();
        for i in 0..3 {
            for j in 0..3 {
                assert!((got[i][j] - want[i][j]).abs() < 1e-12);
            }
        }
        // The transpose would match the column-at-a-time misreading.
        assert!((got[0][1] - want[1][0]).abs() > 0.5);
        let half_sqrt2 = std::f64::consts::FRAC_1_SQRT_2;
        assert!((rec.quaternion[0] - half_sqrt2).abs() < 1e-12);
        assert!((rec.quaternion[3] - half_sqrt2).abs() < 1e-12);
        assert_eq!(det3(&got), 1.0);
    }

    #[test]
    fn parity_fixture_matches_python_expected_values() {
        // Byte-identical fixture to tests/test_transforms_129b_frame.py.
        let hex = "b5132779785634128000000000000029400000000000000ac00000000000001f4008b57ea540addfbf24316f6748ccebbf50bf52a0d6af94bf793b4362deced03f58eb570ad4fac5bf1089793b4362ee3f000000000000f03f000000000000f03f000000000000f0bf000000000000004000000000000008c00000000000001040";
        let bytes: Vec<u8> = (0..hex.len())
            .step_by(2)
            .map(|i| u8::from_str_radix(&hex[i..i + 2], 16).expect("hex"))
            .collect();
        assert_eq!(bytes.len(), RECORD_129B_LEN);
        let rec = decode_129b_record(&bytes).expect("decode parity fixture");
        assert_eq!(rec.tag_id, 0x1234_5678);
        assert_eq!(rec.translation, [12.5, -3.25, 7.75]);
        assert_eq!(rec.frame_scale(), [1.0, 1.0]);
        assert_eq!(rec.bounding_box, [-1.0, 2.0, -3.0, 4.0]);
        let want_q = [
            0.40201512610368484,
            -0.30151134457776363,
            0.502518907629606,
            0.7035264706814484,
        ];
        for (got, want) in rec.quaternion.iter().zip(want_q.iter()) {
            assert!((got - want).abs() < 1e-12, "{got} != {want}");
        }
        let want_rows = [
            [
                -0.49494949494949525,
                -0.868686868686869,
                -0.020202020202020166,
            ],
            [0.2626262626262626, -0.17171717171717193, 0.9494949494949498],
            [-0.8282828282828288, 0.4646464646464651, 0.31313131313131337],
        ];
        let got = rec.rotation_matrix();
        for i in 0..3 {
            for j in 0..3 {
                assert!((got[i][j] - want_rows[i][j]).abs() < 1e-12);
            }
        }
    }

    #[test]
    fn rejects_non_0x80_separator() {
        let rec_bytes = build_synthetic_129b(Synthetic129bSpec {
            magic: RECORD_129B_MAGIC_R20,
            id: 1,
            sep: 0x00, // non-0x80 separator
            t: [0.0; 3],
            a: [1.0, 0.0, 0.0],
            b: [0.0, 1.0, 0.0],
            scale: [1.0, 1.0],
            bbox: [0.0; 4],
        });
        assert!(decode_129b_record(&rec_bytes).is_none());
    }

    #[test]
    fn rejects_non_unit_frame_rows() {
        let rec_bytes = build_synthetic_129b(Synthetic129bSpec {
            magic: RECORD_129B_MAGIC_R20,
            id: 1,
            sep: SEPARATOR_BYTE,
            t: [0.0; 3],
            a: [0.0, 0.0, 1.0],
            b: [1.0, 0.0, 0.0],
            scale: [1.0, 1.0],
            bbox: [0.0; 4],
        });
        assert!(decode_129b_record(&rec_bytes).is_some());

        let mut bad_b = rec_bytes.clone();
        bad_b[57..65].copy_from_slice(&2.0f64.to_le_bytes()); // |B| = 2.0
        assert!(decode_129b_record(&bad_b).is_none());

        let mut bad_a = rec_bytes.clone();
        bad_a[33..41].copy_from_slice(&2.0f64.to_le_bytes()); // |A| = 2.0
        assert!(decode_129b_record(&bad_a).is_none());
    }

    #[test]
    fn rejects_non_orthogonal_frame_rows() {
        let rec_bytes = build_synthetic_129b(Synthetic129bSpec {
            magic: RECORD_129B_MAGIC_R20,
            id: 1,
            sep: SEPARATOR_BYTE,
            t: [0.0; 3],
            a: [1.0, 0.0, 0.0],
            b: [1.0, 0.0, 0.0], // |A| = |B| = 1 but A . B = 1
            scale: [1.0, 1.0],
            bbox: [0.0; 4],
        });
        assert!(decode_129b_record(&rec_bytes).is_none());
    }

    #[test]
    fn rejects_non_unit_scale_fields() {
        for bad in [0.9998, 1.0002] {
            let rec_bytes = build_synthetic_129b(Synthetic129bSpec {
                magic: RECORD_129B_MAGIC_R20,
                id: 1,
                sep: SEPARATOR_BYTE,
                t: [0.0; 3],
                a: [1.0, 0.0, 0.0],
                b: [0.0, 1.0, 0.0],
                scale: [1.0, bad],
                bbox: [0.0; 4],
            });
            assert!(decode_129b_record(&rec_bytes).is_none(), "scale {bad}");
        }
    }

    #[test]
    fn rejects_non_finite_frame_row() {
        let rec_bytes = build_synthetic_129b(Synthetic129bSpec {
            magic: RECORD_129B_MAGIC_R20,
            id: 1,
            sep: SEPARATOR_BYTE,
            t: [0.0; 3],
            a: [f64::NAN, 0.0, 0.0],
            b: [0.0, 1.0, 0.0],
            scale: [1.0, 1.0],
            bbox: [0.0; 4],
        });
        assert!(decode_129b_record(&rec_bytes).is_none());
    }

    #[test]
    fn rejects_out_of_bounds_translation() {
        let rec_bytes = build_synthetic_129b(Synthetic129bSpec {
            magic: RECORD_129B_MAGIC_R20,
            id: 1,
            sep: SEPARATOR_BYTE,
            t: [1e8, 0.0, 0.0], // > 1e7 mm
            a: [1.0, 0.0, 0.0],
            b: [0.0, 1.0, 0.0],
            scale: [1.0, 1.0],
            bbox: [0.0; 4],
        });
        assert!(decode_129b_record(&rec_bytes).is_none());
    }

    #[test]
    fn full_frame_scan_and_legacy_placement_scan_differ() {
        let identity = build_synthetic_129b(Synthetic129bSpec {
            magic: RECORD_129B_MAGIC_R20,
            id: 1,
            sep: SEPARATOR_BYTE,
            t: [0.0; 3],
            a: [1.0, 0.0, 0.0],
            b: [0.0, 1.0, 0.0],
            scale: [1.0, 1.0],
            bbox: [0.0; 4],
        });
        // d6 = 1: a valid frame that the historical quaternion gate rejected.
        let non_unit_q = build_synthetic_129b(Synthetic129bSpec {
            magic: RECORD_129B_MAGIC_R20_ALT,
            id: 2,
            sep: SEPARATOR_BYTE,
            t: [0.0; 3],
            a: [0.0, 0.0, 1.0],
            b: [1.0, 0.0, 0.0],
            scale: [1.0, 1.0],
            bbox: [0.0; 4],
        });
        let mut data = identity.clone();
        data.extend_from_slice(&non_unit_q);
        assert_eq!(scan_129b_frame_records(&data).len(), 2);
        assert_eq!(scan_modern_transform_records(&data).len(), 1);
    }

    #[test]
    fn identifies_and_filters_81b_connector_records() {
        let mut data = Vec::new();
        // Record 1: 129b
        let rec1 = build_synthetic_129b(Synthetic129bSpec {
            magic: RECORD_129B_MAGIC_R20,
            id: 10,
            sep: SEPARATOR_BYTE,
            t: [1.0, 2.0, 3.0],
            a: [1.0, 0.0, 0.0],
            b: [0.0, 1.0, 0.0],
            scale: [1.0, 1.0],
            bbox: [0.0; 4],
        });
        data.extend_from_slice(&rec1);

        // Record 2: 81b connector point record
        let mut rec81 = Vec::with_capacity(81);
        rec81.extend_from_slice(&RECORD_81B_MAGIC_R20);
        rec81.extend_from_slice(&20u32.to_le_bytes());
        rec81.push(SEPARATOR_BYTE);
        for _ in 0..9 {
            rec81.extend_from_slice(&0.0f64.to_le_bytes());
        }
        assert_eq!(rec81.len(), 81);
        assert!(is_81b_connector_record(&rec81));
        data.extend_from_slice(&rec81);

        // Record 3: another 129b
        let rec3 = build_synthetic_129b(Synthetic129bSpec {
            magic: RECORD_129B_MAGIC_R20_ALT,
            id: 30,
            sep: SEPARATOR_BYTE,
            t: [4.0, 5.0, 6.0],
            a: [1.0, 0.0, 0.0],
            b: [0.0, 1.0, 0.0],
            scale: [1.0, 1.0],
            bbox: [0.0; 4],
        });
        data.extend_from_slice(&rec3);

        let scanned = scan_modern_transform_records(&data);
        assert_eq!(scanned.len(), 2);
        assert_eq!(scanned[0].tag_id, 10);
        assert_eq!(scanned[1].tag_id, 30);
    }

    #[test]
    fn decodes_r15_run_length_floats() {
        // [1.0, 0.0, -1.0, 42.5]
        let mut stream = vec![
            0xE7, // 1.0
            0xE8, // 0.0
            0xE9, // -1.0
            0xE6, // f64
        ];
        stream.extend_from_slice(&42.5f64.to_le_bytes());

        let (vals, consumed) = parse_run_length_floats(&stream, 4).expect("parse 4 floats");
        assert_eq!(vals, vec![1.0, 0.0, -1.0, 42.5]);
        assert_eq!(consumed, 1 + 1 + 1 + 9);
    }

    #[test]
    fn decodes_r15_identity_matrix_stream() {
        // Identity: R = I3, T = [0, 0, 0] -> 12 bytes: e7 e8 e8 e8 e7 e8 e8 e8 e7 e8 e8 e8
        let stream = [
            0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8,
        ];
        let (t, q) = decode_r15_matrix_stream(&stream).expect("decode identity R15");
        assert_eq!(t, [0.0, 0.0, 0.0]);
        assert_eq!(q, [1.0, 0.0, 0.0, 0.0]);
    }

    #[test]
    fn decodes_r15_rotation_matrix_to_quaternion() {
        // 90 deg rotation about Z:
        // R = [ [0, -1, 0], [1, 0, 0], [0, 0, 1] ]
        // T = [10.0, 20.0, 30.0]
        // R1: 0, -1, 0 -> e8 e9 e8
        // R2: 1,  0, 0 -> e7 e8 e8
        // R3: 0,  0, 1 -> e8 e8 e7
        // T: 10, 20, 30 -> e6 10.0, e6 20.0, e6 30.0
        let mut stream = vec![0xE8, 0xE9, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8, 0xE8, 0xE7];
        stream.push(0xE6);
        stream.extend_from_slice(&10.0f64.to_le_bytes());
        stream.push(0xE6);
        stream.extend_from_slice(&20.0f64.to_le_bytes());
        stream.push(0xE6);
        stream.extend_from_slice(&30.0f64.to_le_bytes());

        let (t, q) = decode_r15_matrix_stream(&stream).expect("decode rotated R15");
        assert_eq!(t, [10.0, 20.0, 30.0]);
        // 90 deg rotation about Z: qw = cos(45 deg) = sqrt(2)/2 ≈ 0.70710678, qz = sin(45 deg) ≈ 0.70710678
        let half_sqrt2 = std::f64::consts::FRAC_1_SQRT_2;
        assert!((q[0] - half_sqrt2).abs() < 1e-6);
        assert!(q[1].abs() < 1e-6);
        assert!(q[2].abs() < 1e-6);
        assert!((q[3] - half_sqrt2).abs() < 1e-6);
    }

    #[test]
    fn scans_r15_matrix_streams_in_data() {
        let mut data = vec![0xAA; 50];
        // Embed marker 8d 81 followed by identity stream
        data.extend_from_slice(&R15_MATRIX_MARKER);
        data.extend_from_slice(&[
            0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8,
        ]);
        data.extend_from_slice(&[0xBB; 20]);

        let found = scan_r15_matrix_streams(&data);
        assert_eq!(found.len(), 1);
        assert_eq!(found[0].translation, [0.0, 0.0, 0.0]);
        assert_eq!(found[0].quaternion, [1.0, 0.0, 0.0, 0.0]);
    }

    #[test]
    fn position_kind_before_recognizes_position_headers() {
        let identity_stream = [
            0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8,
        ];

        let mut explicit = POSITION_EXPLICIT_HEADER.to_vec();
        explicit.extend_from_slice(&R15_MATRIX_MARKER);
        assert_eq!(
            position_kind_before(&explicit, explicit.len() - R15_MATRIX_MARKER.len()),
            Some(PositionKind::Explicit)
        );

        let mut identity = POSITION_IDENTITY_HEADER.to_vec();
        identity.extend_from_slice(&R15_MATRIX_MARKER);
        assert_eq!(
            position_kind_before(&identity, identity.len() - R15_MATRIX_MARKER.len()),
            Some(PositionKind::Identity)
        );

        let mut root = POSITION_ROOT_HEADER.to_vec();
        root.extend_from_slice(&R15_MATRIX_MARKER);
        assert_eq!(
            position_kind_before(&root, root.len() - R15_MATRIX_MARKER.len()),
            None
        );

        // A non-position header is not attributed.
        let mut other = vec![0x00, 0x01, 0x02, 0x03];
        other.extend_from_slice(&R15_MATRIX_MARKER);
        assert_eq!(
            position_kind_before(&other, other.len() - R15_MATRIX_MARKER.len()),
            None
        );

        assert_eq!(identity_stream.len(), 12);
    }

    #[test]
    fn scan_position_streams_excludes_root_and_keeps_document_order() {
        let mut data = Vec::new();
        // Root position (excluded).
        data.extend_from_slice(&POSITION_ROOT_HEADER);
        data.extend_from_slice(&R15_MATRIX_MARKER);
        data.extend_from_slice(&[
            0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8,
        ]);
        data.push(0xFE);
        // Explicit position.
        data.extend_from_slice(&POSITION_EXPLICIT_HEADER);
        data.extend_from_slice(&R15_MATRIX_MARKER);
        data.extend_from_slice(&[0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE6]);
        data.extend_from_slice(&12.5f64.to_le_bytes());
        data.push(0xE6);
        data.extend_from_slice(&0.0f64.to_le_bytes());
        data.push(0xE6);
        data.extend_from_slice(&14.4f64.to_le_bytes());
        data.push(0xFE);
        // Identity position.
        data.extend_from_slice(&POSITION_IDENTITY_HEADER);
        data.extend_from_slice(&R15_MATRIX_MARKER);
        data.extend_from_slice(&[
            0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8, 0xE7, 0xE8, 0xE8, 0xE8,
        ]);

        let records = scan_position_matrix_streams(&data);
        assert_eq!(records.len(), 2);
        assert_eq!(records[0].kind, PositionKind::Explicit);
        assert_eq!(records[0].transform.translation, [12.5, 0.0, 14.4]);
        assert_eq!(records[1].kind, PositionKind::Identity);
        assert_eq!(records[1].transform.translation, [0.0, 0.0, 0.0]);
    }

    #[test]
    fn corpus_records_on_coso_and_servo_if_available() {
        let manifest_dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
        // Coso: 8 records, root_plus_sequential
        let coso_path = manifest_dir
            .join("../corpus/Apoloo13/ASE_III/diseño_3d/prueba_tensor_cable/coso.CATProduct");
        if coso_path.exists() {
            let data = std::fs::read(&coso_path).expect("read coso");
            let recs = scan_modern_transform_records(&data);
            assert_eq!(recs.len(), 8);
            // The canonical decoder accepts all 9 frames (the connector
            // frame the historical quaternion gate rejected is the 9th).
            assert_eq!(scan_129b_frame_records(&data).len(), 9);
            let positions = scan_position_matrix_streams(&data);
            assert_eq!(positions.len(), 7);
            assert_eq!(
                positions
                    .iter()
                    .filter(|p| p.kind == PositionKind::Explicit)
                    .count(),
                6
            );
            assert_eq!(
                positions
                    .iter()
                    .filter(|p| p.kind == PositionKind::Identity)
                    .count(),
                1
            );
        }

        // Servo: 2 records, sequential_1to1
        let servo_path = manifest_dir.join(
            "../corpus/Apoloo13/ASE_III/diseño_3d/lengua/lengua_v2/servo_STS3215_03a v1.CATProduct",
        );
        if servo_path.exists() {
            let data = std::fs::read(&servo_path).expect("read servo");
            let recs = scan_modern_transform_records(&data);
            assert_eq!(recs.len(), 2);
            let positions = scan_position_matrix_streams(&data);
            assert_eq!(positions.len(), 4);
            assert_eq!(
                positions
                    .iter()
                    .filter(|p| p.kind == PositionKind::Explicit)
                    .count(),
                3
            );
        }
    }
    #[test]
    fn corpus_all_dev_129b_frames_decode() {
        let manifest_dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
        let corpus = manifest_dir.join("../corpus");
        // The ten dev documents that carry b51327/b50327 records; the
        // held-out split is deliberately never opened.
        const DOCS: [(&str, usize); 10] = [
            (
                "Apoloo13/ASE_III/diseño_3d/cabeza_con_mecanismos/head.CATProduct",
                145,
            ),
            (
                "Apoloo13/ASE_III/diseño_3d/cachete/mecanismo_cachetes.CATProduct",
                50,
            ),
            (
                "Apoloo13/ASE_III/diseño_3d/labios/movimiento_labios.CATProduct",
                41,
            ),
            (
                "Apoloo13/ASE_III/diseño_3d/lengua/lengua_v1/lengua.CATProduct",
                21,
            ),
            (
                "Apoloo13/ASE_III/diseño_3d/lengua/lengua_v2/lengua.CATProduct",
                250,
            ),
            (
                "Apoloo13/ASE_III/diseño_3d/lengua/lengua_v2/servo_STS3215_03a v1.CATProduct",
                2,
            ),
            (
                "Apoloo13/ASE_III/diseño_3d/lengua/tensor/tensor.CATProduct",
                30,
            ),
            (
                "Apoloo13/ASE_III/diseño_3d/mecanismos/movimiento_labios/labio.CATProduct",
                24,
            ),
            (
                "Apoloo13/ASE_III/diseño_3d/mecanismos/movimiento_mandibula/ejercicio1.CATProduct",
                5,
            ),
            (
                "Apoloo13/ASE_III/diseño_3d/prueba_tensor_cable/coso.CATProduct",
                9,
            ),
        ];

        let mut total = 0usize;
        let mut legacy_subset = 0usize;
        let mut r20 = 0usize;
        let mut alt = 0usize;
        for (rel, want) in DOCS {
            let path = corpus.join(rel);
            if !path.exists() {
                return;
            }
            let data = std::fs::read(&path).expect("read dev product");
            let frames = scan_129b_frame_records(&data);
            assert_eq!(frames.len(), want, "{rel}");
            total += frames.len();

            let mut i = 0;
            while i + RECORD_129B_LEN <= data.len() {
                if let Some(_rec) = data
                    .get(i..i + RECORD_129B_LEN)
                    .and_then(decode_129b_record)
                {
                    if is_legacy_placement_subset(&data[i..i + RECORD_129B_LEN]) {
                        legacy_subset += 1;
                    }
                    if data[i..i + 4] == RECORD_129B_MAGIC_R20 {
                        r20 += 1;
                    } else {
                        alt += 1;
                    }
                    i += RECORD_129B_LEN;
                } else {
                    i += 1;
                }
            }
        }

        assert_eq!(total, 577, "all dev 129-byte frames decode");
        assert_eq!(r20, 508);
        assert_eq!(alt, 69);
        assert_eq!(legacy_subset, 411);
    }

    #[test]
    fn scan_modern_transform_records_keeps_legacy_quaternion_on_frame_law_failure() {
        // #1302.5: synthetic fixtures (encode_129b_transform_record) write a
        // unit quaternion in d3..d6 with zeros in d7..d10 (so frame_to_rotation
        // and d9=d10=1 fail) and may vary byte 3 of the magic. Python's
        // parse_129b_transform_records keeps the record with legacy d3..d6.
        let mut rec = Vec::with_capacity(RECORD_129B_LEN);
        rec.extend_from_slice(&[0xb5, 0x13, 0x27, 0x00]); // 3-byte prefix, byte 3 != 0x79
        rec.extend_from_slice(&77u32.to_le_bytes());
        rec.push(SEPARATOR_BYTE);
        let q = [
            std::f64::consts::FRAC_1_SQRT_2,
            0.0,
            0.0,
            std::f64::consts::FRAC_1_SQRT_2,
        ];
        for v in [10.0f64, 20.0, 30.0] {
            rec.extend_from_slice(&v.to_le_bytes());
        }
        for v in q {
            rec.extend_from_slice(&v.to_le_bytes());
        }
        for _ in 0..8 {
            rec.extend_from_slice(&0.0f64.to_le_bytes());
        }
        assert_eq!(rec.len(), RECORD_129B_LEN);
        assert!(decode_129b_record(&rec).is_none());

        let found = scan_modern_transform_records(&rec);
        assert_eq!(found.len(), 1);
        assert_eq!(found[0].tag_id, 77);
        assert_eq!(found[0].translation, [10.0, 20.0, 30.0]);
        assert_eq!(found[0].quaternion, q);
    }

    #[test]
    fn scan_raw_56b_enforces_spec_numeric_contract() {
        // #1302.5: spec §2.4 requires |q|^2 - 1 <= 1e-9 and t == 0 or 1e-9 <= |t| <= 1e6.
        let encode_56b = |vals: [f64; 7]| -> Vec<u8> {
            // Prefix >= 0x400 to stay outside the header constant FP range.
            let mut buf = vec![0xffu8; HEADER_FP_MAX_OFFSET];
            for v in vals {
                buf.extend_from_slice(&v.to_le_bytes());
            }
            buf
        };

        // Valid: exact 0.0 and within [1e-9, 1e6], unit quaternion within 1e-9.
        let valid = encode_56b([0.0, 1e-9, 1e6, 1.0, 0.0, 0.0, 0.0]);
        assert_eq!(scan_raw_56b_records(&valid).len(), 1);

        // Rejected: quaternion error 1e-6 > 1e-9 (would have passed old 1e-4 tol).
        let bad_quat = encode_56b([1.0, 2.0, 3.0, 1.0 + 1e-6, 0.0, 0.0, 0.0]);
        assert!(scan_raw_56b_records(&bad_quat).is_empty());

        // Rejected: translation 2e6 > 1e6 (would have passed old 1e7 bound).
        let big_t = encode_56b([2e6, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]);
        assert!(scan_raw_56b_records(&big_t).is_empty());

        // Rejected: sub-nanometer non-zero translation 1e-12 < 1e-9.
        let tiny_t = encode_56b([1e-12, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]);
        assert!(scan_raw_56b_records(&tiny_t).is_empty());
    }
}
