//! Mesh invariants over the decoded triangle soup (G3 F6/F8 measures)
//! — the port of the Python reference module
//! ``catpart.geometry.mesh`` (``src/catpart/geometry/mesh.py``), per
//! spec §2.1 of ``docs/specs/phase5-viewer-spec.md`` (invariants).
//!
//! Adapted from ``scripts/triage/decode_facet_semantics.py``'s
//! ``soup_stats`` with the semantics unchanged: undirected edge usage,
//! manifold (no edge used more than twice), closure (every edge
//! exactly twice), orientation consistency (each edge used once per
//! direction) and the boundary-edge count — the numbers G3 validated
//! the acceptance-seed soup with (140 triangles, 210 edges, closed
//! manifold, oriented).
//!
//! A non-closed result is legitimate geometry (the sheet-like open
//! shells of F6: 10/76 clean-store soups), reported as the
//! ``open-shell`` warning class, never an error.
//!
//! Evidence: the twin's docstring cites no dedicated evidence note —
//! it is adapted from ``scripts/triage/decode_facet_semantics.py``'s
//! ``soup_stats`` with the semantics unchanged (ticket #32), its
//! numbers are the G3 acceptance-seed soup measures (140 triangles,
//! 210 edges, closed manifold, oriented) and its claim home is the
//! G3 note's F6/F8: ``docs/evidence/2026-11-09-facet-semantics.md``.
//! Those are the citations this port carries.
//!
//! Numeric contract (spec §2.2): decode module — the
//! ``clippy::suboptimal_flops`` allow below is the pinned carve-out
//! (mul_add changes rounding and flips exact-equality decisions); see
//! the crate docs in ``../lib.rs`` for the full policy.
#![allow(clippy::suboptimal_flops)]

use std::collections::{HashMap, HashSet, hash_map::Entry};

/// Invariants of one decoded triangle mesh — the twin's
/// :class:`catpart.geometry.mesh.MeshStats` dataclass (frozen). Field
/// declaration order = the twin's construction order.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MeshStats {
    /// Distinct undirected edges.
    pub edge_count: usize,
    /// Every edge used at most twice.
    pub manifold: bool,
    /// Every edge used exactly twice.
    pub closed: bool,
    /// Each edge used once per direction.
    pub oriented: bool,
    /// Edges used exactly once.
    pub boundary_edges: usize,
}

/// Edge histogram and closure/orientation invariants (G3 soup_stats) —
/// the twin's :func:`catpart.geometry.mesh.mesh_stats`.
pub fn mesh_stats(triangles: &[(u32, u32, u32)]) -> MeshStats {
    let mut edges: HashMap<[u32; 2], (u32, u32)> =
        HashMap::with_capacity(triangles.len().saturating_mul(3) / 2);
    for &(a, b, c) in triangles {
        for (u, v) in [(a, b), (b, c), (c, a)] {
            if u <= v {
                edges.entry([u, v]).or_insert((0, 0)).0 += 1;
            } else {
                edges.entry([v, u]).or_insert((0, 0)).1 += 1;
            }
        }
    }

    let mut manifold = true;
    let mut closed = true;
    let mut oriented = true;
    let mut boundary_edges = 0usize;
    for (&[u, v], &(fwd, rev)) in &edges {
        let total = fwd + rev;
        if total == 1 {
            boundary_edges += 1;
            closed = false;
        } else if total != 2 {
            closed = false;
            if total > 2 {
                manifold = false;
            }
        }
        if oriented && u != v && fwd != rev {
            oriented = false;
        }
    }

    MeshStats {
        edge_count: edges.len(),
        manifold,
        closed,
        oriented,
        boundary_edges,
    }
}

/// How many of the ``n_vertices`` pool positions any triangle uses —
/// the twin's :func:`catpart.geometry.mesh.used_vertex_count`.
pub fn used_vertex_count(triangles: &[(u32, u32, u32)], n_vertices: usize) -> usize {
    let used: std::collections::HashSet<u32> = triangles
        .iter()
        .flat_map(|tri| [tri.0, tri.1, tri.2])
        .collect();
    (0..n_vertices)
        .filter(|i| used.contains(&(*i as u32)))
        .count()
}

// --- the emission guards (2026-11-18, #34) --------------------------------
//
// ONE topology lever and its area measures, shared by every emission
// site of the composite decode: the dup-pin weld, the extended-header
// records, the T3 relaxed loops and the primary-emit seam all admit
// units through `EdgeGuard`, and the seam's sliver rule reads the
// loop/store areas below.  They were composite-private helpers before
// the vote/guard split; the behavior is unchanged.

/// The undirected edge key (the mesh-stat edge histogram's key) —
/// twin: ``edge_key``.
#[inline]
pub fn edge_key(a: u32, b: u32) -> (u32, u32) {
    if a <= b { (a, b) } else { (b, a) }
}

/// Undirected edge-use histogram of a triangle list (the mesh
/// invariant's key; ``manifold`` == every value <= 2) — twin:
/// ``edge_uses``.
pub fn edge_uses(triangles: &[(u32, u32, u32)]) -> HashMap<(u32, u32), u32> {
    let mut uses: HashMap<(u32, u32), u32> = HashMap::new();
    for &(a, b, c) in triangles {
        for key in [edge_key(a, b), edge_key(b, c), edge_key(c, a)] {
            *uses.entry(key).or_insert(0) += 1;
        }
    }
    uses
}

/// The incremental manifold guard — ONE topology lever (twin:
/// ``EdgeGuard``).  `admit` is true when adding ``tris`` keeps every
/// undirected edge at two uses or fewer, in which case the edges are
/// folded in; a refused unit leaves the histogram untouched
/// (fail-closed, deterministic in record/loop order).  A caller that
/// deliberately KEEPS an over-using unit (the primary seam's
/// large-loop arm) folds it explicitly with `fold`.
#[derive(Clone, Default)]
pub struct EdgeGuard {
    /// The undirected edge-use histogram of the units emitted so far.
    pub uses: HashMap<(u32, u32), u32>,
}

impl EdgeGuard {
    /// The histogram of an already-emitted triangle list (the weld's
    /// starting state) — twin: ``EdgeGuard.from_triangles``.
    pub fn from_triangles(triangles: &[(u32, u32, u32)]) -> Self {
        let mut guard = Self {
            uses: HashMap::with_capacity(triangles.len().saturating_mul(2)),
        };
        guard.fold(triangles);
        guard
    }

    #[inline]
    fn decrement_edge(&mut self, edge: (u32, u32)) {
        if let Entry::Occupied(mut entry) = self.uses.entry(edge) {
            if *entry.get() <= 1 {
                entry.remove();
            } else {
                *entry.get_mut() -= 1;
            }
        }
    }

    /// True when adding ``tris`` keeps every undirected edge at two
    /// uses or fewer, in which case the edges are folded in (the
    /// accept arm); a refused unit leaves the histogram untouched —
    /// twin: ``_mesh_safe`` / ``admit``.
    pub fn admit(&mut self, tris: &[(u32, u32, u32)]) -> bool {
        for (tri_idx, &(a, b, c)) in tris.iter().enumerate() {
            let edges = [edge_key(a, b), edge_key(b, c), edge_key(c, a)];
            for (edge_idx, edge) in edges.into_iter().enumerate() {
                let count = self.uses.entry(edge).or_insert(0);
                if *count >= 2 {
                    for &prev in &edges[..edge_idx] {
                        self.decrement_edge(prev);
                    }
                    for &(pa, pb, pc) in &tris[..tri_idx] {
                        self.decrement_edge(edge_key(pa, pb));
                        self.decrement_edge(edge_key(pb, pc));
                        self.decrement_edge(edge_key(pc, pa));
                    }
                    return false;
                }
                *count += 1;
            }
        }
        true
    }

    /// Admit each non-conflicting triangle in order, refusing only those
    /// that would push an undirected edge past two uses — twin:
    /// ``EdgeGuard.admit_partial``.
    ///
    /// When `require_boundary` is true, the salvaged subset is kept only if
    /// at least one admitted triangle touches an undirected edge that had 1
    /// use (an open boundary edge) before this call; otherwise the admitted
    /// edges are unfolded and `(vec![], tris.len())` is returned.
    pub fn admit_partial(
        &mut self,
        tris: &[(u32, u32, u32)],
        require_boundary: bool,
    ) -> (Vec<(u32, u32, u32)>, usize) {
        let boundary_edges: Option<HashSet<(u32, u32)>> = if require_boundary {
            let set: HashSet<(u32, u32)> = tris
                .iter()
                .flat_map(|&(a, b, c)| [edge_key(a, b), edge_key(b, c), edge_key(c, a)])
                .filter(|edge| self.uses.get(edge).copied().unwrap_or(0) == 1)
                .collect();
            if set.is_empty() {
                return (Vec::new(), tris.len());
            }
            Some(set)
        } else {
            None
        };
        let mut admitted = Vec::with_capacity(tris.len());
        let mut refused = 0usize;
        for &tri in tris {
            if self.admit(&[tri]) {
                admitted.push(tri);
            } else {
                refused += 1;
            }
        }
        if let Some(boundary) = boundary_edges
            && !admitted.is_empty()
            && !admitted.iter().any(|&(a, b, c)| {
                [edge_key(a, b), edge_key(b, c), edge_key(c, a)]
                    .into_iter()
                    .any(|edge| boundary.contains(&edge))
            })
        {
            self.unfold(&admitted);
            return (Vec::new(), tris.len());
        }
        (admitted, refused)
    }

    /// Fold one unit's edge uses into the histogram (the accept arm of
    /// `admit`; the seam's keep arm) — twin: ``fold``.
    pub fn fold(&mut self, tris: &[(u32, u32, u32)]) {
        for &(a, b, c) in tris {
            for edge in [edge_key(a, b), edge_key(b, c), edge_key(c, a)] {
                *self.uses.entry(edge).or_insert(0) += 1;
            }
        }
    }

    /// Take one unit's edge uses out again — twin: ``unfold``.
    pub fn unfold(&mut self, tris: &[(u32, u32, u32)]) {
        for &(a, b, c) in tris {
            for edge in [edge_key(a, b), edge_key(b, c), edge_key(c, a)] {
                self.decrement_edge(edge);
            }
        }
    }
}

/// One triangle's area from the written points (mm²) — twin:
/// ``triangle_area``.
pub fn triangle_area(tri: (u32, u32, u32), points: &[(f64, f64, f64)]) -> f64 {
    let a = points[tri.0 as usize];
    let b = points[tri.1 as usize];
    let c = points[tri.2 as usize];
    let (ux, uy, uz) = (b.0 - a.0, b.1 - a.1, b.2 - a.2);
    let (vx, vy, vz) = (c.0 - a.0, c.1 - a.1, c.2 - a.2);
    let cx = uy * vz - uz * vy;
    let cy = uz * vx - ux * vz;
    let cz = ux * vy - uy * vx;
    0.5 * (cx * cx + cy * cy + cz * cz).sqrt()
}

/// A candidate loop's area (the sum over its emitted triangles) —
/// twin: ``loop_area``.
pub fn loop_area(tris: &[(u32, u32, u32)], points: &[(f64, f64, f64)]) -> f64 {
    tris.iter().map(|&tri| triangle_area(tri, points)).sum()
}

/// The assembled mesh's area — the primary seam's reference (the
/// store-level mesh area, so the rule is order-independent) — twin:
/// ``mesh_area``.
pub fn mesh_area(triangles: &[(u32, u32, u32)], points: &[(f64, f64, f64)]) -> f64 {
    triangles
        .iter()
        .map(|&tri| triangle_area(tri, points))
        .sum()
}

/// The pool coordinate extents as ``(min, max)`` triples — the twin's
/// :func:`catpart.geometry.mesh.bounding_box`. ``None`` mirrors the
/// twin's ``zip(*pool)`` unpacking ``ValueError`` on an empty pool —
/// unreachable on the clean decode path (the no-pool store raises
/// ``undecoded-variant`` before this line), surfaced by the caller as
/// the twin's unclassified crash (never a Fidelity match, §3.2).
pub fn bounding_box(pool: &[(f64, f64, f64)]) -> Option<([f64; 3], [f64; 3])> {
    if pool.is_empty() {
        return None;
    }
    let mut min = pool[0];
    let mut max = pool[0];
    for &(x, y, z) in &pool[1..] {
        if x < min.0 {
            min.0 = x;
        }
        if y < min.1 {
            min.1 = y;
        }
        if z < min.2 {
            min.2 = z;
        }
        if x > max.0 {
            max.0 = x;
        }
        if y > max.1 {
            max.1 = y;
        }
        if z > max.2 {
            max.2 = z;
        }
    }
    Some(([min.0, min.1, min.2], [max.0, max.1, max.2]))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_acceptance_seed_soup_is_a_closed_oriented_manifold() {
        // The G3 acceptance-seed measures (140 triangles, 210 edges,
        // closed manifold, oriented) reduce here to the closed
        // tetrahedron: 4 triangles, 6 edges, each used twice, every
        // edge once per direction, no boundary.
        let tetrahedron = vec![(0, 1, 2), (0, 3, 1), (1, 3, 2), (2, 3, 0)];
        let stats = mesh_stats(&tetrahedron);
        assert_eq!(stats.edge_count, 6);
        assert!(stats.manifold);
        assert!(stats.closed);
        assert!(stats.oriented);
        assert_eq!(stats.boundary_edges, 0);
    }

    #[test]
    fn open_shell_and_orientation_laws() {
        // One triangle: 3 boundary edges, not closed, manifold, and
        // NOT oriented (the twin's law: every directed edge needs its
        // reverse — boundary edges have none, Counter-missing = 0).
        let stats = mesh_stats(&[(0, 1, 2)]);
        assert_eq!(stats.edge_count, 3);
        assert!(stats.manifold);
        assert!(!stats.closed);
        assert!(!stats.oriented);
        assert_eq!(stats.boundary_edges, 3);
        // An edge used 3x: not manifold (the F8 measure).
        let overused = vec![(0, 1, 2), (1, 2, 3), (2, 1, 3)];
        let stats = mesh_stats(&overused);
        assert!(!stats.manifold);
        // The twin's oriented law: every directed edge needs its
        // reverse. Two identical triangles (an edge used twice in the
        // same direction) are NOT oriented; the two-sided sheet (both
        // windings once) IS — both are the twin's own semantics.
        let stats = mesh_stats(&[(0, 1, 2), (0, 1, 2)]);
        assert!(!stats.oriented);
        let stats = mesh_stats(&[(0, 1, 2), (0, 2, 1)]);
        assert!(stats.oriented);
    }

    #[test]
    fn empty_soup_is_vacuously_closed() {
        // Python's all() over an empty Counter: True on both laws.
        let stats = mesh_stats(&[]);
        assert!(stats.manifold);
        assert!(stats.closed);
        assert!(stats.oriented);
        assert_eq!(stats.edge_count, 0);
        assert_eq!(stats.boundary_edges, 0);
    }

    #[test]
    fn degenerate_self_loop_edges_preserve_orientation_parity() {
        // Single degenerate triangle (0, 0, 1): edges are (0, 0), (0, 1), (1, 0).
        // Self-loop (0, 0) satisfies directed[(0, 0)] == directed[(0, 0)] in baseline.
        let stats = mesh_stats(&[(0, 0, 1)]);
        assert_eq!(
            stats,
            MeshStats {
                edge_count: 2,
                manifold: true,
                closed: false,
                oriented: true,
                boundary_edges: 1,
            }
        );

        // Fully collapsed triangle (0, 0, 0): edge (0, 0) used 3 times.
        let stats = mesh_stats(&[(0, 0, 0)]);
        assert_eq!(
            stats,
            MeshStats {
                edge_count: 1,
                manifold: false,
                closed: false,
                oriented: true,
                boundary_edges: 0,
            }
        );

        // Two degenerate triangles sharing (0, 0) twice and (0, 1)/(1, 0) twice each.
        let stats = mesh_stats(&[(0, 0, 1), (1, 0, 0)]);
        assert_eq!(
            stats,
            MeshStats {
                edge_count: 2,
                manifold: false,
                closed: false,
                oriented: true,
                boundary_edges: 0,
            }
        );

        // Self-loop paired with an unoriented non-self-loop edge must still report oriented=false.
        let stats = mesh_stats(&[(0, 0, 1), (0, 1, 2)]);
        assert_eq!(
            stats,
            MeshStats {
                edge_count: 4,
                manifold: false,
                closed: false,
                oriented: false,
                boundary_edges: 3,
            }
        );
    }

    #[test]
    fn used_vertex_count_counts_referenced_positions() {
        // Positions 0..8; the triangles reference 0, 1, 2, 4: 4 used.
        assert_eq!(used_vertex_count(&[(0, 1, 2), (2, 1, 4)], 9), 4);
        assert_eq!(used_vertex_count(&[], 5), 0);
    }

    #[test]
    fn bounding_box_extremes_and_the_empty_pool_arm() {
        let pool = vec![(0.0, 10.0, -5.0), (20.0, 0.0, 60.0), (5.0, 100.0, 30.0)];
        let (min, max) = bounding_box(&pool).unwrap();
        assert_eq!(min, [0.0, 0.0, -5.0]);
        assert_eq!(max, [20.0, 100.0, 60.0]);
        // The twin's zip(*[]) ValueError arm.
        assert!(bounding_box(&[]).is_none());
    }

    #[test]
    fn edge_guard_admits_manifold_and_rolls_back_conflicts_without_zero_keys() {
        let base = [(0, 1, 2), (0, 2, 3)];
        let mut guard = EdgeGuard::from_triangles(&base);
        assert_eq!(guard.uses, edge_uses(&base));

        // Valid neighbor sharing boundary edge (0, 1) and (2, 3) is admitted.
        assert!(guard.admit(&[(0, 4, 1), (2, 5, 3)]));
        let expected_after_accept = edge_uses(&[(0, 1, 2), (0, 2, 3), (0, 4, 1), (2, 5, 3)]);
        assert_eq!(guard.uses, expected_after_accept);

        // Candidate with new edges followed by a conflict on (0, 2) (already at 2)
        // must be refused and leave `guard.uses` strictly identical (no 0-count keys).
        let before = guard.uses.clone();
        assert!(!guard.admit(&[(10, 11, 12), (11, 12, 13), (0, 6, 2)]));
        assert_eq!(guard.uses, before);
        assert!(guard.uses.values().all(|&c| c > 0));
    }

    #[test]
    fn edge_guard_rolls_back_internal_duplicates_and_degenerate_triangles() {
        // Internal duplicate edge used 3 times within one candidate.
        let mut guard = EdgeGuard::default();
        assert!(!guard.admit(&[(0, 1, 2), (0, 1, 3), (0, 1, 4)]));
        assert!(guard.uses.is_empty());

        // Degenerate triangle (0, 0, 0) uses edge (0, 0) 3 times in a single triangle.
        assert!(!guard.admit(&[(5, 6, 7), (0, 0, 0)]));
        assert!(guard.uses.is_empty());

        // Degenerate triangle (0, 0, 1) adds (0, 1) twice; collides when (0, 1) already has 1 use.
        let seed = [(0, 1, 2)];
        let mut guard = EdgeGuard::from_triangles(&seed);
        let before = guard.uses.clone();
        assert!(!guard.admit(&[(10, 11, 12), (0, 0, 1)]));
        assert_eq!(guard.uses, before);
    }

    #[test]
    fn edge_guard_fold_and_unfold_round_trip() {
        let first = [(0, 1, 2), (0, 2, 3)];
        let extra = [(0, 1, 4), (4, 5, 6)];
        let mut guard = EdgeGuard::from_triangles(&first);
        let before = guard.uses.clone();

        guard.fold(&extra);
        assert_eq!(guard.uses.get(&(0, 1)), Some(&2));
        assert_eq!(guard.uses.get(&(4, 5)), Some(&1));

        guard.unfold(&extra);
        assert_eq!(guard.uses, before);
        assert!(guard.uses.values().all(|&c| c > 0));
    }
}
