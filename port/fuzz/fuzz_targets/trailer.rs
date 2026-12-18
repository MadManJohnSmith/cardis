//! cargo-fuzz target `trailer` (N-803, #926); the body is
//! [`targets::trailer`] in `../targets.rs`.
#![no_main]

use libfuzzer_sys::fuzz_target;

#[allow(dead_code)]
#[path = "../targets.rs"]
mod targets;

fuzz_target!(|data: &[u8]| targets::trailer(data));
