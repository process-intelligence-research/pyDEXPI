"""Every operation that cannot handle profile information yet refuses it (R5 of ADR 0004)."""

import hashlib
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import RootModel, TypeAdapter
from pydantic_core import to_json

from pydexpi.diff import PyDexpiDiffEngine, connectivity_diff, id_diff, id_equality
from pydexpi.exports import (
    export_graphml_bytes,
    export_llm_context_strings,
    export_tables,
    get_all_tables,
    get_neo4j_records,
)
from pydexpi.exports.svg_export import DrawDiagram
from pydexpi.hashing import canonical_json_equality, canonical_json_hash
from pydexpi.loaders import DexpiXmlSerializer, GraphLoader, JsonSerializer
from pydexpi.loaders.value_codec import encode_value
from pydexpi.loaders.yaml_notation import dump_yaml, save_yaml
from pydexpi.profiles import (
    ProfileExportError,
    ProfileInformationError,
    SchemaRegistry,
    profile_information,
)
from pydexpi.pydexpi_classes.pydexpi_classes import Nozzle, PlantModel, Tank, Undefined
from pydexpi.query import QueryEngine
from pydexpi.query.search import search_objects
from pydexpi.toolkits.base_model_utils import (
    extension_attributes,
    get_composition_attributes,
    get_data_attributes,
    get_reference_attributes,
)
from pydexpi.toolkits.model_summary import summarize_model
from pydexpi.toolkits.model_toolkit import get_instances_with_attribute
from pydexpi.validation import default_validator_factory, validate, validate_objects
from pydexpi.versioning import model_to_projection
from tests.fixtures import load_fixture
from tests.test_profiles.helpers import EXAMPLE_URI, example_registry, standard_model

DIAGRAM_PROFILE = (
    b'<Model name="Sheets" uri="https://example.org/Sheets/1">'
    b'<Import prefix="Core" source="https://data.dexpi.org/models/2.0.1/Core.xml"/>'
    b'<ClassExtension name="SheetExtension" baseType="Core/Diagram.Diagram">'
    b'<DataProperty name="Title" lower="0" upper="1" isOrdered="false" isUnique="false">'
    b'<DataTypeReference type="Builtin/String"/></DataProperty></ClassExtension></Model>'
)

#: Every operation that reads a whole model, and how it is called on one.
OPERATIONS: dict[str, Callable[[Any, Any], Any]] = {
    "a value record": lambda model, tmp: encode_value(model.conceptualModel),
    "YAML notation": lambda model, tmp: dump_yaml(model),
    "YAML save": lambda model, tmp: save_yaml(model, tmp / "model"),
    "projection": lambda model, tmp: model_to_projection(model),
    "graph": lambda model, tmp: GraphLoader().dexpi_to_graph(model),
    "GraphML": lambda model, tmp: export_graphml_bytes(model),
    "Neo4j": lambda model, tmp: get_neo4j_records(model),
    "LLM context": lambda model, tmp: export_llm_context_strings(model),
    "query": lambda model, tmp: QueryEngine(model).graph,
    "tables": lambda model, tmp: get_all_tables(model),
    "table files": lambda model, tmp: export_tables(model, str(tmp / "tables")),
    "validation": lambda model, tmp: default_validator_factory().validate(model),
    "module validation": lambda model, tmp: validate(model),
    "summary": lambda model, tmp: summarize_model(model),
    "Pydantic dump": lambda model, tmp: model.model_dump(),
    "Pydantic JSON dump": lambda model, tmp: model.model_dump_json(),
    "the JSON exporter": lambda model, tmp: JsonSerializer().serializer.serialize(model),
    "scoped validation": lambda model, tmp: validate_objects(
        [model.conceptualModel.taggedPlantItems[0]]
    ),
    "attribute search": lambda model, tmp: get_instances_with_attribute(model, "tagName"),
    "data attributes": lambda model, tmp: get_data_attributes(
        model.conceptualModel.taggedPlantItems[0]
    ),
}

#: The operations that include extensions since roadmap stage 4 (S6, option P2), and refuse no
#: more; `prototypes/stage4/acceptance` tests what they make of them.
HANDLING: dict[str, Callable[[Any, Any], Any]] = {
    "canonical hash": lambda model, tmp: canonical_json_hash(model),
    "canonical equality": lambda model, tmp: canonical_json_equality(model, model),
    "diff": lambda model, tmp: id_diff(model, model),
    "diff of objects": lambda model, tmp: PyDexpiDiffEngine(id_equality).diff_objects(
        model.conceptualModel, model.conceptualModel
    ),
    # Extension properties connect nothing; a segment one composes is indexed (S6).
    "connectivity diff": lambda model, tmp: connectivity_diff(model, model),
    # By id, tag and type, which no extension value is; what an extension composes is indexed.
    "query lookups": lambda model, tmp: QueryEngine(model).find_all(),
    "search": lambda model, tmp: search_objects(model, "T"),
}

#: Every route into Pydantic's serialization of the tank.
PYDANTIC_ROUTES: dict[str, Callable[[Any], Any]] = {
    "model_dump": lambda model: model.conceptualModel.model_dump(),
    "model_dump_json": lambda model: model.conceptualModel.model_dump_json(),
    "the object itself": lambda model: model.conceptualModel.taggedPlantItems[0].model_dump(),
    "a model it is nested in": lambda model: PlantModel(
        id="P", taggedPlantItems=model.conceptualModel.taggedPlantItems
    ).model_dump(mode="json"),
    "TypeAdapter": lambda model: TypeAdapter(list[Tank]).dump_json(
        model.conceptualModel.taggedPlantItems
    ),
    "to_json": lambda model: to_json(model.conceptualModel.taggedPlantItems[0]),
    "RootModel": lambda model: RootModel[list[Tank]](
        model.conceptualModel.taggedPlantItems
    ).model_dump(),
}
#: The routes through `model_dump` and `model_dump_json` of a pyDEXPI object, which refuse. The
#: others bypass them, as `PyDexpiBaseModel.model_dump` documents.
REFUSING_ROUTES = ["model_dump", "model_dump_json", "the object itself", "a model it is nested in"]

#: SHA-256 prefixes of each route's output for `standard_model`, taken on main before profiles.
PYDANTIC_OUTPUT_ON_MAIN = {
    "model_dump": "131ee43bab5407e3",
    "model_dump_json": "debd10cdc7213ff3",
    "the object itself": "5edad69dcfaef39d",
    "a model it is nested in": "c82f7515297d7d1b",
    "TypeAdapter": "fdeb12b05decfb03",
    "to_json": "318095f5da296d2f",
    "RootModel": "01e81f97ac99ad81",
}


def extended(model):
    """*model* with one extension value, on its tank."""
    example_registry().set(
        model.conceptualModel.taggedPlantItems[0], "Example/DesignCode", "EN 13445"
    )
    return model


@pytest.mark.parametrize("operation", OPERATIONS)
def test_an_operation_refuses_a_model_with_an_extension_value(operation, tmp_path):
    with pytest.raises(ProfileInformationError) as raised:
        OPERATIONS[operation](extended(standard_model()), tmp_path)
    assert (
        f"Tank T1: extension value {EXAMPLE_URI}#Profile.ProcessEquipmentExtension.DesignCode"
        in str(raised.value)
    )
    assert "cannot handle DEXPI profile information yet" in str(raised.value)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("route", REFUSING_ROUTES)
def test_pydantic_dumps_refuse_a_model_with_an_extension_value(route):
    with pytest.raises(ProfileInformationError, match="Tank T1: extension value"):
        PYDANTIC_ROUTES[route](extended(standard_model()))


@pytest.mark.parametrize("route", PYDANTIC_ROUTES)
def test_pydantic_serializes_a_standard_model_as_before(route):
    """A standard model serializes in a process with profiles exactly as without: the hashes
    are main's, before profile support existed."""
    example_registry().set(Tank(id="Elsewhere"), "Example/DesignCode", "EN 13445")
    output = PYDANTIC_ROUTES[route](standard_model())
    text = output if isinstance(output, (str, bytes)) else repr(output)
    data = text.encode() if isinstance(text, str) else text
    assert hashlib.sha256(data).hexdigest()[:16] == PYDANTIC_OUTPUT_ON_MAIN[route]


@pytest.mark.parametrize("operation", HANDLING)
def test_an_operation_that_handles_extensions_takes_a_model_with_one(operation, tmp_path):
    HANDLING[operation](extended(standard_model()), tmp_path)


def test_the_standard_only_helpers_read_standard_fields_when_asked():
    model = extended(standard_model())
    tank = model.conceptualModel.taggedPlantItems[0]
    assert get_data_attributes(tank, standard_fields_only=True)["tagName"] == "T-101"
    assert [
        n.id for n in get_composition_attributes(tank, standard_fields_only=True)["nozzles"]
    ] == ["N1"]
    assert get_reference_attributes(tank, standard_fields_only=True)["plantArea"] is None
    assert get_instances_with_attribute(model, "tagName", standard_fields_only=True) == [tank]


def test_extension_attributes_is_the_separate_channel():
    tank = extended(standard_model()).conceptualModel.taggedPlantItems[0]
    design_code = f"{EXAMPLE_URI}#Profile.ProcessEquipmentExtension.DesignCode"
    assert extension_attributes(tank, "data") == {design_code: "EN 13445"}
    assert extension_attributes(tank, "composition") == {}
    assert extension_attributes(Tank(id="T2"), "data") == {}


@pytest.mark.parametrize("operation", ["the JSON exporter", "graph", "tables", "projection"])
def test_an_operation_refuses_an_object_of_a_profile_class(operation, tmp_path):
    model = standard_model()
    model.conceptualModel.measuringSystems = [
        example_registry().create("Example/FlowMeter", id="FM1")
    ]
    with pytest.raises(
        ProfileInformationError, match=f"FM1: profile class {EXAMPLE_URI}#Profile.FlowMeter"
    ):
        OPERATIONS[operation](model, tmp_path)


@pytest.mark.parametrize("operation", {**OPERATIONS, **HANDLING})
def test_a_standard_model_passes_in_a_process_with_profiles(operation, tmp_path):
    """The guards walk once profile information exists, and find nothing in a standard model."""
    example_registry().set(Tank(id="Elsewhere"), "Example/DesignCode", "EN 13445")
    {**OPERATIONS, **HANDLING}[operation](standard_model(), tmp_path)


def test_the_xml_export_refuses_by_default(tmp_path):
    model = extended(standard_model())
    with pytest.raises(ProfileExportError, match=r"DexpiXmlSerializer\.export_lossy writes it"):
        DexpiXmlSerializer().save(model, tmp_path, "model")
    assert list(tmp_path.iterdir()) == []


def test_the_drawing_refuses_a_diagram_with_an_extension_value():
    model = load_fixture("drawn_document")
    DrawDiagram(model.diagram)
    SchemaRegistry([DIAGRAM_PROFILE]).set(model.diagram, "Sheets/Title", "Sheet 1")
    with pytest.raises(ProfileInformationError, match="The SVG export"):
        DrawDiagram(model.diagram)


def test_what_a_model_holds_is_listed_in_document_order():
    registry = example_registry()
    model = standard_model()
    tank = model.conceptualModel.taggedPlantItems[0]
    registry.set(tank.nozzles[0], "Example/NominalDiameter", None)
    assert profile_information(model) == []
    registry.set(tank.nozzles[0], "Example/NominalDiameter", Undefined())
    registry.set(tank, "Example/DesignCode", "EN 13445")
    registry._bind(model)
    assert [
        (issue.object_id, " ".join(issue.message.split()[:2]))
        for issue in profile_information(model)
    ] == [
        ("M1", "profile context"),
        ("T1", "profile context"),
        ("T1", "extension value"),
        ("N1", "profile context"),
        ("N1", "extension value"),
    ]
    assert profile_information("anything else", None) == []


def test_the_message_lists_the_first_few_and_counts_the_rest():
    registry = example_registry()
    model = standard_model()
    nozzles = model.conceptualModel.taggedPlantItems[0].nozzles
    nozzles.extend(Nozzle(id=f"N{index}") for index in range(2, 9))
    for nozzle in nozzles:
        registry.set(nozzle, "Example/NominalDiameter", Undefined())
    with pytest.raises(ProfileInformationError, match=r"\.\.\. and 3 more") as raised:
        DexpiXmlSerializer().export_to_string(model)
    assert len(raised.value.issues) == 8
    assert raised.value.operation == "The DEXPI XML export"
    with pytest.raises(ProfileInformationError) as raised:  # refused at the first nozzle
        JsonSerializer().serializer.serialize(model)
    assert raised.value.operation == "The export"
    assert [issue.object_id for issue in raised.value.issues] == ["N1"]


#: Each getter of standard fields, and an Example property of its category on a tank.
GETTERS = {
    "composition": (get_composition_attributes, "Example/InspectionRecords"),
    "reference": (get_reference_attributes, None),
    "data": (get_data_attributes, "Example/DesignCode"),
}


@pytest.mark.parametrize("category", GETTERS)
def test_a_getter_refuses_only_an_extension_value_of_its_category(category):
    """S6, P2: what a getter returns is incomplete only where the object holds an extension
    value of its category; a profile context or a value of another category alone is no
    reason to refuse."""
    registry = example_registry()
    getter, _ = GETTERS[category]
    tank = Tank(id="T1")
    registry._bind(tank)  # read from a document naming Example: bound, no value
    assert getter(tank) == getter(tank, standard_fields_only=True)
    for other, (_, name) in GETTERS.items():
        if other != category and name is not None:
            registry.set(tank, name, extension_value(registry, other))
    assert getter(tank) == getter(tank, standard_fields_only=True)
    name = GETTERS[category][1]
    holder = tank
    if name is None:  # Example's reference is a nozzle's
        holder = Nozzle(id="N1")
        name = "Example/ConnectedInstrument"
    registry.set(holder, name, extension_value(registry, category))
    with pytest.raises(ProfileInformationError, match=f"get_{category}_attributes cannot"):
        getter(holder)
    assert getter(holder, standard_fields_only=True) is not None


def extension_value(registry, category):
    from datetime import datetime

    from pydexpi.pydexpi_classes.pydexpi_classes import ProcessInstrumentationFunction

    if category == "composition":
        record = registry.create(
            "Example/InspectionRecord", {"Example/InspectionDate": datetime(2026, 1, 1)}, id="R1"
        )
        return [record]
    if category == "reference":
        return ProcessInstrumentationFunction(id="F1")
    return "EN 13445"
