"""describe_item on the objects of a DEXPI process model.

Before, ``describe_item`` answered from the piping view only, so an agent building a block flow
diagram through MCP could not ask what it had built: a step was "a Source, which has no piping
nodes". The records are held here to the model by an independent walk -- each connection's own
``source`` and ``target``, compared by identity -- over the synthetic 2.0.1 fixture and two real
process documents loaded leniently.

A port's ``delegation`` and a step's ``parent_step`` (P3) are held to the model the same
way, and ``problems`` to what ``pydexpi_process_port_delegation_consistent`` reports.
"""

from __future__ import annotations

import json

import pytest

pytest.importorskip(
    "mcp.server.mcpserver",
    reason="MCP server tests require the 'mcp' extra, mcp>=2.3 (pip install pydexpi[mcp])",
)


from pydexpi.mcp_server.access import FileAccess
from pydexpi.mcp_server.server import create_server
from pydexpi.mcp_server.tools.process_discovery import MAX_CONFLICTS, PORT_ORDER, _bounded
from pydexpi.pydexpi_classes.pydexpi_classes import (
    ListOfMaterialComponents,
    MaterialState,
    ProcessConnection,
    PureMaterialComponent,
    Stream,
)
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from pydexpi.toolkits.process_hierarchy import model_ports
from pydexpi.toolkits.process_toolkit import port_slot
from pydexpi.validation import validate

SYNTHETIC = "dexpi_2_0_1/synthetic_process.xml"
DOCUMENTS = [
    SYNTHETIC,
    "dexpi_process_examples/CO2 sequestration plant - Oslo/CO2TerminalExample-corrected.xml",
    "exports/bpmn2dexpi/process-model-dexpi.xml",
]


def _call_tool(mcp, name: str, **kwargs):
    return json.loads(mcp._tool_manager._tools[name].fn(**kwargs))


def _loaded(data_dir, path: str):
    mcp, sessions = create_server(FileAccess.unrestricted())
    loaded = _call_tool(
        mcp, "load_dexpi_xml_file", path=str(data_dir / path), strict=False, include_graphml=False
    )
    model = sessions.resolve_model(loaded["model_id"]).model
    return mcp, loaded["model_id"], model


def _describe(mcp, mid, object_id):
    return _call_tool(mcp, "describe_item", object_id=object_id, model_id=mid)


@pytest.fixture
def synthetic(data_dir):
    return _loaded(data_dir, SYNTHETIC)


@pytest.mark.parametrize("path", DOCUMENTS, ids=["synthetic", "co2-corrected", "bpmn2dexpi"])
def test_every_port_owner_and_connection_agrees_with_the_model(data_dir, path):
    mcp, mid, model = _loaded(data_dir, path)
    instances = get_all_instances_in_model(model)
    connections = [c for c in instances if isinstance(c, ProcessConnection)]
    owners = [o for o in instances if port_slot(o) is not None]
    owner_of = {
        id(port): owner for owner in owners for port in getattr(owner, port_slot(owner)) or []
    }
    assert owners and connections

    for owner in owners:
        described = _describe(mcp, mid, owner.id)
        assert described["kind"] == "port_owner"
        assert described["port_order"] == PORT_ORDER
        ports = getattr(owner, port_slot(owner)) or []
        assert [p["port"]["id"] for p in described["ports"]] == [p.id for p in ports]
        for record, port in zip(described["ports"], ports, strict=True):
            ending = [
                (c, end)
                for c in connections
                for end in ("source", "target")
                if c.__dict__.get(end) is port
            ]
            if ending:
                connection, end = ending[0]
                assert (record["connection"]["id"], record["end"]) == (connection.id, end)
            else:
                assert (record["connection"], record["end"]) == (None, None)

    for connection in connections:
        described = _describe(mcp, mid, connection.id)
        assert described["kind"] == "connection"
        for end in ("source", "target"):
            port = connection.__dict__.get(end)
            if port is None:
                assert described[end]["port"] is None
                continue
            assert described[end]["port"]["id"] == port.id
            owner = owner_of.get(id(port))
            assert (described[end]["owner"] or {}).get("id") == (owner.id if owner else None)


class TestSyntheticFixture:
    def test_a_step_lists_its_ports_sub_steps_and_details(self, synthetic):
        mcp, mid, _model = synthetic
        column = _describe(mcp, mid, "Step_Column")
        feed, bottoms = column["ports"]
        assert (feed["identifier"], feed["direction"], feed["roles"]) == ("N2", "Inlet", ["Feed"])
        assert (feed["connection"]["id"], feed["end"]) == ("Stream_Feed", "target")
        assert feed["material_template"]["id"] == "MaterialTemplate_Feed"
        assert [p["id"] for p in feed["sub_ports"]] == ["Port_StrippingFeed"]
        assert (bottoms["connection"]["id"], bottoms["end"]) == ("Stream_Bottoms", "source")
        assert [s["id"] for s in column["sub_steps"]] == ["Step_StrippingSection"]
        assert [d["id"] for d in column["details"]] == ["Detail_FeedTray"]

    def test_a_delegated_port_names_its_super_port_and_ends_no_connection(self, synthetic):
        mcp, mid, _model = synthetic
        delegate = _describe(mcp, mid, "Port_StrippingFeed")
        assert delegate["kind"] == "port"
        assert delegate["owner"]["id"] == "Step_StrippingSection"
        assert delegate["super_port"]["id"] == "Port_ColumnFeed"
        assert (delegate["connection"], delegate["end"]) == (None, None)
        # It takes part in its super port's stream, which it names as its connector.
        assert delegate["connector_reference"] == "Stream_Feed"

    def test_a_detail_and_an_activity_own_ports(self, synthetic):
        mcp, mid, _model = synthetic
        tray = _describe(mcp, mid, "Detail_FeedTray")
        assert [p["port"]["id"] for p in tray["ports"]] == ["Port_TraySignal"]
        assert "sub_steps" not in tray
        activity = _describe(mcp, mid, "Activity_PT101")
        assert [(p["port"]["id"], p["end"]) for p in activity["ports"]] == [
            ("Port_TransmitterIn", "target"),
            ("Port_TransmitterOut", "source"),
        ]

    def test_a_stream_carries_its_material_and_the_component_order(self, synthetic):
        mcp, mid, model = synthetic
        stream = _describe(mcp, mid, "Stream_Feed")
        material = stream["material"]
        assert material["template"]["id"] == "MaterialTemplate_Feed"
        assert material["state"]["id"] == "MaterialState_Feed"
        template = next(
            t for t in model.conceptualModel.materialTemplates if t.id == "MaterialTemplate_Feed"
        )
        assert [c["id"] for c in material["component_order"]] == [
            c.id for c in template.listOfComponents.component
        ]
        assert material["template_conflicts"] == {"items": [], "count": 0, "truncated": False}
        assert material["state_conflicts"]["count"] == 0

    def _reversed_template(self, model):
        """A second template listing the feed template's components in the reverse order."""
        process = model.conceptualModel
        feed = next(t for t in process.materialTemplates if t.id == "MaterialTemplate_Feed")
        components = ListOfMaterialComponents(
            id="List_Reversed", component=list(reversed(feed.listOfComponents.component))
        )
        reversed_ = feed.model_copy(
            update={
                "id": "MaterialTemplate_Reversed",
                "identifier": "REV",
                "listOfComponents": components,
            }
        )
        process.listsOfMaterialComponents.append(components)
        process.materialTemplates.append(reversed_)
        return feed, reversed_

    def test_a_stream_sharing_a_state_reports_the_states_conflict(self, synthetic):
        """Its own template agrees with its ports, but another stream reads the state against
        the reverse order: the order it reports is the state's, and the conflict is named."""
        mcp, mid, model = synthetic
        feed, reversed_ = self._reversed_template(model)
        bottoms = next(
            c for c in model.conceptualModel.processConnections if c.id == "Stream_Bottoms"
        )
        bottoms.materialTemplateReference = reversed_
        bottoms.materialStateReference = next(
            s for s in model.conceptualModel.materialStates if s.id == "MaterialState_Feed"
        )

        material = _describe(mcp, mid, "Stream_Bottoms")["material"]

        assert [c["id"] for c in material["component_order"]] == [
            c.id for c in feed.listOfComponents.component
        ]
        assert material["state_conflicts"]["count"] == 1
        assert "REV" in material["state_conflicts"]["items"][0]
        assert material["template_conflicts"]["count"] == 0

    def test_without_a_state_a_ports_template_gives_the_order(self, synthetic):
        mcp, mid, model = synthetic
        process = model.conceptualModel
        feed = next(t for t in process.materialTemplates if t.id == "MaterialTemplate_Feed")
        bottoms = next(c for c in process.processConnections if c.id == "Stream_Bottoms")
        bottoms.materialTemplateReference = None
        bottoms.source.materialTemplateReference = feed

        material = _describe(mcp, mid, "Stream_Bottoms")["material"]

        assert material["template"] is None
        assert [c["id"] for c in material["component_order"]] == [
            c.id for c in feed.listOfComponents.component
        ]

    def test_a_material_state_names_its_streams_and_its_vectors_fit(self, synthetic):
        mcp, mid, _model = synthetic
        state = _describe(mcp, mid, "MaterialState_Feed")
        assert state["kind"] == "material_state"
        assert "Stream_Feed" in [s["id"] for s in state["streams"]]
        assert state["template"]["id"] == "MaterialTemplate_Feed"
        assert state["fraction_vectors"]
        assert all(v["fits"] for v in state["fraction_vectors"])

    def test_a_vector_that_does_not_fit_the_component_order_says_so(self, synthetic):
        mcp, mid, model = synthetic
        template = next(
            t for t in model.conceptualModel.materialTemplates if t.id == "MaterialTemplate_Feed"
        )
        extra = PureMaterialComponent(id="Component_Extra", identifier="X")
        model.conceptualModel.materialComponents.append(extra)
        template.listOfComponents.component.append(extra)

        state = _describe(mcp, mid, "MaterialState_Feed")

        assert state["component_order"][-1]["id"] == "Component_Extra"
        assert state["fraction_vectors"]
        assert not any(v["fits"] for v in state["fraction_vectors"])

    def test_an_object_that_is_neither_says_why(self, synthetic):
        mcp, mid, _model = synthetic
        refused = _describe(mcp, mid, "MaterialTemplate_Feed")
        assert refused["error_code"] == "invalid_parameter"
        assert "no piping nodes and is no process step" in refused["message"]


def test_an_instrumentation_activity_reports_its_drawing_like_a_step():
    """Undrawn, and then, drawn, its bubble, with the port of
    its information flow on it. ``containment`` is a step's: an activity is in no
    step."""
    from pydexpi.mcp_server.tools.process_discovery import describe_process_object
    from tests.fixtures import find, load_fixture

    model = load_fixture("drawn_with_an_activity")
    assert describe_process_object(model, find(model, "TI-1"))["drawing"] == {"drawn": False}

    # The same document with TI-1 drawn at (100, 50).
    drawn = load_fixture("drawn_with_an_activity_drawn")
    record = describe_process_object(drawn, find(drawn, "TI-1"))

    assert record["drawing"]["shape_id"] == "pyDEXPI_ProcessBubble_16x16"
    assert record["drawing"]["bounds"] == [92.0, 42.0, 108.0, 58.0]
    assert "containment" not in record["drawing"]
    (port,) = record["ports"]
    assert port["drawn"] is True
    assert (port["positions"][0]["position"], port["positions"][0]["side"]) == (
        [108.0, 50.0],
        "right",
    )
    json.dumps(record)


def test_conflict_messages_are_bounded_and_counted():
    class _Conflict:
        def __init__(self, number):
            self.parts = (f"conflict {number}",)

    bounded = _bounded([_Conflict(n) for n in range(MAX_CONFLICTS + 3)])

    assert bounded["items"] == [f"conflict {n}" for n in range(MAX_CONFLICTS)]
    assert (bounded["count"], bounded["truncated"]) == (MAX_CONFLICTS + 3, True)


def test_every_state_of_a_real_document_is_described(data_dir):
    mcp, mid, model = _loaded(data_dir, DOCUMENTS[2])
    states = [s for s in get_all_instances_in_model(model) if isinstance(s, MaterialState)]
    assert states
    for state in states:
        described = _describe(mcp, mid, state.id)
        streams = [
            c.id
            for c in model.conceptualModel.processConnections
            if isinstance(c, Stream) and c.__dict__.get("materialStateReference") is state
        ]
        assert [s["id"] for s in described["streams"]] == streams


# ---------------------------------------------------------------------------
# Delegation and the step hierarchy (P3)
# ---------------------------------------------------------------------------


class TestDelegation:
    def test_a_step_names_the_step_it_is_inside(self, synthetic):
        mcp, mid, _model = synthetic

        assert _describe(mcp, mid, "Step_StrippingSection")["parent_step"]["id"] == "Step_Column"
        assert _describe(mcp, mid, "Step_Column")["parent_step"] is None
        assert "parent_step" not in _describe(mcp, mid, "Detail_FeedTray")

    @pytest.mark.parametrize("path", DOCUMENTS[1:], ids=["co2-corrected", "bpmn2dexpi"])
    def test_problems_are_what_the_rule_reports(self, data_dir, path):
        """Over every port a link names, from either side; a port no link names has no
        ``delegation`` at all, as the synthetic fixture shows."""
        mcp, mid, model = _loaded(data_dir, path)
        reported = {
            port_id
            for issue in validate(model)
            if issue.applied_rule_id == "pydexpi_process_port_delegation_consistent"
            for port_id in issue.affected_component_ids
        }
        assert reported

        linked: dict[str, None] = {}
        for port in model_ports(model.conceptualModel):
            super_port = port.__dict__.get("superReference")
            for other in ([super_port] if super_port is not None else []) + list(port.subReference):
                linked[port.id] = linked[other.id] = None
        assert reported <= set(linked)

        described = {
            port_id
            for port_id in linked
            if _describe(mcp, mid, port_id)["delegation"]["problems"]["count"]
        }
        assert described == reported

    def test_problems_name_a_connection_alike_in_every_sentence(self, synthetic):
        """The delegate names and ends a connection reading like its super port's: the reply
        names it with its id in each problem, as the rule does (#66)."""
        mcp, mid, model = synthetic
        ports = {port.id: port for port in model_ports(model.conceptualModel)}
        delegate = ports["Port_StrippingFeed"]
        above = delegate.superReference.connectorReference
        other = next(
            connection
            for connection in get_all_instances_in_model(model, (ProcessConnection,))
            if connection is not above
        )
        delegate.connectorReference = other
        other.target = delegate
        other.identifier = above.identifier

        problems = _describe(mcp, mid, delegate.id)["delegation"]["problems"]["items"]

        naming = [text for text in problems if f"({above.identifier})" in text]
        assert len(naming) >= 2
        assert all(other.id in text for text in naming)

    def test_a_cyclic_chain_is_said_to_be_cyclic_on_every_port_of_it(self, synthetic):
        """A loop of super ports, as only a malformed document holds: the column's feed port
        made to delegate its own delegate. Both ports are on the cycle, and the chain of each
        stops before the port met a second time."""
        mcp, mid, model = synthetic
        ports = {port.id: port for port in model_ports(model.conceptualModel)}
        feed, delegate = ports["Port_ColumnFeed"], ports["Port_StrippingFeed"]
        assert _describe(mcp, mid, feed.id)["delegation"]["cyclic"] is False
        feed.superReference = delegate

        for port_id, above in ((delegate.id, feed.id), (feed.id, delegate.id)):
            delegation = _describe(mcp, mid, port_id)["delegation"]
            assert delegation["cyclic"] is True
            assert [port["id"] for port in delegation["chain"]["items"]] == [above]
            assert any("lead back to it" in text for text in delegation["problems"]["items"])


# ---------------------------------------------------------------------------
# Step details and instrumentation
# ---------------------------------------------------------------------------


def test_a_measured_value_held_elsewhere_names_its_own_holder():
    """``measured_value`` reports the object that holds the value, which need not be what the
    activity names: nothing is merged, and a value nothing composes any more has no owner."""
    from pydexpi.mcp_server.tools.process_discovery import describe_process_object
    from tests.fixtures import find, load_fixture

    # The instrumented document with TI-101 measuring the first mass flow of F-1, which F-1
    # holds and TI-101 does not name.
    moved = load_fixture("instrumented_measuring_mass_flow")
    flow = find(moved, "F-1")
    measurement = describe_process_object(moved, find(moved, "TI-101"))["measurement"]

    assert measurement["process_step"]["id"] == find(moved, "R-101").id
    assert measurement["measured_value"] == {
        "value_id": flow.massFlow[0].id,
        "owner": {
            "id": flow.id,
            "type": "Stream",
            "display_name": "Stream (F-1)",
            "tag": "F-1",
        },
        "attribute": "massFlow",
        "index": 0,
    }
    json.dumps(measurement)


def test_the_corpus_measurements_are_values_of_what_they_name(data_dir):
    """Every measuring activity of the corpus -- four in the CO2 terminal export, one in the
    synthetic fixture -- names one step, detail or connection and a value that object holds:
    which discovery reports as the measured value's owner, attribute and index."""
    from pydexpi.mcp_server.tools.process_discovery import describe_process_object
    from pydexpi.pydexpi_classes.pydexpi_classes import MeasuringProcessVariable

    found = {}
    for path in (DOCUMENTS[0], DOCUMENTS[1]):
        _mcp, _mid, model = _loaded(data_dir, path)
        for activity in get_all_instances_in_model(model, (MeasuringProcessVariable,)):
            measurement = describe_process_object(model, activity)["measurement"]
            named = [
                measurement[key]["id"]
                for key in ("process_step", "process_step_detail", "connection")
                if measurement[key] is not None
            ]
            assert named == [measurement["measured_value"]["owner"]["id"]]
            found[activity.identifier] = measurement["measured_value"]["attribute"]
    assert found == {
        "PT-101": "pressure",
        "=JA1.BPA1": "pressure",
        "=QA1.BPA4": "pressure",
        "=JA1.BTA1": "temperature",
        "=QA1.BLA1": "level",
    }


def test_material_conflicts_are_named_as_one(data_dir):
    """A state read against three templates, the first reading like the second: the first has
    its id in both conflicts of the reply, not in one only (#66)."""
    from pydexpi.pydexpi_classes.pydexpi_classes import (
        ListOfMaterialComponents,
        MaterialTemplate,
        MultiLanguageString,
    )
    from pydexpi.toolkits.process_materials import state_component_order
    from tests.fixtures import find, load_fixture

    model = load_fixture("process_document")
    first = find(model, "MT-1")
    reversed_list = ListOfMaterialComponents(
        component=list(reversed(first.listOfComponents.component))
    )
    alike = MaterialTemplate(
        identifier="MT-1",
        label="R",
        description=MultiLanguageString(),
        numberOfMaterialComponents=2,
        numberOfPhases=1,
        listOfComponents=reversed_list,
    )
    third = MaterialTemplate.model_validate({**alike.__dict__, "id": "MT-3", "identifier": "MT-3"})
    model.conceptualModel.listsOfMaterialComponents.append(reversed_list)
    model.conceptualModel.materialTemplates += [alike, third]
    stream = find(model, "F-2")
    stream.materialStateReference, stream.materialTemplateReference = find(model, "MS-1"), alike
    find(model, "S-101-TopProduct").materialTemplateReference = third
    _order, conflicts = state_component_order(model.conceptualModel, find(model, "MS-1"))

    items = _bounded(conflicts)["items"]

    assert len(items) == 2
    assert all(item.startswith(f"Material Template (MT-1) {first.id} (through") for item in items)
