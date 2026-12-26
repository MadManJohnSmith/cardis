//! The native CLI seam (spec §2.4 of ``docs/specs/phase5-viewer-spec.md``):
//! ``fidelity-cli`` — the harness drives the port through this binary
//! exactly the way it drives the Python console scripts, so a mismatch
//! is attributable to the decoder, never to harness plumbing.
//!
//! V1 (ticket #40): **inspect mode** — the L1 slice's schema-v1
//! document, the I/O contract of ``catpart-inspect``
//! (``src/catpart/cli.py::main_inspect``): one file-path argument, the
//! summary JSON on stdout (field declaration order = the Python dict
//! construction order of ``build_inspect_report`` — spec §2.1), and a
//! classified error as one JSON line on stderr with exit 1. Usage
//! errors exit 2 (argparse convention).
//!
//! V2 (ticket #41): **export mode** — the non-composite geometry
//! slice's seam, the I/O contract of ``catpart-export``
//! (``src/catpart/cli.py::main_export``, spec §2.4): the file path
//! argument, the PLY path as the second argument, the summary JSON on
//! stdout (field declaration order = the Python dict construction
//! order of ``_export_store``), the binary-LE PLY written to the
//! second path only after the whole store decodes (failures leave no
//! partial output), and a classified error as one JSON line on stderr
//! with exit 1. Usage errors exit 2.
//!
//! # The error-class vocabularies
//!
//! Inspect (L1, two classes): the inspect seam's L1-reachable failure
//! surface is exactly the two documented file-level refusals of
//! ``build_inspect_report`` (its docstring; the twins' raise sites):
//! the short-buffer ``NotACatiaContainerError`` (a :class:`ValueError`)
//! and the path-level :class:`OSError`. This seam emits the Python
//! side's own fitness class for each
//! (``src/catpart/fitness/runner.py::_classify_file``):
//! ``{"error_class": "not-catia-container", ...}`` for the short buffer
//! (the documented non-container refusal; N-104 aligned the port with
//! the runner's label) and ``{"error_class": "crash", ...}`` for the
//! path-level refusal. The ``detail`` prose is never compared byte-wise
//! (§3.2).
//!
//! Export (L2, the geometry vocabulary): the classified-failure seam
//! of ``catpart.geometry.errors`` — ``missing-geometry-store``,
//! ``undecoded-variant``, ``malformed-store-header``,
//! ``malformed-pool-group``, ``malformed-pool-vertex``,
//! ``unreadable-file``/``io-error`` — at the twin's exact raise sites
//! (the port's ``geometry/errors.rs`` single-sources the strings; the
//! §2.3 vocabulary). The Python side's own classes for the same raise
//! sites are these kebab classes (one JSON line on stderr, exit 1);
//! no finer class exists on either side, and none is invented here.
//! The V2 fail-closed composite arms raise ``undecoded-variant`` (the
//! twin's class for every composite-path refusal; composite-path
//! EXPORTS are excluded by the harness, never false matches — the
//! ticket's hard stop; see ``geometry/export.rs``).
//!
//! Any other failure of this binary (a decode panic, a malformed
//! write) exits outside the 0/1 contract and the harness records a
//! harness-level failure — which never counts as a match (§3.2). The
//! panics mirror the twin's own unclassified crashes (the empty-file
//! mmap ``ValueError`` and past-EOF ``IndexError`` arms), which the
//! compared populations never reach.
//!
//! Numeric contract (spec §2.2): this file performs no arithmetic — it
//! is assembly and I/O only, so unlike the decode modules it carries
//! no ``suboptimal_flops`` allow (the V0 lint policy, ``lib.rs``).

use std::collections::BTreeMap;
use std::io::{Read, Write};
use std::process::ExitCode;

use port::geometry::errors::ExportError;
use port::geometry::export::build_export;
use port::inspect::{InspectDocument, build_inspect_document};
use port::product::resolve_owned_assembly;
use serde::Serialize;

/// The classified error line (the ``catpart-export``/§3.2 shape:
/// ``{"error_class": ..., "detail": ...}``, one JSON line on stderr,
/// exit 1).
#[derive(Serialize)]
struct ClassifiedError {
    error_class: &'static str,
    detail: String,
}

const USAGE: &str = "usage: fidelity-cli inspect <file>\n       fidelity-cli export [--check-header] <file> <ply-output>\n       fidelity-cli tree <root-stem> <snapshot-dir>\n       (usage errors exit 2)";

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("inspect") if args.len() == 2 => run_inspect(&args[1]),
        Some("export") if args.len() == 3 => run_export(&args[1], &args[2], false),
        Some("export") if args.len() == 4 && args[1] == "--check-header" => {
            run_export(&args[2], &args[3], true)
        }
        Some("tree") if args.len() == 3 => run_tree(&args[1], &args[2]),
        _ => {
            eprint!("{USAGE}");
            ExitCode::from(2)
        }
    }
}

/// The twin of ``catpart.cli.main_inspect``: the path-level refusals
/// (stat, read — the OSError arm, the crash class), then the shared
/// whole-buffer document build (``inspect.rs``, the builder the WASM
/// boundary also drives), then the document on stdout.
fn run_inspect(path: &str) -> ExitCode {
    if let Err(err) = std::fs::metadata(path) {
        return emit_classified("crash", &format!("{path}: {err}"));
    }
    let data = match std::fs::read(path) {
        Ok(data) => data,
        Err(err) => return emit_classified("crash", &format!("{path}: {err}")),
    };
    let document: InspectDocument = match build_inspect_document(&data) {
        Ok(document) => document,
        Err(refusal) => return emit_classified(refusal.error_class, &refusal.detail),
    };
    let stdout = std::io::stdout().lock();
    if let Err(err) = serde_json::to_writer_pretty(stdout, &document) {
        return emit_classified("crash", &format!("cannot write the document: {err}"));
    }
    let _ = std::io::stdout().lock().write_all(b"\n");
    ExitCode::SUCCESS
}

/// The twin of ``catpart.geometry.build_export`` (and, with
/// ``check_header == true``, ``catpart.cli.main_export``): optionally
/// validate the outer 32-byte ``V5_CFV2`` header first (emitting
/// ``not-a-catia-container`` on non-CATIA inputs), then run the
/// classified decode (the PLY is written only after the whole store
/// decodes — failures leave no partial output), then print the summary
/// JSON on stdout.
fn run_export(path: &str, out_path: &str, check_header: bool) -> ExitCode {
    if check_header {
        let mut file = match std::fs::File::open(path) {
            Ok(file) => file,
            Err(err) => {
                return emit_classified("unreadable-file", &format!("cannot read {path}: {err}"));
            }
        };
        let mut head = [0u8; 32];
        let mut read_len = 0usize;
        while read_len < head.len() {
            match file.read(&mut head[read_len..]) {
                Ok(0) => break,
                Ok(n) => read_len += n,
                Err(err) => {
                    return emit_classified(
                        "unreadable-file",
                        &format!("cannot read {path}: {err}"),
                    );
                }
            }
        }
        if read_len < 32 {
            return emit_classified(
                "not-a-catia-container",
                &format!("not a CATIA V5 container: header needs 32 bytes, got {read_len}"),
            );
        }
        if &head[..8] != b"V5_CFV2\0" {
            return emit_classified(
                "not-a-catia-container",
                "not a CATIA V5 container: file does not start with a valid CATIA V5 header",
            );
        }
    }
    match build_export(path, out_path) {
        Ok(summary) => {
            let stdout = std::io::stdout().lock();
            if let Err(err) = serde_json::to_writer_pretty(stdout, &summary) {
                return emit_classified("io-error", &format!("cannot write the summary: {err}"));
            }
            let _ = std::io::stdout().lock().write_all(b"\n");
            ExitCode::SUCCESS
        }
        Err(ExportError {
            error_class,
            detail,
        }) => emit_classified(error_class, &detail),
    }
}

/// The W5 parity seam: walk the V5R26 name-table tree under ``root`` over
/// every ``*.CATProduct`` of ``dir`` and print the tree document JSON. The
/// Python twin is ``catpart.fixtures_assembly.resolve_owned_assembly`` fed
/// the same document set; the parity probe compares canonical JSON.
fn run_tree(root: &str, dir: &str) -> ExitCode {
    let mut documents: BTreeMap<String, Vec<u8>> = BTreeMap::new();
    let entries = match std::fs::read_dir(dir) {
        Ok(entries) => entries,
        Err(err) => return emit_classified("crash", &format!("{dir}: {err}")),
    };
    for entry in entries.flatten() {
        let path = entry.path();
        if path.extension().and_then(|e| e.to_str()) == Some("CATProduct") {
            match std::fs::read(&path) {
                Ok(data) => {
                    documents.insert(
                        path.file_stem()
                            .unwrap_or_default()
                            .to_string_lossy()
                            .to_string(),
                        data,
                    );
                }
                Err(err) => {
                    return emit_classified("crash", &format!("{}: {err}", path.to_string_lossy()));
                }
            }
        }
    }
    let tree = resolve_owned_assembly(root, &documents);
    let stdout = std::io::stdout().lock();
    if let Err(err) = serde_json::to_writer(stdout, &tree) {
        return emit_classified("crash", &format!("cannot write the tree: {err}"));
    }
    let _ = std::io::stdout().lock().write_all(b"\n");
    ExitCode::SUCCESS
}

/// One JSON ``{"error_class": ..., "detail": ...}`` line on stderr,
/// exit 1 (the classified-failure contract, §3.2).
fn emit_classified(error_class: &'static str, detail: &str) -> ExitCode {
    let error = ClassifiedError {
        error_class,
        detail: detail.to_string(),
    };
    // The error line is the failure artifact — write it, then exit.
    let mut stderr = std::io::stderr().lock();
    let _ = serde_json::to_writer(&mut stderr, &error);
    let _ = stderr.write_all(b"\n");
    ExitCode::from(1)
}
