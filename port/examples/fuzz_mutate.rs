//! Stdlib-only mutation fuzzer for the parser targets (N-803, #926;
//! maintainer harness, not part of the gate).
//!
//! The cargo-fuzz targets in `fuzz/` need cargo-fuzz and a nightly
//! toolchain; this runner needs neither. It drives the same target
//! bodies (`fuzz/targets.rs`) with a blind mutation loop over a seed
//! directory: no coverage feedback, so it is a smoke test of the
//! robustness contract (no panic on any input), not a replacement for
//! a libFuzzer run. Every panic is caught, de-duplicated by its source
//! location and its first reproducer written to the crash directory.
//!
//! Usage (from `port/`; the seeds come from
//! `scripts/fuzz_parsers.py --write-seeds`):
//! ```text
//! cargo run --release --example fuzz_mutate -- <target> <seed-dir> <seconds> <rng-seed> <crash-dir>
//! ```
//! `<target>` is one of `header`, `container_table`, `trailer`,
//! `store_span`. The last stdout line is the machine-readable summary
//! `target=… seconds=… execs=… seeds=… unique_panics=…`; one
//! `panic …` line precedes it per unique panic location.

use std::collections::BTreeMap;
use std::fs;
use std::panic;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

#[path = "../fuzz/targets.rs"]
mod targets;

/// Tokens the parsers look for; splicing them in reaches the deeper
/// arms far sooner than random bytes do.
const DICTIONARY: [&[u8]; 9] = [
    b"V5_CFV2\x00",
    b"CATIA_V5 CB0001\x00",
    b"CB__END\x00",
    b"CATStorageProperty",
    b"\x34\x12CATStorageProperty",
    b"CATUnicodeString\xa0\x02\x00\x00\x00\x00\x34",
    b"\x02\x00\x81\x20",
    b"\x01\x00\x6c\x00\x02\x00\x00\x00",
    b"\xff\xff\xff\xff\xff\xff\xff\xff",
];

const INTERESTING_U32: [u32; 9] = [0, 1, 7, 8, 32, 36, 0x7fff_ffff, 0x8000_0000, 0xffff_ffff];

/// xorshift64*: deterministic per `<rng-seed>`, no dependency.
struct Rng(u64);

impl Rng {
    fn next(&mut self) -> u64 {
        self.0 ^= self.0 >> 12;
        self.0 ^= self.0 << 25;
        self.0 ^= self.0 >> 27;
        self.0.wrapping_mul(0x2545_f491_4f6c_dd1d)
    }

    fn below(&mut self, n: usize) -> usize {
        if n == 0 {
            0
        } else {
            (self.next() % n as u64) as usize
        }
    }
}

fn mutate(rng: &mut Rng, seeds: &[Vec<u8>], input: &mut Vec<u8>) {
    let rounds = 1 + rng.below(4);
    for _ in 0..rounds {
        let len = input.len();
        match rng.below(9) {
            0 if len > 0 => {
                let at = rng.below(len);
                input[at] ^= 1 << rng.below(8);
            }
            1 if len > 0 => {
                let at = rng.below(len);
                input[at] = rng.next() as u8;
            }
            2 if len >= 4 => {
                let at = rng.below(len - 3);
                let value = INTERESTING_U32[rng.below(INTERESTING_U32.len())];
                let bytes = if rng.below(2) == 0 {
                    value.to_be_bytes()
                } else {
                    value.to_le_bytes()
                };
                input[at..at + 4].copy_from_slice(&bytes);
            }
            3 => {
                let at = rng.below(len + 1);
                let token = DICTIONARY[rng.below(DICTIONARY.len())];
                if rng.below(2) == 0 || at + token.len() > len {
                    input.splice(at..at, token.iter().copied());
                } else {
                    input[at..at + token.len()].copy_from_slice(token);
                }
            }
            4 if len > 0 => {
                let lo = rng.below(len);
                let hi = (lo + 1 + rng.below(64)).min(len);
                input.drain(lo..hi);
            }
            5 => {
                let at = rng.below(len + 1);
                let n = 1 + rng.below(32);
                let bytes: Vec<u8> = (0..n).map(|_| rng.next() as u8).collect();
                input.splice(at..at, bytes);
            }
            6 if len > 0 => input.truncate(rng.below(len)),
            7 => {
                let other = &seeds[rng.below(seeds.len())];
                if !other.is_empty() {
                    let lo = rng.below(other.len());
                    let hi = (lo + 1 + rng.below(256)).min(other.len());
                    let at = rng.below(len + 1);
                    input.splice(at..at, other[lo..hi].iter().copied());
                }
            }
            _ if len >= 2 => {
                // Duplicate a run in place: repeated tables and blocks.
                let lo = rng.below(len);
                let hi = (lo + 1 + rng.below(128)).min(len);
                let run = input[lo..hi].to_vec();
                input.splice(hi..hi, run);
            }
            _ => input.push(rng.next() as u8),
        }
    }
}

fn load_seeds(dir: &Path) -> Vec<Vec<u8>> {
    let mut paths: Vec<PathBuf> = fs::read_dir(dir)
        .expect("seed dir")
        .map(|entry| entry.expect("seed entry").path())
        .filter(|path| path.is_file())
        .collect();
    paths.sort();
    paths
        .iter()
        .map(|path| fs::read(path).expect("seed file"))
        .collect()
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 6 {
        eprintln!(
            "usage: fuzz_mutate <target> <seed-dir> <seconds> <rng-seed> <crash-dir> \
             (targets: header, container_table, trailer, store_span)"
        );
        std::process::exit(2);
    }
    let name = args[1].as_str();
    let target = targets::TARGETS
        .iter()
        .find(|(n, _)| *n == name)
        .map(|(_, f)| *f)
        .unwrap_or_else(|| {
            eprintln!("unknown target {name}");
            std::process::exit(2);
        });
    let seeds = load_seeds(Path::new(&args[2]));
    assert!(!seeds.is_empty(), "no seeds in {}", args[2]);
    let budget = Duration::from_secs(args[3].parse().expect("seconds"));
    let mut rng = Rng(args[4].parse::<u64>().expect("rng seed") | 1);
    let crash_dir = PathBuf::from(&args[5]);
    fs::create_dir_all(&crash_dir).expect("crash dir");

    // The hook records where a panic happened instead of printing it.
    let last = Arc::new(Mutex::new(String::new()));
    let hook_last = Arc::clone(&last);
    panic::set_hook(Box::new(move |info| {
        let at = info
            .location()
            .map(|l| format!("{}:{}", l.file(), l.line()))
            .unwrap_or_default();
        let msg = info
            .payload()
            .downcast_ref::<String>()
            .cloned()
            .or_else(|| info.payload().downcast_ref::<&str>().map(|s| s.to_string()))
            .unwrap_or_default();
        *hook_last.lock().unwrap() = format!("{at} {msg}");
    }));

    // Seeds first, unmutated: a seed that panics is a finding too.
    let mut panics: BTreeMap<String, (usize, usize)> = BTreeMap::new();
    let mut record = |input: &[u8], execs: u64| {
        if panic::catch_unwind(|| target(input)).is_err() {
            let full = last.lock().unwrap().clone();
            let location = full.split(' ').next().unwrap_or("").to_string();
            let entry = panics.entry(location).or_insert((0, input.len()));
            entry.0 += 1;
            if entry.0 == 1 {
                let path = crash_dir.join(format!("{name}-{execs}.bin"));
                fs::write(&path, input).expect("write crash");
                println!(
                    "panic target={name} exec={execs} len={} file={} at={full}",
                    input.len(),
                    path.display()
                );
            }
        }
    };
    let mut execs: u64 = 0;
    for seed in &seeds {
        execs += 1;
        record(seed, execs);
    }
    let start = Instant::now();
    let mut input = Vec::new();
    while start.elapsed() < budget {
        for _ in 0..64 {
            input.clear();
            input.extend_from_slice(&seeds[rng.below(seeds.len())]);
            mutate(&mut rng, &seeds, &mut input);
            execs += 1;
            record(&input, execs);
        }
    }
    println!(
        "target={name} seconds={} execs={execs} seeds={} unique_panics={}",
        budget.as_secs(),
        seeds.len(),
        panics.len()
    );
}
