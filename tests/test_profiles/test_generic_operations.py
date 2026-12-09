"""The generic operations and extension compositions and references (ADR 0004, stage 4, S6
option P2): what the acceptance tests in ``prototypes/stage4/acceptance`` leave out -- the
separate channel, the operations still refusing, the validation boundaries and the connectivity
section of the diff."""

import pickle
from datetime import datetime

import pytest

from pydexpi.diff import id_diff
from pydexpi.hashing import canonical_json_equality
from pydexpi.loaders import JsonSerializer
from pydexpi.profiles import ProfileInformationError, QualifiedName, SchemaRegistry
from pydexpi.profiles.values import ExtensionValues, PropertyKind
from pydexpi.pydexpi_classes._base import extension_container, replace_extension_container
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Nozzle,
    PipingNetworkSegment,
    PipingNetworkSystem,
    ProcessInstrumentationFunction,
    Tank,
)
from pydexpi.toolkits import model_toolkit
from pydexpi.toolkits.base_model_utils import (
    extension_attributes,
    get_composition_attributes,
    get_reference_attributes,
)
from pydexpi.toolkits.list_order import is_ordered
from pydexpi.validation import default_validator_factory
from tests.test_profiles.helpers import (
    EXAMPLE_URI,
    data_property,
    example_registry,
    standard_model,
    tiny_profile,
)

RECORDS = str(QualifiedName(EXAMPLE_URI, "Profile.ProcessEquipmentExtension.InspectionRecords"))
CONNECTED = str(QualifiedName(EXAMPLE_URI, "Profile.NozzleExtension.ConnectedInstrument"))
TAGS = tiny_profile(
    '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
    + data_property("Tags", upper=None)
    + "</ClassExtension>",
    "Tags",
)


def record(registry: SchemaRegistry, record_id: str):
    return registry.create(
        "Example/InspectionRecord", {"Example/InspectionDate": datetime(2026, 1, 1)}, id=record_id
    )


def model_with_records():
    """The standard model, its tank composing two inspection records and its nozzle referring
    to the instrumentation function."""
    registry = example_registry()
    model = standard_model()
    tank = model.conceptualModel.taggedPlantItems[0]
    registry.set(
        tank, "Example/InspectionRecords", [record(registry, "R1"), record(registry, "R2")]
    )
    registry.set(
        tank.nozzles[0],
        "Example/ConnectedInstrument",
        model.conceptualModel.processInstrumentationFunctions[0],
    )
    return registry, model


class TestTheSeparateChannel:
    def test_the_getters_refuse_and_the_channel_answers(self):
        _, model = model_with_records()
        tank = model.conceptualModel.taggedPlantItems[0]
        with pytest.raises(ProfileInformationError, match="standard_fields_only=True"):
            get_composition_attributes(tank)
        with pytest.raises(ProfileInformationError, match="extension_attributes"):
            get_reference_attributes(tank.nozzles[0])
        assert [r.id for r in extension_attributes(tank, "composition")[RECORDS]] == ["R1", "R2"]
        assert extension_attributes(tank, "reference") == {}
        assert extension_attributes(tank.nozzles[0], "reference")[CONNECTED].id == "PIF1"
        assert is_ordered(tank, RECORDS) and not is_ordered(tank.nozzles[0], CONNECTED)

    def test_the_list_handed_out_is_a_copy(self):
        _, model = model_with_records()
        tank = model.conceptualModel.taggedPlantItems[0]
        extension_attributes(tank, "composition")[RECORDS].clear()
        assert len(extension_attributes(tank, "composition")[RECORDS]) == 2

    def test_the_kind_survives_copies_and_pickles(self):
        _, model = model_with_records()
        restored = pickle.loads(pickle.dumps(model))
        tank = restored.conceptualModel.taggedPlantItems[0]
        assert [r.id for r in extension_attributes(tank, "composition")[RECORDS]] == ["R1", "R2"]
        assert is_ordered(tank, RECORDS)

    def test_a_container_pickled_before_stage_4_reads_as_data(self):
        """Stage 3 recorded no kinds: only data could be set then, read in its order."""
        name = QualifiedName(EXAMPLE_URI, "Profile.ProcessEquipmentExtension.DesignCode")
        tank = Tank(id="T1")
        replace_extension_container(tank, ExtensionValues({name: "EN 13445"}))
        assert extension_attributes(tank, "data") == {str(name): "EN 13445"}
        assert extension_container(tank).kind(name) == PropertyKind("data", True)
        replace_extension_container(tank, ExtensionValues({name: Nozzle(id="N9")}))
        with pytest.raises(TypeError, match="composes or refers"):
            extension_attributes(tank, "data")


class TestOrderAndMultisets:
    def test_an_unordered_data_list_is_a_multiset_in_the_diff_and_the_hash(self):
        registry = SchemaRegistry([TAGS])
        old, new = standard_model(), standard_model()
        registry.set(old.conceptualModel.taggedPlantItems[0], "Tags/Tags", ["a", "b", "a"])
        registry.set(new.conceptualModel.taggedPlantItems[0], "Tags/Tags", ["b", "a", "a"])
        assert not id_diff(old, new).modified_objects
        assert canonical_json_equality(old, new)
        registry.set(new.conceptualModel.taggedPlantItems[0], "Tags/Tags", ["b", "a", "b"])
        assert id_diff(old, new).modified_objects
        assert not canonical_json_equality(old, new)

    def test_an_ordered_composition_is_written_in_order_in_the_canonical_form(self):
        registry, model = model_with_records()
        tank = model.conceptualModel.taggedPlantItems[0]
        registry.set(tank, "Example/InspectionRecords", list(reversed(registry.get(tank, RECORDS))))
        written = JsonSerializer(id_canonicalization=True).model_to_dict(model)
        written_tank = written["composition"]["conceptualModel"]["composition"]["taggedPlantItems"]
        assert [r["id"] for r in written_tank[0]["extensions"][RECORDS]] == ["R2", "R1"]


class TestValidationBoundaries:
    """S2: one id space, one composing owner, no dangling reference -- across standard and
    extension properties. Where an extension is involved, the profile's checks report it, and
    the standard rules do not report it again (R8 keeps the two apart)."""

    @staticmethod
    def issues(model, registry):
        report = default_validator_factory().validate(model, schema_registry=registry)
        standard = sorted((i.applied_rule_id, *i.affected_component_ids) for i in report.standard)
        return standard, sorted((i.object_id, i.message) for i in report.profile)

    def test_a_valid_model_has_no_graph_issue(self):
        registry, model = model_with_records()
        assert self.issues(model, registry) == ([], [])

    def test_a_dangling_extension_reference_is_reported(self):
        registry, model = model_with_records()
        tank = model.conceptualModel.taggedPlantItems[0]
        registry.set(
            tank.nozzles[0], "Example/ConnectedInstrument", ProcessInstrumentationFunction(id="X")
        )
        standard, profile = self.issues(model, registry)
        assert standard == []
        assert [(i, m.split(" refers to ")[1]) for i, m in profile] == [
            ("N1", "ProcessInstrumentationFunction X, which the model does not compose.")
        ]

    def test_an_object_composed_twice_across_standard_and_extension_is_reported(self):
        registry, model = model_with_records()
        tank = model.conceptualModel.taggedPlantItems[0]
        second = registry.get(tank, "Example/InspectionRecords")[1]
        second_owner = Tank(id="T2")
        registry.set(second_owner, "Example/InspectionRecords", [second])
        model.conceptualModel.taggedPlantItems.append(second_owner)
        standard, profile = self.issues(model, registry)
        assert standard == []
        assert [i for i, m in profile if "composed by more than one object" in m] == ["R2"]


class TestWhatStillRefuses:
    def test_removing_an_object_refuses_a_model_with_extensions(self):
        _, model = model_with_records()
        function = model.conceptualModel.processInstrumentationFunctions[0]
        with pytest.raises(ProfileInformationError):
            model_toolkit.remove_object_from_model(model, function)
        assert model.conceptualModel.processInstrumentationFunctions == [function]

    def test_removing_external_references_refuses_before_changing_anything(self):
        """The tank's nozzle refers, through an extension, to a function outside the tank."""
        registry, model = model_with_records()
        tank = model.conceptualModel.taggedPlantItems[0]
        with pytest.raises(ProfileInformationError):
            model_toolkit.remove_external_references(tank)
        function = model.conceptualModel.processInstrumentationFunctions[0]
        assert registry.get(tank.nozzles[0], "Example/ConnectedInstrument") is function


class TestConnectivity:
    """Extension properties carry no piping connectivity; a segment an extension composes is
    indexed and connects like any other."""

    def test_without_segments_the_section_is_empty(self):
        _, model = model_with_records()
        connectivity = id_diff(model, model).connectivity
        assert connectivity is not None and not connectivity.has_changes

    def test_a_segment_composed_through_an_extension_counts(self):
        body = (
            '<ClassExtension name="E" baseType="Plant/ProcessEquipment.Tank">'
            '<CompositionProperty name="Lines" lower="0" isOrdered="false">'
            '<ClassReference type="Plant/Piping.PipingNetworkSystem"/></CompositionProperty>'
            "</ClassExtension>"
        )
        registry = SchemaRegistry([tiny_profile(body, "Lines")])
        model = standard_model()
        line = PipingNetworkSystem(id="L1", segments=[PipingNetworkSegment(id="S1")])
        registry.set(model.conceptualModel.taggedPlantItems[0], "Lines/Lines", [line])
        connectivity = id_diff(model, model).connectivity
        assert connectivity is not None and not connectivity.has_changes
