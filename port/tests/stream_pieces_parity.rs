//! Parity of the Rust stream rebuild with the Python reference (#1147).
//!
//! `fixtures/stream_pieces_parity.json` holds synthetic files and the
//! outcome of `catpart.stream_pieces.rebuild_streams` for each one
//! (`scripts/triage/gen_n265_stream_pieces_fixtures.py`, pinned fresh by
//! `tests/test_stream_pieces.py`).

use std::borrow::Cow;

use port::stream_pieces::rebuild_streams;
use serde::Deserialize;

const PARITY_JSON: &str = include_str!("fixtures/stream_pieces_parity.json");

#[derive(Deserialize)]
struct ParityFile {
    fixtures: Vec<Fixture>,
}

#[derive(Deserialize)]
struct Fixture {
    name: String,
    hex: String,
    expected: Expected,
}

#[derive(Deserialize)]
struct Expected {
    moved: bool,
    reason: Option<String>,
    log: Vec<String>,
    hex: Option<String>,
}

fn hex_bytes(hex: &str) -> Vec<u8> {
    (0..hex.len())
        .step_by(2)
        .map(|index| u8::from_str_radix(&hex[index..index + 2], 16).expect("hex digits"))
        .collect()
}

#[test]
fn rust_rebuild_matches_the_python_reference() {
    let file: ParityFile = serde_json::from_str(PARITY_JSON).expect("valid parity data");
    let (mut moved, mut failed) = (0, 0);
    for fixture in &file.fixtures {
        let name = &fixture.name;
        let want = &fixture.expected;
        let data = hex_bytes(&fixture.hex);
        let got = rebuild_streams(&data);
        assert_eq!(got.moved, want.moved, "{name}: moved");
        assert_eq!(got.reason, want.reason, "{name}: reason");
        assert_eq!(got.log, want.log, "{name}: log");
        match &want.hex {
            Some(hex) => {
                moved += 1;
                assert_eq!(got.data.as_ref(), hex_bytes(hex), "{name}: bytes");
            }
            None => {
                failed += usize::from(want.reason.is_some());
                assert!(matches!(got.data, Cow::Borrowed(_)), "{name}: copied");
                assert_eq!(got.data.as_ref(), data, "{name}: bytes");
            }
        }
    }
    assert!(moved >= 15, "only {moved} fixtures are rebuilt");
    assert!(failed >= 15, "only {failed} fixtures fail closed");
}
