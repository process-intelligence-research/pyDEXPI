"""The acceptance tests of S6 (ADR 0004, stage 4), which both prototypes, P1 and P2, were judged
by: generic operations include extension compositions and references by default (R4, R5).

They go through public operations only -- the diff, canonical hashing and equality, the model
toolkit's traversal, copying and pickling -- whatever the attribute API. An extension property is named in results by its qualified name in text
form, ``<model uri>#<path>``.
"""

from __future__ import annotations

import copy
import pickle
from pathlib import Path

import pytest

from pydexpi.diff import id_diff
from pydexpi.hashing import canonical_json_equality, canonical_json_hash, model_digest
from pydexpi.profiles import QualifiedName, SchemaRegistry
from pydexpi.pydexpi_classes.pydexpi_classes import (
    EngineeringModel,
    PlantModel,
    ProcessInstrumentationFunction,
    Tank,
)
from pydexpi.toolkits import model_toolkit

GRAPH = Path(__file__).parent / "fixtures" / "Graph.xml"
URI = "https://example.org/dexpi/profiles/Graph/1.0"


def name(path: str) -> str:
    return str(QualifiedName(URI, f"Profile.{path}"))


ATTACHMENTS = name("EquipmentExtension.Attachments")
REVISIONS = name("EquipmentExtension.Revisions")
WATCHERS = name("EquipmentExtension.Watchers")
DESIGN_CODE = name("EquipmentExtension.DesignCode")
TITLE = name("Attachment.Title")


@pytest.fixture(scope="module")
def registry() -> SchemaRegistry:
    return SchemaRegistry([GRAPH])


def build(registry: SchemaRegistry) -> EngineeringModel:
    """A tank composing attachments and revisions through extensions, watched by two functions;
    the first attachment refers back to the tank."""
    tank = Tank(id="T1", tagName="T-101")
    functions = [ProcessInstrumentationFunction(id=f"PIF{i}") for i in (1, 2, 3)]
    attachments = [
        registry.create("Graph/Attachment", {"Graph/Title": title}, id=f"A{i}")
        for i, title in ((1, "datasheet"), (2, "drawing"))
    ]
    registry.set(attachments[0], "Graph/AttachedTo", tank)
    revisions = [registry.create("Graph/Attachment", id=f"R{i}") for i in (1, 2)]
    registry.set(tank, "Graph/Attachments", attachments)
    registry.set(tank, "Graph/Revisions", revisions)
    registry.set(tank, "Graph/Watchers", functions[:2])
    registry.set(tank, "Graph/DesignCode", "EN 13445")
    return EngineeringModel(
        id="M1",
        conceptualModel=PlantModel(
            id="PM1", taggedPlantItems=[tank], processInstrumentationFunctions=functions
        ),
    )


def tank_of(model: EngineeringModel) -> Tank:
    return model.conceptualModel.taggedPlantItems[0]


def by_id(model: EngineeringModel, object_id: str):
    return next(o for o in model_toolkit.get_all_instances_in_model(model) if o.id == object_id)


# -- one object graph (R4) ---------------------------------------------------------------------


def test_traversal_finds_objects_composed_through_extensions(registry):
    ids = {o.id for o in model_toolkit.get_all_instances_in_model(build(registry))}
    assert {"A1", "A2", "R1", "R2"} <= ids


def test_a_deep_copy_keeps_the_cycle_through_an_extension_inside_the_copy(registry):
    model = build(registry)
    copied = copy.deepcopy(model)
    assert copied == model
    attachment = registry.get(tank_of(copied), "Graph/Attachments")[0]
    assert registry.get(attachment, "Graph/AttachedTo") is tank_of(copied)


def test_pickling_keeps_the_graph(registry):
    model = build(registry)
    restored = pickle.loads(pickle.dumps(model))
    assert restored == model
    attachment = registry.get(tank_of(restored), "Graph/Attachments")[0]
    assert registry.get(attachment, "Graph/AttachedTo") is tank_of(restored)
    watched = registry.get(tank_of(restored), "Graph/Watchers")
    assert watched[0] is restored.conceptualModel.processInstrumentationFunctions[0]


# -- the diff (R5) ---------------------------------------------------------------------------


def test_equal_models_have_no_differences(registry):
    result = id_diff(build(registry), build(registry))
    assert not (
        result.added_objects
        or result.removed_objects
        or result.moved_objects
        or result.modified_objects
    )


def test_an_extension_data_value_change_is_reported(registry):
    old, new = build(registry), build(registry)
    registry.set(tank_of(new), "Graph/DesignCode", "ASME VIII")
    (modified,) = id_diff(old, new).modified_objects
    (change,) = modified.changes
    assert (modified.object_id_2, change.attribute_name, change.category) == (
        "T1",
        DESIGN_CODE,
        "data",
    )
    assert (change.old_value, change.new_value) == ("EN 13445", "ASME VIII")


def test_a_change_inside_an_object_composed_through_an_extension_is_reported(registry):
    old, new = build(registry), build(registry)
    registry.set(by_id(new, "A2"), "Graph/Title", "drawing rev. B")
    (modified,) = id_diff(old, new).modified_objects
    assert modified.object_id_2 == "A2"
    assert [c.attribute_name for c in modified.changes] == [TITLE]


def test_objects_added_and_removed_through_an_extension_composition_are_reported(registry):
    old, new = build(registry), build(registry)
    added = registry.create("Graph/Attachment", {"Graph/Title": "photo"}, id="A3")
    registry.set(tank_of(new), "Graph/Attachments", [by_id(new, "A1"), added])  # A2 removed
    result = id_diff(old, new)
    assert [o.object_id for o in result.added_objects] == ["A3"]
    assert [o.object_id for o in result.removed_objects] == ["A2"]


def test_an_object_moved_between_extension_compositions_is_reported(registry):
    old, new = build(registry), build(registry)
    tank = tank_of(new)
    moving = by_id(new, "A2")
    registry.set(tank, "Graph/Attachments", [by_id(new, "A1")])
    registry.set(tank, "Graph/Revisions", [*registry.get(tank, "Graph/Revisions"), moving])
    (moved,) = id_diff(old, new).moved_objects
    assert (moved.object_id_1, moved.object_id_2) == ("A2", "A2")


def test_a_changed_extension_reference_is_reported(registry):
    old, new = build(registry), build(registry)
    functions = new.conceptualModel.processInstrumentationFunctions
    registry.set(tank_of(new), "Graph/Watchers", [functions[0], functions[2]])
    (modified,) = id_diff(old, new).modified_objects
    (change,) = modified.changes
    assert (change.attribute_name, change.category) == (WATCHERS, "reference")


def test_the_order_of_an_unordered_extension_property_is_no_change(registry):
    old, new = build(registry), build(registry)
    tank = tank_of(new)
    registry.set(tank, "Graph/Attachments", list(reversed(registry.get(tank, "Graph/Attachments"))))
    registry.set(tank, "Graph/Watchers", list(reversed(registry.get(tank, "Graph/Watchers"))))
    result = id_diff(old, new, track_order=True)
    assert not (result.modified_objects or result.moved_objects)


def test_the_order_of_an_ordered_extension_composition_is_a_change_when_tracked(registry):
    old, new = build(registry), build(registry)
    tank = tank_of(new)
    registry.set(tank, "Graph/Revisions", list(reversed(registry.get(tank, "Graph/Revisions"))))
    (modified,) = id_diff(old, new, track_order=True).modified_objects
    (change,) = modified.changes
    assert (change.attribute_name, change.category, change.ordered) == (
        REVISIONS,
        "composition",
        True,
    )


# -- hashing and equality (R2, R5) -------------------------------------------------------------


def test_canonical_hash_and_equality_see_extension_objects(registry):
    old, new = build(registry), build(registry)
    assert canonical_json_hash(old) == canonical_json_hash(new)
    assert canonical_json_equality(old, new)
    registry.set(by_id(new, "A2"), "Graph/Title", "drawing rev. B")
    assert canonical_json_hash(old) != canonical_json_hash(new)
    assert not canonical_json_equality(old, new)


def test_canonical_equality_ignores_the_order_of_unordered_extension_properties(registry):
    old, new = build(registry), build(registry)
    tank = tank_of(new)
    registry.set(tank, "Graph/Attachments", list(reversed(registry.get(tank, "Graph/Attachments"))))
    registry.set(tank, "Graph/Watchers", list(reversed(registry.get(tank, "Graph/Watchers"))))
    assert canonical_json_equality(old, new)
    assert canonical_json_hash(old) == canonical_json_hash(new)


def test_canonical_equality_keeps_the_order_of_an_ordered_extension_composition(registry):
    old, new = build(registry), build(registry)
    tank = tank_of(new)
    registry.set(tank, "Graph/Revisions", list(reversed(registry.get(tank, "Graph/Revisions"))))
    assert not canonical_json_equality(old, new)


def test_the_digest_sees_extension_objects_and_their_order(registry):
    old, new = build(registry), build(registry)
    assert model_digest(old) == model_digest(new)
    tank = tank_of(new)
    registry.set(tank, "Graph/Attachments", list(reversed(registry.get(tank, "Graph/Attachments"))))
    assert model_digest(old) != model_digest(new)


def test_the_same_profile_in_two_registries_hashes_alike_whatever_the_prefix(registry):
    other = SchemaRegistry([(GRAPH, "G")])
    assert canonical_json_hash(build(registry)) == canonical_json_hash(build_with(other, "G"))
    assert model_digest(build(registry)) == model_digest(build_with(other, "G"))


def build_with(registry: SchemaRegistry, prefix: str) -> EngineeringModel:
    """`build` with the profile spelled *prefix*."""
    spelled = _Respelled(registry, prefix)
    return build(spelled)  # type: ignore[arg-type]


class _Respelled:
    """A registry whose ``Graph/`` spellings are read as ``<prefix>/``."""

    def __init__(self, registry: SchemaRegistry, prefix: str) -> None:
        self._registry, self._prefix = registry, prefix

    def _fix(self, text):
        return text.replace("Graph/", f"{self._prefix}/") if isinstance(text, str) else text

    def create(self, cls, extensions=None, /, **fields):
        return self._registry.create(
            self._fix(cls), {self._fix(k): v for k, v in (extensions or {}).items()}, **fields
        )

    def set(self, obj, name, value):
        self._registry.set(obj, self._fix(name), value)

    def get(self, obj, name):
        return self._registry.get(obj, self._fix(name))
