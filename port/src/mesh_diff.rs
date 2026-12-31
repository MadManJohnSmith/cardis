//! Spatial triangle-mesh diff engine for browser revision comparison.
//!
//! Isolated from the bit-exact CATIA decode modules (`port/src/geometry/*`) so
//! decode fidelity and lint policies remain untouched. Uses only Rust `std`
//! (plus `serde` for the stats summary struct) with a compact two-level
//! spatial grid:
//!
//! 1. A fine uniform spatial hash grid for O(1) candidate lookup within the
//!    user's comparison tolerance.
//! 2. A coarse `8×8×8` AABB grid for exact Euclidean point-to-mesh fallback
//!    distances when a triangle lies outside the tolerance band, yielding
//!    accurate maximum and mean surface deviation without O(N·M) scans.
//!
//! Every triangle in mesh A is classified as `0` (unchanged) or `1` (removed)
//! against mesh B, and every triangle in mesh B is classified as `0`
//! (unchanged) or `1` (added) against mesh A.

use std::collections::HashMap;
use std::ops::Range;

use serde::Serialize;

/// Classified error code for malformed mesh-diff inputs.
pub const INVALID_MESH_DIFF_INPUT: &str = "invalid-mesh-diff-input";

/// Maximum fine-grid cells a single triangle may occupy before being routed
/// into the overflow list (prevents memory blowup on giant triangles).
const MAX_CELLS_PER_TRIANGLE: usize = 64;

/// Coarse grid resolution per axis for exact fallback distance queries.
const COARSE_GRID_DIM: usize = 8;

/// Error returned when mesh-diff inputs fail validation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MeshDiffError {
    pub error_class: &'static str,
    pub detail: String,
}

impl MeshDiffError {
    fn invalid(detail: impl Into<String>) -> Self {
        Self {
            error_class: INVALID_MESH_DIFF_INPUT,
            detail: detail.into(),
        }
    }
}

/// Summary statistics emitted alongside per-triangle classification masks.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct MeshDiffStats {
    pub tolerance: f64,
    pub unchanged_a_count: u32,
    pub removed_count: u32,
    pub unchanged_b_count: u32,
    pub added_count: u32,
    pub total_a_count: u32,
    pub total_b_count: u32,
    pub max_deviation_a_to_b: f64,
    pub max_deviation_b_to_a: f64,
    pub max_deviation: f64,
    pub mean_deviation: f64,
    pub surface_area_a: f64,
    pub surface_area_b: f64,
    pub surface_area_delta: f64,
    pub bbox_a_min: [f64; 3],
    pub bbox_a_max: [f64; 3],
    pub bbox_a_size: [f64; 3],
    pub bbox_b_min: [f64; 3],
    pub bbox_b_max: [f64; 3],
    pub bbox_b_size: [f64; 3],
    pub bbox_size_delta: [f64; 3],
}

/// Output of [`compare_meshes`]: summary statistics plus per-triangle masks.
///
/// - `mask_a[i] == 0`: triangle `i` of mesh A is unchanged.
/// - `mask_a[i] == 1`: triangle `i` of mesh A was removed (not in mesh B).
/// - `mask_b[j] == 0`: triangle `j` of mesh B is unchanged.
/// - `mask_b[j] == 1`: triangle `j` of mesh B was added (not in mesh A).
#[derive(Debug, Clone, PartialEq)]
pub struct MeshDiffOutcome {
    pub stats: MeshDiffStats,
    pub mask_a: Vec<u8>,
    pub mask_b: Vec<u8>,
}

#[derive(Debug, Clone, Copy)]
struct TriData {
    a: [f64; 3],
    b: [f64; 3],
    c: [f64; 3],
    min: [f64; 3],
    max: [f64; 3],
}

#[inline]
fn sub3(u: [f64; 3], v: [f64; 3]) -> [f64; 3] {
    [u[0] - v[0], u[1] - v[1], u[2] - v[2]]
}

#[inline]
fn dot3(u: [f64; 3], v: [f64; 3]) -> f64 {
    u[0] * v[0] + u[1] * v[1] + u[2] * v[2]
}

#[inline]
fn cross3(u: [f64; 3], v: [f64; 3]) -> [f64; 3] {
    [
        u[1] * v[2] - u[2] * v[1],
        u[2] * v[0] - u[0] * v[2],
        u[0] * v[1] - u[1] * v[0],
    ]
}

#[inline]
fn dist_sq3(u: [f64; 3], v: [f64; 3]) -> f64 {
    let d = sub3(u, v);
    dot3(d, d)
}

#[inline]
fn point_to_aabb_dist_sq(p: [f64; 3], min: [f64; 3], max: [f64; 3]) -> f64 {
    let mut sq = 0.0_f64;
    for k in 0..3 {
        if p[k] < min[k] {
            let d = min[k] - p[k];
            sq += d * d;
        } else if p[k] > max[k] {
            let d = p[k] - max[k];
            sq += d * d;
        }
    }
    sq
}

/// Exact squared Euclidean distance from point `p` to triangle `(a, b, c)`.
///
/// Implements Christer Ericson's Voronoi-region closest-point algorithm
/// (*Real-Time Collision Detection*, §5.1.5).
fn point_to_triangle_dist_sq(p: [f64; 3], a: [f64; 3], b: [f64; 3], c: [f64; 3]) -> f64 {
    let ab = sub3(b, a);
    let ac = sub3(c, a);
    let ap = sub3(p, a);

    let d1 = dot3(ab, ap);
    let d2 = dot3(ac, ap);
    if d1 <= 0.0 && d2 <= 0.0 {
        return dist_sq3(p, a);
    }

    let bp = sub3(p, b);
    let d3 = dot3(ab, bp);
    let d4 = dot3(ac, bp);
    if d3 >= 0.0 && d4 <= d3 {
        return dist_sq3(p, b);
    }

    let vc = d1 * d4 - d3 * d2;
    if vc <= 0.0 && d1 >= 0.0 && d3 <= 0.0 {
        let denom = d1 - d3;
        if denom > 0.0 {
            let v = d1 / denom;
            let closest = [a[0] + v * ab[0], a[1] + v * ab[1], a[2] + v * ab[2]];
            return dist_sq3(p, closest);
        }
        return dist_sq3(p, a);
    }

    let cp = sub3(p, c);
    let d5 = dot3(ab, cp);
    let d6 = dot3(ac, cp);
    if d6 >= 0.0 && d5 <= d6 {
        return dist_sq3(p, c);
    }

    let vb = d5 * d2 - d1 * d6;
    if vb <= 0.0 && d2 >= 0.0 && d6 <= 0.0 {
        let denom = d2 - d6;
        if denom > 0.0 {
            let w = d2 / denom;
            let closest = [a[0] + w * ac[0], a[1] + w * ac[1], a[2] + w * ac[2]];
            return dist_sq3(p, closest);
        }
        return dist_sq3(p, a);
    }

    let va = d3 * d6 - d5 * d4;
    if va <= 0.0 && (d4 - d3) >= 0.0 && (d5 - d6) >= 0.0 {
        let denom = (d4 - d3) + (d5 - d6);
        if denom > 0.0 {
            let w = (d4 - d3) / denom;
            let bc = sub3(c, b);
            let closest = [b[0] + w * bc[0], b[1] + w * bc[1], b[2] + w * bc[2]];
            return dist_sq3(p, closest);
        }
        return dist_sq3(p, b);
    }

    let denom = va + vb + vc;
    if denom <= 0.0 {
        // Degenerate triangle: closest point lies on the edges/vertices checked above.
        return dist_sq3(p, a).min(dist_sq3(p, b)).min(dist_sq3(p, c));
    }
    let inv = 1.0 / denom;
    let v = vb * inv;
    let w = vc * inv;
    let closest = [
        a[0] + ab[0] * v + ac[0] * w,
        a[1] + ab[1] * v + ac[1] * w,
        a[2] + ab[2] * v + ac[2] * w,
    ];
    dist_sq3(p, closest)
}

struct ValidatedMesh {
    tris: Vec<TriData>,
    area: f64,
    bmin: [f64; 3],
    bmax: [f64; 3],
}

fn validate_mesh(label: &str, verts: &[f32], tris: &[u32]) -> Result<ValidatedMesh, MeshDiffError> {
    if !verts.len().is_multiple_of(3) {
        return Err(MeshDiffError::invalid(format!(
            "{label} vertices length ({}) must be a multiple of 3",
            verts.len()
        )));
    }
    if !tris.len().is_multiple_of(3) {
        return Err(MeshDiffError::invalid(format!(
            "{label} triangles length ({}) must be a multiple of 3",
            tris.len()
        )));
    }
    let vert_count = verts.len() / 3;
    for (idx, &coord) in verts.iter().enumerate() {
        if !coord.is_finite() {
            return Err(MeshDiffError::invalid(format!(
                "{label} vertex coordinate at offset {idx} is not finite"
            )));
        }
    }

    let tri_count = tris.len() / 3;
    let mut out = Vec::with_capacity(tri_count);
    let mut area_sum = 0.0_f64;
    let mut bmin = [f64::INFINITY; 3];
    let mut bmax = [f64::NEG_INFINITY; 3];

    for t in 0..tri_count {
        let i0 = tris[t * 3] as usize;
        let i1 = tris[t * 3 + 1] as usize;
        let i2 = tris[t * 3 + 2] as usize;
        if i0 >= vert_count || i1 >= vert_count || i2 >= vert_count {
            return Err(MeshDiffError::invalid(format!(
                "{label} triangle {t} references out-of-range vertex index ({i0}, {i1}, {i2}) for {vert_count} vertices"
            )));
        }
        let a = [
            verts[i0 * 3] as f64,
            verts[i0 * 3 + 1] as f64,
            verts[i0 * 3 + 2] as f64,
        ];
        let b = [
            verts[i1 * 3] as f64,
            verts[i1 * 3 + 1] as f64,
            verts[i1 * 3 + 2] as f64,
        ];
        let c = [
            verts[i2 * 3] as f64,
            verts[i2 * 3 + 1] as f64,
            verts[i2 * 3 + 2] as f64,
        ];
        let mut tmin = [0.0_f64; 3];
        let mut tmax = [0.0_f64; 3];
        for k in 0..3 {
            tmin[k] = a[k].min(b[k]).min(c[k]);
            tmax[k] = a[k].max(b[k]).max(c[k]);
            bmin[k] = bmin[k].min(tmin[k]);
            bmax[k] = bmax[k].max(tmax[k]);
        }
        let cr = cross3(sub3(b, a), sub3(c, a));
        area_sum += 0.5 * dot3(cr, cr).sqrt();
        out.push(TriData {
            a,
            b,
            c,
            min: tmin,
            max: tmax,
        });
    }

    if tri_count == 0 {
        bmin = [0.0, 0.0, 0.0];
        bmax = [0.0, 0.0, 0.0];
    }

    Ok(ValidatedMesh {
        tris: out,
        area: area_sum,
        bmin,
        bmax,
    })
}

#[derive(Debug, Clone)]
struct CoarseCell {
    min: [f64; 3],
    max: [f64; 3],
    range: Range<usize>,
}

/// Compact two-level spatial hash grid over a triangle mesh.
struct SpatialMeshIndex<'a> {
    tris: &'a [TriData],
    inv_cell_size: f64,
    origin: [f64; 3],
    fine_cells: HashMap<(i32, i32, i32), Range<usize>>,
    fine_indices: Vec<u32>,
    overflow: Vec<u32>,
    coarse_cells: Vec<CoarseCell>,
    coarse_indices: Vec<u32>,
}

impl<'a> SpatialMeshIndex<'a> {
    fn build(tris: &'a [TriData], bmin: [f64; 3], bmax: [f64; 3], tolerance: f64) -> Self {
        let diag = ((bmax[0] - bmin[0]).powi(2)
            + (bmax[1] - bmin[1]).powi(2)
            + (bmax[2] - bmin[2]).powi(2))
        .sqrt();
        let avg_extent = if tris.is_empty() {
            1.0
        } else {
            let sum: f64 = tris
                .iter()
                .map(|t| {
                    (t.max[0] - t.min[0])
                        .max(t.max[1] - t.min[1])
                        .max(t.max[2] - t.min[2])
                })
                .sum();
            sum / (tris.len() as f64)
        };
        let cell_size = tolerance.max(avg_extent * 1.5).max(diag * 0.015).max(1e-4);
        let inv_cell_size = 1.0 / cell_size;
        let origin = bmin;

        let mut cell_buckets: HashMap<(i32, i32, i32), Vec<u32>> = HashMap::new();
        let mut overflow = Vec::new();

        for (idx, tri) in tris.iter().enumerate() {
            let ix0 = Self::coord(tri.min[0], origin[0], inv_cell_size);
            let iy0 = Self::coord(tri.min[1], origin[1], inv_cell_size);
            let iz0 = Self::coord(tri.min[2], origin[2], inv_cell_size);
            let ix1 = Self::coord(tri.max[0], origin[0], inv_cell_size);
            let iy1 = Self::coord(tri.max[1], origin[1], inv_cell_size);
            let iz1 = Self::coord(tri.max[2], origin[2], inv_cell_size);

            let nx = (ix1 as i64 - ix0 as i64 + 1).max(1) as u64;
            let ny = (iy1 as i64 - iy0 as i64 + 1).max(1) as u64;
            let nz = (iz1 as i64 - iz0 as i64 + 1).max(1) as u64;
            let span = nx.saturating_mul(ny).saturating_mul(nz);

            if span > MAX_CELLS_PER_TRIANGLE as u64 {
                overflow.push(idx as u32);
                continue;
            }
            for ix in ix0..=ix1 {
                for iy in iy0..=iy1 {
                    for iz in iz0..=iz1 {
                        cell_buckets
                            .entry((ix, iy, iz))
                            .or_default()
                            .push(idx as u32);
                    }
                }
            }
        }

        let total_entries: usize = cell_buckets.values().map(Vec::len).sum();
        let mut fine_indices = Vec::with_capacity(total_entries);
        let mut fine_cells = HashMap::with_capacity(cell_buckets.len());
        for (key, list) in cell_buckets {
            let start = fine_indices.len();
            fine_indices.extend_from_slice(&list);
            let end = fine_indices.len();
            fine_cells.insert(key, start..end);
        }

        // Build coarse 8x8x8 grid by triangle centroid for exact fallback queries.
        let bucket_count = COARSE_GRID_DIM * COARSE_GRID_DIM * COARSE_GRID_DIM;
        let mut coarse_buckets: Vec<Vec<u32>> = vec![Vec::new(); bucket_count];
        let span = [
            (bmax[0] - bmin[0]).max(1e-9),
            (bmax[1] - bmin[1]).max(1e-9),
            (bmax[2] - bmin[2]).max(1e-9),
        ];
        for (idx, tri) in tris.iter().enumerate() {
            let cx = (tri.a[0] + tri.b[0] + tri.c[0]) / 3.0;
            let cy = (tri.a[1] + tri.b[1] + tri.c[1]) / 3.0;
            let cz = (tri.a[2] + tri.b[2] + tri.c[2]) / 3.0;
            let bx = (((cx - bmin[0]) / span[0]) * COARSE_GRID_DIM as f64)
                .floor()
                .clamp(0.0, (COARSE_GRID_DIM - 1) as f64) as usize;
            let by = (((cy - bmin[1]) / span[1]) * COARSE_GRID_DIM as f64)
                .floor()
                .clamp(0.0, (COARSE_GRID_DIM - 1) as f64) as usize;
            let bz = (((cz - bmin[2]) / span[2]) * COARSE_GRID_DIM as f64)
                .floor()
                .clamp(0.0, (COARSE_GRID_DIM - 1) as f64) as usize;
            coarse_buckets[(bx * COARSE_GRID_DIM + by) * COARSE_GRID_DIM + bz].push(idx as u32);
        }

        let mut coarse_indices = Vec::with_capacity(tris.len());
        let mut coarse_cells = Vec::new();
        for bucket in coarse_buckets {
            if bucket.is_empty() {
                continue;
            }
            let start = coarse_indices.len();
            let mut cmin = [f64::INFINITY; 3];
            let mut cmax = [f64::NEG_INFINITY; 3];
            for &tri_idx in &bucket {
                let tri = &tris[tri_idx as usize];
                for k in 0..3 {
                    cmin[k] = cmin[k].min(tri.min[k]);
                    cmax[k] = cmax[k].max(tri.max[k]);
                }
                coarse_indices.push(tri_idx);
            }
            let end = coarse_indices.len();
            coarse_cells.push(CoarseCell {
                min: cmin,
                max: cmax,
                range: start..end,
            });
        }

        Self {
            tris,
            inv_cell_size,
            origin,
            fine_cells,
            fine_indices,
            overflow,
            coarse_cells,
            coarse_indices,
        }
    }

    #[inline]
    fn coord(value: f64, origin: f64, inv_cell_size: f64) -> i32 {
        let raw = ((value - origin) * inv_cell_size).floor();
        raw.clamp(-1_000_000.0, 1_000_000.0) as i32
    }

    /// Exact minimum squared distance from `p` to the indexed mesh.
    ///
    /// Fast path: probes the fine spatial hash grid in `[p - tol, p + tol]`
    /// (plus `overflow`). If a triangle is found within `tol_sq`, returns the
    /// exact squared distance immediately. Otherwise falls back to the coarse
    /// AABB grid sorted by cell AABB distance with branch-and-bound pruning.
    fn min_dist_sq(
        &self,
        p: [f64; 3],
        tol: f64,
        tol_sq: f64,
        seen: &mut [u32],
        stamp: &mut u32,
        coarse_order: &mut Vec<(f64, usize)>,
    ) -> f64 {
        if self.tris.is_empty() {
            return 0.0;
        }

        *stamp = stamp.wrapping_add(1);
        if *stamp == 0 {
            seen.fill(0);
            *stamp = 1;
        }
        let cur_stamp = *stamp;
        let mut best = f64::INFINITY;

        let ix0 = Self::coord(p[0] - tol, self.origin[0], self.inv_cell_size);
        let iy0 = Self::coord(p[1] - tol, self.origin[1], self.inv_cell_size);
        let iz0 = Self::coord(p[2] - tol, self.origin[2], self.inv_cell_size);
        let ix1 = Self::coord(p[0] + tol, self.origin[0], self.inv_cell_size);
        let iy1 = Self::coord(p[1] + tol, self.origin[1], self.inv_cell_size);
        let iz1 = Self::coord(p[2] + tol, self.origin[2], self.inv_cell_size);

        for ix in ix0..=ix1 {
            for iy in iy0..=iy1 {
                for iz in iz0..=iz1 {
                    if let Some(range) = self.fine_cells.get(&(ix, iy, iz)) {
                        for &tri_idx in &self.fine_indices[range.clone()] {
                            let idx = tri_idx as usize;
                            if seen[idx] == cur_stamp {
                                continue;
                            }
                            seen[idx] = cur_stamp;
                            let tri = &self.tris[idx];
                            if point_to_aabb_dist_sq(p, tri.min, tri.max) >= best {
                                continue;
                            }
                            let d2 = point_to_triangle_dist_sq(p, tri.a, tri.b, tri.c);
                            if d2 < best {
                                best = d2;
                                if best == 0.0 {
                                    return 0.0;
                                }
                            }
                        }
                    }
                }
            }
        }

        for &tri_idx in &self.overflow {
            let idx = tri_idx as usize;
            if seen[idx] == cur_stamp {
                continue;
            }
            seen[idx] = cur_stamp;
            let tri = &self.tris[idx];
            if point_to_aabb_dist_sq(p, tri.min, tri.max) >= best {
                continue;
            }
            let d2 = point_to_triangle_dist_sq(p, tri.a, tri.b, tri.c);
            if d2 < best {
                best = d2;
                if best == 0.0 {
                    return 0.0;
                }
            }
        }

        if best <= tol_sq {
            return best;
        }

        // Exact branch-and-bound fallback over coarse AABB cells.
        coarse_order.clear();
        for (cell_idx, cell) in self.coarse_cells.iter().enumerate() {
            let d2 = point_to_aabb_dist_sq(p, cell.min, cell.max);
            if d2 < best {
                coarse_order.push((d2, cell_idx));
            }
        }
        coarse_order.sort_unstable_by(|a, b| a.0.total_cmp(&b.0));

        for &(cell_d2, cell_idx) in coarse_order.iter() {
            if cell_d2 >= best {
                break;
            }
            let range = self.coarse_cells[cell_idx].range.clone();
            for &tri_idx in &self.coarse_indices[range] {
                let idx = tri_idx as usize;
                if seen[idx] == cur_stamp {
                    continue;
                }
                seen[idx] = cur_stamp;
                let tri = &self.tris[idx];
                if point_to_aabb_dist_sq(p, tri.min, tri.max) >= best {
                    continue;
                }
                let d2 = point_to_triangle_dist_sq(p, tri.a, tri.b, tri.c);
                if d2 < best {
                    best = d2;
                    if best == 0.0 {
                        return 0.0;
                    }
                }
            }
        }

        best
    }
}

/// Classify every triangle of `source` against `target_index`.
///
/// Returns `(mask, unchanged_count, changed_count, max_dev, dev_sum)` where
/// `mask[i]` is `0` if all four sample points (3 vertices + centroid) of
/// triangle `i` lie within `tol` of `target_index`, and `1` otherwise.
fn classify_triangles(
    source: &[TriData],
    target_index: &SpatialMeshIndex<'_>,
    tol: f64,
) -> (Vec<u8>, u32, u32, f64, f64) {
    if source.is_empty() {
        return (Vec::new(), 0, 0, 0.0, 0.0);
    }
    if target_index.tris.is_empty() {
        let count = source.len() as u32;
        return (vec![1u8; source.len()], 0, count, 0.0, 0.0);
    }

    let tol_sq = tol * tol;
    let mut mask = Vec::with_capacity(source.len());
    let mut unchanged = 0u32;
    let mut changed = 0u32;
    let mut max_dev = 0.0_f64;
    let mut dev_sum = 0.0_f64;

    let mut seen = vec![0u32; target_index.tris.len()];
    let mut stamp = 0u32;
    let mut coarse_order: Vec<(f64, usize)> = Vec::with_capacity(target_index.coarse_cells.len());

    for tri in source {
        let centroid = [
            (tri.a[0] + tri.b[0] + tri.c[0]) / 3.0,
            (tri.a[1] + tri.b[1] + tri.c[1]) / 3.0,
            (tri.a[2] + tri.b[2] + tri.c[2]) / 3.0,
        ];
        let samples = [tri.a, tri.b, tri.c, centroid];
        let mut tri_max_d2 = 0.0_f64;
        for sample in samples {
            let d2 = target_index.min_dist_sq(
                sample,
                tol,
                tol_sq,
                &mut seen,
                &mut stamp,
                &mut coarse_order,
            );
            if d2 > tri_max_d2 {
                tri_max_d2 = d2;
            }
        }

        let tri_dev = tri_max_d2.sqrt();
        if tri_dev > max_dev {
            max_dev = tri_dev;
        }
        dev_sum += tri_dev;

        if tri_max_d2 <= tol_sq {
            mask.push(0u8);
            unchanged += 1;
        } else {
            mask.push(1u8);
            changed += 1;
        }
    }

    (mask, unchanged, changed, max_dev, dev_sum)
}

/// Compare two triangle meshes and classify each triangle as unchanged or
/// removed (for mesh A) / added (for mesh B) using spatial tolerance `tolerance`.
pub fn compare_meshes(
    verts_a: &[f32],
    tris_a: &[u32],
    verts_b: &[f32],
    tris_b: &[u32],
    tolerance: f32,
) -> Result<MeshDiffOutcome, MeshDiffError> {
    if !tolerance.is_finite() {
        return Err(MeshDiffError::invalid("tolerance must be a finite number"));
    }
    let tol = (tolerance as f64).max(0.0);

    let ValidatedMesh {
        tris: tri_data_a,
        area: area_a,
        bmin: bmin_a,
        bmax: bmax_a,
    } = validate_mesh("mesh A", verts_a, tris_a)?;
    let ValidatedMesh {
        tris: tri_data_b,
        area: area_b,
        bmin: bmin_b,
        bmax: bmax_b,
    } = validate_mesh("mesh B", verts_b, tris_b)?;

    let size_a = [
        bmax_a[0] - bmin_a[0],
        bmax_a[1] - bmin_a[1],
        bmax_a[2] - bmin_a[2],
    ];
    let size_b = [
        bmax_b[0] - bmin_b[0],
        bmax_b[1] - bmin_b[1],
        bmax_b[2] - bmin_b[2],
    ];
    let size_delta = [
        size_b[0] - size_a[0],
        size_b[1] - size_a[1],
        size_b[2] - size_a[2],
    ];

    let index_b = SpatialMeshIndex::build(&tri_data_b, bmin_b, bmax_b, tol);
    let (mask_a, unchanged_a_count, removed_count, max_dev_a_to_b, dev_sum_a) =
        classify_triangles(&tri_data_a, &index_b, tol);
    drop(index_b);

    let index_a = SpatialMeshIndex::build(&tri_data_a, bmin_a, bmax_a, tol);
    let (mask_b, unchanged_b_count, added_count, max_dev_b_to_a, dev_sum_b) =
        classify_triangles(&tri_data_b, &index_a, tol);
    drop(index_a);

    let total_a_count = tri_data_a.len() as u32;
    let total_b_count = tri_data_b.len() as u32;
    let total_scored = if tri_data_a.is_empty() || tri_data_b.is_empty() {
        0usize
    } else {
        tri_data_a.len() + tri_data_b.len()
    };
    let mean_deviation = if total_scored > 0 {
        (dev_sum_a + dev_sum_b) / (total_scored as f64)
    } else {
        0.0
    };
    let max_deviation = max_dev_a_to_b.max(max_dev_b_to_a);

    let stats = MeshDiffStats {
        tolerance: tol,
        unchanged_a_count,
        removed_count,
        unchanged_b_count,
        added_count,
        total_a_count,
        total_b_count,
        max_deviation_a_to_b: max_dev_a_to_b,
        max_deviation_b_to_a: max_dev_b_to_a,
        max_deviation,
        mean_deviation,
        surface_area_a: area_a,
        surface_area_b: area_b,
        surface_area_delta: area_b - area_a,
        bbox_a_min: bmin_a,
        bbox_a_max: bmax_a,
        bbox_a_size: size_a,
        bbox_b_min: bmin_b,
        bbox_b_max: bmax_b,
        bbox_b_size: size_b,
        bbox_size_delta: size_delta,
    };

    Ok(MeshDiffOutcome {
        stats,
        mask_a,
        mask_b,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Build a closed axis-aligned box mesh spanning `[x0, x1] × [y0, y1] × [z0, z1]`.
    fn make_box(x0: f32, y0: f32, z0: f32, x1: f32, y1: f32, z1: f32) -> (Vec<f32>, Vec<u32>) {
        let verts = vec![
            x0, y0, z0, // 0
            x1, y0, z0, // 1
            x1, y1, z0, // 2
            x0, y1, z0, // 3
            x0, y0, z1, // 4
            x1, y0, z1, // 5
            x1, y1, z1, // 6
            x0, y1, z1, // 7
        ];
        let tris = vec![
            0, 2, 1, 0, 3, 2, // bottom
            4, 5, 6, 4, 6, 7, // top
            0, 1, 5, 0, 5, 4, // front
            2, 3, 7, 2, 7, 6, // back
            1, 2, 6, 1, 6, 5, // right
            3, 0, 4, 3, 4, 7, // left
        ];
        (verts, tris)
    }

    fn append_mesh(
        verts: &mut Vec<f32>,
        tris: &mut Vec<u32>,
        other_verts: &[f32],
        other_tris: &[u32],
    ) {
        let offset = (verts.len() / 3) as u32;
        verts.extend_from_slice(other_verts);
        tris.extend(other_tris.iter().map(|&idx| idx + offset));
    }

    #[test]
    fn identical_meshes_are_all_unchanged_with_zero_deviation() {
        let (verts, tris) = make_box(0.0, 0.0, 0.0, 20.0, 40.0, 10.0);
        let outcome = compare_meshes(&verts, &tris, &verts, &tris, 0.01).unwrap();
        assert_eq!(outcome.stats.unchanged_a_count, 12);
        assert_eq!(outcome.stats.removed_count, 0);
        assert_eq!(outcome.stats.unchanged_b_count, 12);
        assert_eq!(outcome.stats.added_count, 0);
        assert!(outcome.stats.max_deviation < 1e-9);
        assert!(outcome.stats.mean_deviation < 1e-9);
        assert!(outcome.mask_a.iter().all(|&m| m == 0));
        assert!(outcome.mask_b.iter().all(|&m| m == 0));
        assert!((outcome.stats.surface_area_a - 2800.0).abs() < 1e-6);
        assert!((outcome.stats.surface_area_delta).abs() < 1e-6);
    }

    #[test]
    fn shifted_mesh_respects_tolerance_threshold() {
        let (va, ta) = make_box(0.0, 0.0, 0.0, 10.0, 10.0, 10.0);
        let (vb, tb) = make_box(0.5, 0.0, 0.0, 10.5, 10.0, 10.0);

        // With tolerance 0.1 (< 0.5 shift), shifted faces are classified as changed.
        let tight = compare_meshes(&va, &ta, &vb, &tb, 0.1).unwrap();
        assert!(tight.stats.removed_count > 0);
        assert!(tight.stats.added_count > 0);
        assert!((tight.stats.max_deviation - 0.5).abs() < 1e-5);

        // With tolerance 0.6 (> 0.5 shift), everything is within tolerance -> unchanged.
        let loose = compare_meshes(&va, &ta, &vb, &tb, 0.6).unwrap();
        assert_eq!(loose.stats.removed_count, 0);
        assert_eq!(loose.stats.added_count, 0);
        assert_eq!(loose.stats.unchanged_a_count, 12);
        assert_eq!(loose.stats.unchanged_b_count, 12);
    }

    #[test]
    fn added_boss_classifies_only_new_triangles_as_added() {
        let (va, ta) = make_box(0.0, 0.0, 0.0, 20.0, 20.0, 10.0);
        let mut vb = va.clone();
        let mut tb = ta.clone();
        // Add a detached boss above the base box.
        let (boss_v, boss_t) = make_box(5.0, 5.0, 15.0, 15.0, 15.0, 25.0);
        append_mesh(&mut vb, &mut tb, &boss_v, &boss_t);

        let outcome = compare_meshes(&va, &ta, &vb, &tb, 0.05).unwrap();
        assert_eq!(outcome.stats.unchanged_a_count, 12);
        assert_eq!(outcome.stats.removed_count, 0);
        assert_eq!(outcome.stats.unchanged_b_count, 12);
        assert_eq!(outcome.stats.added_count, 12);
        assert!(outcome.mask_b[..12].iter().all(|&m| m == 0));
        assert!(outcome.mask_b[12..].iter().all(|&m| m == 1));
        assert!((outcome.stats.max_deviation_a_to_b).abs() < 1e-9);
        assert!((outcome.stats.max_deviation_b_to_a - 15.0).abs() < 1e-5);
        assert!((outcome.stats.max_deviation - 15.0).abs() < 1e-5);
        assert!((outcome.stats.bbox_size_delta[2] - 15.0).abs() < 1e-5);
    }

    #[test]
    fn removed_feature_is_symmetric_with_added_feature() {
        let (base_v, base_t) = make_box(0.0, 0.0, 0.0, 20.0, 20.0, 10.0);
        let (boss_v, boss_t) = make_box(5.0, 5.0, 15.0, 15.0, 15.0, 25.0);
        let mut va = base_v.clone();
        let mut ta = base_t.clone();
        append_mesh(&mut va, &mut ta, &boss_v, &boss_t);

        let outcome = compare_meshes(&va, &ta, &base_v, &base_t, 0.05).unwrap();
        assert_eq!(outcome.stats.unchanged_a_count, 12);
        assert_eq!(outcome.stats.removed_count, 12);
        assert_eq!(outcome.stats.unchanged_b_count, 12);
        assert_eq!(outcome.stats.added_count, 0);
        assert!(outcome.mask_a[..12].iter().all(|&m| m == 0));
        assert!(outcome.mask_a[12..].iter().all(|&m| m == 1));
        assert!((outcome.stats.max_deviation_a_to_b - 15.0).abs() < 1e-5);
        assert!((outcome.stats.max_deviation_b_to_a).abs() < 1e-9);
    }

    #[test]
    fn empty_and_invalid_inputs_are_handled_cleanly() {
        let (va, ta) = make_box(0.0, 0.0, 0.0, 5.0, 5.0, 5.0);

        // Empty B -> all A removed.
        let empty_b = compare_meshes(&va, &ta, &[], &[], 0.1).unwrap();
        assert_eq!(empty_b.stats.removed_count, 12);
        assert_eq!(empty_b.stats.added_count, 0);
        assert_eq!(empty_b.mask_a.len(), 12);
        assert!(empty_b.mask_b.is_empty());

        // Out-of-range index rejected.
        let err = compare_meshes(&[0.0, 0.0, 0.0], &[0, 1, 2], &va, &ta, 0.1).unwrap_err();
        assert_eq!(err.error_class, INVALID_MESH_DIFF_INPUT);

        // Non-finite tolerance rejected.
        let err = compare_meshes(&va, &ta, &va, &ta, f32::NAN).unwrap_err();
        assert_eq!(err.error_class, INVALID_MESH_DIFF_INPUT);
    }

    #[test]
    fn different_triangulation_of_same_quad_is_unchanged() {
        // Same square [0,10]x[0,10]x{0} split along opposite diagonals.
        let verts = vec![
            0.0, 0.0, 0.0, // 0
            10.0, 0.0, 0.0, // 1
            10.0, 10.0, 0.0, // 2
            0.0, 10.0, 0.0, // 3
        ];
        let tris_a = vec![0, 1, 2, 0, 2, 3];
        let tris_b = vec![0, 1, 3, 1, 2, 3];

        let outcome = compare_meshes(&verts, &tris_a, &verts, &tris_b, 1e-4).unwrap();
        assert_eq!(outcome.stats.unchanged_a_count, 2);
        assert_eq!(outcome.stats.removed_count, 0);
        assert_eq!(outcome.stats.unchanged_b_count, 2);
        assert_eq!(outcome.stats.added_count, 0);
        assert!(outcome.stats.max_deviation < 1e-9);
    }
}
