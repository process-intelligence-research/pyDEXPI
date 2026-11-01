"""QueryEngine.describe() and QueryEngine.free_ports()."""

import pytest

from pydexpi.pydexpi_classes.plant.piping import (
    PipingNetworkSegment,
    PipingNetworkSystem,
    PipingNode,
)
from pydexpi.pydexpi_classes.plant.processEquipment import Nozzle, Tank
from pydexpi.pydexpi_classes.pydexpi_classes import PlantModel
from pydexpi.query import FreePort, NodeState, ObjectDescription, QueryEngine
from pydexpi.query.errors import AmbiguousTagError, ObjectNotFoundError


class TestDescribe:
    def test_an_inline_valve_names_its_segment_system_and_owners(self, reference_query):
        description = reference_query.describe("GlobeValve1")

        assert isinstance(description, ObjectDescription)
        assert description.object_id == "GlobeValve1"
        assert description.dexpi_type == "GlobeValve"
        assert description.tag_name == "C1"
        assert description.display_name == "Globe Valve (C1)"
        assert [type(owner).__name__ for owner in description.owners] == [
            "PipingNetworkSegment",
            "PipingNetworkSystem",
            "PlantModel",
        ]
        assert isinstance(description.segment, PipingNetworkSegment)
        assert description.segment.id == "PipingNetworkSegment19"
        assert isinstance(description.system, PipingNetworkSystem)
        assert description.system.id == "PipingNetworkSystem7"

    def test_its_nodes_report_their_connection_state(self, reference_query):
        description = reference_query.describe("GlobeValve1")

        assert [state.node.id for state in description.nodes] == ["PipingNode51", "PipingNode52"]
        assert all(isinstance(state, NodeState) and state.connected for state in description.nodes)

    def test_data_attributes_leave_out_empty_values(self, reference_query):
        description = reference_query.describe("GlobeValve1")

        assert description.attributes
        assert all(value not in (None, "", []) for value in description.attributes.values())
        assert "id" not in description.attributes

    def test_structured_data_values_without_content_are_left_out(self, simple_tagged_model):
        """An empty MultiLanguageString is as empty as None."""
        from pydexpi.pydexpi_classes.pydexpi_classes import MultiLanguageString

        tank = simple_tagged_model.conceptualModel.taggedPlantItems[0]
        tank.equipmentDescription = MultiLanguageString()

        description = QueryEngine(simple_tagged_model).describe(tank)

        assert "equipmentDescription" not in description.attributes
        assert description.attributes["tagName"] == "TK-101"

    def test_equipment_sits_directly_under_the_plant_model(self, reference_query):
        description = reference_query.describe("P4711")

        assert description.object_id == "CentrifugalPump1"
        assert description.tag_name == "P4711"
        assert description.display_name == "Centrifugal Pump (P4711)"
        assert [type(owner).__name__ for owner in description.owners] == ["PlantModel"]
        assert description.segment is None and description.system is None
        assert description.nodes == []

    def test_display_name_is_keyword_only(self):
        """Added after the fact: positional constructors written before it keep working."""
        obj = Tank(tagName="T1")
        description = ObjectDescription(obj, obj.id, "Tank", "T1", display_name="Tank (T1)")
        assert description.attributes == {}
        assert description.display_name == "Tank (T1)"

    def test_a_nozzle_is_owned_by_its_equipment(self, simple_tagged_model):
        query = QueryEngine(simple_tagged_model)
        tank = simple_tagged_model.conceptualModel.taggedPlantItems[0]

        description = query.describe(tank.nozzles[1])

        assert description.owners[0] is tank
        assert [state.connected for state in description.nodes] == [False, True]

    def test_unknown_and_ambiguous_references_raise(self, reference_query, duplicate_tag_model):
        with pytest.raises(ObjectNotFoundError):
            reference_query.describe("NoSuchObject")
        with pytest.raises(AmbiguousTagError):
            QueryEngine(duplicate_tag_model).describe("P-101")


class TestFreePorts:
    def test_equipment_ports_are_its_unconnected_nozzle_nodes(self, simple_tagged_model):
        """The tank's second nozzle's second node starts the segment; the rest is free."""
        query = QueryEngine(simple_tagged_model)
        tank = simple_tagged_model.conceptualModel.taggedPlantItems[0]

        ports = query.free_ports("TK-101")

        assert all(isinstance(port, FreePort) for port in ports)
        assert [(port.item, port.node) for port in ports] == [
            (tank.nozzles[0], tank.nozzles[0].nodes[0]),
            (tank.nozzles[0], tank.nozzles[0].nodes[1]),
            (tank.nozzles[1], tank.nozzles[1].nodes[0]),
        ]

    def test_an_inline_valve_between_two_pipes_has_none(self, simple_tagged_model):
        query = QueryEngine(simple_tagged_model)
        segment = simple_tagged_model.conceptualModel.pipingNetworkSystems[0].segments[0]

        assert query.free_ports(segment.items[0]) == []

    def test_a_fully_connected_reference_pump_has_none(self, reference_query):
        assert reference_query.free_ports("P4711") == []

    def test_a_new_nozzle_is_free_after_invalidating(self, reference_model):
        query = QueryEngine(reference_model)
        assert query.free_ports("P4711") == []

        node = PipingNode()
        pump = query.get_by_tag("P4711")
        pump.nozzles.append(Nozzle(nodes=[node]))
        query.invalidate()

        assert [port.node for port in query.free_ports("P4711")] == [node]

    def test_a_segment_end_node_without_its_item_still_occupies_the_node(self, simple_tagged_model):
        """A nozzle node left referenced by a segment whose sourceItem is unset is
        not free."""
        tank = simple_tagged_model.conceptualModel.taggedPlantItems[0]
        segment = simple_tagged_model.conceptualModel.pipingNetworkSystems[0].segments[0]
        node = tank.nozzles[0].nodes[0]
        segment.sourceItem = None
        segment.sourceNode = node
        # Detach the first pipe's start so only the segment end names the node.
        segment.connections[0].sourceNode = None

        ports = QueryEngine(simple_tagged_model).free_ports("TK-101")

        assert node not in [port.node for port in ports]

    def test_a_segment_starting_at_its_own_item_does_not_occupy_that_node(self):
        """Naming an item's node as the segment start connects nothing to it."""
        from pydexpi.pydexpi_classes.plant.piping import FlowInPipeOffPageConnector
        from pydexpi.pydexpi_classes.pydexpi_classes import EngineeringModel, MetaData

        connector = FlowInPipeOffPageConnector(nodes=[PipingNode()])
        segment = PipingNetworkSegment(
            items=[connector], sourceItem=connector, sourceNode=connector.nodes[0]
        )
        model = EngineeringModel(
            conceptualModel=PlantModel(
                pipingNetworkSystems=[PipingNetworkSystem(segments=[segment])],
                taggedPlantItems=[Tank(tagName="T-1")],
                metaData=MetaData(),
            )
        )

        ports = QueryEngine(model).free_ports(connector)

        assert [port.node for port in ports] == [connector.nodes[0]]
