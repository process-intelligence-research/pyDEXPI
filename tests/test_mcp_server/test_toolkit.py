"""Tests for toolkit convenience tools."""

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


class TestGetEquipmentList:
    def test_no_model(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "get_equipment_list")
        assert result.get("error") is True

    def test_list(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "get_equipment_list")
        assert result["total"] >= 0

    def test_pagination(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "get_equipment_list", limit=2, offset=0)
        assert result["count"] <= 2


class TestGetLineList:
    def test_list(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "get_line_list")
        assert result["total"] >= 0


class TestGetInstrumentList:
    def test_list(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "get_instrument_list")
        assert result["total"] >= 0


class TestGetPipingComponentList:
    def test_list(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "get_piping_component_list")
        assert result["total"] >= 0


@pytest.mark.parametrize(
    "tool,table",
    [
        ("get_equipment_list", "equipment"),
        ("get_line_list", "line"),
        ("get_instrument_list", "instrument"),
        ("get_piping_component_list", "piping_component"),
    ],
)
def test_list_identity_matches_python(tool, table, loaded_example_dexpi):
    from pydexpi.exports.dataframe_export import get_all_tables

    mcp, state = create_server(FileAccess.unrestricted())
    state.add_model(loaded_example_dexpi)
    rows = json.loads(get_all_tables(loaded_example_dexpi)[table].to_json(orient="records"))
    result = _call_tool(mcp, tool, limit=2, offset=1)
    assert result["total"] == len(rows)
    assert result["items"] == rows[1:3]


@pytest.mark.parametrize("numbers", [[None, None], ["7", None]])
def test_missing_instrument_number_is_json_null(numbers):
    from pydexpi.pydexpi_classes import EngineeringModel, PlantModel, ProcessInstrumentationFunction

    model = EngineeringModel(
        conceptualModel=PlantModel(
            processInstrumentationFunctions=[
                ProcessInstrumentationFunction(
                    id=f"instrument-{i}", processInstrumentationFunctionNumber=n
                )
                for i, n in enumerate(numbers)
            ]
        )
    )
    mcp, state = create_server(FileAccess.unrestricted())
    state.add_model(model)
    result = _call_tool(mcp, "get_instrument_list", limit=1, offset=1)
    assert result["total"] == 2
    assert result["items"][0]["id"] == "instrument-1"
    assert result["items"][0]["Process instrumentation function number"] is None


def test_complete_piping_inventory_pagination():
    from pydexpi.pydexpi_classes import BallValve, FlowInPipeOffPageConnector
    from tests.test_exports.test_piping_inventory import inventory_model

    model = inventory_model([BallValve(id="valve"), FlowInPipeOffPageConnector(id="connector")])
    mcp, state = create_server(FileAccess.unrestricted())
    state.add_model(model)
    assert _call_tool(mcp, "get_piping_component_list")["total"] == 0
    assert (
        _call_tool(mcp, "get_piping_component_list", include_valves=True)["total"]
        == _call_tool(mcp, "get_model_summary")["piping_component_count"]
    )
    result = _call_tool(
        mcp,
        "get_piping_component_list",
        include_valves=True,
        include_connectors=True,
        limit=1,
        offset=1,
    )
    assert result["total"] == 2
    assert result["count"] == 1
    assert result["items"][0]["id"] == "connector"


def test_nozzle_table_pagination_and_parent_keys():
    from tests.test_exports.test_nozzle_export import nozzle_model

    mcp, state = create_server(FileAccess.unrestricted())
    state.add_model(nozzle_model())
    result = _call_tool(mcp, "get_nozzle_list", limit=1, offset=2)
    assert result["total"] == 3
    assert result["items"][0]["id"] == "nozzle-2"
    assert result["items"][0]["sub_tag_name"] is None
    assert result["items"][0]["parent_equipment_id"] == "pump"
    assert _call_tool(mcp, "get_by_id", object_id="pump")["type"] == "Pump"


def test_complete_inventory_includes_all_families_and_selects_model():
    from pydexpi.pydexpi_classes import (
        BallValve,
        CheckValve,
        FlowInPipeOffPageConnector,
        MassFlowMeasuringElement,
        SafetyValveOrFitting,
    )
    from tests.test_exports.test_piping_inventory import inventory_model

    items = [
        BallValve(id="operated"),
        CheckValve(id="check"),
        SafetyValveOrFitting(id="safety"),
        MassFlowMeasuringElement(id="measuring"),
        FlowInPipeOffPageConnector(id="connector"),
    ]
    mcp, state = create_server(FileAccess.unrestricted())
    target_id = state.add_model(inventory_model(items))
    state.add_model(inventory_model([]))
    result = _call_tool(mcp, "get_complete_piping_inventory", model_id=target_id)
    assert [r["id"] for r in result["items"]] == [item.id for item in items]
    assert result == _call_tool(
        mcp,
        "get_piping_component_list",
        model_id=target_id,
        include_valves=True,
        include_connectors=True,
    )
    page = _call_tool(mcp, "get_complete_piping_inventory", model_id=target_id, limit=2, offset=2)
    assert page["total"] == 5
    assert page["items"] == result["items"][2:4]
    assert _call_tool(mcp, "get_complete_piping_inventory")["total"] == 0


def test_piping_connection_table_matches_python(loaded_example_dexpi):
    from pydexpi.exports.dataframe_export import get_piping_connection_dataframe

    mcp, state = create_server(FileAccess.unrestricted())
    state.add_model(loaded_example_dexpi)
    rows = json.loads(
        get_piping_connection_dataframe(loaded_example_dexpi).to_json(orient="records")
    )
    result = _call_tool(mcp, "get_piping_connection_list", limit=3, offset=2)
    assert result["total"] == len(rows)
    assert result["items"] == rows[2:5]


def test_instrument_relationships_preserve_parallel_ids_and_paginate():
    from tests.test_exports.test_instrument_relationships import relationship_model

    mcp, state = create_server(FileAccess.unrestricted())
    state.add_model(relationship_model())
    full = _call_tool(mcp, "get_instrument_relationship_list")
    flows = [row for row in full["items"] if row["category"] == "flow"]
    assert [row["relationship_id"] for row in flows[:2]] == ["signal-a", "signal-b"]
    page = _call_tool(mcp, "get_instrument_relationship_list", limit=2, offset=1)
    assert page["total"] == full["total"]
    assert page["items"] == full["items"][1:3]
