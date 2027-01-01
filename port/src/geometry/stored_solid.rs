//! The geometry of one B-rep store: its solid model, surfaces, forms and edges.
//!
//! Twin of the reading half of ``catpart/brep/stored_solid.py`` (``Store``)
//! and of ``catpart/brep/stored_topology.py`` (``Topology``).  The STEP writer
//! has no twin.  Where Python raises ``Unread`` this gives [`Fail::Unread`];
//! any other Python exception is [`Fail::Broken`], which nothing catches.

// The loops and the negated comparisons are the twin's (NaN fails a law as it
// does there).
#![allow(
    clippy::neg_cmp_op_on_partial_ord,
    clippy::needless_range_loop,
    clippy::type_complexity
)]

use std::collections::HashMap;
use std::f64::consts::PI;
use std::rc::Rc;

use crate::bytes::{f64_le, i16_le, i32_le, u32_le};
use crate::geometry::e5_planar::{self, fsum, py_dist, py_sum, quintic_coeffs};
use crate::geometry::e5_tokens::{self, TagMode};
use crate::geometry::stored_math as math;
use crate::geometry::stored_sweeps::{
    self as sweeps, Curve3, Grid, P3, Patch, StoredCurve, Sweep, SweepKind, bisect_right, cross,
    f64s, hypot, u32_at,
};
use crate::sort::SharedSort;

pub(crate) type P2 = [f64; 2];

const EDGE: u16 = 0x1FF;
const FACE: u16 = 0x200;
const CELL: u16 = 0x201;
const SHELL: u16 = 0x208;
const LOOP: u16 = 0x209;
const LUMP: u16 = 0x20D;
const BODY: u16 = 0x1F4;
const BOTH_SIDES: i16 = 3;
const MAX_USES_PER_RECORD: usize = 30;

const PARAMETER: i32 = 0x0E;
const LINE_FORM: u8 = 0x96;
const ARC_FORM: u8 = 0x97;
const ELLIPSE_FORM: u8 = 0x98;
const SPLINE_FORM: u8 = 0xA0;
const BSPLINE_FORM: u8 = 0xAA;
pub(crate) const PLANE: i32 = 0xC8;
pub(crate) const CYLINDER: i32 = 0xC9;
const CONE: i32 = 0xCA;
pub(crate) const SPHERE: i32 = 0xCB;
pub(crate) const TORUS: i32 = 0xCC;
const EXTRUSION: i32 = 0xD2;
const REVOLUTION: i32 = 0xD3;
const NURBS: i32 = 0xE7;
const OFFSET: i32 = 0xD7;
const FILLET: i32 = 0xD8;
const RULED: i32 = 0xF3;
const MOVED: i32 = 0x3D;

pub(crate) const VERTEX_TOL_MM: f64 = 5e-2;
const CURVE_TOL_MM: f64 = 1e-5;
const RULE_3_MM: f64 = 1e-3;
const FOLLOW_SAMPLES: usize = 16;
const FOLLOW_STEPS: usize = 64;
const OFFSET_NURBS_TOL_MM: f64 = 1e-4;
const OFFSET_NURBS_MAX_GRID: usize = 25;
/// Records that name records, deeper than this, are a loop (Python stops at
/// its recursion limit).
const MAX_NESTING: usize = 64;

#[derive(Debug, Clone)]
pub(crate) enum Fail {
    Unread(&'static str),
    Broken,
}

pub(crate) type Read<T> = Result<T, Fail>;

pub(crate) fn need(condition: bool, reason: &'static str) -> Read<()> {
    if condition {
        Ok(())
    } else {
        Err(Fail::Unread(reason))
    }
}

fn some<T>(value: Option<T>) -> Read<T> {
    value.ok_or(Fail::Broken)
}

/// ``_dot`` of the exact reader: Python's ``sum`` of the products.
pub(crate) fn dot(a: &P3, b: &P3) -> f64 {
    py_sum(&[a[0] * b[0], a[1] * b[1], a[2] * b[2]])
}

fn along(origin: &P3, steps: &[(f64, P3)]) -> P3 {
    std::array::from_fn(|i| {
        let parts: Vec<f64> = steps.iter().map(|(step, axis)| step * axis[i]).collect();
        origin[i] + py_sum(&parts)
    })
}

/// The one hash table of the exact reader and its mesher: each key type that
/// reaches a ``HashMap`` costs its own copy in ``port_bg.wasm``.  A removed
/// entry keeps its slot.
pub(crate) struct Table<V> {
    index: HashMap<u128, u32>,
    items: Vec<Option<V>>,
}

impl<V> Table<V> {
    pub(crate) fn new() -> Self {
        Self {
            index: HashMap::new(),
            items: Vec::new(),
        }
    }

    pub(crate) fn len(&self) -> usize {
        self.items.len()
    }

    fn slot(&self, key: u128) -> Option<usize> {
        self.index.get(&key).map(|&i| i as usize)
    }

    pub(crate) fn get(&self, key: u128) -> Option<&V> {
        self.items[self.slot(key)?].as_ref()
    }

    pub(crate) fn get_mut(&mut self, key: u128) -> Option<&mut V> {
        let slot = self.slot(key)?;
        self.items[slot].as_mut()
    }

    pub(crate) fn contains(&self, key: u128) -> bool {
        self.get(key).is_some()
    }

    pub(crate) fn insert(&mut self, key: u128, value: V) {
        match self.slot(key) {
            Some(slot) => self.items[slot] = Some(value),
            None => {
                self.index.insert(key, self.items.len() as u32);
                self.items.push(Some(value));
            }
        }
    }

    pub(crate) fn remove(&mut self, key: u128) -> Option<V> {
        let slot = self.slot(key)?;
        self.items[slot].take()
    }

    pub(crate) fn values(&self) -> impl Iterator<Item = &V> {
        self.items.iter().flatten()
    }
}

/// One record: its id, whole class and payload.
pub(crate) type Record<'a> = (u32, u16, &'a [u8]);

/// The records of one store, by id.
pub(crate) struct Records<'a> {
    list: Vec<Record<'a>>,
}

impl<'a> Records<'a> {
    /// ``list`` names each id once.
    pub(crate) fn new(mut list: Vec<Record<'a>>) -> Self {
        list.shared_sort_by_key(|r| r.0);
        Self { list }
    }

    fn get(&self, record_id: u32) -> Option<(u16, &'a [u8])> {
        let at = self.list.binary_search_by_key(&record_id, |r| r.0).ok()?;
        Some((self.list[at].1, self.list[at].2))
    }
}

/// An ordered pair as one number.
pub(crate) fn pack(a: u32, b: u32) -> u64 {
    u64::from(a) << 32 | u64::from(b)
}

// -- the solid model ----------------------------------------------------------

#[derive(Clone)]
pub(crate) struct Shell {
    pub record_id: u32,
    side: i16,
    /// The id of each face.
    pub faces: Vec<u32>,
    /// For each edge, its sense in every face of the shell that has it.
    pub edges: Vec<u32>,
    closed: bool,
}

type Parts<'a> = Option<Rc<(Vec<u32>, &'a [u8])>>;
type Uses = Option<Rc<Vec<(u32, i16)>>>;
type Shells = Option<Rc<Vec<Rc<Shell>>>>;

pub(crate) struct Topology<'a> {
    records: Rc<Records<'a>>,
    uses_left: usize,
    parts: Table<Parts<'a>>,
    loops: Table<Uses>,
    shells: Table<Option<Rc<Shell>>>,
    cells: Table<Shells>,
}

fn senses(tail: &[u8], count: usize, extra: usize) -> Option<Vec<i16>> {
    let (found, at) = e5_tokens::compact(tail, 0, TagMode::All)?;
    if found as usize != count || tail.len() != at + 2 * (count + extra) {
        return None;
    }
    Some(
        (0..count + extra)
            .map(|i| i16_le(tail, at + 2 * i))
            .collect(),
    )
}

impl<'a> Topology<'a> {
    fn new(records: Rc<Records<'a>>) -> Self {
        let uses_left = MAX_USES_PER_RECORD * records.list.len();
        Self {
            records,
            uses_left,
            parts: Table::new(),
            loops: Table::new(),
            shells: Table::new(),
            cells: Table::new(),
        }
    }

    fn class(&self, record_id: u32) -> Option<u16> {
        self.records.get(record_id).map(|r| r.0)
    }

    pub(crate) fn parts(&mut self, record_id: u32, class: u16) -> Parts<'a> {
        let key = u128::from(pack(record_id, u32::from(class)));
        if let Some(found) = self.parts.get(key) {
            return found.clone();
        }
        let found = self.read_parts(record_id, class);
        self.parts.insert(key, found.clone());
        found
    }

    fn read_parts(&self, record_id: u32, class: u16) -> Parts<'a> {
        let (kind, payload) = self.records.get(record_id)?;
        if kind != class {
            return None;
        }
        let (ids, end) = e5_tokens::references(payload, TagMode::All)?;
        if class != LOOP {
            let mut unique = ids.clone();
            unique.shared_sort();
            if unique.windows(2).any(|w| w[0] == w[1]) {
                return None;
            }
        }
        Some(Rc::new((ids, &payload[end..])))
    }

    pub(crate) fn edge_uses(&mut self, record_id: u32) -> Uses {
        let key = u128::from(record_id);
        if let Some(found) = self.loops.get(key) {
            return found.clone();
        }
        let found = self.read_loop(record_id).map(Rc::new);
        self.loops.insert(key, found.clone());
        found
    }

    fn read_loop(&mut self, record_id: u32) -> Option<Vec<(u32, i16)>> {
        let parts = self.parts(record_id, LOOP)?;
        let (ids, tail) = (&parts.0, parts.1);
        let count = ids.len() / 2;
        let (found, at) = e5_tokens::compact(tail, 0, TagMode::All)?;
        if count == 0 || found as usize != count || tail.len() < at + 2 + 6 * count {
            return None;
        }
        let mut edges = Vec::with_capacity(count);
        for i in 0..count {
            let edge_id = ids[2 * i + 1];
            let sense = i16_le(tail, at + 2 + 2 * (3 * i + 2));
            if !(sense == 1 || sense == -1) || self.class(edge_id) != Some(EDGE) {
                return None;
            }
            edges.push((edge_id, sense));
        }
        Some(edges)
    }

    fn shell(&mut self, record_id: u32) -> Option<Rc<Shell>> {
        let key = u128::from(record_id);
        if let Some(found) = self.shells.get(key) {
            return found.clone();
        }
        let found = self.read_shell(record_id).map(Rc::new);
        self.shells.insert(key, found.clone());
        found
    }

    fn read_shell(&mut self, record_id: u32) -> Option<Shell> {
        let parts = self.parts(record_id, SHELL)?;
        let (ids, tail) = (&parts.0, parts.1);
        if ids.is_empty() {
            return None;
        }
        let numbers = senses(tail, ids.len(), 2)?;
        let side = numbers[0];
        let face_senses = &numbers[1..=ids.len()];
        if !(side == 1 || side == -1 || side == BOTH_SIDES)
            || face_senses.iter().any(|&s| s != 1 && s != -1)
        {
            return None;
        }
        let mut edges: Vec<u32> = Vec::new();
        let mut uses: Table<i64> = Table::new();
        for (&face_id, &sense) in ids.iter().zip(face_senses) {
            let face = self.parts(face_id, FACE)?;
            if face.1.len() < 2 || face.0.len() < 2 {
                return None;
            }
            let own = i16_le(face.1, 0);
            if own != 1 && own != -1 {
                return None;
            }
            for &loop_id in &face.0[1..] {
                let found = self.edge_uses(loop_id)?;
                self.uses_left = self.uses_left.checked_sub(found.len())?;
                for &(edge_id, edge_sense) in found.iter() {
                    let add = i64::from(edge_sense) * i64::from(own) * i64::from(sense);
                    match uses.get_mut(u128::from(edge_id)) {
                        Some(total) => *total += add,
                        None => {
                            edges.push(edge_id);
                            uses.insert(u128::from(edge_id), add);
                        }
                    }
                }
            }
        }
        let closed = !edges.is_empty() && uses.values().all(|&sum| sum == 0);
        Some(Shell {
            record_id,
            side,
            faces: ids.clone(),
            edges,
            closed,
        })
    }

    /// The shells of a cell, when all of them are closed.
    fn cell(&mut self, record_id: u32) -> Shells {
        let key = u128::from(record_id);
        if let Some(found) = self.cells.get(key) {
            return found.clone();
        }
        let found = self.read_cell(record_id).map(Rc::new);
        self.cells.insert(key, found.clone());
        found
    }

    fn read_cell(&mut self, record_id: u32) -> Option<Vec<Rc<Shell>>> {
        let parts = self.parts(record_id, CELL)?;
        if parts.0.is_empty() || !parts.1.is_empty() {
            return None;
        }
        let mut shells = Vec::new();
        for &shell_id in &parts.0 {
            let shell = self.shell(shell_id)?;
            if shell.side == BOTH_SIDES || !shell.closed {
                return None;
            }
            shells.push(shell);
        }
        Some(shells)
    }

    /// The shells of a lump whose cells are all closed.
    fn lump(&mut self, record_id: u32) -> Option<Vec<Rc<Shell>>> {
        let parts = self.parts(record_id, LUMP)?;
        let (ids, tail) = (&parts.0, parts.1);
        if ids.is_empty()
            || tail.len() != 6
            || u32_le(tail, 0) as usize != ids.len()
            || i16_le(tail, 4) != 3
        {
            return None;
        }
        let mut shells = Vec::new();
        for &cell_id in ids {
            shells.extend(self.cell(cell_id)?.iter().cloned());
        }
        Some(shells)
    }

    /// The one shell of the solid with the most faces, or None when that is not one.
    pub(crate) fn largest(&mut self) -> Option<Rc<Shell>> {
        let mut lumps: Table<Shells> = Table::new();
        let mut found: Vec<Rc<Shell>> = Vec::new();
        let records = self.records.clone();
        // Every lump is read before a body with two shells ends the search, in
        // the order of the ids, because each read takes from ``uses_left``.
        let mut two = false;
        for &(record_id, _, _) in &records.list {
            let Some(body) = self.parts(record_id, BODY) else {
                continue;
            };
            let mut shells: Vec<Rc<Shell>> = Vec::new();
            let mut whole = true;
            let mut named = 0;
            for &lump_id in &body.0 {
                if self.class(lump_id) != Some(LUMP) {
                    continue;
                }
                named += 1;
                let key = u128::from(lump_id);
                let read = match lumps.get(key) {
                    Some(read) => read.clone(),
                    None => {
                        let read = self.lump(lump_id).map(Rc::new);
                        lumps.insert(key, read.clone());
                        read
                    }
                };
                match read {
                    Some(read) => shells.extend(read.iter().cloned()),
                    None => whole = false,
                }
            }
            if named == 0 || !whole {
                continue;
            }
            if shells.len() != 1 {
                two = true;
            } else if !found.iter().any(|s| s.record_id == shells[0].record_id) {
                found.push(shells[0].clone());
            }
        }
        if two {
            return None;
        }
        let most = found.iter().map(|s| s.faces.len()).max().unwrap_or(0);
        let mut largest = found.iter().filter(|s| s.faces.len() == most);
        match (largest.next(), largest.next()) {
            (Some(shell), None) => Some(shell.clone()),
            _ => None,
        }
    }
}

// -- surfaces -----------------------------------------------------------------

/// The frame of an analytic surface: origin, U, V, W and the numbers of the class.
#[derive(Clone, Copy)]
pub(crate) struct Axes {
    pub origin: P3,
    pub u: P3,
    pub v: P3,
    pub w: P3,
    pub numbers: [f64; 2],
}

#[derive(Clone)]
pub(crate) enum Frame {
    Axes(Axes),
    Grid(Rc<Grid>),
    Nothing,
}

type PointFn = Rc<dyn Fn(f64, f64) -> P3>;

#[derive(Clone)]
pub(crate) struct Surface {
    pub kind: i32,
    pub point: PointFn,
    pub frame: Frame,
    pub scales: [Option<f64>; 2],
    flipped: bool,
    patch: Option<Rc<Grid>>,
}

impl Surface {
    fn new(kind: i32, point: PointFn, frame: Frame) -> Self {
        Self {
            kind,
            point,
            frame,
            scales: [None, None],
            flipped: false,
            patch: None,
        }
    }

    pub(crate) fn at(&self, u: f64, v: f64) -> P3 {
        (self.point)(u, v)
    }

    pub(crate) fn axes(&self) -> Option<&Axes> {
        match &self.frame {
            Frame::Axes(axes) => Some(axes),
            _ => None,
        }
    }

    fn grid(&self) -> Option<&Rc<Grid>> {
        match &self.frame {
            Frame::Grid(grid) => Some(grid),
            _ => None,
        }
    }
}

fn axes(origin: P3, u: P3, v: P3, w: P3, numbers: [f64; 2]) -> Frame {
    Frame::Axes(Axes {
        origin,
        u,
        v,
        w,
        numbers,
    })
}

fn orthonormal(list: &[P3]) -> bool {
    list.iter().all(|a| (dot(a, a) - 1.0).abs() <= 1e-9)
        && list
            .iter()
            .enumerate()
            .all(|(i, a)| list[i + 1..].iter().all(|b| dot(a, b).abs() <= 1e-9))
}

fn p3(values: &[f64], at: usize) -> P3 {
    [values[at], values[at + 1], values[at + 2]]
}

fn finite(values: &[f64]) -> bool {
    values.iter().all(|v| v.is_finite())
}

fn plane_surface(origin: P3, u: P3, v: P3, w: P3) -> Surface {
    Surface::new(
        PLANE,
        Rc::new(move |a, b| along(&origin, &[(a, u), (b, v)])),
        axes(origin, u, v, w, [0.0; 2]),
    )
}

fn plane(payload: &[u8]) -> Option<Surface> {
    if payload.len() < 90 || payload[0] != 0x80 {
        return None;
    }
    let origin = f64s(payload, 1, 3)?;
    let axis: Vec<f64> = if payload.len() == 121 {
        f64s(payload, 25, 6)?
    } else {
        let zeros = payload[25];
        let stored: Vec<usize> = (0..6).filter(|i| zeros >> i & 1 == 0).collect();
        if zeros >> 6 != 0 || payload.len() != 74 + 8 * stored.len() {
            return None;
        }
        let values = f64s(payload, 26, stored.len() + 2)?;
        if values[stored.len()..] != [1.0, 1.0] {
            return None;
        }
        let mut axis = vec![0.0; 6];
        for (&index, &value) in stored.iter().zip(&values) {
            axis[index] = value;
        }
        axis
    };
    let (origin, u, v) = (p3(&origin, 0), p3(&axis, 0), p3(&axis, 3));
    if !finite(&origin)
        || !finite(&axis)
        || (dot(&u, &u) - 1.0).abs() > 1e-9
        || (dot(&v, &v) - 1.0).abs() > 1e-9
        || dot(&u, &v).abs() > 1e-9
    {
        return None;
    }
    Some(plane_surface(origin, u, v, cross(&u, &v)))
}

fn cylinder_point(origin: P3, u: P3, v: P3, w: P3, radius: f64, scale: f64) -> PointFn {
    Rc::new(move |a, b| {
        let (x, y) = (radius * math::cos(a / scale), radius * math::sin(a / scale));
        along(&origin, &[(x, u), (y, v), (b, w)])
    })
}

fn cylinder(payload: &[u8]) -> Option<Surface> {
    if !(payload.len() == 129 || payload.len() == 137) || payload[0] != 0x80 {
        return None;
    }
    let n = f64s(payload, 1, 16)?;
    let (origin, u, v) = (p3(&n, 0), p3(&n, 3), p3(&n, 6));
    let (radius, turn) = (n[9], n[14]);
    if !finite(&n) || !orthonormal(&[u, v]) || radius.min(turn) <= 0.0 || n[15] != 1.0 {
        return None;
    }
    let w = cross(&u, &v);
    let scale = radius / turn;
    let mut surface = Surface::new(
        CYLINDER,
        cylinder_point(origin, u, v, w, radius, scale),
        axes(origin, u, v, w, [radius, 0.0]),
    );
    surface.scales = [Some(scale), None];
    Some(surface)
}

fn cone(payload: &[u8]) -> Option<Surface> {
    if payload.len() != 185 || payload[0] != 0x80 {
        return None;
    }
    let n = f64s(payload, 1, 23)?;
    let (origin, u, v, w) = (p3(&n, 0), p3(&n, 3), p3(&n, 6), p3(&n, 9));
    let (wall, radius, v_high, scale) = (n[12], n[13], n[17], n[18]);
    if !finite(&n)
        || !orthonormal(&[u, v, w])
        || !(0.0 < wall && wall < PI / 2.0)
        || radius < -1e-9
        || scale <= 0.0
        || n[19] != 1.0
        || n[20] != 0.0
    {
        return None;
    }
    let (out, up) = (math::cos(wall), math::sin(wall));
    let point: PointFn = Rc::new(move |a, b| {
        let ring = radius + b * out;
        let (x, y) = (ring * math::cos(a / scale), ring * math::sin(a / scale));
        along(&origin, &[(x, u), (y, v), (b * up, w)])
    });
    // A written cone needs a radius, so its origin leaves the tip.
    let away = if 0.0 < v_high && v_high < 1e5 && radius < 1e-3 {
        v_high
    } else {
        0.0
    };
    let moved = along(&origin, &[(away * up, w)]);
    let mut surface = Surface::new(
        CONE,
        point,
        axes(moved, u, v, w, [wall, radius + away * out]),
    );
    surface.scales = [Some(scale), None];
    surface.flipped = dot(&cross(&u, &v), &w) < 0.0;
    Some(surface)
}

/// ``e5_planar._sphere_point``, on the same bits everywhere.
fn sphere_point(basis: &e5_planar::SphereBasis, u: f64, v: f64) -> P3 {
    let (theta, phi) = (u / basis.radius, v / basis.radius);
    let ring = basis.radius * math::cos(phi);
    let axial = basis.radius * math::sin(phi);
    let (cos, sin) = (math::cos(theta), math::sin(theta));
    std::array::from_fn(|i| {
        basis.origin[i]
            + ring * (cos * basis.u_axis[i] + sin * basis.v_axis[i])
            + axial * basis.w_axis[i]
    })
}

fn sphere(payload: &[u8]) -> Option<Surface> {
    let basis = e5_planar::sphere_basis(payload)?;
    let (origin, u, v, w, radius) = (
        basis.origin,
        basis.u_axis,
        basis.v_axis,
        basis.w_axis,
        basis.radius,
    );
    let mut surface = Surface::new(
        SPHERE,
        Rc::new(move |a, b| sphere_point(&basis, a, b)),
        axes(origin, u, v, w, [radius, 0.0]),
    );
    surface.scales = [Some(radius), Some(radius)];
    Some(surface)
}

#[allow(clippy::too_many_arguments)]
fn torus_surface(
    origin: P3,
    u: P3,
    v: P3,
    w: P3,
    major: f64,
    minor: f64,
    scales: P2,
    turn: P2,
    tube: P2,
) -> Read<Option<Surface>> {
    let mut patch = None;
    if minor >= major {
        // The tube crosses its axis; the limits of the record keep to one side.
        if !(0.0 < turn[1] - turn[0] && turn[1] - turn[0] <= 2.0 * PI * (1.0 + 1e-7))
            || !(0.0 < tube[1] - tube[0] && tube[1] - tube[0] < 2.0 * PI)
        {
            return Ok(None);
        }
        let (knots, arc) = turns(tube[0], tube[1])?;
        let profile = Profile {
            degree: 2,
            poles: arc
                .iter()
                .map(|&[x, y, _]| along(&origin, &[(major + minor * x, u), (minor * y, w)]))
                .collect(),
            multiplicities: arc_multiplicities(knots.len()),
            knots,
            weights: arc.iter().map(|a| a[2]).collect(),
        };
        patch = Some(Rc::new(revolved(&profile, origin, u, v, w, turn)?));
    }
    let point = torus_point(origin, u, v, w, major, minor, scales);
    let mut surface = Surface::new(TORUS, point, axes(origin, u, v, w, [major, minor]));
    surface.scales = [Some(scales[0]), Some(scales[1])];
    let left_handed = dot(&cross(&u, &v), &w) < 0.0;
    surface.flipped = left_handed != patch.is_some();
    surface.patch = patch;
    Ok(Some(surface))
}

fn torus_point(origin: P3, u: P3, v: P3, w: P3, major: f64, minor: f64, scales: P2) -> PointFn {
    Rc::new(move |a, b| {
        let (angle, around) = (a / scales[0], b / scales[1]);
        let ring = major + minor * math::cos(around);
        let (x, y) = (ring * math::cos(angle), ring * math::sin(angle));
        along(&origin, &[(x, u), (y, v), (minor * math::sin(around), w)])
    })
}

fn torus(payload: &[u8]) -> Read<Option<Surface>> {
    if payload.len() != 201 || payload[0] != 0x80 {
        return Ok(None);
    }
    let n = some(f64s(payload, 1, 25))?;
    let (origin, u, v, w) = (p3(&n, 0), p3(&n, 3), p3(&n, 6), p3(&n, 9));
    let (major, minor) = (n[12], n[13]);
    let scales = [n[22], n[23]];
    if !finite(&n)
        || !orthonormal(&[u, v, w])
        || major.min(minor).min(scales[0]).min(scales[1]) <= 0.0
    {
        return Ok(None);
    }
    torus_surface(
        origin,
        u,
        v,
        w,
        major,
        minor,
        scales,
        [n[14], n[15]],
        [n[18], n[19]],
    )
}

fn spline_surface(grid: Grid) -> Read<Surface> {
    let patch = some(Patch::new(&grid))?;
    let (u_low, u_high) = (grid.u_knots[0], grid.u_knots[grid.u_knots.len() - 1]);
    let (v_low, v_high) = (grid.v_knots[0], grid.v_knots[grid.v_knots.len() - 1]);
    Ok(Surface::new(
        NURBS,
        Rc::new(move |u, v| patch.point(clamp(u, u_low, u_high), clamp(v, v_low, v_high))),
        Frame::Grid(Rc::new(grid)),
    ))
}

/// ``min(max(x, low), high)``.
pub(crate) fn clamp(x: f64, low: f64, high: f64) -> f64 {
    let raised = if low > x { low } else { x };
    if high < raised { high } else { raised }
}

fn nurbs(payload: &[u8]) -> Read<Option<Surface>> {
    let mut lanes = Vec::new();
    let mut offset = 1usize;
    for _ in 0..2 {
        if offset + 20 > payload.len() {
            return Ok(None);
        }
        let degree = u32_le(payload, offset) as usize;
        let count = u32_le(payload, offset + 12) as usize;
        offset += 20;
        if !(1..=15).contains(&degree) || count < 2 || count > (payload.len() - offset) / 12 {
            return Ok(None);
        }
        let knots = some(f64s(payload, offset, count))?;
        let multiplicities: Vec<u64> = (0..count)
            .map(|i| u64::from(u32_le(payload, offset + 8 * count + 4 * i)))
            .collect();
        offset += 12 * count;
        if knots.windows(2).any(|k| !(k[0] < k[1])) || multiplicities.contains(&0) {
            return Ok(None);
        }
        let poles = multiplicities.iter().sum::<u64>() as i64 - degree as i64 - 1;
        lanes.push((degree, knots, multiplicities, poles));
    }
    let marker = &payload[offset..payload.len().min(offset + 2)];
    offset += 2;
    let (rows, columns) = (lanes[0].3, lanes[1].3);
    let rational = marker == b"\x01\x00";
    if rows.min(columns) < 2 || (!rational && marker != b"\x00\x00") {
        return Ok(None);
    }
    let (rows, columns) = (rows as usize, columns as usize);
    let Some(size) = rows.checked_mul(columns).filter(|&s| s <= payload.len()) else {
        return Ok(None);
    };
    if offset + if rational { 32 } else { 24 } * size > payload.len() {
        return Ok(None);
    }
    let numbers = some(f64s(payload, offset, 3 * size))?;
    if !finite(&numbers) {
        return Ok(None);
    }
    let weights = if rational {
        let weights = some(f64s(payload, offset + 24 * size, size))?;
        if !weights.iter().all(|w| w.is_finite() && *w > 0.0) {
            return Ok(None);
        }
        Some(weights.chunks(columns).map(<[f64]>::to_vec).collect())
    } else {
        None
    };
    let control = numbers
        .chunks(3 * columns)
        .map(|row| row.chunks(3).map(|p| p3(p, 0)).collect())
        .collect();
    let (v_degree, v_knots, v_multiplicities, _) = some(lanes.pop())?;
    let (u_degree, u_knots, u_multiplicities, _) = some(lanes.pop())?;
    spline_surface(Grid {
        u_degree,
        v_degree,
        control,
        weights,
        u_knots,
        u_multiplicities,
        v_knots,
        v_multiplicities,
    })
    .map(Some)
}

fn stored_sweep(kind: i32, payload: &[u8]) -> Option<(Sweep, Option<P2>)> {
    let sweep_kind = if kind == FILLET {
        SweepKind::Fillet
    } else {
        SweepKind::Ruled
    };
    for start in [0, 1] {
        let body = &payload[payload.len().min(start)..];
        let found = sweeps::read_plain_sweep(sweep_kind, body).or_else(|| {
            if kind == FILLET {
                sweeps::open_fillet(body)
            } else {
                None
            }
        });
        if let Some(found) = found {
            return Some((found, sweeps::sweep_section(sweep_kind, body)));
        }
    }
    None
}

/// The limits of both parameters of a fillet or a ruled surface.
pub(crate) fn swept_limits(kind: i32, payload: &[u8]) -> Option<[f64; 4]> {
    let (sweep, section) = stored_sweep(kind, payload)?;
    let [low, high] = section?;
    Some([
        sweep.knots[0],
        sweep.knots[sweep.knots.len() - 1],
        low,
        high,
    ])
}

fn transposed<T: Copy>(rows: &[Vec<T>]) -> Vec<Vec<T>> {
    let width = rows.iter().map(Vec::len).min().unwrap_or(0);
    (0..width)
        .map(|i| rows.iter().map(|row| row[i]).collect())
        .collect()
}

/// A fillet or a ruled surface, as the B-spline that it is.
fn swept(kind: i32, payload: &[u8]) -> Read<Option<Surface>> {
    let Some((sweep, section)) = stored_sweep(kind, payload) else {
        return Ok(None);
    };
    let [first, last] = some(section)?;
    if !(first < last) {
        return Ok(None);
    }
    let given = sweep.params();
    let written = spline_surface(Grid {
        u_degree: given.v_degree,
        v_degree: given.u_degree,
        control: transposed(&given.control),
        weights: given.weights.as_deref().map(transposed),
        u_knots: given.v_knots,
        u_multiplicities: given.v_multiplicities,
        v_knots: vec![first, last],
        v_multiplicities: given.u_multiplicities,
    })?;
    if kind == RULED {
        return Ok(Some(written));
    }
    let under = written.point.clone();
    let mut surface = written;
    surface.point = Rc::new(move |u, v| {
        let mut share = clamp((v - first) / (last - first), 0.0, 1.0);
        if 0.0 < share && share < 1.0 {
            let half = 0.5 * sweep.value(u, 9);
            if half > 0.0 {
                let (before, after) = (math::sin(share * half), math::sin((1.0 - share) * half));
                share = before / (before + after);
            }
        }
        under(u, first + share * (last - first))
    });
    Ok(Some(surface))
}

/// A rolling-ball fillet too wide for a B-spline, by its arcs; v is a share of
/// the angle (``stored_mesh._wide_fillet``).
fn wide_fillet(payload: &[u8]) -> Option<Surface> {
    let mut found = None;
    let mut body = payload;
    for start in [0, 1] {
        body = &payload[payload.len().min(start)..];
        found = sweeps::read_sweep(SweepKind::Fillet, body, 179.0);
        if found.is_some() {
            break;
        }
    }
    let sweep = found?;
    let [low, high] = sweeps::sweep_section(SweepKind::Fillet, body)?;
    if !(low < high) {
        return None;
    }
    let point: PointFn = Rc::new(move |u, v| {
        let (start, end) = (sweep.knots[0], sweep.knots[sweep.knots.len() - 1]);
        let u = clamp(u, start, end);
        let n: [f64; 10] = std::array::from_fn(|i| sweep.value(u, i));
        let (first, second, centre) = (p3(&n, 0), p3(&n, 3), p3(&n, 6));
        let angle = n[9];
        let turned = clamp((v - low) / (high - low), 0.0, 1.0) * angle;
        if math::sin(angle) <= 0.0 {
            return first;
        }
        let one = math::sin(angle - turned) / math::sin(angle);
        let two = math::sin(turned) / math::sin(angle);
        std::array::from_fn(|k| {
            centre[k] + one * (first[k] - centre[k]) + two * (second[k] - centre[k])
        })
    });
    Some(Surface::new(FILLET, point, Frame::Nothing))
}

/// A surface after a move: the images of the three axes, and where the origin goes.
fn moved(base: Surface, move_bytes: &[u8]) -> Option<Surface> {
    if move_bytes.len() != 96 {
        return None;
    }
    let n = f64s(move_bytes, 0, 12)?;
    let basis = [p3(&n, 0), p3(&n, 3), p3(&n, 6)];
    let place = p3(&n, 9);
    if !finite(&n)
        || !orthonormal(&basis)
        || py_dist(&cross(&basis[0], &basis[1]), &basis[2]) > 1e-9
    {
        return None;
    }
    let turn = move |from: &P3, point: &P3| -> P3 {
        along(
            from,
            &[
                (point[0], basis[0]),
                (point[1], basis[1]),
                (point[2], basis[2]),
            ],
        )
    };
    let grid = |grid: &Rc<Grid>| -> Rc<Grid> {
        let mut out = Grid::clone(grid);
        for pole in out.control.iter_mut().flatten() {
            *pole = turn(&place, pole);
        }
        Rc::new(out)
    };
    let frame = match &base.frame {
        Frame::Nothing => Frame::Nothing,
        Frame::Grid(found) => Frame::Grid(grid(found)),
        Frame::Axes(a) => axes(
            turn(&place, &a.origin),
            turn(&[0.0; 3], &a.u),
            turn(&[0.0; 3], &a.v),
            turn(&[0.0; 3], &a.w),
            a.numbers,
        ),
    };
    let patch = base.patch.as_ref().map(grid);
    let under = base.point.clone();
    Some(Surface {
        point: Rc::new(move |u, v| turn(&place, &under(u, v))),
        frame,
        patch,
        ..base
    })
}

// -- offsets ------------------------------------------------------------------

fn basis_row(knots: &[f64], degree: usize, count: usize, t: f64) -> Vec<f64> {
    let mut row = vec![0.0; count];
    if t <= knots[degree] {
        row[0] = 1.0;
        return row;
    }
    if t >= knots[count] {
        row[count - 1] = 1.0;
        return row;
    }
    let span = bisect_right(knots, t, degree, count) - 1;
    let mut basis = vec![1.0];
    for p in 1..=degree {
        let mut next = vec![0.0; p + 1];
        for r in 0..p {
            let den = knots[span + r + 1] - knots[span + r + 1 - p];
            if den != 0.0 {
                let term = basis[r] / den;
                next[r] += (knots[span + r + 1] - t) * term;
                next[r + 1] += (t - knots[span + r + 1 - p]) * term;
            }
        }
        basis = next;
    }
    for (r, value) in basis.into_iter().enumerate() {
        row[span - degree + r] = value;
    }
    row
}

fn averaged_knots(params: &[f64], degree: usize) -> Vec<f64> {
    let count = params.len();
    let mut knots = vec![params[0]; degree + 1];
    for j in 1..count.saturating_sub(degree) {
        knots.push(py_sum(&params[j..j + degree]) / degree as f64);
    }
    knots.extend(std::iter::repeat_n(params[count - 1], degree + 1));
    knots
}

fn solve_dense(mut a: Vec<Vec<f64>>, mut b: Vec<Vec<f64>>) -> Option<Vec<Vec<f64>>> {
    let n = a.len();
    let m = b[0].len();
    for col in 0..n {
        let mut pivot = col;
        for r in col + 1..n {
            if a[r][col].abs() > a[pivot][col].abs() {
                pivot = r;
            }
        }
        if a[pivot][col].abs() <= 1e-14 {
            return None;
        }
        a.swap(col, pivot);
        b.swap(col, pivot);
        let diag = a[col][col];
        for row in col + 1..n {
            let factor = a[row][col] / diag;
            if factor == 0.0 {
                continue;
            }
            for k in col + 1..n {
                a[row][k] -= factor * a[col][k];
            }
            for k in 0..m {
                b[row][k] -= factor * b[col][k];
            }
        }
    }
    let mut out = vec![vec![0.0; m]; n];
    for row in (0..n).rev() {
        let diag = a[row][row];
        for k in 0..m {
            let terms: Vec<f64> = (row + 1..n).map(|c| a[row][c] * out[c][k]).collect();
            out[row][k] = (b[row][k] - py_sum(&terms)) / diag;
        }
    }
    Some(out)
}

fn unit_normal(surface: &Surface, u: f64, v: f64, u_dom: P2, v_dom: P2) -> Option<P3> {
    let du = ((u_dom[1] - u_dom[0]) * 1e-5).max(1e-9);
    let dv = ((v_dom[1] - v_dom[0]) * 1e-5).max(1e-9);
    let difference =
        |a: P3, b: P3, step: f64| -> P3 { std::array::from_fn(|k| (b[k] - a[k]) / step) };
    let dp_du = if u - du >= u_dom[0] && u + du <= u_dom[1] {
        difference(surface.at(u - du, v), surface.at(u + du, v), 2.0 * du)
    } else if u + du <= u_dom[1] {
        difference(surface.at(u, v), surface.at(u + du, v), du)
    } else {
        difference(surface.at(u - du, v), surface.at(u, v), du)
    };
    let dp_dv = if v - dv >= v_dom[0] && v + dv <= v_dom[1] {
        difference(surface.at(u, v - dv), surface.at(u, v + dv), 2.0 * dv)
    } else if v + dv <= v_dom[1] {
        difference(surface.at(u, v), surface.at(u, v + dv), dv)
    } else {
        difference(surface.at(u, v - dv), surface.at(u, v), dv)
    };
    let normal = cross(&dp_du, &dp_dv);
    let length = dot(&normal, &normal).sqrt();
    if !length.is_finite() || length <= 1e-12 {
        return None;
    }
    let sign = if surface.flipped { -1.0 } else { 1.0 };
    Some(normal.map(|c| sign * c / length))
}

fn refine(knots: &[f64], subdivisions: usize) -> Vec<f64> {
    let mut params = vec![knots[0]];
    for pair in knots.windows(2) {
        for step in 1..=subdivisions {
            params.push(pair[0] + (pair[1] - pair[0]) * step as f64 / subdivisions as f64);
        }
    }
    params
}

fn sorted_unique(values: &[f64]) -> Vec<f64> {
    let mut out = values.to_vec();
    out.shared_sort_by(f64::total_cmp);
    out.dedup_by(|a, b| a == b);
    out
}

fn counts(full: &[f64], unique: &[f64]) -> Vec<u64> {
    unique
        .iter()
        .map(|k| full.iter().filter(|x| *x == k).count() as u64)
        .collect()
}

/// An offset of a NURBS or patched surface as a verified B-spline.
fn offset_nurbs(base: &Surface, distance: f64) -> Read<Option<Surface>> {
    let Some(patch) = base.patch.as_ref().or_else(|| base.grid()) else {
        return Ok(None);
    };
    let scaled = |knots: &[f64], scale: Option<f64>| -> Vec<f64> {
        let factor = scale.filter(|s| *s != 0.0).unwrap_or(1.0);
        knots.iter().map(|k| k * factor).collect()
    };
    let u_raw = scaled(&patch.u_knots, base.scales[0]);
    let v_raw = scaled(&patch.v_knots, base.scales[1]);
    let u_dom = [u_raw[0], u_raw[u_raw.len() - 1]];
    let v_dom = [v_raw[0], v_raw[v_raw.len() - 1]];
    if !(u_dom[0] < u_dom[1] && v_dom[0] < v_dom[1]) {
        return Ok(None);
    }
    let offset_point = |u: f64, v: f64| -> Option<P3> {
        let normal = unit_normal(base, u, v, u_dom, v_dom)?;
        let shifted = along(&base.at(u, v), &[(distance, normal)]);
        finite(&shifted).then_some(shifted)
    };
    let (u_base, v_base) = (sorted_unique(&u_raw), sorted_unique(&v_raw));
    for subdivisions in [1, 2, 4] {
        let pick = |knots: &[f64]| if knots.len() == 2 { 4 } else { subdivisions };
        if u_base.len() > OFFSET_NURBS_MAX_GRID || v_base.len() > OFFSET_NURBS_MAX_GRID {
            break;
        }
        let u_params = refine(&u_base, subdivisions.max(pick(&u_base)));
        let v_params = refine(&v_base, subdivisions.max(pick(&v_base)));
        if u_params.len() > OFFSET_NURBS_MAX_GRID || v_params.len() > OFFSET_NURBS_MAX_GRID {
            break;
        }
        let u_deg = 3.min(u_params.len() - 1);
        let v_deg = 3.min(v_params.len() - 1);
        let mut grid = Vec::new();
        for &u in &u_params {
            let mut row = Vec::new();
            for &v in &v_params {
                let Some(point) = offset_point(u, v) else {
                    return Ok(None);
                };
                row.push(point);
            }
            grid.push(row);
        }
        let u_full = averaged_knots(&u_params, u_deg);
        let v_full = averaged_knots(&v_params, v_deg);
        let a_u: Vec<Vec<f64>> = u_params
            .iter()
            .map(|&u| basis_row(&u_full, u_deg, u_params.len(), u))
            .collect();
        let a_v: Vec<Vec<f64>> = v_params
            .iter()
            .map(|&v| basis_row(&v_full, v_deg, v_params.len(), v))
            .collect();
        let rhs_u = grid.iter().map(|row| row.concat()).collect();
        let Some(middle) = solve_dense(a_u, rhs_u) else {
            continue;
        };
        let rhs_v = (0..v_params.len())
            .map(|j| {
                (0..u_params.len())
                    .flat_map(|i| (0..3).map(move |axis| (i, axis)))
                    .map(|(i, axis)| middle[i][3 * j + axis])
                    .collect()
            })
            .collect();
        let Some(solved) = solve_dense(a_v, rhs_v) else {
            continue;
        };
        let control = (0..u_params.len())
            .map(|i| (0..v_params.len()).map(|j| p3(&solved[j], 3 * i)).collect())
            .collect();
        let (u_unique, v_unique) = (sorted_unique(&u_full), sorted_unique(&v_full));
        let candidate = spline_surface(Grid {
            u_degree: u_deg,
            v_degree: v_deg,
            control,
            weights: None,
            u_multiplicities: counts(&u_full, &u_unique),
            u_knots: u_unique,
            v_multiplicities: counts(&v_full, &v_unique),
            v_knots: v_unique,
        })?;
        let mut worst = 0.0_f64;
        'cells: for u in u_params.windows(2) {
            let um = 0.5 * (u[0] + u[1]);
            for v in v_params.windows(2) {
                let vm = 0.5 * (v[0] + v[1]);
                let Some(expected) = offset_point(um, vm) else {
                    return Ok(None);
                };
                worst = worst.max(py_dist(&candidate.at(um, vm), &expected));
                if worst > OFFSET_NURBS_TOL_MM {
                    break 'cells;
                }
            }
        }
        if worst <= OFFSET_NURBS_TOL_MM {
            return Ok(Some(candidate));
        }
    }
    Ok(None)
}

/// An offset of ``base`` by a signed ``distance`` mm along its normal.
fn offset_surface(base: Surface, distance: f64) -> Read<Option<Surface>> {
    if distance == 0.0 {
        return Ok(Some(base));
    }
    let signed = (if base.flipped { -1.0 } else { 1.0 }) * distance;
    let Some(&a) = base.axes() else {
        return offset_nurbs(&base, distance);
    };
    let (u, v, w) = (a.u, a.v, a.w);
    let origin = a.origin;
    let with = |point: PointFn, frame: Frame| Surface {
        kind: base.kind,
        point,
        frame,
        scales: base.scales,
        flipped: base.flipped,
        patch: None,
    };
    Ok(match base.kind {
        PLANE => {
            let shifted = along(&origin, &[(signed, w)]);
            let found = plane_surface(shifted, u, v, w);
            Some(with(found.point, found.frame))
        }
        CYLINDER => {
            let radius = a.numbers[0] + signed;
            if radius <= 1e-9 {
                return Ok(None);
            }
            let scale = some(base.scales[0])?;
            Some(with(
                cylinder_point(origin, u, v, w, radius, scale),
                axes(origin, u, v, w, [radius, 0.0]),
            ))
        }
        SPHERE => {
            let radius = a.numbers[0] + signed;
            if radius <= 1e-9 {
                return Ok(None);
            }
            let (scale_u, scale_v) = (some(base.scales[0])?, some(base.scales[1])?);
            let point: PointFn = Rc::new(move |s, t| {
                let (lon, lat) = (s / scale_u, t / scale_v);
                let cos_lat = math::cos(lat);
                along(
                    &origin,
                    &[
                        (radius * cos_lat * math::cos(lon), u),
                        (radius * cos_lat * math::sin(lon), v),
                        (radius * math::sin(lat), w),
                    ],
                )
            });
            Some(with(point, axes(origin, u, v, w, [radius, 0.0])))
        }
        CONE => {
            let [wall, radius] = a.numbers;
            let (out, up) = (math::cos(wall), math::sin(wall));
            let new_origin = along(&origin, &[(-signed * out, w)]);
            let new_radius = radius + signed * up;
            if new_radius < -1e-9 {
                return Ok(None);
            }
            let scale = some(base.scales[0])?;
            let under = base.point.clone();
            let point: PointFn = Rc::new(move |s, t| {
                let (x, y) = (up * math::cos(s / scale), up * math::sin(s / scale));
                along(
                    &under(s, t),
                    &[(signed * x, u), (signed * y, v), (-signed * out, w)],
                )
            });
            Some(with(
                point,
                axes(new_origin, u, v, w, [wall, new_radius.max(0.0)]),
            ))
        }
        TORUS => {
            let [major, minor] = a.numbers;
            let scales = [some(base.scales[0])?, some(base.scales[1])?];
            if let Some(patch) = &base.patch {
                let left_handed = dot(&cross(&u, &v), &w) < 0.0;
                let new_minor = minor + if left_handed { -distance } else { distance };
                if new_minor <= 1e-9 {
                    return Ok(None);
                }
                let ends = |knots: &[f64]| [knots[0], knots[knots.len() - 1]];
                let (tube, turn) = (ends(&patch.u_knots), ends(&patch.v_knots));
                return torus_surface(origin, u, v, w, major, new_minor, scales, turn, tube);
            }
            let new_minor = minor + signed;
            if new_minor <= 1e-9 || new_minor >= major {
                return Ok(None);
            }
            Some(with(
                torus_point(origin, u, v, w, major, new_minor, scales),
                axes(origin, u, v, w, [major, new_minor]),
            ))
        }
        _ => return offset_nurbs(&base, distance),
    })
}

// -- forms --------------------------------------------------------------------

type UvFn = Rc<dyn Fn(f64) -> P2>;

/// What a form is, for the profile of a swept surface.
enum Numbers {
    Line([f64; 4]),
    Arc([f64; 5]),
    Ellipse([f64; 8]),
    Spline(Vec<P2>, Vec<P2>),
    BSpline {
        degree: usize,
        poles: Vec<P2>,
        multiplicities: Vec<u64>,
    },
}

/// A curve in the (u, v) plane of one surface.
pub(crate) struct Form {
    kind: u8,
    surface_id: u32,
    pub uv: UvFn,
    knots: Vec<f64>,
    numbers: Numbers,
    base: i64,
}

impl Form {
    /// The parameter that is this far into a segment, counted from 1.
    pub(crate) fn parameter(&self, at: (f64, i32)) -> Read<f64> {
        let index = self.base + i64::from(at.1) - 1;
        need(
            0 <= index && (index as u64) < self.knots.len() as u64,
            "parameter-segment",
        )?;
        Ok(self.knots[index as usize] + at.0)
    }
}

fn form_of(kind: u8, surface_id: u32, uv: UvFn, numbers: Numbers) -> Form {
    Form {
        kind,
        surface_id,
        uv,
        knots: vec![0.0],
        numbers,
        base: 0,
    }
}

fn line_form(rest: &[u8], surface_id: u32) -> Option<Form> {
    let n = match rest.len() {
        64 => {
            let n = f64s(rest, 0, 8)?;
            if n[2] > -1e250 || n[7] != 1.0 {
                return None;
            }
            [n[0], n[1], n[3], n[4]]
        }
        48 => {
            let n = f64s(rest, 0, 4)?;
            [n[0], n[1], n[2], n[3]]
        }
        _ => return None,
    };
    if !finite(&n) {
        return None;
    }
    let [u, v, du, dv] = n;
    Some(form_of(
        LINE_FORM,
        surface_id,
        Rc::new(move |t| [u + du * t, v + dv * t]),
        Numbers::Line(n),
    ))
}

fn spline_form(rest: &[u8], surface_id: u32) -> Option<Form> {
    if rest.len() < 42 {
        return None;
    }
    let (degree, zero, other) = (u32_le(rest, 0), u32_le(rest, 4), u32_le(rest, 8));
    let count = u32_le(rest, 12) as usize;
    let base = i32_le(rest, 16);
    if (degree, zero, other) != (5, 0, 0)
        || count < 2
        || count > rest.len() / 60
        || rest.len() != 42 + 60 * count
    {
        return None;
    }
    let knots = f64s(rest, 20, count)?;
    let marks = 20 + 8 * count;
    for i in 0..count {
        let expected = if i == 0 || i == count - 1 { 6 } else { 3 };
        if u32_le(rest, marks + 4 * i) != expected {
            return None;
        }
    }
    let after = marks + 4 * count;
    let tail_count = u16::from_le_bytes([rest[after], rest[after + 1]]) as usize;
    if tail_count != count || i32::from(i16_le(rest, after + 2)) != base {
        return None;
    }
    let values = f64s(rest, 24 + 12 * count, 4 * count)?;
    if rest[24 + 44 * count..26 + 44 * count] != *b"\x01\0" {
        return None;
    }
    let seconds = f64s(rest, 26 + 44 * count, 2 * count)?;
    if !finite(&knots)
        || !finite(&values)
        || !finite(&seconds)
        || knots.windows(2).any(|k| !(k[0] < k[1]))
    {
        return None;
    }
    let lane = |i: usize| &values[i * count..(i + 1) * count];
    let coefficients = |p: &[f64], d: &[f64], dd: &[f64]| -> Vec<[f64; 6]> {
        (0..count - 1)
            .map(|i| {
                quintic_coeffs(
                    p[i],
                    p[i + 1],
                    d[i],
                    d[i + 1],
                    dd[i],
                    dd[i + 1],
                    knots[i + 1] - knots[i],
                )
            })
            .collect()
    };
    let lanes = [
        coefficients(lane(0), lane(2), &seconds[..count]),
        coefficients(lane(1), lane(3), &seconds[count..]),
    ];
    let pairs =
        |a: &[f64], b: &[f64]| -> Vec<P2> { a.iter().zip(b).map(|(&x, &y)| [x, y]).collect() };
    let numbers = Numbers::Spline(
        pairs(lane(2), lane(3)),
        pairs(&seconds[..count], &seconds[count..]),
    );
    let at = knots.clone();
    let uv: UvFn = Rc::new(move |t| {
        let i = bisect_right(&at, t, 0, at.len())
            .saturating_sub(1)
            .min(at.len() - 2);
        let x = (t - at[i]) / (at[i + 1] - at[i]);
        std::array::from_fn(|k| {
            let mut value = 0.0;
            for &c in lanes[k][i].iter().rev() {
                value = value * x + c;
            }
            value
        })
    });
    Some(Form {
        kind: SPLINE_FORM,
        surface_id,
        uv,
        knots,
        numbers,
        base: i64::from(base),
    })
}

fn bspline_form(rest: &[u8], surface_id: u32) -> Option<Form> {
    if rest.len() < 22 || rest[..2] != *b"\0\0" {
        return None;
    }
    let degree = u32_le(rest, 2) as usize;
    let count = u32_le(rest, 14) as usize;
    let base = i32_le(rest, 18);
    let mut offset = 22usize;
    if !(1..=15).contains(&degree) || count < 2 || count > (rest.len() - offset) / 12 {
        return None;
    }
    let knots = f64s(rest, offset, count)?;
    let multiplicities: Vec<u64> = (0..count)
        .map(|i| u64::from(u32_le(rest, offset + 8 * count + 4 * i)))
        .collect();
    offset += 12 * count;
    let size = multiplicities.iter().sum::<u64>() as i64 - degree as i64 - 1;
    if knots.windows(2).any(|k| !(k[0] < k[1])) || multiplicities.contains(&0) {
        return None;
    }
    if size <= degree as i64 || size as u64 > rest.len() as u64 {
        return None;
    }
    let size = size as usize;
    if rest.len() != offset + 16 * size + 37 {
        return None;
    }
    let numbers = f64s(rest, offset, 2 * size)?;
    if !finite(&numbers) {
        return None;
    }
    let poles: Vec<P2> = numbers.chunks(2).map(|c| [c[0], c[1]]).collect();
    let flat = poles.iter().map(|p| [p[0], p[1], 0.0]).collect();
    let curve = Curve3::new(degree, flat, &knots, &multiplicities)?;
    let (low, high) = (knots[0], knots[count - 1]);
    Some(Form {
        kind: BSPLINE_FORM,
        surface_id,
        uv: Rc::new(move |t| {
            let point = curve.evaluate(clamp(t, low, high));
            [point[0], point[1]]
        }),
        knots,
        numbers: Numbers::BSpline {
            degree,
            poles,
            multiplicities,
        },
        base: i64::from(base),
    })
}

fn arc_form(rest: &[u8], surface_id: u32) -> Option<Form> {
    if !(rest.len() == 56 || rest.len() == 64) {
        return None;
    }
    let (u, v) = (f64_le(rest, 0), f64_le(rest, 8));
    let n = f64s(rest, 24, 4)?;
    let (radius, start, end, one) = (n[0], n[1], n[2], n[3]);
    if (u32_le(rest, 16), u32_le(rest, 20)) != (1, 1)
        || !finite(&[u, v, radius, start, end])
        || radius <= 0.0
        || (one - 1.0).abs() > 1e-9
    {
        return None;
    }
    Some(form_of(
        ARC_FORM,
        surface_id,
        Rc::new(move |t| {
            [
                u + radius * math::cos(t / radius),
                v + radius * math::sin(t / radius),
            ]
        }),
        Numbers::Arc([u, v, radius, start, end]),
    ))
}

fn ellipse_form(rest: &[u8], surface_id: u32) -> Option<Form> {
    if !(rest.len() == 72 || rest.len() == 80) || (u32_le(rest, 16), u32_le(rest, 20)) != (1, 1) {
        return None;
    }
    let (u, v) = (f64_le(rest, 0), f64_le(rest, 8));
    let n = f64s(rest, 24, 6)?;
    let (first, second, tilt, start, end, one) = (n[0], n[1], n[2], n[3], n[4], n[5]);
    if !finite(&[u, v, first, second, tilt, start, end])
        || first.min(second) <= 0.0
        || (one - 1.0).abs() > 1e-9
    {
        return None;
    }
    let scale = hypot(first, second);
    Some(form_of(
        ELLIPSE_FORM,
        surface_id,
        Rc::new(move |t| {
            let angle = t / scale;
            let (a, b) = (first * math::cos(angle), second * math::sin(angle));
            let (cos, sin) = (math::cos(tilt), math::sin(tilt));
            [u + a * cos - b * sin, v + a * sin + b * cos]
        }),
        Numbers::Ellipse([u, v, first, second, tilt, scale, start, end]),
    ))
}

/// The place of a class of form in the order of preference.
fn form_rank(kind: u8) -> usize {
    [LINE_FORM, ARC_FORM, ELLIPSE_FORM, SPLINE_FORM, BSPLINE_FORM]
        .iter()
        .position(|&k| k == kind)
        .unwrap_or(usize::MAX)
}

// -- profiles of the swept surfaces -------------------------------------------

/// A profile as a rational B-spline.
struct Profile {
    degree: usize,
    poles: Vec<P3>,
    knots: Vec<f64>,
    multiplicities: Vec<u64>,
    weights: Vec<f64>,
}

fn arc_multiplicities(knots: usize) -> Vec<u64> {
    let mut out = vec![2; knots];
    out[0] = 3;
    out[knots - 1] = 3;
    out
}

/// An arc in quarters at most: its knots, and (cos, sin, weight) of each pole.
fn turns(start: f64, end: f64) -> Read<(Vec<f64>, Vec<P3>)> {
    let quarters = ((end - start) / (PI / 2.0) - 1e-9).ceil();
    need(quarters <= 4096.0, "profile")?;
    let count = if quarters > 1.0 { quarters as usize } else { 1 };
    let half = (end - start) / count as f64 / 2.0;
    let poles = (0..2 * count + 1)
        .map(|index| {
            let angle = start + index as f64 * half;
            let weight = if index % 2 == 1 { math::cos(half) } else { 1.0 };
            [math::cos(angle) / weight, math::sin(angle) / weight, weight]
        })
        .collect();
    let knots = (0..=count)
        .map(|index| start + 2.0 * half * index as f64)
        .collect();
    Ok((knots, poles))
}

fn profile_of(curve: &StoredCurve) -> Profile {
    Profile {
        degree: curve.degree,
        poles: curve.poles.clone(),
        knots: curve.knots.clone(),
        multiplicities: curve.multiplicities.clone(),
        weights: vec![1.0; curve.poles.len()],
    }
}

fn grid_of(
    u: (usize, Vec<u64>, Vec<f64>),
    v: (usize, Vec<u64>, Vec<f64>),
    control: Vec<Vec<P3>>,
    weights: Vec<Vec<f64>>,
) -> Grid {
    let rational = weights.iter().flatten().any(|&w| w != 1.0);
    Grid {
        u_degree: u.0,
        v_degree: v.0,
        control,
        weights: rational.then_some(weights),
        u_multiplicities: u.1,
        v_multiplicities: v.1,
        u_knots: u.2,
        v_knots: v.2,
    }
}

/// The profile along u, and the angle along v.
fn revolved(
    curve: &Profile,
    origin: P3,
    u_axis: P3,
    v_axis: P3,
    axis: P3,
    angles: P2,
) -> Read<Grid> {
    let (knots, arc) = turns(angles[0], angles[1])?;
    let mut rows = Vec::new();
    let mut weights = Vec::new();
    need(curve.poles.len() == curve.weights.len(), "profile")?;
    for (pole, &pole_weight) in curve.poles.iter().zip(&curve.weights) {
        let offset: P3 = std::array::from_fn(|k| pole[k] - origin[k]);
        let (x, y, height) = (
            dot(&offset, &u_axis),
            dot(&offset, &v_axis),
            dot(&offset, &axis),
        );
        rows.push(
            arc.iter()
                .map(|&[cos, sin, _]| {
                    along(
                        &origin,
                        &[
                            (x * cos - y * sin, u_axis),
                            (x * sin + y * cos, v_axis),
                            (height, axis),
                        ],
                    )
                })
                .collect(),
        );
        weights.push(arc.iter().map(|a| pole_weight * a[2]).collect());
    }
    Ok(grid_of(
        (
            curve.degree,
            curve.multiplicities.clone(),
            curve.knots.clone(),
        ),
        (2, arc_multiplicities(knots.len()), knots),
        rows,
        weights,
    ))
}

/// The profile along u, and the direction along v.
fn extruded(curve: &Profile, direction: P3, low: f64, high: f64) -> Grid {
    let control = curve
        .poles
        .iter()
        .map(|p| [low, high].map(|v| along(p, &[(v, direction)])).to_vec())
        .collect();
    let weights = curve.weights.iter().map(|&w| vec![w, w]).collect();
    grid_of(
        (
            curve.degree,
            curve.multiplicities.clone(),
            curve.knots.clone(),
        ),
        (1, vec![2, 2], vec![low, high]),
        control,
        weights,
    )
}

/// A form on a plane as an exact B-spline in space.
fn plane_curve(form: &Form, plane: &Surface) -> Read<Profile> {
    let at = |uv: P2| plane.at(uv[0], uv[1]);
    let flat = |degree, poles: Vec<P3>, knots: Vec<f64>, multiplicities| Profile {
        degree,
        weights: vec![1.0; poles.len()],
        poles,
        knots,
        multiplicities,
    };
    let (u, v, first, second, tilt, scale, start, end) = match &form.numbers {
        Numbers::Spline(firsts, seconds) => {
            let points: Vec<P3> = form.knots.iter().map(|&t| at((form.uv)(t))).collect();
            let zero = plane.at(0.0, 0.0);
            let in_space = |lane: &[P2]| -> Vec<P3> {
                lane.iter()
                    .map(|&uv| {
                        let p = at(uv);
                        std::array::from_fn(|k| p[k] - zero[k])
                    })
                    .collect()
            };
            let poles =
                sweeps::hermite_poles(&form.knots, &points, &in_space(firsts), &in_space(seconds));
            let multiplicities = sweeps::quintic_multiplicities(form.knots.len());
            return Ok(flat(5, poles, form.knots.clone(), multiplicities));
        }
        Numbers::BSpline {
            degree,
            poles,
            multiplicities,
        } => {
            let poles = poles.iter().map(|&uv| at(uv)).collect();
            return Ok(flat(
                *degree,
                poles,
                form.knots.clone(),
                multiplicities.clone(),
            ));
        }
        &Numbers::Arc([u, v, radius, start, end]) => {
            (u, v, radius, radius, 0.0, radius, start, end)
        }
        &Numbers::Ellipse([u, v, first, second, tilt, scale, start, end]) => {
            (u, v, first, second, tilt, scale, start, end)
        }
        Numbers::Line(_) => return Err(Fail::Unread("profile")),
    };
    let turn = (end - start) / scale;
    need(0.0 < turn && turn <= 2.0 * PI * (1.0 + 1e-6), "profile")?;
    let (knots, poles) = turns(start / scale, end / scale)?;
    let (cos, sin) = (math::cos(tilt), math::sin(tilt));
    let multiplicities = arc_multiplicities(knots.len());
    Ok(Profile {
        degree: 2,
        poles: poles
            .iter()
            .map(|&[x, y, _]| {
                at([
                    u + first * x * cos - second * y * sin,
                    v + first * x * sin + second * y * cos,
                ])
            })
            .collect(),
        knots,
        multiplicities,
        weights: poles.iter().map(|p| p[2]).collect(),
    })
}

/// The curve of a B-spline surface where one parameter stays, as a B-spline.
fn line_of_poles(numbers: [f64; 4], surface: &Surface) -> Read<Profile> {
    let [start, stop, du, dv] = numbers;
    need(
        (du == 0.0 && dv == 1.0) || (du == 1.0 && dv == 0.0),
        "profile",
    )?;
    let grid = some(surface.grid())?;
    let still_u = du == 0.0;
    let (at, shift) = if still_u {
        (start, stop)
    } else {
        (stop, start)
    };
    let u_side = (grid.u_degree, &grid.u_knots, &grid.u_multiplicities);
    let v_side = (grid.v_degree, &grid.v_knots, &grid.v_multiplicities);
    let (still, moves) = if still_u {
        (u_side, v_side)
    } else {
        (v_side, u_side)
    };
    need(
        still.1[0] <= at && at <= still.1[still.1.len() - 1],
        "profile",
    )?;
    let mut poles = grid.control.clone();
    let mut weights = grid
        .weights
        .clone()
        .unwrap_or_else(|| poles.iter().map(|row| vec![1.0; row.len()]).collect());
    if still_u {
        poles = transposed(&poles);
        weights = transposed(&weights);
    }
    let across = |values: Vec<P3>| Curve3::new(still.0, values, still.1, still.2);
    let mut points = Vec::new();
    let mut sizes = Vec::new();
    for (row, row_weights) in poles.iter().zip(&weights) {
        let heavy = row
            .iter()
            .zip(row_weights)
            .map(|(p, &w)| p.map(|x| w * x))
            .collect();
        let size =
            some(across(row_weights.iter().map(|&w| [w, 0.0, 0.0]).collect()))?.evaluate(at)[0];
        let point = some(across(heavy))?.evaluate(at);
        need(size != 0.0, "profile")?;
        points.push(point.map(|x| x / size));
        sizes.push(size);
    }
    Ok(Profile {
        degree: moves.0,
        poles: points,
        knots: moves.1.iter().map(|k| k - shift).collect(),
        multiplicities: moves.2.clone(),
        weights: sizes,
    })
}

fn rational_point(curve: &Profile, t: f64) -> Read<P3> {
    let flat = curve.weights.iter().map(|&w| [w, 0.0, 0.0]).collect();
    let heavy = curve
        .poles
        .iter()
        .zip(&curve.weights)
        .map(|(p, &w)| p.map(|x| w * x))
        .collect();
    let build = |poles| Curve3::new(curve.degree, poles, &curve.knots, &curve.multiplicities);
    let size = some(build(flat))?.evaluate(t)[0];
    let point = some(build(heavy))?.evaluate(t);
    need(size != 0.0, "profile")?;
    Ok(point.map(|x| x / size))
}

// -- the store ----------------------------------------------------------------

/// Each curve that an end of an edge names, with its offset and segment.
pub(crate) type Ends = Vec<(u32, (f64, i32))>;

/// The first value that an end record gives for a curve.
pub(crate) fn end_on(ends: &Ends, curve: u32) -> Option<(f64, i32)> {
    ends.iter().find(|e| e.0 == curve).map(|e| e.1)
}

#[derive(Clone)]
pub(crate) struct Edge {
    pub start: u32,
    pub end: u32,
    pub form: Rc<Form>,
    pub surface: Rc<Surface>,
    pub t_start: f64,
    pub t_end: f64,
}

impl Edge {
    pub(crate) fn point(&self, t: f64) -> P3 {
        let uv = (self.form.uv)(t);
        self.surface.at(uv[0], uv[1])
    }

    pub(crate) fn ends(&self) -> [P3; 2] {
        [self.point(self.t_start), self.point(self.t_end)]
    }
}

/// The geometry of one store, each record read once.
pub(crate) struct Store<'a> {
    records: Rc<Records<'a>>,
    pub topology: Topology<'a>,
    surfaces: Table<Rc<Surface>>,
    forms: Table<Rc<Form>>,
    edges: Table<Edge>,
    nesting: usize,
}

type Profiled = (Rc<dyn Fn(f64) -> P3>, Profile);

impl<'a> Store<'a> {
    pub(crate) fn new(records: Records<'a>) -> Self {
        let records = Rc::new(records);
        Self {
            topology: Topology::new(records.clone()),
            records,
            surfaces: Table::new(),
            forms: Table::new(),
            edges: Table::new(),
            nesting: 0,
        }
    }

    /// The low byte of the class and the payload, ``-1`` for a missing record.
    fn record(&self, record_id: u32) -> (i32, &'a [u8]) {
        match self.records.get(record_id) {
            Some((class, payload)) => (i32::from(class & 0xFF), payload),
            None => (-1, &[]),
        }
    }

    pub(crate) fn surface(&mut self, record_id: u32) -> Read<Rc<Surface>> {
        if let Some(found) = self.surfaces.get(u128::from(record_id)) {
            return Ok(found.clone());
        }
        let found = Rc::new(self.read_surface(record_id, 0)?);
        self.surfaces.insert(u128::from(record_id), found.clone());
        Ok(found)
    }

    fn read_surface(&mut self, record_id: u32, depth: usize) -> Read<Surface> {
        if self.nesting >= MAX_NESTING {
            return Err(Fail::Broken);
        }
        self.nesting += 1;
        let found = self.read_one_surface(record_id, depth);
        self.nesting -= 1;
        let (kind, payload) = self.record(record_id);
        match found {
            Err(Fail::Unread(reason)) if kind == FILLET => {
                wide_fillet(payload).ok_or(Fail::Unread(reason))
            }
            other => other,
        }
    }

    fn read_one_surface(&mut self, record_id: u32, depth: usize) -> Read<Surface> {
        let (kind, payload) = self.record(record_id);
        let named = || e5_tokens::references(payload, TagMode::All);
        let found = match kind {
            PLANE => plane(payload),
            CYLINDER => cylinder(payload),
            CONE => cone(payload),
            SPHERE => sphere(payload),
            TORUS => torus(payload)?,
            NURBS => nurbs(payload)?,
            FILLET | RULED => swept(kind, payload)?,
            0xD4 | 0xD6 | 0xF1 | 0xF2 | 0xF4 if depth < 4 => match named() {
                Some((ids, _)) if !ids.is_empty() => Some(self.read_surface(ids[0], depth + 1)?),
                _ => None,
            },
            MOVED if depth < 4 => match named() {
                Some((ids, end)) if ids.len() == 1 => {
                    let base = self.read_surface(ids[0], depth + 1)?;
                    moved(base, &payload[end..])
                }
                _ => None,
            },
            OFFSET if depth < 4 => self.offset(payload, depth + 1)?,
            EXTRUSION | REVOLUTION => self.sweep(kind, payload)?,
            _ => None,
        };
        found.ok_or(Fail::Unread("surface"))
    }

    fn offset(&mut self, payload: &[u8], depth: usize) -> Read<Option<Surface>> {
        let Some((ids, end)) = e5_tokens::references(payload, TagMode::All) else {
            return Ok(None);
        };
        if ids.len() != 1 {
            return Ok(None);
        }
        let mut tail = &payload[end..];
        if (tail.len() == 9 || tail.len() == 41) && tail[0] <= 1 {
            tail = &tail[1..];
        }
        if !(tail.len() == 8 || tail.len() == 40) {
            return Ok(None);
        }
        let distance = f64_le(tail, 0);
        if !distance.is_finite() {
            return Ok(None);
        }
        let base = self.read_surface(ids[0], depth)?;
        offset_surface(base, distance)
    }

    fn profile(&mut self, record_id: u32) -> Read<Profiled> {
        if self.nesting >= MAX_NESTING {
            return Err(Fail::Broken);
        }
        self.nesting += 1;
        let found = self.read_profile(record_id);
        self.nesting -= 1;
        found
    }

    fn read_profile(&mut self, record_id: u32) -> Read<Profiled> {
        let (kind, payload) = self.record(record_id);
        if kind == 0x78 || kind == 0x82 {
            let body = &payload[payload.len().min(1)..];
            let curve = if kind == 0x78 {
                sweeps::read_hermite(body)
            } else {
                sweeps::read_bspline(body)
            };
            let curve = curve.ok_or(Fail::Unread("profile"))?;
            let evaluator = some(Curve3::new(
                curve.degree,
                curve.poles.clone(),
                &curve.knots,
                &curve.multiplicities,
            ))?;
            return Ok((Rc::new(move |t| evaluator.evaluate(t)), profile_of(&curve)));
        }
        let forms = self.forms(record_id)?;
        need(!forms.is_empty(), "profile")?;
        if forms[0] != record_id {
            return self.profile(forms[0]);
        }
        let form = self.form(record_id)?;
        let surface = self.surface(form.surface_id)?;
        let (uv, on) = (form.uv.clone(), surface.clone());
        let point: Rc<dyn Fn(f64) -> P3> = Rc::new(move |t| {
            let at = uv(t);
            on.at(at[0], at[1])
        });
        if let Numbers::Line(numbers) = form.numbers
            && surface.kind == NURBS
        {
            let curve = line_of_poles(numbers, &surface)?;
            let (low, high) = (curve.knots[0], curve.knots[curve.knots.len() - 1]);
            for step in 1..8 {
                let t = low + (high - low) * f64::from(step) / 8.0;
                let there = rational_point(&curve, t)?;
                need(py_dist(&point(t), &there) <= CURVE_TOL_MM, "profile")?;
            }
            return Ok((point, curve));
        }
        need(surface.kind == PLANE, "profile")?;
        let curve = plane_curve(&form, &surface)?;
        Ok((point, curve))
    }

    fn sweep(&mut self, kind: i32, payload: &[u8]) -> Read<Option<Surface>> {
        let Some((ids, end)) = e5_tokens::references(payload, TagMode::All) else {
            return Ok(None);
        };
        if ids.len() != 1 {
            return Ok(None);
        }
        if kind == EXTRUSION {
            let Some(sweep) = sweeps::read_extrusion(&payload[end..]) else {
                return Ok(None);
            };
            let (profile, curve) = self.profile(ids[0])?;
            let direction = sweep.direction;
            let grid = extruded(&curve, direction, sweep.v_min, sweep.v_max);
            return Ok(Some(Surface::new(
                EXTRUSION,
                Rc::new(move |u, v| {
                    let p = profile(u);
                    std::array::from_fn(|k| p[k] + v * direction[k])
                }),
                Frame::Grid(Rc::new(grid)),
            )));
        }
        let Some(sweep) = sweeps::read_revolution(&payload[end..]) else {
            return Ok(None);
        };
        let (profile, curve) = self.profile(ids[0])?;
        let grid = revolved(
            &curve,
            sweep.origin,
            sweep.u_axis,
            sweep.v_axis,
            sweep.axis,
            [sweep.u_min / sweep.scale, sweep.u_max / sweep.scale],
        )?;
        let mut surface = Surface::new(
            REVOLUTION,
            Rc::new(move |u, v| sweep.point(profile(u), v)),
            Frame::Grid(Rc::new(grid)),
        );
        surface.scales = [None, Some(sweep.scale)];
        Ok(Some(surface))
    }

    pub(crate) fn form(&mut self, record_id: u32) -> Read<Rc<Form>> {
        if let Some(found) = self.forms.get(u128::from(record_id)) {
            return Ok(found.clone());
        }
        let (kind, payload) = self.record(record_id);
        let named = e5_tokens::references(payload, TagMode::All);
        let found = match named {
            Some((ids, end)) if ids.len() == 1 => {
                let rest = &payload[end..];
                match u8::try_from(kind).unwrap_or(0) {
                    LINE_FORM => line_form(rest, ids[0]),
                    ARC_FORM => arc_form(rest, ids[0]),
                    ELLIPSE_FORM => ellipse_form(rest, ids[0]),
                    SPLINE_FORM => spline_form(rest, ids[0]),
                    BSPLINE_FORM => bspline_form(rest, ids[0]),
                    _ => None,
                }
            }
            _ => None,
        };
        let found = Rc::new(found.ok_or(Fail::Unread("form"))?);
        debug_assert!(form_rank(found.kind) < 5);
        self.forms.insert(u128::from(record_id), found.clone());
        Ok(found)
    }

    /// The forms of a curve in order; the first one has its parameter.
    pub(crate) fn forms(&mut self, curve_id: u32) -> Read<Vec<u32>> {
        let mut found = Vec::new();
        let mut waiting = vec![(curve_id, 0usize)];
        while let Some((record_id, depth)) = waiting.pop() {
            let (kind, payload) = self.record(record_id);
            if !matches!(kind, 0xBF..=0xC1) {
                found.push(record_id);
                continue;
            }
            let named = e5_tokens::references(payload, TagMode::All);
            need(named.is_some() && depth < 8, "curve")?;
            let ids = some(named)?.0;
            waiting.extend(ids.iter().rev().map(|&i| (i, depth + 1)));
            need(waiting.len() + found.len() < 4096, "curve")?;
        }
        Ok(found)
    }

    /// What an end of an edge is on each curve: an offset in a segment.
    pub(crate) fn parameters(&mut self, record_id: u32) -> Read<Ends> {
        let (kind, payload) = self.record(record_id);
        let named = if kind == PARAMETER {
            e5_tokens::references(payload, TagMode::All)
        } else {
            None
        };
        let Some((ids, offset)) = named else {
            return Err(Fail::Unread("parameter"));
        };
        let rest = &payload[offset..];
        let count = ids.len();
        let start = if rest.len() == 4 + 12 * count && u32_at(rest, 0) == Some(count as u32) {
            4
        } else {
            need(
                count < 0x80 && rest.first() == Some(&(0x80 + count as u8)),
                "parameter",
            )?;
            let tail = rest.get(1 + 12 * count..).unwrap_or(&[]);
            need(tail.is_empty() || tail == [0, 0, 0], "parameter")?;
            1
        };
        let mut found = Vec::new();
        for (index, &record) in ids.iter().enumerate() {
            let at = start + 12 * index;
            some((at + 12 <= rest.len()).then_some(()))?;
            let value = (f64_le(rest, at), i32_le(rest, at + 8));
            need(value.0.is_finite(), "parameter")?;
            found.push((record, value));
        }
        Ok(found)
    }

    /// The curve, the two vertices and the two end records of an edge.
    pub(crate) fn edge_ids(&mut self, edge_id: u32) -> Read<[u32; 5]> {
        let found = self
            .topology
            .parts(edge_id, EDGE)
            .and_then(|parts| <[u32; 5]>::try_from(parts.0.as_slice()).ok());
        found.ok_or(Fail::Unread("edge"))
    }

    /// An edge on the simplest of its forms that stays on the first one.
    pub(crate) fn edge(&mut self, edge_id: u32) -> Read<Edge> {
        if let Some(found) = self.edges.get(u128::from(edge_id)) {
            return Ok(found.clone());
        }
        let [curve_id, start, end, low_id, high_id] = self.edge_ids(edge_id)?;
        let at_start = self.parameters(low_id)?;
        let at_end = self.parameters(high_id)?;
        let mut choices: Vec<Edge> = Vec::new();
        let mut first = None;
        let mut first_reason = None;
        for (index, form_id) in self.forms(curve_id)?.into_iter().enumerate() {
            let keys: &[u32] = if index == 0 {
                &[form_id, curve_id]
            } else {
                &[form_id]
            };
            let low = keys.iter().find_map(|&k| end_on(&at_start, k));
            let high = keys.iter().find_map(|&k| end_on(&at_end, k));
            let (Some(low), Some(high)) = (low, high) else {
                continue;
            };
            let read = (|store: &mut Self| -> Read<_> {
                let form = store.form(form_id)?;
                let surface = store.surface(form.surface_id)?;
                let values = [form.parameter(low)?, form.parameter(high)?];
                Ok((form, surface, values))
            })(self);
            match read {
                Ok((form, surface, [t_start, t_end])) => {
                    need(t_start != t_end, "edge-of-no-length")?;
                    choices.push(Edge {
                        start,
                        end,
                        form,
                        surface,
                        t_start,
                        t_end,
                    });
                    if index == 0 {
                        first = Some(choices.len() - 1);
                    }
                }
                Err(Fail::Unread(reason)) => {
                    first_reason = first_reason.or(Some(reason));
                }
                Err(Fail::Broken) => return Err(Fail::Broken),
            }
        }
        if choices.is_empty() {
            return Err(Fail::Unread(first_reason.unwrap_or("edge-without-form")));
        }
        let rank = |e: &Edge| (form_rank(e.form.kind), e.surface.kind == NURBS);
        let mut best = 0;
        for i in 1..choices.len() {
            if rank(&choices[i]) < rank(&choices[best]) {
                best = i;
            }
        }
        let mine = choices[best].ends();
        for other in &choices {
            for (a, b) in mine.iter().zip(other.ends()) {
                need(py_dist(a, &b) <= VERTEX_TOL_MM, "edge-forms-apart")?;
            }
        }
        if let Some(first) = first
            && best != first
            && !follows(&choices[best], &choices[first])
        {
            best = first;
        }
        let found = choices.swap_remove(best);
        self.edges.insert(u128::from(edge_id), found.clone());
        Ok(found)
    }
}

/// Whether ``edge`` stays within Rule 3 of the curve of ``first``.
fn follows(edge: &Edge, first: &Edge) -> bool {
    let at = |k: f64| first.t_start + (first.t_end - first.t_start) * k;
    let steps = FOLLOW_STEPS as f64;
    let coarse: Vec<P3> = (0..=FOLLOW_STEPS)
        .map(|i| first.point(at(i as f64 / steps)))
        .collect();
    for step in 1..FOLLOW_SAMPLES {
        let there = edge.point(
            edge.t_start + (edge.t_end - edge.t_start) * step as f64 / FOLLOW_SAMPLES as f64,
        );
        let mut near = 0;
        let mut smallest = py_dist(&coarse[0], &there);
        for (i, point) in coarse.iter().enumerate().skip(1) {
            let found = py_dist(point, &there);
            if found < smallest {
                (near, smallest) = (i, found);
            }
        }
        let mut low = near.saturating_sub(1) as f64 / steps;
        let mut high = (near + 1).min(FOLLOW_STEPS) as f64 / steps;
        for _ in 0..30 {
            let third = (high - low) / 3.0;
            if py_dist(&first.point(at(low + third)), &there)
                < py_dist(&first.point(at(high - third)), &there)
            {
                high -= third;
            } else {
                low += third;
            }
        }
        if py_dist(&first.point(at(low)), &there) > RULE_3_MM {
            return false;
        }
    }
    true
}

/// The mean of some values, summed as ``math.fsum``.
pub(crate) fn mean(values: &[f64]) -> f64 {
    fsum(values) / values.len() as f64
}
