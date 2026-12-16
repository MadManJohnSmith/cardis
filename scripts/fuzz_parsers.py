"""Fuzz the Python reference parsers (N-803, #926).

Four targets, the same four as the port's cargo-fuzz targets
(``port/fuzz/targets.rs``):

- ``header``           :func:`catpart.header.parse_header`
- ``container_table``  :func:`catpart.containers.parse_container_table`
                       + :func:`catpart.containers.detect_kind`
- ``trailer``          :func:`catpart.trailer.parse_trailer`
- ``store_span``       :func:`catpart.geometry.store.valid_blocks` +
                       :func:`catpart.geometry.store.locate_store` on
                       every block, the way ``geometry/export.py`` calls it

L1 says "clean parse": a parser handed any bytes either returns or
raises its documented refusal (``NotACatiaContainerError`` for a short
header, ``ExportError`` for a malformed store). Any other exception is
a finding, even if no corpus file triggers it.

Seeds are the synthetic fixtures of ``tests/fixtures_gen.py`` only
(every ``build_fixture`` variant for both kinds plus the see-body crease
fixture); no corpus file is read, held-out or Dev.

Engines:

- ``mutate`` (default, stdlib only): a blind, deterministic mutation
  loop (bit flips, interesting dwords, parser tokens, deletes, inserts,
  truncation, splices between seeds). No coverage feedback.
- ``atheris``: coverage-guided libFuzzer through atheris, when it is
  installed (``pip install atheris``); one target per process.

``--replay FILE...`` runs each given file once through the target and
reports what it raises (the committed crash fixtures live in
``tests/fixtures/fuzz/``).

``--write-seeds DIR`` writes the seed corpus as files (``DIR/<target>/``)
for ``cargo fuzz run <target> DIR/<target>`` and the port's stdlib runner
``port/examples/fuzz_mutate.rs``.

Usage::

    python scripts/fuzz_parsers.py --target store_span --seconds 300
    python scripts/fuzz_parsers.py --engine atheris --target trailer -- -max_total_time=3600
    python scripts/fuzz_parsers.py --write-seeds port/fuzz/corpus
    python scripts/fuzz_parsers.py --target store_span --replay tests/fixtures/fuzz/*.bin

The last stdout line of a ``mutate`` run is the summary
``target=… seconds=… execs=… seeds=… unique_crashes=…``; one ``crash …``
line precedes it per unique crash site (exception type + innermost
``src/catpart`` frame), whose first reproducer goes to ``--crash-dir``.
Run report and how-to: docs/evidence/2026-12-15-dyn-834-parser-fuzz.md.
"""

from __future__ import annotations

import argparse
import random
import struct
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for extra in (ROOT / "src", ROOT / "tests"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from catpart.containers import detect_kind, parse_container_table  # noqa: E402
from catpart.geometry import store  # noqa: E402
from catpart.geometry.errors import ExportError  # noqa: E402
from catpart.header import NotACatiaContainerError, parse_header  # noqa: E402
from catpart.trailer import parse_trailer  # noqa: E402


def fuzz_header(data: bytes) -> None:
    try:
        parse_header(data)
    except NotACatiaContainerError:
        pass


def fuzz_container_table(data: bytes) -> None:
    detect_kind(parse_container_table(data))


def fuzz_trailer(data: bytes) -> None:
    parse_trailer(data)


def fuzz_store_span(data: bytes) -> None:
    d8_outer = int.from_bytes(data[8:12], "big") if len(data) >= 12 else 0
    blocks = store.valid_blocks(data)
    for blk, _ in blocks:
        try:
            store.locate_store(data, blk, blocks, d8_outer)
        except ExportError:
            pass


TARGETS = {
    "header": fuzz_header,
    "container_table": fuzz_container_table,
    "trailer": fuzz_trailer,
    "store_span": fuzz_store_span,
}

DICTIONARY = (
    b"V5_CFV2\x00",
    b"CATIA_V5 CB0001\x00",
    b"CB__END\x00",
    b"CATStorageProperty",
    b"\x34\x12CATStorageProperty",
    b"CATUnicodeString\xa0\x02\x00\x00\x00\x00\x34",
    b"\x02\x00\x81\x20",
    b"\x01\x00\x6c\x00\x02\x00\x00\x00",
    b"\xff" * 8,
)
INTERESTING_U32 = (0, 1, 7, 8, 32, 36, 0x7FFF_FFFF, 0x8000_0000, 0xFFFF_FFFF)


def seed_corpus() -> list[tuple[str, bytes]]:
    """``(name, bytes)`` of every synthetic fixture, in a fixed order."""
    import fixtures_gen

    seeds = []
    for variant in fixtures_gen.VALID_VARIANTS + fixtures_gen.CORRUPTED_VARIANTS:
        for kind in sorted(fixtures_gen.KIND_RECORDS):
            data = fixtures_gen.build_fixture(kind, variant=variant)
            seeds.append((f"{kind}-{variant or 'valid'}", data))
    seeds.append(("seebody-crease", fixtures_gen.build_seebody_crease_fixture()))
    return seeds


def mutate(rng: random.Random, seeds: list[bytes], data: bytes) -> bytes:
    buf = bytearray(data)
    for _ in range(rng.randint(1, 4)):
        n = len(buf)
        op = rng.randrange(9)
        if op == 0 and n:
            buf[rng.randrange(n)] ^= 1 << rng.randrange(8)
        elif op == 1 and n:
            buf[rng.randrange(n)] = rng.randrange(256)
        elif op == 2 and n >= 4:
            at = rng.randrange(n - 3)
            fmt = ">I" if rng.randrange(2) == 0 else "<I"
            buf[at : at + 4] = struct.pack(fmt, rng.choice(INTERESTING_U32))
        elif op == 3:
            at = rng.randrange(n + 1)
            token = rng.choice(DICTIONARY)
            if rng.randrange(2) == 0 or at + len(token) > n:
                buf[at:at] = token
            else:
                buf[at : at + len(token)] = token
        elif op == 4 and n:
            lo = rng.randrange(n)
            del buf[lo : min(n, lo + 1 + rng.randrange(64))]
        elif op == 5:
            at = rng.randrange(n + 1)
            buf[at:at] = bytes(rng.randrange(256) for _ in range(rng.randint(1, 32)))
        elif op == 6 and n:
            del buf[rng.randrange(n) :]
        elif op == 7:
            other = rng.choice(seeds)
            if other:
                lo = rng.randrange(len(other))
                at = rng.randrange(n + 1)
                buf[at:at] = other[lo : lo + 1 + rng.randrange(256)]
        elif n >= 2:
            lo = rng.randrange(n)
            hi = min(n, lo + 1 + rng.randrange(128))
            buf[hi:hi] = buf[lo:hi]
        else:
            buf.append(rng.randrange(256))
    return bytes(buf)


def crash_site(exc: BaseException) -> str:
    """Exception type + innermost frame under ``src/catpart`` (dedup key)."""
    site = "?"
    for frame in traceback.extract_tb(exc.__traceback__):
        if "catpart" in Path(frame.filename).parts:
            rel = (
                Path(frame.filename).relative_to(ROOT)
                if ROOT in Path(frame.filename).parents
                else frame.filename
            )
            site = f"{rel}:{frame.lineno}"
    return f"{type(exc).__name__}@{site}"


def run_mutate(target: str, seconds: float, rng_seed: int, crash_dir: Path) -> int:
    fn = TARGETS[target]
    seeds = [data for _, data in seed_corpus()]
    rng = random.Random(f"N-803:{target}:{rng_seed}")
    crash_dir.mkdir(parents=True, exist_ok=True)
    found: dict[str, int] = {}
    execs = 0

    def run(data: bytes) -> None:
        nonlocal execs
        execs += 1
        try:
            fn(data)
        except Exception as exc:  # every non-refusal exception is a finding
            site = crash_site(exc)
            found[site] = found.get(site, 0) + 1
            if found[site] == 1:
                path = crash_dir / f"{target}-{execs}.bin"
                path.write_bytes(data)
                print(
                    f"crash target={target} exec={execs} len={len(data)} file={path} at={site} msg={exc}"
                )

    for data in seeds:
        run(data)
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        for _ in range(16):
            run(mutate(rng, seeds, rng.choice(seeds)))
    print(
        f"target={target} seconds={seconds:g} execs={execs} seeds={len(seeds)} unique_crashes={len(found)}"
    )
    return 1 if found else 0


def run_atheris(target: str, libfuzzer_args: list[str]) -> int:
    try:
        import atheris
    except ImportError:
        print(
            "atheris is not installed: pip install atheris (or use --engine mutate)",
            file=sys.stderr,
        )
        return 2
    fn = TARGETS[target]
    atheris.Setup([sys.argv[0], *libfuzzer_args], lambda data: fn(bytes(data)))
    atheris.Fuzz()
    return 0


def run_replay(target: str, files: list[Path]) -> int:
    fn = TARGETS[target]
    crashed = 0
    for path in files:
        try:
            fn(path.read_bytes())
        except Exception as exc:  # the same finding rule as the mutate engine
            crashed += 1
            print(f"crash target={target} file={path} at={crash_site(exc)} msg={exc}")
        else:
            print(f"clean target={target} file={path}")
    return 1 if crashed else 0


def write_seeds(out: Path) -> int:
    seeds = seed_corpus()
    for target in TARGETS:
        directory = out / target
        directory.mkdir(parents=True, exist_ok=True)
        for name, data in seeds:
            (directory / f"{name}.bin").write_bytes(data)
    print(f"wrote {len(seeds)} seeds x {len(TARGETS)} targets under {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--target", choices=sorted(TARGETS))
    parser.add_argument("--engine", choices=("mutate", "atheris"), default="mutate")
    parser.add_argument("--seconds", type=float, default=60.0)
    parser.add_argument("--rng-seed", type=int, default=0)
    parser.add_argument("--crash-dir", type=Path, default=Path("fuzz-crashes"))
    parser.add_argument("--write-seeds", type=Path, metavar="DIR")
    parser.add_argument("--replay", type=Path, nargs="+", metavar="FILE")
    parser.add_argument(
        "libfuzzer_args", nargs="*", help="passed to libFuzzer (atheris engine)"
    )
    args = parser.parse_args(argv)
    if args.write_seeds:
        return write_seeds(args.write_seeds)
    if not args.target:
        parser.error("--target is required unless --write-seeds is given")
    if args.replay:
        return run_replay(args.target, args.replay)
    if args.engine == "atheris":
        return run_atheris(args.target, args.libfuzzer_args)
    return run_mutate(args.target, args.seconds, args.rng_seed, args.crash_dir)


if __name__ == "__main__":
    sys.exit(main())
