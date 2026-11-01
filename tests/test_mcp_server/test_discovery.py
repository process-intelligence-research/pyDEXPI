"""Discovery tools: segment pipes and item nodes with their occupancy."""

from __future__ import annotations

import json

import pytest

pytest.importorskip(
    "mcp.server.mcpserver",
    reason="MCP server tests require the 'mcp' extra, mcp>=2.3 (pip install pydexpi[mcp])",
)

from pydexpi.mcp_server.access import FileAccess
from pydexpi.mcp_server.server import create_server
from pydexpi.mcp_server.tools.discovery import PIPE_ORDER, RUN_ORDER
from pydexpi.pydexpi_classes.plant import piping
from pydexpi.toolkits.model_toolkit import get_all_instances_in_model
from pydexpi.toolkits.piping_toolkit import node_holders, run_items


def _call_tool(mcp, name: str, **kwargs):
    result = mcp._tool_manager._tools[name].fn(**kwargs)
    return json.loads(result)


@pytest.fixture
def server(reference_xml_content):
    mcp, sessions = create_server(FileAccess.unrestricted())
    mid = _call_tool(mcp, "load_dexpi_xml", xml_content=reference_xml_content)["model_id"]
    return mcp, sessions, mid


def _model(sessions, mid):
    return sessions.resolve_model(mid).model


def _by_id(model, object_id):
    return next(o for o in get_all_instances_in_model(model) if getattr(o, "id", None) == object_id)


class TestDescribeSegment:
    def test_pipes_and_ends_match_the_model(self, server):
        mcp, sessions, mid = server
        out = _call_tool(mcp, "describe_segment", segment_id="PipingNetworkSegment1", model_id=mid)
        seg = _by_id(_model(sessions, mid), "PipingNetworkSegment1")
        assert out["order"] == PIPE_ORDER
        assert [p["pipe_id"] for p in out["pipes"]] == [c.id for c in seg.connections]
        for rec, conn in zip(out["pipes"], seg.connections, strict=True):
            assert rec["source"]["node_id"] == (conn.sourceNode.id if conn.sourceNode else None)
            assert rec["target"]["node_id"] == (conn.targetNode.id if conn.targetNode else None)
        assert out["source"]["node_id"] == seg.sourceNode.id
        assert out["target"]["item"]["id"] == seg.targetItem.id
        assert [i["id"] for i in out["items"]] == [i.id for i in seg.items]

    def test_wrong_type_and_unknown_id(self, server):
        mcp, _, mid = server
        wrong = _call_tool(mcp, "describe_segment", segment_id="Pipe1", model_id=mid)
        assert wrong["error_code"] == "invalid_parameter"
        missing = _call_tool(mcp, "describe_segment", segment_id="nope", model_id=mid)
        assert missing["error_code"] == "object_not_found"

    def test_a_pipes_lines_name_their_flow_arrows_by_the_toolkits_reading(self, server):
        """The arrows of a line are those ``flow_arrows.bind`` finds on it: the reference drawing
        holds the arrow of ``Pipe4`` in its segment's drawing, not in the pipe's."""
        from pydexpi.toolkits import flow_arrows, routing

        mcp, sessions, mid = server
        out = _call_tool(mcp, "describe_segment", segment_id="PipingNetworkSegment3", model_id=mid)
        model = _model(sessions, mid)
        (pipe,) = [rec for rec in out["pipes"] if rec["pipe_id"] == "Pipe4"]
        (line,) = pipe["lines"]
        (drawn,) = [
            held
            for held, holder in routing.iter_connector_lines(model.diagram)
            if holder.represents.id == "Pipe4"
        ]
        assert line["connector_id"] == drawn.id
        assert line["points"] == [list(point) for point in routing.polyline_of(drawn)]
        assert line["arrow_ids"] == [
            binding.usage.id for binding in flow_arrows.bind(model.diagram) if binding.line is drawn
        ]
        assert len(line["arrow_ids"]) == 1
        assert line["drawn"] == "with_flow"


class TestDescribeRun:
    """describe_run is piping_toolkit.run_items, as ids."""

    def test_the_header_through_its_tees(self, server):
        mcp, sessions, mid = server
        out = _call_tool(mcp, "describe_run", start_id="PipingNetworkSegment9", model_id=mid)
        model = _model(sessions, mid)
        expected = run_items(model, _by_id(model, "PipingNetworkSegment9"))

        assert out["order"] == RUN_ORDER
        assert out["start"]["id"] == "PipingNetworkSegment9"
        assert [i["id"] for i in out["items"]] == [i.id for i in expected]
        assert out["items"][-1]["id"] == "FlowOutPipeOffPageConnector1"

    def test_from_an_item_and_within_one_segment(self, server):
        mcp, _, mid = server
        out = _call_tool(
            mcp, "describe_run", start_id="BallValve4", model_id=mid, across_segments=False
        )

        assert [i["id"] for i in out["items"]] == ["BallValve4", "PipeTee4"]

    def test_errors(self, server):
        mcp, _, mid = server
        missing = _call_tool(mcp, "describe_run", start_id="nope", model_id=mid)
        assert missing["error_code"] == "object_not_found"
        pipe = _call_tool(mcp, "describe_run", start_id="Pipe1", model_id=mid)
        assert pipe["error_code"] == "invalid_parameter"
        nozzle = _call_tool(mcp, "describe_run", start_id="Nozzle9", model_id=mid)
        assert nozzle["error_code"] == "invalid_parameter"

    def test_an_ambiguous_run_is_an_error_not_a_guess(self, server):
        mcp, sessions, mid = server
        model = _model(sessions, mid)
        trunk = _by_id(model, "PipingNetworkSegment9")
        tee, node = trunk.targetItem, trunk.targetNode
        model.conceptualModel.pipingNetworkSystems[0].segments.append(
            piping.PipingNetworkSegment(sourceItem=tee, sourceNode=node)
        )

        out = _call_tool(mcp, "describe_run", start_id="PipingNetworkSegment9", model_id=mid)

        assert out["error_code"] == "invalid_parameter"
        assert "ambiguous" in out["message"]


class TestDescribeItem:
    def test_occupied_and_drawn_node(self, server):
        mcp, _, mid = server
        out = _call_tool(
            mcp, "describe_item", object_id="FlowInPipeOffPageConnector1", model_id=mid
        )
        (node,) = out["nodes"]
        assert node["node_id"] == "PipingNode1"
        assert node["free"] is False
        assert {(h["holder"]["id"], h["attribute"]) for h in node["holders"]} == {
            ("PipingNetworkSegment1", "sourceNode"),
            ("Pipe1", "sourceNode"),
        }
        assert node["drawn"] is True
        assert [p["position"] for p in node["positions"]] == [[38.0, 154.0]]
        assert out["in_segments"] == ["PipingNetworkSegment1"]

    def test_free_is_exactly_the_toolkits_occupancy(self, server):
        """Parity with piping_toolkit.node_holders for every node owner in the model."""
        mcp, sessions, mid = server
        model = _model(sessions, mid)
        owners = [
            o
            for o in get_all_instances_in_model(model)
            if isinstance(o, piping.PipingNodeOwner) and o.nodes
        ]
        assert owners
        for owner in owners:
            out = _call_tool(mcp, "describe_item", object_id=owner.id, model_id=mid)
            by_node = {n.id: n for n in owner.nodes}
            for rec in out["nodes"]:
                if rec.get("owner"):
                    continue
                assert rec["free"] == (not node_holders(model, by_node[rec["node_id"]])), rec

    def test_errors(self, server):
        mcp, sessions, mid = server
        no_nodes = _call_tool(
            mcp,
            "describe_item",
            object_id=_model(sessions, mid).conceptualModel.instrumentationLoopFunctions[0].id,
            model_id=mid,
        )
        assert no_nodes["error_code"] == "invalid_parameter"
        missing = _call_tool(mcp, "describe_item", object_id="nope", model_id=mid)
        assert missing["error_code"] == "object_not_found"
