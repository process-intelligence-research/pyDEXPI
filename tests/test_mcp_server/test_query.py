"""Tests for query tools."""

from __future__ import annotations

import json

import pytest

pytest.importorskip(
    "mcp.server.mcpserver",
    reason="MCP server tests require the 'mcp' extra, mcp>=2.3 (pip install pydexpi[mcp])",
)

from pydexpi.mcp_server.access import FileAccess
from pydexpi.mcp_server.server import create_server
from pydexpi.pydexpi_classes import EngineeringModel, PlantModel, ProcessInstrumentationFunction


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


class TestFindAll:
    def test_no_model(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "find_all")
        assert result.get("error") is True
        assert result["error_code"] == "no_active_model"

    def test_returns_objects(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "find_all")
        assert result["total"] > 0
        assert len(result["items"]) > 0
        assert "id" in result["items"][0]
        assert "type" in result["items"][0]

    def test_pagination(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "find_all", limit=3, offset=0)
        assert result["count"] == 3
        assert result["total"] > 3

    def test_type_filter(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "find_all", type="PipingNetworkSegment")
        assert result["total"] == 23
        assert {item["type"] for item in result["items"]} == {"PipingNetworkSegment"}


class TestGetByTag:
    def test_duplicate_printed_tags_remain_ambiguous(self):
        instruments = [
            ProcessInstrumentationFunction(
                processInstrumentationFunctionNumber="7",
                processInstrumentationFunctionCategory="P",
                processInstrumentationFunctions="I",
            )
            for _ in range(2)
        ]
        mcp, state = create_server(FileAccess.unrestricted())
        state.add_model(
            EngineeringModel(
                conceptualModel=PlantModel(processInstrumentationFunctions=instruments)
            )
        )
        for type_name in (None, "ProcessInstrumentationFunction"):
            matches = _call_tool(mcp, "find_by_tag", tag="PI-7", type=type_name)
            assert len(matches) == 2
            result = _call_tool(mcp, "get_by_tag", tag="PI-7", type=type_name)
            assert result["error_code"] == "ambiguous_tag"

    def test_nonexistent_tag(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "get_by_tag", tag="NONEXISTENT-999")
        assert result.get("error") is True
        assert result["error_code"] == "object_not_found"


class TestGetById:
    def test_nonexistent_id(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "get_by_id", object_id="nonexistent-id")
        assert result.get("error") is True
        assert result["error_code"] == "object_not_found"


class TestFindConnections:
    def test_no_model(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "find_connections", ref="P-101")
        assert result.get("error") is True


class TestFindPaths:
    def test_no_model(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "find_paths", source="A", target="B")
        assert result.get("error") is True


class TestFindOnSheet:
    def test_nonexistent_sheet(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "find_on_sheet", sheet_name="NONEXISTENT")
        assert isinstance(result, list)
        assert len(result) == 0


class TestFindGraphicsFor:
    def test_no_model(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "find_graphics_for", ref="P-101")
        assert result.get("error") is True
