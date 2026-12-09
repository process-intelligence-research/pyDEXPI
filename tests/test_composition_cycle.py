"""A composition is a tree: a model whose standard compositions form a cycle is refused by the
operations that walk compositions recursively, in one ValueError, never by recursing until
RecursionError (#84)."""

import pytest

from pydexpi.diff import id_diff
from pydexpi.hashing import canonical_json_equality, canonical_json_hash, model_digest
from pydexpi.loaders import DexpiXmlSerializer, JsonSerializer
from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel, ProcessModel, ProcessStep
from pydexpi.validation import validate


def cyclic() -> EngineeringModel:
    """Process step A composes B, which composes A."""
    first = ProcessStep(id="A", identifier="A")
    second = ProcessStep(id="B", identifier="B", subProcessSteps=[first])
    first.subProcessSteps = [second]
    return EngineeringModel(id="M", conceptualModel=ProcessModel(id="PM", processSteps=[first]))


OPERATIONS = {
    "JSON": lambda m: JsonSerializer().export_to_string(m),
    "model_to_dict": lambda m: JsonSerializer().model_to_dict(m),
    "DEXPI XML": lambda m: DexpiXmlSerializer().export_to_string(m),
    "model_digest": model_digest,
    "canonical hash": canonical_json_hash,
    "canonical equality": lambda m: canonical_json_equality(m, m),
    "diff": lambda m: id_diff(m, cyclic()),
}


@pytest.mark.parametrize("operation", OPERATIONS)
def test_an_operation_refuses_a_composition_cycle(operation):
    with pytest.raises(ValueError, match=r"ProcessStep '[AB]' composes itself"):
        OPERATIONS[operation](cyclic())


def test_the_yaml_notation_refuses_a_composition_cycle():
    yaml_notation = pytest.importorskip("pydexpi.loaders.yaml_notation")
    with pytest.raises(ValueError, match="composes itself"):
        yaml_notation.dump_yaml(cyclic())


def test_validation_reports_the_cycle():
    rules = {issue.applied_rule_id for issue in validate(cyclic())}
    assert "pydexpi_model_composition_tree_unique" in rules


def test_an_object_composed_twice_is_no_cycle_and_is_written_as_before():
    """Shared, not cyclic: written twice, as the exporter always did."""
    shared = ProcessStep(id="S", identifier="S")
    model = EngineeringModel(
        id="M",
        conceptualModel=ProcessModel(
            id="PM",
            processSteps=[
                ProcessStep(id="A", identifier="A", subProcessSteps=[shared]),
                ProcessStep(id="B", identifier="B", subProcessSteps=[shared]),
            ],
        ),
    )
    assert JsonSerializer().export_to_string(model).count('"id": "S"') == 2


def test_the_error_names_the_cycle():
    with pytest.raises(ValueError, match=r"\(A -> B -> A\).*validate\(\) reports it"):
        JsonSerializer().export_to_string(cyclic())


def test_the_drawing_refuses_a_cycle_of_representation_groups():
    from pydexpi.exports.svg_export import DrawDiagram
    from pydexpi.pydexpi_classes.pydexpi_classes import (
        Color,
        Diagram,
        PlantModel,
        RepresentationGroup,
        Tank,
    )

    tank = Tank(id="T1")
    first = RepresentationGroup(id="G1", represents=tank)
    second = RepresentationGroup(id="G2", represents=tank, groups=[first])
    first.groups = [second]
    plant = PlantModel(id="PM", taggedPlantItems=[tank])
    diagram = Diagram(
        id="D",
        name="D",
        groups=[first],
        minX=0,
        minY=0,
        maxX=10,
        maxY=10,
        represents=plant,
        backgroundColor=Color(r=1.0, g=1.0, b=1.0),
    )
    with pytest.raises(
        ValueError, match=r"RepresentationGroup 'G1' composes itself \(D -> G1 -> G2 -> G1\)"
    ):
        DrawDiagram(diagram).draw_svg()


def test_an_override_of_serialize_still_sees_every_object():
    from pydexpi.loaders.tree_ref_base.exporter import TreeReferenceExporter

    seen = []

    class Recording(TreeReferenceExporter):
        def serialize(self, obj):
            seen.append(getattr(obj, "id", None))
            return super().serialize(obj)

    writer = JsonSerializer()
    recording = Recording(False, writer.serializer_element_factory)
    model = EngineeringModel(
        id="M",
        conceptualModel=ProcessModel(id="PM", processSteps=[ProcessStep(id="A", identifier="A")]),
    )
    recording.serialize(model)
    assert seen[:3] == ["M", "PM", "A"]


def test_a_standard_cycle_inside_an_extension_composition_is_refused_by_the_diff():
    """The case `refuse_composition_cycle` leaves to the diff's own walk: a cycle of standard
    compositions below an extension composition of a DEXPI profile."""
    from pydexpi.profiles import SchemaRegistry
    from pydexpi.pydexpi_classes.pydexpi_classes import Nozzle, PlantModel, Tank
    from tests.test_profiles.helpers import tiny_profile

    registry = SchemaRegistry(
        [
            tiny_profile(
                '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Nozzle">'
                '<CompositionProperty name="Steps" lower="0" isOrdered="false">'
                '<ClassReference type="Process/Process.ProcessStep"/></CompositionProperty>'
                "</ClassExtension>",
                "Cyc",
            ).replace(
                b'<Import prefix="Plant"',
                b'<Import prefix="Process" source="https://data.dexpi.org/models/2.0.1/Process.xml"/>'
                b'<Import prefix="Plant"',
            )
        ]
    )

    def model():
        first = ProcessStep(id="A", identifier="A")
        second = ProcessStep(id="B", identifier="B", subProcessSteps=[first])
        nozzle = Nozzle(id="N1")
        registry.set(nozzle, "Cyc/Steps", [first])
        first.subProcessSteps = [second]
        tank = Tank(id="T1", nozzles=[nozzle])
        return EngineeringModel(
            id="M", conceptualModel=PlantModel(id="PM", taggedPlantItems=[tank])
        )

    with pytest.raises(ValueError, match="composes itself"):
        id_diff(model(), model())


def test_the_error_keeps_no_failed_walk():
    try:
        JsonSerializer().export_to_string(cyclic())
    except ValueError as error:
        assert error.__context__ is None and error.__cause__ is None
