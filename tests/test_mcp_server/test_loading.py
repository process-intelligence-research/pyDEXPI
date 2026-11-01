"""Tests for model loading and session management tools."""

from __future__ import annotations

import json

import pytest

from pydexpi.loaders import JsonSerializer

pytest.importorskip(
    "mcp.server.mcpserver",
    reason="MCP server tests require the 'mcp' extra, mcp>=2.3 (pip install pydexpi[mcp])",
)

import pydexpi.mcp_server.tools.loading as loading_tools
from pydexpi.mcp_server.access import FileAccess
from pydexpi.mcp_server.server import create_server


def _call_tool(mcp, name: str, /, **kwargs) -> dict | list | str:
    """Synchronously look up a tool by name and call it."""
    # Access internal tool registry
    for tool_obj in mcp._tool_manager._tools.values():
        if tool_obj.name == name:
            result = tool_obj.fn(**kwargs)
            try:
                return json.loads(result)
            except (json.JSONDecodeError, TypeError):
                return result
    raise KeyError(f"Tool '{name}' not found")


class TestLoadDexpiXml:
    def test_load_valid_xml(self, reference_xml_content):
        mcp, state = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "load_dexpi_xml", xml_content=reference_xml_content)
        assert "model_id" in result
        assert result["equipment_count"] >= 0
        assert state.active_id == result["model_id"]

    def test_load_invalid_xml(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "load_dexpi_xml", xml_content="<not-valid/>")
        assert result.get("error") is True
        assert result["error_code"] == "invalid_xml"


def _plant_document(**tank) -> dict:
    """A small DEXPI 2.0.1 P&ID as pyDEXPI JSON; *tank* replaces keys of its one tank."""
    namespace = "https://pyDEXPI.org/schemas/pydexpi_2_0/"
    item = {"id": "T1", "uri": namespace + "Tank", "data": {"tagName": "T-1"}} | tank
    plant = {
        "id": "P",
        "uri": namespace + "PlantModel",
        "composition": {"taggedPlantItems": [item]},
    }
    return {
        "dexpiVersion": "2.0.1",
        "id": "E",
        "uri": namespace + "EngineeringModel",
        "composition": {"conceptualModel": plant},
    }


class TestLoadDexpiJsonStructure:
    """A document that is JSON but not a pyDEXPI document.

    The loader raised over it -- an ``AttributeError`` the tool reported as "Failed to parse
    JSON" -- where it now reports what it left out, so the reply has to carry that.
    """

    def test_a_document_that_is_no_object_says_what_it_is(self):
        mcp, state = create_server(FileAccess.unrestricted())

        result = _call_tool(mcp, "load_dexpi_json", json_content="[1, 2]")

        assert result["error_code"] == "invalid_json"
        assert result["message"] == (
            "The JSON document could not be loaded: its root object could not be built."
        )
        assert result["details"].startswith(
            "critical: Not loaded: the JSON document is a list, where a pyDEXPI JSON document "
            "is one JSON object"
        )
        assert state.active_id is None

    def test_a_root_that_names_no_class_says_what_stands_there(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        document = _plant_document() | {"uri": "garbage"}

        result = _call_tool(mcp, "load_dexpi_json", json_content=json.dumps(document))

        assert result["error_code"] == "invalid_json"
        critical, error, _cannot, _warning = result["details"].split("\n")
        assert critical.startswith("critical: Nothing was loaded: the root object E could not")
        assert error.startswith(
            'error: Object E names no DEXPI class: its "uri" is "garbage", which is not the URI '
            "of a pyDEXPI class"
        )

    def test_a_part_that_is_not_read_is_a_loading_issue_carrying_it(self):
        """The model loads from the rest, and the reply says what was left out."""
        mcp, _ = create_server(FileAccess.unrestricted())
        document = _plant_document(composition="garbage")

        result = _call_tool(
            mcp, "load_dexpi_json", json_content=json.dumps(document), include_graphml=False
        )

        assert "model_id" in result
        assert result["equipment_count"] == 1
        assert result["loading_issues"]["counts"] == {"error": 1}
        (issue,) = result["loading_issues"]["messages"]
        assert issue["message"].startswith(
            'Object T1 has a "composition" block that is a string, where a JSON object is expected.'
        )
        assert issue["content"] == '"garbage"'

    def test_text_that_is_not_json_is_a_parse_error(self):
        mcp, _ = create_server(FileAccess.unrestricted())

        result = _call_tool(mcp, "load_dexpi_json", json_content='{"id": ')

        assert result["error_code"] == "invalid_json"
        assert result["message"] == "Failed to parse JSON."


class TestLoadDexpiXmlFile:
    def test_load_valid_file(self, reference_xml_path):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "load_dexpi_xml_file", path=str(reference_xml_path))
        assert "model_id" in result
        assert result["equipment_count"] >= 0

    def test_load_nonexistent_file(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "load_dexpi_xml_file", path="/nonexistent.xml")
        assert result.get("error") is True
        assert result["error_code"] == "file_not_found"


class TestListLoadedModels:
    def test_empty(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "list_loaded_models")
        assert result == []

    def test_with_models(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _call_tool(mcp, "load_dexpi_xml", xml_content=reference_xml_content)
        result = _call_tool(mcp, "list_loaded_models")
        assert len(result) == 1
        assert result[0]["is_active"] is True


class TestSetActiveModel:
    def test_set_valid(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        loaded = _call_tool(mcp, "load_dexpi_xml", xml_content=reference_xml_content)
        result = _call_tool(mcp, "set_active_model", model_id=loaded["model_id"])
        assert result["active_model_id"] == loaded["model_id"]

    def test_set_invalid(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "set_active_model", model_id="nonexistent")
        assert result.get("error") is True
        assert result["error_code"] == "model_not_found"


class TestUnloadModel:
    def test_unload(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        loaded = _call_tool(mcp, "load_dexpi_xml", xml_content=reference_xml_content)
        result = _call_tool(mcp, "unload_model", model_id=loaded["model_id"])
        assert result["unloaded"] == loaded["model_id"]
        models = _call_tool(mcp, "list_loaded_models")
        assert len(models) == 0

    def test_unload_nonexistent(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "unload_model", model_id="nonexistent")
        assert result.get("error") is True


class TestClearModels:
    def test_clear(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _call_tool(mcp, "load_dexpi_xml", xml_content=reference_xml_content)
        result = _call_tool(mcp, "clear_models")
        assert result["cleared"] == 1
        models = _call_tool(mcp, "list_loaded_models")
        assert len(models) == 0


def _assert_conceptual_graphml(result: dict) -> None:
    graphml = result["graphml_context"]
    assert isinstance(graphml, str)
    assert graphml.lstrip().startswith("<?xml")
    assert "<graphml" in graphml
    assert "<node" in graphml
    assert "graphml_context_error" not in result


class TestGraphmlContext:
    def test_xml_string(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "load_dexpi_xml", xml_content=reference_xml_content)
        _assert_conceptual_graphml(result)

    def test_xml_file(self, reference_xml_path):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "load_dexpi_xml_file", path=str(reference_xml_path))
        _assert_conceptual_graphml(result)

    def test_json_string(self, reference_model):
        json_content = JsonSerializer().export_to_bytes(reference_model).decode("utf-8")
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "load_dexpi_json", json_content=json_content)
        _assert_conceptual_graphml(result)

    def test_matches_conceptual_export(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        loaded = _call_tool(mcp, "load_dexpi_xml", xml_content=reference_xml_content)
        exported = _call_tool(mcp, "export_graphml", graph_level="conceptual")
        assert loaded["graphml_context"] == exported

    @pytest.mark.parametrize("tool", ["load_dexpi_xml", "load_dexpi_xml_file"])
    def test_export_failure_is_reported(
        self, monkeypatch, tool, reference_xml_content, reference_xml_path
    ):
        def _boom(*args, **kwargs):
            raise RuntimeError("graph construction failed")

        monkeypatch.setattr(loading_tools, "export_graphml_bytes", _boom)
        mcp, state = create_server(FileAccess.unrestricted())
        kwargs = (
            {"xml_content": reference_xml_content}
            if tool == "load_dexpi_xml"
            else {"path": str(reference_xml_path)}
        )
        result = _call_tool(mcp, tool, **kwargs)

        # Loading itself still succeeds.
        assert "error" not in result
        assert state.active_id == result["model_id"]
        # ...but the missing context is explained rather than silently null.
        assert result["graphml_context"] is None
        err = result["graphml_context_error"]
        assert err["error_code"] == "export_error"
        assert err["message"]
        assert err["details"] == "RuntimeError: graph construction failed"
