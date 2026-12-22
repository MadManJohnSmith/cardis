#!/usr/bin/env python3
"""Build CATIA A/B pairs from a seed model and a change spec.

The A/B pair is the same part saved twice around exactly one controlled
change.  Each pair is accompanied by CATIA's own report: volume, area,
centre of gravity, the parameter list, the body/feature tree and the
update errors.  ``--dry-run`` prints the pycatia calls instead and needs
neither Windows nor CATIA.

Seed models are built from nothing by this script (``--make-seed``), so no
CATPart binary enters the repository.  The three seeds share a small set
of stable feature names (``Base``, ``Cut``, ...) so a change spec can name
what it edits.

pycatia is imported only by :class:`CatiaApi`, never at module import, so
the dry run works on any platform.  pycatia is not a project dependency.

API checked against pycatia 0.11.1 (source and generated docs), one URL
per class used:

- Application: https://pycatia.readthedocs.io/en/latest/api/pycatia/in_interfaces/application.html
- Documents: https://pycatia.readthedocs.io/en/latest/api/pycatia/in_interfaces/documents.html
- Selection: https://pycatia.readthedocs.io/en/latest/api/pycatia/in_interfaces/selection.html
- SystemConfiguration: https://pycatia.readthedocs.io/en/latest/api/pycatia/in_interfaces/system_configuration.html
- Reference: https://pycatia.readthedocs.io/en/latest/api/pycatia/in_interfaces/reference.html
- PartDocument: https://pycatia.readthedocs.io/en/latest/api/pycatia/mec_mod_interfaces/part_document.html
- Part: https://pycatia.readthedocs.io/en/latest/api/pycatia/mec_mod_interfaces/part.html
- Body: https://pycatia.readthedocs.io/en/latest/api/pycatia/mec_mod_interfaces/body.html
- Bodies: https://pycatia.readthedocs.io/en/latest/api/pycatia/mec_mod_interfaces/bodies.html
- Shape: https://pycatia.readthedocs.io/en/latest/api/pycatia/mec_mod_interfaces/shape.html
- Shapes: https://pycatia.readthedocs.io/en/latest/api/pycatia/mec_mod_interfaces/shapes.html
- OriginElements: https://pycatia.readthedocs.io/en/latest/api/pycatia/mec_mod_interfaces/origin_elements.html
- Sketch: https://pycatia.readthedocs.io/en/latest/api/pycatia/sketcher_interfaces/sketch.html
- Factory2D: https://pycatia.readthedocs.io/en/latest/api/pycatia/sketcher_interfaces/factory_2D.html
- ShapeFactory: https://pycatia.readthedocs.io/en/latest/api/pycatia/part_interfaces/shape_factory.html
- Prism: https://pycatia.readthedocs.io/en/latest/api/pycatia/part_interfaces/prism.html
- Limit: https://pycatia.readthedocs.io/en/latest/api/pycatia/part_interfaces/limit.html
- Parameters: https://pycatia.readthedocs.io/en/latest/api/pycatia/knowledge_interfaces/parameters.html
- Parameter: https://pycatia.readthedocs.io/en/latest/api/pycatia/knowledge_interfaces/parameter.html
- Length: https://pycatia.readthedocs.io/en/latest/api/pycatia/knowledge_interfaces/length.html
- RealParam: https://pycatia.readthedocs.io/en/latest/api/pycatia/knowledge_interfaces/real_param.html
- IntParam: https://pycatia.readthedocs.io/en/latest/api/pycatia/knowledge_interfaces/int_param.html
- StrParam: https://pycatia.readthedocs.io/en/latest/api/pycatia/knowledge_interfaces/str_param.html
- BoolParam: https://pycatia.readthedocs.io/en/latest/api/pycatia/knowledge_interfaces/bool_param.html
- SPAWorkbench: https://pycatia.readthedocs.io/en/latest/api/pycatia/space_analyses_interfaces/spa_workbench.html
- Measurable: https://pycatia.readthedocs.io/en/latest/api/pycatia/space_analyses_interfaces/measurable.html
- AnyObject: https://pycatia.readthedocs.io/en/latest/api/pycatia/system_interfaces/any_object.html
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SPECS = ROOT / "docs" / "oracle" / "change-specs.json"

CHANGE_KINDS = {
    "dimension",
    "add_feature",
    "remove_feature",
    "reorder_feature",
    "parameter",
    "body",
    "rename",
    "save",
}
BYTE_TOKENS = {"sha256", "size"}
REPORT_TOKENS = {"volume", "area", "cog", "parameters", "bodies", "update_status"}


class SpecError(ValueError):
    """A change spec or a seed reference is not usable."""


# --------------------------------------------------------------------------
# Seeds: each one is a complete part built from nothing.
# --------------------------------------------------------------------------


def _seed_plate(api) -> None:
    api.new_part()
    sketch = api.add_sketch_rectangle("PartBody", "xy", 0.0, 0.0, 60.0, 40.0)
    api.pad("PartBody", sketch, 10.0, "Base")
    sketch = api.add_sketch_circle("PartBody", "xy", 20.0, 20.0, 5.0)
    api.pocket("PartBody", sketch, 10.0, "Cut")
    api.add_parameter("length", "Thickness", 10.0)
    api.add_parameter("length", "HoleRadius", 5.0)
    api.add_parameter("string", "Label", "plate")
    api.add_parameter("integer", "Count", 1)
    api.add_parameter("real", "Ratio", 0.5)


def _seed_stacked(api) -> None:
    api.new_part()
    sketch = api.add_sketch_rectangle("PartBody", "xy", 0.0, 0.0, 50.0, 50.0)
    api.pad("PartBody", sketch, 8.0, "Base")
    sketch = api.add_sketch_rectangle("PartBody", "xy", 15.0, 15.0, 20.0, 20.0)
    api.pad("PartBody", sketch, 12.0, "Riser")
    sketch = api.add_sketch_circle("PartBody", "xy", 10.0, 10.0, 3.0)
    api.pocket("PartBody", sketch, 4.0, "Cut")
    api.add_parameter("length", "Height", 8.0)
    api.add_parameter("length", "RiserHeight", 12.0)
    api.add_parameter("string", "Label", "stacked")
    api.add_parameter("integer", "Count", 2)


def _seed_multi_body(api) -> None:
    api.new_part()
    sketch = api.add_sketch_rectangle("PartBody", "xy", 0.0, 0.0, 40.0, 40.0)
    api.pad("PartBody", sketch, 6.0, "Base")
    api.add_body("Boss")
    sketch = api.add_sketch_rectangle("Boss", "xy", 10.0, 10.0, 10.0, 10.0)
    api.pad("Boss", sketch, 10.0, "BossPad")
    api.add_parameter("length", "Thickness", 6.0)
    api.add_parameter("string", "Label", "multi")
    api.add_parameter("integer", "Count", 0)


SEEDS = {
    "plate": _seed_plate,
    "stacked": _seed_stacked,
    "multi": _seed_multi_body,
}


def build_seed(api, seed: str) -> None:
    try:
        recipe = SEEDS[seed]
    except KeyError:
        raise SpecError(f"unknown seed {seed!r}; known: {', '.join(sorted(SEEDS))}") from None
    recipe(api)


# --------------------------------------------------------------------------
# Dry run: prints the same calls the CATIA backend makes.
# --------------------------------------------------------------------------


class DryRunApi:
    """Print the pycatia calls and keep just enough state to check names."""

    def __init__(self, out=print, validate: bool = True) -> None:
        self.out = out
        self.validate = validate
        self.counter = 0
        self.bodies: dict[str, list[str]] = {"PartBody": []}
        self.parameters: dict[str, object] = {}
        self.main_body = "PartBody"

    # -- helpers ----------------------------------------------------------

    def _emit(self, line: str) -> None:
        self.out(line)

    def _name(self, prefix: str) -> str:
        self.counter += 1
        return f"{prefix}_{self.counter}"

    def _body_expr(self, name: str) -> str:
        if self.validate and name not in self.bodies:
            raise SpecError(f"unknown body {name!r}")
        return "part.main_body" if name == "PartBody" else f'part.bodies.item({name!r})'

    def _has_feature(self, body: str, feature: str) -> bool:
        return feature in self.bodies.get(body, [])

    def _check_feature(self, body: str, feature: str) -> None:
        if self.validate and not self._has_feature(body, feature):
            raise SpecError(f"unknown feature {feature!r} in body {body!r}")

    def _all_features(self) -> list[str]:
        return [name for names in self.bodies.values() for name in names]

    # -- document ---------------------------------------------------------

    def new_part(self) -> None:
        self._emit("app = catia()")
        self._emit('doc = PartDocument(app.documents.add("Part"))')
        self._emit("part = doc.part")
        self._emit("body = part.main_body")
        self.bodies = {"PartBody": []}
        self.parameters = {}
        self.main_body = "PartBody"

    def open_part(self, path: Path) -> None:
        self._emit(f"doc = PartDocument(app.documents.open(Path({str(path)!r})))")
        self._emit("part = doc.part")
        self.validate = False

    def save_as(self, path: Path) -> None:
        self._emit(f"doc.save_as(Path({str(path)!r}), overwrite=True)")

    def close(self) -> None:
        self._emit("doc.close()")

    # -- bodies and features ---------------------------------------------

    def add_body(self, name: str) -> None:
        self._emit("body = part.bodies.add()")
        self._emit(f"body.name = {name!r}")
        self._emit("part.in_work_object = body")
        self.bodies[name] = []

    def add_sketch_rectangle(self, body: str, plane: str, x: float, y: float, w: float, h: float) -> str:
        sketch = self._name("sketch")
        body_expr = self._body_expr(body)
        self._emit(
            f"{sketch} = {body_expr}.sketches.add("
            f"part.create_reference_from_object(part.origin_elements.plane_{plane}))"
        )
        self._emit(f"factory2d = {sketch}.open_edition()")
        points = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
            self._emit(f"factory2d.create_line({x1!r}, {y1!r}, {x2!r}, {y2!r})")
        self._emit(f"{sketch}.close_edition()")
        return sketch

    def add_sketch_circle(self, body: str, plane: str, cx: float, cy: float, radius: float) -> str:
        sketch = self._name("sketch")
        body_expr = self._body_expr(body)
        self._emit(
            f"{sketch} = {body_expr}.sketches.add("
            f"part.create_reference_from_object(part.origin_elements.plane_{plane}))"
        )
        self._emit(f"factory2d = {sketch}.open_edition()")
        self._emit(f"factory2d.create_closed_circle({cx!r}, {cy!r}, {radius!r})")
        self._emit(f"{sketch}.close_edition()")
        return sketch

    def pad(self, body: str, sketch: str, height: float, name: str) -> None:
        self._emit(f"{name} = part.shape_factory.add_new_pad({sketch}, {height!r})")
        self._emit(f"{name}.name = {name!r}")
        self.bodies.setdefault(body, []).append(name)

    def pocket(self, body: str, sketch: str, depth: float, name: str) -> None:
        self._emit(f"{name} = part.shape_factory.add_new_pocket({sketch}, {depth!r})")
        self._emit(f"{name}.name = {name!r}")
        self.bodies.setdefault(body, []).append(name)

    def add_parameter(self, kind: str, name: str, value: object) -> None:
        if kind == "length":
            self._emit(f'parameter = part.parameters.create_dimension({name!r}, "LENGTH", 0.0)')
            self._emit(f"parameter.valuate_from_string({str(value) + 'mm'!r})")
        elif kind == "angle":
            self._emit(f'parameter = part.parameters.create_dimension({name!r}, "ANGLE", 0.0)')
            self._emit(f"parameter.valuate_from_string({str(value) + 'rad'!r})")
        elif kind == "integer":
            self._emit(f"part.parameters.create_integer({name!r}, {value!r})")
        elif kind == "real":
            self._emit(f"part.parameters.create_real({name!r}, {value!r})")
        elif kind == "string":
            self._emit(f"part.parameters.create_string({name!r}, {value!r})")
        elif kind == "boolean":
            self._emit(f"part.parameters.create_boolean({name!r}, {value!r})")
        else:
            raise SpecError(f"unknown parameter kind {kind!r}")
        self.parameters[name] = value

    def set_parameter(self, name: str, value: object, unit: str | None = None) -> None:
        if self.validate and name not in self.parameters:
            raise SpecError(f"unknown parameter {name!r}")
        self._emit(f"parameter = part.parameters.item({name!r})")
        if unit is not None:
            self._emit(f"parameter.valuate_from_string({str(value) + unit!r})")
        elif isinstance(value, bool):
            self._emit(f"BoolParam(parameter.com_object).value = {value!r}")
        elif isinstance(value, str):
            self._emit(f"StrParam(parameter.com_object).value = {value!r}")
        elif isinstance(value, int):
            self._emit(f"IntParam(parameter.com_object).value = {value!r}")
        else:
            self._emit(f"RealParam(parameter.com_object).value = {value!r}")
        self.parameters[name] = value

    def set_dimension(self, body: str, feature: str, limit: str, value: float) -> None:
        self._check_feature(body, feature)
        self._emit(f"shape = {self._body_expr(body)}.shapes.item({feature!r})")
        self._emit(f"limit = Prism(shape.com_object).{limit}_limit")
        self._emit(f"limit.dimension.valuate_from_string({str(value) + 'mm'!r})")

    def remove_feature(self, body: str, feature: str) -> None:
        self._check_feature(body, feature)
        self._emit(f"shape = {self._body_expr(body)}.shapes.item({feature!r})")
        self._emit("doc.selection.clear()")
        self._emit("doc.selection.add(shape)")
        self._emit("doc.selection.delete()")
        if self.validate:
            self.bodies[body].remove(feature)

    def reorder_feature(self, body: str, feature: str, after: str) -> None:
        self._check_feature(body, feature)
        self._check_feature(body, after)
        self._emit(f"shape = {self._body_expr(body)}.shapes.item({feature!r})")
        self._emit(f"target = {self._body_expr(body)}.shapes.item({after!r})")
        self._emit("doc.selection.clear()")
        self._emit("doc.selection.add(shape)")
        self._emit("doc.selection.cut()")
        self._emit("part.in_work_object = target")
        self._emit("doc.selection.paste()")
        if self.validate:
            names = self.bodies[body]
            names.remove(feature)
            names.insert(names.index(after) + 1, feature)

    def rename_feature(self, body: str, name: str, new_name: str) -> None:
        self._check_feature(body, name)
        self._emit(f"shape = {self._body_expr(body)}.shapes.item({name!r})")
        self._emit(f"shape.name = {new_name!r}")
        if self.validate:
            names = self.bodies[body]
            names[names.index(name)] = new_name

    def rename_parameter(self, name: str, new_name: str) -> None:
        if self.validate and name not in self.parameters:
            raise SpecError(f"unknown parameter {name!r}")
        self._emit(f"part.parameters.item({name!r}).rename({new_name!r})")
        if self.validate:
            self.parameters[new_name] = self.parameters.pop(name)

    def rename_body(self, name: str, new_name: str) -> None:
        self._body_expr(name)
        self._emit(f"part.bodies.item({name!r}).name = {new_name!r}")
        if self.validate:
            self.bodies[new_name] = self.bodies.pop(name)
    def set_main_body(self, name: str) -> None:
        self._body_expr(name)
        self._emit(f"part.main_body = part.bodies.item({name!r})")
        self.main_body = name

    # -- update and report ------------------------------------------------

    def update(self) -> list[str]:
        self._emit("try:")
        self._emit("    part.update()")
        self._emit("except Exception as error:")
        self._emit("    update_errors.append(str(error))")
        return []

    def report(self) -> dict:
        self._emit("body = part.main_body")
        self._emit("reference = part.create_reference_from_object(body)")
        self._emit("measurable = doc.spa_workbench().get_measurable(reference)")
        self._emit("volume = measurable.volume")
        self._emit("area = measurable.area")
        self._emit("cog = list(measurable.get_cog())")
        self._emit("parameters = {p.name: p.value_as_string() for p in part.parameters}")
        self._emit("bodies = {b.name: [s.name for s in b.shapes] for b in part.bodies}")
        return {}


# --------------------------------------------------------------------------
# CATIA backend.  pycatia is imported here, never at module import.
# --------------------------------------------------------------------------


class CatiaApi:
    """Thin wrapper over the pycatia calls documented in the module docstring."""

    def __init__(self, out=print) -> None:
        from pycatia import catia
        from pycatia.knowledge_interfaces.bool_param import BoolParam
        from pycatia.knowledge_interfaces.int_param import IntParam
        from pycatia.knowledge_interfaces.real_param import RealParam
        from pycatia.knowledge_interfaces.str_param import StrParam
        from pycatia.mec_mod_interfaces.part_document import PartDocument
        from pycatia.part_interfaces.prism import Prism

        self.out = out
        self.PartDocument = PartDocument
        self.Prism = Prism
        self.BoolParam = BoolParam
        self.IntParam = IntParam
        self.RealParam = RealParam
        self.StrParam = StrParam
        self.app = catia()
        self.app.display_file_alerts = False
        self.app.refresh_display = False
        self.doc = None
        self.part = None

    def _say(self, message: str) -> None:
        self.out(message)

    # -- document ---------------------------------------------------------

    def new_part(self) -> None:
        created = self.app.documents.add("Part")
        self.doc = self.PartDocument(created.com_object)
        self.part = self.doc.part

    def open_part(self, path: Path) -> None:
        opened = self.app.documents.open(Path(path))
        self.doc = self.PartDocument(opened.com_object)
        self.part = self.doc.part

    def save_as(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.doc.save_as(path, overwrite=True)

    def close(self) -> None:
        self.doc.close()

    # -- bodies and features ---------------------------------------------

    def body(self, name: str):
        if name == "PartBody":
            return self.part.main_body
        return self.part.bodies.item(name)

    def add_body(self, name: str) -> None:
        body = self.part.bodies.add()
        body.name = name
        self.part.in_work_object = body

    def _sketch(self, body_name: str, plane: str, draw) -> object:
        body = self.body(body_name)
        self.part.in_work_object = body
        plane_object = getattr(self.part.origin_elements, f"plane_{plane}")
        plane_reference = self.part.create_reference_from_object(plane_object)
        sketch = body.sketches.add(plane_reference)
        factory_2d = sketch.open_edition()
        draw(factory_2d)
        sketch.close_edition()
        return sketch

    def add_sketch_rectangle(self, body: str, plane: str, x: float, y: float, w: float, h: float):
        def draw(factory_2d) -> None:
            points = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
            for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
                factory_2d.create_line(x1, y1, x2, y2)

        return self._sketch(body, plane, draw)

    def add_sketch_circle(self, body: str, plane: str, cx: float, cy: float, radius: float):
        def draw(factory_2d) -> None:
            factory_2d.create_closed_circle(cx, cy, radius)

        return self._sketch(body, plane, draw)

    def pad(self, body: str, sketch, height: float, name: str) -> None:
        feature = self.part.shape_factory.add_new_pad(sketch, height)
        feature.name = name

    def pocket(self, body: str, sketch, depth: float, name: str) -> None:
        feature = self.part.shape_factory.add_new_pocket(sketch, depth)
        feature.name = name

    def add_parameter(self, kind: str, name: str, value: object) -> None:
        parameters = self.part.parameters
        if kind == "length":
            parameter = parameters.create_dimension(name, "LENGTH", 0.0)
            parameter.valuate_from_string(f"{value}mm")
        elif kind == "angle":
            parameter = parameters.create_dimension(name, "ANGLE", 0.0)
            parameter.valuate_from_string(f"{value}rad")
        elif kind == "integer":
            parameters.create_integer(name, int(value))
        elif kind == "real":
            parameters.create_real(name, float(value))
        elif kind == "string":
            parameters.create_string(name, str(value))
        elif kind == "boolean":
            parameters.create_boolean(name, bool(value))
        else:
            raise SpecError(f"unknown parameter kind {kind!r}")

    def set_parameter(self, name: str, value: object, unit: str | None = None) -> None:
        parameter = self.part.parameters.item(name)
        if unit is not None:
            parameter.valuate_from_string(f"{value}{unit}")
        elif isinstance(value, bool):
            self.BoolParam(parameter.com_object).value = value
        elif isinstance(value, str):
            self.StrParam(parameter.com_object).value = value
        elif isinstance(value, int):
            self.IntParam(parameter.com_object).value = value
        else:
            self.RealParam(parameter.com_object).value = value

    def set_dimension(self, body: str, feature: str, limit: str, value: float) -> None:
        shape = self.body(body).shapes.item(feature)
        prism = self.Prism(shape.com_object)
        limit_object = prism.first_limit if limit == "first" else prism.second_limit
        limit_object.dimension.valuate_from_string(f"{value}mm")

    def remove_feature(self, body: str, feature: str) -> None:
        shape = self.body(body).shapes.item(feature)
        selection = self.doc.selection
        selection.clear()
        selection.add(shape)
        selection.delete()

    def reorder_feature(self, body: str, feature: str, after: str) -> None:
        body_object = self.body(body)
        shape = body_object.shapes.item(feature)
        target = body_object.shapes.item(after)
        selection = self.doc.selection
        selection.clear()
        selection.add(shape)
        selection.cut()
        self.part.in_work_object = target
        selection.paste()

    def rename_feature(self, body: str, name: str, new_name: str) -> None:
        shape = self.body(body).shapes.item(name)
        shape.name = new_name

    def rename_parameter(self, name: str, new_name: str) -> None:
        self.part.parameters.item(name).rename(new_name)

    def rename_body(self, name: str, new_name: str) -> None:
        self.body(name).name = new_name

    def set_main_body(self, name: str) -> None:
        self.part.main_body = self.body(name)

    # -- update and report ------------------------------------------------

    def update(self) -> list[str]:
        try:
            self.part.update()
            return []
        except Exception as error:  # COM errors carry CATIA's own message
            return [str(error)]

    def report(self) -> dict:
        body = self.part.main_body
        reference = self.part.create_reference_from_object(body)
        measurable = self.doc.spa_workbench().get_measurable(reference)
        return {
            "volume": measurable.volume,
            "area": measurable.area,
            "cog": list(measurable.get_cog()),
            "parameters": {p.name: p.value_as_string() for p in self.part.parameters},
            "bodies": {b.name: [s.name for s in b.shapes] for b in self.part.bodies},
        }

    def release(self) -> dict:
        configuration = self.app.system_configuration
        return {
            "release": configuration.release,
            "service_pack": configuration.service_pack,
            "version": configuration.version,
            "operating_system": configuration.operating_system,
        }


# --------------------------------------------------------------------------
# Change specs
# --------------------------------------------------------------------------


def apply_change(api, change: dict) -> None:
    kind = change.get("kind")
    if kind == "dimension":
        api.set_dimension(
            change.get("body", "PartBody"),
            change["feature"],
            change.get("limit", "first"),
            float(change["value"]),
        )
    elif kind == "add_feature":
        body = change.get("body", "PartBody")
        profile = change["profile"]
        if profile["type"] == "rectangle":
            sketch = api.add_sketch_rectangle(
                body,
                change.get("plane", "xy"),
                float(profile["x"]),
                float(profile["y"]),
                float(profile["w"]),
                float(profile["h"]),
            )
        elif profile["type"] == "circle":
            sketch = api.add_sketch_circle(
                body,
                change.get("plane", "xy"),
                float(profile["cx"]),
                float(profile["cy"]),
                float(profile["r"]),
            )
        else:
            raise SpecError(f"unknown profile type {profile['type']!r}")
        if change["shape"] == "pad":
            api.pad(body, sketch, float(change["height"]), change["name"])
        elif change["shape"] == "pocket":
            api.pocket(body, sketch, float(change["depth"]), change["name"])
        else:
            raise SpecError(f"unknown feature shape {change['shape']!r}")
    elif kind == "remove_feature":
        api.remove_feature(change.get("body", "PartBody"), change["feature"])
    elif kind == "reorder_feature":
        api.reorder_feature(change.get("body", "PartBody"), change["feature"], change["after"])
    elif kind == "parameter":
        api.set_parameter(change["parameter"], change["value"], change.get("unit"))
    elif kind == "body":
        action = change["action"]
        if action == "add":
            api.add_body(change["name"])
        elif action == "rename":
            api.rename_body(change["name"], change["new_name"])
        elif action == "set_main":
            api.set_main_body(change["name"])
        else:
            raise SpecError(f"unknown body action {action!r}")
    elif kind == "rename":
        target = change["target"]
        if target == "feature":
            api.rename_feature(change.get("body", "PartBody"), change["name"], change["new_name"])
        elif target == "parameter":
            api.rename_parameter(change["name"], change["new_name"])
        elif target == "body":
            api.rename_body(change["name"], change["new_name"])
        else:
            raise SpecError(f"unknown rename target {target!r}")
    elif kind == "save":
        pass
    else:
        raise SpecError(f"unknown change kind {kind!r}")


def load_specs(path: Path = DEFAULT_SPECS) -> list[dict]:
    specs = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(specs, list) or not specs:
        raise SpecError(f"{path}: expected a non-empty JSON list of specs")
    seen = set()
    for spec in specs:
        missing = {"id", "seed", "change", "expect"} - set(spec)
        if missing:
            raise SpecError(f"spec {spec.get('id', '?')}: missing {', '.join(sorted(missing))}")
        if spec["id"] in seen:
            raise SpecError(f"duplicate spec id {spec['id']!r}")
        seen.add(spec["id"])
        if spec["seed"] not in SEEDS:
            raise SpecError(f"spec {spec['id']}: unknown seed {spec['seed']!r}")
        if spec["change"].get("kind") not in CHANGE_KINDS:
            raise SpecError(f"spec {spec['id']}: unknown change kind {spec['change'].get('kind')!r}")
        expect = spec["expect"]
        for group, allowed in (("bytes", BYTE_TOKENS), ("report", REPORT_TOKENS)):
            block = expect.get(group, {})
            unknown = set(block.get("must_differ", [])) | set(block.get("must_not_differ", []))
            unknown -= allowed
            if unknown:
                raise SpecError(f"spec {spec['id']}: unknown {group} tokens {sorted(unknown)}")
    return specs


def spec_by_id(specs: list[dict], spec_id: str) -> dict:
    for spec in specs:
        if spec["id"] == spec_id:
            return spec
    raise SpecError(f"unknown spec id {spec_id!r}")


# --------------------------------------------------------------------------
# Pair execution and expectation checks
# --------------------------------------------------------------------------


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _same(token: str, left, right) -> bool:
    if token in {"volume", "area"}:
        return math.isclose(left, right, rel_tol=1e-9, abs_tol=1e-12)
    if token == "cog":
        return len(left) == len(right) and all(
            math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12) for a, b in zip(left, right)
        )
    return left == right


def observations(a_path: Path, b_path: Path, a_report: dict, b_report: dict, a_errors, b_errors) -> dict:
    def status(errors):
        return "ok" if not errors else "error: " + "; ".join(errors)

    return {
        "sha256": (sha256(a_path), sha256(b_path)),
        "size": (a_path.stat().st_size, b_path.stat().st_size),
        "volume": (a_report.get("volume"), b_report.get("volume")),
        "area": (a_report.get("area"), b_report.get("area")),
        "cog": (a_report.get("cog"), b_report.get("cog")),
        "parameters": (a_report.get("parameters"), b_report.get("parameters")),
        "bodies": (a_report.get("bodies"), b_report.get("bodies")),
        "update_status": (status(a_errors), status(b_errors)),
    }


def check_expectations(expect: dict, observed: dict) -> list[str]:
    failures = []
    for group in ("bytes", "report"):
        block = expect.get(group, {})
        for token in block.get("must_differ", []):
            if _same(token, *observed[token]):
                failures.append(f"{token} must differ but A and B are equal")
        for token in block.get("must_not_differ", []):
            if not _same(token, *observed[token]):
                failures.append(f"{token} must not differ but A={observed[token][0]!r} B={observed[token][1]!r}")
    return failures


def execute_pair(api, spec: dict, out_dir: Path, seed_file: Path | None = None) -> dict | None:
    out_dir = Path(out_dir)
    if seed_file is not None:
        api.open_part(seed_file)
    else:
        build_seed(api, spec["seed"])
    a_path = out_dir / f"{spec['id']}-A.CATPart"
    b_path = out_dir / f"{spec['id']}-B.CATPart"
    try:
        a_errors = api.update()
        api.save_as(a_path)
        a_report = api.report()

        apply_change(api, spec["change"])
        b_errors = api.update()
        b_report = api.report()
        api.save_as(b_path)
    finally:
        api.close()

    if not hasattr(api, "release"):
        return None

    observed = observations(a_path, b_path, a_report, b_report, a_errors, b_errors)
    record = {
        "id": spec["id"],
        "seed": spec["seed"],
        "change": spec["change"],
        "catia_release": api.release(),
        "a": {
            "file": a_path.name,
            "sha256": observed["sha256"][0],
            "size": observed["size"][0],
            "report": a_report,
            "update_errors": a_errors,
        },
        "b": {
            "file": b_path.name,
            "sha256": observed["sha256"][1],
            "size": observed["size"][1],
            "report": b_report,
            "update_errors": b_errors,
        },
        "expect": spec["expect"],
        "expectation_failures": check_expectations(spec["expect"], observed),
    }
    record_path = out_dir / f"{spec['id']}.report.json"
    record_path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return record


def run_pairs(
    specs: list[dict],
    *,
    dry_run: bool,
    out_dir: Path,
    out=print,
    seed_file: Path | None = None,
) -> list[dict | None]:
    records = []
    for spec in specs:
        out(f"# spec: {spec['id']} (seed {spec['seed']})")
        api = DryRunApi(out=out) if dry_run else CatiaApi(out=out)
        records.append(execute_pair(api, spec, out_dir, seed_file=seed_file))
        out("")
    return records


def make_seed(seed: str, out_dir: Path, *, dry_run: bool, out=print) -> None:
    api = DryRunApi(out=out) if dry_run else CatiaApi(out=out)
    build_seed(api, seed)
    api.update()
    path = Path(out_dir) / f"seed-{seed}.CATPart"
    api.save_as(path)
    api.close()


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--specs", default=str(DEFAULT_SPECS), help="change spec JSON file")
    parser.add_argument("--spec", action="append", default=[], help="spec id to run (repeatable)")
    parser.add_argument("--all", action="store_true", help="run every spec")
    parser.add_argument("--list", action="store_true", help="list spec ids")
    parser.add_argument("--list-seeds", action="store_true", help="list seed ids")
    parser.add_argument("--make-seed", metavar="SEED", help="build one seed model and save it")
    parser.add_argument("--seed-file", type=Path, help="use an existing CATPart instead of a seed recipe")
    parser.add_argument("--out", type=Path, default=Path("oracle-out"), help="output directory")
    parser.add_argument("--dry-run", action="store_true", help="print the pycatia calls; no CATIA needed")
    args = parser.parse_args(argv)

    try:
        if args.list_seeds:
            for seed in sorted(SEEDS):
                print(seed)
            return 0
        if args.make_seed:
            make_seed(args.make_seed, args.out, dry_run=args.dry_run)
            return 0
        specs = load_specs(Path(args.specs))
        if args.list:
            for spec in specs:
                print(spec["id"])
            return 0
        if args.spec:
            selected = [spec_by_id(specs, spec_id) for spec_id in args.spec]
        elif args.all:
            selected = specs
        else:
            parser.error("choose --list, --list-seeds, --make-seed, --spec or --all")
        records = run_pairs(
            selected,
            dry_run=args.dry_run,
            out_dir=args.out,
            seed_file=args.seed_file,
        )
        failed = [record["id"] for record in records if record and record["expectation_failures"]]
        if failed:
            print(f"expectation failures: {', '.join(failed)}", file=sys.stderr)
            return 1
        return 0
    except SpecError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
