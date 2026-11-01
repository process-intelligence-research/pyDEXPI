"""The ``process_flow`` graph level: a DEXPI ProcessModel's steps and connections (P2b).

The P&ID graph levels collapse the raw graph according to plant semantics. ``process_flow`` is
built directly from the raw graph according to process port and hierarchy semantics, one edge
per ``ProcessConnection`` keyed by the connection's id. These tests follow parallel streams,
thermal energy flows and recycles through GraphML and Neo4j CSV, where they must stay distinct.

A port delegation and what a measurement measures are edges of kinds of their own, and every
detail and activity is a node whether or not it owns a port; the attributes that carried
both before stay.

An ``InstrumentationSystemActivity``, the control loop that composes activities, is a node too,
with a hierarchy edge to each of them: until then its id on its activities was all the
graph had of it, and its identifier and label were in no export.

The domain shape -- a port and its connection as one unit, the cycle-safe step hierarchy, role
names taken from the specification's own text -- follows Sophia Rupprecht's (@SoRupprecht) DEXPI
process tools.
"""

import csv
import io
import json
import re
import warnings
from io import BytesIO
from typing import cast, get_args

import networkx as nx
import pytest

from pydexpi.exports.graphml_export import export_graphml_bytes, normalize_graphml_attributes
from pydexpi.exports.neo4j_export import (
    EDGE_KEY_ATTRIBUTE,
    export_neo4j_csv_strings,
    get_neo4j_records,
)
from pydexpi.loaders.graph_loader import (
    CONNECTION_END_ATTRIBUTE,
    CONNECTION_ID_ATTRIBUTE,
    DELEGATED_PORTS_ATTRIBUTE,
    DELEGATION_KIND,
    GRAPH_LEVELS,
    INSTRUMENTATION_SYSTEM_ATTRIBUTE,
    INSTRUMENTATION_SYSTEM_KIND,
    ITEMS_SUFFIX,
    KIND_ATTRIBUTE,
    MEASURED_CONNECTION_ATTRIBUTE,
    MEASURED_PROPERTY_ATTRIBUTE,
    MEASURES_KIND,
    PARENT_ATTRIBUTE,
    PORTLESS_ELEMENTS_ATTRIBUTE,
    PROCESS_FLOW_LEVEL,
    RECIPROCAL_ATTRIBUTE,
    SHARED_IDS_ATTRIBUTE,
    SUB_PORT_ATTRIBUTE,
    SUPER_PORT_ATTRIBUTE,
    UNCONNECTED_PORTS_ATTRIBUTE,
    UNIT_ATTRIBUTE_SUFFIX,
    UNPLACED_CONNECTIONS_ATTRIBUTE,
    GraphLevelName,
    GraphLoader,
    build_process_flow_graph,
)
from pydexpi.loaders.public import get_graph, load_xml_file
from pydexpi.pydexpi_classes.pydexpi_classes import (
    Agitating,
    Distilling,
    EngineeringModel,
    InstrumentationSystemActivity,
    MassFlowRateUnit,
    MaterialPort,
    MeasuringProcessVariable,
    Mixing,
    MultiLanguageString,
    Note,
    PersistentIdentifier,
    PhysicalQuantity,
    PhysicalQuantityVector,
    Port,
    PortDirection,
    PowerUnit,
    PressureAbsoluteUnit,
    ProcessConnection,
    ProcessModel,
    ProcessStep,
    QualifiedValue,
    RatioUnit,
    Role,
    Scope,
    Stream,
    ThermalEnergyFlow,
    ThermalEnergyPort,
)
from pydexpi.toolkits.base_model_utils import get_composition_attributes
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from pydexpi.toolkits.process_toolkit import port_owners

#: A connection's two ends, as the edge names the ports it collapses.
_ENDS = ("source", "target")

# ---------------------------------------------------------------------------
# A small process model: two steps, three flows one way and a recycle back
# ---------------------------------------------------------------------------


def _quantity(value: float, unit, id_: str, **qualifiers) -> QualifiedValue:
    return QualifiedValue(id=id_, value=PhysicalQuantity(value=value, unit=unit), **qualifiers)


def _connect[ConnectionT: ProcessConnection](
    cls: type[ConnectionT],
    id_: str,
    source: ProcessStep,
    target: ProcessStep,
    port_cls: type[Port] = MaterialPort,
    roles: tuple[Role, Role] | None = None,
    **fields,
) -> ConnectionT:
    """Build *cls* between an outlet port on *source* and an inlet port on *target*.

    Port and connection reference each other through required references, so the connection is
    built empty and completed once its ports exist, as the synthetic 2.0.1 fixture does.
    """
    connection = cast(ConnectionT, cls.model_construct(id=id_))  # type: ignore[call-arg]
    ends = []
    for step, end, direction in (
        (source, "out", PortDirection.OUTLET),
        (target, "in", PortDirection.INLET),
    ):
        port = port_cls(
            id=f"{id_}_{end}",
            identifier=f"{step.identifier}.{id_}.{end}",
            nominalDirection=direction,
            connectorReference=connection,
            performedRoles=[] if roles is None else [roles[0 if end == "out" else 1]],
        )
        step.ports.append(port)
        ends.append(port)
    for name, value in {"identifier": id_, "source": ends[0], "target": ends[1], **fields}.items():
        setattr(connection, name, value)
    return connection


def _two_steps_three_flows_and_a_recycle() -> tuple[EngineeringModel, dict]:
    """Steps A and B; streams S1 and S2 and thermal flow E1 from A to B; recycle R1 from B to A.

    A also has a sub-step, A1, whose port delegates A's recycle inlet: it takes part in R1
    without being its end, so it adds no connection edge, and one delegation edge from A.
    """
    outlet, inlet = Role(id="Role_Outlet", name="Outlet"), Role(id="Role_Inlet", name="Inlet")
    a = Mixing(id="A", identifier="M-1", label="Mixer")
    b = Distilling(id="B", identifier="C-1", label="Column")
    s1 = _connect(
        Stream,
        "S1",
        a,
        b,
        roles=(outlet, inlet),
        label="Feed",
        massFlow=[
            _quantity(1000.0, MassFlowRateUnit.KILOGRAMPERHOUR, "S1_flow", scope=Scope.DESIGN)
        ],
    )
    s2 = _connect(
        Stream,
        "S2",
        a,
        b,
        massFlow=[
            _quantity(10.0, MassFlowRateUnit.KILOGRAMPERHOUR, "S2_design", scope=Scope.DESIGN),
            _quantity(8.0, MassFlowRateUnit.KILOGRAMPERHOUR, "S2_operating", scope=Scope.OPERATING),
        ],
    )
    e1 = _connect(
        ThermalEnergyFlow,
        "E1",
        a,
        b,
        port_cls=ThermalEnergyPort,
        duty=[_quantity(250.0, PowerUnit.KILOWATT, "E1_duty")],
    )
    r1 = _connect(Stream, "R1", b, a)

    recycle_inlet = r1.target
    a1 = Mixing(id="A1", identifier="M-1.1")
    delegate = MaterialPort(
        id="A1_recycle_in",
        identifier="M-1.1.R1",
        nominalDirection=PortDirection.INLET,
        connectorReference=r1,
        superReference=recycle_inlet,
    )
    recycle_inlet.subReference.append(delegate)
    a1.ports.append(delegate)
    a.subProcessSteps.append(a1)

    process = ProcessModel(
        processSteps=[a, b],
        processConnections=[s1, s2, e1, r1],
        roles=[outlet, inlet],
    )
    return EngineeringModel(conceptualModel=process), {
        "A": a,
        "B": b,
        "A1": a1,
        "S1": s1,
        "S2": s2,
        "E1": e1,
        "R1": r1,
    }


@pytest.fixture(scope="module")
def flows():
    return _two_steps_three_flows_and_a_recycle()


@pytest.fixture(scope="module")
def graph(flows):
    model, _ = flows
    return get_graph(model, graph_level="process_flow")


def _edges(graph: nx.MultiDiGraph, kind: str) -> dict[str, tuple[str, str, dict]]:
    """The edges of one *kind*, by key."""
    return {
        key: (u, v, data)
        for u, v, key, data in graph.edges(keys=True, data=True)
        if data[KIND_ATTRIBUTE] == kind
    }


def _connection_edges(graph: nx.MultiDiGraph) -> dict[str, tuple[str, str, dict]]:
    return _edges(graph, "ProcessConnection")


def _edge_kinds(graph: nx.MultiDiGraph) -> dict[str, int]:
    kinds: dict[str, int] = {}
    for *_, data in graph.edges(data=True):
        kinds[data[KIND_ATTRIBUTE]] = kinds.get(data[KIND_ATTRIBUTE], 0) + 1
    return kinds


def _hierarchy_into(graph: nx.MultiDiGraph, node: str) -> dict[str, str]:
    """The hierarchy edges that end at *node*: the owner each comes from, by key."""
    return {
        key: owner
        for owner, _, key, data in graph.in_edges(node, keys=True, data=True)
        if data[KIND_ATTRIBUTE] == "hierarchy"
    }


def _keys_at(graph: nx.MultiDiGraph, node: str) -> list[str]:
    """The keys of every edge that starts or ends at *node*."""
    return sorted(key for u, v, key in graph.edges(keys=True) if node in (u, v))


def _without_level(data: dict) -> dict:
    return {name: value for name, value in data.items() if name != "graph_level"}


def _load(data_dir, path: str) -> EngineeringModel:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return load_xml_file(data_dir / path, strict=False)


@pytest.fixture(scope="module")
def synthetic(data_dir) -> nx.MultiDiGraph:
    """The native 2.0.1 fixture's graph: a detail and an activity owning ports, a delegated
    port, roles, a step detail's quantities and references between them."""
    return get_graph(
        _load(data_dir, "dexpi_2_0_1/synthetic_process.xml"), graph_level="process_flow"
    )


# ---------------------------------------------------------------------------
# The level itself
# ---------------------------------------------------------------------------


class TestTheLevel:
    def test_it_is_registered_once_and_named_in_the_literal(self):
        assert GRAPH_LEVELS[PROCESS_FLOW_LEVEL] is build_process_flow_graph
        # The Literal every graph_level argument is annotated with names exactly the registry's
        # keys, so a type checker accepts what build_level accepts and nothing else.
        assert set(get_args(GraphLevelName)) == set(GRAPH_LEVELS)

    def test_one_node_per_step_and_none_per_port(self, graph):
        assert set(graph.nodes) == {"A", "B", "A1"}
        assert {graph.nodes[n][KIND_ATTRIBUTE] for n in graph.nodes} == {"ProcessStep"}
        assert graph.nodes["A"]["label"] == "Mixing"
        assert graph.nodes["A"]["dexpiLabel"] == "Mixer"
        assert graph.nodes["A"]["displayName"] == "Mixing (M-1)"

    def test_the_level_is_stamped_everywhere(self, graph):
        assert graph.graph["graph_level"] == "process_flow"
        assert {a["graph_level"] for _, a in graph.nodes(data=True)} == {"process_flow"}
        assert {a["graph_level"] for *_, a in graph.edges(data=True)} == {"process_flow"}

    def test_the_raw_graph_is_left_alone(self, flows):
        raw = GraphLoader().dexpi_to_graph(flows[0])
        before = (raw.number_of_nodes(), raw.number_of_edges(), dict(raw.nodes["S1"]))
        build_process_flow_graph(raw)
        assert (raw.number_of_nodes(), raw.number_of_edges(), dict(raw.nodes["S1"])) == before

    def test_a_plant_model_has_an_empty_process_flow(self, loaded_example_dexpi):
        graph = get_graph(loaded_example_dexpi, graph_level="process_flow")
        assert (graph.number_of_nodes(), graph.number_of_edges()) == (0, 0)
        # The provenance is the model's, whatever its kind.
        assert graph.graph["projectName"] == "a project"


# ---------------------------------------------------------------------------
# One edge per connection
# ---------------------------------------------------------------------------


class TestConnections:
    def test_every_connection_is_one_edge_keyed_by_its_id(self, graph):
        edges = _connection_edges(graph)
        assert {key: (u, v) for key, (u, v, _) in edges.items()} == {
            "S1": ("A", "B"),
            "S2": ("A", "B"),
            "E1": ("A", "B"),
            "R1": ("B", "A"),
        }
        for key, (_, _, data) in edges.items():
            assert data[CONNECTION_ID_ATTRIBUTE] == key
            assert data["identifier"] == key

    def test_parallel_flows_and_the_recycle_stay_distinct(self, graph):
        """Two streams and a thermal flow A -> B, a recycle B -> A: four edges, not one."""
        assert sorted(graph["A"]["B"]) == ["E1", "S1", "S2"]
        assert list(graph["B"]["A"]) == ["R1"]

    def test_the_class_is_the_edge_label(self, graph):
        edges = _connection_edges(graph)
        assert {key: data["label"] for key, (*_, data) in edges.items()} == {
            "S1": "Stream",
            "S2": "Stream",
            "E1": "ThermalEnergyFlow",
            "R1": "Stream",
        }
        assert edges["E1"][2]["labels"].split(":")[:3] == [
            "ThermalEnergyFlow",
            "EnergyFlow",
            "ProcessConnection",
        ]

    def test_ports_collapse_into_the_edge(self, graph):
        data = graph["A"]["B"]["S1"]
        assert (data["sourcePort"], data["targetPort"]) == ("S1_out", "S1_in")
        assert (data["sourcePortIdentifier"], data["targetPortIdentifier"]) == (
            "M-1.S1.out",
            "C-1.S1.in",
        )
        # Role names, not the roles' ids: the name is what the specification defines.
        assert json.loads(data["sourcePortRoles"]) == ["Outlet"]
        assert json.loads(data["targetPortRoles"]) == ["Inlet"]
        assert "sourcePortRoles" not in graph["A"]["B"]["S2"]

    def test_everything_a_port_says_is_on_the_edge(self, synthetic):
        """A port is no node, so what it says has nowhere else to go: its data, what it
        composes and what it references, each under ``<end>Port`` and the attribute's name."""
        feed = synthetic["Step_Feed"]["Step_Column"]["Stream_Feed"]
        assert {name: value for name, value in feed.items() if "Port" in name} == {
            "sourcePort": "Port_SourceOutlet",
            "sourcePortIdentifier": "N1",
            "sourcePortNominalDirection": "Outlet",
            "sourcePortRoles": '["Outlet"]',
            "targetPort": "Port_ColumnFeed",
            "targetPortIdentifier": "N2",
            "targetPortNominalDirection": "Inlet",
            "targetPortRoles": '["Feed"]',
            # The port's own template, beside the stream's materialTemplateReference.
            "targetPortMaterialTemplateReference": "MaterialTemplate_Feed",
            # The port delegated to the stripping section; a list-valued reference is a JSON
            # array even when it holds one id.
            "targetPortSubReference": '["Port_StrippingFeed"]',
        }
        # The connection a port names is the edge itself, and is not repeated.
        assert not [name for name in feed if "ConnectorReference" in name]

    def test_a_ports_composed_data_is_on_the_edge_too(self):
        a, b = Mixing(id="A", identifier="A"), Mixing(id="B", identifier="B")
        stream = _connect(Stream, "S", a, b)
        stream.source.persistentIdentifiers.append(
            PersistentIdentifier(id="PID", context="ISO/IEC81346", value="=JD1:XL1")
        )
        model = EngineeringModel(
            conceptualModel=ProcessModel(processSteps=[a, b], processConnections=[stream])
        )
        data = get_graph(model, graph_level="process_flow")["A"]["B"]["S"]
        assert data["sourcePortPersistentIdentifiers"] == "=JD1:XL1"
        assert data["sourcePortPersistentIdentifiers_context"] == "ISO/IEC81346"
        assert "targetPortPersistentIdentifiers" not in data

    def test_quantities_split_into_value_and_unit(self, graph):
        s1 = graph["A"]["B"]["S1"]
        assert s1["massFlow"] == 1000.0
        assert s1[f"massFlow{UNIT_ATTRIBUTE_SUFFIX}"] == "KilogramPerHour"
        assert s1["massFlow_scope"] == "Design"
        e1 = graph["A"]["B"]["E1"]
        assert (e1["duty"], e1["duty_unit"]) == (250.0, "Kilowatt")

    def test_several_values_of_one_property_are_kept_together(self, graph):
        """Two ``massFlow`` values (design, operating) are one JSON array, not a first winner."""
        s2 = graph["A"]["B"]["S2"]
        assert "massFlow" not in s2
        items = json.loads(s2[f"massFlow{ITEMS_SUFFIX}"])
        assert [(i["value"], i["value_unit"], i["scope"]) for i in items] == [
            (10.0, "KilogramPerHour", "Design"),
            (8.0, "KilogramPerHour", "Operating"),
        ]

    def test_a_vector_splits_into_values_and_unit(self):
        """A vector value becomes ``<property>_values`` / ``_values_unit``, as on its own node.

        No step or connection property is vector-bound in DEXPI 2.0.1 (only a ``Composition``'s
        fractions are), but the graph never depends on the binding: whatever value the model
        holds is written, in the shape vectors take.
        """
        a, b = Mixing(id="A", identifier="A"), Mixing(id="B", identifier="B")
        vector = QualifiedValue(
            id="V",
            value=PhysicalQuantityVector(values=[0.25, 0.75], unit=RatioUnit.FRACTION),
        )
        stream = _connect(Stream, "S", a, b, massFlow=[vector])
        model = EngineeringModel(
            conceptualModel=ProcessModel(processSteps=[a, b], processConnections=[stream])
        )
        data = get_graph(model, graph_level="process_flow")["A"]["B"]["S"]
        assert json.loads(data["massFlow_values"]) == [0.25, 0.75]
        assert data["massFlow_values_unit"] == "Fraction"
        assert "massFlow" not in data

    def test_a_connection_between_two_ports_of_one_step_is_a_self_loop(self):
        a, b = Mixing(id="A", identifier="A"), Mixing(id="B", identifier="B")
        loop = _connect(Stream, "Loop", a, a)
        model = EngineeringModel(
            conceptualModel=ProcessModel(processSteps=[a, b], processConnections=[loop])
        )
        graph = get_graph(model, graph_level="process_flow")
        assert list(graph.edges(keys=True)) == [("A", "A", "Loop")]

    def test_stream_references_are_written_as_ids(self, graph):
        assert "materialStateReference" not in graph["A"]["B"]["S1"]
        a, b = Mixing(id="A", identifier="A"), Mixing(id="B", identifier="B")
        from pydexpi.pydexpi_classes.pydexpi_classes import MaterialState

        state = MaterialState(id="MS", identifier="MS", label="MS", description="MS")
        stream = _connect(Stream, "S", a, b, materialStateReference=state)
        model = EngineeringModel(
            conceptualModel=ProcessModel(
                processSteps=[a, b], processConnections=[stream], materialStates=[state]
            )
        )
        data = get_graph(model, graph_level="process_flow")["A"]["B"]["S"]
        assert data["materialStateReference"] == "MS"

    def test_a_connections_own_roles_are_names_in_a_json_array(self):
        """``performedRoles`` is a list, so it is a JSON array even when it holds one role, and
        it holds the role's name: the id of a Role is arbitrary, its name is what DEXPI lists."""
        a, b = Mixing(id="A", identifier="A"), Mixing(id="B", identifier="B")
        role = Role(id="Role_arbitrary_id", name="Utility")
        stream = _connect(Stream, "S", a, b, performedRoles=[role])
        model = EngineeringModel(
            conceptualModel=ProcessModel(
                processSteps=[a, b], processConnections=[stream], roles=[role]
            )
        )
        data = get_graph(model, graph_level="process_flow")["A"]["B"]["S"]
        assert data["performedRoles"] == '["Utility"]'


# ---------------------------------------------------------------------------
# What a node says: its own data, what it composes, what it references
# ---------------------------------------------------------------------------


class TestNodeAttributes:
    def test_a_details_quantities_are_flattened_with_their_qualifiers(self, synthetic):
        tray = synthetic.nodes["Detail_FeedTray"]
        assert (tray["pressure"], tray["pressure_unit"]) == (1.2, "Bar")
        assert tray["pressure_provenance"] == "Observed"
        assert (tray["temperature"], tray["temperature_unit"]) == (82.5, "DegreeCelsius")
        assert tray["number"] == 12

    def test_a_list_reference_is_a_json_array_of_role_names_even_for_one(self, synthetic):
        """The tray performs one role, Role_Monitored. One attribute has one type on every
        element, so one role is an array of one -- and the name, never the role's id."""
        assert synthetic.nodes["Detail_FeedTray"]["performedRoles"] == '["Monitored"]'
        assert "performedRoles" not in synthetic.nodes["Step_Feed"]

    def test_a_single_reference_is_the_id_it_names(self, synthetic):
        activity = synthetic.nodes["Activity_PT101"]
        assert activity["processStepDetailReference"] == "Detail_FeedTray"
        assert activity["measuredVariableReference"] == "TrayPressure"

    def test_an_activity_names_the_system_that_owns_it_and_has_no_parent(self, synthetic):
        """``parent`` names a process step, and no step owns an activity: its owner is in
        ``instrumentationSystemActivity``, as it was before the system became a node."""
        activity = synthetic.nodes["Activity_PT101"]
        assert activity[KIND_ATTRIBUTE] == "InstrumentationActivity"
        assert activity[INSTRUMENTATION_SYSTEM_ATTRIBUTE] == "InstrumentationSystem_PIC101"
        assert PARENT_ATTRIBUTE not in activity
        # The attribute has a hierarchy edge now, as every ``parent`` has.
        assert _hierarchy_into(synthetic, "Activity_PT101") == {
            "instrumentationActivities.Activity_PT101": "InstrumentationSystem_PIC101"
        }

    def test_the_names_a_composed_objects_attributes_take(self):
        """A QualifiedValue's value is the property itself, its unit and qualifiers follow, a
        vector keeps its own pair, and the DEXPI label of anything composed is
        ``<property>_label`` -- never ``label``, which is the element's class."""
        from pydexpi.loaders.graph_loader import DEXPI_LABEL_ATTRIBUTE, _child_attribute_name

        assert {
            name: _child_attribute_name("massFlow", name)
            for name in (
                "value",
                "value_unit",
                "values",
                "values_unit",
                "scope",
                DEXPI_LABEL_ATTRIBUTE,
            )
        } == {
            "value": "massFlow",
            "value_unit": "massFlow_unit",
            "values": "massFlow_values",
            "values_unit": "massFlow_values_unit",
            "scope": "massFlow_scope",
            DEXPI_LABEL_ATTRIBUTE: "massFlow_label",
        }


# ---------------------------------------------------------------------------
# Hierarchy, delegation, details
# ---------------------------------------------------------------------------


class TestHierarchy:
    def test_a_sub_step_names_its_parent_and_has_a_hierarchy_edge(self, graph):
        assert graph.nodes["A1"][PARENT_ATTRIBUTE] == "A"
        assert PARENT_ATTRIBUTE not in graph.nodes["A"]
        assert graph["A"]["A1"]["subProcessSteps.A1"] == {
            "label": "composition",
            "attr_name": "subProcessSteps",
            KIND_ATTRIBUTE: "hierarchy",
            "graph_level": "process_flow",
        }
        # The other edge between the two is the delegation of A's recycle inlet (below).
        assert sorted(graph["A"]["A1"]) == ["delegation.A1_recycle_in", "subProcessSteps.A1"]

    def test_a_delegated_port_that_ends_no_connection_adds_no_connection_edge(self, graph):
        """A1's port delegates A's recycle inlet; R1 still ends at A, and A1 has no flow of its
        own. What joins A1 to the flow is the delegation edge from A."""
        assert sorted(k for *_, k in graph.in_edges("A1", keys=True)) == [
            "delegation.A1_recycle_in",
            "subProcessSteps.A1",
        ]
        assert list(graph.out_edges("A1")) == []
        assert graph["B"]["A"]["R1"]["targetPort"] == "R1_in"
        assert sorted(_connection_edges(graph)) == ["E1", "R1", "S1", "S2"]

    def test_a_delegation_is_one_edge_from_the_super_ports_owner(self, graph):
        """From the node owning the delegated port to the node owning the delegate, naming both
        ports; ``delegation`` is its kind and its label, so its Neo4j relationship type."""
        assert _without_level(graph["A"]["A1"]["delegation.A1_recycle_in"]) == {
            "label": "delegation",
            KIND_ATTRIBUTE: DELEGATION_KIND,
            SUPER_PORT_ATTRIBUTE: "R1_in",
            SUB_PORT_ATTRIBUTE: "A1_recycle_in",
            RECIPROCAL_ATTRIBUTE: True,
        }
        assert _edge_kinds(graph) == {"ProcessConnection": 4, "hierarchy": 1, "delegation": 1}
        # The flow into A is followed into A1 in one hop: R1 ends at the port the edge delegates.
        r1 = graph["B"]["A"]["R1"]
        assert [
            target
            for _, target, data in graph.out_edges("A", data=True)
            if data[KIND_ATTRIBUTE] == DELEGATION_KIND
            and data[SUPER_PORT_ATTRIBUTE] == r1["targetPort"]
        ] == ["A1"]

    def test_delegating_a_port_down_a_chain_adds_one_delegation_edge_per_link(self):
        """A delegated port (P3): a delegate takes part in its super port's
        connection without being an end of it, so a chain of two delegates, one per level of the
        hierarchy, adds and removes no node, no connection edge and no hierarchy edge. Each link
        is one delegation edge, beside the attributes that carried it before. The
        two models are saved documents (``tests/fixtures/built``)."""
        from tests.fixtures import find, find_id, load_fixture

        # The second is the first with F-1's source delegated to M-1 and that
        # delegate on to M-2, so the two share every other id.
        plain = load_fixture("hierarchy_document_undelegated")
        chained = load_fixture("hierarchy_document")
        assert [port.identifier for port in find(chained, "M-2").ports] == ["M-2-Product"]
        assert find(plain, "M-2").ports == []

        def content(model):
            graph = get_graph(model, graph_level="process_flow")
            edges = {
                (source, target, key): data
                for source, target, key, data in graph.edges(keys=True, data=True)
            }
            return dict(graph.nodes(data=True)), edges

        def without_delegation(attributes):
            return {
                name: value
                for name, value in attributes.items()
                if name not in (DELEGATED_PORTS_ATTRIBUTE, UNCONNECTED_PORTS_ATTRIBUTE)
                and not name.endswith(("PortSubReference", "PortSuperReference"))
            }

        # No node is added or removed, and no connection or hierarchy edge; the delegation is
        # written as attributes on the delegates' steps (which also list a delegate, ending no
        # connection, among their unconnected ports) and on the edge of the delegated port.
        nodes, edges = content(chained)
        plain_nodes, plain_edges = content(plain)
        delegations = {
            edge: data for edge, data in edges.items() if data[KIND_ATTRIBUTE] == DELEGATION_KIND
        }
        others = {edge: data for edge, data in edges.items() if edge not in delegations}
        assert {n: without_delegation(d) for n, d in nodes.items()} == plain_nodes
        assert {e: without_delegation(d) for e, d in others.items()} == plain_edges
        assert not [d for d in plain_edges.values() if d[KIND_ATTRIBUTE] == DELEGATION_KIND]
        # One edge per link, each from the step a port is handed down from to the step it is
        # handed to: the reactor to M-1, and M-1 to M-2.
        product = find(chained, "F-1").source
        first, second = find(chained, "M-1").ports[-1], find(chained, "M-2").ports[-1]
        reactor = find_id(chained, "R-101")
        mixing, mixer = find_id(chained, "M-1"), find_id(chained, "M-2")
        assert {
            edge: (data[SUPER_PORT_ATTRIBUTE], data[SUB_PORT_ATTRIBUTE], data[RECIPROCAL_ATTRIBUTE])
            for edge, data in delegations.items()
        } == {
            (reactor, mixing, f"delegation.{first.id}"): (product.id, first.id, True),
            (mixing, mixer, f"delegation.{second.id}"): (first.id, second.id, True),
        }
        delegated = json.loads(nodes[mixer][DELEGATED_PORTS_ATTRIBUTE])
        assert [(entry["port"], entry["superPort"]) for entry in delegated] == [
            (second.id, first.id)
        ]
        streams = {
            key for (_source, _target, key), data in edges.items() if data["label"] == "Stream"
        }
        assert streams == {find_id(chained, "F-1"), find_id(chained, "F-2")}
        # The delegates' steps have their place in the hierarchy and no flow of their own.
        assert sorted(
            data["label"] for (_s, target, _k), data in edges.items() if target == mixer
        ) == ["composition", "delegation"]
        assert not [key for key in edges if key[0] == mixer]

    def test_delegation_is_still_written_on_the_edge_and_on_the_delegates_owner(self, graph):
        """The attribute form the delegation edge was added beside stays: R1's edge lists
        the delegate of the port it ends at, and A1 lists the port it owns with the port that
        one delegates and the node owning it."""
        r1 = graph["B"]["A"]["R1"]
        assert json.loads(r1["targetPortSubReference"]) == ["A1_recycle_in"]
        assert "sourcePortSubReference" not in r1 and "targetPortSuperReference" not in r1
        assert json.loads(graph.nodes["A1"][DELEGATED_PORTS_ATTRIBUTE]) == [
            {"port": "A1_recycle_in", "superPort": "R1_in", "superPortOwner": "A"}
        ]
        assert DELEGATED_PORTS_ATTRIBUTE not in graph.nodes["A"]

    def _inside_face(self) -> tuple[EngineeringModel, Port, Port]:
        """The bpmn2dexpi shape: the delegate of A's inlet is itself the source of a stream
        inside A, between its sub-steps A1 and A2."""
        outside = Mixing(id="Outside", identifier="OUT")
        a = Mixing(id="A", identifier="A")
        a1, a2 = Mixing(id="A1", identifier="A.1"), Mixing(id="A2", identifier="A.2")
        a.subProcessSteps.extend([a1, a2])
        feed = _connect(Stream, "Feed", outside, a)
        inner = _connect(Stream, "Inner", a1, a2)
        delegate, super_port = inner.source, feed.target
        delegate.superReference = super_port
        model = EngineeringModel(
            conceptualModel=ProcessModel(
                processSteps=[outside, a], processConnections=[feed, inner]
            )
        )
        return model, delegate, super_port

    def test_a_delegate_that_ends_a_connection_is_that_edges_end(self):
        """That stream is an edge like any other, and names the port it continues. The
        delegation edge closes the path: outside, into A, down to A1, on to A2."""
        model, delegate, super_port = self._inside_face()
        super_port.subReference.append(delegate)
        graph = get_graph(model, graph_level="process_flow")
        assert sorted(_connection_edges(graph)) == ["Feed", "Inner"]
        assert graph["A1"]["A2"]["Inner"]["sourcePortSuperReference"] == "Feed_in"
        assert json.loads(graph["Outside"]["A"]["Feed"]["targetPortSubReference"]) == ["Inner_out"]
        assert json.loads(graph.nodes["A1"][DELEGATED_PORTS_ATTRIBUTE]) == [
            {"port": "Inner_out", "superPort": "Feed_in", "superPortOwner": "A"}
        ]
        assert {key: (u, v) for key, (u, v, _) in _edges(graph, DELEGATION_KIND).items()} == {
            "delegation.Inner_out": ("A", "A1")
        }
        flow = nx.DiGraph(
            (u, v) for u, v, data in graph.edges(data=True) if data[KIND_ATTRIBUTE] != "hierarchy"
        )
        assert nx.shortest_path(flow, "Outside", "A2") == ["Outside", "A", "A1", "A2"]

    def test_the_edge_is_drawn_from_the_super_reference_alone(self):
        """``superReference`` is single-valued, so a delegate has one edge whether or not its
        super port lists it back -- 2 of the CO2 export's are not -- and ``reciprocal`` says
        which. A ``subReference`` entry whose port names no super port back draws no edge: the
        same export has one, and it stays on the edge of the port that lists it."""
        model, _, super_port = self._inside_face()
        graph = get_graph(model, graph_level="process_flow")
        (edge,) = _edges(graph, DELEGATION_KIND).values()
        assert (edge[0], edge[1], edge[2][RECIPROCAL_ATTRIBUTE]) == ("A", "A1", False)

        claimed = MaterialPort(
            id="Claimed",
            identifier="A.2.claimed",
            nominalDirection=PortDirection.INLET,
            connectorReference=super_port.connectorReference,
        )
        model.conceptualModel.processSteps[1].subProcessSteps[1].ports.append(claimed)
        super_port.subReference.append(claimed)
        graph = get_graph(model, graph_level="process_flow")
        assert list(_edges(graph, DELEGATION_KIND)) == ["delegation.Inner_out"]
        assert json.loads(graph["Outside"]["A"]["Feed"]["targetPortSubReference"]) == ["Claimed"]
        assert DELEGATED_PORTS_ATTRIBUTE not in graph.nodes["A2"]

    def test_reciprocal_is_per_delegate_not_per_super_port(self):
        """Two delegates name one super port and it lists only one of them back: ``reciprocal``
        is whether *this* delegate is listed, not whether the super port lists any."""
        model, listed, super_port = self._inside_face()
        unlisted = MaterialPort(
            id="Unlisted",
            identifier="A.2.unlisted",
            nominalDirection=PortDirection.INLET,
            connectorReference=super_port.connectorReference,
            superReference=super_port,
        )
        model.conceptualModel.processSteps[1].subProcessSteps[1].ports.append(unlisted)
        super_port.subReference.append(listed)
        graph = get_graph(model, graph_level="process_flow")
        assert {
            key: (u, v, data[RECIPROCAL_ATTRIBUTE])
            for key, (u, v, data) in _edges(graph, DELEGATION_KIND).items()
        } == {
            "delegation.Inner_out": ("A", "A1", True),
            "delegation.Unlisted": ("A", "A2", False),
        }

    def test_a_super_port_no_node_owns_becomes_a_port_node(self):
        """As a connection's unowned end does: the delegation is kept visible, from the port
        itself, and ``superPortOwner`` is left out because no node owns it."""
        model, _, super_port = self._inside_face()
        model.conceptualModel.processSteps[1].ports.remove(super_port)
        model.conceptualModel.processConnections.pop(0)  # the stream that ended at it
        graph = get_graph(model, graph_level="process_flow")
        assert graph.nodes["Feed_in"][KIND_ATTRIBUTE] == "Port"
        assert {key: (u, v) for key, (u, v, _) in _edges(graph, DELEGATION_KIND).items()} == {
            "delegation.Inner_out": ("Feed_in", "A1")
        }
        assert json.loads(graph.nodes["A1"][DELEGATED_PORTS_ATTRIBUTE]) == [
            {"port": "Inner_out", "superPort": "Feed_in"}
        ]

    def test_a_delegation_key_never_overwrites_a_connection(self):
        """A delegation edge's key holds a ``.``, which no id of a schema-valid DEXPI XML
        document can; JSON ids can, and then the builder refuses rather than let ``add_edge``
        replace the connection's edge."""
        a, a1 = Mixing(id="A", identifier="A"), Mixing(id="A1", identifier="A.1")
        a.subProcessSteps.append(a1)
        clash = _connect(Stream, "delegation.Down", a, a1)
        delegate = MaterialPort(
            id="Down",
            identifier="A.1.down",
            nominalDirection=PortDirection.OUTLET,
            connectorReference=clash,
            superReference=clash.source,
        )
        a1.ports.append(delegate)
        raw = GraphLoader().dexpi_to_graph(
            EngineeringModel(
                conceptualModel=ProcessModel(processSteps=[a], processConnections=[clash])
            )
        )
        with pytest.raises(ValueError, match=re.escape("would share the key 'delegation.Down'")):
            build_process_flow_graph(raw)

    def test_a_delegate_two_steps_compose_under_one_id_is_one_edge(self):
        """The raw graph keys nodes by id, so two ports of one id are one port to it, owned by
        the step that comes first: a connection ending at it ends there, and so does its
        delegation. One edge per delegate keeps every key taken once in the whole graph, which
        a GraphML edge ``id`` has to be."""
        outside, a = Mixing(id="Outside", identifier="OUT"), Mixing(id="A", identifier="A")
        first, second = Mixing(id="A1", identifier="A.1"), Mixing(id="A2", identifier="A.2")
        a.subProcessSteps.extend([first, second])
        feed = _connect(Stream, "Feed", outside, a)
        for step in (first, second):
            step.ports.append(
                MaterialPort(
                    id="Twice",
                    identifier=f"{step.identifier}.in",
                    nominalDirection=PortDirection.INLET,
                    connectorReference=feed,
                    superReference=feed.target,
                )
            )
        model = EngineeringModel(
            conceptualModel=ProcessModel(processSteps=[outside, a], processConnections=[feed])
        )
        graph = get_graph(model, graph_level="process_flow")
        assert [(u, v, key) for key, (u, v, _) in _edges(graph, DELEGATION_KIND).items()] == [
            ("A", "A1", "delegation.Twice")
        ]
        assert graph.number_of_edges() == len({key for *_, key in graph.edges(keys=True)})

    def test_a_port_that_ends_no_connection_is_listed_on_its_owner(self, graph):
        """A port is folded into the edge it ends, so one that ends none would leave no trace:
        A1's delegate is named in ``delegatedPorts`` by id only, and a spare port nowhere."""
        assert json.loads(graph.nodes["A1"][UNCONNECTED_PORTS_ATTRIBUTE]) == [
            {
                "port": "A1_recycle_in",
                "identifier": "M-1.1.R1",
                "nominalDirection": "Inlet",
                "connectorReference": "R1",
                "superReference": "R1_in",
            }
        ]
        # Every port of A and of B ends an edge, so neither carries the attribute.
        assert UNCONNECTED_PORTS_ATTRIBUTE not in graph.nodes["A"]
        assert UNCONNECTED_PORTS_ATTRIBUTE not in graph.nodes["B"]

    def test_an_unconnected_port_keeps_its_roles_and_what_it_composes(self):
        """The CO2 export's shape: a port naming a connection that ends at two other ports. It
        ends no edge, and its owner lists it with everything an edge would have carried."""
        a, b = Mixing(id="A", identifier="A"), Mixing(id="B", identifier="B")
        vent = Role(id="Role_Vent", name="Vent")
        stream = _connect(Stream, "S", a, b)
        a.ports.append(
            MaterialPort(
                id="Spare",
                identifier="A.spare",
                nominalDirection=PortDirection.OUTLET,
                connectorReference=stream,
                performedRoles=[vent],
                persistentIdentifiers=[PersistentIdentifier(id="PI", value="=A:XL9")],
            )
        )
        model = EngineeringModel(
            conceptualModel=ProcessModel(
                processSteps=[a, b], processConnections=[stream], roles=[vent]
            )
        )
        graph = get_graph(model, graph_level="process_flow")
        assert sorted(graph.nodes) == ["A", "B"] and list(_connection_edges(graph)) == ["S"]
        assert json.loads(graph.nodes["A"][UNCONNECTED_PORTS_ATTRIBUTE]) == [
            {
                "port": "Spare",
                "identifier": "A.spare",
                "nominalDirection": "Outlet",
                "persistentIdentifiers": "=A:XL9",
                "connectorReference": "S",
                "roles": ["Vent"],
            }
        ]
        assert UNCONNECTED_PORTS_ATTRIBUTE not in graph.nodes["B"]

    def test_a_detail_is_a_node_whether_or_not_it_owns_ports(self):
        """A detail that owns no port was once no node, and ``portlessElements`` was all
        the graph had of it. It is a node under its step now, with its own data, and the list
        still names it."""
        a, b = Mixing(id="A", identifier="A"), Mixing(id="B", identifier="B")
        agitator = Agitating(id="Agitator", identifier="AG-1", description=MultiLanguageString())
        idle = Agitating(
            id="Idle",
            identifier="AG-2",
            description=MultiLanguageString(),
            shaftPower=[_quantity(7.5, PowerUnit.KILOWATT, "Idle_power")],
        )
        a.processStepDetails.extend([agitator, idle])
        power = _connect(ThermalEnergyFlow, "P", b, a, port_cls=ThermalEnergyPort)
        # Re-home the inlet from the step onto the detail that receives the energy.
        inlet = a.ports.pop()
        agitator.ports.append(inlet)
        model = EngineeringModel(
            conceptualModel=ProcessModel(processSteps=[a, b], processConnections=[power])
        )
        graph = get_graph(model, graph_level="process_flow")
        assert json.loads(graph.graph[PORTLESS_ELEMENTS_ATTRIBUTE]) == ["Idle"]
        for detail in ("Agitator", "Idle"):
            assert graph.nodes[detail][KIND_ATTRIBUTE] == "ProcessStepDetail"
            assert graph.nodes[detail][PARENT_ATTRIBUTE] == "A"
            assert list(graph["A"][detail]) == [f"processStepDetails.{detail}"]
        assert (graph.nodes["Idle"]["shaftPower"], graph.nodes["Idle"]["shaftPower_unit"]) == (
            7.5,
            "Kilowatt",
        )
        assert list(graph["B"]["Agitator"]) == ["P"]
        # Nothing can end at a detail that owns no port: its only edge is its place under A.
        assert graph.degree("Idle") == 1


# ---------------------------------------------------------------------------
# Measurements: what an activity says it measures
# ---------------------------------------------------------------------------


def _measured_plant() -> tuple[EngineeringModel, dict]:
    """Two steps and a stream between them, with a pressure on the stream, on step A and on a
    detail of A; three port-less measurements name one each, and a fourth names nothing."""
    a, b = Mixing(id="A", identifier="A"), Mixing(id="B", identifier="B")

    def pressure(id_: str, value: float) -> list[QualifiedValue]:
        return [_quantity(value, PressureAbsoluteUnit.BAR, id_)]

    a.pressure = pressure("A_pressure", 2.0)
    tray = Agitating(
        id="Tray",
        identifier="T-1",
        description=MultiLanguageString(),
        pressure=pressure("Tray_pressure", 1.5),
    )
    a.processStepDetails.append(tray)
    stream = _connect(Stream, "S", a, b, pressure=pressure("S_pressure", 3.0))

    def measuring(id_: str, **references) -> MeasuringProcessVariable:
        return MeasuringProcessVariable(
            id=id_, identifier=id_, description=MultiLanguageString(), **references
        )

    activities = [
        measuring("PT_A", processStepReference=a, measuredVariableReference=a.pressure[0]),
        measuring(
            "PT_Tray",
            processStepDetailReference=tray,
            measuredVariableReference=tray.pressure[0],
        ),
        measuring("PT_S", connectionReference=stream, measuredVariableReference=stream.pressure[0]),
        measuring("PT_Nothing"),
    ]
    system = InstrumentationSystemActivity(
        id="Loop",
        identifier="P-1",
        description=MultiLanguageString(),
        instrumentationActivities=activities,
    )
    process = ProcessModel(
        processSteps=[a, b],
        processConnections=[stream],
        instrumentationSystemActivities=[system],
    )
    return EngineeringModel(conceptualModel=process), {
        "A": a,
        "B": b,
        "S": stream,
        "PT_A": activities[0],
        "PT_S": activities[2],
    }


@pytest.fixture(scope="module")
def measured() -> nx.MultiDiGraph:
    return get_graph(_measured_plant()[0], graph_level="process_flow")


class TestMeasurements:
    def test_a_port_less_activity_is_a_node(self, measured):
        """An activity that owns no port was once no node at all. It is one now, with the
        system that owns it and the ids it references; ``portlessElements`` still lists it."""
        activities = ["PT_A", "PT_Tray", "PT_S", "PT_Nothing"]
        # The four activities and the tray, a detail that owns no port either. Not the loop
        # that composes the activities: a system has no ports to be without.
        listed = json.loads(measured.graph[PORTLESS_ELEMENTS_ATTRIBUTE])
        assert sorted(listed) == sorted([*activities, "Tray"])
        assert set(listed) <= set(measured.nodes)
        for activity in activities:
            node = measured.nodes[activity]
            assert node[KIND_ATTRIBUTE] == "InstrumentationActivity"
            assert node["label"] == "MeasuringProcessVariable"
            assert node[INSTRUMENTATION_SYSTEM_ATTRIBUTE] == "Loop"
            assert PARENT_ATTRIBUTE not in node
        # The references stay attributes of the node, as on an activity that owns ports.
        assert measured.nodes["PT_A"]["processStepReference"] == "A"
        assert measured.nodes["PT_S"]["connectionReference"] == "S"
        assert measured.nodes["PT_S"]["measuredVariableReference"] == "S_pressure"

    def test_a_measured_step_or_detail_is_one_edge(self, measured):
        assert _without_level(measured["PT_A"]["A"]["measures.PT_A.A"]) == {
            "label": "measures",
            "attr_name": "processStepReference",
            KIND_ATTRIBUTE: MEASURES_KIND,
            MEASURED_PROPERTY_ATTRIBUTE: "pressure",
        }
        assert _without_level(measured["PT_Tray"]["Tray"]["measures.PT_Tray.Tray"]) == {
            "label": "measures",
            "attr_name": "processStepDetailReference",
            KIND_ATTRIBUTE: MEASURES_KIND,
            MEASURED_PROPERTY_ATTRIBUTE: "pressure",
        }
        # The property the edge names is the value's name on the measured node.
        assert (measured.nodes["A"]["pressure"], measured.nodes["Tray"]["pressure"]) == (2.0, 1.5)

    def test_a_measured_connection_is_one_edge_to_each_of_its_ends(self, measured):
        """A connection is an edge, and an edge cannot end at an edge: the measurement has one
        edge to each node the connection runs between, naming the connection and the end."""
        assert {
            key: (u, v, _without_level(data))
            for key, (u, v, data) in _edges(measured, MEASURES_KIND).items()
            if u == "PT_S"
        } == {
            f"measures.PT_S.S.{end}": (
                "PT_S",
                node,
                {
                    "label": "measures",
                    "attr_name": "connectionReference",
                    KIND_ATTRIBUTE: MEASURES_KIND,
                    MEASURED_CONNECTION_ATTRIBUTE: "S",
                    CONNECTION_END_ATTRIBUTE: end,
                    MEASURED_PROPERTY_ATTRIBUTE: "pressure",
                },
            )
            for end, node in (("source", "A"), ("target", "B"))
        }
        # The connection named is the key of its own edge, where the measured value is.
        assert measured["A"]["B"]["S"]["pressure"] == 3.0

    def test_an_activity_that_names_nothing_has_no_measures_edge(self, measured):
        """Its only edge is its place under the loop that composes it; until the system
        was a node it was an isolated one."""
        assert _keys_at(measured, "PT_Nothing") == ["instrumentationActivities.PT_Nothing"]
        assert _hierarchy_into(measured, "PT_Nothing") == {
            "instrumentationActivities.PT_Nothing": "Loop"
        }
        # One stream; the tray under A and the four activities under their loop; four measures.
        assert _edge_kinds(measured) == {"ProcessConnection": 1, "hierarchy": 5, "measures": 4}

    def test_a_connection_between_two_ports_of_one_step_is_measured_by_two_edges(self):
        """Both ends are the same node, so the two edges are parallel and told apart by key."""
        model, objects = _measured_plant()
        loop = _connect(Stream, "Loop_S", objects["A"], objects["A"])
        model.conceptualModel.processConnections.append(loop)
        objects["PT_S"].connectionReference = loop
        graph = get_graph(model, graph_level="process_flow")
        assert sorted(graph["PT_S"]["A"]) == [
            "measures.PT_S.Loop_S.source",
            "measures.PT_S.Loop_S.target",
        ]
        # The value it names is the first stream's, not this connection's: no property is given.
        assert MEASURED_PROPERTY_ATTRIBUTE not in graph["PT_S"]["A"]["measures.PT_S.Loop_S.source"]

    def test_a_reference_to_what_is_no_part_of_the_graph_draws_no_edge(self):
        """A connection that cannot be placed is no edge, so nothing says where it runs; the
        measurement stays a node and keeps the reference as its attribute."""
        model, objects = _measured_plant()
        objects["S"].__dict__["target"] = None
        graph = get_graph(model, graph_level="process_flow")
        assert json.loads(graph.graph[UNPLACED_CONNECTIONS_ATTRIBUTE]) == ["S"]
        # Its place under its loop is its only edge: nothing says where the stream runs.
        assert _keys_at(graph, "PT_S") == ["instrumentationActivities.PT_S"]
        assert graph.nodes["PT_S"]["connectionReference"] == "S"

    def test_a_measured_step_the_model_does_not_hold_is_no_node(self):
        """A step that was not loaded is still named by the measurement; the raw graph holds
        its id as a bare node. No node is invented for it and no edge drawn to it."""
        model, objects = _measured_plant()
        objects["PT_A"].processStepReference = Mixing(id="Elsewhere", identifier="X")
        graph = get_graph(model, graph_level="process_flow")
        assert "Elsewhere" not in graph
        assert _keys_at(graph, "PT_A") == ["instrumentationActivities.PT_A"]
        assert graph.nodes["PT_A"]["processStepReference"] == "Elsewhere"
        assert all(KIND_ATTRIBUTE in data for _, data in graph.nodes(data=True))

    def test_no_property_is_named_for_a_value_whose_id_is_shared(self):
        """A ``QualifiedValue`` id two objects share is flattened onto neither
        (``sharedIds``), so the measured step has no such attribute to name."""
        model, objects = _measured_plant()
        objects["B"].pressure = [_quantity(9.0, PressureAbsoluteUnit.BAR, "A_pressure")]
        graph = get_graph(model, graph_level="process_flow")
        assert json.loads(graph.graph[SHARED_IDS_ATTRIBUTE]) == ["A_pressure"]
        assert "pressure" not in graph.nodes["A"]
        edge = graph["PT_A"]["A"]["measures.PT_A.A"]
        assert MEASURED_PROPERTY_ATTRIBUTE not in edge
        assert edge["attr_name"] == "processStepReference"

    def test_an_activity_that_owns_ports_is_joined_to_what_it_measures_too(self, synthetic):
        """The synthetic fixture's PT-101 owns two information ports and names the feed tray."""
        assert {
            key: (u, v, _without_level(data))
            for key, (u, v, data) in _edges(synthetic, MEASURES_KIND).items()
        } == {
            "measures.Activity_PT101.Detail_FeedTray": (
                "Activity_PT101",
                "Detail_FeedTray",
                {
                    "label": "measures",
                    "attr_name": "processStepDetailReference",
                    KIND_ATTRIBUTE: MEASURES_KIND,
                    MEASURED_PROPERTY_ATTRIBUTE: "pressure",
                },
            )
        }
        assert PORTLESS_ELEMENTS_ATTRIBUTE not in synthetic.graph


# ---------------------------------------------------------------------------
# Instrumentation systems: the loop that composes activities
# ---------------------------------------------------------------------------


def _loop(id_: str, *activities: str, **fields) -> InstrumentationSystemActivity:
    """A system *id_* composing one port-less measurement per id in *activities*."""
    return InstrumentationSystemActivity(
        id=id_,
        identifier=fields.pop("identifier", id_),
        description=MultiLanguageString(),
        instrumentationActivities=[
            MeasuringProcessVariable(id=name, identifier=name, description=MultiLanguageString())
            for name in activities
        ],
        **fields,
    )


def _graph_of_loops(*systems: InstrumentationSystemActivity, **containers) -> nx.MultiDiGraph:
    """The graph of one step and *systems*; *containers* are further lists of the model."""
    process = ProcessModel(
        processSteps=[Mixing(id="A", identifier="A")],
        instrumentationSystemActivities=list(systems),
        **containers,
    )
    return get_graph(EngineeringModel(conceptualModel=process), graph_level="process_flow")


class TestInstrumentationSystems:
    def test_a_system_is_a_node_with_its_own_data(self, synthetic):
        """The loop was once no node: its id, as an attribute of the activity it composes,
        was all the graph had of it, and its identifier and label were in no export."""
        system = dict(synthetic.nodes["InstrumentationSystem_PIC101"])
        # The class's description from the specification, as on every node; not pinned here.
        assert system.pop("label_description").startswith("An InstrumentationSystemActivity is")
        assert _without_level(system) == {
            KIND_ATTRIBUTE: INSTRUMENTATION_SYSTEM_KIND,
            "label": "InstrumentationSystemActivity",
            "labels": "InstrumentationSystemActivity:ConceptualObject",
            "displayName": "Instrumentation System Activity (PIC-101)",
            "identifier": "PIC-101",
            "dexpiLabel": "Feed tray pressure loop",
            "description": "Feed tray pressure loop",
        }

    def test_it_has_one_hierarchy_edge_to_each_activity_it_composes(self, measured):
        """As a step has to its sub-steps and details: labelled ``composition``, keyed by the
        attribute and the child. Nothing owns a system, so it has no owner attribute and no
        edge in."""
        activities = ["PT_A", "PT_Tray", "PT_S", "PT_Nothing"]
        assert {
            key: (u, v, _without_level(data))
            for key, (u, v, data) in _edges(measured, "hierarchy").items()
            if u == "Loop"
        } == {
            f"instrumentationActivities.{activity}": (
                "Loop",
                activity,
                {
                    "label": "composition",
                    "attr_name": "instrumentationActivities",
                    KIND_ATTRIBUTE: "hierarchy",
                },
            )
            for activity in activities
        }
        loop = measured.nodes["Loop"]
        assert loop[KIND_ATTRIBUTE] == INSTRUMENTATION_SYSTEM_KIND
        assert PARENT_ATTRIBUTE not in loop and INSTRUMENTATION_SYSTEM_ATTRIBUTE not in loop
        assert measured.in_degree("Loop") == 0
        # The activities of one loop are its out-neighbours, in model order.
        assert list(measured.successors("Loop")) == activities

    def test_the_edge_and_the_attribute_name_the_same_system(self):
        """The attribute is the form the edge was added beside, and stays: the measurements of
        one loop are found by either, and the two never disagree."""
        graph = _graph_of_loops(_loop("P", "PT_1", "PT_2"), _loop("T", "TT_1"))
        assert {system: list(graph.successors(system)) for system in ("P", "T")} == {
            "P": ["PT_1", "PT_2"],
            "T": ["TT_1"],
        }
        for activity, system in (("PT_1", "P"), ("PT_2", "P"), ("TT_1", "T")):
            assert graph.nodes[activity][INSTRUMENTATION_SYSTEM_ATTRIBUTE] == system
            assert _hierarchy_into(graph, activity) == {
                f"instrumentationActivities.{activity}": system
            }

    @pytest.mark.parametrize("activities", [("PT",), ("PT", "TT")], ids=["one", "several"])
    def test_what_a_system_composes_and_references_is_on_its_node(self, activities):
        """Its ``persistentIdentifiers`` are flattened as on any node, its roles are names and
        its notes ids. Its activities are not: they are the graph's nodes, and flattening them
        would repeat one activity's data on the loop (``instrumentationActivities_identifier``)
        or all of them as one JSON blob (``instrumentationActivities_items``)."""
        role, note = Role(id="Role_arbitrary_id", name="Safeguarding"), Note(id="Note_1")
        loop = _loop(
            "Loop",
            *activities,
            identifier="PSH-33",
            persistentIdentifiers=[
                PersistentIdentifier(id="PID", context="ISO/IEC81346", value="=JA1")
            ],
            performedRoles=[role],
            referencedNotes=[note],
        )
        graph = _graph_of_loops(loop, roles=[role], notes=[note])
        node = graph.nodes["Loop"]
        assert node["identifier"] == "PSH-33"
        assert (node["persistentIdentifiers"], node["persistentIdentifiers_context"]) == (
            "=JA1",
            "ISO/IEC81346",
        )
        assert node["performedRoles"] == '["Safeguarding"]'
        assert node["referencedNotes"] == '["Note_1"]'
        assert not [name for name in node if name.startswith("instrumentationActivities")]
        assert list(graph.successors("Loop")) == list(activities)
        # Every value is a scalar, the lists as JSON: GraphML takes the node whole and gives it
        # back as written.
        normalize_graphml_attributes(graph)
        document = BytesIO()
        nx.write_graphml(graph, document)
        back = nx.read_graphml(BytesIO(document.getvalue()), force_multigraph=True)
        assert dict(back.nodes["Loop"]) == dict(node)
        assert {type(value) for value in node.values()} == {str}

    def test_a_system_that_composes_no_activity_is_an_isolated_node(self):
        """No corpus file has one. It is still an object of the model with data of its own, so
        it is a node, and nothing joins it to anything."""
        graph = _graph_of_loops(_loop("Empty", identifier="FIC-7"))
        assert graph.nodes["Empty"][KIND_ATTRIBUTE] == INSTRUMENTATION_SYSTEM_KIND
        assert graph.nodes["Empty"]["identifier"] == "FIC-7"
        assert graph.degree("Empty") == 0

    def test_a_system_is_never_listed_as_port_less(self):
        """``portlessElements`` names the details and activities that own no port, which their
        classes allow them to own. A system's class has no ports, so listing every system would
        say nothing; the list names what it named before."""
        graph = _graph_of_loops(_loop("Loop", "PT"), _loop("Empty"))
        assert json.loads(graph.graph[PORTLESS_ELEMENTS_ATTRIBUTE]) == ["PT"]
        assert UNCONNECTED_PORTS_ATTRIBUTE not in graph.nodes["Loop"]

    def test_an_activity_two_systems_compose_under_one_id_is_one_edge(self):
        """The raw graph keys nodes by id, so two activities of one id are one node to it,
        owned by the system that comes first, which is the one the attribute has always named.
        One edge per activity keeps every key taken once in the whole graph, which a GraphML
        edge ``id`` has to be; the id is listed as shared."""
        graph = _graph_of_loops(_loop("First", "Twice"), _loop("Second", "Twice"))
        assert graph.nodes["Twice"][INSTRUMENTATION_SYSTEM_ATTRIBUTE] == "First"
        assert _hierarchy_into(graph, "Twice") == {"instrumentationActivities.Twice": "First"}
        assert graph.degree("Second") == 0
        assert json.loads(graph.graph[SHARED_IDS_ATTRIBUTE]) == ["Twice"]
        assert graph.number_of_edges() == len({key for *_, key in graph.edges(keys=True)})

    def test_a_composed_object_that_is_no_node_draws_no_edge(self):
        """The raw graph holds an object it could not give a class as a bare node. A system
        composing one gets no edge to it: ``add_edge`` would otherwise invent the node, with
        no ``kind`` and no class, as a step's hierarchy edge never does either."""
        raw = GraphLoader().dexpi_to_graph(_measured_plant()[0])
        raw.nodes["PT_Nothing"].clear()
        graph = build_process_flow_graph(raw)
        assert "PT_Nothing" not in graph
        assert list(graph.successors("Loop")) == ["PT_A", "PT_Tray", "PT_S"]
        assert all(KIND_ATTRIBUTE in data for _, data in graph.nodes(data=True))

    def test_a_measurement_is_reached_from_its_loop_and_leads_to_what_it_measures(self, measured):
        """What the node is for: from a loop to its measurements to what they measure, by
        traversal alone. Hierarchy first, then ``measures``."""
        reached = {
            (activity, measured_node)
            for activity in measured.successors("Loop")
            for _, measured_node, data in measured.out_edges(activity, data=True)
            if data[KIND_ATTRIBUTE] == MEASURES_KIND
        }
        assert reached == {("PT_A", "A"), ("PT_Tray", "Tray"), ("PT_S", "A"), ("PT_S", "B")}


# ---------------------------------------------------------------------------
# What a document can get wrong
# ---------------------------------------------------------------------------


class TestDefectiveDocuments:
    def test_an_end_no_step_owns_becomes_a_port_node(self):
        """A stream whose target port is owned by nothing still becomes an edge, to the port."""
        a, b = Mixing(id="A", identifier="A"), Mixing(id="B", identifier="B")
        stream = _connect(Stream, "S", a, b)
        b.ports.clear()  # the target port is now referenced by the stream only
        model = EngineeringModel(
            conceptualModel=ProcessModel(processSteps=[a, b], processConnections=[stream])
        )
        graph = get_graph(model, graph_level="process_flow")
        assert list(graph.edges(keys=True)) == [("A", "S_in", "S")]
        assert graph.nodes["S_in"][KIND_ATTRIBUTE] == "Port"
        assert graph.nodes["S_in"]["displayName"] == "Port (S_in)"

    def test_a_connection_without_an_end_is_listed_not_dropped(self):
        a, b = Mixing(id="A", identifier="A"), Mixing(id="B", identifier="B")
        whole = _connect(Stream, "S", a, b)
        half = Stream.model_construct(
            id="Half", identifier="Half", source=whole.source, target=None
        )
        model = EngineeringModel(
            conceptualModel=ProcessModel(processSteps=[a, b], processConnections=[whole, half])
        )
        graph = get_graph(model, graph_level="process_flow")
        assert [k for *_, k in graph.edges(keys=True)] == ["S"]
        assert json.loads(graph.graph[UNPLACED_CONNECTIONS_ATTRIBUTE]) == ["Half"]

    def test_a_hierarchy_key_never_overwrites_a_connection(self):
        """``add_edge`` on a taken key updates that edge in place; the builder refuses instead."""
        a, b = Mixing(id="A", identifier="A"), Mixing(id="B", identifier="B")
        a.subProcessSteps.append(b)
        clash = _connect(Stream, "subProcessSteps.B", a, b)
        raw = GraphLoader().dexpi_to_graph(
            EngineeringModel(
                conceptualModel=ProcessModel(processSteps=[a], processConnections=[clash])
            )
        )
        with pytest.raises(ValueError, match=re.escape("would share the key 'subProcessSteps.B'")):
            build_process_flow_graph(raw)


# ---------------------------------------------------------------------------
# Through the exports: GraphML and the Neo4j CSV
# ---------------------------------------------------------------------------


class TestExports:
    def test_graphml_round_trips_the_connection_ids_as_edge_ids(self, flows):
        document = export_graphml_bytes(flows[0], graph_level="process_flow")
        back = nx.read_graphml(BytesIO(document), force_multigraph=True)
        assert sorted((u, v, k) for u, v, k in back.edges(keys=True)) == [
            ("A", "A1", "delegation.A1_recycle_in"),
            ("A", "A1", "subProcessSteps.A1"),
            ("A", "B", "E1"),
            ("A", "B", "S1"),
            ("A", "B", "S2"),
            ("B", "A", "R1"),
        ]
        assert back["A"]["B"]["S1"]["massFlow"] == 1000.0
        assert back["A"]["B"]["S1"][CONNECTION_ID_ATTRIBUTE] == "S1"
        # The delegation edge comes back whole, its boolean a boolean.
        assert back["A"]["A1"]["delegation.A1_recycle_in"] == {
            "label": "delegation",
            KIND_ATTRIBUTE: DELEGATION_KIND,
            SUPER_PORT_ATTRIBUTE: "R1_in",
            SUB_PORT_ATTRIBUTE: "A1_recycle_in",
            RECIPROCAL_ATTRIBUTE: True,
            "graph_level": "process_flow",
        }

    def test_graphml_round_trips_the_measures_edges(self):
        model, _ = _measured_plant()
        graph = get_graph(model, graph_level="process_flow")
        back = nx.read_graphml(
            BytesIO(export_graphml_bytes(model, graph_level="process_flow")),
            force_multigraph=True,
        )
        assert set(back.nodes) == set(graph.nodes)
        assert {(u, v, k): d for u, v, k, d in back.edges(keys=True, data=True)} == {
            (u, v, k): d for u, v, k, d in graph.edges(keys=True, data=True)
        }
        assert back.nodes["PT_Nothing"][KIND_ATTRIBUTE] == "InstrumentationActivity"

    def test_graphml_carries_a_system_with_its_identifier_and_label(self, data_dir):
        """Through the export: the GraphML of the synthetic fixture held
        the loop's id once, as an attribute of its activity, and neither ``PIC-101`` nor its
        label. Both come back on the loop's own node, with the edge to its activity."""
        model = _load(data_dir, "dexpi_2_0_1/synthetic_process.xml")
        document = export_graphml_bytes(model, graph_level="process_flow")
        assert b"PIC-101" in document
        back = nx.read_graphml(BytesIO(document), force_multigraph=True)
        system = back.nodes["InstrumentationSystem_PIC101"]
        assert (system[KIND_ATTRIBUTE], system["label"]) == (
            INSTRUMENTATION_SYSTEM_KIND,
            "InstrumentationSystemActivity",
        )
        assert (system["identifier"], system["dexpiLabel"], system["description"]) == (
            "PIC-101",
            "Feed tray pressure loop",
            "Feed tray pressure loop",
        )
        owned = back["InstrumentationSystem_PIC101"]["Activity_PT101"]
        assert owned == {
            "instrumentationActivities.Activity_PT101": {
                "label": "composition",
                "attr_name": "instrumentationActivities",
                KIND_ATTRIBUTE: "hierarchy",
                "graph_level": "process_flow",
            }
        }
        # The attribute the edge was added beside comes back too.
        assert (
            back.nodes["Activity_PT101"][INSTRUMENTATION_SYSTEM_ATTRIBUTE]
            == "InstrumentationSystem_PIC101"
        )

    def test_neo4j_records_carry_a_system_and_its_activities(self, data_dir):
        """A loop is a node row labelled by its class, and each activity it composes one
        ``composition`` relationship from it, so the measurements of one loop are a path
        pattern: ``(:InstrumentationSystemActivity)-[:composition]->(m)``."""
        model = _load(data_dir, "dexpi_2_0_1/synthetic_process.xml")
        records = get_neo4j_records(model, graph_level="process_flow")
        system = {r["sourceId"]: r for r in records.nodes}["InstrumentationSystem_PIC101"]
        assert system[":ID"] == "process_flow:InstrumentationSystem_PIC101"
        assert system[":LABEL"].split(";")[0] == "InstrumentationSystemActivity"
        assert (system[KIND_ATTRIBUTE], system["identifier"], system["dexpiLabel"]) == (
            INSTRUMENTATION_SYSTEM_KIND,
            "PIC-101",
            "Feed tray pressure loop",
        )
        assert system["displayName"] == "Instrumentation System Activity (PIC-101)"
        (owned,) = [
            r
            for r in records.relationships
            if r[":START_ID"] == "process_flow:InstrumentationSystem_PIC101"
        ]
        assert (owned[":END_ID"], owned[":TYPE"], owned["attr_name"]) == (
            "process_flow:Activity_PT101",
            "composition",
            "instrumentationActivities",
        )
        assert owned[EDGE_KEY_ATTRIBUTE] == "instrumentationActivities.Activity_PT101"
        # And in the CSV text the bulk importer reads.
        exported = export_neo4j_csv_strings(model, graph_level="process_flow")
        rows = {r["sourceId"]: r for r in csv.DictReader(io.StringIO(exported.nodes_csv))}
        assert rows["InstrumentationSystem_PIC101"]["identifier"] == "PIC-101"
        assert rows["InstrumentationSystem_PIC101"][KIND_ATTRIBUTE] == INSTRUMENTATION_SYSTEM_KIND

    def test_neo4j_records_keep_parallel_edges_apart(self, flows):
        records = get_neo4j_records(flows[0], graph_level="process_flow")
        flows_ab = sorted(
            r[EDGE_KEY_ATTRIBUTE]
            for r in records.relationships
            if (r[":START_ID"], r[":END_ID"]) == ("process_flow:A", "process_flow:B")
        )
        assert flows_ab == ["E1", "S1", "S2"]
        by_key = {r[EDGE_KEY_ATTRIBUTE]: r for r in records.relationships}
        assert by_key["S1"][":TYPE"] == "Stream"
        assert by_key["E1"][":TYPE"] == "ThermalEnergyFlow"
        assert by_key["R1"][":START_ID"] == "process_flow:B"
        assert by_key["subProcessSteps.A1"][":TYPE"] == "composition"
        # A delegation is a relationship type of its own, from the super port's owner.
        delegation = by_key["delegation.A1_recycle_in"]
        assert (delegation[":START_ID"], delegation[":END_ID"], delegation[":TYPE"]) == (
            "process_flow:A",
            "process_flow:A1",
            "delegation",
        )
        assert delegation[RECIPROCAL_ATTRIBUTE] is True
        assert (delegation[SUPER_PORT_ATTRIBUTE], delegation[SUB_PORT_ATTRIBUTE]) == (
            "R1_in",
            "A1_recycle_in",
        )
        assert CONNECTION_ID_ATTRIBUTE not in delegation

    def test_neo4j_records_carry_the_measurements(self):
        records = get_neo4j_records(_measured_plant()[0], graph_level="process_flow")
        nodes = {r["sourceId"]: r for r in records.nodes}
        assert nodes["PT_Nothing"][":ID"] == "process_flow:PT_Nothing"
        assert nodes["PT_S"][":LABEL"].split(";")[0] == "MeasuringProcessVariable"
        measures = {
            r[EDGE_KEY_ATTRIBUTE]: (r[":START_ID"], r[":END_ID"], r["attr_name"])
            for r in records.relationships
            if r[":TYPE"] == "measures"
        }
        assert measures == {
            "measures.PT_A.A": ("process_flow:PT_A", "process_flow:A", "processStepReference"),
            "measures.PT_Tray.Tray": (
                "process_flow:PT_Tray",
                "process_flow:Tray",
                "processStepDetailReference",
            ),
            "measures.PT_S.S.source": (
                "process_flow:PT_S",
                "process_flow:A",
                "connectionReference",
            ),
            "measures.PT_S.S.target": (
                "process_flow:PT_S",
                "process_flow:B",
                "connectionReference",
            ),
        }

    def test_neo4j_csv_carries_the_key_column(self, flows):
        exported = export_neo4j_csv_strings(flows[0], graph_level="process_flow")
        rows = list(csv.DictReader(io.StringIO(exported.relationships_csv)))
        assert csv.DictReader(io.StringIO(exported.relationships_csv)).fieldnames[:5] == [
            ":START_ID",
            ":END_ID",
            ":TYPE",
            "graph_level",
            EDGE_KEY_ATTRIBUTE,
        ]
        assert sorted(r[EDGE_KEY_ATTRIBUTE] for r in rows) == [
            "E1",
            "R1",
            "S1",
            "S2",
            "delegation.A1_recycle_in",
            "subProcessSteps.A1",
        ]
        assert {r[EDGE_KEY_ATTRIBUTE]: r["connectionId"] for r in rows if r["connectionId"]} == {
            "E1": "E1",
            "R1": "R1",
            "S1": "S1",
            "S2": "S2",
        }
        # The CSV is text: the delegation's boolean is lowercase, and empty on every other row.
        assert {r[EDGE_KEY_ATTRIBUTE]: r[RECIPROCAL_ATTRIBUTE] for r in rows if r[":TYPE"]} == {
            "E1": "",
            "R1": "",
            "S1": "",
            "S2": "",
            "delegation.A1_recycle_in": "true",
            "subProcessSteps.A1": "",
        }


# ---------------------------------------------------------------------------
# The real process documents
# ---------------------------------------------------------------------------

#: file, nodes by kind (and in all), edges by kind (and in all), the hierarchy edges by the
#: attribute each stands for, unplaced connections, and why. A hierarchy edge is a step's
#: sub-step or detail, or a system's activity; a consumer that reads every one as "a
#: step contains" tells them apart by ``attr_name``.
#: Before delegation and measures edges, the graph held the connection and hierarchy edges
#: only, and no node for an element that owns no port: 6 nodes and 6 edges, 116 and 227, 112
#: and 230, 40 and 43, 60 and 108. Before system nodes, an instrumentation system was no node,
#: and no edge joined it to its activities: 6 and 8, 120 and 241, 116 and 247, 40 and 43, 60
#: and 126. Each system adds one node, and each activity it composes one hierarchy edge.
REAL_DOCUMENTS = [
    pytest.param(
        "dexpi_2_0_1/synthetic_process.xml",
        (
            {
                "ProcessStep": 4,
                "ProcessStepDetail": 1,
                "InstrumentationActivity": 1,
                "InstrumentationSystemActivity": 1,
            },
            7,
        ),
        ({"ProcessConnection": 4, "hierarchy": 3, "delegation": 1, "measures": 1}, 9),
        {"subProcessSteps": 1, "processStepDetails": 1, "instrumentationActivities": 1},
        [],
        # Feed, column, stripping section (a sub-step) and sink; the feed tray detail and the
        # PT-101 activity own ports. Two streams and two information flows. Hierarchy: the
        # sub-step and the detail. One delegation: the stripping section's feed port delegates
        # the column's. One measures edge: PT-101 names the feed tray, whose pressure it reads.
        # The loop PIC-101 is a node (+1) with a hierarchy edge to PT-101 (+1).
        id="synthetic-2.0.1",
    ),
    pytest.param(
        "dexpi_process_examples/CO2 sequestration plant - Oslo/CO2TerminalExample.xml",
        (
            {
                "ProcessStep": 109,
                "Port": 7,
                "InstrumentationActivity": 4,
                "InstrumentationSystemActivity": 3,
            },
            123,
        ),
        ({"ProcessConnection": 121, "hierarchy": 110, "delegation": 8, "measures": 6}, 245),
        {"subProcessSteps": 106, "instrumentationActivities": 4},
        ["C18"],
        # 122 streams. The three TransportingFluidsInPiping steps name no DEXPI class and are not
        # loaded, so the 7 streams ending at their ports end at Port nodes instead; C18's target
        # SplittingMaterial7_XL1 exists nowhere in the file, so C18 cannot be drawn.
        # Its four measurements own no port and are nodes (+4). Two of them name the
        # step they measure (one edge each) and two a stream (two edges each, to its two ends):
        # 6 measures edges. 8 delegates are loaded -- the other 3 are ports of the piping steps
        # that are not -- so 8 delegation edges.
        # Its three systems PSH, TSHL and LSHL are nodes (+3), and the four measurements
        # they compose (two, one and one) have a hierarchy edge each (+4, beside the 106 from
        # a step to a sub-step).
        id="co2",
    ),
    pytest.param(
        "dexpi_process_examples/CO2 sequestration plant - Oslo/CO2TerminalExample-corrected.xml",
        (
            {"ProcessStep": 112, "InstrumentationActivity": 4, "InstrumentationSystemActivity": 3},
            119,
        ),
        ({"ProcessConnection": 121, "hierarchy": 113, "delegation": 11, "measures": 6}, 251),
        {"subProcessSteps": 109, "instrumentationActivities": 4},
        ["C18"],
        # The corrected file loads the three piping steps, so every end has an owner; C18's
        # dangling target is still there. Two pairs of steps carry two streams each. The same
        # four measurements and their 6 measures edges; all 11 delegates, so 11 delegation edges.
        # The same three systems (+3 nodes) and four hierarchy edges (+4, beside 109).
        id="co2-corrected",
    ),
    pytest.param(
        "dexpi_process_examples/Tennessee Eastman - Semantum export/"
        "TennesseeEastman-vpd-enriched.xml",
        ({"ProcessStep": 40}, 40),
        ({"ProcessConnection": 43}, 43),
        {},
        [],
        # A flat model: 42 streams and one mechanical energy flow, no sub-steps, no delegated
        # port and no instrumentation.
        id="tennessee-eastman",
    ),
    pytest.param(
        "exports/bpmn2dexpi/process-model-dexpi.xml",
        ({"ProcessStep": 60}, 60),
        ({"ProcessConnection": 59, "hierarchy": 49, "delegation": 18}, 126),
        {"subProcessSteps": 49},
        [],
        # 54 streams and five energy flows (two electrical, two thermal, one mechanical); 49 of
        # the 60 steps are sub-steps. Each of their 18 delegated ports ends a connection inside
        # its step, so it is an end of one of the 59 connection edges, and each is also one
        # delegation edge from the step whose port it delegates. No instrumentation.
        id="bpmn2dexpi",
    ),
]


@pytest.mark.parametrize(("path", "nodes", "edges", "hierarchy", "unplaced"), REAL_DOCUMENTS)
def test_real_documents_build(data_dir, path, nodes, edges, hierarchy, unplaced):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = load_xml_file(data_dir / path, strict=False)
    graph = get_graph(model, graph_level="process_flow")

    kinds: dict[str, int] = {}
    for _, data in graph.nodes(data=True):
        kinds[data[KIND_ATTRIBUTE]] = kinds.get(data[KIND_ATTRIBUTE], 0) + 1
    assert (kinds, graph.number_of_nodes()) == nodes
    assert (_edge_kinds(graph), graph.number_of_edges()) == edges
    by_attribute: dict[str, int] = {}
    for *_, data in _edges(graph, "hierarchy").values():
        by_attribute[data["attr_name"]] = by_attribute.get(data["attr_name"], 0) + 1
    assert by_attribute == hierarchy
    # Every system of the model is a node, and every activity it composes an edge from it.
    systems = getattr(model.conceptualModel, "instrumentationSystemActivities", [])
    assert {
        (u, v)
        for u, v, data in _edges(graph, "hierarchy").values()
        if data["attr_name"] == "instrumentationActivities"
    } == {
        (system.id, activity.id)
        for system in systems
        for activity in system.instrumentationActivities
    }
    assert kinds.get(INSTRUMENTATION_SYSTEM_KIND, 0) == len(systems)
    listed = graph.graph.get(UNPLACED_CONNECTIONS_ATTRIBUTE)
    assert (json.loads(listed) if listed else []) == unplaced
    # The level is on every node and edge, the delegation and measures kinds too: it is stamped
    # last.
    assert {data["graph_level"] for _, data in graph.nodes(data=True)} == {"process_flow"}
    assert {data["graph_level"] for *_, data in graph.edges(data=True)} == {"process_flow"}

    # Every connection of the model is an edge keyed by its id, or listed as unplaced.
    process = model.conceptualModel
    keys = set(_connection_edges(graph))
    assert {c.id for c in process.processConnections} == keys | set(unplaced)

    # And the whole graph can be written: GraphML refuses a document over one non-scalar value,
    # the Neo4j export over an id containing ':'. It comes back from GraphML with every edge
    # under its key, and every key is taken once in the whole graph, not only between two nodes.
    normalize_graphml_attributes(graph)
    stream = BytesIO()
    nx.write_graphml(graph, stream)
    back = nx.read_graphml(BytesIO(stream.getvalue()), force_multigraph=True)
    all_keys = [key for *_, key in graph.edges(keys=True)]
    assert len(set(all_keys)) == len(all_keys)
    assert sorted(back.edges(keys=True)) == sorted(graph.edges(keys=True))
    assert set(back.nodes) == set(graph.nodes)
    records = get_neo4j_records(model, graph_level="process_flow")
    assert len(records.nodes) == graph.number_of_nodes()
    assert sorted(r[EDGE_KEY_ATTRIBUTE] for r in records.relationships) == sorted(all_keys)
    assert {
        kind: sum(r[":TYPE"] == kind for r in records.relationships)
        for kind in (DELEGATION_KIND, MEASURES_KIND)
    } == {kind: edges[0].get(kind, 0) for kind in (DELEGATION_KIND, MEASURES_KIND)}


#: file; nodes listing delegates, delegates, how many of those end a connection; edge ends
#: naming the port they delegate, edge ends listing their delegates; delegation edges and how
#: many of them the super port lists back; port-less elements.
DELEGATION = [
    pytest.param(
        "dexpi_2_0_1/synthetic_process.xml",
        (1, 1, 0),
        (0, 1),
        (1, 1),
        [],
        # The stripping section's feed port delegates the column's, and ends nothing.
        id="synthetic-2.0.1",
    ),
    pytest.param(
        "dexpi_process_examples/CO2 sequestration plant - Oslo/CO2TerminalExample.xml",
        (7, 8, 0),
        (0, 7),
        (8, 6),
        ["PSHB30", "PSHL33VA001", "TSHLB36", "LSHL33VA001"],
        id="co2",
    ),
    pytest.param(
        "dexpi_process_examples/CO2 sequestration plant - Oslo/CO2TerminalExample-corrected.xml",
        (10, 11, 0),
        (0, 7),
        # One edge per delegate. 9 of the 11 are listed back by their super port; the valves
        # B20 and B21 name ports of TransportingFluids1 that do not list them. (The file's one
        # subReference entry that is not answered by a superReference draws no edge.)
        (11, 9),
        # Four measurements own no port: they name the step or connection they measure
        # (processStepReference, connectionReference).
        ["PSHB30", "PSHL33VA001", "TSHLB36", "LSHL33VA001"],
        # One pattern: none of the 11 delegates ends a connection. Each only takes part in its
        # super port's, so each is listed by its owner; and 7 edges end at a port that lists
        # delegates of its own (9 of the 11 are listed back by their super port, and not every
        # super port ends a connection that could be placed).
        id="co2-corrected",
    ),
    pytest.param(
        "dexpi_process_examples/Tennessee Eastman - Semantum export/"
        "TennesseeEastman-vpd-enriched.xml",
        (0, 0, 0),
        (0, 0),
        (0, 0),
        [],
        id="tennessee-eastman",
    ),
    pytest.param(
        "exports/bpmn2dexpi/process-model-dexpi.xml",
        (18, 18, 18),
        (18, 18),
        (18, 18),
        [],
        # The other pattern: every one of the 18 delegates is itself the end of a connection
        # inside its step, another connection than the one its super port ends outside it.
        id="bpmn2dexpi",
    ),
]


@pytest.mark.parametrize(
    ("path", "delegates", "edge_ends", "delegation_edges", "portless"), DELEGATION
)
def test_real_documents_keep_delegation_and_port_less_elements(
    data_dir, path, delegates, edge_ends, delegation_edges, portless
):
    """Every delegate is one delegation edge from the node owning its super port, and is still
    listed by the node that owns it with the port it delegates; every detail or activity that
    owns no port is a node, and is still listed in ``portlessElements``."""
    model = _load(data_dir, path)
    graph = get_graph(model, graph_level="process_flow")

    listed = {
        node: json.loads(data[DELEGATED_PORTS_ATTRIBUTE])
        for node, data in graph.nodes(data=True)
        if DELEGATED_PORTS_ATTRIBUTE in data
    }
    pairs = [(node, pair["port"], pair["superPort"]) for node in listed for pair in listed[node]]
    connections = _connection_edges(graph).values()
    ends = {
        data[f"{end}Port"]: key
        for key, (*_, data) in _connection_edges(graph).items()
        for end in _ENDS
    }
    assert (len(listed), len(pairs), sum(port in ends for _, port, _ in pairs)) == delegates
    assert (
        sum(f"{end}PortSuperReference" in data for *_, data in connections for end in _ENDS),
        sum(f"{end}PortSubReference" in data for *_, data in connections for end in _ENDS),
    ) == edge_ends

    # Against the model: exactly its ports with a super port, each under the node owning it.
    owners = port_owners(model)
    expected = sorted(
        (owners[id(port)][0].id, port.id, port.superReference.id)
        for port in get_all_instances_in_model(model, (Port,))
        if port.__dict__.get("superReference") is not None and id(port) in owners
    )
    assert sorted(pairs) == expected
    # Each entry names the node owning the super port, as the model has it.
    by_id = {port.id: port for port in get_all_instances_in_model(model, (Port,))}
    for entries in listed.values():
        for pair in entries:
            assert pair["superPortOwner"] == owners[id(by_id[pair["superPort"]])][0].id
            assert pair["superPortOwner"] in graph.nodes
    # A delegate that ends a connection ends another one than its super port does.
    for _, port, super_port in pairs:
        if port in ends and super_port in ends:
            assert ends[port] != ends[super_port]

    # Each delegate is reachable from its super port's owner by one edge of a kind of its own:
    # from that owner to the delegate's, keyed by the delegate, naming both ports.
    drawn = _edges(graph, DELEGATION_KIND)
    assert {
        key: (u, v, data[SUPER_PORT_ATTRIBUTE], data[SUB_PORT_ATTRIBUTE])
        for key, (u, v, data) in drawn.items()
    } == {
        f"delegation.{port}": (owners[id(by_id[super_port])][0].id, node, super_port, port)
        for node, port, super_port in pairs
    }
    assert all(data["label"] == DELEGATION_KIND for *_, data in drawn.values())
    assert not set(drawn) & {
        connection.id for connection in model.conceptualModel.processConnections
    }
    assert (
        len(drawn),
        sum(data[RECIPROCAL_ATTRIBUTE] for *_, data in drawn.values()),
    ) == delegation_edges
    # ``reciprocal`` is the model's: whether the super port lists the delegate back.
    for *_, data in drawn.values():
        listed_back = any(
            sub is by_id[data[SUB_PORT_ATTRIBUTE]]
            for sub in by_id[data[SUPER_PORT_ATTRIBUTE]].subReference
        )
        assert data[RECIPROCAL_ATTRIBUTE] is listed_back

    reported = graph.graph.get(PORTLESS_ELEMENTS_ATTRIBUTE)
    assert (json.loads(reported) if reported else []) == portless
    assert {graph.nodes[element][KIND_ATTRIBUTE] for element in portless} <= {
        "InstrumentationActivity"
    }


_CO2 = "dexpi_process_examples/CO2 sequestration plant - Oslo"

#: The CO2 terminal export's four measurements, in both files: the node measured, the reference
#: that names it, the measured connection and its end, and the measured property with its value.
CO2_MEASUREMENTS = {
    "measures.PSHB30.B30.source": (
        ("PSHB30", "MixingSimpleB12"),
        ("connectionReference", "B30", "source"),
        ("pressure", 10.0, "Megapascal"),
    ),
    "measures.PSHB30.B30.target": (
        ("PSHB30", "ShuttingOffFlowB11"),
        ("connectionReference", "B30", "target"),
        ("pressure", 10.0, "Megapascal"),
    ),
    "measures.TSHLB36.B36.source": (
        ("TSHLB36", "MixingSimpleB9"),
        ("connectionReference", "B36", "source"),
        ("temperature", 45.0, "DegreeCelsius"),
    ),
    "measures.TSHLB36.B36.target": (
        ("TSHLB36", "ShuttingOffFlowB13"),
        ("connectionReference", "B36", "target"),
        ("temperature", 45.0, "DegreeCelsius"),
    ),
    "measures.PSHL33VA001.StoringInPressureVessel1": (
        ("PSHL33VA001", "StoringInPressureVessel1"),
        ("processStepReference", None, None),
        ("pressure", 5.0, "Megapascal"),
    ),
    "measures.LSHL33VA001.StoringInPressureVessel1": (
        ("LSHL33VA001", "StoringInPressureVessel1"),
        ("processStepReference", None, None),
        ("level", 1000.0, "Millimetre"),
    ),
}

#: The export's three instrumentation systems, in both files, and the measurements each composes.
CO2_LOOPS = {"PSH": ["PSHB30", "PSHL33VA001"], "TSHL": ["TSHLB36"], "LSHL": ["LSHL33VA001"]}


@pytest.mark.parametrize(
    "name", ["CO2TerminalExample.xml", "CO2TerminalExample-corrected.xml"], ids=["co2", "corrected"]
)
def test_the_co2_measurements_are_joined_to_what_they_measure(data_dir, name):
    """The export's four ``MeasuringProcessVariable`` s own no port. They were once ids in
    ``portlessElements`` and nothing else; now each is a node with an edge to the step it names,
    or to both ends of the stream it names, and the edge says which property it reads."""
    graph = get_graph(_load(data_dir, f"{_CO2}/{name}"), graph_level="process_flow")
    measures = _edges(graph, MEASURES_KIND)
    assert {
        key: (
            (u, v),
            (
                data["attr_name"],
                data.get(MEASURED_CONNECTION_ATTRIBUTE),
                data.get(CONNECTION_END_ATTRIBUTE),
            ),
        )
        for key, (u, v, data) in measures.items()
    } == {key: expected[:2] for key, expected in CO2_MEASUREMENTS.items()}

    connections = _connection_edges(graph)
    for key, (_activity, measured, data) in measures.items():
        name_, value, unit = CO2_MEASUREMENTS[key][2]
        assert data[MEASURED_PROPERTY_ATTRIBUTE] == name_
        # The property is on the measured element: the node, or the measured connection's edge,
        # which runs between the two nodes the measurement's edges end at.
        if MEASURED_CONNECTION_ATTRIBUTE in data:
            source, target, element = connections[data[MEASURED_CONNECTION_ATTRIBUTE]]
            assert measured == {"source": source, "target": target}[data[CONNECTION_END_ATTRIBUTE]]
        else:
            element = graph.nodes[measured]
        assert (element[name_], element[f"{name_}{UNIT_ATTRIBUTE_SUFFIX}"]) == (value, unit)

    # Every activity names the system that owns it, and none has a parent.
    activities = {
        node: data
        for node, data in graph.nodes(data=True)
        if data[KIND_ATTRIBUTE] == "InstrumentationActivity"
    }
    assert {node: data[INSTRUMENTATION_SYSTEM_ATTRIBUTE] for node, data in activities.items()} == {
        activity: loop for loop, owned in CO2_LOOPS.items() for activity in owned
    }
    assert not [node for node, data in activities.items() if PARENT_ATTRIBUTE in data]


@pytest.mark.parametrize(
    "name", ["CO2TerminalExample.xml", "CO2TerminalExample-corrected.xml"], ids=["co2", "corrected"]
)
def test_the_co2_loops_are_nodes_over_their_measurements(data_dir, name):
    """The export has three systems for its four measurements. "Which measurements
    belong to one loop" was a property match on ``instrumentationSystemActivity``, the kind of
    join an edge replaced for delegation; it is the out-neighbours of the loop's node
    now. The file gives a system an id and nothing else (no ``Identifier``), so the node holds its class and a caption made from the id."""
    graph = get_graph(_load(data_dir, f"{_CO2}/{name}"), graph_level="process_flow")
    loops = {
        node: data
        for node, data in graph.nodes(data=True)
        if data[KIND_ATTRIBUTE] == INSTRUMENTATION_SYSTEM_KIND
    }
    assert {loop: list(graph.successors(loop)) for loop in loops} == CO2_LOOPS
    for loop, data in loops.items():
        assert graph.in_degree(loop) == 0
        assert data["label"] == "InstrumentationSystemActivity"
        assert data["displayName"] == f"Instrumentation System Activity ({loop})"
        assert "identifier" not in data and "dexpiLabel" not in data
    # The edge is the attribute's: each measurement's only edge in is from the loop it names.
    for loop, owned in CO2_LOOPS.items():
        for activity in owned:
            assert graph.nodes[activity][INSTRUMENTATION_SYSTEM_ATTRIBUTE] == loop
            assert [(u, key) for u, _, key in graph.in_edges(activity, keys=True)] == [
                (loop, f"instrumentationActivities.{activity}")
            ]
    # The two pressure switches of PSH, and what each measures, by traversal alone.
    assert {
        (activity, data.get(MEASURED_CONNECTION_ATTRIBUTE) or measured)
        for activity in graph.successors("PSH")
        for _, measured, data in graph.out_edges(activity, data=True)
        if data[KIND_ATTRIBUTE] == MEASURES_KIND
    } == {("PSHB30", "B30"), ("PSHL33VA001", "StoringInPressureVessel1")}


def test_a_real_flow_is_followed_into_the_sub_step_in_one_hop(data_dir):
    """What the attributes could not do: Stream1 ends at a port of StoringFluids1, and
    that port's delegate is on a step inside it. The delegation edge that names the port the
    stream ends at leads there, by traversal alone."""
    graph = get_graph(
        _load(data_dir, f"{_CO2}/CO2TerminalExample-corrected.xml"), graph_level="process_flow"
    )
    stream = graph["Ship"]["StoringFluids1"]["Stream1"]
    assert [
        (inner, data[SUB_PORT_ATTRIBUTE])
        for _, inner, data in graph.out_edges("StoringFluids1", data=True)
        if data[KIND_ATTRIBUTE] == DELEGATION_KIND
        and data[SUPER_PORT_ATTRIBUTE] == stream["targetPort"]
    ] == [("TransportingFluidsInPiping1", "TransportingFluidsInPiping1_XL1")]
    # The step it leads to is a sub-step of the one the stream ends at.
    assert graph.nodes["TransportingFluidsInPiping1"][PARENT_ATTRIBUTE] == "StoringFluids1"


@pytest.mark.parametrize(
    ("path", "delegates", "super_ports_ending_an_edge"),
    [
        (f"{_CO2}/CO2TerminalExample.xml", 8, 5),
        (f"{_CO2}/CO2TerminalExample-corrected.xml", 11, 8),
        ("exports/bpmn2dexpi/process-model-dexpi.xml", 18, 18),
    ],
    ids=["co2", "co2-corrected", "bpmn2dexpi"],
)
def test_a_super_port_that_ends_no_connection_still_has_its_owner(
    data_dir, path, delegates, super_ports_ending_an_edge
):
    """A super port is an edge's end only where a connection ends at it, and three of the CO2
    export's end none: their ids occurred nowhere in the graph but in ``delegatedPorts``, so
    nothing said which step the delegate stands in for. ``superPortOwner`` says it for every
    one, whether or not an edge does too."""
    graph = get_graph(_load(data_dir, path), graph_level="process_flow")
    ends = {data[f"{end}Port"] for *_, data in _connection_edges(graph).values() for end in _ENDS}
    entries = [
        entry
        for _, data in graph.nodes(data=True)
        if DELEGATED_PORTS_ATTRIBUTE in data
        for entry in json.loads(data[DELEGATED_PORTS_ATTRIBUTE])
    ]
    assert (len(entries), sum(entry["superPort"] in ends for entry in entries)) == (
        delegates,
        super_ports_ending_an_edge,
    )
    assert all(entry["superPortOwner"] in graph.nodes for entry in entries)


@pytest.mark.parametrize(
    ("path", "ports", "unconnected", "delegates_among_them"),
    [
        (f"{_CO2}/CO2TerminalExample.xml", 273, 45, 8),
        (f"{_CO2}/CO2TerminalExample-corrected.xml", 283, 48, 11),
        ("exports/bpmn2dexpi/process-model-dexpi.xml", 118, 0, 0),
    ],
    ids=["co2", "co2-corrected", "bpmn2dexpi"],
)
def test_every_port_of_a_real_document_is_an_edges_end_or_listed_on_its_owner(
    data_dir, path, ports, unconnected, delegates_among_them
):
    """A port is on the graph folded into the edge it ends, or in its owner's
    ``unconnectedPorts``: never both, and never neither. Before the list, 34 of the corrected
    CO2 export's ports -- the 37 that end nothing and are no delegate, less 3 a delegate names
    as its super port -- occurred nowhere in the graph, their ``nominalDirection`` with them."""
    model = _load(data_dir, path)
    graph = get_graph(model, graph_level="process_flow")
    owners = port_owners(model)
    in_model = {port.id: port for port in get_all_instances_in_model(model, (Port,))}
    ends = {data[f"{end}Port"] for *_, data in _connection_edges(graph).values() for end in _ENDS}
    listed = {
        entry["port"]: (node, entry)
        for node, data in graph.nodes(data=True)
        if UNCONNECTED_PORTS_ATTRIBUTE in data
        for entry in json.loads(data[UNCONNECTED_PORTS_ATTRIBUTE])
    }
    delegates = {
        entry["port"]
        for _, data in graph.nodes(data=True)
        if DELEGATED_PORTS_ATTRIBUTE in data
        for entry in json.loads(data[DELEGATED_PORTS_ATTRIBUTE])
    }
    assert (len(in_model), len(listed), len(set(listed) & delegates)) == (
        ports,
        unconnected,
        delegates_among_them,
    )
    assert not set(listed) & ends
    assert set(listed) | (ends & set(in_model)) == set(in_model)
    for port_id, (node, entry) in listed.items():
        port = in_model[port_id]
        assert owners[id(port)][0].id == node
        assert entry["nominalDirection"] == port.nominalDirection.value


@pytest.mark.parametrize(
    ("name", "shared"),
    [
        ("TennesseeEastman-vpd-enriched.xml", [f"QualifiedValue{n}" for n in range(1, 5)]),
        ("TennesseeEastman-vpd-enriched-corrected.xml", []),
    ],
    ids=["raw", "corrected"],
)
def test_a_flattened_value_is_its_owners_own(data_dir, name, shared):
    """The raw export gives 35 QualifiedValues 4 ids, which the raw graph merges into 4 nodes:
    flattened, each step showed whichever value was written last (a duty of 65.7 DegreeCelsius
    on a step whose model says -2140.6 kW). Such ids are listed and flattened onto no owner;
    every value that is flattened is the owner's own, compared with the model."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = load_xml_file(
            data_dir / "dexpi_process_examples" / "Tennessee Eastman - Semantum export" / name,
            strict=False,
        )
    graph = get_graph(model, graph_level="process_flow")
    listed = graph.graph.get(SHARED_IDS_ATTRIBUTE)
    assert (json.loads(listed) if listed else []) == shared

    edges = {key: data for *_, key, data in graph.edges(keys=True, data=True)}
    owners = [
        (obj, graph.nodes[obj.id] if obj.id in graph else edges.get(obj.id))
        for obj in get_all_instances_in_model(model.conceptualModel)
        if isinstance(obj, ProcessStep | ProcessConnection)
    ]
    flattened = absent = 0
    for obj, attributes in owners:
        assert attributes is not None, obj.id
        for name_, values in get_composition_attributes(obj).items():
            if not (isinstance(values, list) and len(values) == 1):
                continue
            (value,) = values
            if not isinstance(value, QualifiedValue):
                continue
            if value.id in shared:
                assert name_ not in attributes, (obj.id, name_)
                absent += 1
            else:
                assert attributes[name_] == getattr(value.value, "value", value.value)
                flattened += 1
    assert (flattened, absent) == ((0, 33) if shared else (33, 0))


def test_real_parallel_streams_survive(data_dir):
    """The corrected CO2 file has two pairs of steps joined by two streams each."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = load_xml_file(
            data_dir
            / "dexpi_process_examples"
            / "CO2 sequestration plant - Oslo"
            / "CO2TerminalExample-corrected.xml",
            strict=False,
        )
    graph = get_graph(model, graph_level="process_flow")
    assert sorted(graph["Ship"]["StoringFluids1"]) == ["Stream1", "Stream2"]
    assert sorted(graph["TransportingFluids1"]["StoringFluids1"]) == ["A101", "A102"]
    records = get_neo4j_records(model, graph_level="process_flow")
    ship = sorted(
        r[EDGE_KEY_ATTRIBUTE]
        for r in records.relationships
        if r[":START_ID"] == "process_flow:Ship" and r[":END_ID"] == "process_flow:StoringFluids1"
    )
    assert ship == ["Stream1", "Stream2"]
