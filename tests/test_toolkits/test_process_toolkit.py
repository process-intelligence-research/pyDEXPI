"""process_toolkit and process_materials: the specification's tables, and the walks.

The tables in ``process_toolkit`` are read from the DEXPI 2.0.1 specification source; the
generated classes carry the same descriptions as their docstrings, so the tables are held to those
here. A regeneration that changes a role list or a connection's port class fails this file rather
than leaving the rules on an old reading.
"""

import inspect
import re

import pytest

from pydexpi.pydexpi_classes import pydexpi_classes
from pydexpi.pydexpi_classes.pydexpi_classes import (
    CustomMaterialComponent,
    InformationFlow,
    InformationPort,
    MaterialPort,
    Port,
    PortDirection,
    ProcessConnection,
    ProcessModel,
    PureMaterialComponent,
    Separating,
    Stream,
)
from pydexpi.toolkits.process_materials import (
    MaterialComponentConflict,
    Pairing,
    component_ids,
    find_equivalent,
    first_difference,
    pairing_conflicts,
    reading_template,
    state_component_order,
    vectors_read_against,
)
from pydexpi.toolkits.process_toolkit import (
    ABSTRACT_PROCESS_CLASSES,
    DEFAULT_ROLES,
    PORT_CONNECTIONS,
    PORT_ROLE_NAMES,
    connection_class_for_port,
    connections_ending_at,
    default_role,
    iter_process_steps,
    port_class_for_connection,
    port_owners,
    role_names_for,
)
from tests.fixtures import find, load_fixture


def _generated(base: type) -> list[type]:
    return [
        cls
        for cls in vars(pydexpi_classes).values()
        if inspect.isclass(cls) and issubclass(cls, base)
    ]


class TestTheTablesAreTheSpecifications:
    def test_every_role_list_is_the_one_its_class_describes(self):
        """'Roles ... should have one of the following Names: - A - B', per port class."""
        described = {}
        for cls in _generated(Port):
            doc = " ".join((cls.__doc__ or "").split())
            if "should have one of the following" in doc:
                described[cls] = tuple(re.findall(r"- (\w+)", doc.split("Names:", 1)[1]))
        assert described == dict(PORT_ROLE_NAMES)
        assert role_names_for(pydexpi_classes.EnergyPort) is None

    def test_every_connection_joins_the_port_its_class_describes(self):
        """'... between two [instances of] <PortClass> [objects]', per connection class.

        MechanicalEnergyFlow's description reads "mechanical energy two instances of
        MechanicalEnergyPort", its "between" missing at V2.0.1, so the word is optional here.
        """
        for cls in _generated(ProcessConnection):
            doc = " ".join((cls.__doc__ or "").split())
            named = re.search(r"(?:between )?two (?:instances of )?(\w+Port)\b", doc)
            if named is None:
                assert port_class_for_connection(cls) is None, cls.__name__
                continue
            assert port_class_for_connection(cls).__name__ == named.group(1), cls.__name__

    def test_each_port_class_maps_to_its_connection_and_back(self):
        for port_class, connection_class in PORT_CONNECTIONS.items():
            assert connection_class_for_port(port_class) is connection_class
            assert port_class_for_connection(connection_class) is port_class
        assert connection_class_for_port(Port) is None

    def test_every_conventional_role_is_one_its_class_lists(self):
        for port_class, (inlet, outlet) in DEFAULT_ROLES.items():
            assert {inlet, outlet} <= set(PORT_ROLE_NAMES[port_class])
        assert default_role(MaterialPort, PortDirection.INLET) == "Inlet"
        assert default_role(InformationPort, PortDirection.OUTLET) == "Output"
        assert default_role(pydexpi_classes.EnergyPort, PortDirection.OUTLET) is None

    def test_every_abstract_class_is_a_generated_one(self):
        for name in ABSTRACT_PROCESS_CLASSES:
            assert inspect.isclass(getattr(pydexpi_classes, name, None)), name

    def test_the_abstract_classes_are_the_specifications_eleven(self):
        """The generated classes do not say which are abstract, so nothing can be parsed from
        them: the table is held to the specification's eleven ``ABSTRACT_CLASS`` declarations
        (``src/model/Process/Process/Process.py`` at V2.0.1, by line). A name dropped from it
        would let an object be created of a class no object is ever of alone."""
        assert sorted(ABSTRACT_PROCESS_CLASSES) == [
            "CalculatingProcessVariable",  # L158
            "InstrumentationActivity",  # L128
            "MaterialComponent",  # L430
            "Port",  # L677
            "ProcessConnection",  # L863
            "ProcessStep",  # L1044
            "ProcessStepDetail",  # L4131
            "Splitting",  # L2869
            "SteeringFlow",  # L2916
            "StoringEnergy",  # L3285
            "StoringMaterial",  # L3157
        ]


class TestWalks:
    def test_port_owners_cover_steps_details_and_activities(self, data_dir):
        from pydexpi.loaders.public import load_json_file

        model = load_json_file(data_dir / "dexpi_2_0_1" / "synthetic_process.json")
        owners = port_owners(model)
        by_id = {
            port.id: (type(owner).__name__, slot)
            for port in (p for p in _all(model, Port))
            for owner, slot in [owners[id(port)]]
        }
        assert by_id["Port_TraySignal"] == ("ContactingOnTray", "ports")
        assert by_id["Port_TransmitterIn"] == ("MeasuringProcessVariable", "informationPorts")
        assert by_id["Port_ColumnFeed"] == ("Distilling", "ports")

    def test_iter_process_steps_is_depth_first_and_cycle_safe(self):
        child = Separating(identifier="child")
        parent = Separating(identifier="parent", subProcessSteps=[child])
        model = ProcessModel(processSteps=[parent, Separating(identifier="other")])
        child.subProcessSteps.append(parent)  # a malformed model composing a step twice

        walked = [(step.identifier, holder) for step, holder in iter_process_steps(model)]
        assert [name for name, _ in walked] == ["parent", "child", "other"]
        assert walked[1][1] is parent and walked[0][1] is model

    def test_connections_ending_at_is_by_identity(self):
        model = load_fixture("process_document")
        stream = find(model, "F-1")
        twin = stream.source.model_copy()
        assert connections_ending_at(model, [stream.source]) == [stream]
        assert connections_ending_at(model, [twin]) == []


def _all(model, cls):
    from pydexpi.toolkits.model_toolkit import get_all_instances_in_model

    return get_all_instances_in_model(model, (cls,))


class TestComponentEquivalence:
    """Component equivalence, after @SoRupprecht's DEXPI process tools."""

    held = (
        PureMaterialComponent(identifier="H2O", chEBI_identifier="CHEBI:15377"),
        PureMaterialComponent(identifier="EtOH", iUPAC_identifier="ethanol"),
        CustomMaterialComponent(identifier="P1", projectReference="REF-1"),
    )

    def test_one_shared_identifying_value_is_the_same_component(self):
        same = PureMaterialComponent(chEBI_identifier="CHEBI:15377", label="Water")
        assert find_equivalent(self.held, same) is self.held[0]

    def test_a_conflict_in_another_identifying_value(self):
        with pytest.raises(MaterialComponentConflict, match="differ in identifier"):
            find_equivalent(
                self.held, PureMaterialComponent(identifier="D2O", chEBI_identifier="CHEBI:15377")
            )

    def test_matching_two_is_ambiguous(self):
        with pytest.raises(MaterialComponentConflict):
            find_equivalent(
                self.held,
                PureMaterialComponent(chEBI_identifier="CHEBI:15377", iUPAC_identifier="ethanol"),
            )

    def test_kinds_never_match_and_blank_values_never_identify(self):
        assert find_equivalent(self.held, CustomMaterialComponent(identifier="H2O")) is None
        assert find_equivalent(self.held, PureMaterialComponent(identifier=" ")) is None
        assert (
            find_equivalent(self.held, CustomMaterialComponent(projectReference="REF-1"))
            is (self.held[2])
        )


class TestPairings:
    def test_first_difference(self):
        assert first_difference(["a", "b"], ["a", "b"]) is None
        assert first_difference(["a", "b"], ["b", "a"]) == 0
        assert first_difference(["a", "b"], ["a", "c"]) == 1
        assert first_difference(["a", "b"], ["a"]) == 1

    def test_the_saved_documents_state_is_read_against_its_template(self):
        model = load_fixture("process_document")
        process_model, state = model.conceptualModel, find(model, "MS-1")
        ids, conflicts = state_component_order(process_model, state)
        assert ids == component_ids(find(model, "MT-1")) and conflicts == []
        assert reading_template(process_model, state) is find(model, "MT-1")

    def test_an_override_is_read_instead_of_the_model(self):
        """A reference read in place of the model's own leaves the model as it is."""
        model = load_fixture("process_document")
        process_model, state, stream = (
            model.conceptualModel,
            find(model, "MS-1"),
            find(model, "F-1"),
        )
        overrides = {(id(stream), "materialStateReference"): None}
        assert state_component_order(process_model, state, overrides) == (None, [])
        assert stream.materialStateReference is state, "nothing changed in the model"

    def test_a_template_without_its_list_determines_nothing(self):
        model = load_fixture("process_document")
        template = find(model, "MT-1")
        template.__dict__["listOfComponents"] = None  # as a lenient load keeps one
        assert component_ids(template) is None
        assert state_component_order(model.conceptualModel, find(model, "MS-1")) == (None, [])
        assert pairing_conflicts([Pairing(template, find(model, "F-1"))]) == []

    def test_the_vectors_read_against_a_template(self):
        model = load_fixture("process_document")
        vectors = vectors_read_against(model.conceptualModel, [find(model, "MT-1")])
        assert [vector.state_type.identifier for vector in vectors] == ["Liquid", "Overall"]
        assert [vector.length for vector in vectors] == [2, 2]


def test_information_flow_is_the_information_ports_connection():
    assert connection_class_for_port(InformationPort) is InformationFlow
    assert connection_class_for_port(MaterialPort) is Stream
