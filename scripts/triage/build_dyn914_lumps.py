#!/usr/bin/env python3
"""Bodies, lumps, cells and shells of the E5 store over Dev (dyn-914, #1232).

``--measure CORPUS_ROOT`` runs :mod:`catpart.brep.stored_topology` on every Dev
part of the manifest that is there with its own sha256 and writes
``docs/evidence/data/dyn-914-lumps-parts.csv``, one row for each part.  A part
that is not there keeps the row that it has.  From it come ``dyn-914-lumps-claims.csv``, for
``fitness/l3.py``, and the tables of the note.  ``--check`` needs no corpus: it
makes both again and compares.

Every law has a control that reads one thing wrong on purpose:

* **closed**: a shell with side 1 or -1 is closed.  Control: the sheets.
* **even**: each edge of a shell with side 1 or -1 has an even number of uses.
  It reads no sense.  Control: the sheets.
* **sense**: the two faces of an edge see it in opposite senses.  Control: the
  same product without the face's own sense.
* **wall**: a face of two cells of a lump has one sense in each.  Control: the
  senses taken one place later in the record.
* **connected**: the cells of a lump hang together by common faces.  Control:
  the lumps of one body.

The number of solids of the mesh comes from ``dyn-125-dev-parts.csv``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import struct
import sys
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.brep import stored_topology as st  # noqa: E402

DATA = ROOT / "docs/evidence/data"
PARTS = DATA / "dyn-914-lumps-parts.csv"
CLAIMS = DATA / "dyn-914-lumps-claims.csv"
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-914-stored-lumps.md"
MESH = DATA / "dyn-125-dev-parts.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"

COUNTS = (
    "bodies",
    "lumps",
    "lumps_read",
    "cells",
    "cells_with_cavity",
    "shells",
    "shells_closed",
    "shells_even",
    "sheets",
    "sheets_closed",
    "sheets_even",
    "shells_unread",
    "edges",
    "edges_opposite",
    "edges_control",
    "edges_of_more_faces",
    "walls",
    "walls_opposite",
    "walls_control",
    "lumps_of_more_cells",
    "lumps_connected",
    "bodies_of_more_lumps",
    "bodies_connected",
)
PART_FIELDS = ("sha12", "status", *COUNTS)
CLAIM_FIELDS = (
    "claim",
    "construct",
    "statement",
    "scope",
    "observations",
    "passes",
    "rate",
    "label",
    "parts",
    "control",
    "control_cases",
    "control_passes",
)
SCOPE = "dev parts read"


def _shifted(records: st.Records, shell: st.Shell) -> dict[int, int]:
    """The senses of the faces of a shell, read one place too late."""
    ids, tail = st._parts(records, shell.record_id, st.SHELL)
    start = st.compact(tail, 0)[1] + 4
    return dict(zip(ids, struct.unpack_from(f"<{len(ids)}h", tail, start), strict=True))


def _own_sense(records: st.Records, face_id: int) -> int:
    return struct.unpack_from("<h", st._parts(records, face_id, st.FACE)[1])[0]


def _edges_without_own_sense(records: st.Records, shell: st.Shell) -> dict[int, list[int]]:
    uses: dict[int, list[int]] = {}
    for face_id, sense in shell.faces:
        for loop_id in st._parts(records, face_id, st.FACE)[0][1:]:
            for edge_id, edge_sense in st._loop_edges(records, loop_id):
                uses.setdefault(edge_id, []).append(edge_sense * sense)
    return uses


def _connected(groups: list[set[int]]) -> bool:
    """Whether sets hang together by common members."""
    rest = groups[1:]
    reached = set(groups[0])
    while True:
        near = [group for group in rest if group & reached]
        if not near:
            return not rest
        rest = [group for group in rest if not group & reached]
        reached.update(*near)


def census(records: st.Records) -> dict[str, int]:
    """The counts of one part."""
    out = dict.fromkeys(COUNTS, 0)
    shells = {}
    for record_id, (record_class, _payload) in records.items():
        if record_class != st.SHELL:
            continue
        shell = st.read_shell(records, record_id)
        if shell is None:
            out["shells_unread"] += 1
            continue
        shells[record_id] = shell
        even = all(len(uses) % 2 == 0 for uses in shell.edges.values())
        if shell.side == st.BOTH_SIDES:
            out["sheets"] += 1
            out["sheets_closed"] += shell.closed
            out["sheets_even"] += even
            continue
        out["shells"] += 1
        out["shells_closed"] += shell.closed
        out["shells_even"] += even
        plain = _edges_without_own_sense(records, shell)
        for edge_id, uses in shell.edges.items():
            if len(uses) == 2:
                out["edges"] += 1
                out["edges_opposite"] += sum(uses) == 0
                out["edges_control"] += sum(plain[edge_id]) == 0
            else:
                out["edges_of_more_faces"] += 1

    lump_faces: dict[int, set[int]] = {}
    for record_id, (record_class, _payload) in records.items():
        if record_class != st.LUMP:
            continue
        out["lumps"] += 1
        lump = st.read_lump(records, record_id)
        if lump is None:
            continue
        out["lumps_read"] += 1
        out["cells"] += len(lump.cells)
        out["cells_with_cavity"] += sum(len(cell.shells) > 1 for cell in lump.cells)
        faces = [
            {face for shell in cell.shells for face, _sense in shell.faces}
            for cell in lump.cells
        ]
        lump_faces[record_id] = set().union(*faces)
        if len(faces) == 1:
            continue
        out["lumps_of_more_cells"] += 1
        out["lumps_connected"] += _connected(faces)
        seen: dict[int, list[int]] = {}
        late: dict[int, list[int]] = {}
        for cell in lump.cells:
            for shell in cell.shells:
                shifted = _shifted(records, shell)
                for face, sense in shell.faces:
                    seen.setdefault(face, []).append(sense)
                    late.setdefault(face, []).append(shifted[face])
        for face, senses in seen.items():
            if len(senses) > 1:
                out["walls"] += 1
                out["walls_opposite"] += sum(senses) == 0
                out["walls_control"] += sum(late[face]) == 0

    for record_id, (record_class, _payload) in records.items():
        if record_class != st.BODY:
            continue
        body = st._parts(records, record_id, st.BODY)
        if body is None:
            continue
        out["bodies"] += 1
        lumps = [lump_faces[i] for i in body[0] if i in lump_faces]
        if len(lumps) > 1:
            out["bodies_of_more_lumps"] += 1
            out["bodies_connected"] += _connected(lumps)
    return out


def measure_part(item: tuple[str, str]) -> dict[str, object]:
    sha, path = item
    row: dict[str, object] = {"sha12": sha[:12], **dict.fromkeys(COUNTS, 0)}
    try:
        data = Path(path).read_bytes()
    except FileNotFoundError:
        return {**row, "status": "missing"}
    if hashlib.sha256(data).hexdigest() != sha:
        return {**row, "status": "missing"}
    records = st.read_records(data)
    if records is None:
        return {**row, "status": "repeated-id"}
    if not records:
        return {**row, "status": "no-e5"}
    return {**row, "status": "e5", **census(records)}


def dev_parts(corpus_root: Path) -> list[tuple[str, str]]:
    with MANIFEST.open(encoding="utf-8", newline="") as handle:
        return [
            (row["sha256"], str(corpus_root / row["local_path"]))
            for row in csv.DictReader(handle)
            if row["split"] == "dev" and row["kind"] == "part"
        ]


def _claim(rows, name, construct, statement, cases, holds, label="", control=None):
    observations = sum(int(row[cases]) for row in rows)
    passes = sum(int(row[holds]) for row in rows)
    if not label:
        good = observations >= 30 and passes >= 0.98 * observations
        label = "confirmed" if good else "candidate"
    text, control_cases, control_holds = control or ("", "", "")
    return {
        "claim": f"DYN914_{name}",
        "construct": construct,
        "statement": statement,
        "scope": SCOPE,
        "observations": observations,
        "passes": passes,
        "rate": f"{passes / observations:.6f}",
        "label": label,
        "parts": sum(int(row[cases]) > 0 for row in rows),
        "control": text,
        "control_cases": control and sum(int(row[control_cases]) for row in rows),
        "control_passes": control and sum(int(row[control_holds]) for row in rows),
    }


def make_claims(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    read = [row for row in rows if row["status"] != "missing"]

    def presence(name, statement, total, holds):
        return {
            **dict.fromkeys(CLAIM_FIELDS, ""),
            "claim": f"DYN914_{name}",
            "construct": "" if name == "files_read" else "TOP-02",
            "statement": statement,
            "scope": "dev parts" if name == "files_read" else SCOPE,
            "observations": len(total),
            "passes": sum(holds(row) for row in total),
            "rate": f"{sum(holds(row) for row in total) / len(total):.6f}",
            "label": "fact",
            "parts": sum(holds(row) for row in total),
        }

    lumps = {row["sha12"]: int(row["lumps_read"]) for row in read}
    solids = {row["sha256"][:12]: int(row["closed_shells"]) for row in read_csv(MESH)}
    both = [(solids.get(part, 0), count) for part, count in lumps.items() if count]
    both = [(mesh, count) for mesh, count in both if mesh]

    claims = [
        presence(
            "files_read",
            "Dev parts of the manifest that are there with their own sha256",
            rows,
            lambda row: row["status"] != "missing",
        ),
        _claim(
            read,
            "lump_read",
            "TOP-02",
            "lump records (E5 0x20d) whose cells, shells, faces, loops and edges all read, "
            "with every shell closed",
            "lumps",
            "lumps_read",
        ),
        _claim(
            read,
            "shell_closed",
            "TOP-02",
            "shells with side 1 or -1 that are closed",
            "shells",
            "shells_closed",
            control=("shells with side 3", "sheets", "sheets_closed"),
        ),
        _claim(
            read,
            "shell_even",
            "TOP-02",
            "shells with side 1 or -1 where each edge has an even number of uses, "
            "without any sense",
            "shells",
            "shells_even",
            control=("shells with side 3", "sheets", "sheets_even"),
        ),
        _claim(
            read,
            "edge_sense",
            "TOP-02",
            "edges of two faces of a shell with side 1 or -1 that have opposite senses",
            "edges",
            "edges_opposite",
            control=("without the own sense of the face", "edges", "edges_control"),
        ),
        _claim(
            read,
            "wall_sense",
            "TOP-02",
            "faces of two cells of one lump with opposite senses",
            "walls",
            "walls_opposite",
            control=("the sense one place later", "walls", "walls_control"),
        ),
        _claim(
            read,
            "lump_connected",
            "TOP-02",
            "lumps of more than one cell whose cells hang together by common faces",
            "lumps_of_more_cells",
            "lumps_connected",
            control=("the lumps of one body", "bodies_of_more_lumps", "bodies_connected"),
        ),
        {
            **presence(
                "mesh_solids",
                "parts with solids in the mesh and lumps, with no more solids than lumps",
                both,
                lambda pair: pair[0] <= pair[1],
            ),
            "control": "as many solids as lumps",
            "control_cases": len(both),
            "control_passes": sum(mesh == count for mesh, count in both),
        },
        presence(
            "top02_presence",
            "Dev parts read with a lump that reads whole",
            read,
            lambda row: int(row["lumps_read"]) > 0,
        ),
    ]
    return [
        {key: "" if row[key] is None else str(row[key]) for key in CLAIM_FIELDS}
        for row in claims
    ]


def make_tables(rows: list[dict[str, str]], claims: list[dict[str, str]]) -> dict[str, str]:
    total = {key: sum(int(row[key]) for row in rows) for key in COUNTS}
    status = [row["status"] for row in rows]
    lines = ["| what | count |", "|---|---:|"]
    for text, value in (
        ("Dev parts of the manifest", len(rows)),
        ("not on this machine with their own sha256", status.count("missing")),
        ("with E5 records", status.count("e5")),
        ("with a record id that repeats, not read", status.count("repeated-id")),
        ("bodies", total["bodies"]),
        ("bodies with two lumps or more", total["bodies_of_more_lumps"]),
        ("lumps", total["lumps"]),
        ("lumps with two cells or more", total["lumps_of_more_cells"]),
        ("cells of the lumps that read", total["cells"]),
        ("cells with a cavity", total["cells_with_cavity"]),
        ("shells with side 1 or -1", total["shells"]),
        ("shells with side 3, the sheets", total["sheets"]),
        ("shells that do not read", total["shells_unread"]),
        ("edges of more than two faces of a shell", total["edges_of_more_faces"]),
    ):
        lines.append(f"| {text} | {value} |")
    laws = [
        "| claim | parts | cases | hold | label | control | cases | hold |",
        "|---|---:|---:|---:|---|---|---:|---:|",
    ]
    for row in claims:
        laws.append(
            f"| `{row['claim']}` | {row['parts']} | {row['observations']} | {row['passes']} "
            f"| {row['label']} | {row['control'] or '-'} | {row['control_cases'] or '-'} "
            f"| {row['control_passes'] or '-'} |"
        )
    return {"counts-table": "\n".join(lines), "claims-table": "\n".join(laws)}


def splice(text: str, tables: dict[str, str]) -> str:
    for name, table in tables.items():
        begin = (
            f"<!-- dyn-914:{name}:begin (written by the builder from the CSV; do not edit) -->"
        )
        end = f"<!-- dyn-914:{name}:end -->"
        head, _, rest = text.partition(begin)
        _, _, after = rest.partition(end)
        if not rest or not after:
            raise SystemExit(f"dyn-914: the note has no {name}")
        text = f"{head}{begin}\n{table}\n{end}{after}"
    return text


def render(fields: tuple[str, ...], rows) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--measure", metavar="CORPUS_ROOT", type=Path)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--check", action="store_true", help="compare, and write nothing")
    args = parser.parse_args(argv)
    if args.measure:
        with Pool(args.jobs) as pool:
            rows = pool.map(measure_part, dev_parts(args.measure), chunksize=8)
        before = {row["sha12"]: row for row in read_csv(PARTS)} if PARTS.exists() else {}
        rows = [
            before.get(row["sha12"], row) if row["status"] == "missing" else row for row in rows
        ]
        PARTS.write_text(render(PART_FIELDS, rows), encoding="utf-8")
    rows = read_csv(PARTS)
    claims = make_claims(rows)
    note = NOTE.read_text(encoding="utf-8")
    new = splice(note, make_tables(rows, claims))
    if args.check:
        if read_csv(CLAIMS) != claims or new != note:
            print("dyn-914: the claims or the tables are not the ones of the parts CSV")
            return 1
        print(f"dyn-914: {len(claims)} claims and the tables match")
        return 0
    CLAIMS.write_text(render(CLAIM_FIELDS, claims), encoding="utf-8")
    NOTE.write_text(new, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
