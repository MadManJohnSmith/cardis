//! Per-file version detection via the embedded release markers — the
//! port of the Python reference module ``catpart.version``
//! (``src/catpart/version.py``), per spec §2.1 of
//! ``docs/specs/phase5-viewer-spec.md`` (CNEXTINFOS detection). Both of
//! the twin's laws, in its fixed order: law 1, the CNEXTINFOS marker;
//! law 2, the pre-R15 forms ([`prer15_candidates`]), tried only after
//! law 1 fails over both windows.
//!
//! The twin's docstring carries the anchored token rule (a release
//! token counts only when ``CNEXTINFOS`` occurs within the 128 bytes
//! preceding it — the naive ``V5 Rxx`` patterns are a documented
//! negative) and the windowing (8 KB primary, 64 KB fallback, else
//! ``unknown``); this port cites, never restates. The scan mirrors the
//! evidence scan exactly, including the leftmost-anchored-token rule
//! (the marker line repeats across saves; the evidence distribution is
//! the leftmost token, header_scan.py rule) and the non-overlapping
//! match consumption of the twin's :meth:`re.Pattern.finditer` — a
//! straddling token missed by the truncated primary window is
//! recovered by the fallback, matching the scan's counting rule.
//!
//! Evidence (the same citations the twin's docstring carries):
//!
//! - ``docs/evidence/2026-11-07-container-triage.md`` ("Per-file
//!   version marker" — the CNEXTINFOS-anchored release token, the
//!   windowing counts, the naive-pattern negative)
//! - ``docs/evidence/2026-11-29-phase4-fidelity-and-laws.md`` §5
//!   (audit debt #7 — the pre-R15 ``CATIAV5Rnn`` property-value and
//!   ``V5Rnn-<tag>`` build-tag forms, the identifier-embedded negative)
//!
//! Numeric contract (spec §2.2 point 3): decode module — the
//! ``suboptimal_flops`` allow below is the pinned carve-out (mul_add
//! changes rounding and flips exact-equality decisions); see the
//! crate docs in ``lib.rs`` for the full policy.
#![allow(clippy::suboptimal_flops)]

use crate::sort::SharedSort;

/// The ``unknown`` bucket (twin: :data:`catpart.version.UNKNOWN`).
pub const UNKNOWN: &str = "unknown";
/// Primary window (twin: :data:`catpart.version.PRIMARY_WINDOW`) —
/// 1402/1818 corpus files.
pub const PRIMARY_WINDOW: usize = 8192;
/// Fallback window (twin: :data:`catpart.version.FALLBACK_WINDOW`) —
/// +78 files, 1480/1818 = 81.4%.
pub const FALLBACK_WINDOW: usize = 65536;

/// Prefix bytes of the documented marker line (twin:
/// ``catpart.version._ANCHOR``): ``CNEXTINFOS``.
const ANCHOR: &[u8] = b"CNEXTINFOS";
/// 128 leaves headroom for line-form variation while still anchoring
/// the token to the line (twin: ``_ANCHOR_SPAN``; the documented line
/// carries the anchor 64 bytes back).
const ANCHOR_SPAN: usize = 128;

/// The window that produced the version (twin:
/// ``catpart.version.Window``): ``"8k" | "64k" | "unknown"``.
pub type Window = &'static str;

/// Try to match the twin's anchored release-token pattern
/// ``V5R(\d{2})SP(\d+)HF(\d+)`` at ``at``; return the token's end
/// offset. Hand-rolled because the crate carries no regex dependency
/// (spec §2.1: exactly serde/serde_json/wasm-bindgen) — the shape is
/// literal ``V5R``, exactly two digits, ``SP``, one-or-more digits,
/// ``HF``, one-or-more digits (greedy backtracking can never rescue a
/// failed ``HF`` placement: every backtrack position starts with a
/// digit, never ``H``).
fn token_end(view: &[u8], at: usize) -> Option<usize> {
    let mut i = at;
    if view.get(i..i + 3)? != b"V5R" {
        return None;
    }
    i += 3;
    for _ in 0..2 {
        if !view.get(i)?.is_ascii_digit() {
            return None;
        }
        i += 1;
    }
    if view.get(i..i + 2)? != b"SP" {
        return None;
    }
    i += 2;
    let sp_digits_start = i;
    while view.get(i).is_some_and(u8::is_ascii_digit) {
        i += 1;
    }
    if i == sp_digits_start || view.get(i..i + 2)? != b"HF" {
        return None;
    }
    i += 2;
    let hf_digits_start = i;
    while view.get(i).is_some_and(u8::is_ascii_digit) {
        i += 1;
    }
    if i == hf_digits_start {
        return None;
    }
    Some(i)
}

/// :func:`detect_version` plus the window that produced it (twin:
/// :func:`catpart.version.detect_version_with_window`).
///
/// Returns ``(version, window)`` with ``window`` in ``{"8k", "64k",
/// "unknown"}`` — the bucket split behind the evidence counts (1402 in
/// 8 KB, +78 in the 64 KB fallback, 338 unknown). The manifest-backfill
/// script reports this split. The marker law is checked across both
/// windows before the pre-R15 law starts, so a marker anywhere in the
/// 64 KB head always wins over a pre-R15 token.
pub fn detect_version_with_window(data: &[u8]) -> (String, Window) {
    for (name, window) in [("8k", PRIMARY_WINDOW), ("64k", FALLBACK_WINDOW)] {
        let view = &data[..data.len().min(window)];
        // finditer semantics: matches are consumed non-overlapping,
        // left to right, whether or not the anchor check accepts them.
        let mut i = 0usize;
        while i < view.len() {
            match token_end(view, i) {
                Some(end) => {
                    let head_start = i.saturating_sub(ANCHOR_SPAN);
                    if contains(&view[head_start..i], ANCHOR) {
                        // The token bytes are ASCII by construction.
                        let token = String::from_utf8_lossy(&view[i..end]).into_owned();
                        return (token, name);
                    }
                    i = end;
                }
                None => i += 1,
            }
        }
    }
    // Law 2 (pre-R15 forms): no CNEXTINFOS token anywhere in the head;
    // same window hierarchy, leftmost anchored token wins.
    for (name, window) in [("8k", PRIMARY_WINDOW), ("64k", FALLBACK_WINDOW)] {
        if let Some(&(_, release)) = prer15_candidates(&data[..data.len().min(window)]).first() {
            return (format!("V5R{release}"), name);
        }
    }
    (UNKNOWN.to_string(), "unknown")
}

/// Ordered ``(token start, release)`` pre-R15 candidates in ``view``
/// (twin: :func:`catpart.version.prer15_candidates`).
///
/// The twin's two patterns, hand-rolled (no regex dependency, see
/// [`token_end`]): the property-value form ``CATIAV5R(\d{1,2})``,
/// whose token starts 5 bytes past the ``CATIA`` prefix, and the
/// build-tag form ``V5R(\d{1,2})-``. Both are collected and sorted by
/// ``(start, release)`` like the twin's tuple sort. Neither pattern can
/// start a second match inside a first one, so a scan at every offset
/// equals ``finditer``'s non-overlapping consumption.
pub fn prer15_candidates(view: &[u8]) -> Vec<(usize, u32)> {
    let mut cands = Vec::new();
    for at in 0..view.len() {
        if view[at..].starts_with(b"CATIAV5R") {
            // \d{1,2}, greedy: one or two ASCII digits.
            let digits = &view[at + 8..];
            let n = digits
                .iter()
                .take(2)
                .take_while(|b| b.is_ascii_digit())
                .count();
            if n > 0 {
                cands.push((at + 5, release_number(&digits[..n])));
            }
        }
        if let Some(release) = buildtag_release(view, at) {
            cands.push((at, release));
        }
    }
    cands.shared_sort();
    cands
}

/// Match the twin's ``V5R(\d{1,2})-`` at ``at``: backtracking over the
/// greedy ``\d{1,2}`` means the ``-`` may follow either the first or
/// the second digit (two digits preferred).
fn buildtag_release(view: &[u8], at: usize) -> Option<u32> {
    if !view.get(at..)?.starts_with(b"V5R") {
        return None;
    }
    let rest = &view[at + 3..];
    for n in [2usize, 1] {
        if rest.len() > n && rest[..n].iter().all(u8::is_ascii_digit) && rest[n] == b'-' {
            return Some(release_number(&rest[..n]));
        }
    }
    None
}

/// ``int()`` of one or two ASCII digits.
fn release_number(digits: &[u8]) -> u32 {
    digits
        .iter()
        .fold(0, |acc, d| acc * 10 + u32::from(d - b'0'))
}

/// Return the release marker in ``data``, or [`UNKNOWN`] (twin:
/// :func:`catpart.version.detect_version`): the CNEXTINFOS marker law
/// over the primary 8 KB window, then the 64 KB fallback window; the
/// pre-R15 law over the same windows only when no marker exists; else
/// the unknown bucket.
pub fn detect_version(data: &[u8]) -> String {
    detect_version_with_window(data).0
}

/// ``needle in haystack`` for byte slices (the twin scans with
/// ``in`` over the anchor window).
fn contains(haystack: &[u8], needle: &[u8]) -> bool {
    needle.is_empty()
        || haystack
            .windows(needle.len())
            .any(|window| window == needle)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn marker_line(release: &str) -> Vec<u8> {
        let mut bytes = b"NOTHING-CNEXTINFOS-UpdateVersion-StreamBlock-".to_vec();
        bytes.extend_from_slice(b"SafeEarlyBlock-StrongEarly&");
        bytes.extend_from_slice(release.as_bytes());
        bytes.extend_from_slice(b" built on 01-15-2014.20.00");
        bytes
    }

    #[test]
    fn detects_anchored_token_in_primary_window() {
        let mut data = vec![0u8; 0x600];
        data.extend_from_slice(&marker_line("V5R21SP0HF0"));
        assert_eq!(detect_version(&data), "V5R21SP0HF0");
        assert_eq!(detect_version_with_window(&data).1, "8k");
    }

    #[test]
    fn unanchored_token_is_not_a_marker() {
        // The release token without CNEXTINFOS in the preceding 128 bytes:
        // the documented negative (naive patterns).
        let mut data = vec![0u8; 0x600];
        data.extend_from_slice(b"plain V5R21SP0HF0 token, no anchor");
        assert_eq!(detect_version(&data), UNKNOWN);
    }

    #[test]
    fn fallback_window_recovers_straddling_token() {
        // The token straddles the 8 KB boundary: missed by the truncated
        // primary window, recovered by the 64 KB fallback.
        let mut data = vec![0u8; 0];
        data.extend_from_slice(&vec![0u8; PRIMARY_WINDOW - 4]);
        data.extend_from_slice(&marker_line("V5R19SP0HF0"));
        assert_eq!(detect_version_with_window(&data).1, "64k");
        assert_eq!(detect_version(&data), "V5R19SP0HF0");
    }

    #[test]
    fn leftmost_anchored_token_wins() {
        let mut data = vec![0u8; 0x600];
        data.extend_from_slice(&marker_line("V5R16SP0HF0"));
        data.extend_from_slice(&marker_line("V5R21SP0HF0"));
        assert_eq!(detect_version(&data), "V5R16SP0HF0");
    }

    #[test]
    fn no_marker_anywhere_is_unknown() {
        let data = vec![0x42u8; 70000];
        assert_eq!(
            detect_version_with_window(&data),
            (UNKNOWN.to_string(), "unknown")
        );
    }

    #[test]
    fn malformed_token_shapes_decline() {
        // \d{2}: one release digit is not a token.
        let mut one_digit = vec![0u8; 16];
        one_digit.extend_from_slice(b"CNEXTINFOS V5R1SP0HF0");
        assert_eq!(detect_version(&one_digit), UNKNOWN);
        // \d+ after HF is mandatory.
        let mut no_hf_digits = vec![0u8; 16];
        no_hf_digits.extend_from_slice(b"CNEXTINFOS V5R19SP0HF");
        assert_eq!(detect_version(&no_hf_digits), UNKNOWN);
        // \d+ after SP is mandatory.
        let mut no_sp_digits = vec![0u8; 16];
        no_sp_digits.extend_from_slice(b"CNEXTINFOS V5R19SPHF0");
        assert_eq!(detect_version(&no_sp_digits), UNKNOWN);
    }

    // Law 2 (pre-R15): the twin's ``tests/test_version.py`` cases and
    // the pinned census selftest cases
    // (``scripts/triage/prer15_version_census.py``), byte for byte.

    fn zeros_then(n: usize, tail: &[u8]) -> Vec<u8> {
        let mut data = vec![0u8; n];
        data.extend_from_slice(tail);
        data
    }

    #[test]
    fn prer15_property_value_form() {
        let data = zeros_then(
            32,
            b"\x14\x00MinimalVersionToRead\x0e\x00\x00\x00\x0a\x00\x00\x00CATIAV5R11\x0f\x00LastSaveVersion",
        );
        assert_eq!(
            detect_version_with_window(&data),
            ("V5R11".to_string(), "8k")
        );
    }

    #[test]
    fn prer15_build_tag_form() {
        let tagged = zeros_then(32, b"\x12\x00\x00\x00  V5R12-HCN:052003\x80\x80");
        assert_eq!(detect_version(&tagged), "V5R12");
        assert_eq!(
            detect_version(b"\x00\x01V6\x00\x00\x0a\x00\x00\x00V5R10-TYCX"),
            "V5R10"
        );
        let one_digit = zeros_then(32, b"\x20\x00\x00\x00V5R8-Dassault Systemes 2001-");
        assert_eq!(detect_version(&one_digit), "V5R8");
    }

    #[test]
    fn prer15_named_identifier_is_not_a_version() {
        let data = zeros_then(32, b"4-MfgBatchV5R11_Drilling_Rotabl\x00\x00V5R14\x00");
        assert_eq!(detect_version(&data), UNKNOWN);
        assert_eq!(detect_version(b"\x00V5R14\x00"), UNKNOWN);
    }

    #[test]
    fn prer15_past_8k_window_falls_back() {
        let data = zeros_then(9000, b"\x0e\x00\x00\x00\x0a\x00\x00\x00CATIAV5R13\x00");
        assert_eq!(
            detect_version_with_window(&data),
            ("V5R13".to_string(), "64k")
        );
    }

    #[test]
    fn marker_form_wins_over_prer15_token() {
        // A pre-R15 token in the 8 KB window, the CNEXTINFOS marker only
        // past it: law 1 is tried over both windows first.
        let mut data = zeros_then(32, b"\x0a\x00\x00\x00CATIAV5R14\x00");
        data.extend_from_slice(&vec![0u8; 9000]);
        data.extend_from_slice(&marker_line("V5R19SP0HF0"));
        assert_eq!(
            detect_version_with_window(&data),
            ("V5R19SP0HF0".to_string(), "64k")
        );
    }

    #[test]
    fn prer15_leftmost_anchored_token_wins() {
        let mut data = zeros_then(32, b"\x0e\x00\x00\x00V5R15-PlantShip\x00");
        data.extend_from_slice(b"\x0a\x00\x00\x00CATIAV5R14\x00");
        assert_eq!(detect_version(&data), "V5R15");
        let starts: Vec<usize> = prer15_candidates(&data).iter().map(|c| c.0).collect();
        let mut sorted = starts.clone();
        sorted.sort_unstable();
        assert_eq!(starts, sorted);
    }

    #[test]
    fn prer15_candidates_shapes() {
        // ``CATIAV5R13-`` yields the same token from both forms at the
        // same start (the twin's docstring): one start, one release.
        assert_eq!(prer15_candidates(b"xCATIAV5R13-"), vec![(6, 13), (6, 13)]);
        // \d{1,2} greedy: a third digit is not part of the release, and
        // the build tag needs its ``-`` right after one or two digits.
        assert_eq!(prer15_candidates(b"CATIAV5R123"), vec![(5, 12)]);
        assert_eq!(prer15_candidates(b"V5R123-"), vec![]);
        assert_eq!(prer15_candidates(b"V5R07-"), vec![(0, 7)]);
        // The CATIA prefix needs a digit after ``V5R``.
        assert_eq!(prer15_candidates(b"CATIAV5Rx"), vec![]);
        assert_eq!(prer15_candidates(b"CATIAV5R"), vec![]);
    }
}
