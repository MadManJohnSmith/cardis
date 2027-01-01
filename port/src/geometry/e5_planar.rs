//! Fail-closed reconstruction of one directly linked E5 face body — the
//! port of the Python reference module ``catpart.geometry.e5_planar``
//! (``src/catpart/geometry/e5_planar.py``), the display fallback's
//! ``e5_planar.decode(data)`` rung (``export.py::_display_fallback``).
//!
//! Evidence: ``docs/evidence/2026-11-29-reference-plane-only.md`` and
//! ``docs/evidence/2026-12-11-e5-planar-body.md`` with its addenda
//! (multi-body selection and holed faces, cylinder hole walls, pocket
//! fillets and the absolute phase, cone faces and arc-keyed cylinder
//! rims, the compact and remaining plane forms, the Jack_Branch_3 arc
//! phase law and solver rounding floor, the 0xa0/0x9b spline and cosine
//! p-curves, the 0x98 ellipse and 0xd2 extrusion surfaces). Class-1
//! records link to class-8 bodies, a class-8 payload lists its class-0
//! faces, each face references one surface (0xc8 plane, 0xc9 cylinder,
//! 0xca cone, 0xd2 extrusion) and its class-0x09 loops; p-curves
//! (0x96/0x97/0x98/0x9b/0xa0) and class-0xff edge-use records provide
//! the topological vertex IDs and the endpoints. The selected body is the
//! unique linked body with the largest face list (tied bodies only when
//! every tied body decodes to the same surface); the decoded shell must
//! be one closed, manifold, oriented shell with positive signed volume.
//! The class numbers are structural labels, not semantic names.
//!
//! Numeric contract (spec §2.2): decode module — f64 arithmetic in the
//! Python twin's expression shape and order. Where the twin calls a
//! CPython numeric builtin whose rounding is not plain IEEE ``+ - * /``
//! the port emulates it bit-for-bit: ``sum`` over floats (CPython 3.12+
//! Neumaier compensation, [`py_sum`]), ``math.fsum`` ([`fsum`]),
//! ``math.dist``/``math.hypot`` (the extended-precision ``vector_norm``,
//! [`py_dist`]/[`py_hypot`]), ``math.ulp`` and ``round(x, n)``
//! ([`py_round`]). ``cos``/``sin``/``atan2`` lower to the platform libm
//! like the twin's ``math`` module. The ``clippy::suboptimal_flops``
//! allow below is the pinned carve-out (mul_add changes rounding); the
//! only fused multiply-adds are the exact two-product error terms inside
//! the ``vector_norm`` emulation, where CPython itself uses ``fma``.
#![allow(clippy::suboptimal_flops)]

use crate::sort::SharedSort;
use std::cmp::Reverse;
use std::collections::{BTreeMap, BinaryHeap, HashMap, HashSet};
use std::f64::consts::PI;

use crate::bytes::{f64_le, u16_le, u32_le};

use super::{
    e5_tokens::{self, TagMode},
    grid, mesh,
    torus::{TorusBasis, torus_basis, torus_point},
};

pub const FACE: u8 = 0x00;
pub const LOOP: u8 = 0x09;
pub const PARAMETER: u8 = 0x0E;
pub const PCURVE: u8 = 0x96;
pub const ARC_PCURVE: u8 = 0x97;
pub const SPLINE_PCURVE: u8 = 0xA0;
pub const COSINE_PCURVE: u8 = 0x9B;
pub const ELLIPSE_PCURVE: u8 = 0x98;
pub const EDGE_USE: u8 = 0xFF;
pub const CURVE: u8 = 0xC0;
pub const CIRCLE_CURVE: u8 = 0xBF;
pub const COMPOSITE_CURVE: u8 = 0xC1;
pub const LINK: u8 = 0x01;
pub const BODY: u8 = 0x08;
pub const PLANE: u8 = 0xC8;
pub const CYLINDER: u8 = 0xC9;
pub const CONE: u8 = 0xCA;
pub const EXTRUSION: u8 = 0xD2;
pub const SPHERE: u8 = 0xCB;
pub const TORUS: u8 = 0xCC;
pub const FILLET: u8 = 0xF1;
pub const UNBOUNDED_PARAMETER: f64 = 1e6;
pub const MAX_FACES: usize = 2048;
pub const MAX_EDGES: usize = 16384;
pub const MAX_FACE_VERTICES: usize = 512;
pub const MAX_MID_POINTS: usize = 65536;
pub const MAX_ASSIGNMENT_NODES: usize = 20000;
pub const MAX_MODEL_COORDINATE: f64 = grid::COORD_CEIL;
const ARC_STEP_RAD: f64 = PI / 12.0;
const FACE_TAILS: [&[u8]; 4] = [b"\x01\x00", b"\xff\xff", b"\x01\x00\x00", b"\xff\xff\x00"];
const EDGE_USE_TAILS: [&[u8]; 10] = [
    b"\x21",
    b"\x22",
    b"\x01",
    b"\x02",
    b"\x01\x00\x80",
    b"\xff\xff\x80",
    b"\x01\x00\x80\x02\x00\x80",
    b"\xff\xff\x80\x02\x00\x80",
    // N-250 (#820): the same tails with bit 0x08 set.  Parameter
    // records key the curve and/or the form whose value they carry; a
    // value is never moved to another form.
    b"\x29",
    b"\x2a",
];

type V3 = [f64; 3];
type V2 = [f64; 2];
/// The twin's vertex keys: ``("v", vertex_id, 0)`` for a topological
/// vertex and ``("m", edge_id, index)`` for an interior arc point (the
/// tag byte sorts ``m`` before ``v`` exactly like the twin's strings).
type Key = (u8, u32, u32);
const KEY_VERTEX: u8 = b'v';
const KEY_MID: u8 = b'm';
/// A point inside a face: `(KEY_FACE, face id, index)`.  It sorts before
/// the arc points, as the twin's `"f"` does.
const KEY_FACE: u8 = b'f';

/// A single decoded E5 shell and the face IDs that own its triangles —
/// the twin's ``PlanarBodyMesh``.
#[derive(Debug, Clone, PartialEq)]
pub struct PlanarBodyMesh {
    pub body_id: u32,
    pub face_ids: Vec<u32>,
    pub vertices: Vec<(f64, f64, f64)>,
    pub triangles: Vec<(u32, u32, u32)>,
    pub triangle_face_ids: Vec<u32>,
    /// ``false`` when a plane loop needed the simple-polygon path.
    pub planar_faces_convex: bool,
}

#[derive(Debug, Clone)]
struct Edge {
    v0: u32,
    v1: u32,
    p0: V3,
    p1: V3,
    mid_points: Vec<V3>,
    edge_id: u32,
    uv_points: Vec<V2>,
}

#[derive(Debug, Clone)]
struct Loop {
    edges: Vec<Edge>,
}

// --- CPython numeric emulation ---------------------------------------------

/// CPython 3.12+ ``sum()`` over floats (int start ``0``): the first item
/// is added plainly, the rest with Neumaier compensation, and the
/// compensation is applied only when non-zero and finite.
fn py_sum(values: &[f64]) -> f64 {
    let Some((first, rest)) = values.split_first() else {
        return 0.0;
    };
    let mut result = 0.0 + *first;
    let mut compensation = 0.0_f64;
    for &x in rest {
        let t = result + x;
        if result.abs() >= x.abs() {
            compensation += (result - t) + x;
        } else {
            compensation += (x - t) + result;
        }
        result = t;
    }
    if compensation != 0.0 && compensation.is_finite() {
        result += compensation;
    }
    result
}

fn dot3(a: &V3, b: &V3) -> f64 {
    py_sum(&[a[0] * b[0], a[1] * b[1], a[2] * b[2]])
}

/// ``math.fsum`` (Shewchuk partials with CPython's half-even fix-up).
pub(crate) fn fsum(values: &[f64]) -> f64 {
    let mut partials: Vec<f64> = Vec::new();
    let mut special_sum = 0.0_f64;
    let mut inf_sum = 0.0_f64;
    for &value in values {
        let mut x = value;
        let xsave = x;
        let mut i = 0;
        for j in 0..partials.len() {
            let mut y = partials[j];
            if x.abs() < y.abs() {
                std::mem::swap(&mut x, &mut y);
            }
            let hi = x + y;
            let yr = hi - x;
            let lo = y - yr;
            if lo != 0.0 {
                partials[i] = lo;
                i += 1;
            }
            x = hi;
        }
        partials.truncate(i);
        if x != 0.0 {
            if !x.is_finite() {
                // CPython raises on intermediate overflow; the decode's
                // coordinates are bounded, so the NaN only marks the arm.
                if xsave.is_finite() {
                    return f64::NAN;
                }
                if xsave.is_infinite() {
                    inf_sum += xsave;
                }
                special_sum += xsave;
                partials.clear();
            } else {
                partials.push(x);
            }
        }
    }
    if special_sum != 0.0 {
        return if inf_sum.is_nan() {
            f64::NAN
        } else {
            special_sum
        };
    }
    let mut hi = 0.0_f64;
    let mut n = partials.len();
    if n > 0 {
        n -= 1;
        hi = partials[n];
        let mut lo = 0.0_f64;
        while n > 0 {
            let x = hi;
            n -= 1;
            let y = partials[n];
            hi = x + y;
            let yr = hi - x;
            lo = y - yr;
            if lo != 0.0 {
                break;
            }
        }
        if n > 0 && ((lo < 0.0 && partials[n - 1] < 0.0) || (lo > 0.0 && partials[n - 1] > 0.0)) {
            let y = lo * 2.0;
            let x = hi + y;
            let yr = x - hi;
            if y == yr {
                hi = x;
            }
        }
    }
    hi
}

fn frexp_exponent(x: f64) -> i32 {
    let bits = x.to_bits();
    let exponent = ((bits >> 52) & 0x7ff) as i32;
    if exponent == 0 {
        let mantissa = bits & ((1_u64 << 52) - 1);
        (64 - mantissa.leading_zeros() as i32) - 1074
    } else {
        exponent - 1022
    }
}

fn ldexp_one(k: i32) -> f64 {
    if k >= -1022 {
        f64::from_bits(((k + 1023) as u64) << 52)
    } else {
        f64::from_bits(1_u64 << (k + 1074))
    }
}

/// CPython's ``vector_norm`` (``math.dist``/``math.hypot``): lossless
/// scaling, exact squares and a differential correction.
fn vector_norm(vec: &mut [f64], max: f64, found_nan: bool) -> f64 {
    if max.is_infinite() {
        return max;
    }
    if found_nan {
        return f64::NAN;
    }
    if max == 0.0 || vec.len() <= 1 {
        return max;
    }
    let max_e = frexp_exponent(max);
    if max_e < -1023 {
        for value in vec.iter_mut() {
            *value /= f64::MIN_POSITIVE;
        }
        return f64::MIN_POSITIVE * vector_norm(vec, max / f64::MIN_POSITIVE, found_nan);
    }
    let scale = ldexp_one(-max_e);
    let (mut csum, mut frac1, mut frac2) = (1.0_f64, 0.0_f64, 0.0_f64);
    for &value in vec.iter() {
        let x = value * scale;
        let product_hi = x * x;
        let product_lo = x.mul_add(x, -product_hi);
        let sum_hi = csum + product_hi;
        let sum_lo = (csum - sum_hi) + product_hi;
        csum = sum_hi;
        frac1 += product_lo;
        frac2 += sum_lo;
    }
    let mut h = (csum - 1.0 + (frac1 + frac2)).sqrt();
    let product_hi = -h * h;
    let product_lo = (-h).mul_add(h, -product_hi);
    let sum_hi = csum + product_hi;
    let sum_lo = (csum - sum_hi) + product_hi;
    csum = sum_hi;
    frac1 += product_lo;
    frac2 += sum_lo;
    let x = csum - 1.0 + (frac1 + frac2);
    h += x / (2.0 * h);
    h / scale
}

fn norm_of(mut values: Vec<f64>) -> f64 {
    let mut max = 0.0_f64;
    let mut found_nan = false;
    for value in &values {
        found_nan |= value.is_nan();
        if *value > max {
            max = *value;
        }
    }
    vector_norm(&mut values, max, found_nan)
}

/// ``math.dist`` on two 3D points.
fn py_dist(a: &V3, b: &V3) -> f64 {
    norm_of(vec![
        (a[0] - b[0]).abs(),
        (a[1] - b[1]).abs(),
        (a[2] - b[2]).abs(),
    ])
}

/// ``math.dist`` on two 2D points.
fn py_dist2(a: &V2, b: &V2) -> f64 {
    norm_of(vec![(a[0] - b[0]).abs(), (a[1] - b[1]).abs()])
}

/// ``math.hypot(x, y)``.
fn py_hypot(x: f64, y: f64) -> f64 {
    norm_of(vec![x.abs(), y.abs()])
}

/// ``math.ulp`` for a positive finite value.
fn py_ulp(x: f64) -> f64 {
    x.next_up() - x
}

/// ``round(x, digits)``: the correctly rounded (half-even on the exact
/// binary value) decimal string, parsed back.
fn py_round(x: f64, digits: usize) -> f64 {
    format!("{x:.digits$}").parse::<f64>().unwrap_or(x)
}

/// ``round(x)`` to an integer-valued float (half-even); ``0`` stays ``+0``.
fn py_round_int(x: f64) -> f64 {
    let rounded = x.round_ties_even();
    if rounded == 0.0 { 0.0 } else { rounded }
}

// --- byte readers ------------------------------------------------------------

fn f64s_at<const N: usize>(buf: &[u8], offset: usize) -> [f64; N] {
    let mut out = [0.0_f64; N];
    for (index, value) in out.iter_mut().enumerate() {
        *value = f64_le(buf, offset + 8 * index);
    }
    out
}

fn finite(values: &[f64]) -> bool {
    values.iter().all(|value| value.is_finite())
}

fn cross(a: &V3, b: &V3) -> V3 {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}

/// ``max(1.0, *values)`` (the twin's scale idiom; inputs are finite).
fn max_with_one(values: impl IntoIterator<Item = f64>) -> f64 {
    let mut best = 1.0_f64;
    for value in values {
        if value > best {
            best = value;
        }
    }
    best
}

// --- the record graph --------------------------------------------------------

/// The twin's ``records`` dict: record id -> ``(class & 0xff, payload)``,
/// iterated in insertion (scan) order.
pub(crate) struct Records<'a> {
    pub(crate) order: Vec<u32>,
    pub(crate) map: HashMap<u32, (u8, &'a [u8])>,
}

impl<'a> Records<'a> {
    fn get(&self, id: u32) -> Option<(u8, &'a [u8])> {
        self.map.get(&id).copied()
    }

    fn class_of(&self, id: u32) -> Option<u8> {
        self.map.get(&id).map(|record| record.0)
    }
}

/// Return a mesh only for one fully resolved E5 body — the twin's
/// :func:`decode`.
#[must_use]
pub fn decode(data: &[u8]) -> Option<PlanarBodyMesh> {
    let blocks = super::store::valid_blocks(data);
    decode_with_blocks(data, &blocks)
}

#[must_use]
pub(crate) fn decode_with_blocks(
    data: &[u8],
    blocks: &[(usize, String)],
) -> Option<PlanarBodyMesh> {
    let records = record_index_with_blocks(data, blocks)?;
    decode_records(&records)
}

/// The E5 record index: `CATPrtCont`, or `CATTTRSCont` when the first has
/// no record at all (early files keep the B-rep stream there).
#[cfg(test)]
fn record_index(data: &[u8]) -> Option<Records<'_>> {
    let blocks = super::store::valid_blocks(data);
    record_index_with_blocks(data, &blocks)
}

pub(crate) fn record_index_with_blocks<'a>(
    data: &'a [u8],
    blocks: &[(usize, String)],
) -> Option<Records<'a>> {
    let mut records = records_in_with_blocks(data, "CATPrtCont", blocks)?;
    if records.order.is_empty() {
        records = records_in_with_blocks(data, "CATTTRSCont", blocks)?;
    }
    (!records.order.is_empty()).then_some(records)
}

pub(crate) fn records_in_with_blocks<'a>(
    data: &'a [u8],
    container: &str,
    blocks: &[(usize, String)],
) -> Option<Records<'a>> {
    let mut records = Records {
        order: Vec::new(),
        map: HashMap::new(),
    };
    for (payload, end, record_class) in grid::e5_records_in_with_blocks(data, container, blocks) {
        let start = payload - grid::E5_HEADER_BYTES;
        let record_id = u32_le(data, start + 9);
        if records.map.contains_key(&record_id) {
            return None;
        }
        // The measured class table keys records by the low byte of the
        // u16 class field (0x0209 is the loop class 0x09).
        records.map.insert(
            record_id,
            ((record_class & 0xFF) as u8, &data[payload..end]),
        );
        records.order.push(record_id);
    }
    Some(records)
}

pub(crate) fn decode_records(records: &Records<'_>) -> Option<PlanarBodyMesh> {
    let mut candidates: Vec<(u32, Vec<u32>)> = Vec::new();
    for candidate in linked_bodies(records) {
        if !candidates.contains(&candidate) {
            candidates.push(candidate);
        }
    }
    if candidates.is_empty() {
        for candidate in unlinked_bodies(records) {
            if !candidates.contains(&candidate) {
                candidates.push(candidate);
            }
        }
    }
    let max_faces = candidates.iter().map(|(_, faces)| faces.len()).max()?;
    let winners: Vec<&(u32, Vec<u32>)> = candidates
        .iter()
        .filter(|(_, faces)| faces.len() == max_faces)
        .collect();
    if winners.len() == 1 {
        let (body_id, face_ids) = winners[0];
        return decode_body(*body_id, face_ids, records);
    }
    // Tied largest bodies: CATIA sometimes stores the same final shape
    // twice under renumbered records. Accept only when every tied body
    // decodes to the identical surface.
    let mut decoded: Vec<PlanarBodyMesh> = Vec::new();
    let mut all_decoded = true;
    for (body_id, face_ids) in &winners {
        match decode_body(*body_id, face_ids, records) {
            Some(body) => decoded.push(body),
            None => all_decoded = false,
        }
    }
    if !all_decoded {
        return None;
    }
    let first = mesh_signature(&decoded[0]);
    if decoded
        .iter()
        .skip(1)
        .any(|body| mesh_signature(body) != first)
    {
        return None;
    }
    decoded.into_iter().next()
}

#[derive(Debug, PartialEq)]
struct Signature {
    vertices: HashSet<[u64; 3]>,
    volume: u64,
    area: u64,
}

fn zero_normalized_bits(value: f64) -> u64 {
    if value == 0.0 {
        0.0_f64.to_bits()
    } else {
        value.to_bits()
    }
}

/// Quantized vertex set plus surface invariants (volume, area) — the
/// twin's ``_mesh_signature``.
fn mesh_signature(body: &PlanarBodyMesh) -> Signature {
    let vertices = body
        .vertices
        .iter()
        .map(|point| {
            [
                zero_normalized_bits(py_round(point.0, 9)),
                zero_normalized_bits(py_round(point.1, 9)),
                zero_normalized_bits(py_round(point.2, 9)),
            ]
        })
        .collect();
    let volume = signed_volume(&body.vertices, &body.triangles).abs();
    let areas: Vec<f64> = body
        .triangles
        .iter()
        .map(|&triangle| mesh::triangle_area(triangle, &body.vertices))
        .collect();
    let area = py_sum(&areas);
    Signature {
        vertices,
        volume: zero_normalized_bits(py_round(volume, 4)),
        area: zero_normalized_bits(py_round(area, 4)),
    }
}

struct DecodedFace {
    face_id: u32,
    surface_id: u32,
    surface_class: u8,
    loops: Vec<Loop>,
}

fn decode_body(body_id: u32, face_ids: &[u32], records: &Records<'_>) -> Option<PlanarBodyMesh> {
    let mut decoded_faces: Vec<DecodedFace> = Vec::new();
    let mut edge_count = 0_usize;
    for &face_id in face_ids {
        let (surface_id, surface_class, loops) = decode_face(face_id, records)?;
        edge_count += loops.iter().map(|lp| lp.edges.len()).sum::<usize>();
        if edge_count > MAX_EDGES {
            return None;
        }
        decoded_faces.push(DecodedFace {
            face_id,
            surface_id,
            surface_class,
            loops,
        });
    }

    let all_loops: Vec<&Loop> = decoded_faces
        .iter()
        .flat_map(|face| face.loops.iter())
        .collect();
    let (coordinates, tolerance) = solve_vertex_coordinates(&all_loops)?;

    // Interior arc points, keyed by (edge-use, segment index) so the two
    // faces sharing a curved edge tessellate it identically.
    let mut mid_points: MidPoints = BTreeMap::new();
    for face in &decoded_faces {
        for lp in &face.loops {
            for edge in &lp.edges {
                for (index, point) in edge.mid_points.iter().enumerate() {
                    let key = (KEY_MID, edge.edge_id, index as u32);
                    let prior = *mid_points.entry(key).or_insert(*point);
                    if py_dist(&prior, point) > tolerance {
                        return None;
                    }
                    if mid_points.len() > MAX_MID_POINTS {
                        return None;
                    }
                }
            }
        }
    }

    let mut planar_faces_convex = true;
    let mut per_face_triangles: Vec<Vec<[Key; 3]>> = Vec::new();
    for face in &decoded_faces {
        let surface_payload = records.get(face.surface_id)?.1;
        let mut plane = None;
        let mut wall = (face.surface_class, surface_payload);
        match face.surface_class {
            CYLINDER => {
                cylinder_basis(surface_payload)?;
            }
            CONE => {
                cone_basis(surface_payload)?;
            }
            EXTRUSION => {
                d2_basis(records, face.surface_id)?;
            }
            FILLET => {
                wall = fillet_surface(records, face.surface_id)?;
                if !edges_on_fillet(wall, &face.loops[0], &coordinates, tolerance)? {
                    return None;
                }
                let patch =
                    triangulate_fillet_patch(face.face_id, wall, &face.loops[0], &coordinates);
                if let Some((triangles, inner_points)) = patch {
                    mid_points.extend(inner_points);
                    if mid_points.len() > MAX_MID_POINTS {
                        return None;
                    }
                    per_face_triangles.push(triangles);
                    continue;
                }
            }
            SPHERE => {
                sphere_basis(surface_payload)?;
                if !edges_on_fillet(wall, &face.loops[0], &coordinates, tolerance)? {
                    return None;
                }
                let patch =
                    triangulate_fillet_patch(face.face_id, wall, &face.loops[0], &coordinates);
                if let Some((triangles, inner_points)) = patch {
                    mid_points.extend(inner_points);
                    if mid_points.len() > MAX_MID_POINTS {
                        return None;
                    }
                    per_face_triangles.push(triangles);
                    continue;
                }
            }
            TORUS => {
                let lp = &face.loops[0];
                let mut cap =
                    triangulate_torus_cap(face.face_id, surface_payload, lp, &coordinates)
                        .map(|(triangles, inner)| (triangles, inner.into_iter().collect()));
                if cap.is_none() && edges_on_fillet(wall, lp, &coordinates, tolerance)? {
                    cap = triangulate_fillet_patch(face.face_id, wall, lp, &coordinates).or_else(
                        || triangulate_curved_polygon(face.face_id, wall, lp, &coordinates),
                    );
                }
                let (triangles, inner_points) = cap?;
                mid_points.extend(inner_points);
                if mid_points.len() > MAX_MID_POINTS {
                    return None;
                }
                per_face_triangles.push(triangles);
                continue;
            }
            _ => {
                plane = Some(plane_basis(surface_payload)?);
            }
        }
        if face.surface_class == CYLINDER && face.loops.len() > 1 {
            let triangles = triangulate_cylinder_multiloop(
                surface_payload,
                &face.loops,
                &coordinates,
                tolerance,
            )?;
            per_face_triangles.push(triangles);
            continue;
        }
        if matches!(
            face.surface_class,
            CYLINDER | CONE | EXTRUSION | FILLET | SPHERE
        ) {
            let mut triangles = triangulate_cylinder_face(&face.loops[0], &coordinates);
            if wall.0 == CYLINDER
                && triangles
                    .as_ref()
                    .is_none_or(|strip| crosses_bore(wall.1, strip, &coordinates, &mid_points))
            {
                let polygon =
                    triangulate_cylinder_polygon(wall.1, &face.loops[0], &coordinates, tolerance);
                // A plain wall keeps the strip that it had before this route.
                if polygon.is_some() || face.surface_class == FILLET {
                    triangles = polygon;
                }
            }
            if triangles.is_none() && wall.0 == CONE {
                triangles = triangulate_cone_tip(wall.1, &face.loops[0], &coordinates);
            }
            let twisted = wall.0 == CONE
                && triangles
                    .as_ref()
                    .is_some_and(|t| strip_is_twisted(wall.1, t, &face.loops[0], &coordinates));
            if (triangles.is_none() || twisted)
                && matches!(wall.0, CONE | TORUS | SPHERE)
                && let Some((notched, inner_points)) =
                    triangulate_curved_polygon(face.face_id, wall, &face.loops[0], &coordinates)
            {
                triangles = Some(notched);
                mid_points.extend(inner_points);
            }
            per_face_triangles.push(triangles?);
            continue;
        }
        let (origin, u_axis, v_axis) = plane?;
        let mut polygons: Vec<(Vec<Key>, Vec<V2>, f64)> = Vec::new();
        for lp in &face.loops {
            let (keys, points3) = loop_sequence(lp, &coordinates)?;
            let points2: Vec<V2> = points3
                .iter()
                .map(|point| project(point, &origin, &u_axis, &v_axis))
                .collect();
            // Convex loops keep the strict path; non-convex outer loops
            // and collinear intermediate vertices are accepted only when
            // planar and simple in projection.
            if !is_planar_polygon(&points3, tolerance) {
                return None;
            }
            let convex = is_convex_polygon(&points3, tolerance);
            if !convex && !is_simple_polygon2d(&points2) {
                return None;
            }
            planar_faces_convex = planar_faces_convex && convex;
            let area = signed_area(&points2).abs();
            polygons.push((keys, points2, area));
        }
        let triangles = triangulate_loops(polygons)?;
        per_face_triangles.push(triangles);
    }

    let all_vertex_ids: Vec<u32> = coordinates.keys().copied().collect();
    if all_vertex_ids.len() + mid_points.len() < 4 {
        return None;
    }
    let mut vertices: Vec<(f64, f64, f64)> = Vec::new();
    for id in &all_vertex_ids {
        let point = coordinates[id];
        vertices.push((point[0], point[1], point[2]));
    }
    for point in mid_points.values() {
        vertices.push((point[0], point[1], point[2]));
    }
    if !vertices.iter().all(|point| {
        [point.0, point.1, point.2]
            .iter()
            .all(|value| value.is_finite() && value.abs() <= MAX_MODEL_COORDINATE)
    }) {
        return None;
    }
    let mut vertex_index: HashMap<Key, u32> = HashMap::new();
    for (index, id) in all_vertex_ids.iter().enumerate() {
        vertex_index.insert((KEY_VERTEX, *id, 0), index as u32);
    }
    for (offset, key) in mid_points.keys().enumerate() {
        vertex_index.insert(*key, (all_vertex_ids.len() + offset) as u32);
    }
    let mut indexed: Vec<Vec<(u32, u32, u32)>> = Vec::new();
    for triangles in &per_face_triangles {
        let mut face_triangles = Vec::with_capacity(triangles.len());
        for triangle in triangles {
            face_triangles.push((
                *vertex_index.get(&triangle[0])?,
                *vertex_index.get(&triangle[1])?,
                *vertex_index.get(&triangle[2])?,
            ));
        }
        indexed.push(face_triangles);
    }
    let mut triangles = orient_shell(&indexed)?;
    let stats = mesh::mesh_stats(&triangles);
    if !stats.closed || !stats.manifold || !stats.oriented {
        return None;
    }
    if !one_triangle_component(&triangles) {
        return None;
    }
    for &triangle in &triangles {
        let area = mesh::triangle_area(triangle, &vertices);
        if !area.is_finite() || area <= 0.0 {
            return None;
        }
    }
    let mut volume = signed_volume(&vertices, &triangles);
    if volume < 0.0 {
        triangles = triangles.iter().map(|&(a, b, c)| (a, c, b)).collect();
        volume = -volume;
    }
    if !volume.is_finite() || volume <= 0.0 {
        return None;
    }
    let mut triangle_face_ids = Vec::new();
    for (face, face_triangles) in decoded_faces.iter().zip(indexed.iter()) {
        for _ in face_triangles {
            triangle_face_ids.push(face.face_id);
        }
    }
    Some(PlanarBodyMesh {
        body_id,
        face_ids: face_ids.to_vec(),
        vertices,
        triangles,
        triangle_face_ids,
        planar_faces_convex,
    })
}

/// Validate a class-8 body record's face list and tail.
fn valid_body_faces(
    body_class: u8,
    body_payload: &[u8],
    records: &Records<'_>,
) -> Option<Vec<u32>> {
    if body_class != BODY {
        return None;
    }
    let (face_ids, body_end) = references(body_payload)?;
    let tail = &body_payload[body_end..];
    // Measured body tails are count_token + 01 00 + 2*n + 2 bytes for an
    // n-face list.
    let unique: HashSet<u32> = face_ids.iter().copied().collect();
    let (tail_count, tail_pos) = reference_token(tail, 0)?;
    if face_ids.is_empty()
        || face_ids.len() > MAX_FACES
        || unique.len() != face_ids.len()
        || tail_count as usize != face_ids.len()
        || tail.len() - tail_pos != 2 * face_ids.len() + 4
        || tail[tail_pos..tail_pos + 2] != [0x01, 0x00]
        || face_ids
            .iter()
            .any(|face_id| records.class_of(*face_id) != Some(FACE))
    {
        return None;
    }
    Some(face_ids)
}

/// Every class-1-linked class-8 body whose face list fully resolves.
fn linked_bodies(records: &Records<'_>) -> Vec<(u32, Vec<u32>)> {
    let mut candidates = Vec::new();
    for id in &records.order {
        let (record_class, payload) = records.map[id];
        if record_class != LINK {
            continue;
        }
        let Some((link_refs, link_end)) = references(payload) else {
            continue;
        };
        if link_refs.len() != 1 || link_end != payload.len() {
            continue;
        }
        let body_id = link_refs[0];
        let Some((body_class, body_payload)) = records.get(body_id) else {
            continue;
        };
        let Some(face_ids) = valid_body_faces(body_class, body_payload, records) else {
            continue;
        };
        candidates.push((body_id, face_ids));
    }
    candidates
}

/// Every class-8 body whose face list fully resolves when no LINK exists.
fn unlinked_bodies(records: &Records<'_>) -> Vec<(u32, Vec<u32>)> {
    let mut candidates = Vec::new();
    for &body_id in &records.order {
        let (body_class, body_payload) = records.map[&body_id];
        if let Some(face_ids) = valid_body_faces(body_class, body_payload, records) {
            candidates.push((body_id, face_ids));
        }
    }
    candidates
}

pub(crate) fn reference_token(payload: &[u8], offset: usize) -> Option<(u32, usize)> {
    e5_tokens::compact(payload, offset, TagMode::E5Planar)
}

pub(crate) fn references(payload: &[u8]) -> Option<(Vec<u32>, usize)> {
    e5_tokens::references(payload, TagMode::E5Planar)
}

type Layout = (Vec<f64>, Vec<u32>);

/// Every length-closing (values, markers) layout of a parameter record.
fn parameter_layouts(payload: &[u8]) -> Option<(Vec<u32>, Vec<Layout>)> {
    let (ref_ids, refs_end) = references(payload)?;
    if ref_ids.len() < 2 || refs_end >= payload.len() {
        return None;
    }
    let count_tag = payload[refs_end];
    // Measured files use both one-byte counts (0x82 and 0x02) and u32
    // counts, with either no trailer or a three-byte trailer.
    let len = payload.len() as i64;
    let at = refs_end as i64;
    let mut layouts: Vec<(i64, usize)> = Vec::new();
    let byte_count = if count_tag >= 0x80 {
        i64::from(count_tag - 0x80)
    } else {
        i64::from(count_tag)
    };
    if count_tag >= 0x80 {
        let total = at + 1 + 12 * byte_count;
        if total == len || total == len - 3 {
            layouts.push((byte_count, refs_end + 1));
        }
    } else {
        for trailer in [0_i64, 3] {
            if at + 1 + 12 * byte_count + trailer == len {
                layouts.push((byte_count, refs_end + 1));
            }
        }
        if refs_end + 4 <= payload.len() {
            let word_count = i64::from(u32_le(payload, refs_end));
            for trailer in [0_i64, 3] {
                if at + 4 + 12 * word_count + trailer == len {
                    layouts.push((word_count, refs_end + 4));
                }
            }
        }
    }
    let mut decoded = Vec::new();
    for (count, offset) in layouts {
        if count != ref_ids.len() as i64 {
            continue;
        }
        let count = count as usize;
        let tail_start = (offset + 12 * count).min(payload.len());
        let tail = &payload[tail_start..];
        if !(tail.is_empty() || tail == [0, 0, 0]) {
            continue;
        }
        let values = (0..count)
            .map(|index| f64_le(payload, offset + 12 * index))
            .collect();
        let markers = (0..count)
            .map(|index| u32_le(payload, offset + 12 * index + 8))
            .collect();
        decoded.push((values, markers));
    }
    Some((ref_ids, decoded))
}

fn parameter_map(payload: &[u8]) -> Option<Vec<(u32, f64)>> {
    let (ref_ids, layouts) = parameter_layouts(payload)?;
    let candidates: Vec<&Vec<f64>> = layouts
        .iter()
        .filter(|(values, markers)| {
            values
                .iter()
                .zip(markers.iter())
                .all(|(value, marker)| value.is_finite() && *marker == 1)
        })
        .map(|(values, _)| values)
        .collect();
    if candidates.len() != 1 {
        return None;
    }
    unique_entries(ref_ids.into_iter().zip(candidates[0].iter().copied()))
}

/// The entries of a parameter record, one per reference.
///
/// A record may repeat one reference (N-250, #820: 356 such records).
/// Repeated entries are one map entry only when they are equal; differing
/// entries fail closed.
fn unique_entries<T: Copy + PartialEq>(
    entries: impl Iterator<Item = (u32, T)>,
) -> Option<Vec<(u32, T)>> {
    let mut mapped: Vec<(u32, T)> = Vec::new();
    for (ref_id, entry) in entries {
        match lookup(Some(&mapped), ref_id) {
            Some(existing) if existing != entry => return None,
            Some(_) => {}
            None => mapped.push((ref_id, entry)),
        }
    }
    Some(mapped)
}

/// Parameter values with their segment markers, for spline forms.
fn parameter_entries(payload: &[u8]) -> Option<Vec<(u32, (f64, u32))>> {
    let (ref_ids, layouts) = parameter_layouts(payload)?;
    let candidates: Vec<&Layout> = layouts
        .iter()
        .filter(|(values, markers)| {
            values.iter().zip(markers.iter()).all(|(value, marker)| {
                value.is_finite()
                    && value.abs() < UNBOUNDED_PARAMETER
                    && (1..=1024).contains(marker)
            })
        })
        .collect();
    if candidates.len() != 1 {
        return None;
    }
    let (values, markers) = candidates[0];
    unique_entries(
        ref_ids
            .into_iter()
            .zip(values.iter().copied().zip(markers.iter().copied())),
    )
}

fn lookup<T: Copy>(map: Option<&Vec<(u32, T)>>, id: u32) -> Option<T> {
    map?.iter()
        .find(|(key, _)| *key == id)
        .map(|(_, value)| *value)
}

// --- surfaces ----------------------------------------------------------------

type PlaneBasis = (V3, V3, V3);

fn orthonormal_pair(u_axis: &V3, v_axis: &V3) -> bool {
    !((dot3(u_axis, u_axis) - 1.0).abs() > 1e-9
        || (dot3(v_axis, v_axis) - 1.0).abs() > 1e-9
        || dot3(u_axis, v_axis).abs() > 1e-9)
}

fn plane90_axes(selector: u8) -> Option<(V3, V3)> {
    // byte -> (u-axis components, v-axis components) as signed
    // coordinate axes, measured on decoded disc/straight edges.
    match selector {
        46 => Some(([1.0, 0.0, 0.0], [0.0, 1.0, 0.0])),
        53 => Some(([0.0, 1.0, 0.0], [1.0, 0.0, 0.0])),
        29 => Some(([0.0, 1.0, 0.0], [0.0, 0.0, 1.0])),
        43 => Some(([0.0, 0.0, 1.0], [0.0, 1.0, 0.0])),
        51 => Some(([0.0, 0.0, 1.0], [1.0, 0.0, 0.0])),
        30 => Some(([1.0, 0.0, 0.0], [0.0, 0.0, 1.0])),
        _ => None,
    }
}

fn plane_basis(payload: &[u8]) -> Option<PlaneBasis> {
    let len = payload.len();
    if len == 0 || payload[0] != 0x80 {
        return None;
    }
    if len == 90 {
        // Compact axis-aligned form: origin, one selector byte, the two
        // axis signs, two 1.0 markers, then bounds.
        let (u_parts, v_parts) = plane90_axes(payload[25])?;
        let origin: V3 = f64s_at(payload, 1);
        let [sign_u, sign_v, marker_a, marker_b] = f64s_at::<4>(payload, 26);
        if !finite(&origin)
            || sign_u.abs() != 1.0
            || sign_v.abs() != 1.0
            || marker_a != 1.0
            || marker_b != 1.0
        {
            return None;
        }
        let u_axis = u_parts.map(|part| sign_u * part);
        let v_axis = v_parts.map(|part| sign_v * part);
        return Some((origin, u_axis, v_axis));
    }
    if len == 98 {
        // Partial-axes variant: three stored components, the rest implicit.
        let origin: V3 = f64s_at(payload, 1);
        let [a, b, c, marker] = f64s_at::<4>(payload, 26);
        if !finite(&[a, b, c]) || marker != 1.0 {
            return None;
        }
        let (u_axis, v_axis) = match payload[25] {
            14 => ([a, 0.0, 0.0], [0.0, b, c]),
            21 => ([0.0, a, 0.0], [b, 0.0, c]),
            28 => ([a, b, 0.0], [0.0, 0.0, c]),
            35 => ([0.0, 0.0, a], [b, c, 0.0]),
            42 => ([a, 0.0, b], [0.0, c, 0.0]),
            49 => ([0.0, a, b], [c, 0.0, 0.0]),
            _ => return None,
        };
        if !finite(&origin) || !orthonormal_pair(&u_axis, &v_axis) {
            return None;
        }
        return Some((origin, u_axis, v_axis));
    }
    if len == 106 {
        // Four stored components with the remaining components implicit.
        let origin: V3 = f64s_at(payload, 1);
        let [a, b, c, d, marker_a, marker_b] = f64s_at::<6>(payload, 26);
        if marker_a != 1.0 || marker_b != 1.0 {
            return None;
        }
        let (u_axis, v_axis) = match payload[25] {
            36 => ([a, b, 0.0], [c, d, 0.0]),
            9 => {
                if b != 0.0 || c != 0.0 || a.abs() != 1.0 || d != 1.0 {
                    return None;
                }
                ([0.0, a, 0.0], [0.0, 0.0, d])
            }
            18 => {
                if b != 0.0 || c != 0.0 || a.abs() != 1.0 || d != -1.0 {
                    return None;
                }
                ([a, 0.0, 0.0], [0.0, 0.0, d])
            }
            _ => return None,
        };
        if !finite(&origin) || !orthonormal_pair(&u_axis, &v_axis) {
            return None;
        }
        return Some((origin, u_axis, v_axis));
    }
    if len == 114 && payload[25] == 32 {
        // U stored in full, V stored in the xy-plane, then two markers.
        let origin: V3 = f64s_at(payload, 1);
        let u_axis: V3 = f64s_at(payload, 26);
        let [vx, vy] = f64s_at::<2>(payload, 50);
        let v_axis = [vx, vy, 0.0];
        let [marker_a, marker_b] = f64s_at::<2>(payload, 66);
        if !finite(&origin)
            || !(marker_a == 1.0 && marker_b == 1.0)
            || !orthonormal_pair(&u_axis, &v_axis)
        {
            return None;
        }
        return Some((origin, u_axis, v_axis));
    }
    if len == 122 && payload[25] == 0 {
        // Explicit-axes variant: origin, zero byte, U, V, two markers.
        let origin: V3 = f64s_at(payload, 1);
        let axes = f64s_at::<6>(payload, 26);
        let u_axis = [axes[0], axes[1], axes[2]];
        let v_axis = [axes[3], axes[4], axes[5]];
        let [marker_a, marker_b] = f64s_at::<2>(payload, 74);
        if !finite(&origin)
            || !finite(&axes)
            || !(marker_a == 1.0 && marker_b == 1.0)
            || !orthonormal_pair(&u_axis, &v_axis)
        {
            return None;
        }
        return Some((origin, u_axis, v_axis));
    }
    if len != 121 {
        return None;
    }
    let values = f64s_at::<15>(payload, 1);
    if !finite(&values) {
        return None;
    }
    let origin = [values[0], values[1], values[2]];
    let u_axis = [values[3], values[4], values[5]];
    let v_axis = [values[6], values[7], values[8]];
    if !orthonormal_pair(&u_axis, &v_axis) {
        return None;
    }
    Some((origin, u_axis, v_axis))
}

#[derive(Debug, Clone, Copy)]
struct CylinderBasis {
    origin: V3,
    u_axis: V3,
    v_axis: V3,
    radius: f64,
    u_min: f64,
    u_max: f64,
}

/// A class-0xc9 cylinder (129 B / 16 f64, or the 137 B / 17 f64 form).
fn cylinder_basis(payload: &[u8]) -> Option<CylinderBasis> {
    if !(payload.len() == 129 || payload.len() == 137) || payload[0] != 0x80 {
        return None;
    }
    let count = (payload.len() - 1) / 8;
    let values: Vec<f64> = (0..count)
        .map(|index| f64_le(payload, 1 + 8 * index))
        .collect();
    if !finite(&values) {
        return None;
    }
    let origin = [values[0], values[1], values[2]];
    let u_axis = [values[3], values[4], values[5]];
    let v_axis = [values[6], values[7], values[8]];
    let (radius, u_min, u_max, v_min, v_max) =
        (values[9], values[10], values[11], values[12], values[13]);
    if values[14] != 1.0 || values[15] != 1.0 {
        return None;
    }
    if !orthonormal_pair(&u_axis, &v_axis) {
        return None;
    }
    if radius <= 0.0 || u_min >= u_max || v_min >= v_max {
        return None;
    }
    let width = u_max - u_min;
    if width > 2.0 * PI * radius * (1.0 + 1e-7) {
        return None;
    }
    Some(CylinderBasis {
        origin,
        u_axis,
        v_axis,
        radius,
        u_min,
        u_max,
    })
}

fn cylinder_point(basis: &CylinderBasis, u: f64, v: f64) -> Option<V3> {
    let phi = u / basis.radius;
    let axial = cross(&basis.u_axis, &basis.v_axis);
    let (cos_phi, sin_phi) = (phi.cos(), phi.sin());
    let point: V3 = std::array::from_fn(|i| {
        basis.origin[i]
            + basis.radius * (cos_phi * basis.u_axis[i] + sin_phi * basis.v_axis[i])
            + v * axial[i]
    });
    finite(&point).then_some(point)
}

#[derive(Debug, Clone, Copy)]
struct ConeBasis {
    origin: V3,
    u_axis: V3,
    v_axis: V3,
    w_axis: V3,
    /// Between the wall and the plane across the axis.
    wall_angle: f64,
    radius: f64,
    scale: f64,
}

/// A class-0xca cone surface (185 B / 23 f64).
fn cone_basis(payload: &[u8]) -> Option<ConeBasis> {
    if payload.len() != 185 || payload[0] != 0x80 {
        return None;
    }
    let values = f64s_at::<23>(payload, 1);
    if !finite(&values) {
        return None;
    }
    let triple = |at: usize| [values[at], values[at + 1], values[at + 2]];
    let (origin, u_axis, v_axis, w_axis) = (triple(0), triple(3), triple(6), triple(9));
    let (wall_angle, radius, theta_min, theta_max, v_min, v_max, scale) = (
        values[12], values[13], values[14], values[15], values[16], values[17], values[18],
    );
    if values[19] != 1.0 || values[20] != 0.0 {
        return None;
    }
    if values[21] != theta_min || values[22] != theta_max {
        return None;
    }
    for axis in [&u_axis, &v_axis, &w_axis] {
        if (dot3(axis, axis) - 1.0).abs() > 1e-9 {
            return None;
        }
    }
    let dots = [
        dot3(&u_axis, &v_axis),
        dot3(&u_axis, &w_axis),
        dot3(&v_axis, &w_axis),
    ];
    if dots.iter().any(|value| value.abs() > 1e-9) {
        return None;
    }
    let axis_cross = cross(&u_axis, &v_axis);
    if (0..3).any(|i| (axis_cross[i] - w_axis[i]).abs() > 1e-9) {
        return None;
    }
    if !(0.0 < wall_angle && wall_angle < PI / 2.0) {
        return None;
    }
    if radius <= 0.0 || scale <= 0.0 || theta_min >= theta_max || v_min >= v_max {
        return None;
    }
    if theta_max - theta_min > 2.0 * PI * (1.0 + 1e-7) {
        return None;
    }
    Some(ConeBasis {
        origin,
        u_axis,
        v_axis,
        w_axis,
        wall_angle,
        radius,
        scale,
    })
}

fn cone_point(basis: &ConeBasis, u: f64, v: f64) -> Option<V3> {
    let theta = u / basis.scale;
    let ring_radius = basis.radius + v * basis.wall_angle.cos();
    let axial = v * basis.wall_angle.sin();
    let (cos_theta, sin_theta) = (theta.cos(), theta.sin());
    let point: V3 = std::array::from_fn(|i| {
        basis.origin[i]
            + ring_radius * (cos_theta * basis.u_axis[i] + sin_theta * basis.v_axis[i])
            + axial * basis.w_axis[i]
    });
    finite(&point).then_some(point)
}

fn plane_point(payload: &[u8], u: f64, v: f64) -> Option<V3> {
    let (origin, u_axis, v_axis) = plane_basis(payload)?;
    let point: V3 = std::array::from_fn(|i| origin[i] + u * u_axis[i] + v * v_axis[i]);
    finite(&point).then_some(point)
}

struct Pcurve96 {
    u0: f64,
    v0: f64,
    du: f64,
    dv: f64,
    native_start: f64,
    native_end: f64,
    values: Vec<f64>,
}

/// Linear coefficients of a class-0x96 form (the 64- or 48-byte form).
fn pcurve96_coeffs(payload: &[u8]) -> Option<Pcurve96> {
    let (_, refs_end) = references(payload)?;
    let remainder = payload.len() - refs_end;
    if remainder == 64 {
        let values = f64s_at::<8>(payload, refs_end);
        let [u0, v0, sentinel, du, dv, native_start, native_end, marker] = values;
        if sentinel > -1e250 || marker != 1.0 {
            return None;
        }
        Some(Pcurve96 {
            u0,
            v0,
            du,
            dv,
            native_start,
            native_end,
            values: values.to_vec(),
        })
    } else if remainder == 48 {
        let values = f64s_at::<6>(payload, refs_end);
        let [u0, v0, du, dv, native_start, native_end] = values;
        Some(Pcurve96 {
            u0,
            v0,
            du,
            dv,
            native_start,
            native_end,
            values: values.to_vec(),
        })
    } else {
        None
    }
}

/// Convert 0x97 arc-length values to a paired cylinder p-curve's t —
/// the twin's ``_arc97_cylinder_parameters``.
fn arc97_cylinder_parameters(
    records: &Records<'_>,
    arc_id: u32,
    candidate_id: u32,
    candidate_surface_id: u32,
    start_s: f64,
    end_s: f64,
) -> Option<(f64, f64)> {
    let arc_record = records.get(arc_id)?;
    let candidate_record = records.get(candidate_id)?;
    let surface_record = records.get(candidate_surface_id)?;
    if arc_record.0 != ARC_PCURVE || candidate_record.0 != PCURVE {
        return None;
    }
    if !start_s.is_finite()
        || !end_s.is_finite()
        || start_s == end_s
        || start_s.abs() >= UNBOUNDED_PARAMETER
        || end_s.abs() >= UNBOUNDED_PARAMETER
    {
        return None;
    }
    let (arc_refs, arc_end) = references(arc_record.1)?;
    if arc_refs.len() != 1 {
        return None;
    }
    let plane_record = records.get(arc_refs[0])?;
    if plane_record.0 != PLANE {
        return None;
    }
    let plane = plane_basis(plane_record.1);
    let cylinder = cylinder_basis(surface_record.1);
    let coeffs = pcurve96_coeffs(candidate_record.1);
    let (Some(plane), Some(cylinder), Some(coeffs)) = (plane, cylinder, coeffs) else {
        return None;
    };
    let remainder = arc_record.1.len() - arc_end;
    let values: Vec<f64> = if remainder == 56 {
        f64s_at::<7>(arc_record.1, arc_end).to_vec()
    } else if remainder == 64 {
        f64s_at::<8>(arc_record.1, arc_end).to_vec()
    } else {
        return None;
    };
    let (centre_u, centre_v, arc_radius, s_min, s_max, marker) = (
        values[0], values[1], values[3], values[4], values[5], values[6],
    );
    if !finite(&values)
        || arc_radius <= 0.0
        || s_min >= s_max
        || s_min.abs() >= UNBOUNDED_PARAMETER
        || s_max.abs() >= UNBOUNDED_PARAMETER
        || (marker - 1.0).abs() > 1e-9
    {
        return None;
    }
    let (plane_origin, plane_u, plane_v) = plane;
    let radius = cylinder.radius;
    if (arc_radius - radius).abs() > 1e-6 * max_with_one([radius]) {
        return None;
    }
    let centre: V3 =
        std::array::from_fn(|i| plane_origin[i] + centre_u * plane_u[i] + centre_v * plane_v[i]);
    let relative: V3 = std::array::from_fn(|i| centre[i] - cylinder.origin[i]);
    let radial = py_hypot(
        dot3(&relative, &cylinder.u_axis),
        dot3(&relative, &cylinder.v_axis),
    );
    if radial > 1e-6 * max_with_one([radius, py_hypot(centre_u, centre_v)]) {
        return None;
    }
    let axial = cross(&cylinder.u_axis, &cylinder.v_axis);
    let plane_normal = cross(&plane_u, &plane_v);
    if dot3(&plane_u, &axial).abs() > 1e-6 || dot3(&plane_v, &axial).abs() > 1e-6 {
        return None;
    }
    let sign_dot = dot3(&plane_normal, &axial);
    if (sign_dot.abs() - 1.0).abs() > 1e-6 {
        return None;
    }
    let direction = if sign_dot > 0.0 { 1.0 } else { -1.0 };
    let phi0 = dot3(&plane_u, &cylinder.v_axis).atan2(dot3(&plane_u, &cylinder.u_axis));
    let mut u_start = radius * (phi0 + direction * start_s / arc_radius);
    let mut u_end = radius * (phi0 + direction * end_s / arc_radius);
    let period = 2.0 * PI * radius;
    // The 1e-9 nudge keeps a segment starting a rounding-error below a
    // whole-turn boundary from being shifted by an extra turn.
    let turns = ((u_start.min(u_end) - cylinder.u_min) / period + 1e-9).floor();
    let shift = (if turns == 0.0 { 0.0 } else { -turns }) * period;
    u_start += shift;
    u_end += shift;
    let (u0, du) = (coeffs.u0, coeffs.du);
    if du == 0.0 || !du.is_finite() {
        return None;
    }
    let t_start = (u_start - u0) / du;
    let t_end = (u_end - u0) / du;
    if t_start == t_end
        || !t_start.is_finite()
        || !t_end.is_finite()
        || t_start.abs() >= UNBOUNDED_PARAMETER
        || t_end.abs() >= UNBOUNDED_PARAMETER
    {
        return None;
    }
    Some(if t_start < t_end {
        (t_start, t_end)
    } else {
        (t_end, t_start)
    })
}

#[derive(Debug, Clone, Copy)]
struct SphereBasis {
    origin: V3,
    u_axis: V3,
    v_axis: V3,
    w_axis: V3,
    radius: f64,
}

/// A class-0xcb sphere (145 or 153 B): centre, three axes scaled by the
/// radius (W the pole axis) and the radius as word 12.
fn sphere_basis(payload: &[u8]) -> Option<SphereBasis> {
    if !(payload.len() == 145 || payload.len() == 153) || payload[0] != 0x80 {
        return None;
    }
    let values = f64s_at::<13>(payload, 1);
    if !finite(&values) {
        return None;
    }
    let radius = values[12];
    if radius <= 0.0 {
        return None;
    }
    let axis = |at: usize| -> V3 { std::array::from_fn(|i| values[at + i] / radius) };
    let (u_axis, v_axis, w_axis) = (axis(3), axis(6), axis(9));
    for axis in [&u_axis, &v_axis, &w_axis] {
        if (dot3(axis, axis) - 1.0).abs() > 1e-9 {
            return None;
        }
    }
    if dot3(&u_axis, &v_axis).abs() > 1e-9 {
        return None;
    }
    let normal = cross(&u_axis, &v_axis);
    if (0..3).any(|i| (normal[i] - w_axis[i]).abs() > 1e-9) {
        return None;
    }
    Some(SphereBasis {
        origin: [values[0], values[1], values[2]],
        u_axis,
        v_axis,
        w_axis,
        radius,
    })
}

/// Evaluate a sphere at surface (u, v), both arc lengths.
fn sphere_point(basis: &SphereBasis, u: f64, v: f64) -> Option<V3> {
    let (theta, phi) = (u / basis.radius, v / basis.radius);
    let (ring, axial) = (basis.radius * phi.cos(), basis.radius * phi.sin());
    let (cos_theta, sin_theta) = (theta.cos(), theta.sin());
    let point: V3 = std::array::from_fn(|i| {
        basis.origin[i]
            + ring * (cos_theta * basis.u_axis[i] + sin_theta * basis.v_axis[i])
            + axial * basis.w_axis[i]
    });
    finite(&point).then_some(point)
}

type Points = (Vec<V3>, Vec<V2>);

fn bounded_range(start: f64, end: f64) -> bool {
    start.is_finite()
        && end.is_finite()
        && start.abs() < UNBOUNDED_PARAMETER
        && end.abs() < UNBOUNDED_PARAMETER
        && start < end
}

/// ``max(1, math.ceil(value / _ARC_STEP_RAD - 1e-9))`` as a segment
/// count, ``None`` above ``MAX_FACE_VERTICES``.
fn arc_segments(delta: f64) -> Option<usize> {
    let segments = (delta / ARC_STEP_RAD - 1e-9).ceil().max(1.0);
    if segments > MAX_FACE_VERTICES as f64 {
        return None;
    }
    Some(segments as usize)
}

fn sample_parameter(start: f64, end: f64, index: usize, segments: usize) -> f64 {
    start + (end - start) * (index as f64 / segments as f64)
}

/// Evaluate one class-0x96 p-curve between its parameter records.
fn pcurve96_points(
    payload: &[u8],
    surface_id: u32,
    surface_record: (u8, &[u8]),
    start_parameter: f64,
    end_parameter: f64,
    records: &Records<'_>,
) -> Option<Points> {
    let (refs, _) = references(payload)?;
    if refs != [surface_id] {
        return None;
    }
    let coeffs = pcurve96_coeffs(payload)?;
    let (u0, v0, du, dv) = (coeffs.u0, coeffs.v0, coeffs.du, coeffs.dv);
    if !finite(&coeffs.values)
        || coeffs.native_start >= coeffs.native_end
        || coeffs.native_start.abs() >= UNBOUNDED_PARAMETER
        || coeffs.native_end.abs() >= UNBOUNDED_PARAMETER
        || !bounded_range(start_parameter, end_parameter)
    {
        return None;
    }
    if surface_record.0 == PLANE {
        let (origin, u_axis, v_axis) = plane_basis(surface_record.1)?;
        let mut points = Vec::new();
        for parameter in [start_parameter, end_parameter] {
            let (u, v) = (u0 + du * parameter, v0 + dv * parameter);
            let point: V3 = std::array::from_fn(|i| origin[i] + u * u_axis[i] + v * v_axis[i]);
            if !finite(&point) {
                return None;
            }
            points.push(point);
        }
        return Some((points, Vec::new()));
    }
    let delta = |scale: f64| (du * (end_parameter - start_parameter)).abs() / scale;
    let sample = |segments: usize, evaluate: &dyn Fn(f64, f64) -> Option<V3>| -> Option<Points> {
        let mut points = Vec::new();
        let mut uv_points = Vec::new();
        for index in 0..=segments {
            let parameter = sample_parameter(start_parameter, end_parameter, index, segments);
            let (u, v) = (u0 + du * parameter, v0 + dv * parameter);
            points.push(evaluate(u, v)?);
            uv_points.push([u, v]);
        }
        Some((points, uv_points))
    };
    let segments_for = |delta: f64| -> Option<usize> {
        if delta == 0.0 {
            Some(1)
        } else {
            arc_segments(delta)
        }
    };
    match surface_record.0 {
        CYLINDER => {
            let basis = cylinder_basis(surface_record.1)?;
            let segments = segments_for(delta(basis.radius))?;
            sample(segments, &|u, v| cylinder_point(&basis, u, v))
        }
        CONE => {
            let basis = cone_basis(surface_record.1)?;
            let segments = segments_for(delta(basis.scale))?;
            sample(segments, &|u, v| cone_point(&basis, u, v))
        }
        EXTRUSION => {
            let basis = d2_basis(records, surface_id)?;
            let segments = segments_for(delta(basis.ellipse.scale))?;
            sample(segments, &|u, v| d2_point(&basis, u, v))
        }
        TORUS => {
            let basis = torus_basis(surface_record.1)?;
            let span = (end_parameter - start_parameter).abs();
            let angular = (du * span).abs() / basis.major;
            let tube = (dv * span).abs() / basis.minor;
            if !angular.is_finite() || !tube.is_finite() {
                return None;
            }
            let segments = segments_for(angular.max(tube))?;
            sample(segments, &|u, v| torus_point(&basis, u, v))
        }
        SPHERE => {
            // A sphere is the torus with one radius for both angles.
            let basis = sphere_basis(surface_record.1)?;
            let span = (end_parameter - start_parameter).abs();
            let angular = (du * span).abs() / basis.radius;
            let tube = (dv * span).abs() / basis.radius;
            if !angular.is_finite() || !tube.is_finite() {
                return None;
            }
            let segments = segments_for(angular.max(tube))?;
            sample(segments, &|u, v| sphere_point(&basis, u, v))
        }
        _ => None,
    }
}

#[derive(Debug, Clone, Copy)]
struct Ellipse {
    centre_u: f64,
    centre_v: f64,
    semi_a: f64,
    semi_b: f64,
    /// Of the first axis, from u.
    tilt: f64,
    scale: f64,
}

/// The (u, v) point of a decoded class-0x98 ellipse.
fn ellipse98_uv(ellipse: &Ellipse, parameter: f64) -> V2 {
    let angle = parameter / ellipse.scale;
    let (along, across) = (ellipse.semi_a * angle.cos(), ellipse.semi_b * angle.sin());
    let (cos_tilt, sin_tilt) = (ellipse.tilt.cos(), ellipse.tilt.sin());
    [
        ellipse.centre_u + along * cos_tilt - across * sin_tilt,
        ellipse.centre_v + along * sin_tilt + across * cos_tilt,
    ]
}

/// A class-0x98 ellipse p-curve.
fn ellipse98(payload: &[u8]) -> Option<Ellipse> {
    let (refs, refs_end) = references(payload)?;
    if refs.len() != 1 {
        return None;
    }
    let remainder = &payload[refs_end..];
    if !(remainder.len() == 72 || remainder.len() == 80) {
        return None;
    }
    let [centre_u, centre_v] = f64s_at::<2>(remainder, 0);
    if (u32_le(remainder, 16), u32_le(remainder, 20)) != (1, 1) {
        return None;
    }
    let [semi_a, semi_b] = f64s_at::<2>(remainder, 24);
    let [tilt, start, end, marker] = f64s_at::<4>(remainder, 40);
    if !finite(&[centre_u, centre_v, semi_a, semi_b, tilt, start, end])
        || semi_a <= 0.0
        || semi_b <= 0.0
        || !(0.0 <= start && start < end)
        || marker != 1.0
    {
        return None;
    }
    let scale = py_hypot(semi_a, semi_b);
    if end > 2.0 * PI * scale * (1.0 + 1e-6) {
        return None;
    }
    Some(Ellipse {
        centre_u,
        centre_v,
        semi_a,
        semi_b,
        tilt,
        scale,
    })
}

/// Evaluate a class-0x98 ellipse p-curve on its plane surface.
fn ellipse98_points(
    payload: &[u8],
    surface_id: u32,
    surface_record: (u8, &[u8]),
    start_parameter: f64,
    end_parameter: f64,
) -> Option<Points> {
    let (refs, _) = references(payload)?;
    if refs != [surface_id] || surface_record.0 != PLANE {
        return None;
    }
    let ellipse = ellipse98(payload);
    let basis = plane_basis(surface_record.1);
    let (Some(ellipse), Some((origin, u_axis, v_axis))) = (ellipse, basis) else {
        return None;
    };
    if !bounded_range(start_parameter, end_parameter) {
        return None;
    }
    let segments = ((end_parameter - start_parameter) / ellipse.scale / ARC_STEP_RAD - 1e-9)
        .ceil()
        .max(1.0);
    if segments > MAX_FACE_VERTICES as f64 {
        return None;
    }
    let segments = segments as usize;
    let mut points = Vec::new();
    for index in 0..=segments {
        let parameter = sample_parameter(start_parameter, end_parameter, index, segments);
        let [u, v] = ellipse98_uv(&ellipse, parameter);
        let point: V3 = std::array::from_fn(|i| origin[i] + u * u_axis[i] + v * v_axis[i]);
        if !finite(&point) {
            return None;
        }
        points.push(point);
    }
    Some((points, Vec::new()))
}

#[derive(Debug, Clone, Copy)]
struct D2Basis {
    direction: V3,
    v_min: f64,
    v_max: f64,
    u_max: f64,
    ellipse: Ellipse,
    plane: PlaneBasis,
}

/// A class-0xd2 extruded surface with an ellipse profile.
fn d2_basis(records: &Records<'_>, surface_id: u32) -> Option<D2Basis> {
    let record = records.get(surface_id)?;
    if record.0 != EXTRUSION {
        return None;
    }
    let (refs, refs_end) = references(record.1)?;
    if refs.len() != 1 {
        return None;
    }
    let remainder = &record.1[refs_end..];
    if remainder.len() != 80 {
        return None;
    }
    let direction: V3 = f64s_at(remainder, 0);
    let [v_min, v_max, v_marker] = f64s_at::<3>(remainder, 24);
    let [u_zero_a, u_zero_b, u_max] = f64s_at::<3>(remainder, 48);
    if !finite(&[
        direction[0],
        direction[1],
        direction[2],
        v_min,
        v_max,
        u_max,
    ]) || (dot3(&direction, &direction) - 1.0).abs() > 1e-9
        || v_marker != 1.0
        || v_min >= v_max
        || u_zero_a != 0.0
        || u_zero_b != 0.0
        || u_max <= 0.0
        || (u32_le(remainder, 72), u32_le(remainder, 76)) != (1, 1)
    {
        return None;
    }
    let curve_record = records.get(refs[0])?;
    if curve_record.0 != CURVE {
        return None;
    }
    let (curve_refs, _) = references(curve_record.1)?;
    if curve_refs.len() != 1 {
        return None;
    }
    let profile_record = records.get(curve_refs[0])?;
    if profile_record.0 != ELLIPSE_PCURVE {
        return None;
    }
    let ellipse = ellipse98(profile_record.1);
    let profile_refs = references(profile_record.1);
    let (Some(ellipse), Some((profile_refs, _))) = (ellipse, profile_refs) else {
        return None;
    };
    if profile_refs.len() != 1 {
        return None;
    }
    let plane_record = records.get(profile_refs[0])?;
    if plane_record.0 != PLANE {
        return None;
    }
    let plane = plane_basis(plane_record.1)?;
    Some(D2Basis {
        direction,
        v_min,
        v_max,
        u_max,
        ellipse,
        plane,
    })
}

fn d2_point(basis: &D2Basis, u: f64, v: f64) -> Option<V3> {
    let (origin, u_axis, v_axis) = basis.plane;
    let [profile_u, profile_v] = ellipse98_uv(&basis.ellipse, u);
    let point: V3 = std::array::from_fn(|i| {
        origin[i] + profile_u * u_axis[i] + profile_v * v_axis[i] + v * basis.direction[i]
    });
    finite(&point).then_some(point)
}

/// Evaluate one surface at (u, v); the uv rides along on curved faces.
fn surface_uv_point(
    surface_record: (u8, &[u8]),
    u: f64,
    v: f64,
    records: &Records<'_>,
    surface_id: u32,
) -> Option<(V3, Option<V2>)> {
    match surface_record.0 {
        PLANE => plane_point(surface_record.1, u, v).map(|point| (point, None)),
        CYLINDER => {
            let basis = cylinder_basis(surface_record.1)?;
            cylinder_point(&basis, u, v).map(|point| (point, Some([u, v])))
        }
        CONE => {
            let basis = cone_basis(surface_record.1)?;
            cone_point(&basis, u, v).map(|point| (point, Some([u, v])))
        }
        EXTRUSION => {
            let basis = d2_basis(records, surface_id)?;
            d2_point(&basis, u, v).map(|point| (point, Some([u, v])))
        }
        TORUS => {
            let basis = torus_basis(surface_record.1)?;
            torus_point(&basis, u, v).map(|point| (point, Some([u, v])))
        }
        SPHERE => {
            let basis = sphere_basis(surface_record.1)?;
            sphere_point(&basis, u, v).map(|point| (point, Some([u, v])))
        }
        _ => None,
    }
}

struct Spline {
    knots: Vec<f64>,
    /// The native range: the whole knot range or a trimmed part of it.
    native: (f64, f64),
    us: Vec<f64>,
    vs: Vec<f64>,
    dus: Vec<f64>,
    dvs: Vec<f64>,
    acc_u: Vec<f64>,
    acc_v: Vec<f64>,
}

/// A class-0xa0 spline p-curve (quintic Hermite in (u, v)).
fn spline_a0(payload: &[u8]) -> Option<Spline> {
    let (refs, refs_end) = references(payload)?;
    if refs.len() != 1 {
        return None;
    }
    let remainder = &payload[refs_end..];
    if remainder.len() < 42 {
        return None;
    }
    let head: [u32; 7] = std::array::from_fn(|index| u32_le(remainder, 4 * index));
    let span_count = head[3];
    if head != [5, 0, 0, span_count, 0, 0, 0]
        || span_count < 2
        || remainder.len() as u64 != 42 + 60 * u64::from(span_count)
    {
        return None;
    }
    let n = span_count as usize;
    let mut knots = vec![0.0_f64];
    for index in 0..n - 1 {
        knots.push(f64_le(remainder, 28 + 8 * index));
    }
    if !knots[1..]
        .iter()
        .all(|value| value.is_finite() && 0.0 < *value && *value < UNBOUNDED_PARAMETER)
        || (0..knots.len() - 1).any(|index| knots[index] >= knots[index + 1])
    {
        return None;
    }
    let multiplicity_at = 28 + 8 * (n - 1);
    let multiplicities: Vec<u32> = (0..=n)
        .map(|index| u32_le(remainder, multiplicity_at + 4 * index))
        .collect();
    let mut expected = vec![6_u32];
    expected.extend(std::iter::repeat_n(3_u32, n - 2));
    expected.extend([6_u32, span_count]);
    if multiplicities != expected {
        return None;
    }
    let start = 24 + 12 * n;
    let values: Vec<f64> = (0..4 * n)
        .map(|index| f64_le(remainder, start + 8 * index))
        .collect();
    let tail = start + 32 * n;
    if u16_le(remainder, tail) != 1 {
        return None;
    }
    let accelerations: Vec<f64> = (0..2 * n)
        .map(|index| f64_le(remainder, tail + 2 + 8 * index))
        .collect();
    let last_knot = knots[knots.len() - 1];
    let native = (
        f64_le(remainder, remainder.len() - 16),
        f64_le(remainder, remainder.len() - 8),
    );
    if !(0.0 <= native.0 && native.0 < native.1 && native.1 <= last_knot)
        || !finite(&values)
        || !finite(&accelerations)
    {
        return None;
    }
    Some(Spline {
        knots,
        native,
        us: values[..n].to_vec(),
        vs: values[n..2 * n].to_vec(),
        dus: values[2 * n..3 * n].to_vec(),
        dvs: values[3 * n..].to_vec(),
        acc_u: accelerations[..n].to_vec(),
        acc_v: accelerations[n..].to_vec(),
    })
}

/// Quintic in s=(t-t0)/h matching values/derivatives at both ends.
fn quintic_coeffs(p0: f64, p1: f64, m0: f64, m1: f64, a0: f64, a1: f64, h: f64) -> [f64; 6] {
    let c0 = p0;
    let c1 = h * m0;
    let c2 = h * h * a0 / 2.0;
    let r0 = p1 - c0 - c1 - c2;
    let r1 = h * m1 - c1 - 2.0 * c2;
    let r2 = h * h * a1 - 2.0 * c2;
    let s1 = r1 - 3.0 * r0;
    let s2 = r2 - 6.0 * r0;
    let c5 = (s2 - 6.0 * s1) / 2.0;
    let c4 = s1 - 2.0 * c5;
    let c3 = r0 - c4 - c5;
    [c0, c1, c2, c3, c4, c5]
}

fn horner(coeffs: &[f64; 6], fraction: f64) -> f64 {
    let mut value = coeffs[5];
    for coeff in coeffs[..5].iter().rev() {
        value = value * fraction + coeff;
    }
    value
}

/// Evaluate a class-0xa0 spline p-curve between parameter values.
fn spline_a0_points(
    payload: &[u8],
    surface_id: u32,
    surface_record: (u8, &[u8]),
    start_parameter: f64,
    end_parameter: f64,
    records: &Records<'_>,
) -> Option<Points> {
    let (refs, _) = references(payload)?;
    if refs != [surface_id] {
        return None;
    }
    let spline = spline_a0(payload)?;
    let knots = &spline.knots;
    if !bounded_range(start_parameter, end_parameter) {
        return None;
    }
    let first_knot = knots[0];
    let last_knot = knots[knots.len() - 1];
    let tolerance = 1e-9 * max_with_one([last_knot]);
    if start_parameter < first_knot - tolerance || end_parameter > last_knot + tolerance {
        return None;
    }
    let start_parameter = start_parameter.max(first_knot);
    let end_parameter = end_parameter.min(last_knot);
    let t_step = max_first(0.35, (end_parameter - start_parameter) / 128.0);
    let mut parameters: Vec<f64> = Vec::new();
    for index in 0..knots.len() - 1 {
        let seg_start = max_first(start_parameter, knots[index]);
        let seg_end = min_first(end_parameter, knots[index + 1]);
        if seg_end <= seg_start {
            continue;
        }
        let subdivisions = ((seg_end - seg_start) / t_step).ceil().max(1.0);
        if subdivisions > MAX_FACE_VERTICES as f64 {
            return None;
        }
        let subdivisions = subdivisions as usize;
        let first = usize::from(!parameters.is_empty());
        for step in first..=subdivisions {
            parameters
                .push(seg_start + (seg_end - seg_start) * (step as f64 / subdivisions as f64));
        }
    }
    if parameters.is_empty() || parameters.len() > MAX_FACE_VERTICES {
        return None;
    }
    let mut points = Vec::new();
    let mut uv_points = Vec::new();
    for parameter in parameters {
        let right = knots.partition_point(|knot| *knot <= parameter);
        let index = (right.saturating_sub(1)).min(knots.len() - 2);
        let h = knots[index + 1] - knots[index];
        let fraction = (parameter - knots[index]) / h;
        let u_coeffs = quintic_coeffs(
            spline.us[index],
            spline.us[index + 1],
            spline.dus[index],
            spline.dus[index + 1],
            spline.acc_u[index],
            spline.acc_u[index + 1],
            h,
        );
        let v_coeffs = quintic_coeffs(
            spline.vs[index],
            spline.vs[index + 1],
            spline.dvs[index],
            spline.dvs[index + 1],
            spline.acc_v[index],
            spline.acc_v[index + 1],
            h,
        );
        let u = horner(&u_coeffs, fraction);
        let v = horner(&v_coeffs, fraction);
        let (point, uv) = surface_uv_point(surface_record, u, v, records, surface_id)?;
        points.push(point);
        if let Some(uv) = uv {
            uv_points.push(uv);
        }
    }
    Some((points, uv_points))
}

/// Python ``max(a, b)``: ``a`` unless ``b`` is strictly greater.
fn max_first(a: f64, b: f64) -> f64 {
    if b > a { b } else { a }
}

/// Python ``min(a, b)``: ``a`` unless ``b`` is strictly smaller.
fn min_first(a: f64, b: f64) -> f64 {
    if b < a { b } else { a }
}

/// Marks of a ratio of cosine groups: ``u16 3, u16 2`` before the numerator
/// and ``u16 2`` before the denominator.
const RATIO_HEAD: &[u8] = b"\x03\x00\x02\x00";
const RATIO_SPLIT: &[u8] = b"\x02\x00";
const RATIO_BYTES: usize = 70;

/// A ratio of two cosine groups of one wave number.
#[derive(Debug, Clone, Copy)]
struct Ratio {
    num: [f64; 4],
    den: [f64; 4],
}

impl Ratio {
    fn new(remainder: &[u8], offset: usize) -> Option<Self> {
        if &remainder[offset..offset + 4] != RATIO_HEAD
            || &remainder[offset + 36..offset + 38] != RATIO_SPLIT
        {
            return None;
        }
        let num = f64s_at::<4>(remainder, offset + 4);
        let den = f64s_at::<4>(remainder, offset + 38);
        if !finite(&num)
            || !finite(&den)
            || num[2] <= 0.0
            || num[2] != den[2]
            || den[0].abs() >= den[3].abs()
        {
            return None;
        }
        Some(Self { num, den })
    }

    fn wave(&self) -> f64 {
        self.num[2]
    }

    fn at(&self, parameter: f64) -> f64 {
        let angle = self.wave() * parameter;
        let group = |g: &[f64; 4]| g[0] * (angle - g[1]).cos() + g[3];
        group(&self.num) / group(&self.den)
    }
}

/// A class-0x9b rim between a plane and a cone — the twin's
/// ``_conic_9b_points``.
fn conic_9b_points(
    payload: &[u8],
    surface_id: u32,
    surface_record: (u8, &[u8]),
    start_parameter: f64,
    end_parameter: f64,
    records: &Records<'_>,
) -> Option<Points> {
    let (refs, refs_end) = references(payload)?;
    if refs != [surface_id] {
        return None;
    }
    let remainder = &payload[refs_end..];
    if !bounded_range(start_parameter, end_parameter) || remainder.len() < 32 {
        return None;
    }
    let head = f64s_at::<4>(remainder, 0);
    if !finite(&head) {
        return None;
    }
    // The first pair of the header is the range of this rim.
    let slack = 1e-9 * max_with_one([head[0].abs(), head[1].abs()]);
    if start_parameter < head[0] - slack || end_parameter > head[1] + slack {
        return None;
    }
    let (u_ratio, v_ratio) = if surface_record.0 == CONE {
        let mut fixed = vec![0x01_u8, 0x00, 0x01, 0x00];
        fixed.extend([0_u8; 16]);
        fixed.extend([0xf0_u8, 0x3f]);
        let basis = cone_basis(surface_record.1)?;
        if remainder.len() != 54 + RATIO_BYTES || remainder[32..54] != fixed[..] {
            return None;
        }
        let v_ratio = Ratio::new(remainder, 54)?;
        if (v_ratio.wave() - 1.0 / basis.scale).abs() > 1e-9 * v_ratio.wave() {
            return None;
        }
        (None, v_ratio)
    } else if surface_record.0 == PLANE {
        if remainder.len() != 32 + 2 * RATIO_BYTES {
            return None;
        }
        let u_ratio = Ratio::new(remainder, 32)?;
        let v_ratio = Ratio::new(remainder, 32 + RATIO_BYTES)?;
        if u_ratio.wave() != v_ratio.wave() {
            return None;
        }
        (Some(u_ratio), v_ratio)
    } else {
        return None;
    };
    let segments = arc_segments(v_ratio.wave() * (end_parameter - start_parameter))?;
    let mut points = Vec::new();
    let mut uv_points = Vec::new();
    for step in 0..=segments {
        let parameter = sample_parameter(start_parameter, end_parameter, step, segments);
        let u = u_ratio.map_or(parameter, |ratio| ratio.at(parameter));
        let (point, uv) = surface_uv_point(
            surface_record,
            u,
            v_ratio.at(parameter),
            records,
            surface_id,
        )?;
        points.push(point);
        if let Some(uv) = uv {
            uv_points.push(uv);
        }
    }
    Some((points, uv_points))
}

/// Evaluate a class-0x9b cosine p-curve (plane/cylinder rims).
fn cosine_9b_points(
    payload: &[u8],
    surface_id: u32,
    surface_record: (u8, &[u8]),
    start_parameter: f64,
    end_parameter: f64,
    records: &Records<'_>,
) -> Option<Points> {
    let (refs, refs_end) = references(payload)?;
    if refs != [surface_id] {
        return None;
    }
    let remainder = &payload[refs_end..];
    if surface_record.0 == CONE || remainder.len() == 32 + 2 * RATIO_BYTES {
        return conic_9b_points(
            payload,
            surface_id,
            surface_record,
            start_parameter,
            end_parameter,
            records,
        );
    }
    if !bounded_range(start_parameter, end_parameter) || remainder.len() < 32 {
        return None;
    }
    let [head_a, head_b, head_c, head_d] = f64s_at::<4>(remainder, 0);
    if !finite(&[head_a, head_b, head_c, head_d]) || head_a >= head_b || head_c >= head_d {
        return None;
    }
    // (u amplitude, phase, wave, offset) and (v ...); the cylinder form
    // carries u == t (a zero-amplitude marker below).
    let groups: (Option<[f64; 4]>, [f64; 4]);
    let wave_number;
    if surface_record.0 == CYLINDER {
        let mut fixed = vec![0x01_u8, 0x00, 0x01, 0x00];
        fixed.extend([0_u8; 16]);
        fixed.extend([0xf0_u8, 0x3f]);
        fixed.extend([0_u8; 8]);
        fixed.extend([0x02_u8, 0x00]);
        if remainder.len() != 96 || remainder[32..64] != fixed[..] {
            return None;
        }
        let basis = cylinder_basis(surface_record.1)?;
        // The header repeats the surface's u range; the writer can round it
        // differently by a few ulp.
        let close = |head: f64, bound: f64| {
            (head - bound).abs() <= (1e-12 * head.abs().max(bound.abs())).max(1e-12)
        };
        if !(close(head_c, basis.u_min) && close(head_d, basis.u_max)) {
            return None;
        }
        let [amplitude, phase, wave, offset] = f64s_at::<4>(remainder, 64);
        if !finite(&[amplitude, phase, wave, offset])
            || amplitude < 0.0
            || wave <= 0.0
            || (wave - 1.0 / basis.radius).abs() > 1e-9 * wave
        {
            return None;
        }
        wave_number = wave;
        groups = (None, [amplitude, phase, wave, offset]);
    } else if surface_record.0 == PLANE {
        if remainder.len() != 100 || u16_le(remainder, 32) != 2 || u16_le(remainder, 66) != 2 {
            return None;
        }
        let u_group = f64s_at::<4>(remainder, 34);
        let v_group = f64s_at::<4>(remainder, 68);
        if !finite(&u_group)
            || !finite(&v_group)
            || u_group[0] < 0.0
            || v_group[0] < 0.0
            || u_group[2] <= 0.0
            || u_group[2] != v_group[2]
        {
            return None;
        }
        wave_number = u_group[2];
        groups = (Some(u_group), v_group);
    } else {
        return None;
    }
    let located = |parameter: f64| -> (f64, f64) {
        let wave = |group: &[f64; 4]| group[0] * (group[2] * parameter - group[1]).cos() + group[3];
        match &groups.0 {
            None => (parameter, wave(&groups.1)),
            Some(u_group) => (wave(u_group), wave(&groups.1)),
        }
    };
    let segments = (wave_number * (end_parameter - start_parameter) / ARC_STEP_RAD - 1e-9)
        .ceil()
        .max(1.0);
    if segments > MAX_FACE_VERTICES as f64 {
        return None;
    }
    let segments = segments as usize;
    let mut points = Vec::new();
    let mut uv_points = Vec::new();
    for step in 0..=segments {
        let parameter = sample_parameter(start_parameter, end_parameter, step, segments);
        let (u, v) = located(parameter);
        let (point, uv) = surface_uv_point(surface_record, u, v, records, surface_id)?;
        points.push(point);
        if let Some(uv) = uv {
            uv_points.push(uv);
        }
    }
    Some((points, uv_points))
}

// --- topology ----------------------------------------------------------------

/// The ref0 surface of a 0xf1 fillet: cylinder, torus or sphere for the
/// kinds 1, 2 and 3.
fn fillet_surface<'a>(records: &Records<'a>, surface_id: u32) -> Option<(u8, &'a [u8])> {
    let surface = records.get(surface_id)?;
    if surface.0 != FILLET {
        return None;
    }
    let (refs, refs_end) = references(surface.1)?;
    let first = *refs.first()?;
    if surface.1.len() < refs_end + 2 {
        return None;
    }
    let wanted = match u16_le(surface.1, refs_end) {
        1 => CYLINDER,
        2 => TORUS,
        3 => SPHERE,
        _ => return None,
    };
    records.get(first).filter(|base| base.0 == wanted)
}

/// The ref0 0xcc torus of a kind-2 0xf1 fillet (N-250), or None.
fn fillet_torus<'a>(records: &Records<'a>, surface_id: u32) -> Option<(u8, &'a [u8])> {
    fillet_surface(records, surface_id).filter(|base| base.0 == TORUS)
}

/// Decode one face's surface and its loops.
fn decode_face(face_id: u32, records: &Records<'_>) -> Option<(u32, u8, Vec<Loop>)> {
    let face_record = records.get(face_id)?;
    if face_record.0 != FACE {
        return None;
    }
    let (face_refs, refs_end) = references(face_record.1)?;
    if face_refs.len() < 2 || !FACE_TAILS.contains(&&face_record.1[refs_end..]) {
        return None;
    }
    let surface_id = face_refs[0];
    let loop_ids = &face_refs[1..];
    let surface_class = records.class_of(surface_id)?;
    if surface_class == FILLET {
        // Kinds 1 to 3 have a measured surface; any other kind fails closed.
        fillet_surface(records, surface_id)?;
    } else if !matches!(
        surface_class,
        PLANE | CYLINDER | CONE | EXTRUSION | TORUS | SPHERE
    ) {
        return None;
    }
    if !matches!(surface_class, PLANE | CYLINDER) && loop_ids.len() != 1 {
        return None;
    }
    let mut loops = Vec::new();
    for &loop_id in loop_ids {
        let mut edges = None;
        if fillet_torus(records, surface_id).is_some() {
            edges = decode_fillet_loop(loop_id, surface_id, records);
        }
        let edges = match edges {
            Some(edges) => edges,
            None => decode_loop(loop_id, surface_id, records)?,
        };
        loops.push(Loop { edges });
    }
    Some((surface_id, surface_class, loops))
}

/// Intersection of two (u0, v0, du, dv) lines, None when parallel.
fn line_intersection(
    first: (f64, f64, f64, f64),
    second: (f64, f64, f64, f64),
) -> Option<(f64, f64)> {
    let (u0, v0, du, dv) = first;
    let (u1, v1, eu, ev) = second;
    let determinant = du * ev - dv * eu;
    if determinant.abs() < 1e-12 {
        return None;
    }
    let (delta_u, delta_v) = (u1 - u0, v1 - v0);
    let t = (delta_u * ev - delta_v * eu) / determinant;
    Some((u0 + du * t, v0 + dv * t))
}

/// The 3D point of a class-0x96 form at one parameter value.
fn form_point(records: &Records<'_>, form_id: u32, value: f64) -> Option<V3> {
    let form = records.get(form_id)?;
    if form.0 != PCURVE || value.abs() >= UNBOUNDED_PARAMETER {
        return None;
    }
    let coeffs = pcurve96_coeffs(form.1)?;
    let (refs, _) = references(form.1)?;
    if refs.len() != 1 || !finite(&coeffs.values) {
        return None;
    }
    let mut surface = records.get(refs[0])?;
    if surface.0 == FILLET {
        surface = fillet_surface(records, refs[0])?;
    }
    if surface.0 == EXTRUSION {
        return None;
    }
    let (u, v) = (coeffs.u0 + coeffs.du * value, coeffs.v0 + coeffs.dv * value);
    surface_uv_point(surface, u, v, records, refs[0]).map(|(point, _uv)| point)
}

/// True for a class-0x96 line on a plane or a cylinder generator.
fn is_straight_form(records: &Records<'_>, form_id: u32) -> bool {
    let Some((PCURVE, payload)) = records.get(form_id) else {
        return false;
    };
    let (Some(coeffs), Some((refs, _))) = (pcurve96_coeffs(payload), references(payload)) else {
        return false;
    };
    if refs.len() != 1 {
        return false;
    }
    match records.class_of(refs[0]) {
        Some(PLANE) => true,
        Some(CYLINDER) => coeffs.du == 0.0,
        _ => false,
    }
}

/// Endpoints of a straight edge whose two ends key different forms.
///
/// Measured by N-250 (#820) on Bague-Vissage-Propu edge 0x7e1f: two
/// coaxial cylinders share a generator, the start record keys one form and
/// the end record the other. Each value stays with its own form. Two points
/// are the whole edge only when it is straight, so an edge with any curved
/// form is left to the attempts of `decode_edge`.
fn split_keyed_endpoints(
    records: &Records<'_>,
    form_ids: &[u32],
    start_values: Option<&Vec<(u32, f64)>>,
    end_values: Option<&Vec<(u32, f64)>>,
) -> Option<(V3, V3)> {
    if form_ids.iter().any(|form_id| {
        lookup(start_values, *form_id).is_some() && lookup(end_values, *form_id).is_some()
    }) || !form_ids
        .iter()
        .all(|form_id| is_straight_form(records, *form_id))
    {
        return None;
    }
    let end = |values| {
        form_ids
            .iter()
            .find_map(|form_id| form_point(records, *form_id, lookup(values, *form_id)?))
    };
    Some((end(start_values)?, end(end_values)?))
}

/// The point of the first 0x96 form that the vertex's parameter records key.
fn vertex_truth(records: &Records<'_>, vertex_id: u32) -> Option<V3> {
    let vertex = records.get(vertex_id)?;
    if vertex.0 != 0xFE {
        return None;
    }
    let (refs, _) = references(vertex.1)?;
    for ref_id in refs {
        let Some(record) = records.get(ref_id) else {
            continue;
        };
        if record.0 != 0x0D {
            continue;
        }
        let Some((vertex_refs, _)) = references(record.1) else {
            continue;
        };
        for parameter_id in vertex_refs {
            let Some(parameter) = records.get(parameter_id) else {
                continue;
            };
            if parameter.0 != PARAMETER {
                continue;
            }
            let Some(mapped) = parameter_map(parameter.1) else {
                continue;
            };
            for (form_id, value) in mapped {
                if let Some(point) = form_point(records, form_id, value) {
                    return Some(point);
                }
            }
        }
    }
    None
}

/// Decode a kind-2 fillet loop as a rectangle of the ref0 torus (N-250).
fn decode_fillet_loop(loop_id: u32, surface_id: u32, records: &Records<'_>) -> Option<Vec<Edge>> {
    let loop_record = records.get(loop_id)?;
    if loop_record.0 != LOOP {
        return None;
    }
    let torus_record = fillet_torus(records, surface_id)?;
    let basis = torus_basis(torus_record.1)?;
    let (mut edge_refs, refs_end) = references(loop_record.1)?;
    if edge_refs.len() % 2 == 1 && edge_refs.last() == Some(&surface_id) {
        edge_refs.pop();
    }
    if edge_refs.len() % 2 == 1 || edge_refs.len() < 8 {
        return None;
    }
    let edge_count = edge_refs.len() / 2;
    let tail_length = loop_record.1.len() - refs_end;
    let bounds: Option<[f64; 4]> = if tail_length == 82 + 6 * edge_count {
        Some(f64s_at::<4>(loop_record.1, refs_end + 9 + 6 * edge_count))
    } else if tail_length == 9 + 6 * edge_count {
        None
    } else {
        return None;
    };
    let mut edge_data = Vec::new();
    let mut lines: Vec<(f64, f64, f64, f64)> = Vec::new();
    for pair in edge_refs.chunks(2) {
        let (pcurve_id, edge_id) = (pair[0], pair[1]);
        let edge = records.get(edge_id)?;
        if edge.0 != EDGE_USE {
            return None;
        }
        let (use_refs, use_end) = references(edge.1)?;
        if use_refs.len() != 5 || !EDGE_USE_TAILS.contains(&&edge.1[use_end..]) {
            return None;
        }
        let (curve_id, v0, v1) = (use_refs[0], use_refs[1], use_refs[2]);
        let curve = records.get(curve_id)?;
        if v0 == v1 || !matches!(curve.0, CURVE | CIRCLE_CURVE | COMPOSITE_CURVE) {
            return None;
        }
        let (curve_refs, _) = references(curve.1)?;
        let forms = collect_candidates(records, &curve_refs, 0);
        let pcurve = records.get(pcurve_id)?;
        if !forms.contains(&pcurve_id) || pcurve.0 != PCURVE {
            return None;
        }
        let coeffs = pcurve96_coeffs(pcurve.1)?;
        let (pcurve_refs, _) = references(pcurve.1)?;
        if pcurve_refs != [surface_id] || !finite(&coeffs.values) {
            return None;
        }
        lines.push((coeffs.u0, coeffs.v0, coeffs.du, coeffs.dv));
        edge_data.push((pcurve_id, edge_id, v0, v1, forms));
    }
    let bounds = match bounds {
        Some(bounds) => bounds,
        None => {
            let mut corners = Vec::new();
            for index in 0..lines.len() {
                let previous = lines[(index + lines.len() - 1) % lines.len()];
                let (u, v) = line_intersection(previous, lines[index])?;
                if !finite(&[u, v]) {
                    return None;
                }
                corners.push((u, v));
            }
            let low = |values: &mut dyn Iterator<Item = f64>| values.fold(f64::INFINITY, f64::min);
            let high =
                |values: &mut dyn Iterator<Item = f64>| values.fold(f64::NEG_INFINITY, f64::max);
            [
                low(&mut corners.iter().map(|corner| corner.0)),
                low(&mut corners.iter().map(|corner| corner.1)),
                high(&mut corners.iter().map(|corner| corner.0)),
                high(&mut corners.iter().map(|corner| corner.1)),
            ]
        }
    };
    let [u_min, v_min, u_max, v_max] = bounds;
    if !finite(&bounds)
        || u_min >= u_max
        || v_min >= v_max
        || u_max - u_min > 2.0 * PI * basis.major
        || v_max - v_min > 2.0 * PI * basis.minor
    {
        return None;
    }
    let rectangle = [
        (u_min, v_min),
        (u_max, v_min),
        (u_max, v_max),
        (u_min, v_max),
    ];
    let corner_points: Vec<V3> = rectangle
        .iter()
        .map(|&(u, v)| torus_point(&basis, u, v))
        .collect::<Option<Vec<V3>>>()?;
    let mut unique_vertices: Vec<u32> = edge_data
        .iter()
        .flat_map(|(_, _, v0, v1, _)| [*v0, *v1])
        .collect();
    unique_vertices.shared_sort();
    unique_vertices.dedup();
    if unique_vertices.len() != 4 {
        return None;
    }
    let mut assigned: HashMap<u32, (f64, f64)> = HashMap::new();
    let mut taken: HashSet<usize> = HashSet::new();
    for &vertex_id in &unique_vertices {
        let truth = vertex_truth(records, vertex_id)?;
        let mut best = 0;
        let mut best_distance = f64::INFINITY;
        for (index, point) in corner_points.iter().enumerate() {
            let distance = py_dist(&truth, point);
            if distance < best_distance {
                best_distance = distance;
                best = index;
            }
        }
        if taken.contains(&best) {
            return None;
        }
        // ADR-0007 corner law, same constants as exact_solid.
        let magnitude = (1.0_f64).max(
            truth
                .iter()
                .map(|value| value.abs())
                .fold(0.0_f64, f64::max),
        );
        let input_precision = ldexp_one(frexp_exponent(magnitude) - 24);
        let limit = 1e-8_f64
            .max(32.0 * f64::EPSILON * magnitude)
            .max(input_precision);
        if best_distance > limit {
            return None;
        }
        taken.insert(best);
        assigned.insert(vertex_id, rectangle[best]);
    }
    let mut edges = Vec::new();
    for (pcurve_id, edge_id, v0, v1, forms) in &edge_data {
        let mut sibling: Option<Edge> = None;
        for &form_id in forms {
            if form_id == *pcurve_id {
                continue;
            }
            let Some(form) = records.get(form_id) else {
                continue;
            };
            let Some((form_refs, _)) = references(form.1) else {
                continue;
            };
            if form_refs.len() != 1 {
                continue;
            }
            if records.get(form_refs[0]).is_none() || fillet_torus(records, form_refs[0]).is_some()
            {
                // Both sides of a seam of two kind-2 fillets are placed by
                // their own patch rectangle.
                continue;
            }
            if let Some(decoded) = decode_edge(form_id, *edge_id, records) {
                sibling = Some(decoded);
                break;
            }
        }
        let (p0, p1, mid_points) = match &sibling {
            Some(decoded) => (decoded.p0, decoded.p1, decoded.mid_points.clone()),
            None => (
                torus_point(&basis, assigned[v0].0, assigned[v0].1)?,
                torus_point(&basis, assigned[v1].0, assigned[v1].1)?,
                Vec::new(),
            ),
        };
        edges.push(Edge {
            v0: *v0,
            v1: *v1,
            p0,
            p1,
            mid_points,
            edge_id: *edge_id,
            uv_points: Vec::new(),
        });
    }
    Some(edges)
}

fn decode_loop(loop_id: u32, surface_id: u32, records: &Records<'_>) -> Option<Vec<Edge>> {
    let loop_record = records.get(loop_id)?;
    if loop_record.0 != LOOP {
        return None;
    }
    let (mut edge_refs, refs_end) = references(loop_record.1)?;
    // Two measured writer forms: the newer form appends the surface
    // reference after the edge pairs (9+6e tail); the older form omits
    // it and carries a 7+6e tail (both Jack frames).
    let tail_bytes = if edge_refs.len() % 2 == 1 && edge_refs.last() == Some(&surface_id) {
        edge_refs.pop();
        9
    } else if edge_refs.len() % 2 == 0 {
        7
    } else {
        return None;
    };
    let edge_count = edge_refs.len() / 2;
    let tail_length = loop_record.1.len() - refs_end;
    if edge_count < 2 {
        return None;
    }
    if tail_length != tail_bytes + 6 * edge_count {
        // Measured long loop form on class-0xd2 faces: the standard 9+6e
        // tail followed by the loop's trimmed (u, v) bounds and a
        // constant trailer (82+6e total).
        let surface_class = records.class_of(surface_id);
        if tail_bytes != 9
            || tail_length != 82 + 6 * edge_count
            || !matches!(surface_class, Some(EXTRUSION | FILLET))
        {
            return None;
        }
        let tail = &loop_record.1[refs_end..];
        let bounds = f64s_at::<4>(tail, 9 + 6 * edge_count);
        if !finite(&bounds) {
            return None;
        }
        let [u_min, v_min, u_max, v_max] = bounds;
        if !(u_min < u_max && v_min < v_max) {
            return None;
        }
        if surface_class == Some(EXTRUSION) && u_min < 0.0 {
            return None;
        }
        if let Some(basis) = d2_basis(records, surface_id) {
            let scale = max_with_one([basis.u_max, basis.v_min.abs(), basis.v_max.abs()]);
            let tolerance = 1e-9 * scale;
            if u_max > basis.u_max + tolerance
                || v_min < basis.v_min - tolerance
                || v_max > basis.v_max + tolerance
            {
                return None;
            }
        }
    }
    let on_fillet = fillet_surface(records, surface_id).is_some();
    let mut edges = Vec::new();
    for pair in edge_refs.chunks(2) {
        let pcurve_id = if on_fillet {
            support_form(records, pair[0], pair[1])
        } else {
            pair[0]
        };
        edges.push(decode_edge(pcurve_id, pair[1], records)?);
    }
    Some(edges)
}

/// The form of a fillet's edge on the face that the fillet leaves from, so
/// both faces share its points; the fillet's own form between two fillets.
fn support_form(records: &Records<'_>, pcurve_id: u32, edge_id: u32) -> u32 {
    let curve_refs = records
        .get(edge_id)
        .and_then(|edge| references(edge.1))
        .and_then(|(refs, _)| records.get(*refs.first()?))
        .and_then(|curve| references(curve.1));
    let Some((curve_refs, _)) = curve_refs else {
        return pcurve_id;
    };
    let forms = collect_candidates(records, &curve_refs, 0);
    if !forms.contains(&pcurve_id) {
        return pcurve_id;
    }
    let on_support = |form_id: &u32| {
        records
            .get(*form_id)
            .and_then(|form| references(form.1))
            .filter(|(refs, _)| refs.len() == 1)
            .and_then(|(refs, _)| records.class_of(refs[0]))
            .is_some_and(|class| matches!(class, PLANE | CYLINDER | CONE))
    };
    forms
        .iter()
        .copied()
        .find(|form_id| on_support(form_id))
        .unwrap_or(pcurve_id)
}

/// The range of a 0x96 form whose keyed values do not run upward: keyed
/// downward, or with one end that carries the curve's value alone at a
/// native end of the form. A range equal to the native one gives None.
fn trimmed_range(
    records: &Records<'_>,
    form_id: u32,
    curve_id: u32,
    start_values: Option<&Vec<(u32, f64)>>,
    end_values: Option<&Vec<(u32, f64)>>,
) -> Option<(f64, f64)> {
    let (PCURVE, payload) = records.get(form_id)? else {
        return None;
    };
    let coeffs = pcurve96_coeffs(payload)?;
    let native = [coeffs.native_start, coeffs.native_end];
    let tolerance = 1e-9 * max_with_one(native.map(f64::abs));
    let (low, high) = match (lookup(start_values, form_id), lookup(end_values, form_id)) {
        (Some(start), Some(end)) if start > end => (end, start),
        (None, Some(value)) | (Some(value), None) => {
            let (keyed, bare) = if lookup(start_values, form_id).is_some() {
                (start_values, end_values)
            } else {
                (end_values, start_values)
            };
            if bare?.len() != 1 || lookup(keyed, curve_id) != Some(value) {
                return None;
            }
            let other = lookup(bare, curve_id)?;
            if native.iter().all(|end| (other - end).abs() > tolerance) {
                return None;
            }
            if other < value {
                (other, value)
            } else {
                (value, other)
            }
        }
        _ => return None,
    };
    if (low - native[0]).abs() <= tolerance && (high - native[1]).abs() <= tolerance {
        return None;
    }
    Some((low, high))
}

/// Flatten composite-curve references to p-curve candidates.
fn collect_candidates(records: &Records<'_>, ref_ids: &[u32], depth: u32) -> Vec<u32> {
    let mut collected = Vec::new();
    for &ref_id in ref_ids {
        if let Some((class, payload)) = records.get(ref_id)
            && matches!(class, CURVE | CIRCLE_CURVE | COMPOSITE_CURVE)
            && depth < 3
            && let Some((sub_refs, _)) = references(payload)
        {
            collected.extend(collect_candidates(records, &sub_refs, depth + 1));
            continue;
        }
        collected.push(ref_id);
    }
    collected
}

fn candidate_surface(records: &Records<'_>, candidate_id: u32) -> Option<(u32, u8)> {
    let (class, payload) = records.get(candidate_id)?;
    if !matches!(
        class,
        PCURVE | SPLINE_PCURVE | COSINE_PCURVE | ELLIPSE_PCURVE
    ) {
        return None;
    }
    let (refs, _) = references(payload)?;
    if refs.len() != 1 {
        return None;
    }
    let surface_class = records.class_of(refs[0])?;
    Some((refs[0], surface_class))
}

/// The range of a 0x96 form that only one end of the edge keys — the twin's
/// ``_vertex_trimmed_range``.
fn vertex_trimmed_range(
    records: &Records<'_>,
    form_id: u32,
    vertices: [u32; 2],
    values: [Option<f64>; 2],
) -> Option<(f64, f64)> {
    let form = records.get(form_id)?;
    if form.0 != PCURVE {
        return None;
    }
    let coeffs = pcurve96_coeffs(form.1)?;
    let (keyed, value) = match values {
        [Some(value), None] => (0, value),
        [None, Some(value)] => (1, value),
        _ => return None,
    };
    let native = [coeffs.native_start, coeffs.native_end];
    let slack = 1e-9 * max_with_one(native.map(f64::abs));
    if !(native[0] + slack < value && value < native[1] - slack) {
        return None;
    }
    let truth = vertex_truth(records, vertices[1 - keyed])?;
    let reach = 1e-7 * max_with_one(truth.map(f64::abs));
    let mut found = native.into_iter().filter(|&end| {
        form_point(records, form_id, end).is_some_and(|point| py_dist(&point, &truth) <= reach)
    });
    let end = found.next()?;
    if found.next().is_some() {
        return None;
    }
    Some((min_first(value, end), max_first(value, end)))
}

/// The points of the first attempt whose form lies on one of the classes.
fn first_points(
    records: &Records<'_>,
    attempts: &[(u32, f64, f64)],
    surface_classes: &[u8],
) -> Option<Points> {
    let mut points_and_uv: Option<Points> = None;
    for &(candidate_id, start_parameter, end_parameter) in attempts {
        let Some(candidate) = records.get(candidate_id) else {
            continue;
        };
        if !matches!(
            candidate.0,
            PCURVE | SPLINE_PCURVE | COSINE_PCURVE | ELLIPSE_PCURVE
        ) {
            continue;
        }
        let Some((candidate_refs, _)) = references(candidate.1) else {
            continue;
        };
        if candidate_refs.len() != 1 {
            continue;
        }
        let surface_id = candidate_refs[0];
        let Some(mut surface_record) = records.get(surface_id) else {
            continue;
        };
        if surface_record.0 == FILLET {
            // N-250: a fillet is its ref0 surface; the p-curve keeps the
            // fillet id as its surface key.
            let Some(base) = fillet_surface(records, surface_id) else {
                continue;
            };
            surface_record = base;
        } else if !surface_classes.contains(&surface_record.0) {
            continue;
        }
        points_and_uv = match candidate.0 {
            PCURVE => pcurve96_points(
                candidate.1,
                surface_id,
                surface_record,
                start_parameter,
                end_parameter,
                records,
            ),
            SPLINE_PCURVE => spline_a0_points(
                candidate.1,
                surface_id,
                surface_record,
                start_parameter,
                end_parameter,
                records,
            ),
            ELLIPSE_PCURVE => ellipse98_points(
                candidate.1,
                surface_id,
                surface_record,
                start_parameter,
                end_parameter,
            ),
            _ => cosine_9b_points(
                candidate.1,
                surface_id,
                surface_record,
                start_parameter,
                end_parameter,
                records,
            ),
        };
        if points_and_uv.is_some() {
            break;
        }
    }
    points_and_uv
}

/// Decode one edge-use from any p-curve its curve record lists — the
/// twin's ``_decode_edge`` (attempt order and two-reference guard
/// verbatim).
fn decode_edge(pcurve_id: u32, edge_id: u32, records: &Records<'_>) -> Option<Edge> {
    let edge_use = records.get(edge_id)?;
    if edge_use.0 != EDGE_USE {
        return None;
    }
    let (edge_refs, refs_end) = references(edge_use.1)?;
    if edge_refs.len() != 5 || !EDGE_USE_TAILS.contains(&&edge_use.1[refs_end..]) {
        return None;
    }
    let (curve_id, v0, v1, start_parameter_id, end_parameter_id) = (
        edge_refs[0],
        edge_refs[1],
        edge_refs[2],
        edge_refs[3],
        edge_refs[4],
    );
    if v0 == v1 {
        return None;
    }
    let curve_record = records.get(curve_id)?;
    if !matches!(curve_record.0, CURVE | CIRCLE_CURVE | COMPOSITE_CURVE) {
        return None;
    }
    let (curve_refs, _) = references(curve_record.1)?;
    let start_record = records.get(start_parameter_id)?;
    if start_record.0 != PARAMETER {
        return None;
    }
    let end_record = records.get(end_parameter_id)?;
    if end_record.0 != PARAMETER {
        return None;
    }

    let flattened_refs = collect_candidates(records, &curve_refs, 0);
    if !flattened_refs.contains(&pcurve_id) {
        return None;
    }
    let start_values = parameter_map(start_record.1);
    let end_values = parameter_map(end_record.1);

    let mut candidate_order = vec![pcurve_id];
    candidate_order.extend(
        flattened_refs
            .iter()
            .copied()
            .filter(|candidate| *candidate != pcurve_id),
    );
    // Spline/cosine forms may carry per-segment parameter entries that the
    // marker-1 map rejects; only edges listing such a form fall back to
    // entry-driven values.
    let mut start_entries = None;
    let mut end_entries = None;
    if candidate_order.iter().any(|candidate| {
        matches!(
            records.class_of(*candidate),
            Some(SPLINE_PCURVE | COSINE_PCURVE)
        )
    }) {
        start_entries = parameter_entries(start_record.1);
        end_entries = parameter_entries(end_record.1);
    }
    if (start_values.is_none() && start_entries.is_none())
        || (end_values.is_none() && end_entries.is_none())
    {
        return None;
    }

    if let Some((p0, p1)) = split_keyed_endpoints(
        records,
        &flattened_refs,
        start_values.as_ref(),
        end_values.as_ref(),
    ) {
        return Some(Edge {
            v0,
            v1,
            p0,
            p1,
            mid_points: Vec::new(),
            edge_id,
            uv_points: Vec::new(),
        });
    }

    // Two-reference records carry one value per referencing form; the
    // forms agree only up to measured equivalences (exact to writer
    // rounding, a whole number of surface turns, or a constant origin
    // offset when no curved candidate exists). Anything else is rejected.
    if let (Some(start_pairs), Some(end_pairs)) = (&start_values, &end_values)
        && start_pairs.len() == 2
        && end_pairs.len() == 2
    {
        {
            let start_pair = [start_pairs[0].1, start_pairs[1].1];
            let end_pair = [end_pairs[0].1, end_pairs[1].1];
            let d_start = (start_pair[0] - start_pair[1]).abs();
            let d_end = (end_pair[0] - end_pair[1]).abs();
            let scale = max_with_one(
                start_pair
                    .iter()
                    .chain(end_pair.iter())
                    .map(|value| value.abs()),
            );
            let tolerance = 1e-9 * scale;
            let mut periods: Vec<f64> = Vec::new();
            let mut has_curved = false;
            for &candidate_id in &flattened_refs {
                let Some((surface_id, surface_class)) = candidate_surface(records, candidate_id)
                else {
                    continue;
                };
                let surface_payload = records.get(surface_id)?.1;
                if surface_class == CYLINDER {
                    has_curved = true;
                    if let Some(basis) = cylinder_basis(surface_payload) {
                        periods.push(2.0 * PI * basis.radius);
                    }
                } else if surface_class == CONE {
                    has_curved = true;
                    if let Some(basis) = cone_basis(surface_payload) {
                        periods.push(2.0 * PI * basis.scale);
                    }
                }
            }
            let mut agrees = d_start <= tolerance && d_end <= tolerance;
            if !agrees {
                agrees = periods.iter().any(|period| {
                    (d_start - py_round_int(d_start / period) * period).abs() <= tolerance
                        && (d_end - py_round_int(d_end / period) * period).abs() <= tolerance
                });
            }
            if !agrees
                && (!has_curved
                    || flattened_refs
                        .iter()
                        .all(|form_id| is_straight_form(records, *form_id)))
            {
                agrees = (d_start - d_end).abs() <= tolerance;
            }
            if !agrees {
                return None;
            }
        }
    }

    // Attempt order: parameter-keyed forms in listed order (own form
    // first), entry-driven spline/cosine forms, cylinder forms driven by
    // converted 0x97-arc-keyed values, the raw arc-keyed values, then
    // native ranges in listed order.
    let mut attempts: Vec<(u32, f64, f64)> = Vec::new();
    for &candidate_id in &candidate_order {
        let start = lookup(start_values.as_ref(), candidate_id);
        let end = lookup(end_values.as_ref(), candidate_id);
        let (Some(start), Some(end)) = (start, end) else {
            continue;
        };
        if candidate_surface(records, candidate_id).is_none() {
            continue;
        }
        attempts.push((candidate_id, start, end));
    }
    // A form can be keyed downward along its edge, and one end can carry
    // only the curve's value when that end is the native end of the form.
    for &candidate_id in &candidate_order {
        if let Some((low, high)) = trimmed_range(
            records,
            candidate_id,
            curve_id,
            start_values.as_ref(),
            end_values.as_ref(),
        ) {
            attempts.push((candidate_id, low, high));
        }
    }
    // Entry-driven spline/cosine attempts: global t is the segment's left
    // knot plus the stored local value; cosine forms carry marker 1.
    for &candidate_id in &candidate_order {
        let Some(record) = records.get(candidate_id) else {
            continue;
        };
        if candidate_surface(records, candidate_id).is_none() {
            continue;
        }
        let start_entry = lookup(start_entries.as_ref(), candidate_id);
        let end_entry = lookup(end_entries.as_ref(), candidate_id);
        let (Some(start_entry), Some(end_entry)) = (start_entry, end_entry) else {
            continue;
        };
        if record.0 == SPLINE_PCURVE {
            let Some(spline) = spline_a0(record.1) else {
                continue;
            };
            let knots = &spline.knots;
            let tolerance = 1e-9 * max_with_one([knots[knots.len() - 1]]);
            let mut converted: Vec<f64> = Vec::new();
            for (local, marker) in [start_entry, end_entry] {
                let marker = marker as usize;
                if !(1..knots.len()).contains(&marker) {
                    converted.clear();
                    break;
                }
                let segment_length = knots[marker] - knots[marker - 1];
                if local < -tolerance || local > segment_length + tolerance {
                    converted.clear();
                    break;
                }
                converted.push(knots[marker - 1] + local);
            }
            if converted.len() == 2 && converted[0] < converted[1] {
                attempts.push((candidate_id, converted[0], converted[1]));
            } else if converted.len() == 2 {
                // Keyed downward, like trimmed_range.
                let (low, high) = spline.native;
                if converted[1] > low + tolerance || converted[0] < high - tolerance {
                    attempts.push((candidate_id, converted[1], converted[0]));
                }
            }
        } else if record.0 == COSINE_PCURVE
            && start_entry.1 == 1
            && end_entry.1 == 1
            && start_entry.0 < end_entry.0
        {
            attempts.push((candidate_id, start_entry.0, end_entry.0));
        }
    }
    // Cylinder forms driven by 0x97-arc-keyed values, converted to the
    // paired form's t (the Jack_Branch_3 arc phase law).
    for &candidate_id in &candidate_order {
        if records.class_of(candidate_id) != Some(PCURVE) {
            continue;
        }
        let Some(surface) = candidate_surface(records, candidate_id) else {
            continue;
        };
        if surface.1 != CYLINDER {
            continue;
        }
        for &source_id in &candidate_order {
            if source_id == candidate_id || records.class_of(source_id) != Some(ARC_PCURVE) {
                continue;
            }
            let start_s = lookup(start_values.as_ref(), source_id);
            let end_s = lookup(end_values.as_ref(), source_id);
            let (Some(start_s), Some(end_s)) = (start_s, end_s) else {
                continue;
            };
            if let Some(converted) = arc97_cylinder_parameters(
                records,
                source_id,
                candidate_id,
                surface.0,
                start_s,
                end_s,
            ) {
                attempts.push((candidate_id, converted.0, converted.1));
            }
        }
    }
    // The raw arc-keyed values stay as a fallback.
    for &candidate_id in &candidate_order {
        if records.class_of(candidate_id) != Some(PCURVE) {
            continue;
        }
        let Some(surface) = candidate_surface(records, candidate_id) else {
            continue;
        };
        if surface.1 != CYLINDER {
            continue;
        }
        for &source_id in &candidate_order {
            if source_id == candidate_id || records.class_of(source_id) != Some(ARC_PCURVE) {
                continue;
            }
            let start = lookup(start_values.as_ref(), source_id);
            let end = lookup(end_values.as_ref(), source_id);
            let (Some(start), Some(end)) = (start, end) else {
                continue;
            };
            attempts.push((candidate_id, start, end));
        }
    }
    for &candidate_id in &candidate_order {
        let keyed = |values: Option<&Vec<(u32, f64)>>, entries: Option<&Vec<(u32, (f64, u32))>>| {
            if values.is_some_and(|map| !map.is_empty()) {
                lookup(values, candidate_id)
            } else {
                lookup(entries, candidate_id)
                    .filter(|entry| entry.1 == 1)
                    .map(|entry| entry.0)
            }
        };
        if let Some((low, high)) = vertex_trimmed_range(
            records,
            candidate_id,
            [v0, v1],
            [
                keyed(start_values.as_ref(), start_entries.as_ref()),
                keyed(end_values.as_ref(), end_entries.as_ref()),
            ],
        ) {
            attempts.push((candidate_id, low, high));
        }
    }
    for &candidate_id in &candidate_order {
        let Some(record) = records.get(candidate_id) else {
            continue;
        };
        if candidate_surface(records, candidate_id).is_none() {
            continue;
        }
        if record.0 == PCURVE
            && let Some(coeffs) = pcurve96_coeffs(record.1)
        {
            attempts.push((candidate_id, coeffs.native_start, coeffs.native_end));
        } else if record.0 == SPLINE_PCURVE
            && let Some(spline) = spline_a0(record.1)
        {
            attempts.push((candidate_id, spline.native.0, spline.native.1));
        }
    }

    let mut points_and_uv = first_points(
        records,
        &attempts,
        &[PLANE, CYLINDER, CONE, EXTRUSION, SPHERE],
    );
    if points_and_uv.is_none() {
        points_and_uv = torus_edge_points(
            records,
            &flattened_refs,
            start_values.as_ref(),
            end_values.as_ref(),
        );
    }
    // Forms that lie on a sphere or a torus itself, when nothing else gives
    // the edge.
    let points_and_uv = points_and_uv.or_else(|| first_points(records, &attempts, &[TORUS]));
    let (points, uv_points) = points_and_uv?;
    let last = points.len() - 1;
    Some(Edge {
        v0,
        v1,
        p0: points[0],
        p1: points[last],
        mid_points: if last >= 1 {
            points[1..last].to_vec()
        } else {
            Vec::new()
        },
        edge_id,
        uv_points,
    })
}

/// Points of a 0x97 arc between two arc lengths, on its own plane — the
/// twin's ``_arc97_points``.
fn arc97_points(records: &Records<'_>, arc_id: u32, start_s: f64, end_s: f64) -> Option<Vec<V3>> {
    let arc_record = records.get(arc_id)?;
    if arc_record.0 != ARC_PCURVE {
        return None;
    }
    let (arc_refs, arc_end) = references(arc_record.1)?;
    if arc_refs.len() != 1 {
        return None;
    }
    let plane_record = records.get(arc_refs[0])?;
    if plane_record.0 != PLANE {
        return None;
    }
    let (origin, u_axis, v_axis) = plane_basis(plane_record.1)?;
    if !matches!(arc_record.1.len() - arc_end, 56 | 64) {
        return None;
    }
    let [centre_u, centre_v, _unused, radius] = f64s_at::<4>(arc_record.1, arc_end);
    let bounded = |value: f64| value.abs() < UNBOUNDED_PARAMETER;
    if !finite(&[centre_u, centre_v, radius])
        || radius <= 0.0
        || !bounded(start_s)
        || !bounded(end_s)
        || start_s == end_s
    {
        return None;
    }
    let segments = arc_segments((end_s - start_s).abs() / radius)?;
    let mut points = Vec::with_capacity(segments + 1);
    for index in 0..=segments {
        let angle = sample_parameter(start_s, end_s, index, segments) / radius;
        let u = centre_u + radius * angle.cos();
        let v = centre_v + radius * angle.sin();
        points.push(std::array::from_fn(|i| {
            origin[i] + u * u_axis[i] + v * v_axis[i]
        }));
    }
    Some(points)
}

/// (distance to the torus axis, height along it) of a point.
fn torus_profile(basis: &TorusBasis, point: &V3) -> (f64, f64) {
    let relative: V3 = std::array::from_fn(|i| point[i] - basis.origin[i]);
    let height = dot3(&relative, &basis.w_axis);
    let across: V3 = std::array::from_fn(|i| relative[i] - height * basis.w_axis[i]);
    (dot3(&across, &across).sqrt(), height)
}

/// Points of an edge that is an axis line of a 0xcc torus — the twin's
/// ``_torus_edge_points`` (#1197).  A meridian is keyed by its own torus
/// form; a parallel by the 0x97 arc of the plane at its other side.
fn torus_edge_points(
    records: &Records<'_>,
    form_ids: &[u32],
    start_values: Option<&Vec<(u32, f64)>>,
    end_values: Option<&Vec<(u32, f64)>>,
) -> Option<Points> {
    for &form_id in form_ids {
        let Some((PCURVE, payload)) = records.get(form_id) else {
            continue;
        };
        let (Some(coeffs), Some((refs, _))) = (pcurve96_coeffs(payload), references(payload))
        else {
            continue;
        };
        if refs.len() != 1 {
            continue;
        }
        let Some(torus) = records.get(refs[0]) else {
            continue;
        };
        if torus.0 != TORUS {
            continue;
        }
        let basis = torus_basis(torus.1)?;
        if coeffs.du == 0.0 && coeffs.dv != 0.0 {
            let (Some(start), Some(end)) =
                (lookup(start_values, form_id), lookup(end_values, form_id))
            else {
                continue;
            };
            return pcurve96_points(
                payload,
                refs[0],
                torus,
                min_first(start, end),
                max_first(start, end),
                records,
            );
        }
        if coeffs.dv != 0.0 || coeffs.du == 0.0 {
            continue;
        }
        if !(coeffs.v0 / basis.minor).is_finite() {
            return None;
        }
        let ring = basis.major + basis.minor * (coeffs.v0 / basis.minor).cos();
        let height = basis.minor * (coeffs.v0 / basis.minor).sin();
        for &arc_id in form_ids {
            let (Some(start), Some(end)) =
                (lookup(start_values, arc_id), lookup(end_values, arc_id))
            else {
                continue;
            };
            let Some(points) = arc97_points(records, arc_id, start, end) else {
                continue;
            };
            let limit = 1e-6 * max_with_one([basis.minor]);
            let on_parallel = points.iter().all(|point| {
                let (radial, axial) = torus_profile(&basis, point);
                (radial - ring.abs()).abs() <= limit && (axial - height).abs() <= limit
            });
            return on_parallel.then(|| (points, Vec::new()));
        }
    }
    None
}

type CapMesh = (Vec<[Key; 3]>, Vec<(Key, V3)>);

/// Angle around the tube of a point on the outer side of the torus — the
/// twin's ``_tube_angle``.  A point off the torus, or on the part of a
/// spindle torus inside, gives None.
fn tube_angle(basis: &TorusBasis, point: &V3, limit: f64) -> Option<f64> {
    let (radial, height) = torus_profile(basis, point);
    let from_tube = (py_hypot(radial - basis.major, height) - basis.minor).abs();
    (from_tube <= limit).then(|| height.atan2(radial - basis.major))
}

/// Are the values all over zero, or all under it?
fn one_way(values: &[f64]) -> bool {
    values.iter().all(|&value| value > 0.0) || values.iter().all(|&value| value < 0.0)
}

/// Triangulate the part of a torus between a parallel and its pole — the
/// twin's ``_triangulate_torus_cap`` (#1197).  Any loop but one rim arc of at
/// most one turn and two meridians that go straight to the pole on the outer
/// side fails closed.
fn triangulate_torus_cap(
    face_id: u32,
    payload: &[u8],
    lp: &Loop,
    coordinates: &Coordinates,
) -> Option<CapMesh> {
    let basis = torus_basis(payload)?;
    let order = cycle_edge_order(&lp.edges)?;
    if order.len() != 3 {
        return None;
    }
    if basis.minor <= basis.major {
        return None;
    }
    let limit = 1e-6 * max_with_one([basis.minor]);
    let mut poles: Vec<u32> = Vec::new();
    for edge in &lp.edges {
        for vertex in [edge.v0, edge.v1] {
            if !poles.contains(&vertex)
                && torus_profile(&basis, coordinates.get(&vertex)?).0 <= limit
            {
                poles.push(vertex);
            }
        }
    }
    if poles.len() != 1 {
        return None;
    }
    // Start the walk at the pole: meridian, rim, meridian.
    let mut walk = Vec::with_capacity(3);
    for (edge_index, forward) in order {
        let mut entries = edge_entries(&lp.edges[edge_index], coordinates)?;
        if !forward {
            entries.reverse();
        }
        walk.push(entries);
    }
    let start = walk
        .iter()
        .position(|entries| entries[0].0 == (KEY_VERTEX, poles[0], 0))?;
    walk.rotate_left(start);
    walk[2].reverse();
    let (first, rim, last) = (&walk[0], &walk[1], &walk[2]);
    if first.len() != last.len() || first.len() < 2 || rim.len() < 3 {
        return None;
    }

    let tube = first
        .iter()
        .map(|entry| tube_angle(&basis, &entry.1, limit))
        .collect::<Option<Vec<f64>>>()?;
    let moves: Vec<f64> = tube.windows(2).map(|pair| pair[1] - pair[0]).collect();
    if !one_way(&moves) {
        return None;
    }

    let (rim_radius, rim_height) = torus_profile(&basis, &rim[0].1);
    let mut across: Vec<V3> = Vec::with_capacity(rim.len());
    for (_, point, _) in rim {
        let (radial, height) = torus_profile(&basis, point);
        let on_rim = (radial - rim_radius).abs() <= limit && (height - rim_height).abs() <= limit;
        if !on_rim {
            return None;
        }
        across.push(std::array::from_fn(|i| {
            point[i] - basis.origin[i] - rim_height * basis.w_axis[i]
        }));
    }
    let turns: Vec<f64> = across
        .windows(2)
        .map(|pair| dot3(&basis.w_axis, &cross(&pair[0], &pair[1])).atan2(dot3(&pair[0], &pair[1])))
        .collect();
    if !one_way(&turns) || fsum(&turns).abs() > 2.0 * PI * (1.0 + 1e-7) {
        return None;
    }

    let mut inner: Vec<(Key, V3)> = Vec::new();
    let mut previous: Vec<Key> = vec![first[0].0; rim.len()];
    let mut triangles: Vec<[Key; 3]> = Vec::new();
    for row in 1..first.len() {
        let (radial, height) = torus_profile(&basis, &first[row].1);
        let points: Vec<V3> = across
            .iter()
            .map(|side| {
                std::array::from_fn(|i| {
                    basis.origin[i] + height * basis.w_axis[i] + side[i] * (radial / rim_radius)
                })
            })
            .collect();
        let on_meridians = radial > limit
            && py_dist(&points[0], &first[row].1) <= limit
            && py_dist(&points[points.len() - 1], &last[row].1) <= limit;
        if !on_meridians {
            return None;
        }
        let mut current: Vec<Key> = Vec::with_capacity(rim.len());
        if row == first.len() - 1 {
            current.extend(rim.iter().map(|entry| entry.0));
        } else {
            current.push(first[row].0);
            for point in &points[1..points.len() - 1] {
                let key = (KEY_FACE, face_id, inner.len() as u32);
                inner.push((key, *point));
                current.push(key);
            }
            current.push(last[row].0);
        }
        for column in 0..rim.len() - 1 {
            if row > 1 {
                triangles.push([previous[column], current[column + 1], previous[column + 1]]);
            }
            triangles.push([previous[column], current[column], current[column + 1]]);
        }
        previous = current;
    }
    Some((triangles, inner))
}

/// Walk a loop's edges in cycle order: (edge index, traversed v0 -> v1).
fn cycle_edge_order(edges: &[Edge]) -> Option<Vec<(usize, bool)>> {
    let mut adjacency: HashMap<u32, Vec<usize>> = HashMap::new();
    for (index, edge) in edges.iter().enumerate() {
        adjacency.entry(edge.v0).or_default().push(index);
        adjacency.entry(edge.v1).or_default().push(index);
    }
    if adjacency.values().any(|incident| incident.len() != 2) {
        return None;
    }
    let start_vertex = *adjacency.keys().min()?;
    let mut current = start_vertex;
    let mut previous_edge: Option<usize> = None;
    let mut visited = vec![start_vertex];
    let mut order: Vec<(usize, bool)> = Vec::new();
    let mut used: HashSet<usize> = HashSet::new();
    loop {
        let candidates: Vec<usize> = adjacency[&current]
            .iter()
            .copied()
            .filter(|index| Some(*index) != previous_edge)
            .collect();
        if candidates.is_empty() {
            return None;
        }
        let edge_index = if previous_edge.is_none() {
            *candidates.iter().min()?
        } else {
            candidates[0]
        };
        if !used.insert(edge_index) {
            return None;
        }
        let edge = &edges[edge_index];
        let forward = current == edge.v0;
        order.push((edge_index, forward));
        let following = if forward { edge.v1 } else { edge.v0 };
        if following == start_vertex {
            break;
        }
        if visited.contains(&following) {
            return None;
        }
        visited.push(following);
        current = following;
        previous_edge = Some(edge_index);
    }
    if order.len() != edges.len() {
        return None;
    }
    Some(order)
}

type Coordinates = BTreeMap<u32, V3>;
/// Points that are no vertex: along a curved edge or inside a fillet.
type MidPoints = BTreeMap<Key, V3>;

/// One edge's points in geometric v0 -> v1 order (orientation read from
/// the solved coordinates, never from the raw p0/p1 order).
fn edge_entries(edge: &Edge, coordinates: &Coordinates) -> Option<Vec<(Key, V3, Option<V2>)>> {
    let at_v0 = coordinates.get(&edge.v0)?;
    let flipped = py_dist(at_v0, &edge.p0) > py_dist(at_v0, &edge.p1);
    let mut points = vec![edge.p0];
    points.extend(edge.mid_points.iter().copied());
    points.push(edge.p1);
    let mids = (0..edge.mid_points.len()).map(|index| (KEY_MID, edge.edge_id, index as u32));
    let mut keys_p0_order: Vec<Key> = Vec::new();
    if flipped {
        keys_p0_order.push((KEY_VERTEX, edge.v1, 0));
        keys_p0_order.extend(mids);
        keys_p0_order.push((KEY_VERTEX, edge.v0, 0));
    } else {
        keys_p0_order.push((KEY_VERTEX, edge.v0, 0));
        keys_p0_order.extend(mids);
        keys_p0_order.push((KEY_VERTEX, edge.v1, 0));
    }
    let mut entries = Vec::with_capacity(points.len());
    for (index, (key, point)) in keys_p0_order.iter().zip(points.iter()).enumerate() {
        let point = if key.0 == KEY_VERTEX {
            *coordinates.get(&key.1)?
        } else {
            *point
        };
        let uv = if edge.uv_points.is_empty() {
            None
        } else {
            Some(*edge.uv_points.get(index)?)
        };
        entries.push((*key, point, uv));
    }
    if flipped {
        entries.reverse();
    }
    Some(entries)
}

/// Cycle keys and 3D points with curved-edge interiors inserted.
fn loop_sequence(lp: &Loop, coordinates: &Coordinates) -> Option<(Vec<Key>, Vec<V3>)> {
    let order = cycle_edge_order(&lp.edges)?;
    let (first_index, first_forward) = order[0];
    let first_edge = &lp.edges[first_index];
    let start_vertex = if first_forward {
        first_edge.v0
    } else {
        first_edge.v1
    };
    let mut keys: Vec<Key> = vec![(KEY_VERTEX, start_vertex, 0)];
    let mut points3: Vec<V3> = vec![*coordinates.get(&start_vertex)?];
    for (edge_index, forward) in order {
        let mut entries = edge_entries(&lp.edges[edge_index], coordinates)?;
        if !forward {
            entries.reverse();
        }
        for (key, point, _) in entries.into_iter().skip(1) {
            if Some(&key) == keys.last() {
                continue;
            }
            keys.push(key);
            points3.push(point);
        }
    }
    if keys.last() == keys.first() {
        keys.pop();
        points3.pop();
    }
    if keys.len() > MAX_FACE_VERTICES {
        return None;
    }
    Some((keys, points3))
}

/// Convexity in parameter space; collinear edge points allowed.
fn is_convex_polygon2d(points2: &[V2]) -> bool {
    if points2.len() < 3 {
        return false;
    }
    let scale = max_with_one(
        points2
            .iter()
            .flat_map(|point| [point[0].abs(), point[1].abs()]),
    );
    let epsilon = 1e-9 * scale * scale;
    let mut signs: HashSet<bool> = HashSet::new();
    let n = points2.len();
    for index in 0..n {
        let turn = orientation(
            &points2[(index + n - 1) % n],
            &points2[index],
            &points2[(index + 1) % n],
        );
        if turn.abs() > epsilon {
            signs.insert(turn > 0.0);
        }
    }
    signs.len() == 1
}

/// Triangulate a cylinder (cone, extrusion) face as an arc-by-axial
/// strip, or by the generalized chain/side zipper.
fn triangulate_cylinder_face(lp: &Loop, coordinates: &Coordinates) -> Option<Vec<[Key; 3]>> {
    let order = cycle_edge_order(&lp.edges)?;
    if order.len() < 4 {
        return None;
    }
    let mut keys_per_edge: Vec<Vec<Key>> = Vec::new();
    let mut points_per_edge: Vec<Vec<V3>> = Vec::new();
    for (edge_index, forward) in order {
        let mut entries = edge_entries(&lp.edges[edge_index], coordinates)?;
        if !forward {
            entries.reverse();
        }
        keys_per_edge.push(entries.iter().map(|entry| entry.0).collect());
        points_per_edge.push(entries.iter().map(|entry| entry.1).collect());
    }
    let mut is_arc: Vec<bool> = keys_per_edge.iter().map(|keys| keys.len() >= 3).collect();
    let start = is_arc.iter().position(|flag| *flag)?;
    keys_per_edge.rotate_left(start);
    points_per_edge.rotate_left(start);
    is_arc.rotate_left(start);

    if let Some(strip) = two_chain_strip(&is_arc, &keys_per_edge) {
        return Some(strip);
    }

    // Generalized zipper: maximal runs must alternate arc/straight exactly
    // twice (chain, side, chain, side).
    let mut runs: Vec<(bool, Vec<Key>, Vec<V3>)> = Vec::new();
    for ((arc_flag, keys), points) in is_arc
        .iter()
        .zip(keys_per_edge.iter())
        .zip(points_per_edge.iter())
    {
        match runs.last_mut() {
            Some(last) if last.0 == *arc_flag => {
                last.1.extend(keys[1..].iter().copied());
                last.2.extend(points[1..].iter().copied());
            }
            _ => runs.push((*arc_flag, keys.clone(), points.clone())),
        }
    }
    if runs.len() != 4 || !runs[0].0 || runs[1].0 || !runs[2].0 || runs[3].0 {
        return None;
    }
    let (chain_a, side_a, chain_b, side_b) = (&runs[0], &runs[1], &runs[2], &runs[3]);
    let mut half_a_keys = chain_a.1.clone();
    half_a_keys.extend(side_a.1[1..].iter().copied());
    let mut half_a_points = chain_a.2.clone();
    half_a_points.extend(side_a.2[1..].iter().copied());
    let mut half_b_keys: Vec<Key> = side_b.1.iter().rev().copied().collect();
    half_b_keys.extend(chain_b.1.iter().rev().skip(1).copied());
    let mut half_b_points: Vec<V3> = side_b.2.iter().rev().copied().collect();
    half_b_points.extend(chain_b.2.iter().rev().skip(1).copied());
    if half_a_keys.len() < 2
        || half_b_keys.len() < 2
        || half_a_keys[0] != half_b_keys[0]
        || half_a_keys[half_a_keys.len() - 1] != half_b_keys[half_b_keys.len() - 1]
    {
        return None;
    }
    let frac_a = fractions(&half_a_points)?;
    let frac_b = fractions(&half_b_points)?;
    let (len_a, len_b) = (half_a_keys.len(), half_b_keys.len());
    // The halves share both endpoints: the corner wedges are emitted
    // explicitly and the zipper proper runs between interior points.
    let mut triangles: Vec<[Key; 3]> = vec![
        [half_a_keys[0], half_a_keys[1], half_b_keys[1]],
        [
            half_a_keys[len_a - 2],
            half_a_keys[len_a - 1],
            half_b_keys[len_b - 2],
        ],
    ];
    if triangles
        .iter()
        .any(|t| t[0] == t[1] || t[1] == t[2] || t[0] == t[2])
    {
        return None;
    }
    let (mut index_a, mut index_b) = (1_usize, 1_usize);
    while index_a + 2 < len_a || index_b + 2 < len_b {
        if index_b + 2 >= len_b
            || (index_a + 2 < len_a && frac_a[index_a + 1] <= frac_b[index_b + 1])
        {
            triangles.push([
                half_a_keys[index_a],
                half_a_keys[index_a + 1],
                half_b_keys[index_b],
            ]);
            index_a += 1;
        } else {
            triangles.push([
                half_a_keys[index_a],
                half_b_keys[index_b + 1],
                half_b_keys[index_b],
            ]);
            index_b += 1;
        }
    }
    Some(triangles)
}

fn two_chain_strip(is_arc: &[bool], keys_per_edge: &[Vec<Key>]) -> Option<Vec<[Key; 3]>> {
    let mut chains: Vec<Vec<Key>> = Vec::new();
    let mut axials: Vec<Vec<Key>> = Vec::new();
    let mut current: Vec<Key> = Vec::new();
    for (arc_flag, keys) in is_arc.iter().zip(keys_per_edge.iter()) {
        if *arc_flag {
            if current.is_empty() {
                current.extend(keys.iter().copied());
            } else {
                current.extend(keys[1..].iter().copied());
            }
        } else if keys.len() == 2 && !current.is_empty() {
            chains.push(std::mem::take(&mut current));
            axials.push(keys.clone());
        } else {
            return None;
        }
    }
    if !current.is_empty() {
        chains.push(current);
    }
    if chains.len() != 2 || axials.len() != 2 {
        return None;
    }
    let first_last = chains[0][chains[0].len() - 1];
    let second_last = chains[1][chains[1].len() - 1];
    if axials[0] != [first_last, chains[1][0]] || axials[1] != [second_last, chains[0][0]] {
        return None;
    }
    let first_arc = &chains[0];
    let second_arc: Vec<Key> = chains[1].iter().rev().copied().collect();
    if first_arc.len() != second_arc.len() || first_arc.len() < 3 {
        return None;
    }
    let mut triangles = Vec::new();
    for index in 0..first_arc.len() - 1 {
        triangles.push([
            first_arc[index],
            first_arc[index + 1],
            second_arc[index + 1],
        ]);
        triangles.push([first_arc[index], second_arc[index + 1], second_arc[index]]);
    }
    Some(triangles)
}

fn fractions(points: &[V3]) -> Option<Vec<f64>> {
    let mut cumulative = vec![0.0_f64];
    for pair in points.windows(2) {
        let last = cumulative[cumulative.len() - 1];
        cumulative.push(last + py_dist(&pair[0], &pair[1]));
    }
    let total = cumulative[cumulative.len() - 1];
    if total <= 0.0 || !total.is_finite() {
        return None;
    }
    Some(cumulative.iter().map(|value| value / total).collect())
}

/// ``value`` moved by whole periods to within half a period of ``near``.
fn unwrap(mut value: f64, near: f64, period: f64) -> f64 {
    while value - near > period / 2.0 {
        value -= period;
    }
    while near - value > period / 2.0 {
        value += period;
    }
    value
}

/// True when a triangle of a cylinder wall turns more than two arc steps.
fn crosses_bore(
    payload: &[u8],
    triangles: &[[Key; 3]],
    coordinates: &Coordinates,
    mid_points: &MidPoints,
) -> bool {
    let Some(basis) = cylinder_basis(payload) else {
        return true;
    };
    let limit = 2.0 * ARC_STEP_RAD * (1.0 + 1e-9);
    let turn = 2.0 * PI;
    let angle = |key: &Key| -> Option<f64> {
        let point = if key.0 == KEY_VERTEX {
            coordinates.get(&key.1)?
        } else {
            mid_points.get(key)?
        };
        let relative: V3 = std::array::from_fn(|i| point[i] - basis.origin[i]);
        Some(dot3(&relative, &basis.v_axis).atan2(dot3(&relative, &basis.u_axis)))
    };
    triangles.iter().any(|triangle| {
        let angles = triangle.each_ref().map(angle);
        let [Some(a), Some(b), Some(c)] = angles else {
            return true;
        };
        [(a, c), (b, a), (c, b)]
            .iter()
            .any(|&(value, near)| (unwrap(value, near, turn) - near).abs() > limit)
    })
}

/// Dense O(1) index set for tracking reflex/collinear polygon vertices.
struct ReflexSet {
    list: Vec<usize>,
    pos: Vec<usize>,
}

impl ReflexSet {
    fn new(n: usize) -> Self {
        Self {
            list: Vec::new(),
            pos: vec![usize::MAX; n],
        }
    }

    fn insert(&mut self, vertex: usize) {
        if self.pos[vertex] == usize::MAX {
            self.pos[vertex] = self.list.len();
            self.list.push(vertex);
        }
    }

    fn remove(&mut self, vertex: usize) {
        let idx = self.pos[vertex];
        if idx != usize::MAX {
            let last = self.list.pop().unwrap();
            if idx < self.list.len() {
                self.list[idx] = last;
                self.pos[last] = idx;
            }
            self.pos[vertex] = usize::MAX;
        }
    }

    fn as_slice(&self) -> &[usize] {
        &self.list
    }
}

/// Min-heap entry for [`ear_clip_narrow`], ordered by `(rounded_width, rank, version, vertex)`.
#[derive(Clone, Copy)]
struct NarrowEar {
    rounded_width: f64,
    rank: usize,
    version: u64,
    vertex: usize,
}

impl PartialEq for NarrowEar {
    fn eq(&self, other: &Self) -> bool {
        self.rounded_width.total_cmp(&other.rounded_width) == std::cmp::Ordering::Equal
            && self.rank == other.rank
            && self.version == other.version
            && self.vertex == other.vertex
    }
}

impl Eq for NarrowEar {}

impl Ord for NarrowEar {
    fn cmp(&self, other: &Self) -> std::cmp::Ordering {
        other
            .rounded_width
            .total_cmp(&self.rounded_width)
            .then_with(|| other.rank.cmp(&self.rank))
            .then_with(|| other.version.cmp(&self.version))
            .then_with(|| other.vertex.cmp(&self.vertex))
    }
}

impl PartialOrd for NarrowEar {
    fn partial_cmp(&self, other: &Self) -> Option<std::cmp::Ordering> {
        Some(self.cmp(other))
    }
}

/// Ear clip a simple polygon, the ear that is narrowest along u first.
fn ear_clip_narrow(points: &[V2]) -> Option<Vec<[usize; 3]>> {
    let n = points.len();
    if n < 3 {
        return Some(Vec::new());
    }
    let mut order: Vec<usize> = (0..n).collect();
    if signed_area(points) < 0.0 {
        order.reverse();
    }
    let scale = max_with_one(points.iter().flatten().map(|value| value.abs()));
    let epsilon = 1e-9 * scale * scale;
    let width_unit = 1e-6 * scale;

    let mut prev_idx = vec![0_usize; n];
    let mut next_idx = vec![0_usize; n];
    let mut rank = vec![0_usize; n];
    let mut alive = vec![true; n];
    let mut version = vec![0_u64; n];
    for (pos, &v) in order.iter().enumerate() {
        prev_idx[v] = order[(pos + n - 1) % n];
        next_idx[v] = order[(pos + 1) % n];
        rank[v] = pos;
    }

    // The remaining vertices by u, to look up those an ear can reach.
    let by_u_order = |&i: &usize, &j: &usize| points[i][0].total_cmp(&points[j][0]).then(i.cmp(&j));
    let mut by_u = order.clone();
    by_u.shared_sort_by(by_u_order);
    let mut heap: BinaryHeap<NarrowEar> = BinaryHeap::with_capacity(n);
    for &v in &order {
        let a = points[prev_idx[v]];
        let b = points[v];
        let c = points[next_idx[v]];
        if orientation(&a, &b, &c) > epsilon {
            let width = a[0].max(b[0]).max(c[0]) - a[0].min(b[0]).min(c[0]);
            // Equal arc steps differ in the last bits: compare them rounded.
            heap.push(NarrowEar {
                rounded_width: (width / width_unit + 0.5).floor(),
                rank: rank[v],
                version: 0,
                vertex: v,
            });
        }
    }

    let mut triangles = Vec::with_capacity(n - 2);
    let mut remaining_count = n;
    let mut deferred: Vec<NarrowEar> = Vec::new();
    while remaining_count > 2 {
        deferred.clear();
        let chosen = loop {
            let entry = heap.pop()?;
            let v = entry.vertex;
            if !alive[v] || version[v] != entry.version {
                continue;
            }
            let prev = prev_idx[v];
            let foll = next_idx[v];
            let a = points[prev];
            let b = points[v];
            let c = points[foll];
            let area = orientation(&a, &b, &c);
            let min_x = a[0].min(b[0]).min(c[0]);
            let max_x = a[0].max(b[0]).max(c[0]);
            let min_y = a[1].min(b[1]).min(c[1]);
            let max_y = a[1].max(b[1]).max(c[1]);
            let span = (max_x - min_x).max(max_y - min_y);
            let pad = 2.0 * (epsilon / area) * span;
            let lo_x = min_x - pad;
            let hi_x = max_x + pad;
            let lo_y = min_y - pad;
            let hi_y = max_y + pad;
            // A point on the new diagonal would leave a flat remainder.
            // Every remaining vertex, not only the reflex ones: a convex one
            // within ``epsilon`` of the ear's edge blocks it too.
            let first = by_u.partition_point(|&vertex| points[vertex][0] < lo_x);
            let blocked = by_u[first..]
                .iter()
                .take_while(|&&vertex| points[vertex][0] <= hi_x)
                .any(|&vertex| {
                    if vertex == prev || vertex == v || vertex == foll {
                        return false;
                    }
                    let point = &points[vertex];
                    if point[1] < lo_y || point[1] > hi_y {
                        return false;
                    }
                    orientation(&a, &b, point) >= -epsilon
                        && orientation(&b, &c, point) >= -epsilon
                        && orientation(&c, &a, point) >= -epsilon
                });
            if blocked {
                deferred.push(entry);
            } else {
                break (prev, v, foll);
            }
        };
        for entry in deferred.drain(..) {
            heap.push(entry);
        }
        let (prev, v, foll) = chosen;
        triangles.push([prev, v, foll]);
        next_idx[prev] = foll;
        prev_idx[foll] = prev;
        alive[v] = false;
        if let Ok(at) = by_u.binary_search_by(|i| by_u_order(i, &v)) {
            by_u.remove(at);
        }
        remaining_count -= 1;
        if remaining_count > 2 {
            for u in [prev, foll] {
                version[u] += 1;
                let a = points[prev_idx[u]];
                let b = points[u];
                let c = points[next_idx[u]];
                if orientation(&a, &b, &c) > epsilon {
                    let width = a[0].max(b[0]).max(c[0]) - a[0].min(b[0]).min(c[0]);
                    heap.push(NarrowEar {
                        rounded_width: (width / width_unit + 0.5).floor(),
                        rank: rank[u],
                        version: version[u],
                        vertex: u,
                    });
                }
            }
        }
    }
    Some(triangles)
}

/// Triangulate a cylinder face that is no strip, in its (u, v) plane — the
/// twin's ``_triangulate_cylinder_polygon``.
fn triangulate_cylinder_polygon(
    payload: &[u8],
    lp: &Loop,
    coordinates: &Coordinates,
    tolerance: f64,
) -> Option<Vec<[Key; 3]>> {
    let basis = cylinder_basis(payload)?;
    let (keys, points3) = loop_sequence(lp, coordinates)?;
    let radius = basis.radius;
    let w_axis = cross(&basis.u_axis, &basis.v_axis);
    let mut points: Vec<V2> = Vec::new();
    for point in points3.iter().chain(points3.first()) {
        let relative: V3 = std::array::from_fn(|i| point[i] - basis.origin[i]);
        let x = dot3(&relative, &basis.u_axis);
        let y = dot3(&relative, &basis.v_axis);
        if (py_hypot(x, y) - radius).abs() > tolerance {
            return None;
        }
        let mut u = radius * y.atan2(x);
        if let Some(last) = points.last() {
            u = unwrap(u, last[0], 2.0 * PI * radius);
        }
        points.push([u, dot3(&relative, &w_axis)]);
    }
    // A loop that goes around the axis is no polygon in this plane.
    let closing = points.pop()?;
    if (closing[0] - points[0][0]).abs() > radius || !is_simple_polygon2d(&points) {
        return None;
    }
    // The ear clip compares with the size of the coordinates.
    let first = points[0];
    for point in &mut points {
        *point = [point[0] - first[0], point[1] - first[1]];
    }
    let mut triangles = ear_clip_narrow(&points)?;
    let mut owner: HashMap<(usize, usize), usize> = HashMap::new();
    for (index, triangle) in triangles.iter().enumerate() {
        for k in 0..3 {
            owner.insert((triangle[k], triangle[(k + 1) % 3]), index);
        }
    }
    let scale = max_with_one(points.iter().flatten().map(|value| value.abs()));
    let epsilon = 1e-9 * scale * scale;
    let along = |a: usize, b: usize| (points[a][0] - points[b][0]).abs();
    // Sweep the triangles in order until a sweep turns nothing, as if all were
    // looked at each time.  A turn changes only its two triangles and the
    // answer for those across their sides, so only they are looked at again:
    // later in this sweep when ahead of it, in the next one otherwise.
    let mut sweep: BinaryHeap<Reverse<usize>> = (0..triangles.len()).map(Reverse).collect();
    let mut following: BinaryHeap<Reverse<usize>> = BinaryHeap::new();
    let mut queued = vec![true; triangles.len()];
    let mut sweeps = 0_usize;
    while sweeps < points.len() * points.len() {
        let Some(Reverse(index)) = sweep.pop() else {
            break;
        };
        queued[index] = false;
        for k in 0..3 {
            let [a, b, c] = std::array::from_fn(|step| triangles[index][(k + step) % 3]);
            let Some(&other) = owner.get(&(b, a)) else {
                continue;
            };
            let d = triangles[other]
                .into_iter()
                .find(|vertex| *vertex != a && *vertex != b)?;
            if along(c, d) >= along(a, b) - 1e-9 * scale
                || orientation(&points[c], &points[a], &points[d]) <= epsilon
                || orientation(&points[d], &points[b], &points[c]) <= epsilon
            {
                continue;
            }
            triangles[index] = [c, a, d];
            triangles[other] = [d, b, c];
            owner.remove(&(a, b));
            owner.remove(&(b, a));
            for owned in [index, other] {
                let triangle = triangles[owned];
                for step in 0..3 {
                    owner.insert((triangle[step], triangle[(step + 1) % 3]), owned);
                }
            }
            let across = [(c, a), (a, d), (d, b), (b, c)]
                .into_iter()
                .filter_map(|(p, q)| owner.get(&(q, p)).copied());
            for touched in [index, other].into_iter().chain(across) {
                if !queued[touched] {
                    queued[touched] = true;
                    let heap = if touched > index {
                        &mut sweep
                    } else {
                        &mut following
                    };
                    heap.push(Reverse(touched));
                }
            }
            break;
        }
        if sweep.is_empty() {
            std::mem::swap(&mut sweep, &mut following);
            sweeps += 1;
        }
    }
    let widest = 2.0 * ARC_STEP_RAD * radius * (1.0 + 1e-9);
    if triangles
        .iter()
        .any(|&[a, b, c]| along(a, b).max(along(b, c)).max(along(c, a)) > widest)
    {
        return None;
    }
    Some(
        triangles
            .into_iter()
            .map(|triangle| triangle.map(|vertex| keys[vertex]))
            .collect(),
    )
}

/// Triangulate a multi-loop cylinder face (outer boundary + holes) in (u, v) —
/// the twin's ``_triangulate_cylinder_multiloop``.
fn triangulate_cylinder_multiloop(
    payload: &[u8],
    loops: &[Loop],
    coordinates: &Coordinates,
    tolerance: f64,
) -> Option<Vec<[Key; 3]>> {
    let basis = cylinder_basis(payload)?;
    if loops.len() < 2 {
        return None;
    }
    let radius = basis.radius;
    let w_axis = cross(&basis.u_axis, &basis.v_axis);
    let period = 2.0 * PI * radius;
    let mut projected: Vec<Polygon> = Vec::with_capacity(loops.len());
    for lp in loops {
        let (keys, points3) = loop_sequence(lp, coordinates)?;
        let mut points: Vec<V2> = Vec::new();
        for point in points3.iter().chain(points3.first()) {
            let relative: V3 = std::array::from_fn(|i| point[i] - basis.origin[i]);
            let x = dot3(&relative, &basis.u_axis);
            let y = dot3(&relative, &basis.v_axis);
            if (py_hypot(x, y) - radius).abs() > tolerance {
                return None;
            }
            let mut u = radius * y.atan2(x);
            if let Some(last) = points.last() {
                u = unwrap(u, last[0], period);
            }
            points.push([u, dot3(&relative, &w_axis)]);
        }
        let closing = points.pop()?;
        if (closing[0] - points[0][0]).abs() > radius || !is_simple_polygon2d(&points) {
            return None;
        }
        let area = signed_area(&points).abs();
        projected.push((keys, points, area));
    }

    projected.shared_sort_by(|a, b| (-a.2).total_cmp(&(-b.2)));
    let outer_points = &projected[0].1;
    let outer_min_u = outer_points
        .iter()
        .map(|p| p[0])
        .fold(f64::INFINITY, f64::min);
    let outer_max_u = outer_points
        .iter()
        .map(|p| p[0])
        .fold(f64::NEG_INFINITY, f64::max);
    let outer_u_mid = 0.5 * (outer_min_u + outer_max_u);
    let first = outer_points[0];

    let mut polygons: Vec<Polygon> = Vec::with_capacity(projected.len());
    let mut all_keys: Vec<Key> = Vec::new();
    let mut all_points: Vec<V2> = Vec::new();
    let mut key_index: HashMap<Key, usize> = HashMap::new();
    for (index, (keys, points, area)) in projected.into_iter().enumerate() {
        let shift = if index == 0 {
            0.0
        } else {
            let hole_min_u = points.iter().map(|p| p[0]).fold(f64::INFINITY, f64::min);
            let hole_max_u = points
                .iter()
                .map(|p| p[0])
                .fold(f64::NEG_INFINITY, f64::max);
            let hole_u_mid = 0.5 * (hole_min_u + hole_max_u);
            py_round((outer_u_mid - hole_u_mid) / period, 0) * period
        };
        let shifted: Vec<V2> = points
            .into_iter()
            .map(|p| [p[0] + shift - first[0], p[1] - first[1]])
            .collect();
        for (&key, &uv) in keys.iter().zip(shifted.iter()) {
            if key_index.contains_key(&key) {
                return None;
            }
            key_index.insert(key, all_keys.len());
            all_keys.push(key);
            all_points.push(uv);
        }
        polygons.push((keys, shifted, area));
    }

    let triangulated = triangulate_loops(polygons)?;
    let mut triangles: Vec<[usize; 3]> = Vec::with_capacity(triangulated.len());
    for [a, b, c] in triangulated {
        triangles.push([
            *key_index.get(&a)?,
            *key_index.get(&b)?,
            *key_index.get(&c)?,
        ]);
    }
    let mut owner: HashMap<(usize, usize), usize> = HashMap::new();
    for (index, triangle) in triangles.iter().enumerate() {
        for k in 0..3 {
            let edge = (triangle[k], triangle[(k + 1) % 3]);
            if owner.insert(edge, index).is_some() {
                return None;
            }
        }
    }
    let scale = max_with_one(all_points.iter().flatten().map(|value| value.abs()));
    let epsilon = 1e-9 * scale * scale;
    let along = |a: usize, b: usize| (all_points[a][0] - all_points[b][0]).abs();
    for _ in 0..all_points.len() * all_points.len() {
        let mut turned = false;
        for index in 0..triangles.len() {
            for k in 0..3 {
                let [a, b, c] = std::array::from_fn(|step| triangles[index][(k + step) % 3]);
                let Some(&other) = owner.get(&(b, a)) else {
                    continue;
                };
                let d = triangles[other]
                    .into_iter()
                    .find(|vertex| *vertex != a && *vertex != b)?;
                if along(c, d) >= along(a, b) - 1e-9 * scale
                    || orientation(&all_points[c], &all_points[a], &all_points[d]) <= epsilon
                    || orientation(&all_points[d], &all_points[b], &all_points[c]) <= epsilon
                {
                    continue;
                }
                triangles[index] = [c, a, d];
                triangles[other] = [d, b, c];
                owner.remove(&(a, b));
                owner.remove(&(b, a));
                for owned in [index, other] {
                    let triangle = triangles[owned];
                    for step in 0..3 {
                        owner.insert((triangle[step], triangle[(step + 1) % 3]), owned);
                    }
                }
                turned = true;
                break;
            }
        }
        if !turned {
            break;
        }
    }
    let widest = 2.0 * ARC_STEP_RAD * radius * (1.0 + 1e-9);
    if triangles
        .iter()
        .any(|&[a, b, c]| along(a, b).max(along(b, c)).max(along(c, a)) > widest)
    {
        return None;
    }
    Some(
        triangles
            .into_iter()
            .map(|triangle| triangle.map(|vertex| all_keys[vertex]))
            .collect(),
    )
}

/// The two doubly curved surfaces of a fillet under one shape.
enum Ball {
    Torus(TorusBasis),
    Sphere(SphereBasis),
}

impl Ball {
    fn new(surface: (u8, &[u8])) -> Option<Self> {
        match surface.0 {
            TORUS => torus_basis(surface.1).map(Self::Torus),
            SPHERE => sphere_basis(surface.1).map(Self::Sphere),
            _ => None,
        }
    }

    /// (origin, U, V, W, radius of the ``u`` arcs, of the ``v`` arcs, offset
    /// of the ball centre from the axis).
    fn frame(&self) -> (V3, V3, V3, V3, f64, f64, f64) {
        match self {
            Self::Torus(b) => (
                b.origin, b.u_axis, b.v_axis, b.w_axis, b.major, b.minor, b.major,
            ),
            Self::Sphere(b) => (
                b.origin, b.u_axis, b.v_axis, b.w_axis, b.radius, b.radius, 0.0,
            ),
        }
    }

    fn point(&self, uv: V2) -> Option<V3> {
        match self {
            Self::Torus(basis) => torus_point(basis, uv[0], uv[1]),
            Self::Sphere(basis) => sphere_point(basis, uv[0], uv[1]),
        }
    }

    /// Centre of the rolling ball at a point.
    fn centre(&self, point: &V3) -> Option<V3> {
        let basis = match self {
            Self::Sphere(basis) => return Some(basis.origin),
            Self::Torus(basis) => basis,
        };
        let relative: V3 = std::array::from_fn(|i| point[i] - basis.origin[i]);
        let height = dot3(&relative, &basis.w_axis);
        let across: V3 = std::array::from_fn(|i| relative[i] - height * basis.w_axis[i]);
        let radial = dot3(&across, &across).sqrt();
        (radial > 0.0)
            .then(|| std::array::from_fn(|i| basis.origin[i] + across[i] * (basis.major / radial)))
    }

    /// Inverse of the surface map; ``u`` is NaN at a pole of a sphere.
    fn uv(&self, point: &V3) -> V2 {
        let (origin, u_axis, v_axis, w_axis, major, minor, offset) = self.frame();
        let relative: V3 = std::array::from_fn(|i| point[i] - origin[i]);
        let x = dot3(&relative, &u_axis);
        let y = dot3(&relative, &v_axis);
        let z = dot3(&relative, &w_axis);
        let radial = py_hypot(x, y);
        let v = minor * z.atan2(radial - offset);
        if radial <= 1e-7 * major {
            return [f64::NAN, v];
        }
        [major * y.atan2(x), v]
    }
}

/// True when the edges of a fillet lie on its torus or sphere — the twin's
/// ``_edges_on_fillet``.
fn edges_on_fillet(
    surface: (u8, &[u8]),
    lp: &Loop,
    coordinates: &Coordinates,
    tolerance: f64,
) -> Option<bool> {
    if !matches!(surface.0, TORUS | SPHERE) {
        return Some(true);
    }
    let ball = Ball::new(surface)?;
    let minor = ball.frame().5;
    for edge in &lp.edges {
        for (_, point, _) in edge_entries(edge, coordinates)? {
            let centre = ball.centre(&point)?;
            if (py_dist(&point, &centre) - minor).abs() > tolerance {
                return Some(false);
            }
        }
    }
    Some(true)
}

/// A point of a (u, v) polyline, by the index of its points.
fn chain_at(chain: &[V2], fraction: f64) -> V2 {
    let position = fraction * (chain.len() - 1) as f64;
    let index = (position as usize).min(chain.len() - 2);
    let rest = position - index as f64;
    let (start, end) = (chain[index], chain[index + 1]);
    std::array::from_fn(|i| start[i] + (end[i] - start[i]) * rest)
}

type Patch = (Vec<[Key; 3]>, MidPoints);

/// Triangulate a doubly curved fillet with inner points on its surface —
/// the twin's ``_triangulate_fillet_patch``.
fn triangulate_fillet_patch(
    face_id: u32,
    surface: (u8, &[u8]),
    lp: &Loop,
    coordinates: &Coordinates,
) -> Option<Patch> {
    let ball = Ball::new(surface)?;
    let order = cycle_edge_order(&lp.edges)?;
    if !matches!(order.len(), 3 | 4) {
        return None;
    }
    let (_, _, _, _, major, minor, _) = ball.frame();
    let turns = [2.0 * PI * major, 2.0 * PI * minor];
    let mut sides: Vec<(Vec<Key>, Vec<V2>)> = Vec::new();
    let mut points3: MidPoints = BTreeMap::new();
    let mut last: Option<V2> = None;
    for (edge_index, forward) in order {
        let mut entries = edge_entries(&lp.edges[edge_index], coordinates)?;
        if !forward {
            entries.reverse();
        }
        let mut keys = Vec::new();
        let mut located = Vec::new();
        for (key, point, _) in entries {
            points3.insert(key, point);
            let [mut u, mut v] = ball.uv(&point);
            if let Some(near) = last {
                if !u.is_nan() && !near[0].is_nan() {
                    u = unwrap(u, near[0], turns[0]);
                }
                v = unwrap(v, near[1], turns[1]);
            }
            keys.push(key);
            located.push([u, v]);
            last = Some([last.filter(|_| u.is_nan()).map_or(u, |near| near[0]), v]);
        }
        sides.push((keys, located));
    }
    // The pole: its u on each side is the one of the meridian that ends there.
    for index in 0..sides.len() {
        let next = (index + 1) % sides.len();
        let end = sides[index].1.len() - 1;
        if sides[index].1[end][0].is_nan() {
            sides[index].1[end][0] = sides[index].1[end - 1][0];
            sides[next].1[0][0] = sides[next].1[1][0];
            let side = (
                vec![sides[next].0[0]],
                vec![sides[index].1[end], sides[next].1[0]],
            );
            sides.insert(index + 1, side);
            break;
        }
    }
    if sides.len() != 4
        || sides
            .iter()
            .any(|(_, uvs)| uvs.iter().any(|uv| uv[0].is_nan()))
    {
        return None;
    }
    // The walk must close in (u, v) too: no hidden turn around an axis.
    let (first, final_uv) = (sides[0].1[0], *sides[3].1.last()?);
    if py_dist2(&final_uv, &first) > 1e-6 * turns[0].max(turns[1]) {
        return None;
    }
    let reversed = |side: &(Vec<Key>, Vec<V2>)| {
        let (mut keys, mut uvs) = side.clone();
        keys.reverse();
        uvs.reverse();
        (keys, uvs)
    };
    let (bottom, right) = (&sides[0], &sides[1]);
    let (top, left) = (reversed(&sides[2]), reversed(&sides[3]));
    let columns = bottom.0.len().max(top.0.len()) - 1;
    let rows = left.0.len().max(right.0.len()) - 1;
    if columns < 2 || rows < 2 {
        return None;
    }
    let corners = [bottom.1[0], *bottom.1.last()?, top.1[0], *top.1.last()?];
    let mut inner: MidPoints = BTreeMap::new();
    let mut grid_keys: Vec<Vec<Key>> = Vec::new();
    for row in 1..rows {
        let t = row as f64 / rows as f64;
        let mut line = Vec::new();
        for column in 1..columns {
            let s = column as f64 / columns as f64;
            let along = [chain_at(&bottom.1, s), chain_at(&top.1, s)];
            let across = [chain_at(&left.1, t), chain_at(&right.1, t)];
            let uv: V2 = std::array::from_fn(|i| {
                (1.0 - t) * along[0][i]
                    + t * along[1][i]
                    + (1.0 - s) * across[0][i]
                    + s * across[1][i]
                    - (1.0 - s) * (1.0 - t) * corners[0][i]
                    - s * (1.0 - t) * corners[1][i]
                    - (1.0 - s) * t * corners[2][i]
                    - s * t * corners[3][i]
            });
            let key = (KEY_FACE, face_id, inner.len() as u32);
            inner.insert(key, ball.point(uv)?);
            line.push(key);
        }
        grid_keys.push(line);
    }
    points3.extend(inner.iter().map(|(key, point)| (*key, *point)));
    let mut triangles: Vec<[Key; 3]> = Vec::new();
    for pair in grid_keys.windows(2) {
        let (lower, upper) = (&pair[0], &pair[1]);
        for column in 0..lower.len() - 1 {
            triangles.push([lower[column], lower[column + 1], upper[column + 1]]);
            triangles.push([lower[column], upper[column + 1], upper[column]]);
        }
    }
    let backward = |keys: &[Key]| -> Vec<Key> { keys.iter().rev().copied().collect() };
    let first_column: Vec<Key> = grid_keys.iter().map(|row| row[0]).collect();
    let last_column: Vec<Key> = grid_keys.iter().map(|row| row[row.len() - 1]).collect();
    for (keys, line) in [
        (bottom.0.clone(), grid_keys[0].clone()),
        (right.0.clone(), last_column),
        (backward(&top.0), backward(&grid_keys[grid_keys.len() - 1])),
        (backward(&left.0), backward(&first_column)),
    ] {
        let steps = line.len() + 1;
        let (mut outer, mut inside) = (0, 0);
        while outer < keys.len() - 1 || inside < line.len() - 1 {
            if inside == line.len() - 1
                || (outer < keys.len() - 1
                    && (outer + 1) * steps <= (inside + 2) * (keys.len() - 1))
            {
                triangles.push([keys[outer], keys[outer + 1], line[inside]]);
                outer += 1;
            } else {
                triangles.push([keys[outer], line[inside + 1], line[inside]]);
                inside += 1;
            }
        }
    }
    if !one_sense(wall_surface(surface)?, &triangles, &points3)? {
        return None;
    }
    Some((triangles, inner))
}

/// Fan a cone face that is two rulings and one rim, from the apex — the
/// twin's ``_triangulate_cone_tip``.
fn triangulate_cone_tip(
    payload: &[u8],
    lp: &Loop,
    coordinates: &Coordinates,
) -> Option<Vec<[Key; 3]>> {
    let basis = cone_basis(payload)?;
    if lp.edges.len() != 3 {
        return None;
    }
    for (index, rim) in lp.edges.iter().enumerate() {
        let [first, second] = match index {
            0 => [&lp.edges[1], &lp.edges[2]],
            1 => [&lp.edges[0], &lp.edges[2]],
            _ => [&lp.edges[0], &lp.edges[1]],
        };
        if !first.mid_points.is_empty() || !second.mid_points.is_empty() {
            continue;
        }
        let near: HashSet<u32> = [first.v0, first.v1].into();
        let far: HashSet<u32> = [second.v0, second.v1].into();
        let shared: Vec<u32> = near.intersection(&far).copied().collect();
        let [apex] = shared[..] else { continue };
        let ends: HashSet<u32> = near.union(&far).copied().filter(|&v| v != apex).collect();
        if rim.v0 == apex || rim.v1 == apex || ends != HashSet::from([rim.v0, rim.v1]) {
            continue;
        }
        if !cone_uv(&basis, coordinates.get(&apex)?)[0].is_nan() {
            continue;
        }
        let keys: Vec<Key> = edge_entries(rim, coordinates)?
            .into_iter()
            .map(|entry| entry.0)
            .collect();
        return Some(
            keys.windows(2)
                .map(|pair| [(KEY_VERTEX, apex, 0), pair[0], pair[1]])
                .collect(),
        );
    }
    None
}

/// True when a side of a strip triangle turns more than two arc steps — the
/// twin's ``_strip_is_twisted``.
fn strip_is_twisted(
    payload: &[u8],
    triangles: &[[Key; 3]],
    lp: &Loop,
    coordinates: &Coordinates,
) -> bool {
    let Some(basis) = cone_basis(payload) else {
        return false;
    };
    // The angle about the axis; NaN at the apex, which compares as not wide.
    let mut angles: BTreeMap<Key, f64> = BTreeMap::new();
    for edge in &lp.edges {
        let Some(entries) = edge_entries(edge, coordinates) else {
            return false;
        };
        for (key, point, _) in entries {
            angles.insert(key, cone_uv(&basis, &point)[0] / basis.scale);
        }
    }
    let limit = 2.0 * ARC_STEP_RAD * (1.0 + 1e-9);
    triangles.iter().any(|triangle| {
        (0..3).any(|i| {
            let turn = angles[&triangle[(i + 2) % 3]] - angles[&triangle[i]];
            (turn - 2.0 * PI * (turn / (2.0 * PI)).round()).abs() > limit
        })
    })
}

/// What says which side of a torus, sphere or cone a triangle looks to.
enum Core {
    Ball(Ball),
    Cone(ConeBasis),
}

fn wall_surface(surface: (u8, &[u8])) -> Option<Core> {
    match surface.0 {
        CONE => cone_basis(surface.1).map(Core::Cone),
        _ => Ball::new(surface).map(Core::Ball),
    }
}

/// True when every triangle looks to the same side of the surface.
fn one_sense(core: Core, triangles: &[[Key; 3]], points3: &MidPoints) -> Option<bool> {
    let mut outward = None;
    for triangle in triangles {
        let [a, b, c] = triangle.map(|key| points3[&key]);
        let centre: V3 = std::array::from_fn(|i| (a[i] + b[i] + c[i]) / 3.0);
        let inner = match &core {
            Core::Ball(ball) => ball.centre(&centre)?,
            Core::Cone(cone) => cone_inward(cone, &centre),
        };
        let first: V3 = std::array::from_fn(|i| b[i] - a[i]);
        let second: V3 = std::array::from_fn(|i| c[i] - a[i]);
        let arm: V3 = std::array::from_fn(|i| centre[i] - inner[i]);
        let facing = dot3(&cross(&first, &second), &arm);
        if !facing.is_finite() || facing == 0.0 {
            return Some(false);
        }
        if *outward.get_or_insert(facing > 0.0) != (facing > 0.0) {
            return Some(false);
        }
    }
    Some(outward.is_some())
}

/// Inverse of the cone map; ``u`` is NaN at the apex.
fn cone_uv(basis: &ConeBasis, point: &V3) -> V2 {
    let relative: V3 = std::array::from_fn(|i| point[i] - basis.origin[i]);
    let x = dot3(&relative, &basis.u_axis);
    let y = dot3(&relative, &basis.v_axis);
    let height = dot3(&relative, &basis.w_axis);
    // The slant distance, from both parts of the generator.
    let slant =
        height * basis.wall_angle.sin() + (py_hypot(x, y) - basis.radius) * basis.wall_angle.cos();
    if py_hypot(x, y) <= 1e-7 * basis.scale {
        return [f64::NAN, slant];
    }
    [basis.scale * y.atan2(x), slant]
}

/// A point one unit from ``point`` against the outward normal of the cone.
fn cone_inward(basis: &ConeBasis, point: &V3) -> V3 {
    let relative: V3 = std::array::from_fn(|i| point[i] - basis.origin[i]);
    let theta = dot3(&relative, &basis.v_axis).atan2(dot3(&relative, &basis.u_axis));
    std::array::from_fn(|i| {
        point[i]
            - basis.wall_angle.sin()
                * (theta.cos() * basis.u_axis[i] + theta.sin() * basis.v_axis[i])
            + basis.wall_angle.cos() * basis.w_axis[i]
    })
}

/// True when d lies inside the circle of the counterclockwise a, b, c.
fn in_circle(a: &V2, b: &V2, c: &V2, d: &V2) -> bool {
    let rows = [a, b, c].map(|p| [p[0] - d[0], p[1] - d[1]]);
    let squares = rows.map(|[x, y]| x * x + y * y);
    let determinant = rows[0][0] * (rows[1][1] * squares[2] - squares[1] * rows[2][1])
        - rows[0][1] * (rows[1][0] * squares[2] - squares[1] * rows[2][0])
        + squares[0] * (rows[1][0] * rows[2][1] - rows[1][1] * rows[2][0]);
    determinant > 1e-12
}

/// The triangles of a polygon while its inner edges are flipped and split.
#[derive(Default)]
struct Refinement {
    triangles: BTreeMap<usize, [usize; 3]>,
    owners: HashMap<(usize, usize), usize>,
    pending: Vec<(usize, usize)>,
    serial: usize,
}

impl Refinement {
    fn add(&mut self, triangle: [usize; 3]) {
        self.triangles.insert(self.serial, triangle);
        for i in 0..3 {
            let edge = (triangle[i], triangle[(i + 1) % 3]);
            self.owners.insert(edge, self.serial);
            self.pending.push(edge);
        }
        self.serial += 1;
    }

    fn remove(&mut self, number: usize) {
        if let Some(triangle) = self.triangles.remove(&number) {
            for i in 0..3 {
                self.owners.remove(&(triangle[i], triangle[(i + 1) % 3]));
            }
        }
    }

    fn apex(&self, number: usize, a: usize, b: usize) -> Option<usize> {
        self.triangles[&number]
            .into_iter()
            .find(|&index| index != a && index != b)
    }

    fn flip(&mut self, points: &[V2]) -> Option<()> {
        let mut budget = 64 * (points.len() + 16);
        while budget > 0 {
            let Some((a, b)) = self.pending.pop() else {
                break;
            };
            let (Some(&left), Some(&right)) = (self.owners.get(&(a, b)), self.owners.get(&(b, a)))
            else {
                continue;
            };
            let (c, d) = (self.apex(left, a, b)?, self.apex(right, a, b)?);
            if orientation(&points[c], &points[a], &points[d]) <= 1e-12
                || orientation(&points[d], &points[b], &points[c]) <= 1e-12
                || self.owners.contains_key(&(d, c))
                || self.owners.contains_key(&(c, d))
                || !in_circle(&points[a], &points[b], &points[c], &points[d])
            {
                continue;
            }
            budget -= 1;
            self.remove(left);
            self.remove(right);
            self.add([c, a, d]);
            self.add([d, b, c]);
        }
        self.pending.clear();
        Some(())
    }
}

/// Delaunay flips and midpoint splits of the inner edges of a polygon — the
/// twin's ``_refine_in_angles``.
fn refine_in_angles(
    clipped: &[[usize; 3]],
    points: &mut Vec<V2>,
    limit: f64,
) -> Option<Vec<[usize; 3]>> {
    let count = points.len();
    let mut mesh = Refinement::default();
    for &triangle in clipped {
        mesh.add(triangle);
    }
    mesh.flip(points)?;
    loop {
        let (mut longest, mut split) = (limit * (1.0 + 1e-9), None);
        // In the order of the triangles, so that a tie is broken the same way.
        for triangle in mesh.triangles.values() {
            for i in 0..3 {
                let (a, b) = (triangle[i], triangle[(i + 1) % 3]);
                if !mesh.owners.contains_key(&(b, a)) {
                    continue;
                }
                let span = max_first(
                    (points[a][0] - points[b][0]).abs(),
                    (points[a][1] - points[b][1]).abs(),
                );
                if span > longest {
                    (longest, split) = (span, Some((a, b)));
                }
            }
        }
        let Some((a, b)) = split else {
            return Some(mesh.triangles.into_values().collect());
        };
        if points.len() - count >= MAX_FACE_VERTICES {
            return None;
        }
        let middle = points.len();
        points.push(std::array::from_fn(|i| 0.5 * (points[a][i] + points[b][i])));
        for (first, second) in [(a, b), (b, a)] {
            let number = *mesh.owners.get(&(first, second))?;
            let other = mesh.apex(number, a, b)?;
            mesh.remove(number);
            mesh.add([first, middle, other]);
            mesh.add([middle, second, other]);
        }
        mesh.flip(points)?;
    }
}

/// Triangulate a torus or cone face that no strip or patch takes — the
/// twin's ``_triangulate_curved_polygon``.
fn triangulate_curved_polygon(
    face_id: u32,
    surface: (u8, &[u8]),
    lp: &Loop,
    coordinates: &Coordinates,
) -> Option<Patch> {
    let core = wall_surface(surface)?;
    let (major, minor, turns) = match (&core, surface.0) {
        (Core::Ball(Ball::Torus(b)), TORUS) => {
            (b.major, b.minor, [2.0 * PI * b.major, 2.0 * PI * b.minor])
        }
        (Core::Cone(b), CONE) => (b.scale, b.scale, [2.0 * PI * b.scale, 0.0]),
        _ => return None,
    };
    let order = cycle_edge_order(&lp.edges)?;
    let mut keys: Vec<Key> = Vec::new();
    let mut uvs: Vec<V2> = Vec::new();
    let mut points3: MidPoints = BTreeMap::new();
    for (edge_index, forward) in order {
        let mut entries = edge_entries(&lp.edges[edge_index], coordinates)?;
        if !forward {
            entries.reverse();
        }
        entries.pop();
        for (key, point, _) in entries {
            let [mut u, mut v] = match &core {
                Core::Ball(ball) => ball.uv(&point),
                Core::Cone(cone) => cone_uv(cone, &point),
            };
            if u.is_nan() {
                return None;
            }
            if let Some(near) = uvs.last() {
                u = unwrap(u, near[0], turns[0]);
                if turns[1] != 0.0 {
                    v = unwrap(v, near[1], turns[1]);
                }
            }
            points3.insert(key, point);
            keys.push(key);
            uvs.push([u, v]);
        }
    }
    // The same bound as the other polygon route: ear clipping is not linear.
    if !(3..=MAX_FACE_VERTICES).contains(&keys.len())
        || keys.iter().collect::<HashSet<_>>().len() != keys.len()
    {
        return None;
    }
    // The walk must close in (u, v) too: no turn around an axis.
    let (first, last) = (uvs[0], *uvs.last()?);
    let closing = [
        unwrap(first[0], last[0], turns[0]),
        if turns[1] != 0.0 {
            unwrap(first[1], last[1], turns[1])
        } else {
            first[1]
        },
    ];
    if py_dist2(&closing, &first) > 1e-6 * turns[0].max(turns[1]) || !is_simple_polygon2d(&uvs) {
        return None;
    }
    let mut ids: Vec<usize> = (0..uvs.len()).collect();
    if signed_area(&uvs) < 0.0 {
        ids.reverse();
    }
    // A greedy scan can end with one straight side left over; another start
    // corner clears it.
    let clipped = (0..ids.len())
        .step_by((ids.len() / 32).max(1))
        .find_map(|start| {
            let mut turned = ids.clone();
            turned.rotate_left(start);
            let points: Vec<V2> = turned.iter().map(|&index| uvs[index]).collect();
            let names: Vec<Key> = turned.iter().map(|&i| (KEY_VERTEX, i as u32, 0)).collect();
            ear_clip(&points, &names)
        })?;
    let clipped: Vec<[usize; 3]> = clipped
        .iter()
        .map(|triangle| triangle.map(|key| key.1 as usize))
        .collect();
    let mut angles: Vec<V2> = uvs
        .iter()
        .map(|uv| [uv[0] / major, uv[1] / minor])
        .collect();
    let triangles = refine_in_angles(&clipped, &mut angles, 2.0 * ARC_STEP_RAD)?;
    let mut inner: MidPoints = BTreeMap::new();
    for angle in &angles[keys.len()..] {
        let uv = [angle[0] * major, angle[1] * minor];
        let point = match &core {
            Core::Ball(ball) => ball.point(uv)?,
            Core::Cone(cone) => cone_point(cone, uv[0], uv[1])?,
        };
        let key = (KEY_FACE, face_id, inner.len() as u32);
        inner.insert(key, point);
        points3.insert(key, point);
        keys.push(key);
    }
    let keyed: Vec<[Key; 3]> = triangles
        .iter()
        .map(|triangle| triangle.map(|index| keys[index]))
        .collect();
    if !one_sense(core, &keyed, &points3)? {
        return None;
    }
    Some((keyed, inner))
}

/// The unique endpoint assignment consistent across shared vertex IDs.
fn solve_vertex_coordinates(loops: &[&Loop]) -> Option<(Coordinates, f64)> {
    let edges: Vec<&Edge> = loops.iter().flat_map(|lp| lp.edges.iter()).collect();
    let scale = max_with_one(
        edges
            .iter()
            .flat_map(|edge| [edge.p0, edge.p1])
            .flat_map(|point| point.map(f64::abs)),
    );
    // Writer rounding across independently stored surface records gives
    // the assignment tolerance a relative floor (Jack_Branch_3).
    let tolerance = max_first(64.0 * py_ulp(scale), 1e-7 * scale);
    let mut solutions: Vec<Coordinates> = Vec::new();
    let mut pending: Vec<(usize, Coordinates)> = vec![(0, Coordinates::new())];
    let mut nodes = 0_usize;
    while !pending.is_empty() && nodes < MAX_ASSIGNMENT_NODES && solutions.len() < 2 {
        let Some((index, known)) = pending.pop() else {
            break;
        };
        nodes += 1;
        if index == edges.len() {
            solutions.push(known);
            continue;
        }
        let edge = edges[index];
        let options = [
            [(edge.v0, edge.p0), (edge.v1, edge.p1)],
            [(edge.v0, edge.p1), (edge.v1, edge.p0)],
        ];
        for assignment in options.iter().rev() {
            let mut updated = known.clone();
            let mut consistent = true;
            for (vertex_id, point) in assignment {
                match updated.get(vertex_id) {
                    Some(prior) => {
                        if py_dist(prior, point) > tolerance {
                            consistent = false;
                            break;
                        }
                    }
                    None => {
                        updated.insert(*vertex_id, *point);
                    }
                }
            }
            if consistent {
                pending.push((index + 1, updated));
            }
        }
    }
    if !pending.is_empty() || solutions.len() != 1 {
        return None;
    }
    solutions.pop().map(|solution| (solution, tolerance))
}

fn newell_normal(points: &[V3]) -> Option<V3> {
    if points.len() < 3 {
        return None;
    }
    let mut normal = [0.0_f64; 3];
    let n = points.len();
    for index in 0..n {
        let first = points[index];
        let second = points[(index + 1) % n];
        normal[0] += (first[1] - second[1]) * (first[2] + second[2]);
        normal[1] += (first[2] - second[2]) * (first[0] + second[0]);
        normal[2] += (first[0] - second[0]) * (first[1] + second[1]);
    }
    if !finite(&normal) {
        return None;
    }
    if dot3(&normal, &normal) == 0.0 {
        return None;
    }
    Some(normal)
}

fn within_plane(points: &[V3], normal: &V3, tolerance: f64) -> bool {
    let origin = points[0];
    let norm = dot3(normal, normal).sqrt();
    points.iter().all(|point| {
        let delta: V3 = std::array::from_fn(|i| point[i] - origin[i]);
        dot3(normal, &delta).abs() <= tolerance * norm
    })
}

fn is_planar_polygon(points: &[V3], tolerance: f64) -> bool {
    let Some(normal) = newell_normal(points) else {
        return false;
    };
    within_plane(points, &normal, tolerance)
}

/// No proper crossing between nonadjacent segments.
fn is_simple_polygon2d(points: &[V2]) -> bool {
    let count = points.len();
    for first in 0..count {
        let first_start = points[first];
        let first_end = points[(first + 1) % count];
        for second in first + 1..count {
            if second == first + 1 || (first == 0 && second == count - 1) {
                continue;
            }
            if segments_cross(
                &first_start,
                &first_end,
                &points[second],
                &points[(second + 1) % count],
            ) {
                return false;
            }
        }
    }
    true
}

fn is_convex_polygon(points: &[V3], tolerance: f64) -> bool {
    let Some(normal) = newell_normal(points) else {
        return false;
    };
    let mut axis = 0;
    for index in 1..3 {
        if normal[index].abs() > normal[axis].abs() {
            axis = index;
        }
    }
    let projected: Vec<V2> = points
        .iter()
        .map(|point| {
            let kept: Vec<f64> = (0..3)
                .filter(|index| *index != axis)
                .map(|index| point[index])
                .collect();
            [kept[0], kept[1]]
        })
        .collect();
    let scale = max_with_one(
        projected
            .iter()
            .flat_map(|point| [point[0].abs(), point[1].abs()]),
    );
    let epsilon = tolerance * scale;
    let mut turns: HashSet<bool> = HashSet::new();
    let n = projected.len();
    for index in 0..n {
        let a = projected[(index + n - 1) % n];
        let b = projected[index];
        let c = projected[(index + 1) % n];
        let turn = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]);
        if turn.abs() <= epsilon {
            return false;
        }
        turns.insert(turn > 0.0);
    }
    if turns.len() != 1 {
        return false;
    }
    within_plane(points, &normal, tolerance)
}

fn one_triangle_component(triangles: &[(u32, u32, u32)]) -> bool {
    if triangles.is_empty() {
        return false;
    }
    let mut parent: Vec<usize> = (0..triangles.len()).collect();
    fn find(parent: &mut [usize], mut item: usize) -> usize {
        while parent[item] != item {
            parent[item] = parent[parent[item]];
            item = parent[item];
        }
        item
    }
    let mut owners: HashMap<(u32, u32), usize> = HashMap::new();
    for (triangle_index, &(a, b, c)) in triangles.iter().enumerate() {
        for (first, second) in [(a, b), (b, c), (c, a)] {
            let edge = if first < second {
                (first, second)
            } else {
                (second, first)
            };
            let prior = *owners.entry(edge).or_insert(triangle_index);
            let first_root = find(&mut parent, prior);
            let second_root = find(&mut parent, triangle_index);
            if first_root != second_root {
                parent[second_root] = first_root;
            }
        }
    }
    let roots: HashSet<usize> = (0..triangles.len())
        .map(|index| find(&mut parent, index))
        .collect();
    roots.len() == 1
}

fn project(point: &V3, origin: &V3, u_axis: &V3, v_axis: &V3) -> V2 {
    let delta: V3 = std::array::from_fn(|i| point[i] - origin[i]);
    [dot3(&delta, u_axis), dot3(&delta, v_axis)]
}

fn signed_area(points2: &[V2]) -> f64 {
    let n = points2.len();
    let terms: Vec<f64> = (0..n)
        .map(|index| {
            let next = points2[(index + 1) % n];
            points2[index][0] * next[1] - next[0] * points2[index][1]
        })
        .collect();
    0.5 * py_sum(&terms)
}

/// Strict ray-casting membership; boundary points measure outside.
fn point_in_polygon(point: &V2, polygon: &[V2]) -> bool {
    let [x, y] = *point;
    let mut inside = false;
    let n = polygon.len();
    for index in 0..n {
        let [x1, y1] = polygon[index];
        let [x2, y2] = polygon[(index + 1) % n];
        if (y1 > y) != (y2 > y) {
            let x_cross = (x2 - x1) * (y - y1) / (y2 - y1) + x1;
            if x < x_cross {
                inside = !inside;
            }
        }
    }
    inside
}

fn orientation(a: &V2, b: &V2, c: &V2) -> f64 {
    (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
}

/// Proper crossings only; collinear touches are not crossings.
fn segments_cross(first: &V2, second: &V2, third: &V2, fourth: &V2) -> bool {
    let d1 = orientation(third, fourth, first);
    let d2 = orientation(third, fourth, second);
    let d3 = orientation(first, second, third);
    let d4 = orientation(first, second, fourth);
    ((d1 > 0.0) != (d2 > 0.0)) && ((d3 > 0.0) != (d4 > 0.0))
}

fn point_on_segment(point: &V2, start: &V2, end: &V2) -> bool {
    if orientation(start, end, point) != 0.0 {
        return false;
    }
    start[0].min(end[0]) <= point[0]
        && point[0] <= start[0].max(end[0])
        && start[1].min(end[1]) <= point[1]
        && point[1] <= start[1].max(end[1])
}

type Polygon = (Vec<Key>, Vec<V2>, f64);

/// Triangulate one face: the largest loop is the outer boundary, every
/// other loop a convex hole strictly inside it (bridged, ear clipped).
fn triangulate_loops(mut polygons: Vec<Polygon>) -> Option<Vec<[Key; 3]>> {
    polygons.shared_sort_by(|a, b| (-a.2).total_cmp(&(-b.2)));
    let (mut outer_ids, mut outer_points, outer_area) = polygons.first()?.clone();
    let holes = &polygons[1..];
    if holes.iter().any(|hole| hole.2 >= outer_area) {
        return None;
    }
    for hole in holes {
        if !hole
            .1
            .iter()
            .all(|point| point_in_polygon(point, &outer_points))
        {
            return None;
        }
    }
    for (index, first) in holes.iter().enumerate() {
        let first_points = &first.1;
        for second in &holes[index + 1..] {
            let second_points = &second.1;
            let nested = first_points
                .iter()
                .any(|point| point_in_polygon(point, second_points));
            let crossing = (0..first_points.len()).any(|i| {
                (0..second_points.len()).any(|j| {
                    segments_cross(
                        &first_points[i],
                        &first_points[(i + 1) % first_points.len()],
                        &second_points[j],
                        &second_points[(j + 1) % second_points.len()],
                    )
                })
            });
            if nested || crossing {
                return None;
            }
        }
    }

    if signed_area(&outer_points) < 0.0 {
        outer_ids.reverse();
        outer_points.reverse();
    }
    let mut merged_ids = outer_ids.clone();
    let mut merged_points = outer_points.clone();
    let hole_polygons: Vec<Vec<V2>> = holes.iter().map(|hole| hole.1.clone()).collect();
    for hole in holes {
        let (mut hole_ids, mut hole_points) = (hole.0.clone(), hole.1.clone());
        if signed_area(&hole_points) > 0.0 {
            hole_ids.reverse();
            hole_points.reverse();
        }
        let Some((ids, points)) = bridge_hole(
            &merged_ids,
            &merged_points,
            &outer_points,
            &hole_polygons,
            &hole_ids,
            &hole_points,
        ) else {
            return triangulate_loops_visible(&polygons);
        };
        merged_ids = ids;
        merged_points = points;
    }

    // Fan when the loop is convex and some corner fans without a
    // degenerate triangle; otherwise ear clip.
    let fan_scale = max_with_one(
        merged_points
            .iter()
            .flat_map(|point| [point[0].abs(), point[1].abs()]),
    );
    let fan_epsilon = 1e-9 * fan_scale * fan_scale;
    let mut triangles: Option<Vec<[Key; 3]>> = None;
    if holes.is_empty() && is_convex_polygon2d(&outer_points) {
        let n = merged_ids.len();
        for centre in 0..n {
            let mut rotated_points = merged_points.clone();
            rotated_points.rotate_left(centre);
            if (1..n - 1).all(|index| {
                orientation(
                    &rotated_points[0],
                    &rotated_points[index],
                    &rotated_points[index + 1],
                ) > fan_epsilon
            }) {
                let mut rotated_ids = merged_ids.clone();
                rotated_ids.rotate_left(centre);
                triangles = Some(
                    (1..n - 1)
                        .map(|index| [rotated_ids[0], rotated_ids[index], rotated_ids[index + 1]])
                        .collect(),
                );
                break;
            }
        }
    }
    let triangles = triangles.or_else(|| ear_clip(&merged_points, &merged_ids));
    match triangles {
        Some(triangles) if reproduces_area(&triangles, &polygons) => Some(triangles),
        _ if holes.is_empty() => None,
        _ => triangulate_loops_visible(&polygons),
    }
}

/// True when the triangles cover the outer loop's area minus the holes'.
fn reproduces_area(triangles: &[[Key; 3]], polygons: &[Polygon]) -> bool {
    let points_by_id: HashMap<Key, V2> = polygons
        .iter()
        .flat_map(|(ids, points, _)| ids.iter().copied().zip(points.iter().copied()))
        .collect();
    let areas: Vec<f64> = triangles
        .iter()
        .map(|triangle| signed_area(&triangle.map(|key| points_by_id[&key])).abs())
        .collect();
    let triangulated_area = py_sum(&areas);
    let hole_areas: Vec<f64> = polygons[1..].iter().map(|hole| hole.2).collect();
    let expected_area = polygons[0].2 - py_sum(&hole_areas);
    (triangulated_area - expected_area).abs() <= max_first(1e-9 * triangulated_area, 1e-9)
}

/// Fallback: bridge the holes rightmost-first, then ear clip. `polygons`
/// is in `triangulate_loops`' order, the outer loop first.
fn triangulate_loops_visible(polygons: &[Polygon]) -> Option<Vec<[Key; 3]>> {
    let (mut outer_ids, mut outer_points, _) = polygons[0].clone();
    if signed_area(&outer_points) < 0.0 {
        outer_ids.reverse();
        outer_points.reverse();
    }
    let rightmost = |polygon: &Polygon| {
        polygon
            .1
            .iter()
            .map(|point| point[0])
            .fold(f64::NEG_INFINITY, f64::max)
            + 0.0
    };
    let mut remaining: Vec<&Polygon> = polygons[1..].iter().collect();
    remaining.shared_sort_by(|a, b| rightmost(b).total_cmp(&rightmost(a)));
    let hole_points_list: Vec<&[V2]> = remaining.iter().map(|hole| hole.1.as_slice()).collect();
    let mut merged_ids = outer_ids;
    let mut merged_points = outer_points.clone();
    for (index, hole) in remaining.iter().enumerate() {
        let mut hole_ids = hole.0.clone();
        let mut hole_points = hole.1.clone();
        if signed_area(&hole_points) > 0.0 {
            hole_ids.reverse();
            hole_points.reverse();
        }
        let (ids, points) = bridge_hole_visible(
            &merged_ids,
            &merged_points,
            &outer_points,
            &hole_points_list[index + 1..],
            &hole_ids,
            &hole_points,
        )?;
        merged_ids = ids;
        merged_points = points;
    }
    let triangles = ear_clip(&merged_points, &merged_ids)?;
    reproduces_area(&triangles, polygons).then_some(triangles)
}

/// Index of the largest (x, y) vertex, the first one on a tie.
fn rightmost_vertex(points: &[V2]) -> usize {
    let mut best = 0;
    for (index, point) in points.iter().enumerate().skip(1) {
        if point[0] > points[best][0] || (point[0] == points[best][0] && point[1] > points[best][1])
        {
            best = index;
        }
    }
    best
}

/// Bridge one hole at its rightmost vertex to a mutually visible vertex.
fn bridge_hole_visible(
    merged_ids: &[Key],
    merged_points: &[V2],
    outer_points: &[V2],
    remaining_holes: &[&[V2]],
    hole_ids: &[Key],
    hole_points: &[V2],
) -> Option<(Vec<Key>, Vec<V2>)> {
    let hole_start = rightmost_vertex(hole_points);
    let hole_point = hole_points[hole_start];
    let mut rotated_ids = hole_ids.to_vec();
    rotated_ids.rotate_left(hole_start);
    let mut rotated_points = hole_points.to_vec();
    rotated_points.rotate_left(hole_start);
    let mut candidates: Vec<usize> = (0..merged_points.len()).collect();
    candidates.shared_sort_by(|a, b| {
        py_dist2(&merged_points[*a], &hole_point)
            .total_cmp(&py_dist2(&merged_points[*b], &hole_point))
    });
    for bridge_index in candidates {
        let bridge_point = merged_points[bridge_index];
        if bridge_point == hole_point {
            continue;
        }
        let midpoint = [
            (hole_point[0] + bridge_point[0]) / 2.0,
            (hole_point[1] + bridge_point[1]) / 2.0,
        ];
        if !point_in_polygon(&midpoint, outer_points) {
            continue;
        }
        if segment_blocked(&hole_point, &bridge_point, merged_points, bridge_index) {
            continue;
        }
        if segment_blocked(&hole_point, &bridge_point, hole_points, hole_start) {
            continue;
        }
        let mut blocked = false;
        for hole in remaining_holes {
            let crossing = (0..hole.len()).any(|index| {
                segments_cross(
                    &hole_point,
                    &bridge_point,
                    &hole[index],
                    &hole[(index + 1) % hole.len()],
                )
            });
            let touching = hole.iter().any(|point| {
                *point != hole_point
                    && *point != bridge_point
                    && point_on_segment(point, &hole_point, &bridge_point)
            });
            if crossing || touching {
                blocked = true;
                break;
            }
        }
        if blocked {
            continue;
        }
        let mut ids = merged_ids[..=bridge_index].to_vec();
        ids.extend(rotated_ids.iter().copied());
        ids.push(rotated_ids[0]);
        ids.push(merged_ids[bridge_index]);
        ids.extend(merged_ids[bridge_index + 1..].iter().copied());
        let mut points = merged_points[..=bridge_index].to_vec();
        points.extend(rotated_points.iter().copied());
        points.push(hole_point);
        points.push(bridge_point);
        points.extend(merged_points[bridge_index + 1..].iter().copied());
        return Some((ids, points));
    }
    None
}

/// Splice one clockwise hole into the merged polygon by a bridge.
fn bridge_hole(
    merged_ids: &[Key],
    merged_points: &[V2],
    outer_points: &[V2],
    hole_polygons: &[Vec<V2>],
    hole_ids: &[Key],
    hole_points: &[V2],
) -> Option<(Vec<Key>, Vec<V2>)> {
    let hole_start = rightmost_vertex(hole_points);
    let hole_point = hole_points[hole_start];
    let mut rotated_ids = hole_ids.to_vec();
    rotated_ids.rotate_left(hole_start);
    let mut rotated_points = hole_points.to_vec();
    rotated_points.rotate_left(hole_start);
    let distances: Vec<f64> = merged_points
        .iter()
        .map(|point| py_dist2(point, &hole_point))
        .collect();
    let mut candidates: Vec<usize> = (0..merged_points.len()).collect();
    candidates.shared_sort_by(|a, b| distances[*a].total_cmp(&distances[*b]));
    for bridge_index in candidates {
        let bridge_point = merged_points[bridge_index];
        if bridge_point[0] == hole_point[0] && bridge_point[1] == hole_point[1] {
            continue;
        }
        let midpoint = [
            (hole_point[0] + bridge_point[0]) / 2.0,
            (hole_point[1] + bridge_point[1]) / 2.0,
        ];
        if !point_in_polygon(&midpoint, outer_points) {
            continue;
        }
        if hole_polygons
            .iter()
            .any(|hole| point_in_polygon(&midpoint, hole))
        {
            continue;
        }
        if segment_blocked(&hole_point, &bridge_point, merged_points, bridge_index) {
            continue;
        }
        if segment_blocked(&hole_point, &bridge_point, hole_points, hole_start) {
            continue;
        }
        let mut ids = merged_ids[..=bridge_index].to_vec();
        ids.extend(rotated_ids.iter().copied());
        ids.push(rotated_ids[0]);
        ids.push(merged_ids[bridge_index]);
        ids.extend(merged_ids[bridge_index + 1..].iter().copied());
        let mut points = merged_points[..=bridge_index].to_vec();
        points.extend(rotated_points.iter().copied());
        points.push(hole_point);
        points.push(bridge_point);
        points.extend(merged_points[bridge_index + 1..].iter().copied());
        return Some((ids, points));
    }
    None
}

fn same_point(a: &V2, b: &V2) -> bool {
    a[0] == b[0] && a[1] == b[1]
}

/// True when a bridge segment crosses or passes through the polygon.
fn segment_blocked(start: &V2, end: &V2, polygon: &[V2], endpoint_index: usize) -> bool {
    let count = polygon.len();
    let before = (endpoint_index + count - 1) % count;
    for index in 0..count {
        if index == endpoint_index || index == before {
            continue;
        }
        if segments_cross(start, end, &polygon[index], &polygon[(index + 1) % count]) {
            return true;
        }
    }
    polygon.iter().enumerate().any(|(index, point)| {
        index != endpoint_index
            && !same_point(point, start)
            && !same_point(point, end)
            && point_on_segment(point, start, end)
    })
}

/// Ear-clip, retrying rotations when the result is missing or has a sliver.
fn ear_clip(points: &[V2], vertex_ids: &[Key]) -> Option<Vec<[Key; 3]>> {
    let mut result = ear_clip_once(points, vertex_ids);
    let scale = max_with_one(
        points
            .iter()
            .flat_map(|point| [point[0].abs(), point[1].abs()]),
    );
    let epsilon = 1e-9 * scale * scale;
    let mut point_by_id: HashMap<Key, V2> = HashMap::new();
    for (key, point) in vertex_ids.iter().zip(points.iter()) {
        point_by_id.insert(*key, *point);
    }
    let clean = |triangles: &[[Key; 3]]| {
        triangles.iter().all(|t| {
            orientation(
                &point_by_id[&t[0]],
                &point_by_id[&t[1]],
                &point_by_id[&t[2]],
            ) > epsilon
        })
    };
    if let Some(ref triangles) = result
        && clean(triangles)
    {
        return result;
    }
    let n = points.len();
    let mut min_x = f64::INFINITY;
    let mut max_x = f64::NEG_INFINITY;
    let mut min_y = f64::INFINITY;
    let mut max_y = f64::NEG_INFINITY;
    for p in points {
        if p[0] < min_x {
            min_x = p[0];
        }
        if p[0] > max_x {
            max_x = p[0];
        }
        if p[1] < min_y {
            min_y = p[1];
        }
        if p[1] > max_y {
            max_y = p[1];
        }
    }
    // Only a first scan that succeeded can be returned without rotating.
    for i in (0..n).filter(|_| result.is_some()) {
        let a = points[i];
        let b = points[(i + 1) % n];
        let dx = b[0] - a[0];
        let dy = b[1] - a[1];
        let best_x = if dy >= 0.0 { min_x } else { max_x };
        let best_y = if dx >= 0.0 { max_y } else { min_y };
        if dx * (best_y - a[1]) - dy * (best_x - a[0]) <= epsilon {
            return result;
        }
    }
    for rotation in 1..n {
        if let Some(rotated) = ear_clip_once_from(points, vertex_ids, rotation) {
            if clean(&rotated) {
                return Some(rotated);
            }
            if result.is_none() {
                result = Some(rotated);
            }
        }
    }
    result
}

fn ear_clip_once(points: &[V2], vertex_ids: &[Key]) -> Option<Vec<[Key; 3]>> {
    ear_clip_once_from(points, vertex_ids, 0)
}

fn ear_clip_once_from(
    points: &[V2],
    vertex_ids: &[Key],
    start_offset: usize,
) -> Option<Vec<[Key; 3]>> {
    let n = points.len();
    if n < 3 {
        return None;
    }
    // Ears must clear the same collinearity threshold as the convex test.
    let scale = max_with_one(
        points
            .iter()
            .flat_map(|point| [point[0].abs(), point[1].abs()]),
    );
    let epsilon = 1e-9 * scale * scale;

    let mut prev_idx: Vec<usize> = (0..n).map(|i| (i + n - 1) % n).collect();
    let mut next_idx: Vec<usize> = (0..n).map(|i| (i + 1) % n).collect();
    let mut alive = vec![true; n];
    let mut reflex = ReflexSet::new(n);
    for i in 0..n {
        if orientation(&points[prev_idx[i]], &points[i], &points[next_idx[i]]) <= epsilon {
            reflex.insert(i);
        }
    }

    let mut head = start_offset % n;
    let mut remaining_count = n;
    let mut triangles: Vec<[Key; 3]> = Vec::with_capacity(n - 2);
    let mut guard = 0_usize;
    while remaining_count > 3 {
        guard += 1;
        if guard > n * n + 16 {
            return None;
        }
        let mut clipped = false;
        let mut current = head;
        let steps = remaining_count;
        for _ in 0..steps {
            let previous = prev_idx[current];
            let following = next_idx[current];
            let a = &points[previous];
            let b = &points[current];
            let c = &points[following];
            if orientation(a, b, c) <= epsilon {
                current = following;
                continue;
            }
            let min_x = a[0].min(b[0]).min(c[0]);
            let max_x = a[0].max(b[0]).max(c[0]);
            let min_y = a[1].min(b[1]).min(c[1]);
            let max_y = a[1].max(b[1]).max(c[1]);
            if reflex.as_slice().iter().any(|&index| {
                if index == previous || index == current || index == following {
                    return false;
                }
                let p = &points[index];
                if p[0] < min_x || p[0] > max_x || p[1] < min_y || p[1] > max_y {
                    return false;
                }
                orientation(a, b, p) > 0.0
                    && orientation(b, c, p) > 0.0
                    && orientation(c, a, p) > 0.0
            }) {
                current = following;
                continue;
            }
            triangles.push([
                vertex_ids[previous],
                vertex_ids[current],
                vertex_ids[following],
            ]);
            next_idx[previous] = following;
            prev_idx[following] = previous;
            alive[current] = false;
            reflex.remove(current);
            if current == head {
                head = following;
            }
            remaining_count -= 1;
            for neighbor in [previous, following] {
                if orientation(
                    &points[prev_idx[neighbor]],
                    &points[neighbor],
                    &points[next_idx[neighbor]],
                ) <= epsilon
                {
                    reflex.insert(neighbor);
                } else {
                    reflex.remove(neighbor);
                }
            }
            clipped = true;
            break;
        }
        if !clipped {
            return None;
        }
    }
    if remaining_count < 3 || !alive[head] {
        return None;
    }
    let i0 = head;
    let i1 = next_idx[i0];
    let i2 = next_idx[i1];
    triangles.push([vertex_ids[i0], vertex_ids[i1], vertex_ids[i2]]);
    if orientation(&points[i0], &points[i1], &points[i2]) <= 0.0 {
        return None;
    }
    Some(triangles)
}

/// One directed use of an undirected edge: (face index, directed edge).
type EdgeUse = (usize, (u32, u32));

/// Flip whole faces until every shared edge runs in opposite senses.
fn orient_shell(indexed_faces: &[Vec<(u32, u32, u32)>]) -> Option<Vec<(u32, u32, u32)>> {
    let mut edge_order: Vec<(u32, u32)> = Vec::new();
    let mut edge_faces: HashMap<(u32, u32), Vec<EdgeUse>> = HashMap::new();
    for (face_index, triangles) in indexed_faces.iter().enumerate() {
        for &(a, b, c) in triangles {
            for (first, second) in [(a, b), (b, c), (c, a)] {
                let key = if first < second {
                    (first, second)
                } else {
                    (second, first)
                };
                let uses = edge_faces.entry(key).or_insert_with(|| {
                    edge_order.push(key);
                    Vec::new()
                });
                uses.push((face_index, (first, second)));
            }
        }
    }
    let mut adjacency: HashMap<usize, Vec<(usize, u8)>> = HashMap::new();
    for key in &edge_order {
        let uses = &edge_faces[key];
        if uses.len() != 2 {
            continue;
        }
        let ((first_face, first_direction), (second_face, second_direction)) = (uses[0], uses[1]);
        if first_face == second_face {
            continue;
        }
        let different_parity = u8::from(first_direction == second_direction);
        adjacency
            .entry(first_face)
            .or_default()
            .push((second_face, different_parity));
        adjacency
            .entry(second_face)
            .or_default()
            .push((first_face, different_parity));
    }
    let mut parity: HashMap<usize, u8> = HashMap::new();
    for start in 0..indexed_faces.len() {
        if parity.contains_key(&start) {
            continue;
        }
        parity.insert(start, 0);
        let mut stack = vec![start];
        while let Some(face) = stack.pop() {
            let face_parity = parity[&face];
            for &(neighbour, different_parity) in
                adjacency.get(&face).map_or(&[][..], |list| &list[..])
            {
                let wanted = face_parity ^ different_parity;
                match parity.get(&neighbour) {
                    Some(&existing) => {
                        if existing != wanted {
                            return None;
                        }
                    }
                    None => {
                        parity.insert(neighbour, wanted);
                        stack.push(neighbour);
                    }
                }
            }
        }
    }
    let mut triangles = Vec::new();
    for (face_index, face_triangles) in indexed_faces.iter().enumerate() {
        for &(a, b, c) in face_triangles {
            triangles.push(if parity[&face_index] == 1 {
                (a, c, b)
            } else {
                (a, b, c)
            });
        }
    }
    Some(triangles)
}

fn signed_volume(vertices: &[(f64, f64, f64)], triangles: &[(u32, u32, u32)]) -> f64 {
    let terms: Vec<f64> = triangles
        .iter()
        .map(|&(a, b, c)| {
            let (a, b, c) = (
                vertices[a as usize],
                vertices[b as usize],
                vertices[c as usize],
            );
            (a.0 * (b.1 * c.2 - b.2 * c.1)
                + a.1 * (b.2 * c.0 - b.0 * c.2)
                + a.2 * (b.0 * c.1 - b.1 * c.0))
                / 6.0
        })
        .collect();
    fsum(&terms)
}

#[cfg(test)]
mod tests {
    use super::*;

    const POINTS: [V3; 8] = [
        [-1.0, -1.0, -1.0],
        [1.0, -1.0, -1.0],
        [1.0, 1.0, -1.0],
        [-1.0, 1.0, -1.0],
        [-1.0, -1.0, 1.0],
        [1.0, -1.0, 1.0],
        [1.0, 1.0, 1.0],
        [-1.0, 1.0, 1.0],
    ];
    const FACES: [[usize; 4]; 6] = [
        [0, 3, 2, 1],
        [4, 5, 6, 7],
        [0, 1, 5, 4],
        [3, 7, 6, 2],
        [0, 4, 7, 3],
        [1, 2, 6, 5],
    ];

    fn reference(value: u32) -> Vec<u8> {
        if value < 0x80 {
            vec![0x80 + value as u8]
        } else {
            let mut out = vec![0x18];
            out.extend((value as u16).to_le_bytes());
            out
        }
    }

    fn reference_list(values: &[u32]) -> Vec<u8> {
        let mut out = vec![0x80 + values.len() as u8];
        for value in values {
            out.extend(reference(*value));
        }
        out
    }

    fn doubles(values: &[f64]) -> Vec<u8> {
        values
            .iter()
            .flat_map(|value| value.to_le_bytes())
            .collect()
    }

    /// A six-face cube in the measured record forms (the Python test's
    /// ``_cube_part`` record graph, without the container framing).
    fn cube_records(
        native_end: f64,
        parameter_mismatch: bool,
        extra_link: bool,
    ) -> Vec<(u32, u8, Vec<u8>)> {
        let mut next_id = 200_u32;
        let mut alloc = || {
            next_id += 1;
            next_id - 1
        };
        let (link_id, body_id) = (alloc(), alloc());
        let face_ids: Vec<u32> = (0..6).map(|_| alloc()).collect();
        let plane_ids: Vec<u32> = (0..6).map(|_| alloc()).collect();
        let loop_ids: Vec<u32> = (0..6).map(|_| alloc()).collect();
        let vertex_ids: Vec<u32> = (0..8).map(|_| alloc()).collect();
        let mut records = vec![(link_id, LINK, reference_list(&[body_id]))];
        let mut body = reference_list(&face_ids);
        body.extend([
            0x86, 0x01, 0x00, 0x01, 0x00, 0xff, 0xff, 0x01, 0x00, 0xff, 0xff, 0xff, 0xff, 0x01,
            0x00, 0xff, 0xff,
        ]);
        records.push((body_id, BODY, body));
        if extra_link {
            records.push((alloc(), LINK, reference_list(&[body_id])));
        }
        for (face_index, face) in FACES.iter().enumerate() {
            let (plane_id, loop_id) = (plane_ids[face_index], loop_ids[face_index]);
            let corners: Vec<V3> = face.iter().map(|index| POINTS[*index]).collect();
            let origin = corners[0];
            let u_axis: V3 = std::array::from_fn(|i| (corners[1][i] - origin[i]) / 2.0);
            let v_axis: V3 = std::array::from_fn(|i| (corners[3][i] - origin[i]) / 2.0);
            let mut plane = vec![0x80];
            plane.extend(doubles(&origin));
            plane.extend(doubles(&u_axis));
            plane.extend(doubles(&v_axis));
            plane.extend(doubles(&[1.0, 1.0, -1e6, 1e6, -1e6, 1e6]));
            records.push((plane_id, PLANE, plane));
            let mut edge_refs = Vec::new();
            for edge_index in 0..4 {
                let (start_index, end_index) = (face[edge_index], face[(edge_index + 1) % 4]);
                let local = |point: &V3| -> V2 {
                    let delta: V3 = std::array::from_fn(|i| point[i] - origin[i]);
                    [dot3(&delta, &u_axis), dot3(&delta, &v_axis)]
                };
                let (start_local, end_local) =
                    (local(&POINTS[start_index]), local(&POINTS[end_index]));
                let (pcurve_id, edge_id, curve_id) = (alloc(), alloc(), alloc());
                let (start_parameter_id, end_parameter_id) = (alloc(), alloc());
                let mut pcurve = reference_list(&[plane_id]);
                pcurve.extend(doubles(&[
                    start_local[0],
                    start_local[1],
                    -6.637330037401465e302,
                    end_local[0] - start_local[0],
                    end_local[1] - start_local[1],
                    0.0,
                    native_end,
                    1.0,
                ]));
                let parameter = |value: f64| {
                    let paired = if parameter_mismatch {
                        value + 1.0
                    } else {
                        value
                    };
                    let mut out = reference_list(&[curve_id, pcurve_id]);
                    out.push(0x02);
                    out.extend(value.to_le_bytes());
                    out.extend(1_u32.to_le_bytes());
                    out.extend(paired.to_le_bytes());
                    out.extend(1_u32.to_le_bytes());
                    out.extend([0, 0, 0]);
                    out
                };
                let mut edge_use = reference_list(&[
                    curve_id,
                    vertex_ids[start_index],
                    vertex_ids[end_index],
                    start_parameter_id,
                    end_parameter_id,
                ]);
                edge_use.extend(if edge_index % 2 == 1 {
                    &b"\x01\x00\x80"[..]
                } else {
                    &b"\x21"[..]
                });
                let mut curve = reference_list(&[pcurve_id]);
                curve.push(0);
                records.push((pcurve_id, PCURVE, pcurve));
                records.push((edge_id, EDGE_USE, edge_use));
                records.push((curve_id, CURVE, curve));
                records.push((start_parameter_id, PARAMETER, parameter(0.0)));
                records.push((end_parameter_id, PARAMETER, parameter(native_end)));
                edge_refs.extend([pcurve_id, edge_id]);
            }
            edge_refs.push(plane_id);
            let mut loop_payload = reference_list(&edge_refs);
            loop_payload.extend([
                0x84, 0x01, 0x00, 0x01, 0x00, 0xff, 0xff, 0xff, 0xff, 0x01, 0x00, 0xff, 0xff, 0x01,
                0x00, 0x01, 0x00, 0x01, 0x00, 0x01, 0x00, 0x01, 0x00, 0x01, 0x00, 0xff, 0xff, 0x01,
                0x00, 0xff, 0xff, 0x00, 0x00,
            ]);
            records.push((loop_id, LOOP, loop_payload));
            let mut face_payload = reference_list(&[plane_id, loop_id]);
            face_payload.extend(if face_index % 2 == 0 {
                &b"\x01\x00"[..]
            } else {
                &b"\xff\xff"[..]
            });
            records.push((face_ids[face_index], FACE, face_payload));
        }
        records
    }

    fn index(records: &[(u32, u8, Vec<u8>)]) -> Records<'_> {
        let mut out = Records {
            order: Vec::new(),
            map: HashMap::new(),
        };
        for (id, class, payload) in records {
            out.order.push(*id);
            out.map.insert(*id, (*class, payload.as_slice()));
        }
        out
    }

    fn container_block(container: &str, records: &[(u32, u16, &[u8])]) -> Vec<u8> {
        let mut data = vec![0u8; 32];
        data.extend_from_slice(b"\x34\x12CATStorageProperty");
        data.extend(std::iter::repeat_n(0u8, 10));
        data.extend_from_slice(b"CATUnicodeString");
        data.extend_from_slice(b"\xa0\x02\x00\x00\x00\x00\x34");
        data.push(container.len() as u8);
        data.extend_from_slice(container.as_bytes());
        data.extend(std::iter::repeat_n(0u8, 64));
        for (id, class, payload) in records {
            data.extend_from_slice(&grid::E5_MARKER);
            data.push(3);
            data.extend_from_slice(&class.to_le_bytes());
            data.extend_from_slice(&(payload.len() as u32).to_le_bytes());
            data.extend_from_slice(&id.to_le_bytes());
            data.extend_from_slice(payload);
        }
        data
    }

    #[test]
    fn arc_steps_round_before_the_limit() {
        let step = PI / 12.0;
        let limit = MAX_FACE_VERTICES as f64;
        assert_eq!(arc_segments(0.0), Some(1));
        assert_eq!(arc_segments(2.5 * step), Some(3));
        assert_eq!(
            arc_segments((limit + 5e-10) * step),
            Some(MAX_FACE_VERTICES)
        );
        assert_eq!(arc_segments((limit + 1e-6) * step), None);
        // Finite, but the number of steps is not.
        assert_eq!(arc_segments(1.7e308), None);
    }

    #[test]
    fn record_index_reads_catttrscont_only_as_a_fallback() {
        let trs = container_block(
            "CATTTRSCont",
            &[(7, 0x00E7, &[1]), (8, 0x00E7, &[1]), (9, 0x00E7, &[1])],
        );
        // Empty CATPrtCont: the fallback is read.
        let mut data = container_block("CATPrtCont", &[]);
        data.extend_from_slice(&trs);
        assert_eq!(record_index(&data).unwrap().order, vec![7, 8, 9]);
        // Both populated: only CATPrtCont is read, never merged.
        let mut data = container_block(
            "CATPrtCont",
            &[(5, 0x00E7, &[1]), (6, 0x00E7, &[1]), (7, 0x00E7, &[1])],
        );
        data.extend_from_slice(&trs);
        assert_eq!(record_index(&data).unwrap().order, vec![5, 6, 7]);
        // A repeated id in CATPrtCont: no records, and no fallback.
        let mut data = container_block(
            "CATPrtCont",
            &[(4, 0x00E7, &[1]), (4, 0x00E7, &[2]), (5, 0x00E7, &[1])],
        );
        data.extend_from_slice(&trs);
        assert!(record_index(&data).is_none());
    }

    #[test]
    fn cube_record_graph_decodes_a_closed_positive_shell() {
        let records = cube_records(1.0, false, false);
        let body = decode_records(&index(&records)).expect("the cube decodes");
        assert_eq!(body.body_id, 201);
        assert_eq!(body.face_ids.len(), 6);
        assert_eq!(body.vertices.len(), 8);
        assert_eq!(body.triangles.len(), 12);
        assert_eq!(body.triangle_face_ids.len(), 12);
        assert!(body.planar_faces_convex);
        let stats = mesh::mesh_stats(&body.triangles);
        assert!(stats.closed && stats.manifold && stats.oriented);
        assert_eq!(signed_volume(&body.vertices, &body.triangles), 8.0);
    }

    #[test]
    fn duplicate_links_to_one_body_still_decode() {
        let records = cube_records(1.0, false, true);
        assert!(decode_records(&index(&records)).is_some());
    }

    #[test]
    fn unbounded_or_disagreeing_parameters_fail_closed() {
        let unbounded = cube_records(1e7, false, false);
        assert!(decode_records(&index(&unbounded)).is_none());
        let mismatch = cube_records(1.0, true, false);
        assert!(decode_records(&index(&mismatch)).is_none());
    }

    #[test]
    fn reference_tokens_follow_the_measured_dialects() {
        assert_eq!(
            references(&[0x82, 0x85, 0x08, 0x7f]),
            Some((vec![5, 0x7f], 4))
        );
        assert_eq!(
            references(&[0x81, 0x18, 0x34, 0x12]),
            Some((vec![0x1234], 4))
        );
        assert_eq!(
            references(&[0x81, 0x30, 0x34, 0x12]),
            Some((vec![0x12_3400], 4))
        );
        assert_eq!(
            references(&[0x81, 0x38, 0x56, 0x34, 0x12]),
            Some((vec![0x12_3456], 5))
        );
        assert_eq!(references(&[0x81, 0x18, 0x34]), None);
        assert_eq!(references(&[0x01]), None);
    }

    #[test]
    fn compact_plane_form_carries_signed_axes() {
        let mut payload = vec![0x80];
        payload.extend(doubles(&[1.0, 2.0, 3.0]));
        payload.push(46);
        payload.extend(doubles(&[-1.0, 1.0, 1.0, 1.0]));
        payload.resize(90, 0);
        let (origin, u_axis, v_axis) = plane_basis(&payload).expect("selector 46 decodes");
        assert_eq!(origin, [1.0, 2.0, 3.0]);
        assert_eq!(u_axis, [-1.0, -0.0, -0.0]);
        assert_eq!(v_axis, [0.0, 1.0, 0.0]);
        payload[25] = 47;
        assert!(plane_basis(&payload).is_none());
    }

    #[test]
    fn quintic_coefficients_match_the_end_conditions() {
        let coeffs = quintic_coeffs(1.0, 3.0, 0.5, -0.25, 0.0, 2.0, 2.0);
        assert_eq!(horner(&coeffs, 0.0), 1.0);
        assert!((horner(&coeffs, 1.0) - 3.0).abs() < 1e-12);
    }

    #[test]
    fn cpython_numeric_builtins_are_emulated_bit_for_bit() {
        // sum() compensates (CPython 3.12+); naive summation gives 0.0.
        assert_eq!(py_sum(&[1e16, 1.0, -1e16]), 1.0);
        assert_eq!(py_sum(&[]), 0.0);
        assert_eq!(fsum(&[1e-16, 1.0, 1e16]), 1.000_000_000_000_000_2e16);
        assert_eq!(fsum(&[0.1; 10]), 1.0);
        // A math.dist value the naive sqrt misses by one ulp.
        let bits = [
            0xbfe3_cbba_2a86_3cb0_u64,
            0xc014_4630_3a31_427e,
            0x3fec_01c7_7828_6f80,
            0x3ff7_a943_19f9_2580,
            0xc023_79b5_f058_15b9,
            0xc016_a95f_a9eb_2222,
        ]
        .map(f64::from_bits);
        let dist = py_dist(&[bits[0], bits[1], bits[2]], &[bits[3], bits[4], bits[5]]);
        assert_eq!(dist.to_bits(), 0x4020_9c61_50ee_c615);
        assert_eq!(py_round(2.675, 2), 2.67);
        assert_eq!(py_round(0.000_000_002_5, 9), 3e-9);
        assert_eq!(py_round_int(2.5), 2.0);
        assert_eq!(py_ulp(1.0), f64::EPSILON);
    }

    fn torus_payload() -> Vec<u8> {
        let limits = [0.0, PI, -PI / 2.0, PI / 2.0];
        let mut out = vec![0x80];
        out.extend(doubles(&[0.0, 0.0, 0.0]));
        out.extend(doubles(&[1.0, 0.0, 0.0]));
        out.extend(doubles(&[0.0, 1.0, 0.0]));
        out.extend(doubles(&[0.0, 0.0, 1.0]));
        out.extend(doubles(&[5.0, 2.0]));
        out.extend(doubles(&limits));
        out.extend(doubles(&limits));
        out.extend(doubles(&[5.0, 2.0, 0.0]));
        out
    }

    fn parameter_payload(entries: &[(u32, f64)]) -> Vec<u8> {
        let ref_ids: Vec<u32> = entries.iter().map(|entry| entry.0).collect();
        let mut out = reference_list(&ref_ids);
        out.push(0x80 + entries.len() as u8);
        for (_, value) in entries {
            out.extend(doubles(&[*value]));
            out.extend(1_u32.to_le_bytes());
        }
        out
    }

    /// Two coaxial cylinders of radius 2 with origins 10 mm apart, and the
    /// edge between z = 11 and z = 14: the start record keys the first
    /// form, the end record the second (`du` is that of both forms).
    fn split_keyed_edge(du: f64, dv: f64) -> Option<Edge> {
        let cylinder = |z: f64| {
            let mut out = vec![0x80];
            out.extend(doubles(&[0.0, 0.0, z, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0]));
            out.extend(doubles(&[2.0, 0.0, 4.0 * PI, -50.0, 50.0, 1.0, 1.0]));
            out
        };
        let form = |surface_id: u32| {
            let mut out = reference_list(&[surface_id]);
            out.extend(doubles(&[0.0, 0.0, du, dv, 0.0, 20.0]));
            out
        };
        let mut edge_use = reference_list(&[5, 6, 7, 8, 9]);
        edge_use.push(0x21);
        let payloads = [
            (1, CYLINDER, cylinder(0.0)),
            (2, CYLINDER, cylinder(10.0)),
            (3, PCURVE, form(1)),
            (4, PCURVE, form(2)),
            (5, CURVE, reference_list(&[3, 4])),
            (8, PARAMETER, parameter_payload(&[(5, 1.0), (3, 11.0)])),
            (9, PARAMETER, parameter_payload(&[(5, 14.5), (4, 4.0)])),
            (10, EDGE_USE, edge_use),
        ];
        let records = Records {
            order: payloads.iter().map(|record| record.0).collect(),
            map: payloads
                .iter()
                .map(|(id, class, payload)| (*id, (*class, payload.as_slice())))
                .collect(),
        };
        decode_edge(3, 10, &records)
    }

    #[test]
    fn edge_use_tails_29_and_2a_are_measured() {
        assert!(EDGE_USE_TAILS.contains(&b"\x29".as_slice()));
        assert!(EDGE_USE_TAILS.contains(&b"\x2a".as_slice()));
    }

    #[test]
    fn repeated_parameter_reference_needs_equal_values() {
        let same = parameter_payload(&[(7, 1.5), (7, 1.5)]);
        let different = parameter_payload(&[(7, 1.5), (7, 2.5)]);
        assert_eq!(parameter_map(&same), Some(vec![(7, 1.5)]));
        assert_eq!(parameter_map(&different), None);
        assert_eq!(parameter_entries(&same), Some(vec![(7, (1.5, 1))]));
        assert_eq!(parameter_entries(&different), None);
    }

    #[test]
    fn straight_edge_keyed_by_a_different_form_at_each_end() {
        let edge = split_keyed_edge(0.0, 1.0).expect("the generator decodes");
        assert_eq!(edge.p0, [2.0, 0.0, 11.0]);
        assert_eq!(edge.p1, [2.0, 0.0, 14.0]);
        assert!(edge.mid_points.is_empty());
        // A rim is curved: two points are not the edge.
        assert!(split_keyed_edge(1.0, 0.0).is_none());
    }

    /// A half-turn fillet strip keeps every triangle on its own 15 degree
    /// sector: no chord crosses the bore.
    #[test]
    fn fillet_strip_does_not_cross_the_bore() {
        let basis = torus_basis(&torus_payload()).expect("torus");
        let segments = 12;
        let at = |index: usize, v: f64| {
            let u = basis.major * PI * index as f64 / segments as f64;
            torus_point(&basis, u, v).expect("point")
        };
        let ring = |edge_id: u32, v0: u32, v1: u32, v: f64| Edge {
            v0,
            v1,
            p0: at(0, v),
            p1: at(segments, v),
            mid_points: (1..segments).map(|index| at(index, v)).collect(),
            edge_id,
            uv_points: Vec::new(),
        };
        let side = |edge_id: u32, v0: u32, v1: u32, index: usize| Edge {
            v0,
            v1,
            p0: at(index, 0.0),
            p1: at(index, PI),
            mid_points: Vec::new(),
            edge_id,
            uv_points: Vec::new(),
        };
        let lp = Loop {
            edges: vec![
                ring(11, 1, 2, 0.0),
                side(12, 2, 3, segments),
                ring(13, 4, 3, PI),
                side(14, 1, 4, 0),
            ],
        };
        let coordinates = Coordinates::from([
            (1, at(0, 0.0)),
            (2, at(segments, 0.0)),
            (3, at(segments, PI)),
            (4, at(0, PI)),
        ]);
        let triangles = triangulate_cylinder_face(&lp, &coordinates).expect("strip");
        assert_eq!(triangles.len(), 2 * segments);
        let mut points: HashMap<Key, V3> = HashMap::new();
        for edge in &lp.edges {
            for (key, point, _) in edge_entries(edge, &coordinates).expect("entries") {
                points.insert(key, point);
            }
        }
        for triangle in &triangles {
            let corners = triangle.map(|key| points[&key]);
            let angles = corners.map(|point| point[1].atan2(point[0]));
            let low = angles.iter().copied().fold(f64::INFINITY, f64::min);
            let high = angles.iter().copied().fold(f64::NEG_INFINITY, f64::max);
            assert!(high - low <= PI / segments as f64 + 1e-9);
        }
    }

    #[test]
    fn kind2_fillet_resolves_to_its_ref0_torus() {
        let torus = torus_payload();
        let mut fillet = reference_list(&[11]);
        fillet.extend(2_u16.to_le_bytes());
        fillet.extend([0_u8; 26]);
        let records = Records {
            order: vec![11, 12],
            map: HashMap::from([
                (11_u32, (TORUS, torus.as_slice())),
                (12, (FILLET, fillet.as_slice())),
            ]),
        };
        let (class, payload) = fillet_torus(&records, 12).expect("kind 2 resolves");
        assert_eq!((class, payload), (TORUS, torus.as_slice()));
    }

    #[test]
    fn multihole_bridge_avoids_the_unmerged_hole() {
        // Fails on the pre-fix tree (checked at 6f6d60b0 in the Python twin).
        fn circle(cx: f64, cy: f64, radius: f64, sides: usize, base: u32) -> Polygon {
            let points: Vec<V2> = (0..sides)
                .map(|index| {
                    let angle = 2.0 * PI * index as f64 / sides as f64;
                    [cx + radius * angle.cos(), cy + radius * angle.sin()]
                })
                .collect();
            let area = signed_area(&points).abs();
            (
                (0..sides as u32)
                    .map(|i| (KEY_VERTEX, base + i, 0))
                    .collect(),
                points,
                area,
            )
        }
        let outer: Polygon = (
            (0..4).map(|i| (KEY_VERTEX, i, 0)).collect(),
            vec![[-20.0, -20.0], [20.0, -20.0], [20.0, 20.0], [-20.0, 20.0]],
            1600.0,
        );
        let polygons = vec![
            outer,
            circle(-10.0, 1.0, 3.0, 6, 100),
            circle(3.0, 10.0, 2.0, 4, 200),
        ];
        let triangles = triangulate_loops(polygons).expect("bridged polygons triangulate");
        assert_eq!(triangles.len(), 16);
    }

    fn c_ring_polygon(n: usize) -> (Vec<V2>, Vec<Key>) {
        let half = n / 2;
        let mut points = Vec::with_capacity(n);
        for i in 0..half {
            let ang = 0.1 + (2.0 * PI - 0.2) * i as f64 / (half - 1) as f64;
            points.push([10.0 * ang.cos(), 10.0 * ang.sin()]);
        }
        for i in (0..half).rev() {
            let ang = 0.1 + (2.0 * PI - 0.2) * i as f64 / (half - 1) as f64;
            points.push([9.5 * ang.cos(), 9.5 * ang.sin()]);
        }
        let ids = (0..points.len() as u32)
            .map(|i| (KEY_VERTEX, i, 0))
            .collect();
        (points, ids)
    }

    #[test]
    fn indexed_ear_clip_once_handles_thin_c_rings_up_to_512() {
        for n in [64_usize, 128, 256, 512] {
            let (points, ids) = c_ring_polygon(n);
            let triangles = ear_clip_once(&points, &ids).expect("c-ring triangulates");
            assert_eq!(triangles.len(), n - 2);
            let expected_area = signed_area(&points);
            let area: f64 = triangles
                .iter()
                .map(|t| {
                    0.5 * orientation(
                        &points[t[0].1 as usize],
                        &points[t[1].1 as usize],
                        &points[t[2].1 as usize],
                    )
                })
                .sum();
            assert!((area - expected_area).abs() < 1e-6);
        }
    }

    #[test]
    fn ear_clip_handles_unavoidable_and_recoverable_slivers() {
        let n = 65_usize;
        let mut unavoidable: Vec<V2> = (0..n - 1)
            .map(|i| {
                let ang = 2.0 * PI * i as f64 / (n - 1) as f64;
                [ang.cos(), ang.sin()]
            })
            .collect();
        let p0 = unavoidable[0];
        let p1 = unavoidable[1];
        unavoidable.insert(
            1,
            [
                p0[0] + 1e-11 * (p1[0] - p0[0]),
                p0[1] + 1e-11 * (p1[1] - p0[1]),
            ],
        );
        let ids: Vec<Key> = (0..n as u32).map(|i| (KEY_VERTEX, i, 0)).collect();
        let tris = ear_clip(&unavoidable, &ids).expect("unavoidable sliver triangulates");
        assert_eq!(tris.len(), n - 2);

        let recoverable = vec![[0.0, 0.0], [1.0, 0.0], [2.0, 0.0], [2.0, 1.0], [0.0, 1.0]];
        let rec_ids: Vec<Key> = (0..5_u32).map(|i| (KEY_VERTEX, i, 0)).collect();
        let rec_tris = ear_clip(&recoverable, &rec_ids).expect("recoverable triangulates");
        assert_eq!(rec_tris.len(), 3);
        let scale = max_with_one(recoverable.iter().flatten().map(|v| v.abs()));
        let eps = 1e-9 * scale * scale;
        assert!(rec_tris.iter().all(|t| {
            orientation(
                &recoverable[t[0].1 as usize],
                &recoverable[t[1].1 as usize],
                &recoverable[t[2].1 as usize],
            ) > eps
        }));
    }

    #[test]
    fn ear_clip_takes_the_first_clean_rotation() {
        let points: Vec<V2> = vec![
            [4.000000000000027, 2.999999999999955],
            [1.9999999999999556, 3.000000000000062],
            [-7.703461567158281e-14, 3.0000000000000004],
            [6.967210897947953e-14, 6.93603439455837e-14],
            [5.000000000000074, -3.5882961235152706e-14],
            [9.999999999999906, -4.354966642186724e-14],
            [9.999999999999929, 3.0000000000000524],
            [7.999999999999924, 3.000000000000075],
            [5.999999999999945, 2.9999999999999516],
        ];
        let ids: Vec<Key> = (0..9_u32).map(|i| (KEY_VERTEX, i, 0)).collect();
        let want: Vec<[Key; 3]> = [
            [1, 2, 3],
            [0, 1, 3],
            [0, 3, 4],
            [0, 4, 5],
            [5, 6, 7],
            [5, 7, 8],
            [5, 8, 0],
        ]
        .iter()
        .map(|t: &[usize; 3]| t.map(|i| ids[i]))
        .collect();
        assert_eq!(ear_clip(&points, &ids), Some(want));
    }

    #[test]
    fn ear_clip_narrow_is_blocked_by_a_convex_vertex_on_the_diagonal() {
        let points: Vec<V2> = vec![
            [-8.617957086889113e-08, 2.999999982732403],
            [-3.62790533286151e-08, -5.584720782131589e-08],
            [4.999999982850626, 2.1675712385159992e-08],
            [10.000000065302524, -6.651186568642857e-08],
            [9.999999922958462, 2.9999999103530595],
            [8.333333428158777, 2.9999999844308127],
            [6.666666740752721, 3.000000048061508],
            [4.999999911824293, 3.000000018965045],
            [3.333333390345013, 3.000000044486353],
            [1.6666666579570237, 2.999999986055221],
        ];
        assert_eq!(
            ear_clip_narrow(&points),
            Some(vec![
                [9, 0, 1],
                [3, 4, 5],
                [3, 5, 6],
                [8, 9, 1],
                [8, 1, 2],
                [7, 8, 2],
                [6, 7, 2],
                [6, 2, 3]
            ])
        );
    }

    #[test]
    fn ear_clip_narrow_handles_c_ring_and_collinear_strip() {
        let (points, _) = c_ring_polygon(256);
        let triangles = ear_clip_narrow(&points).expect("narrow c-ring triangulates");
        assert_eq!(triangles.len(), 254);

        let strip = vec![
            [0.0, 0.0],
            [1.0, 0.0],
            [2.0, 0.0],
            [3.0, 0.0],
            [3.0, 2.0],
            [2.0, 2.0],
            [1.0, 2.0],
            [0.0, 2.0],
        ];
        let strip_tris = ear_clip_narrow(&strip).expect("collinear strip triangulates");
        assert_eq!(strip_tris.len(), strip.len() - 2);
    }

    #[test]
    fn cylinder_polygon_flips_sweep_the_triangles_in_order() {
        let radius = 10.0;
        let mut payload = vec![0x80];
        payload.extend(doubles(&[
            0.0,
            0.0,
            0.0,
            1.0,
            0.0,
            0.0,
            0.0,
            1.0,
            0.0,
            radius,
            0.0,
            2.0 * PI * radius,
            -10.0,
            20.0,
            1.0,
            1.0,
        ]));
        let ring: Vec<V3> = [
            [0.0, 0.0],
            [2.4, 0.0],
            [3.7, -2.0],
            [4.0, 0.0],
            [4.3, 0.0],
            [6.0, 1.0],
            [6.0, 6.0],
            [4.4, 8.0],
            [3.5, 5.0],
            [3.2, 9.0],
            [2.5, 5.0],
            [0.0, 4.0],
        ]
        .iter()
        .map(|&[u, v]: &V2| [radius * (u / radius).cos(), radius * (u / radius).sin(), v])
        .collect();
        let coords: Coordinates = ring
            .iter()
            .enumerate()
            .map(|(i, &p)| ((i + 1) as u32, p))
            .collect();
        let edges: Vec<Edge> = (0..ring.len())
            .map(|i| Edge {
                v0: (i + 1) as u32,
                v1: ((i + 1) % ring.len() + 1) as u32,
                p0: ring[i],
                p1: ring[(i + 1) % ring.len()],
                mid_points: Vec::new(),
                edge_id: (100 + i) as u32,
                uv_points: Vec::new(),
            })
            .collect();
        let lp = Loop { edges };
        let triangles = triangulate_cylinder_polygon(&payload, &lp, &coords, 1e-4).unwrap();
        let ids: Vec<[u32; 3]> = triangles.iter().map(|t| t.map(|key| key.1)).collect();
        assert_eq!(
            ids,
            [
                [10, 11, 2],
                [3, 4, 9],
                [6, 7, 8],
                [5, 6, 8],
                [4, 5, 8],
                [4, 8, 9],
                [10, 2, 3],
                [3, 9, 10],
                [12, 1, 2],
                [12, 2, 11]
            ]
        );
    }

    #[test]
    fn triangulate_cylinder_polygon_fifo_flips_stay_within_arc_limit() {
        let radius = 10.0;
        let mut cylinder_payload = vec![0x80];
        cylinder_payload.extend(doubles(&[
            0.0,
            0.0,
            0.0,
            1.0,
            0.0,
            0.0,
            0.0,
            1.0,
            0.0,
            radius,
            0.0,
            2.0 * PI * radius,
            -10.0,
            20.0,
            1.0,
            1.0,
        ]));
        let steps = 12_usize;
        let angles: Vec<f64> = (0..=steps)
            .map(|i| 0.5 * PI * i as f64 / steps as f64)
            .collect();
        let mut ring_pts: Vec<V3> = angles
            .iter()
            .map(|&a| [radius * a.cos(), radius * a.sin(), 0.0])
            .collect();
        for (i, &a) in angles.iter().enumerate().rev() {
            let z = 6.0 + if (3..=9).contains(&i) { 4.0 } else { 0.0 };
            ring_pts.push([radius * a.cos(), radius * a.sin(), z]);
        }
        let coords: Coordinates = ring_pts
            .iter()
            .enumerate()
            .map(|(i, &p)| ((i + 1) as u32, p))
            .collect();
        let edges: Vec<Edge> = (0..ring_pts.len())
            .map(|i| Edge {
                v0: (i + 1) as u32,
                v1: ((i + 1) % ring_pts.len() + 1) as u32,
                p0: ring_pts[i],
                p1: ring_pts[(i + 1) % ring_pts.len()],
                mid_points: Vec::new(),
                edge_id: (100 + i) as u32,
                uv_points: Vec::new(),
            })
            .collect();
        let lp = Loop { edges };
        let tris = triangulate_cylinder_polygon(&cylinder_payload, &lp, &coords, 1e-4)
            .expect("stepped cylinder polygon triangulates");
        assert_eq!(tris.len(), ring_pts.len() - 2);
        assert!(!crosses_bore(
            &cylinder_payload,
            &tris,
            &coords,
            &BTreeMap::new()
        ));
    }

    #[test]
    fn unlinked_body_omitting_link_record_decodes_closed_solid() {
        // Strip the LINK (0x01) record from cube_records; unlinked BODY still decodes.
        let records: Vec<(u32, u8, Vec<u8>)> = cube_records(1.0, false, false)
            .into_iter()
            .filter(|(_, cls, _)| *cls != LINK)
            .collect();
        let body = decode_records(&index(&records)).expect("unlinked cube decodes");
        assert_eq!(body.face_ids.len(), 6);
        assert_eq!(body.vertices.len(), 8);
        assert_eq!(body.triangles.len(), 12);
        let stats = mesh::mesh_stats(&body.triangles);
        assert!(stats.closed && stats.manifold && stats.oriented);
        assert_eq!(signed_volume(&body.vertices, &body.triangles), 8.0);
    }

    #[test]
    fn multiloop_cylinder_face_triangulates_hole_and_fails_closed_outside() {
        let radius = 5.0_f64;
        let mut cylinder_payload = vec![0x80];
        cylinder_payload.extend(doubles(&[
            0.0,
            0.0,
            0.0,
            1.0,
            0.0,
            0.0,
            0.0,
            1.0,
            0.0,
            radius,
            0.0,
            2.0 * PI * radius,
            0.0,
            10.0,
            1.0,
            1.0,
            0.0,
        ]));

        let cyl_pt = |theta: f64, z: f64| -> V3 { [radius * theta.cos(), radius * theta.sin(), z] };
        let uv_rect_loop = |base_v: u32,
                            base_e: u32,
                            t0: f64,
                            t1: f64,
                            z0: f64,
                            z1: f64,
                            n_arc: usize,
                            coords: &mut Coordinates|
         -> Loop {
            let (v0, v1, v2, v3) = (base_v, base_v + 1, base_v + 2, base_v + 3);
            let p0 = cyl_pt(t0, z0);
            let p1 = cyl_pt(t1, z0);
            let p2 = cyl_pt(t1, z1);
            let p3 = cyl_pt(t0, z1);
            coords.insert(v0, p0);
            coords.insert(v1, p1);
            coords.insert(v2, p2);
            coords.insert(v3, p3);
            let bot_mids: Vec<V3> = (1..n_arc)
                .map(|i| cyl_pt(t0 + (t1 - t0) * i as f64 / n_arc as f64, z0))
                .collect();
            let top_mids: Vec<V3> = (1..n_arc)
                .map(|i| cyl_pt(t1 + (t0 - t1) * i as f64 / n_arc as f64, z1))
                .collect();
            Loop {
                edges: vec![
                    Edge {
                        v0,
                        v1,
                        p0,
                        p1,
                        mid_points: bot_mids,
                        edge_id: base_e,
                        uv_points: Vec::new(),
                    },
                    Edge {
                        v0: v1,
                        v1: v2,
                        p0: p1,
                        p1: p2,
                        mid_points: Vec::new(),
                        edge_id: base_e + 1,
                        uv_points: Vec::new(),
                    },
                    Edge {
                        v0: v2,
                        v1: v3,
                        p0: p2,
                        p1: p3,
                        mid_points: top_mids,
                        edge_id: base_e + 2,
                        uv_points: Vec::new(),
                    },
                    Edge {
                        v0: v3,
                        v1: v0,
                        p0: p3,
                        p1: p0,
                        mid_points: Vec::new(),
                        edge_id: base_e + 3,
                        uv_points: Vec::new(),
                    },
                ],
            }
        };

        let mut coords = Coordinates::new();
        let outer = uv_rect_loop(10, 100, 0.0, PI / 3.0, 0.0, 10.0, 8, &mut coords);
        let hole = uv_rect_loop(20, 200, PI / 9.0, 2.0 * PI / 9.0, 3.0, 7.0, 4, &mut coords);
        let triangles =
            triangulate_cylinder_multiloop(&cylinder_payload, &[outer, hole], &coords, 1e-6)
                .expect("multiloop cylinder triangulates");
        assert_eq!(triangles.len(), 28);

        let mut bad_coords = Coordinates::new();
        let outer_ok = uv_rect_loop(10, 100, 0.0, PI / 3.0, 0.0, 10.0, 8, &mut bad_coords);
        let outside_hole = uv_rect_loop(
            20,
            200,
            PI / 9.0,
            2.0 * PI / 9.0,
            12.0,
            15.0,
            4,
            &mut bad_coords,
        );
        assert!(
            triangulate_cylinder_multiloop(
                &cylinder_payload,
                &[outer_ok, outside_hole],
                &bad_coords,
                1e-6
            )
            .is_none()
        );
    }

    #[test]
    fn top_level_sphere_three_face_hemisphere_decodes_linked_and_unlinked() {
        let build = |r_surf: f64, omit_link: bool| -> Vec<(u32, u8, Vec<u8>)> {
            let r_geom = 2.0_f64;
            let mut records: Vec<(u32, u8, Vec<u8>)> = Vec::new();
            let mut next_id = 300_u32;
            let mut alloc = || {
                let id = next_id;
                next_id += 1;
                id
            };

            let sphere_id = alloc();
            let mut sphere_payload = vec![0x80];
            sphere_payload.extend(doubles(&[
                0.0,
                0.0,
                0.0,
                r_surf,
                0.0,
                0.0,
                0.0,
                r_surf,
                0.0,
                0.0,
                0.0,
                r_surf,
                r_surf,
                0.0,
                2.0 * PI,
                -0.5 * PI,
                0.5 * PI,
                r_surf,
                0.0,
            ]));
            records.push((sphere_id, SPHERE, sphere_payload));

            let plane_id = alloc();
            let mut plane_payload = vec![0x80];
            plane_payload.extend(doubles(&[
                0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 1.0, 1.0, -1e6, 1e6, -1e6, 1e6,
            ]));
            records.push((plane_id, PLANE, plane_payload));

            let (va, vb, vpole) = (alloc(), alloc(), alloc());

            let param = |records: &mut Vec<(u32, u8, Vec<u8>)>, pid: u32, ids: &[u32], val: f64| {
                let mut body = reference_list(ids);
                body.extend_from_slice(&(ids.len() as u32).to_le_bytes());
                for _ in ids {
                    body.extend_from_slice(&val.to_le_bytes());
                    body.extend_from_slice(&1_u32.to_le_bytes());
                }
                records.push((pid, PARAMETER, body));
            };

            let (eq_pos_p, eq_pos_s, eq_pos_e);
            let (eq_neg_p, eq_neg_s, eq_neg_e);
            {
                let mut eq_edge = |start_v: u32, end_v: u32, t0: f64, t1: f64| -> (u32, u32, u32) {
                    let plane_arc = alloc();
                    let sphere_line = alloc();
                    let curve = alloc();
                    let edge = alloc();
                    let (p0, p1) = (alloc(), alloc());
                    let (u0, u1) = (t0 * r_geom, t1 * r_geom);
                    let mut arc_body = reference_list(&[plane_id]);
                    arc_body.extend(doubles(&[0.0, 0.0, 0.0, r_geom, u0, u1, 1.0]));
                    records.push((plane_arc, ARC_PCURVE, arc_body));
                    let mut line_body = reference_list(&[sphere_id]);
                    line_body.extend(doubles(&[0.0, 0.0, 1.0, 0.0, u0, u1]));
                    records.push((sphere_line, PCURVE, line_body));
                    let mut c_body = reference_list(&[plane_arc, sphere_line]);
                    c_body.extend_from_slice(&[0; 8]);
                    records.push((curve, CIRCLE_CURVE, c_body));
                    param(&mut records, p0, &[curve, plane_arc, sphere_line], u0);
                    param(&mut records, p1, &[curve, plane_arc, sphere_line], u1);
                    let mut e_body = reference_list(&[curve, start_v, end_v, p0, p1]);
                    e_body.push(0x21);
                    records.push((edge, EDGE_USE, e_body));
                    (plane_arc, sphere_line, edge)
                };
                (eq_pos_p, eq_pos_s, eq_pos_e) = eq_edge(va, vb, 0.0, PI);
                (eq_neg_p, eq_neg_s, eq_neg_e) = eq_edge(vb, va, PI, 2.0 * PI);
            }

            let (mer0_s, mer0_e);
            let (merpi_s, merpi_e);
            {
                let mut mer_edge = |start_v: u32, end_v: u32, theta: f64| -> (u32, u32) {
                    let line = alloc();
                    let curve = alloc();
                    let edge = alloc();
                    let (p0, p1) = (alloc(), alloc());
                    let v1 = 0.5 * PI * r_geom;
                    let mut line_body = reference_list(&[sphere_id]);
                    line_body.extend(doubles(&[theta * r_geom, 0.0, 0.0, 1.0, 0.0, v1]));
                    records.push((line, PCURVE, line_body));
                    let mut c_body = reference_list(&[line]);
                    c_body.extend_from_slice(&[0; 8]);
                    records.push((curve, CURVE, c_body));
                    param(&mut records, p0, &[curve, line], 0.0);
                    param(&mut records, p1, &[curve, line], v1);
                    let mut e_body = reference_list(&[curve, start_v, end_v, p0, p1]);
                    e_body.push(0x21);
                    records.push((edge, EDGE_USE, e_body));
                    (line, edge)
                };
                (mer0_s, mer0_e) = mer_edge(va, vpole, 0.0);
                (merpi_s, merpi_e) = mer_edge(vb, vpole, PI);
            }

            let (f0, f1, f2) = (alloc(), alloc(), alloc());
            let (l0, l1, l2);
            {
                let mut add_loop = |pairs: &[(u32, u32)], surf: u32| -> u32 {
                    let lid = alloc();
                    let mut ids = Vec::new();
                    for &(pc, e) in pairs {
                        ids.push(pc);
                        ids.push(e);
                    }
                    ids.push(surf);
                    let mut body = reference_list(&ids);
                    body.resize(body.len() + 9 + 6 * pairs.len(), 0);
                    records.push((lid, LOOP, body));
                    lid
                };
                l0 = add_loop(&[(eq_pos_p, eq_pos_e), (eq_neg_p, eq_neg_e)], plane_id);
                l1 = add_loop(
                    &[(eq_pos_s, eq_pos_e), (merpi_s, merpi_e), (mer0_s, mer0_e)],
                    sphere_id,
                );
                l2 = add_loop(
                    &[(eq_neg_s, eq_neg_e), (mer0_s, mer0_e), (merpi_s, merpi_e)],
                    sphere_id,
                );
            }
            for (fid, sid, lid) in [(f0, plane_id, l0), (f1, sphere_id, l1), (f2, sphere_id, l2)] {
                let mut body = reference_list(&[sid, lid]);
                body.extend_from_slice(&[0x01, 0x00]);
                records.push((fid, FACE, body));
            }
            let body_id = alloc();
            let mut b_body = reference_list(&[f0, f1, f2]);
            b_body.extend_from_slice(&[
                0x83, 0x01, 0x00, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF,
            ]);
            records.push((body_id, BODY, b_body));
            if !omit_link {
                records.push((alloc(), LINK, reference_list(&[body_id])));
            }
            records
        };

        for omit_link in [false, true] {
            let records = build(2.0, omit_link);
            let body = decode_records(&index(&records)).expect("3-face hemisphere decodes");
            assert_eq!(body.face_ids.len(), 3);
            let stats = mesh::mesh_stats(&body.triangles);
            assert!(stats.closed && stats.manifold && stats.oriented);
            let vol = signed_volume(&body.vertices, &body.triangles);
            let expected = (2.0 / 3.0) * PI * 8.0;
            assert!((vol - expected).abs() / expected < 0.03);
        }

        // Fail closed when edges do not lie on the sphere.
        let bad = build(2.5, false);
        assert!(decode_records(&index(&bad)).is_none());
    }

    #[test]
    fn a_curved_polygon_over_the_vertex_limit_is_refused() {
        let mut payload = vec![0x80_u8];
        let frame: [f64; 12] = [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0];
        let tail = [
            PI / 4.0,
            5.0,
            0.0,
            6.0,
            -10.0,
            10.0,
            10.0,
            1.0,
            0.0,
            0.0,
            6.0,
        ];
        for value in frame.into_iter().chain(tail) {
            payload.extend(value.to_le_bytes());
        }
        let basis = cone_basis(&payload).expect("a cone");
        // A rectangle in (u, v) with ``inner`` points on each side.
        let face = |inner: usize| {
            let corners = [[0.0, 0.0], [5.0, 0.0], [5.0, 2.0], [0.0, 2.0]];
            let at = |uv: [f64; 2]| cone_point(&basis, uv[0], uv[1]).expect("on the cone");
            let mut coordinates = Coordinates::default();
            let edges = (0..4)
                .map(|side| {
                    let (a, b) = (corners[side], corners[(side + 1) % 4]);
                    coordinates.insert(side as u32, at(a));
                    let mid_points = (1..=inner)
                        .map(|step| {
                            let t = step as f64 / (inner + 1) as f64;
                            at([a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])])
                        })
                        .collect();
                    Edge {
                        v0: side as u32,
                        v1: ((side + 1) % 4) as u32,
                        p0: at(a),
                        p1: at(b),
                        mid_points,
                        edge_id: side as u32,
                        uv_points: Vec::new(),
                    }
                })
                .collect();
            triangulate_curved_polygon(1, (CONE, &payload), &Loop { edges }, &coordinates)
        };
        assert!(face(10).is_some());
        assert!(face(MAX_FACE_VERTICES / 4).is_none());
    }

    #[test]
    fn a_strip_that_turns_one_rim_of_a_cone_is_found() {
        let mut payload = vec![0x80_u8];
        let frame: [f64; 12] = [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0];
        let tail = [
            PI / 4.0,
            5.0,
            0.0,
            6.0,
            -10.0,
            10.0,
            10.0,
            1.0,
            0.0,
            0.0,
            6.0,
        ];
        for value in frame.into_iter().chain(tail) {
            payload.extend(value.to_le_bytes());
        }
        let basis = cone_basis(&payload).expect("a cone");
        // Half a turn between two rims of ``low`` and ``high`` steps.
        let twisted = |low: usize, high: usize| {
            let rim = |steps: usize, v: f64, back: bool| -> Vec<V3> {
                (0..=steps)
                    .map(|i| {
                        let u = 30.0 * i as f64 / steps as f64;
                        let u = if back { 30.0 - u } else { u };
                        cone_point(&basis, u, v).expect("on the cone")
                    })
                    .collect()
            };
            let (first, second) = (rim(low, 0.0, false), rim(high, 5.0, true));
            let ends = [first[0], first[low], second[0], second[high]];
            let mut coordinates = Coordinates::default();
            for (id, point) in ends.into_iter().enumerate() {
                coordinates.insert(id as u32, point);
            }
            let mids = [
                first[1..low].to_vec(),
                Vec::new(),
                second[1..high].to_vec(),
                Vec::new(),
            ];
            let edges = mids
                .into_iter()
                .enumerate()
                .map(|(side, mid_points)| Edge {
                    v0: side as u32,
                    v1: ((side + 1) % 4) as u32,
                    p0: ends[side],
                    p1: ends[(side + 1) % 4],
                    mid_points,
                    edge_id: 10 + side as u32,
                    uv_points: Vec::new(),
                })
                .collect();
            let lp = Loop { edges };
            let strip = triangulate_cylinder_face(&lp, &coordinates).expect("a strip");
            strip_is_twisted(&payload, &strip, &lp, &coordinates)
        };
        assert!(twisted(40, 24));
        assert!(!twisted(24, 24));
    }
}
