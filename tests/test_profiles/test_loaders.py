"""Reading profile instances through a schema registry passed to the JSON and YAML loaders: a
document names its profiles, and is read with, bound to and checked against those (R6, R8)."""

import json

import pytest

from pydexpi import load_json_string, load_model
from pydexpi.loaders import DexpiXmlSerializer, JsonSerializer
from pydexpi.loaders.public import load_json_with_report
from pydexpi.loaders.yaml_notation import YamlNotationError, load_yaml, load_yaml_file
from pydexpi.profiles import (
    ProfileInformationError,
    SchemaRegistry,
    extension_values,
    is_profile_class,
)
from pydexpi.pydexpi_classes._base import extension_container
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel, PlantModel, Tank
from pydexpi.toolkits.model_toolkit import combine_engineering_models
from pydexpi.validation import validate, validate_objects
from tests.test_profiles.helpers import (
    EXAMPLE,
    EXAMPLE_URI,
    OTHER,
    data_property,
    example_registry,
    tiny_profile,
)

METER_URI = f"{EXAMPLE_URI}#Profile.FlowMeter"
GAUGES = SchemaRegistry(
    [
        tiny_profile(
            '<ConcreteClass name="Gauge" superTypes="Plant/Instrumentation.FlowDetector">'
            f"{data_property('Serial', lower=1)}</ConcreteClass>"
            '<AbstractClass name="Meter" superTypes="Plant/Instrumentation.FlowDetector"/>'
            '<ConcreteClass name="Turbine" superTypes="/Meter"/>',
            "Gauges",
        )
    ]
)
GAUGES_URI = GAUGES.profiles[0].uri


def document(*measuring_systems: dict, profiles: tuple[str, ...] = (EXAMPLE_URI,)) -> dict:
    named = {"profiles": list(profiles)} if profiles else {}
    return {
        **named,
        "uri": EngineeringModel.uri,
        "id": "M1",
        "composition": {
            "conceptualModel": {
                "uri": PlantModel.uri,
                "id": "PM1",
                "composition": {
                    "measuringSystems": list(measuring_systems),
                    "taggedPlantItems": [
                        {"uri": Tank.uri, "id": "T1", "data": {"tagName": "T-101"}}
                    ],
                },
            }
        },
    }


def messages(serializer: JsonSerializer) -> list[tuple[str, str]]:
    return [(e.level.name, e.message) for e in serializer.get_loading_errors()]


class TestJson:
    def test_a_profile_class_is_resolved_by_its_qualified_name(self):
        registry = example_registry()
        serializer = JsonSerializer(schema_registry=registry)
        model = serializer.load_from_string(json.dumps(document({"uri": METER_URI, "id": "FM1"})))
        assert type(model.conceptualModel.measuringSystems[0]) is registry.profile_class(
            "Example/FlowMeter"
        )
        # Nothing wrong, and since stage 4 nothing that applies goes unevaluated.
        assert messages(serializer) == []

    @staticmethod
    def unnamed_document(profiles: tuple[str, ...] = ()) -> dict:
        """A document writing a profile class and an extension value, naming *profiles*."""
        data = document({"uri": METER_URI, "id": "FM1"}, profiles=profiles)
        tank = data["composition"]["conceptualModel"]["composition"]["taggedPlantItems"][0]
        tank["extensions"] = {f"{EXAMPLE_URI}#Profile.ProcessEquipmentExtension.DesignCode": "X"}
        return data

    @pytest.mark.parametrize("profiles", [None, []], ids=["no header", "empty header"])
    @pytest.mark.parametrize("registry", [None, example_registry()], ids=["alone", "registry"])
    def test_a_strict_load_refuses_what_no_named_profile_reads(self, profiles, registry):
        """Must fix 1 of the review of #82: the header deleted, the profile content is not
        dropped silently."""
        data = self.unnamed_document()
        if profiles is not None:
            data = {"profiles": profiles, **data}
        serializer = JsonSerializer(schema_registry=registry)
        assert serializer.dict_to_model(data) is None
        found = messages(serializer)
        assert found[0][1].startswith(
            f'Object FM1 names no DEXPI class: its "uri" is "{METER_URI}", which is not the '
            f"URI of a pyDEXPI class, nor the qualified name of a class of a profile the "
            f'document names in its "profiles"'
        )
        assert any(m.startswith('Object T1 has an "extensions" block') for _, m in found)
        assert found[-1] == (
            "CRITICAL",
            (
                "Not loaded: the document writes extension values or classes of DEXPI profiles, "
                'and names no profile in its "profiles" to read them with.'
            ),
        )
        with pytest.raises(ValueError, match=r'Loading failed: .* has an "extensions" block'):
            load_json_string(json.dumps(data), schema_registry=registry)

    def test_a_lenient_load_without_the_profile_named_keeps_the_errors(self):
        serializer = JsonSerializer(schema_registry=example_registry(), strict=False)
        model = serializer.dict_to_model(self.unnamed_document())
        assert model.conceptualModel.measuringSystems == []
        assert extension_container(model.conceptualModel.taggedPlantItems[0]) is None
        assert {level for level, _ in messages(serializer)} == {"ERROR", "WARNING"}

    def test_the_binding_comes_from_the_document(self):
        """R8 (#81's revisit point): a document naming a profile is bound to it, even where it
        holds no extension value; one naming none is not, whatever registry reads it."""
        registry = example_registry()
        plain = JsonSerializer().dict_to_model(document(profiles=()))
        unnamed = JsonSerializer(schema_registry=registry).dict_to_model(document(profiles=()))
        assert unnamed == plain and extension_container(unnamed) is None
        bound = JsonSerializer(schema_registry=registry).dict_to_model(document())
        assert dict(extension_values(bound)) == {}
        assert extension_values(bound).profiles == frozenset({EXAMPLE_URI})
        assert bound != plain
        assert json.loads(JsonSerializer().export_to_string(bound))["profiles"] == [EXAMPLE_URI]

    def test_only_the_profiles_the_document_names_apply(self):
        """A registry also holding Gauges and a profile requiring a tank code reads a document
        naming Example alone: Gauges' classes are not resolved, nor do the others' constraints
        apply to it."""
        coded = tiny_profile(
            '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
            f"{data_property('Code', lower=1)}</ClassExtension>",
            "Coded",
        )
        registry = SchemaRegistry([EXAMPLE, coded]).extended(GAUGES.profiles[0].source)
        gauge = {"uri": f"{GAUGES_URI}#Gauge", "id": "G1"}
        serializer = JsonSerializer(schema_registry=registry)
        model = serializer.dict_to_model(document(gauge))
        assert model.conceptualModel.measuringSystems == []
        assert not any("Code" in message for _, message in messages(serializer))
        assert extension_values(model).profiles == frozenset({EXAMPLE_URI})

    @pytest.mark.parametrize(
        ("registry", "message"),
        [
            (None, "no schema registry is given to read them with"),
            (SchemaRegistry([OTHER]), f"names the profile {EXAMPLE_URI}, which is not loaded"),
        ],
    )
    def test_a_document_naming_a_profile_not_loaded_is_refused(self, registry, message):
        serializer = JsonSerializer(schema_registry=registry)
        assert serializer.dict_to_model(document()) is None
        ((level, text),) = messages(serializer)
        assert level == "CRITICAL" and message in text and "nothing is fetched" in text

    def test_profiles_that_are_no_list_of_uris_are_refused(self):
        serializer = JsonSerializer(schema_registry=example_registry())
        assert serializer.dict_to_model({**document(), "profiles": EXAMPLE_URI}) is None
        assert messages(serializer) == [
            (
                "CRITICAL",
                'Not loaded: its "profiles": a list of the versioned URIs of profiles is expected.',
            )
        ]

    def test_a_profile_importing_another_needs_both_named(self):
        base = b'<Model name="Base" uri="https://example.org/Base/1"><Import prefix="Plant" source="https://data.dexpi.org/models/2.0.1/Plant.xml"/><ConcreteClass name="B" superTypes="Plant/Instrumentation.FlowDetector"/></Model>'
        top = b'<Model name="Top" uri="https://example.org/Top/1"><Import prefix="Base" source="https://example.org/Base/1"/><ConcreteClass name="T" superTypes="Base/B"/></Model>'
        registry = SchemaRegistry([base, top])
        meter = {"uri": "https://example.org/Top/1#T", "id": "T1"}
        serializer = JsonSerializer(schema_registry=registry)
        assert (
            serializer.dict_to_model(document(meter, profiles=("https://example.org/Top/1",)))
            is None
        )
        assert "which imports https://example.org/Base/1" in messages(serializer)[0][1]
        named = document(
            meter, profiles=("https://example.org/Top/1", "https://example.org/Base/1")
        )
        model = JsonSerializer(schema_registry=registry).dict_to_model(named)
        assert is_profile_class(type(model.conceptualModel.measuringSystems[0]))

    def test_a_value_that_does_not_fit_is_an_error_where_it_is_written(self):
        meter = {
            "uri": METER_URI,
            "id": "FM1",
            "extensions": {f"{METER_URI}.MeasuringPrinciple": 42},
        }
        serializer = JsonSerializer(schema_registry=example_registry())
        assert serializer.dict_to_model(document(meter)) is None
        entry = next(e for e in serializer.get_loading_errors() if e.level.name == "ERROR")
        assert "a str is expected, not 42" in entry.message
        assert entry.xpath.endswith(
            f"/measuringSystems/0/extensions/{EXAMPLE_URI.replace('/', '~1')}#Profile.FlowMeter.MeasuringPrinciple"
        )

    def test_a_document_is_bound_wherever_a_profile_constrains_it(self):
        """R8 beyond the root: the tank, which Example extends, and the flow meter, of a profile
        class, carry the profile context into whatever they are taken into."""
        registry = example_registry()
        model = JsonSerializer(schema_registry=registry).dict_to_model(
            document({"uri": METER_URI, "id": "FM1"})
        )
        plant = model.conceptualModel
        tank, meter = plant.taggedPlantItems[0], plant.measuringSystems[0]
        for obj in (model, tank, meter):
            assert extension_values(obj).profiles == frozenset({EXAMPLE_URI})
        assert extension_container(plant) is None  # nothing constrains it
        rewrapped = EngineeringModel(
            id="M2", conceptualModel=PlantModel(id="P2", taggedPlantItems=[tank])
        )
        combined = combine_engineering_models([model])
        assert extension_container(combined) is None  # a new root
        for operation in (
            lambda: validate(tank),
            lambda: validate_objects([tank]),
            lambda: validate(rewrapped),
            lambda: validate(combined),
        ):
            with pytest.raises(ProfileInformationError, match=f"1: profile context {EXAMPLE_URI}"):
                operation()
        assert validate(tank, schema_registry=registry).profile == []
        # The JSON written from either names the profile again.
        for written in (rewrapped, combined):
            text = JsonSerializer().export_to_string(written)
            assert json.loads(text)["profiles"] == [EXAMPLE_URI]

    def test_a_strict_load_with_a_profile_constraint_unmet_fails(self):
        gauge = {"uri": str(GAUGES.profile_class("Gauges/Gauge").uri), "id": "G1"}
        serializer = JsonSerializer(schema_registry=GAUGES)
        assert serializer.dict_to_model(document(gauge, profiles=(GAUGES_URI,))) is None
        assert (
            "ERROR",
            "Object G1 (Gauges/Gauge): Gauges/Gauge.Serial holds 0 value(s), at least 1 are required.",
        ) in messages(serializer)
        assert messages(serializer)[-1] == (
            "CRITICAL",
            "Not loaded: 1 profile constraint(s) are not met.",
        )
        text = json.dumps(document(gauge, profiles=(GAUGES_URI,)))
        with pytest.raises(ValueError, match="Not loaded: 1 profile constraint"):
            load_json_string(text, schema_registry=GAUGES)
        lenient = load_json_with_report(text, strict=False, schema_registry=GAUGES)
        assert any("Serial holds 0" in e.message for e in lenient.errors)

    def test_an_abstract_profile_class_is_never_built(self):
        meter = {"uri": str(GAUGES.profile_class("Gauges/Meter").uri), "id": "A1"}
        serializer = JsonSerializer(schema_registry=GAUGES, strict=False)
        model = serializer.dict_to_model(document(meter, profiles=(GAUGES_URI,)))
        assert model.conceptualModel.measuringSystems == []
        assert any("is abstract in its profile" in m for _, m in messages(serializer))

    def test_a_concrete_subclass_of_an_abstract_profile_class_is_built(self):
        turbine = GAUGES.profile_class("Gauges/Turbine")
        assert turbine(id="TB1").id == "TB1"
        assert GAUGES.create("Gauges/Turbine", id="TB2").id == "TB2"
        serializer = JsonSerializer(schema_registry=GAUGES)  # strict
        model = serializer.dict_to_model(
            document({"uri": str(turbine.uri), "id": "TB3"}, profiles=(GAUGES_URI,))
        )
        assert [(type(m), m.id) for m in model.conceptualModel.measuringSystems] == [
            (turbine, "TB3")
        ]
        assert messages(serializer) == []
        with pytest.raises(TypeError, match="is abstract in its profile"):
            GAUGES.profile_class("Gauges/Meter")(id="A1")

    def test_the_public_loaders_take_the_registry(self):
        text = json.dumps(document({"uri": METER_URI, "id": "FM1"}))
        registry = example_registry()
        for model in (
            load_json_string(text, schema_registry=registry),
            load_model(text, format="json", source_type="string", schema_registry=registry),
        ):
            assert is_profile_class(type(model.conceptualModel.measuringSystems[0]))
        # DEXPI XML reads profile instances since stage 5 (X1).
        written = DexpiXmlSerializer(schema_registry=registry).export_to_string(model)
        reread = load_model(written, format="xml", source_type="string", schema_registry=registry)
        assert is_profile_class(type(reread.conceptualModel.measuringSystems[0]))


YAML = f"""pydexpiYaml: 1
dexpiVersion: 2.0.1
profiles:
  PREFIX: {EXAMPLE_URI}
model:
  id: M1
  class: EngineeringModel
  conceptualModel:
    id: PM1
    class: PlantModel
    measuringSystems:
    - {{id: FM1, class: CLASS}}
"""


class TestYaml:
    @pytest.mark.parametrize("spelling", ["Ex/FlowMeter", "Ex/Profile.FlowMeter", METER_URI])
    def test_a_profile_class_in_each_spelling_read(self, spelling):
        text = YAML.replace("PREFIX", "Ex").replace("CLASS", spelling)
        model = load_yaml(text, schema_registry=example_registry()).model
        assert is_profile_class(type(model.conceptualModel.measuringSystems[0]))

    @pytest.mark.parametrize(
        ("registry", "text", "message"),
        [
            (
                None,
                YAML.replace("PREFIX", "Example").replace("CLASS", "Example/FlowMeter"),
                (
                    f"<model>:12: 'Example/FlowMeter' names a class or property of a profile, and its "
                    f"profiles are not loaded: the document names {EXAMPLE_URI} on line 3, and no "
                    f"schema registry is given"
                ),
            ),
            (
                SchemaRegistry([OTHER]),
                YAML.replace("PREFIX", "Example").replace("CLASS", "Example/FlowMeter"),
                (
                    f"<model>:12: 'Example/FlowMeter' names a class or property of a profile, and its "
                    f"profiles are not loaded: the document names {EXAMPLE_URI} on line 3, which "
                    f"the schema registry does not hold; nothing is fetched."
                ),
            ),
            (
                example_registry(),
                YAML.replace("PREFIX", "Example").replace("CLASS", "Example/FlowMetre"),
                (
                    "<model>:12: 'Example/FlowMetre' is no class of a loaded profile. Did you mean "
                    "'Example/FlowMeter'"
                ),
            ),
            (
                example_registry(),
                YAML.replace("profiles:\n  PREFIX: " + EXAMPLE_URI + "\n", "").replace(
                    "CLASS", "Example/FlowMeter"
                ),
                (
                    "<model>:10: 'Example/FlowMeter' names a class or property of a profile, and the "
                    "document names no profile (profiles: in its header)"
                ),
            ),
            (
                example_registry(),
                YAML.replace("PREFIX", "Example").replace("CLASS", "FlowMeter"),
                "<model>:12: 'FlowMeter' is no pyDEXPI class.",
            ),
            (
                example_registry(),
                YAML.replace("PREFIX", "Example").replace(
                    "CLASS", "Example/FlowMeter, Example/ConnectedInstrument: PIF1"
                ),
                (
                    "<model>:12: Example/Profile.NozzleExtension.ConnectedInstrument does not apply to "
                    "Example/Profile.FlowMeter: it is declared for Nozzle"
                ),
            ),
        ],
    )
    def test_what_the_profiles_do_not_allow_is_refused_with_its_line(self, registry, text, message):
        with pytest.raises(YamlNotationError) as raised:
            load_yaml(text, schema_registry=registry)
        assert str(raised.value).startswith(message)

    @pytest.mark.parametrize(
        ("header", "message"),
        [
            (
                "profiles: []\n",
                "<model>:3: profiles maps each prefix to a profile's versioned URI.",
            ),
            (
                f"profiles:\n  A: {EXAMPLE_URI}\n  B: {EXAMPLE_URI}\n",
                f"<model>:5: {EXAMPLE_URI} is named twice, as A too.",
            ),
            ("profiles:\n  A: [x]\n", "<model>:4: a profile is named <prefix>: <model uri>."),
            (
                f"profiles:\n  Core: {EXAMPLE_URI}\n",
                (
                    "<model>:4: 'Core' is no prefix of a profile: a name of letters, digits and _ "
                    "that is not one of DEXPI's own (Builtin, Core, Plant, Process)."
                ),
            ),
            (
                f"profiles:\n  b-x: {EXAMPLE_URI}\n",
                (
                    "<model>:4: 'b-x' is no prefix of a profile: a name of letters, digits and _ "
                    "that is not one of DEXPI's own (Builtin, Core, Plant, Process)."
                ),
            ),
        ],
    )
    def test_a_header_that_names_no_profile_properly_is_an_error(self, header, message):
        text = (
            "pydexpiYaml: 1\ndexpiVersion: 2.0.1\n"
            + header
            + "model: {id: M, class: EngineeringModel}\n"
        )
        with pytest.raises(YamlNotationError) as raised:
            load_yaml(text, schema_registry=example_registry())
        assert str(raised.value) == message

    def test_a_profile_named_and_never_used_must_still_be_loaded(self):
        text = YAML.replace("PREFIX", "Example").replace("CLASS", "FlowDetector")
        with pytest.raises(YamlNotationError, match="<model>:3: the file names profiles, and"):
            load_yaml(text)
        assert extension_values(load_yaml(text, schema_registry=example_registry()).model).profiles

    def test_an_extension_reference_is_read_by_id_and_a_dangling_one_refused(self):
        nozzle = (
            "    processInstrumentationFunctions:\n    - {id: PIF1, class: ProcessInstrumentationFunction}\n"
            "    taggedPlantItems:\n    - id: T1\n      class: Tank\n      nozzles:\n"
            "      - {id: N1, class: Nozzle, Example/ConnectedInstrument: PIF1}\n"
        )
        text = YAML.replace("PREFIX", "Example").replace("CLASS", "FlowDetector") + nozzle
        registry = example_registry()
        model = load_yaml(text, schema_registry=registry).model
        (function,) = model.conceptualModel.processInstrumentationFunctions
        nozzle_read = model.conceptualModel.taggedPlantItems[0].nozzles[0]
        assert registry.get(nozzle_read, "Example/ConnectedInstrument") is function
        with pytest.raises(YamlNotationError, match="no object of the document has the id 'PIF9'"):
            load_yaml(text.replace(": PIF1}", ": PIF9}"), schema_registry=registry)

    @pytest.mark.parametrize(
        ("spelling", "message"),
        [("Gauges/Gauge", "Serial holds 0 value"), ("Gauges/Meter", "is abstract in its profile")],
    )
    def test_a_strict_load_refuses_what_the_profile_does_not_allow(self, spelling, message):
        text = YAML.replace("PREFIX: " + EXAMPLE_URI, f"Gauges: {GAUGES_URI}")
        with pytest.raises(YamlNotationError, match=message):
            load_yaml(text.replace("CLASS", spelling), schema_registry=GAUGES)

    def test_load_yaml_file_passes_the_registry(self, tmp_path):
        path = tmp_path / "m.dexpi.yaml"
        path.write_text(
            YAML.replace("PREFIX", "Example").replace("CLASS", "Example/FlowMeter"),
            encoding="utf-8",
        )
        model = load_yaml_file(path, schema_registry=example_registry()).model
        assert is_profile_class(type(model.conceptualModel.measuringSystems[0]))
