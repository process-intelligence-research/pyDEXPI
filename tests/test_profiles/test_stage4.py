"""Stage 4 of ADR 0004: profile enumerations, texts or dates, validated mutation, and object-valued
extension properties in one object graph (S1-S5)."""

from __future__ import annotations

import copy
import json
import pickle
import re
from datetime import datetime
from typing import ClassVar

import pytest

from pydexpi.loaders import JsonSerializer
from pydexpi.loaders.public import load_json_string
from pydexpi.profiles import ProfileError, QualifiedName, SchemaRegistry, extension_values
from pydexpi.profiles.value_types import ProfileLiteral
from pydexpi.pydexpi_classes.pydexpi_classes import (
    EngineeringModel,
    Nozzle,
    PlantModel,
    ProcessInstrumentationFunction,
    Tank,
)
from pydexpi.validation import validate
from tests.test_profiles.helpers import tiny_profile

BODY = (
    '<Enumeration name="Grade"><EnumerationLiteral name="A"/><EnumerationLiteral name="B"/>'
    "</Enumeration>"
    '<Enumeration name="Mark"><EnumerationLiteral name="A"/><EnumerationLiteral name="Z"/>'
    "</Enumeration>"
    '<ConcreteClass name="Part" superTypes="Core/ConceptualObject">'
    '<DataProperty name="Label" lower="0" upper="1" isOrdered="false" isUnique="false">'
    '<DataTypeReference type="Builtin/String"/></DataProperty>'
    '<ReferenceProperty name="Of" lower="0" upper="1" isOrdered="false" isUnique="false" '
    'oppositeLower="0"><ClassReference type="Plant/ProcessEquipment.Tank"/></ReferenceProperty>'
    "</ConcreteClass>"
    '<AbstractClass name="Shape" superTypes="Core/ConceptualObject"/>'
    '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
    '<DataProperty name="Grade" lower="0" upper="1" isOrdered="false" isUnique="false">'
    '<DataTypeReference type="/Grade"/></DataProperty>'
    '<DataProperty name="Either" lower="0" upper="1" isOrdered="false" isUnique="false">'
    '<UnionDataType><DataTypeReference type="/Grade"/><DataTypeReference type="/Mark"/>'
    "</UnionDataType></DataProperty>"
    '<DataProperty name="Note" lower="0" upper="1" isOrdered="false" isUnique="false">'
    '<UnionDataType><DataTypeReference type="Builtin/String"/>'
    '<DataTypeReference type="/Grade"/></UnionDataType></DataProperty>'
    '<DataProperty name="When" lower="0" upper="1" isOrdered="false" isUnique="false">'
    '<UnionDataType><DataTypeReference type="Builtin/String"/>'
    '<DataTypeReference type="Builtin/DateTime"/></UnionDataType></DataProperty>'
    '<DataProperty name="Moment" lower="0" upper="1" isOrdered="false" isUnique="false">'
    '<DataTypeReference type="Builtin/DateTime"/></DataProperty>'
    '<DataProperty name="Tags" lower="0" isOrdered="true" isUnique="true">'
    '<DataTypeReference type="Builtin/String"/></DataProperty>'
    '<CompositionProperty name="Parts" lower="0" isOrdered="false">'
    '<ClassReference type="/Part"/></CompositionProperty>'
    '<ReferenceProperty name="Twin" lower="0" upper="1" isOrdered="false" isUnique="false" '
    'oppositeLower="0" oppositeUpper="1">'
    '<ClassReference type="Plant/ProcessEquipment.Tank"/></ReferenceProperty>'
    "</ClassExtension>"
)
PROFILE = tiny_profile(BODY, "Four")
REGISTRY = SchemaRegistry([PROFILE])
URI = REGISTRY.profiles[0].uri


def name(path: str) -> str:
    return str(QualifiedName(URI, path))


def model_of(*tanks: Tank) -> EngineeringModel:
    return EngineeringModel(id="M1", conceptualModel=PlantModel(id="PM1", taggedPlantItems=tanks))


def json_round_trip(model: EngineeringModel) -> EngineeringModel:
    return load_json_string(JsonSerializer().export_to_string(model), schema_registry=REGISTRY)


# -- S3: profile enumerations -------------------------------------------------------------------


class TestLiterals:
    def test_a_literal_by_its_name_spelling_or_qualified_name(self):
        tank = Tank(id="T1")
        REGISTRY.set(tank, "Four/Grade", "A")
        literal = REGISTRY.get(tank, "Four/Grade")
        assert (
            literal
            == REGISTRY.literal("Four/Grade.A")
            == ProfileLiteral(QualifiedName(URI, "Grade.A"))
        )
        assert (literal.name, literal.enumeration) == ("A", QualifiedName(URI, "Grade"))
        REGISTRY.set(tank, "Four/Grade", str(REGISTRY.literal("Four/Grade.B")))
        assert REGISTRY.get(tank, "Four/Grade").name == "B"

    def test_a_literal_is_an_immutable_value_compared_by_its_qualified_name(self):
        literal = REGISTRY.literal("Four/Grade.A")
        assert pickle.loads(pickle.dumps(literal)) == literal
        assert copy.deepcopy(literal) == literal
        assert {literal: 1}[ProfileLiteral(QualifiedName(URI, "Grade.A"))] == 1
        assert sorted([REGISTRY.literal("Four/Grade.B"), literal]) == [
            literal,
            REGISTRY.literal("Four/Grade.B"),
        ]
        with pytest.raises(AttributeError):
            literal.identity = QualifiedName(URI, "Grade.B")  # type: ignore[misc]

    def test_the_same_literal_from_two_registries_is_equal(self):
        other = SchemaRegistry([(PROFILE, "Elsewhere")])
        assert other.literal("Elsewhere/Grade.A") == REGISTRY.literal("Four/Grade.A")

    @pytest.mark.parametrize(
        ("value", "message"),
        [
            ("C", "'C' is no literal of Grade."),
            ("AA", "Did you mean 'A'?"),
            (ProfileLiteral(QualifiedName(URI, "Mark.Z")), "a literal of Grade is expected"),
            (1, "a literal of Grade is expected, not 1"),
        ],
    )
    def test_what_is_no_literal_of_the_enumeration_is_refused(self, value, message):
        with pytest.raises(ProfileError, match=re.escape(message)):
            REGISTRY.set(Tank(id="T1"), "Four/Grade", value)

    def test_a_name_two_enumerations_admit_is_refused_and_the_literal_taken(self):
        tank = Tank(id="T1")
        with pytest.raises(ProfileError, match="more than one enumeration"):
            REGISTRY.set(tank, "Four/Either", "A")
        REGISTRY.set(tank, "Four/Either", REGISTRY.literal("Four/Mark.A"))
        assert REGISTRY.get(tank, "Four/Either").enumeration.name == "Mark"
        REGISTRY.set(tank, "Four/Either", "Z")  # one enumeration has it
        assert REGISTRY.get(tank, "Four/Either") == REGISTRY.literal("Four/Mark.Z")

    def test_an_unknown_literal_spelling_is_refused_with_a_suggestion(self):
        with pytest.raises(ProfileError, match=re.escape("Did you mean 'Four/Grade.A'")):
            REGISTRY.literal("Four/Grade.AA")

    def test_json_tags_a_literal_by_its_enumeration_and_reads_it_back(self):
        tank = Tank(id="T1")
        REGISTRY.set(tank, "Four/Grade", "A")
        REGISTRY.set(tank, "Four/Note", REGISTRY.literal("Four/Grade.B"))
        written = JsonSerializer().model_to_dict(model_of(tank))
        block = written["composition"]["conceptualModel"]["composition"]["taggedPlantItems"][0][
            "extensions"
        ]
        assert block[name("E.Grade")] == {"__enum__": name("Grade"), "name": "A"}
        loaded = json_round_trip(model_of(tank)).conceptualModel.taggedPlantItems[0]
        assert REGISTRY.get(loaded, "Four/Grade") == REGISTRY.literal("Four/Grade.A")
        # A text-or-literal property gets the literal, not a text that spells it.
        assert REGISTRY.get(loaded, "Four/Note") == REGISTRY.literal("Four/Grade.B")

    def test_a_text_in_a_text_or_literal_property_stays_a_text(self):
        tank = Tank(id="T1")
        REGISTRY.set(tank, "Four/Note", "A")  # String comes first in the union
        loaded = json_round_trip(model_of(tank)).conceptualModel.taggedPlantItems[0]
        assert REGISTRY.get(loaded, "Four/Note") == "A"


# -- S4: a text or a date and time ------------------------------------------------------------


class TestTextOrDateTime:
    MOMENT = datetime(2026, 12, 8, 9, 30)

    @pytest.mark.parametrize("value", [MOMENT, "2026-12-08 09:30:00", "next shutdown"])
    def test_json_reads_back_what_was_set(self, value):
        tank = Tank(id="T1")
        REGISTRY.set(tank, "Four/When", value)
        loaded = json_round_trip(model_of(tank)).conceptualModel.taggedPlantItems[0]
        held = REGISTRY.get(loaded, "Four/When")
        assert (type(held), held) == (type(value), value)

    def test_json_tags_a_date_and_time_only_where_a_text_is_taken_too(self):
        tank = Tank(id="T1")
        REGISTRY.set(tank, "Four/When", self.MOMENT)
        REGISTRY.set(tank, "Four/Moment", self.MOMENT)
        written = JsonSerializer().model_to_dict(tank)["extensions"]
        assert written[name("E.When")] == {"__datetime__": "2026-12-08 09:30:00"}
        # Where no text is taken, untagged, as stage 3 wrote it: its bytes and digest stay.
        assert written[name("E.Moment")] == "2026-12-08 09:30:00"

    def test_json_reads_an_untagged_date_where_no_text_is_admitted(self):
        """As stage 3 wrote one."""
        tank = Tank(id="T1")
        REGISTRY.set(tank, "Four/Moment", self.MOMENT)
        document = json.loads(JsonSerializer().export_to_string(model_of(tank)))
        held = document["composition"]["conceptualModel"]["composition"]["taggedPlantItems"][0][
            "extensions"
        ]
        held[name("E.Moment")] = "2026-12-08 09:30:00"
        loaded = load_json_string(json.dumps(document), schema_registry=REGISTRY)
        tank = loaded.conceptualModel.taggedPlantItems[0]
        assert REGISTRY.get(tank, "Four/Moment") == self.MOMENT


# -- S5: validated mutation -------------------------------------------------------------------


class TestMutation:
    def test_add_and_remove_one_value(self):
        tank = Tank(id="T1")
        REGISTRY.add(tank, "Four/Tags", "x")
        REGISTRY.add(tank, "Four/Tags", "y")
        assert REGISTRY.get(tank, "Four/Tags") == ("x", "y")
        REGISTRY.remove(tank, "Four/Tags", "x")
        assert REGISTRY.get(tank, "Four/Tags") == ("y",)
        REGISTRY.remove(tank, "Four/Tags", "y")
        assert dict(extension_values(tank)) == {}

    def test_a_value_that_does_not_fit_leaves_the_object_unchanged(self):
        tank = Tank(id="T1")
        REGISTRY.add(tank, "Four/Tags", "x")
        with pytest.raises(ProfileError, match="holds each value once"):
            REGISTRY.add(tank, "Four/Tags", "x")
        with pytest.raises(ProfileError, match="a str is expected"):
            REGISTRY.add(tank, "Four/Tags", 3)
        with pytest.raises(ProfileError, match="holds no 'z'"):
            REGISTRY.remove(tank, "Four/Tags", "z")
        assert REGISTRY.get(tank, "Four/Tags") == ("x",)

    def test_one_value_is_set_not_added(self):
        with pytest.raises(ProfileError, match="holds one value; set it instead of adding one"):
            REGISTRY.add(Tank(id="T1"), "Four/Grade", "A")

    def test_an_object_is_removed_by_identity(self):
        tank = Tank(id="T1")
        first, second = (REGISTRY.create("Four/Part", id="P1") for _ in range(2))
        REGISTRY.set(tank, "Four/Parts", [first])
        with pytest.raises(ProfileError, match="holds each value once"):
            REGISTRY.add(tank, "Four/Parts", first)
        with pytest.raises(ProfileError, match="holds no"):
            REGISTRY.remove(tank, "Four/Parts", second)  # equal, not the same object
        REGISTRY.remove(tank, "Four/Parts", first)
        assert REGISTRY.get(tank, "Four/Parts") == ()


# -- S1, S2: objects, one graph ---------------------------------------------------------------


class TestObjects:
    def test_an_object_of_another_class_is_refused(self):
        with pytest.raises(ProfileError, match=r"an object of .*Part is expected, not Nozzle"):
            REGISTRY.set(Tank(id="T1"), "Four/Parts", [Nozzle(id="N1")])
        with pytest.raises(ProfileError, match="Tank is expected"):
            REGISTRY.set(Tank(id="T1"), "Four/Twin", ProcessInstrumentationFunction(id="F1"))

    def test_an_abstract_profile_class_is_never_built(self):
        with pytest.raises(ProfileError, match="abstract"):
            REGISTRY.create("Four/Shape", id="S1")

    def test_the_held_objects_are_the_model_s_own(self):
        tank, twin = Tank(id="T1"), Tank(id="T2")
        part = REGISTRY.create("Four/Part", id="P1")
        REGISTRY.set(tank, "Four/Parts", [part])
        REGISTRY.set(tank, "Four/Twin", twin)
        assert REGISTRY.get(tank, "Four/Parts")[0] is part
        assert REGISTRY.get(tank, "Four/Twin") is twin

    def test_create_does_not_check_the_graph(self):
        """An object is assembled step by step: a reference to an object of no model yet is
        not dangling until the model is validated."""
        REGISTRY.create(Tank, {"Four/Twin": Tank(id="T2")}, id="T1")


def issues(model) -> list[str]:
    return [issue.message for issue in validate(model, schema_registry=REGISTRY).profile]


class TestGraphChecks:
    def test_a_sound_graph_has_no_issues(self):
        tank, twin = Tank(id="T1"), Tank(id="T2")
        part = REGISTRY.create("Four/Part", {"Four/Of": tank}, id="P1")
        REGISTRY.set(tank, "Four/Parts", [part])
        REGISTRY.set(tank, "Four/Twin", twin)
        assert issues(model_of(tank, twin)) == []

    def test_an_object_composed_twice(self):
        first, second = Tank(id="T1"), Tank(id="T2")
        part = REGISTRY.create("Four/Part", id="P1")
        REGISTRY.set(first, "Four/Parts", [part])
        REGISTRY.set(second, "Four/Parts", [part])
        (message,) = issues(model_of(first, second))
        assert message.startswith("is composed by more than one object: Tank T1 (Four/E.Parts)")

    def test_a_reference_out_of_the_model(self):
        tank = Tank(id="T1")
        REGISTRY.set(tank, "Four/Twin", Tank(id="T9"))
        assert issues(model_of(tank)) == [
            "Four/E.Twin refers to Tank T9, which the model does not compose."
        ]

    def test_the_opposite_multiplicity(self):
        """At most one tank may name a tank its twin."""
        first, second, twin = Tank(id="T1"), Tank(id="T2"), Tank(id="T3")
        REGISTRY.set(first, "Four/Twin", twin)
        REGISTRY.set(second, "Four/Twin", twin)
        assert issues(model_of(first, second, twin)) == [
            "is referred to by 2 object(s) through Four/E.Twin, which allows 0..1."
        ]

    def test_an_id_taken_by_an_object_composed_through_an_extension(self):
        tank, other = Tank(id="T1"), Tank(id="P1")
        REGISTRY.set(tank, "Four/Parts", [REGISTRY.create("Four/Part", id="P1")])
        (message,) = issues(model_of(tank, other))
        assert "has the id of 1 other object(s) of the model" in message


# -- S2: reading object-valued extensions in the one id space ---------------------------------


def document_with(extensions: dict[str, dict]) -> str:
    """A JSON document of two tanks, T1 and T2, with *extensions* by tank id."""
    model = model_of(Tank(id="T1", tagName="T-1"), Tank(id="T2", tagName="T-2"))
    document = json.loads(JsonSerializer().export_to_string(model))
    document["profiles"] = [URI]
    for written in document["composition"]["conceptualModel"]["composition"]["taggedPlantItems"]:
        if written["id"] in extensions:
            written["extensions"] = extensions[written["id"]]
    return json.dumps(document)


class TestReading:
    PART: ClassVar[dict[str, object]] = {
        "id": "P1",
        "uri": name("Part"),
        "extensions": {name("Part.Label"): "flange", name("Part.Of"): "T1"},
    }

    def test_compositions_and_references_are_read_into_one_graph(self):
        text = document_with({"T1": {name("E.Parts"): [self.PART], name("E.Twin"): "T2"}})
        model = load_json_string(text, schema_registry=REGISTRY)
        first, second = model.conceptualModel.taggedPlantItems
        (part,) = REGISTRY.get(first, "Four/Parts")
        assert type(part) is REGISTRY.profile_class("Four/Part")
        assert REGISTRY.get(part, "Four/Label") == "flange"
        assert REGISTRY.get(part, "Four/Of") is first  # a reference back, a cycle
        assert REGISTRY.get(first, "Four/Twin") is second

    def test_a_reference_to_no_object_of_the_document_is_refused(self):
        text = document_with({"T1": {name("E.Twin"): "T9"}})
        with pytest.raises(ValueError, match="no object of the document has the id 'T9'"):
            load_json_string(text, schema_registry=REGISTRY)

    def test_an_object_composed_through_an_extension_shares_the_id_space(self):
        part = {**self.PART, "id": "T2"}  # the id of the second tank
        text = document_with({"T1": {name("E.Parts"): [part]}})
        with pytest.raises(ValueError, match="T2"):
            load_json_string(text, schema_registry=REGISTRY)


# -- the YAML notation (S3, S4) ---------------------------------------------------------------

yaml_notation = pytest.importorskip("pydexpi.loaders.yaml_notation")


def yaml_round_trip(model: EngineeringModel) -> tuple[str, EngineeringModel]:
    text = yaml_notation.dump_yaml(model, schema_registry=REGISTRY).model
    loaded = yaml_notation.load_yaml(text, schema_registry=REGISTRY).model
    assert yaml_notation.dump_yaml(loaded, schema_registry=REGISTRY).model == text
    return text, loaded


class TestYaml:
    MOMENT = datetime(2026, 12, 8, 9, 30)

    def test_literals_and_dates_read_back_as_they_were(self):
        first, second = Tank(id="T1"), Tank(id="T2")
        REGISTRY.set(first, "Four/Grade", "A")
        REGISTRY.set(first, "Four/Note", REGISTRY.literal("Four/Grade.B"))
        REGISTRY.set(first, "Four/When", self.MOMENT)
        REGISTRY.set(first, "Four/Moment", self.MOMENT)
        REGISTRY.set(second, "Four/Note", "A")
        REGISTRY.set(second, "Four/When", "2026-12-08 09:30:00")
        text, loaded = yaml_round_trip(model_of(first, second))
        # A literal by its name where that is unambiguous, in full where a text is admitted
        # too; a timestamp tagged only where a text is admitted too.
        assert (
            "{id: T1, class: Tank, Four/E.Grade: A, Four/E.Moment: '2026-12-08 09:30:00', "
            "Four/E.Note: Four/Grade.B, Four/E.When: !!timestamp '2026-12-08 09:30:00'}"
        ) in text
        assert "{id: T2, class: Tank, Four/E.Note: A, Four/E.When: '2026-12-08 09:30:00'}" in text
        read_first, read_second = loaded.conceptualModel.taggedPlantItems
        assert REGISTRY.get(read_first, "Four/Grade") == REGISTRY.literal("Four/Grade.A")
        assert REGISTRY.get(read_first, "Four/Note") == REGISTRY.literal("Four/Grade.B")
        assert REGISTRY.get(read_first, "Four/When") == self.MOMENT
        assert REGISTRY.get(read_first, "Four/Moment") == self.MOMENT
        assert REGISTRY.get(read_second, "Four/Note") == "A"
        assert REGISTRY.get(read_second, "Four/When") == "2026-12-08 09:30:00"

    def test_a_text_spelling_a_literal_in_full_cannot_be_written(self):
        tank = Tank(id="T1")
        REGISTRY.set(tank, "Four/Note", "Four/Grade.A")
        with pytest.raises(ProfileError, match="cannot write it"):
            yaml_notation.dump_yaml(model_of(tank), schema_registry=REGISTRY)

    def test_compositions_and_references(self):
        tank, twin = Tank(id="T1"), Tank(id="T2")
        part = REGISTRY.create("Four/Part", {"Four/Label": "flange", "Four/Of": tank}, id="P1")
        REGISTRY.set(tank, "Four/Parts", [part])
        REGISTRY.set(tank, "Four/Twin", twin)
        text, loaded = yaml_round_trip(model_of(tank, twin))
        read_tank, read_twin = loaded.conceptualModel.taggedPlantItems
        (read_part,) = REGISTRY.get(read_tank, "Four/Parts")
        assert REGISTRY.get(read_part, "Four/Of") is read_tank
        assert REGISTRY.get(read_tank, "Four/Twin") is read_twin
        assert "Four/E.Twin: T2" in text


class TestJsonRoundTrip:
    def graph(self) -> EngineeringModel:
        tank, twin = Tank(id="T1", tagName="T-1"), Tank(id="T2", tagName="T-2")
        parts = [
            REGISTRY.create("Four/Part", {"Four/Label": label, "Four/Of": tank}, id=f"P{i}")
            for i, label in ((1, "flange"), (2, "gasket"))
        ]
        REGISTRY.set(tank, "Four/Parts", parts)
        REGISTRY.set(tank, "Four/Twin", twin)
        REGISTRY.set(tank, "Four/Grade", "A")
        return model_of(tank, twin)

    def test_compositions_and_references_read_back_as_one_graph(self):
        from pydexpi.hashing import canonical_json_equality, model_digest

        model = self.graph()
        text = JsonSerializer().export_to_string(model)
        loaded = load_json_string(text, schema_registry=REGISTRY)
        tank, twin = loaded.conceptualModel.taggedPlantItems
        assert [REGISTRY.get(p, "Four/Of") for p in REGISTRY.get(tank, "Four/Parts")] == [tank] * 2
        assert REGISTRY.get(tank, "Four/Twin") is twin
        assert JsonSerializer().export_to_string(loaded) == text  # byte for byte
        assert model_digest(loaded) == model_digest(json_round_trip(loaded))
        # The profile context a load records is what the document's "profiles" says already.
        assert canonical_json_equality(loaded, model)
        assert canonical_json_equality(loaded, json_round_trip(loaded))


# -- S6: connectivity and the query index see what an extension composes ------------------------

LINES = SchemaRegistry(
    [
        tiny_profile(
            '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
            '<CompositionProperty name="Lines" lower="0" isOrdered="false">'
            '<ClassReference type="Plant/Piping.PipingNetworkSegment"/></CompositionProperty>'
            "</ClassExtension>",
            "Lines",
        )
    ]
)


def tanks_with_line(line: bool) -> EngineeringModel:
    from pydexpi.pydexpi_classes.pydexpi_classes import PipingNetworkSegment

    first, second = Nozzle(id="N1"), Nozzle(id="N2")
    tank = Tank(id="T1", tagName="T-1", nozzles=[first])
    other = Tank(id="T2", tagName="T-2", nozzles=[second])
    if line:
        segment = PipingNetworkSegment(id="S1", sourceItem=first, targetItem=second)
        LINES.set(tank, "Lines/Lines", [segment])
    return model_of(tank, other)


def test_a_segment_composed_through_an_extension_is_a_connection():
    """Extension properties connect nothing; a segment one composes connects as any."""
    from pydexpi.diff import id_diff

    connectivity = id_diff(tanks_with_line(False), tanks_with_line(True)).connectivity
    assert connectivity is not None
    (edge,) = connectivity.added
    assert edge.segment.startswith("PipingNetworkSegment@")
    assert edge.source.startswith("Nozzle@") and edge.target.startswith("Nozzle@")


def test_the_query_index_finds_what_an_extension_composes():
    from pydexpi.query import QueryEngine

    engine = QueryEngine(tanks_with_line(True))
    (segment,) = engine.find_all(type="PipingNetworkSegment")
    assert engine.index.parent_of(segment).id == "T1"


# -- a composition is a tree (S2): a cycle is refused where it is made, and found otherwise -------

HOLDERS = SchemaRegistry(
    [
        tiny_profile(
            '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Nozzle">'
            '<CompositionProperty name="Spares" lower="0" isOrdered="false">'
            '<ClassReference type="Plant/ProcessEquipment.Tank"/></CompositionProperty>'
            "</ClassExtension>",
            "Holders",
        )
    ]
)


def test_set_refuses_a_composition_of_the_owner_or_above_it():
    nozzle = Nozzle(id="N1")
    tank = Tank(id="T1", nozzles=[nozzle])
    with pytest.raises(ProfileError, match="Tank T1 composes N1 already"):
        HOLDERS.set(nozzle, "Holders/Spares", [tank])
    assert extension_values(nozzle) == {}


def cyclic_model() -> EngineeringModel:
    """A nozzle composing a tank through an extension, the tank composing the nozzle through a
    standard field assigned afterwards: a cycle the registry never saw."""
    nozzle, spare = Nozzle(id="N1"), Tank(id="T2")
    HOLDERS.set(nozzle, "Holders/Spares", [spare])
    tank = Tank(id="T1", nozzles=[nozzle])
    spare.nozzles = [nozzle]
    return model_of(tank)


def test_a_cycle_made_behind_the_registry_is_found_and_never_hangs():
    from pydexpi.diff import id_diff
    from pydexpi.hashing import canonical_json_hash
    from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

    model = cyclic_model()
    messages = [issue.message for issue in validate(model, schema_registry=HOLDERS).profile]
    assert any("composes itself" in message for message in messages)
    assert {o.id for o in get_all_instances_in_model(model)} >= {"T1", "N1", "T2"}
    for write in (
        lambda m: id_diff(m, cyclic_model()),
        JsonSerializer().export_to_string,
        canonical_json_hash,
        lambda m: yaml_notation.dump_yaml(m, schema_registry=HOLDERS),
    ):
        with pytest.raises(ProfileError):
            write(model)


def test_extension_values_go_to_the_object_they_are_written_in_whatever_its_id():
    """S6 of the review: two objects sharing an id each keep their own extension values."""
    from pydexpi.loaders.public import load_json_with_report

    part = {**TestReading.PART, "id": "T1"}  # the first tank's id
    part["extensions"] = {name("Part.Label"): "flange"}
    text = document_with(
        {
            "T2": {name("E.Parts"): [part]},
            "T1": {name("E.Grade"): {"__enum__": name("Grade"), "name": "A"}},
        }
    )
    report = load_json_with_report(text, strict=False, schema_registry=REGISTRY)
    first, second = report.model.conceptualModel.taggedPlantItems
    (read_part,) = REGISTRY.get(second, "Four/Parts")
    assert REGISTRY.get(read_part, "Four/Label") == "flange"
    assert REGISTRY.get(first, "Four/Grade") == REGISTRY.literal("Four/Grade.A")
    assert not any("does not apply" in entry.message for entry in report.errors)
    assert any("has the id of 1 other object" in entry.message for entry in report.errors)


# -- the lossy DEXPI XML export after stage 4 (R7) ------------------------------------------------

EXTRA = SchemaRegistry(
    [
        tiny_profile(
            '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
            '<CompositionProperty name="ExtraNozzles" lower="0" isOrdered="false">'
            '<ClassReference type="Plant/ProcessEquipment.Nozzle"/></CompositionProperty>'
            "</ClassExtension>",
            "Extra",
        )
    ]
)


def segment_to_extension_nozzle() -> EngineeringModel:
    from pydexpi.pydexpi_classes.pydexpi_classes import PipingNetworkSegment, PipingNetworkSystem

    kept, extra = Nozzle(id="N1"), Nozzle(id="NX")
    tank = Tank(id="T1", tagName="T-1", nozzles=[kept])
    EXTRA.set(tank, "Extra/ExtraNozzles", [extra])
    segment = PipingNetworkSegment(id="S1", sourceItem=kept, targetItem=extra)
    return EngineeringModel(
        id="M1",
        conceptualModel=PlantModel(
            id="PM1",
            taggedPlantItems=[tank],
            pipingNetworkSystems=[PipingNetworkSystem(id="PNS1", segments=[segment])],
        ),
    )


def test_a_lossy_export_leaves_out_what_only_an_extension_composes_and_says_so():
    from pydexpi.loaders import DexpiXmlSerializer
    from pydexpi.loaders.public import load_xml_with_report

    model = segment_to_extension_nozzle()
    export = DexpiXmlSerializer().export_lossy(model)
    assert [str(o) for o in export.report.omitted_objects] == ["Nozzle NX"]
    assert [str(r) for r in export.report.omitted_references] == [
        "PipingNetworkSegment S1.TargetItem -> NX"
    ]
    assert 'id="NX"' not in export.text and "#NX" not in export.text
    reread = load_xml_with_report(export.text)
    assert not [e for e in reread.errors if e.level.name in ("ERROR", "CRITICAL")]
    segment = reread.model.conceptualModel.pipingNetworkSystems[0].segments[0]
    assert (segment.sourceItem.id, segment.targetItem) == ("N1", None)
    # The model is unchanged.
    assert model.conceptualModel.pipingNetworkSystems[0].segments[0].targetItem.id == "NX"


def test_a_profile_object_only_an_extension_composes_does_not_refuse_the_export():
    from pydexpi.loaders import DexpiXmlSerializer

    tank = Tank(id="T1")
    REGISTRY.set(tank, "Four/Parts", [REGISTRY.create("Four/Part", id="P1")])
    export = DexpiXmlSerializer().export_lossy(model_of(tank))
    assert [o.object_id for o in export.report.omitted_objects] == ["P1"]
    assert export.report.class_downgrades == ()


# -- what still refuses (R5) -----------------------------------------------------------------------


def test_combining_models_refuses_extension_values_their_roots_hold():
    from pydexpi.profiles import ProfileInformationError
    from pydexpi.toolkits.model_toolkit import (
        combine_engineering_models,
        import_model_contents_into_model,
    )

    source = model_of(Tank(id="T1"))
    holder = Tank(id="T9")
    REGISTRY.set(holder, "Four/Grade", "A")
    source.conceptualModel.taggedPlantItems.append(holder)  # an item keeps its own: fine
    combine_engineering_models([source])
    roots = SchemaRegistry(
        [
            tiny_profile(
                '<ClassExtension name="R" baseType="Plant/PlantModel">'
                '<DataProperty name="Site" lower="0" upper="1" isOrdered="false" '
                'isUnique="false"><DataTypeReference type="Builtin/String"/></DataProperty>'
                "</ClassExtension>",
                "Root",
            )
        ]
    )
    roots.set(source.conceptualModel, "Root/Site", "Delft")
    with pytest.raises(ProfileInformationError, match="PlantModel PM1: extension value"):
        combine_engineering_models([source])
    target = model_of()
    with pytest.raises(ProfileInformationError, match="PlantModel PM1: extension value"):
        import_model_contents_into_model(target, [source])
    assert target.conceptualModel.taggedPlantItems == []


def test_a_shared_object_is_reported_once_standard_or_profile():
    """R8: an object two owners compose is reported, by the standard rule where no extension is
    involved and by the profile's checks where one is -- also when an owner only sits below an
    extension composition -- never by neither, never by both."""
    from pydexpi.pydexpi_classes.pydexpi_classes import PipingNode

    def report(below_extension: bool):
        shared = PipingNode(id="PN")
        first = Nozzle(id="N1", nodes=[shared])
        second = Nozzle(id="N2", nodes=[shared])
        tank = Tank(id="T1", nozzles=[second])
        if below_extension:
            EXTRA.set(tank, "Extra/ExtraNozzles", [first])
            other = Tank(id="T2")
        else:
            other = Tank(id="T2", nozzles=[first])
        return validate(model_of(tank, other), schema_registry=EXTRA)

    standard = report(below_extension=False)
    assert [i.affected_component_ids for i in standard.standard] == [["PN"]]
    assert standard.profile == []
    extension = report(below_extension=True)
    assert extension.standard == []
    assert [i.object_id for i in extension.profile] == ["PN"]
    assert not extension.passed
