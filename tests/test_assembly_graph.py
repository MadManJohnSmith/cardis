"""Corpus-free tests for the assembly graph (``catpart.assembly``).

Every fixture is synthetic, built with the ``fixtures_assembly`` byte
primitives (the same discipline as the dyn-22 product tests): a product is a
genuine-shaped CATIA container whose structure pool lists instances and
whose ``_Position`` records carry the placements.  No corpus file is read.

Pinned here:

- composed transforms: a nested ``root -> sub -> part`` world pose is the
  matrix product of the local poses, and the world bbox is the composed
  bbox of the part mesh;
- instance counts: a part referenced N times appears N times in the
  flattened assembly;
- the V5R26 name-table ownership law (``own(D) = names(D) - union names(P)``)
  drives the hierarchy;
- cycle detection (recorded, cut, never recursed);
- the unresolved taxonomy (missing file, empty mesh, shared part);
- constraint records (typed, parameters candidate, operands null);
- ``diff_graphs``: added/removed/moved instances, replaced parts,
  constraint changes;
- schema validation and deterministic output.
"""

from __future__ import annotations

import json
import math
import struct

import pytest

import catpart.fixtures_assembly as fa
from catpart.assembly import (
    AssemblyGraph,
    AssemblyGraphError,
    build_assembly_graph,
    diff_graphs,
    flatten,
    summarize,
)
from catpart.assembly.cli import main as cli_main
from catpart.assembly.transforms import (
    matmul,
    pose_to_matrix,
    transform_bbox,
)

# The synthetic box part is 20 x 100 x 60 at the origin (fixtures_assembly).
BOX = {"min": [0.0, 0.0, 0.0], "max": [20.0, 100.0, 60.0]}
_RZ90 = (math.cos(math.pi / 4), 0.0, 0.0, math.sin(math.pi / 4))


def _product(name: str, items: list, payload: bytes = b"") -> bytes:
    """A CATProduct whose structure pool is ``items`` plus ``payload``.

    ``items`` entries are strings (short items) or already-encoded bytes.
    """
    chain = b"".join(
        fa.encode_short_item(item) if isinstance(item, str) else item
        for item in items
    )
    pool = fa.encode_structure_pool_record(chain)
    return fa.build_catfile(
        records=fa.KIND_RECORDS["product"], identity_name2=name,
        payload=pool + payload,
    )


def _record(t: tuple, q: tuple = (1.0, 0.0, 0.0, 0.0), oid: int = 1) -> bytes:
    return fa.encode_129b_transform_record(t, q, object_id=oid)


def _write(directory, name: str, data: bytes):
    path = directory / name
    path.write_bytes(data)
    return path


def _nested_product(name: str, child: str, t: tuple) -> bytes:
    """A product with one placed child (identity triple + one record)."""
    return _product(
        name,
        ["ASMPRODUCT", name, "_Component", child, "_InstanceName",
         f"{child}.1", "_Position", "IsRoot"],
        _record(t),
    )


def _bbox_close(got: dict, want: dict) -> bool:
    return all(
        math.isclose(got[side][i], want[side][i], abs_tol=1e-9)
        for side in ("min", "max")
        for i in range(3)
    )


# ---------------------------------------------------------------------------
# composed transforms and instance counts


def test_canonical_composed_world_transform(tmp_path):
    fixture = fa.fixture_assembly_canonical()
    fa.write_to_directory(fixture, tmp_path)
    graph = build_assembly_graph(tmp_path / fixture.product_filename)

    leaves = {leaf["part_name"]: leaf for leaf in flatten(graph)}
    assert set(leaves) == {"Base", "Arm", "Bolt"}

    expected = pose_to_matrix([10.0, 20.0, 30.0, *_RZ90])
    assert leaves["Arm"]["world_transform"] == pytest.approx(expected)
    assert _bbox_close(
        leaves["Arm"]["world_bbox"], transform_bbox(expected, BOX)
    )

    # The part node carries its local bbox; the assembly is a single product.
    nodes = {node["id"]: node for node in graph.nodes}
    arm = nodes[leaves["Arm"]["part"]]
    assert arm["bbox"] == BOX
    assert arm["instances"] == 1
    assert graph.stats["products"] == 1
    assert graph.stats["parts"] == 3
    assert graph.cycles == []


def test_nested_world_transform_is_the_matrix_product(tmp_path):
    t_root = (1.0, 2.0, 3.0)
    t_sub = (10.0, 0.0, 0.0)
    _write(tmp_path, "Sub.CATProduct", _nested_product("Sub", "Widget", t_sub))
    _write(tmp_path, "Widget.CATPart", fa.generate_synthetic_part("Widget"))
    root = _write(tmp_path, "Root.CATProduct", _nested_product("Root", "Sub", t_root))

    graph = build_assembly_graph(root)
    leaves = flatten(graph)
    assert [leaf["part_name"] for leaf in leaves] == ["Widget"]
    expected = matmul(pose_to_matrix([*t_root, 1, 0, 0, 0]),
                      pose_to_matrix([*t_sub, 1, 0, 0, 0]))
    assert leaves[0]["world_transform"] == pytest.approx(expected)
    assert _bbox_close(leaves[0]["world_bbox"], transform_bbox(expected, BOX))
    # The product node's world bbox is the union of its occurrences.
    nodes = {node["id"]: node for node in graph.nodes}
    assert _bbox_close(nodes[graph.root]["world_bbox"], transform_bbox(expected, BOX))


def test_part_used_twice_counts_twice(tmp_path):
    product = _product(
        "Twice",
        ["ASMPRODUCT", "Twice", "_Component", "Widget", "_InstanceName",
         "Widget.1", "_Position", "_Component", "Widget", "_InstanceName",
         "Widget.2", "_Position", "IsRoot"],
        _record((0.0, 0.0, 0.0), oid=1) + _record((50.0, 0.0, 0.0), oid=2),
    )
    _write(tmp_path, "Twice.CATProduct", product)
    _write(tmp_path, "Widget.CATPart", fa.generate_synthetic_part("Widget"))

    graph = build_assembly_graph(tmp_path / "Twice.CATProduct")
    leaves = flatten(graph)
    assert [leaf["instance_path"] for leaf in leaves] == ["Widget.1", "Widget.2"]
    counts = {row["node"]: row["count"] for row in graph.instance_counts}
    assert counts["part:Widget.CATPart"] == 2
    assert graph.stats["instance_total"] == 3  # root + two widget instances


def test_name_table_ownership_law(tmp_path):
    # A lists Sub and Widget; Sub lists Widget too.  own(A) = [Sub],
    # own(Sub) = [Widget]: the hierarchy comes from the subtraction, not
    # from a guessed ordinal.
    def name_table(name: str, names: list[str]) -> bytes:
        items = ["ASMPRODUCT", name, "PRDBAGREP", "3DIC", "_PartNumber", name]
        items += names
        return _product(name, items)

    _write(tmp_path, "A.CATProduct", name_table("A", ["Sub", "Widget"]))
    _write(tmp_path, "Sub.CATProduct", name_table("Sub", ["Widget"]))
    _write(tmp_path, "Widget.CATPart", fa.generate_synthetic_part("Widget"))

    graph = build_assembly_graph(tmp_path / "A.CATProduct")
    edges = [(edge["parent"], edge["child"]) for edge in graph.edges]
    assert ("product:A.CATProduct", "product:Sub.CATProduct") in edges
    assert ("product:Sub.CATProduct", "part:Widget.CATPart") in edges
    counts = {row["node"]: row["count"] for row in graph.instance_counts}
    assert counts["part:Widget.CATPart"] == 1


# ---------------------------------------------------------------------------
# cycles and unresolved references


def test_cycle_is_recorded_and_cut(tmp_path):
    _write(tmp_path, "A.CATProduct", _nested_product("A", "B", (0.0, 0.0, 0.0)))
    _write(tmp_path, "B.CATProduct", _nested_product("B", "A", (1.0, 0.0, 0.0)))

    graph = build_assembly_graph(tmp_path / "A.CATProduct")
    assert graph.cycles == [
        {"nodes": ["product:A.CATProduct", "product:B.CATProduct",
                   "product:A.CATProduct"]}
    ]
    kinds = [record["kind"] for record in graph.unresolved]
    assert "cycle-reference" in kinds
    assert flatten(graph) == []


def test_missing_part_is_listed_not_dropped(tmp_path):
    root = _write(
        tmp_path, "Root.CATProduct",
        _nested_product("Root", "Ghost", (0.0, 0.0, 0.0)),
    )
    graph = build_assembly_graph(root)
    assert [edge["child"] for edge in graph.edges] == [None]
    assert graph.unresolved == [{
        "kind": "missing-file",
        "parent": "product:Root.CATProduct",
        "reference": "Ghost.1",
        "detail": "no file named 'Ghost'",
    }]


def test_empty_mesh_part_is_listed(tmp_path):
    _write(tmp_path, "Root.CATProduct", _nested_product("Root", "Hollow", (0.0, 0.0, 0.0)))
    _write(
        tmp_path, "Hollow.CATPart",
        fa.build_catfile(records=fa.KIND_RECORDS["part"], identity_name2="Hollow"),
    )
    graph = build_assembly_graph(tmp_path / "Root.CATProduct")
    kinds = [record["kind"] for record in graph.unresolved]
    assert "empty-mesh" in kinds
    node = next(n for n in graph.nodes if n["id"] == "part:Hollow.CATPart")
    assert node["mesh"]["status"] == "empty"
    assert node["bbox"] is None


def test_shared_catpart_is_flagged_and_counted(tmp_path):
    _write(tmp_path, "SubA.CATProduct", _nested_product("SubA", "Widget", (0.0, 0.0, 0.0)))
    _write(tmp_path, "SubB.CATProduct", _nested_product("SubB", "Widget", (5.0, 0.0, 0.0)))
    _write(tmp_path, "Widget.CATPart", fa.generate_synthetic_part("Widget"))
    root = _write(
        tmp_path, "Root.CATProduct",
        _product(
            "Root",
            ["ASMPRODUCT", "Root", "_Component", "SubA", "_InstanceName", "SubA.1",
             "_Position", "_Component", "SubB", "_InstanceName", "SubB.1",
             "_Position", "IsRoot"],
            _record((0.0, 0.0, 0.0), oid=1) + _record((0.0, 10.0, 0.0), oid=2),
        ),
    )
    graph = build_assembly_graph(root)
    shared = [record for record in graph.unresolved if record["kind"] == "shared-part"]
    assert len(shared) == 1
    assert shared[0]["parent"] == "product:SubB.CATProduct"
    counts = {row["node"]: row["count"] for row in graph.instance_counts}
    assert counts["part:Widget.CATPart"] == 2
    assert graph.stats["leaves"] == 1  # one part file, two instances


# ---------------------------------------------------------------------------
# constraints


def _offset_product(value: float | None) -> bytes:
    items: list = ["ASMPRODUCT", "Cst", "Coincidence.1", "Offset.2"]
    if value is not None:
        items.append(fa.encode_long_item(b"\xe6" + struct.pack("<d", value)))
    items.append("IsRoot")
    return _product("Cst", items)


def test_constraints_are_typed_with_candidate_parameters(tmp_path):
    root = _write(tmp_path, "Cst.CATProduct", _offset_product(45.0))
    graph = build_assembly_graph(root)
    kinds = {(c["name"], c["kind"]) for c in graph.constraints}
    assert ("Coincidence.1", "coincidence") in kinds
    assert ("Offset.2", "offset") in kinds
    offset = next(c for c in graph.constraints if c["name"] == "Offset.2")
    assert offset["parameters"] == [{
        "name": "value",
        "value": 45.0,
        "unit": "mm",
        "source": "e6-f64-adjacent",
        "confidence": "candidate",
    }]
    assert offset["operands"] is None
    assert "operand" in offset["operands_reason"]
    assert offset["dictionary_id"] == "assembly_constraints"

    no_value = build_assembly_graph(_write(tmp_path, "Cst2.CATProduct", _offset_product(None)))
    assert all(not c["parameters"] for c in no_value.constraints)


# ---------------------------------------------------------------------------
# diff_graphs


def _version_dir(tmp_path, name: str, *, widget_x: float, bolt: str, extra: bool,
                 offset: float):
    directory = tmp_path / name
    directory.mkdir()
    items = ["ASMPRODUCT", "Asm", "_Component", "Widget", "_InstanceName", "Widget.1",
             "_Position", "_Component", bolt, "_InstanceName", "Bolt.1", "_Position",
             "Offset.2", fa.encode_long_item(b"\xe6" + struct.pack("<d", offset))]
    if extra:
        items += ["_Component", "Extra", "_InstanceName", "Extra.1", "_Position"]
    items.append("IsRoot")
    records = _record((widget_x, 0.0, 0.0), oid=1) + _record((0.0, 0.0, 0.0), oid=2)
    if extra:
        records += _record((0.0, 30.0, 0.0), oid=3)
    _write(directory, "Asm.CATProduct", _product("Asm", items, records))
    _write(directory, "Widget.CATPart", fa.generate_synthetic_part("Widget"))
    _write(directory, bolt + ".CATPart", fa.generate_synthetic_part(bolt))
    if extra:
        _write(directory, "Extra.CATPart", fa.generate_synthetic_part("Extra"))
    return directory / "Asm.CATProduct"


def test_diff_graphs_reports_changes(tmp_path):
    old = build_assembly_graph(_version_dir(
        tmp_path, "v1", widget_x=10.0, bolt="Bolt", extra=False, offset=45.0))
    new = build_assembly_graph(_version_dir(
        tmp_path, "v2", widget_x=15.0, bolt="Nut", extra=True, offset=50.0))

    diff = diff_graphs(old, new)
    summary = diff["summary"]
    assert summary["instances_added"] == 1      # Extra.1
    assert summary["instances_removed"] == 0
    assert summary["instances_moved"] == 1      # Widget.1: 10 -> 15 mm
    assert summary["parts_replaced"] == 1       # Bolt.1: Bolt -> Nut
    assert summary["constraints_changed"] == 1  # Offset.2 value 45 -> 50
    assert summary["identical"] is False

    moved = diff["instances"]["moved"][0]
    assert moved["instance_path"] == "Widget.1"
    assert moved["distance_mm"] == pytest.approx(5.0)
    assert moved["rotation_deg"] == pytest.approx(0.0, abs=1e-9)
    replaced = diff["parts_replaced"][0]
    assert (replaced["from"], replaced["to"]) == ("Bolt", "Nut")
    changed = diff["constraints"]["changed"][0]
    assert changed["name"] == "Offset.2"
    assert changed["parameters"][0][0]["value"] == 45.0
    assert changed["parameters"][1][0]["value"] == 50.0

    assert diff_graphs(old, old)["summary"]["identical"] is True


# ---------------------------------------------------------------------------
# schema, determinism, CLI


def test_document_validates_and_tampering_fails(tmp_path):
    fixture = fa.fixture_assembly_canonical()
    fa.write_to_directory(fixture, tmp_path)
    graph = build_assembly_graph(tmp_path / fixture.product_filename)
    document = graph.to_dict()
    AssemblyGraph.from_dict(document)  # no raise

    del document["stats"]
    with pytest.raises(AssemblyGraphError):
        AssemblyGraph.from_dict(document)

    document = graph.to_dict()
    document["nodes"][0]["kind"] = "assembly"
    with pytest.raises(AssemblyGraphError):
        AssemblyGraph.from_dict(document)


def test_deterministic_output(tmp_path):
    fixture = fa.fixture_assembly_canonical()
    fa.write_to_directory(fixture, tmp_path)
    root = tmp_path / fixture.product_filename
    first = build_assembly_graph(root).to_json()
    second = build_assembly_graph(root).to_json()
    assert first == second
    assert json.loads(first)["schema_version"] == 1


def test_resolve_parts_false_keeps_structure_without_bbox(tmp_path):
    fixture = fa.fixture_assembly_canonical()
    fa.write_to_directory(fixture, tmp_path)
    graph = build_assembly_graph(
        tmp_path / fixture.product_filename, resolve_parts=False
    )
    nodes = {node["id"]: node for node in graph.nodes}
    part = next(node for node in nodes.values() if node["kind"] == "part")
    assert part["bbox"] is None
    assert part["mesh"]["status"] == "not-resolved"
    leaves = flatten(graph)
    assert leaves and all(leaf["world_bbox"] is None for leaf in leaves)


def test_cli_json_output(tmp_path, capsys):
    fixture = fa.fixture_assembly_canonical()
    fa.write_to_directory(fixture, tmp_path)
    code = cli_main([str(tmp_path / fixture.product_filename), "--json"])
    assert code == 0
    document = json.loads(capsys.readouterr().out)
    assert document["schema_version"] == 1
    assert document["stats"]["parts"] == 3


def test_cli_missing_file_is_exit_1(tmp_path, capsys):
    code = cli_main([str(tmp_path / "Nope.CATProduct")])
    assert code == 1
    assert "error:" in capsys.readouterr().err


def test_summarize_shape(tmp_path):
    fixture = fa.fixture_assembly_canonical()
    fa.write_to_directory(fixture, tmp_path)
    summary = summarize(build_assembly_graph(tmp_path / fixture.product_filename))
    assert summary["leaves"] == 3
    assert summary["unresolved"] == {}
    assert summary["root"] == "product:CanonicalAssembly.CATProduct"


def test_names_without_the_constraint_shape_are_not_constraints(tmp_path):
    # #1301.3: constraint vocabulary is matched by prefix, so only X.N names count.
    items = ["ASMPRODUCT", "Cst", "FixationPlate", "AngleBracket", "OffsetSupport",
             "Angle", "Offset.2", "IsRoot"]
    root = _write(tmp_path, "Cst.CATProduct", _product("Cst", items))
    graph = build_assembly_graph(root)
    assert [c["name"] for c in graph.constraints] == ["Offset.2"]


@pytest.mark.parametrize(
    "error", [IndexError, KeyError, struct.error, ZeroDivisionError, RecursionError]
)
def test_one_crashing_part_does_not_abort_the_assembly(tmp_path, monkeypatch, error):
    # #1301.7
    _write(tmp_path, "Root.CATProduct", _nested_product("Root", "Broken", (0.0, 0.0, 0.0)))
    _write(tmp_path, "Broken.CATPart", fa.generate_synthetic_part("Broken"))

    def boom(data):
        raise error("boom")

    monkeypatch.setattr("catpart.assembly.graph.export_mesh_with_faces", boom)
    graph = build_assembly_graph(tmp_path / "Root.CATProduct")
    record = next(r for r in graph.unresolved if r["kind"] == "unreadable-file")
    assert error.__name__ in record["detail"]


def _name_table_product(name: str, names: list[str], payload: bytes = b"") -> bytes:
    """A V5R26 name-table CATProduct listing ``names``."""
    items = ["ASMPRODUCT", name, "PRDBAGREP", "3DIC", "_PartNumber", name] + names
    return _product(name, items, payload)


def test_name_table_chain_linear_parse_and_scan_counts(tmp_path, monkeypatch):
    n_products = 20
    names = [f"Prod{i:02d}" for i in range(n_products)]
    _write(tmp_path, "Widget.CATPart", fa.generate_synthetic_part("Widget"))
    for i, name in enumerate(names):
        descendants = names[i + 1 :] + ["Widget"]
        _write(tmp_path, f"{name}.CATProduct", _name_table_product(name, descendants))

    orig_parse = fa.parse_position_matrix_records
    orig_scan = fa.scan_structure_pool
    counts = {"parse": 0, "scan": 0}

    def counted_parse(data):
        counts["parse"] += 1
        return orig_parse(data)

    def counted_scan(data):
        counts["scan"] += 1
        return orig_scan(data)

    monkeypatch.setattr(fa, "parse_position_matrix_records", counted_parse)
    monkeypatch.setattr(fa, "scan_structure_pool", counted_scan)

    graph = build_assembly_graph(tmp_path / f"{names[0]}.CATProduct")

    assert counts["parse"] <= n_products
    assert counts["scan"] <= n_products

    expected_edges = [
        (f"product:{names[i]}.CATProduct", f"product:{names[i + 1]}.CATProduct")
        for i in range(n_products - 1)
    ] + [(f"product:{names[-1]}.CATProduct", "part:Widget.CATPart")]
    assert [(e["parent"], e["child"]) for e in graph.edges] == expected_edges
    assert graph.stats["products"] == n_products
    assert graph.stats["parts"] == 1
    counts_by_node = {row["node"]: row["count"] for row in graph.instance_counts}
    assert counts_by_node["part:Widget.CATPart"] == 1


def test_resolve_owned_assembly_direct_only_and_shared_cache(monkeypatch):
    n_products = 8
    names = [f"Chain{i:02d}" for i in range(n_products)]
    docs = {
        name: _name_table_product(name, names[i + 1 :] + ["Widget"])
        for i, name in enumerate(names)
    }

    # Default two-argument call preserves full-tree traversal.
    full = fa.resolve_owned_assembly(names[0], docs)
    assert len(full["instances"]) == n_products
    assert [row["instance_name"] for row in full["instances"]] == names[1:] + ["Widget"]

    orig_parse = fa.parse_position_matrix_records
    orig_scan = fa.scan_structure_pool
    counts = {"parse": 0, "scan": 0}

    def counted_parse(data):
        counts["parse"] += 1
        return orig_parse(data)

    def counted_scan(data):
        counts["scan"] += 1
        return orig_scan(data)

    monkeypatch.setattr(fa, "parse_position_matrix_records", counted_parse)
    monkeypatch.setattr(fa, "scan_structure_pool", counted_scan)

    cache = fa.ProductDocCache()
    direct_children: list[str] = []
    for name in names:
        res = fa.resolve_owned_assembly(name, docs, cache=cache, direct_only=True)
        assert len(res["instances"]) == 1
        row = res["instances"][0]
        assert row["depth"] == 0
        assert row["parent_index"] is None
        direct_children.append(row["instance_name"])

    assert direct_children == names[1:] + ["Widget"]
    assert counts["parse"] <= n_products
    assert counts["scan"] <= n_products


def test_mixed_framed_name_table_and_malformed_products(tmp_path, monkeypatch):
    _write(tmp_path, "Widget.CATPart", fa.generate_synthetic_part("Widget"))
    _write(tmp_path, "Broken.CATProduct", b"short")
    _write(
        tmp_path,
        "NameSub.CATProduct",
        _name_table_product("NameSub", ["Widget"]),
    )
    root = _write(
        tmp_path,
        "Root.CATProduct",
        _product(
            "Root",
            [
                "ASMPRODUCT", "Root",
                "_Component", "NameSub", "_InstanceName", "NameSub.1", "_Position",
                "_Component", "Broken", "_InstanceName", "Broken.1", "_Position",
                "IsRoot",
            ],
            _record((10.0, 0.0, 0.0), oid=1) + _record((20.0, 0.0, 0.0), oid=2),
        ),
    )

    orig_scan = fa.scan_structure_pool
    scan_calls = 0

    def counted_scan(data):
        nonlocal scan_calls
        scan_calls += 1
        return orig_scan(data)

    monkeypatch.setattr(fa, "scan_structure_pool", counted_scan)

    graph = build_assembly_graph(root)

    # Root + NameSub scanned once each; Broken fails header check before scan.
    assert scan_calls <= 2
    edges = [(e["parent"], e["child"]) for e in graph.edges]
    assert ("product:Root.CATProduct", "product:NameSub.CATProduct") in edges
    assert ("product:Root.CATProduct", "product:Broken.CATProduct") in edges
    assert ("product:NameSub.CATProduct", "part:Widget.CATPart") in edges
    walk_errors = [r for r in graph.unresolved if r["kind"] == "walk-error"]
    assert len(walk_errors) == 1
    assert walk_errors[0]["reference"] == "Broken"


def _framed_utf8(name: str) -> bytes:
    raw = name.encode("utf-8")
    return bytes((len(raw) + 1,)) + raw


def test_accented_and_spaced_constraints_are_collected(tmp_path):
    # #1301.2: _collect_constraints must include widened UTF-8/spaced names.
    items: list = [
        "ASMPRODUCT",
        "CstFr",
        _framed_utf8("Coïncidence.1"),
        _framed_utf8("Surface contact.1"),
        _framed_utf8("Décalage.2"),
        fa.encode_long_item(b"\xe6" + struct.pack("<d", 12.5)),
        "IsRoot",
    ]
    root = _write(tmp_path, "CstFr.CATProduct", _product("CstFr", items))
    graph = build_assembly_graph(root)
    by_name = {c["name"]: c for c in graph.constraints}
    assert set(by_name) == {"Coïncidence.1", "Surface contact.1", "Décalage.2"}
    assert by_name["Coïncidence.1"]["kind"] == "coincidence"
    assert by_name["Coïncidence.1"]["operands"] is None
    assert by_name["Surface contact.1"]["kind"] == "contact"
    assert by_name["Surface contact.1"]["operands"] is None
    assert by_name["Décalage.2"]["kind"] == "offset"
    assert by_name["Décalage.2"]["operands"] is None
    assert by_name["Décalage.2"]["parameters"] == [{
        "name": "value",
        "value": 12.5,
        "unit": "mm",
        "source": "e6-f64-adjacent",
        "confidence": "candidate",
    }]


def test_product_sharing_stem_with_part_participates_in_ownership(tmp_path):
    # #1301.5: _docs() filters by NODE_PRODUCT before checking uniqueness, so
    # a CATProduct sharing a stem with a CATPart still reduces own(D).
    _write(tmp_path, "Root.CATProduct", _name_table_product("Root", ["Sub", "Widget"]))
    _write(tmp_path, "Root.CATPart", fa.generate_synthetic_part("Root"))
    _write(tmp_path, "Sub.CATProduct", _name_table_product("Sub", ["Widget"]))
    _write(tmp_path, "Widget.CATPart", fa.generate_synthetic_part("Widget"))

    graph = build_assembly_graph(tmp_path / "Root.CATProduct")
    edges = [(e["parent"], e["child"]) for e in graph.edges]
    assert ("product:Root.CATProduct", "product:Sub.CATProduct") in edges
    assert ("product:Sub.CATProduct", "part:Widget.CATPart") in edges
    assert ("product:Root.CATProduct", "part:Widget.CATPart") not in edges


def test_case_and_whitespace_mismatched_child_products_own_descendants(tmp_path):
    # #1301.6: normalized fail-closed lookup in resolve_owned_assembly ensures
    # case/whitespace/ordinal/copy-mismatched child products reduce own(D).
    _write(
        tmp_path,
        "Root.CATProduct",
        _name_table_product(
            "Root",
            ["Wheel", "Tire", "Bague centrale", "Pin", "Sub.1", "Bolt"],
        ),
    )
    _write(tmp_path, "wheel.CATProduct", _name_table_product("wheel", ["Tire"]))
    _write(
        tmp_path,
        "Bague centrale .CATProduct",
        _name_table_product("Bague centrale ", ["Pin"]),
    )
    _write(tmp_path, "Sub.CATProduct", _name_table_product("Sub", ["Bolt"]))
    _write(tmp_path, "Tire.CATPart", fa.generate_synthetic_part("Tire"))
    _write(tmp_path, "Pin.CATPart", fa.generate_synthetic_part("Pin"))
    _write(tmp_path, "Bolt.CATPart", fa.generate_synthetic_part("Bolt"))

    graph = build_assembly_graph(tmp_path / "Root.CATProduct")
    edges = {(e["parent"], e["child"]) for e in graph.edges}
    assert ("product:Root.CATProduct", "product:wheel.CATProduct") in edges
    assert ("product:wheel.CATProduct", "part:Tire.CATPart") in edges
    assert ("product:Root.CATProduct", "part:Tire.CATPart") not in edges

    assert ("product:Root.CATProduct", "product:Bague centrale .CATProduct") in edges
    assert ("product:Bague centrale .CATProduct", "part:Pin.CATPart") in edges
    assert ("product:Root.CATProduct", "part:Pin.CATPart") not in edges

    assert ("product:Root.CATProduct", "product:Sub.CATProduct") in edges
    assert ("product:Sub.CATProduct", "part:Bolt.CATPart") in edges
    assert ("product:Root.CATProduct", "part:Bolt.CATPart") not in edges


def test_ambiguous_child_product_is_not_guessed(tmp_path):
    # "Dup" matches both Dup_1 and Dup_2, so neither is walked and Widget stays
    # in the own(D) of Root.
    _write(tmp_path, "Root.CATProduct", _name_table_product("Root", ["Dup", "Widget"]))
    _write(tmp_path, "Dup_1.CATProduct", _name_table_product("Dup_1", ["Widget"]))
    _write(tmp_path, "Dup_2.CATProduct", _name_table_product("Dup_2", ["Widget"]))
    _write(tmp_path, "Widget.CATPart", fa.generate_synthetic_part("Widget"))

    graph = build_assembly_graph(tmp_path / "Root.CATProduct")
    edges = {(e["parent"], e["child"]) for e in graph.edges}
    assert ("product:Root.CATProduct", "part:Widget.CATPart") in edges
    assert any(
        u["kind"] == "ambiguous-file" and u["reference"] == "Dup" for u in graph.unresolved
    )


def test_resolve_owned_assembly_accepts_filename_keys():
    docs = {
        "Root.CATProduct": _name_table_product("Root", ["Wheel", "Tire"]),
        "wheel.CATProduct": _name_table_product("wheel", ["Tire"]),
    }
    res = fa.resolve_owned_assembly(
        "Root",
        docs,
        direct_only=True,
        resolve_product=lambda name: "wheel.CATProduct" if name == "Wheel" else None,
    )
    assert [row["instance_name"] for row in res["instances"]] == ["Wheel"]


def test_part_with_copy_suffix_does_not_match_unrelated_product_and_drop_sibling(tmp_path):
    # A part named Bracket-2 must resolve to Bracket-2.CATPart rather than
    # matching an unrelated Bracket.CATProduct over a product-only index and
    # silently dropping Bolt from Root's own(D) with unresolved empty.
    _write(tmp_path, "Root.CATProduct", _name_table_product("Root", ["Bracket-2", "Bolt"]))
    _write(tmp_path, "Bracket.CATProduct", _name_table_product("Bracket", ["Bolt"]))
    _write(tmp_path, "Bracket-2.CATPart", fa.generate_synthetic_part("Bracket-2"))
    _write(tmp_path, "Bolt.CATPart", fa.generate_synthetic_part("Bolt"))

    graph = build_assembly_graph(tmp_path / "Root.CATProduct")
    edges = {(e["parent"], e["child"]) for e in graph.edges}
    assert ("product:Root.CATProduct", "part:Bracket-2.CATPart") in edges
    assert ("product:Root.CATProduct", "part:Bolt.CATPart") in edges
    assert ("product:Root.CATProduct", "product:Bracket.CATProduct") not in edges
    assert graph.unresolved == []


def test_resolve_owned_assembly_standalone_does_not_strip_copy_suffix():
    # Without a full part+product index, standalone resolve_owned_assembly must
    # not strip copy suffixes (Bracket-2 -> Bracket) and drop real parts (Bolt).
    docs = {
        "Root": _name_table_product("Root", ["Bracket-2", "Bolt"]),
        "Bracket": _name_table_product("Bracket", ["Bolt"]),
    }
    res = fa.resolve_owned_assembly("Root", docs)
    assert [row["instance_name"] for row in res["instances"]] == ["Bracket-2", "Bolt"]
    assert all(row["child_product"] is None for row in res["instances"])


def test_ambiguous_child_sharing_part_and_product_stem_does_not_drop_sibling(tmp_path):
    # When both Sub.CATPart and Sub.CATProduct exist, Sub is ambiguous in the
    # full index, so Root must not let Sub.CATProduct swallow Widget.
    _write(tmp_path, "Root.CATProduct", _name_table_product("Root", ["Sub", "Widget"]))
    _write(tmp_path, "Sub.CATProduct", _name_table_product("Sub", ["Widget"]))
    _write(tmp_path, "Sub.CATPart", fa.generate_synthetic_part("Sub"))
    _write(tmp_path, "Widget.CATPart", fa.generate_synthetic_part("Widget"))

    graph = build_assembly_graph(tmp_path / "Root.CATProduct")
    edges = {(e["parent"], e["child"]) for e in graph.edges}
    assert ("product:Root.CATProduct", "part:Widget.CATPart") in edges
    assert any(u["kind"] == "ambiguous-file" and u["reference"] == "Sub" for u in graph.unresolved)


def test_flatten_summarize_and_diff_graphs_stop_at_occurrence_cap(tmp_path, monkeypatch):
    # #1301.9: diamond DAG with 2^12 = 4096 leaf paths must stay bounded by
    # MAX_OCCURRENCES in flatten(), summarize(), and diff_graphs().
    import catpart.assembly.graph as graph_mod

    depth = 12
    _write(tmp_path, "Leaf.CATPart", fa.generate_synthetic_part("Leaf"))
    for level in range(depth):
        child = "Leaf" if level == depth - 1 else f"L{level + 1:02d}"
        name = f"L{level:02d}"
        items = [
            "ASMPRODUCT", name,
            "_Component", child, "_InstanceName", f"{child}.1", "_Position",
            "_Component", child, "_InstanceName", f"{child}.2", "_Position",
            "IsRoot",
        ]
        payload = _record((1.0, 0.0, 0.0), oid=1) + _record((2.0, 0.0, 0.0), oid=2)
        _write(tmp_path, f"{name}.CATProduct", _product(name, items, payload))

    cap = 50
    monkeypatch.setattr(graph_mod, "MAX_OCCURRENCES", cap)
    graph = build_assembly_graph(tmp_path / "L00.CATProduct", resolve_parts=False)
    assert any(r["kind"] == "expansion-limit" for r in graph.unresolved)

    leaves = flatten(graph)
    assert 0 < len(leaves) <= cap
    summary = summarize(graph)
    assert summary["leaves"] == len(leaves)
    diff = diff_graphs(graph, graph)
    assert diff["summary"]["identical"] is True


# ---------------------------------------------------------------------------
# CATPart rejection, CLI options, and readable unresolved summary


def test_build_assembly_graph_rejects_catpart_by_suffix_and_container_table(tmp_path):
    from catpart._cli_contract import ERROR_UNSUPPORTED_PART, InputValidationError

    part_bytes = fa.generate_synthetic_part("Bracket")
    part_path = _write(tmp_path, "bracket.CATPart", part_bytes)
    with pytest.raises(InputValidationError) as excinfo:
        build_assembly_graph(part_path)
    assert excinfo.value.error_class == ERROR_UNSUPPORTED_PART
    assert ".CATPart" in excinfo.value.detail
    assert "cardis inspect" in excinfo.value.detail
    assert "cardis export" in excinfo.value.detail

    # Extensionless / renamed CATPart with CATPrtCont in container table.
    renamed_path = _write(tmp_path, "renamed_part_blob", part_bytes)
    with pytest.raises(InputValidationError) as renamed_exc:
        build_assembly_graph(renamed_path)
    assert renamed_exc.value.error_class == ERROR_UNSUPPORTED_PART

    # Synthetic 32-byte V5_CFV2 header with .CATPart suffix is still rejected.
    minimal_part = _write(tmp_path, "minimal.catpart", b"V5_CFV2\x00" + b"\x00" * 24)
    with pytest.raises(InputValidationError) as min_exc:
        build_assembly_graph(minimal_part)
    assert min_exc.value.error_class == ERROR_UNSUPPORTED_PART

    # Synthetic 32-byte V5_CFV2 header with .CATProduct suffix stays allowed (KIND_UNKNOWN).
    minimal_product = _write(tmp_path, "minimal.CATProduct", b"V5_CFV2\x00" + b"\x00" * 24)
    graph = build_assembly_graph(minimal_product, resolve_parts=False)
    assert graph.root == "product:minimal.CATProduct"


def test_build_assembly_graph_rejects_negative_max_depth_before_traversal(tmp_path):
    # Even a missing file must fail upfront with ValueError rather than walking or reading.
    missing = tmp_path / "DoesNotExist.CATProduct"
    with pytest.raises(ValueError, match="non-negative"):
        build_assembly_graph(missing, max_depth=-1)

    product = _write(tmp_path, "Empty.CATProduct", b"V5_CFV2\x00" + b"\x00" * 24)
    with pytest.raises(ValueError, match="non-negative"):
        build_assembly_graph(product, max_depth=-5)

    # max_depth=0 is valid.
    graph = build_assembly_graph(product, resolve_parts=False, max_depth=0)
    assert graph.root == "product:Empty.CATProduct"


def test_cli_rejects_catpart_and_renamed_catpart(tmp_path, capsys):
    from catpart._cli_contract import ERROR_UNSUPPORTED_PART

    part_bytes = fa.generate_synthetic_part("Bracket")
    part_path = _write(tmp_path, "bracket.CATPart", part_bytes)

    # Plain-text mode
    code = cli_main([str(part_path)])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert ".CATPart" in captured.err
    assert "cardis inspect" in captured.err
    assert "cardis export" in captured.err

    # --json mode
    code = cli_main([str(part_path), "--json"])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    err = json.loads(captured.err)
    assert err["error_class"] == ERROR_UNSUPPORTED_PART
    assert "cardis inspect" in err["detail"]
    assert "cardis export" in err["detail"]

    # Renamed / extensionless file with CATPrtCont
    renamed = _write(tmp_path, "PDM_98765", part_bytes)
    code = cli_main([str(renamed), "--json"])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    err = json.loads(captured.err)
    assert err["error_class"] == ERROR_UNSUPPORTED_PART


def test_cli_resolution_flag_and_invalid_choice(tmp_path, capsys):
    # Renamed part whose internal identity-block document name is "Historical_Widget".
    _write(
        tmp_path,
        "PDM_Renamed.CATPart",
        fa.build_catfile(
            records=fa.KIND_RECORDS["part"],
            identity_name2="Historical_Widget.CATPart",
        ),
    )
    root = _write(
        tmp_path,
        "Root.CATProduct",
        _nested_product("Root", "Historical_Widget", (0.0, 0.0, 0.0)),
    )

    # Default (normalised) cannot resolve renamed PDM file.
    code = cli_main([str(root), "--no-parts", "--json"])
    assert code == 0
    doc_norm = json.loads(capsys.readouterr().out)
    assert any(u["kind"] == "missing-file" for u in doc_norm["unresolved"])

    # --resolution identity resolves it.
    code = cli_main([str(root), "--no-parts", "--resolution", "identity", "--json"])
    assert code == 0
    doc_ident = json.loads(capsys.readouterr().out)
    assert doc_ident["unresolved"] == []
    assert any(n["id"] == "part:PDM_Renamed.CATPart" for n in doc_ident["nodes"])

    # --resolution exact succeeds.
    code = cli_main([str(root), "--no-parts", "--resolution", "exact", "--json"])
    assert code == 0
    assert json.loads(capsys.readouterr().out)["schema_version"] == 1

    # Invalid --resolution exits with code 2 from argparse.
    with pytest.raises(SystemExit) as caught:
        cli_main([str(root), "--resolution", "magic"])
    assert caught.value.code == 2


def test_cli_max_depth_validation(tmp_path, capsys):
    root = _write(tmp_path, "Empty.CATProduct", b"V5_CFV2\x00" + b"\x00" * 24)

    # Negative --max-depth exits 2 at parse time before walking.
    with pytest.raises(SystemExit) as caught:
        cli_main([str(root), "--max-depth", "-1"])
    assert caught.value.code == 2
    assert "non-negative" in capsys.readouterr().err

    # --max-depth 0 succeeds with exit code 0.
    code = cli_main([str(root), "--max-depth", "0"])
    assert code == 0
    assert "root product:Empty.CATProduct" in capsys.readouterr().out


def test_cli_human_summary_formats_unresolved_and_hints(tmp_path, capsys):
    root = _write(
        tmp_path,
        "Root.CATProduct",
        _nested_product("Root", "Ghost", (0.0, 0.0, 0.0)),
    )

    # Missing file under default resolution recommends both --resolution identity and --json.
    code = cli_main([str(root), "--no-parts"])
    out = capsys.readouterr().out
    assert code == 0
    assert "  unresolved 1 missing-file" in out
    assert "{" not in out and "}" not in out
    assert "--resolution identity" in out
    assert "--json" in out

    # Already using --resolution identity omits the redundant --resolution identity hint.
    code = cli_main([str(root), "--no-parts", "--resolution", "identity"])
    out = capsys.readouterr().out
    assert code == 0
    assert "  unresolved 1 missing-file" in out
    assert "--resolution identity" not in out
    assert "--json" in out

    # Non-missing unresolved kind (empty-mesh) recommends --json without --resolution identity.
    _write(
        tmp_path,
        "Hollow.CATPart",
        fa.build_catfile(records=fa.KIND_RECORDS["part"], identity_name2="Hollow"),
    )
    hollow_root = _write(
        tmp_path,
        "HollowRoot.CATProduct",
        _nested_product("HollowRoot", "Hollow", (0.0, 0.0, 0.0)),
    )
    code = cli_main([str(hollow_root)])
    out = capsys.readouterr().out
    assert code == 0
    assert "  unresolved 1 empty-mesh" in out
    assert "{" not in out and "}" not in out
    assert "--resolution identity" not in out
    assert "--json" in out
