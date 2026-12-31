//! Exact ``f64`` geometric mass properties over decoded triangle meshes.
//!
//! Computes triangle surface area, per-component signed-tetrahedron volume,
//! and volume-weighted centroid in double precision using exact summation
//! ([`crate::geometry::e5_planar::fsum`], matching Python's ``math.fsum``).
//!
//! Volume and centroid are strictly guarded by [`crate::geometry::mesh::MeshStats`]
//! invariants (`closed && manifold && oriented && triangle_count > 0`) and
//! per-component nesting analysis: open shells, non-manifold meshes,
//! non-oriented meshes, empty meshes, zero-volume shells, and overlapping or
//! ambiguous multi-shell configurations always report `volume_valid: false`
//! with a short `volume_invalid_reason` instead of emitting a misleading
//! numeric volume or centroid.
//!
//! Numeric contract (spec §2.2): decode module — the
//! ``clippy::suboptimal_flops`` allow below is the pinned carve-out so
//! Rust IEEE-754 rounding matches Python bit-for-bit.
#![allow(clippy::suboptimal_flops)]

use std::collections::HashMap;
use std::f64::consts::PI;

use serde::Serialize;

use crate::geometry::e5_planar::fsum;
use crate::geometry::mesh::{MeshStats, edge_key};

/// Maximum number of overlapping component AABB pairs evaluated during
/// multi-shell resolution before failing closed.
const MAX_OVERLAPPING_SHELL_PAIRS: usize = 4_096;

/// Maximum combined broad-phase, triangle-pair intersection, and solid-angle
/// winding evaluations allowed during a single multi-shell resolution call.
const MAX_MULTI_SHELL_WORK: usize = 2_000_000;

/// Machine-readable reason emitted when a multi-shell mesh exceeds its
/// broad-phase or pairwise work budget.
const SHELL_COMPLEXITY_REASON: &str = "shell-complexity-limit";

/// Additive geometric mass properties block emitted on the WASM decode result.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct MassProperties {
    /// Total triangle surface area in file length units squared.
    pub surface_area: f64,
    /// Enclosed solid volume in file length units cubed (``None`` when invalid).
    pub volume: Option<f64>,
    /// Volume-weighted center of gravity ``[x, y, z]`` (``None`` when invalid).
    pub centroid: Option<[f64; 3]>,
    /// True iff the mesh is a non-empty closed, oriented, manifold solid with
    /// unambiguous shell nesting and finite positive volume.
    pub volume_valid: bool,
    /// Short machine-readable reason when ``volume_valid`` is false.
    pub volume_invalid_reason: Option<String>,
}

#[inline]
fn normalize_zero(v: f64) -> f64 {
    if v == 0.0 { 0.0 } else { v }
}

fn invalid_mass_properties(surface_area: f64, reason: &'static str) -> MassProperties {
    MassProperties {
        surface_area,
        volume: None,
        centroid: None,
        volume_valid: false,
        volume_invalid_reason: Some(reason.to_string()),
    }
}

fn uf_find(parent: &mut [usize], mut x: usize) -> usize {
    while parent[x] != x {
        parent[x] = parent[parent[x]];
        x = parent[x];
    }
    x
}

fn uf_union(parent: &mut [usize], a: usize, b: usize) {
    let ra = uf_find(parent, a);
    let rb = uf_find(parent, b);
    if ra != rb {
        if ra < rb {
            parent[rb] = ra;
        } else {
            parent[ra] = rb;
        }
    }
}

/// Decompose ``triangles`` into edge-connected components in deterministic
/// first-appearance order.
fn connected_components(triangles: &[(u32, u32, u32)]) -> Vec<Vec<usize>> {
    let n = triangles.len();
    let mut parent: Vec<usize> = (0..n).collect();
    let mut edge_first_tri: HashMap<(u32, u32), usize> = HashMap::with_capacity(n * 3 / 2);

    for (idx, &(a, b, c)) in triangles.iter().enumerate() {
        for key in [edge_key(a, b), edge_key(b, c), edge_key(c, a)] {
            if let Some(&prev) = edge_first_tri.get(&key) {
                uf_union(&mut parent, idx, prev);
            } else {
                edge_first_tri.insert(key, idx);
            }
        }
    }

    let mut root_to_comp: HashMap<usize, usize> = HashMap::new();
    let mut components: Vec<Vec<usize>> = Vec::new();
    for idx in 0..n {
        let root = uf_find(&mut parent, idx);
        let comp_idx = match root_to_comp.get(&root) {
            Some(&c) => c,
            None => {
                let c = components.len();
                root_to_comp.insert(root, c);
                components.push(Vec::new());
                c
            }
        };
        components[comp_idx].push(idx);
    }
    components
}

struct ComponentData {
    tri_indices: Vec<usize>,
    abs_vol: f64,
    pos_mx: f64,
    pos_my: f64,
    pos_mz: f64,
    min: [f64; 3],
    max: [f64; 3],
    probe_points: Vec<[f64; 3]>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum PointClass {
    Inside,
    Outside,
    Boundary,
    BudgetExceeded,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum IntersectOutcome {
    Disjoint,
    Intersecting,
    BudgetExceeded,
}

/// 1D sweep-and-prune broad phase over component AABBs sorted along their
/// widest-spread axis. Returns all unordered pairs ``(a, b)`` with ``a < b``
/// whose 3D AABBs overlap, failing closed if either the pair cap or work
/// budget is exceeded.
fn find_overlapping_component_pairs(
    comp_data: &[ComponentData],
    work_used: &mut usize,
) -> Result<Vec<(usize, usize)>, ()> {
    let k = comp_data.len();
    let mut g_min = [f64::INFINITY; 3];
    let mut g_max = [f64::NEG_INFINITY; 3];
    for comp in comp_data {
        for d in 0..3 {
            if comp.min[d] < g_min[d] {
                g_min[d] = comp.min[d];
            }
            if comp.max[d] > g_max[d] {
                g_max[d] = comp.max[d];
            }
        }
    }
    let spread = [
        g_max[0] - g_min[0],
        g_max[1] - g_min[1],
        g_max[2] - g_min[2],
    ];
    let axis = if spread[0] >= spread[1] && spread[0] >= spread[2] {
        0
    } else if spread[1] >= spread[0] && spread[1] >= spread[2] {
        1
    } else {
        2
    };

    let mut order: Vec<usize> = (0..k).collect();
    order.sort_by(|&a, &b| {
        comp_data[a].min[axis]
            .total_cmp(&comp_data[b].min[axis])
            .then_with(|| comp_data[a].max[axis].total_cmp(&comp_data[b].max[axis]))
            .then_with(|| a.cmp(&b))
    });

    let mut active: Vec<usize> = Vec::new();
    let mut pairs: Vec<(usize, usize)> = Vec::new();

    for idx in order {
        let cur_min = comp_data[idx].min;
        let cur_max = comp_data[idx].max;
        active.retain(|&prev| comp_data[prev].max[axis] >= cur_min[axis]);
        for &prev in &active {
            *work_used += 1;
            if *work_used > MAX_MULTI_SHELL_WORK {
                return Err(());
            }
            if aabbs_overlap(comp_data[prev].min, comp_data[prev].max, cur_min, cur_max) {
                if pairs.len() >= MAX_OVERLAPPING_SHELL_PAIRS {
                    return Err(());
                }
                let pair = if prev < idx { (prev, idx) } else { (idx, prev) };
                pairs.push(pair);
            }
        }
        active.push(idx);
    }

    Ok(pairs)
}

fn aabbs_overlap(a_min: [f64; 3], a_max: [f64; 3], b_min: [f64; 3], b_max: [f64; 3]) -> bool {
    a_min[0] <= b_max[0]
        && b_min[0] <= a_max[0]
        && a_min[1] <= b_max[1]
        && b_min[1] <= a_max[1]
        && a_min[2] <= b_max[2]
        && b_min[2] <= a_max[2]
}

fn aabb_contained_in(
    inner_min: [f64; 3],
    inner_max: [f64; 3],
    outer_min: [f64; 3],
    outer_max: [f64; 3],
) -> bool {
    inner_min[0] >= outer_min[0]
        && inner_max[0] <= outer_max[0]
        && inner_min[1] >= outer_min[1]
        && inner_max[1] <= outer_max[1]
        && inner_min[2] >= outer_min[2]
        && inner_max[2] <= outer_max[2]
}

#[inline]
fn sub3(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

#[inline]
fn dot3(a: [f64; 3], b: [f64; 3]) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

#[inline]
fn cross3(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}

#[inline]
fn norm3(a: [f64; 3]) -> f64 {
    dot3(a, a).sqrt()
}

#[inline]
fn cross2(a: [f64; 2], b: [f64; 2], c: [f64; 2]) -> f64 {
    (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
}

fn point_on_segment_2d(
    a: [f64; 2],
    b: [f64; 2],
    p: [f64; 2],
    tol_dist: f64,
    tol_area: f64,
) -> bool {
    if cross2(a, b, p).abs() > tol_area {
        return false;
    }
    p[0] >= a[0].min(b[0]) - tol_dist
        && p[0] <= a[0].max(b[0]) + tol_dist
        && p[1] >= a[1].min(b[1]) - tol_dist
        && p[1] <= a[1].max(b[1]) + tol_dist
}

fn point_in_triangle_2d(p: [f64; 2], tri: [[f64; 2]; 3], tol_dist: f64, tol_area: f64) -> bool {
    let area2 = cross2(tri[0], tri[1], tri[2]).abs();
    if area2 <= tol_area {
        return point_on_segment_2d(tri[0], tri[1], p, tol_dist, tol_area)
            || point_on_segment_2d(tri[1], tri[2], p, tol_dist, tol_area)
            || point_on_segment_2d(tri[2], tri[0], p, tol_dist, tol_area);
    }
    let c0 = cross2(tri[0], tri[1], p);
    let c1 = cross2(tri[1], tri[2], p);
    let c2 = cross2(tri[2], tri[0], p);
    let has_neg = c0 < -tol_area || c1 < -tol_area || c2 < -tol_area;
    let has_pos = c0 > tol_area || c1 > tol_area || c2 > tol_area;
    !(has_neg && has_pos)
}

fn segments_intersect_2d(
    p1: [f64; 2],
    p2: [f64; 2],
    q1: [f64; 2],
    q2: [f64; 2],
    tol_dist: f64,
    tol_area: f64,
) -> bool {
    let o1 = cross2(p1, p2, q1);
    let o2 = cross2(p1, p2, q2);
    let o3 = cross2(q1, q2, p1);
    let o4 = cross2(q1, q2, p2);

    if ((o1 > tol_area && o2 < -tol_area) || (o1 < -tol_area && o2 > tol_area))
        && ((o3 > tol_area && o4 < -tol_area) || (o3 < -tol_area && o4 > tol_area))
    {
        return true;
    }
    if o1.abs() <= tol_area && point_on_segment_2d(p1, p2, q1, tol_dist, tol_area) {
        return true;
    }
    if o2.abs() <= tol_area && point_on_segment_2d(p1, p2, q2, tol_dist, tol_area) {
        return true;
    }
    if o3.abs() <= tol_area && point_on_segment_2d(q1, q2, p1, tol_dist, tol_area) {
        return true;
    }
    if o4.abs() <= tol_area && point_on_segment_2d(q1, q2, p2, tol_dist, tol_area) {
        return true;
    }
    false
}

fn triangles_intersect_2d(
    p: [[f64; 2]; 3],
    q: [[f64; 2]; 3],
    tol_dist: f64,
    tol_area: f64,
) -> bool {
    for pt in p {
        if point_in_triangle_2d(pt, q, tol_dist, tol_area) {
            return true;
        }
    }
    for qt in q {
        if point_in_triangle_2d(qt, p, tol_dist, tol_area) {
            return true;
        }
    }
    let edges = [(0, 1), (1, 2), (2, 0)];
    for (i0, i1) in edges {
        for (j0, j1) in edges {
            if segments_intersect_2d(p[i0], p[i1], q[j0], q[j1], tol_dist, tol_area) {
                return true;
            }
        }
    }
    false
}

fn plane_line_interval(verts: [[f64; 3]; 3], dists: [f64; 3], axis: usize) -> Option<(f64, f64)> {
    let mut t_min = f64::INFINITY;
    let mut t_max = f64::NEG_INFINITY;
    for (i, j) in [(0, 1), (1, 2), (2, 0)] {
        let di = dists[i];
        let dj = dists[j];
        if di == 0.0 {
            let p = verts[i][axis];
            t_min = t_min.min(p);
            t_max = t_max.max(p);
        }
        if dj == 0.0 {
            let p = verts[j][axis];
            t_min = t_min.min(p);
            t_max = t_max.max(p);
        }
        if (di > 0.0 && dj < 0.0) || (di < 0.0 && dj > 0.0) {
            let alpha = di / (di - dj);
            let p = verts[i][axis] + alpha * (verts[j][axis] - verts[i][axis]);
            t_min = t_min.min(p);
            t_max = t_max.max(p);
        }
    }
    if t_min <= t_max {
        Some((t_min, t_max))
    } else {
        None
    }
}

/// Returns true iff closed 3D triangles ``a`` and ``b`` intersect or touch.
fn triangles_intersect_3d(a: [[f64; 3]; 3], b: [[f64; 3]; 3]) -> bool {
    const EPS: f64 = 1e-12;
    let mut scale = 1.0_f64;
    for v in a.iter().chain(b.iter()) {
        scale = scale.max(v[0].abs()).max(v[1].abs()).max(v[2].abs());
    }

    let n1 = cross3(sub3(a[1], a[0]), sub3(a[2], a[0]));
    let n1_len = norm3(n1);
    let n2 = cross3(sub3(b[1], b[0]), sub3(b[2], b[0]));
    let n2_len = norm3(n2);
    if n1_len <= EPS * scale * scale || n2_len <= EPS * scale * scale {
        // Conservatively treat degenerate overlapping triangles as ambiguous.
        return true;
    }

    let tol1 = EPS * n1_len * scale;
    let s2 = [0, 1, 2].map(|k| {
        let d = dot3(n1, sub3(b[k], a[0]));
        if d.abs() <= tol1 { 0.0 } else { d }
    });
    if (s2[0] > 0.0 && s2[1] > 0.0 && s2[2] > 0.0) || (s2[0] < 0.0 && s2[1] < 0.0 && s2[2] < 0.0) {
        return false;
    }

    let tol2 = EPS * n2_len * scale;
    let s1 = [0, 1, 2].map(|k| {
        let d = dot3(n2, sub3(a[k], b[0]));
        if d.abs() <= tol2 { 0.0 } else { d }
    });
    if (s1[0] > 0.0 && s1[1] > 0.0 && s1[2] > 0.0) || (s1[0] < 0.0 && s1[1] < 0.0 && s1[2] < 0.0) {
        return false;
    }

    let dir = cross3(n1, n2);
    let dir_len = norm3(dir);
    let coplanar = (s2[0] == 0.0 && s2[1] == 0.0 && s2[2] == 0.0)
        || (s1[0] == 0.0 && s1[1] == 0.0 && s1[2] == 0.0)
        || dir_len <= EPS * n1_len * n2_len;
    if coplanar {
        let ax = n1[0].abs();
        let ay = n1[1].abs();
        let az = n1[2].abs();
        let (u, v) = if ax >= ay && ax >= az {
            (1, 2)
        } else if ay >= ax && ay >= az {
            (0, 2)
        } else {
            (0, 1)
        };
        let p2 = [[a[0][u], a[0][v]], [a[1][u], a[1][v]], [a[2][u], a[2][v]]];
        let q2 = [[b[0][u], b[0][v]], [b[1][u], b[1][v]], [b[2][u], b[2][v]]];
        return triangles_intersect_2d(p2, q2, EPS * scale, EPS * scale * scale);
    }

    let dx = dir[0].abs();
    let dy = dir[1].abs();
    let dz = dir[2].abs();
    let axis = if dx >= dy && dx >= dz {
        0
    } else if dy >= dx && dy >= dz {
        1
    } else {
        2
    };

    let Some((t1_min, t1_max)) = plane_line_interval(a, s1, axis) else {
        return false;
    };
    let Some((t2_min, t2_max)) = plane_line_interval(b, s2, axis) else {
        return false;
    };
    let tol_t = EPS * scale;
    t1_min <= t2_max + tol_t && t2_min <= t1_max + tol_t
}

#[derive(Clone, Copy)]
struct TriBox {
    tri_idx: usize,
    is_b: bool,
    min: [f64; 3],
    max: [f64; 3],
}

fn tri_aabb(
    tri_idx: usize,
    vertices: &[(f64, f64, f64)],
    triangles: &[(u32, u32, u32)],
) -> ([f64; 3], [f64; 3]) {
    let (ia, ib, ic) = triangles[tri_idx];
    let (ax, ay, az) = vertices[ia as usize];
    let (bx, by, bz) = vertices[ib as usize];
    let (cx, cy, cz) = vertices[ic as usize];
    (
        [ax.min(bx).min(cx), ay.min(by).min(cy), az.min(bz).min(cz)],
        [ax.max(bx).max(cx), ay.max(by).max(cy), az.max(bz).max(cz)],
    )
}

fn tri_verts(
    tri_idx: usize,
    vertices: &[(f64, f64, f64)],
    triangles: &[(u32, u32, u32)],
) -> [[f64; 3]; 3] {
    let (ia, ib, ic) = triangles[tri_idx];
    let (ax, ay, az) = vertices[ia as usize];
    let (bx, by, bz) = vertices[ib as usize];
    let (cx, cy, cz) = vertices[ic as usize];
    [[ax, ay, az], [bx, by, bz], [cx, cy, cz]]
}

/// Tests whether any triangle in ``comp_a`` intersects or touches any triangle
/// in ``comp_b`` using AABB pre-filtering and a 1D sweep-and-prune pass,
/// enforcing ``MAX_MULTI_SHELL_WORK``.
fn components_intersect(
    comp_a: &ComponentData,
    comp_b: &ComponentData,
    vertices: &[(f64, f64, f64)],
    triangles: &[(u32, u32, u32)],
    work_used: &mut usize,
) -> IntersectOutcome {
    let mut events: Vec<TriBox> = Vec::new();
    let mut count_a = 0usize;
    let mut count_b = 0usize;

    for &tri_idx in &comp_a.tri_indices {
        *work_used += 1;
        if *work_used > MAX_MULTI_SHELL_WORK {
            return IntersectOutcome::BudgetExceeded;
        }
        let (tmin, tmax) = tri_aabb(tri_idx, vertices, triangles);
        if aabbs_overlap(tmin, tmax, comp_b.min, comp_b.max) {
            events.push(TriBox {
                tri_idx,
                is_b: false,
                min: tmin,
                max: tmax,
            });
            count_a += 1;
        }
    }
    if count_a == 0 {
        return IntersectOutcome::Disjoint;
    }

    for &tri_idx in &comp_b.tri_indices {
        *work_used += 1;
        if *work_used > MAX_MULTI_SHELL_WORK {
            return IntersectOutcome::BudgetExceeded;
        }
        let (tmin, tmax) = tri_aabb(tri_idx, vertices, triangles);
        if aabbs_overlap(tmin, tmax, comp_a.min, comp_a.max) {
            events.push(TriBox {
                tri_idx,
                is_b: true,
                min: tmin,
                max: tmax,
            });
            count_b += 1;
        }
    }
    if count_b == 0 {
        return IntersectOutcome::Disjoint;
    }

    let ov_ext = [
        (comp_a.max[0].min(comp_b.max[0]) - comp_a.min[0].max(comp_b.min[0])).max(0.0),
        (comp_a.max[1].min(comp_b.max[1]) - comp_a.min[1].max(comp_b.min[1])).max(0.0),
        (comp_a.max[2].min(comp_b.max[2]) - comp_a.min[2].max(comp_b.min[2])).max(0.0),
    ];
    let axis = if ov_ext[0] >= ov_ext[1] && ov_ext[0] >= ov_ext[2] {
        0
    } else if ov_ext[1] >= ov_ext[0] && ov_ext[1] >= ov_ext[2] {
        1
    } else {
        2
    };

    events.sort_by(|x, y| {
        x.min[axis]
            .total_cmp(&y.min[axis])
            .then_with(|| x.is_b.cmp(&y.is_b))
            .then_with(|| x.tri_idx.cmp(&y.tri_idx))
    });

    let mut active_a: Vec<TriBox> = Vec::new();
    let mut active_b: Vec<TriBox> = Vec::new();

    for ev in events {
        if !ev.is_b {
            active_b.retain(|b| b.max[axis] >= ev.min[axis]);
            let va = tri_verts(ev.tri_idx, vertices, triangles);
            for b in &active_b {
                *work_used += 1;
                if *work_used > MAX_MULTI_SHELL_WORK {
                    return IntersectOutcome::BudgetExceeded;
                }
                if aabbs_overlap(ev.min, ev.max, b.min, b.max)
                    && triangles_intersect_3d(va, tri_verts(b.tri_idx, vertices, triangles))
                {
                    return IntersectOutcome::Intersecting;
                }
            }
            active_a.push(ev);
        } else {
            active_a.retain(|a| a.max[axis] >= ev.min[axis]);
            let vb = tri_verts(ev.tri_idx, vertices, triangles);
            for a in &active_a {
                *work_used += 1;
                if *work_used > MAX_MULTI_SHELL_WORK {
                    return IntersectOutcome::BudgetExceeded;
                }
                if aabbs_overlap(a.min, a.max, ev.min, ev.max)
                    && triangles_intersect_3d(tri_verts(a.tri_idx, vertices, triangles), vb)
                {
                    return IntersectOutcome::Intersecting;
                }
            }
            active_b.push(ev);
        }
    }

    IntersectOutcome::Disjoint
}

/// Exact Van Oosterom–Strackee solid-angle winding number classification of
/// point ``p`` against closed oriented component ``comp``, enforcing
/// ``MAX_MULTI_SHELL_WORK``.
fn classify_point_in_component(
    p: [f64; 3],
    vertices: &[(f64, f64, f64)],
    triangles: &[(u32, u32, u32)],
    comp: &ComponentData,
    work_used: &mut usize,
) -> PointClass {
    if p[0] < comp.min[0]
        || p[0] > comp.max[0]
        || p[1] < comp.min[1]
        || p[1] > comp.max[1]
        || p[2] < comp.min[2]
        || p[2] > comp.max[2]
    {
        return PointClass::Outside;
    }

    let mut omega_terms: Vec<f64> = Vec::with_capacity(comp.tri_indices.len());
    for &tri_idx in &comp.tri_indices {
        *work_used += 1;
        if *work_used > MAX_MULTI_SHELL_WORK {
            return PointClass::BudgetExceeded;
        }
        let (ia, ib, ic) = triangles[tri_idx];
        let (vax, vay, vaz) = vertices[ia as usize];
        let (vbx, vby, vbz) = vertices[ib as usize];
        let (vcx, vcy, vcz) = vertices[ic as usize];

        let ax = vax - p[0];
        let ay = vay - p[1];
        let az = vaz - p[2];
        let bx = vbx - p[0];
        let by = vby - p[1];
        let bz = vbz - p[2];
        let cx = vcx - p[0];
        let cy = vcy - p[1];
        let cz = vcz - p[2];

        let ra = (ax * ax + ay * ay + az * az).sqrt();
        let rb = (bx * bx + by * by + bz * bz).sqrt();
        let rc = (cx * cx + cy * cy + cz * cz).sqrt();
        if ra == 0.0 || rb == 0.0 || rc == 0.0 {
            return PointClass::Boundary;
        }

        let num = ax * (by * cz - bz * cy) + ay * (bz * cx - bx * cz) + az * (bx * cy - by * cx);
        let ab = ax * bx + ay * by + az * bz;
        let bc = bx * cx + by * cy + bz * cz;
        let ca = cx * ax + cy * ay + cz * az;
        let denom = ra * rb * rc + ab * rc + bc * ra + ca * rb;

        if num.abs() <= 1e-12 * ra * rb * rc && denom <= 0.0 {
            return PointClass::Boundary;
        }
        omega_terms.push(2.0 * num.atan2(denom));
    }

    let winding = fsum(&omega_terms) / (4.0 * PI);
    if !winding.is_finite() {
        return PointClass::Boundary;
    }
    let aw = winding.abs();
    if aw < 1e-3 {
        PointClass::Outside
    } else if (aw - 1.0).abs() < 1e-3 {
        PointClass::Inside
    } else {
        PointClass::Boundary
    }
}

/// Computes exact ``f64`` surface area, per-component signed-tetrahedron
/// volume, and volume-weighted centroid over ``vertices`` and ``triangles``,
/// guarded by topological invariants from ``stats`` (computed via ``mesh_stats``).
pub fn compute_mass_properties(
    vertices: &[(f64, f64, f64)],
    triangles: &[(u32, u32, u32)],
    stats: &MeshStats,
) -> MassProperties {
    compute_mass_properties_from_flags(
        vertices,
        triangles,
        stats.manifold,
        stats.closed,
        stats.oriented,
    )
}

/// Computes mass properties directly from the mesh topological flags.
pub fn compute_mass_properties_from_flags(
    vertices: &[(f64, f64, f64)],
    triangles: &[(u32, u32, u32)],
    manifold: bool,
    closed: bool,
    oriented: bool,
) -> MassProperties {
    let mut area_terms: Vec<f64> = Vec::with_capacity(triangles.len());
    for &(a, b, c) in triangles {
        let Some(&(ax, ay, az)) = vertices.get(a as usize) else {
            continue;
        };
        let Some(&(bx, by, bz)) = vertices.get(b as usize) else {
            continue;
        };
        let Some(&(cx, cy, cz)) = vertices.get(c as usize) else {
            continue;
        };
        let ux = bx - ax;
        let uy = by - ay;
        let uz = bz - az;
        let vx = cx - ax;
        let vy = cy - ay;
        let vz = cz - az;
        let nx = uy * vz - uz * vy;
        let ny = uz * vx - ux * vz;
        let nz = ux * vy - uy * vx;
        let area = 0.5 * (nx * nx + ny * ny + nz * nz).sqrt();
        if area.is_finite() {
            area_terms.push(area);
        }
    }
    let raw_area = fsum(&area_terms);
    let surface_area = if raw_area.is_finite() {
        normalize_zero(raw_area)
    } else {
        0.0
    };

    let invalid_reason: Option<&'static str> = if triangles.is_empty() {
        Some("empty-mesh")
    } else if !manifold {
        Some("not-manifold")
    } else if !closed {
        Some("open-shell")
    } else if !oriented {
        Some("not-oriented")
    } else {
        None
    };

    if let Some(reason) = invalid_reason {
        return invalid_mass_properties(surface_area, reason);
    }

    let raw_components = connected_components(triangles);
    let mut comp_data: Vec<ComponentData> = Vec::with_capacity(raw_components.len());

    for tri_indices in raw_components {
        let mut vol_terms: Vec<f64> = Vec::with_capacity(tri_indices.len());
        let mut cx_terms: Vec<f64> = Vec::with_capacity(tri_indices.len());
        let mut cy_terms: Vec<f64> = Vec::with_capacity(tri_indices.len());
        let mut cz_terms: Vec<f64> = Vec::with_capacity(tri_indices.len());

        let mut min = [f64::INFINITY; 3];
        let mut max = [f64::NEG_INFINITY; 3];
        let mut extremal_tris = [tri_indices[0]; 6];

        for &tri_idx in &tri_indices {
            let (a, b, c) = triangles[tri_idx];
            let (Some(&(ax, ay, az)), Some(&(bx, by, bz)), Some(&(cx, cy, cz))) = (
                vertices.get(a as usize),
                vertices.get(b as usize),
                vertices.get(c as usize),
            ) else {
                return invalid_mass_properties(surface_area, "nonfinite-geometry");
            };
            if !(ax.is_finite()
                && ay.is_finite()
                && az.is_finite()
                && bx.is_finite()
                && by.is_finite()
                && bz.is_finite()
                && cx.is_finite()
                && cy.is_finite()
                && cz.is_finite())
            {
                return invalid_mass_properties(surface_area, "nonfinite-geometry");
            }

            for &(px, py, pz) in &[(ax, ay, az), (bx, by, bz), (cx, cy, cz)] {
                if px < min[0] {
                    min[0] = px;
                    extremal_tris[0] = tri_idx;
                }
                if px > max[0] {
                    max[0] = px;
                    extremal_tris[1] = tri_idx;
                }
                if py < min[1] {
                    min[1] = py;
                    extremal_tris[2] = tri_idx;
                }
                if py > max[1] {
                    max[1] = py;
                    extremal_tris[3] = tri_idx;
                }
                if pz < min[2] {
                    min[2] = pz;
                    extremal_tris[4] = tri_idx;
                }
                if pz > max[2] {
                    max[2] = pz;
                    extremal_tris[5] = tri_idx;
                }
            }

            let v6 = ax * (by * cz - bz * cy) + ay * (bz * cx - bx * cz) + az * (bx * cy - by * cx);
            let v = v6 / 6.0;
            vol_terms.push(v);
            cx_terms.push(v * (ax + bx + cx) / 4.0);
            cy_terms.push(v * (ay + by + cy) / 4.0);
            cz_terms.push(v * (az + bz + cz) / 4.0);
        }

        let signed_vol = fsum(&vol_terms);
        let mx_sum = fsum(&cx_terms);
        let my_sum = fsum(&cy_terms);
        let mz_sum = fsum(&cz_terms);
        if !signed_vol.is_finite()
            || !mx_sum.is_finite()
            || !my_sum.is_finite()
            || !mz_sum.is_finite()
        {
            return invalid_mass_properties(surface_area, "nonfinite-geometry");
        }
        if signed_vol == 0.0 {
            return invalid_mass_properties(surface_area, "zero-volume");
        }

        let orient_sign = if signed_vol > 0.0 { 1.0 } else { -1.0 };
        let mut unique_probe_tris: Vec<usize> = Vec::with_capacity(7);
        unique_probe_tris.push(tri_indices[0]);
        for t_idx in extremal_tris {
            if !unique_probe_tris.contains(&t_idx) {
                unique_probe_tris.push(t_idx);
            }
        }
        let mut probe_points: Vec<[f64; 3]> = Vec::with_capacity(unique_probe_tris.len());
        for t_idx in unique_probe_tris {
            let (a, b, c) = triangles[t_idx];
            let (ax, ay, az) = vertices[a as usize];
            let (bx, by, bz) = vertices[b as usize];
            let (cx, cy, cz) = vertices[c as usize];
            probe_points.push([
                (ax + bx + cx) / 3.0,
                (ay + by + cy) / 3.0,
                (az + bz + cz) / 3.0,
            ]);
        }

        comp_data.push(ComponentData {
            tri_indices,
            abs_vol: signed_vol.abs(),
            pos_mx: orient_sign * mx_sum,
            pos_my: orient_sign * my_sum,
            pos_mz: orient_sign * mz_sum,
            min: [
                normalize_zero(min[0]),
                normalize_zero(min[1]),
                normalize_zero(min[2]),
            ],
            max: [
                normalize_zero(max[0]),
                normalize_zero(max[1]),
                normalize_zero(max[2]),
            ],
            probe_points,
        });
    }

    if comp_data.len() == 1 {
        let c = &comp_data[0];
        let mx = c.pos_mx / c.abs_vol;
        let my = c.pos_my / c.abs_vol;
        let mz = c.pos_mz / c.abs_vol;
        if !mx.is_finite() || !my.is_finite() || !mz.is_finite() {
            return invalid_mass_properties(surface_area, "nonfinite-geometry");
        }
        return MassProperties {
            surface_area,
            volume: Some(normalize_zero(c.abs_vol)),
            centroid: Some([normalize_zero(mx), normalize_zero(my), normalize_zero(mz)]),
            volume_valid: true,
            volume_invalid_reason: None,
        };
    }

    let k = comp_data.len();
    let mut work_used = 0usize;
    let Ok(overlapping_pairs) = find_overlapping_component_pairs(&comp_data, &mut work_used) else {
        return invalid_mass_properties(surface_area, SHELL_COMPLEXITY_REASON);
    };

    // First prove every pair of components with overlapping AABBs has disjoint
    // surfaces; any triangle intersection or touch makes the multi-shell
    // volume ambiguous.
    for &(a, b) in &overlapping_pairs {
        match components_intersect(
            &comp_data[a],
            &comp_data[b],
            vertices,
            triangles,
            &mut work_used,
        ) {
            IntersectOutcome::Disjoint => {}
            IntersectOutcome::Intersecting => {
                return invalid_mass_properties(surface_area, "ambiguous-shells");
            }
            IntersectOutcome::BudgetExceeded => {
                return invalid_mass_properties(surface_area, SHELL_COMPLEXITY_REASON);
            }
        }
    }

    // Track per-component nesting depth directly in O(k) memory. Checking
    // containment only when abs_vol(inner) < abs_vol(outer) and AABB(inner) is
    // contained in AABB(outer) halves winding checks and prevents mutual
    // containment by construction.
    let mut depth = vec![0usize; k];
    for &(a, b) in &overlapping_pairs {
        let (inner, outer) = if comp_data[a].abs_vol < comp_data[b].abs_vol
            && aabb_contained_in(
                comp_data[a].min,
                comp_data[a].max,
                comp_data[b].min,
                comp_data[b].max,
            ) {
            (a, b)
        } else if comp_data[b].abs_vol < comp_data[a].abs_vol
            && aabb_contained_in(
                comp_data[b].min,
                comp_data[b].max,
                comp_data[a].min,
                comp_data[a].max,
            )
        {
            (b, a)
        } else {
            continue;
        };

        let mut saw_inside = false;
        let mut saw_outside = false;
        for &p in &comp_data[inner].probe_points {
            match classify_point_in_component(
                p,
                vertices,
                triangles,
                &comp_data[outer],
                &mut work_used,
            ) {
                PointClass::Inside => saw_inside = true,
                PointClass::Outside => saw_outside = true,
                PointClass::Boundary => {
                    return invalid_mass_properties(surface_area, "ambiguous-shells");
                }
                PointClass::BudgetExceeded => {
                    return invalid_mass_properties(surface_area, SHELL_COMPLEXITY_REASON);
                }
            }
        }
        if saw_inside && saw_outside {
            return invalid_mass_properties(surface_area, "ambiguous-shells");
        }
        if saw_inside {
            depth[inner] += 1;
        }
    }

    let mut total_vol_terms: Vec<f64> = Vec::with_capacity(k);
    let mut total_mx_terms: Vec<f64> = Vec::with_capacity(k);
    let mut total_my_terms: Vec<f64> = Vec::with_capacity(k);
    let mut total_mz_terms: Vec<f64> = Vec::with_capacity(k);

    for (i, comp) in comp_data.iter().enumerate() {
        let nest_sign = if depth[i].is_multiple_of(2) {
            1.0
        } else {
            -1.0
        };
        total_vol_terms.push(nest_sign * comp.abs_vol);
        total_mx_terms.push(nest_sign * comp.pos_mx);
        total_my_terms.push(nest_sign * comp.pos_my);
        total_mz_terms.push(nest_sign * comp.pos_mz);
    }

    let total_vol = fsum(&total_vol_terms);
    if !total_vol.is_finite() || total_vol <= 0.0 {
        return invalid_mass_properties(surface_area, "ambiguous-shells");
    }

    let mx = fsum(&total_mx_terms) / total_vol;
    let my = fsum(&total_my_terms) / total_vol;
    let mz = fsum(&total_mz_terms) / total_vol;
    if !mx.is_finite() || !my.is_finite() || !mz.is_finite() {
        return invalid_mass_properties(surface_area, "nonfinite-geometry");
    }

    MassProperties {
        surface_area,
        volume: Some(normalize_zero(total_vol)),
        centroid: Some([normalize_zero(mx), normalize_zero(my), normalize_zero(mz)]),
        volume_valid: true,
        volume_invalid_reason: None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::geometry::mesh::mesh_stats;

    type TestMesh = (Vec<(f64, f64, f64)>, Vec<(u32, u32, u32)>);

    fn box_mesh(x0: f64, y0: f64, z0: f64, x1: f64, y1: f64, z1: f64) -> TestMesh {
        let vertices = vec![
            (x0, y0, z0), // 0
            (x1, y0, z0), // 1
            (x1, y1, z0), // 2
            (x0, y1, z0), // 3
            (x0, y0, z1), // 4
            (x1, y0, z1), // 5
            (x1, y1, z1), // 6
            (x0, y1, z1), // 7
        ];
        // Outward-facing CCW triangles for all 6 faces
        let triangles = vec![
            (0, 2, 1),
            (0, 3, 2), // -Z
            (4, 5, 6),
            (4, 6, 7), // +Z
            (0, 1, 5),
            (0, 5, 4), // -Y
            (3, 7, 6),
            (3, 6, 2), // +Y
            (0, 4, 7),
            (0, 7, 3), // -X
            (1, 2, 6),
            (1, 6, 5), // +X
        ];
        (vertices, triangles)
    }

    #[test]
    fn unit_cube_exact_properties() {
        let (v, t) = box_mesh(0.0, 0.0, 0.0, 1.0, 1.0, 1.0);
        let stats = mesh_stats(&t);
        let props = compute_mass_properties(&v, &t, &stats);
        assert!(props.volume_valid);
        assert_eq!(props.volume_invalid_reason, None);
        assert!((props.surface_area - 6.0).abs() < 1e-12);
        assert!((props.volume.unwrap() - 1.0).abs() < 1e-12);
        let c = props.centroid.unwrap();
        assert!((c[0] - 0.5).abs() < 1e-12);
        assert!((c[1] - 0.5).abs() < 1e-12);
        assert!((c[2] - 0.5).abs() < 1e-12);
    }

    #[test]
    fn shifted_box_exact_properties() {
        let (v, t) = box_mesh(10.0, -20.0, 5.0, 30.0, 80.0, 65.0);
        // Dimensions: 20 x 100 x 60
        // Area = 2 * (20*100 + 100*60 + 60*20) = 2 * (2000 + 6000 + 1200) = 18400
        // Volume = 20 * 100 * 60 = 120000
        // Centroid = (20, 30, 35)
        let stats = mesh_stats(&t);
        let props = compute_mass_properties(&v, &t, &stats);
        assert!(props.volume_valid);
        assert!((props.surface_area - 18_400.0).abs() < 1e-9);
        assert!((props.volume.unwrap() - 120_000.0).abs() < 1e-9);
        let c = props.centroid.unwrap();
        assert!((c[0] - 20.0).abs() < 1e-9);
        assert!((c[1] - 30.0).abs() < 1e-9);
        assert!((c[2] - 35.0).abs() < 1e-9);
    }

    #[test]
    fn tetrahedron_exact_properties() {
        // Right tetrahedron with legs 3, 4, 5 along X, Y, Z
        let v = vec![
            (0.0, 0.0, 0.0),
            (3.0, 0.0, 0.0),
            (0.0, 4.0, 0.0),
            (0.0, 0.0, 5.0),
        ];
        // Outward CCW faces
        let t = vec![(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)];
        let stats = mesh_stats(&t);
        let props = compute_mass_properties(&v, &t, &stats);
        assert!(props.volume_valid);
        // Volume = (3 * 4 * 5) / 6 = 10
        assert!((props.volume.unwrap() - 10.0).abs() < 1e-12);
        // Centroid = average of the 4 vertices = (3/4, 4/4, 5/4) = (0.75, 1.0, 1.25)
        let c = props.centroid.unwrap();
        assert!((c[0] - 0.75).abs() < 1e-12);
        assert!((c[1] - 1.0).abs() < 1e-12);
        assert!((c[2] - 1.25).abs() < 1e-12);
        // Surface area = 6 + 7.5 + 10 + 0.5 * sqrt(20^2 + 15^2 + 12^2)
        let expected_area = 6.0 + 7.5 + 10.0 + 0.5 * (400.0_f64 + 225.0 + 144.0).sqrt();
        assert!((props.surface_area - expected_area).abs() < 1e-12);
    }

    #[test]
    fn inward_wound_closed_cube_reports_positive_volume_and_exact_centroid() {
        let (v, mut t) = box_mesh(1.0, 2.0, 3.0, 3.0, 6.0, 9.0);
        for tri in &mut t {
            *tri = (tri.0, tri.2, tri.1);
        }
        let stats = mesh_stats(&t);
        let props = compute_mass_properties(&v, &t, &stats);
        assert!(props.volume_valid);
        assert!((props.volume.unwrap() - 48.0).abs() < 1e-12);
        let c = props.centroid.unwrap();
        assert!((c[0] - 2.0).abs() < 1e-12);
        assert!((c[1] - 4.0).abs() < 1e-12);
        assert!((c[2] - 6.0).abs() < 1e-12);
    }

    #[test]
    fn open_shell_marks_volume_invalid_but_keeps_surface_area() {
        let (v, mut t) = box_mesh(0.0, 0.0, 0.0, 1.0, 1.0, 1.0);
        // Drop one face (2 triangles) -> open box with area 5.0
        t.truncate(10);
        let stats = mesh_stats(&t);
        assert!(stats.manifold);
        assert!(!stats.closed);
        let props = compute_mass_properties(&v, &t, &stats);
        assert!(!props.volume_valid);
        assert_eq!(props.volume, None);
        assert_eq!(props.centroid, None);
        assert_eq!(props.volume_invalid_reason.as_deref(), Some("open-shell"));
        assert!((props.surface_area - 5.0).abs() < 1e-12);
    }

    #[test]
    fn non_manifold_mesh_marks_volume_invalid() {
        // Three triangles sharing edge (0, 1)
        let v = vec![
            (0.0, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (0.0, 1.0, 0.0),
            (0.0, 0.0, 1.0),
            (0.0, -1.0, 0.0),
        ];
        let t = vec![(0, 1, 2), (0, 1, 3), (0, 1, 4)];
        let stats = mesh_stats(&t);
        assert!(!stats.manifold);
        let props = compute_mass_properties(&v, &t, &stats);
        assert!(!props.volume_valid);
        assert_eq!(props.volume, None);
        assert_eq!(props.centroid, None);
        assert_eq!(props.volume_invalid_reason.as_deref(), Some("not-manifold"));
        assert!((props.surface_area - 1.5).abs() < 1e-12);
    }

    #[test]
    fn empty_mesh_marks_volume_invalid() {
        let v: Vec<(f64, f64, f64)> = Vec::new();
        let t: Vec<(u32, u32, u32)> = Vec::new();
        let stats = mesh_stats(&t);
        let props = compute_mass_properties(&v, &t, &stats);
        assert!(!props.volume_valid);
        assert_eq!(props.surface_area, 0.0);
        assert_eq!(props.volume, None);
        assert_eq!(props.centroid, None);
        assert_eq!(props.volume_invalid_reason.as_deref(), Some("empty-mesh"));
    }

    fn invert_winding(tris: &[(u32, u32, u32)]) -> Vec<(u32, u32, u32)> {
        tris.iter().map(|&(a, b, c)| (a, c, b)).collect()
    }

    fn combine_meshes(meshes: &[TestMesh]) -> TestMesh {
        let mut vertices = Vec::new();
        let mut triangles = Vec::new();
        for (v, t) in meshes {
            let offset = vertices.len() as u32;
            vertices.extend_from_slice(v);
            for &(a, b, c) in t {
                triangles.push((a + offset, b + offset, c + offset));
            }
        }
        (vertices, triangles)
    }

    #[test]
    fn separate_1000_and_500_cubes_opposite_winding() {
        let cube1 = box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0); // vol 1000, centroid (5, 5, 5)
        let (v2, t2) = box_mesh(20.0, 0.0, 0.0, 30.0, 10.0, 5.0); // vol 500, centroid (25, 5, 2.5)
        let cube2 = (v2, invert_winding(&t2));
        let (v, t) = combine_meshes(&[cube1, cube2]);
        let stats = mesh_stats(&t);
        assert!(stats.manifold && stats.closed && stats.oriented);

        let props = compute_mass_properties(&v, &t, &stats);
        assert!(props.volume_valid);
        assert_eq!(props.volume_invalid_reason, None);
        assert!((props.volume.unwrap() - 1500.0).abs() < 1e-9);
        let c = props.centroid.unwrap();
        assert!((c[0] - (1000.0 * 5.0 + 500.0 * 25.0) / 1500.0).abs() < 1e-9);
        assert!((c[1] - 5.0).abs() < 1e-9);
        assert!((c[2] - (1000.0 * 5.0 + 500.0 * 2.5) / 1500.0).abs() < 1e-9);
    }

    #[test]
    fn two_1000_cubes_opposite_winding() {
        let cube1 = box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0); // vol 1000, centroid (5, 5, 5)
        let (v2, t2) = box_mesh(20.0, 0.0, 0.0, 30.0, 10.0, 10.0); // vol 1000, centroid (25, 5, 5)
        let cube2 = (v2, invert_winding(&t2));
        let (v, t) = combine_meshes(&[cube1, cube2]);
        let stats = mesh_stats(&t);
        assert!(stats.manifold && stats.closed && stats.oriented);

        let props = compute_mass_properties(&v, &t, &stats);
        assert!(props.volume_valid);
        assert_eq!(props.volume_invalid_reason, None);
        assert!((props.volume.unwrap() - 2000.0).abs() < 1e-9);
        let c = props.centroid.unwrap();
        assert!((c[0] - 15.0).abs() < 1e-9);
        assert!((c[1] - 5.0).abs() < 1e-9);
        assert!((c[2] - 5.0).abs() < 1e-9);
    }

    #[test]
    fn cube_with_cavity_wound_like_outer_shell() {
        // Outer 10x10x10 cube (vol 1000, centroid (5,5,5)) and off-center 4x4x4 cavity (vol 64, centroid (3,3,3))
        // Both outward-wound.
        let outer = box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0);
        let cavity = box_mesh(1.0, 1.0, 1.0, 5.0, 5.0, 5.0);
        let (v, t) = combine_meshes(&[outer, cavity]);
        let stats = mesh_stats(&t);
        assert!(stats.manifold && stats.closed && stats.oriented);

        let props = compute_mass_properties(&v, &t, &stats);
        assert!(props.volume_valid);
        assert_eq!(props.volume_invalid_reason, None);
        assert!((props.volume.unwrap() - 936.0).abs() < 1e-9);
        let expected_c = (1000.0 * 5.0 - 64.0 * 3.0) / 936.0;
        let c = props.centroid.unwrap();
        assert!((c[0] - expected_c).abs() < 1e-9);
        assert!((c[1] - expected_c).abs() < 1e-9);
        assert!((c[2] - expected_c).abs() < 1e-9);
    }

    #[test]
    fn cube_with_inward_wound_cavity() {
        let outer = box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0);
        let (vc, tc) = box_mesh(3.0, 3.0, 3.0, 7.0, 7.0, 7.0);
        let cavity = (vc, invert_winding(&tc));
        let (v, t) = combine_meshes(&[outer, cavity]);
        let stats = mesh_stats(&t);
        let props = compute_mass_properties(&v, &t, &stats);
        assert!(props.volume_valid);
        assert!((props.volume.unwrap() - 936.0).abs() < 1e-9);
        let c = props.centroid.unwrap();
        assert!((c[0] - 5.0).abs() < 1e-9);
        assert!((c[1] - 5.0).abs() < 1e-9);
        assert!((c[2] - 5.0).abs() < 1e-9);
    }

    #[test]
    fn overlapping_cubes_mark_volume_invalid() {
        let cube1 = box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0);
        let cube2 = box_mesh(5.0, 0.0, 0.0, 15.0, 10.0, 10.0);
        let (v, t) = combine_meshes(&[cube1, cube2]);
        let stats = mesh_stats(&t);
        assert!(stats.manifold && stats.closed && stats.oriented);

        let props = compute_mass_properties(&v, &t, &stats);
        assert!(!props.volume_valid);
        assert_eq!(props.volume, None);
        assert_eq!(props.centroid, None);
        assert_eq!(
            props.volume_invalid_reason.as_deref(),
            Some("ambiguous-shells")
        );
    }

    #[test]
    fn coincident_cubes_mark_volume_invalid() {
        let cube1 = box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0);
        let cube2 = box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0);
        let (v, t) = combine_meshes(&[cube1, cube2]);
        let stats = mesh_stats(&t);
        assert!(stats.manifold && stats.closed && stats.oriented);

        let props = compute_mass_properties(&v, &t, &stats);
        assert!(!props.volume_valid);
        assert_eq!(props.volume, None);
        assert_eq!(props.centroid, None);
        assert_eq!(
            props.volume_invalid_reason.as_deref(),
            Some("ambiguous-shells")
        );
    }

    #[test]
    fn crossing_bars_mark_volume_invalid() {
        // 100x10x10 and 10x100x10 bars crossing at origin (true union vol 19000, sum 20000).
        let bar_x = box_mesh(-50.0, -5.0, -5.0, 50.0, 5.0, 5.0);
        let bar_y = box_mesh(-5.0, -50.0, -5.0, 5.0, 50.0, 5.0);
        let (v, t) = combine_meshes(&[bar_x, bar_y]);
        let stats = mesh_stats(&t);
        assert!(stats.manifold && stats.closed && stats.oriented);

        let props = compute_mass_properties(&v, &t, &stats);
        assert!(!props.volume_valid);
        assert_eq!(props.volume, None);
        assert_eq!(props.centroid, None);
        assert_eq!(
            props.volume_invalid_reason.as_deref(),
            Some("ambiguous-shells")
        );
    }

    #[test]
    fn crossing_bars_non_coplanar_mark_volume_invalid() {
        // Same crossing bars shifted in Z so no faces are coplanar.
        let bar_x = box_mesh(-50.0, -5.0, -5.0, 50.0, 5.0, 5.0);
        let bar_y = box_mesh(-5.0, -50.0, -3.0, 5.0, 50.0, 7.0);
        let (v, t) = combine_meshes(&[bar_x, bar_y]);
        let stats = mesh_stats(&t);
        assert!(stats.manifold && stats.closed && stats.oriented);

        let props = compute_mass_properties(&v, &t, &stats);
        assert!(!props.volume_valid);
        assert_eq!(props.volume, None);
        assert_eq!(props.centroid, None);
        assert_eq!(
            props.volume_invalid_reason.as_deref(),
            Some("ambiguous-shells")
        );
    }

    #[test]
    fn pierced_plate_and_pin_mark_volume_invalid() {
        // 100x100x2 plate pierced by a 4x4x40 pin (true union vol 20608, sum 20640).
        let plate = box_mesh(-50.0, -50.0, -1.0, 50.0, 50.0, 1.0);
        let pin = box_mesh(-2.0, -2.0, -20.0, 2.0, 2.0, 20.0);
        let (v, t) = combine_meshes(&[plate, pin]);
        let stats = mesh_stats(&t);
        assert!(stats.manifold && stats.closed && stats.oriented);

        let props = compute_mass_properties(&v, &t, &stats);
        assert!(!props.volume_valid);
        assert_eq!(props.volume, None);
        assert_eq!(props.centroid, None);
        assert_eq!(
            props.volume_invalid_reason.as_deref(),
            Some("ambiguous-shells")
        );
    }

    fn regular_tetrahedron(scale: f64, offset: (f64, f64, f64)) -> TestMesh {
        let (ox, oy, oz) = offset;
        let vertices = vec![
            (ox + scale, oy + scale, oz + scale),
            (ox + scale, oy - scale, oz - scale),
            (ox - scale, oy + scale, oz - scale),
            (ox - scale, oy - scale, oz + scale),
        ];
        // Outward CCW faces
        let triangles = vec![(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)];
        (vertices, triangles)
    }

    #[test]
    fn three_level_nested_shells_exact_volume_and_centroid() {
        // Outer 10x10x10 (vol 1000) - cavity 6x6x6 (vol 216) + inner island 2x2x2 (vol 8) = 792
        let outer = box_mesh(0.0, 0.0, 0.0, 10.0, 10.0, 10.0);
        let cavity = box_mesh(2.0, 2.0, 2.0, 8.0, 8.0, 8.0);
        let island = box_mesh(4.0, 4.0, 4.0, 6.0, 6.0, 6.0);
        let (v, t) = combine_meshes(&[outer, cavity, island]);
        let stats = mesh_stats(&t);
        assert!(stats.manifold && stats.closed && stats.oriented);

        let props = compute_mass_properties(&v, &t, &stats);
        assert!(props.volume_valid);
        assert_eq!(props.volume_invalid_reason, None);
        assert!((props.volume.unwrap() - 792.0).abs() < 1e-9);
        let c = props.centroid.unwrap();
        assert!((c[0] - 5.0).abs() < 1e-9);
        assert!((c[1] - 5.0).abs() < 1e-9);
        assert!((c[2] - 5.0).abs() < 1e-9);
    }

    #[test]
    fn many_disjoint_tetrahedra_exact_properties() {
        let count = 4_000usize;
        let meshes: Vec<TestMesh> = (0..count)
            .map(|m| regular_tetrahedron(1.0, (m as f64 * 10.0, 0.0, 0.0)))
            .collect();
        let (v, t) = combine_meshes(&meshes);
        let props = compute_mass_properties_from_flags(&v, &t, true, true, true);
        assert!(props.volume_valid);
        assert_eq!(props.volume_invalid_reason, None);
        // Volume of regular tetrahedron with vertices (+-1, +-1, +-1) is 8/3
        let expected_vol = (count as f64) * (8.0 / 3.0);
        assert!((props.volume.unwrap() - expected_vol).abs() < 1e-7);
        let c = props.centroid.unwrap();
        let expected_cx = ((count - 1) as f64 * 10.0) / 2.0;
        assert!((c[0] - expected_cx).abs() < 1e-7);
        assert!(c[1].abs() < 1e-9);
        assert!(c[2].abs() < 1e-9);
    }

    #[test]
    fn concentric_shells_exceeding_pair_budget_fail_closed() {
        // 100 concentric tetrahedra produce 100 * 99 / 2 = 4,950 > MAX_OVERLAPPING_SHELL_PAIRS (4,096)
        let count = 100usize;
        let meshes: Vec<TestMesh> = (0..count)
            .map(|m| regular_tetrahedron(1.0 + 0.05 * (m as f64), (0.0, 0.0, 0.0)))
            .collect();
        let (v, t) = combine_meshes(&meshes);
        let props = compute_mass_properties_from_flags(&v, &t, true, true, true);
        assert!(!props.volume_valid);
        assert_eq!(props.volume, None);
        assert_eq!(props.centroid, None);
        assert_eq!(
            props.volume_invalid_reason.as_deref(),
            Some(SHELL_COMPLEXITY_REASON)
        );
        assert!(props.surface_area > 0.0);
    }
}
