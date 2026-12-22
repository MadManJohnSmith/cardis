#!/usr/bin/env python3
"""W28 record-level A/B: the origin/main walk vs the branch walk over
every walk-exact compact node (evidence note
``docs/evidence/2026-11-29-facegp-extra-variant.md``).

The new-law walk mirrors ``legacy_seebody_gp._scan`` line for
line with the W28 event forms (the ``extra == 0xffff`` format A/B
anchors, the A-51 header arm, the ``b0`` boundary); the old-law walk is
the same walk restricted to the module's W26 events.  Per file it
reports every previously-accepted record that the new law drops or
changes (the A/B invariant: there must be none) and the new-only
records by format; per corpus it sums accepted records and scans.

Usage::

    python3 -I scripts/triage/w28_facegp_record_ab.py \
        --old-src /tmp/w28work/base
"""

import argparse
import csv
import gc
import importlib.util
import os
import re
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "scripts", "triage")]

from catpart.geometry import composite, mesh  # noqa: E402
import legacy_seebody_gp as sg  # noqa: E402

TAG_51 = b"\x02\x00\x33\x32"
COL_MID = b"\x04\x04\xff\xff"
B0_MID = b"\x04\x04\xff"
HDR51_RE = re.compile(rb"[\x20\x30]\x04\x04\xff\xff.{3}\x51", re.DOTALL)


def collect_events(data, fend, hi, old=False):
    """The event collection: ``old=True`` = the module's W26 law;
    ``old=False`` = the W28 law (b0 boundary, A-51, A/B no-extra)."""
    events = []
    for m in sg._TAG_51_RE.finditer(data, fend, hi):
        o = m.start()
        if o >= fend + 5 and data[o - 5] == 0x51 and o + 49 <= hi \
                and data[o + 44:o + 46] == b"\x00\x03":
            has_col = (
                o >= fend + 13
                and data[o - 13] in (0x20, 0x30)
                and data[o - 12:o - 8] == COL_MID
            )
            has_b0 = (
                not old
                and o >= fend + 13
                and data[o - 13] == 0xB0
                and data[o - 12:o - 9] == B0_MID
            )
            events.append((o - 13 if (has_col or has_b0) else o - 5, 0x51,
                           o + 44,
                           (data[o - 6], data[o - 7], data[o - 8]) if has_col else None,
                           "upfront"))
    if not old:
        for m in HDR51_RE.finditer(data, fend, hi):
            o = m.start()
            if o + 60 > hi or data[o + 13:o + 17] == TAG_51:
                continue
            if data[o + 13:o + 15] != b"\x00\x00":
                continue
            if data[o + 55:o + 57] != b"\x00\x03":
                continue
            events.append((o, 0x51, o + 55,
                           (data[o + 7], data[o + 6], data[o + 5]), "split"))
    for m in sg._TAG_50_RE.finditer(data, fend, hi):
        o = m.start()
        if o + 15 > hi:
            continue
        extra = int.from_bytes(data[o + 13:o + 15], "little")
        kind55 = data[o + 55:o + 57] if o + 57 <= hi else None
        if extra <= 256:
            kind_off = o + 55 + extra
            if kind_off + 7 <= hi and data[kind_off:kind_off + 2] == b"\x00\x00":
                events.append((o, 0x50, kind_off,
                               (data[o + 7], data[o + 6], data[o + 5]), "upfront"))
        elif not old and extra == 0xFFFF and kind55 == b"\x00\x00":
            if data[o + 57] == 0xFF:
                if o + 66 > hi:
                    continue
                events.append((o, 0x50, o + 55,
                               (data[o + 7], data[o + 6], data[o + 5]), "escape"))
            else:
                events.append((o, 0x50, o + 55,
                               (data[o + 7], data[o + 6], data[o + 5]), "split"))
    terms = [m.start() for m in sg._TERM_RE.finditer(data, fend, hi)]
    events.sort(key=lambda e: e[0])
    return events, terms


def walk_record(data, flag, kind_off, fmt, rend, elems, points, written_rank,
                n_verts, width):
    """One record under its fmt (upfront = the W26 law verbatim)."""

    def _resolve(r):
        if r >= n_verts:
            return None
        if elems[r][1] is not None:
            return written_rank[r]
        j = r - 1
        while j >= 0 and elems[j][1] is None:
            j -= 1
        return written_rank[j] if j >= 0 else None

    def _read_ref(p):
        if width == 1:
            return data[p], p + 1
        return int.from_bytes(data[p:p + 2], "big"), p + 2

    def _read_count(p):
        c = data[p] if width == 1 else int.from_bytes(data[p:p + 2], "big")
        return c, p + width

    def _loop(rloop, is_fan):
        return composite._loop_triangles(0x4C if is_fan else 0x42, rloop, points)

    rec_tris = []
    rec_degen = 0
    ok = True
    if fmt == "escape":
        n_tris = int.from_bytes(data[kind_off + 3:kind_off + 5], "little")
        n_strips = int.from_bytes(data[kind_off + 7:kind_off + 9], "little")
        n_fans = 0
        p = kind_off + 11
    else:
        n_tris = data[kind_off + 2]
        n_strips = data[kind_off + 3]
        n_fans = data[kind_off + 4]
        p = kind_off + 5 + (8 if flag == 0x51 else 2)
    for _ in range(n_tris):
        if p + 3 * width > rend:
            ok = False
            break
        a, p = _read_ref(p)
        b, p = _read_ref(p)
        c, p = _read_ref(p)
        ra, rb, rc = _resolve(a), _resolve(b), _resolve(c)
        if ra is None or rb is None or rc is None:
            ok = False
            break
        if ra != rb and rb != rc and ra != rc:
            rec_tris.append((ra, rb, rc))
        else:
            rec_degen += 1
    if ok and (n_strips > 0 or n_fans > 0):
        if fmt == "escape":
            if p + n_strips * width > rend:
                ok = False
            else:
                cnts = []
                for _ in range(n_strips):
                    c, p = _read_count(p)
                    cnts.append(c)
                for c in cnts:
                    if c < 3 or p + c * width > rend:
                        ok = False
                        break
                    rloop = []
                    for _j in range(c):
                        r, p = _read_ref(p)
                        rr = _resolve(r)
                        if rr is None:
                            ok = False
                            break
                        rloop.append(rr)
                    if not ok:
                        break
                    t, degenerate = _loop(rloop, False)
                    rec_tris.extend(t)
                    rec_degen += degenerate
        elif fmt == "split":
            for phase, count_n in ((0, n_strips), (1, n_fans)):
                if not ok:
                    break
                cnts = []
                for _ in range(count_n):
                    if p + width > rend:
                        ok = False
                        break
                    c, p = _read_count(p)
                    cnts.append(c)
                if not ok:
                    break
                for c in cnts:
                    if c < 3 or p + c * width > rend:
                        ok = False
                        break
                    rloop = []
                    for _j in range(c):
                        r, p = _read_ref(p)
                        rr = _resolve(r)
                        if rr is None:
                            ok = False
                            break
                        rloop.append(rr)
                    if not ok:
                        break
                    t, degenerate = _loop(rloop, phase == 1)
                    rec_tris.extend(t)
                    rec_degen += degenerate
        else:
            if p + (n_strips + n_fans) * width > rend:
                ok = False
            else:
                cnts = []
                for _ in range(n_strips + n_fans):
                    c, p = _read_count(p)
                    cnts.append(c)
                for s_i, c in enumerate(cnts):
                    if c < 3 or p + c * width > rend:
                        ok = False
                        break
                    rloop = []
                    for _j in range(c):
                        r, p = _read_ref(p)
                        rr = _resolve(r)
                        if rr is None:
                            ok = False
                            break
                        rloop.append(rr)
                    if not ok:
                        break
                    t, degenerate = _loop(rloop, s_i >= n_strips)
                    rec_tris.extend(t)
                    rec_degen += degenerate
    return ok, (ok and p in (rend, rend - 1)), rec_tris


def accepted_set(old_law, data):
    """(fend, rstart) -> triangles for every accepted record."""
    nodes = sg._find_cgr_nodes(data)
    accepted = {}
    for ni, node in enumerate(nodes):
        _npos, n_verts, fend, elems = node
        hi = nodes[ni + 1][0] if ni + 1 < len(nodes) else len(data)
        width = 1 if n_verts <= 255 else 2
        events, terms = collect_events(data, fend, hi, old=old_law)
        written_rank = {}
        points = []
        for i, (_v, pt) in enumerate(elems):
            if pt is not None:
                written_rank[i] = len(points)
                points.append(pt)
        guard = mesh.EdgeGuard()
        for idx, (rstart, flag, kind_off, _rgb, fmt) in enumerate(events):
            rend = events[idx + 1][0] if idx + 1 < len(events) else hi
            for tm in terms:
                if rstart < tm < rend:
                    rend = tm
                    break
            ok, exact, rec_tris = walk_record(
                data, flag, kind_off, fmt, rend, elems, points,
                written_rank, n_verts, width)
            if exact and rec_tris and guard.admit(rec_tris):
                accepted[(fend, rstart)] = tuple(rec_tris)
    return accepted


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old-src", required=True,
                        help="baseline checkout (origin/main) whose "
                        "seebody_gp module supplies the old-law scan")
    parser.add_argument(
        "--manifest", default=os.path.join(ROOT, "manifests/corpus-manifest.csv"),
    )
    args = parser.parse_args(argv)
    spec = importlib.util.spec_from_file_location(
        "seebody_gp_old",
        os.path.join(args.old_src, "src/catpart/geometry/seebody_gp.py"))
    old_mod = importlib.util.module_from_spec(spec)
    sys.modules["seebody_gp_old"] = old_mod
    spec.loader.exec_module(old_mod)

    stats = Counter()
    fmt_new = Counter()
    with open(args.manifest, newline="") as fh:
        rows = [r for r in csv.DictReader(fh) if r["kind"] == "part"]
    for k, mrow in enumerate(rows):
        path = os.path.join(ROOT, mrow["local_path"])
        try:
            data = open(path, "rb").read()
        except OSError:
            stats["missing"] += 1
            continue
        if not sg._find_cgr_nodes(data):
            continue
        stats["files_with_nodes"] += 1
        old_acc = accepted_set(True, data)
        new_acc = accepted_set(False, data)
        stats["old_accepted"] += len(old_acc)
        stats["new_accepted"] += len(new_acc)
        lost = [key for key in old_acc
                if key not in new_acc or new_acc[key] != old_acc[key]]
        if lost:
            stats["OLD_ACCEPTED_LOST"] += len(lost)
            print(f"  !! LOST {mrow['path']} {lost[:2]}")
        for key in new_acc:
            if key not in old_acc:
                stats["new_only"] += 1
        # new-only formats: re-collect once per node
        nodes = sg._find_cgr_nodes(data)
        for ni, node in enumerate(nodes):
            _npos, _nv, fend, _e = node
            hi = nodes[ni + 1][0] if ni + 1 < len(nodes) else len(data)
            events, _terms = collect_events(data, fend, hi, old=False)
            for rstart, _flag, _kind, _rgb, fmt in events:
                if (fend, rstart) in new_acc and (fend, rstart) not in old_acc:
                    fmt_new[fmt] += 1
        old_scan = old_mod.scan_part(data)
        new_scan = sg.scan_part(data)
        old_tris = len(old_scan.triangles) if old_scan else -1
        new_tris = len(new_scan.triangles) if new_scan else -1
        if old_scan is not None:
            if new_scan is None:
                stats["MESH_LOST"] += 1
                print(f"  !! MESH_LOST {mrow['path']} old {old_tris}")
            elif new_tris < old_tris:
                stats["TRIANGLE_LOSS"] += 1
                print(f"  !! TRIANGLE_LOSS {mrow['path']} {old_tris}->{new_tris}")
            else:
                stats["mesh_kept"] += 1
                if new_tris > old_tris:
                    stats["mesh_gained"] += 1
        elif new_scan is not None:
            stats["newly_meshed"] += 1
            print(f"  * newly meshed: {mrow['path']} {new_tris} tris")
        if k % 200 == 0:
            print(f"  ..{k}/{len(rows)} {dict(stats)}", flush=True)
        del data
        gc.collect()
    print("FINAL:", dict(stats))
    print("new-only by fmt:", dict(fmt_new))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
