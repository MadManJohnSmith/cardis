#!/usr/bin/env python3
"""Evaluation set of natural-language change requests for the CAD agent (N-534, #896).

``docs/agents/change-eval/requests.yaml`` holds 30 change requests on Dev
source files.  Each request is a sentence a designer would type plus the
fields that ``catpart-diff`` (``catpart.diff.diff_versions``, schema
``version-diff-v1``) must show between the source and the agent's output
file.  The evaluator judges a run with its own diff; the agent's own report
is never read (parent issue #88).  See ``docs/agents/change-eval/README.md``.

Judging (:func:`judge`), per request:

* the diff's ``inputs.a.sha256`` is the source file's sha256 (the manifest
  row) and the file is not identical (the source must never be overwritten:
  every edit is a new file);
* every expected entry matches a distinct entry of its diff list, on the
  fields the request gives (strings exactly, numbers within
  ``|a - b| <= ABS_TOL + REL_TOL * |b|``, number lists element-wise);
* a section with an expected entry has ``status: ok``;
* no unexpected entry: any entry of a judged list (features, parameters,
  constraints, product instances) that no expectation matched fails the
  request, except parameters named in ``noise_parameters`` (view state
  written on every save) and lists named in the request's ``allow_extra``.

Geometry (mesh deltas) is not judged: the set runs ``diff_versions`` with
``mesh=False``.

The YAML is a strict subset (block mappings and sequences, two-space
indent, double-quoted strings, JSON flow lists) read by :func:`load_yaml`
with the stdlib only (ADR-0002); ``--check`` fails unless the file is in
the canonical form :func:`dump_yaml` writes.

Usage::

    change_eval.py --check                       # schema, ids, manifest rows, canonical form
    change_eval.py --check --corpus-root ROOT         # + preconditions on the source files
    change_eval.py --list
    change_eval.py --judge cr-01 --candidate OUT.CATPart --corpus-root ROOT [--json]
    change_eval.py --judge cr-01 --diff-json diff.json [--json]

``--diff-json`` takes a saved ``catpart-diff SOURCE OUT --json`` document.
``--check --corpus-root`` reads Dev source files only (the manifest split is
checked first); it never opens a held-out file.

Exit codes: 0 ok / passed; 1 check failed / request failed; 2 usage error
or unreadable input.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = ROOT / "docs" / "agents" / "change-eval"
REQUESTS = EVAL_DIR / "requests.yaml"
SCHEMA = EVAL_DIR / "requests.schema.json"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
sys.path.insert(0, str(ROOT / "src"))

SCHEMA_NAME = "change-requests-v1"
EXPECTED_COUNT = 30
ABS_TOL = 1e-6
REL_TOL = 1e-9

#: The judged diff lists: section -> lists.  ``allow_extra`` and
#: ``expect`` keys are ``section.list`` names from this table.
JUDGED = {
    "features": ("added", "removed", "renamed"),
    "parameters": ("added", "removed", "changed"),
    "constraints": ("added", "removed"),
    "product_instances": ("added", "removed", "moved", "placement_changed"),
}

# --- the YAML subset --------------------------------------------------------

_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_INT = re.compile(r"-?(0|[1-9][0-9]*)")
_FLOAT = re.compile(r"-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][-+]?[0-9]+)?")


class YamlError(ValueError):
    """The text is outside the YAML subset this module reads."""


def _scalar(text: str, where: str):
    if text[:1] in ('"', "["):
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise YamlError(f"{where}: bad quoted or flow value: {exc}") from exc
    if text in ("true", "false"):
        return text == "true"
    if text == "null":
        return None
    if _INT.fullmatch(text):
        return int(text)
    if _FLOAT.fullmatch(text):
        return float(text)
    raise YamlError(f"{where}: strings must be double-quoted: {text!r}")


def _lines(text: str) -> list[list]:
    out = []
    for number, raw in enumerate(text.splitlines(), 1):
        if "\t" in raw:
            raise YamlError(f"line {number}: tab character")
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        out.append([len(raw) - len(raw.lstrip(" ")), stripped, number])
    return out


def _block(lines: list[list], i: int, indent: int):
    if lines[i][1] == "-" or lines[i][1].startswith("- "):
        return _sequence(lines, i, indent)
    return _mapping(lines, i, indent)


def _child(lines: list[list], i: int, indent: int, where: str):
    if i >= len(lines) or lines[i][0] <= indent:
        raise YamlError(f"{where}: key with no value")
    return _block(lines, i, lines[i][0])


def _mapping(lines: list[list], i: int, indent: int):
    out: dict = {}
    while i < len(lines) and lines[i][0] == indent:
        _, text, number = lines[i]
        where = f"line {number}"
        if text.startswith("-"):
            raise YamlError(f"{where}: sequence item inside a mapping")
        key, sep, rest = text.partition(":")
        if not sep or not _KEY.fullmatch(key) or (rest and not rest.startswith(" ")):
            raise YamlError(f"{where}: expected 'key: value' or 'key:'")
        if key in out:
            raise YamlError(f"{where}: duplicate key {key!r}")
        rest = rest.strip()
        if rest:
            out[key] = _scalar(rest, where)
            i += 1
        else:
            out[key], i = _child(lines, i + 1, indent, where)
    if i < len(lines) and lines[i][0] > indent:
        raise YamlError(f"line {lines[i][2]}: unexpected indent")
    return out, i


def _sequence(lines: list[list], i: int, indent: int):
    out: list = []
    while i < len(lines) and lines[i][0] == indent:
        _, text, number = lines[i]
        where = f"line {number}"
        if not text.startswith("- "):
            raise YamlError(f"{where}: expected '- item'")
        rest = text[2:].strip()
        key, sep, _ = rest.partition(":")
        if sep and _KEY.fullmatch(key):
            lines[i] = [indent + 2, rest, number]
            value, i = _mapping(lines, i, indent + 2)
        else:
            value = _scalar(rest, where)
            i += 1
        out.append(value)
    if i < len(lines) and lines[i][0] > indent:
        raise YamlError(f"line {lines[i][2]}: unexpected indent")
    return out, i


def load_yaml(text: str):
    """Parse the YAML subset (see the module docstring)."""
    lines = _lines(text)
    if not lines:
        raise YamlError("empty document")
    if lines[0][0] != 0:
        raise YamlError(f"line {lines[0][2]}: the document must start at column 0")
    value, end = _block(lines, 0, 0)
    if end != len(lines):
        raise YamlError(f"line {lines[end][2]}: trailing content")
    return value


def _dump_scalar(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise YamlError(f"non-finite number {value!r}")
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(_dump_scalar(v) for v in value) + "]"
    raise YamlError(f"cannot dump {type(value).__name__}")


def _flow(value) -> bool:
    """Lists of scalars (and empty lists) are written in flow form."""
    return isinstance(value, list) and all(
        not isinstance(v, (dict, list)) for v in value
    )


def _dump(value, indent: int, out: list[str]) -> None:
    pad = " " * indent
    if isinstance(value, dict):
        for key, item in value.items():
            if not _KEY.fullmatch(key):
                raise YamlError(f"bad key {key!r}")
            if isinstance(item, dict) or (isinstance(item, list) and not _flow(item)):
                out.append(f"{pad}{key}:")
                _dump(item, indent + 2, out)
            else:
                out.append(f"{pad}{key}: {_dump_scalar(item)}")
        return
    for item in value:
        if isinstance(item, dict):
            sub: list[str] = []
            _dump(item, indent + 2, sub)
            out.append(f"{pad}- {sub[0][indent + 2 :]}")
            out.extend(sub[1:])
        elif isinstance(item, list):
            raise YamlError("nested block lists are outside the subset")
        else:
            out.append(f"{pad}- {_dump_scalar(item)}")


def dump_yaml(value) -> str:
    """The canonical text of ``value`` in the subset (no comments)."""
    out: list[str] = []
    _dump(value, 0, out)
    return "\n".join(out) + "\n"


def _content_lines(text: str) -> list[str]:
    return [
        line.rstrip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


# --- the set ---------------------------------------------------------------


def load_set(path: Path = REQUESTS) -> dict:
    return load_yaml(path.read_text(encoding="utf-8"))


def manifest_rows(path: Path = MANIFEST) -> dict[str, dict]:
    """sha12 -> manifest row (sha12 collisions map to a list marker)."""
    rows: dict[str, dict] = {}
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            key = row["sha256"][:12]
            rows[key] = {"_collision": True} if key in rows else row
    return rows


def check_set(document, *, manifest: dict[str, dict] | None = None, text: str | None = None) -> list[str]:
    """Problems with the committed set (empty list: ok).  Corpus-free."""
    from catpart.schema.validate import SchemaError, ValidationError, validate

    errors: list[str] = []
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    try:
        validate(document, schema)
    except (SchemaError, ValidationError) as exc:
        return [f"schema: {exc}"]
    if text is not None and _content_lines(dump_yaml(document)) != _content_lines(text):
        errors.append("requests.yaml is not in canonical form (dump_yaml(load_yaml(text)))")
    requests = document["requests"]
    if len(requests) != EXPECTED_COUNT:
        errors.append(f"{len(requests)} requests, expected {EXPECTED_COUNT}")
    ids = [r["id"] for r in requests]
    if ids != [f"cr-{n:02d}" for n in range(1, len(ids) + 1)]:
        errors.append("ids must be cr-01, cr-02, ... in order")
    manifest = manifest if manifest is not None else manifest_rows()
    for req in requests:
        rid = req["id"]
        row = manifest.get(req["source"])
        if row is None:
            errors.append(f"{rid}: source {req['source']} not in the corpus manifest")
            continue
        if row.get("_collision"):
            errors.append(f"{rid}: source sha12 {req['source']} is ambiguous")
            continue
        if row["split"] != "dev":
            errors.append(f"{rid}: source {req['source']} is not a Dev file")
        if row["kind"] != req["source_kind"]:
            errors.append(f"{rid}: source kind is {row['kind']}, request says {req['source_kind']}")
        expect = req["expect"]
        if not any(expect.get(s, {}).get(name) for s, names in JUDGED.items() for name in names):
            errors.append(f"{rid}: no expected entry")
        for extra in req.get("allow_extra", []):
            section, _, name = extra.partition(".")
            if name not in JUDGED.get(section, ()):
                errors.append(f"{rid}: allow_extra {extra!r} is not a judged list")
            elif extra == "parameters.changed":
                errors.append(f"{rid}: an unexpected parameter change always fails")
    return errors


# --- judging ---------------------------------------------------------------


def _number_ok(actual, expected) -> bool:
    if isinstance(actual, bool) or not isinstance(actual, (int, float)):
        return False
    return abs(actual - expected) <= ABS_TOL + REL_TOL * abs(expected)


def _field_ok(actual, expected) -> bool:
    if isinstance(expected, bool) or expected is None or isinstance(expected, str):
        return actual == expected
    if isinstance(expected, (int, float)):
        return _number_ok(actual, expected)
    if isinstance(expected, list):
        return (
            isinstance(actual, list)
            and len(actual) == len(expected)
            and all(_field_ok(a, e) for a, e in zip(actual, expected))
        )
    return False


def _entry_ok(actual: dict, expected: dict) -> bool:
    return all(key in actual and _field_ok(actual[key], value) for key, value in expected.items())


def _match(actual: list[dict], expected: list[dict]) -> tuple[list[int], list[dict]]:
    """Bipartite match (expected -> distinct actual).  Returns (used, unmatched)."""
    options = [[j for j, a in enumerate(actual) if _entry_ok(a, e)] for e in expected]
    owner: dict[int, int] = {}

    def assign(i: int, seen: set[int]) -> bool:
        for j in options[i]:
            if j in seen:
                continue
            seen.add(j)
            if j not in owner or assign(owner[j], seen):
                owner[j] = i
                return True
        return False

    unmatched = [expected[i] for i in range(len(expected)) if not assign(i, set())]
    return sorted(owner), unmatched


def judge(request: dict, diff: dict, *, source_sha256: str, noise_parameters=()) -> list[str]:
    """Failures of one request against a version-diff-v1 document (empty: pass)."""
    failures: list[str] = []
    if diff.get("schema_version") != 1 or not isinstance(diff.get("inputs"), dict):
        return ["not a version-diff-v1 document"]
    if diff["inputs"]["a"]["sha256"] != source_sha256:
        failures.append("side A of the diff is not the request's source file")
    if diff["file"]["identical"]:
        failures.append("the output is identical to the source (no change)")
    expect = request["expect"]
    allow = set(request.get("allow_extra", []))
    noise = set(noise_parameters)
    for section, names in JUDGED.items():
        block = diff.get(section) or {}
        wanted = expect.get(section, {})
        if any(wanted.get(name) for name in names) and block.get("status") != "ok":
            failures.append(f"{section}: status {block.get('status')!r}, expected 'ok'")
            continue
        for name in names:
            actual = block.get(name) or []
            used, missing = _match(actual, wanted.get(name, []))
            for entry in missing:
                failures.append(f"{section}.{name}: missing {json.dumps(entry, ensure_ascii=False)}")
            if f"{section}.{name}" in allow:
                continue
            for j, entry in enumerate(actual):
                if j in used:
                    continue
                if section == "parameters" and entry.get("name") in noise:
                    continue
                label = entry.get("name") or entry.get("instance_name") or entry.get("new_name")
                failures.append(f"{section}.{name}: unexpected {label!r}")
    return failures


def run_diff(source: Path, candidate: Path) -> dict:
    from catpart.diff import diff_versions

    return diff_versions(source.read_bytes(), candidate.read_bytes(), mesh=False).to_dict()


# --- corpus preconditions ---------------------------------------------------


def _source_view(data: bytes) -> dict:
    from catpart.containers import KIND_PRODUCT, detect_kind, parse_container_table
    from catpart.fixtures_assembly import (
        is_constraint_name,
        read_product_structure,
        scan_structure_pool,
    )
    from catpart.parametric.spec_tree import KIND_FEATURE, KIND_PARAMETER, scan_spec_tree

    items = scan_spec_tree(data).items
    view = {
        "features": [i.name for i in items if i.kind == KIND_FEATURE],
        "parameters": [(i.name, i.value, i.offset) for i in items if i.kind == KIND_PARAMETER],
        "instances": [],
        "constraints": [],
    }
    if detect_kind(parse_container_table(data)) == KIND_PRODUCT:
        view["instances"] = read_product_structure(data).get("instances") or []
        pool = scan_structure_pool(data)
        if pool is not None:
            view["constraints"] = [t for t in pool[2] if is_constraint_name(t)]
    return view


def _feature_token(name: str) -> str:
    """The feature type of a framed name, as ``catpart-diff`` reports it."""
    stem = name.split(".", 1)[0]
    return stem.rstrip("0123456789") or stem


def preconditions(request: dict, data: bytes) -> list[str]:
    """The source file supports the request's expectations (empty: ok)."""
    view = _source_view(data)
    problems: list[str] = []
    expect = request["expect"]
    params: dict[str, list[float]] = {}
    for name, value, _ in view["parameters"]:
        params.setdefault(name, []).append(value)
    for entry in expect.get("parameters", {}).get("changed", []):
        values = params.get(entry["name"], [])
        if len(values) != 1 or not _number_ok(values[0], entry["old"]):
            problems.append(f"parameter {entry['name']}: source has {values}, request says one {entry['old']}")
    for entry in expect.get("parameters", {}).get("removed", []):
        if entry["name"] not in params:
            problems.append(f"parameter {entry['name']}: not in the source")
    for entry in expect.get("parameters", {}).get("added", []):
        if entry["name"] in params:
            problems.append(f"parameter {entry['name']}: already in the source (would diff as a change)")
    features = view["features"]
    for entry in expect.get("features", {}).get("removed", []):
        if features.count(entry["name"]) != 1:
            problems.append(f"feature {entry['name']}: {features.count(entry['name'])} in the source, need 1")
    tokens = {_feature_token(name) for name in features}
    for entry in expect.get("features", {}).get("added", []):
        if entry.get("name") in features or entry.get("type") in tokens:
            label = entry.get("name") or entry.get("type")
            problems.append(f"feature {label}: already in the source (would not diff as added)")
    for entry in expect.get("constraints", {}).get("removed", []):
        if entry["name"] not in view["constraints"]:
            problems.append(f"constraint {entry['name']}: not in the source")
    instances = {}
    for inst in view["instances"]:
        instances.setdefault(inst["instance_name"], []).append(inst)
    for entry in expect.get("product_instances", {}).get("removed", []):
        if len(instances.get(entry["instance_name"], [])) != 1:
            problems.append(f"instance {entry['instance_name']}: not exactly once in the source")
    for entry in expect.get("product_instances", {}).get("added", []):
        if "instance_name" in entry and entry["instance_name"] in instances:
            problems.append(f"instance {entry['instance_name']}: already in the source")
        if "part_number" in entry and not any(
            i.get("part_number") == entry["part_number"] for i in view["instances"]
        ):
            problems.append(f"part number {entry['part_number']}: no instance of it in the source")
    for entry in expect.get("product_instances", {}).get("moved", []):
        found = instances.get(entry["instance_name"], [])
        transform = found[0].get("transform") if len(found) == 1 else None
        if not (isinstance(transform, list) and len(transform) == 7):
            problems.append(f"instance {entry['instance_name']}: no decoded transform in the source")
    return problems


def value_patch_control(request: dict, data: bytes, source_sha256: str, noise=()) -> list[str]:
    """For a pure parameter request: rewriting the e6 values must pass the judge.

    The patched bytes are not a valid CATIA save; the control only shows
    that ``catpart-diff`` sees the expected change at the decoded value
    site, so the request is judgeable.
    """
    from catpart.diff import diff_versions
    from catpart.parametric.spec_tree import find_value

    changed = request["expect"].get("parameters", {}).get("changed", [])
    patched = bytearray(data)
    offsets = {name: offset for name, _, offset in _source_view(data)["parameters"]}
    for entry in changed:
        site = find_value(data, offsets[entry["name"]] + len(entry["name"]))
        if site is None:
            return [f"control: no value site for {entry['name']}"]
        patched[site[0] + 1 : site[0] + 9] = struct.pack("<d", entry["new"])
    diff = diff_versions(data, bytes(patched), mesh=False).to_dict()
    failures = judge(request, diff, source_sha256=source_sha256, noise_parameters=noise)
    return [f"control: {f}" for f in failures]


def check_corpus(document: dict, corpus: Path, manifest: dict[str, dict]) -> list[str]:
    errors: list[str] = []
    noise = document["noise_parameters"]
    for req in document["requests"]:
        row = manifest[req["source"]]
        if row["split"] != "dev":  # never open a held-out file
            errors.append(f"{req['id']}: refusing to open a non-Dev source")
            continue
        path = corpus / row["local_path"]
        if not path.is_file():
            errors.append(f"{req['id']}: source missing at {path}")
            continue
        data = path.read_bytes()
        errors += [f"{req['id']}: {p}" for p in preconditions(req, data)]
        if req["kind"] == "parameter":
            errors += [
                f"{req['id']}: {p}"
                for p in value_patch_control(req, data, row["sha256"], noise)
            ]
    return errors


# --- CLI --------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="validate the committed set")
    mode.add_argument("--list", action="store_true", help="print id, kind, source and request")
    mode.add_argument("--judge", metavar="ID", help="judge one request")
    p.add_argument("--candidate", type=Path, help="with --judge: the agent's output file")
    p.add_argument("--diff-json", type=Path, help="with --judge: a saved catpart-diff --json document")
    p.add_argument("--corpus-root", type=Path, help="corpus root (the directory holding corpus/...)")
    p.add_argument("--json", action="store_true", help="with --judge: print the verdict as JSON")
    args = p.parse_args(argv)

    text = REQUESTS.read_text(encoding="utf-8")
    try:
        document = load_yaml(text)
    except YamlError as exc:
        print(f"change_eval: {REQUESTS.relative_to(ROOT)}: {exc}", file=sys.stderr)
        return 2 if not args.check else 1
    manifest = manifest_rows()

    if args.list:
        for req in document["requests"]:
            print(f"{req['id']}  {req['kind']:<9} {req['source']}  {req['request']}")
        return 0

    if args.check:
        errors = check_set(document, manifest=manifest, text=text)
        if not errors and args.corpus_root is not None:
            errors = check_corpus(document, args.corpus_root, manifest)
        if errors:
            print(f"change_eval: FAIL, {len(errors)} problem(s):", file=sys.stderr)
            for e in errors:
                print(f"  {e}", file=sys.stderr)
            return 1
        kinds: dict[str, int] = {}
        for req in document["requests"]:
            kinds[req["kind"]] = kinds.get(req["kind"], 0) + 1
        scope = "schema, ids, Dev manifest rows, canonical form"
        if args.corpus_root is not None:
            scope += ", source preconditions, parameter value-patch controls"
        summary = ", ".join(f"{k} {v}" for k, v in sorted(kinds.items()))
        print(f"change_eval: ok, {len(document['requests'])} requests ({summary}); checked {scope}")
        return 0

    by_id = {r["id"]: r for r in document["requests"]}
    request = by_id.get(args.judge)
    if request is None:
        p.error(f"unknown request id {args.judge!r}")
    if (args.candidate is None) == (args.diff_json is None):
        p.error("--judge needs exactly one of --candidate or --diff-json")
    row = manifest[request["source"]]
    try:
        if args.candidate is not None:
            if args.corpus_root is None:
                p.error("--candidate needs --corpus-root (to read the source file)")
            if row.get("split") != "dev":  # never open a held-out file
                print(f"change_eval: refusing to open a non-Dev source ({request['source']})", file=sys.stderr)
                return 2
            source = args.corpus_root / row["local_path"]
            if source.resolve() == args.candidate.resolve():
                print("change_eval: the candidate is the source file itself", file=sys.stderr)
                return 1
            diff = run_diff(source, args.candidate)
        else:
            diff = json.loads(args.diff_json.read_text(encoding="utf-8"))
            if "version_diff" in diff:
                diff = diff["version_diff"]
    except (OSError, json.JSONDecodeError) as exc:
        print(f"change_eval: error: {exc}", file=sys.stderr)
        return 2
    failures = judge(request, diff, source_sha256=row["sha256"], noise_parameters=document["noise_parameters"])
    if args.json:
        json.dump({"id": request["id"], "passed": not failures, "failures": failures}, sys.stdout, indent=2, ensure_ascii=False)
        sys.stdout.write("\n")
    else:
        print(f"{request['id']}: {'PASS' if not failures else 'FAIL'}")
        for f in failures:
            print(f"  {f}")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
