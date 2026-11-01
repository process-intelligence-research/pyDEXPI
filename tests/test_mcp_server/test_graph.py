"""Tests for graph tools."""

from __future__ import annotations

import json

import pytest

pytest.importorskip(
    "mcp.server.mcpserver",
    reason="MCP server tests require the 'mcp' extra, mcp>=2.3 (pip install pydexpi[mcp])",
)

from pydexpi.mcp_server.access import FileAccess
from pydexpi.mcp_server.server import create_server


def _call_tool(mcp, name: str, **kwargs):
    for tool_obj in mcp._tool_manager._tools.values():
        if tool_obj.name == name:
            result = tool_obj.fn(**kwargs)
            try:
                return json.loads(result)
            except (json.JSONDecodeError, TypeError):
                return result
    raise KeyError(f"Tool '{name}' not found")


def _load_reference(mcp, reference_xml_content: str) -> str:
    result = _call_tool(mcp, "load_dexpi_xml", xml_content=reference_xml_content)
    return result["model_id"]


class TestGetGraphStats:
    def test_no_model(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "get_graph_stats")
        assert result.get("error") is True

    def test_stats(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "get_graph_stats")
        assert result["node_count"] > 0
        assert result["edge_count"] >= 0

    def test_invalid_level(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "get_graph_stats", graph_level="invalid")
        assert result.get("error") is True


class TestGetGraphNodes:
    def test_nodes(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "get_graph_nodes", limit=5)
        assert result["count"] <= 5
        assert result["total"] > 0
        assert "id" in result["items"][0]

    def test_pagination(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        page1 = _call_tool(mcp, "get_graph_nodes", limit=3, offset=0)
        page2 = _call_tool(mcp, "get_graph_nodes", limit=3, offset=3)
        assert page1["items"] != page2["items"]


class TestGetGraphEdges:
    def test_edges(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "get_graph_edges", limit=5)
        assert result["total"] > 5
        assert result["count"] == 5
        assert {"source", "target", "label"} <= set(result["items"][0])


class TestProcessFlowLevel:
    """The graph tools accept every level of ``graph_loader.GRAPH_LEVELS``, ``process_flow`` too."""

    @pytest.fixture
    def mcp(self, data_dir):
        mcp, _ = create_server(FileAccess.unrestricted())
        xml = (data_dir / "dexpi_2_0_1" / "synthetic_process.xml").read_text(encoding="utf-8")
        _load_reference(mcp, xml)
        return mcp

    def test_stats(self, mcp):
        result = _call_tool(mcp, "get_graph_stats", graph_level="process_flow")
        # Four connections, one delegation and one measures edge, and three hierarchy
        # edges: the sub-step, the detail and the activity under its loop, which
        # is the seventh node.
        assert (result["node_count"], result["edge_count"]) == (7, 9)

    def test_a_control_loop_is_a_node(self, mcp):
        """An instrumentation system is a node at ``process_flow``, so an agent listing
        the nodes sees the loop, by class and by a caption holding its identifier. Until then
        no graph tool showed it: its id was an attribute of the activity it composes, which the
        node list does not carry."""
        result = _call_tool(mcp, "get_graph_nodes", graph_level="process_flow")
        nodes = {item["id"]: item for item in result["items"]}
        assert nodes["InstrumentationSystem_PIC101"] == {
            "id": "InstrumentationSystem_PIC101",
            "type": "InstrumentationSystemActivity",
            "display_name": "Instrumentation System Activity (PIC-101)",
        }
        assert result["total"] == 7

    def test_edges_carry_their_keys(self, mcp):
        """At ``process_flow`` the key is the connection id, so parallel edges are told apart;
        a delegation and a measurement are edges with labels and keys of their own."""
        result = _call_tool(mcp, "get_graph_edges", graph_level="process_flow")
        flows = {item["key"]: item["label"] for item in result["items"]}
        assert flows == {
            "Stream_Feed": "Stream",
            "Stream_Bottoms": "Stream",
            "InformationFlow_TrayPressure": "InformationFlow",
            "InformationFlow_FeedSignal": "InformationFlow",
            "subProcessSteps.Step_StrippingSection": "composition",
            "processStepDetails.Detail_FeedTray": "composition",
            "instrumentationActivities.Activity_PT101": "composition",
            "delegation.Port_StrippingFeed": "delegation",
            "measures.Activity_PT101.Detail_FeedTray": "measures",
        }
        ends = {item["key"]: (item["source"], item["target"]) for item in result["items"]}
        assert ends["delegation.Port_StrippingFeed"] == ("Step_Column", "Step_StrippingSection")
        assert ends["measures.Activity_PT101.Detail_FeedTray"] == (
            "Activity_PT101",
            "Detail_FeedTray",
        )
        # The loop is a node, and the activity it composes hangs under it.
        assert ends["instrumentationActivities.Activity_PT101"] == (
            "InstrumentationSystem_PIC101",
            "Activity_PT101",
        )

    def test_the_exports_accept_it(self, mcp):
        graphml = _call_tool(mcp, "export_graphml", graph_level="process_flow")
        assert 'id="Stream_Feed"' in graphml
        csvs = _call_tool(mcp, "export_neo4j_csv", graph_level="process_flow")
        assert "edgeKey" in csvs["relationships_csv"].splitlines()[0]
