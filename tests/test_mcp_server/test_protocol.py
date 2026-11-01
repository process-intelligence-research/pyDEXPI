"""The server as a client sees it: every call goes through the MCP protocol.

The other test modules call tool functions directly, through the SDK-private
``_tool_manager``. That skips what a real client depends on -- the tool's JSON input schema,
argument validation, and the wrapping of results into protocol messages -- so a tool whose
signature cannot be expressed as a schema, or whose result does not serialise, would pass them
and fail for every client. These tests drive the SDK's ``Client`` over an in-process server
instead: the same handlers, argument validation and result serialisation as stdio, minus the pipe.
``Client(server)`` speaks the 2026-07-28 protocol, as an SDK 2.x client does by default; the round
trip runs in the session-based handshake era too (``mode="legacy"``), which older clients and every
network connection use.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest

pytest.importorskip(
    "mcp.server.mcpserver",
    reason="MCP server tests require the 'mcp' extra, mcp>=2.3 (pip install pydexpi[mcp])",
)

# jsonschema is a required dependency of the mcp SDK (the extra pins >= 2.3).
from jsonschema import Draft202012Validator
from mcp.client import Client

from pydexpi.mcp_server.access import FileAccess
from pydexpi.mcp_server.server import create_server

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    """The server runs on asyncio in production (MCPServer.run); test on the same."""
    return "asyncio"


@asynccontextmanager
async def _client(mode: str = "auto"):
    server, _ = create_server(FileAccess.unrestricted())
    async with Client(server, mode=mode) as session:
        yield session


async def _call(session, name: str, **arguments):
    """Call a tool; return its text, JSON-decoded when it is JSON."""
    result = await session.call_tool(name, arguments)
    assert not result.is_error, result.content
    (content,) = result.content
    try:
        return json.loads(content.text)
    except json.JSONDecodeError:
        return content.text


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_instrument_tag_aliases_and_type_filters(mode, reference_xml_content):
    """Clients can explicitly distinguish the instrument from its same-numbered loop."""
    async with _client(mode) as session:
        loaded = await _call(session, "load_dexpi_xml", xml_content=reference_xml_content)
        arguments = {"tag": "4712.01", "model_id": loaded["model_id"]}
        matches = await _call(session, "find_by_tag", **arguments)
        assert len(matches) == 2
        ambiguous = await _call(session, "get_by_tag", **arguments)
        assert ambiguous["error_code"] == "ambiguous_tag"
        instrument = await _call(
            session, "get_by_tag", **arguments, type="ProcessInstrumentationFunction"
        )
        loop = await _call(session, "get_by_tag", **arguments, type="InstrumentationLoopFunction")
        assert instrument != loop
        assert await _call(
            session, "find_by_tag", **arguments, type="ProcessInstrumentationFunction"
        ) == [instrument]
        assert await _call(session, "get_by_tag", tag="PI-4712.01") == instrument
        assert await _call(session, "find_by_tag", **arguments, type="Tank") == []
        missing = await _call(session, "get_by_tag", **arguments, type="Tank")
        assert missing["error_code"] == "object_not_found"


class TestDiscovery:
    async def test_every_registered_tool_is_listed(self):
        """That the same set is documented is test_integration.py's concern."""
        server, _ = create_server(FileAccess.unrestricted())
        async with Client(server) as session:
            listed = {tool.name for tool in (await session.list_tools()).tools}
        assert listed == set(server._tool_manager._tools)

    async def test_every_input_schema_is_a_valid_json_schema(self):
        async with _client() as session:
            tools = (await session.list_tools()).tools
        for tool in tools:
            Draft202012Validator.check_schema(tool.input_schema)
            assert tool.input_schema["type"] == "object", tool.name
            assert tool.description, f"{tool.name} has no description for the client"

    async def test_every_tool_returns_text(self):
        """Every tool is annotated ``-> str``: JSON, or a document such as SVG.

        MCPServer enforces a declared output schema on the result, but turns an unannotated result
        into text with ``str()`` -- ``"<object object at 0x...>"`` would reach the client without
        any error. Pinning the annotation for every tool closes that gap for tools no test calls.
        """
        async with _client() as session:
            tools = (await session.list_tools()).tools
        for tool in tools:
            assert tool.output_schema is not None, tool.name
            assert tool.output_schema["properties"]["result"]["type"] == "string", tool.name

    async def test_resources_are_listed(self):
        async with _client() as session:
            resources = [str(r.uri) for r in (await session.list_resources()).resources]
            templates = [
                t.uri_template for t in (await session.list_resource_templates()).resource_templates
            ]
        assert resources == ["dexpi://models"]
        assert sorted(templates) == sorted(
            f"dexpi://models/{{model_id}}/{name}"
            for name in ("summary", "equipment", "lines", "instruments", "llm-context")
        )


class TestRoundTrip:
    @pytest.mark.parametrize("mode", ["auto", "legacy"])
    async def test_load_query_export(self, reference_xml_path, mode):
        """Both protocol eras keep the session's model between calls."""
        async with _client(mode) as session:
            loaded = await _call(
                session, "load_dexpi_xml_file", path=str(reference_xml_path), include_graphml=False
            )
            assert loaded["equipment_count"] == 5

            pump = await _call(session, "get_by_tag", tag="P4711")
            assert pump["id"] == "CentrifugalPump1"

            summary = await _call(session, "get_model_summary")
            assert summary["equipment_count"] == 5

            svg = await _call(session, "export_svg")
            assert svg.startswith("<?xml") and "<svg" in svg

    async def test_json_export_reloads_through_the_protocol(self, reference_xml_path):
        async with _client() as session:
            await _call(
                session, "load_dexpi_xml_file", path=str(reference_xml_path), include_graphml=False
            )
            exported_result = await session.call_tool("export_json", {})
            assert not exported_result.is_error, exported_result.content
            exported = exported_result.content[0].text
            reloaded = await _call(
                session, "load_dexpi_json", json_content=exported, include_graphml=False
            )
            assert reloaded["equipment_count"] == 5

    async def test_resource_reads(self, reference_xml_path):
        async with _client() as session:
            model_id = (
                await _call(
                    session,
                    "load_dexpi_xml_file",
                    path=str(reference_xml_path),
                    include_graphml=False,
                )
            )["model_id"]
            summary = await session.read_resource(f"dexpi://models/{model_id}/summary")
            equipment = await session.read_resource(f"dexpi://models/{model_id}/equipment")
            models = await session.read_resource("dexpi://models")
        assert json.loads(summary.contents[0].text)["equipment_count"] == 5
        assert len(json.loads(equipment.contents[0].text)) == 5
        assert json.loads(models.contents[0].text)[0]["model_id"] == model_id


class TestStructureDiscovery:
    """describe_segment / describe_item / describe_run, as a client reaches them."""

    async def test_describe_segment_and_item(self, reference_xml_path):
        async with _client() as session:
            await _call(
                session, "load_dexpi_xml_file", path=str(reference_xml_path), include_graphml=False
            )
            segment = await _call(session, "describe_segment", segment_id="PipingNetworkSegment1")
            assert segment["pipes"][0]["pipe_id"] == "Pipe1"
            item = await _call(session, "describe_item", object_id="FlowInPipeOffPageConnector1")
            assert item["nodes"][0]["free"] is False
            run = await _call(session, "describe_run", start_id="PipingNetworkSegment9")
            assert run["items"][-1]["id"] == "FlowOutPipeOffPageConnector1"


class TestPrompts:
    async def test_the_core_ships_no_prompt(self):
        """The core server registers no prompt; an installed extension may."""
        server, _ = create_server(FileAccess.unrestricted(), extensions=())
        async with Client(server) as session:
            prompts = (await session.list_prompts()).prompts
        assert prompts == []


class TestErrors:
    async def test_a_domain_error_is_an_envelope_not_a_protocol_error(self):
        """No model loaded: the tool answers with data, so an agent can branch on the code."""
        async with _client() as session:
            result = await session.call_tool("get_model_summary", {})
        assert not result.is_error
        assert json.loads(result.content[0].text)["error_code"] == "no_active_model"

    async def test_a_badly_typed_argument_is_refused_before_the_tool_runs(self):
        """The tool's pydantic argument model validates the call (leniently: "5" would pass).

        ``isError`` alone would also be true for an unknown or crashing tool, so the message is
        checked to be the argument validation error.
        """
        async with _client() as session:
            result = await session.call_tool("find_all", {"limit": "many"})
        assert result.is_error
        message = result.content[0].text
        assert "validation error" in message
        assert "limit" in message

    async def test_an_unknown_tool_is_a_protocol_error(self):
        async with _client() as session:
            result = await session.call_tool("no_such_tool", {})
        assert result.is_error


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_signal_ports_are_discoverable_over_the_protocol(reference_xml_content, mode):
    async with _client(mode) as session:
        loaded = await _call(session, "load_dexpi_xml", xml_content=reference_xml_content)
        out = await _call(
            session,
            "describe_item",
            object_id="ProcessInstrumentationFunction1",
            model_id=loaded["model_id"],
        )
        assert out["nodes"] == []
        assert len(out["signal_ports"]) == 4


async def test_semantic_identity_and_optional_numbers_through_protocol():
    from pydexpi.loaders.json_serializer import JsonSerializer
    from pydexpi.pydexpi_classes import EngineeringModel, PlantModel, ProcessInstrumentationFunction

    model = EngineeringModel(
        conceptualModel=PlantModel(
            processInstrumentationFunctions=[
                ProcessInstrumentationFunction(id="instrument-a"),
                ProcessInstrumentationFunction(
                    id="instrument-b", processInstrumentationFunctionNumber="7"
                ),
            ]
        )
    )
    async with _client() as session:
        await _call(
            session, "load_dexpi_json", json_content=JsonSerializer().export_to_string(model)
        )
        result = await _call(session, "get_instrument_list", limit=1)
        assert result["total"] == 2
        assert result["items"][0]["id"] == "instrument-a"
        assert result["items"][0]["Process instrumentation function number"] is None


async def test_relationship_queries_through_protocol():
    from pydexpi.loaders.json_serializer import JsonSerializer
    from tests.test_exports.test_instrument_relationships import relationship_model
    from tests.test_exports.test_nozzle_export import nozzle_model

    async with _client() as session:
        await _call(
            session,
            "load_dexpi_json",
            json_content=JsonSerializer().export_to_string(nozzle_model()),
        )
        nozzles = await _call(session, "get_nozzle_list", limit=1)
        assert nozzles["total"] == 3
        assert nozzles["items"][0]["parent_equipment_id"] == "pump"
        connections = await _call(session, "get_piping_connection_list")
        assert connections["items"][0]["source_item_id"] == "nozzle-0"
        await _call(
            session,
            "load_dexpi_json",
            json_content=JsonSerializer().export_to_string(relationship_model()),
        )
        inventory = await _call(session, "get_complete_piping_inventory")
        assert inventory["total"] == 3
        relationships = await _call(session, "get_instrument_relationship_list")
        flow = [r for r in relationships["items"] if r["category"] == "flow"]
        assert [r["relationship_id"] for r in flow[:2]] == ["signal-a", "signal-b"]
        assert flow[-1]["target_id"] is None
        bad = await _call(session, "get_instrument_relationship_list", limit=-1)
        assert bad["error_code"] == "invalid_parameter"
