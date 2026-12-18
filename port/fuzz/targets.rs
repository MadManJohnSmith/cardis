//! Fuzz target bodies for the L1 slice parsers and the store-span
//! locator (N-803, #926). One function per target; each takes any byte
//! buffer and must return without panicking. A classified refusal
//! (`HeaderError`, an empty record list, `None`, an `ExportError`) is a
//! normal outcome: L1 says "clean parse", so only a panic is a finding.
//!
//! Shared by the cargo-fuzz targets (`fuzz_targets/*.rs`, libFuzzer)
//! and the stdlib mutation runner (`examples/fuzz_mutate.rs`), which
//! `#[path]`-include this file. How to run both:
//! `docs/evidence/2026-12-15-dyn-834-parser-fuzz.md`.

use port::containers::{detect_kind, parse_container_table};
use port::geometry::store::{CONTAINER_STDCONT, locate_store, valid_blocks};
use port::header::parse_header;
use port::trailer::parse_trailer;

/// The 32-byte outer header (`header.rs`).
pub fn header(data: &[u8]) {
    let _ = parse_header(data);
}

/// The B1 container-name table scan and the kind law (`containers.rs`).
pub fn container_table(data: &[u8]) {
    let records = parse_container_table(data);
    let _ = detect_kind(&records);
}

/// The 36-byte trailer and its registration block (`trailer.rs`).
pub fn trailer(data: &[u8]) {
    let _ = parse_trailer(data);
}

/// The storage-block scan and the nested-store span of every block
/// (`geometry/store.rs`), called the way `geometry/export.rs` calls it:
/// the outer header's big-endian dword8 bounds every region.
pub fn store_span(data: &[u8]) {
    let d8_outer = if data.len() >= 12 {
        u32::from_be_bytes([data[8], data[9], data[10], data[11]]) as usize
    } else {
        0
    };
    let blocks = valid_blocks(data);
    for (blk, _) in &blocks {
        let _ = locate_store(data, *blk, &blocks, d8_outer, CONTAINER_STDCONT);
    }
}

/// A target body: any bytes in, no panic out.
pub type Target = fn(&[u8]);

/// Every target by name, in the order the reports list them.
pub const TARGETS: [(&str, Target); 4] = [
    ("header", header),
    ("container_table", container_table),
    ("trailer", trailer),
    ("store_span", store_span),
];
