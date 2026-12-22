//! Compact ``CATSeeBodyCont`` CAT3DFaceGP decoder — port of
//! ``src/catpart/geometry/seebody_gp.py``, which states the layout.
//!
//! Numeric contract (spec §2.2): coordinates are f32 widened to f64 once at
//! read, and every gate compares the widening, so Python and Rust decide the
//! same. A count from the file is checked against the data before it is used.
#![allow(clippy::suboptimal_flops)]

use super::face_record::{FLAG_CURVED, FLAG_PLANAR, FaceBody, read_body, unit_normal};
use super::mesh::{self, EdgeGuard};
use super::store;

/// The route's source label (the twin's ``seebody_gp.SOURCE``).
pub const SOURCE: &str = "seebody-compact-face-gp";

type Point = (f64, f64, f64);
type Triangle = (u32, u32, u32);

/// Shape of a point -> how many of x, y, z it writes.
const SHAPES: [usize; 4] = [3, 0, 1, 2];
const NODE_MAGIC: &[u8] = b"\x04\x04\xfd\xff\x00\x00\x00\x01\x00";
/// The two bytes before the counts of a node.
const COUNTS_AT: usize = 33;
const CGR_HEADER_SIG: &[u8] = b"\xa5\xd4\x68\x53";
/// A name of this length is no name.
const NO_NAME: u16 = 0xffff;
const MAX_VERTS: usize = 3_000_000;
const MAX_FACES: usize = 1_000_000;
/// The limit for the bytes of failed reads, in sizes of the part (the twin's
/// ``MAX_REREAD``).
const MAX_REREAD: usize = 2;

/// One part's compact see-body decode — the twin's
/// :class:`catpart.geometry.seebody_gp.SeeBodyScan` dataclass.
#[derive(Debug, Clone, PartialEq)]
pub struct SeeBodyScan {
    /// The written points of every accepted node, node order.
    pub vertices: Vec<(f64, f64, f64)>,
    /// The accepted triangles (per-node offsets applied).
    pub triangles: Vec<(u32, u32, u32)>,
    /// The native CATIA RGB per triangle (same order as ``triangles``).
    pub tri_colors: Vec<[u8; 3]>,
    /// Walk-exact compact nodes.
    pub nodes: usize,
    /// Nodes that write every float of their points.
    pub full_write_nodes: usize,
    /// The face records that the nodes declare.
    pub records_total: usize,
    /// The face records that read.
    pub records_exact_close: usize,
    /// Records emitted behind the incremental edge guard.
    pub records_accepted: usize,
    /// Collapsed member triangles skipped by the strip/fan law.
    pub degenerate_filtered: usize,
}

fn nice(v: f64) -> bool {
    v.is_finite() && v.abs() < 1e9
}

/// ``N`` bytes at ``at``, or ``None`` past the end.
fn bytes<const N: usize>(data: &[u8], at: usize) -> Option<[u8; N]> {
    data.get(at..)?.first_chunk().copied()
}

fn read_p1g(data: &[u8], p: usize) -> Option<(usize, usize)> {
    match *data.get(p)? {
        0xff => Some((u32::from_le_bytes(bytes(data, p + 1)?) as usize, p + 5)),
        value => Some((value as usize, p + 1)),
    }
}

fn cross_zero(a: (f64, f64, f64), b: (f64, f64, f64), c: (f64, f64, f64)) -> bool {
    let ab = (b.0 - a.0, b.1 - a.1, b.2 - a.2);
    let ac = (c.0 - a.0, c.1 - a.1, c.2 - a.2);
    let cx = ab.1 * ac.2 - ab.2 * ac.1;
    let cy = ab.2 * ac.0 - ab.0 * ac.2;
    let cz = ab.0 * ac.1 - ab.1 * ac.0;
    cx == 0.0 && cy == 0.0 && cz == 0.0
}

/// One loop's triangles under the strip/fan semantics — twin:
/// ``composite._loop_triangles`` (repeated coordinates always skipped;
/// strips also skip the exactly-zero cross product, fans do not).
/// Returns the emitted triangles and the skipped degenerate count.
fn loop_triangles(
    is_fan: bool,
    idxs: &[u32],
    pts: &[(f64, f64, f64)],
) -> (Vec<(u32, u32, u32)>, usize) {
    let mut out = Vec::new();
    let mut degenerate = 0usize;
    if idxs.len() < 3 {
        return (out, degenerate);
    }
    if is_fan {
        let a = pts[idxs[0] as usize];
        for t in 1..idxs.len() - 1 {
            let b = pts[idxs[t] as usize];
            let c = pts[idxs[t + 1] as usize];
            if a != b && b != c && a != c {
                out.push((idxs[0], idxs[t], idxs[t + 1]));
            } else {
                degenerate += 1;
            }
        }
    } else {
        for t in 0..idxs.len() - 2 {
            // Classify the window in loop order, exactly as the Python
            // reference does: the exact-zero cross product is not
            // permutation invariant in floating point, so the odd-window
            // winding flip must apply to the EMITTED triple only, after
            // the degeneracy predicate (AUD-01).
            let a = pts[idxs[t] as usize];
            let b = pts[idxs[t + 1] as usize];
            let c = pts[idxs[t + 2] as usize];
            if a != b && b != c && a != c && !cross_zero(a, b, c) {
                let tri = if t % 2 == 1 {
                    (idxs[t + 2], idxs[t + 1], idxs[t])
                } else {
                    (idxs[t], idxs[t + 1], idxs[t + 2])
                };
                out.push(tri);
            } else {
                degenerate += 1;
            }
        }
    }
    (out, degenerate)
}

struct Head {
    n_verts: usize,
    n_faces: usize,
    full_write: bool,
    points_at: usize,
}

struct Node {
    /// The declared points; ``None`` writes nothing. The whole list is
    /// ``None`` when the points do not fit.
    elems: Option<Vec<Option<Point>>>,
    /// Where the search for the next node goes on: after the points that fit.
    end: usize,
    /// The first face record; ``None`` when no layout of the normals has one.
    first_face: Option<usize>,
    /// The bytes of the points and of the first face that did not read.
    wasted: usize,
}

/// The head of a node at ``start``, or ``None`` when it is not one.
fn head_at(data: &[u8], start: usize) -> Option<Head> {
    let p = start + COUNTS_AT;
    let head: [u8; 4] = bytes(data, p)?;
    let p = match head {
        [0xff, 0xff, 2, 0] => p + 4,
        [0xff, 0xff, 0, _] => p + 3,
        _ => return None,
    };
    let (n_floats, p) = read_p1g(data, p)?;
    let (n_faces, p) = read_p1g(data, p)?;
    if n_floats == 0
        || n_floats > 3 * MAX_VERTS
        || !n_floats.is_multiple_of(3)
        || n_faces > MAX_FACES
        || *data.get(p)? != 0
        || data.get(p + 9..p + 13)? != CGR_HEADER_SIG
        || *data.get(p + 13)? > 1
    {
        return None;
    }
    Some(Head {
        n_verts: n_floats / 3,
        n_faces,
        full_write: data[p + 13] == 1,
        points_at: p + 14,
    })
}

/// The first node head from ``pos`` on.
fn find_cgr_nodes(data: &[u8], mut pos: usize) -> Option<Head> {
    while let Some(start) = store::find(data, NODE_MAGIC, pos, data.len()) {
        let head = head_at(data, start);
        if head.is_some() {
            return head;
        }
        pos = start + NODE_MAGIC.len();
    }
    None
}

/// The node after ``head``.
fn node_at(data: &[u8], head: &Head) -> Node {
    let read = if head.full_write {
        all_points
    } else {
        shaped_points
    };
    let (elems, end) = read(data, head.points_at, head.n_verts);
    if elems.is_none() {
        return Node {
            elems,
            end: head.points_at,
            first_face: None,
            wasted: end - head.points_at,
        };
    }
    let (first_face, wasted) = if head.n_faces > 0 {
        first_face(data, end, head.n_verts)
    } else {
        (None, 0)
    };
    Node {
        elems,
        end,
        first_face,
        wasted,
    }
}

fn floats(raw: &[u8]) -> impl Iterator<Item = f64> + '_ {
    raw.as_chunks::<4>()
        .0
        .iter()
        .map(|&word| f64::from(f32::from_le_bytes(word)))
}

/// The points, ``None`` when they do not fit, and where the reading stopped.
type Region = (Option<Vec<Option<Point>>>, usize);

/// Points with a 2-bit shape each; the write count is the gate.
fn shaped_points(data: &[u8], tab_start: usize, n_verts: usize) -> Region {
    let words_at = tab_start + n_verts.div_ceil(4);
    let (Some(table), Some(count)) = (data.get(tab_start..words_at), bytes(data, words_at)) else {
        return (None, tab_start);
    };
    let shape = |i: usize| SHAPES[usize::from(table[i / 4] >> (2 * (i % 4)) & 3)];
    let written: usize = (0..n_verts).map(shape).sum();
    let start = words_at + 4;
    let end = start + 4 * written;
    let words = data
        .get(start..end)
        .filter(|_| u32::from_le_bytes(count) as usize == written);
    let Some(words) = words else {
        return (None, start);
    };
    let mut words = floats(words);
    let mut point = [0.0; 3];
    let mut elems = Vec::with_capacity(n_verts);
    for i in 0..n_verts {
        let writes = shape(i);
        for (value, word) in point[3 - writes..].iter_mut().zip(&mut words) {
            *value = word;
        }
        if writes > 0 && !point.iter().all(|&value| nice(value)) {
            return (None, end);
        }
        elems.push((writes > 0).then_some(point.into()));
    }
    (Some(elems), end)
}

fn all_points(data: &[u8], start: usize, n_verts: usize) -> Region {
    let end = start + 12 * n_verts;
    let Some(raw) = data.get(start..end) else {
        return (None, start);
    };
    if !floats(raw).all(nice) {
        return (None, end);
    }
    let words: Vec<f64> = floats(raw).collect();
    let points = words.as_chunks::<3>().0.iter();
    (Some(points.map(|&point| Some(point.into())).collect()), end)
}

/// The bytes of a reference to one of ``n_verts`` points.
fn width(n_verts: usize) -> usize {
    if n_verts <= 255 { 1 } else { 2 }
}

/// The first face record, and the bytes of the ones that did not read. The
/// layout of the normals is the one that has a face after it.
fn first_face(data: &[u8], p: usize, n_verts: usize) -> (Option<usize>, usize) {
    let mut wasted = 0;
    let layouts = after_normals(data, p, n_verts).into_iter().flatten();
    for after in layouts.flatten() {
        let (face, reached) = face_at(data, after, width(n_verts));
        if face.is_some() {
            return (Some(after), wasted);
        }
        wasted += reached - after;
    }
    (None, wasted)
}

/// Where the texture coordinates and the normals can end. The twin's
/// docstring has the two layouts of the normals.
fn after_normals(data: &[u8], p: usize, n_verts: usize) -> Option<[Option<usize>; 2]> {
    let p = match *data.get(p)? {
        0 => p,
        2 => p + 8 * n_verts,
        _ => return None,
    };
    let (count, p) = read_p1g(data, p + 1)?;
    if count == 0 {
        return Some([Some(p), None]);
    }
    let n = count / 3;
    if !count.is_multiple_of(3) || n > n_verts {
        return None;
    }
    let (n_values, values_at) = read_p1g(data, p)?;
    // 32-bit usize: a count from the file must not wrap.
    let table_at = n_values.saturating_mul(2).saturating_add(values_at);
    let after = table_at.saturating_add(n.div_ceil(2));
    let shaped = data.get(table_at..after).is_some_and(|table| {
        let nibble = |i: usize| table[i / 2] >> (4 * (i % 2)) & 15;
        let written = (0..n).filter(|&i| nibble(i) < 6).count();
        (0..2 * table.len()).all(|i| nibble(i) < 12) && n_values == 2 * written
    });
    let plain_after = p + 4 * n + n.div_ceil(8);
    let plain = data.get(p..plain_after).is_some_and(|raw| {
        raw[..4 * n].as_chunks::<4>().0.iter().all(|&raw| {
            let x = i64::from(i16::from_le_bytes([raw[0], raw[1]]));
            let y = i64::from(i16::from_le_bytes([raw[2], raw[3]]));
            x * x + y * y <= 32769 * 32769
        })
    });
    Some([shaped.then_some(after), plain.then_some(plain_after)])
}

/// Resolves references to point ranks (the twin's ``_KeepResolver``): a
/// point that writes nothing has the rank of the one before it, and a run of
/// those at the start is the origin, added only when a record uses it.
struct Resolver {
    ranks: Vec<Option<u32>>,
    points: Vec<Point>,
    origin: Option<u32>,
}

impl Resolver {
    fn new(elems: &[Option<Point>]) -> Self {
        let mut points = Vec::new();
        let ranks = elems
            .iter()
            .map(|elem| {
                points.extend(*elem);
                (points.len() as u32).checked_sub(1)
            })
            .collect();
        Self {
            ranks,
            points,
            origin: None,
        }
    }

    /// ``None`` past the declared points.
    fn resolve_ref(&mut self, reference: u32) -> Option<u32> {
        let rank = *self.ranks.get(reference as usize)?;
        Some(rank.unwrap_or_else(|| {
            *self.origin.get_or_insert_with(|| {
                self.points.push((0.0, 0.0, 0.0));
                self.points.len() as u32 - 1
            })
        }))
    }
}

struct Face {
    normal: Option<[i16; 3]>,
    body: FaceBody,
}

/// The face record at ``start``, ``None`` when it does not close, and where
/// the reading stopped.
fn face_at(data: &[u8], start: usize, width: usize) -> (Option<Face>, usize) {
    let Some((normal, body_at, counts)) = face_head(data, start) else {
        return (None, start);
    };
    let (body, reached) = read_body(data, body_at, data.len(), width, counts);
    let face = body
        .filter(|body| body.closed)
        .map(|body| Face { normal, body });
    (face, reached)
}

/// Normal, start of the body and its counts.
fn face_head(data: &[u8], start: usize) -> Option<(Option<[i16; 3]>, usize, [u32; 3])> {
    let flag = *data.get(start)?;
    if flag != FLAG_PLANAR && flag != FLAG_CURVED {
        return None;
    }
    let name = match u16::from_le_bytes(bytes(data, start + 5)?) {
        NO_NAME => 0,
        length => usize::from(length),
    };
    let p = start + 7 + name + 40;
    if *data.get(p)? != 0 {
        return None;
    }
    let (kind, p) = read_p1g(data, p + 1)?;
    let (n_tris, p) = read_p1g(data, p)?;
    let (n_strips, p) = read_p1g(data, p)?;
    let (n_fans, p) = read_p1g(data, p)?;
    let planar = flag == FLAG_PLANAR;
    if (kind, *data.get(p + 1)?) != if planar { (3, 4) } else { (0, 0) } {
        return None;
    }
    let mut p = p + 2;
    let mut normal = None;
    if planar {
        let raw: [u8; 6] = bytes(data, p)?;
        normal = Some([0, 2, 4].map(|k| i16::from_le_bytes([raw[k], raw[k + 1]])));
        p += 6;
    }
    Some((
        normal,
        p,
        [n_tris, n_strips, n_fans].map(|count| count as u32),
    ))
}

/// The triangles in point ranks and the collapsed ones, or ``None`` if the
/// face is refused.
fn face_triangles(face: &Face, resolver: &mut Resolver) -> Option<(Vec<Triangle>, usize)> {
    let body = &face.body;
    if face.normal.is_some_and(|normal| !unit_normal(normal)) {
        return None;
    }
    let loops = || body.strips.iter().chain(&body.fans);
    let size = resolver.ranks.len();
    if loops().any(|run| run.len() < 3)
        || body
            .corners
            .iter()
            .chain(loops().flatten())
            .any(|&reference| reference as usize >= size)
    {
        return None;
    }
    let mut triangles = Vec::new();
    let mut degenerate = 0;
    for &[a, b, c] in body.corners.as_chunks::<3>().0 {
        let (a, b, c) = (
            resolver.resolve_ref(a)?,
            resolver.resolve_ref(b)?,
            resolver.resolve_ref(c)?,
        );
        if a != b && b != c && a != c {
            triangles.push((a, b, c));
        } else {
            degenerate += 1;
        }
    }
    for (is_fan, runs) in [(false, &body.strips), (true, &body.fans)] {
        for run in runs {
            let ranks: Vec<u32> = run
                .iter()
                .map(|&reference| resolver.resolve_ref(reference))
                .collect::<Option<_>>()?;
            let (found, skipped) = loop_triangles(is_fan, &ranks, &resolver.points);
            triangles.extend(found);
            degenerate += skipped;
        }
    }
    Some((triangles, degenerate))
}

/// The mesh of a part's compact see-body nodes, or ``None``.
#[must_use]
pub fn scan_part(data: &[u8]) -> Option<SeeBodyScan> {
    let mut scan = SeeBodyScan {
        vertices: Vec::new(),
        triangles: Vec::new(),
        tri_colors: Vec::new(),
        nodes: 0,
        full_write_nodes: 0,
        records_total: 0,
        records_exact_close: 0,
        records_accepted: 0,
        degenerate_filtered: 0,
    };
    let mut pos = 0;
    let mut wasted = 0;
    while let Some(head) = find_cgr_nodes(data, pos) {
        if wasted > MAX_REREAD.saturating_mul(data.len()) {
            return None;
        }
        let node = node_at(data, &head);
        wasted = wasted.saturating_add(node.wasted);
        pos = node.end;
        let Some(elems) = node.elems else {
            continue;
        };
        scan.nodes += 1;
        scan.full_write_nodes += usize::from(head.full_write);
        scan.records_total += head.n_faces;
        let Some(mut cur) = node.first_face else {
            continue;
        };
        let width = width(head.n_verts);
        let mut resolver = Resolver::new(&elems);
        let mut guard = EdgeGuard::default();
        let base = scan.vertices.len() as u32;
        let before = scan.triangles.len();
        for _ in 0..head.n_faces {
            let (face, reached) = face_at(data, cur, width);
            let Some(face) = face else {
                wasted = wasted.saturating_add(reached - cur);
                break;
            };
            scan.records_exact_close += 1;
            cur = face.body.end;
            let Some((triangles, degenerate)) = face_triangles(&face, &mut resolver) else {
                continue;
            };
            if triangles.is_empty() || !guard.admit(&triangles) {
                continue;
            }
            scan.records_accepted += 1;
            scan.degenerate_filtered += degenerate;
            scan.tri_colors
                .extend(std::iter::repeat_n(face.body.rgb, triangles.len()));
            scan.triangles.extend(
                triangles
                    .iter()
                    .map(|&(a, b, c)| (a + base, b + base, c + base)),
            );
        }
        if scan.triangles.len() > before {
            scan.vertices.append(&mut resolver.points);
        }
        pos = cur;
    }
    (!scan.triangles.is_empty() && mesh::mesh_stats(&scan.triangles).manifold).then_some(scan)
}

/// The summary warning's prose — twin:
/// :func:`catpart.geometry.seebody_gp.warning_detail`.
#[must_use]
pub fn warning_detail(scan: &SeeBodyScan) -> String {
    let mut detail = format!(
        "{} compact see-body node(s), {} accepted of {} read of {} declared \
         face record(s), {} vertices, {} triangles: the exact coordinate \
         gate of the points (2-bit shapes or all the floats), one chain of \
         face records, each closed by its graphic attribute, and the \
         incremental edge guard \
         (docs/evidence/2026-12-22-dyn-883-seebody-face-chain.md)",
        scan.nodes,
        scan.records_accepted,
        scan.records_exact_close,
        scan.records_total,
        scan.vertices.len(),
        scan.triangles.len(),
    );
    if scan.full_write_nodes > 0 {
        detail.push_str(&format!(
            "; {} node(s) that write every float",
            scan.full_write_nodes
        ));
    }
    if scan.degenerate_filtered > 0 {
        detail.push_str(&format!(
            "; {} collapsed (zero-area or repeated-coordinate) member \
             triangle(s) skipped by the strip/fan law",
            scan.degenerate_filtered
        ));
    }
    detail
}

#[cfg(test)]
mod tests {
    use super::*;

    // The layout itself is tested on the shared fixtures of
    // ``port/tests/seebody_gp_parity.rs``.

    #[test]
    fn the_strip_predicate_classifies_the_window_in_loop_order() {
        // AUD-01 repro (twin-fuzz seed 20261207 case 128): the exact-zero
        // cross product is not permutation invariant, so an odd window is
        // classified in loop order and only the EMITTED triple is flipped.
        let points = [
            (0.0, 0.0, 0.0),
            (10.0, 946073408.0, 1.2384653406927304e-38),
            (0.0, 0.0, 0.0),
            (5.980786687289178e-39, 0.0, 0.0),
            (0.0, 5.980786687289178e-39, 5.980786687289178e-39),
            (5.980786687289178e-39, 0.0, 5.934868939210182e-39),
        ];
        let (triangles, degenerate) = loop_triangles(false, &[0, 1, 2, 3], &points);
        assert_eq!(degenerate, 2); // the Python reference's count
        assert!(triangles.is_empty());
    }

    #[test]
    fn the_strip_flip_applies_to_the_emitted_triangle() {
        let points = [
            (0.0, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (0.0, 1.0, 0.0),
            (1.0, 1.0, 0.0),
        ];
        let (triangles, degenerate) = loop_triangles(false, &[0, 1, 2, 3], &points);
        assert_eq!(degenerate, 0);
        assert_eq!(triangles, vec![(0, 1, 2), (3, 2, 1)]);
    }
    #[test]
    fn corpus_samples_if_available() {
        let root = concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../corpus/SSadayuki/B31CAADoc/sample/"
        );
        let graphic = "CNext/resources/graphic";
        let cases = [
            (
                format!("CAAElecHarnessItf.edu/{graphic}/Ehi_BundleSegment1_2.CATPart"),
                6,
                5104,
            ),
            (
                format!("CAAElecHarnessItf.edu/{graphic}/Ehi_Equipment.CATPart"),
                55,
                1008,
            ),
            (
                format!("CAAElecDeviceItf.edu/{graphic}/PN-0812000-1707.CATPart"),
                85,
                724,
            ),
        ];
        for (rel, records, triangles) in cases {
            let data = match std::fs::read(format!("{root}{rel}")) {
                Ok(data) => data,
                Err(_) => continue,
            };
            let scan = scan_part(&data).expect(&rel);
            assert_eq!(scan.records_total, records, "{rel}");
            assert_eq!(scan.records_exact_close, records, "{rel}");
            assert_eq!(scan.triangles.len(), triangles, "{rel}");
        }
    }
}
