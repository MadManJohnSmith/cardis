//! Exact ``f64`` geometric mass properties over decoded triangle meshes.
//!
//! Computes triangle surface area, signed-tetrahedron volume, and
//! volume-weighted centroid in double precision using exact summation
//! ([`crate::geometry::e5_planar::fsum`], matching Python's ``math.fsum``).
//!
//! Volume and centroid are strictly guarded by [`crate::geometry::export::MeshBlock`]
//! invariants (`closed && manifold && oriented && triangle_count > 0`): open
//! shells, non-manifold meshes, and empty meshes always report
//! `volume_valid: false` with a short `volume_invalid_reason` instead of
//! emitting a misleading numeric volume or centroid.
//!
//! Numeric contract (spec §2.2): decode module — the
//! ``clippy::suboptimal_flops`` allow below is the pinned carve-out so
//! Rust IEEE-754 rounding matches Python bit-for-bit.
#![allow(clippy::suboptimal_flops)]

use serde::Serialize;

use crate::geometry::e5_planar::fsum;
use crate::geometry::mesh::MeshStats;

/// Additive geometric mass properties block emitted on ``ExportSummary``.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct MassProperties {
    /// Total triangle surface area in file length units squared.
    pub surface_area: f64,
    /// Enclosed solid volume in file length units cubed (``None`` when invalid).
    pub volume: Option<f64>,
    /// Volume-weighted center of gravity ``[x, y, z]`` (``None`` when invalid).
    pub centroid: Option<[f64; 3]>,
    /// True iff the mesh is a non-empty closed, oriented, manifold solid with
    /// finite non-zero volume.
    pub volume_valid: bool,
    /// Short machine-readable reason when ``volume_valid`` is false.
    pub volume_invalid_reason: Option<String>,
}

#[inline]
fn normalize_zero(v: f64) -> f64 {
    if v == 0.0 { 0.0 } else { v }
}

/// Computes exact ``f64`` surface area, signed-tetrahedron volume, and
/// volume-weighted centroid over ``vertices`` and ``triangles``, guarded by
/// topological invariants from ``stats`` (computed via ``mesh_stats``).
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

/// Computes mass properties directly from the ``MeshBlock`` topological flags.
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
        return MassProperties {
            surface_area,
            volume: None,
            centroid: None,
            volume_valid: false,
            volume_invalid_reason: Some(reason.to_string()),
        };
    }

    let mut vol_terms: Vec<f64> = Vec::with_capacity(triangles.len());
    let mut cx_terms: Vec<f64> = Vec::with_capacity(triangles.len());
    let mut cy_terms: Vec<f64> = Vec::with_capacity(triangles.len());
    let mut cz_terms: Vec<f64> = Vec::with_capacity(triangles.len());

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
        let v6 = ax * (by * cz - bz * cy) + ay * (bz * cx - bx * cz) + az * (bx * cy - by * cx);
        let v = v6 / 6.0;
        vol_terms.push(v);
        cx_terms.push(v * (ax + bx + cx) / 4.0);
        cy_terms.push(v * (ay + by + cy) / 4.0);
        cz_terms.push(v * (az + bz + cz) / 4.0);
    }

    let signed_vol = fsum(&vol_terms);
    if !signed_vol.is_finite() || signed_vol == 0.0 {
        return MassProperties {
            surface_area,
            volume: None,
            centroid: None,
            volume_valid: false,
            volume_invalid_reason: Some("zero-volume".to_string()),
        };
    }

    let mx = fsum(&cx_terms) / signed_vol;
    let my = fsum(&cy_terms) / signed_vol;
    let mz = fsum(&cz_terms) / signed_vol;
    if !mx.is_finite() || !my.is_finite() || !mz.is_finite() {
        return MassProperties {
            surface_area,
            volume: None,
            centroid: None,
            volume_valid: false,
            volume_invalid_reason: Some("nonfinite-geometry".to_string()),
        };
    }

    MassProperties {
        surface_area,
        volume: Some(normalize_zero(signed_vol.abs())),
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
}
