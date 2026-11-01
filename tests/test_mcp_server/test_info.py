"""Tests for model info tools."""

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


class TestGetModelSummary:
    def test_no_model(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "get_model_summary")
        assert result.get("error") is True
        assert result["error_code"] == "no_active_model"

    def test_summary(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _call_tool(mcp, "load_dexpi_xml", xml_content=reference_xml_content)
        result = _call_tool(mcp, "get_model_summary")
        assert "equipment_count" in result
        assert "piping_segment_count" in result
        assert "instrument_count" in result
        assert "total_objects" in result
        assert result["total_objects"] > 0
        for key in (
            "process_connection_count",
            "stream_count",
            "energy_flow_count",
            "information_flow_count",
        ):
            assert result[key] == 0

    def test_summary_explicit_model_id(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        loaded = _call_tool(mcp, "load_dexpi_xml", xml_content=reference_xml_content)
        result = _call_tool(mcp, "get_model_summary", model_id=loaded["model_id"])
        assert "equipment_count" in result
