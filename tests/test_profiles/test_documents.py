"""Profile instances in the YAML notation and JSON, round trip (ADR 0004, stage 3; #76).

The acceptance fixture is our own: `Pipework.xml`, a nominal diameter on nozzles and a flow meter
deriving from a DEXPI class, and `pipework.dexpi.yaml`, a model using both.
"""

import json
from datetime import datetime

import pytest

from pydexpi.hashing import model_digest
from pydexpi.loaders import JsonSerializer
from pydexpi.loaders.yaml_notation import (
    YamlNotationError,
    dump_yaml,
    load_yaml,
    load_yaml_file,
    save_yaml,
)
from pydexpi.profiles import ProfileInformationError, SchemaRegistry, extension_values
from pydexpi.pydexpi_classes.pydexpi_classes import LengthUnit, PhysicalQuantity, Tank, Undefined
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from pydexpi.validation import validate
from tests.fixtures import load_fixture
from tests.test_profiles.helpers import (
    EXAMPLE,
    EXAMPLE_URI,
    FIXTURES,
    data_property,
    example_model,
    example_registry,
    standard_model,
    tiny_profile,
)
from tests.test_profiles.test_guard import DIAGRAM_PROFILE

PIPEWORK = SchemaRegistry([FIXTURES / "Pipework.xml"])
PIPEWORK_URI = "https://example.org/dexpi/profiles/Pipework/1.0"
YAML_FIXTURE = FIXTURES / "pipework.dexpi.yaml"
TEXT = YAML_FIXTURE.read_text(encoding="utf-8")


def read(text: str = TEXT, registry: SchemaRegistry | None = PIPEWORK):
    return load_yaml(text, schema_registry=registry).model


class TestAcceptance:
    """#76: the fixture reads with the profile and is written back byte for byte; read without
    it, it is rejected with the line of the first extension."""

    def test_it_reads_with_the_profile_and_is_written_back_byte_for_byte(self, tmp_path):
        loaded = load_yaml_file(YAML_FIXTURE, schema_registry=PIPEWORK)
        assert [e.level.name for e in loaded.errors] == []
        model = loaded.model
        nozzle = model.conceptualModel.taggedPlantItems[0].nozzles[0]
        assert PIPEWORK.get(nozzle, "Pipework/NominalDiameter") == PhysicalQuantity(
            value=80.0, unit=LengthUnit.MILLIMETRE
        )
        meter = model.conceptualModel.measuringSystems[0]
        assert type(meter) is PIPEWORK.profile_class("Pipework/FlowMeter")
        assert PIPEWORK.get(meter, "Pipework/MeasuringPrinciple") == "Coriolis"
        assert dump_yaml(model, schema_registry=PIPEWORK).model == TEXT
        model_file, _ = save_yaml(model, tmp_path / "pipework", schema_registry=PIPEWORK)
        assert model_file.read_bytes() == YAML_FIXTURE.read_bytes()

    def test_read_without_the_profile_it_is_rejected_on_its_first_extension(self):
        with pytest.raises(YamlNotationError) as raised:
            load_yaml_file(YAML_FIXTURE)
        assert str(raised.value).startswith(
            f"{YAML_FIXTURE}:12: 'Pipework/Profile.FlowMeter' names a class or property of a "
            f"profile, and its profiles are not loaded: the document names {PIPEWORK_URI} on "
            f"line 3"
        )

    def test_json_round_trips_byte_for_byte_too(self):
        model = read()
        text = JsonSerializer().export_to_string(model)
        document = json.loads(text)
        assert document["profiles"] == [PIPEWORK_URI]
        assert (
            document["composition"]["conceptualModel"]["composition"]["measuringSystems"][0]["uri"]
            == f"{PIPEWORK_URI}#Profile.FlowMeter"
        )
        back = JsonSerializer(schema_registry=PIPEWORK).load_from_string(text)
        assert back.conceptualModel == model.conceptualModel
        assert JsonSerializer().export_to_string(back) == text
        # The JSON model, which the YAML respells, carries all of it.
        data = JsonSerializer().model_to_dict(model)
        again = JsonSerializer(schema_registry=PIPEWORK).dict_to_model(data)
        assert again == model and model_digest(again) == model_digest(model)
        assert dump_yaml(again, schema_registry=PIPEWORK).model == TEXT


class TestSpelling:
    def test_every_allowed_spelling_reads_and_the_full_one_is_written(self):
        """Full ``prefix/Package.Owner.Property``, short ``prefix/Property`` where it names one
        property of the class, and the qualified name all read; the full form is written."""
        full = "Pipework/Profile.NozzleExtension.NominalDiameter"
        for spelling in (
            "Pipework/NominalDiameter",
            f"{PIPEWORK_URI}#Profile.NozzleExtension.NominalDiameter",
        ):
            text = TEXT.replace(full, spelling).replace(
                "class: Pipework/Profile.FlowMeter", "class: Pipework/FlowMeter"
            )
            assert text != TEXT
            model = read(text)
            assert model == read()
            assert dump_yaml(model, schema_registry=PIPEWORK).model == TEXT

    def test_the_document_s_prefixes_read_it_and_the_registry_s_write_it(self):
        renamed = (
            TEXT.replace("class: Pipework/", "class: PW/")
            .replace(" Pipework/Profile", " PW/Profile")
            .replace("  Pipework: ", "  PW: ")
        )
        model = read(renamed)
        assert model == read()
        assert dump_yaml(model, schema_registry=PIPEWORK).model == TEXT
        ours = SchemaRegistry([(FIXTURES / "Pipework.xml", "PW")])
        assert dump_yaml(model, schema_registry=ours).model == renamed

    def test_a_property_given_twice_in_two_spellings_is_an_error(self):
        text = TEXT.replace(
            "{value: 80.0, unit: LengthUnit.MILLIMETRE}}",
            "{value: 80.0, unit: LengthUnit.MILLIMETRE}, Pipework/NominalDiameter: {value: 1.0, "
            "unit: LengthUnit.METRE}}",
        )
        with pytest.raises(YamlNotationError, match=r"<model>:23: .*is given twice"):
            read(text)

    def test_a_value_that_does_not_fit_the_property_fails_the_load(self):
        text = TEXT.replace("unit: LengthUnit.MILLIMETRE", "unit: PressureGaugeUnit.BAR")
        with pytest.raises(YamlNotationError, match="LengthUnit"):
            read(text)


class TestWriting:
    def test_every_kind_of_value_round_trips(self):
        registry = example_registry()
        model = example_model(registry)
        nozzle = model.conceptualModel.taggedPlantItems[0].nozzles[0]
        registry.set(nozzle, "Example/NominalDiameter", Undefined())
        documents = dump_yaml(model, schema_registry=registry)
        back = load_yaml(documents.model, documents.drawing, schema_registry=registry).model
        written, read = ({o.id: o for o in get_all_instances_in_model(m)} for m in (model, back))
        assert written.keys() == read.keys()
        for object_id, obj in written.items():  # each value, of its own type
            assert dict(extension_values(read[object_id])) == dict(extension_values(obj))
            assert type(read[object_id]) is type(obj)
        # Read back, the model is bound to Example: so is the model read again.
        assert extension_values(back).profiles == frozenset({EXAMPLE_URI})
        assert load_yaml(documents.model, documents.drawing, schema_registry=registry).model == back
        assert dump_yaml(back, schema_registry=registry) == documents
        data = JsonSerializer().model_to_dict(model)
        assert JsonSerializer(schema_registry=registry).dict_to_model(data) == back

    def test_a_datetime_value_round_trips_in_json(self):
        registry = example_registry()
        record = registry.create(
            "Example/InspectionRecord", {"Example/InspectionDate": datetime(2026, 12, 7)}, id="R1"
        )
        data = JsonSerializer().model_to_dict(record)
        back = JsonSerializer(schema_registry=registry).dict_to_model(data)
        assert registry.get(back, "Example/InspectionDate") == datetime(2026, 12, 7)

    def test_the_yaml_writer_needs_the_registry_of_a_profile_model(self):
        model = read()
        with pytest.raises(ProfileInformationError, match="pass the schema registry that holds"):
            dump_yaml(model)
        with pytest.raises(ProfileInformationError, match="pass the schema registry that holds"):
            dump_yaml(model, schema_registry=example_registry())

    def test_a_bound_model_without_values_names_its_profiles(self):
        bound = read(TEXT.split("    measuringSystems:")[0])
        assert extension_values(bound).profiles == frozenset({PIPEWORK_URI})
        written = dump_yaml(bound, schema_registry=PIPEWORK).model
        assert f"profiles:\n  Pipework: {PIPEWORK_URI}\n" in written
        assert dump_yaml(read(written), schema_registry=PIPEWORK).model == written


def test_an_extension_of_the_drawing_goes_to_the_drawing_file():
    """The model file's header names the profiles of both files."""
    registry = SchemaRegistry([DIAGRAM_PROFILE])
    model = load_fixture("drawn_document")
    registry.set(model.diagram, "Sheets/Title", "Sheet 1")
    documents = dump_yaml(model, schema_registry=registry)
    assert "profiles:\n  Sheets: https://example.org/Sheets/1\n" in documents.model
    assert "  Sheets/SheetExtension.Title: Sheet 1\n" in documents.drawing
    back = load_yaml(documents.model, documents.drawing, schema_registry=registry).model
    assert registry.get(back.diagram, "Sheets/Title") == "Sheet 1"
    assert dump_yaml(back, schema_registry=registry) == documents


class TestReviewOf82:
    """The findings of the independent review of #82."""

    def test_objects_sharing_an_id_keep_their_own_values(self):
        """Must fix 2: the writer pairs objects with their JSON by composition, never by id."""
        registry = example_registry()

        def model(first: str, second: str):
            plain = standard_model()
            tank = plain.conceptualModel.taggedPlantItems[0]
            twin = Tank(id="T1", tagName="T-102")  # the same id, invalid but written
            plain.conceptualModel.taggedPlantItems.append(twin)
            registry.set(tank, "Example/DesignCode", first)
            registry.set(twin, "Example/DesignCode", second)
            return plain

        tanks = JsonSerializer().model_to_dict(model("first", "second"))["composition"][
            "conceptualModel"
        ]["composition"]["taggedPlantItems"]
        code = f"{EXAMPLE_URI}#Profile.ProcessEquipmentExtension.DesignCode"
        assert [tank["extensions"][code] for tank in tanks] == ["first", "second"]
        assert model_digest(model("first", "second")) != model_digest(model("second", "first"))
        canonical = JsonSerializer(id_canonicalization=True).model_to_dict(model("a", "b"))
        assert canonical["profiles"] == [EXAMPLE_URI]

    @pytest.mark.parametrize(
        ("key", "message"),
        [
            (
                "Example/DesignCode",
                "Object T1: 'Example/DesignCode' is no qualified name, <model uri>#<path>.",
            ),
            (
                f"{EXAMPLE_URI}#Profile.ProcessEquipmentExtension.DesignCod",
                (
                    f"Object T1: '{EXAMPLE_URI}#Profile.ProcessEquipmentExtension.DesignCod' is no "
                    "extension property of Tank."
                ),
            ),
        ],
    )
    def test_json_names_an_extension_by_its_qualified_name_only(self, key, message):
        """Must fix 3: a prefix would mean what its reader calls a profile."""
        data = JsonSerializer().model_to_dict(standard_model())
        tank = data["composition"]["conceptualModel"]["composition"]["taggedPlantItems"][0]
        tank["extensions"] = {key: "EN 13445"}
        serializer = JsonSerializer(schema_registry=example_registry())
        assert serializer.dict_to_model({"profiles": [EXAMPLE_URI], **data}) is None
        assert serializer.get_loading_errors()[0].message.startswith(message)

    @pytest.mark.parametrize(
        ("value", "message"),
        [
            ({"__enum__": "NoSuchUnit", "name": "X"}, "is no member of a DEXPI enumeration"),
            (
                {"__enum__": "LengthUnit", "name": "LIGHTYEAR"},
                "is no member of a DEXPI enumeration",
            ),
            ({"uri": "https://pyDEXPI.org/schemas/pydexpi_2_0/Nope"}, "no value can be read"),
            ({"uri": PhysicalQuantity.uri, "data": {"value": "x"}}, "no value can be read"),
            ("not a quantity", "is expected, not 'not a quantity'"),
        ],
    )
    def test_a_value_that_reads_as_nothing_is_an_error(self, value, message):
        data = JsonSerializer().model_to_dict(standard_model())
        nozzle = data["composition"]["conceptualModel"]["composition"]["taggedPlantItems"][0][
            "composition"
        ]["nozzles"][0]
        nozzle["extensions"] = {f"{EXAMPLE_URI}#Profile.NozzleExtension.NominalDiameter": value}
        serializer = JsonSerializer(schema_registry=example_registry())
        assert serializer.dict_to_model({"profiles": [EXAMPLE_URI], **data}) is None
        assert message in serializer.get_loading_errors()[0].message

    def test_an_extensions_block_that_is_no_object_is_an_error(self):
        data = JsonSerializer().model_to_dict(standard_model())
        data["composition"]["conceptualModel"]["composition"]["taggedPlantItems"][0][
            "extensions"
        ] = ["EN 13445"]
        serializer = JsonSerializer(schema_registry=example_registry())
        assert serializer.dict_to_model({"profiles": [EXAMPLE_URI], **data}) is None
        assert serializer.get_loading_errors()[0].message == (
            'Object T1: its "extensions" is no JSON object.'
        )

    def test_a_class_deriving_from_another_profile_s_class_round_trips(self):
        """A profile class whose supertype is another profile's: the document names both."""
        derived = (
            b'<Model name="Derived" uri="https://example.org/Derived/1">'
            b'<Import prefix="Example" source="https://example.org/dexpi/profiles/Example/1.0"/>'
            b'<ConcreteClass name="Ultrasonic" superTypes="Example/Profile.FlowMeter"/></Model>'
        )
        registry = SchemaRegistry([EXAMPLE, derived])
        meter = registry.create(
            "Derived/Ultrasonic", {"Example/MeasuringPrinciple": "transit time"}, id="U1"
        )
        model = standard_model()
        model.conceptualModel.measuringSystems = [meter]
        text = JsonSerializer().export_to_string(model)
        assert json.loads(text)["profiles"] == ["https://example.org/Derived/1", EXAMPLE_URI]
        documents = dump_yaml(model, schema_registry=registry)
        back = load_yaml(documents.model, schema_registry=registry).model
        assert (
            registry.get(back.conceptualModel.measuringSystems[0], "Example/MeasuringPrinciple")
            == "transit time"
        )
        assert dump_yaml(back, schema_registry=registry) == documents

    def test_one_document_registry_per_load_and_a_bounded_cache(self):
        """Should fix 6: a YAML load reads its JSON through the document's own registry, and a
        registry keeps the registries of the last few documents only."""
        registry = SchemaRegistry([FIXTURES / "Pipework.xml"])
        for index in range(40):
            renamed = (
                TEXT.replace("class: Pipework/", f"class: P{index}/")
                .replace(" Pipework/Profile", f" P{index}/Profile")
                .replace("  Pipework: ", f"  P{index}: ")
            )
            assert load_yaml(renamed, schema_registry=registry).model == read()
        assert len(registry._documents) <= 16
        json_text = JsonSerializer().export_to_string(read())
        JsonSerializer(schema_registry=registry).load_from_string(json_text)
        JsonSerializer(schema_registry=registry).load_from_string(json_text)
        assert registry._for_document({PIPEWORK_URI: "Pipework"}) is registry


class TestValidationReadsTheDocument:
    """Should fix 5: validation with a registry checks the profiles the model's document names,
    as its load did, not every profile the registry holds."""

    CODED = tiny_profile(
        '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
        f"{data_property('Code', lower=1)}</ClassExtension>",
        "Coded",
    )

    def loaded(self, *profiles: str):
        registry = SchemaRegistry([EXAMPLE, self.CODED])
        data = JsonSerializer().model_to_dict(standard_model())
        if profiles:
            data = {"profiles": list(profiles), **data}
        model = JsonSerializer(schema_registry=registry, strict=False).dict_to_model(data)
        return registry, validate(model, schema_registry=registry)

    def test_a_document_naming_none_is_checked_against_none(self):
        _, report = self.loaded()
        assert report.profile == [] and report.unevaluated == ()

    def test_a_document_naming_some_is_checked_against_those(self):
        registry, report = self.loaded(EXAMPLE_URI)
        assert report.profile == [] and report.unevaluated == ()  # Example's, not Coded's Code
        coded_uri = registry.profiles[1].uri
        _, report = self.loaded(EXAMPLE_URI, coded_uri)
        assert [issue.message for issue in report.profile] == [
            "Coded/E.Code holds 0 value(s), at least 1 are required."
        ]
