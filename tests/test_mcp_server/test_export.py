"""Tests for export tools."""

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


class TestExportGraphml:
    def test_no_model(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "export_graphml")
        assert result.get("error") is True

    def test_export(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "export_graphml")
        # GraphML is XML string — not valid JSON so returned raw
        assert isinstance(result, str)
        assert "<graphml" in result
        assert 'id="CentrifugalPump1"' in result

    def test_invalid_graph_level(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "export_graphml", graph_level="invalid")
        assert result.get("error") is True


class TestExportLlmContext:
    def test_no_model(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "export_llm_context")
        assert result.get("error") is True

    def test_export(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "export_llm_context")
        assert isinstance(result, str)
        assert len(result) > 0


class TestBuildChatContext:
    def test_overview(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "build_chat_context", context_mode="overview")
        assert isinstance(result, str)
        assert "DEXPI Model Context" in result

    def test_detailed(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "build_chat_context", context_mode="detailed")
        assert isinstance(result, str)
        assert "DEXPI Model Context" in result

    def test_equipment_focus(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "build_chat_context", context_mode="equipment_focus")
        assert isinstance(result, str)

    def test_connectivity_focus(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "build_chat_context", context_mode="connectivity_focus")
        assert isinstance(result, str)

    def test_max_chars(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "build_chat_context", context_mode="detailed", max_chars=200)
        assert isinstance(result, str)
        assert len(result) <= 200

    def test_invalid_mode(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "build_chat_context", context_mode="invalid")
        assert result.get("error") is True

    def test_a_plant_model_has_no_process_line(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "build_chat_context", context_mode="overview")
        assert "Process connections" not in result

    def test_process_connections_are_counted_by_kind(self, repo_root):
        mcp, _ = create_server(FileAccess.unrestricted())
        path = (
            repo_root
            / "data"
            / "dexpi_process_examples"
            / "Tennessee Eastman - Semantum export"
            / "TennesseeEastman-vpd-enriched-corrected.xml"
        )
        _call_tool(mcp, "load_dexpi_xml_file", path=str(path), strict=False, include_graphml=False)
        result = _call_tool(mcp, "build_chat_context", context_mode="overview")
        assert "Process steps: 40" in result
        assert "Process connections: 43 (42 streams, 1 energy flows, 0 information flows)" in result

    def test_no_model(self):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "build_chat_context")
        assert result.get("error") is True


class TestExportTables:
    def test_all_tables(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "export_tables")
        assert isinstance(result, dict)
        assert "equipment" in result

    def test_equipment_only(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "export_tables", list_type="equipment")
        assert "equipment" in result

    def test_with_limit(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "export_tables", list_type="equipment", limit=2)
        assert "equipment" in result
        assert len(result["equipment"]) <= 2


class TestExportNeo4jCsv:
    def test_export(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "export_neo4j_csv")
        assert "nodes_csv" in result
        assert "relationships_csv" in result


class TestExportXml:
    def test_export(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "export_xml")
        assert isinstance(result, str)
        assert result.lstrip().startswith("<")
        assert "CentrifugalPump1" in result


class TestHashModel:
    def test_hash(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "hash_model")
        assert "hash" in result


class TestCompareModels:
    def test_compare_returns_bool(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        mid1 = _load_reference(mcp, reference_xml_content)
        mid2 = _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "compare_models", model_id_a=mid1, model_id_b=mid2)
        assert "equal" in result
        assert isinstance(result["equal"], bool)

    def test_nonexistent_model(self, reference_xml_content):
        mcp, _ = create_server(FileAccess.unrestricted())
        mid1 = _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "compare_models", model_id_a=mid1, model_id_b="fake")
        assert result.get("error") is True

    def test_an_ordered_list_in_another_order_differs(self, reference_pid_xml):
        """As ``pydexpi diff --exit-code`` sees it: a segment's flow order is a
        difference, the order of the plant items is not."""
        from pydexpi.loaders.json_serializer import JsonSerializer
        from pydexpi.loaders.public import load_json_file

        reference = load_json_file(reference_pid_xml.with_suffix(".json"))
        text = JsonSerializer().export_to_string(reference)
        reordered = load_json_file(reference_pid_xml.with_suffix(".json"))
        segment = next(
            segment
            for system in reordered.conceptualModel.pipingNetworkSystems
            for segment in system.segments
            if len(segment.connections) > 1
        )
        segment.connections.reverse()
        shuffled = load_json_file(reference_pid_xml.with_suffix(".json"))
        shuffled.conceptualModel.taggedPlantItems.reverse()

        mcp, _ = create_server(FileAccess.unrestricted())
        ids = [
            _call_tool(mcp, "load_dexpi_json", json_content=content)["model_id"]
            for content in (
                text,
                JsonSerializer().export_to_string(reordered),
                JsonSerializer().export_to_string(shuffled),
            )
        ]
        assert _call_tool(mcp, "compare_models", model_id_a=ids[0], model_id_b=ids[1]) == {
            "equal": False
        }
        assert _call_tool(mcp, "compare_models", model_id_a=ids[0], model_id_b=ids[2]) == {
            "equal": True
        }


def _summary(result: dict) -> dict:
    """Model summary without fields a save/load round trip does not preserve.

    Round trips are compared by summary, not ``compare_models``: objects without
    an id in the source document get a fresh random id on every load, so even
    loading the same file twice is not canonically equal. ``total_objects`` is
    left out too: pyDEXPI's loaders drop ``ShapeUsage`` elements whose
    ``shape`` reference is unresolved, which the reference model contains.

    The ``graphml_context`` and ``loading_issues`` fields are dropped because
    only the load tools return them, not ``get_model_summary``; comparing the
    GraphML would compare random ids as well.
    """
    ignored = (
        "model_id",
        "total_objects",
        "graphml_context",
        "graphml_context_error",
        "loading_issues",
    )
    return {k: v for k, v in result.items() if k not in ignored}


class TestSaveModel:
    def test_xml_round_trip(self, reference_xml_content, tmp_path):
        mcp, _ = create_server(FileAccess.unrestricted())
        mid = _load_reference(mcp, reference_xml_content)
        target = tmp_path / "saved.xml"
        result = _call_tool(mcp, "save_model", path=str(target), model_id=mid)
        assert "error" not in result
        assert result["format"] == "xml"
        assert result["bytes"] == target.stat().st_size

        reloaded = _call_tool(mcp, "load_dexpi_xml_file", path=str(target))
        assert _summary(reloaded) == _summary(_call_tool(mcp, "get_model_summary", model_id=mid))

    def test_json_round_trip(self, reference_xml_content, tmp_path):
        mcp, _ = create_server(FileAccess.unrestricted())
        mid = _load_reference(mcp, reference_xml_content)
        target = tmp_path / "saved.json"
        result = _call_tool(mcp, "save_model", path=str(target), model_id=mid)
        assert "error" not in result
        assert result["format"] == "json"

        reloaded = _call_tool(mcp, "load_dexpi_json", json_content=target.read_text("utf-8"))
        assert _summary(reloaded) == _summary(_call_tool(mcp, "get_model_summary", model_id=mid))

    def test_explicit_format_overrides_extension(self, reference_xml_content, tmp_path):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        target = tmp_path / "saved.dexpi"
        result = _call_tool(mcp, "save_model", path=str(target), file_format="json")
        assert result["format"] == "json"
        json.loads(target.read_text("utf-8"))

    def test_unknown_extension_without_format(self, reference_xml_content, tmp_path):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "save_model", path=str(tmp_path / "saved.txt"))
        assert result.get("error") is True
        assert result["error_code"] == "invalid_parameter"

    def test_refuses_overwrite_by_default(self, reference_xml_content, tmp_path):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        target = tmp_path / "saved.xml"
        target.write_text("keep me")
        result = _call_tool(mcp, "save_model", path=str(target))
        assert result.get("error") is True
        assert target.read_text() == "keep me"

        replaced = _call_tool(mcp, "save_model", path=str(target), overwrite=True)
        assert "error" not in replaced
        assert target.read_text("utf-8") != "keep me"

    def test_missing_directory(self, reference_xml_content, tmp_path):
        mcp, _ = create_server(FileAccess.unrestricted())
        _load_reference(mcp, reference_xml_content)
        result = _call_tool(mcp, "save_model", path=str(tmp_path / "nope" / "saved.xml"))
        assert result.get("error") is True
        assert result["error_code"] == "file_not_found"

    def test_no_model(self, tmp_path):
        mcp, _ = create_server(FileAccess.unrestricted())
        result = _call_tool(mcp, "save_model", path=str(tmp_path / "saved.xml"))
        assert result.get("error") is True
