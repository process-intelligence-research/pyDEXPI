"""The ids a conversion through a model leaves out: those its load made up (#54)."""

import json

import pytest

from pydexpi.loaders.conversion import document_ids, json_document_ids, made_up_ids
from pydexpi.loaders.json_serializer import JsonSerializer
from pydexpi.loaders.public import load_json_string
from pydexpi.loaders.xml_serializer import DexpiXmlSerializer
from pydexpi.profiles import SchemaRegistry
from pydexpi.pydexpi_classes.pydexpi_classes import (
    ActuatingSystem,
    EngineeringModel,
    GlobeValve,
    OperatedValveReference,
    PipingNetworkSegment,
    PipingNetworkSystem,
    PlantModel,
    Tank,
)
from pydexpi.toolkits.base_model_utils import is_generated_id
from tests.test_profiles.helpers import data_property


def _model() -> tuple[EngineeringModel, GlobeValve, Tank]:
    """A model built in code: every id generated; the valve is referred to, the tank not."""
    valve, tank = GlobeValve(), Tank()
    system = ActuatingSystem(operatedValveReference=OperatedValveReference(valve=valve))
    segment = PipingNetworkSegment(items=[valve])
    plant = PlantModel(
        id="PM1",
        pipingNetworkSystems=[PipingNetworkSystem(segments=[segment])],
        taggedPlantItems=[tank],
        actuatingSystems=[system],
    )
    return EngineeringModel(conceptualModel=plant), valve, tank


def test_an_id_is_made_up_when_generated_not_given_and_not_referred_to():
    model, valve, tank = _model()
    omitted = made_up_ids(model, source_ids={model.id})

    assert tank.id in omitted
    assert valve.id not in omitted  # an object referred to keeps its id
    assert "PM1" not in omitted  # not generated
    assert model.id not in omitted  # given by the source
    assert all(is_generated_id(item) for item in omitted)


def test_a_document_without_its_made_up_ids_reads_back_whole():
    model, valve, tank = _model()
    omitted = made_up_ids(model, source_ids=())
    text = JsonSerializer(omit_ids=omitted).export_to_string(model)

    assert tank.id not in text and valve.id in text
    read = load_json_string(text)
    system = read.conceptualModel.actuatingSystems[0]
    assert system.operatedValveReference.valve.id == valve.id
    segment = read.conceptualModel.pipingNetworkSystems[0].segments[0]
    assert system.operatedValveReference.valve is segment.items[0]


def test_without_omit_ids_every_id_is_written_as_before():
    model, valve, tank = _model()
    text = JsonSerializer().export_to_string(model)

    assert tank.id in text and valve.id in text


@pytest.mark.parametrize("serializer", [JsonSerializer, DexpiXmlSerializer])
def test_an_id_referred_to_is_not_omitted(serializer):
    """The document would refer to an id it does not hold, and not read back."""
    model, valve, _ = _model()

    with pytest.raises(ValueError, match="is referred to"):
        serializer(omit_ids={valve.id}).export_to_string(model)


@pytest.mark.parametrize("serializer", [JsonSerializer, DexpiXmlSerializer])
def test_omit_ids_excludes_the_canonical_form(serializer):
    with pytest.raises(ValueError, match="id_canonicalization"):
        serializer(id_canonicalization=True, omit_ids={"id_0"})


def test_json_document_ids_reads_every_object_id_at_any_depth():
    document = {
        "id": "M",
        "composition": {"a": {"id": "A", "composition": {"b": [{"id": "B"}, {"uri": "x"}]}}},
        "reference": {"r": "A"},
    }

    assert json_document_ids(json.dumps(document)) == {"M", "A", "B"}
    assert document_ids(json.dumps(document).encode(), xml=False) == {"M", "A", "B"}


def test_xml_document_ids_reads_dexpi_and_proteus_ids():
    xml = b'<Model><Object id="T1"><Object ID="P-1"/><Object/></Object></Model>'

    assert document_ids(xml, xml=True) == {"T1", "P-1"}


def test_a_model_with_profile_information_keeps_its_ids():
    """Its extension values are written by the ids of their objects."""
    profile = (
        '<Model name="P54" uri="https://example.org/P54/1">'
        '<Import prefix="Plant" source="https://data.dexpi.org/models/2.0.1/Plant.xml"/>'
        '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
        f"{data_property('Note')}</ClassExtension></Model>"
    ).encode()
    registry = SchemaRegistry([profile])
    model, _, tank = _model()
    registry.set(tank, "P54/Note", "a note")

    assert made_up_ids(model, source_ids=()) == frozenset()
    for serializer in (
        JsonSerializer(omit_ids={tank.id}),
        DexpiXmlSerializer(schema_registry=registry, omit_ids={tank.id}),
    ):
        with pytest.raises(ValueError, match="written with all its ids"):
            serializer.export_to_string(model)
